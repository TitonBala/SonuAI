# winhidden.py — SonuAI
# Central helper for hiding console subprocesses on Windows.
#
# Problem: when a windowed app (SonuAI.exe) launches powershell/cmd/tasklist
# or other console processes, a console window flashes every time — users
# report "PowerShell keeps opening/closing".
#
# Solution: route every console call through this helper — on Windows it
# always adds STARTUPINFO(SW_HIDE) + CREATE_NO_WINDOW; on other OSes it is
# a normal passthrough (no effect in tests/Linux).
#
# Rule (future code): never call subprocess.run/Popen directly — always use
# run_hidden()/popen_hidden() (no unintended visible terminals).

from __future__ import annotations

import subprocess
import sys

# Windows constants
_CREATE_NO_WINDOW = 0x08000000          # CREATE_NO_WINDOW
_STARTF_USESHOWWINDOW = 0x00000001      # STARTUPINFO.dwFlags
_SW_HIDE = 0                             # SW_HIDE


def _apply_hidden(kw: dict) -> dict:
    """Add the no-console-window flags on Windows (both are safe defaults)."""
    if sys.platform != "win32":
        return kw
    if "startupinfo" not in kw:
        try:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= _STARTF_USESHOWWINDOW
            si.wShowWindow = _SW_HIDE
            kw["startupinfo"] = si
        except Exception:
            pass
    kw.setdefault("creationflags", _CREATE_NO_WINDOW)
    return kw


def run_hidden(*args, **kwargs):
    """Like subprocess.run, but hides the console window on Windows."""
    return subprocess.run(*args, **_apply_hidden(kwargs))


def popen_hidden(*args, **kwargs):
    """Like subprocess.Popen, but hides the console window on Windows.
    (Do not use this for intentionally visible terminals.)"""
    return subprocess.Popen(*args, **_apply_hidden(kwargs))
