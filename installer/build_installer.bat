@echo off
setlocal

cd /d "%~dp0\.."

set "ISCC_EXE="
where iscc >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%I in ('where iscc') do set "ISCC_EXE=%%I"
)

if "%ISCC_EXE%"=="" if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" (
    set "ISCC_EXE=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
)
if "%ISCC_EXE%"=="" if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" (
    set "ISCC_EXE=%ProgramFiles%\Inno Setup 6\ISCC.exe"
)
if "%ISCC_EXE%"=="" if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" (
    set "ISCC_EXE=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
)

if "%ISCC_EXE%"=="" (
    echo Inno Setup 6 ^(ISCC.exe^) was not found.
    where winget >nul 2>&1
    if not errorlevel 1 (
        set /p "DO_INSTALL=Install Inno Setup 6 automatically via winget now? [Y/n]: "
        if /i not "%DO_INSTALL%"=="n" (
            winget install --id JRSoftware.InnoSetup -e --source winget --accept-package-agreements --accept-source-agreements
            echo.
            echo Inno Setup 6 installed! Please re-run installer\build_installer.bat.
            pause
            exit /b 0
        )
    )
    echo Please download Inno Setup 6 from https://jrsoftware.org/isinfo.php
    pause
    exit /b 1
)

echo Building native launcher executables...
call "installer\build_launchers.bat"
if errorlevel 1 (
    echo.
    echo [ERROR] Launcher executable build failed.
    pause
    exit /b 1
)

echo.
echo Building PypitATC Windows installer with:
echo   "%ISCC_EXE%"
echo.
"%ISCC_EXE%" "installer\PypitATC.iss"
if errorlevel 1 (
    echo.
    echo [ERROR] Installer build failed.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo   Installer built successfully in dist\
echo ============================================================
dir /b "dist\*.exe"
echo.
pause
endlocal
