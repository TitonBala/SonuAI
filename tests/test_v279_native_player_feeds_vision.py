"""v2.9.3 — user directives (2026-12-31):

1. Messenger-style chat bubbles: opposite sides, two clearly different
   background colors for You vs Sonu.
2. PC actions live ONLY in the ⚡ PC ACTIONS feed — the executor and task
   queue now emit their progress lines through a UI callback instead of
   print-only, and the UI classifier routes them out of the conversation.
3. Every agent app is its OWN app: the YouTube player and Sonu Pro Cinema
   run in Sonu's native pywebview/WebView2 window (never Chrome/Edge),
   controllable by the agent and manually (built-in control bar).
4. Vision: the 👁 Vision chip cycles the live feed, and the live loop says
   out loud when the feed is blocked by consent (or when it starts sending).
"""

import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _hex_dist(a: str, b: str) -> int:
    def rgb(h: str):
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

    ra, rb = rgb(a), rgb(b)
    return sum(abs(x - y) for x, y in zip(ra, rb))


class MessengerBubblePaletteTest(unittest.TestCase):
    COLORS = {
        "panel": "#171019", "pri": "#f472b6", "red": "#ef4444",
        "mid": "#2a2130", "input": "#241a2e", "acc": "#fb7185",
        "acc2": "#fde047", "text": "#f8fafc", "dim": "#94a3b8",
    }

    def test_user_and_ai_bubbles_are_visibly_different(self):
        from core.ui.chat_style import resolve_chat_palette

        pal = resolve_chat_palette(self.COLORS)
        self.assertNotEqual(pal["user_bg"], pal["ai_bg"])
        self.assertGreater(_hex_dist(pal["user_bg"], pal["ai_bg"]), 40)

    def test_outline_style_also_different(self):
        from core.ui.chat_style import resolve_chat_palette

        pal = resolve_chat_palette(self.COLORS, {"bubble_style": "outline"})
        self.assertNotEqual(pal["user_bg"], pal["ai_bg"])
        self.assertGreater(_hex_dist(pal["user_bg"], pal["ai_bg"]), 20)


class ActionClassifierTest(unittest.TestCase):
    def test_executor_lines_route_to_pc_actions(self):
        from ui import SonuAIUI

        for line in (
            "▶️ Step 1: [open_app] Open Notepad",
            "✅ Step 1 done: opened",
            "⛔ Step 2 blocked (x): nope",
            "❌ Step 1 attempt 1 failed: boom",
            "⏭️ Step 3: skip",
            "🎯 Goal: open notepad",
            "🐍 Running generated code: C:/tmp/x.py",
            "SYS: ▶️ Playing song",
            "TOOL: ✅ done",
        ):
            self.assertTrue(SonuAIUI._is_action_line(line), line)

    def test_conversation_lines_stay_in_chat(self):
        from ui import SonuAIUI

        for line in (
            "Hello Sonu, how are you?",
            "You: play a song for me",
            "SONU: I am fine, sir",
            "একটা গান বাজাও প্লিজ",
        ):
            self.assertFalse(SonuAIUI._is_action_line(line), line)


class ActionFeedEmitTest(unittest.TestCase):
    def test_action_entry_writes_only_to_actions_widget(self):
        import ui as ui_mod
        from ui import SonuAIUI

        ui = SonuAIUI.__new__(SonuAIUI)
        if getattr(ui_mod, "tk", None) is None:
            ui_mod.tk = types.SimpleNamespace(END="end")
        widget = mock.MagicMock()
        widget.index.return_value = "1.0"
        ui._action_text = widget
        ui._action_started = False

        ui._emit_action_entry("▶️ Step 1: [open_app] Open Notepad")

        inserted = " ".join(
            str(c.args[1]) for c in widget.insert.call_args_list if len(c.args) > 1
        )
        self.assertIn("Step 1", inserted)
        self.assertTrue(ui._action_started)


class ExecutorBridgeTest(unittest.TestCase):
    def test_ui_action_reaches_registered_callback(self):
        from agent import executor as ex

        got = []
        ex.set_ui_log_callback(got.append)
        try:
            ex._ui_action("▶️ Step 1: [open_app] Open Notepad")
        finally:
            ex.set_ui_log_callback(None)
        self.assertEqual(got, ["▶️ Step 1: [open_app] Open Notepad"])

        from ui import SonuAIUI

        self.assertTrue(SonuAIUI._is_action_line(got[0]))

    def test_no_callback_is_silent_noop(self):
        from agent import executor as ex

        ex.set_ui_log_callback(None)
        ex._ui_action("▶️ Step 9")  # must not raise

    def test_step_lines_carry_ui_action_calls(self):
        src = (ROOT / "agent" / "executor.py").read_text(encoding="utf-8")
        self.assertIn('_ui_action(f"▶️ Step {step_num}:', src)
        self.assertIn('_ui_action(f"✅ Step {step_num} done:', src)
        self.assertIn('_ui_action(f"🎯 Goal:', src)

        main_src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("set_ui_log_callback as _set_exec_ui_log", main_src)
        self.assertIn("_set_exec_ui_log(self.ui.write_log)", main_src)


class NativeWindowFakeWebviewTest(unittest.TestCase):
    """Manager-level tests with a fake pywebview module (v2.9.3 multi-window
    manager: hidden master + named windows in one shared loop)."""

    def _make_fake(self):
        started = threading.Event()
        release = threading.Event()

        class _Event:
            """Mimics pywebview's Event: ``event += handler`` registers."""

            def __init__(self):
                self.handlers = []

            def __iadd__(self, fn):
                self.handlers.append(fn)
                return self

            def fire(self):
                for cb in list(self.handlers):
                    cb()

        class _Events:
            def __init__(self):
                self.loaded = _Event()
                self.closed = _Event()

        class _FakeWin:
            def __init__(self, title, url=None, **kw):
                self.title = title
                self.url = url
                self.kw = kw
                self.events = _Events()
                self.evaluated = []
                self.loaded_url = None
                self.destroyed = False

            def load_url(self, url):
                self.loaded_url = url

            def get_current_url(self):
                return self.loaded_url or self.url or ""

            def evaluate_js(self, script):
                self.evaluated.append(script)
                return {"ok": script[:12]}

            def destroy(self):
                self.destroyed = True
                self.events.closed.fire()

            def show(self):
                pass

            def restore(self):
                pass

        fake = types.ModuleType("webview")
        wins = []

        def _fire_loaded(w):
            w.events.loaded.fire()

        def _create(title, url=None, **kw):
            w = _FakeWin(title, url=url, **kw)
            wins.append(w)
            if started.is_set():
                # Post-start creation: loaded fires async, after the
                # manager has attached its handler.
                threading.Timer(0.05, _fire_loaded, args=(w,)).start()
            return w

        def _start(**kw):
            started.set()
            func = kw.get("func")
            if func is not None:
                func()
            for w in list(wins):
                _fire_loaded(w)
            release.wait(30)

        fake.create_window = _create
        fake.start = _start
        return fake, wins, started, release

    def test_show_evaluate_close_lifecycle(self):
        import core.media.native_window as nw

        fake, wins, started, _release = self._make_fake()
        mgr = nw.NativeWindowManager()
        win_view = nw.NativeMediaWindow.__new__(nw.NativeMediaWindow)
        win_view._mgr = mgr
        win_view.last_error = ""
        with mock.patch.dict(sys.modules, {"webview": fake}):
            result = {}

            def _show():
                result["r"] = mgr.open_window(
                    "player", "http://127.0.0.1:1/player", title="Player",
                    width=800, height=500, timeout=10,
                )

            th = threading.Thread(target=_show, daemon=True)
            th.start()
            self.assertTrue(started.wait(10), "worker never started webview")
            th.join(10)
            self.assertEqual(result.get("r"), (True, ""))
            self.assertTrue(mgr.is_open("player"))
            ok, _val = mgr.evaluate("player", "window.sonuPlayer.pause()")
            self.assertTrue(ok)

            player_wins = [w for w in wins if w.title == "Player"]
            self.assertEqual(len(player_wins), 1)
            self.assertTrue(
                any("sonuPlayer.pause" in s for s in player_wins[0].evaluated)
            )

            # Second named window (an "app") opens post-start in the same loop.
            ok2, err2 = mgr.open_window(
                "whatsapp", "https://web.whatsapp.com/", title="WhatsApp",
                width=1220, height=820, timeout=10,
            )
            self.assertTrue(ok2, err2)
            self.assertTrue(mgr.is_open("whatsapp"))
            self.assertIn("whatsapp", mgr.list_open())

            # Reuse: same name navigates instead of creating a new window.
            ok3, _ = mgr.open_window(
                "whatsapp", "https://web.whatsapp.com/chat", title="WhatsApp",
                timeout=10,
            )
            self.assertTrue(ok3)
            wa_wins = [w for w in wins if w.title == "WhatsApp"]
            self.assertEqual(len(wa_wins), 1)
            self.assertEqual(wa_wins[0].loaded_url, "https://web.whatsapp.com/chat")

            # Closing the player keeps the app window alive.
            self.assertTrue(win_view.close() if False else mgr.close_window("player"))
            time.sleep(0.3)
            self.assertFalse(mgr.is_open("player"))
            self.assertTrue(mgr.is_open("whatsapp"))
            self.assertTrue(mgr.close_window("whatsapp"))
            time.sleep(0.2)
            self.assertFalse(mgr.is_open("whatsapp"))

    def test_show_failure_returns_error_not_raise(self):
        import core.media.native_window as nw

        fake = types.ModuleType("webview")

        def _create(*a, **kw):
            raise RuntimeError("no gui available")

        fake.create_window = _create
        fake.start = lambda **kw: time.sleep(0.05)

        mgr = nw.NativeWindowManager()
        with mock.patch.dict(sys.modules, {"webview": fake}):
            ok, err = mgr.open_window(
                "player", "http://127.0.0.1:1/player", timeout=3
            )
        self.assertFalse(ok)
        self.assertIn("could not be created", err)


class YouTubeNativeWindowTest(unittest.TestCase):
    def test_open_player_window_uses_native_show(self):
        from actions import youtube_video as yv

        fake = mock.MagicMock()
        fake.show.return_value = (True, "")
        with mock.patch(
            "core.media.native_window.get_native_window", return_value=fake
        ):
            self.assertEqual(
                yv._open_player_window("http://127.0.0.1:9/player?v=x", seq=1),
                "native",
            )
        fake.show.assert_called_once()
        self.assertIn("Sonu AI", fake.show.call_args.kwargs.get("title", ""))

    def test_open_failure_raises_runtime_error(self):
        from actions import youtube_video as yv

        fake = mock.MagicMock()
        fake.show.return_value = (False, "boom")
        with mock.patch(
            "core.media.native_window.get_native_window", return_value=fake
        ):
            with self.assertRaises(RuntimeError):
                yv._open_player_window("http://127.0.0.1:9/player")

    def test_switch_track_evaluates_sonuload(self):
        from actions import youtube_video as yv

        fake = mock.MagicMock()
        fake.is_open.return_value = True
        fake.evaluate.return_value = True
        with mock.patch(
            "core.media.native_window.get_native_window", return_value=fake
        ):
            self.assertTrue(yv._native_switch_track("dQw4w9WgXcQ", 3))
        script = fake.evaluate.call_args.args[0]
        self.assertIn("sonuLoad", script)
        self.assertIn("dQw4w9WgXcQ", script)

    def test_player_page_has_manual_controls(self):
        from actions import youtube_video as yv

        html = yv._PURE_IFRAME_PAGE_HTML
        for token in (
            "sonu-bar", "btn-play", "btn-mute", "btn-fs", "btn-close",
            'id="seek"', 'id="vol"', "window.sonuPlayer", "/close",
        ):
            self.assertIn(token, html)


class SonuCinemaNativeTest(unittest.TestCase):
    def test_play_uses_native_window(self):
        import tempfile

        from actions import sonu_video_player as svp

        fake = mock.MagicMock()
        fake.is_open.return_value = False
        fake.show.return_value = (True, "")
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "clip.mp4"
            fp.write_bytes(b"\x00" * 16)
            with mock.patch.object(svp, "_ensure_media_server", return_value=54321), \
                 mock.patch(
                     "core.media.native_window.get_native_window", return_value=fake
                 ):
                res = svp.play_media_file(fp)
        self.assertIn("Sonu Pro Cinema", res)
        fake.show.assert_called_once()
        self.assertIn("127.0.0.1:54321", fake.show.call_args.args[0])

    def test_terminate_closes_native_window(self):
        from actions import sonu_video_player as svp

        fake = mock.MagicMock()
        with mock.patch(
            "core.media.native_window.get_native_window", return_value=fake
        ):
            svp._terminate_player_proc()
        fake.close.assert_called_once()


class VisionFeedUxTest(unittest.TestCase):
    def test_chip_cycle(self):
        from core.vision.source_selection import next_live_source

        self.assertEqual(next_live_source("off"), "screen")
        self.assertEqual(next_live_source("screen"), "camera")
        self.assertEqual(next_live_source("camera"), "off")
        self.assertEqual(next_live_source("garbage"), "off")
        # Empty/unset behaves as "off", so the chip turns the feed on.
        self.assertEqual(next_live_source(""), "screen")

    def test_should_send_frame_gates(self):
        from core.vision.screen_feed import should_send_frame

        base = dict(
            agent_off=False, screen_visible=True, reconnecting=False,
            has_session=True, cloud_vision_enabled=True,
        )
        self.assertTrue(should_send_frame(**base))
        self.assertFalse(should_send_frame(**{**base, "agent_off": True}))
        self.assertFalse(
            should_send_frame(**{**base, "cloud_vision_enabled": False})
        )
        self.assertFalse(
            should_send_frame(
                **{**base, "source": "camera", "camera_visible": False}
            )
        )
        self.assertTrue(
            should_send_frame(
                **{**base, "source": "camera", "camera_visible": True}
            )
        )


class VisionDiagnosticsSourceTest(unittest.TestCase):
    def test_live_loop_reports_blocked_and_sending(self):
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("Live vision sending", src)
        self.assertIn("is blocked", src)
        self.assertIn("_vision_notice_state", src)

    def test_vision_chip_wired(self):
        # v2.9.6 (user directive): the extra top-bar Vision button/pill
        # is REMOVED. Vision is always on (screen live feed default in
        # user_profile); control is by voice + Settings -> Privacy only.
        src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertNotIn("_vision_chip = tk.Button", src)
        self.assertNotIn("_cycle_vision_chip", src)
        self.assertNotIn("Vision: Off", src)
        prof = (ROOT / "user_profile.py").read_text(encoding="utf-8")
        self.assertIn('"vision_live_source": "screen"', prof)

    def test_spec_bundles_webview_and_haar(self):
        src = (ROOT / "sonu_ai.spec").read_text(encoding="utf-8")
        self.assertIn("haarcascade_frontalface_default.xml", src)
        self.assertIn('"webview"', src)

    def test_requirements_has_pywebview(self):
        src = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("pywebview", src)


if __name__ == "__main__":
    unittest.main()
