"""
Protocolo de aplicação usado pelos dois lados (agente e controlador).

ENQUADRAMENTO (framing) por prefixo de tamanho
----------------------------------------------

    +-----------------------------+------------------------------+
    | 4 bytes: tamanho N do corpo | N bytes: corpo JSON em UTF-8 |
    | (inteiro sem sinal,         |                              |
    |  big-endian = ordem de rede)|                              |
    +-----------------------------+------------------------------+

O TCP entrega um *fluxo de bytes*, não mensagens: um único recv() pode trazer
meia mensagem, ou duas mensagens "grudadas". Por isso o receptor sempre lê
exatamente 4 bytes (cabeçalho) e depois exatamente N bytes (corpo), juntando
quantos recv() forem necessários (ver ``receber_exato``).

ENVELOPE (todas as mensagens)
-----------------------------

    {"id": "<uuid>", "tipo": "comando|resposta|evento", "acao": "EXEC",
     "args": {...}, "timestamp": "2026-10-28T14:30:00.000Z"}

Respostas acrescentam ``status`` ("ok"|"erro"), ``dados`` (resultado),
``erro`` ({"codigo", "mensagem"}) e, em respostas fatiadas, ``parcial: true``.
A especificação completa está em docs/PROTOCOLO.md.
"""
from __future__ import annotations

import base64
import binascii
import datetime as _dt
import json
import socket
import struct
import threading
import uuid
from typing import Any, Dict, Optional

VERSAO_PROTOCOLO = 1
PORTA_PADRAO = 5000
TAMANHO_MAXIMO = 32 * 1024 * 1024   # maior corpo aceito (32 MiB); acima disso a conexão é derrubada
TAMANHO_BLOCO = 256 * 1024          # tamanho dos blocos de arquivo (antes do base64)
TIPOS = ("comando", "resposta", "evento")
_CABECALHO = struct.Struct("!I")    # "!" = ordem de rede (big-endian), "I" = uint32


# --------------------------------------------------------------------------- #
# Exceções
# --------------------------------------------------------------------------- #
class ErroProtocolo(Exception):
    """Falha irrecuperável no fluxo (ex.: tamanho absurdo): a conexão deve ser fechada."""


class ConexaoEncerrada(ErroProtocolo):
    """O outro lado fechou a conexão (recv devolveu 0 bytes)."""


class MensagemMalformada(Exception):
    """O quadro chegou completo, mas o corpo não é um envelope válido.

    Como o enquadramento continua íntegro (sabemos onde a próxima mensagem
    começa), a conexão pode seguir: o receptor responde com erro e continua.
    """

    def __init__(self, mensagem: str, id_requisicao: Optional[str] = None):
        super().__init__(mensagem)
        self.id_requisicao = id_requisicao


class ErroAcao(Exception):
    """Erro de aplicação com código padronizado; vira uma resposta com status "erro"."""

    def __init__(self, codigo: str, mensagem: str):
        super().__init__(f"{codigo}: {mensagem}")
        self.codigo = codigo
        self.mensagem = mensagem


# --------------------------------------------------------------------------- #
# Utilidades
# --------------------------------------------------------------------------- #
def agora_iso() -> str:
    """Data/hora atual em UTC no formato ISO-8601 (ex.: 2026-10-28T14:30:00.123Z)."""
    agora = _dt.datetime.now(_dt.timezone.utc)
    return agora.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def novo_id() -> str:
    return str(uuid.uuid4())


def b64(dados: bytes) -> str:
    """Bytes -> texto base64 (para levar binário dentro do JSON)."""
    return base64.b64encode(dados).decode("ascii")


def de_b64(texto: Any) -> bytes:
    try:
        return base64.b64decode(texto, validate=True)
    except (binascii.Error, ValueError, TypeError) as exc:
        raise ErroAcao("ARGUMENTO_INVALIDO", f"base64 inválido: {exc}") from None


# --------------------------------------------------------------------------- #
# Construtores de mensagens
# --------------------------------------------------------------------------- #
def comando(acao: str, args: Optional[Dict[str, Any]] = None, id_: Optional[str] = None) -> Dict[str, Any]:
    return {"id": id_ or novo_id(), "tipo": "comando", "acao": acao,
            "args": args or {}, "timestamp": agora_iso()}


def evento(acao: str, args: Optional[Dict[str, Any]] = None, id_: Optional[str] = None) -> Dict[str, Any]:
    return {"id": id_ or novo_id(), "tipo": "evento", "acao": acao,
            "args": args or {}, "timestamp": agora_iso()}


def resposta_ok(id_req: str, acao: str, dados: Optional[Dict[str, Any]] = None,
                parcial: bool = False) -> Dict[str, Any]:
    msg = {"id": id_req, "tipo": "resposta", "acao": acao, "status": "ok",
           "dados": dados or {}, "timestamp": agora_iso()}
    if parcial:
        msg["parcial"] = True
    return msg


def resposta_erro(id_req: str, acao: str, codigo: str, mensagem: str) -> Dict[str, Any]:
    return {"id": id_req, "tipo": "resposta", "acao": acao, "status": "erro",
            "erro": {"codigo": codigo, "mensagem": mensagem}, "timestamp": agora_iso()}


# --------------------------------------------------------------------------- #
# Codificação / decodificação
# --------------------------------------------------------------------------- #
def codificar(mensagem: Dict[str, Any]) -> bytes:
    """Serializa o envelope em JSON UTF-8 e acrescenta o cabeçalho de 4 bytes."""
    corpo = json.dumps(mensagem, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(corpo) > TAMANHO_MAXIMO:
        raise ValueError(f"mensagem de {len(corpo)} bytes excede o limite de {TAMANHO_MAXIMO} bytes")
    return _CABECALHO.pack(len(corpo)) + corpo


def validar_envelope(msg: Any) -> Dict[str, Any]:
    """Confere os campos obrigatórios; lança MensagemMalformada se algo estiver errado."""
    if not isinstance(msg, dict):
        raise MensagemMalformada("o corpo deve ser um objeto JSON")
    id_ = msg.get("id")
    if not isinstance(id_, str) or not id_ or len(id_) > 128:
        raise MensagemMalformada("campo 'id' ausente ou inválido")
    if msg.get("tipo") not in TIPOS:
        raise MensagemMalformada("campo 'tipo' deve ser comando, resposta ou evento", id_)
    acao = msg.get("acao")
    if not isinstance(acao, str) or not acao or len(acao) > 64:
        raise MensagemMalformada("campo 'acao' ausente ou inválido", id_)
    if msg["tipo"] == "resposta":
        if msg.get("status") not in ("ok", "erro"):
            raise MensagemMalformada("resposta sem 'status' válido", id_)
        if not isinstance(msg.setdefault("dados", {}), dict):
            raise MensagemMalformada("campo 'dados' deve ser um objeto", id_)
    else:
        if not isinstance(msg.setdefault("args", {}), dict):
            raise MensagemMalformada("campo 'args' deve ser um objeto", id_)
    return msg


def decodificar_corpo(corpo: bytes) -> Dict[str, Any]:
    try:
        msg = json.loads(corpo.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MensagemMalformada(f"corpo não é JSON UTF-8 válido ({exc})") from None
    return validar_envelope(msg)


def receber_exato(sock: socket.socket, n: int) -> bytearray:
    """Lê exatamente n bytes, acumulando quantos recv() forem necessários."""
    buffer = bytearray(n)
    vista = memoryview(buffer)
    lidos = 0
    while lidos < n:
        k = sock.recv_into(vista[lidos:], min(n - lidos, 1 << 20))
        if k == 0:
            if lidos == 0 and n == _CABECALHO.size:
                raise ConexaoEncerrada("conexão fechada pelo outro lado")
            raise ConexaoEncerrada(f"conexão fechada no meio de uma mensagem ({lidos}/{n} bytes)")
        lidos += k
    return buffer


def receber_mensagem(sock: socket.socket) -> Dict[str, Any]:
    """Lê um quadro completo do socket e devolve o envelope já validado."""
    (tamanho,) = _CABECALHO.unpack(receber_exato(sock, _CABECALHO.size))
    if tamanho > TAMANHO_MAXIMO:
        # Não dá para "pular" com segurança: o fluxo perdeu o sincronismo.
        raise ErroProtocolo(f"cabeçalho anuncia {tamanho} bytes (máximo {TAMANHO_MAXIMO}); conexão abortada")
    return decodificar_corpo(receber_exato(sock, tamanho))


class Canal:
    """Envolve um socket (TCP puro ou TLS) com envio serializado por lock.

    Várias threads podem enviar ao mesmo tempo (respostas, quadros de tela,
    blocos de arquivo); o lock garante que os bytes de duas mensagens nunca se
    misturem no fluxo. Apenas UMA thread (a leitora) chama ``receber``.
    """

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self._lock_envio = threading.Lock()
        self._lock_fechar = threading.Lock()
        self.fechado = False

    def enviar(self, mensagem: Dict[str, Any]) -> None:
        dados = codificar(mensagem)
        with self._lock_envio:
            if self.fechado:
                raise ConexaoEncerrada("canal fechado")
            self.sock.sendall(dados)

    def receber(self) -> Dict[str, Any]:
        return receber_mensagem(self.sock)

    def fechar(self) -> None:
        with self._lock_fechar:
            if self.fechado:
                return
            self.fechado = True
        # shutdown() acorda uma thread bloqueada em recv(); close() libera o descritor.
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except (OSError, ValueError):
            pass
        try:
            self.sock.close()
        except OSError:
            pass
