"""v3.2.5 plan re-verification pins (user directive, 2026-12-16):

The owner confirmed the three invariant-breaking plan items are
DROPPED for now — no local LLM, no playwright, no mediapipe; the
agent stays lightweight. Everything else in the master plan was
re-audited behaviour-by-behaviour (QR decode round-trip, project
auto-start, rolling-summary restart restore, both dispatch safety
paths, TTS script-truth, CI ear staging/caps, a3 budget). This file
pins the four defects that audit found and fixed:

1. Local extractor swallowed the rest of a multi-fact utterance
   ("I live in Dhaka and I work as a teacher" -> city was the whole
   sentence). Captures now cut at the first conjunction/pronoun.
2. `send_message` platform aliases lacked Hindi (व्हाट्सएप etc.) —
   a trilingual-mandate gap: unknown platforms fell through raw.
3. Bengali piper candidate order preferred the int8 file, against
   the standing FP32 decision (int8 sounds harsh/buzzy). FP32 now
   wins by pattern order; packaged output unchanged (CI stages
   FP32 only).
4. `self_check` never verified its throwaway memory probe was
   actually forgotten — a failed cleanup would leave junk in the
   ONE core memory, unreported. It now scans and warns.
"""
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


class ExtractorMultiFactTest(unittest.TestCase):
    def ex(self, text):
        from memory.memory_manager import extract_facts_locally
        return extract_facts_locally(text)

    def test_en_multi_fact_sentence_splits_cleanly(self):
        out = self.ex("my name is Rahim and I live in Dhaka")
        self.assertEqual(out["identity"]["name"]["value"], "Rahim")
        self.assertEqual(out["identity"]["city"]["value"], "Dhaka")

    def test_en_city_stops_at_conjunction(self):
        out = self.ex("I live in Dhaka and I work as a teacher")
        self.assertEqual(out["identity"]["city"]["value"], "Dhaka")
        self.assertEqual(out["identity"]["job"]["value"], "teacher")

    def test_en_favourite_and_birthday_stop_at_conjunction(self):
        out = self.ex("my favourite color is blue and I love it")
        self.assertEqual(out["preferences"]["favorite_color"]["value"], "blue")
        out = self.ex("my birthday is 15 August 1998 and I am happy")
        self.assertEqual(out["identity"]["birthday"]["value"], "15 August 1998")

    def test_bn_favourite_stops_at_possessive(self):
        out = self.ex("আমার প্রিয় রঙ নীল আমার খুব পছন্দ")
        self.assertEqual(out["preferences"]["favorite_color"]["value"], "নীল")

    def test_legit_multiword_values_survive(self):
        self.assertEqual(
            self.ex("my name is Rahim Uddin")["identity"]["name"]["value"],
            "Rahim Uddin")
        self.assertEqual(
            self.ex("I live in New York City now")["identity"]["city"]["value"],
            "New York City")
        out = self.ex("मेरा नाम राहुल है और मैं ढाका में रहता हूँ")
        self.assertEqual(out["identity"]["name"]["value"], "राहुल")
        self.assertEqual(out["identity"]["city"]["value"], "ढाका")


class HindiPlatformAliasTest(unittest.TestCase):
    def test_hindi_aliases_normalize(self):
        from actions.send_message import _normalize_platform as f
        self.assertEqual(f("व्हाट्सएप"), "whatsapp")
        self.assertEqual(f("व्हाट्सऐप"), "whatsapp")
        self.assertEqual(f("टेलीग्राम"), "telegram")
        self.assertEqual(f("मैसेंजर"), "messenger")
        self.assertEqual(f("इंस्टाग्राम"), "instagram")
        self.assertEqual(f("इन्स्टाग्राम"), "instagram")
        self.assertEqual(f("फेसबुक"), "facebook")

    def test_existing_aliases_unchanged(self):
        from actions.send_message import _normalize_platform as f
        self.assertEqual(f("হোয়াটসঅ্যাপ"), "whatsapp")
        self.assertEqual(f("টেলিগ্রাম"), "telegram")
        self.assertEqual(f("whatsapp"), "whatsapp")
        self.assertEqual(f(""), "whatsapp")


class BnVoicePreferenceTest(unittest.TestCase):
    def test_fp32_pattern_precedes_int8(self):
        from core.voice.offline_tts import OfflineTTS
        pats = OfflineTTS()._piper["bn"].patterns
        self.assertEqual(pats[0], "bn_IN-rasa_female-medium.onnx")
        self.assertLess(pats.index("bn_IN-rasa_female-medium.onnx"),
                        pats.index("bn_IN-rasa_female-medium-int8.onnx"))

    def test_fp32_file_wins_when_both_exist(self):
        import tempfile
        from core.voice.offline_tts import OfflineTTS, find_voice_asset
        pats = OfflineTTS()._piper["bn"].patterns
        with tempfile.TemporaryDirectory() as td:
            Path(td, "bn_IN-rasa_female-medium-int8.onnx").write_bytes(b"x")
            Path(td, "bn_IN-rasa_female-medium.onnx").write_bytes(b"x")
            with mock.patch.dict("os.environ", {"SONUAI_VOICE_DIR": td}):
                hit = find_voice_asset(*pats)
            self.assertIsNotNone(hit)
            self.assertTrue(str(hit).endswith("bn_IN-rasa_female-medium.onnx"))
            self.assertNotIn("int8", str(hit))


class SelfCheckLeftoverTest(unittest.TestCase):
    def test_leftover_probe_fact_is_reported(self):
        from core.self_check import run_self_check
        before = {"identity": {"name": {"value": "R"}}}
        after = {"notes": {"__self_check_probe__": {"value": "probe"}}}
        with mock.patch("core.privacy.is_enabled", return_value=True), \
                mock.patch("memory.memory_manager.load_memory",
                           side_effect=[before, after]), \
                mock.patch("memory.memory_manager.remember",
                           return_value="Remembered: notes/__self_check_probe__ = probe"), \
                mock.patch("memory.memory_manager.forget",
                           return_value="Forgotten: notes/__self_check_probe__"):
            res = run_self_check(live_up=False)
        line = [c for c in res["checks"] if c["name"].startswith("core memory")][0]
        self.assertFalse(line["ok"])
        self.assertIn("cleanup incomplete", line["detail"])


class RollingRestoreTest(unittest.TestCase):
    def _fake(self):
        import main

        class _F:
            pass

        f = _F()
        f._rolling_parts = []
        f._rolling_len = 0
        f._roll_turns = 0
        f._phase_lock = threading.Lock()
        f._rolling_digest = main.SonuAILive._rolling_digest.__get__(f)
        return f

    def test_prior_session_tail_restored_with_consent(self):
        f = self._fake()
        mem = {"notes": {"latest_session_context":
                         {"value": "User: আমার নাম রহিম\nSonu AI: মনে রাখলাম"}}}
        with mock.patch("main.load_memory", return_value=mem), \
                mock.patch("core.privacy.is_enabled", return_value=True):
            digest = f._rolling_digest()
        self.assertIn("Prior saved session context", digest)
        self.assertIn("আমার নাম রহিম", digest)

    def test_no_restore_without_consent(self):
        f = self._fake()
        mem = {"notes": {"latest_session_context": {"value": "User: x"}}}
        with mock.patch("main.load_memory", return_value=mem), \
                mock.patch("core.privacy.is_enabled", return_value=False):
            self.assertEqual(f._rolling_digest(), "")


class ProjectAutoStartTest(unittest.TestCase):
    def _inst(self):
        import main
        inst = main.SonuAILive.__new__(main.SonuAILive)
        inst.ui = mock.Mock()
        inst._maybe_auto_start_project = (
            main.SonuAILive._maybe_auto_start_project.__get__(inst))
        return inst

    def test_title_mention_ref_and_cooldown(self):
        inst = self._inst()
        items = [
            {"id": "p1", "title": "Calculator App", "updated_at": "2026-01-01"},
            {"id": "p2", "title": "Snake Game", "updated_at": "2026-06-01"},
        ]
        captured = {}

        class _FakeThread:
            def __init__(self, target=None, **kw):
                captured["target"] = target

            def start(self):
                pass

        with mock.patch("projects.load_projects", return_value=items), \
                mock.patch("threading.Thread", _FakeThread), \
                mock.patch("projects.project_manager_tool",
                           return_value="Build started OK") as pmt:
            self.assertTrue(inst._maybe_auto_start_project("Snake Game শুরু করো"))
            captured["target"]()
            args = pmt.call_args[0][0]
            self.assertEqual(args["action"], "build")
            self.assertEqual(args["project"], "Snake Game")
            # reference-token path resolves to the most recent project
            # (swap recency so it resolves to Calculator, not the
            # just-started Snake — otherwise the 20 s cooldown rightly
            # swallows the dispatch)
            items2 = [
                {"id": "p1", "title": "Calculator App", "updated_at": "2026-07-01"},
                {"id": "p2", "title": "Snake Game", "updated_at": "2026-06-01"},
            ]
            captured.clear()
            with mock.patch("projects.load_projects", return_value=items2):
                self.assertTrue(inst._maybe_auto_start_project("প্রজেক্টের কাজ শুরু করো"))
            captured["target"]()
            self.assertEqual(pmt.call_args[0][0]["project"], "Calculator App")
            # cooldown: same project inside 20 s does not re-dispatch
            captured.clear()
            self.assertTrue(inst._maybe_auto_start_project("Snake Game শুরু করো"))
            self.assertNotIn("target", captured)
            # no start token -> leaves the normal path alone
            self.assertFalse(inst._maybe_auto_start_project("আজকের আবহাওয়া কেমন"))


class QrRoundTripTest(unittest.TestCase):
    def test_display_qr_decodes_back(self):
        try:
            import cv2
            import numpy as np
        except Exception:
            self.skipTest("opencv unavailable in this environment")
        from core.mobile.qr_generator import render_qr_png_bytes_for_display
        det = cv2.QRCodeDetector()
        for payload in (
            "https://api.whatsapp.com/send?phone=8801234567890&text=SonuAI-PAIR-REF",
            "2@base64," + "Ab3dEf7hIjKlMnOpQrStUvWxYz0123456789+/" * 4,
        ):
            png = render_qr_png_bytes_for_display(payload, target_px=270)
            img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
            val, _pts, _ = det.detectAndDecode(img)
            self.assertEqual(val, payload)


class MasterPlanV325DocTest(unittest.TestCase):
    def test_v325_plan_document(self):
        doc = ROOT / "docs" / "SONUAI_MASTER_PLAN_v325_BN.md"
        self.assertTrue(doc.exists())
        text = doc.read_text(encoding="utf-8", errors="replace")
        self.assertGreater(len(text), 1500)
        for token in ("self_check", "core memory", "বাদ", "P1", "P2"):
            self.assertIn(token, text)


if __name__ == "__main__":
    unittest.main()
