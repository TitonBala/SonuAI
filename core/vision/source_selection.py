"""User-selected visual source routing; source selection is not consent.

A selected source is a pin. Capture code must stop/report unavailable when the
pinned source is stale or disconnected rather than silently substituting a
screen for a camera (or one phone/camera for another).
"""
from __future__ import annotations

from typing import Any
import threading


_PIN_LOCK = threading.RLock()

_SCREEN_LABELS = {
    "desktop": frozenset({"desktop"}),
    "mobile_screen": frozenset({"screen", "mobile_screen"}),
}
_CAMERA_LABELS = {
    "webcam": frozenset(),
    "mobile_camera_front": frozenset({"camera_front", "mobile_camera_front"}),
    "mobile_camera_back": frozenset({"camera_back", "mobile_camera_back"}),
}


def selected_source(profile: dict[str, Any] | None, kind: str) -> str:
    profile = profile if isinstance(profile, dict) else {}
    kind = str(kind or "").strip().lower()
    if kind == "screen":
        value = str(profile.get("vision_screen_source") or "desktop").strip().lower()
        return value if value in _SCREEN_LABELS else "desktop"
    if kind == "camera":
        value = str(profile.get("vision_camera_source") or "webcam").strip().lower()
        return value if value in _CAMERA_LABELS else "webcam"
    return ""


def selected_device_id(profile: dict[str, Any] | None, kind: str) -> str:
    profile = profile if isinstance(profile, dict) else {}
    key = "vision_screen_device_id" if str(kind).lower() == "screen" else "vision_camera_device_id"
    return str(profile.get(key) or "").strip()


def remember_mobile_device_if_unset(kind: str, source: str, device_id: str) -> str:
    """Persist and verify the first observed device for an unqualified pin.

    Returning an empty string means the exact device could not be pinned
    durably; callers must then reject the frame instead of treating a best-
    effort in-memory choice as a stable privacy boundary.
    """
    clean_id = str(device_id or "").strip()
    kind = str(kind or "").strip().lower()
    expected_source = str(source or "").strip().lower()
    if (
        not clean_id
        or kind not in {"screen", "camera"}
        or len(clean_id) > 96
        or not all(ch.isalnum() or ch in "._:-" for ch in clean_id)
    ):
        return ""
    field = "vision_screen_device_id" if kind == "screen" else "vision_camera_device_id"
    with _PIN_LOCK:
        try:
            import user_profile as _up
            profile = _up.get_profile()
            if selected_source(profile, kind) != expected_source:
                return ""
            current = selected_device_id(profile, kind)
            if current:
                return current
            _up.save_profile({field: clean_id})
            persisted = _up.get_profile()
            if (
                selected_source(persisted, kind) != expected_source
                or selected_device_id(persisted, kind) != clean_id
            ):
                return ""
            return clean_id
        except Exception:
            return ""


def mobile_source_aliases(source: str) -> frozenset[str]:
    source = str(source or "").strip().lower().replace("-", "_").replace(" ", "_")
    if source in _SCREEN_LABELS:
        return _SCREEN_LABELS[source]
    if source in _CAMERA_LABELS:
        return _CAMERA_LABELS[source]
    # Compatibility selector for callers that intentionally ask for any phone
    # camera, but strict source pins should use a front/back selector instead.
    if source in {"camera", "mobile_camera"}:
        return frozenset({"camera", "camera_front", "camera_back", "mobile_camera", "mobile_camera_front", "mobile_camera_back"})
    if source in {"photo", "mobile_photo"}:
        return frozenset({"photo", "mobile_photo", "mobile_camera"})
    return frozenset({source}) if source else frozenset()


def source_control(source: str) -> str | None:
    try:
        from core.privacy import frame_source_control
        return frame_source_control(source)
    except Exception:
        return None

def next_live_source(current: str) -> str:
    """Cycle for the 👁 Vision chip: off -> screen -> camera -> off."""
    cur = str(current or "off").strip().lower()
    return {"off": "screen", "screen": "camera", "camera": "off"}.get(cur, "off")
