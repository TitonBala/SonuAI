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
_DOMAIN_EXTENSIONS = {
    "image": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"},
    "image_studio": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"},
    "video": {".mp4", ".mov", ".mkv", ".webm", ".avi"},
    "video_studio": {".mp4", ".mov", ".mkv", ".webm", ".avi"},
    "office": {".docx", ".xlsx", ".pptx", ".pdf", ".txt", ".md", ".csv"},
    "office_specialist": {".docx", ".xlsx", ".pptx", ".pdf", ".txt", ".md", ".csv"},
    "social_draft": {".txt", ".md", ".html", ".json"},
    "code": {
        ".py", ".pyi", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx",
        ".html", ".htm", ".css", ".scss", ".sass", ".json", ".md", ".txt",
        ".csv", ".xml", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".sql",
        ".php", ".java", ".kt", ".kts", ".dart", ".go", ".rs", ".c", ".h",
        ".cpp", ".hpp", ".cs", ".sh", ".bat", ".cmd", ".ps1", ".gradle",
        ".properties", ".swift", ".rb", ".lua", ".ipynb", ".dockerfile",
    },
    "android_apk": {".apk"},
}


def _domain_extensions(domain: str) -> set[str] | None:
    """Return the allowed suffixes for one or more ``+``/comma-separated domains."""
    labels = [
        label.strip().lower()
        for label in str(domain or "").replace(",", "+").split("+")
        if label.strip()
    ]
    if not labels:
        return None
    groups = [_DOMAIN_EXTENSIONS[label] for label in labels if label in _DOMAIN_EXTENSIONS]
    if not groups:
        return None
    return set().union(*groups)


def _domain_accepts(domain: str, path: Path) -> bool:
    allowed = _domain_extensions(domain)
    return allowed is None or path.suffix.lower() in allowed


def validate_deliverables(
    workspace: Path | str,
    artifacts: Iterable[str] | None,
    min_bytes: int = 32,
    expected_domain: str = "",
    allowed_extensions: Iterable[str] | None = None,
) -> list[str]:
    """Return non-empty files contained within ``workspace`` and matching the expected domain.

    Absolute paths are accepted only when their resolved target remains inside
    the workspace; symlinks that escape the task root are rejected.
    """
    ws = Path(workspace).resolve()
    verified: list[str] = []
    seen: set[str] = set()
    minimum = max(1, int(min_bytes))
    domain = str(expected_domain or "").strip().lower()
    explicit_exts = {
        (str(ext or "").strip().lower() if str(ext or "").strip().startswith(".")
         else "." + str(ext or "").strip().lower())
        for ext in (allowed_extensions or ())
        if str(ext or "").strip()
    }
    raw_artifacts = list(artifacts or [])

    def _accepted(path: Path) -> bool:
        return _domain_accepts(domain, path) and (
            not explicit_exts or path.suffix.lower() in explicit_exts
        )

    for raw in raw_artifacts:
        rel_or_abs = str(raw or "").strip()
        if not rel_or_abs:
            continue
        cand = Path(rel_or_abs) if Path(rel_or_abs).is_absolute() else (ws / rel_or_abs)
        try:
            if not cand.exists() or not cand.is_file():
                continue
            resolved = cand.resolve(strict=True)
            try:
                rel_path = resolved.relative_to(ws)
            except ValueError:
                # Absolute paths and symlinks may not escape the task workspace.
                continue
            if resolved.name.lower() in _METADATA_ONLY_NAMES:
                continue
            if not _accepted(resolved):
                continue
            if resolved.stat().st_size < minimum:
                continue
            norm_key = str(resolved).casefold()
            if norm_key not in seen:
                seen.add(norm_key)
                verified.append(rel_path.as_posix())
        except Exception:
            continue

    # Fallback scan stays inside the workspace and applies the same domain filter.
    if not verified and not raw_artifacts and ws.exists() and ws.is_dir():
        default_exts = {".png", ".jpg", ".jpeg", ".mp4", ".docx", ".xlsx", ".pptx",
                        ".apk", ".txt", ".md", ".html", ".py"}
        domain_exts = _domain_extensions(domain) or default_exts
        allowed_exts = domain_exts.intersection(explicit_exts) if explicit_exts else domain_exts
        try:
            for fp in sorted(ws.iterdir()):
                if not fp.is_file() or fp.name.lower() in _METADATA_ONLY_NAMES:
                    continue
                resolved = fp.resolve(strict=True)
                try:
                    rel_path = resolved.relative_to(ws)
                except ValueError:
                    continue
                if resolved.suffix.lower() not in allowed_exts:
                    continue
                if resolved.stat().st_size >= minimum:
                    verified.append(rel_path.as_posix())
        except OSError:
            pass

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
    task_contract_id: str = ""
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
            "task_contract_id": self.task_contract_id,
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
    expected_domain: str = "",
    allowed_extensions: Iterable[str] | None = None,
    task_contract_id: str = "",
) -> dict[str, Any]:
    raw_list = [str(x) for x in (artifacts or []) if str(x or "").strip()]
    validation_domain = str(expected_domain or domain or "").strip()
    verified = validate_deliverables(
        workspace,
        raw_list,
        min_bytes=min_bytes,
        expected_domain=validation_domain,
        allowed_extensions=allowed_extensions,
    )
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
        task_contract_id=str(task_contract_id or ""),
    ).to_dict()


# Typed project-agent handoffs share the protocol module's public surface while
# keeping the project-scoped ledger implementation independent.
from core.studio.typed_handoff import create_typed_handoff, validate_typed_handoff
