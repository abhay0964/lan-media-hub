@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py --stop
) else (
    py -3 main.py --stop
)
if errorlevel 1 pause
