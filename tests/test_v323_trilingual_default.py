"""v3.2.3 trilingual audit pins (user mandate):

Default language is Hindi ALWAYS (every subsystem fallback), while an
explicitly chosen profile language (bn/en) stays respected. Before
this round the core chain already defaulted to hi
(user_profile.DEFAULT_LANG, _current_live_language, live_language),
but pockets remained: offline_brain fell back to English,
normalize_lang passed garbage codes through, and the ASR/ear
defaults were Bengali. All unified to hi here.

Also pins the updated master plan document's existence.
"""
import inspect
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


class DefaultLanguageChainTest(unittest.TestCase):
    def test_profile_default_is_hindi(self):
        import user_profile as up
        self.assertEqual(up.DEFAULT_LANG, "hi")
        for code in ("bn", "hi", "en"):
            self.assertIn(code, up.ALLOWED_LANGS)

    def test_offline_brain_lang_code_defaults_hindi(self):
        from core.voice import offline_brain as ob
        self.assertEqual(ob._lang_code(None), "hi")
        self.assertEqual(ob._lang_code(""), "hi")
        self.assertEqual(ob._lang_code("xx"), "hi")
        # Explicit languages unchanged.
        self.assertEqual(ob._lang_code("bn-IN"), "bn")
        self.assertEqual(ob._lang_code("hi"), "hi")
        self.assertEqual(ob._lang_code("en-US"), "en")

    def test_normalize_lang_defaults_hindi_never_garbage(self):
        from core.voice import offline_tts as ot
        self.assertEqual(ot.normalize_lang(""), "hi")
        self.assertEqual(ot.normalize_lang("fr"), "hi")
        self.assertEqual(ot.normalize_lang("bn"), "bn")
        self.assertEqual(ot.normalize_lang("hi"), "hi")
        self.assertEqual(ot.normalize_lang("en-US"), "en")

    def test_bridge_and_manager_defaults_are_hindi(self):
        from core.voice import tinyasr_bridge as tb
        from core.voice.voice_manager import OfflineVoiceManager
        for fn in (tb.available, tb.diagnose, tb.transcribe):
            self.assertEqual(
                inspect.signature(fn).parameters["lang"].default, "hi", fn)
        for fn in (OfflineVoiceManager.ear_available, OfflineVoiceManager.hear):
            self.assertEqual(
                inspect.signature(fn).parameters["lang"].default, "hi", fn)

    def test_current_live_language_fresh_profile_is_hindi(self):
        import main
        fake = SimpleNamespace()  # no _live_language cached
        method = main.SonuAILive._current_live_language.__get__(fake)
        with mock.patch.object(main.up, "get_profile", return_value={}):
            self.assertEqual(method(), "hi")

    def test_current_live_language_respects_explicit_choice(self):
        import main
        fake = SimpleNamespace()
        method = main.SonuAILive._current_live_language.__get__(fake)
        with mock.patch.object(
                main.up, "get_profile", return_value={"language": "bn"}):
            self.assertEqual(method(), "bn")
        fake2 = SimpleNamespace()
        method2 = main.SonuAILive._current_live_language.__get__(fake2)
        with mock.patch.object(
                main.up, "get_profile", return_value={"language": "en"}):
            self.assertEqual(method2(), "en")


class DefaultLanguageSourcePinsTest(unittest.TestCase):
    def test_offline_ear_fallback_is_hindi(self):
        src = _read("main.py")
        start = src.index("def _transcribe_offline_segment")
        end = src.index("def _offline_mic_put", start)
        region = src[start:end]
        self.assertNotIn('or "bn"', region)
        self.assertIn('or "hi"', region)

    def test_live_speech_code_fallback_hi_in(self):
        src = _read("main.py")
        self.assertIn('"hi-IN"', src)

    def test_master_plan_document_exists(self):
        doc = ROOT / "docs" / "SONUAI_MASTER_PLAN_v323_BN.md"
        self.assertTrue(doc.exists())
        text = doc.read_text(encoding="utf-8", errors="replace")
        self.assertGreater(len(text), 1500)
        self.assertIn("Hindi", text)
        self.assertIn("core memory", text)


if __name__ == "__main__":
    unittest.main()
