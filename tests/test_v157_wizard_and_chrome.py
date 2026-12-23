"""v1.5.7 regression tests — Wizard layout/DPI, Win32 dark titlebar & icon,
Settings 900x600 DPI fit, frozen-EXE path guards, and true lazy tool loading.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

try:
    import tkinter as tk
except ImportError:  # Tk is optional on headless Linux Python distributions.
    tk = None


def _require_tk_display(test_case):
    if tk is None:
        test_case.skipTest("Python Tcl/Tk bindings are not installed")
    try:
        probe = tk.Tk()
        probe.withdraw()
        probe.destroy()
    except Exception as exc:
        test_case.skipTest(f"Tk display is unavailable: {exc}")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class WindowChromeAndIconBundleTest(unittest.TestCase):
    """User reported twice: title bar still white + no Sonu icon."""

    def test_spec_bundles_sonuai_ico_at_runtime(self):
        spec_src = (ROOT / "sonu_ai.spec").read_text(encoding="utf-8")
        self.assertIn('"sonuai.ico"', spec_src,
                      "sonuai.ico MUST be in datas so iconbitmap/WM_SETICON "
                      "find assets/sonuai.ico inside dist/SonuAI/")
        self.assertTrue((ROOT / "assets" / "sonuai.ico").exists())
        self.assertTrue((ROOT / "assets" / "brand-icon.png").exists())

    def test_window_chrome_reapplies_on_map_and_sets_dwm_and_wm_seticon(self):
        from core.ui import window_chrome as wc
        src = Path(wc.__file__).read_text(encoding="utf-8")
        # Win10 2004+/Win11 (20) AND Win10 1809-1909 (19) AND Win11 caption (35)
        self.assertIn("(20, 19)", src)
        self.assertIn("(35, cap_col)", src)
        # Non-client frame repaint nudge (SWP_FRAMECHANGED = 0x0020 inside 0x0037)
        self.assertIn("0x0037", src)
        # Direct Win32 WM_SETICON (0x0080) + Tk iconbitmap + PIL iconphoto
        self.assertIn("0x0080", src)
        self.assertIn("iconbitmap", src)
        self.assertIn("iconphoto", src)
        # Re-applied on <Map> so resizable()/deiconify() wrapper HWND swaps
        # never revert to a white title bar
        self.assertIn('"<Map>"', src)

    def test_apply_window_chrome_attaches_icons_on_live_tk(self):
        _require_tk_display(self)
        from core.ui.window_chrome import apply_window_chrome
        win = tk.Tk()
        win.withdraw()
        try:
            apply_window_chrome(win, "Sonu AI — Chrome Test")
            self.assertEqual(win.title(), "Sonu AI — Chrome Test")
            self.assertTrue(getattr(win, "_sonu_chrome_bound", False))
            self.assertTrue(len(getattr(win, "_sonu_icon_refs", [])) >= 1)
        finally:
            win.destroy()



import tempfile, shutil
import user_profile as _up

class _TempConfigMixin:
    def setUp(self):
        self._tdir = Path(tempfile.mkdtemp(prefix="sonu_v157_"))
        self._orig_prof = _up.PROFILE_PATH
        self._orig_chars = _up.CHARACTERS_PATH
        _up.PROFILE_PATH = self._tdir / "profile.json"
        _up.CHARACTERS_PATH = self._tdir / "characters.json"

    def tearDown(self):
        _up.PROFILE_PATH = self._orig_prof
        _up.CHARACTERS_PATH = self._orig_chars
        shutil.rmtree(self._tdir, ignore_errors=True)

class WizardStep3ButtonVisibilityTest(_TempConfigMixin, unittest.TestCase):
    """Screenshot_531: Step 3 ('3 · Your Identity') clipped the bottom
    Save/Next button off-screen."""

    def test_footer_packed_side_bottom_before_body(self):
        wiz_src = (ROOT / "wizard.py").read_text(encoding="utf-8")
        foot_pos = wiz_src.index('foot.pack(side="bottom"')
        body_pos = wiz_src.index('body.pack(side="top", fill="both", expand=True')
        self.assertLess(foot_pos, body_pos,
                        "Footer MUST be packed side='bottom' BEFORE body "
                        "so body can never push Save/Next off-screen")

    def test_all_5_wizard_steps_keep_buttons_visible_across_dpi(self):
        _require_tk_display(self)
        import wizard
        orig_ml = tk.Tk.mainloop

        def _check_all(root):
            root.update_idletasks()
            root.update()
            frames = [w for w in root.winfo_children() if isinstance(w, tk.Frame)]
            foot = frames[2]
            btns = [w for w in foot.winfo_children() if isinstance(w, tk.Button)]
            back_b, next_b = btns[0], btns[1]
            for sc in (96 / 72.0, 120 / 72.0, 144 / 72.0):
                root.tk.call("tk", "scaling", sc)
                for _ in range(5):
                    back_b.invoke()
                for step_i in range(5):
                    root.update_idletasks()
                    root.update()
                    wh = root.winfo_height()
                    ny = next_b.winfo_rooty() - root.winfo_rooty()
                    nh = next_b.winfo_height()
                    nr = next_b.winfo_reqheight()
                    self.assertGreater(ny, 0)
                    self.assertLessEqual(ny + nh, wh,
                                         f"Next button clipped at scale={sc} step={step_i+1}")
                    self.assertGreaterEqual(nh, nr - 2)
                    if step_i == 2:
                        self.assertIn("Save", next_b.cget("text"))
                    if step_i < 4:
                        next_b.invoke()
            root.destroy()

        with mock.patch.object(wizard, "finalize_setup", return_value={}), \
             mock.patch.object(tk.Tk, "mainloop", _check_all):
            wizard.run_wizard()


class SettingsDpiNoClipTest(_TempConfigMixin, unittest.TestCase):
    """Settings 900x600 must keep all controls unclipped up to 150% DPI."""

    def test_settings_zero_clipped_controls_up_to_150_dpi(self):
        _require_tk_display(self)
        from ui import SonuAIUI
        ui = SonuAIUI("face.png")
        try:
            for sc in (96 / 72.0, 120 / 72.0, 144 / 72.0):
                ui.root.tk.call("tk", "scaling", sc)
                if getattr(ui, "_settings_win", None) and ui._settings_win.winfo_exists():
                    ui._settings_win.destroy()
                ui._settings_win = None
                ui._open_settings()
                sw = ui._settings_win
                sw.geometry("900x600+20+20")
                sw.update_idletasks()
                sw.update()
                wh = sw.winfo_height()
                clipped = []

                def _walk(w):
                    for c in w.winfo_children():
                        if isinstance(c, (tk.Button, tk.Entry, tk.Checkbutton,
                                          tk.OptionMenu)) or c.winfo_class() == "TCombobox":
                            y = c.winfo_rooty() - sw.winfo_rooty()
                            h = c.winfo_height()
                            reqh = c.winfo_reqheight()
                            if y + h > wh or h < reqh - 2 or y < 0 or y >= wh:
                                clipped.append((c.winfo_class(), y, h, reqh))
                        _walk(c)

                _walk(sw)
                self.assertEqual(clipped, [], f"Settings clipped at scale={sc}: {clipped}")
        finally:
            ui.root.destroy()


class FrozenGuardsAndLazyToolsTest(unittest.TestCase):

    def test_runtime_modules_guard_frozen_sys_executable(self):
        for rel in ("providers.py", "actions/sonuai_wake.py",
                    "actions/vision_gesture.py", "actions/wake_word.py",
                    "actions/reminder.py", "actions/game_updater.py"):
            src = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("frozen", src, f"{rel} missing frozen guard")

    def test_sonu_live_init_is_truly_lazy(self):
        import main
        sys.modules.pop("actions.pdf_reader", None)
        _ = main.SonuAILive(mock.MagicMock())
        self.assertNotIn("actions.pdf_reader", sys.modules,
                         "_lazy() must not import heavy tool modules at startup")



    def test_all_modules_import_cleanly_and_frozen_safe(self):
        import importlib
        from unittest import mock
        py_files = sorted(p for p in ROOT.rglob("*.py")
                          if not any(x in p.parts for x in (
                              "__pycache__", ".pytest_cache", ".venv", "venv",
                              "dist", "build", "tests",
                          )))
        for p in py_files:
            rel = p.relative_to(ROOT)
            if rel.name.startswith("test_"):
                continue
            mod = ".".join(rel.parts[:-1]) if rel.name == "__init__.py" else ".".join(rel.with_suffix("").parts)
            if mod:
                importlib.import_module(mod)
        import actions.autostart as auto
        import agent.executor as ex
        import actions.dev_agent as da
        with mock.patch.object(sys, "frozen", True, create=True), \
             mock.patch.object(sys, "executable", r"C:\SonuAI\SonuAI\SonuAI.exe"):
            _expected_exe = Path(r"C:\SonuAI\SonuAI\SonuAI.exe")
            self.assertEqual(auto._launch_command(), f'"{_expected_exe}"')
            self.assertNotIn("SonuAI.exe", ex._python_exe())
            self.assertNotIn("SonuAI.exe", da._python_exe())


if __name__ == "__main__":
    unittest.main()
