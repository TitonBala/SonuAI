"""Per-project goal, checkpoint, handoff, and append-only event storage.

The ledger stays inside the project's workspace and never enters SonuAI's
personal memory vault. It stores summaries and relative artifact references,
not copies of source documents.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from core.storage.file_lock import advisory_file_lock
from core.studio.goal_agent_registry import build_agent_roster, get_goal_profile

SCHEMA_VERSION = 1
MAX_LEDGER_BYTES = 2 * 1024 * 1024
MAX_EVENTS = 1000
MAX_HANDOFFS = 500
_VALID_STATUSES = {"idle", "working", "waiting", "blocked", "review_needed", "done", "paused", "canceled"}
_LOCK = threading.RLock()


def _root(workspace: str | Path) -> Path:
    root = Path(workspace).expanduser().resolve()
    if root == Path(root.anchor):
        raise ValueError("Project workspace cannot be a filesystem root.")
    return root


def ledger_path(workspace: str | Path) -> Path:
    root = _root(workspace)
    path = root / "project_attachments" / "project_agent_ledger.json"
    try:
        path.resolve(strict=False).relative_to(root)
    except ValueError as exc:
        raise PermissionError("Project ledger path escaped its workspace.") from exc
    return path


def _ledger_lock_path(workspace: str | Path) -> Path:
    """Project-private OS lock that serializes cross-process ledger updates."""
    return _root(workspace) / ".sonuai-agent-locks" / "project-ledger.lock"


def _empty(project_id: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "project_id": str(project_id),
        "profile_version": 1,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "agents": {},
        "events": [],
        "handoffs": [],
    }


def _load_unlocked(project_id: str, workspace: str | Path) -> dict[str, Any]:
    pid = str(project_id or "").strip()
    if not pid:
        raise ValueError("A project_id is required for project-scoped state.")
    path = ledger_path(workspace)
    if not path.exists():
        return _empty(pid)
    if path.is_symlink() or path.stat().st_size > MAX_LEDGER_BYTES:
        raise ValueError("Project agent ledger is unsafe or exceeds the local size limit.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError("Project agent ledger is unreadable; refusing to reuse state.") from exc
    if not isinstance(data, dict) or int(data.get("schema_version") or 0) != SCHEMA_VERSION:
        raise ValueError("Project agent ledger has an unsupported schema version.")
    if str(data.get("project_id") or "") != pid:
        raise PermissionError("Project agent state belongs to a different project.")
    if not isinstance(data.get("agents"), dict) or not isinstance(data.get("events"), list):
        raise ValueError("Project agent ledger has invalid state collections.")
    data.setdefault("handoffs", [])
    if not isinstance(data.get("handoffs"), list):
        raise ValueError("Project agent ledger has invalid handoff history.")
    return data


def load_project_ledger(project_id: str, workspace: str | Path) -> dict[str, Any]:
    """Load project-only state; mismatched project IDs fail closed."""
    with _LOCK:
        return _load_unlocked(project_id, workspace)


def _atomic_save(data: dict[str, Any], workspace: str | Path) -> Path:
    path = ledger_path(workspace)
    root = _root(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise PermissionError("Project agent ledger cannot be written through a symlink.")
    path.resolve(strict=False).relative_to(root)
    encoded = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if len(encoded.encode("utf-8")) > MAX_LEDGER_BYTES:
        raise ValueError("Project agent ledger exceeds the local size limit.")
    tmp = path.with_name(path.name + f".{uuid.uuid4().hex}.tmp")
    try:
        with tmp.open("x", encoding="utf-8", newline="") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def initialize_project_ledger(
    project: dict[str, Any],
    workspace: str | Path | None = None,
    *,
    domain: str | None = None,
) -> dict[str, Any]:
    """Register the planned role roster while preserving existing project state."""
    pid = str(project.get("id") or "").strip()
    root = workspace or project.get("workspace")
    if not pid or not root:
        raise ValueError("Project id and workspace are required to initialize agent state.")
    profiles = build_agent_roster(project, domain=domain)
    with _LOCK, advisory_file_lock(_ledger_lock_path(root), timeout=15.0):
        data = _load_unlocked(pid, root)
        agents = data.setdefault("agents", {})
        planned_ids = set()
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        for profile in profiles:
            aid = str(profile["agent_id"])
            planned_ids.add(aid)
            existing = agents.get(aid) if isinstance(agents.get(aid), dict) else {}
            prior_goal = int(existing.get("goal_version") or profile.get("goal_version") or 1)
            planned_goal = int(profile.get("goal_version") or 1)
            if prior_goal > planned_goal and str(existing.get("long_goal") or "").strip():
                # User-approved goal changes survive a restart/re-roster refresh.
                profile = {**profile, "goal_version": prior_goal, "long_goal": existing["long_goal"], "mission": existing["mission"]}
            agents[aid] = {
                **profile,
                "status": str(existing.get("status") or "idle") if str(existing.get("status") or "idle") in _VALID_STATUSES else "idle",
                "progress_summary": str(existing.get("progress_summary") or "")[:1000],
                "artifact_refs": list(existing.get("artifact_refs") or [])[:100],
                "evidence_refs": list(existing.get("evidence_refs") or [])[:100],
                "blockers": list(existing.get("blockers") or [])[:30],
                "next_proposed_step": str(existing.get("next_proposed_step") or "")[:500],
                "last_checkpoint": str(existing.get("last_checkpoint") or ""),
                "updated_at": str(existing.get("updated_at") or now),
                "planned": True,
            }
        # Removed/unused roles are retained for history but never presented as active.
        for aid, state in list(agents.items()):
            if aid not in planned_ids and isinstance(state, dict):
                state["planned"] = False
        data["profile_version"] = max(int(data.get("profile_version") or 1), 1)
        data["updated_at"] = now
        _atomic_save(data, root)
        return data


def _clean_refs(values: Any) -> list[str]:
    if isinstance(values, (str, Path)):
        values = [values]
    if not isinstance(values, (list, tuple, set)):
        return []
    out: list[str] = []
    for value in values:
        raw = str(value or "").strip().replace("\\", "/")
        if not raw:
            continue
        posix, windows = PurePosixPath(raw), PureWindowsPath(raw)
        if posix.is_absolute() or windows.is_absolute() or windows.drive or ".." in posix.parts:
            continue
        if raw not in out:
            out.append(raw[:500])
    return out[:100]


def record_agent_event(
    project_id: str,
    workspace: str | Path,
    agent_id: str,
    status: str,
    *,
    progress_summary: str = "",
    artifact_refs: Any = None,
    evidence_refs: Any = None,
    blockers: Any = None,
    next_proposed_step: str = "",
    event_type: str = "progress",
) -> dict[str, Any]:
    """Persist one state transition and append a small audit event."""
    aid = get_goal_profile(agent_id)["agent_id"]
    normalized_status = str(status or "").strip().lower()
    if normalized_status not in _VALID_STATUSES:
        raise ValueError(f"Unsupported project agent status: {status}")
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    clean_artifacts = _clean_refs(artifact_refs)
    clean_evidence = _clean_refs(evidence_refs)
    with _LOCK, advisory_file_lock(_ledger_lock_path(workspace), timeout=15.0):
        data = _load_unlocked(project_id, workspace)
        state = data.setdefault("agents", {}).get(aid)
        if not isinstance(state, dict) or not state.get("planned", True):
            raise PermissionError(f"Agent {aid!r} is not in this project's registered roster.")
        state.update({
            "status": normalized_status,
            "progress_summary": str(progress_summary or "")[:1000],
            "artifact_refs": clean_artifacts,
            "evidence_refs": clean_evidence,
            "blockers": [str(item)[:500] for item in (blockers or []) if str(item or "").strip()][:30]
                if isinstance(blockers, (list, tuple, set)) else [],
            "next_proposed_step": str(next_proposed_step or "")[:500],
            "last_checkpoint": now,
            "updated_at": now,
        })
        event = {
            "event_id": uuid.uuid4().hex,
            "project_id": str(project_id),
            "agent_id": aid,
            "goal_version": int(state.get("goal_version") or 1),
            "event_type": str(event_type or "progress")[:80],
            "status": normalized_status,
            "summary": str(progress_summary or "")[:500],
            "artifact_refs": clean_artifacts,
            "evidence_refs": clean_evidence,
            "created_at": now,
        }
        events = data.setdefault("events", [])
        events.append(event)
        if len(events) > MAX_EVENTS:
            del events[:-MAX_EVENTS]
        data["updated_at"] = now
        _atomic_save(data, workspace)
        return event


def record_project_handoff(
    project_id: str,
    workspace: str | Path,
    handoff: dict[str, Any],
) -> dict[str, Any]:
    """Append a validated handoff without mutating either agent's permissions."""
    from core.studio.typed_handoff import validate_typed_handoff

    with _LOCK, advisory_file_lock(_ledger_lock_path(workspace), timeout=15.0):
        data = _load_unlocked(project_id, workspace)
        registered = {
            aid for aid, state in data.get("agents", {}).items()
            if isinstance(state, dict) and state.get("planned", True)
        }
        ok, reason = validate_typed_handoff(
            handoff,
            expected_project_id=str(project_id),
            registered_agent_ids=registered,
        )
        if not ok:
            raise PermissionError(reason)
        source = str(handoff["from_agent_id"])
        source_state = data["agents"].get(source) or {}
        if int(handoff.get("goal_version") or 0) != int(source_state.get("goal_version") or 0):
            raise ValueError("Handoff goal version is stale for its source agent.")
        row = dict(handoff)
        row["artifact_refs"] = _clean_refs(row.get("artifact_refs"))
        row["evidence_refs"] = _clean_refs(row.get("evidence_refs"))
        handoffs = data.setdefault("handoffs", [])
        handoffs.append(row)
        if len(handoffs) > MAX_HANDOFFS:
            del handoffs[:-MAX_HANDOFFS]
        events = data.setdefault("events", [])
        events.append({
            "event_id": uuid.uuid4().hex,
            "project_id": str(project_id),
            "agent_id": source,
            "goal_version": int(handoff["goal_version"]),
            "event_type": "typed_handoff",
            "status": str(handoff["status"]),
            "summary": str(handoff.get("summary") or "")[:500],
            "artifact_refs": row["artifact_refs"],
            "evidence_refs": row["evidence_refs"],
            "created_at": str(handoff.get("created_at") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
        })
        if len(events) > MAX_EVENTS:
            del events[:-MAX_EVENTS]
        data["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        _atomic_save(data, workspace)
        return row


def request_goal_change(
    project_id: str,
    workspace: str | Path,
    agent_id: str,
    new_goal: str,
    *,
    approved_by_user: bool = False,
) -> dict[str, Any]:
    """Change a goal only through an explicit user-approved version bump."""
    if not approved_by_user:
        raise PermissionError("Agent goals cannot change without explicit user approval.")
    goal = str(new_goal or "").strip()
    if len(goal) < 8 or len(goal) > 1200:
        raise ValueError("A goal change must contain 8–1200 characters.")
    profile = get_goal_profile(agent_id)
    aid = profile["agent_id"]
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with _LOCK, advisory_file_lock(_ledger_lock_path(workspace), timeout=15.0):
        data = _load_unlocked(project_id, workspace)
        state = data.setdefault("agents", {}).get(aid)
        if not isinstance(state, dict) or not state.get("planned", True):
            raise PermissionError(f"Agent {aid!r} is not in this project's registered roster.")
        prior_version = int(state.get("goal_version") or profile["goal_version"])
        state["long_goal"] = goal
        state["mission"] = goal
        state["goal_version"] = prior_version + 1
        state["updated_at"] = now
        event = {
            "event_id": uuid.uuid4().hex,
            "project_id": str(project_id),
            "agent_id": aid,
            "goal_version": prior_version + 1,
            "event_type": "user_approved_goal_change",
            "status": str(state.get("status") or "idle"),
            "summary": "Goal updated after explicit user approval.",
            "artifact_refs": [],
            "evidence_refs": [],
            "created_at": now,
        }
        data.setdefault("events", []).append(event)
        data["events"] = data["events"][-MAX_EVENTS:]
        data["updated_at"] = now
        _atomic_save(data, workspace)
        return event
