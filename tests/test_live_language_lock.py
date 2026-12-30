"""Strict default-language lock for the live conversation.

Only the selected default language is shown/heard; other languages are
skipped. An explicit switch command (in any of hi/en/bn) flips the default.
"""
import unittest

from core.live_language import (
    detect_language_switch,
    detect_text_language,
    live_language_code,
    text_matches_language,
)


class DetectTextLanguageTest(unittest.TestCase):
    def test_script_detection(self):
        self.assertEqual(detect_text_language("হ্যালো, কেমন আছো?"), "bn")
        self.assertEqual(detect_text_language("नमस्ते, आप कैसे हैं?"), "hi")
        self.assertEqual(detect_text_language("Hello, how are you today?"), "en")
        self.assertEqual(detect_text_language("আজকে আবহাওয়া কেমন হবে?"), "bn")
        self.assertEqual(detect_text_language("मुझे एक गाना सुनाओ"), "hi")

    def test_other_script_and_unknown(self):
        self.assertEqual(detect_text_language("こんにちは元気ですか"), "other")
        self.assertEqual(detect_text_language(""), "unknown")
        self.assertEqual(detect_text_language("12345 !!!"), "unknown")
        self.assertEqual(detect_text_language("OK"), "unknown")

    def test_romanized(self):
        self.assertEqual(detect_text_language("ami ekta gan shunchi"), "bn")
        self.assertEqual(detect_text_language("Please open YouTube and play a song"), "en")
        self.assertEqual(detect_text_language("kya kar rahe ho tum"), "hi")


class TextMatchesLanguageTest(unittest.TestCase):
    def test_only_default_passes(self):
        self.assertTrue(text_matches_language("হ্যালো কেমন আছো", "bn"))
        self.assertFalse(text_matches_language("হ্যালো কেমন আছো", "hi"))
        self.assertFalse(text_matches_language("hello how are you today", "bn"))
        self.assertTrue(text_matches_language("hello how are you today", "en"))
        self.assertFalse(text_matches_language("こんにちは元気ですか", "en"))

    def test_unknown_is_allowed_through(self):
        self.assertTrue(text_matches_language("xyz", "en"))
        self.assertTrue(text_matches_language("OK", "bn"))

    def test_invalid_default_falls_back_to_hindi(self):
        self.assertTrue(text_matches_language("नमस्ते आप कैसे हैं", "xx"))
        self.assertFalse(text_matches_language("hello how are you", "xx"))


class DetectLanguageSwitchTest(unittest.TestCase):
    def test_explicit_switches(self):
        self.assertEqual(detect_language_switch("now speak in English"), "en")
        self.assertEqual(detect_language_switch("switch to Hindi"), "hi")
        self.assertEqual(detect_language_switch("speak in bengali please"), "bn")
        self.assertEqual(detect_language_switch("change language to English"), "en")
        self.assertEqual(detect_language_switch("ভাষা পরিবর্তন করে হিন্দি করো"), "hi")
        self.assertEqual(detect_language_switch("বাংলায় কথা বলো"), "bn")
        self.assertEqual(detect_language_switch("अब हिंदी में बात करो"), "hi")

    def test_no_switch_without_command(self):
        self.assertIsNone(detect_language_switch("please open youtube"))
        self.assertIsNone(detect_language_switch("হ্যালো কেমন আছো"))
        self.assertIsNone(detect_language_switch("tell me about English grammar"))
        self.assertIsNone(detect_language_switch(""))


class LanguageLockPromptTest(unittest.TestCase):
    def test_lock_text_is_strict(self):
        import user_profile as up
        txt = up.language_lock_text("bn")
        self.assertIn("বাংলা (bn)", txt)
        self.assertIn("SKIP", txt)
        self.assertNotIn("{{LANGUAGE}}", txt)

    def test_speech_codes(self):
        self.assertEqual(live_language_code("bn"), "bn-BD")
        self.assertEqual(live_language_code("hi"), "hi-IN")
        self.assertEqual(live_language_code("en"), "en-US")
        self.assertEqual(live_language_code("xx"), "hi-IN")


if __name__ == "__main__":
    unittest.main()
