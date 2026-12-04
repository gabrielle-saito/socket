@echo off
setlocal
cd /d "%~dp0"
title Instalacao - Trabalho de SO - Administracao Remota

echo.
echo === Instalacao do Trabalho de SO - Administracao Remota ===
echo.

set "PYEXE="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)" >nul 2>nul
if not errorlevel 1 set "PYEXE=py -3"
if defined PYEXE goto :achou
python -c "import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)" >nul 2>nul
if not errorlevel 1 set "PYEXE=python"
if defined PYEXE goto :achou

echo [ERRO] Python 3.9 ou mais novo nao foi encontrado nesta maquina.
echo.
echo   Opcao 1: baixe em https://www.python.org/downloads/
echo            e, na instalacao, MARQUE a caixa "Add python.exe to PATH".
echo   Opcao 2: abra o PowerShell e rode:  winget install -e --id Python.Python.3.12
echo.
echo   Depois feche esta janela e de dois cliques neste arquivo de novo.
echo.
pause
exit /b 1

:achou
echo Python encontrado: %PYEXE%
%PYEXE% --version

if exist ".venv\Scripts\python.exe" goto :venv_ok
echo Criando ambiente virtual na pasta .venv ...
%PYEXE% -m venv .venv
if not exist ".venv\Scripts\python.exe" (
  echo [ERRO] Nao foi possivel criar o ambiente virtual .venv
  pause
  exit /b 1
)

:venv_ok
echo.
echo Instalando dependencias - na primeira vez leva 1 ou 2 minutos e precisa de internet ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q --upgrade pip
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
  echo.
  echo [ERRO] Falha ao instalar as dependencias. Verifique a conexao com a internet e tente de novo.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" -c "import tkinter, psutil, pynput, mss, PIL, cryptography; print('Dependencias OK')"
if errorlevel 1 (
  echo.
  echo [ERRO] Alguma dependencia nao carregou. Veja a mensagem acima.
  echo        Se o erro for no tkinter, reinstale o Python marcando "tcl/tk and IDLE".
  pause
  exit /b 1
)

echo ok> ".venv\instalado.ok"
echo.
echo Instalacao concluida.
exit /b 0
