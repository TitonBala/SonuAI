"""v3.0.0 device-report fixes: icons/taskbar, YouTube stream fallback,
WhatsApp/Telegram/mobile QR, offline mic + emotional voice, Tk blocking.

Every fix here answers a device report that survived several releases
because the failure was SILENT (bare excepts, swallowed exceptions,
wrong frozen paths). These tests pin both the behaviour and the
loud-diagnostics surface so the failure modes cannot creep back.
"""
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


class IconsFrozenPathTest(unittest.TestCase):
    """Frozen builds keep data under sys._MEIPASS (_internal/), never
    next to the exe — the five-times-reported 'apps have no icons'."""

    def test_base_dir_prefers_meipass_and_shipped_ico_wins(self):
        from core.ui import app_icons

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            icons = td / "assets" / "app_icons"
            icons.mkdir(parents=True)
            (icons / "whatsapp.ico").write_bytes(b"\x00" * 512)
            (td / "assets" / "sonuai.ico").write_bytes(b"\x00" * 512)
            old = getattr(sys, "_MEIPASS", None)
            sys._MEIPASS = str(td)
            try:
                self.assertEqual(app_icons._base_dir(), td)
                got = app_icons.ensure_app_ico("whatsapp")
                self.assertIsNotNone(got)
                self.assertEqual(Path(got), icons / "whatsapp.ico")
                self.assertEqual(
                    Path(app_icons.sonuai_ico_path()),
                    td / "assets" / "sonuai.ico")
            finally:
                if old is None:
                    del sys._MEIPASS
                else:
                    sys._MEIPASS = old

    def test_apply_is_truthful_and_timed(self):
        src = _read("core/ui/app_icons.py")
        self.assertIn("SendMessageTimeoutW", src)
        self.assertIn("def _send_seticon", src)
        self.assertIn("return bool(icon_ok)", src)
        self.assertIn("def _icon_search_roots", src)
        self.assertIn("taskbar icon NOT applied", src)
        from core.ui import app_icons

        # Non-Windows: honest False, never raises.
        self.assertFalse(app_icons.apply_icon_to_hwnd(12345, "whatsapp"))

    def test_ui_base_dir_also_uses_meipass(self):
        ui = _read("ui.py")
        self.assertIn('getattr(sys, "_MEIPASS", None)', ui)
        self.assertIn("sonuai_ico_path()", ui)

    def test_native_window_marshals_form_icon_to_gui_thread(self):
        src = _read("core/media/native_window.py")
        self.assertIn("native.Invoke(_act)", src)
        self.assertIn("BeginInvoke(_act)", src)


class VoicePackagingTest(unittest.TestCase):
    """tiny-swara vocab JSONs were never collected by PyInstaller and
    tinyasr.dll failed to load on PCs without the VC++ redist —
    together: robotic Hindi-fallback voice + dead offline mic."""

    def test_spec_ships_swara_jsons(self):
        spec = _read("sonu_ai.spec")
        self.assertIn('"tiny_swara_vocab.json"', spec)
        self.assertIn('"tiny_swara_lexicon.json"', spec)
        self.assertIn('"core/voice"', spec)

    def test_ci_bundles_vc_runtime_next_to_tinyasr(self):
        ci = _read(".github/workflows/windows-installer.yml")
        self.assertIn("VCRUNTIME140.dll", ci)
        self.assertIn("ucrtbase.dll", ci)
        self.assertIn("api-ms-win-crt-", ci)

    def test_swara_json_resolves_in_repo(self):
        from core.voice.offline_tts import _swara_json_path

        got = _swara_json_path("tiny_swara_vocab.json")
        self.assertIsNotNone(got)
        self.assertTrue(Path(got).is_file())

    def test_tinyasr_diagnose_is_loud_not_silent(self):
        from core.voice import tinyasr_bridge

        with tempfile.TemporaryDirectory() as td:
            old_env = os.environ.get("SONUAI_VOICE_DIR")
            os.environ["SONUAI_VOICE_DIR"] = td
            try:
                why = tinyasr_bridge.diagnose("bn")
                self.assertIsInstance(why, str)
                self.assertNotEqual(why, "ready")
                self.assertTrue(
                    "unavailable" in why or "not bundled" in why
                    or "not found" in why, why)
            finally:
                if old_env is None:
                    os.environ.pop("SONUAI_VOICE_DIR", None)
                else:
                    os.environ["SONUAI_VOICE_DIR"] = old_env

    def test_note_engine_remembers_last_engine(self):
        from core.voice.offline_tts import OfflineTTS

        tts = OfflineTTS()
        tts._note_engine("bn", "piper-rasa")
        self.assertEqual(tts._last_engine, ("bn", "piper-rasa"))

    def test_main_offline_paths_are_diagnosable(self):
        main = _read("main.py")
        # adaptive VAD threshold (quiet mics) instead of fixed RMS 400
        self.assertIn("_offline_ear_floor", main)
        self.assertNotIn("if tail_rms > 400.0:", main)
        # loud one-time ear-unavailable notice with the reason
        self.assertIn("tinyasr_bridge.diagnose(lang)", main)
        self.assertIn("_offline_ear_warned", main)
        # script-of-text language fallback (0x0980 Bengali block)
        self.assertIn("0x0980", main)
        self.assertIn("_offline_engine_seen", main)


class YouTubeStreamFallbackTest(unittest.TestCase):
    """yt-dlp without a JS runtime returns ciphered 403 URLs on
    device; the innertube ANDROID client needs no JS solving."""

    def _fixture_response(self, payload):
        resp = SimpleNamespace()
        resp.json = lambda: payload
        resp.raise_for_status = lambda: None
        return resp

    def _fixture(self, with_muxed=True):
        formats = []
        if with_muxed:
            formats.append({
                "itag": 18, "mimeType": 'video/mp4; codecs="avc1.42001E, mp4a.40.2"',
                "height": 360, "bitrate": 512000,
                "audioChannels": 2, "audioQuality": "AUDIO_QUALITY_LOW",
                "url": "https://muxed.example/v18",
            })
        return {
            "streamingData": {
                "formats": formats,
                "adaptiveFormats": [
                    {"itag": 137, "mimeType": 'video/mp4; codecs="avc1.640028"',
                     "height": 1080, "bitrate": 2500000,
                     "url": "https://video.example/v137"},
                    {"itag": 140, "mimeType": 'audio/mp4; codecs="mp4a.40.2"',
                     "bitrate": 128000,
                     "url": "https://audio.example/a140"},
                ],
            }
        }

    def test_innertube_format_mapping(self):
        import actions.youtube_video as yv

        with mock.patch("requests.post",
                        return_value=self._fixture_response(self._fixture())):
            fmts = yv._innertube_formats("dQw4w9WgXcQ")
        by_url = {f["url"]: f for f in fmts}
        muxed = by_url["https://muxed.example/v18"]
        self.assertNotEqual(muxed["vcodec"], "none")
        self.assertNotEqual(muxed["acodec"], "none")  # muxed has audio
        self.assertEqual(muxed["ext"], "mp4")
        vonly = by_url["https://video.example/v137"]
        self.assertNotEqual(vonly["vcodec"], "none")
        self.assertEqual(vonly["acodec"], "none")
        aonly = by_url["https://audio.example/a140"]
        self.assertEqual(aonly["vcodec"], "none")
        self.assertNotEqual(aonly["acodec"], "none")
        self.assertGreater(aonly["tbr"], 0)

    def test_extract_falls_back_to_innertube_when_ytdlp_fails(self):
        import actions.youtube_video as yv

        class _Boom:
            def __init__(self, *a, **k):
                raise RuntimeError("JS runtime missing (simulated)")

        fake_ytdlp = SimpleNamespace(YoutubeDL=_Boom)
        yv._STREAM_CACHE.clear()
        yv._STREAM_FAIL_LOGGED.clear()
        with mock.patch.dict(sys.modules, {"yt_dlp": fake_ytdlp}), \
                mock.patch.object(yv, "_innertube_formats",
                                  return_value=self._fixture(True)
                                  ["streamingData"]["formats"]
                                  + self._fixture(True)
                                  ["streamingData"]["adaptiveFormats"]
                                  and [
                                      {"url": "https://v.example/1", "ext": "mp4",
                                       "height": 720, "tbr": 1500.0,
                                       "vcodec": "video", "acodec": "none",
                                       "http_headers": {}},
                                      {"url": "https://a.example/1", "ext": "m4a",
                                       "height": 0, "tbr": 128.0,
                                       "vcodec": "none", "acodec": "audio",
                                       "http_headers": {}},
                                  ]):
            picked = yv._extract_streams("FAKEVID1234")
        self.assertEqual(picked.get("mode"), "proxy")
        self.assertEqual(picked.get("video_url"), "https://v.example/1")
        self.assertEqual(picked.get("audio_url"), "https://a.example/1")

    def test_player_retry_and_logging_pins(self):
        src = _read("actions/youtube_video.py")
        self.assertIn("player_client", src)
        self.assertIn("streamRetryDone", src)
        self.assertIn("&fresh=1", src)
        self.assertIn("_drain_ffmpeg_stderr", src)
        self.assertIn("stderr=subprocess.PIPE", src)
        self.assertNotIn("stderr=subprocess.DEVNULL", src)
        self.assertIn("_log_stream_fail", src)


class QRFixesTest(unittest.TestCase):
    """QRs broke three ways: BICUBIC resize smear (WA/TG modal),
    non-integer scaling (mobile pairing), DPI-blind screenshot
    crops (WA/TG capture)."""

    def test_display_render_uses_integer_modules(self):
        from PIL import Image

        from core.mobile.qr_generator import (
            encode_qr_matrix, render_qr_png_bytes_for_display)

        text = ("http://192.168.1.50:8799/pair"
                "?token=abcdef0123456789abcdef0123456789")
        png = render_qr_png_bytes_for_display(text, target_px=270)
        im = Image.open(io.BytesIO(png))
        self.assertEqual(im.width, im.height)
        modules = len(encode_qr_matrix(text)) + 8
        self.assertEqual(im.width % modules, 0,
                         "every module must be an integer pixel block")
        self.assertGreaterEqual(im.width, 270)
        self.assertLess(im.width, 270 + 2 * modules)

    def test_display_render_decodes_with_opencv(self):
        try:
            import cv2
            import numpy as np
        except Exception:
            self.skipTest("opencv unavailable in this environment")
        from core.mobile.qr_generator import render_qr_png_bytes_for_display

        text = "SONUAI-PAIR-TEST-0123456789"
        png = render_qr_png_bytes_for_display(text, target_px=270)
        from PIL import Image

        arr = np.asarray(Image.open(io.BytesIO(png)).convert("L"))
        decoded, _points, _straight = cv2.QRCodeDetector().detectAndDecode(arr)
        self.assertEqual(decoded, text)

    def test_capture_and_display_pins(self):
        ca = _read("connected_apps.py")
        self.assertIn("def _page_canvas_qr_png", ca)
        self.assertIn("toDataURL", ca)
        self.assertGreaterEqual(ca.count("_page_canvas_qr_png("), 3)
        self.assertIn("_phys_w", ca)  # DPI physical-pixel scaling
        ui = _read("ui.py")
        self.assertNotIn(".resize((270, 270))", ui)
        self.assertIn("render_qr_png_bytes_for_display(pair_url", ui)


class NoTkBlockingOpenTest(unittest.TestCase):
    """Opening WhatsApp/Telegram ran synchronously on the Tk thread
    (up to 25 s) — the '(Not Responding)' white ghost title bar."""

    def test_buttons_are_async(self):
        ui = _read("ui.py")
        self.assertIn("def _open_app_async", ui)
        self.assertIn("self._apps_set_feedback = _set_app_feedback", ui)
        self.assertIn("self._refresh_apps_tab_fn = _refresh_apps_tab", ui)
        self.assertNotIn("_ca.whatsapp_open_browser(), _set_app_feedback", ui)
        self.assertNotIn("_ca.telegram_open_browser(), _set_app_feedback", ui)
        self.assertNotIn(
            '(__import__("connected_apps").whatsapp_open_browser(), _close_qr())',
            ui)
        self.assertNotIn(
            '(__import__("connected_apps").telegram_open_browser(), _close_qr())',
            ui)
        self.assertEqual(ui.count("command=_open_in_app,"), 2)
        self.assertEqual(ui.count("def _open_in_app():"), 2)

    def test_chat_pane_smaller_per_user_request(self):
        ui = _read("ui.py")
        self.assertIn("self.CHW = 420", ui)
        self.assertNotIn("self.CHW = 488", ui)


if __name__ == "__main__":
    unittest.main()
