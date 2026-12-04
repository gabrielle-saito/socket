#!/usr/bin/env bash
# Inicia o AGENTE (esta máquina será controlada). Sempre manual, sempre visível.
cd "$(dirname "$0")"
[ -f .venv/instalado.ok ] || ./instalar.sh || exit 1
echo
echo "Iniciando o AGENTE. Uma janela de aviso vai aparecer no canto da tela."
echo
exec .venv/bin/python -m agente "$@"
