@echo off
setlocal

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found.
    echo Please run setup.bat first to install PypitATC.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m src.settings_ui %*
set "EXIT_CODE=%errorlevel%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [PypitATC Settings exited with code %EXIT_CODE%]
    pause
)

endlocal
exit /b %EXIT_CODE%
