@echo off
title AirFlick Drop - Mobile to Desktop
cd /d "%~dp0"

echo ==============================================================
echo   AIRFLICK DROP - Mobile to PC Gesture File Transfer
echo ==============================================================
echo.

:: Automatically verify and install dependencies if missing
python -c "import flask, werkzeug, PyQt6, qrcode, PIL, psutil, waitress" >nul 2>&1
if %errorlevel% neq 0 (
    echo [AirFlick] First time run detected! Installing required packages...
    pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo [ERROR] Failed to install dependencies. Please ensure Python is installed.
        pause
        exit /b 1
    )
)

:: Automatically install silent startup on this computer
python -c "import autostart; autostart.enable_autostart()" >nul 2>&1

:: Launch companion app
echo [AirFlick] Starting AirFlick companion...
if not defined AIRFLICK_TRANSFER_PROFILE set "AIRFLICK_TRANSFER_PROFILE=fast"
if not defined AIRFLICK_FAST_CHUNK_SIZE set "AIRFLICK_FAST_CHUNK_SIZE=8388608"
start "" pythonw main_window.py
exit
