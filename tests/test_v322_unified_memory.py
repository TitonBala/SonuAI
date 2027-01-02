"""v3.2.2 unified core memory pins (user mandate):

- ONE memory for online + offline: both paths read/write the same
  memory_manager store (load_memory fresh in _build_config AND in
  the offline deliver path) and the same rolling conversation log.
- Offline turns persist IMMEDIATELY (same _persist_rolling_summary
  the online turn-complete path uses) — before v3.2.2 they only
  reached disk at the next online turn or agent-off, so an
  offline-only session's chats vanished on restart: exactly the
  "separate offline memory" feeling the user reported.
- Vibe briefs queued while offline are themselves saved into the
  core memory (notes.vibe_queue_pending) and restored at startup,
  so a restart never loses a spoken one-shot brief.
- Trilingual ears (bn/hi/en staging) — covered in v310/v320 pins;
  here we pin that the bridge still resolves all three languages.
"""
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


def _load_main():
    import main
    return main


class UnifiedStoreSourcePinsTest(unittest.TestCase):
    def test_both_paths_read_the_same_store(self):
        src = _read("main.py")
        # Offline deliver path passes a FRESH memory snapshot — since
        # v3.2.5 the merged prompt view (active + shared global + profile,
        # still the SAME single store) via merged_memory_for_prompt().
        self.assertIn("memory=merged_memory_for_prompt()", src)
        # Live config builder also starts from load_memory().
        cfg = src.index("def _build_config")
        self.assertIn("load_memory()", src[cfg:cfg + 400])

    def test_offline_turn_persists_immediately(self):
        src = _read("main.py")
        deliver = src.index("async def _deliver_text_async")
        rec = src.index("self._update_rolling(text, reply)", deliver)
        per = src.index("self._persist_rolling_summary()", rec)
        self.assertLess(rec, per)
        self.assertLess(per - rec, 800)  # same fallback block, not a later path

    def test_vibe_queue_persist_hooks(self):
        src = _read("main.py")
        # Enqueue + flush both persist; startup restores.
        self.assertGreaterEqual(src.count("self._persist_vibe_queue()"), 2)
        rolling_init = src.index("self._rolling_parts = []")
        restore = src.index("self._restore_vibe_queue()", rolling_init)
        self.assertLess(restore - rolling_init, 400)

    def test_trilingual_bridge_models(self):
        from core.voice import tinyasr_bridge
        self.assertEqual(tinyasr_bridge._LANG_MODELS["bn"], ("bn.tzf",))
        self.assertEqual(tinyasr_bridge._LANG_MODELS["hi"][0], "hi-mr-ur.tzf")
        self.assertEqual(tinyasr_bridge._LANG_MODELS["en"][0], "en-es-it-pt.tzf")


class _FakePersistSonu:
    """Binds the real persist/rolling methods for behaviour probes."""

    def __init__(self):
        import main
        self._persist_rolling_summary = (
            main.SonuAILive._persist_rolling_summary.__get__(self))
        self._rolling_digest = main.SonuAILive._rolling_digest.__get__(self)
        self._persist_vibe_queue = (
            main.SonuAILive._persist_vibe_queue.__get__(self))
        self._restore_vibe_queue = (
            main.SonuAILive._restore_vibe_queue.__get__(self))
        self._rolling_parts = ["User: আমার নাম রহিম\nSonu AI: মনে রাখলাম\n"]
        self._rolling_len = sum(len(x) for x in self._rolling_parts)
        self._roll_turns = 3
        self._phase_lock = threading.Lock()
        self._vibe_queue = []


class PersistBehaviorTest(unittest.TestCase):
    def test_rolling_summary_writes_core_memory_key(self):
        fake = _FakePersistSonu()
        saved = {}

        def _capture(updates):
            saved.update(updates)

        with mock.patch("main.update_memory", _capture), \
                mock.patch("core.privacy.is_enabled", return_value=True), \
                mock.patch("memory.memory_manager.force_lifelong_backup_and_gc",
                           return_value={}):
            fake._persist_rolling_summary()
        value = saved["notes"]["latest_session_context"]["value"]
        self.assertIn("আমার নাম রহিম", value)

    def test_vibe_queue_round_trip_through_core_memory(self):
        import json
        fake = _FakePersistSonu()
        fake._vibe_queue = ["একটা ক্যালকুলেটর বানাও", "build a snake game"]
        saved = {}
        with mock.patch("main.update_memory", lambda u: saved.update(u)):
            fake._persist_vibe_queue()
        stored = saved["notes"]["vibe_queue_pending"]["value"]
        self.assertEqual(json.loads(stored), fake._vibe_queue)

        fake2 = _FakePersistSonu()
        mem = {"notes": {"vibe_queue_pending": {"value": stored}}}
        with mock.patch("main.load_memory", return_value=mem):
            fake2._restore_vibe_queue()
        self.assertEqual(fake2._vibe_queue, fake._vibe_queue)


if __name__ == "__main__":
    unittest.main()
