@echo off
setlocal enabledelayedexpansion

echo ============================================================
echo   PypitATC - Local AI ATC Companion Setup (MSFS 2024)
echo ============================================================
echo.

cd /d "%~dp0"

REM --- 1. Check for Python 3.12 ---
set "PYTHON_CMD="
py -3.12 --version >nul 2>&1
if %errorlevel% equ 0 (
    set "PYTHON_CMD=py -3.12"
) else (
    python --version >nul 2>&1
    if %errorlevel% equ 0 (
        set "PYTHON_CMD=python"
    )
)

if "%PYTHON_CMD%"=="" (
    echo [ERROR] Python 3.12 was not found on your PATH.
    echo Please install Python 3.12 ^(64-bit^) from https://www.python.org/downloads/
    echo Make sure to check "Add python.exe to PATH" during installation.
    pause
    exit /b 1
)

echo [1/6] Using Python:
%PYTHON_CMD% --version
echo.

REM --- 2. Create virtual environment ---
if not exist ".venv" (
    echo [2/6] Creating virtual environment in .venv ...
    %PYTHON_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
) else (
    echo [2/6] Existing .venv found. Reusing it.
)
echo.

REM --- 3. Upgrade pip and install requirements ---
echo [3/6] Installing Python dependencies ...
call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies from requirements.txt.
    pause
    exit /b 1
)
echo.

REM --- 4. Create config.json if it does not exist ---
if not exist "config.json" (
    echo [4/6] Creating config.json from config.example.json ...
    copy "config.example.json" "config.json" >nul
) else (
    echo [4/6] Existing config.json found. Keeping your current settings.
)
echo.

REM --- 5. Download default Piper TTS voice model ---
echo [5/6] Ensuring default Piper TTS voice model is downloaded ...
python -m src.model_downloader
if errorlevel 1 (
    echo [WARNING] Could not download the Piper voice model right now.
    echo You can retry later by running: .venv\Scripts\python.exe -m src.model_downloader
)
echo.

REM --- 6. Download & index offline worldwide airport database ---
echo [6/6] Ensuring offline worldwide Airport Database is ready ...
python -c "from pathlib import Path; from src.airport_db import AirportDatabase; AirportDatabase(Path('models/airports')).ensure_ready(allow_download=True)"
if errorlevel 1 (
    echo [WARNING] Could not download the offline Airport Database right now.
    echo It will retry automatically on first launch.
)
echo.

echo ============================================================
echo   Setup Complete!
echo ============================================================
echo.
echo Next steps:
echo   1. Make sure Ollama is installed and running ^(https://ollama.com^)
echo   2. Pull an ATC model:            ollama pull qwen2.5:1.5b  ^(lightweight^)
echo                                    or: ollama pull qwen2.5:3b ^(higher accuracy^)
echo   3. Configure settings ^(GUI^):     settings.bat
echo   4. Launch PypitATC using:        run.bat
echo      Or test without MSFS using:   run.bat --mock-sim
echo.
pause
endlocal
