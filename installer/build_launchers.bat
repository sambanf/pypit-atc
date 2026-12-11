@echo off
setlocal

cd /d "%~dp0\.."

where dotnet >nul 2>&1
if errorlevel 1 (
    echo [ERROR] .NET 10 SDK ^(dotnet^) was not found on PATH.
    echo Please install the .NET 10 SDK from https://dotnet.microsoft.com/download
    exit /b 1
)

if exist "installer\logo.jpg" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "installer\build_logo_assets.ps1"
)

echo Building .NET 10 PypitATC.exe...
dotnet publish "installer\PypitATC.Launcher\PypitATC.csproj" -c Release -r win-x64 -o "installer\out\launcher" --nologo
if errorlevel 1 (
    echo [ERROR] Failed to build PypitATC.exe
    exit /b 1
)
copy /y "installer\out\launcher\PypitATC.exe" "PypitATC.exe" >nul

echo Building .NET 10 PypitATC-Setup.exe...
dotnet publish "installer\PypitATC.Setup\PypitATC-Setup.csproj" -c Release -r win-x64 -o "installer\out\setup" --nologo
if errorlevel 1 (
    echo [ERROR] Failed to build PypitATC-Setup.exe
    exit /b 1
)
copy /y "installer\out\setup\PypitATC-Setup.exe" "PypitATC-Setup.exe" >nul

if exist "installer\out" rmdir /s /q "installer\out"

echo.
echo Built .NET 10 PypitATC.exe and PypitATC-Setup.exe successfully!
endlocal
exit /b 0
