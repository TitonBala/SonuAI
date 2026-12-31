"""Vision repair regression tests (2026-12-30 user field report).

Root causes covered:
1. Packaged builds missing the Haar cascade made the face-privacy sanitizer
   fail-closed, blocking EVERY vision source. Degraded blur must pass.
2. mss >= 10 removed `mss.mss` / `mss.tools` — desktop capture broke.
3. Phone-clock skew made every mobile frame "stale".
4. Orchestration: screen_process must reach the provider on the happy path.
"""
import time
import types
import unittest
from unittest import mock

import numpy as np


def _jpeg_bytes(seed=7):
    import cv2
    rng = np.random.default_rng(seed)
    frame = rng.integers(0, 255, (240, 320, 3), dtype=np.uint8)
    ok, enc = cv2.imencode(".jpg", frame)
    assert ok
    return enc.tobytes()


class FacePrivacyDegradedTest(unittest.TestCase):
    def test_missing_cascade_degrades_instead_of_failing(self):
        from vision.face_privacy import FacePrivacyProcessor
        proc = FacePrivacyProcessor()
        with mock.patch.object(proc, "_cascade_candidates", return_value=[]):
            self.assertFalse(proc._load())
        self.assertTrue(proc.degraded)
        self.assertIsNone(proc.error)
        frame = np.zeros((64, 64, 3), dtype=np.uint8)
        out, events = proc.blur(frame)
        self.assertIsNotNone(out)
        self.assertEqual(events, [])

    def test_pipeline_passes_frame_when_processor_degraded(self):
        from vision.camera_manager import FramePacket
        from vision.face_privacy import FacePrivacyProcessor
        from vision.runtime import RuntimeConfig
        from vision.vision_pipeline import VisionPipeline

        proc = FacePrivacyProcessor()
        with mock.patch.object(proc, "_cascade_candidates", return_value=[]):
            proc._load()
        pipe = VisionPipeline(
            privacy=proc,
            runtime_config=RuntimeConfig(max_fps=30, max_frame_age_seconds=5.0,
                                         cache_enabled=False, cache_max_entries=0),
        )
        packet = FramePacket(frame=np.zeros((64, 64, 3), dtype=np.uint8),
                             sequence=1, timestamp=time.time(), source="user_image")
        result = pipe.process(packet)
        self.assertIsNone(result.skipped_reason)
        self.assertIsNotNone(result.sanitized_frame)


class CloudSanitizerTest(unittest.TestCase):
    def setUp(self):
        # The sanitizer pipeline is a process-wide singleton with a 30 fps
        # start-to-start limiter; reset it so back-to-back tests cannot
        # rate-limit each other on fast machines.
        try:
            import vision.cloud_sanitizer as _cs

            _pipe = _cs._PIPELINE
            if _pipe is not None:
                _pipe._last_started_monotonic = 0.0
                _pipe._accepted_frames = 0
        except Exception:
            pass

    def _patch_consent(self):
        return mock.patch.multiple(
            "core.privacy",
            is_enabled=lambda c, profile=None: True,
            is_frame_source_enabled=lambda s, profile=None: True,
        )

    def test_desktop_image_sanitizes(self):
        if __import__("importlib.util", fromlist=["util"]).find_spec("cv2") is None:
            self.skipTest("cv2 unavailable")
        from vision.cloud_sanitizer import sanitize_image_for_cloud
        with self._patch_consent():
            safe, state = sanitize_image_for_cloud(
                _jpeg_bytes(), source="desktop", timestamp=time.time(),
                max_age_sec=5.0, request_driven=True)
        self.assertTrue(safe, state)
        self.assertEqual(state, "ready")

    def test_mobile_phone_clock_skew_still_sanitizes(self):
        if __import__("importlib.util", fromlist=["util"]).find_spec("cv2") is None:
            self.skipTest("cv2 unavailable")
        from vision.cloud_sanitizer import sanitize_image_for_cloud
        with self._patch_consent():
            safe, state = sanitize_image_for_cloud(
                _jpeg_bytes(), source="mobile_screen",
                timestamp=time.time() - 90,  # phone clock 90s behind PC
                max_age_sec=120.0, request_driven=True)
        self.assertTrue(safe, state)


class MssCompatTest(unittest.TestCase):
    def test_open_mss_prefers_new_class_name(self):
        import actions.screen_processor as sp

        class FakeMSS:
            pass

        fake = types.SimpleNamespace(MSS=FakeMSS)  # no legacy `mss` attr, no tools
        with mock.patch.object(sp, "mss", fake):
            # _open_mss instantiates the class; FakeMSS() must not raise
            # a missing-attribute error for the legacy name.
            obj = sp._open_mss()
            self.assertIsInstance(obj, FakeMSS)

    def test_shot_to_png_without_mss_tools(self):
        import actions.screen_processor as sp
        rgb = bytes([120, 40, 200] * 16)
        shot = types.SimpleNamespace(rgb=rgb, size=(4, 4))
        png = sp._shot_to_png(shot)
        self.assertTrue(png.startswith(b"\x89PNG"))


class ScreenProcessOrchestrationTest(unittest.TestCase):
    def test_desktop_happy_path_reaches_provider(self):
        import actions.screen_processor as sp
        import api_keys

        jpeg = _jpeg_bytes()
        meta = {"source": "desktop", "device_id": "", "timestamp": time.time()}
        seen = {}

        def fake_vision_generate(model, contents, **kw):
            seen["source"] = kw.get("source")
            seen["contents"] = contents
            return types.SimpleNamespace(text="I see a web browser window.")

        patches = [
            mock.patch.object(sp, "_visual_consent", return_value=(True, ())),
            mock.patch.object(sp, "_selected_visual_source", return_value=("desktop", "", None)),
            mock.patch.object(sp, "_request_uses_persisted_pin", return_value=False),
            mock.patch.object(sp, "_source_request_mismatch", return_value=""),
            mock.patch.object(sp, "_capture_screenshot", return_value=(jpeg, meta)),
            mock.patch.object(sp, "_visual_pin_is_current", return_value=True),
            mock.patch.object(api_keys, "vision_generate", fake_vision_generate),
        ]
        for p in patches:
            p.start()
        try:
            answer = sp.screen_process({"angle": "screen", "text": "What is on the screen?"})
        finally:
            for p in patches:
                p.stop()
        self.assertEqual(answer, "I see a web browser window.")
        self.assertEqual(seen.get("source"), "desktop")

    def test_non_visual_bypass_keeps_visual_phrasing(self):
        import actions.screen_processor as sp
        self.assertFalse(sp._is_non_visual_chat("what is happening in front of you right now", ""))
        self.assertTrue(sp._is_non_visual_chat("hello how are you", ""))
        # Explicit angle from the model always counts as visual.
        self.assertFalse(sp._is_non_visual_chat("hello", "screen"))


if __name__ == "__main__":
    unittest.main()
