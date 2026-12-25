@echo off
REM ============================================================
REM  Sonu AI - One-click INSTALL & RUN (from source, no EXE build)
REM  Just DOUBLE-CLICK this file the first time.
REM  Requirements: Windows 10/11 + Python 3.11-3.14 on PATH.
REM  Alternative:  build_exe.cmd creates a portable SonuAI.exe.
REM ============================================================
setlocal
cd /d "%~dp0"

echo.
echo ===========================================================
echo     Sonu AI - Installing (first run only)
echo ===========================================================
echo.

REM 1) Python available?
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found.
    echo   Install Python 3.11+ from https://python.org and tick
    echo   "Add python.exe to PATH" during setup, then run this again.
    pause
    exit /b 1
)
python --version

REM 2) Virtual environment
if not exist ".venv" (
    echo.
    echo [1/4] Creating virtual environment...
    python -m venv .venv
)
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] Could not create the virtual environment.
    pause
    exit /b 1
)

REM 3) Dependencies + Playwright + config templates (setup.py does all three)
echo.
echo [2/4] Installing dependencies and preparing the app...
echo       This can take several minutes the first time.
"%PY%" "%~dp0setup.py"
if errorlevel 1 (
    echo.
    echo [ERROR] Setup failed - see the messages above.
    pause
    exit /b 1
)

REM 4) Configure credentials inside the app (never in the install directory).
echo.
echo [3/4] API keys are entered in the first-run wizard or Sonu AI Settings.
echo       On Windows, the app stores them in per-user protected configuration.

REM 5) Start Sonu AI now?
echo.
echo [4/4] Start Sonu AI now?
choice /C YN /N /M "       Press Y to start, N to exit: "
if errorlevel 2 goto :finish

echo.
echo Starting Sonu AI...
start "" "%PY%" -u "%~dp0main.py"

:finish
echo.
echo -----------------------------------------------------------
echo  Installed. Later you can start Sonu AI any time with:
echo     INSTALL.cmd          (this script)
echo     start_sonuai.ps1     (PowerShell launcher, single instance)
echo     .venv\Scripts\python.exe main.py
echo -----------------------------------------------------------
echo.
pause
