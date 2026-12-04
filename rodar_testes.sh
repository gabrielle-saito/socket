#!/usr/bin/env bash
cd "$(dirname "$0")"
[ -f .venv/instalado.ok ] || ./instalar.sh || exit 1
exec .venv/bin/python -m unittest discover -s tests -t . -v
