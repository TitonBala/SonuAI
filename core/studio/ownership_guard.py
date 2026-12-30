"""Central project-workspace path ownership checks and write leases.

This is a defense-in-depth boundary for code-agent writes. It complements the
existing process sandbox and does not grant permission to run commands or send
project data to a provider.
"""
from __future__ import annotations

import fnmatch
import hashlib
import os
import threading
import uuid
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Iterable

from core.storage.file_lock import FileLockTimeout, advisory_file_lock
from core.studio.goal_agent_registry import agent_id_for_stage, get_goal_profile

_MAX_AGENT_FILE_BYTES = 8 * 1024 * 1024
_LOCK = threading.RLock()
_ACTIVE_LEASES: dict[tuple[str, str], tuple[str, str, str, Any]] = {}

_RESERVED_DIRS = {".git", ".sonuai", ".sonuai-agent-locks", "project_attachments", "__pycache__"}
_RESERVED_FILES = {
    "deliverables_manifest.json",
    "manifest.json",
    "project_agent_ledger.json",
    "project_charter.json",
    "sonuai_brief.md",
    "sonuai_plan.md",
    "sonuai_optimization.md",
    "sonuai_build_check.md",
    "sonuai_review.md",
    "sonuai_summary.md",
    ".npmrc",
    ".pypirc",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "readme.md",
    "run_project.cmd",
    "launch_app.cmd",
}

_WRITE_CAPABILITY_BY_AGENT = {
    "chief_researcher": "write_project_charter",
    "project_architect": "write_project_plan",
    "code_engineer": "write_owned_code",
    "builder_verifier": "write_verification_report",
    "reviewer": "write_review_findings",
    "code_optimizer": "write_optimization_report",
    "fixer": "write_reviewed_paths",
    "delivery_reporter": "write_delivery_report",
    "document_specialist": "write_owned_document",
    "spreadsheet_specialist": "write_owned_document",
    "presentation_specialist": "write_owned_document",
    "pdf_export_specialist": "write_owned_document",
    "social_draft_agent": "write_social_draft",
}


def _require_write_capability(
    workspace: str | Path,
    project_id: str,
    agent_id: str,
    *,
    require_registered: bool = False,
) -> None:
    aid = agent_id_for_stage(agent_id)
    capability = _WRITE_CAPABILITY_BY_AGENT.get(aid)
    if not capability:
        raise PermissionError(f"Agent {aid!r} has no registered text/file write capability.")
    from core.studio.project_capability_gate import require_agent_capability
    require_agent_capability(
        project_id, workspace, aid, capability, require_registered=require_registered,
    )


def _normalized_relative_path(raw_path: str | Path) -> str:
    raw = str(raw_path or "").strip().replace("\\", "/")
    if not raw or "\x00" in raw:
        raise PermissionError("Agent write path is empty or invalid.")
    posix = PurePosixPath(raw)
    windows = PureWindowsPath(raw)
    if posix.is_absolute() or windows.is_absolute() or windows.drive:
        raise PermissionError("Agents may write only relative paths inside their workspace.")
    if any(part in ("", ".", "..") for part in raw.split("/")):
        # A leading ./ is normalized separately; traversal and empty components fail.
        if raw.startswith("./") and ".." not in posix.parts:
            raw = raw[2:]
        else:
            raise PermissionError("Agent write path contains an unsafe path component.")
    rel = PurePosixPath(raw)
    if not rel.parts or ".." in rel.parts:
        raise PermissionError("Agent write path escapes the project workspace.")
    return rel.as_posix()


def _is_reserved(rel: str) -> bool:
    parts = PurePosixPath(rel).parts
    if not parts:
        return True
    folded = [part.casefold() for part in parts]
    basename = folded[-1]
    if any(part in _RESERVED_DIRS for part in folded):
        return True
    if basename in _RESERVED_FILES or basename.startswith(".env"):
        return True
    if basename.endswith((".pem", ".key", ".p12", ".pfx", ".keystore")):
        return True
    if basename.startswith(("credentials.", "secret.", "token.")):
        return True
    if any(part.startswith("sonuai_") for part in folded):
        return True
    return False


def _scope_allows(agent_id: str, rel: str, scopes: list[str], allowed_paths: Iterable[str] | None) -> bool:
    folded = rel.casefold()
    exact_owned = {
        "project_architect": {"sonuai_plan.md"},
        "builder_verifier": {"sonuai_build_check.md"},
        "reviewer": {"sonuai_review.md"},
        "delivery_reporter": {"sonuai_summary.md", "readme.md", "run_project.cmd", "launch_app.cmd"},
    }
    if agent_id in exact_owned and folded in exact_owned[agent_id]:
        return True
    if agent_id == "chief_researcher":
        return (
            folded.startswith("project_attachments/blueprint/")
            or folded in {"sonuai_demo_blueprint.png", "sonuai_demo_blueprint.json", "sonuai_research_dossier.md", "sonuai_master_prompt.md"}
        )
    if agent_id == "code_engineer":
        return not _is_reserved(rel)
    if agent_id == "fixer":
        if not allowed_paths:
            return False
        candidates = set()
        for candidate in allowed_paths:
            try:
                candidates.add(_normalized_relative_path(candidate).casefold())
            except PermissionError:
                continue
        return folded in candidates and not _is_reserved(rel)
    for scope in scopes:
        norm_scope = str(scope or "").replace("\\", "/")
        if norm_scope == "workspace_code/**":
            if not _is_reserved(rel):
                return True
        elif norm_scope.endswith("/**"):
            prefix = norm_scope[:-3].rstrip("/")
            if rel == prefix or rel.startswith(prefix + "/"):
                return True
        elif fnmatch.fnmatchcase(rel, norm_scope):
            return True
    return False


def authorize_agent_write(
    workspace: str | Path,
    agent_id: str,
    relative_path: str | Path,
    *,
    allowed_paths: Iterable[str] | None = None,
) -> Path:
    """Resolve and authorize one relative write target without touching disk."""
    aid = agent_id_for_stage(agent_id)
    profile = get_goal_profile(aid)
    rel = _normalized_relative_path(relative_path)
    if not _scope_allows(aid, rel, list(profile.get("write_scopes") or []), allowed_paths):
        raise PermissionError(f"Agent {aid!r} does not own write path {rel!r}.")
    root = Path(workspace).expanduser().resolve()
    if root == Path(root.anchor):
        raise PermissionError("Agent writes to a filesystem root are prohibited.")
    candidate = root.joinpath(*PurePosixPath(rel).parts)
    # Reject symlinks in every existing ancestor, including the final target.
    cursor = root
    for part in PurePosixPath(rel).parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise PermissionError("Agent write path traverses a symlink.")
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise PermissionError("Agent write path resolves outside its workspace.") from exc
    return resolved


def acquire_write_lease(
    workspace: str | Path,
    project_id: str,
    agent_id: str,
    relative_path: str | Path,
    *,
    allowed_paths: Iterable[str] | None = None,
    require_registered: bool = False,
) -> str:
    """Acquire an exclusive per-project path lease; a same-file writer is blocked."""
    aid = agent_id_for_stage(agent_id)
    _require_write_capability(
        workspace, project_id, aid, require_registered=require_registered,
    )
    target = authorize_agent_write(workspace, aid, relative_path, allowed_paths=allowed_paths)
    root = Path(workspace).expanduser().resolve()
    key = (str(root).casefold(), target.relative_to(root).as_posix().casefold())
    owner = (str(project_id or "").strip(), aid)
    if not owner[0]:
        raise ValueError("project_id is required for a workspace write lease.")
    with _LOCK:
        current = _ACTIVE_LEASES.get(key)
        if current is not None:
            raise PermissionError(
                f"Write conflict: {current[1]!r} already holds {key[1]!r} for this workspace."
            )
        # Keep the OS-backed lock open for the full lease lifetime. This makes
        # ownership enforcement effective across independent processes, while
        # the in-memory map still supplies a useful agent-name conflict message.
        lock_digest = hashlib.sha256(key[1].encode("utf-8")).hexdigest()
        lock_path = root / ".sonuai-agent-locks" / f"{lock_digest}.lock"
        lock_context = advisory_file_lock(lock_path, timeout=0.0)
        try:
            lock_context.__enter__()
        except FileLockTimeout as exc:
            raise PermissionError(
                f"Write conflict: another process already holds {key[1]!r} for this workspace."
            ) from exc
        token = uuid.uuid4().hex
        _ACTIVE_LEASES[key] = (owner[0], owner[1], token, lock_context)
        return token


def release_write_lease(workspace: str | Path, relative_path: str | Path, token: str) -> bool:
    """Release only the matching lease token, even if a target was replaced by a symlink."""
    root = Path(workspace).expanduser().resolve()
    try:
        rel = _normalized_relative_path(relative_path)
    except PermissionError:
        return False
    key = (str(root).casefold(), rel.casefold())
    with _LOCK:
        current = _ACTIVE_LEASES.get(key)
        if current is None or current[2] != str(token):
            return False
        del _ACTIVE_LEASES[key]
        try:
            current[3].__exit__(None, None, None)
        except Exception:
            # The lease is removed from process state even if OS unlock reports
            # an error; closing the descriptor in the lock context releases it.
            return False
        return True


def write_agent_text(
    workspace: str | Path,
    project_id: str,
    agent_id: str,
    relative_path: str | Path,
    content: str,
    *,
    allowed_paths: Iterable[str] | None = None,
    max_bytes: int = _MAX_AGENT_FILE_BYTES,
    require_registered: bool = False,
) -> Path:
    """Safely write one UTF-8 project artifact through capability + path gates."""
    aid = agent_id_for_stage(agent_id)
    root = Path(workspace).expanduser().resolve()
    rel = _normalized_relative_path(relative_path)
    text = str(content or "")
    if len(text.encode("utf-8")) > max_bytes:
        raise ValueError(f"Agent output exceeds {max_bytes} bytes.")
    token = acquire_write_lease(
        root, project_id, agent_id, rel, allowed_paths=allowed_paths,
        require_registered=require_registered,
    )
    temp: Path | None = None
    try:
        target = authorize_agent_write(root, agent_id, rel, allowed_paths=allowed_paths)
        parent = target.parent
        parent.mkdir(parents=True, exist_ok=True)
        # Re-check after mkdir to reduce symlink race exposure.
        target = authorize_agent_write(root, agent_id, rel, allowed_paths=allowed_paths)
        if target.exists() and not target.is_file():
            raise PermissionError("Agent output target is not a regular file.")
        temp = target.with_name(target.name + f".{uuid.uuid4().hex}.tmp")
        with temp.open("x", encoding="utf-8", newline="") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if temp.is_symlink():
            raise PermissionError("Temporary output path became a symlink.")
        os.replace(temp, target)
        return target
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
        release_write_lease(root, rel, token)


def reviewed_paths_from_feedback(review_text: str, known_paths: Iterable[str]) -> list[str]:
    """Return only known paths named in a finding; ambiguous basenames fail closed."""
    text = str(review_text or "").replace("\\", "/").casefold()
    rows: list[str] = []
    normalized: list[tuple[str, str]] = []
    for raw in known_paths:
        try:
            rel = _normalized_relative_path(raw)
        except PermissionError:
            continue
        normalized.append((str(raw), rel))
    for original, rel in normalized:
        if rel.casefold() in text:
            rows.append(rel)
            continue
        basename = PurePosixPath(rel).name.casefold()
        if basename and sum(1 for _orig, item in normalized if PurePosixPath(item).name.casefold() == basename) == 1:
            if basename in text:
                rows.append(rel)
    return list(dict.fromkeys(rows))
