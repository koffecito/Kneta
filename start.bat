@echo off
cd /d "%~dp0"
title Kneta

set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY (
    python --version >nul 2>nul && set "PY=python"
)

if not defined PY (
    echo Python was not found.
    where winget >nul 2>nul
    if not errorlevel 1 (
        choice /c YN /m "Install Python automatically with winget"
        if not errorlevel 2 (
            winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
            echo.
            echo Done. Close this window and run start.bat again.
            pause
            exit /b 0
        )
    )
    echo Download Python 3.9 or newer from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during the installation.
    pause
    exit /b 1
)

%PY% app\launcher.py %*
echo.
pause
