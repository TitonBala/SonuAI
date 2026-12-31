"""v1.5.2 regression tests — user bug report 2026-12-08 (second round).

Covers: YouTube Error 153 fix + single player, DOB/timezone reaching the
model, wizard title-bar identity, live-screen watching, avatar label
removal, mic-only wave, restored glyph icons (smooth), version literals.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_SRC = (ROOT / "ui.py").read_text(encoding="utf-8")
MAIN_SRC = (ROOT / "main.py").read_text(encoding="utf-8")
YT_SRC = (ROOT / "actions" / "youtube_video.py").read_text(encoding="utf-8")
WIZ_SRC = (ROOT / "wizard.py").read_text(encoding="utf-8")
UP_SRC = (ROOT / "user_profile.py").read_text(encoding="utf-8")
ICONS_SRC = (ROOT / "icons.py").read_text(encoding="utf-8")


class YouTubeError153Test(unittest.TestCase):
    """Screenshot 528: 'Video player configuration error · Error 153'."""

    def test_embed_has_no_illegal_iv_load_policy(self):
        self.assertNotIn("iv_load_policy", YT_SRC,
                         "iv_load_policy=3 is illegal (only 1|2 valid) and "
                         "causes YouTube Error 153")

    def test_embed_params_minimal_valid(self):
        self.assertIn("autoplay=1&rel=0&modestbranding=1&playsinline=1", YT_SRC)

    def test_single_player_close_before_open(self):
        self.assertIn("def _close_previous_player", YT_SRC)
        self.assertIn("_close_previous_player()", YT_SRC,
                      "play must close the previous player first")
        # Single native window is reused/closed — no browser process at all
        self.assertIn("_close_native_window", YT_SRC)
        self.assertNotIn("--app=", YT_SRC)

    def test_only_our_window_is_closed(self):
        # never launch or kill the user's everyday browser
        self.assertNotIn("--app=", YT_SRC)
        self.assertNotIn("taskkill", YT_SRC)
        self.assertIn("get_native_window().close()", YT_SRC)


class IdentityTimezoneTest(unittest.TestCase):
    """Screenshot 527: DOB was saved but never readable by the agent."""

    def test_timezones_catalog_exists(self):
        import user_profile as up
        self.assertTrue(len(up.TIMEZONES) >= 40,
                        "dropdown must offer every-country choice")
        self.assertTrue(up.TIMEZONES[0].startswith("India"),
                        "default timezone is INDIA (user directive)")
        self.assertIn("Bangladesh", " ".join(up.TIMEZONES))

    def test_prompt_extras_includes_dob_and_timezone(self):
        import tempfile
        from unittest import mock
        import user_profile as up
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(up, "PROFILE_PATH", Path(td) / "profile.json"):
                prof = up.save_profile({
                    "wizard_completed": True, "language": "bn",
                    "active_character": "bestfriend",
                    "user": {"name": "Titon", "age": "22",
                             "dob": "14/03/2004",
                             "timezone": "Bangladesh · UTC+06:00 (Dhaka)"}})
                extras = up.prompt_extras(prof)
        self.assertIn("14/03/2004", extras,
                      "agent must be able to READ the date of birth")
        self.assertIn("DD/MM/YYYY", extras)
        self.assertIn("Bangladesh", extras)
        self.assertIn("Titon", extras)

    def test_seed_writes_dob_into_memory(self):
        import user_profile as up
        src = UP_SRC
        self.assertIn('"date_of_birth"', src)
        self.assertIn('"timezone"', src)

    def test_wizard_timezone_dropdown_present(self):
        self.assertIn("Time zone", WIZ_SRC)
        self.assertIn("_tzvar", WIZ_SRC)
        self.assertIn("TIMEZONES", WIZ_SRC)
        self.assertIn("DEFAULT_TIMEZONE", WIZ_SRC)

    def test_wizard_confirm_shows_dob(self):
        self.assertIn("Date of birth", WIZ_SRC)


class WizardIdentityTest(unittest.TestCase):
    """Screenshot 526: wizard title bar still had the default icon."""

    def test_wizard_sets_brand_icon(self):
        self.assertIn("iconbitmap", WIZ_SRC)

    def test_wizard_sets_dark_titlebar(self):
        self.assertIn("DwmSetWindowAttribute", WIZ_SRC)


class LiveScreenTest(unittest.TestCase):
    """User: agent still cannot SEE the live screen."""

    def test_screen_watch_task_exists(self):
        self.assertIn("async def _watch_screen", MAIN_SRC)
        self.assertIn("self._watch_screen()", MAIN_SRC)

    def test_frames_sent_as_media(self):
        self.assertIn('mime_type="image/jpeg"', MAIN_SRC)
        self.assertIn("send_realtime_input", MAIN_SRC)

    def test_watch_respects_agent_off_and_reconnect(self):
        self.assertIn('getattr(self, "_agent_off", False)', MAIN_SRC)
        self.assertIn('self._reconnecting', MAIN_SRC)

    def test_capture_helper_downscales(self):
        self.assertIn("SCREEN_WATCH_WIDTH", MAIN_SRC)
        self.assertIn("_capture_screen_frame", MAIN_SRC)


class AvatarWaveTest(unittest.TestCase):
    """Screenshot 529 + directives: remove labels, raise avatar, mic-only
    wave, agent voice animates the avatar."""

    def test_sonu_label_removed(self):
        # v2.5.4: Standalone "SONU" brand label upgraded to "SONU AI"; orb stage stays clean
        self.assertNotIn('text="SONU",', UI_SRC)
        self.assertIn('text="SONU AI"', UI_SRC)

    def test_presence_chip_removed(self):
        self.assertNotIn("presence-chip", UI_SRC)

    def test_avatar_raised(self):
        self.assertIn("avail_stage_h", UI_SRC)

    def test_wave_is_mic_only(self):
        i = UI_SRC.index("center line of the bars")
        body = UI_SRC[i:i + 700]
        self.assertIn('_lvl_mic', body)
        self.assertNotIn("_lvl_out", body,
                         "wave must NOT react to the agent's voice")
        self.assertIn("lvl > 0.03", body)

    def test_agent_voice_drives_avatar(self):
        i = UI_SRC.index("target_scale = random.uniform(1.05")
        body = UI_SRC[max(0, i - 300):i + 300]
        self.assertIn("_lvl_out", body)


class IconRestorationTest(unittest.TestCase):
    """User: restore the OLD glyph icons — make them smooth, not new."""

    def test_glyph_renderer_exists(self):
        self.assertIn("def glyph_photo", ICONS_SRC)
        self.assertIn("LANCZOS", ICONS_SRC)

    def test_nav_uses_original_glyphs(self):
        for ch in ("\\u25c9", "\\u25b1", "\\u2318"):
            self.assertIn(f'("{ch}", "', UI_SRC, f"missing glyph {ch}")

    def test_topbar_uses_original_glyphs(self):
        self.assertIn('"\\u2699"', UI_SRC)
        self.assertIn('"\\u26f6"', UI_SRC)

    def test_nav_no_longer_uses_new_painter_icons(self):
        self.assertNotIn('("chat",   "Conversation"', UI_SRC)


class VersionTest(unittest.TestCase):
    def test_ui_literals_are_156(self):
        self.assertIn("SONU AI", UI_SRC)
        self.assertNotIn("SONU AI / 1.7.1", UI_SRC)
        self.assertIn('text=f\"{APP_VERSION} / TITON\"', UI_SRC)
        self.assertNotIn("1.5.2 / TITON", UI_SRC)


if __name__ == "__main__":
    unittest.main()
