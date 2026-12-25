import sys
from datetime import datetime
from pathlib import Path


_LOGFILE = None
_PRIMARY_OUT = None
_PRIMARY_ERR = None


class _Tee:
    def __init__(self, primary, mirror):
        self._p = primary
        self._m = mirror

    def write(self, data):
        # Raw stdout/stderr may contain conversation text, screen OCR, tool
        # payloads, tokens, errors or temporary tunnel URLs. It remains visible
        # in the active console but is never mirrored to persistent files.
        try:
            self._p.write(data)
        except Exception:
            pass
        return len(data)

    def flush(self):
        for s in (self._p, self._m):
            try:
                s.flush()
            except Exception:
                pass

    def fileno(self):
        try:
            return self._p.fileno()
        except Exception:
            return -1


class _FileMirror:
    def __init__(self, path):
        self._f = path.open("a", encoding="utf-8", errors="replace")
        self._path = path

    def write(self, data):
        if self._f.closed:
            return len(data)
        self._f.write(data)
        self._f.flush()
        return len(data)

    def flush(self):
        try:
            self._f.flush()
        except Exception:
            pass

    def close(self):
        try:
            self._f.close()
        except Exception:
            pass


def setup_logger(base_dir) -> Path:
    global _LOGFILE, _PRIMARY_OUT, _PRIMARY_ERR

    log_dir = Path(base_dir) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"sonuai-{datetime.now():%Y-%m-%d_%H-%M-%S}.log"

    _LOGFILE = _FileMirror(log_file)

    _PRIMARY_OUT = sys.stdout or open("nul", "w")
    _PRIMARY_ERR = sys.stderr or _PRIMARY_OUT

    sys.stdout = _Tee(_PRIMARY_OUT, _LOGFILE)
    sys.stderr = _Tee(_PRIMARY_ERR, _LOGFILE)

    log("=" * 60)
    log(f"SonuAI started — log file: {log_file}")
    log(f"Python {sys.version.split()[0]} | running from {Path(base_dir)}")
    log("=" * 60)
    return log_file


def log(msg, level="INFO"):
    timestamp = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] [{level}]"
    try:
        print(f"{timestamp} {msg}")
    except Exception:
        pass
    # Persistent diagnostics intentionally contain metadata only. Detailed
    # output is transient console text and is not saved to the user's profile.
    try:
        if _LOGFILE is not None:
            _LOGFILE.write(f"{timestamp} [details omitted for privacy]\n")
    except Exception:
        pass


def log_tool(name, args, result=None, error=None):
    try:
        arg_names = sorted(str(k) for k in args.keys()) if isinstance(args, dict) else []
    except Exception:
        arg_names = []
    line = f"ACTION tool={str(name)[:64]} arg_names={','.join(arg_names[:32])}"
    if error is not None:
        line += f" error_type={type(error).__name__}"
    elif result is not None:
        try:
            size = len(result)
        except Exception:
            size = 0
        line += f" result_type={type(result).__name__} result_size={size}"
    log(line, level="INFO")


def _redact(value, depth=0):
    """Compatibility wrapper around the shared structured log redactor."""
    try:
        from core.security.log_redaction import redact_fields
        return redact_fields(value, depth=depth)
    except Exception:
        return "[redacted]"
