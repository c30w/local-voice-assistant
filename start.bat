@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [Error] .venv not found. Please run setup.ps1 first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" main.py
pause
