"""v3.2.9 — offline-brain + language-detection audit round.

Deep-trace of the remaining P1 surfaces (offline brain intents,
recall tokenization, English detection, self_check truthfulness)
found eight more real defects; each is pinned here:

1. `_tokens` split Bengali/Hindi words at combining vowel signs
   ([^\\W_]+ does not match them), so recall saw single-char
   fragments for bn/hi queries. Tokenization is now
   whitespace/punctuation based; Indic words stay whole.
2. `_slug` garbled bn/hi store keys the same way
   (আম_র_ন_ম_র_হ_ম). Keys are clean words joined by underscores now.
3. `_recall` accepted a lone value-token hit among several query
   tokens ("গান বাজাও" answered a note that merely mentions
   songs). Acceptance now needs a key hit, two value hits, or a
   single-token query hit.
4. Bare bn time marker "কয়টা" hijacked "কয়টা গান বাজাও" into a
   clock answer; bare en marker "the time" substring-matched
   "the timeline". Both replaced with phrase forms.
5. Bengali/Devanagari digit math ("৫+৫ হিসাব করো") returned
   nothing — the regex accepted the digits but the AST evaluator
   rejected them. Digits are transliterated to ASCII first.
6. Time/date/greeting/thanks/joke/help markers only matched the
   locked language (store/forget were fixed cross-language in
   v3.2.7). All now match bn/hi/en and reply in the asked language.
7. English detection missed plain statements ("my name is rahul"
   → unknown) because pronouns/auxiliaries/name were absent from
   the stopword set. Romanized bn/hi tokens (nam/naam) stay
   distinct, so their detections are unchanged.
8. `self_check` screen-capture line was ✅ from hasattr() alone
   (consent OFF still said "ready"), and the default-language
   line was ✅ even for an unsupported profile language. Screen
   now requires the consent switch; language is validated
   against bn/hi/en.
"""
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


class IndicTokenizationTest(unittest.TestCase):
    def test_bn_tokens_stay_whole(self):
        from core.voice.offline_brain import _tokens
        self.assertEqual(_tokens("আমার নাম রহিম উদ্দিন"),
                         ["নাম", "রহিম", "উদ্দিন"])

    def test_bn_slug_not_garbled(self):
        from core.voice.offline_brain import _slug
        self.assertEqual(_slug("আমার নাম রহিম"), "আমার_নাম_রহিম")

    def test_en_tokens_unchanged(self):
        from core.voice.offline_brain import _tokens
        self.assertEqual(_tokens("what is my name"), ["name"])


class TimeHijackTest(unittest.TestCase):
    def test_bn_song_count_not_clock(self):
        from core.voice.offline_brain import offline_reply
        self.assertIsNone(offline_reply("কয়টা গান বাজাও", lang="bn", memory={}))

    def test_bn_clock_still_works(self):
        from core.voice.offline_brain import offline_reply
        r = offline_reply("কয়টা বাজে বলো তো", lang="bn", memory={})
        self.assertTrue(r and ":" in r)

    def test_en_timeline_not_clock(self):
        from core.voice.offline_brain import offline_reply
        self.assertIsNone(
            offline_reply("what is the timeline of world war 2",
                          lang="en", memory={}))

    def test_en_tell_time_still_works(self):
        from core.voice.offline_brain import offline_reply
        r = offline_reply("tell me the time please", lang="en", memory={})
        self.assertTrue(r and ":" in r)


class IndicDigitMathTest(unittest.TestCase):
    def test_bn_digit_math(self):
        from core.voice.offline_brain import offline_reply
        r = offline_reply("৫+৫ হিসাব করো", lang="bn", memory={})
        self.assertTrue(r and "10" in r)

    def test_hi_digit_math_cross_lang(self):
        from core.voice.offline_brain import offline_reply
        r = offline_reply("५×३ हिसाब करो", lang="bn", memory={})
        self.assertTrue(r and "15" in r)


class CrossLangBrainTest(unittest.TestCase):
    def test_hi_time_under_bn_lock(self):
        from core.voice.offline_brain import offline_reply
        r = offline_reply("कितने बजे हैं", lang="bn", memory={})
        self.assertTrue(r and ":" in r)

    def test_en_thanks_under_bn_lock(self):
        from core.voice.offline_brain import offline_reply
        r = offline_reply("thank you so much", lang="bn", memory={})
        self.assertEqual(r, "You're welcome!")

    def test_en_joke_under_hi_lock(self):
        from core.voice.offline_brain import offline_reply
        r = offline_reply("tell me a joke", lang="hi", memory={})
        self.assertTrue(r and "cold" in r.lower() or "windows" in r.lower())

    def test_bn_joke_under_en_lock(self):
        from core.voice.offline_brain import offline_reply
        r = offline_reply("মজা বলো", lang="en", memory={})
        self.assertTrue(r and "offline" in r)

    def test_bn_greeting_under_hi_lock(self):
        from core.voice.offline_brain import offline_reply
        r = offline_reply("কেমন আছো", lang="hi", memory={})
        self.assertTrue(r and "হ্যালো" in r)


class RecallThresholdTest(unittest.TestCase):
    MEM = {"notes": {"x": {"value": "আমার গান শুনতে ভালো লাগে", "ts": 0}},
           "identity": {"name": {"value": "রহিম উদ্দিন", "ts": 0}}}

    def test_song_request_not_answered_by_note(self):
        from core.voice.offline_brain import offline_reply
        self.assertIsNone(
            offline_reply("গান বাজাও", lang="bn", memory=self.MEM))

    def test_name_question_still_recalls(self):
        from core.voice.offline_brain import offline_reply
        r = offline_reply("আমার নাম কী", lang="bn", memory=self.MEM)
        self.assertTrue(r and "রহিম উদ্দিন" in r)

    def test_single_token_name_lookup_still_recalls(self):
        from core.voice.offline_brain import offline_reply
        r = offline_reply("রহিম কে", lang="bn", memory=self.MEM)
        self.assertTrue(r and "রহিম উদ্দিন" in r)

    def test_unrelated_question_none(self):
        from core.voice.offline_brain import offline_reply
        self.assertIsNone(
            offline_reply("আমার প্রিয় রঙ কী", lang="bn", memory=self.MEM))


class EnglishDetectionTest(unittest.TestCase):
    def det(self, text):
        from core.live_language import detect_text_language as f
        return f(text)

    def test_plain_english_statements(self):
        self.assertEqual(self.det("my name is rahul"), "en")
        self.assertEqual(self.det("i am rahul"), "en")

    def test_romanized_bn_hi_not_stolen(self):
        self.assertEqual(self.det("amar nam rahul"), "bn")
        self.assertEqual(self.det("mera naam rahul hai"), "hi")
        self.assertEqual(self.det("ami valo achi"), "bn")


class SelfCheckTruthTest(unittest.TestCase):
    def _line(self, name, **patches):
        ctxs = [mock.patch(k, v) for k, v in patches.items()]
        for c in ctxs:
            c.start()
        try:
            from core.self_check import run_self_check
            res = run_self_check(live_up=False)
        finally:
            for c in ctxs:
                c.stop()
        return [c for c in res["checks"] if c["name"] == name][0]

    def test_screen_consent_off_warns(self):
        line = self._line(
            "screen capture",
            **{"core.privacy.is_enabled": lambda control, profile=None: False})
        self.assertFalse(line["ok"])
        self.assertIn("consent OFF", line["detail"])

    def test_unsupported_language_warns(self):
        import user_profile as up
        line = self._line(
            "default language",
            **{"user_profile.load_profile": lambda: {"language": "fr"}})
        self.assertFalse(line["ok"])
        self.assertIn("unsupported", line["detail"])


class MasterPlanV329DocTest(unittest.TestCase):
    def test_v329_plan_document(self):
        doc = ROOT / "docs" / "SONUAI_MASTER_PLAN_v329_BN.md"
        self.assertTrue(doc.exists())
        text = doc.read_text(encoding="utf-8", errors="replace")
        self.assertGreater(len(text), 1500)
        for token in ("offline brain", "self_check", "P1", "বাদ"):
            self.assertIn(token, text)


if __name__ == "__main__":
    unittest.main()
