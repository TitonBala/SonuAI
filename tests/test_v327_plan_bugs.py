"""v3.2.7 — next deep-audit round on the v3.2.6 plan's remaining items.

P1 (device verification) flows were traced code-side once more;
four real defects surfaced and are pinned here:

1. Language-switch misfires: "বাংলা গান বাজাও বলো তো" ("play a
   Bengali song") flipped the lock to bn, and "what is বাংলা ভাষা"
   flipped it via the bare ভাষা intent token. Bare বলো/বলুন/बोलो
   intents now require a locative language form (হিন্দিতে বলো),
   ভাষা/भाषा left the intent list, and at equal positions the
   longest alias wins (হিন্দিতে over the হিন্দি it contains).
2. Offline-brain forget only understood the prefix word order
   ("ভুলে যাও X"); the natural trailing order ("X ভুলে যাও",
   "X भूल जाओ") silently did nothing in every language. The
   trailing head form now works, mirroring store.
3. Offline brain honoured store/forget/name/summary markers only
   in the locked language — a Bengali "মনে রাখো" under a Hindi
   default saved nothing. Markers now match across bn/hi/en and
   replies use the matched language (summary questions still
   never hijack into stores, in any language).
4. Offline ear tried only the locked language's model: speech in
   another language (or a missing primary model) met silence.
   The other bundled ears now get their chance when the primary
   hears nothing; the language lock downstream still decides
   what is acted on.
5. `self_check` reported the wake word ✅ from the detector import
   alone, while the trained model file may be absent (clean
   installs ship no hey_sonuai model — it is recorded/trained by
   the user). The check now requires model + runtime present and
   says how to train it when missing.
6. Installer shipped mediapipe-only model files
   (holistic_landmarker.task 13.7 MB + face_detector.tflite)
   although the mediapipe runtime has been excluded since the
   v3.2.0 diet — pure dead weight against the lightweight rule.
   The spec glob now skips both (consumers fall back gracefully).
"""
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


class SwitchMisfireTest(unittest.TestCase):
    def sw(self, text):
        from core.live_language import detect_language_switch as f
        return f(text)

    def test_content_requests_do_not_switch(self):
        self.assertIsNone(self.sw("বাংলা গান বাজাও বলো তো"))
        self.assertIsNone(self.sw("what is বাংলা ভাষা"))
        self.assertIsNone(self.sw("tell me about English grammar"))

    def test_locative_bare_say_switches(self):
        self.assertEqual(self.sw("হিন্দিতে বলো"), "hi")
        self.assertEqual(self.sw("বাংলায় বলো"), "bn")

    def test_strong_intents_unchanged(self):
        self.assertEqual(self.sw("now speak in English"), "en")
        self.assertEqual(self.sw("switch to Hindi"), "hi")
        self.assertEqual(self.sw("speak in bengali please"), "bn")
        self.assertEqual(self.sw("ভাষা পরিবর্তন করে হিন্দি করো"), "hi")
        self.assertEqual(self.sw("বাংলায় কথা বলো"), "bn")
        self.assertEqual(self.sw("अब हिंदी में बात करो"), "hi")
        self.assertEqual(self.sw("please reply in hindi"), "hi")


class BrainCrossLangTest(unittest.TestCase):
    def _remember_fake(self, calls):
        def _fr(key, value, category="notes"):
            calls.append(value)
            return "Remembered: ok"
        return _fr

    def test_bn_store_under_hi_lock(self):
        from core.voice import offline_brain as ob
        calls = []
        with mock.patch("memory.memory_manager.remember",
                        self._remember_fake(calls)):
            reply = ob.offline_reply("মনে রাখো আমার নাম রহিম", lang="hi", memory={})
        self.assertEqual(calls, ["আমার নাম রহিম"])
        self.assertTrue(reply.startswith("মনে রাখলাম"))

    def test_hi_store_under_bn_lock(self):
        from core.voice import offline_brain as ob
        calls = []
        with mock.patch("memory.memory_manager.remember",
                        self._remember_fake(calls)):
            reply = ob.offline_reply("मेरा नाम राहुल याद रखो", lang="bn", memory={})
        self.assertEqual(calls, ["मेरा नाम राहुल"])
        self.assertTrue(reply.startswith("याद रख लिया"))

    def test_summary_question_never_hijacked_cross_lang(self):
        from core.voice import offline_brain as ob
        calls = []
        with mock.patch("memory.memory_manager.remember",
                        self._remember_fake(calls)):
            reply = ob.offline_reply("what do you remember about me",
                                      lang="bn", memory={})
        self.assertEqual(calls, [])
        self.assertIsNotNone(reply)

    def test_bn_name_question_recalls_under_hi_lock(self):
        from core.voice import offline_brain as ob
        mem = {"identity": {"name": {"value": "রহিম"}}}
        reply = ob.offline_reply("আমার নাম কী", lang="hi", memory=mem)
        self.assertIsNotNone(reply)
        self.assertIn("রহিম", reply)


class ForgetWordOrderTest(unittest.TestCase):
    def _forget(self, text, lang):
        from core.voice import offline_brain as ob
        calls = []

        def _ff(key, category="notes"):
            calls.append(key)
            return "Forgotten: notes/x"

        with mock.patch("memory.memory_manager.forget", _ff):
            reply = ob.offline_reply(text, lang=lang, memory={})
        return reply, calls

    def test_trailing_bn(self):
        reply, calls = self._forget("আমার নম্বরটা ভুলে যাও", "bn")
        self.assertTrue(reply and reply.startswith("ভুলে গেলাম"))
        self.assertEqual(len(calls), 1)

    def test_prefix_bn_unchanged(self):
        reply, calls = self._forget("ভুলে যাও আমার নম্বরটা", "bn")
        self.assertTrue(reply and reply.startswith("ভুলে গেলাম"))
        self.assertEqual(len(calls), 1)

    def test_trailing_hi_cross_lang(self):
        reply, calls = self._forget("मेरा नंबर भूल जाओ", "bn")
        self.assertTrue(reply and reply.startswith("भूल गया"))
        self.assertEqual(len(calls), 1)

    def test_en_prefix_unchanged(self):
        reply, calls = self._forget("forget my number please", "bn")
        self.assertTrue(reply and reply.startswith("Forgotten"))
        self.assertEqual(len(calls), 1)


class OfflineEarFallbackTest(unittest.TestCase):
    def _run_segment(self, avail_map, heard_text_by_lang):
        import main
        import core.voice.tinyasr_bridge as br

        inst = main.SonuAILive.__new__(main.SonuAILive)
        heard = []
        inst._on_text_command = lambda text, source="pc": heard.append(text)
        inst._current_live_language = lambda: "hi"
        inst.ui = mock.Mock()

        def _avail(lang="hi"):
            return lang in avail_map

        def _tx(samples, lang="hi", beam=4):
            return heard_text_by_lang.get(lang, "")

        with mock.patch.object(br, "available", _avail), \
                mock.patch.object(br, "transcribe", _tx), \
                mock.patch.object(br, "diagnose", return_value="missing"):
            inst._transcribe_offline_segment(b"\x01\x00" * 9000)
            for _ in range(50):
                if heard:
                    break
                time.sleep(0.1)
        return heard

    def test_bn_ear_hears_when_hi_model_missing(self):
        heard = self._run_segment(
            {"bn"}, {"bn": "ভাষা পরিবর্তন করে হিন্দি করো"})
        self.assertEqual(heard, ["ভাষা পরিবর্তন করে হিন্দি করো"])

    def test_primary_language_still_preferred(self):
        heard = self._run_segment(
            {"hi", "bn"}, {"hi": "मेरा नाम राहुल", "bn": "আমার নাম রহিম"})
        self.assertEqual(heard, ["मेरा नाम राहुल"])

    def test_silence_when_no_ear_hears(self):
        heard = self._run_segment({"hi", "bn", "en"}, {})
        self.assertEqual(heard, [])


class SelfCheckWakeTruthTest(unittest.TestCase):
    def _wake_line(self, status_text):
        from core.self_check import run_self_check
        fake = SimpleNamespace(status=lambda: status_text)
        with mock.patch("actions.wake_word.WakeWordService", lambda: fake):
            res = run_self_check(live_up=False)
        return [c for c in res["checks"] if c["name"] == "wake word"][0]

    def test_missing_model_warns_with_training_hint(self):
        line = self._wake_line("model=missing; runtime=available")
        self.assertFalse(line["ok"])
        self.assertIn("train wake word", line["detail"])

    def test_present_model_ok(self):
        line = self._wake_line("model=present; runtime=available")
        self.assertTrue(line["ok"])


class SpecDeadModelsTest(unittest.TestCase):
    def test_mediapipe_only_models_excluded(self):
        src = _read("sonu_ai.spec")
        self.assertIn("_DEAD_MODELS", src)
        self.assertIn("holistic_landmarker.task", src)
        self.assertIn("face_detector.tflite", src)
        seg = src[src.index("_DEAD_MODELS"):src.index("_DEAD_MODELS") + 700]
        self.assertIn("continue", seg)


class MasterPlanV327DocTest(unittest.TestCase):
    def test_v327_plan_document(self):
        doc = ROOT / "docs" / "SONUAI_MASTER_PLAN_v327_BN.md"
        self.assertTrue(doc.exists())
        text = doc.read_text(encoding="utf-8", errors="replace")
        self.assertGreater(len(text), 1500)
        for token in ("self_check", "core memory", "বাদ", "P1"):
            self.assertIn(token, text)


if __name__ == "__main__":
    unittest.main()
