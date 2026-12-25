"""Structured LOCAL log + health counters (v1.5.6 Phase-D).

Everything stays on the user's machine — there is no telemetry anywhere
(user guarantee). The JSONL event log rotates at 5 MB keeping the last 7
files, so logs can never grow unbounded again.
"""
import json
import threading
import time
from pathlib import Path

_MAX_BYTES = 5 * 1024 * 1024
_KEEP = 7


class HealthCounters:
    """Thread-safe counters the crash dump includes (reconnects, watchdog
    hits, screen frames) so a crash report explains its own context."""

    def __init__(self):
        self._lock = threading.Lock()
        self._data = {}

    def inc(self, name: str, n: int = 1) -> int:
        with self._lock:
            self._data[name] = self._data.get(name, 0) + n
            return self._data[name]

    def snapshot(self) -> dict:
        with self._lock:
            return dict(sorted(self._data.items()))


class EventLogger:
    """JSONL event logger with size-capped rotation (7 files kept)."""

    def __init__(self, log_dir, name="sonu_events.jsonl"):
        self.dir = Path(log_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / name
        self._lock = threading.Lock()

    def log(self, event: str, **fields) -> None:
        try:
            from core.security.log_redaction import redact_fields
            safe_fields = redact_fields(fields)
        except Exception:
            safe_fields = {"details": "[redacted]"}
        line = json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"),
                           "event": str(event)[:128], **safe_fields},
                          ensure_ascii=False, default=str)
        try:
            with self._lock:
                if self.path.exists() and                         self.path.stat().st_size > _MAX_BYTES:
                    self._rotate()
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
        except Exception:
            pass                                    # logging never crashes

    def _rotate(self) -> None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        try:
            self.path.rename(self.path.with_name(
                f"sonu_events-{stamp}.jsonl"))
            olds = sorted(self.dir.glob("sonu_events-*.jsonl"))
            for old in olds[:-_KEEP]:
                old.unlink(missing_ok=True)
        except Exception:
            pass

    def tail(self, n: int = 20) -> list:
        try:
            with self.path.open(encoding="utf-8") as f:
                return f.read().splitlines()[-n:]
        except Exception:
            return []
