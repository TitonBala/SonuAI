"""core/session/lifecycle.py — Active/Deactive Lifecycle Circle (v1.5.8).

Governs the full agent power circle requested by the user:
  1. When Agent is ACTIVE (ON):
     - Title-bar Close (X) does NOT terminate the process; instead the main
       window hides to the bottom-right mini-dock + system tray while the
       live agent stays active.
     - State `agent_active = True` is fsync-persisted immediately AND
       Windows HKCU Run autostart (`--autostart`) is armed immediately, so
       even after a sudden power outage / PC shutdown, the next boot
       automatically launches Sonu AI in ACTIVE mode.
  2. When Agent is DEACTIVE (OFF):
     - Everything is 100% powered off (mic closed, session closed, wake-word
       stopped, text composer locked).
     - State `agent_active = False` is fsync-persisted immediately AND
       Windows HKCU Run autostart is removed immediately.
     - Title-bar Close (X) terminates the entire application completely,
       and after a shutdown / power outage / reboot the agent stays OFF.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Sequence


def _default_profile_path() -> Path:
    import user_profile as up
    return up.PROFILE_PATH


def atomic_write_json_fsync(path: Path, data: dict) -> None:
    """Write JSON atomically with fsync so sudden power loss cannot lose state."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(payload)
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass
    os.replace(tmp, path)


def read_persisted_agent_active(
    profile_path: Path | None = None,
    default: bool = True,
) -> bool:
    """Return persisted `agent_active` flag (`default=True` on first install)."""
    p = profile_path or _default_profile_path()
    try:
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and "agent_active" in raw:
                return bool(raw["agent_active"])
    except Exception:
        pass
    return bool(default)


def sync_windows_autostart(active: bool) -> bool:
    """Enable HKCU Run (`--autostart`) when active=True; remove when False."""
    try:
        from actions import autostart as _as
        if active:
            cmd = _as._launch_command(autostart_flag=True)
            _as._set_run(cmd)
            return True
        else:
            _as._del_run()
            return True
    except Exception:
        # Non-Windows test runners or restricted sandboxes degrade gracefully.
        return False


def persist_agent_active(
    active: bool,
    profile_path: Path | None = None,
    sync_registry: bool = True,
) -> bool:
    """Persist `agent_active` with fsync AND sync Windows boot autostart."""
    p = profile_path or _default_profile_path()
    ok = False
    try:
        existing: dict = {}
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                existing = raw
        existing["agent_active"] = bool(active)
        atomic_write_json_fsync(p, existing)
        ok = True
    except Exception as exc:
        print(f"[Lifecycle] ⚠️ persist_agent_active failed: {exc}")
    if sync_registry:
        sync_windows_autostart(bool(active))
    return ok


def close_action_for_power(agent_active: bool) -> str:
    """Pure policy: what Title-Bar Close (X) must do given current agent state."""
    return "minimize_bottom_right" if bool(agent_active) else "quit_completely"


def should_abort_autostart_boot(
    argv: Sequence[str] | None,
    persisted_active: bool,
) -> bool:
    """If Windows launched `--autostart` while `agent_active` is False, exit."""
    args = tuple(argv or ())
    return ("--autostart" in args) and (not bool(persisted_active))
