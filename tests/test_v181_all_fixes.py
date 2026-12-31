"""Comprehensive regression test suite for SonuAI v1.8.1 Master Upgrade."""

from __future__ import annotations

import array
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class TestV181HearingAndMic(unittest.TestCase):
    def test_app_version_is_181(self):
        import main
        self.assertEqual(main.APP_VERSION, "2.7.10")

    def test_stop_playback_resets_echo_gate_immediately(self):
        import main
        live = main.SonuAILive(MagicMock(), initial_active=False)
        live._last_play_ts = time.monotonic()
        self.assertTrue(live._echo_gate())
        live._stop_playback()
        self.assertEqual(live._last_play_ts, 0.0)
        self.assertFalse(live._echo_gate())

    def test_mic_noise_floor_capped_during_loud_youtube_playback(self):
        import main
        ui = MagicMock()
        ui.muted = False
        ui.silent_mode = False
        live = main.SonuAILive(ui, initial_active=False)
        live._is_speaking = False
        live._last_play_ts = 0.0
        loud_room = array.array("h", [4000] * 1024).tobytes()
        for _ in range(30):
            live._barge_check(loud_room)
        self.assertLessEqual(live._mic_noise, 320.0)

    def test_48khz_to_16khz_resampler_and_quiet_agc(self):
        import main
        # 3072 samples at 48kHz -> 1024 samples at 16kHz; quiet speech ~250 RMS boosted cleanly
        quiet_48k = array.array("h", [250 if (i % 8 < 4) else -250 for i in range(3072)]).tobytes()
        out_16k = main.SonuAILive._normalize_and_resample_mic(quiet_48k, 48000)
        self.assertEqual(len(out_16k), 1024 * 2)
        rms_after = main._block_rms(out_16k)
        self.assertGreater(rms_after, 500.0)
        self.assertLessEqual(rms_after, 32767.0)

    def test_session_resumption_handle_wired_into_live_config(self):
        import main
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("handle=getattr(self, \"_resumption_handle\", None)", src)
        self.assertIn("session_resumption_update", src)


class TestV181UnifiedCameraAndHDVision(unittest.TestCase):
    def test_black_ir_frame_rejected_while_rgb_frame_accepted(self):
        import numpy as np
        from core.vision.camera_broker import is_valid_visual_frame, encode_bgr_to_jpeg

        black_ir = np.zeros((480, 640, 3), dtype=np.uint8)
        self.assertFalse(is_valid_visual_frame(black_ir))

        real_rgb = np.full((480, 640, 3), 95, dtype=np.uint8)
        self.assertTrue(is_valid_visual_frame(real_rgb))
        jpeg = encode_bgr_to_jpeg(real_rgb)
        self.assertIsNotNone(jpeg)
        self.assertTrue(jpeg.startswith(b"\xff\xd8"))

    def test_screen_processor_upgraded_to_hd_720p(self):
        from actions import screen_processor
        self.assertEqual(screen_processor.IMG_MAX_W, 1280)
        self.assertEqual(screen_processor.IMG_MAX_H, 720)


class TestV181MandatoryPublishPermissionGate(unittest.TestCase):
    def test_casual_affirmative_without_pending_token_never_sets_human_confirmed(self):
        import main
        from safety import clear_pending_tokens, issue_confirmation_token

        clear_pending_tokens()
        live = main.SonuAILive(MagicMock(), initial_active=False)
        self.assertFalse(live._human_confirmed)

        # Casual 'আচ্ছা ঠিক আছে' when NO tool asked for permission must NOT arm _human_confirmed!
        live._mark_human_confirmed()
        self.assertFalse(live._human_confirmed)

        # Once a pending challenge token IS issued, _mark_human_confirmed arms consent cleanly
        tok = issue_confirmation_token("connected_app", {"app": "facebook", "action": "publish", "message": "Hello"})
        self.assertTrue(bool(tok))
        live._mark_human_confirmed()
        self.assertTrue(live._human_confirmed)
        clear_pending_tokens()

    def test_all_social_publish_paths_strictly_require_confirmation(self):
        from safety import Risk, classify, needs_confirmation

        for act in ("publish", "publish_post", "post", "create_post", "share", "tweet", "story", "reel", "comment"):
            args = {"app": "facebook", "action": act, "message": "Test post"}
            self.assertEqual(classify("connected_app", args), Risk.HIGH)
            self.assertTrue(needs_confirmation("connected_app", args, confirm=False))
            # Forged confirm=True without valid token MUST remain blocked
            self.assertTrue(needs_confirmation("connected_app", args, confirm=True, confirm_token="forged"))

        # Browser control clicking 'Publish' or 'Tweet' is ALSO gated as Risk.HIGH
        self.assertEqual(
            classify("browser_control", {"action": "click", "text": "Publish"}),
            Risk.HIGH,
        )


class TestV181ConnectedAppsIconsAndDeleteEdit(unittest.TestCase):
    def test_all_8_custom_app_icons_generated_with_unique_aumids(self):
        from core.ui.app_icons import APP_ICON_THEMES, ensure_all_app_icons

        icons = ensure_all_app_icons()
        self.assertGreaterEqual(len(icons), 8)
        self.assertIn("telegram", icons)
        self.assertIn("discord", icons)
        seen_aumids = set()
        for app_id, spec in APP_ICON_THEMES.items():
            p = icons[app_id]
            self.assertTrue(p.exists(), f"Missing icon for {app_id}")
            raw = p.read_bytes()
            # Valid Windows ICO header: reserved=0, type=1
            self.assertEqual(raw[:4], b"\x00\x00\x01\x00")
            self.assertGreater(len(raw), 4000)
            aumid = f"SonuAI.ConnectedApp.{app_id}"
            self.assertNotIn(aumid, seen_aumids)
            seen_aumids.add(aumid)
            self.assertTrue(bool(spec.get("title")))

    def test_message_delete_unsend_edit_and_silent_background_wired(self):
        import connected_apps as ca
        from actions.send_message import send_message

        # Native windows (v2.7.10, CDP retired): background agent work creates
        # the window hidden and NEVER focuses it — focus happens only inside
        # the explicit `if not background:` branch of _ensure_connected_browser.
        src = (ROOT / "connected_apps.py").read_text(encoding="utf-8")
        self.assertNotIn('cdp.call("Page.bringToFront")', src)
        self.assertIn("hidden=background", src)
        ensure_src = src[src.index("def _ensure_connected_browser"):]
        branch = ensure_src.index("if not background:")
        self.assertIn("mgr.focus(name)", ensure_src[branch:branch + 300])

        with patch.object(ca, "delete_social_message", return_value="Deleted WhatsApp message for everyone") as m_del:
            res = send_message({"action": "delete_message", "platform": "whatsapp", "receiver": "Pakhi"})
            self.assertIn("Deleted", res)
            m_del.assert_called_once()

        with patch.object(ca, "edit_social_message", return_value="Edited WhatsApp message") as m_edit:
            res2 = send_message({
                "action": "edit_message",
                "platform": "whatsapp",
                "receiver": "Pakhi",
                "message_text": "কেমন আছো পাখি?",
            })
            self.assertIn("Edited", res2)
            m_edit.assert_called_once()


class TestV181PCCleanupRecycleBinAndDiagnostics(unittest.TestCase):
    def test_clean_temp_diagnose_pc_and_system_status(self):
        from actions import computer_settings as cs
        from actions import system_status as ss

        # Create a stale temp file (> 120s old) and verify clean_temp_and_junk cleans safely
        stale_file = Path(tempfile.gettempdir()) / "sonuai_stale_junk_test.tmp"
        # Note: files with 'sonu' in name are protected! Use a generic temp filename:
        generic_stale = Path(tempfile.gettempdir()) / "tmp_junk_cache_v181_test.tmp"
        generic_stale.write_bytes(b"x" * 2048)
        old_ts = time.time() - 600
        os.utime(generic_stale, (old_ts, old_ts))

        stale_file.write_bytes(b"protected")
        os.utime(stale_file, (old_ts, old_ts))

        try:
            out_clean = cs.clean_temp_and_junk()
            self.assertIn("Cleaned", out_clean)
            self.assertFalse(generic_stale.exists(), "Stale generic temp file should be purged")
            self.assertTrue(stale_file.exists(), "Sonu-prefixed temp file must stay protected")
        finally:
            stale_file.unlink(missing_ok=True)
            generic_stale.unlink(missing_ok=True)

        diag = cs.diagnose_pc()
        self.assertIn("PC Diagnostic Report:", diag)

        top_p = ss._top_processes(5)
        self.assertNotIn("System Idle Process", top_p)


class TestV181MemoryPreFilter(unittest.TestCase):
    def test_pure_commands_filtered_locally_while_personal_facts_pass(self):
        from memory.memory_manager import _looks_like_pure_command

        self.assertTrue(_looks_like_pure_command("হ্যাঁ"))
        self.assertTrue(_looks_like_pure_command("open whatsapp"))
        self.assertTrue(_looks_like_pure_command("ভলিউম বাড়াও"))
        self.assertFalse(_looks_like_pure_command("আমার নাম টিটন এবং আমি খুলনায় থাকি"))
        self.assertFalse(_looks_like_pure_command("My favorite programming language is Python"))


if __name__ == "__main__":
    unittest.main()
