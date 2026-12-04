@echo off
setlocal
cd /d "%~dp0"
title CONTROLADOR - Trabalho de SO

if not exist ".venv\instalado.ok" call "%~dp0instalar.bat"
if not exist ".venv\instalado.ok" exit /b 1

echo.
echo Iniciando o CONTROLADOR. Esta janela mostra o log; nao feche enquanto estiver usando.
echo.
".venv\Scripts\python.exe" -m controlador %*
echo.
echo O controlador foi encerrado.
pause
