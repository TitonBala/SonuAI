"""A4 tests — vision fix, live typing, smart barge-in, wizard DOB, themes.

Coverage for the v11.2 field report (2026-12-08):
  * api_keys.vision_generate: genai import present (the NameError fix)
  * ui: live-typing stream API (write_log_stream / _end)
  * main: smart barge-in detector (echo-floor adaptive)
  * wizard: date-of-birth age computation (calendar fields)
  * fonts: wizard palette matches the Rose theme
  * ui: Settings dialog is wide + scrollable
"""
import ast
import asyncio
import pathlib
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main as mainmod


class VisionGenaiFixTest(unittest.TestCase):
    """vision_generate referenced bare `genai` without importing it —
    every camera/screen vision call died with NameError."""

    def setUp(self):
        self.src = (ROOT / "api_keys.py").read_text(encoding="utf-8")

    def test_vision_generate_has_genai_import(self):
        fn_start = self.src.index("def vision_generate(")
        fn_end = self.src.index("def add_key(")
        body = self.src[fn_start:fn_end]
        self.assertIn("from google import genai", body,
                      "vision_generate lost its genai import")

    def test_vision_generate_compiles_clean(self):
        tree = ast.parse(self.src)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "vision_generate":
                # collect names loaded inside the function
                loaded = set()
                for n in ast.walk(node):
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                        loaded.add(n.id)
                self.assertIn("genai", loaded)
        # and the module defines/imports it somewhere usable
        self.assertIn("from google import genai", self.src)


class LiveTypingApiTest(unittest.TestCase):
    """Replies must appear in the chat WHILE the companion speaks."""

    def setUp(self):
        self.src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.msrc = (ROOT / "main.py").read_text(encoding="utf-8")

    def test_ui_has_stream_api(self):
        for m in ("def write_log_stream(", "def write_log_stream_end(",
                  "def _write_log_stream(", "def _write_log_stream_end("):
            self.assertIn(m, self.src, f"ui.py missing {m}")

    def test_receive_audio_streams_chunks_live(self):
        self.assertIn("self.ui.write_log_stream(txt)", self.msrc)
        self.assertIn("self.ui.write_log_stream_end()", self.msrc)

    def test_turn_complete_falls_back_when_no_stream(self):
        self.assertIn("if full_out and not streamed:", self.msrc)

    def test_stream_flushes_typewriter(self):
        self.assertIn("_flush_typing_now", self.src)


class SmartBargeInTest(unittest.TestCase):
    """User speaking over Sonu's voice must stop playback + open a window."""

    def _app(self):
        app = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
        app._is_speaking = False
        app._last_play_ts = 0.0
        app.ui = type("UI", (), {"muted": False, "silent_mode": False,
                                 "write_log": lambda s, t: None})()
        app._barge_hot = 0
        app._echo_floor = 0.0
        app._barge_until = 0.0
        app._barge_block_until = 0.0
        app._trigger_barge_in = lambda: setattr(app, "_barge_fired",
                                                getattr(app, "_barge_fired", 0) + 1)
        return app

    def _rms_block(self, level: int, n: int = 2048) -> bytes:
        import struct
        return struct.pack(f"<{n}h", *([level] * n))

    def test_silent_when_not_speaking(self):
        app = self._app()
        for _ in range(50):
            app._barge_check(self._rms_block(9000))
        self.assertEqual(getattr(app, "_barge_fired", 0), 0)

    def test_own_echo_does_not_trigger(self):
        app = self._app()
        app._is_speaking = True
        echo = self._rms_block(2500)          # constant room echo
        for _ in range(400):                  # ~25 s of echo
            app._barge_check(echo)
        self.assertEqual(getattr(app, "_barge_fired", 0), 0,
                         "Sonu's own echo triggered a barge-in")

    def test_user_over_echo_triggers(self):
        app = self._app()
        app._is_speaking = True
        echo = self._rms_block(2500)
        for _ in range(60):                   # echo floor settles ~2500
            app._barge_check(echo)
        loud = self._rms_block(9000)          # user talks over it
        for _ in range(BARGE_HOT_N_EXPECTED):
            app._barge_check(loud)
        self.assertGreaterEqual(getattr(app, "_barge_fired", 0), 1,
                                "user voice over echo never triggered")

    def test_trigger_opens_window_and_cooldown(self):
        app = self._app()
        app._loop = None
        real = mainmod.SonuAILive._trigger_barge_in
        real(app)
        self.assertGreater(app._barge_until, time.monotonic())
        self.assertGreater(app._barge_block_until, time.monotonic())
        self.assertEqual(app._echo_floor, 0.0)

    def test_no_trigger_when_muted_or_silent(self):
        app = self._app()
        app._is_speaking = True
        app.ui.muted = True
        for _ in range(100):
            app._barge_check(self._rms_block(12000))
        self.assertEqual(getattr(app, "_barge_fired", 0), 0)
        app.ui.muted = False
        app.ui.silent_mode = True
        for _ in range(100):
            app._barge_check(self._rms_block(12000))
        self.assertEqual(getattr(app, "_barge_fired", 0), 0)


BARGE_HOT_N_EXPECTED = mainmod.BARGE_HOT_N


class WizardDobTest(unittest.TestCase):
    """Calendar-style DOB fields → computed age (AGE_GUARD stays true)."""

    def setUp(self):
        import wizard
        self.wizard = wizard

    def test_basic_age(self):
        import datetime
        today = datetime.date(2026, 12, 8)
        a, err = self.wizard.age_from_dob("15", "3", "2000", _today=today)
        self.assertEqual(a, "26")
        self.assertEqual(err, "")

    def test_birthday_not_yet_this_year(self):
        import datetime
        today = datetime.date(2026, 12, 8)
        a, _ = self.wizard.age_from_dob("25", "12", "2000", _today=today)
        self.assertEqual(a, "25")

    def test_invalid_date(self):
        a, err = self.wizard.age_from_dob("31", "2", "2001")
        self.assertEqual(a, "")
        self.assertTrue(err)

    def test_future_date(self):
        import datetime
        today = datetime.date(2026, 12, 8)
        a, err = self.wizard.age_from_dob("1", "1", "2030", _today=today)
        self.assertEqual(a, "")
        self.assertTrue(err)

    def test_too_young_rejected(self):
        import datetime
        today = datetime.date(2026, 12, 8)
        a, err = self.wizard.age_from_dob("1", "1", "2024", _today=today)
        self.assertEqual(a, "")
        self.assertIn("at least 5", err)

    def test_non_numeric(self):
        a, err = self.wizard.age_from_dob("aa", "3", "2000")
        self.assertEqual(a, "")
        self.assertTrue(err)

    def test_finalize_keeps_age_and_stores_dob(self):
        import tempfile
        import user_profile as up
        with tempfile.TemporaryDirectory() as td:
            old_base = up.BASE_DIR
            up.BASE_DIR = pathlib.Path(td)
            try:
                prof = self.wizard.finalize_setup("bn", "bestfriend",
                                                  "Titon", "26",
                                                  dob="15/3/2000")
                self.assertEqual(prof["user"]["age"], "26")
                self.assertEqual(prof["user"]["dob"], "15/3/2000")
            finally:
                up.BASE_DIR = old_base


class WizardRoseThemeTest(unittest.TestCase):
    """First-run wizard must match the app's Rose single-color build."""

    def test_wizard_palette_is_rose(self):
        import fonts as F
        import ui as U
        rose = U.THEMES["rose"]
        self.assertEqual(F.WIZ_BG, rose["bg"])
        self.assertEqual(F.WIZ_PANEL, rose["panel"])
        self.assertEqual(F.WIZ_TEXT, rose["text"])
        self.assertEqual(F.WIZ_DIM, rose["dim"])
        self.assertEqual(F.WIZ_ACCENT, rose["pri"])

    def test_no_cyan_secondary(self):
        import fonts as F
        self.assertNotEqual(F.WIZ_ACCENT2, "#67e8f9")


class SettingsDialogStandardTest(unittest.TestCase):
    """Settings must be wide + scrollable (nothing cut off at the bottom)."""

    def setUp(self):
        self.src = (ROOT / "ui.py").read_text(encoding="utf-8")

    def _settings_fn(self):
        a = self.src.index("def _open_settings(")
        b = self.src.index("def _settings_pick_lang(")
        return self.src[a:b]

    def test_dialog_is_responsive_and_larger_than_the_legacy_fixed_window(self):
        fn = self._settings_fn()
        self.assertIn("win.resizable(True, True)", fn)
        self.assertIn("screen_w * 0.88", fn)
        self.assertIn("screen_h * 0.88", fn)
        self.assertIn("max(1024", fn)
        self.assertIn("max(720", fn)
        self.assertIn("win.minsize", fn)
        self.assertIn('win.geometry(f"{w}x{h}+', fn)

    def test_appearance_motion_row_removed(self):
        # v1.5.0 work order: Appearance section removed from Settings
        fn = self._settings_fn()
        self.assertNotIn("Live visual motion", fn)
        self.assertNotIn("_motion_var", fn)

    def test_tabs_scroll_and_fullscreen_controls_are_available(self):
        fn = self._settings_fn()
        self.assertIn("def _scrollable_tab_content()", fn)
        self.assertIn("tk.Canvas(shell", fn)
        self.assertIn("tk.Scrollbar(shell", fn)
        self.assertIn("canvas.configure(yscrollcommand=vbar.set)", fn)
        self.assertIn("def _toggle_settings_maximize()", fn)
        self.assertIn('win.attributes("-fullscreen", True)', fn)
        self.assertIn('win.bind("<Escape>", _settings_escape', fn)

    def test_desc_fonts_readable(self):
        fn = self._settings_fn()
        self.assertNotIn('font=("Segoe UI", 8)', fn)
        self.assertNotIn("wraplength=390", fn)


if __name__ == "__main__":
    unittest.main()
