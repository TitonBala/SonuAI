# actions/media_control.py
# SonuAI — universal media/music control via global media keys
# (works with Spotify, YouTube, YouTube Music, VLC, Windows Media Player, ...)

_MEDIA_KEYS = {
    "play":         "play/pause media",
    "pause":        "play/pause media",
    "toggle":       "play/pause media",
    "play_pause":   "play/pause media",
    "next":         "next track",
    "skip":         "next track",
    "prev":         "prev track",
    "previous":     "prev track",
    "back":         "prev track",
    "volume_up":    "volume up",
    "vol_up":       "volume up",
    "volume_down":  "volume down",
    "vol_down":     "volume down",
    "mute":         "volume mute",
    "unmute":       "volume mute",
}

_HUMAN = {
    "play/pause media": "play/pause",
    "next track": "next track",
    "prev track": "previous track",
    "volume up": "volume up",
    "volume down": "volume down",
    "volume mute": "mute/unmute",
}


def media_control_action(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Control any playing media: play/pause, next/prev, volume."""
    params = parameters or {}
    action = str(params.get("action", "toggle")).lower().strip()

    # If Sonu's dedicated Pure iFrame YouTube player is currently open, apply
    # volume/mute/play/pause directly to the player first!
    try:
        from actions import youtube_video as _yt
        if _yt.is_player_active():
            if action in ("volume_up", "vol_up"):
                _, msg = _yt.set_player_volume(delta=15)
                return msg
            if action in ("volume_down", "vol_down"):
                _, msg = _yt.set_player_volume(delta=-15)
                return msg
            if action == "mute":
                _, msg = _yt.set_player_volume(mute=True)
                return msg
            if action == "unmute":
                _, msg = _yt.set_player_volume(mute=False)
                return msg
            if action in ("pause", "play", "toggle", "play_pause"):
                is_currently_paused = bool(_yt._PLAYER_STATE.get("paused", False))
                want_act = "pause" if (action == "pause" or (action in ("toggle", "play_pause") and not is_currently_paused)) else "resume"
                return _yt.youtube_video({"action": want_act}, player=player)
    except Exception:
        pass

    key = _MEDIA_KEYS.get(action)
    if not key:
        return ("Unknown media action, sir. Use: play | pause | toggle | next | "
                "prev | volume_up | volume_down | mute.")

    try:
        import keyboard
        keyboard.press_and_release(key)
    except Exception as e:
        return f"Could not press media key: {e}"

    return f"Pressed {_HUMAN.get(key, key)}, sir."
