"""Comprehensive verification suite for Sonu AI v1.6.0 features & bugfixes."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class YouTubeDirectPlayerV160Test(unittest.TestCase):
    def test_unescape_yt_json_str_fixes_trailing_backslash_and_unicode(self):
        from actions import youtube_video as yv
        self.assertEqual(
            yv._unescape_yt_json_str(r"Arijit Singh - Kesariya \"Official Video\""),
            'Arijit Singh - Kesariya "Official Video"',
        )
        # Escaped quote handling when regex previously stopped at \"
        raw_html = '{"videoId":"BddP6PYo2gs","title":{"runs":[{"text":"Kesariya \\"Brahmāstra\\" Full Song"}]}}'
        with mock.patch("actions.youtube_video._REQUESTS_OK", True), \
             mock.patch("actions.youtube_video.requests.get") as m_get:
            m_get.return_value.status_code = 200
            m_get.return_value.text = raw_html
            vid, title = yv._resolve_search("Kesariya")
            self.assertEqual(vid, "BddP6PYo2gs")
            self.assertIn('"Brahmāstra"', title)
            self.assertFalse(title.endswith("\\"))

    def test_direct_watch_url_used_instead_of_blocked_iframe(self):
        from actions import youtube_video as yv
        url = yv._watch_clean_url("BddP6PYo2gs")
        self.assertEqual(url, "https://www.youtube.com/watch?v=BddP6PYo2gs")

    def test_no_system_browser_host(self):
        """The YouTube player must never launch Chrome/Edge (user directive
        2026-12-31): Sonu's own native window hosts playback now."""
        from actions import youtube_video as yv
        src = Path(yv.__file__).read_text(encoding="utf-8")
        self.assertNotIn("chrome.exe", src)
        self.assertNotIn("msedge.exe", src)
        self.assertNotIn("--app=", src)
        self.assertIn("get_native_window().show(", src)

    def test_pause_and_resume_actions_supported(self):
        from actions import youtube_video as yv
        fake_win = mock.MagicMock()
        fake_win.is_open.return_value = True
        yv._PLAYER_STATE["video_id"] = "dQw4w9WgXcQ"
        try:
            with mock.patch("core.media.native_window.get_native_window", return_value=fake_win):
                r_pause = yv.youtube_video({"action": "pause"})
                r_resume = yv.youtube_video({"action": "resume"})
        finally:
            yv._PLAYER_STATE["video_id"] = ""
        self.assertTrue("Paused" in r_pause or "paused" in r_pause.lower())
        self.assertTrue("Resumed" in r_resume or "resumed" in r_resume.lower())
        scripts = " ".join(c.args[0] for c in fake_win.evaluate.call_args_list if c.args)
        self.assertIn("sonuPlayer.pause()", scripts)
        self.assertIn("sonuPlayer.play()", scripts)


class ProjectsOpenRouterAndFreeLLMV160Test(unittest.TestCase):
    def test_providers_defaults_persist_project_keys_cleanly(self):
        import providers
        for key in ("project_provider", "project_api_key", "project_base_url", "project_model"):
            self.assertIn(key, providers.DEFAULTS)

    def test_openrouter_models_updated_for_dec_2026_and_end_with_free(self):
        import projects
        self.assertTrue(all(m.endswith(":free") for m in projects.OPENROUTER_FREE_MODELS))
        self.assertIn("google/gemma-4-31b-it:free", projects.OPENROUTER_FREE_MODELS)
        self.assertNotIn("deepseek/deepseek-chat-v3-0324:free", projects.OPENROUTER_FREE_MODELS)

    def test_resolve_workspace_path_handles_relative_names(self):
        import projects
        resolved = projects.resolve_workspace_path("new project")
        self.assertTrue(resolved.is_absolute())
        self.assertEqual(resolved.name, "new project")
        self.assertIn("Sonu Projects", str(resolved))

    def test_project_runner_writes_files_and_supports_effective_provider(self):
        import projects

        def fake_transport(url, payload, headers):
            stage = payload["messages"][0]["content"]
            if "PLANNER" in stage:
                txt = "# Plan\n1. Create index.html for Demo App"
            elif "CODER" in stage:
                txt = json.dumps({"files": [{"path": "index.html", "content": "<!doctype html><title>Demo App</title><h1>Demo App</h1>"}]})
            elif "REVIEWER" in stage:
                txt = "APPROVED"
            else:
                txt = "# Summary\nBuilt main.py"
            return {"choices": [{"message": {"content": txt}}]}

        with tempfile.TemporaryDirectory() as td:
            p = {
                "title": "Demo App",
                "intro": "Build hello script",
                "workspace": td,
                "provider": "openrouter",
                "api_key": "sk-or-v1-test",
                "base_url": "https://openrouter.ai/api/v1",
                "model": "google/gemma-4-31b-it:free",
            }
            pk, ak, bu, md = projects._effective_provider(p)
            self.assertEqual(pk, "openrouter")
            self.assertEqual(ak, "sk-or-v1-test")
            res = projects.ProjectRunner(p, transport=fake_transport).run()
            self.assertTrue(res["ok"])
            self.assertGreaterEqual(res["files_written"], 1)
            self.assertEqual(Path(res["workspace"]).resolve(), Path(td).resolve())
            self.assertTrue(res["acceptance"]["ok"])
            self.assertEqual(res["files_written"], len(res["acceptance"]["verified_files"]))
            self.assertTrue(projects.verify_project_build_artifacts(res)["ok"])
            self.assertTrue((Path(td) / "index.html").exists())

    def test_ui_project_run_does_not_check_missing_record_api_key(self):
        ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertNotIn('if not it.get("api_key"):', ui_src)
        self.assertIn("_test_proj_provider", ui_src)


class ApiKeysModelFailoverV160Test(unittest.TestCase):
    def test_per_model_cooldown_does_not_poison_other_models(self):
        import api_keys
        api_keys._MODEL_COOLDOWNS.clear()
        api_keys._mark_model_cooling("AIzaTestKey1234567890", "gemini-3.8-flash", seconds=60)
        self.assertTrue(api_keys._is_model_cooling("AIzaTestKey1234567890", "gemini-3.8-flash"))
        self.assertFalse(api_keys._is_model_cooling("AIzaTestKey1234567890", "gemini-3.5-flash-lite"))
        api_keys._MODEL_COOLDOWNS.clear()

    def test_expand_model_chain_includes_high_quota_lite_models(self):
        import api_keys
        chain = api_keys._expand_model_chain("gemini-3.8-flash", allow_gemma=True)
        self.assertEqual(chain[0], "gemini-3.8-flash")
        self.assertIn("gemini-3.5-flash-lite", chain)
        self.assertIn("gemini-2.5-flash", chain)
        self.assertIn("gemma-4-31b-it", chain)


class TelegramMultilingualAndVoiceReplyV160Test(unittest.TestCase):
    def test_no_uzbek_strings_in_main_telegram_handlers(self):
        main_src = (ROOT / "main.py").read_text(encoding="utf-8")
        for uz in (
            "Sonu AI statusi",
            "Mikrofon o'chirildi",
            "Barcha API kalitlari",
            "Eshitildi:",
            "Yozing, men bajaraman",
        ):
            self.assertNotIn(uz, main_src)

    def test_voice_picker_selects_bangla_hindi_english_neural_voices(self):
        import telegram_bot as tg
        self.assertEqual(tg._pick_edge_neural_voice("হ্যালো বন্ধু কেমন আছো?"), "bn-BD-NabanitaNeural")
        self.assertEqual(tg._pick_edge_neural_voice("नमस्ते दोस्त कैसे हो?"), "hi-IN-SwaraNeural")
        self.assertEqual(tg._pick_edge_neural_voice("Hello how are you?", lang_hint="en"), "en-US-AvaMultilingualNeural")
        self.assertEqual(tg._pick_edge_neural_voice("Ami bhalo achi!", lang_hint="bn"), "bn-BD-NabanitaNeural")

    def test_clean_speech_text_strips_html_markdown_and_urls(self):
        import telegram_bot as tg
        cleaned = tg.clean_speech_text("<b>Hello!</b> Check **this** https://example.com/path right now.")
        self.assertNotIn("<b>", cleaned)
        self.assertNotIn("**", cleaned)
        self.assertNotIn("https://", cleaned)
        self.assertIn("Hello!", cleaned)

    def test_send_voice_calls_sendVoice_endpoint(self):
        import telegram_bot as tg
        posted = []

        class Resp:
            def json(self):
                return {"ok": True, "result": {"message_id": 1}}

        def fake_post(url, data=None, files=None, timeout=45):
            posted.append((url, data, list((files or {}).keys())))
            return Resp()

        with mock.patch("telegram_bot.requests.post", side_effect=fake_post):
            ok = tg.send_voice("123:TOK", "999", b"ID3-fake-mp3-bytes", "audio/mpeg", "sonu.mp3")
        self.assertTrue(ok)
        self.assertTrue(posted[0][0].endswith("/sendVoice"))
        self.assertIn("voice", posted[0][2])


class ConnectedAppsHubV160Test(unittest.TestCase):
    def test_google_six_services_defined_and_open_chrome_or_default(self):
        import connected_apps as ca
        svc_keys = [s[0] for s in ca.GOOGLE_SERVICES]
        for svc in ("gmail", "youtube", "drive", "calendar", "google_home", "maps"):
            self.assertIn(svc, svc_keys)
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(ca, "CONFIG_PATH", Path(td) / "apps.json"), \
                 mock.patch.object(ca, "open_in_chrome_or_default", return_value={"ok": True, "browser": "Google Chrome", "url": "https://www.google.com/maps/search/Jessore"}) as m_open:
                res = ca.open_google_service("maps", query="Jessore")
                self.assertTrue(res["ok"])
                self.assertEqual(res["browser"], "Google Chrome")
                self.assertIn("maps", m_open.call_args[0][0].lower())

    def test_whatsapp_phone_connect_validates_and_launches(self):
        import connected_apps as ca
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(ca, "CONFIG_PATH", Path(td) / "apps.json"), \
                 mock.patch.object(ca, "open_in_chrome_or_default", return_value={"ok": True, "browser": "Default Browser"}):
                ok_bad, _ = ca.whatsapp_connect_phone("123")
                self.assertFalse(ok_bad)
                ok_good, msg = ca.whatsapp_connect_phone("+880 1711-223344")
                self.assertTrue(ok_good)
                self.assertIn("8801711223344", msg)
                st = ca.get_apps_status()
                self.assertTrue(st["apps"]["whatsapp"]["connected"])

    def test_facebook_and_messenger_connectors(self):
        import connected_apps as ca
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(ca, "CONFIG_PATH", Path(td) / "apps.json"), \
                 mock.patch.object(ca, "open_in_chrome_or_default", return_value={"ok": True, "browser": "Google Chrome"}):
                ok_fb, _ = ca.open_facebook("messages")
                ok_ms, _ = ca.open_messenger("titon")
                self.assertTrue(ok_fb)
                self.assertTrue(ok_ms)

    def test_google_oauth_expanded_scopes_and_english_callback(self):
        import google_oauth
        joined = " ".join(google_oauth.SCOPES)
        self.assertIn("gmail.modify", joined)
        self.assertIn("calendar", joined)
        self.assertIn("drive", joined)
        self.assertIn("youtube.readonly", joined)
        html_ok = google_oauth._result_page(True).decode("utf-8")
        self.assertIn("Google", html_ok)
        self.assertIn("Sonu AI", html_ok)


class IconsAndLeftNavV160Test(unittest.TestCase):
    def test_vector_glyphs_render_smooth_non_empty_images(self):
        import icons
        for g in ("\u25c9", "\u25b1", "\u2318", "\u2726", "\u2699"):
            im = icons.glyph_image(g, size=20, fg="#f07aa6", bg="#171019")
            self.assertEqual(im.size, (20, 20))
            colors = im.getcolors(maxcolors=512)
            self.assertIsNotNone(colors)
            self.assertGreater(len(colors), 4)

    def test_ui_has_clean_left_nav_items_and_apps_tab(self):
        ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
        for label in ("Conversation", "Projects", "Desktop tools"):
            self.assertIn(f'"{label}"', ui_src)
        self.assertIn("_build_settings_apps_tab", ui_src)
        self.assertIn("_open_whatsapp_qr_modal", ui_src)


if __name__ == "__main__":
    unittest.main()
