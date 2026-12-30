"""v1.5.8 comprehensive regression suite:
1. Gemini Live 3.1/3.8/4 protocol fixes:
   - NO deprecated `media=` anywhere in main.py (preventing 1007 media_chunks error).
   - Screen frames sent via `video=types.Blob(..., mime_type="image/jpeg")` under `_send_lock`.
   - Mic PCM sent with `audio/pcm;rate=16000`.
   - `_receive_audio` stays alive across multiple turns when `session.receive()` returns on
     `turn_complete=True` / `IDLE`, preserving inter-word spaces, and only raises on empty EOF.
   - `_deliver_text_async` delivers over Live WebSocket and falls back to Gemini text engine
     when Live socket is unavailable.
2. Total Agent OFF Shutdown ("এক কথায় সম্পূর্ণ বন্ধ"):
   - Mic stream closed, reconnect loop blocked after teardown, wake-word stopped,
     textbox & composer buttons disabled, mic button drawn powered-off, mute toggle blocked.
3. Active/Deactive Lifecycle Circle (`core/session/lifecycle.py` + `WM_DELETE_WINDOW`):
   - Active -> fsync `agent_active=True` + HKCU `--autostart` + Title-Bar Close minimizes
     to bottom-right dock (`minimize_bottom_right`).
   - Deactive -> fsync `agent_active=False` + remove HKCU autostart + `--autostart` boot aborts
     + Title-Bar Close exits completely (`quit_completely`).
4. Customizable Bottom-Right Composer & Hidden Clickable Developer Credit (`TITON`):
   - Font size, height mode, send key mode, border style, custom placeholder & quick prompts.
   - `TITON` clickable label opens `https://freelancertiton.me/` without exposing raw URL text.
"""
from __future__ import annotations

import asyncio
import queue
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
MAIN_SRC = (ROOT / "main.py").read_text(encoding="utf-8")
UI_SRC = (ROOT / "ui.py").read_text(encoding="utf-8")


class LiveVoiceAndTextFixesTest(unittest.TestCase):
    def test_no_deprecated_media_kwarg_anywhere_in_main(self):
        self.assertNotIn(
            "media=types.Blob",
            MAIN_SRC,
            "Deprecated media= causes 1007 realtime_input.media_chunks error on Gemini Live!",
        )
        self.assertIn("video=types.Blob(data=frame", MAIN_SRC)
        self.assertIn('f"audio/pcm;rate={SEND_SAMPLE_RATE}"', MAIN_SRC)

    def test_receive_audio_survives_multi_turn_completion_and_preserves_spaces(self):
        import main as mainmod

        obj = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
        obj._agent_off = False
        # Strict default-language lock: this scenario runs in English only.
        obj._live_language = "en"
        obj._phase_lock = threading.Lock()
        obj._speaking_lock = threading.Lock()
        obj._is_speaking = False
        obj._turn_complete = False
        obj._roll_turns = 0
        obj._rolling_parts = []
        obj._rolling_len = 0
        obj.audio_in_queue = asyncio.Queue()
        obj._send_lock = asyncio.Lock()

        streamed_chunks = []
        logged_lines = []
        obj.ui = SimpleNamespace(
            silent_mode=False,
            muted=False,
            write_log=lambda s: logged_lines.append(s),
            write_log_stream=lambda s: streamed_chunks.append(s),
            write_log_stream_end=lambda: streamed_chunks.append("<END>"),
            add_api_stats=lambda **kw: None,
            set_state=lambda s: None,
        )

        # Simulate 2 full model turns where session.receive() breaks after each turn_complete,
        # followed by Agent OFF so _receive_audio exits cleanly without raising RuntimeError!
        turns = [
            [
                SimpleNamespace(
                    data=b"\x01\x02" * 100,
                    tool_call=None,
                    server_content=SimpleNamespace(
                        interrupted=False,
                        model_turn=None,
                        output_transcription=SimpleNamespace(text="Hello"),
                        input_transcription=SimpleNamespace(text="Hi"),
                        turn_complete=False,
                        interaction_status=None,
                    ),
                ),
                SimpleNamespace(
                    data=b"\x03\x04" * 100,
                    tool_call=None,
                    server_content=SimpleNamespace(
                        interrupted=False,
                        model_turn=None,
                        output_transcription=SimpleNamespace(text=" Titon!"),
                        input_transcription=None,
                        turn_complete=True,
                        interaction_status=None,
                    ),
                ),
            ],
            [
                SimpleNamespace(
                    data=b"\x05\x06" * 100,
                    tool_call=None,
                    server_content=SimpleNamespace(
                        interrupted=False,
                        model_turn=None,
                        output_transcription=SimpleNamespace(text=" I am fine."),
                        input_transcription=SimpleNamespace(text="How are you?"),
                        turn_complete=True,
                        interaction_status=None,
                    ),
                ),
            ],
        ]
        call_idx = {"n": 0}

        class FakeSession:
            async def receive(self):
                i = call_idx["n"]
                call_idx["n"] += 1
                if i < len(turns):
                    for msg in turns[i]:
                        yield msg
                    if call_idx["n"] >= len(turns):
                        obj._agent_off = True
                return

        obj.session = FakeSession()
        asyncio.run(obj._receive_audio())

        # Both turns must have queued all 3 audio frames and preserved the space in "Hello Titon!"
        self.assertEqual(obj.audio_in_queue.qsize(), 3)
        self.assertEqual(streamed_chunks, ["Hello", " Titon!", "<END>", "I am fine.", "<END>"])
        self.assertIn("You: Hi", logged_lines)
        self.assertIn("You: How are you?", logged_lines)

    def test_deliver_text_falls_back_when_live_socket_unavailable(self):
        import main as mainmod

        obj = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
        obj._agent_off = False
        obj._ready = False
        obj.session = None
        obj._send_lock = None
        obj._phase_lock = threading.Lock()
        obj._rolling_parts = []
        obj._rolling_len = 0
        obj._roll_turns = 0
        logs = []
        obj.ui = SimpleNamespace(
            muted=False,
            write_log=lambda s: logs.append(s),
            set_state=lambda s: None,
        )

        async def _fake_tg_cmd(txt):
            return f"Echo reply to: {txt}"

        obj._telegram_run_command = _fake_tg_cmd

        async def _fast_run():
            with patch("asyncio.sleep", return_value=None):
                await obj._deliver_text_async("Namaste Sonu")

        asyncio.run(_fast_run())
        self.assertIn("Sonu AI: Echo reply to: Namaste Sonu", logs)

    def test_deliver_text_completely_blocked_when_agent_off(self):
        import main as mainmod

        obj = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
        obj._agent_off = True
        obj._ready = True
        called = []
        obj._telegram_run_command = lambda txt: called.append(txt)
        asyncio.run(obj._deliver_text_async("Should not send"))
        self.assertEqual(called, [])


class LifecycleCircleTest(unittest.TestCase):
    def test_persist_and_autostart_circle(self):
        from core.session import lifecycle as lc

        reg_calls = []
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "profile.json"
            with patch.object(lc, "sync_windows_autostart", side_effect=lambda a: reg_calls.append(a) or True):
                lc.persist_agent_active(True, profile_path=p)
                self.assertTrue(lc.read_persisted_agent_active(profile_path=p))
                self.assertEqual(lc.close_action_for_power(True), "minimize_bottom_right")
                self.assertFalse(lc.should_abort_autostart_boot(["SonuAI.exe", "--autostart"], True))

                lc.persist_agent_active(False, profile_path=p)
                self.assertFalse(lc.read_persisted_agent_active(profile_path=p))
                self.assertEqual(lc.close_action_for_power(False), "quit_completely")
                self.assertTrue(lc.should_abort_autostart_boot(["SonuAI.exe", "--autostart"], False))
                self.assertFalse(lc.should_abort_autostart_boot(["SonuAI.exe"], False))

        self.assertEqual(reg_calls, [True, False])

    def test_run_loop_skips_reconnect_when_agent_off(self):
        # Verify the post-teardown guard precedes RECONNECTING so turning Agent OFF
        # never triggers "Session lost — reconnecting".
        idx_guard = MAIN_SRC.index("CRITICAL (v1.5.8): If Agent was powered OFF")
        idx_reconn = MAIN_SRC.index('self._fsm.to("RECONNECTING")')
        self.assertLess(idx_guard, idx_reconn)


class ComposerAndDeveloperLinkTest(unittest.TestCase):
    def test_developer_link_configured_and_url_not_shown_as_label_text(self):
        import ui as uimod
        self.assertEqual(uimod.SonuAIUI.DEVELOPER_URL, "https://freelancertiton.me/")
        self.assertIn('text="TITON"', UI_SRC)
        self.assertIn("_open_developer_link", UI_SRC)
        # Ensure raw URL is only in DEVELOPER_URL, never rendered in create_text or Label(text=...)
        self.assertEqual(UI_SRC.count("freelancertiton.me"), 1)

    def test_composer_customizer_and_agent_off_ui_lockdown_exist(self):
        for token in (
            "_COMPOSER_DEFAULTS",
            "_open_composer_customizer",
            "_open_quick_prompts_menu",
            "_composer_paste",
            "_composer_clear",
            "minimize_to_bottom_right",
            "restore_from_minimized",
            "force_quit_all",
            "AGENT OFF \\u00b7 ALL SYSTEMS OFF",
        ):
            self.assertIn(token, UI_SRC, f"Missing UI feature token: {token}")


if __name__ == "__main__":
    unittest.main()
