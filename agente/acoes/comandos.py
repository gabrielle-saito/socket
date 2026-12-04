"""RF2 — execução remota de comandos de shell.

Conceitos de SO: criação de processo filho (fork/exec no Linux, CreateProcess no
Windows), redirecionamento da saída por PIPES, código de saída, timeout e
encerramento da árvore de processos.

Cada sessão guarda seu próprio diretório de trabalho: ``cd`` é tratado aqui (um
processo filho não consegue mudar o diretório do processo pai).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

from comum.protocolo import ErroAcao

from ._args import arg_bool, arg_int, arg_str
from .sistema import matar_arvore

LIMITE_SAIDA = 1024 * 1024  # 1 MiB de stdout e de stderr por comando
_RE_CD = re.compile(r"^\s*(?:cd|chdir)(?:\s+(?:/d\s+)?(?P<alvo>.*?)|(?P<pontos>\.\.?))?\s*$", re.IGNORECASE)
_RE_UNIDADE = re.compile(r"^\s*(?P<letra>[A-Za-z]):\s*$")


def _decodificar(dados: bytes) -> str:
    """Saída de processos é bytes; tenta UTF-8 e cai para a página de código do console."""
    if not dados:
        return ""
    try:
        return dados.decode("utf-8")
    except UnicodeDecodeError:
        pass
    if sys.platform == "win32":
        try:
            return dados.decode("oem")  # página de código OEM do console (ex.: cp850)
        except (LookupError, UnicodeDecodeError):
            pass
    return dados.decode("latin-1", errors="replace")


def _tratar_cd(sessao, cmd: str) -> Optional[Dict[str, Any]]:
    """Interpreta 'cd <pasta>' (e 'D:' no Windows) mudando o diretório DA SESSÃO."""
    if any(c in cmd for c in "&|;<>"):
        return None  # comando composto: deixa o shell resolver
    alvo = None
    if sys.platform == "win32":
        m_unidade = _RE_UNIDADE.match(cmd)
        if m_unidade:
            alvo = m_unidade.group("letra").upper() + ":\\"
    if alvo is None:
        m = _RE_CD.match(cmd)
        if not m:
            return None
        alvo = (m.group("alvo") or m.group("pontos") or "").strip().strip('"').strip("'")
        if not alvo:
            if sys.platform == "win32":  # no Windows, 'cd' sozinho mostra a pasta atual
                return {"stdout": sessao.cwd + "\n", "stderr": "", "codigo": 0}
            alvo = str(Path.home())
    novo = Path(os.path.expandvars(os.path.expanduser(alvo)))
    if not novo.is_absolute():
        novo = Path(sessao.cwd) / novo
    novo = Path(os.path.abspath(novo))
    if not novo.is_dir():
        return {"stdout": "", "stderr": f"cd: diretório não encontrado: {alvo}\n", "codigo": 1}
    sessao.cwd = str(novo)
    return {"stdout": "", "stderr": "", "codigo": 0}


def executar(req) -> Dict[str, Any]:
    sessao = req.sessao
    cmd = arg_str(req.args, "cmd", max_len=8192).strip()
    if not cmd:
        raise ErroAcao("ARGUMENTO_INVALIDO", "comando vazio")
    timeout = arg_int(req.args, "timeout", 60, minimo=1, maximo=3600, ajustar=True)
    aguardar = arg_bool(req.args, "aguardar", True)
    inicio = time.monotonic()

    resultado_cd = _tratar_cd(sessao, cmd)
    if resultado_cd is not None:
        resultado_cd.update({"cwd": sessao.cwd, "duracao": round(time.monotonic() - inicio, 3),
                             "expirou": False})
        return resultado_cd

    if not aguardar:
        # Abre um programa (ex.: notepad) sem esperar e sem capturar a saída.
        try:
            proc = subprocess.Popen(cmd, shell=True, cwd=sessao.cwd, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            raise ErroAcao("EXECUCAO_FALHOU", str(exc)) from None
        return {"stdout": f"Processo iniciado sem aguardar (PID {proc.pid}).\n", "stderr": "",
                "codigo": None, "pid": proc.pid, "cwd": sessao.cwd, "expirou": False,
                "duracao": round(time.monotonic() - inicio, 3)}

    try:
        # shell=True: cmd.exe no Windows, /bin/sh no Linux.
        proc = subprocess.Popen(cmd, shell=True, cwd=sessao.cwd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        raise ErroAcao("EXECUCAO_FALHOU", str(exc)) from None

    sessao.registrar_processo(proc)
    expirou = False
    try:
        try:
            saida, erro = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            expirou = True
            matar_arvore(proc.pid)
            try:
                saida, erro = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                # Um neto (ex.: programa aberto com 'start') herdou o pipe e o mantém aberto.
                saida, erro = b"", b"(saida descartada: um processo filho manteve o pipe aberto)"
    finally:
        sessao.remover_processo(proc)

    truncado = len(saida) > LIMITE_SAIDA or len(erro) > LIMITE_SAIDA
    return {
        "stdout": _decodificar(saida[:LIMITE_SAIDA]),
        "stderr": _decodificar(erro[:LIMITE_SAIDA]),
        "codigo": None if expirou else proc.returncode,
        "expirou": expirou,
        "truncado": truncado,
        "pid": proc.pid,
        "cwd": sessao.cwd,
        "duracao": round(time.monotonic() - inicio, 3),
    }
