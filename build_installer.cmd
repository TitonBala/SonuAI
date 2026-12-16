@echo off
setlocal
cd /d "%~dp0"

if not exist "dist\SonuAI\SonuAI.exe" (
    echo [ERROR] dist\SonuAI\SonuAI.exe is missing.
    echo Build the onedir app first with build_exe.cmd.
    exit /b 1
)

where makensis >nul 2>nul
if errorlevel 1 (
    echo [ERROR] NSIS makensis was not found on PATH.
    echo Install NSIS 3.x with the MUI2 headers, then retry.
    exit /b 1
)

python scripts\write_nsis_version.py
if errorlevel 1 exit /b 1

if not exist "installer" mkdir "installer"
makensis /V3 sonu_installer.nsi
exit /b %ERRORLEVEL%
