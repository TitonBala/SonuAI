"""v3.1.0 voice-first round: one utterance starts the work.

Pins the additive surface added this round so nothing already working
can silently regress:

- wake word starts listening at launch (service self-guards consent /
  engine / model), and a wake heard while Live is down still unmutes
  + speaks instead of being silently ignored (v3.0.0 gap);
- offline ears flush long speech every ~12 s (no head-loss at the
  20 s cap);
- vibe-coding one-shot mode: bare toggle, implicit-on briefs,
  Live-prefixed briefs, offline queue + flush on (re)connect;
- emotional confirmations route Live-speak -> offline-speak;
- voice-status line names the offline engine that actually spoke;
- CI stages the en/hi tinyASR ears whose filenames match
  tinyasr_bridge._LANG_MODELS;
- ordering: project auto-start / language lock still run on the
  ORIGINAL text before the vibe hook (no behaviour change for
  non-vibe commands).
"""
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


def _load_main():
    import main  # noqa: WPS433 - repo tests import main helpers directly
    return main


class _FakeUI:
    def __init__(self):
        self.logs = []
        self.actions = []

    def write_log(self, msg):
        self.logs.append(msg)

    def write_action(self, msg):
        self.actions.append(msg)


class _FakeSonu:
    """Minimal stand-in binding the real vibe methods from SonuAILive."""

    def __init__(self):
        import main
        self._maybe_vibe_coding = main.SonuAILive._maybe_vibe_coding.__get__(self)
        self._vibe_say = main.SonuAILive._vibe_say.__get__(self)
        self._flush_vibe_queue = main.SonuAILive._flush_vibe_queue.__get__(self)
        self.ui = _FakeUI()
        self.session = None
        self._ready = False
        self._lang = "bn"
        self.speak_calls = []
        self.offline_calls = []
        self.text_calls = []

    def _current_live_language(self):
        return self._lang

    def speak(self, text):
        self.speak_calls.append(text)

    def _offline_speak(self, text, force=False):
        self.offline_calls.append(text)

    def _on_text_command(self, text, source="pc"):
        self.text_calls.append((text, source))


class VibePureHelpersTest(unittest.TestCase):
    def test_toggle_kind_on_off_none(self):
        main = _load_main()
        self.assertEqual(main._vibe_toggle_kind("vibe coding চালু করো"), "on")
        self.assertEqual(main._vibe_toggle_kind("turn vibe coding off"), "off")
        self.assertEqual(main._vibe_toggle_kind("ভাইব কোডিং বন্ধ করো"), "off")
        self.assertIsNone(main._vibe_toggle_kind("hello sonu, how are you"))
        # 'off' inside another word must not trigger (\\b boundaries).
        self.assertIsNone(main._vibe_toggle_kind("vibe coding office party"))

    def test_strip_brief_keeps_the_task(self):
        main = _load_main()
        self.assertEqual(
            main._vibe_strip_toggle_words("vibe coding চালু করো একটা ক্যালকুলেটর বানাও"),
            "একটা ক্যালকুলেটর বানাও",
        )
        self.assertEqual(
            main._vibe_strip_toggle_words("turn vibe coding on and make a snake game"),
            "and make a snake game",
        )
        self.assertEqual(main._vibe_strip_toggle_words("vibe coding"), "")
        self.assertEqual(main._vibe_strip_toggle_words(""), "")


class VibeDispatchTest(unittest.TestCase):
    def test_bare_toggle_bn_turns_on_and_confirms_emotionally(self):
        fake = _FakeSonu()
        result = fake._maybe_vibe_coding("ভাইব কোডিং চালু করো")
        self.assertEqual(result, "toggle")
        self.assertTrue(fake._vibe_coding)
        # Offline (no session): emotional confirmation via offline voice.
        self.assertEqual(len(fake.offline_calls), 1)
        self.assertIn("ভাইব কোডিং", fake.offline_calls[0])
        self.assertEqual(fake.speak_calls, [])

    def test_bare_vibe_word_turns_on(self):
        fake = _FakeSonu()
        self.assertEqual(fake._maybe_vibe_coding("vibe coding"), "toggle")
        self.assertTrue(fake._vibe_coding)

    def test_off_toggle(self):
        fake = _FakeSonu()
        fake._vibe_coding = True
        result = fake._maybe_vibe_coding("vibe coding off")
        self.assertEqual(result, "toggle")
        self.assertFalse(fake._vibe_coding)

    def test_unrelated_text_untouched_when_mode_off(self):
        fake = _FakeSonu()
        fake._vibe_coding = False  # v3.2.0: default is ON; pin legacy path
        self.assertIs(fake._maybe_vibe_coding("একটা গান বাজাও"), False)
        self.assertFalse(getattr(fake, "_vibe_coding", False))
        self.assertEqual(fake.offline_calls, [])

    def test_brief_online_is_prefixed_for_live(self):
        fake = _FakeSonu()
        fake.session = object()
        fake._ready = True
        fake._vibe_coding = True
        result = fake._maybe_vibe_coding("make a snake game in python")
        self.assertIsInstance(result, str)
        self.assertIn("VIBE CODING MODE", result)
        self.assertIn("make a snake game in python", result)

    def test_brief_offline_is_queued_not_sent(self):
        fake = _FakeSonu()
        fake._vibe_coding = True
        result = fake._maybe_vibe_coding("একটা ক্যালকুলেটর বানাও")
        self.assertEqual(result, "queued")
        self.assertEqual(fake._vibe_queue, ["একটা ক্যালকুলেটর বানাও"])
        self.assertEqual(len(fake.offline_calls), 1)  # queued confirmation

    def test_implicit_on_brief_offline_queues_and_enables(self):
        fake = _FakeSonu()
        result = fake._maybe_vibe_coding("vibe coding চালু করো একটা গেম বানাও")
        self.assertEqual(result, "queued")
        self.assertTrue(fake._vibe_coding)
        self.assertEqual(fake._vibe_queue, ["একটা গেম বানাও"])

    def test_say_routes_to_live_when_ready(self):
        fake = _FakeSonu()
        fake.session = object()
        fake._ready = True
        fake._lang = "en"
        fake._vibe_say("on")
        self.assertEqual(len(fake.speak_calls), 1)
        self.assertIn("Vibe Coding mode is on", fake.speak_calls[0])
        self.assertEqual(fake.offline_calls, [])

    def test_flush_delivers_saved_briefs_and_clears(self):
        fake = _FakeSonu()
        fake._vibe_queue = ["brief one", "brief two"]
        made = []

        class _FakeThread:
            def __init__(self, target=None, args=(), kwargs=None, **_kw):
                made.append((target, args, kwargs or {}))

            def start(self):
                pass

        with mock.patch("main.threading.Thread", _FakeThread):
            fake._flush_vibe_queue()
        self.assertEqual(fake._vibe_queue, [])
        self.assertEqual(len(made), 2)
        self.assertEqual(made[0][1], ("brief one",))
        self.assertEqual(made[1][1], ("brief two",))

    def test_flush_empty_queue_is_noop(self):
        fake = _FakeSonu()
        fake._flush_vibe_queue()  # must not raise


class VoiceFirstSourcePinsTest(unittest.TestCase):
    """Source-level pins for behaviours that need a real mic/session."""

    def test_wake_autostart_after_configure_guarded(self):
        src = _read("main.py")
        cfg = src.index("wake_service.configure(on_detect=self._on_wake_detect)")
        start = src.index("wake_service.start()", cfg)
        self.assertLess(cfg, start)
        window = src[cfg:start]
        self.assertIn('getattr(self, "_agent_off", False)', window)

    def test_wake_offline_no_longer_silently_ignored(self):
        src = _read("main.py")
        self.assertNotIn("Ignored — session not ready", src)
        self.assertIn("_wake_ack_ts", src)
        self.assertIn("Wake word heard (offline)", src)

    def test_offline_ears_long_speech_flush(self):
        src = _read("main.py")
        self.assertIn("16000 * 2 * 12", src)

    def test_vibe_flush_on_connect(self):
        src = _read("main.py")
        connected = src.index("Gemini session CONNECTED")
        flush = src.index("self._flush_vibe_queue()", connected)
        self.assertLess(connected, flush)
        self.assertLess(flush - connected, 2000)

    def test_voice_status_names_engine(self):
        src = _read("main.py")
        self.assertIn("self._last_offline_engine = _eng", src)
        self.assertIn('tail += f" via {_eng[1]}"', src)

    def test_project_autostart_still_runs_on_original_text_first(self):
        src = _read("main.py")
        sonar = src.index("def _on_text_command")
        auto = src.index("self._maybe_auto_start_project(clean)", sonar)
        vibe = src.index("self._maybe_vibe_coding(clean)", sonar)
        self.assertLess(auto, vibe)


class TrilingualEarStagingTest(unittest.TestCase):
    def test_ci_stages_trilingual_ears_and_caps(self):
        # v3.2.2: en/hi ears restored (user mandate: bn/hi/en agent
        # languages, ears always open online+offline). Filenames pinned
        # to tinyasr_bridge._LANG_MODELS; caps stay 400/416 MiB.
        from core.voice import tinyasr_bridge

        ci = _read(".github/workflows/windows-installer.yml")
        self.assertEqual(tinyasr_bridge._LANG_MODELS["bn"], ("bn.tzf",))
        self.assertEqual(tinyasr_bridge._LANG_MODELS["en"][0], "en-es-it-pt.tzf")
        self.assertEqual(tinyasr_bridge._LANG_MODELS["hi"][0], "hi-mr-ur.tzf")
        self.assertIn("models/bn.tzf.gz", ci)
        self.assertIn("models/en-es-it-pt.tzf.gz", ci)
        self.assertIn("models/hi-mr-ur.tzf.gz", ci)
        self.assertIn("436207616", ci)
        self.assertIn("419430400", ci)
        self.assertNotIn("536870912", ci)


if __name__ == "__main__":
    unittest.main()
