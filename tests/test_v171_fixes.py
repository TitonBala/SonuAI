"""End-to-end regression suite for Sonu AI v1.7.1 bug-fix & hardware audit release.

Verifies every fix without adding new features:
  1. Mandatory Hardware GPU / CPU Auto-Selection & Fallback (`core/device/hardware.py`,
     `vision/object_detector.py`, `vision/opencv_face_verifier.py`, `core/ui/gpu_engine.py`)
  2. Camera & Vision Reliability (`sonu_ai.spec`, `vision/camera_manager.py`,
     `actions/screen_processor.py`, `actions/vision_gesture.py`, `ui.py`)
  3. Pure `iFrame` YouTube Player Volume Control (`actions/youtube_video.py`,
     `actions/computer_settings.py`, `actions/media_control.py`)
  4. Full Computer Control & Multilingual Real-Time Consent (`actions/computer_settings.py`,
     `safety.py`, `main.py`)
  5. Torch-Free Frozen `.exe` Wake-Word ONNX Training & DDG POST Fallback
     (`actions/sonuai_wake.py`, `actions/web_search.py`)
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ── 1. Hardware GPU / CPU Auto-Selection ────────────────────────────────────

class HardwareGpuCpuAutoSelectionTest(unittest.TestCase):
    def tearDown(self):
        from core.device import hardware as hw
        hw._CACHE = None
        hw._GPU_ADAPTERS_CACHE = None

    def test_gpu_present_uses_gpu_providers_and_browser_gpu_flags(self):
        from core.device import hardware as hw

        hw._CACHE = None
        with mock.patch.object(hw, "detect_gpu_adapters", return_value=["NVIDIA GeForce RTX 4060"]), \
             mock.patch.object(hw, "available_providers", return_value=["DmlExecutionProvider", "CPUExecutionProvider"]):
            hw._CACHE = None
            self.assertTrue(hw.has_hardware_gpu())
            chain = hw.provider_chain()
            self.assertEqual(chain[0], "DmlExecutionProvider")
            self.assertEqual(chain[-1], "CPUExecutionProvider")
            flags = hw.browser_gpu_flags()
            self.assertIn("--ignore-gpu-blocklist", flags)
            self.assertNotIn("--disable-gpu", flags)

    def test_no_gpu_present_filters_software_dml_and_uses_cpu_cleanly(self):
        from core.device import hardware as hw

        # Simulate a GPU-less Windows PC where DirectML DLL is installed on top of WARP
        class FakeOrt:
            @staticmethod
            def get_available_providers():
                return ["DmlExecutionProvider", "CPUExecutionProvider"]

        hw._CACHE = None
        with mock.patch.dict(sys.modules, {"onnxruntime": FakeOrt}), \
             mock.patch.object(sys, "platform", "win32"), \
             mock.patch.object(hw, "detect_gpu_adapters", return_value=[]):
            hw._CACHE = None
            provs = hw.available_providers()
            self.assertEqual(provs, ["CPUExecutionProvider"])
            self.assertFalse(hw.has_hardware_gpu())
            self.assertEqual(hw.provider_chain(), ["CPUExecutionProvider"])
            flags = hw.browser_gpu_flags()
            self.assertIn("--disable-gpu", flags)
            self.assertNotIn("--enable-gpu-rasterization", flags)

    def test_create_ort_session_falls_back_to_cpu_when_gpu_provider_raises(self):
        from core.device import hardware as hw

        calls = []

        class FakeOrt:
            @staticmethod
            def InferenceSession(model_path, providers=None, **kwargs):
                calls.append(list(providers or []))
                if providers and providers[0] != "CPUExecutionProvider":
                    raise RuntimeError("DirectML device creation failed")
                return {"model": model_path, "providers": providers}

        with mock.patch.dict(sys.modules, {"onnxruntime": FakeOrt}), \
             mock.patch.object(hw, "provider_chain", return_value=["DmlExecutionProvider", "CPUExecutionProvider"]):
            sess = hw.create_ort_session("dummy.onnx")
        self.assertEqual(calls[0][0], "DmlExecutionProvider")
        self.assertEqual(calls[-1], ["CPUExecutionProvider"])
        self.assertEqual(sess["providers"], ["CPUExecutionProvider"])

    def test_gpu_engine_dispatch_silent_toggle_works_cleanly(self):
        from core.ui.gpu_engine import GPUStudioEngine

        toggled = []

        class DummyUI:
            def _toggle_silent_mode(self):
                toggled.append(True)

        eng = GPUStudioEngine(DummyUI())
        self.assertTrue(eng.dispatch_action("toggle_silent"))
        self.assertEqual(toggled, [True])


# ── 2. Camera & Vision Reliability ──────────────────────────────────────────

class CameraAndVisionFixesTest(unittest.TestCase):
    def test_pyinstaller_spec_bundles_onnxruntime_native_libs(self):
        # v3.2.0 size diet: mediapipe no longer bundled (beauty_engine
        # falls back to YuNet+cv2) — deliberate spec exclusion, pinned
        # here so the 63 MB cannot creep back silently. onnxruntime
        # native libs stay (piper voices + wake word depend on them).
        spec_src = (ROOT / "sonu_ai.spec").read_text(encoding="utf-8")
        self.assertIn("collect_dynamic_libs", spec_src)
        self.assertNotIn('_bins("mediapipe")', spec_src)
        self.assertNotIn('_data("mediapipe")', spec_src)
        self.assertIn('"playwright", "mediapipe", "yt_dlp"', spec_src)
        self.assertIn('_bins("onnxruntime")', spec_src)

    def test_screen_processor_infers_camera_angle_multilingually(self):
        from actions.screen_processor import _infer_capture_angle

        for q in (
            "ক্যামেরা অন করে দেখো আমি কী করছি",
            "আমার ওয়েবক্যামে কি দেখা যাচ্ছে?",
            "আমার মুখ দেখে বলো",
            "what do you see on my webcam right now?",
            "look at me through the camera",
            "कैमरा में देखो मेरे हाथ में क्या है",
            "camera dekho",
        ):
            self.assertEqual(_infer_capture_angle("", q), "camera", f"Failed for: {q}")

        for q in (
            "স্ক্রিনে কি লেখা আছে পড়ো",
            "what error is on my screen?",
            "read this window",
        ):
            self.assertEqual(_infer_capture_angle("", q), "screen", f"Failed for: {q}")

    def test_screen_processor_reuses_live_vision_camera_frame_without_lock_conflict(self):
        from actions import screen_processor as sp
        from actions import vision_gesture as vg

        fake_frame = np.full((240, 320, 3), 128, dtype=np.uint8)

        class FakeCam:
            is_running = True
            def latest(self):
                return fake_frame, time.time()

        from core.privacy import consent
        profile = {
            "privacy_camera_enabled": True,
            "privacy_cloud_vision_enabled": True,
        }
        old_running = vg._service._running
        old_cam = vg._service._camera
        try:
            vg._service._running = True
            vg._service._camera = FakeCam()
            # This regression exercises reuse of an already-running camera; grant
            # only the camera and provider consents required by that path.
            with mock.patch.object(consent, "_load_profile", return_value=profile):
                raw = sp._capture_camera()
            self.assertTrue(raw.startswith(b"\xff\xd8"))
        finally:
            vg._service._running = old_running
            vg._service._camera = old_cam

    def test_vision_gesture_supports_preview_and_camera_on_off(self):
        from actions import vision_gesture as vg

        with mock.patch.object(vg._service, "start", return_value="Vision mode active: preview.") as m_start, \
             mock.patch.object(vg._service, "stop", return_value="Vision stopped, sir.") as m_stop:
            r_on = vg.vision_gesture({"action": "camera_on"})
            m_start.assert_called_once_with("preview")
            self.assertIn("preview", r_on)

            r_off = vg.vision_gesture({"action": "camera_off"})
            m_stop.assert_called_once()
            self.assertIn("stopped", r_off.lower())

    def test_ui_open_vision_preview_has_auto_start_and_cleanup(self):
        ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
        i = ui_src.index("def open_vision_preview")
        j = ui_src.index("def set_vision_frame")
        body = ui_src[i:j]
        self.assertIn('_vs.start("preview")', body)
        self.assertIn("started_by_preview", body)


# ── 3. Pure iFrame YouTube Player Volume Control ────────────────────────────

class YouTubePureIframeVolumeTest(unittest.TestCase):
    def test_embed_remains_pure_100vw_100vh_iframe_with_postmessage_volume_sync(self):
        from actions import youtube_video as yt

        self.assertNotIn("iv_load_policy", (ROOT / "actions" / "youtube_video.py").read_text(encoding="utf-8"))
        html = yt._PURE_IFRAME_PAGE_HTML
        self.assertIn("width: 100vw", html)
        self.assertIn("height: 100vh", html)
        self.assertIn("enablejsapi=1", html)
        self.assertIn('ytCmd("setVolume"', html)
        self.assertIn('"mute"', html)
        self.assertIn('"unMute"', html)
        # Sonu's own control bar (manual control, user directive 2026-12-31)
        self.assertIn('id="sonu-bar"', html)
        self.assertIn('id="btn-play"', html)
        self.assertIn('id="seek"', html)
        self.assertIn('id="vol"', html)

    def test_youtube_volume_actions_and_local_state_endpoint(self):
        from actions import youtube_video as yt

        port = yt._ensure_iframe_server()
        yt._PLAYER_STATE["video_id"] = "dQw4w9WgXcQ"
        yt._PLAYER_STATE["volume"] = 80
        yt._PLAYER_STATE["muted"] = False

        with mock.patch.object(yt, "_apply_os_player_audio", return_value=False):
            r1 = yt.youtube_video({"action": "volume_set", "value": "35"})
            self.assertIn("35%", r1)
            self.assertEqual(yt._PLAYER_STATE["volume"], 35)

            r2 = yt.youtube_video({"action": "volume_up"})
            self.assertEqual(yt._PLAYER_STATE["volume"], 50)
            self.assertIn("50%", r2)

            r3 = yt.youtube_video({"action": "mute"})
            self.assertTrue(yt._PLAYER_STATE["muted"])
            self.assertIn("muted", r3.lower())

            r4 = yt.youtube_video({"action": "unmute"})
            self.assertFalse(yt._PLAYER_STATE["muted"])
            self.assertIn("unmuted", r4.lower())

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/state", timeout=3) as resp:
            st = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(st["volume"], 50)
        self.assertFalse(st["muted"])

    def test_computer_settings_app_volume_routes_sonu_players_to_youtube_player(self):
        from actions import computer_settings as cs
        from actions import youtube_video as yt

        with mock.patch.object(yt, "set_player_volume", return_value=(True, "Sonu YouTube player volume set to 65%.")) as m_set:
            out = cs.computer_settings({
                "action": "app_volume",
                "app_name": "Sonu Players",
                "value": "65",
            })
        m_set.assert_called_once_with(level=65)
        self.assertIn("65%", out)

    def test_media_control_routes_volume_when_youtube_player_active(self):
        from actions import media_control as mc
        from actions import youtube_video as yt

        with mock.patch.object(yt, "is_player_active", return_value=True), \
             mock.patch.object(yt, "set_player_volume", return_value=(True, "Sonu YouTube player volume set to 75%.")) as m_set:
            res = mc.media_control_action({"action": "volume_up"})
        m_set.assert_called_once_with(delta=15)
        self.assertIn("75%", res)


# ── 4. Full Computer Control & Multilingual Consent ─────────────────────────

class ComputerControlAndConsentFixesTest(unittest.TestCase):
    def test_close_app_no_longer_raises_os_nameerror(self):
        from actions import computer_settings as cs

        class FakeProc:
            def __init__(self, pid, name):
                self.info = {"pid": pid, "name": name}
                self.terminated = False
            def terminate(self):
                self.terminated = True

        fake_notepad = FakeProc(999999, "notepad.exe")
        with mock.patch("psutil.process_iter", return_value=[fake_notepad]):
            res = cs.computer_settings({"action": "close_app", "app_name": "notepad"})
        self.assertTrue(fake_notepad.terminated)
        self.assertIn("Closed notepad", res)

    def test_sleep_hibernate_recycle_bin_silent_and_sonu_minimize_work(self):
        from actions import computer_settings as cs
        import safety

        for hi_act in ("shutdown", "restart", "sleep", "hibernate", "empty_recycle_bin"):
            self.assertEqual(
                safety.classify("computer_settings", {"action": hi_act}),
                safety.Risk.HIGH,
                f"{hi_act} must be Risk.HIGH",
            )

        iconified = []
        class FakeRoot:
            def iconify(self):
                iconified.append(True)
        class FakePlayer:
            root = FakeRoot()

        res = cs.computer_settings({"action": "minimize", "app_name": "Sonu AI"}, player=FakePlayer())
        self.assertEqual(iconified, [True])
        self.assertIn("minimize", res.lower())

        with mock.patch.object(cs, "_OS", "Windows"), \
             mock.patch.object(cs, "_set_master_mute_win", return_value=True) as m_mute:
            r_unmute = cs.computer_settings({"action": "unmute"})
            m_mute.assert_called_once_with(False)
            self.assertIn("unmute", r_unmute.lower())

    def test_multilingual_unicode_consent_preserves_bengali_and_hindi_vowel_signs(self):
        import main as mainmod

        chk = mainmod.SonuAILive._check_affirmative_text
        for yes_txt in (
            "হ্যাঁ",
            "হ্যাঁ বন্ধ করো",
            "হুম করে দাও",
            "ঠিক আছে স্লিপ করো",
            "জি অনুমতি দিলাম",
            "हाँ बंद कर दो",
            "हां ठीक है",
            "जी ज़रूर",
            "yes go ahead",
            "okay do it",
            "ha koro",
        ):
            self.assertTrue(chk(yes_txt), f"Should accept affirmative: {yes_txt}")

        for no_txt in (
            "না",
            "না বন্ধ করোনা",
            "থামো বাতিল করো",
            "नहीं मत करो",
            "no cancel that",
            "wait don't shut down",
            "হ্যালো কেমন আছো",
        ):
            self.assertFalse(chk(no_txt), f"Should reject non-affirmative/negated: {no_txt}")


# ── 5. Frozen Wake-Word ONNX Export & DDG HTML POST Fallback ────────────────

class WakeWordOnnxAndWebSearchFixesTest(unittest.TestCase):
    def test_numpy_mlp_onnx_exporter_runs_in_onnxruntime_without_torch(self):
        import onnxruntime as ort
        from actions import sonuai_wake as sw

        rng = np.random.default_rng(42)
        X = rng.standard_normal((24, 16, 96)).astype(np.float32)
        y = np.array([1.0] * 12 + [0.0] * 12, dtype=np.float32)
        Xv = rng.standard_normal((8, 16, 96)).astype(np.float32)
        yv = np.array([1.0] * 4 + [0.0] * 4, dtype=np.float32)

        with tempfile.TemporaryDirectory() as td:
            out_onnx = Path(td) / "hey_sonuai_v0.1.onnx"
            acc, epoch = sw._train_mlp_numpy(X, y, Xv, yv, steps=20, export=out_onnx)
            self.assertTrue(out_onnx.exists())
            self.assertGreaterEqual(acc, 0.6)

            sess = ort.InferenceSession(str(out_onnx), providers=["CPUExecutionProvider"])
            inp_name = sess.get_inputs()[0].name
            self.assertEqual(inp_name, "features")
            preds = sess.run(None, {"features": Xv[:3]})[0]
            self.assertEqual(preds.shape, (3, 1))
            self.assertTrue(np.all((preds >= 0.0) & (preds <= 1.0)))

    def test_wake_word_schema_exposes_train_and_ddg_uses_post(self):
        main_src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("start | stop | status | record | train", main_src)

        ws_src = (ROOT / "actions" / "web_search.py").read_text(encoding="utf-8")
        self.assertIn('method="POST"', ws_src)
        self.assertIn("application/x-www-form-urlencoded", ws_src)


if __name__ == "__main__":
    unittest.main()
