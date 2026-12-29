@echo off
setlocal
title AirFlick Drop - Mobile to Desktop
cd /d "%~dp0" || exit /b 1

echo ==============================================================
echo   AIRFLICK DROP - Mobile to PC Gesture File Transfer
echo ==============================================================
echo.

set "PY=%~dp0.venv\Scripts\python.exe"
set "PYW=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%~dp0main_window.py" goto failed
if not exist "%~dp0requirements.txt" goto failed
if not exist "%PY%" (
    python -m venv "%~dp0.venv" || goto failed
)
if not exist "%PYW%" goto failed
"%PY%" -c "import sys; sys.exit(sys.version_info < (3, 11))" || goto failed
call :check_deps >nul 2>&1
if errorlevel 1 (
    echo [AirFlick] Installing required packages in .venv...
    "%PY%" -m pip install -r "%~dp0requirements.txt" || goto failed
    call :check_deps || goto failed
)

echo [AirFlick] Starting AirFlick companion...
if not defined AIRFLICK_TRANSFER_PROFILE set "AIRFLICK_TRANSFER_PROFILE=fast"
if not defined AIRFLICK_FAST_CHUNK_SIZE set "AIRFLICK_FAST_CHUNK_SIZE=8388608"
start "" "%PYW%" "%~dp0main_window.py" || goto failed
exit /b 0

:check_deps
"%PY%" -c "import flask, werkzeug, PyQt6.QtWidgets, PyQt6.QtNetwork, qrcode, PIL.Image, psutil, waitress, zeroconf"
exit /b %errorlevel%

:failed
echo [ERROR] Check Python 3.11+, the project files and .venv dependencies above.
exit /b 1
