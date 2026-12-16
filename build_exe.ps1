# build_exe.ps1 — Sonu AI portable EXE builder (PowerShell twin of build_exe.cmd)
# Usage (from the project folder):
#   .\build_exe.ps1
# If PowerShell blocks the script, run instead:
#   powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
$ErrorActionPreference = "Stop"

$ROOT = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ROOT

Write-Host ""
Write-Host "==========================================================="
Write-Host "    Sonu AI - Building portable EXE (this may take minutes)"
Write-Host "==========================================================="
Write-Host ""

# 1) Python on PATH?
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Host "[ERROR] Python not found."
    Write-Host "  Install Python 3.11, 3.12, 3.13 or 3.14 from https://python.org"
    Write-Host "  and tick 'Add python.exe to PATH' during setup."
    Read-Host "Press Enter to close"
    exit 1
}
python --version

# 2) Virtual environment
if (-not (Test-Path (Join-Path $ROOT ".venv"))) {
    Write-Host ""
    Write-Host "[1/5] Creating virtual environment..."
    python -m venv .venv
}
$PY = Join-Path $ROOT ".venv\Scripts\python.exe"
if (-not (Test-Path $PY)) {
    Write-Host "[ERROR] Could not create the virtual environment."
    Read-Host "Press Enter to close"
    exit 1
}
Write-Host "Using: $PY"

# 3) Dependencies + PyInstaller
Write-Host ""
Write-Host "[2/5] Installing dependencies (this can take several minutes)..."
& $PY -m pip install --upgrade pip setuptools wheel
if ($LASTEXITCODE -ne 0) { Write-Host "[ERROR] pip upgrade failed."; Read-Host "Press Enter to close"; exit 1 }
& $PY -m pip install -r (Join-Path $ROOT "requirements.txt")
if ($LASTEXITCODE -ne 0) { Write-Host "[ERROR] Dependency install failed - see messages above."; Read-Host "Press Enter to close"; exit 1 }
& $PY -m pip install pyinstaller

# 4) Playwright Chromium (needed for web/browser features)
Write-Host ""
Write-Host "[3/5] Installing Playwright Chromium browser..."
& $PY -m playwright install chromium

# 5) Build the portable EXE with PyInstaller
Write-Host ""
Write-Host "[4/5] Building SonuAI portable app..."
& $PY -m PyInstaller (Join-Path $ROOT "sonu_ai.spec") --clean --noconfirm

# 6) Keep the install tree resource-only; user config is created under the
# per-user data directory the first time SonuAI starts.
Write-Host ""
Write-Host "[5/5] Per-user settings will be initialized on first launch..."

Write-Host ""
Write-Host "==========================================================="
$exe = Join-Path $ROOT "dist\SonuAI\SonuAI.exe"
if (Test-Path $exe) {
    Write-Host "  DONE! Your portable app is here:"
    Write-Host "    $exe"
    Write-Host ""
    Write-Host "  Next steps:"
    Write-Host "  1) Double-click dist\SonuAI\SonuAI.exe and use the first-run wizard or Settings to add your API key."
    Write-Host "  2) Writable config, state, logs, and memory are kept in your per-user data directory."
    Write-Host "  3) This is an onedir build; use SONUAI_PORTABLE=1 only in a writable folder."
} else {
    Write-Host "  [ERROR] Build failed - SonuAI.exe was not produced."
    Write-Host "  Check the messages above for missing packages."
}
Write-Host "==========================================================="
Read-Host "Press Enter to close"
