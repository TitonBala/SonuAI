"""Live visual-feed policy (explicitly selected sources only).

Capture permission and cloud-transmission consent are separate settings. This
module owns no capture worker or storage; it is the shared fail-closed check
used by the existing desktop/mobile live-feed owner.
"""
from __future__ import annotations

SCREEN_WATCH_S = 2.5
FRAME_TIMEOUT_S = 6.0


def screen_visible_from_profile(profile: dict | None) -> bool:
    """Return screen permission; a fresh profile uses its ON default, malformed choices fail closed."""
    from core.privacy import is_enabled

    source = profile if isinstance(profile, dict) else {}
    return is_enabled("screen", profile=source)


def should_send_frame(
    *,
    agent_off: bool,
    screen_visible: bool,
    reconnecting: bool,
    has_session: bool,
    cloud_vision_enabled: bool = False,
    source: str = "screen",
    camera_visible: bool = False,
) -> bool:
    """Check lifecycle, source-specific capture and independent cloud consent.

    ``source`` accepts explicitly labelled desktop/mobile screens or cameras.
    Unknown source labels fail closed. Existing callers can pass screen/camera
    consent as booleans, while capture owners should still check consent before
    opening the device or reading a cached mobile frame.
    """
    if agent_off or reconnecting or not has_session or not cloud_vision_enabled:
        return False

    from core.privacy import frame_source_control

    control = frame_source_control(source)
    if control == "screen":
        return bool(screen_visible)
    if control == "camera":
        return bool(camera_visible)
    return False
