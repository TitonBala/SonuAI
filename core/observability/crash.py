"""Local crash dump (v1.5.6 Phase-D — user: no data leaves the computer).

On any unhandled exception (main thread or a threading worker) a small
JSON dump — exception type/value, stack, health counters, version — is
written to logs/crash_*.json on the USER's machine. Nothing is uploaded:
there is no telemetry endpoint anywhere in the app (INV-4 tests this).
The dump exists so the user can send it voluntarily with a bug report.
"""
import json
import sys
import threading
import time
import traceback
from pathlib import Path

_INSTALLED = False


def install(health=None, version: str = "", log_dir=None) -> None:
    """Hook sys + threading excepthooks. Safe to call once at startup."""
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True
    base = Path(log_dir) if log_dir else Path("logs")

    def _dump(kind, value, tb):
        try:
            base.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            snap = health.snapshot() if health is not None and                 hasattr(health, "snapshot") else {}
            doc = {
                "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "version": version,
                "type": getattr(kind, "__name__", str(kind)),
                "value": str(value)[:500],
                "stack": "".join(traceback.format_exception(
                    kind, value, tb))[-8000:],
                "counters": snap,
            }
            (base / f"crash_{stamp}.json").write_text(
                json.dumps(doc, ensure_ascii=False, indent=2),
                encoding="utf-8")
        except Exception:
            pass                                    # never crash the dumper

    def _sys_hook(kind, value, tb):
        _dump(kind, value, tb)
        sys.__stderr__.write(
            f"[SONUAI] 💥 crash dump saved to logs/ — {kind.__name__}: "
            f"{value}\n")
        if sys.__excepthook__ is not None:
            sys.__excepthook__(kind, value, tb)

    def _thread_hook(args):
        _dump(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
