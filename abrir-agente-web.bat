@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PY_EXE=python"
if exist ".venv\Scripts\python.exe" (
    set "PY_EXE=.venv\Scripts\python.exe"
) else if exist "..\assistente-voz-pc\.venv\Scripts\python.exe" (
    set "PY_EXE=..\assistente-voz-pc\.venv\Scripts\python.exe"
)

echo Iniciando Agente Copiloto SGQ Plasmoto (Interface Web)...
"%PY_EXE%" -m src.web_server
pause
