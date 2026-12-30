"""v1.5.6 phase tests — the new architecture (Phases 0, A, B, C, D).

Phase-A security: DPAPI keyring + plaintext migration + Settings badge.
Phase-B: session FSM (flags still mirrored — behaviour provably unchanged).
Phase-C: hardware GPU/CPU provider chain (AMD→DirectML / NVIDIA→CUDA / CPU).
Phase-D: structured local log + health counters + local crash dump.
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.security import keyring                       # noqa: E402
from core.device import hardware                        # noqa: E402
from core.session.fsm import SessionFSM, SessionState   # noqa: E402
from core.vision.screen_feed import (                   # noqa: E402
    SCREEN_WATCH_S, should_send_frame, screen_visible_from_profile)
from core.observability.structured_log import (         # noqa: E402
    HealthCounters, EventLogger)
from core.observability import crash                    # noqa: E402


# ═══════════════════ Phase-A — keyring ═══════════════════
class KeyringTest(unittest.TestCase):

    def test_non_windows_passthrough(self):
        if keyring.is_windows():
            self.skipTest("non-Windows behaviour")
        self.assertEqual(keyring.protect_value("abc123"), "abc123")
        self.assertEqual(keyring.unprotect_value("abc123"), "abc123")
        self.assertIn("dev", keyring.status())

    def test_unprotect_value_passes_plaintext(self):
        self.assertEqual(keyring.unprotect_value("plain-key"), "plain-key")

    def test_unprotect_bad_blob_is_empty_not_crash(self):
        self.assertEqual(keyring.unprotect_value("dpapi:not-base64!!"), "")

    def test_config_walk_and_roundtrip_fake(self):
        """Fake DPAPI (base64) — proves walk/roundtrip/migration logic."""
        orig_p, orig_u = keyring._dpapi_protect, keyring._dpapi_unprotect
        keyring._dpapi_protect = lambda b: b[::-1]          # reversible fake
        keyring._dpapi_unprotect = lambda b: b[::-1]
        keyring.is_windows = lambda: True                   # force win path
        try:
            cfg = {"gemini_api_key": "AAA", "gemini_api_keys": ["BBB", "CCC"],
                   "groq_api_key": "DDD", "language": "bn"}
            enc = keyring.protect_config(cfg)
            self.assertTrue(enc["gemini_api_key"].startswith("dpapi:"))
            self.assertTrue(enc["groq_api_key"].startswith("dpapi:"))
            self.assertFalse(enc["language"].startswith("dpapi:"))
            self.assertEqual(keyring.unprotect_config(enc)["gemini_api_key"],
                             "AAA")
            self.assertEqual(keyring.unprotect_config(enc)["gemini_api_keys"],
                             ["BBB", "CCC"])
        finally:
            keyring._dpapi_protect, keyring._dpapi_unprotect = orig_p, orig_u
            keyring.is_windows = lambda: sys.platform.startswith("win")

    def test_migration_roundtrip_then_swap(self):
        """Legacy plaintext file → encrypted file; original secrets preserved."""
        orig_p, orig_u = keyring._dpapi_protect, keyring._dpapi_unprotect
        keyring._dpapi_protect = lambda b: b[::-1]
        keyring._dpapi_unprotect = lambda b: b[::-1]
        keyring.is_windows = lambda: True
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "api_keys.json"
            f.write_text(json.dumps({"gemini_api_key": "SECRET-XYZ",
                                     "language": "bn"}), encoding="utf-8")
            try:
                keyring._MIGRATED.clear()
                ok = keyring.migrate_plaintext_file(f)
                self.assertTrue(ok)
                on_disk = f.read_text(encoding="utf-8")
                self.assertIn("dpapi:", on_disk)
                self.assertNotIn("SECRET-XYZ", on_disk)
                back = keyring.unprotect_config(json.loads(on_disk))
                self.assertEqual(back["gemini_api_key"], "SECRET-XYZ")
                # second call = no-op (already secured)
                self.assertFalse(keyring.migrate_plaintext_file(f))
            finally:
                keyring._dpapi_protect = orig_p
                keyring._dpapi_unprotect = orig_u
                keyring.is_windows = lambda: sys.platform.startswith("win")
                keyring._MIGRATED.clear()

    def test_migration_failure_keeps_plaintext(self):
        """User guarantee: on ANY failure the plaintext file stays intact."""
        orig_p, orig_u = keyring._dpapi_protect, keyring._dpapi_unprotect
        keyring._dpapi_protect = lambda b: b[::-1]   # protect must SUCCEED
        keyring._dpapi_unprotect = lambda b: (_ for _ in ()).throw(
            OSError("boom"))                        # roundtrip will fail
        keyring.is_windows = lambda: True
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "cfg.json"
            f.write_text(json.dumps({"groq_api_key": "KEEP-ME"}),
                         encoding="utf-8")
            try:
                keyring._MIGRATED.clear()
                self.assertFalse(keyring.migrate_plaintext_file(f))
                self.assertIn("KEEP-ME", f.read_text(encoding="utf-8"))
            finally:
                keyring._dpapi_protect = orig_p
                keyring._dpapi_unprotect = orig_u
                keyring.is_windows = lambda: sys.platform.startswith("win")
                keyring._MIGRATED.clear()

    def test_providers_config_uses_keyring(self):
        """save_config encrypts secrets before disk; load decrypts back."""
        import providers
        orig_p, orig_u = keyring._dpapi_protect, keyring._dpapi_unprotect
        keyring._dpapi_protect = lambda b: b[::-1]
        keyring._dpapi_unprotect = lambda b: b[::-1]
        keyring.is_windows = lambda: True
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "providers.json"
            with mock.patch.object(providers, "CONFIG_PATH", cfg_path):
                try:
                    keyring._MIGRATED.clear()
                    providers.save_config({"groq_api_key": "GROQSECRET",
                                           "agent_brain": "groq"})
                    disk = cfg_path.read_text(encoding="utf-8")
                    self.assertIn("dpapi:", disk)
                    self.assertNotIn("GROQSECRET", disk)
                    back = providers.load_config()
                    self.assertEqual(back["groq_api_key"], "GROQSECRET")
                    self.assertEqual(back["agent_brain"], "groq")
                finally:
                    keyring._dpapi_protect = orig_p
                    keyring._dpapi_unprotect = orig_u
                    keyring.is_windows = lambda: sys.platform.startswith("win")
                    keyring._MIGRATED.clear()


# ═══════════════════ Phase-B — session FSM ═══════════════════
class FsmTest(unittest.TestCase):

    def test_happy_path(self):
        f = SessionFSM()
        self.assertTrue(f.to("CONNECTING"))
        self.assertTrue(f.to("LIVE"))
        self.assertTrue(f.to("RECONNECTING"))
        self.assertTrue(f.to("LIVE"))
        self.assertEqual(f.state, SessionState.LIVE)

    def test_agent_off_parks_and_blocks_reconnect(self):
        f = SessionFSM()
        f.to("CONNECTING"); f.to("LIVE")
        self.assertTrue(f.to("PARKED"))
        self.assertFalse(f.to("RECONNECTING"),
                         "a parked (agent OFF) session must never reconnect")
        self.assertTrue(f.to("CONNECTING"))      # ON again
        self.assertEqual(f.state, SessionState.CONNECTING)

    def test_invalid_transition_never_raises(self):
        f = SessionFSM()
        self.assertFalse(f.to("LIVE"))           # PARKED → LIVE is illegal
        self.assertEqual(f.state, SessionState.PARKED)

    def test_history_capped(self):
        f = SessionFSM()
        for _ in range(100):
            f.to("CONNECTING"); f.to("LIVE")
        self.assertLessEqual(len(f.history()), 64)


class FsmWiringTest(unittest.TestCase):
    """main.py mirrors its flags into the FSM at all 4 transition points."""

    def test_main_wires_fsm(self):
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('self._fsm.to("LIVE")', src)
        self.assertIn('self._fsm.to("RECONNECTING")', src)
        self.assertIn('self._fsm.to("PARKED")', src)
        self.assertIn('self._fsm.to("CONNECTING")', src)
        self.assertIn("self._fsm           = SessionFSM()", src)


# ═══════════════════ Phase-C — hardware GPU/CPU ═══════════════════
class HardwareTest(unittest.TestCase):

    def test_no_ort_falls_back_to_cpu(self):
        with mock.patch.object(hardware, "available_providers",
                               return_value=[]):
            hardware._CACHE = None
            self.assertEqual(hardware.provider_chain(),
                             ["CPUExecutionProvider"])
            self.assertEqual(hardware.mode_label(), "CPU mode")
        hardware._CACHE = None

    def test_amd_directml_chain_ends_in_cpu(self):
        with mock.patch.object(hardware, "available_providers",
                               return_value=["DmlExecutionProvider",
                                             "CPUExecutionProvider"]):
            hardware._CACHE = None
            self.assertEqual(hardware.provider_chain(),
                             ["DmlExecutionProvider", "CPUExecutionProvider"])
            self.assertIn("DirectML", hardware.mode_label())
        hardware._CACHE = None

    def test_nvidia_cuda_chain(self):
        with mock.patch.object(hardware, "available_providers",
                               return_value=["CUDAExecutionProvider",
                                             "CPUExecutionProvider"]):
            hardware._CACHE = None
            self.assertEqual(hardware.provider_chain(),
                             ["CUDAExecutionProvider", "CPUExecutionProvider"])
            self.assertIn("CUDA", hardware.mode_label())
        hardware._CACHE = None

    def test_object_detector_uses_shared_hardware_session_factory(self):
        src = (ROOT / "vision" / "object_detector.py").read_text(
            encoding="utf-8")
        self.assertIn("from core.device.hardware import create_ort_session", src)
        self.assertIn("create_ort_session(", src)
        self.assertNotIn('providers=["CPUExecutionProvider"]', src)

    def test_requirements_ship_directml(self):
        req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("onnxruntime-directml", req)


# ═══════════════════ Phase-D — observability ═══════════════════
class ObservabilityTest(unittest.TestCase):

    def test_health_counters(self):
        h = HealthCounters()
        h.inc("reconnects"); h.inc("reconnects"); h.inc("watchdog_hits", 3)
        self.assertEqual(h.snapshot(),
                         {"reconnects": 2, "watchdog_hits": 3})

    def test_event_logger_rotates(self):
        import core.observability.structured_log as sl
        with tempfile.TemporaryDirectory() as td:
            lg = EventLogger(td)
            with mock.patch.object(sl, "_MAX_BYTES", 4096):
                for i in range(200):
                    lg.log("ping", i=i, note="x" * 500)
            self.assertTrue(len(lg.tail(5)) <= 5)
            self.assertTrue(lg.path.exists())
            rotated = list(Path(td).glob("sonu_events-*.jsonl"))
            self.assertTrue(rotated, "rotation must have produced files")

    def test_crash_dump_written_local_only(self):
        h = HealthCounters(); h.inc("reconnects", 4)
        with tempfile.TemporaryDirectory() as td:
            crash._INSTALLED = False
            crash.install(h, "1.5.6-test", log_dir=td)
            try:
                raise ValueError("synthetic-test-crash")
            except ValueError:
                _k, _v, _tb = sys.exc_info()
                sys.excepthook(_k, _v, _tb)
            dumps = list(Path(td).glob("crash_*.json"))
            self.assertTrue(dumps)
            doc = json.loads(dumps[0].read_text(encoding="utf-8"))
            self.assertEqual(doc["type"], "ValueError")
            self.assertEqual(doc["counters"]["reconnects"], 4)
            self.assertEqual(doc["version"], "1.5.6-test")
            self.assertIn("synthetic-test-crash", doc["stack"])

    def test_crash_hook_never_raises(self):
        with tempfile.TemporaryDirectory() as td:
            crash._INSTALLED = False
            crash.install(None, "1.5.6-test", log_dir=td)
            sys.excepthook(KeyError, KeyError("x"), None)   # no exception
            crash._INSTALLED = False


# ═══════════════════ INV-3 core — screen feed policy ═══════════════════
class ScreenFeedPolicyTest(unittest.TestCase):

    def test_fresh_default_is_enabled_and_explicit_choice_is_preserved(self):
        self.assertTrue(screen_visible_from_profile({}))
        self.assertTrue(screen_visible_from_profile(None))
        self.assertTrue(screen_visible_from_profile(
            {"privacy_screen_visible": True}))
        self.assertFalse(screen_visible_from_profile(
            {"privacy_screen_visible": "not-a-valid-choice"}))

    def test_privacy_toggle_off(self):
        self.assertFalse(screen_visible_from_profile(
            {"privacy_screen_visible": False}))

    def test_gate_matrix(self):
        on = dict(agent_off=False, screen_visible=True, reconnecting=False,
                  has_session=True, cloud_vision_enabled=True)
        self.assertTrue(should_send_frame(**on))
        self.assertFalse(should_send_frame(**{**on, "agent_off": True}),
                         "agent OFF must stop frames")
        self.assertFalse(should_send_frame(**{**on, "screen_visible": False}),
                         "privacy toggle OFF must stop frames")
        self.assertFalse(should_send_frame(**{**on, "reconnecting": True}),
                         "reconnect must pause frames (v1.5.2 contract)")
        self.assertFalse(should_send_frame(**{**on, "has_session": False}))

    def test_interval_unchanged(self):
        self.assertEqual(SCREEN_WATCH_S, 2.5)

    def test_main_wires_gate(self):
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("screen_visible_from_profile", src)
        self.assertIn("screen_frames_skipped", src)
        self.assertIn("screen_frames_sent", src)


# ═══════════════════ version + settings wiring ═══════════════════
class V156WiringTest(unittest.TestCase):

    def test_app_version(self):
        import re
        version_src = (ROOT / "core" / "version.py").read_text(encoding="utf-8")
        self.assertRegex(version_src, r'__version__\s*=\s*["\']2\.7\.7["\']')

    def test_ui_literals_156(self):
        ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertIn('text=f\"{APP_VERSION} / TITON\"', ui_src)
        self.assertNotIn("SONU AI / 1.7.1", ui_src)
        self.assertNotIn('"1.5.2', ui_src)

    def test_settings_has_privacy_toggle(self):
        ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertIn("Privacy controls", ui_src)
        policy_src = (ROOT / "core" / "privacy" / "consent.py").read_text(encoding="utf-8")
        self.assertIn("privacy_screen_visible", policy_src)
        self.assertIn("privacy_microphone_enabled", policy_src)
        self.assertIn("privacy_camera_enabled", policy_src)
        self.assertIn("privacy_cloud_vision_enabled", policy_src)
        self.assertIn("privacy_memory_capture_enabled", policy_src)
        self.assertIn("privacy_pc_inventory_enabled", policy_src)
        self.assertIn("privacy_notifications_enabled", policy_src)
        self.assertIn("privacy_proactive_enabled", policy_src)

    def test_settings_shows_dpapi_badge(self):
        ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertIn("file_is_secured(API_FILE)", ui_src)
        self.assertIn("DPAPI", ui_src)

    def test_api_keys_uses_keyring(self):
        src = (ROOT / "api_keys.py").read_text(encoding="utf-8")
        self.assertIn("keyring as _kr", src)
        self.assertIn("load_json(CONFIG_PATH)", src)
        self.assertIn("migrate_plaintext_file", (ROOT / "core" / "security" / "keyring.py").read_text(encoding="utf-8"))


    def test_save_and_load_json_roundtrip_and_partial_migration(self):
        orig_p, orig_u = keyring._dpapi_protect, keyring._dpapi_unprotect
        keyring._dpapi_protect = lambda b: b[::-1]
        keyring._dpapi_unprotect = lambda b: b[::-1]
        keyring.is_windows = lambda: True
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "api_keys.json"
            try:
                keyring._MIGRATED.clear()
                # 1. Empty template must not trigger migration
                f.write_text(json.dumps({"gemini_api_key": ""}), encoding="utf-8")
                self.assertFalse(keyring.migrate_plaintext_file(f))
                # 2. save_json encrypts immediately on disk
                keyring.save_json(f, {"gemini_api_key": "GKEY1",
                                      "gmail_app_password": "APPPWD"})
                raw = f.read_text(encoding="utf-8")
                self.assertIn("dpapi:", raw)
                self.assertNotIn("GKEY1", raw)
                self.assertNotIn("APPPWD", raw)
                # 3. User pastes plaintext telegram_bot_token into secured file
                mixed = json.loads(raw)
                mixed["telegram_bot_token"] = "TG_PLAIN_TOKEN"
                f.write_text(json.dumps(mixed), encoding="utf-8")
                dec = keyring.load_json(f)
                self.assertEqual(dec["gemini_api_key"], "GKEY1")
                self.assertEqual(dec["gmail_app_password"], "APPPWD")
                self.assertEqual(dec["telegram_bot_token"], "TG_PLAIN_TOKEN")
                self.assertNotIn("TG_PLAIN_TOKEN", f.read_text(encoding="utf-8"))
            finally:
                keyring._dpapi_protect = orig_p
                keyring._dpapi_unprotect = orig_u
                keyring.is_windows = lambda: sys.platform.startswith("win")
                keyring._MIGRATED.clear()

    def test_all_secret_consumers_wired_to_keyring(self):
        for rel in ("ui.py", "wizard.py", "main.py", "telegram_bot.py",
                    "google_oauth.py", "actions/gmail.py",
                    "actions/monitor.py"):
            src = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("keyring as _kr", src, f"{rel} must use keyring")


if __name__ == "__main__":
    unittest.main()
