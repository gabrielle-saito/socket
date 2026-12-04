"""Servidor TCP do agente: escuta, faz TLS, autentica, pede consentimento e cria a sessão.

Handshake (detalhado em docs/PROTOCOLO.md):

    controlador                                agente
        |  ---------- conexão TCP ---------->    |
        |  <========= handshake TLS =========>   |
        |  <-- evento HELLO {desafio_a} -------  |
        |  --- comando AUTH {desafio_c, prova} ->|  confere HMAC
        |                                        |  pede consentimento na tela
        |  <-- resposta AUTH {prova do agente} - |
        |          (sessão autenticada)          |

Regras: um controlador por vez; quem erra a senha repetidamente é bloqueado
por alguns minutos; nenhum comando é aceito antes do AUTH.
"""
from __future__ import annotations

import logging
import os
import platform
import socket
import ssl
import threading
import time
from typing import Dict, List, Optional

from comum.protocolo import (VERSAO_PROTOCOLO, Canal, ErroProtocolo, MensagemMalformada, evento,
                             resposta_erro, resposta_ok)
from comum.seguranca import calcular_prova, novo_desafio, provas_iguais
from comum.util import configurar_socket, usuario_atual

from agente.sessao import Sessao


class ServidorAgente:
    TEMPO_HANDSHAKE = 20.0
    TEMPO_CONSENTIMENTO = 60
    MAX_HANDSHAKES = 8
    JANELA_FALHAS = 300.0
    MAX_FALHAS = 5

    def __init__(self, *, host: str, porta: int, senha: str, contexto_tls: Optional[ssl.SSLContext],
                 impressao: str, indicador, log: logging.Logger, exigir_consentimento: bool = True):
        self.host = host
        self.porta = porta
        self.senha = senha
        self.contexto_tls = contexto_tls
        self.impressao = impressao
        self.indicador = indicador
        self.log = log
        self.exigir_consentimento = exigir_consentimento
        self._sock: Optional[socket.socket] = None
        self._sessao: Optional[Sessao] = None
        self._lock = threading.Lock()
        self._parar = threading.Event()
        self._falhas: Dict[str, List[float]] = {}
        self._handshakes = threading.BoundedSemaphore(self.MAX_HANDSHAKES)

    # ------------------------------------------------------------- ciclo de vida
    def iniciar(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):   # Windows: ninguém "sequestra" a porta
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((self.host, self.porta))
            s.listen(5)
        except OSError:
            s.close()
            raise
        s.settimeout(1.0)
        self._sock = s
        self.porta = s.getsockname()[1]
        threading.Thread(target=self._aceitar, name="aceitador", daemon=True).start()
        self.log.info("Agente ESCUTANDO em %s:%s | TLS=%s | confirmação por conexão=%s",
                      self.host, self.porta, "sim" if self.contexto_tls else "NÃO", self.exigir_consentimento)

    def parar(self, motivo: str = "agente encerrado") -> None:
        self._parar.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
        with self._lock:
            sessao = self._sessao
        if sessao:
            sessao.encerrar(motivo, avisar_controlador=True)

    @property
    def sessao_ativa(self) -> Optional[Sessao]:
        with self._lock:
            return self._sessao

    def info_agente(self) -> Dict[str, object]:
        return {"nome": socket.gethostname(), "so": f"{platform.system()} {platform.release()}",
                "plataforma": platform.platform(), "usuario": usuario_atual(), "pid": os.getpid(),
                "versao_protocolo": VERSAO_PROTOCOLO, "tls": self.contexto_tls is not None,
                "impressao": self.impressao, "separador": os.sep}

    # -------------------------------------------------------- força bruta
    def _bloqueado(self, ip: str) -> bool:
        agora = time.monotonic()
        with self._lock:
            recentes = [t for t in self._falhas.get(ip, []) if agora - t < self.JANELA_FALHAS]
            self._falhas[ip] = recentes
            return len(recentes) >= self.MAX_FALHAS

    def _registrar_falha(self, ip: str) -> None:
        with self._lock:
            self._falhas.setdefault(ip, []).append(time.monotonic())

    # ------------------------------------------------------------------ aceitar
    def _aceitar(self) -> None:
        while not self._parar.is_set():
            try:
                cliente, endereco = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._parar.is_set():
                    break
                time.sleep(0.2)
                continue
            if not self._handshakes.acquire(blocking=False):
                self.log.warning("CONEXAO de %s:%s recusada: handshakes pendentes demais", *endereco)
                cliente.close()
                continue
            threading.Thread(target=self._atender, args=(cliente, endereco),
                             name=f"conexao-{endereco[0]}", daemon=True).start()

    def _atender(self, cru: socket.socket, endereco) -> None:
        ip = endereco[0]
        origem = f"{endereco[0]}:{endereco[1]}"
        self.log.info("CONEXAO recebida de %s", origem)
        canal: Optional[Canal] = None
        sessao: Optional[Sessao] = None
        liberado = False
        try:
            cru.settimeout(self.TEMPO_HANDSHAKE)
            configurar_socket(cru)
            sock = self.contexto_tls.wrap_socket(cru, server_side=True) if self.contexto_tls else cru
            canal = Canal(sock)

            if self._bloqueado(ip):
                self.log.warning("CONEXAO de %s recusada: IP bloqueado por excesso de senhas erradas", origem)
                canal.enviar(resposta_erro("hello", "HELLO", "BLOQUEADO",
                                           "Muitas tentativas com senha errada. Aguarde alguns minutos."))
                return
            if self.sessao_ativa is not None:
                self.log.warning("CONEXAO de %s recusada: já existe um controlador conectado", origem)
                canal.enviar(resposta_erro("hello", "HELLO", "OCUPADO",
                                           "O agente já está sendo controlado por outro controlador."))
                return

            desafio_a = novo_desafio()
            canal.enviar(evento("HELLO", {"versao": VERSAO_PROTOCOLO, "agente": socket.gethostname(),
                                          "desafio": desafio_a, "tls": self.contexto_tls is not None}))
            msg = canal.receber()
            if msg["tipo"] != "comando" or msg["acao"] != "AUTH":
                self.log.warning("CONEXAO de %s: '%s' enviado antes da autenticação; conexão derrubada",
                                 origem, msg["acao"])
                canal.enviar(resposta_erro(msg["id"], msg["acao"], "NAO_AUTENTICADO",
                                           "Autentique-se (AUTH) antes de enviar comandos."))
                return

            args = msg["args"]
            desafio_c = str(args.get("desafio", ""))
            prova = str(args.get("prova", ""))
            nome_ctrl = str(args.get("controlador", "?"))[:64]
            esperado = calcular_prova(self.senha, "controlador", desafio_a, desafio_c, self.impressao)
            if len(desafio_c) < 32 or not provas_iguais(prova, esperado):
                self._registrar_falha(ip)
                self.log.warning("AUTENTICACAO FALHOU para %s (controlador '%s')", origem, nome_ctrl)
                self.indicador.registrar_evento(f"Conexão RECUSADA: senha errada vinda de {ip}")
                time.sleep(1.5)  # atrasa tentativas de força bruta
                canal.enviar(resposta_erro(msg["id"], "AUTH", "AUTENTICACAO_FALHOU", "Senha incorreta."))
                return
            self.log.info("AUTENTICACAO ok para %s (controlador '%s')", origem, nome_ctrl)

            if self.exigir_consentimento:
                self.indicador.registrar_evento(f"Pedido de controle de {nome_ctrl} ({ip}) — aguardando resposta")
                if not self.indicador.pedir_consentimento(origem, nome_ctrl, self.TEMPO_CONSENTIMENTO):
                    self.log.warning("CONSENTIMENTO NEGADO pelo usuário local para %s", origem)
                    canal.enviar(resposta_erro(msg["id"], "AUTH", "CONSENTIMENTO_NEGADO",
                                               "O usuário da máquina do agente recusou a conexão."))
                    return
                self.log.info("CONSENTIMENTO concedido pelo usuário local para %s", origem)

            with self._lock:
                if self._sessao is not None:
                    canal.enviar(resposta_erro(msg["id"], "AUTH", "OCUPADO",
                                               "O agente já está sendo controlado por outro controlador."))
                    return
                sessao = Sessao(canal, endereco, nome_ctrl, self.indicador, self.log)
                self._sessao = sessao
            self._handshakes.release()
            liberado = True

            prova_agente = calcular_prova(self.senha, "agente", desafio_a, desafio_c, self.impressao)
            sock.settimeout(None)
            canal.enviar(resposta_ok(msg["id"], "AUTH", {"prova": prova_agente, "agente": self.info_agente()}))
            self.log.info("SESSAO INICIADA com %s (controlador '%s')", origem, nome_ctrl)
            self.indicador.conectado(origem, nome_ctrl)

            motivo = sessao.executar()

            self.log.info("SESSAO ENCERRADA com %s: %s", origem, motivo)
            self.indicador.desconectado(motivo)
        except (MensagemMalformada, ErroProtocolo, OSError) as exc:
            self.log.warning("CONEXAO de %s encerrada durante o handshake: %s", origem, exc)
        except Exception:
            self.log.exception("Falha inesperada atendendo %s", origem)
        finally:
            if sessao is not None:
                sessao.encerrar("conexão finalizada")
            with self._lock:
                if self._sessao is sessao and sessao is not None:
                    self._sessao = None
            if not liberado:
                self._handshakes.release()
            if canal is not None:
                canal.fechar()
            else:
                try:
                    cru.close()
                except OSError:
                    pass
