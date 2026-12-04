#!/usr/bin/env bash
# Inicia o CONTROLADOR (console do operador).
cd "$(dirname "$0")"
[ -f .venv/instalado.ok ] || ./instalar.sh || exit 1
exec .venv/bin/python -m controlador "$@"
