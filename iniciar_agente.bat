@echo off
setlocal
cd /d "%~dp0"
title AGENTE de controle remoto - Trabalho de SO - esta maquina sera controlada

if not exist ".venv\instalado.ok" call "%~dp0instalar.bat"
if not exist ".venv\instalado.ok" exit /b 1

echo.
echo Iniciando o AGENTE. Uma janela de aviso vai aparecer no canto da tela.
echo Se o Firewall do Windows perguntar, clique em "Permitir acesso".
echo.
".venv\Scripts\python.exe" -m agente %*
echo.
echo O agente foi encerrado.
pause
