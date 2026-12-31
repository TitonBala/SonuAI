"""v2.9.3 — user directives (2026-12-31/2027-01-01):

1. Every apps-section app (WhatsApp, Telegram, Facebook, Messenger,
   Instagram, Gmail, Google Home, LinkedIn, X, Discord) runs in Sonu's OWN
   native window — never Chrome. Agent control (search user, send/read
   messages, email, Google Home) goes through the native evaluate_js
   transport (`_NativeAppClient`), the CDP/Chrome launch layer is gone.
2. Offline voice visibility: availability checks no longer eager-load the
   engines, and the current voice engine (Live vs Offline BN/HI/EN) is
   shown in the UI status line, answered by the system_status tool, and
   printed at boot.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ── window naming ──────────────────────────────────────────────────────
class NativeWindowNamingTest(unittest.TestCase):
    def test_dedicated_hosts_map_to_app_ids(self):
        import connected_apps as ca

        cases = {
            "https://web.whatsapp.com/": "whatsapp",
            "https://web.telegram.org/a/": "telegram",
            "https://www.facebook.com/": "facebook",
            "https://www.messenger.com/": "messenger",
            "https://www.instagram.com/direct/inbox/": "instagram",
            "https://mail.google.com/mail/u/0/#inbox": "gmail",
            "https://home.google.com/": "google_home",
            "https://www.linkedin.com/messaging/": "linkedin",
            "https://x.com/messages": "twitter",
            "https://discord.com/channels/@me": "discord",
        }
        for url, expected in cases.items():
            self.assertEqual(ca._native_window_name_for_url(url), expected, url)

    def test_lookalike_hosts_do_not_match_dedicated_apps(self):
        # Regression (v2.9.3 audit): raw substring host matching routed
        # phoenix.com into the X/Twitter window and notfacebook.com into
        # the Facebook window. Matching must respect domain boundaries.
        import connected_apps as ca

        self.assertEqual(
            ca._native_window_name_for_url("https://phoenix.com/"),
            "web_phoenix_com",
        )
        self.assertEqual(
            ca._native_window_name_for_url("https://notfacebook.com/"),
            "web_notfacebook_com",
        )
        self.assertEqual(ca.resolve_connected_app_page_label("https://phoenix.com/"), "Phoenix")
        # Subdomains of real app hosts still match.
        self.assertEqual(
            ca._native_window_name_for_url("https://m.facebook.com/"), "facebook"
        )
        self.assertEqual(
            ca._native_window_name_for_url("https://www.x.com/home"), "twitter"
        )

    def test_generic_host_gets_web_window_name(self):
        import connected_apps as ca

        self.assertEqual(
            ca._native_window_name_for_url("https://example.com/a/b"),
            "web_example_com",
        )
        self.assertEqual(
            ca._native_window_name_for_url("https://drive.google.com/"),
            "web_drive_google_com",
        )


# ── native launch layer ────────────────────────────────────────────────
class NativeLaunchTest(unittest.TestCase):
    def _fake_mgr(self, open_result=(True, "")):
        mgr = mock.MagicMock()
        mgr.open_window.return_value = open_result
        mgr.is_open.return_value = True
        mgr.close_window.return_value = True
        return mgr

    def test_ensure_connected_browser_opens_native_window(self):
        import connected_apps as ca

        mgr = self._fake_mgr()
        with mock.patch(
            "core.media.native_window.get_window_manager", return_value=mgr
        ):
            res = ca._ensure_connected_browser(
                "https://web.whatsapp.com/", app_window=True, background=True
            )
        self.assertTrue(res["ok"])
        self.assertEqual(res["browser"], "Sonu Native App")
        self.assertEqual(res["ws"], "native:whatsapp")
        self.assertEqual(res["app"], "whatsapp")
        _args, kwargs = mgr.open_window.call_args
        self.assertTrue(kwargs.get("hidden"))
        self.assertIn("WhatsApp", kwargs.get("title", ""))

    def test_ensure_visible_when_not_background(self):
        import connected_apps as ca

        mgr = self._fake_mgr()
        with mock.patch(
            "core.media.native_window.get_window_manager", return_value=mgr
        ):
            res = ca._ensure_connected_browser(
                "https://www.messenger.com/", app_window=True, background=False
            )
        self.assertTrue(res["ok"])
        mgr.focus.assert_called_once_with("messenger")

    def test_ensure_failure_propagates_error(self):
        import connected_apps as ca

        mgr = self._fake_mgr(open_result=(False, "boom"))
        with mock.patch(
            "core.media.native_window.get_window_manager", return_value=mgr
        ):
            res = ca._ensure_connected_browser("https://web.whatsapp.com/")
        self.assertFalse(res["ok"])
        self.assertEqual(res.get("error"), "boom")

    def test_invalid_url_rejected(self):
        import connected_apps as ca

        res = ca._ensure_connected_browser("not-a-url")
        self.assertFalse(res["ok"])

    def test_find_or_open_app_ws_returns_native_token(self):
        import connected_apps as ca

        mgr = self._fake_mgr()
        with mock.patch(
            "core.media.native_window.get_window_manager", return_value=mgr
        ):
            token, label = ca._find_or_open_app_ws(
                "https://web.telegram.org/a/", "web.telegram.org"
            )
        self.assertEqual(token, "native:telegram")
        self.assertEqual(label, "Sonu Native App")

    def test_open_in_chrome_or_default_is_native_now(self):
        import connected_apps as ca

        with mock.patch.object(
            ca, "_ensure_connected_browser",
            return_value={"ok": True, "browser": "Sonu Native App", "url": "https://x.com/"},
        ) as m_ens:
            res = ca.open_in_chrome_or_default("https://x.com/")
        self.assertTrue(res["ok"])
        self.assertEqual(res["browser"], "Sonu Native App")
        m_ens.assert_called_once()

    def test_close_dedicated_app_uses_manager(self):
        import connected_apps as ca

        mgr = self._fake_mgr()
        with mock.patch(
            "core.media.native_window.get_window_manager", return_value=mgr
        ):
            ok, msg = ca.close_dedicated_app("WhatsApp")
        self.assertTrue(ok)
        mgr.close_window.assert_called_once_with("whatsapp")
        self.assertIn("WhatsApp", msg)

    def test_get_apps_status_native_keys(self):
        import connected_apps as ca

        with mock.patch.object(ca, "load_apps_state", return_value={}):
            st = ca.get_apps_status()
        self.assertTrue(st["native_apps"])
        self.assertEqual(st["preferred_browser"], "Sonu Native App")
        self.assertIn("apps", st)


# ── native client transport ────────────────────────────────────────────
class NativeAppClientTransportTest(unittest.TestCase):
    def _client_with_fake_win(self, eval_result=True):
        import connected_apps as ca

        win = mock.MagicMock()
        win.evaluate_js.return_value = eval_result
        mgr = mock.MagicMock()
        mgr.get_window.return_value = win
        mgr.evaluate.return_value = (True, eval_result)
        mgr.is_open.return_value = True
        client = ca._NativeAppClient("native:whatsapp")
        return client, win, mgr

    def test_page_navigate_uses_load_url(self):
        import connected_apps as ca

        client, win, mgr = self._client_with_fake_win()
        with mock.patch(
            "core.media.native_window.get_window_manager", return_value=mgr
        ):
            client.call("Page.navigate", {"url": "https://web.whatsapp.com/chat"})
        win.load_url.assert_called_once_with("https://web.whatsapp.com/chat")

    def test_insert_text_goes_through_evaluate_js(self):
        import connected_apps as ca

        client, win, mgr = self._client_with_fake_win()
        with mock.patch(
            "core.media.native_window.get_window_manager", return_value=mgr
        ):
            client.call("Input.insertText", {"text": "সালাম বন্ধু"})
        script = mgr.evaluate.call_args.args[1]
        self.assertIn("insertText", script)
        # Bangla travels JSON-escaped (\u09b8...), which JS decodes back.
        self.assertTrue("সালাম" in script or "\\u09b8" in script, script)

    def test_dispatch_key_event_builds_keyboard_js(self):
        import connected_apps as ca

        client, win, mgr = self._client_with_fake_win()
        with mock.patch(
            "core.media.native_window.get_window_manager", return_value=mgr
        ):
            client.call(
                "Input.dispatchKeyEvent",
                {"type": "keyDown", "key": "Enter", "modifiers": 2},
            )
        script = mgr.evaluate.call_args.args[1]
        self.assertIn("KeyboardEvent", script)
        self.assertIn("keydown", script)
        self.assertIn("ctrlKey: true", script)

    def test_runtime_evaluate_shape(self):
        import connected_apps as ca

        client, win, mgr = self._client_with_fake_win(eval_result={"x": 1})
        with mock.patch(
            "core.media.native_window.get_window_manager", return_value=mgr
        ):
            out = client.call("Runtime.evaluate", {"expression": "1"})
        self.assertEqual(out, {"result": {"value": {"x": 1}}})

    def test_eval_js_failure_returns_none(self):
        import connected_apps as ca

        client, win, mgr = self._client_with_fake_win()
        mgr.evaluate.return_value = (False, None)
        with mock.patch(
            "core.media.native_window.get_window_manager", return_value=mgr
        ):
            self.assertIsNone(client.eval_js("boom()"))

    def test_capture_screenshot_without_window_is_empty(self):
        import connected_apps as ca

        client = ca._NativeAppClient("native:whatsapp")
        mgr = mock.MagicMock()
        mgr.get_window.return_value = None
        with mock.patch(
            "core.media.native_window.get_window_manager", return_value=mgr
        ):
            out = client.call("Page.captureScreenshot", {"format": "png"})
        self.assertEqual(out.get("data"), "")


# ── regression: singleton deadlock + loop-failure spin (found by the
#    full-suite hang in test_p0_security media_control dispatch) ───────
class NativeSingletonDeadlockTest(unittest.TestCase):
    def test_get_native_window_does_not_deadlock(self):
        import threading

        import core.media.native_window as nw

        old_inst, old_mgr = nw._INSTANCE, nw._MANAGER
        nw._INSTANCE = None
        nw._MANAGER = None
        try:
            result = {}

            def _make():
                result["win"] = nw.get_native_window()

            th = threading.Thread(target=_make, daemon=True)
            th.start()
            th.join(10)
            self.assertFalse(th.is_alive(), "get_native_window() deadlocked")
            self.assertIsNotNone(result.get("win"))
        finally:
            nw._INSTANCE, nw._MANAGER = old_inst, old_mgr

    def test_open_window_fails_fast_when_webview_missing(self):
        import time

        import core.media.native_window as nw

        mgr = nw.NativeWindowManager()
        with mock.patch.dict(sys.modules, {"webview": None}):
            t0 = time.monotonic()
            ok, err = mgr.open_window(
                "player", "http://127.0.0.1:1/player", timeout=30
            )
            elapsed = time.monotonic() - t0
        self.assertFalse(ok)
        self.assertIn("pywebview", err)
        self.assertLess(elapsed, 10, "must fail fast, not spin to the deadline")

    def test_whatsapp_session_dir_points_at_native_profile(self):
        # Regression: _whatsapp_session_dir() called the deleted Chrome
        # profile helper (_connected_profile_dir) → NameError at runtime.
        import connected_apps as ca

        d = ca._whatsapp_session_dir()
        self.assertTrue(str(d).endswith("webview_profile"), d)
        self.assertTrue(d.exists(), d)

    def test_media_control_play_returns_promptly(self):
        # The executor-level repro of the hang: media_control play consults
        # is_player_active() → get_native_window().
        from agent.executor import _call_tool

        with mock.patch(
            "actions.youtube_video.is_player_active", return_value=False
        ):
            out = _call_tool("media_control", {"action": "play"}, None)
        self.assertIsInstance(out, str)


# ── no-chrome source guarantees ────────────────────────────────────────
class NoChromeInAppsSourceTest(unittest.TestCase):
    def test_connected_apps_has_no_chrome_launch_machinery(self):
        src = (ROOT / "connected_apps.py").read_text(encoding="utf-8")
        self.assertNotIn("--app=", src)
        self.assertNotIn("remote-debugging-port", src)
        self.assertNotIn("_CDPClient(", src)
        self.assertNotIn("webbrowser.open", src)
        self.assertNotIn("os.startfile", src)
        self.assertIn("get_window_manager", src)
        self.assertIn("Sonu Native App", src)

    def test_browser_control_routes_app_hosts_natively(self):
        from actions.browser_control import _is_dedicated_app_url

        self.assertTrue(_is_dedicated_app_url("https://web.whatsapp.com/"))
        self.assertTrue(_is_dedicated_app_url("https://mail.google.com/mail/u/0/"))
        self.assertFalse(_is_dedicated_app_url("https://example.com/"))
        self.assertFalse(_is_dedicated_app_url("https://www.youtube.com/watch?v=x"))
        # Lookalike domains are NOT dedicated apps (boundary matching).
        self.assertFalse(_is_dedicated_app_url("https://phoenix.com/"))
        self.assertFalse(_is_dedicated_app_url("https://notfacebook.com/"))
        self.assertTrue(_is_dedicated_app_url("https://www.x.com/home"))


# ── verify_live_sessions on native windows ─────────────────────────────
class VerifyLiveSessionsNativeTest(unittest.TestCase):
    def test_verify_checks_open_native_windows(self):
        import connected_apps as ca

        mgr = mock.MagicMock()
        mgr.list_open.return_value = ["whatsapp", "telegram"]
        clients = {
            "native:whatsapp": mock.MagicMock(),
            "native:telegram": mock.MagicMock(),
        }
        clients["native:whatsapp"].__enter__.return_value.eval_js.return_value = True
        clients["native:telegram"].__enter__.return_value.eval_js.return_value = False
        marked = {}

        def fake_factory(token, timeout=9.0):
            return clients[token]

        with mock.patch(
            "core.media.native_window.get_window_manager", return_value=mgr
        ), mock.patch.object(ca, "_open_app_client", side_effect=fake_factory), \
             mock.patch.object(
                 ca, "mark_app_connected",
                 side_effect=lambda k, c=True, **kw: marked.update({k: kw.get("method")}),
             ):
            verified = ca.verify_live_sessions()
        self.assertEqual(verified, {"whatsapp": True, "telegram": False})
        self.assertEqual(marked.get("whatsapp"), "native_verified")


# ── offline voice: lazy availability + visible status ──────────────────
class VoiceLazyAvailabilityTest(unittest.TestCase):
    def test_piper_available_does_not_load_engine(self):
        from core.voice import offline_tts as ott

        eng = ott._PiperEngine("hi", "hi_IN-priyamvada-medium.onnx")
        with mock.patch.object(
            ott._PiperEngine, "_load",
            side_effect=AssertionError("available() must not load the voice"),
        ), mock.patch.object(ott, "find_voice_asset", return_value=Path("x.onnx")):
            self.assertTrue(eng.available())

    def test_piper_available_false_without_asset(self):
        from core.voice import offline_tts as ott

        eng = ott._PiperEngine("en", "en_US-amy-medium.onnx")
        with mock.patch.object(ott, "find_voice_asset", return_value=None):
            self.assertFalse(eng.available())

    def test_swara_available_does_not_load_engine(self):
        from core.voice import offline_tts as ott

        eng = ott._TinySwaraEngine()
        with mock.patch.object(
            ott._TinySwaraEngine, "_load",
            side_effect=AssertionError("available() must not load the session"),
        ), mock.patch.object(ott, "find_voice_asset", return_value=Path("tiny-swara-int8.onnx")):
            self.assertIn(eng.available(), (True, False))  # vocab file decides

    def test_available_languages_cached(self):
        from core.voice import offline_tts as ott

        tts = ott.OfflineTTS.__new__(ott.OfflineTTS)
        tts._swara = mock.MagicMock()
        tts._swara.available.return_value = True
        tts._piper = {
            "hi": mock.MagicMock(), "en": mock.MagicMock(),
            "bn": mock.MagicMock(),
        }
        tts._piper["hi"].available.return_value = True
        tts._piper["en"].available.return_value = False
        # v2.9.3: bn mouth = piper rasa_female OR tiny-swara fallback.
        tts._piper["bn"].available.return_value = False
        out1 = tts.available_languages()
        out2 = tts.available_languages()
        self.assertEqual(out1, {"bn": True, "hi": True, "en": False})
        self.assertEqual(out1, out2)
        self.assertEqual(tts._swara.available.call_count, 1)


class VoiceStatusSurfaceTest(unittest.TestCase):
    def test_manager_status_shape(self):
        from core.voice.voice_manager import OfflineVoiceManager

        mgr = OfflineVoiceManager.__new__(OfflineVoiceManager)
        with mock.patch.object(
            OfflineVoiceManager, "available_speak_languages",
            return_value={"bn": True, "hi": False, "en": False},
        ), mock.patch.object(
            OfflineVoiceManager, "ear_available", return_value=False,
        ):
            st = mgr.status()
        self.assertEqual(st["mouth"]["bn"], True)
        self.assertFalse(st["ears_model_ready"])
        # v2.9.3: the offline mic supervisor (_offline_mic_loop) feeds
        # the tinyasr ear while Live is down — hearing IS wired offline;
        # ears_model_ready above still reports asset presence honestly.
        self.assertTrue(st["ears_wired"])

    def test_offline_voice_summary_text(self):
        from core.voice import voice_manager as vm

        fake_mgr = mock.MagicMock()
        fake_mgr.available_speak_languages.return_value = {
            "bn": True, "hi": True, "en": False,
        }
        with mock.patch.object(vm, "get_offline_voice_manager", return_value=fake_mgr):
            self.assertEqual(
                vm.offline_voice_summary(), "Offline voice ready (BN/HI mouth)"
            )

    def test_system_status_voice_focus(self):
        from actions.system_status import system_status

        out = system_status({"focus": "voice"})
        self.assertIn("Voice engine:", out)
        self.assertIn("mouth", out)

    def test_main_and_ui_expose_voice_status(self):
        main_src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("def _voice_status_text(self)", main_src)
        self.assertIn("self._voice_status_text()", main_src)  # boot line
        ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertIn("🔊 Voice: Offline", ui_src)
        self.assertIn("🔊 Voice: Live", ui_src)


if __name__ == "__main__":
    unittest.main()
