"""Ponto de entrada do controlador:  python -m controlador"""
from __future__ import annotations

import logging
import os
import socket
import sys

from comum import NOME_PROJETO, VERSAO
from comum.registro import configurar_log
from comum.util import ajustar_dpi, usuario_atual


def main() -> int:
    ajustar_dpi()
    log = configurar_log("controlador")
    log.info("=" * 70)
    log.info("%s v%s — CONTROLADOR iniciado por '%s' em %s", NOME_PROJETO, VERSAO, usuario_atual(),
             socket.gethostname())
    try:
        from controlador.gui.app import Aplicacao
        app = Aplicacao(log)
    except Exception as exc:
        log.exception("Não foi possível abrir a interface do controlador")
        print(f"\nERRO ao abrir a interface gráfica: {exc}\n"
              "Linux: sudo apt install python3-tk  (e rode numa sessão gráfica)")
        return 1
    try:
        app.mainloop()
    finally:
        log.info("Controlador encerrado.")
        logging.shutdown()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
