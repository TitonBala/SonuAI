"""Fail-closed capability checks for project-agent tool boundaries.

A profile is a declarative allowlist; this module checks it at the point a
side-effect is requested and, when a project ledger exists, also confirms that
the role is part of this project and still has that capability. Path ownership
remains enforced separately by ``ownership_guard``.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from core.studio.goal_agent_registry import agent_id_for_stage, get_goal_profile


def require_agent_capability(
    project_id: str,
    workspace: str | Path,
    agent_id: str,
    capability: str,
    *,
    require_registered: bool = False,
) -> dict[str, Any]:
    """Authorize one named capability or raise ``PermissionError``.

    Governed projects must have a matching, planned ledger state when requested.
    If a ledger is present it is always checked, even for compatibility callers,
    so a corrupt or cross-project ledger cannot be silently ignored.
    """
    pid = str(project_id or "").strip()
    root = Path(workspace).expanduser().resolve()
    aid = agent_id_for_stage(agent_id)
    tool = str(capability or "").strip()
    if not pid or root == Path(root.anchor) or not tool:
        raise PermissionError("Project capability request is missing a safe project, workspace, or capability.")

    try:
        profile = get_goal_profile(aid)
    except KeyError as exc:
        raise PermissionError(f"Unknown project agent {aid!r}; capability denied.") from exc
    if tool not in {str(item) for item in (profile.get("allowed_tools") or [])}:
        raise PermissionError(f"Agent {aid!r} is not allowed to use capability {tool!r}.")

    from core.studio.project_agent_store import ledger_path, load_project_ledger

    path = ledger_path(root)
    if not path.exists():
        if require_registered:
            raise PermissionError(f"Agent {aid!r} is not registered in this project ledger.")
        return {"project_id": pid, "agent_id": aid, "capability": tool, "source": "profile"}

    ledger = load_project_ledger(pid, root)
    state = ledger.get("agents", {}).get(aid)
    if not isinstance(state, dict) or not state.get("planned"):
        raise PermissionError(f"Agent {aid!r} is not an active role in this project.")
    if tool not in {str(item) for item in (state.get("allowed_tools") or [])}:
        raise PermissionError(f"Project ledger does not grant {aid!r} capability {tool!r}.")
    return {
        "project_id": pid,
        "agent_id": aid,
        "capability": tool,
        "source": "project_ledger",
        "goal_version": int(state.get("goal_version") or 0),
    }


def require_project_agent_capability(
    project: dict[str, Any],
    workspace: str | Path,
    agent_id: str,
    capability: str,
) -> dict[str, Any]:
    """Convenience wrapper for runtime call sites with a project record."""
    p = dict(project or {})
    return require_agent_capability(
        str(p.get("id") or ""),
        workspace,
        agent_id,
        capability,
        require_registered=bool(p.get("charter_required")),
    )
