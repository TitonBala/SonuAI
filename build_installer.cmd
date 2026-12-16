@echo off
setlocal
cd /d "%~dp0"

if not exist "dist\SonuAI\SonuAI.exe" (
    echo [ERROR] dist\SonuAI\SonuAI.exe is missing.
    echo Build the onedir app first with build_exe.cmd.
    exit /b 1
)

set "MAKENSIS="
for /f "delims=" %%I in ('where makensis.exe 2^>nul') do if not defined MAKENSIS set "MAKENSIS=%%I"
if not defined MAKENSIS if exist "%ProgramFiles(x86)%\NSIS\makensis.exe" set "MAKENSIS=%ProgramFiles(x86)%\NSIS\makensis.exe"
if not defined MAKENSIS if exist "%ProgramFiles%\NSIS\makensis.exe" set "MAKENSIS=%ProgramFiles%\NSIS\makensis.exe"
if not defined MAKENSIS (
    echo [ERROR] NSIS makensis was not found.
    echo Install NSIS 3.x with the MUI2 headers, then retry.
    exit /b 1
)

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python was not found on PATH. It is needed to generate the shared-version include.
    exit /b 1
)
python scripts\write_nsis_version.py
if errorlevel 1 exit /b 1

for /f %%V in ('python -c "from core.version import __version__; print(__version__)"') do set "SONUAI_VERSION=%%V"
if not defined SONUAI_VERSION (
    echo [ERROR] Could not read the shared SonuAI version.
    exit /b 1
)

if not exist "installer" mkdir "installer"
if exist "installer\SonuAI-Setup-%SONUAI_VERSION%.exe" del /q "installer\SonuAI-Setup-%SONUAI_VERSION%.exe"
echo Building SonuAI %SONUAI_VERSION% installer with NSIS...
"%MAKENSIS%" /V3 sonu_installer.nsi
if errorlevel 1 exit /b %ERRORLEVEL%
if not exist "installer\SonuAI-Setup-%SONUAI_VERSION%.exe" (
    echo [ERROR] NSIS completed without producing the expected installer.
    exit /b 1
)
echo [OK] Created installer\SonuAI-Setup-%SONUAI_VERSION%.exe
exit /b 0
