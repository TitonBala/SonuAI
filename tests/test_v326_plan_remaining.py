"""v3.2.6 — remaining plan items, code-side completion (user directive).

The v3.2.6 plan left: P1 = device verification (owner's device; code
was verified), P2 = three items the owner confirmed DROPPED
(local LLM / playwright / mediapipe — agent stays lightweight),
P3 = tuning/watch items. This round closes the code-side parts of
P1/P3 that a deeper audit found wanting:

1. tinyASR model cache was single-slot: every language switch freed
   and reloaded the native models (offline-ear latency). Models are
   now cached per language for the process lifetime; the VAD asset
   lookup and per-model language list are memoised too.
2. `voice_manager.status()` only probed bn/en ears — with the
   Hindi-default policy a hi-only bundle reported "ears not ready".
   All three trilingual ears are probed now.
3. YouTube stream picker always took a low muxed single over a
   taller split adaptive pair (innertube ANDROID lists 360p muxed +
   1080p adaptive, so devices always got 360p). The adaptive pair
   now wins when strictly taller AND ffmpeg is really available
   (bundled imageio-ffmpeg); without ffmpeg the muxed file keeps
   playback working. Audio-only lists (music) now fall back to the
   best audio file instead of "none".
4. `apply_dedicated_app_taskbar_icon` still used blocking
   `SendMessageW` for WM_SETICON — the exact wedge the timed
   `_send_seticon` (SendMessageTimeoutW/SMTO_ABORTIFHUNG) exists to
   prevent. Both icon sizes now go through the timed send.

P1 device-only verification (real mic/accounts/screen) remains the
owner's checklist in the master plan — everything code-side that
can be proven hermetically now is.
"""
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


class _FakeLib:
    def __init__(self):
        self.loads = 0
        self.frees = 0
        self.lang_count_calls = 0

    def tinyasr_load_file(self, a, v, err, n):
        self.loads += 1
        return 1000 + self.loads

    def tinyasr_free(self, m):
        self.frees += 1

    def tinyasr_lang_count(self, m):
        self.lang_count_calls += 1
        return 1

    def tinyasr_lang(self, m, i):
        return b"bn"


class TinyasrCacheTest(unittest.TestCase):
    def setUp(self):
        import core.voice.tinyasr_bridge as br
        self.br = br
        self._save = (br._LIB, dict(br._MODELS_CACHE),
                      dict(br._LANGS_CACHE), br._VAD_TRIED, br._VAD_PATH)
        self.fake = _FakeLib()
        br._LIB = self.fake
        br._MODELS_CACHE.clear()
        br._LANGS_CACHE.clear()
        br._VAD_TRIED = False
        br._VAD_PATH = None

    def tearDown(self):
        br = self.br
        (br._LIB, saved_models, saved_langs,
         br._VAD_TRIED, br._VAD_PATH) = self._save
        br._MODELS_CACHE.clear()
        br._MODELS_CACHE.update(saved_models)
        br._LANGS_CACHE.clear()
        br._LANGS_CACHE.update(saved_langs)

    def test_models_cached_per_language_no_thrash(self):
        br = self.br
        m_bn = br._models_for("bn.tzf", "vad.onnx")
        self.assertIs(br._models_for("bn.tzf", "vad.onnx"), m_bn)
        m_hi = br._models_for("hi.tzf", "vad.onnx")
        self.assertNotEqual(m_hi, m_bn)
        # switching back reuses the bn handle — no reload, no free
        self.assertIs(br._models_for("bn.tzf", "vad.onnx"), m_bn)
        self.assertEqual(self.fake.loads, 2)
        self.assertEqual(self.fake.frees, 0)

    def test_language_list_cached(self):
        br = self.br
        key = ("bn.tzf", "vad.onnx")
        m = br._models_for(*key)
        a = br._model_languages(self.fake, m, cache_key=key)
        b = br._model_languages(self.fake, m, cache_key=key)
        self.assertEqual(a, ["bn"])
        self.assertEqual(a, b)
        self.assertEqual(self.fake.lang_count_calls, 1)

    def test_vad_path_memoised(self):
        br = self.br
        calls = []

        def _fake_find(*pats):
            calls.append(pats)
            return Path("vad.onnx")

        with mock.patch.object(br, "find_voice_asset", _fake_find):
            self.assertIsNotNone(br._vad_path())
            self.assertIsNotNone(br._vad_path())
        self.assertEqual(len(calls), 1)


class VoiceManagerStatusEarsTest(unittest.TestCase):
    def _status_with(self, ready_langs):
        from core.voice.voice_manager import get_offline_voice_manager
        mgr = get_offline_voice_manager()
        with mock.patch.object(
                mgr, "ear_available",
                side_effect=lambda lang="hi": lang in ready_langs):
            return mgr.status()

    def test_hi_only_bundle_reports_ready(self):
        self.assertTrue(self._status_with({"hi"})["ears_model_ready"])

    def test_no_ears_reports_not_ready(self):
        self.assertFalse(self._status_with(set())["ears_model_ready"])


def _fmt(url, ext="mp4", h=0, v="avc1", a="mp4a", tbr=1000):
    return {"url": url, "ext": ext, "height": h, "vcodec": v,
            "acodec": a, "tbr": tbr}


class StreamPickerPreferenceTest(unittest.TestCase):
    MUX360 = _fmt("http://x/m360", h=360)
    AD1080 = _fmt("http://x/v1080", h=1080, a="none")
    AUD = _fmt("http://x/a128", ext="m4a", h=0, v="none", tbr=128)

    def test_adaptive_wins_when_taller_and_allowed(self):
        from actions.youtube_video import _pick_stream_formats as pick
        out = pick([self.MUX360, self.AD1080, self.AUD], allow_proxy=True)
        self.assertEqual(out["mode"], "proxy")
        self.assertEqual(out["video_url"], "http://x/v1080")

    def test_muxed_wins_when_proxy_not_allowed(self):
        from actions.youtube_video import _pick_stream_formats as pick
        out = pick([self.MUX360, self.AD1080, self.AUD], allow_proxy=False)
        self.assertEqual(out["mode"], "file")
        self.assertEqual(out["url"], "http://x/m360")

    def test_split_pair_still_proxy_without_single(self):
        from actions.youtube_video import _pick_stream_formats as pick
        out = pick([self.AD1080, self.AUD], allow_proxy=False)
        self.assertEqual(out["mode"], "proxy")

    def test_audio_only_falls_back_to_audio_file(self):
        from actions.youtube_video import _pick_stream_formats as pick
        out = pick([self.AUD])
        self.assertEqual(out["mode"], "file")
        self.assertEqual(out["url"], "http://x/a128")

    def test_pinned_720_single_behaviour_unchanged(self):
        from actions.youtube_video import _pick_stream_formats as pick
        out = pick([_fmt("http://x/v720", h=720), _fmt("http://x/v360", h=360),
                    _fmt("http://x/v1080", h=1080)])
        self.assertEqual(out["mode"], "file")
        self.assertEqual(out["url"], "http://x/v720")

    def test_ffmpeg_available_checks_existence(self):
        import actions.youtube_video as yv
        with mock.patch.object(yv, "_ffmpeg_exe",
                               return_value="/nonexistent/ffmpeg-zzz"):
            self.assertFalse(yv._ffmpeg_available())
        import tempfile
        with tempfile.NamedTemporaryFile() as tf:
            with mock.patch.object(yv, "_ffmpeg_exe", return_value=tf.name):
                self.assertTrue(yv._ffmpeg_available())


class AppIconsTimedSendTest(unittest.TestCase):
    def test_dedicated_path_uses_timed_seticon(self):
        src = _read("core/ui/app_icons.py")
        start = src.index("def apply_dedicated_app_taskbar_icon(")
        end = src.index("def sonuai_ico_path(", start)
        seg = src[start:end]
        self.assertIn("_send_seticon(hwnd, ICON_BIG", seg)
        self.assertIn("_send_seticon(hwnd, ICON_SMALL", seg)
        self.assertNotIn("SendMessageW(hwnd, WM_SETICON", seg)


class MasterPlanV326DocTest(unittest.TestCase):
    def test_v326_plan_document(self):
        doc = ROOT / "docs" / "SONUAI_MASTER_PLAN_v326_BN.md"
        self.assertTrue(doc.exists())
        text = doc.read_text(encoding="utf-8", errors="replace")
        self.assertGreater(len(text), 1500)
        for token in ("self_check", "core memory", "বাদ", "P1"):
            self.assertIn(token, text)


if __name__ == "__main__":
    unittest.main()
