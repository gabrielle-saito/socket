"""RF3 (informações do sistema) e RF11 (lista de processos / encerrar por PID).

Conceitos de SO: chamadas de sistema expostas pelo psutil — /proc no Linux,
APIs Win32 / NtQuerySystemInformation no Windows.
"""
from __future__ import annotations

import datetime as _dt
import os
import platform
import socket
import sys
import time
from typing import Any, Dict, List

import psutil

from comum.protocolo import ErroAcao, agora_iso
from comum.util import listar_ips, usuario_atual

from ._args import arg_bool, arg_int


def ping(req) -> Dict[str, Any]:
    return {"pong": True, "hora": agora_iso()}


def _iso_local(ts: float) -> str:
    return _dt.datetime.fromtimestamp(ts).isoformat(sep=" ", timespec="seconds")


def _monitores() -> List[Dict[str, int]]:
    try:
        import mss
        from .tela import abrir_captura
        with abrir_captura(mss) as sct:
            return [{"indice": i, "left": m["left"], "top": m["top"],
                     "largura": m["width"], "altura": m["height"]}
                    for i, m in enumerate(sct.monitors) if i > 0]
    except Exception:
        return []


def _discos() -> List[Dict[str, Any]]:
    discos = []
    for part in psutil.disk_partitions(all=False):
        if sys.platform == "win32" and ("cdrom" in part.opts or not part.fstype):
            continue
        try:
            uso = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        discos.append({"dispositivo": part.device, "ponto_montagem": part.mountpoint,
                       "sistema_arquivos": part.fstype, "total": uso.total, "usado": uso.used,
                       "livre": uso.free, "percentual": uso.percent})
    return discos


def sysinfo(req) -> Dict[str, Any]:
    por_nucleo = psutil.cpu_percent(interval=0.5, percpu=True)
    uso_cpu = round(sum(por_nucleo) / len(por_nucleo), 1) if por_nucleo else 0.0
    try:
        freq = psutil.cpu_freq()
        freq_mhz = round(freq.current) if freq else None
    except Exception:
        freq_mhz = None
    mem = psutil.virtual_memory()
    swap = psutil.swap_memory()
    boot = psutil.boot_time()
    return {
        "hostname": socket.gethostname(),
        "usuario": usuario_atual(),
        "so": {
            "sistema": platform.system(),
            "release": platform.release(),
            "versao": platform.version(),
            "plataforma": platform.platform(),
            "arquitetura": platform.machine(),
        },
        "python": platform.python_version(),
        "cpu": {
            "modelo": platform.processor() or platform.machine(),
            "nucleos_fisicos": psutil.cpu_count(logical=False),
            "nucleos_logicos": psutil.cpu_count(logical=True),
            "uso_percentual": uso_cpu,
            "uso_por_nucleo": por_nucleo,
            "frequencia_mhz": freq_mhz,
        },
        "memoria": {"total": mem.total, "disponivel": mem.available, "usada": mem.total - mem.available,
                    "percentual": mem.percent},
        "swap": {"total": swap.total, "usada": swap.used, "percentual": swap.percent},
        "discos": _discos(),
        "inicializado_em": _iso_local(boot),
        "tempo_ligado_s": int(time.time() - boot),
        "rede": [{"ip": ip, "interface": nome} for ip, nome in listar_ips()],
        "telas": _monitores(),
        "total_processos": len(psutil.pids()),
        "agente_pid": os.getpid(),
    }


def processos(req) -> Dict[str, Any]:
    atributos = ["pid", "name", "username", "memory_info", "status", "create_time"]
    lista = list(psutil.process_iter(atributos))
    # cpu_percent precisa de duas amostras: a primeira só "zera" o contador.
    for p in lista:
        try:
            p.cpu_percent(None)
        except psutil.Error:
            pass
    time.sleep(0.4)
    n_cpu = psutil.cpu_count() or 1
    saida = []
    for p in lista:
        try:
            cpu = p.cpu_percent(None) / n_cpu
        except psutil.Error:
            continue  # processo terminou no meio da coleta
        info = p.info
        mem = info.get("memory_info")
        criado = info.get("create_time")
        saida.append({
            "pid": info["pid"],
            "nome": info.get("name") or "?",
            "usuario": info.get("username") or "",
            "cpu": round(cpu, 1),
            "memoria_mb": round(mem.rss / 1048576, 1) if mem else 0.0,
            "status": info.get("status") or "",
            "iniciado": _iso_local(criado) if criado else None,
        })
    saida.sort(key=lambda d: (-d["cpu"], -d["memoria_mb"]))
    return {"processos": saida, "total": len(saida)}


def matar_arvore(pid: int, espera: float = 3.0) -> None:
    """Encerra um processo e todos os seus descendentes (árvore de processos)."""
    try:
        pai = psutil.Process(pid)
        filhos = pai.children(recursive=True)
    except psutil.Error:
        return
    vitimas = filhos + [pai]
    for p in vitimas:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(vitimas, timeout=espera)


def encerrar_processo(req) -> Dict[str, Any]:
    pid = arg_int(req.args, "pid", minimo=0)
    forcar = arg_bool(req.args, "forcar", False)
    if pid == os.getpid():
        raise ErroAcao("ARGUMENTO_INVALIDO",
                       "Esse PID é o próprio agente. Para encerrá-lo use o kill switch na máquina do agente "
                       "ou desconecte.")
    try:
        p = psutil.Process(pid)
        nome = p.name()
        if forcar:
            p.kill()        # SIGKILL / TerminateProcess
        else:
            p.terminate()   # SIGTERM / TerminateProcess
        try:
            p.wait(timeout=3)
            encerrado = True
        except psutil.TimeoutExpired:
            encerrado = False
    except psutil.NoSuchProcess:
        raise ErroAcao("PROCESSO_NAO_ENCONTRADO", f"não existe processo com PID {pid}") from None
    except psutil.AccessDenied:
        raise ErroAcao("PERMISSAO_NEGADA", f"sem permissão para encerrar o PID {pid}") from None
    return {"pid": pid, "nome": nome, "encerrado": encerrado, "forcado": forcar}
