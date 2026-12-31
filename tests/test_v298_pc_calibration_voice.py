"""v2.9.8 first-run PC calibration rebuild (device report: calibration
"does not work at all", no 3D animation, no background sound/voice).

Root causes pinned by the audit:
1. The 3D tick was only started inside _begin() AFTER consent/START,
   so the offer window sat frozen — users concluded there was no
   animation at all.
2. Sound was an opt-in, default-off beep checkbox and NO voice
   narration existed anywhere in the calibration flow.
3. run_full_pc_calibration had no per-scanner fault isolation: one
   throwing scanner killed the whole run ("Calibration stopped").
4. The wizard had no calibration consent step and no spoken-guidance
   setting (its language preview was text-only).
5. No strict once-only gate: the window could re-offer on later
   launches depending on which profile keys happened to be set.

Fixes pinned here: animation + narration start when the window OPENS;
senior 3D scene (painter-sorted monitor mesh, screen scanline, orbit
rings, floor grid, particles); offline voice narration of every stage
(gated by the wizard's setup_voice_guidance, default ON); wizard
consent + guidance toggle; per-scanner guards; the
pc_calibration_flow_done once-only latch.

Hermetic: tmp profiles, stubbed scanners/UI; no display, no audio
hardware, no network.
"""

import math
import pathlib
import tempfile
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _src(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


# ── 1. 3D projection math (pure) ───────────────────────────────────────

class CalibProjectionTest(unittest.TestCase):

    def test_origin_projects_to_center(self):
        from ui import SonuAIUI

        x, y = SonuAIUI._calib_project(0.0, 0.0, 0.0, 0.0, 0.0, 262, 92)
        self.assertAlmostEqual(x, 262.0, places=6)
        self.assertAlmostEqual(y, 92.0, places=6)

    def test_yaw_rotates_x_toward_z(self):
        from ui import SonuAIUI

        # 90° yaw: +x must swing toward the viewer (screen x collapses).
        x0, _ = SonuAIUI._calib_project(1.0, 0.0, 0.0, 0.0, 0.0, 0, 0)
        x90, _ = SonuAIUI._calib_project(1.0, 0.0, 0.0, math.pi / 2, 0.0, 0, 0)
        self.assertGreater(x0, 30.0)
        self.assertLess(abs(x90), 1.0)

    def test_perspective_near_point_spreads_more(self):
        from ui import SonuAIUI

        x_near, _ = SonuAIUI._calib_project(1.0, 0.0, 0.9, 0.0, 0.0, 0, 0)
        x_far, _ = SonuAIUI._calib_project(1.0, 0.0, -0.9, 0.0, 0.0, 0, 0)
        self.assertGreater(x_near, x_far)


# ── 2. Narration lines + wizard step lines ─────────────────────────────

class CalibVoiceLinesTest(unittest.TestCase):

    def test_calibration_lines_cover_three_languages(self):
        from ui import SonuAIUI

        for lang in ("bn", "hi", "en"):
            lines = SonuAIUI._CALIB_VOICE_LINES[lang]
            for key in ("intro", "system", "apps", "files", "saving",
                        "done", "error"):
                self.assertTrue(lines.get(key), msg=f"{lang}.{key}")
            self.assertIn("{apps}", lines["done"])
            self.assertIn("{files}", lines["done"])
            self.assertIn("{folders}", lines["done"])

    def test_wizard_step_lines(self):
        import wizard

        for lang in ("bn", "hi", "en"):
            for step in range(5):
                line = wizard.wizard_voice_line(lang, step)
                self.assertTrue(line.strip(), msg=f"{lang}/{step}")
        # Out-of-range steps clamp instead of raising.
        self.assertEqual(wizard.wizard_voice_line("en", 99),
                         wizard.wizard_voice_line("en", 4))
        self.assertEqual(wizard.wizard_voice_line("en", -3),
                         wizard.wizard_voice_line("en", 0))
        # Unknown language falls back to a real line (never empty).
        self.assertTrue(wizard.wizard_voice_line("fr", 0).strip())


# ── 3. UI source pins: animation-from-open, 3D scene, speech ───────────

class CalibUiPinsTest(unittest.TestCase):

    def setUp(self):
        self.ui_src = _src("ui.py")
        self.wiz_src = _src("wizard.py")

    def test_animation_starts_on_window_open(self):
        self.assertIn("_begin_animation", self.ui_src)
        self.assertIn("anim_started", self.ui_src)
        self.assertIn("win.after(60, _animate_tick)", self.ui_src)

    def test_scene_is_stage_driven_3d(self):
        for token in ("_mesh_faces", "orbit_dots", "_orbit_rings",
                      "_particles", 'radar.delete("scene")',
                      "sorted(", "_calib_project", "_project_cube"):
            self.assertIn(token, self.ui_src, msg=token)

    def test_narration_wired_and_gated(self):
        self.assertIn("_calib_speak", self.ui_src)
        self.assertIn("_CALIB_VOICE_LINES", self.ui_src)
        self.assertIn("setup_voice_guidance", self.ui_src)
        self.assertIn("calib-voice", self.ui_src)

    def test_once_only_latch_on_close(self):
        self.assertIn("mark_pc_calibration_flow_done", self.ui_src)

    def test_wizard_toggles_exist(self):
        self.assertIn("Spoken guidance during setup (offline voice)",
                      self.wiz_src)
        self.assertIn("scan my PC once", self.wiz_src)
        self.assertIn("speak_wizard_line", self.wiz_src)
        self.assertIn("pc_calibration_opt_in", self.wiz_src)
        self.assertIn("setup_voice_guidance", self.wiz_src)


# ── 4. Profile: defaults, finalize persistence, once-only latch ────────

class _TmpProfileMixin:
    def setUp(self):
        import user_profile as up

        self._up = up
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="sonuai_v298_"))
        self._saved = (up.CONFIG_DIR, up.PROFILE_PATH, up.CHARACTERS_PATH,
                       up.BASE_DIR)
        up.BASE_DIR = self.tmp
        up.CONFIG_DIR = self.tmp / "config"
        up.PROFILE_PATH = up.CONFIG_DIR / "profile.json"
        up.CHARACTERS_PATH = up.CONFIG_DIR / "characters.json"

    def tearDown(self):
        import shutil

        up = self._up
        up.CONFIG_DIR, up.PROFILE_PATH, up.CHARACTERS_PATH, up.BASE_DIR = \
            self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)


class ProfileDefaultsTest(_TmpProfileMixin, unittest.TestCase):

    def test_defaults_guidance_on_flow_not_done(self):
        prof = self._up.get_profile()
        self.assertIs(prof.get("setup_voice_guidance"), True)
        self.assertIs(prof.get("pc_calibration_flow_done"), False)

    def test_finalize_persists_guidance_and_opt_in(self):
        import wizard

        prof = wizard.finalize_setup(
            "en", "bestfriend", "Tester", "30", "", dob="1996-01-01",
            timezone="Asia/Kolkata", setup_voice_guidance=False,
            pc_calibration_opt_in=True)
        self.assertIs(prof.get("setup_voice_guidance"), False)
        self.assertIs(prof.get("privacy_pc_inventory_enabled"), True)
        self.assertIs(prof.get("pc_calibration_flow_done"), False)

    def test_finalize_opt_out_latches_flow_done(self):
        import wizard

        prof = wizard.finalize_setup(
            "en", "bestfriend", "Tester", "30", "",
            pc_calibration_opt_in=False)
        self.assertIs(prof.get("pc_inventory_declined"), True)
        self.assertIs(prof.get("pc_calibration_flow_done"), True)

    def test_finalize_positional_compat_and_none_defaults(self):
        import wizard

        # Old positional callers (character-system tests) keep working;
        # None leaves guidance/flow untouched (defaults apply).
        prof = wizard.finalize_setup("bn", "girlfriend", "A", "25", "")
        self.assertEqual(prof.get("language"), "bn")
        self.assertTrue(prof.get("wizard_completed"))

    def test_mark_flow_done_persists(self):
        from core.device.pc_calibrator import (
            _calibration_flow_done, mark_pc_calibration_flow_done)

        self.assertFalse(_calibration_flow_done())
        mark_pc_calibration_flow_done()
        self.assertTrue(_calibration_flow_done())


# ── 5. ensure_first_run: latched flow never shows the window again ─────

class OnceOnlyEnsureTest(_TmpProfileMixin, unittest.TestCase):

    def _stub_ui(self):
        ui = types.SimpleNamespace()
        ui.offer_calls = []
        ui.animate_calls = []
        ui.offer_first_run_calibration = (
            lambda: ui.offer_calls.append(1) or {})
        ui.animate_pc_calibration = (
            lambda fn: ui.animate_calls.append(1) or {})
        return ui

    def test_latched_flow_never_offers_window(self):
        from core.device import pc_calibrator as cal

        cal.mark_pc_calibration_flow_done()
        ui = self._stub_ui()
        with mock.patch.object(cal, "_pc_inventory_enabled",
                               return_value=True), \
                mock.patch.object(cal, "load_pc_calibration",
                                  return_value=None):
            snap = cal.ensure_first_run_pc_calibration(
                base_dir=self.tmp, ui=ui)
        self.assertEqual(ui.offer_calls, [])
        self.assertEqual(ui.animate_calls, [])
        self.assertTrue(snap.get("consent_required"))

    def test_latched_flow_loads_snapshot_silently(self):
        from core.device import pc_calibrator as cal

        cal.mark_pc_calibration_flow_done()
        ui = self._stub_ui()
        fake_snap = {"schema_version": cal.CALIBRATION_SCHEMA_VERSION,
                     "calibrated_ts": 0.0, "apps_count": 3}
        with mock.patch.object(cal, "_pc_inventory_enabled",
                               return_value=True), \
                mock.patch.object(cal, "load_pc_calibration",
                                  return_value=fake_snap), \
                mock.patch.object(cal, "run_full_pc_calibration") as m_run:
            snap = cal.ensure_first_run_pc_calibration(
                base_dir=self.tmp, ui=ui)
        self.assertIs(snap, fake_snap)
        self.assertEqual(ui.offer_calls, [])
        m_run.assert_not_called()


# ── 6. Per-scanner fault isolation ─────────────────────────────────────

class ScannerIsolationTest(unittest.TestCase):

    def _fake_paths(self):
        node = types.SimpleNamespace(
            parent=types.SimpleNamespace(mkdir=lambda **k: None),
            write_text=lambda *a, **k: None)
        return (node, node)

    def test_one_bad_scanner_never_kills_the_run(self):
        from core.device import pc_calibrator as cal

        seen = []
        with mock.patch.object(cal, "_pc_inventory_enabled",
                               return_value=True), \
                mock.patch.object(cal, "_detect_screen_geometry",
                                  side_effect=RuntimeError("boom")), \
                mock.patch.object(cal, "_scan_posix_installed_apps",
                                  side_effect=OSError("registry gone")), \
                mock.patch.object(cal, "_scan_windows_installed_apps",
                                  side_effect=OSError("registry gone")), \
                mock.patch.object(
                    cal, "_scan_essential_files_and_workspaces",
                    return_value=([{"name": "a.txt"}], [], {})), \
                mock.patch.object(cal, "_calibration_paths",
                                  return_value=self._fake_paths()):
            snap = cal.run_full_pc_calibration(
                persist_to_memory=False,
                progress_cb=lambda s, f: seen.append((s, f)))
        self.assertEqual([s for s, _ in seen],
                         ["system", "apps", "files", "saving"])
        self.assertEqual(snap.get("apps_count"), 0)   # failed → honest 0
        self.assertEqual(snap.get("files_count"), 1)  # good stage kept
        self.assertEqual(snap.get("system"), {})      # failed → {}

    def test_files_scanner_failure_still_saves(self):
        from core.device import pc_calibrator as cal

        with mock.patch.object(cal, "_pc_inventory_enabled",
                               return_value=True), \
                mock.patch.object(cal, "_detect_screen_geometry",
                                  return_value={"w": 1}), \
                mock.patch.object(cal, "_scan_posix_installed_apps",
                                  return_value=[{"name": "App"}]), \
                mock.patch.object(cal, "_scan_windows_installed_apps",
                                  return_value=[{"name": "App"}]), \
                mock.patch.object(
                    cal, "_scan_essential_files_and_workspaces",
                    side_effect=PermissionError("denied")), \
                mock.patch.object(cal, "_calibration_paths",
                                  return_value=self._fake_paths()):
            snap = cal.run_full_pc_calibration(persist_to_memory=False)
        self.assertEqual(snap.get("apps_count"), 1)
        self.assertEqual(snap.get("files_count"), 0)


if __name__ == "__main__":
    unittest.main()
