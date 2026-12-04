"""RF4 (listar/navegar e atributos) e RF5 (transferência com verificação de integridade).

Conceitos de SO: diretórios, metadados (stat: tamanho, datas, modo/permissões,
inode, dono), descritores de arquivo, escrita em arquivo temporário +
fsync + renomeação atômica (os.replace).

Transferências:
* GET (download): o agente responde em blocos (respostas "parciais") e a
  resposta final traz o SHA-256 do arquivo inteiro.
* PUT → PUT_BLOCO* → PUT_FIM (upload): cada bloco traz seu offset; o agente só
  aceita blocos em sequência, grava num arquivo ".parcial" e, no fim, compara
  o SHA-256 informado pelo controlador. Se não bater, o arquivo é descartado.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import os
import stat
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

from comum.protocolo import TAMANHO_BLOCO, ErroAcao, b64, de_b64

from ._args import arg_bool, arg_int, arg_str

MAX_ENTRADAS = 5000


# --------------------------------------------------------------------------- #
# Auxiliares
# --------------------------------------------------------------------------- #
def _resolver(sessao, caminho: Optional[str]) -> Path:
    """Caminho absoluto: relativos partem do diretório de trabalho da sessão."""
    if not caminho:
        return Path(sessao.cwd)
    p = Path(os.path.expandvars(os.path.expanduser(caminho)))
    if not p.is_absolute():
        p = Path(sessao.cwd) / p
    return Path(os.path.abspath(p))


def _iso_local(ts: float) -> str:
    try:
        return _dt.datetime.fromtimestamp(ts).isoformat(sep=" ", timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return "?"


def _atributos_windows(st: os.stat_result) -> str:
    attrs = getattr(st, "st_file_attributes", 0) or 0
    letras = [("R", stat.FILE_ATTRIBUTE_READONLY), ("H", stat.FILE_ATTRIBUTE_HIDDEN),
              ("S", stat.FILE_ATTRIBUTE_SYSTEM), ("A", stat.FILE_ATTRIBUTE_ARCHIVE)] \
        if hasattr(stat, "FILE_ATTRIBUTE_READONLY") else []
    return "".join(letra if attrs & bit else "-" for letra, bit in letras)


def _oculto(nome: str, st: os.stat_result) -> bool:
    if nome.startswith("."):
        return True
    attrs = getattr(st, "st_file_attributes", 0) or 0
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0))


def _erro_os(exc: OSError, caminho: Any) -> ErroAcao:
    if isinstance(exc, FileNotFoundError):
        return ErroAcao("NAO_ENCONTRADO", f"não encontrado: {caminho}")
    if isinstance(exc, PermissionError):
        return ErroAcao("PERMISSAO_NEGADA", f"permissão negada: {caminho}")
    if isinstance(exc, NotADirectoryError):
        return ErroAcao("NAO_E_DIRETORIO", f"não é um diretório: {caminho}")
    if isinstance(exc, IsADirectoryError):
        return ErroAcao("E_DIRETORIO", f"é um diretório: {caminho}")
    if isinstance(exc, FileExistsError):
        return ErroAcao("JA_EXISTE", f"já existe: {caminho}")
    return ErroAcao("ERRO_ES", f"{exc.__class__.__name__}: {exc}")


def raizes() -> List[str]:
    if sys.platform == "win32":
        unidades = []
        try:
            unidades = [p.mountpoint for p in psutil.disk_partitions(all=False)]
        except Exception:
            pass
        return unidades or ["C:\\"]
    return ["/", str(Path.home())]


# --------------------------------------------------------------------------- #
# RF4 — listar e atributos
# --------------------------------------------------------------------------- #
def listar(req) -> Dict[str, Any]:
    p = _resolver(req.sessao, arg_str(req.args, "caminho", None))
    mostrar_ocultos = arg_bool(req.args, "ocultos", True)
    entradas = []
    truncado = False
    try:
        with os.scandir(p) as it:
            for e in it:
                if len(entradas) >= MAX_ENTRADAS:
                    truncado = True
                    break
                caminho = os.path.join(str(p), e.name)
                try:
                    st = e.stat(follow_symlinks=False)
                    eh_link = stat.S_ISLNK(st.st_mode)
                    eh_dir = e.is_dir()  # segue links: um link para pasta é navegável
                except OSError:
                    entradas.append({"nome": e.name, "caminho": caminho, "tipo": "desconhecido",
                                     "tamanho": None, "modificado": "?", "permissoes": "?", "oculto": False})
                    continue
                oculto = _oculto(e.name, st)
                if oculto and not mostrar_ocultos:
                    continue
                item = {
                    "nome": e.name,
                    "caminho": caminho,
                    "tipo": "diretorio" if eh_dir else ("link" if eh_link else "arquivo"),
                    "link": eh_link,
                    "tamanho": None if eh_dir else st.st_size,
                    "modificado": _iso_local(st.st_mtime),
                    "permissoes": stat.filemode(st.st_mode),
                    "oculto": oculto,
                }
                if sys.platform == "win32":
                    item["atributos"] = _atributos_windows(st)
                entradas.append(item)
    except OSError as exc:
        raise _erro_os(exc, p) from None
    entradas.sort(key=lambda d: (d["tipo"] != "diretorio", d["nome"].casefold()))
    return {"caminho": str(p), "pai": str(p.parent) if p.parent != p else None,
            "entradas": entradas, "truncado": truncado, "raizes": raizes(), "separador": os.sep}


def atributos(req) -> Dict[str, Any]:
    p = _resolver(req.sessao, arg_str(req.args, "caminho"))
    calcular_hash = arg_bool(req.args, "hash", False)
    try:
        st = os.stat(p, follow_symlinks=False)
    except OSError as exc:
        raise _erro_os(exc, p) from None
    eh_dir = p.is_dir()
    dados: Dict[str, Any] = {
        "caminho": str(p),
        "nome": p.name or str(p),
        "tipo": "diretorio" if eh_dir else ("link" if stat.S_ISLNK(st.st_mode) else "arquivo"),
        "tamanho": st.st_size,
        "permissoes": stat.filemode(st.st_mode),
        "modo_octal": oct(stat.S_IMODE(st.st_mode)),
        "modificado": _iso_local(st.st_mtime),
        "acessado": _iso_local(st.st_atime),
        "inode": st.st_ino,
        "dispositivo": st.st_dev,
        "links_rigidos": st.st_nlink,
    }
    nascimento = getattr(st, "st_birthtime", None)
    if nascimento is None and sys.platform == "win32":
        nascimento = st.st_ctime  # no Windows, st_ctime é a data de criação
    if nascimento is not None:
        dados["criado"] = _iso_local(nascimento)
    if sys.platform != "win32":
        dados["metadados_alterados"] = _iso_local(st.st_ctime)
        dados["uid"], dados["gid"] = st.st_uid, st.st_gid
        try:
            import grp
            import pwd
            dados["dono"] = pwd.getpwuid(st.st_uid).pw_name
            dados["grupo"] = grp.getgrgid(st.st_gid).gr_name
        except (ImportError, KeyError):
            pass
    else:
        dados["atributos"] = _atributos_windows(st)
    if calcular_hash and not eh_dir:
        h = hashlib.sha256()
        try:
            with open(p, "rb") as f:
                for bloco in iter(lambda: f.read(1 << 20), b""):
                    h.update(bloco)
        except OSError as exc:
            raise _erro_os(exc, p) from None
        dados["sha256"] = h.hexdigest()
    return dados


# --------------------------------------------------------------------------- #
# RF5 — download (GET)
# --------------------------------------------------------------------------- #
def baixar(req) -> Dict[str, Any]:
    p = _resolver(req.sessao, arg_str(req.args, "caminho"))
    if p.is_dir():
        raise ErroAcao("E_DIRETORIO", f"é um diretório (envie arquivos, não pastas): {p}")
    tamanho_bloco = arg_int(req.args, "bloco", TAMANHO_BLOCO, minimo=4096, maximo=4 * 1024 * 1024, ajustar=True)
    h = hashlib.sha256()
    total = 0
    seq = 0
    try:
        with open(p, "rb") as f:
            tamanho = os.fstat(f.fileno()).st_size
            req.parcial({"etapa": "inicio", "nome": p.name, "caminho": str(p), "tamanho": tamanho})
            while True:
                if not req.sessao.ativa:
                    raise ErroAcao("CANCELADO", "sessão encerrada durante o download")
                dados = f.read(tamanho_bloco)
                if not dados:
                    break
                h.update(dados)
                req.parcial({"etapa": "bloco", "seq": seq, "offset": total, "dados": b64(dados)})
                total += len(dados)
                seq += 1
    except OSError as exc:
        raise _erro_os(exc, p) from None
    return {"etapa": "fim", "caminho": str(p), "tamanho": total, "blocos": seq, "sha256": h.hexdigest()}


# --------------------------------------------------------------------------- #
# RF5 — upload (PUT, PUT_BLOCO, PUT_FIM, PUT_CANCELAR)
# --------------------------------------------------------------------------- #
class Transferencia:
    def __init__(self, id_: str, destino: Path, temporario: Path, arquivo, tamanho: int):
        self.id = id_
        self.destino = destino
        self.temporario = temporario
        self.arquivo = arquivo
        self.tamanho = tamanho
        self.recebido = 0
        self.hash = hashlib.sha256()

    def descartar(self) -> None:
        try:
            self.arquivo.close()
        except OSError:
            pass
        try:
            self.temporario.unlink()
        except OSError:
            pass


def _obter(sessao, args) -> Transferencia:
    tid = arg_str(args, "transferencia", max_len=64)
    with sessao.lock:
        t = sessao.transferencias.get(tid)
    if t is None:
        raise ErroAcao("TRANSFERENCIA_INVALIDA", f"transferência desconhecida: {tid}")
    return t


def envio_iniciar(req) -> Dict[str, Any]:
    sessao, args = req.sessao, req.args
    if args.get("caminho"):
        destino = _resolver(sessao, arg_str(args, "caminho"))
    else:
        diretorio = _resolver(sessao, arg_str(args, "diretorio"))
        nome = arg_str(args, "nome", max_len=255)
        if not nome or nome in (".", "..") or any(sep in nome for sep in ("/", "\\", "\0")):
            raise ErroAcao("ARGUMENTO_INVALIDO", f"nome de arquivo inválido: {nome!r}")
        destino = diretorio / nome
    tamanho = arg_int(args, "tamanho", minimo=0, maximo=1 << 40)
    sobrescrever = arg_bool(args, "sobrescrever", False)
    if destino.is_dir():
        raise ErroAcao("E_DIRETORIO", f"já existe uma pasta com esse nome: {destino}")
    if destino.exists() and not sobrescrever:
        raise ErroAcao("JA_EXISTE", f"o arquivo já existe: {destino}")
    if not destino.parent.is_dir():
        raise ErroAcao("NAO_ENCONTRADO", f"pasta de destino não existe: {destino.parent}")
    tid = uuid.uuid4().hex[:12]
    temporario = destino.with_name(f"{destino.name}.{tid}.parcial")
    try:
        arquivo = open(temporario, "xb")
    except OSError as exc:
        raise _erro_os(exc, temporario) from None
    with sessao.lock:
        sessao.transferencias[tid] = Transferencia(tid, destino, temporario, arquivo, tamanho)
    return {"transferencia": tid, "destino": str(destino), "temporario": str(temporario)}


def envio_bloco(req) -> Dict[str, Any]:
    t = _obter(req.sessao, req.args)
    offset = arg_int(req.args, "offset", minimo=0)
    if offset != t.recebido:
        raise ErroAcao("FORA_DE_ORDEM", f"esperado offset {t.recebido}, recebido {offset}")
    dados = de_b64(arg_str(req.args, "dados"))
    if t.recebido + len(dados) > t.tamanho:
        raise ErroAcao("ARGUMENTO_INVALIDO", "dados excedem o tamanho anunciado no PUT")
    try:
        t.arquivo.write(dados)
    except OSError as exc:
        raise _erro_os(exc, t.temporario) from None
    t.hash.update(dados)
    t.recebido += len(dados)
    return {"recebido": t.recebido}


def envio_finalizar(req) -> Dict[str, Any]:
    sessao = req.sessao
    t = _obter(sessao, req.args)
    esperado = arg_str(req.args, "sha256", max_len=64).lower()
    with sessao.lock:
        sessao.transferencias.pop(t.id, None)
    try:
        t.arquivo.flush()
        os.fsync(t.arquivo.fileno())  # força os dados do cache do SO para o disco
        t.arquivo.close()
    except OSError as exc:
        t.descartar()
        raise _erro_os(exc, t.temporario) from None
    if t.recebido != t.tamanho:
        t.descartar()
        raise ErroAcao("INTEGRIDADE", f"recebidos {t.recebido} de {t.tamanho} bytes; arquivo descartado")
    calculado = t.hash.hexdigest()
    if calculado != esperado:
        t.descartar()
        raise ErroAcao("INTEGRIDADE", f"SHA-256 não confere (esperado {esperado}, calculado {calculado}); "
                                      "arquivo descartado")
    try:
        os.replace(t.temporario, t.destino)  # renomeação atômica
    except OSError as exc:
        t.descartar()
        raise _erro_os(exc, t.destino) from None
    return {"caminho": str(t.destino), "tamanho": t.recebido, "sha256": calculado}


def envio_cancelar(req) -> Dict[str, Any]:
    sessao = req.sessao
    tid = arg_str(req.args, "transferencia", max_len=64)
    with sessao.lock:
        t = sessao.transferencias.pop(tid, None)
    if t:
        t.descartar()
    return {"cancelado": t is not None}


def limpar_transferencias(sessao) -> None:
    with sessao.lock:
        pendentes = list(sessao.transferencias.values())
        sessao.transferencias.clear()
    for t in pendentes:
        t.descartar()
