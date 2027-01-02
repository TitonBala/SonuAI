"""v3.2.6 master-plan completion (user directive: implement everything
in docs/SONUAI_MASTER_PLAN_v323_BN.md that the standing invariants
allow — no local LLM, ≤400 MiB cap):

- P2.1 (lightweight path): rule-based ZERO-NETWORK fact extraction
  (`extract_facts_locally`) pulls clearly-stated bn/hi/en facts out of
  offline user turns into the SAME core memory — no LLM involved.
- P3.1: offline turns are queued in core memory
  (notes.offline_fact_backfill) and drained through the existing
  consent-gated provider extractor on Live reconnect.
- P3.2: prompts now use `merged_memory_for_prompt()` — active
  character facts win, shared global facts fill gaps, profile fills
  identity — the same union tool search already used.
- P2.2 (partial, honest): offline screen questions are recognised,
  answered with a screen-specific notice, and queued for the
  reconnect flush where Live can actually see the screen.
- P1 helper: the spoken `self_check` tool probes ears/mouth/memory/
  screen/wake/connection on the real device in one utterance.
- P2.3/P2.4/local-LLM stay deliberately NOT restored: they would
  breach the user's own ≤400 MiB cap / no-local-LLM invariants
  (playwright +~100 MB, mediapipe +~63 MB) — see the v3.2.6 plan.
"""
import json
import sys
import threading
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


class LocalFactExtractionTest(unittest.TestCase):
    def ex(self, text):
        from memory.memory_manager import extract_facts_locally
        return extract_facts_locally(text)

    def test_bn_identity_facts(self):
        self.assertEqual(self.ex("আমার নাম রহিম")["identity"]["name"]["value"], "রহিম")
        self.assertEqual(self.ex("আমার নাম হলো রহিম উদ্দিন")["identity"]["name"]["value"], "রহিম উদ্দিন")
        self.assertEqual(self.ex("আমার বয়স ২৫")["identity"]["age"]["value"], "25")
        self.assertEqual(self.ex("আমার বাড়ি খুলনায়")["identity"]["city"]["value"], "খুলনায়")
        self.assertEqual(self.ex("আমার জন্মদিন ১৫ আগস্ট")["identity"]["birthday"]["value"], "১৫ আগস্ট")
        self.assertEqual(self.ex("আমার পেশা শিক্ষক")["identity"]["job"]["value"], "শিক্ষক")

    def test_bn_preferences(self):
        out = self.ex("আমার প্রিয় রঙ নীল")
        self.assertEqual(out["preferences"]["favorite_color"]["value"], "নীল")
        out = self.ex("আমার পছন্দের খাবার বিরিয়ানি")
        self.assertEqual(out["preferences"]["favorite_food"]["value"], "বিরিয়ানি")

    def test_hi_facts(self):
        self.assertEqual(self.ex("मेरा नाम राहुल है")["identity"]["name"]["value"], "राहुल")
        self.assertEqual(self.ex("मेरी उम्र ३० साल है")["identity"]["age"]["value"], "30")
        self.assertEqual(self.ex("मैं ढाका में रहता हूँ")["identity"]["city"]["value"], "ढाका")
        out = self.ex("मेरा पसंदीदा रंग नीला है")
        self.assertEqual(out["preferences"]["favorite_color"]["value"], "नीला")

    def test_en_facts(self):
        self.assertEqual(self.ex("my name is Rahim Uddin")["identity"]["name"]["value"], "Rahim Uddin")
        self.assertEqual(self.ex("I am 25 years old")["identity"]["age"]["value"], "25")
        self.assertEqual(self.ex("I live in Dhaka now")["identity"]["city"]["value"], "Dhaka")
        self.assertEqual(self.ex("my birthday is 15 August")["identity"]["birthday"]["value"], "15 August")
        self.assertEqual(self.ex("I work as a teacher")["identity"]["job"]["value"], "teacher")
        out = self.ex("my favourite color is blue")
        self.assertEqual(out["preferences"]["favorite_color"]["value"], "blue")

    def test_store_command_tails_are_trimmed(self):
        self.assertEqual(
            self.ex("my name is Rahim, remember it")["identity"]["name"]["value"], "Rahim")
        self.assertEqual(
            self.ex("মনে রাখো আমার নাম রহিম")["identity"]["name"]["value"], "রহিম")

    def test_questions_and_commands_extract_nothing(self):
        for text in ("আমার নাম কী?", "what is my name?", "my name is what?",
                     "তোমার নাম সোনু", "একটা ক্যালকুলেটর অ্যাপ বানাও",
                     "আমি ভালো থাকি", "স্ক্রিনে কী আছে দেখো"):
            self.assertEqual(self.ex(text), {}, text)

    def test_age_bounds(self):
        self.assertEqual(self.ex("আমার বয়স ২৫০"), {})
        self.assertEqual(self.ex("I am 0 years old"), {})


class ScreenQuestionDetectionTest(unittest.TestCase):
    def test_positive_bn_hi_en(self):
        from core.voice.offline_brain import looks_like_screen_question as f
        for text in ("স্ক্রিনে কী আছে দেখো", "পর্দায় কী দেখছো",
                     "मेरी स्क्रीन पर क्या है", "screen pe kya hai batao",
                     "what is on my screen"):
            self.assertTrue(f(text), text)

    def test_negative(self):
        from core.voice.offline_brain import looks_like_screen_question as f
        for text in ("স্ক্রিনশট নাও", "একটা গান বাজাও", "tell me a joke", ""):
            self.assertFalse(f(text), text)


class MergedPromptMemoryTest(unittest.TestCase):
    def _merged(self, active, glob, profile, scope="char1"):
        import memory.memory_manager as mm
        with mock.patch.object(mm, "load_memory", return_value=active), \
                mock.patch.object(mm, "_SCOPE", scope), \
                mock.patch.object(mm, "_read_memory_file",
                                  return_value=(glob, True)) as read_mock, \
                mock.patch.object(mm, "get_memory_dir",
                                  return_value=Path("/tmp")), \
                mock.patch("user_profile.load_profile", return_value=profile):
            out = mm.merged_memory_for_prompt()
        return out, read_mock

    def test_active_wins_global_fills_profile_fills(self):
        active = {"identity": {"name": {"value": "ActiveName"}},
                  "preferences": {"favorite_color": {"value": "red"}}}
        glob = {"identity": {"name": {"value": "GlobalName"},
                             "city": {"value": "Dhaka"}},
                "notes": {"shared_note": {"value": "g"}}}
        profile = {"user": {"email": "a@b.c"}}
        out, _ = self._merged(active, glob, profile)
        self.assertEqual(out["identity"]["name"]["value"], "ActiveName")   # active wins
        self.assertEqual(out["identity"]["city"]["value"], "Dhaka")        # global fills
        self.assertEqual(out["identity"]["email"]["value"], "a@b.c")       # profile fills
        self.assertEqual(out["notes"]["shared_note"]["value"], "g")        # global-only cat

    def test_no_scope_skips_global(self):
        active = {"identity": {"name": {"value": "Solo"}}}
        out, read_mock = self._merged(active, {"identity": {"city": {"value": "X"}}},
                                       {}, scope=None)
        read_mock.assert_not_called()
        self.assertNotIn("city", out["identity"])

    def test_never_raises_on_garbage(self):
        import memory.memory_manager as mm
        with mock.patch.object(mm, "load_memory", side_effect=RuntimeError("boom")):
            self.assertEqual(mm.merged_memory_for_prompt(), {})


class SelfCheckTest(unittest.TestCase):
    def test_structure_and_never_raises(self):
        from core.self_check import run_self_check
        res = run_self_check(live_up=False)
        self.assertIn("checks", res)
        self.assertIn("summary", res)
        self.assertIn("self-check", res["summary"])
        names = {c["name"] for c in res["checks"]}
        for expected in ("version", "ears (offline hearing bn/hi/en)",
                         "mouth (offline voices)",
                         "core memory (ONE store, online+offline)",
                         "screen capture", "wake word", "Live connection",
                         "default language"):
            self.assertIn(expected, names)
        self.assertIn("ears (offline hearing bn/hi/en)", res["report"])

    def test_all_ok_with_mocks(self):
        from core.self_check import run_self_check
        fake_vm = SimpleNamespace(
            status=lambda: {"mouth": {"bn": True, "hi": True, "en": True}})
        with mock.patch("core.voice.tinyasr_bridge.available", return_value=True), \
                mock.patch("core.voice.voice_manager.get_offline_voice_manager",
                           return_value=fake_vm), \
                mock.patch("core.privacy.is_enabled", return_value=True), \
                mock.patch("memory.memory_manager.load_memory",
                           return_value={"identity": {"name": {"value": "R"}}}), \
                mock.patch("memory.memory_manager.remember",
                           return_value="Remembered: notes/__self_check_probe__ = probe") as rem, \
                mock.patch("memory.memory_manager.forget", return_value="forgotten"), \
                mock.patch("actions.wake_word.WakeWordService",
                           lambda: types.SimpleNamespace(
                               status=lambda: "model=present; runtime=available")), \
                mock.patch.dict(sys.modules, {}, clear=False):
            # screen module may not import in every CI env — stub it out
            fake_sp = types.ModuleType("actions.screen_processor")
            fake_sp._capture_screenshot = lambda: b"\xff\xd8frame"
            with mock.patch.dict(sys.modules,
                                 {"actions.screen_processor": fake_sp}):
                res = run_self_check(live_up=True, probe_screen=True)
        report = res["report"]
        self.assertIn("ears (offline hearing bn/hi/en): ✅", report)
        self.assertIn("mouth (offline voices): ✅", report)
        self.assertIn("core memory (ONE store, online+offline): ✅", report)
        self.assertIn("Live connection: ✅", report)
        rem.assert_called_once()
        self.assertTrue(res["ok"], report)

    def test_memory_consent_off_skips_probe(self):
        from core.self_check import run_self_check
        with mock.patch("core.privacy.is_enabled", return_value=False), \
                mock.patch("memory.memory_manager.remember") as rem:
            res = run_self_check(live_up=False)
        rem.assert_not_called()
        line = [c for c in res["checks"] if c["name"].startswith("core memory")][0]
        self.assertFalse(line["ok"])
        self.assertIn("consent is OFF", line["detail"])

    def test_deep_screen_probe_permission_error_is_a_line_not_a_crash(self):
        from core.self_check import run_self_check
        fake_sp = types.ModuleType("actions.screen_processor")

        def _boom():
            raise PermissionError("Required visual permissions are OFF: screen")
        fake_sp._capture_screenshot = _boom
        with mock.patch.dict(sys.modules, {"actions.screen_processor": fake_sp}):
            res = run_self_check(live_up=True, probe_screen=True)
        line = [c for c in res["checks"] if "deep" in c["name"]][0]
        self.assertFalse(line["ok"])
        self.assertIn("consent OFF", line["detail"])


class SelfCheckToolWiringTest(unittest.TestCase):
    def test_declared_once_and_handled(self):
        import main
        names = [d.get("name") for d in main.TOOL_DECLARATIONS if isinstance(d, dict)]
        self.assertEqual(names.count("self_check"), 1)
        fake = SimpleNamespace(ui=SimpleNamespace(), speak=lambda t: None)
        handlers = main.SonuAILive._build_tool_handlers(fake)
        self.assertIn("self_check", handlers)

    def test_low_risk_no_confirmation(self):
        from safety import Risk, classify, needs_confirmation
        self.assertEqual(classify("self_check", {}), Risk.LOW)
        self.assertFalse(needs_confirmation("self_check", {}))


class _FakeBackfillSonu:
    """Binds the real v3.2.6 backfill methods for behaviour probes."""

    def __init__(self):
        import main
        self._offline_fact_extract = main.SonuAILive._offline_fact_extract.__get__(self)
        self._drain_offline_fact_backfill = (
            main.SonuAILive._drain_offline_fact_backfill.__get__(self))
        self._backfill_lock = threading.Lock()


class OfflineFactBackfillTest(unittest.TestCase):
    def test_local_extraction_and_enqueue(self):
        import main
        fake = _FakeBackfillSonu()
        seed = [["old question", "old answer"]]
        mem = {"notes": {"offline_fact_backfill": {"value": json.dumps(seed)}}}
        calls = []

        def _capture(updates, **kw):
            calls.append(updates)

        with mock.patch("main._automatic_memory_enabled", return_value=True), \
                mock.patch("main.load_memory", return_value=mem), \
                mock.patch("main.update_memory", _capture):
            fake._offline_fact_extract("আমার নাম রহিম", "মনে রাখলাম রহিম")
        # 1) local facts into the SAME core memory
        self.assertEqual(calls[0]["identity"]["name"]["value"], "রহিম")
        # 2) backfill pair appended (truncated shapes)
        pairs = json.loads(calls[1]["notes"]["offline_fact_backfill"]["value"])
        self.assertEqual(pairs[0], ["old question", "old answer"])
        self.assertEqual(pairs[1][0], "আমার নাম রহিম")

    def test_backfill_cap_20(self):
        import main
        fake = _FakeBackfillSonu()
        seed = [[f"q{i}", f"a{i}"] for i in range(20)]
        mem = {"notes": {"offline_fact_backfill": {"value": json.dumps(seed)}}}
        calls = []
        with mock.patch("main._automatic_memory_enabled", return_value=True), \
                mock.patch("main.load_memory", return_value=mem), \
                mock.patch("main.update_memory", lambda u, **kw: calls.append(u)):
            fake._offline_fact_extract("একটা নতুন প্রশ্ন এখানে", "উত্তর এখানে")
        pairs = json.loads(calls[-1]["notes"]["offline_fact_backfill"]["value"])
        self.assertEqual(len(pairs), 20)
        self.assertEqual(pairs[0], ["q1", "a1"])  # oldest dropped

    def test_consent_off_is_a_noop(self):
        import main
        fake = _FakeBackfillSonu()
        calls = []
        with mock.patch("main._automatic_memory_enabled", return_value=False), \
                mock.patch("main.update_memory", lambda u, **kw: calls.append(u)):
            fake._offline_fact_extract("আমার নাম রহিম", "উত্তর")
        self.assertEqual(calls, [])

    def test_drain_clears_and_replays_pairs(self):
        import main
        fake = _FakeBackfillSonu()
        seed = [["আমার নাম রহিম", "মনে রাখলাম"], ["दूसरा सवाल यहाँ", "जवाब यहाँ"]]
        mem = {"notes": {"offline_fact_backfill": {"value": json.dumps(seed)}}}
        cleared = {}
        replayed = []
        with mock.patch("main.load_memory", return_value=mem), \
                mock.patch("main.update_memory",
                           lambda u, **kw: cleared.update(u)), \
                mock.patch("main._update_memory_async",
                           lambda u, a: replayed.append((u, a))):
            fake._drain_offline_fact_backfill()
        self.assertEqual(replayed, [tuple(p) for p in seed])
        self.assertEqual(
            cleared["notes"]["offline_fact_backfill"]["value"], "[]")

    def test_drain_empty_is_noop(self):
        import main
        fake = _FakeBackfillSonu()
        calls = []
        with mock.patch("main.load_memory", return_value={}), \
                mock.patch("main.update_memory", lambda u, **kw: calls.append(u)), \
                mock.patch("main._update_memory_async",
                           lambda u, a: calls.append((u, a))):
            fake._drain_offline_fact_backfill()
        self.assertEqual(calls, [])


class SourcePinsTest(unittest.TestCase):
    def test_merged_prompt_sites(self):
        src = _read("main.py")
        self.assertEqual(
            src.count("format_memory_for_prompt(merged_memory_for_prompt(), "
                      "for_provider=True)"), 2)
        self.assertIn("extract_facts_locally", src)
        self.assertIn("merged_memory_for_prompt", src)

    def test_deliver_wiring_order(self):
        src = _read("main.py")
        deliver = src.index("async def _deliver_text_async")
        per = src.index("self._persist_rolling_summary()", deliver)
        ext = src.index("self._offline_fact_extract(text, reply)", per)
        self.assertLess(ext - per, 900)  # same fallback block
        seg = src[deliver:deliver + 9000]
        self.assertIn("looks_like_screen_question", seg)
        self.assertIn("memory=merged_memory_for_prompt()", seg)

    def test_master_plan_v324_document(self):
        doc = ROOT / "docs" / "SONUAI_MASTER_PLAN_v324_BN.md"
        self.assertTrue(doc.exists())
        text = doc.read_text(encoding="utf-8", errors="replace")
        self.assertGreater(len(text), 1500)
        for token in ("self_check", "backfill", "merged_memory_for_prompt",
                      "core memory", "P2"):
            self.assertIn(token, text)

    def test_reconnect_hook_after_vibe_flush(self):
        src = _read("main.py")
        conn = src.index('log("Gemini session CONNECTED")')
        flush = src.index("self._flush_vibe_queue()", conn)
        drain = src.index("self._drain_offline_fact_backfill", flush)
        self.assertLess(drain - flush, 700)


if __name__ == "__main__":
    unittest.main()
