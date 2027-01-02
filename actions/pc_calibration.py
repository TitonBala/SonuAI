"""actions/pc_calibration.py — Tool interface for SONU AI PC Calibration (`v2.5.8`)."""
from __future__ import annotations

import threading
from typing import Any

# Bounded synchronous wait inside the tool (v3.2.8): on huge/network
# PCs the scan can outlast any single wait, so the tool returns after
# this budget and the daemon thread finishes + saves in background.
# The scan itself is hard-deadlined inside run_full_pc_calibration.
_CALIB_SYNC_JOIN_S = 20.0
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
        _box: dict[str, Any] = {}

        def _run_scan() -> None:
            try:
                _box["snap"] = run_full_pc_calibration(persist_to_memory=True)
            except Exception as _e:  # never lose the worker silently
                _box["err"] = _e

        _th = threading.Thread(target=_run_scan, daemon=True,
                               name="pc-calibration-tool")
        _th.start()
        _th.join(_CALIB_SYNC_JOIN_S)
        if _th.is_alive():
            # v3.2.8: large/network PC — answer NOW, finish in
            # background (the scan is deadline-bounded and always
            # saves its snapshot when it lands).
            def _finish_bg() -> None:
                _th.join()
                _snap = _box.get("snap") or {}
                try:
                    if player is not None:
                        player.write_log(
                            "SYS: ✅ PC Calibration Complete (background) — "
                            f"indexed {_snap.get('apps_count', 0)} apps, "
                            f"{_snap.get('files_count', 0)} files & "
                            f"{_snap.get('workspaces_count', 0)} folders into memory.")
                except Exception:
                    pass

            threading.Thread(target=_finish_bg, daemon=True,
                             name="pc-calibration-tool-done").start()
            return (
                "PC Calibration is scanning in the background — this PC needs a "
                "longer scan. Sonu saves everything to memory automatically when "
                "it finishes (usually under a minute); ask again anytime to check."
            )
        if "err" in _box:
            return f"PC Calibration hit an error ({type(_box['err']).__name__}) and saved nothing. Ask Sonu to calibrate again, sir."
        snap = _box.get("snap") or {}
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
