"""Utilidades gerais: filas de trabalho, rede, formatação."""
from __future__ import annotations

import getpass
import logging
import os
import queue
import socket
import sys
import threading
from typing import Callable, List, Optional, Tuple

_log = logging.getLogger(__name__)


class FilaDeTrabalho:
    """Grupo de threads "daemon" que executam tarefas retiradas de uma fila.

    Com ``n_threads=1`` as tarefas rodam estritamente na ordem de chegada
    (FIFO) — essencial para mouse/teclado (mover → pressionar → soltar) e para
    os blocos de um upload. Com várias threads, comandos demorados (ex.: EXEC)
    não bloqueiam os demais.
    """

    def __init__(self, nome: str, n_threads: int = 1):
        self._fila: "queue.Queue" = queue.Queue()
        self._ativa = True
        self._threads: List[threading.Thread] = []
        for i in range(n_threads):
            t = threading.Thread(target=self._laco, name=f"{nome}-{i + 1}", daemon=True)
            t.start()
            self._threads.append(t)

    def enviar(self, funcao: Callable, *args) -> bool:
        if not self._ativa:
            return False
        self._fila.put((funcao, args))
        return True

    def encerrar(self) -> None:
        self._ativa = False
        try:
            while True:
                self._fila.get_nowait()
        except queue.Empty:
            pass
        for _ in self._threads:
            self._fila.put(None)

    def _laco(self) -> None:
        while True:
            item = self._fila.get()
            if item is None:
                return
            funcao, args = item
            try:
                funcao(*args)
            except Exception:  # a thread nunca pode morrer por causa de uma tarefa
                _log.exception("falha em tarefa da fila")


def usuario_atual() -> str:
    try:
        return getpass.getuser()
    except Exception:
        return os.environ.get("USERNAME") or os.environ.get("USER") or "?"


def ip_principal() -> Optional[str]:
    """IP da interface usada para sair para a rede (UDP 'connect' não envia pacotes)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # endereço de documentação (TEST-NET-1)
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def listar_ips() -> List[Tuple[str, str]]:
    """Lista (ip, interface) IPv4 ativos, com o IP principal primeiro."""
    principal = ip_principal()
    resultado: List[Tuple[str, str]] = []
    try:
        import psutil
        estados = psutil.net_if_stats()
        for nome, enderecos in psutil.net_if_addrs().items():
            if nome in estados and not estados[nome].isup:
                continue
            for e in enderecos:
                if e.family == socket.AF_INET and not e.address.startswith(("127.", "169.254.")):
                    resultado.append((e.address, nome))
    except Exception:
        pass
    if principal and all(ip != principal for ip, _ in resultado):
        resultado.append((principal, "rede"))
    resultado.sort(key=lambda par: (par[0] != principal, par[0]))
    return resultado


def configurar_socket(sock: socket.socket) -> None:
    """TCP_NODELAY (latência baixa p/ mouse/teclado) + keepalive do TCP."""
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, "SIO_KEEPALIVE_VALS"):          # Windows
            sock.ioctl(socket.SIO_KEEPALIVE_VALS, (1, 20_000, 5_000))
        else:                                               # Linux/macOS
            for nome, valor in (("TCP_KEEPIDLE", 20), ("TCP_KEEPINTVL", 5), ("TCP_KEEPCNT", 4)):
                if hasattr(socket, nome):
                    sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, nome), valor)
    except (OSError, ValueError):
        pass


def ajustar_dpi() -> None:
    """No Windows, declara o processo "DPI-aware".

    Sem isso, em telas com escala (125%, 150%...) o Windows "mente" as
    coordenadas para o processo: o cursor iria para o lugar errado e a captura
    de tela não bateria com as posições do mouse.
    """
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)   # per-monitor DPI aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def formatar_bytes(n) -> str:
    if n is None:
        return "—"
    valor = float(n)
    for unidade in ("B", "KB", "MB", "GB", "TB"):
        if abs(valor) < 1024 or unidade == "TB":
            return f"{valor:.0f} {unidade}" if unidade == "B" else f"{valor:.1f} {unidade}"
        valor /= 1024
    return f"{valor:.1f} TB"


def formatar_duracao(segundos: float) -> str:
    segundos = int(segundos)
    dias, resto = divmod(segundos, 86400)
    horas, resto = divmod(resto, 3600)
    minutos, seg = divmod(resto, 60)
    texto = f"{horas:02d}:{minutos:02d}:{seg:02d}"
    return f"{dias} d {texto}" if dias else texto
