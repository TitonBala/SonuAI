"""v3.2.1 full-agent audit fixes (user-requested re-test):

1. Offline-brain store phrasings: the natural trailing-marker order
   ("<fact> মনে রাখো" / "<fact>, remember it") and English
   "remember my name is ..." used to store nothing and fall through
   silently. Summary questions ("what do you remember about me")
   must NOT be hijacked into stores (store runs first in
   offline_reply, so marker choice is load-bearing).

2. Spoken vibe briefs bypass the text-path prefix (mic audio goes
   straight to the model). Two additive safety nets: the always-on
   execution contract in the Live system instruction (build/create/
   fix briefs execute end-to-end, no clarifying questions; safety
   guards for irreversible/outward actions unchanged), and a
   turn-complete recovery directive that fires only when the model
   deflected a task-like spoken brief with a clarifying question.

3. Tool coverage pin: every declared Gemini tool has exactly one
   handler (71/71 at audit time) — drift fails loudly here.
"""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


class OfflineStoreFixTest(unittest.TestCase):
    def _reply(self, text, lang):
        from core.voice import offline_brain as ob
        calls = []

        def _fake_remember(key, value, category="notes"):
            calls.append((key, value))
            return "Remembered: ok"

        with mock.patch("memory.memory_manager.remember", _fake_remember):
            reply = ob.offline_reply(text, lang=lang, memory={})
        return reply, calls

    def test_bn_trailing_marker_stores_head(self):
        reply, calls = self._reply("আমার নাম রহিম মনে রাখো", "bn")
        self.assertEqual(reply, "মনে রাখলাম: আমার নাম রহিম")
        self.assertEqual([v for _k, v in calls], ["আমার নাম রহিম"])

    def test_bn_prefix_marker_still_works(self):
        reply, calls = self._reply("মনে রাখো আমার নাম রহিম", "bn")
        self.assertEqual(reply, "মনে রাখলাম: আমার নাম রহিম")
        self.assertEqual(len(calls), 1)

    def test_en_remember_my_stores(self):
        reply, calls = self._reply("remember my name is Rahim", "en")
        self.assertTrue(reply.startswith("Got it"))
        self.assertEqual([v for _k, v in calls], ["name is Rahim"])

    def test_en_trailing_remember_it_stores(self):
        reply, calls = self._reply("my name is Rahim, remember it", "en")
        self.assertTrue(reply.startswith("Got it"))
        self.assertEqual([v for _k, v in calls], ["my name is Rahim"])

    def test_leading_comma_stripped_from_reply(self):
        reply, _calls = self._reply("মনে রেখো, আমার বয়স ২৫", "bn")
        self.assertEqual(reply, "মনে রাখলাম: আমার বয়স ২৫")

    def test_summary_questions_are_not_hijacked_into_stores(self):
        for text in ("what do you remember about me", "do you remember me"):
            _reply, calls = self._reply(text, "en")
            self.assertEqual(calls, [], text)

    def test_question_is_never_a_store(self):
        _reply, calls = self._reply("আমার নাম কী?", "bn")
        self.assertEqual(calls, [])


class SpokenVibeRecoveryTest(unittest.TestCase):
    def test_reply_asks_question_helper(self):
        import main
        self.assertTrue(main._vibe_reply_asks_question("কোন ধরনের ক্যালকুলেটর চান?"))
        self.assertTrue(main._vibe_reply_asks_question("What kind of app should it be?"))
        self.assertFalse(main._vibe_reply_asks_question("বানিয়ে দিলাম!"))
        self.assertFalse(main._vibe_reply_asks_question(""))
        self.assertFalse(main._vibe_reply_asks_question("কথা বলছি? " * 40))  # too long

    def test_prompt_block_and_injection_present(self):
        src = _read("main.py")
        self.assertIn("[VIBE CODING MODE — VOICE-FIRST EXECUTION]", src)
        self.assertIn("_vibe_reply_asks_question(full_out)", src)
        self.assertIn("clarification-recovery directive sent", src)
        # The prompt block is gated on vibe mode being on.
        idx = src.index("[VIBE CODING MODE — VOICE-FIRST EXECUTION]")
        window = src[max(0, idx - 600):idx]
        self.assertIn('getattr(self, "_vibe_coding", True)', window)


class ToolCoverageTest(unittest.TestCase):
    def test_every_declared_tool_has_a_handler(self):
        import main

        declared = set()
        for d in main.TOOL_DECLARATIONS:
            if isinstance(d, dict) and "name" in d:
                declared.add(d["name"])
            elif isinstance(d, dict):
                for fd in d.get("function_declarations", []):
                    if isinstance(fd, dict) and "name" in fd:
                        declared.add(fd["name"])
        self.assertGreater(len(declared), 50)

        fake = SimpleNamespace(ui=SimpleNamespace(), speak=lambda t: None)
        handlers = main.SonuAILive._build_tool_handlers(fake)
        self.assertEqual(declared, set(handlers.keys()))


if __name__ == "__main__":
    unittest.main()
