@echo off
REM ============================================================
REM  Sonu AI - One-click portable EXE builder (Windows)
REM  Just DOUBLE-CLICK this file. No PowerShell needed.
REM  Requirements: Windows 10/11 + Python 3.11 or 3.12 on PATH.
REM  Output: a PORTABLE folder at dist\SonuAI\  (copy it anywhere)
REM ============================================================
setlocal EnableDelayedExpansion
set "ROOT=%~dp0"
cd /d "%ROOT%"

echo.
echo ===========================================================
echo     Sonu AI - Building portable EXE (this may take minutes)
echo ===========================================================
echo.

REM 1) Check Python
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found.
    echo   Install Python 3.11 or 3.12 from https://python.org
    echo   and make sure "Add python.exe to PATH" is ticked.
    pause
    exit /b 1
)
python --version

REM 2) Virtual environment
if not exist ".venv" (
    echo.
    echo [1/5] Creating virtual environment...
    python -m venv .venv
)
set "PY=%ROOT%.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] Could not create virtual environment.
    pause
    exit /b 1
)
echo Using: %PY%

REM 3) Install dependencies
echo.
echo [2/5] Installing dependencies (this can take several minutes)...
"%PY%" -m pip install --upgrade pip setuptools wheel
"%PY%" -m pip install -r requirements.txt
"%PY%" -m pip install pyinstaller

REM 4) Playwright browser (needed for web/browser features)
echo.
echo [3/5] Installing Playwright Chromium browser...
"%PY%" -m playwright install chromium

REM 5) Build the portable EXE with PyInstaller
echo.
echo [4/5] Building SonuAI portable app...
"%PY%" -m PyInstaller sonu_ai.spec --clean --noconfirm

REM 6) Keep the install tree resource-only; user config is created on first launch.
echo.
echo [5/5] Per-user settings will be initialized on first launch...

echo.
echo ===========================================================
if exist "dist\SonuAI\SonuAI.exe" (
    echo   DONE! Your portable app is here:
    echo     %ROOT%dist\SonuAI\SonuAI.exe
    echo.
    echo   Next steps:
    echo   1) Double-click dist\SonuAI\SonuAI.exe and use the first-run wizard or Settings to add your API key.
    echo   2) Writable config, state, logs, and memory are kept in your per-user data directory.
    echo   3) This is an onedir build; use SONUAI_PORTABLE=1 only in a writable folder.
) else (
    echo   [ERROR] Build failed - SonuAI.exe was not produced.
    echo   Check the messages above for missing packages.
)
echo ===========================================================
pause
