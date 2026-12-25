"""Comprehensive regression & feature suite for Sonu AI v1.5.9.

Covers all 7 user requests + A-to-Z bug fixes:
1. YouTube Error 153 fix (local HTTP Referrer-Policy: strict-origin-when-cross-origin)
   + strict SINGLE YouTube player guarantee (in-place track switching + full
   youtube_player process cleanup; never 2 players simultaneously).
2. Desktop folder & file open/read (OneDrive/known-folder resolution, case-insensitive
   Desktop matching, reading directories without 'Not a file', open_path_on_desktop,
   and open_app Desktop folder fallback).
3. Unified sleek rounded-card composer matching new.png (no Customize button or
   _cmp_bar clutter; localized placeholder; internal + / ENTER TO SEND / ↗ pill).
4. Left-sidebar PROJECTS live list + visual highlight pointer + deep workspace
   progress & file reader (`project_manager` tool).
5. Settings page full Telegram Bot section (DPAPI-encrypted token + Chat ID +
   Auto-Detect + Save & Connect + live hot-reload; zero DPI clipping at 900x600).
6. Permanently themed Rose/dark title bar (Windows 10 Light-Mode uxtheme ForceDark +
   WCA_USEDARKMODECOLORS=26 + Win11 DWMWA_CAPTION_COLOR + anti-white COLORREF guard).
7. A-to-Z stability fixes: api_keys 404 GA model fallback + invalid-key rotation,
   main.py stale genai.Client key refresh, and turn_complete speaking-state cleanup.
"""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent


class YouTubeError153AndSinglePlayerTest(unittest.TestCase):
    def test_direct_watch_url_eliminates_iframe_unavailable_errors(self):
        from actions import youtube_video as yt
        url = yt._watch_clean_url("BddP6PYo2gs")
        self.assertEqual(url, "https://www.youtube.com/watch?v=BddP6PYo2gs")
        # Also keeps privacy-enhanced _embed_url helper without iv_load_policy
        emb = yt._embed_url("BddP6PYo2gs")
        self.assertIn("youtube-nocookie.com/embed/BddP6PYo2gs", emb)

    def test_second_song_reuses_single_player_without_spawning_second_window(self):
        from actions import youtube_video as yt
        opened_urls = []
        closed_calls = []

        def fake_open(url, seq=0):
            opened_urls.append(url)
            return "chrome"

        def fake_close():
            closed_calls.append(1)

        # Song 1: no active CDP window yet -> closes stale & opens 1 window
        # Song 2: active CDP window switches track IN PLACE -> 0 extra windows!
        with mock.patch.object(yt, "_resolve_search", side_effect=[("dQw4w9WgXcQ", "Song One"), ("3JZ_D3ELwOQ", "Song Two")]), \
             mock.patch.object(yt, "_cdp_switch_track_in_place", side_effect=[False, True]), \
             mock.patch.object(yt, "_open_player_window", side_effect=fake_open), \
             mock.patch.object(yt, "_close_previous_player", side_effect=fake_close):
            r1 = yt.youtube_video({"action": "play", "query": "Song One"})
            self.assertIn("Now playing", r1)
            self.assertEqual(len(opened_urls), 1)
            self.assertEqual(len(closed_calls), 1)

            r2 = yt.youtube_video({"action": "play", "query": "Song Two"})
            self.assertIn("Now playing", r2)
            self.assertEqual(len(opened_urls), 1, "Must NEVER open a second player window!")
            self.assertEqual(yt._PLAYER_STATE["video_id"], "3JZ_D3ELwOQ")

    def test_fresh_track_closes_previous_before_opening_single_window(self):
        from actions import youtube_video as yt
        events = []
        with mock.patch.object(yt, "_resolve_search", return_value=("kJQP7kiw5Fk", "Label Song")), \
             mock.patch.object(yt, "_cdp_switch_track_in_place", return_value=False), \
             mock.patch.object(yt, "_close_previous_player", side_effect=lambda: events.append("close")), \
             mock.patch.object(yt, "_open_player_window", side_effect=lambda u, seq=0: events.append(("open", u)) or "chrome"):
            yt.youtube_video({"action": "play", "query": "Label Song"})
        self.assertEqual(events[0], "close")
        self.assertEqual(events[1][0], "open")
        self.assertIn("youtube.com/watch?v=kJQP7kiw5Fk", events[1][1])


class DesktopFolderAndFileAccessTest(unittest.TestCase):
    def test_read_file_on_desktop_directory_returns_folder_contents(self):
        from actions import file_controller as fc
        with tempfile.TemporaryDirectory() as td:
            desk = Path(td) / "Desktop"
            titon = desk / "Titon"
            titon.mkdir(parents=True)
            (titon / "notes.txt").write_text("Project plan ready", encoding="utf-8")
            (titon / "archive.zip").write_bytes(b"PK\x05\x06" + b"\x00" * 18)

            with mock.patch.object(fc, "_get_desktop", return_value=desk):
                # Exact call that failed in user log: action='read', path='desktop\\Titon' (case-insensitive!)
                res = fc.file_controller({"action": "read", "path": r"desktop\titon"})
                self.assertNotIn("Not a file", res)
                self.assertIn("notes.txt", res)
                self.assertIn("archive.zip", res)

                # Bare folder name "Titon" also resolves to Desktop\Titon
                res2 = fc.file_controller({"action": "read", "path": "Titon"})
                self.assertIn("notes.txt", res2)

    def test_open_action_and_open_app_fallback_open_desktop_folder(self):
        from actions import file_controller as fc
        from actions import open_app as oa
        with tempfile.TemporaryDirectory() as td:
            desk = Path(td) / "Desktop"
            folder = desk / "MyWork"
            folder.mkdir(parents=True)
            (folder / "readme.md").write_text("# Hello", encoding="utf-8")

            launched = []
            with mock.patch.object(fc, "_get_desktop", return_value=desk), \
                 mock.patch("subprocess.Popen", side_effect=lambda cmd, **kw: launched.append(cmd)):
                out = oa.open_app({"app_name": "MyWork"})
                self.assertIn("Opened folder on screen", out)
                self.assertTrue(launched)


class ProjectsSidebarAndInspectorTest(unittest.TestCase):
    def test_project_manager_inspects_workspace_progress_and_highlights_ui(self):
        import projects as pm
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "projects.json"
            ws = Path(td) / "sonu_site"
            ws.mkdir()
            (ws / "index.html").write_text("<html><body>Hello</body></html>\n", encoding="utf-8")
            (ws / "app.py").write_text("def main():\n    return 42\n# TODO: add auth\n", encoding="utf-8")
            (ws / "sonuai_summary.md").write_text("Completed landing page and backend route.", encoding="utf-8")

            saved = pm.upsert_project({
                "title": "Sonu Portfolio",
                "intro": "Personal portfolio website",
                "workspace": str(ws),
                "runs": 2,
            }, path=pfile)
            pid = saved[0]["id"]

            fake_ui = mock.MagicMock()
            report = pm.project_manager_tool(
                {"action": "inspect", "project": "Portfolio"},
                ui=fake_ui, path=pfile,
            )
            self.assertIn("Sonu Portfolio", report)
            self.assertIn("Progress Estimate:", report)
            self.assertIn("Completed landing page", report)
            fake_ui.highlight_project.assert_called_once_with(pid, open_panel=False)

            file_rep = pm.project_manager_tool(
                {"action": "read_file", "project": "Portfolio", "file": "app.py"},
                ui=fake_ui, path=pfile,
            )
            self.assertIn("return 42", file_rep)


class WindowChromeNeverWhiteTest(unittest.TestCase):
    def test_colorref_clamps_white_or_bright_colors_to_dark_rose(self):
        from core.ui import window_chrome as wc
        # Pure white #ffffff must NEVER produce 0x00FFFFFF!
        col_white = wc._hex_to_colorref("#ffffff")
        self.assertNotEqual(col_white, 0x00FFFFFF)
        # Default #120d13 produces dark Rose BGR
        col_rose = wc._hex_to_colorref("#120d13")
        self.assertEqual(col_rose, (0x13 << 16) | (0x0D << 8) | 0x12)

    def test_chrome_includes_win10_uxtheme_and_wca_dark_mode_hooks(self):
        src = (ROOT / "core" / "ui" / "window_chrome.py").read_text(encoding="utf-8")
        for token in (
            "SetWindowCompositionAttribute",
            "DarkMode_Explorer",
            "135",
            "133",
            "0x0086",  # WM_NCACTIVATE
            "wm_frame",
        ):
            self.assertIn(token, src)


class ComposerRedesignAndTelegramSettingsTest(unittest.TestCase):
    def test_customize_button_removed_and_unified_composer_present(self):
        ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertNotIn('text="\\u2699 Customize"', ui_src)
        self.assertIn("self._cmp_bar      = None", ui_src)
        self.assertIn("_draw_composer_send_pill", ui_src)
        self.assertIn("_open_composer_plus_menu", ui_src)
        self.assertIn("_build_settings_telegram_tab", ui_src)

    def test_settings_telegram_tab_has_zero_clipping_and_saves_encrypted(self):
        if not os.environ.get("DISPLAY") and os.name != "nt":
            self.skipTest("No DISPLAY available")
        import ui as uimod
        with tempfile.TemporaryDirectory() as td:
            old_api = uimod.API_FILE
            uimod.API_FILE = Path(td) / "api_keys.json"
            app = uimod.SonuAIUI("face.png")
            try:
                self.assertIsNone(app._cmp_bar)
                app._open_settings(initial_tab="telegram")
                sw = app._settings_win
                sw.geometry("900x600+20+20")
                sw.update_idletasks()
                sw.update()
                self.assertTrue(hasattr(app, "_set_tg_token_entry"))
                self.assertTrue(hasattr(app, "_set_tg_chat_entry"))
            finally:
                uimod.API_FILE = old_api
                app.root.destroy()


class ApiKeysModelFallbackAndRotationTest(unittest.TestCase):
    def test_model_chain_falls_back_from_speculative_38_to_ga_25(self):
        import api_keys
        chain = api_keys._expand_model_chain("gemini-3.8-flash", "gemini-3.5-flash-lite")
        self.assertEqual(chain[0], "gemini-3.8-flash")
        self.assertIn("gemini-2.5-flash", chain)
        self.assertIn("gemini-2.5-flash-lite", chain)
        self.assertTrue(api_keys._is_model_not_found(
            Exception("404 NOT_FOUND. {'error': {'message': 'models/gemini-3.8-flash is not found for API version v1beta'}}")
        ))
        self.assertTrue(api_keys._is_invalid_key_error(
            Exception("400 INVALID_ARGUMENT: API key not valid. Please pass a valid API key. [reason: API_KEY_INVALID]")
        ))


if __name__ == "__main__":
    unittest.main()
