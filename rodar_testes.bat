@echo off
setlocal
cd /d "%~dp0"
title Testes automatizados - Trabalho de SO

if not exist ".venv\instalado.ok" call "%~dp0instalar.bat"
if not exist ".venv\instalado.ok" exit /b 1

".venv\Scripts\python.exe" -m unittest discover -s tests -t . -v
echo.
pause
