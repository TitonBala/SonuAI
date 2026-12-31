"""Regression tests for the post-v2.9.0 user report (2026-12-31):

1. Native Sonu windows / YouTube never opened on Windows because
   pywebview.start() was called from a worker thread NOT named
   'MainThread' (upstream raises WebViewException) and its WinForms
   backend calls signal.signal() off the real main thread.
2. Chat bubbles spanned the full pane width — buckets now hug text.
3. SYS:/[tool]/error lines cluttered the conversation — they now go
   to the PC actions feed; the chat shows only YOU / SONU AI bubbles.
4. Typed message with internet OFF got no reply and no voice — the
   fallback now caps its wait, queues the words for reconnect, and
   shows + speaks an honest offline notice.
5. Live-screen failures were silently swallowed — distinct reasons
   are now surfaced once via _vision_failure_notice.
"""

import asyncio
import inspect
import types
from collections import deque
from unittest import mock

import pytest


# ── 1) Native window threading ──────────────────────────────────────────

def test_native_loop_thread_is_named_mainthread():
    from core.media.native_window import NativeWindowManager

    src = inspect.getsource(NativeWindowManager._ensure_loop_thread_locked)
    assert 'name="MainThread"' in src


def test_native_loop_guards_signal_during_start():
    from core.media.native_window import NativeWindowManager

    src = inspect.getsource(NativeWindowManager._run_loop)
    assert "_guarded_signal" in src
    assert "_signal.signal = _guarded_signal" in src
    # signal.signal must be restored afterwards
    assert "_signal.signal = _real_signal_fn" in src


# ── 2/3) Conversation routing + bubble buckets ──────────────────────────

def _bare_ui():
    # v2.9.2: conversation is frame-based bubbles (records), not tk.Text.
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
    actions = []
    ui._emit_action_entry = lambda text: actions.append(text)
    return ui, actions


def test_sys_lines_leave_the_conversation():
    ui, actions = _bare_ui()
    ui._emit_turn_entry("SYS: Microphone muted.")
    assert actions == ["Microphone muted."]
    assert ui._chat_records == []


def test_tool_and_error_lines_leave_the_conversation():
    ui, actions = _bare_ui()
    ui._emit_turn_entry("[browser] Opened: https://www.youtube.com/")
    ui._emit_turn_entry("ERR: Reply failed — boom")
    assert actions[0] == "[browser] Opened: https://www.youtube.com/"
    assert actions[1].startswith("⚠")
    assert ui._chat_records == []


def test_ai_and_you_lines_still_render_in_conversation():
    ui, actions = _bare_ui()
    ui._emit_turn_entry("Sonu AI: hello there")
    ui._emit_turn_entry("You: play a song")
    got = [(r["role"], r["text"]) for r in ui._chat_records]
    assert ("ai", "hello there") in got
    assert ("you", "play a song") in got
    assert actions == []


def test_short_text_gets_tight_bubble_geometry():
    ui, _actions = _bare_ui()
    chars, lines = ui._chat_bubble_geometry("hi", ("Segoe UI", 11), 1000)
    assert chars <= 8
    assert lines == 1


def test_long_text_wraps_inside_bubble():
    ui, _actions = _bare_ui()
    chars, lines = ui._chat_bubble_geometry("word " * 200, ("Segoe UI", 11), 1000)
    # v2.9.6: bubble max-width fraction 0.80 -> 0.96 (user: <=10px
    # empty beside boxes); ~138 chars at 1000px pane wraps inside.
    assert chars <= 150
    assert lines >= 5
    _c2, lines2 = ui._chat_bubble_geometry("x" * 400, ("Segoe UI", 11), 1000)
    assert lines2 >= 2


# ── 4) Offline typed-message path ───────────────────────────────────────

class _DeadSession:
    async def send_realtime_input(self, **kwargs):
        raise RuntimeError("socket closed")


def _bare_agent():
    import main as mainmod

    agent = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
    agent._agent_off = False
    agent._ready = True
    agent.session = _DeadSession()
    agent._send_lock = asyncio.Lock()
    agent._pending_announcements = deque(maxlen=24)
    logs = []
    agent.ui = types.SimpleNamespace(
        write_log=logs.append,
        set_state=lambda state: None,
        muted=False,
    )
    agent._stop_playback = lambda: None
    agent._current_live_language = lambda: "en"
    agent._update_rolling = lambda user, ai: None
    spoken = []
    agent._offline_speak = (
        lambda text, force=False: spoken.append((text, force)) or True
    )
    return mainmod, agent, logs, spoken


def test_offline_typed_message_gets_notice_voice_and_queue():
    _mainmod, agent, logs, spoken = _bare_agent()

    async def _boom(text):
        raise RuntimeError("no network")

    agent._telegram_run_command = _boom
    asyncio.run(agent._deliver_text_async("hello sonu, are you there"))

    assert any("offline right now" in line for line in logs)
    assert "hello sonu, are you there" in agent._pending_announcements
    assert spoken and spoken[0][1] is True  # force=True offline voice


def test_fallback_reply_is_spoken_offline_when_live_down():
    _mainmod, agent, logs, spoken = _bare_agent()

    async def _ok(text):
        agent.session = None  # Live died during the fallback call
        return "Hello, I am here."

    agent._telegram_run_command = _ok
    asyncio.run(agent._deliver_text_async("hi sonu"))

    assert any("Sonu AI: Hello, I am here." in line for line in logs)
    assert spoken == [("Hello, I am here.", True)]


def test_offline_speak_accepts_force():
    import main as mainmod

    params = inspect.signature(mainmod.SonuAILive._offline_speak).parameters
    assert "force" in params


# ── 5) Live-vision failure visibility ───────────────────────────────────

def test_vision_failure_notice_dedupes_per_reason():
    import main as mainmod

    agent = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
    logs = []
    agent.ui = types.SimpleNamespace(write_log=logs.append)

    agent._vision_failure_notice("capture_empty", "screen")
    agent._vision_failure_notice("capture_empty", "screen")
    agent._vision_failure_notice("sanitize:stale_frame", "screen")

    assert len(logs) == 2
    assert "no image" in logs[0]
    assert "stale" in logs[1]
