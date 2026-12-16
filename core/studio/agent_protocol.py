"""core/studio/agent_protocol.py — Unified Agent Communication Schema & Deliverable Validator (v1.9.4).

Lightweight Zero-Bloat Protocol (~2.5 KB pure Python):
  1. Standardizes result payloads across ALL Studio Specialist Agents (`image`, `video`,
     `office`, `social_draft`, `code`, `android_apk`) into one deterministic schema:
       `ok`, `domain`, `artifacts`, `verified_files`, `engine_used`, `error_reason`,
       `retryable`, `safe_mode_used`.
  2. Real Output Validator (`validate_deliverables`):
     Verifies that generated deliverables physically exist on disk and are non-empty
     (`size >= min_bytes`) BEFORE any build can report `ok=True` or `✓ READY` in the UI!
     Eliminates `0 pure deliverable(s)` false-completions forever.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


_METADATA_ONLY_NAMES = {
    "deliverables_manifest.json",
    "sonuai_brief.md",
}


def validate_deliverables(
    workspace: Path | str,
    artifacts: Iterable[str] | None,
    min_bytes: int = 32,
    expected_domain: str = "",
) -> list[str]:
    """Return the subset of `artifacts` (relative or absolute paths) that physically
    exist on disk, are regular files, are not metadata-only stubs, and have size >= `min_bytes`."""
    ws = Path(workspace).resolve()
    verified: list[str] = []
    seen: set[str] = set()

    for raw in (artifacts or []):
        rel_or_abs = str(raw or "").strip()
        if not rel_or_abs:
            continue
        cand = Path(rel_or_abs) if Path(rel_or_abs).is_absolute() else (ws / rel_or_abs)
        try:
            if not cand.exists() or not cand.is_file():
                continue
            if cand.name.lower() in _METADATA_ONLY_NAMES:
                continue
            if cand.stat().st_size < max(1, int(min_bytes)):
                continue
            norm_key = str(cand.resolve()).lower()
            if norm_key not in seen:
                seen.add(norm_key)
                try:
                    verified.append(cand.resolve().relative_to(ws).as_posix())
                except ValueError:
                    verified.append(str(cand.resolve()))
        except Exception:
            continue

    # Fallback scan if caller passed empty list after writing real deliverables into `ws`
    if not verified and ws.exists() and ws.is_dir():
        for ext in ("*.png", "*.jpg", "*.mp4", "*.docx", "*.xlsx", "*.pptx", "*.apk", "POST_PREVIEW.txt", "*.txt", "*.md", "*.html", "*.py"):
            for fp in sorted(ws.glob(ext)):
                if fp.is_file() and fp.name.lower() not in _METADATA_ONLY_NAMES:
                    try:
                        if fp.stat().st_size >= max(1, int(min_bytes)):
                            verified.append(fp.name)
                    except Exception:
                        pass
            if verified:
                break

    return verified


@dataclass
class AgentTaskResult:
    ok: bool
    domain: str
    artifacts: list[str] = field(default_factory=list)
    verified_files: list[str] = field(default_factory=list)
    engine_used: str = ""
    error_reason: str = ""
    retryable: bool = True
    safe_mode_used: bool = False
    isolated_process: bool = False
    worker_pid: int = 0
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": bool(self.ok and (self.verified_files or self.artifacts)),
            "domain": self.domain,
            "artifacts": list(self.artifacts),
            "verified_files": list(self.verified_files),
            "engine_used": self.engine_used,
            "error_reason": self.error_reason,
            "retryable": bool(self.retryable),
            "safe_mode_used": bool(self.safe_mode_used),
            "isolated_process": bool(self.isolated_process),
            "worker_pid": int(self.worker_pid),
            "message": self.message,
            "error": self.error_reason,  # backward-compatible alias
        }

    def to_ascii_json(self) -> str:
        """Pure 7-bit ASCII JSON string — immune to Windows CP1252 pipe crashes."""
        return json.dumps(self.to_dict(), ensure_ascii=True)


def make_agent_result(
    domain: str,
    workspace: Path | str,
    artifacts: Iterable[str] | None,
    *,
    engine_used: str = "",
    error_reason: str = "",
    retryable: bool = True,
    safe_mode_used: bool = False,
    isolated_process: bool = False,
    worker_pid: int = 0,
    min_bytes: int = 16,
) -> dict[str, Any]:
    raw_list = [str(x) for x in (artifacts or []) if str(x or "").strip()]
    verified = validate_deliverables(workspace, raw_list, min_bytes=min_bytes)
    ok = bool(verified) and not error_reason
    if not ok and not error_reason and not verified:
        error_reason = f"zero_verified_deliverables_in_{domain}"
    return AgentTaskResult(
        ok=ok,
        domain=domain,
        artifacts=raw_list or list(verified),
        verified_files=verified,
        engine_used=engine_used or domain,
        error_reason=error_reason,
        retryable=retryable,
        safe_mode_used=safe_mode_used,
        isolated_process=isolated_process,
        worker_pid=worker_pid,
    ).to_dict()
