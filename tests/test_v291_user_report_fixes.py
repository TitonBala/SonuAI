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
    import ui as ui_mod
    from ui import SonuAIUI

    if getattr(ui_mod, "tk", None) is None:
        ui_mod.tk = types.SimpleNamespace(END="end")
    ui = SonuAIUI.__new__(SonuAIUI)
    ui.log_text = mock.MagicMock()
    ui.log_text.winfo_width.return_value = 1028
    ui._chat_style_cfg = {"font_family": "Segoe UI", "font_size": 11}
    ui._chat_timestamp = lambda: ""
    ui._chat_icon = lambda *a, **k: None
    ui._ensure_clean_turn_break = lambda: None
    rich = []
    ui._insert_rich_segments = lambda text, tag, bucket=True: rich.append((text, tag))
    actions = []
    ui._emit_action_entry = lambda text: actions.append(text)
    return ui, rich, actions


def test_sys_lines_leave_the_conversation():
    ui, rich, actions = _bare_ui()
    ui._emit_turn_entry("SYS: Microphone muted.")
    assert actions == ["Microphone muted."]
    assert rich == []


def test_tool_and_error_lines_leave_the_conversation():
    ui, rich, actions = _bare_ui()
    ui._emit_turn_entry("[browser] Opened: https://www.youtube.com/")
    ui._emit_turn_entry("ERR: Reply failed — boom")
    assert actions[0] == "[browser] Opened: https://www.youtube.com/"
    assert actions[1].startswith("⚠")
    assert rich == []


def test_ai_and_you_lines_still_render_in_conversation():
    ui, rich, actions = _bare_ui()
    ui._emit_turn_entry("Sonu AI: hello there")
    ui._emit_turn_entry("You: play a song")
    bodies = [text for text, _tag in rich]
    assert "hello there" in bodies
    assert "play a song" in bodies
    assert actions == []


def test_short_text_gets_tight_bubble_bucket():
    ui, _rich, _actions = _bare_ui()
    assert ui._bubble_bucket_tag("ai", "hi") == "ai_b30"
    assert ui._bubble_bucket_tag("you", "hi") == "you_b30"
    assert ui._bubble_bucket_tag("ai_hdr", " SONU AI") == "ai_hdr_b30"


def test_long_text_falls_back_to_wide_bubble():
    ui, _rich, _actions = _bare_ui()
    assert ui._bubble_bucket_tag("ai", "x" * 400) == "ai"
    # Non-bubble tags are never bucketed.
    assert ui._bubble_bucket_tag("sys", "hi") == "sys"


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
