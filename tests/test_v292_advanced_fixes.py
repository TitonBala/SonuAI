"""Regression tests for the v2.9.2 user-report round:

- computer_control gains a real close_window action (the model calling it
  used to get "Unknown computer_control action").
- Camera preview window opens ONLY on explicit preview asks — looking /
  turning the camera on is silent (user directive).
- Pure iframe YouTube player: never redirects into the full watch page;
  embed-blocked videos fall back to another upload or a clean in-shell
  notice; nocookie embed; keyboard shortcuts; window closes at track end.
- Screen vision reliability: non-visual bypass only for clear small-talk;
  live-feed voice gates relaxed; dedup heartbeat 10s.
- Offline brain (memory-grounded) + tinyASR offline ears tap in main.py.
- Frame-based conversation bubbles: records, streaming, YOU-above-stream.
"""

import inspect
import types
from collections import deque


# ── close_window ────────────────────────────────────────────────────────

def test_close_window_dispatch_returns_honest_string():
    from actions.computer_control import computer_control

    out = computer_control({"action": "close_window", "title": "__no_such_window_xyz__"})
    assert isinstance(out, str) and len(out) > 5


def test_close_window_declared_in_tool_description():
    import pathlib

    src = pathlib.Path("main.py").read_text(encoding="utf-8")
    assert "close_window" in src


# ── camera preview gating ───────────────────────────────────────────────

def test_preview_window_only_for_explicit_preview_actions():
    import pathlib

    src = pathlib.Path("actions/vision_gesture.py").read_text(encoding="utf-8")
    gate = src[src.index("Preview WINDOW only"):]
    block = gate[:600]
    assert "open_vision_preview()" in block
    assert '"preview"' in block
    # the start/on actions no longer open the window themselves
    assert 'action in ("start_camera", "camera_on", "open_camera", "enable_camera", "turn_on_camera", "preview") and player' not in src


def test_camera_on_in_settings_does_not_open_preview():
    import pathlib

    src = pathlib.Path("actions/computer_settings.py").read_text(encoding="utf-8")
    seg = src[src.index('action in ("camera_on", "open_camera", "start_camera"):'):]
    seg = seg[:600]
    assert "open_vision_preview" not in seg


# ── YouTube iframe player ───────────────────────────────────────────────

def test_player_never_redirects_to_watch_page():
    import pathlib

    src = pathlib.Path("actions/youtube_video.py").read_text(encoding="utf-8")
    assert 'location.replace("https://www.youtube.com/watch' not in src
    assert "handleEmbedBlocked" in src
    assert "/embed_blocked" in src
    assert "youtube-nocookie.com/embed/" in src
    assert 'addEventListener("keydown"' in src


def test_embeddable_alternative_helper_exists():
    import actions.youtube_video as yt

    assert callable(yt._find_embeddable_alternative)
    assert callable(yt._search_candidates)
    saved_title = yt._PLAYER_STATE.get("title", "")
    saved_search = yt._search_candidates
    saved_embed = yt._is_embeddable
    yt._is_embeddable = lambda v: True if str(v).startswith("alt") else False
    try:
        # No title known → no alternative (clean overlay path), never raises,
        # and never touches the network.
        yt._PLAYER_STATE["title"] = ""
        assert yt._find_embeddable_alternative("dQw4w9WgXcQ") is None
        # Title known but nothing else embeddable → None (overlay path).
        yt._PLAYER_STATE["title"] = "some song"
        yt._search_candidates = lambda q, limit=6: [("dQw4w9WgXcQ", "some song")]
        assert yt._find_embeddable_alternative("dQw4w9WgXcQ") is None
        # A different upload exists → that id is returned.
        yt._search_candidates = lambda q, limit=6: [
            ("dQw4w9WgXcQ", "some song"),
            ("altVideo123", "some song (official)"),
        ]
        assert yt._find_embeddable_alternative("dQw4w9WgXcQ") == "altVideo123"
    finally:
        yt._PLAYER_STATE["title"] = saved_title
        yt._search_candidates = saved_search
        yt._is_embeddable = saved_embed


# ── screen reliability ──────────────────────────────────────────────────

def test_non_visual_bypass_only_for_clear_smalltalk():
    from actions import screen_processor as sp

    assert sp._is_non_visual_chat("hello how are you", "") is True
    assert sp._is_non_visual_chat("what is happening in front of you right now", "") is False
    assert sp._is_non_visual_chat("look at my screen and tell me what is open", "") is False
    assert sp._is_non_visual_chat("hello", "screen") is False


def test_vision_gate_heartbeat_is_10s():
    from core.studio.token_optimizer import FrameDiffVisionGate

    default = inspect.signature(FrameDiffVisionGate.__init__).parameters["heartbeat_sec"].default
    assert default == 10.0


def test_watch_screen_gates_relaxed():
    import pathlib

    src = pathlib.Path("main.py").read_text(encoding="utf-8")
    seg = src[src.index("async def _watch_screen"):]
    seg = seg[:2500]
    assert "out_q.qsize() > 8" in seg
    assert "_is_speaking" not in seg.split("live_kind")[0]


# ── offline brain ───────────────────────────────────────────────────────

def test_offline_brain_greeting_time_math():
    from core.voice.offline_brain import offline_reply

    g = offline_reply("hello", lang="en", memory={})
    assert g and "offline" in g.lower()
    tb = offline_reply("what time is it", lang="en", memory={})
    assert tb and ":" in tb
    m = offline_reply("please calculate 12 + 7", lang="en", memory={})
    assert m and "19" in m


def test_offline_brain_recalls_memory_and_stores():
    import memory.memory_manager as mm
    from core.voice.offline_brain import offline_reply

    mem = {"identity": {"name": {"value": "Tonmoy"}}}
    r = offline_reply("what is my name", lang="en", memory=mem)
    assert r and "Tonmoy" in r

    orig = mm.remember
    mm.remember = lambda key, value, category="notes": f"Remembered: {category}/{key} = {value}"
    try:
        s = offline_reply("please remember that my favourite colour is blue",
                          lang="en", memory={})
    finally:
        mm.remember = orig
    assert s and "blue" in s


def test_offline_brain_unknown_returns_none_and_bangla_works():
    from core.voice.offline_brain import offline_reply

    assert offline_reply("xyzzy quantum flux capacitor", lang="en", memory={}) is None
    bn = offline_reply("হ্যালো, কেমন আছো?", lang="bn", memory={})
    assert bn and ("offline" in bn or "মেমরি" in bn)


def test_offline_ears_wired_in_main():
    import pathlib

    src = pathlib.Path("main.py").read_text(encoding="utf-8")
    assert "_feed_offline_ears" in src
    assert "_offline_ears_loop" in src
    assert "tinyasr_bridge" in src
    assert "offline_reply" in src


# ── frame-based chat ────────────────────────────────────────────────────

def _bare_ui():
    import ui as ui_mod
    from ui import SonuAIUI

    if getattr(ui_mod, "tk", None) is None:
        ui_mod.tk = types.SimpleNamespace(END="end")
    ui = SonuAIUI.__new__(SonuAIUI)
    ui._chat_style_cfg = {"font_family": "Segoe UI", "font_size": 11}
    ui._chat_records = []
    ui._chat_stream_rec = None
    ui._chat_body = None
    ui._stream_active = False
    ui._chat_timestamp = lambda: ""
    ui.typing_queue = deque()
    ui.is_typing = False
    ui.speaking = False
    ui.muted = False
    ui.set_state = lambda *_a, **_k: None
    return ui


def test_stream_creates_single_growing_bubble():
    ui = _bare_ui()
    ui._write_log_stream("hello ")
    assert ui._chat_stream_rec is not None
    assert ui._chat_stream_rec["text"] == "hello "
    ui._write_log_stream("world")
    assert ui._chat_stream_rec["text"] == "hello world"
    assert len(ui._chat_records) == 1
    ui._write_log_stream_end()
    assert ui._chat_stream_rec is None
    assert ui._stream_active is False
    assert ui._chat_records[0]["text"] == "hello world"


def test_you_inserted_above_active_stream():
    ui = _bare_ui()
    ui._write_log_stream("answer part")
    ui._emit_turn_entry("You: my question")
    roles = [r["role"] for r in ui._chat_records]
    assert roles == ["you", "ai"]


def test_clear_active_ai_turn_removes_stream_record():
    ui = _bare_ui()
    ui._write_log_stream("wrong language reply")
    assert len(ui._chat_records) == 1
    ui._clear_active_ai_turn()
    assert ui._chat_records == []
    assert ui._chat_stream_rec is None
