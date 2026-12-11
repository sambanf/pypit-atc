param(
    [string]$Version = "0.1.0"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Root = (Resolve-Path "$PSScriptRoot\..").Path
$DistDir = Join-Path $Root "dist"
$StageParent = Join-Path $DistDir "_zip_stage"
$StageDir = Join-Path $StageParent "PypitATC"
$ZipPath = Join-Path $DistDir "PypitATC-$Version-Windows.zip"

if (Test-Path $StageParent) { Remove-Item $StageParent -Recurse -Force }
if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
New-Item -ItemType Directory -Path $StageDir -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $StageDir "src") -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $StageDir "installer") -Force | Out-Null

# Copy Python source files
Copy-Item (Join-Path $Root "src\*.py") (Join-Path $StageDir "src") -Force

# Copy mascot icon & UI logo assets (no unsigned .exe files so Windows 11 Smart App Control allows everything)
if (-not (Test-Path (Join-Path $Root "installer\pypit_atc.ico"))) {
    & (Join-Path $PSScriptRoot "build_logo_assets.ps1")
}
Copy-Item (Join-Path $Root "installer\pypit_atc.ico") (Join-Path $StageDir "installer") -Force
Copy-Item (Join-Path $Root "installer\pypit_atc_logo.png") (Join-Path $StageDir "installer") -Force

# Copy core scripts & config template
foreach ($f in @("install.bat", "setup.bat", "run.bat", "settings.bat", "config.example.json", "requirements.txt", "README.md")) {
    $srcFile = Join-Path $Root $f
    if (Test-Path $srcFile) {
        Copy-Item $srcFile $StageDir -Force
    }
}

# Add a short, friendly quick-start guide for recipients
$howTo = @"
============================================================
  PypitATC v$Version — Quick Install Guide (Windows 10/11)
============================================================

1. Extract this entire 'PypitATC' folder somewhere permanent
   (for example: C:\Users\<YourName>\PypitATC).

2. Double-click 'install.bat' to open the PypitATC Setup Wizard.
   - Installs Python 3.12 & Ollama if missing (via winget)
   - Downloads the Piper voice, offline Airport DB, and ATC model
   - Creates a 'PypitATC' shortcut on your Desktop & Start Menu

3. Launch PypitATC anytime from your Desktop or Start Menu
   shortcut! The Launcher opens even when MSFS 2024 is closed
   so you can customize all settings before flying.
"@
Set-Content -Path (Join-Path $StageDir "HOW_TO_INSTALL.txt") -Value $howTo -Encoding UTF8

Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($StageParent, $ZipPath, [System.IO.Compression.CompressionLevel]::Optimal, $false)
Remove-Item $StageParent -Recurse -Force

$info = Get-Item $ZipPath
Write-Output "Built: $($info.FullName) ($($info.Length) bytes)"
