"""Kill switch por atalho de teclado na própria máquina do agente.

* Windows: usa a API RegisterHotKey (user32). O SO só avisa o agente quando a
  combinação exata é pressionada — o agente NUNCA vê as outras teclas. Não há
  hook de teclado (o mecanismo típico de keyloggers).
* Linux (ou se o atalho já estiver em uso por outro programa no Windows):
  pynput.GlobalHotKeys, que apenas COMPARA as teclas com a combinação; nada é
  gravado, guardado ou enviado pela rede.

Em qualquer caso, o atalho só existe enquanto o agente (visível) está rodando.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import threading
from typing import Callable, Optional, Tuple

_MODS_WINDOWS = {"ctrl": 0x0002, "shift": 0x0004, "alt": 0x0001, "cmd": 0x0008, "win": 0x0008}
_MOD_NOREPEAT = 0x4000
_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012


def descrever(combinacao: str) -> str:
    """'<ctrl>+<shift>+<f12>' -> 'Ctrl+Shift+F12'."""
    partes = [p.strip().strip("<>") for p in combinacao.split("+")]
    return "+".join(p.upper() if re.fullmatch(r"f\d{1,2}", p.lower()) else p.capitalize() for p in partes)


def _interpretar_windows(combinacao: str) -> Optional[Tuple[int, int]]:
    """'<ctrl>+<shift>+<f12>' -> (modificadores, código virtual da tecla) para RegisterHotKey."""
    mods, vk = 0, None
    for parte in combinacao.lower().split("+"):
        nome = parte.strip().strip("<>")
        if nome in _MODS_WINDOWS:
            mods |= _MODS_WINDOWS[nome]
        elif re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", nome):
            vk = 0x70 + int(nome[1:]) - 1          # VK_F1 = 0x70
        elif len(nome) == 1 and nome.isascii() and nome.isalnum():
            vk = ord(nome.upper())                 # 'A'..'Z', '0'..'9'
        else:
            return None
    return (mods, vk) if vk is not None and mods else None


class _AtalhoWindows(threading.Thread):
    """Thread com fila de mensagens própria que recebe WM_HOTKEY."""

    def __init__(self, mods: int, vk: int, ao_acionar: Callable[[], None]):
        super().__init__(name="atalho-kill-switch", daemon=True)
        self.mods, self.vk, self.ao_acionar = mods, vk, ao_acionar
        self.id_thread: Optional[int] = None
        self.pronto = threading.Event()
        self.registrado = False

    def run(self) -> None:
        import ctypes
        from ctypes import wintypes
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        self.id_thread = kernel32.GetCurrentThreadId()
        self.registrado = bool(user32.RegisterHotKey(None, 1, self.mods | _MOD_NOREPEAT, self.vk))
        self.pronto.set()
        if not self.registrado:
            return
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == _WM_HOTKEY:
                    self.ao_acionar()
        finally:
            user32.UnregisterHotKey(None, 1)

    def stop(self) -> None:
        if self.id_thread:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self.id_thread, _WM_QUIT, 0, 0)


def iniciar_atalho(combinacao: str, ao_acionar: Callable[[], None], log: logging.Logger):
    def acionar() -> None:
        log.warning("KILL SWITCH acionado pelo atalho %s", descrever(combinacao))
        ao_acionar()
        # Garantia: se a interface travar por algum motivo, o processo morre mesmo assim.
        temporizador = threading.Timer(4.0, lambda: os._exit(0))
        temporizador.daemon = True
        temporizador.start()

    if sys.platform == "win32":
        interpretado = _interpretar_windows(combinacao)
        if interpretado:
            atalho = _AtalhoWindows(interpretado[0], interpretado[1], acionar)
            atalho.start()
            atalho.pronto.wait(3)
            if atalho.registrado:
                log.info("Kill switch: atalho %s registrado via RegisterHotKey (sem hook de teclado)",
                         descrever(combinacao))
                return atalho
            log.warning("RegisterHotKey falhou (o atalho %s já é usado por outro programa?). "
                        "Tentando via pynput.", descrever(combinacao))

    try:
        from pynput import keyboard
        ouvinte = keyboard.GlobalHotKeys({combinacao: acionar})
        ouvinte.daemon = True
        ouvinte.start()
        log.info("Kill switch: atalho %s ativo (pynput)", descrever(combinacao))
        return ouvinte
    except Exception as exc:
        log.warning("Atalho de kill switch indisponível (%s). Use o botão ENCERRAR da janela.", exc)
        return None


def parar_atalho(atalho: Optional[object]) -> None:
    if atalho is not None:
        try:
            atalho.stop()
        except Exception:
            pass
