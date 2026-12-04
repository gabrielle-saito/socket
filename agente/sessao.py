"""Sessão autenticada entre o agente e UM controlador.

Arquitetura de threads de uma sessão:

    thread leitora ──recebe──> despacha ──┬─> faixa "geral"    (4 threads: EXEC, LS, GET, SYSINFO...)
     (esta classe)                        ├─> faixa "entrada"  (1 thread: mouse/teclado em ordem)
                                          ├─> faixa "arquivos" (1 thread: blocos de upload em ordem)
                                          └─> imediato         (PING, iniciar/parar tela)
    thread vigia: derruba a sessão se o controlador ficar mudo (sem PING) por muito tempo
    thread transmissora de tela (opcional, RF10)

Todas as threads enviam pelo mesmo ``Canal``, cujo lock impede que duas
mensagens se misturem no fluxo TCP.
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from comum.protocolo import (Canal, ConexaoEncerrada, ErroAcao, ErroProtocolo, MensagemMalformada,
                             evento, resposta_erro, resposta_ok)
from comum.registro import formatar_args
from comum.util import FilaDeTrabalho

from agente.acoes import ACOES, COLAPSAVEIS, resumo_para_indicador
from agente.acoes import arquivos as _arquivos
from agente.acoes import entrada as _entrada
from agente.acoes.sistema import matar_arvore


class Requisicao:
    """Um comando recebido, entregue à função que o executa."""

    def __init__(self, sessao: "Sessao", msg: Dict[str, Any]):
        self.sessao = sessao
        self.msg = msg
        self.id: str = msg["id"]
        self.acao: str = msg["acao"]
        self.args: Dict[str, Any] = msg.get("args") or {}

    def parcial(self, dados: Dict[str, Any]) -> None:
        """Envia uma resposta parcial (ex.: um bloco de arquivo do GET)."""
        self.sessao.enviar(resposta_ok(self.id, self.acao, dados, parcial=True))


class Sessao:
    LIMITE_OCIOSO = 90.0        # segundos sem nenhuma mensagem do controlador
    LIMITE_MALFORMADAS = 50

    def __init__(self, canal: Canal, endereco, controlador: str, indicador, log: logging.Logger):
        self.canal = canal
        self.endereco = endereco
        self.origem = f"{endereco[0]}:{endereco[1]}"
        self.controlador = controlador
        self.indicador = indicador
        self.log = log
        self.ativa = True
        self.motivo: Optional[str] = None
        self.lock = threading.RLock()
        self.cwd = str(Path.home())
        self.transferencias: Dict[str, Any] = {}
        self.transmissor = None
        self._processos: set = set()
        self._ultimo_contato = time.monotonic()
        self._malformadas = 0
        self._faixas = {
            "geral": FilaDeTrabalho("geral", 4),
            "entrada": FilaDeTrabalho("entrada", 1),
            "arquivos": FilaDeTrabalho("arquivos", 1),
        }

    # ------------------------------------------------------------------ envio
    def enviar(self, mensagem: Dict[str, Any]) -> None:
        if not self.ativa:
            raise ConexaoEncerrada("sessão encerrada")
        self.canal.enviar(mensagem)

    def _responder_erro(self, id_: str, acao: str, codigo: str, mensagem: str) -> None:
        try:
            self.canal.enviar(resposta_erro(id_, acao, codigo, mensagem))
        except (OSError, ErroProtocolo, ValueError):
            pass

    # -------------------------------------------------------- processos filhos
    def registrar_processo(self, proc) -> None:
        with self.lock:
            self._processos.add(proc)

    def remover_processo(self, proc) -> None:
        with self.lock:
            self._processos.discard(proc)

    # ------------------------------------------------------------ laço leitor
    def executar(self) -> str:
        threading.Thread(target=self._vigiar, name="vigia-sessao", daemon=True).start()
        motivo = "conexão encerrada"
        try:
            while self.ativa:
                try:
                    msg = self.canal.receber()
                except MensagemMalformada as exc:
                    self._malformadas += 1
                    self.log.warning("origem=%s | mensagem malformada descartada: %s", self.origem, exc)
                    self._responder_erro(exc.id_requisicao or "desconhecido", "?", "MENSAGEM_MALFORMADA", str(exc))
                    if self._malformadas > self.LIMITE_MALFORMADAS:
                        motivo = "excesso de mensagens malformadas"
                        break
                    continue
                self._ultimo_contato = time.monotonic()
                if msg["tipo"] != "comando":
                    self.log.warning("origem=%s | mensagem do tipo '%s' ignorada", self.origem, msg["tipo"])
                    continue
                if msg["acao"] == "DESCONECTAR":
                    self.log.info("origem=%s | acao=DESCONECTAR", self.origem)
                    try:
                        self.canal.enviar(resposta_ok(msg["id"], "DESCONECTAR", {"ate_logo": True}))
                    except (OSError, ErroProtocolo):
                        pass
                    motivo = "o controlador desconectou"
                    break
                self._despachar(msg)
        except ConexaoEncerrada:
            motivo = self.motivo or "o controlador fechou a conexão"
        except ErroProtocolo as exc:
            motivo = f"erro de protocolo: {exc}"
        except OSError as exc:
            motivo = self.motivo or f"erro de rede: {exc}"
        finally:
            self.encerrar(motivo)
        return self.motivo or motivo

    def _despachar(self, msg: Dict[str, Any]) -> None:
        acao, args = msg["acao"], msg.get("args") or {}
        # Registro obrigatório: TODO comando recebido vai para o log, com hora e origem.
        self.log.info("origem=%s | acao=%s | id=%s | args=%s", self.origem, acao, msg["id"][:8], formatar_args(args))
        resumo = resumo_para_indicador(acao, args)
        if resumo:
            self.indicador.registrar_comando(resumo, acao if acao in COLAPSAVEIS else None)

        entrada = ACOES.get(acao)
        if entrada is None:
            self._responder_erro(msg["id"], acao, "ACAO_DESCONHECIDA", f"ação não suportada: {acao}")
            return
        funcao, faixa = entrada
        req = Requisicao(self, msg)
        if faixa == "imediato":
            self._executar(funcao, req)
        else:
            self._faixas[faixa].enviar(self._executar, funcao, req)

    def _executar(self, funcao, req: Requisicao) -> None:
        if not self.ativa:
            return
        try:
            dados = funcao(req)
        except ErroAcao as exc:
            self.log.warning("origem=%s | acao=%s | id=%s | ERRO %s: %s",
                             self.origem, req.acao, req.id[:8], exc.codigo, exc.mensagem)
            self._responder_erro(req.id, req.acao, exc.codigo, exc.mensagem)
            return
        except ConexaoEncerrada:
            return
        except Exception as exc:  # robustez: nenhum comando derruba o agente
            if not self.ativa:
                return
            self.log.exception("origem=%s | acao=%s | falha interna", self.origem, req.acao)
            self._responder_erro(req.id, req.acao, "ERRO_INTERNO", f"{exc.__class__.__name__}: {exc}")
            return
        try:
            self.enviar(resposta_ok(req.id, req.acao, dados))
        except (OSError, ErroProtocolo, ValueError) as exc:
            if self.ativa:
                self.log.warning("falha ao enviar resposta de %s: %s", req.acao, exc)

    # ------------------------------------------------------------------ vigia
    def _vigiar(self) -> None:
        while self.ativa:
            time.sleep(2.0)
            if time.monotonic() - self._ultimo_contato > self.LIMITE_OCIOSO:
                self.log.warning("origem=%s | sem mensagens há %.0f s: encerrando sessão",
                                 self.origem, self.LIMITE_OCIOSO)
                self.encerrar("controlador parou de responder (timeout)")
                return

    # ----------------------------------------------------------- encerramento
    def encerrar(self, motivo: str, avisar_controlador: bool = False) -> None:
        """Encerra a sessão de forma limpa (idempotente; pode ser chamada de qualquer thread)."""
        with self.lock:
            if not self.ativa:
                return
            self.ativa = False
            self.motivo = motivo
            transmissor, self.transmissor = self.transmissor, None
            processos = list(self._processos)
        if avisar_controlador:
            try:
                self.canal.enviar(evento("ENCERRANDO", {"motivo": motivo}))
                time.sleep(0.25)  # dá tempo do aviso chegar antes de fechar o socket
            except (OSError, ErroProtocolo, ValueError):
                pass
        if transmissor:
            transmissor.parar()
            self.indicador.transmissao_tela(False)
        for faixa in self._faixas.values():
            faixa.encerrar()
        for proc in processos:  # comandos ainda em execução morrem com a sessão
            matar_arvore(proc.pid, espera=1.0)
        _arquivos.limpar_transferencias(self)
        _entrada.liberar_tudo()
        self.canal.fechar()
