"""Conexão do controlador com UM agente.

* ``conectar()`` faz TCP → TLS → HELLO/AUTH (autenticação mútua).
* Uma thread leitora recebe tudo e correlaciona cada resposta com o comando
  que a originou pelo campo ``id`` (protocolo ASSÍNCRONO: várias requisições
  podem estar "em voo" ao mesmo tempo e as respostas chegam em qualquer ordem).
* Uma thread de keepalive manda PING periodicamente e detecta agente mudo.
* ``requisitar_async`` (não bloqueia; usa callbacks) e ``requisitar``
  (bloqueia até a resposta; para usar fora da thread da interface).
"""
from __future__ import annotations

import logging
import socket
import ssl
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from comum.protocolo import (Canal, ConexaoEncerrada, ErroAcao, ErroProtocolo, MensagemMalformada,
                             comando)
from comum.registro import formatar_args
from comum.seguranca import (SEM_TLS, calcular_prova, contexto_cliente, impressao_digital, novo_desafio,
                             provas_iguais)
from comum.util import configurar_socket

Callback = Optional[Callable[[Dict[str, Any]], None]]


class ErroConexao(Exception):
    """Falha ao conectar/autenticar ou conexão perdida."""


class ErroAutenticacao(ErroConexao):
    pass


class _Pendente:
    __slots__ = ("acao", "ao_responder", "ao_parcial", "ultimo")

    def __init__(self, acao: str, ao_responder: Callback, ao_parcial: Callback):
        self.acao = acao
        self.ao_responder = ao_responder
        self.ao_parcial = ao_parcial
        self.ultimo = time.monotonic()


class ConexaoAgente:
    INTERVALO_PING = 10.0
    LIMITE_SILENCIO = 40.0

    def __init__(self, host: str, porta: int, senha: str, usar_tls: bool = True,
                 log: Optional[logging.Logger] = None, nome_controlador: Optional[str] = None):
        self.host = host
        self.porta = int(porta)
        self.senha = senha
        self.usar_tls = usar_tls
        self.log = log or logging.getLogger("controlador")
        self.nome_controlador = nome_controlador or socket.gethostname()
        self.canal: Optional[Canal] = None
        self.conectada = False
        self.info_agente: Dict[str, Any] = {}
        self.impressao: Optional[str] = None
        self.versao_tls: Optional[str] = None
        self.motivo_desconexao: Optional[str] = None
        self.ao_desconectar: Optional[Callable[[str], None]] = None
        self._pendentes: Dict[str, _Pendente] = {}
        self._assinantes: Dict[str, List[Callable[[Dict[str, Any]], None]]] = {}
        self._lock = threading.Lock()
        self._encerrada = False
        self._parar = threading.Event()
        self._ultimo_recebido = time.monotonic()

    @property
    def rotulo(self) -> str:
        nome = self.info_agente.get("nome")
        return f"{nome} ({self.host}:{self.porta})" if nome else f"{self.host}:{self.porta}"

    # ================================================================ conectar
    def conectar(self, tempo_consentimento: float = 75.0) -> None:
        try:
            cru = socket.create_connection((self.host, self.porta), timeout=10)
        except socket.timeout:
            raise ErroConexao(f"Tempo esgotado ao conectar em {self.host}:{self.porta}.\n"
                              "Confira o IP, se o agente está aberto e se o firewall da máquina do agente "
                              "liberou o Python.") from None
        except ConnectionRefusedError:
            raise ErroConexao(f"Conexão recusada por {self.host}:{self.porta}: o agente não está escutando "
                              "nessa porta (ele está aberto? a porta é essa mesma?).") from None
        except OSError as exc:
            raise ErroConexao(f"Falha de rede ao conectar em {self.host}:{self.porta}: {exc}") from None

        configurar_socket(cru)
        cru.settimeout(15)
        try:
            if self.usar_tls:
                sock = contexto_cliente().wrap_socket(cru)
                self.impressao = impressao_digital(sock.getpeercert(binary_form=True))
                self.versao_tls = sock.version()
            else:
                sock, self.impressao, self.versao_tls = cru, SEM_TLS, None
        except (ssl.SSLError, OSError) as exc:
            cru.close()
            raise ErroConexao(f"Falha no handshake TLS: {exc}\n"
                              "O agente foi iniciado com --sem-tls? Então desmarque o TLS ao conectar.") from None

        canal = Canal(sock)
        try:
            ola = canal.receber()
            if ola.get("status") == "erro":
                erro = ola.get("erro") or {}
                raise ErroConexao(erro.get("mensagem") or "O agente recusou a conexão.")
            if ola["acao"] != "HELLO" or "desafio" not in ola["args"]:
                raise ErroConexao("Resposta inesperada: isso não parece um agente deste trabalho.")
            desafio_a = str(ola["args"]["desafio"])
            desafio_c = novo_desafio()
            prova = calcular_prova(self.senha, "controlador", desafio_a, desafio_c, self.impressao)
            canal.enviar(comando("AUTH", {"desafio": desafio_c, "prova": prova,
                                          "controlador": self.nome_controlador}))
            sock.settimeout(tempo_consentimento)  # o usuário do agente pode levar um tempo para clicar
            resposta = canal.receber()
            if resposta.get("status") != "ok":
                erro = resposta.get("erro") or {}
                if erro.get("codigo") == "AUTENTICACAO_FALHOU":
                    raise ErroAutenticacao("Senha incorreta.")
                raise ErroConexao(erro.get("mensagem") or "O agente recusou a conexão.")
            esperado = calcular_prova(self.senha, "agente", desafio_a, desafio_c, self.impressao)
            if not provas_iguais(resposta["dados"].get("prova", ""), esperado):
                raise ErroAutenticacao("O agente NÃO comprovou conhecer a senha (possível impostor ou "
                                       "ataque man-in-the-middle). Conexão abortada.")
            self.info_agente = resposta["dados"].get("agente") or {}
        except ErroConexao:
            canal.fechar()
            raise
        except socket.timeout:
            canal.fechar()
            raise ErroConexao("Tempo esgotado no handshake: ninguém clicou em 'Permitir' na máquina do agente, "
                              "ou o TLS está ligado só de um dos lados.") from None
        except (ErroProtocolo, MensagemMalformada, OSError, KeyError) as exc:
            canal.fechar()
            raise ErroConexao(f"Conexão perdida durante o handshake: {exc}") from None

        sock.settimeout(None)
        self.canal = canal
        self.conectada = True
        self._ultimo_recebido = time.monotonic()
        threading.Thread(target=self._ler, name=f"leitor-{self.host}", daemon=True).start()
        threading.Thread(target=self._manter_viva, name=f"keepalive-{self.host}", daemon=True).start()
        self.log.info("CONECTADO a %s | TLS=%s | certificado=%s | agente=%s",
                      self.rotulo, self.versao_tls or "não", self.impressao, formatar_args(self.info_agente))

    # ============================================================= requisições
    def requisitar_async(self, acao: str, args: Optional[Dict[str, Any]] = None,
                         ao_responder: Callback = None, ao_parcial: Callback = None) -> str:
        """Envia um comando e retorna imediatamente o id. Callbacks rodam na thread leitora."""
        if not self.conectada or self.canal is None:
            raise ErroConexao("não conectado")
        msg = comando(acao, args)
        with self._lock:
            self._pendentes[msg["id"]] = _Pendente(acao, ao_responder, ao_parcial)
        self.log.info("ENVIO -> %s | acao=%s | id=%s | args=%s", self.rotulo, acao, msg["id"][:8],
                      formatar_args(args or {}))
        try:
            self.canal.enviar(msg)
        except (OSError, ErroProtocolo) as exc:
            with self._lock:
                self._pendentes.pop(msg["id"], None)
            self._desconectado(f"erro ao enviar: {exc}")
            raise ErroConexao(f"conexão perdida: {exc}") from None
        return msg["id"]

    def requisitar(self, acao: str, args: Optional[Dict[str, Any]] = None, timeout: float = 60.0,
                   ao_parcial: Callback = None) -> Dict[str, Any]:
        """Envia e ESPERA a resposta (timeout por inatividade). Não use na thread da interface."""
        pronto = threading.Event()
        caixa: Dict[str, Any] = {}

        def ao_responder(resposta: Dict[str, Any]) -> None:
            caixa["r"] = resposta
            pronto.set()

        id_ = self.requisitar_async(acao, args, ao_responder, ao_parcial)
        while not pronto.wait(0.25):
            with self._lock:
                pendente = self._pendentes.get(id_)
            if pendente is None:
                continue  # resposta chegando
            if timeout and time.monotonic() - pendente.ultimo > timeout:
                with self._lock:
                    self._pendentes.pop(id_, None)
                raise ErroAcao("TIMEOUT", f"sem resposta do agente para {acao} em {timeout:.0f} s")
        resposta = caixa["r"]
        if resposta.get("status") == "erro":
            erro = resposta.get("erro") or {}
            raise ErroAcao(erro.get("codigo", "ERRO"), erro.get("mensagem", "erro no agente"))
        return resposta.get("dados") or {}

    def assinar(self, acao_evento: str, funcao: Callable[[Dict[str, Any]], None]) -> None:
        with self._lock:
            self._assinantes.setdefault(acao_evento, []).append(funcao)

    # ======================================================== thread leitora
    def _ler(self) -> None:
        motivo = "conexão encerrada"
        try:
            while True:
                try:
                    msg = self.canal.receber()
                except MensagemMalformada as exc:
                    self.log.warning("mensagem malformada vinda de %s: %s", self.rotulo, exc)
                    continue
                self._ultimo_recebido = time.monotonic()
                if msg["tipo"] == "resposta":
                    self._tratar_resposta(msg)
                elif msg["tipo"] == "evento":
                    self._tratar_evento(msg)
        except ConexaoEncerrada:
            motivo = "o agente fechou a conexão"
        except (ErroProtocolo, OSError) as exc:
            motivo = f"erro de rede: {exc}"
        finally:
            self._desconectado(self.motivo_desconexao or motivo)

    def _tratar_resposta(self, msg: Dict[str, Any]) -> None:
        parcial = bool(msg.get("parcial"))
        with self._lock:
            pendente = self._pendentes.get(msg["id"])
            if pendente is not None and not parcial:
                del self._pendentes[msg["id"]]
            elif pendente is not None:
                pendente.ultimo = time.monotonic()
        if pendente is None:
            if msg.get("status") == "erro":
                erro = msg.get("erro") or {}
                self.log.warning("ERRO avulso de %s: %s: %s", self.rotulo, erro.get("codigo"), erro.get("mensagem"))
            return
        if parcial:
            if pendente.ao_parcial:
                try:
                    pendente.ao_parcial(msg.get("dados") or {})
                except Exception:
                    self.log.exception("falha tratando resposta parcial de %s", pendente.acao)
            return
        if msg["status"] == "erro":
            erro = msg.get("erro") or {}
            self.log.warning("RESPOSTA <- %s | acao=%s | id=%s | ERRO %s: %s", self.rotulo, pendente.acao,
                             msg["id"][:8], erro.get("codigo"), erro.get("mensagem"))
        else:
            self.log.info("RESPOSTA <- %s | acao=%s | id=%s | ok", self.rotulo, pendente.acao, msg["id"][:8])
        if pendente.ao_responder:
            try:
                pendente.ao_responder(msg)
            except Exception:
                self.log.exception("falha tratando resposta de %s", pendente.acao)

    def _tratar_evento(self, msg: Dict[str, Any]) -> None:
        acao = msg["acao"]
        if acao == "ENCERRANDO":
            motivo = msg["args"].get("motivo", "?")
            self.motivo_desconexao = f"o agente foi encerrado na máquina remota ({motivo})"
            self.log.warning("EVENTO <- %s | ENCERRANDO: %s", self.rotulo, motivo)
        with self._lock:
            assinantes = list(self._assinantes.get(acao, []))
        for funcao in assinantes:
            try:
                funcao(msg)
            except Exception:
                self.log.exception("falha tratando evento %s", acao)

    # ================================================================ keepalive
    def _manter_viva(self) -> None:
        while not self._parar.wait(self.INTERVALO_PING):
            if not self.conectada:
                return
            if time.monotonic() - self._ultimo_recebido > self.LIMITE_SILENCIO:
                self.motivo_desconexao = "o agente parou de responder (timeout do keepalive)"
                self.log.warning("%s: %s", self.rotulo, self.motivo_desconexao)
                if self.canal:
                    self.canal.fechar()
                return
            try:
                self.requisitar_async("PING")
            except ErroConexao:
                return

    # ============================================================ encerramento
    def _desconectado(self, motivo: str) -> None:
        with self._lock:
            if self._encerrada:
                return
            self._encerrada = True
            self.conectada = False
            pendentes = list(self._pendentes.values())
            self._pendentes.clear()
        self._parar.set()
        if self.canal:
            self.canal.fechar()
        self.log.warning("DESCONECTADO de %s: %s", self.rotulo, motivo)
        for p in pendentes:
            if p.ao_responder:
                try:
                    p.ao_responder({"tipo": "resposta", "acao": p.acao, "status": "erro",
                                    "erro": {"codigo": "DESCONECTADO", "mensagem": motivo}})
                except Exception:
                    pass
        if self.ao_desconectar:
            try:
                self.ao_desconectar(motivo)
            except Exception:
                self.log.exception("falha no aviso de desconexão")

    def fechar(self) -> None:
        """Encerra a sessão educadamente (DESCONECTAR) e fecha o socket."""
        if not self.conectada or self.canal is None:
            return
        self.motivo_desconexao = "desconectado pelo operador"
        try:
            self.log.info("ENVIO -> %s | acao=DESCONECTAR", self.rotulo)
            self.canal.enviar(comando("DESCONECTAR"))
            time.sleep(0.05)
        except (OSError, ErroProtocolo):
            pass
        self._desconectado(self.motivo_desconexao)
