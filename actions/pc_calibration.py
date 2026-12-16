"""actions/pc_calibration.py — Tool interface for SONU AI PC Calibration (`v2.5.8`)."""
from __future__ import annotations

from typing import Any
from core.device.pc_calibrator import (
    load_pc_calibration,
    run_full_pc_calibration,
    _pc_inventory_enabled,
    resolve_calibrated_app,
    resolve_calibrated_file,
)


def pc_calibration(
    parameters: dict[str, Any] | None = None,
    response: Any = None,
    player: Any = None,
    session_memory: Any = None,
) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    query = str(params.get("query") or "").strip()
    category = str(params.get("category") or "").strip()

    if not _pc_inventory_enabled():
        return (
            "PC inventory is disabled in Settings → Privacy. Enable local PC inventory "
            "before scanning or sharing app/file names with Sonu."
        )

    if action in ("calibrate", "recalibrate", "scan", "refresh"):
        snap = run_full_pc_calibration(persist_to_memory=True)
        if snap.get("consent_required"):
            return "PC inventory was not collected because its Privacy opt-in is OFF."
        top_apps = ", ".join(a["name"] for a in (snap.get("apps") or [])[:20])
        return (
            f"Complete PC Calibration finished in {snap.get('duration_ms', 0)}ms: "
            f"saved {snap.get('apps_count', 0)} installed apps, "
            f"{snap.get('files_count', 0)} essential files, and "
            f"{snap.get('workspaces_count', 0)} user folders into memory. "
            f"Sample apps: {top_apps}"
        )

    snap = load_pc_calibration() or run_full_pc_calibration(persist_to_memory=True)
    if snap.get("consent_required"):
        return "PC inventory was not collected because its Privacy opt-in is OFF."

    if action in ("find_app", "app"):
        hit = resolve_calibrated_app(query)
        if not hit:
            return f"No calibrated app matched '{query}'. Try action='calibrate' to rescan newly installed apps."
        return (
            f"Calibrated App Found: {hit['name']} | "
            f"kind={hit['launch_kind']} | target={hit['launch_target']}"
        )

    if action in ("find_file", "file", "search_files", "find"):
        hits = resolve_calibrated_file(query, category=category, limit=10)
        if not hits:
            return f"No calibrated file or workspace matched '{query}'."
        rows = [f"- {h.get('name')} ({h.get('kind')}) -> {h.get('path')}" for h in hits]
        return "Calibrated PC Files/Folders:\n" + "\n".join(rows)

    sys_i = snap.get("system") or {}
    app_list = ", ".join(a["name"] for a in (snap.get("apps") or [])[:30])
    file_list = ", ".join(f"{f['name']} [{f['folder']}]" for f in (snap.get("files") or [])[:12])
    return (
        f"PC Calibration Active ({snap.get('calibrated_at', '')}): "
        f"{snap.get('apps_count', 0)} apps, {snap.get('files_count', 0)} files, "
        f"{snap.get('workspaces_count', 0)} folders on "
        f"{sys_i.get('screen_width', 1920)}x{sys_i.get('screen_height', 1080)} display.\n"
        f"Installed Apps: {app_list}\n"
        f"Recent Files: {file_list}"
    )
