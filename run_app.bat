@echo off
REM Launch D2R Loot Companion. The first run creates a virtual environment
REM (.venv) and installs the required packages, which takes a few minutes.
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo First run: creating a virtual environment and installing packages...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if not exist ".venv\Scripts\python.exe" (
        echo Could not create the virtual environment. Is Python 3.10+ installed and on PATH?
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Package installation failed.
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" app.py
if errorlevel 1 pause
