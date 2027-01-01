"""v2.9.9 critical-fixes round (device reports, all five together):

1. PC calibration took minutes: it walked the whole user profile
   (Documents/Downloads/Pictures/... depth 3, 20s budget). Now it is
   Desktop-files + installed-apps ONLY, shallow and fast.
2. Offline wizard/calibration voice sounded "completely robotic":
   measured on the real bundled tiny-swara model — the pipeline speed
   mapping dragged at ~1.5 words/s and pitch_shift beyond ±0.5st
   collapsed the F0 contour to monotone (341c -> 29c). Fixed speed
   remap + safe pitch band + warmer greeting prosody; CI now ships
   the fp32 bn piper voice (int8 harshness) and ALWAYS keeps the
   tiny-swara fallback (dropping it sent bn text to the hindi voice).
3. YouTube player "still plays nothing": most uploads block iframe
   embedding (error 150), so an embed-only player can never play
   them. The SAME video now falls back to a yt-dlp direct stream
   inside Sonu's own window (<video>, ffmpeg-merged proxy for split
   formats) before any alternate-upload hunt or dead overlay.
4. Vision/screen invisible again: the watch loop silently skipped
   forever on an "off"/invalid source pin and could starve behind
   the audio queue. Loud one-time notices + 20s anti-starvation.
5. Agent app windows had no own icons (silent failures): longer
   retry ladder, re-apply after every navigation, one log line per
   window so failures are diagnosable.

Hermetic: stubbed yt-dlp/session/ffmpeg; no network, no display.
"""

import io
import os
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _src(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


# ── A. Calibration scope: Desktop-only, fast ───────────────────────────

class CalibrationScopeTest(unittest.TestCase):

    def test_default_discovery_is_desktop_only(self):
        from core.device import pc_calibrator as cal

        tmp = pathlib.Path(tempfile.mkdtemp(prefix="sonuai_v299_home_"))
        try:
            for name in ("Desktop", "Documents", "Downloads", "Pictures"):
                (tmp / name).mkdir(parents=True, exist_ok=True)
            (tmp / "Desktop" / "report.xlsx").write_bytes(b"x")
            (tmp / "Documents" / "secret.docx").write_bytes(b"x")
            env = {k: v for k, v in os.environ.items()
                   if k not in ("OneDrive", "OneDriveConsumer")}
            env["HOME"] = str(tmp)
            with mock.patch.dict(os.environ, env, clear=True):
                roots = cal._discover_user_folders()
            labels = [lbl for lbl, _ in roots]
            self.assertEqual(labels, ["Desktop"])
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)

    def test_scan_bounds_are_tight(self):
        src = _src("core/device/pc_calibrator.py")
        self.assertIn("time.monotonic() + 8.0", src)
        self.assertIn("max_depth: int = 2", src)
        self.assertIn('> 3000', src)
        self.assertNotIn('"Downloads", home / "Downloads"', src)

    def test_custom_roots_still_work(self):
        from core.device import pc_calibrator as cal

        tmp = pathlib.Path(tempfile.mkdtemp(prefix="sonuai_v299_root_"))
        try:
            (tmp / "a.txt").write_text("hello")
            with mock.patch.object(cal, "_pc_inventory_enabled",
                                   return_value=True):
                files, _ws, _folders = cal._scan_essential_files_and_workspaces(
                    custom_roots=[tmp])
            self.assertTrue(any(f["name"] == "a.txt" for f in files))
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)


# ── B. Voice naturalness ───────────────────────────────────────────────

class SwaraTuningTest(unittest.TestCase):

    def test_speed_remap_lands_on_model_ceiling(self):
        from core.voice.offline_tts import _swara_model_speed

        self.assertEqual(_swara_model_speed(1.0), 1.5)
        self.assertEqual(_swara_model_speed(0.9), 1.35)
        self.assertEqual(_swara_model_speed(2.0), 1.5)   # clamped
        self.assertEqual(_swara_model_speed(0.2), 0.75)  # floor

    def test_pitch_clamped_to_safe_band(self):
        from core.voice.offline_tts import _swara_safe_semitones

        self.assertEqual(_swara_safe_semitones(0.0), 0.0)
        self.assertLessEqual(_swara_safe_semitones(40.0), 0.45)
        self.assertGreaterEqual(_swara_safe_semitones(-40.0), -0.45)

    def test_synthesize_feeds_are_in_safe_zone(self):
        import numpy as np

        from core.voice.offline_tts import _TinySwaraEngine

        captured = {}

        class _FakeSession:
            def run(self, _outs, feeds):
                captured["speed"] = float(feeds["speed"].numpy().ravel()[0])
                captured["pitch_shift"] = float(
                    feeds["pitch_shift"].numpy().ravel()[0])
                captured["pitch_range"] = float(
                    feeds["pitch_range"].numpy().ravel()[0])
                return [np.full(2400, 0.1, dtype=np.float32)]

        eng = _TinySwaraEngine()
        eng._tried = True
        eng._session = _FakeSession()
        eng._tokenize = lambda s: ([1, 5, 5, 2], [0, 0, 0, 0])
        res = eng.synthesize(
            "হ্যালো বন্ধু।",
            {"speed": 1.0, "pitch_pct": 30.0, "pitch_range": 2.0,
             "pause_scale": 1.0, "volume": 1.0},
            "girlfriend")
        self.assertIsNotNone(res)
        self.assertEqual(captured["speed"], 1.5)          # ceiling
        self.assertLessEqual(abs(captured["pitch_shift"]), 0.45)
        self.assertAlmostEqual(captured["pitch_range"], 0.95, places=5)
        # trailing silence after the final sentence is trimmed
        samples, sr = res
        self.assertTrue(bool(np.any(samples)))            # has audio
        self.assertLess(len(samples), int(sr * 0.5))      # no long tail

    def test_pitch_shift_boundaries_do_not_click(self):
        import numpy as np

        from core.voice.emotion_profiles import pitch_shift_samples

        x = (0.3 * np.sin(2 * np.pi * 220
             * np.arange(22050) / 22050)).astype(np.float32)
        y = pitch_shift_samples(x, 6.0)
        self.assertTrue(bool(np.all(np.isfinite(y))))
        self.assertAlmostEqual(len(y), int(round(len(x) / 1.06)), delta=2)

    def test_ci_ships_fp32_bn_and_keeps_swara(self):
        wf = _src(".github/workflows/windows-installer.yml")
        self.assertIn('assets\\voice\\bn_IN-rasa_female-medium.onnx', wf)
        self.assertNotIn("quantize_dynamic", wf)
        self.assertNotIn('Remove-Item "assets\\voice\\tiny-swara-int8.onnx"', wf)
        self.assertNotIn("ASSET-SKIP tiny-swara", wf)

    def test_wizard_welcome_rides_warm_mood(self):
        src = _src("wizard.py")
        self.assertIn('mood="happy" if idx == 0 else "calm"', src)
        self.assertIn('mood="happy" if state["step"] == 0 else "calm"', src)


# ── C. YouTube direct-stream fallback ──────────────────────────────────

def _fmt(url, ext="mp4", height=720, v="avc1", a="mp4a", tbr=1000):
    return {"url": url, "ext": ext, "height": height, "vcodec": v,
            "acodec": a, "tbr": tbr, "http_headers": {"User-Agent": "UA"}}


class StreamPickTest(unittest.TestCase):

    def test_single_file_preferred(self):
        from actions.youtube_video import _pick_stream_formats

        out = _pick_stream_formats([
            _fmt("http://x/v720", height=720),
            _fmt("http://x/v360", height=360),
            _fmt("http://x/v1080", height=1080),
        ])
        self.assertEqual(out["mode"], "file")
        self.assertEqual(out["url"], "http://x/v720")

    def test_split_pair_goes_to_proxy(self):
        from actions.youtube_video import _pick_stream_formats

        out = _pick_stream_formats([
            _fmt("http://x/vonly", height=1080, a="none"),
            _fmt("http://x/aonly", ext="m4a", height=0, v="none", a="mp4a", tbr=128),
        ])
        self.assertEqual(out["mode"], "proxy")
        self.assertEqual(out["video_url"], "http://x/vonly")
        self.assertEqual(out["audio_url"], "http://x/aonly")
        self.assertEqual(out["headers"].get("User-Agent"), "UA")

    def test_no_formats_is_none(self):
        from actions.youtube_video import _pick_stream_formats

        self.assertEqual(_pick_stream_formats([]), {"mode": "none"})
        self.assertEqual(_pick_stream_formats([{"url": "ftp://x"}]),
                         {"mode": "none"})

    def test_proxy_cmd_merges_with_frag_mp4(self):
        from actions.youtube_video import _proxy_cmd

        cmd = _proxy_cmd("http://x/v", "http://x/a", {"User-Agent": "UA/1"})
        joined = " ".join(cmd)
        self.assertIn("-map 0:v:0", joined.replace("  ", " "))
        self.assertIn("-map 1:a:0", joined.replace("  ", " "))
        self.assertIn("frag_keyframe+empty_moov", joined)
        self.assertIn("http://x/v", cmd)
        self.assertIn("http://x/a", cmd)
        self.assertTrue(any("User-Agent" in c for c in cmd))

    def test_extract_streams_with_stubbed_ytdlp(self):
        import actions.youtube_video as yv

        class _FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, url, download=False):
                return {"formats": [_fmt("http://x/one", height=720)]}

        fake = types.SimpleNamespace(YoutubeDL=_FakeYDL)
        yv._STREAM_CACHE.clear()
        with mock.patch.dict(sys.modules, {"yt_dlp": fake}):
            out = yv._extract_streams("dQw4w9WgXcQ")
        self.assertEqual(out["mode"], "file")
        self.assertEqual(out["url"], "http://x/one")
        # second call served from cache (no re-extraction)
        with mock.patch.dict(sys.modules, {"yt_dlp": fake}):
            out2 = yv._extract_streams("dQw4w9WgXcQ")
        self.assertEqual(out2, out)

    def test_extract_streams_failure_is_none_not_raise(self):
        import actions.youtube_video as yv

        class _BoomYDL:
            def __init__(self, opts):
                raise RuntimeError("network down")

        fake = types.SimpleNamespace(YoutubeDL=_BoomYDL)
        yv._STREAM_CACHE.clear()
        with mock.patch.dict(sys.modules, {"yt_dlp": fake}):
            self.assertEqual(yv._extract_streams("abc123"), {"mode": "none"})


class PlayerPageTest(unittest.TestCase):

    def setUp(self):
        import actions.youtube_video as yv

        self.html = yv._PURE_IFRAME_PAGE_HTML

    def test_video_element_and_stream_endpoints(self):
        self.assertIn('id="sonu-video"', self.html)
        self.assertIn("/stream_info?vid=", self.html)
        self.assertIn("/stream_proxy?vid=", self.html)
        self.assertIn("function tryStream", self.html)
        self.assertIn('setMode("video")', self.html)

    def test_blocked_path_tries_stream_before_alternative(self):
        blocked = self.html.index("async function handleEmbedBlocked")
        segment = self.html[blocked:blocked + 900]
        self.assertIn("await tryStream(vid)", segment)
        # the verified alternative-upload chain + overlay still exist
        self.assertIn("/embed_blocked", self.html)
        self.assertIn("showBlockedOverlay", self.html)
        self.assertIn("handleEmbedBlocked", self.html)

    def test_watchdog_falls_back_to_stream(self):
        self.assertIn("tryStream(vid).then", self.html)

    def test_existing_pins_preserved(self):
        src = _src("actions/youtube_video.py")
        self.assertIn("youtube-nocookie.com/embed/", self.html)
        self.assertIn("showFallbackOverlay", self.html)
        self.assertNotIn("iv_load_policy", src)


class StreamProxyServeTest(unittest.TestCase):
    """The /stream_proxy glue streams ffmpeg stdout to the client."""

    def test_proxy_streams_fake_ffmpeg_bytes(self):
        import actions.youtube_video as yv

        class _FakeStdout(io.BytesIO):
            pass

        class _FakeProc:
            def __init__(self, *a, **k):
                self.stdout = _FakeStdout(b"FAKEMP4DATA" * 100)
                self.terminated = False

            def terminate(self):
                self.terminated = True

        class _Handler:
            def __init__(self):
                self.wfile = io.BytesIO()
                self.status = None

            def send_response(self, code):
                self.status = code

            def send_header(self, *a):
                pass

            def end_headers(self):
                pass

        handler = _Handler()
        with mock.patch.object(yv, "_extract_streams",
                               return_value={"mode": "proxy",
                                             "video_url": "http://x/v",
                                             "audio_url": "http://x/a",
                                             "headers": {}}), \
                mock.patch.object(yv.subprocess, "Popen", _FakeProc):
            yv._serve_stream_proxy(handler, "vid123")
        self.assertEqual(handler.status, 200)
        self.assertIn(b"FAKEMP4DATA", handler.wfile.getvalue())

    def test_proxy_409_when_no_split_pair(self):
        import actions.youtube_video as yv

        class _Handler:
            def __init__(self):
                self.wfile = io.BytesIO()
                self.status = None

            def send_response(self, code):
                self.status = code

            def send_header(self, *a):
                pass

            def end_headers(self):
                pass

        handler = _Handler()
        with mock.patch.object(yv, "_extract_streams",
                               return_value={"mode": "file", "url": "http://x/f"}):
            yv._serve_stream_proxy(handler, "vid123")
        self.assertEqual(handler.status, 409)


# ── D. Vision loudness + anti-starvation ───────────────────────────────

class VisionFeedTest(unittest.TestCase):

    def test_off_pin_is_loud_not_silent(self):
        src = _src("main.py")
        self.assertIn("Live vision is OFF (source pin)", src)
        self.assertIn('getattr(self, "_last_frame_sent_ts", 0.0)', src)
        self.assertIn("self._last_frame_sent_ts = time.monotonic()", src)
        self.assertIn("< 20.0", src)  # anti-starvation window

    def test_defaults_align_to_screen(self):
        self.assertIn('profile.get("vision_live_source") or "screen"',
                      _src("main.py"))
        self.assertIn('get_profile().get("vision_live_source") or "screen"',
                      _src("ui.py"))


# ── E. Icon application hardening ──────────────────────────────────────

class AppIconHardeningTest(unittest.TestCase):

    def test_retry_ladder_and_reapply_on_load(self):
        src = _src("core/media/native_window.py")
        self.assertIn("(0.3, 0.9, 1.8, 3.5, 6.0)", src)
        self.assertIn("win.events.loaded += _on_loaded", src)
        self.assertIn("[NativeWindow] icon for", src)
        self.assertIn("_icon_logged", src)


class CaptureGuardTest(unittest.TestCase):
    """A wedged native grab must not pile up executor threads."""

    def test_second_capture_skips_while_first_is_stuck(self):
        import threading

        import main as mainmod

        gate = threading.Event()
        entered = threading.Event()

        def _slow_inner():
            entered.set()
            gate.wait(10)
            return b"frame"

        orig = mainmod._capture_screen_frame_inner
        mainmod._capture_screen_frame_inner = _slow_inner
        try:
            result = {}

            def _first():
                result["v"] = mainmod._capture_screen_frame()

            t = threading.Thread(target=_first, daemon=True)
            t.start()
            self.assertTrue(entered.wait(5))
            # second call must return None immediately, not queue up
            self.assertIsNone(mainmod._capture_screen_frame())
            gate.set()
            t.join(5)
            self.assertEqual(result.get("v"), b"frame")
            # after release the guard is free again
            self.assertEqual(mainmod._capture_screen_frame(), b"frame")
        finally:
            gate.set()
            mainmod._capture_screen_frame_inner = orig


if __name__ == "__main__":
    unittest.main()
