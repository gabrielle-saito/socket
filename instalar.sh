#!/usr/bin/env bash
# Instalação no Linux (testado em Ubuntu/Debian com sessão X11).
set -e
cd "$(dirname "$0")"

echo
echo "=== Instalação do Trabalho de SO - Administração Remota ==="
echo

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERRO] python3 não encontrado. Rode:  sudo apt install python3 python3-venv python3-tk"
  exit 1
fi
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then
  echo "[ERRO] É preciso Python 3.9 ou mais novo (encontrado: $(python3 --version))."
  exit 1
fi
if ! python3 -c 'import tkinter' 2>/dev/null; then
  echo "[ERRO] Falta o tkinter (interface gráfica). Rode:  sudo apt install python3-tk"
  exit 1
fi
if [ ! -x .venv/bin/python ]; then
  echo "Criando ambiente virtual em .venv ..."
  if ! python3 -m venv .venv; then
    echo "[ERRO] Não foi possível criar o venv. Rode:  sudo apt install python3-venv"
    exit 1
  fi
fi

echo "Instalando dependências (precisa de internet)..."
.venv/bin/python -m pip install --disable-pip-version-check -q --upgrade pip
if ! .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt; then
  echo
  echo "[ERRO] Falha ao instalar dependências. O pacote 'evdev' (usado pelo pynput) precisa de compilador:"
  echo "       sudo apt install python3-dev build-essential"
  exit 1
fi
.venv/bin/python -c "import tkinter, psutil, pynput, mss, PIL, cryptography; print('Dependências OK')"
echo ok > .venv/instalado.ok

if [ "${XDG_SESSION_TYPE:-}" = "wayland" ]; then
  echo
  echo "[AVISO] Sua sessão gráfica é WAYLAND. Mouse/teclado remotos e captura de tela precisam de X11."
  echo "        Na tela de login, escolha 'Ubuntu on Xorg' (ícone de engrenagem) e entre de novo."
fi
echo
echo "Instalação concluída."
