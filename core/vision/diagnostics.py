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
    "request_driven": "source requested for this one-shot inspection",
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

    # Report the sources generic one-shot requests will actually use. Explicit
    # PC/phone wording may override a pin for that single request without saving it.
    try:
        from core.vision.source_selection import selected_device_id, selected_source
        screen_source = selected_source(current_profile, "screen")
        camera_source = selected_source(current_profile, "camera")
        screen_device = selected_device_id(current_profile, "screen") if screen_source == "mobile_screen" else ""
        camera_device = selected_device_id(current_profile, "camera") if camera_source.startswith("mobile_camera_") else ""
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
    mobile_primary: dict[str, Any] = {}
    if bridge is not None:
        try:
            mobile_snapshot = bridge.get_status_snapshot()
            mobile_connected = bool(mobile_snapshot.get("connected"))
            mobile_active_count = max(0, int(mobile_snapshot.get("active_count") or 0))
            primary = mobile_snapshot.get("primary_device")
            mobile_primary = primary if isinstance(primary, dict) else {}
        except Exception:
            pass

    def mobile_frame(source: str, allowed: bool, pinned_device: str) -> dict[str, Any]:
        source_low = str(source or "").lower()
        if source_low == "mobile_screen":
            stream_active = bool(mobile_primary.get("screen_sharing"))
        else:
            facing = str(mobile_primary.get("camera_facing") or "off").strip().lower()
            requested_facing = source_low.rsplit("_", 1)[-1]
            stream_active = facing == requested_facing and facing in {"front", "back"}
        if not allowed:
            return {
                "state": "capture_permission_off",
                "age_seconds": None,
                "os_capture_active": stream_active,
            }
        if bridge is None:
            return {"state": "mobile_bridge_unavailable", "age_seconds": None, "os_capture_active": stream_active}
        status_getter = getattr(bridge, "get_latest_frame_status", None)
        if not callable(status_getter):
            return {"state": "diagnostics_unavailable", "age_seconds": None, "os_capture_active": stream_active}
        try:
            result = status_getter(
                max_age_sec=4.5,
                source=source,
                device_id=pinned_device or None,
            )
            return {
                "state": str((result or {}).get("state") or "unavailable"),
                "age_seconds": (result or {}).get("age_seconds"),
                "os_capture_active": stream_active,
            }
        except Exception:
            return {
                "state": "diagnostics_unavailable",
                "age_seconds": None,
                "os_capture_active": stream_active,
            }

    # A mobile source does not need the desktop capture dependency. Report the
    # dependency for the selected source rather than the unused local fallback.
    screen_dep = screen_source != "desktop" or _dependency_available("mss")
    camera_dep = camera_source != "webcam" or _dependency_available("cv2")

    screen_frame = None
    if screen_source == "mobile_screen":
        screen_frame = mobile_frame("mobile_screen", bool(privacy.get("screen")), screen_device)
    camera_frame = None
    if camera_source.startswith("mobile_camera_"):
        camera_frame = mobile_frame(camera_source, bool(privacy.get("camera")), camera_device)

    def inspection_state(kind: str, source: str, dependency_ok: bool, cached_frame: dict | None) -> str:
        if not privacy.get(kind, False):
            return "capture_permission_off"
        if not privacy.get("cloud_vision", False):
            return "waiting_cloud_vision_consent"
        if not dependency_ok:
            return "missing_local_dependency"
        if source.startswith("mobile_"):
            if bridge is None:
                return "mobile_bridge_unavailable"
            if not mobile_connected:
                return "mobile_phone_not_connected"
            if cached_frame and cached_frame.get("state") == "fresh":
                return "fresh_mobile_frame_available"
        # A status query never opens hardware. Readiness here means the
        # permission/provider/dependency gates are set; the user's next
        # explicit request is the first real hardware verification.
        return "ready_for_explicit_request_unverified"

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
            "request_driven": True,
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
            "screen_capture_active": bool(mobile_primary.get("screen_sharing")),
            "camera_facing": str(mobile_primary.get("camera_facing") or "off").strip().lower(),
            "camera_capture_active": str(mobile_primary.get("camera_facing") or "off").strip().lower() in {"front", "back"},
        },
        "live_source": live_source,
        "capture_started": False,
        "status_query_started_capture": False,
        "provider_contacted": False,
    }


def format_vision_status(snapshot: dict[str, Any]) -> str:
    """Format a concise, actionable and honest user-facing visual status report."""
    data = snapshot if isinstance(snapshot, dict) else {}
    consent = data.get("capture_consent") if isinstance(data.get("capture_consent"), dict) else {}
    lines = ["Vision readiness (refresh does not capture or contact a provider):"]

    def _line(label: str, entry: dict[str, Any], kind: str) -> None:
        source_name = str(entry.get("source_name") or "request-driven source")
        permission = "ON · request only" if consent.get(kind) else "OFF"
        cloud = "ON" if consent.get("cloud_vision") else "OFF"
        state = str(entry.get("state") or "unknown")
        state_label = {
            "capture_permission_off": "capture permission is off",
            "waiting_cloud_vision_consent": "cloud vision permission is off",
            "missing_local_dependency": "local capture dependency missing",
            "ready_for_explicit_request_unverified": "ready to try; hardware not probed",
            "fresh_mobile_frame_available": "fresh phone frame available",
            "mobile_phone_not_connected": "selected paired phone is not connected",
            "mobile_bridge_unavailable": "mobile bridge unavailable",
        }.get(state, state.replace("_", " "))
        lines.append(
            f"- {label}: {source_name}; permission {permission}; cloud vision {cloud}; {state_label}."
        )

    screen = data.get("screen") if isinstance(data.get("screen"), dict) else {}
    camera = data.get("camera") if isinstance(data.get("camera"), dict) else {}
    _line("Screen", screen, "screen")
    _line("Camera", camera, "camera")
    live_source = str(data.get("live_source") or "off")
    lines.append(
        f"- Background AI feed setting: {live_source}; this status check does not start or verify a desktop feed."
        if live_source != "off"
        else "- Background AI feed setting: off."
    )

    mobile = data.get("mobile") if isinstance(data.get("mobile"), dict) else {}
    if mobile.get("connected"):
        lines.append(f"- Paired phone: connected ({int(mobile.get('active_count') or 0)} active device(s)).")
        mobile_inputs = mobile.get("inputs") if isinstance(mobile.get("inputs"), dict) else {}
        camera_facing = str(mobile.get("camera_facing") or "off").strip().lower()
        camera_source = (
            f"mobile_camera_{camera_facing}"
            if camera_facing in {"front", "back"}
            else ""
        )
        if not camera_source:
            camera_source = next(
                (
                    candidate for candidate in ("mobile_camera_front", "mobile_camera_back")
                    if isinstance(mobile_inputs.get(candidate), dict)
                    and mobile_inputs[candidate].get("state") == "fresh"
                ),
                "mobile_camera_front",
            )
        for source, label in (("mobile_screen", "phone screen"), (camera_source, "phone camera")):
            state = mobile_inputs.get(source) if isinstance(mobile_inputs.get(source), dict) else {}
            state_name = str(state.get("state") or "unavailable")
            active = bool(state.get("os_capture_active"))
            age = state.get("age_seconds")
            if active and state_name == "capture_permission_off":
                lines.append(f"- {label}: Android OS capture is active, but SonuAI permission is OFF; no frame was read.")
            elif active and state_name == "fresh":
                lines.append(f"- {label}: Android OS capture is active; a fresh frame is available ({age}s old).")
            elif active:
                lines.append(f"- {label}: Android OS capture is active, but no fresh frame is available ({state_name}).")
            elif state_name == "fresh":
                lines.append(f"- {label}: recent one-shot frame is available ({age}s old); the live OS capture is not active now.")
            elif state_name == "capture_permission_off":
                lines.append(f"- {label}: SonuAI capture permission is OFF; the Android capture prompt has not been checked.")
            else:
                lines.append(f"- {label}: no fresh frame; Android OS access has not been confirmed by a capture request ({state_name}).")
    else:
        lines.append("- Paired phone: not currently connected; phone sources need an active paired connection.")

    if screen.get("state") == "waiting_cloud_vision_consent" or camera.get("state") == "waiting_cloud_vision_consent":
        lines.append("  Next: enable Cloud vision in Settings → Privacy before sending an image for AI analysis.")
    if screen.get("state") == "capture_permission_off":
        lines.append("  Next: enable Screen permission in Settings → Privacy; this still captures only after you ask or turn on Live Screen.")
    if camera.get("state") == "capture_permission_off":
        lines.append("  Next: enable Camera permission in Settings → Privacy; this still captures only after you ask.")
    if screen.get("state") == "missing_local_dependency":
        lines.append("  PC screen capture needs the supported desktop-capture dependency; a phone screen can be requested separately when paired.")
    if camera.get("state") == "missing_local_dependency":
        lines.append("  PC webcam capture needs OpenCV; a paired-phone camera can be requested separately.")
    lines.append(
        "- A real device capture is verified only when you make an explicit inspection request. Phone capture also requires Android's own Screen Share or camera prompt."
    )

    return "\n".join(lines)
