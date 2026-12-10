@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo FeinList: project .venv is missing. See README.md.
    pause
    exit /b 1
)
start "FeinList" ".venv\Scripts\pythonw.exe" "main.py"
