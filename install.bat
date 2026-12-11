@echo off
setlocal

cd /d "%~dp0"

REM Prefer existing venv Python, then Python 3.12 launcher, then python on PATH.
set "PY_CMD="
if exist ".venv\Scripts\python.exe" (
    set "PY_CMD=.venv\Scripts\python.exe"
) else (
    py -3.12 --version >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=py -3.12"
    ) else (
        python --version >nul 2>&1
        if not errorlevel 1 (
            set "PY_CMD=python"
        )
    )
)

if "%PY_CMD%"=="" (
    echo ============================================================
    echo   Python 3.12 is required to install PypitATC.
    echo ============================================================
    echo.
    where winget >nul 2>&1
    if not errorlevel 1 (
        set /p "DO_INSTALL=Install Python 3.12 automatically via winget now? [Y/n]: "
        if /i not "%DO_INSTALL%"=="n" (
            winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements
            echo.
            echo Python 3.12 installed! Please double-click install.bat again to launch the Setup Wizard.
            pause
            exit /b 0
        )
    )
    echo Please install Python 3.12 ^(64-bit^) from https://www.python.org/downloads/
    echo Make sure to check "Add python.exe to PATH" during installation.
    pause
    exit /b 1
)

%PY_CMD% -m src.installer_ui
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [PypitATC Installer exited with code %EXIT_CODE%]
    pause
)

endlocal
exit /b %EXIT_CODE%
