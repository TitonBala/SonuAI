"""Typed, project-scoped agent handoff records with no permission escalation."""
from __future__ import annotations

import time
import uuid
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from core.studio.goal_agent_registry import agent_id_for_stage, get_goal_profile

_HANDOFF_STATUSES = {"working", "waiting", "blocked", "review_needed", "done"}


def _refs(values: Any) -> list[str]:
    if isinstance(values, (str, Path)):
        values = [values]
    if not isinstance(values, (list, tuple, set)):
        return []
    result = []
    for raw_item in values:
        raw = str(raw_item or "").strip().replace("\\", "/")
        if not raw:
            continue
        posix, windows = PurePosixPath(raw), PureWindowsPath(raw)
        if posix.is_absolute() or windows.is_absolute() or windows.drive or ".." in posix.parts:
            raise ValueError("Handoff references must be relative paths inside the project workspace.")
        norm = posix.as_posix()
        if norm not in result:
            result.append(norm[:500])
    return result[:100]


def create_typed_handoff(
    *,
    project_id: str,
    from_agent_id: str,
    to_agent_id: str,
    status: str,
    summary: str,
    goal_version: int,
    artifact_refs: Any = None,
    evidence_refs: Any = None,
    blockers: Any = None,
    next_proposed_step: str = "",
) -> dict[str, Any]:
    """Build a typed handoff after validating both registered roles.

    Handoffs carry work/evidence only. They cannot edit goal profiles, change
    ownership scopes, approve Charters, or grant tool capabilities.
    """
    pid = str(project_id or "").strip()
    if not pid:
        raise ValueError("project_id is required for an agent handoff.")
    source = agent_id_for_stage(from_agent_id)
    target = agent_id_for_stage(to_agent_id)
    if source == target:
        raise ValueError("A handoff must target a different registered agent.")
    get_goal_profile(source)
    get_goal_profile(target)
    normalized_status = str(status or "").strip().lower()
    if normalized_status not in _HANDOFF_STATUSES:
        raise ValueError(f"Unsupported handoff status: {status}")
    version = int(goal_version)
    if version <= 0:
        raise ValueError("goal_version must be positive.")
    clean_blockers = blockers if isinstance(blockers, (list, tuple, set)) else []
    return {
        "handoff_id": uuid.uuid4().hex,
        "schema_version": 1,
        "project_id": pid,
        "from_agent_id": source,
        "to_agent_id": target,
        "goal_version": version,
        "status": normalized_status,
        "summary": str(summary or "")[:1000],
        "artifact_refs": _refs(artifact_refs),
        "evidence_refs": _refs(evidence_refs),
        "blockers": [str(item)[:500] for item in clean_blockers if str(item or "").strip()][:30],
        "next_proposed_step": str(next_proposed_step or "")[:500],
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def validate_typed_handoff(
    handoff: dict[str, Any],
    *,
    expected_project_id: str | None = None,
    registered_agent_ids: set[str] | None = None,
) -> tuple[bool, str]:
    """Validate data shape and project/roster membership; never mutates state."""
    if not isinstance(handoff, dict) or int(handoff.get("schema_version") or 0) != 1:
        return False, "Unsupported handoff schema."
    pid = str(handoff.get("project_id") or "")
    if not pid or (expected_project_id is not None and pid != str(expected_project_id)):
        return False, "Handoff project identity mismatch."
    source = agent_id_for_stage(str(handoff.get("from_agent_id") or ""))
    target = agent_id_for_stage(str(handoff.get("to_agent_id") or ""))
    if source == target:
        return False, "Handoff source and target must differ."
    try:
        get_goal_profile(source)
        get_goal_profile(target)
    except KeyError:
        return False, "Handoff includes an unregistered role."
    if registered_agent_ids is not None and not {source, target}.issubset(registered_agent_ids):
        return False, "Handoff role is not registered for this project."
    if str(handoff.get("status") or "").lower() not in _HANDOFF_STATUSES:
        return False, "Handoff status is invalid."
    try:
        version = int(handoff.get("goal_version") or 0)
        if version <= 0:
            return False, "Handoff goal version must be positive."
        _refs(handoff.get("artifact_refs"))
        _refs(handoff.get("evidence_refs"))
    except (TypeError, ValueError, OverflowError) as exc:
        return False, f"Handoff payload is invalid: {exc}"
    for key in ("summary", "next_proposed_step"):
        if not isinstance(handoff.get(key, ""), str):
            return False, f"Handoff {key} must be text."
    return True, ""
