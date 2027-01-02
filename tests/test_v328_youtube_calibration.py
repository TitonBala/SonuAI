"""v3.2.8 — owner device report round: YouTube player + PC calibration.

Device symptoms (screenshot + logs, 2027-01-02): embedding-blocked
videos dead-ended on the blocked overlay; PC calibration never
finished. Root causes pinned here:

YouTube:
1. Stream extraction used a single ANDROID 19.09.37 innertube
   context that YouTube now rejects (LOGIN_REQUIRED / no
   streamingData), and yt-dlp is not bundled — so tryStream always
   failed on device. Now a JS-less client ladder (VISIONOS →
   ANDROID_VR → ANDROID 21.26.364 → IOS, mirrored from yt-dlp
   2026.12) walks until one answers with direct URLs; failures are
   logged once per video instead of silently dying.
2. Innertube search used the same stale client; it now ladders
   ANDROID → ANDROID_VR → VISIONOS.
3. `_resolve_search` returned "not found" when the HTML results
   page bot-walled, without trying innertube search. It now falls
   back to `_search_candidates` (HTML + innertube ladder).
4. The player JS gave up on a video after one failed stream
   extraction; handleEmbedBlocked now retries once fresh before
   hunting for another upload.

Calibration:
5. Scanners had no overall deadline (registry loop stat-probed
   every InstallLocation/DisplayIcon, incl. UNC paths that block
   30s+ each) — on real PCs the scan ran for minutes, the animated
   window never reached its finish state, the flow latch never
   set, and every launch re-offered a calibration that could not
   complete. `run_full_pc_calibration(budget_s=30)` now hands
   deadlines to every scanner (partial results still save),
   remote paths are skipped, stage timings are logged.
6. The pc_calibration voice tool ran the scan synchronously
   inside its 60s executor timeout — a slow PC meant a timeout
   and nothing saved. It now waits a bounded 20s, then answers
   "scanning in background" while the daemon finishes + saves.
7. The animated calibration window had no watchdog if the worker
   stalled; a 45s watchdog now frees the user with DONE while the
   scan continues safely in background.
"""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


def _resp(payload):
    r = SimpleNamespace()
    r.json = lambda: payload
    r.raise_for_status = lambda: None
    return r


_GOOD = {"playabilityStatus": {"status": "OK"},
         "streamingData": {
             "formats": [{"mimeType": 'video/mp4; codecs="avc1, mp4a"',
                          "height": 360, "bitrate": 512000,
                          "audioChannels": 2,
                          "url": "https://x.example/muxed"}],
             "adaptiveFormats": []}}
_BLOCKED = {"playabilityStatus": {"status": "LOGIN_REQUIRED",
                                  "reason": "Sign in to confirm"}}
_CIPHER = {"playabilityStatus": {"status": "OK"},
           "streamingData": {"formats": [
               {"mimeType": "video/mp4", "signatureCipher": "s=x"}]}}


class InnertubeLadderTest(unittest.TestCase):
    def setUp(self):
        import actions.youtube_video as yv
        self.yv = yv
        yv._STREAM_FAIL_LOGGED.clear()

    def test_blocked_first_client_falls_to_next(self):
        calls = []

        def _post(url, json=None, headers=None, timeout=None):
            calls.append(json["context"]["client"]["clientName"])
            return _resp(_BLOCKED if len(calls) == 1 else _GOOD)

        with mock.patch("requests.post", _post):
            fmts = self.yv._innertube_formats("dQw4w9WgXcQ")
        self.assertEqual(calls[:2], ["VISIONOS", "ANDROID_VR"])
        self.assertEqual([f["url"] for f in fmts], ["https://x.example/muxed"])

    def test_cipher_only_first_client_falls_to_next(self):
        calls = []

        def _post(url, json=None, headers=None, timeout=None):
            calls.append(1)
            return _resp(_CIPHER if len(calls) == 1 else _GOOD)

        with mock.patch("requests.post", _post):
            fmts = self.yv._innertube_formats("abc123def45")
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(fmts), 1)

    def test_all_clients_blocked_returns_empty_and_logs(self):
        with mock.patch("requests.post",
                        lambda *a, **k: _resp(_BLOCKED)):
            fmts = self.yv._innertube_formats("zzz999yyy88")
        self.assertEqual(fmts, [])
        self.assertIn("zzz999yyy88", self.yv._STREAM_FAIL_LOGGED)

    def test_stale_android_client_gone(self):
        src = _read("actions/youtube_video.py")
        # functional pins (the literal may survive in comments only)
        self.assertNotIn('"clientVersion": "19.09.37"', src)
        self.assertNotIn("youtube/19.09.37", src)
        self.assertIn("21.26.364", src)
        self.assertIn("VISIONOS", src)
        self.assertIn("ANDROID_VR", src)


class SearchLadderTest(unittest.TestCase):
    def test_empty_first_client_falls_through(self):
        import actions.youtube_video as yv
        good = {"contents": [{"videoRenderer": {
            "videoId": "dQw4w9WgXcQ",
            "title": {"runs": [{"text": "Rick"}]}}}]}
        calls = []

        def _post(url, json=None, headers=None, timeout=None):
            calls.append(json["context"]["client"]["clientName"])
            return _resp({} if len(calls) == 1 else good)

        with mock.patch.object(yv, "_REQUESTS_OK", True), \
                mock.patch("requests.post", _post):
            out = yv._search_candidates_innertube("rick", limit=3)
        self.assertEqual(calls[:2], ["ANDROID", "ANDROID_VR"])
        self.assertEqual(out, [("dQw4w9WgXcQ", "Rick")])


class ResolveFallbackTest(unittest.TestCase):
    def test_html_wall_falls_back_to_innertube(self):
        import actions.youtube_video as yv
        good = {"contents": [{"videoRenderer": {
            "videoId": "dQw4w9WgXcQ",
            "title": {"runs": [{"text": "Rick"}]}}}]}
        with mock.patch.object(yv, "_REQUESTS_OK", True), \
                mock.patch("requests.get", lambda url, **k: SimpleNamespace(
                    text="<html>consent wall</html>", status_code=200)), \
                mock.patch("requests.post",
                           lambda *a, **k: _resp(good)):
            vid, title = yv._resolve_search("rick roll")
        self.assertEqual(vid, "dQw4w9WgXcQ")

    def test_js_fresh_retry_present(self):
        src = _read("actions/youtube_video.py")
        self.assertIn("if (await tryStream(vid, true)) return;", src)


class CalibrationDeadlineTest(unittest.TestCase):
    def test_run_full_passes_deadlines_within_budget(self):
        import core.device.pc_calibrator as cal
        seen = {}

        def _fake_apps(deadline=None):
            seen["apps_dl"] = deadline
            return [{"name": "FakeApp"}]

        def _fake_files(custom_roots=None, deadline=None):
            seen["files_dl"] = deadline
            return ([{"name": "f.txt"}], [], {})

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            with mock.patch.object(cal, "_pc_inventory_enabled", return_value=True), \
                    mock.patch.object(cal, "_memory_capture_enabled", return_value=False), \
                    mock.patch.object(cal, "_detect_screen_geometry", return_value={}), \
                    mock.patch.object(cal, "_scan_posix_installed_apps", _fake_apps), \
                    mock.patch.object(cal, "_scan_essential_files_and_workspaces", _fake_files), \
                    mock.patch.object(cal, "_calibration_paths",
                                      return_value=(base / "a.json", base / "b.json")):
                t0 = time.monotonic()
                snap = cal.run_full_pc_calibration(base_dir=base, budget_s=5.0)
                self.assertEqual(snap.get("apps_count"), 1)
                self.assertEqual(snap.get("files_count"), 1)
                self.assertAlmostEqual(seen["apps_dl"] - t0, 3.0, delta=1.0)
                self.assertAlmostEqual(seen["files_dl"] - t0, 4.0, delta=1.0)

    def test_past_deadline_files_scan_returns_quickly(self):
        import core.device.pc_calibrator as cal
        with tempfile.TemporaryDirectory() as td:
            desk = Path(td)
            (desk / "song.mp3").write_text("x")
            with mock.patch.object(cal, "_pc_inventory_enabled", return_value=True):
                files, _ws, _fm = cal._scan_essential_files_and_workspaces(
                    custom_roots=[desk], deadline=time.monotonic() - 1)
            self.assertEqual(files, [])

    def test_remote_path_guard(self):
        from core.device.pc_calibrator import _is_remote_path
        self.assertTrue(_is_remote_path(r"\\server\share\app.exe"))
        self.assertFalse(_is_remote_path(r"C:\Users\x\app.exe"))
        self.assertFalse(_is_remote_path(""))

    def test_windows_scanner_deadline_pins(self):
        src = _read("core/device/pc_calibrator.py")
        self.assertGreater(src.count("_dl_all"), 4)
        self.assertIn("_is_remote_path", src)
        self.assertIn("budget_s", src)


class CalibrationToolTest(unittest.TestCase):
    def test_slow_scan_answers_background_then_finishes(self):
        import actions.pc_calibration as act
        finished = threading.Event()

        def _slow(persist_to_memory=True):
            time.sleep(0.4)
            finished.set()
            return {"duration_ms": 400, "apps_count": 3, "files_count": 1,
                    "workspaces_count": 0, "apps": [{"name": "A"}]}

        with mock.patch.object(act, "_pc_inventory_enabled", return_value=True), \
                mock.patch.object(act, "run_full_pc_calibration", _slow), \
                mock.patch.object(act, "_CALIB_SYNC_JOIN_S", 0.05):
            reply = act.pc_calibration({"action": "calibrate"})
        self.assertIn("background", reply)
        self.assertTrue(finished.wait(timeout=5))

    def test_fast_scan_returns_counts(self):
        import actions.pc_calibration as act
        fake = lambda persist_to_memory=True: {
            "duration_ms": 12, "apps_count": 2, "files_count": 1,
            "workspaces_count": 1, "apps": [{"name": "A"}, {"name": "B"}]}
        with mock.patch.object(act, "_pc_inventory_enabled", return_value=True), \
                mock.patch.object(act, "run_full_pc_calibration", fake):
            reply = act.pc_calibration({"action": "calibrate"})
        self.assertIn("finished in 12ms", reply)
        self.assertIn("saved 2 installed apps", reply)

    def test_scan_error_reported_not_swallowed(self):
        import actions.pc_calibration as act

        def _boom(persist_to_memory=True):
            raise RuntimeError("registry exploded")

        with mock.patch.object(act, "_pc_inventory_enabled", return_value=True), \
                mock.patch.object(act, "run_full_pc_calibration", _boom):
            reply = act.pc_calibration({"action": "calibrate"})
        self.assertIn("RuntimeError", reply)


class CalibrationUiWatchdogTest(unittest.TestCase):
    def test_watchdog_present(self):
        src = _read("ui.py")
        self.assertIn("_calib_watchdog", src)
        self.assertIn("win.after(45000, _calib_watchdog)", src)
        self.assertIn('state["finished"] = True', src)


class MasterPlanV328DocTest(unittest.TestCase):
    def test_v328_plan_document(self):
        doc = ROOT / "docs" / "SONUAI_MASTER_PLAN_v328_BN.md"
        self.assertTrue(doc.exists())
        text = doc.read_text(encoding="utf-8", errors="replace")
        self.assertGreater(len(text), 1500)
        for token in ("visionos", "ANDROID_VR", "calibration", "P1", "বাদ"):
            self.assertIn(token, text)


if __name__ == "__main__":
    unittest.main()
