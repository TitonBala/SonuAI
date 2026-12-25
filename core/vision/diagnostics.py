"""Non-invasive diagnostics for SonuAI's existing screen/camera input routes.

This module never opens a screen, webcam, or phone camera. It reports consent,
source pins, dependencies, and whether an already-ingested mobile frame is
fresh enough for an explicit inspection request.
"""
from __future__ import annotations

import importlib.util
from typing import Any


_SOURCE_NAMES = {
    "desktop": "PC desktop screen",
    "mobile_screen": "paired phone screen",
    "webcam": "PC webcam",
    "mobile_camera_front": "paired phone front camera",
    "mobile_camera_back": "paired phone rear camera",
}


def _dependency_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def vision_status_snapshot(*, profile: dict[str, Any] | None = None, bridge=None) -> dict[str, Any]:
    """Return a source/consent snapshot without triggering device capture.

    The mobile-frame status reads metadata only; image bytes are neither copied
    into the result nor sent to a provider.
    """
    try:
        import user_profile as _up
        current_profile = profile if isinstance(profile, dict) else _up.get_profile()
    except Exception:
        current_profile = profile if isinstance(profile, dict) else {}
    current_profile = current_profile if isinstance(current_profile, dict) else {}

    try:
        from core.privacy import privacy_snapshot
        privacy = privacy_snapshot(current_profile)
    except Exception:
        privacy = {"screen": False, "camera": False, "cloud_vision": False}

    try:
        from core.vision.source_selection import selected_device_id, selected_source
        screen_source = selected_source(current_profile, "screen")
        camera_source = selected_source(current_profile, "camera")
        screen_device = selected_device_id(current_profile, "screen")
        camera_device = selected_device_id(current_profile, "camera")
    except Exception:
        screen_source, camera_source = "desktop", "webcam"
        screen_device = camera_device = ""

    if bridge is None:
        try:
            from core.mobile.mobile_bridge import get_mobile_bridge
            bridge = get_mobile_bridge()
        except Exception:
            bridge = None

    mobile_connected = False
    mobile_active_count = 0
    if bridge is not None:
        try:
            mobile_snapshot = bridge.get_status_snapshot()
            mobile_connected = bool(mobile_snapshot.get("connected"))
            mobile_active_count = max(0, int(mobile_snapshot.get("active_count") or 0))
        except Exception:
            pass

    def mobile_frame(source: str, allowed: bool, pinned_device: str) -> dict[str, Any]:
        if not allowed:
            return {"state": "capture_consent_off", "age_seconds": None}
        if bridge is None:
            return {"state": "mobile_bridge_unavailable", "age_seconds": None}
        status_getter = getattr(bridge, "get_latest_frame_status", None)
        if not callable(status_getter):
            return {"state": "diagnostics_unavailable", "age_seconds": None}
        try:
            result = status_getter(
                max_age_sec=4.5,
                source=source,
                device_id=pinned_device or None,
            )
            return {
                "state": str((result or {}).get("state") or "unavailable"),
                "age_seconds": (result or {}).get("age_seconds"),
            }
        except Exception:
            return {"state": "diagnostics_unavailable", "age_seconds": None}

    screen_dep = (
        screen_source == "mobile_screen"
        or _dependency_available("mss")
        or _dependency_available("pyautogui")
    )
    camera_dep = (
        camera_source.startswith("mobile_camera_")
        or _dependency_available("cv2")
    )

    screen_frame = None
    if screen_source == "mobile_screen":
        screen_frame = mobile_frame("mobile_screen", bool(privacy.get("screen")), screen_device)
    camera_frame = None
    if camera_source.startswith("mobile_camera_"):
        camera_frame = mobile_frame(camera_source, bool(privacy.get("camera")), camera_device)

    def inspection_state(kind: str, source: str, dependency_ok: bool, cached_frame: dict | None) -> str:
        if not privacy.get(kind, False):
            return "waiting_capture_consent"
        if not privacy.get("cloud_vision", False):
            return "waiting_cloud_vision_consent"
        if not dependency_ok:
            return "missing_local_dependency"
        if source.startswith("mobile_"):
            return "ready" if cached_frame and cached_frame.get("state") == "fresh" else "waiting_for_mobile_frame"
        # Do not open a device merely to answer a status query. Actual physical
        # availability can only be confirmed by the user's explicit inspection.
        return "available_on_explicit_request_unverified"

    mobile_inputs: dict[str, dict[str, Any]] = {}
    if bridge is not None:
        for source, consent_key in (
            ("mobile_screen", "screen"),
            ("mobile_camera_front", "camera"),
            ("mobile_camera_back", "camera"),
        ):
            mobile_inputs[source] = mobile_frame(source, bool(privacy.get(consent_key)), "")
    else:
        mobile_inputs = {
            name: {"state": "mobile_bridge_unavailable", "age_seconds": None}
            for name in ("mobile_screen", "mobile_camera_front", "mobile_camera_back")
        }

    live_source = str(current_profile.get("vision_live_source") or "off").strip().lower()
    if live_source not in {"off", "screen", "camera"}:
        live_source = "off"

    return {
        "capture_consent": {
            "screen": bool(privacy.get("screen", False)),
            "camera": bool(privacy.get("camera", False)),
            "cloud_vision": bool(privacy.get("cloud_vision", False)),
        },
        "screen": {
            "source": screen_source,
            "source_name": _SOURCE_NAMES.get(screen_source, "unknown source"),
            "device_pinned": bool(screen_device),
            "dependency_available": screen_dep,
            "state": inspection_state("screen", screen_source, screen_dep, screen_frame),
            "mobile_frame": screen_frame,
        },
        "camera": {
            "source": camera_source,
            "source_name": _SOURCE_NAMES.get(camera_source, "unknown source"),
            "device_pinned": bool(camera_device),
            "dependency_available": camera_dep,
            "state": inspection_state("camera", camera_source, camera_dep, camera_frame),
            "mobile_frame": camera_frame,
        },
        "mobile": {
            "connected": mobile_connected,
            "active_count": mobile_active_count,
            "inputs": mobile_inputs,
        },
        "live_source": live_source,
        "capture_started": False,
        "provider_contacted": False,
    }


def format_vision_status(snapshot: dict[str, Any]) -> str:
    """Format a concise, actionable and honest user-facing visual status report."""
    data = snapshot if isinstance(snapshot, dict) else {}
    consent = data.get("capture_consent") if isinstance(data.get("capture_consent"), dict) else {}
    lines = ["Vision input status (this check did not start capture or contact a provider):"]

    def _line(label: str, entry: dict[str, Any], kind: str) -> None:
        source_name = str(entry.get("source_name") or "unknown source")
        capture = "ON" if consent.get(kind) else "OFF"
        cloud = "ON" if consent.get("cloud_vision") else "OFF"
        state = str(entry.get("state") or "unknown")
        lines.append(f"- {label}: {source_name}; capture {capture}; cloud vision {cloud}; {state}.")

    screen = data.get("screen") if isinstance(data.get("screen"), dict) else {}
    camera = data.get("camera") if isinstance(data.get("camera"), dict) else {}
    _line("Screen", screen, "screen")
    _line("Camera", camera, "camera")
    lines.append(f"- Optional background/live feed: {data.get('live_source') or 'off'}.")

    mobile = data.get("mobile") if isinstance(data.get("mobile"), dict) else {}
    if mobile.get("connected"):
        lines.append(f"- Paired phone: connected ({int(mobile.get('active_count') or 0)} active device(s)).")
    else:
        lines.append("- Paired phone: not currently connected.")

    screen_source = str(screen.get("source") or "")
    if screen_source == "mobile_screen" and screen.get("state") == "waiting_for_mobile_frame":
        lines.append("  Next: open Sonu Mobile Connect on the phone and start Screen Share; accept Android's screen-capture prompt.")
    elif screen.get("state") == "waiting_capture_consent":
        lines.append("  Next: enable Screen capture in Settings → Privacy.")
    elif screen.get("state") == "waiting_cloud_vision_consent":
        lines.append("  Next: enable Cloud vision in Settings → Privacy before visual analysis can be sent.")
    elif screen.get("state") == "missing_local_dependency":
        lines.append("  Next: install the supported desktop-capture dependency; no fallback source was used.")

    camera_source = str(camera.get("source") or "")
    if camera_source.startswith("mobile_camera_") and camera.get("state") == "waiting_for_mobile_frame":
        facing = "Front" if camera_source.endswith("front") else "Back"
        lines.append(f"  Next: select the {facing.lower()} camera in Sonu Mobile Connect so a fresh phone frame is available.")
    elif camera.get("state") == "waiting_capture_consent":
        lines.append("  Next: enable Camera capture in Settings → Privacy.")
    elif camera.get("state") == "waiting_cloud_vision_consent":
        lines.append("  Next: enable Cloud vision in Settings → Privacy before visual analysis can be sent.")
    elif camera.get("state") == "missing_local_dependency":
        lines.append("  Next: install OpenCV for the selected PC webcam route; no alternate camera was opened.")

    return "\n".join(lines)
