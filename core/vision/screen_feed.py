"""Live-screen feed policy (v1.5.6 — INV-3 invariant core).

The agent sees the screen LIVE every SCREEN_WATCH_S. The user gets a
privacy switch (Settings -> Privacy): OFF stops the frames entirely while
voice/text keep working. Decision logic lives HERE so it is unit-testable
without a screen, a session, or a display.

Default is ON (visible) — seeing the screen is core to how the agent
follows instructions; the switch is explicit in Settings.
"""
SCREEN_WATCH_S = 2.5          # one frame every 2.5 s (v1.5.2 contract)
FRAME_TIMEOUT_S = 6.0         # send_realtime_input watchdog


def screen_visible_from_profile(profile: dict | None) -> bool:
    """Missing key = ON (back-compat with profiles made before the toggle)."""
    if not isinstance(profile, dict):
        return True
    return bool(profile.get("privacy_screen_visible", True))


def should_send_frame(*, agent_off: bool, screen_visible: bool,
                      reconnecting: bool, has_session: bool) -> bool:
    """The single decision point the watch loop uses (INV-3)."""
    if agent_off or not screen_visible or reconnecting or not has_session:
        return False
    return True
