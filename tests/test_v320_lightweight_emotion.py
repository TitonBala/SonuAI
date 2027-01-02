"""v3.2.0 round pins (user corrections after v3.1.0):

1. Vibe-coding mode is ALWAYS ON by default — the agent is operated
   entirely by voice; "ভাইব কোডিং চালু করো" must never be required.
   Offline, only real build/task briefs queue for reconnect; ordinary
   chat still falls through to offline_brain immediately (always-on
   must never silence offline conversation). Explicit "vibe coding
   off" restores the exact legacy behaviour.

2. Lightweight build: playwright (161 MB driver/Node), mediapipe
   (63 MB) and yt_dlp (26 MB) are excluded from the bundle — each has
   a graceful runtime fallback already in code (system-browser open,
   YuNet+cv2 beauty, innertube streams). The v3.1.0 en/hi ears were
   removed again; bn ear stays. Original 400/416 MiB installer caps
   restored.

3. Emotional offline voice is the priority: romantic/sulky/sad slow
   profiles exist, reply-emotion detection tilts delivery, and the
   piper engine really applies speed (length_scale) + pitch shaping
   per character.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


def _load_main():
    import main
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
    """Binds the real vibe methods; deliberately does NOT set
    _vibe_coding unless a test asks (exercises the default)."""

    def __init__(self):
        import main
        self._maybe_vibe_coding = main.SonuAILive._maybe_vibe_coding.__get__(self)
        self._vibe_say = main.SonuAILive._vibe_say.__get__(self)
        self.ui = _FakeUI()
        self.session = None
        self._ready = False
        self._lang = "bn"
        self.offline_calls = []
        self.speak_calls = []

    def _current_live_language(self):
        return self._lang

    def speak(self, text):
        self.speak_calls.append(text)

    def _offline_speak(self, text, force=False):
        self.offline_calls.append(text)


class VibeAlwaysOnTest(unittest.TestCase):
    def test_class_default_is_on(self):
        main = _load_main()
        self.assertIs(main.SonuAILive._vibe_coding, True)
        self.assertIn("    _vibe_coding       = True", _read("main.py"))

    def test_online_chat_prefixed_by_default(self):
        fake = _FakeSonu()
        fake.session = object()
        fake._ready = True
        result = fake._maybe_vibe_coding("তুমি কেমন আছো?")
        self.assertIsInstance(result, str)
        self.assertTrue(result.startswith("[VIBE CODING MODE"))
        self.assertIn("তুমি কেমন আছো?", result)

    def test_offline_chat_falls_through_without_queueing(self):
        fake = _FakeSonu()  # session down, no _vibe_coding attr set
        result = fake._maybe_vibe_coding("একটা গান বাজাও")
        self.assertIs(result, False)  # -> offline_brain handles it now
        self.assertEqual(fake.offline_calls, [])  # no queue confirmation
        self.assertEqual(getattr(fake, "_vibe_queue", []), [])

    def test_offline_bn_task_queues_by_default(self):
        fake = _FakeSonu()
        result = fake._maybe_vibe_coding("একটা ওয়েবসাইট বানাও")
        self.assertEqual(result, "queued")
        self.assertEqual(fake._vibe_queue, ["একটা ওয়েবসাইট বানাও"])

    def test_offline_en_task_queues_by_default(self):
        fake = _FakeSonu()
        fake._lang = "en"
        result = fake._maybe_vibe_coding("build me a snake game please")
        self.assertEqual(result, "queued")
        self.assertEqual(fake._vibe_queue, ["build me a snake game please"])

    def test_explicit_off_restores_legacy(self):
        fake = _FakeSonu()
        self.assertEqual(fake._maybe_vibe_coding("ভাইব কোডিং বন্ধ করো"), "toggle")
        self.assertFalse(fake._vibe_coding)
        # With mode off, even a task brief takes the legacy path offline.
        self.assertIs(fake._maybe_vibe_coding("একটা ওয়েবসাইট বানাও"), False)
        self.assertEqual(getattr(fake, "_vibe_queue", []), [])

    def test_task_classifier(self):
        main = _load_main()
        for text in ("ক্যালকুলেটর বানাও", "ওয়েবসাইট তৈরি করো",
                     "एक ऐप बनाओ", "create a script for me",
                     "fix the login bug", "build a todo app"):
            self.assertTrue(main._vibe_looks_like_task(text), text)
        for text in ("একটা গান বাজাও", "how are you today", "ধন্যবাদ সোনু",
                     "শুভ সকাল", "", "hi"):
            self.assertFalse(main._vibe_looks_like_task(text), text)


class EmotionChainTest(unittest.TestCase):
    def test_resolve_profile_mappings(self):
        from core.voice import emotion_profiles as ep
        self.assertEqual(ep.resolve_profile("girlfriend", "romantic"), "romantic")
        self.assertEqual(ep.resolve_profile("normal", "playful"), "happy")
        self.assertEqual(ep.resolve_profile("normal", "calm"), "calm")
        self.assertEqual(ep.resolve_profile("girlfriend", "calm"), "sulky")

    def test_detect_emotion_bn_lexicon_and_punctuation(self):
        from core.voice import emotion_profiles as ep
        self.assertEqual(ep.detect_text_emotion("তোমাকে ভালোবাসি, আমার প্রিয়"), "romantic")
        self.assertEqual(ep.detect_text_emotion("সুখবর! দারুণ খবর"), "happy")
        self.assertEqual(ep.detect_text_emotion("সত্যি!!"), "happy")
        self.assertIsNone(ep.detect_text_emotion("the meeting is at five"))

    def test_romantic_profile_is_slow_with_long_pauses(self):
        from core.voice import emotion_profiles as ep
        romantic = ep.profile_params("romantic")
        calm = ep.profile_params("calm")
        sulky = ep.profile_params("sulky")
        self.assertLess(romantic["speed"], calm["speed"])   # slower, gentler
        self.assertGreater(romantic["pause_scale"], calm["pause_scale"])
        self.assertLess(sulky["speed"], calm["speed"])      # tender/slow
        blended, _ = ep.blend_profile_params("calm", "romantic")
        self.assertLess(blended["speed"], calm["speed"])
        self.assertGreater(blended["speed"], romantic["speed"])

    def test_piper_applies_slow_speed_via_length_scale(self):
        import sys
        import types
        from unittest import mock

        import numpy as np
        from core.voice.offline_tts import _PiperEngine

        # Hermetic piper_tts stub: the Linux CI regression env does not
        # install piper-tts (sandbox does) — the length_scale contract
        # under test is ours, not piper's, so stub SynthesisConfig.
        class _Cfg:
            def __init__(self, length_scale=1.0, sentence_silence=0.0):
                self.length_scale = length_scale
                self.sentence_silence = sentence_silence

        _fake_piper = types.ModuleType("piper_tts")
        _fake_piper.SynthesisConfig = _Cfg

        seen = []

        class _Chunk:
            sample_rate = 22050
            audio_float_array = np.linspace(-0.4, 0.4, 2205, dtype=np.float32)

        class _Voice:
            def synthesize(self, sent, syn_config=None):
                seen.append(float(syn_config.length_scale))
                yield _Chunk()

        eng = object.__new__(_PiperEngine)
        eng._load = lambda: _Voice()
        with mock.patch.dict(sys.modules, {"piper_tts": _fake_piper}):
            slow = eng.synthesize(
                "hello friend",
                {"speed": 0.92, "pause_scale": 1.5, "volume": 1.0, "pitch_pct": -4.0},
                0.0,
            )
            fast = eng.synthesize(
                "hello friend",
                {"speed": 1.10, "pause_scale": 0.85, "volume": 1.0, "pitch_pct": 6.0},
                0.0,
            )
        self.assertIsNotNone(slow)
        self.assertIsNotNone(fast)
        self.assertEqual(len(seen), 2)
        # length_scale is inverse speed: the slow profile must stretch.
        self.assertGreater(seen[0], seen[1] * 1.1)

    def test_shape_waveform_dead_zone_and_real_shift(self):
        import numpy as np
        from core.voice import emotion_profiles as ep

        x = (np.sin(np.linspace(0, 6, 4000)) * 0.5).astype(np.float32)
        untouched = ep.shape_waveform(x, {"pitch_pct": 0.0, "volume": 1.0}, 1.0)
        self.assertTrue(np.allclose(untouched, x))  # <2% dead zone: pristine
        shifted = ep.shape_waveform(x, {"pitch_pct": 6.0, "volume": 1.0}, 0.0)
        # A real +6% shift resamples the waveform (length changes);
        # allclose on mismatched shapes would raise, so compare safely.
        self.assertTrue(
            shifted.size != x.size or not np.allclose(shifted, x))

    def test_character_offsets_exist(self):
        from core.voice import emotion_profiles as ep
        self.assertGreater(ep.CHARACTER_PITCH_PCT["girlfriend"], 0.0)
        self.assertNotEqual(ep.CHARACTER_SPEED.get("bestfriend", 1.0), 1.0)


class SizeDietPinsTest(unittest.TestCase):
    def test_spec_excludes_heavy_fallback_deps(self):
        spec = _read("sonu_ai.spec")
        self.assertIn('"playwright", "mediapipe", "yt_dlp"', spec)
        self.assertNotIn('_data("playwright")', spec)
        self.assertNotIn('_data("mediapipe")', spec)
        self.assertNotIn('_bins("mediapipe")', spec)
        self.assertNotIn('_data("yt_dlp")', spec)
        self.assertNotIn('"playwright", "openwakeword"', spec)

    def test_ci_trilingual_ears_and_original_caps(self):
        # v3.2.2: en/hi ears restored (user mandate: 3 languages, ears
        # always open). Caps stay at the original 400/416 MiB values.
        ci = _read(".github/workflows/windows-installer.yml")
        self.assertIn("models/bn.tzf.gz", ci)
        self.assertIn("models/en-es-it-pt.tzf.gz", ci)
        self.assertIn("models/hi-mr-ur.tzf.gz", ci)
        self.assertIn("436207616", ci)  # 416 MiB sanity cap
        self.assertIn("419430400", ci)  # 400 MiB main target
        self.assertNotIn("536870912", ci)

    def test_fallbacks_present_in_code(self):
        self.assertIn("_PLAYWRIGHT_OK", _read("actions/browser_control.py"))
        self.assertIn("_innertube_formats", _read("actions/youtube_video.py"))
        self.assertIn("_get_yunet_detector", _read("core/studio/beauty_engine.py"))


if __name__ == "__main__":
    unittest.main()
