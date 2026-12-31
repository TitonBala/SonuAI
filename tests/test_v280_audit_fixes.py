"""v2.9.3 deep-audit regression tests.

Found by repo-wide pyflakes/undefined-name audit + host-matching review
after v2.7.10 (PR #11 merged to main):

1. ``actions/computer_control._scroll`` used ``os.name`` without importing
   ``os`` — the pyautogui fallback path (left/right scroll, verified-scroll
   failure) raised NameError on Windows.
2. ``core/mobile/mobile_bridge`` used ``ssl``/``sys`` without imports —
   the SSL peek except-tuple and the win32 mouse-pos probe degraded.
3. ``icons._draw_vector_glyph`` mic/badge branches used ``stroke`` while
   the variable is ``sw`` — mic + role-badge icons never rendered.
   ``Path`` was also used unimported in the emoji-vector path.
4. ``ui._open_mcp_panel`` error path used ``messagebox`` unimported —
   the failure dialog itself crashed. And the vision-preview camera
   error lambda captured ``exc`` (deleted after the except block).
5. Lookalike-host routing (phoenix.com → X window) — see v2710 tests.
6. GPU Studio still launched Chrome/Edge ``--app=`` windows — migrated
   to Sonu's native window manager (v172 test updated).
7. Weather action opened the system browser — now Sonu's native window.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class ScrollOsImportTest(unittest.TestCase):
    def test_left_scroll_fallback_does_not_nameerror(self):
        import actions.computer_control as cc

        fake_pg = mock.MagicMock()
        with mock.patch.object(cc, "_ensure_pyautogui", lambda: None), \
             mock.patch.object(cc, "_pg", return_value=fake_pg):
            out = cc._scroll("left", 3)
        self.assertIn("Scrolled left", out)
        fake_pg.hscroll.assert_called_once()

    def test_module_imports_os_ssl_sys_path(self):
        import actions.computer_control as cc
        import core.mobile.mobile_bridge as mb
        import icons

        self.assertTrue(hasattr(cc, "os"))
        self.assertTrue(hasattr(mb, "ssl"))
        self.assertTrue(hasattr(mb, "sys"))
        self.assertTrue(hasattr(icons, "Path"))


class IconGlyphRenderTest(unittest.TestCase):
    def test_mic_and_badges_render(self):
        from PIL import Image, ImageDraw

        import icons

        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        for glyph in ("mic", "ai_badge", "user_badge", "sys_badge"):
            self.assertTrue(
                icons._draw_vector_glyph(draw, glyph, 64, (255, 255, 255, 255)),
                glyph,
            )


class UiErrorPathTest(unittest.TestCase):
    def test_mcp_panel_imports_messagebox(self):
        src = (ROOT / "ui.py").read_text(encoding="utf-8")
        region = src[src.index("def _open_mcp_panel"):src.index("def _open_mcp_panel") + 1200]
        self.assertIn("from tkinter import messagebox", region)

    def test_camera_error_lambda_captures_text_not_exc(self):
        src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertIn("_cam_err", src)
        # The old broken pattern must stay gone.
        self.assertNotIn('text=f"Camera error: {exc}"', src)


class WeatherNativeWindowTest(unittest.TestCase):
    def test_weather_opens_sonu_native_window(self):
        from actions.weather_report import weather_action

        with mock.patch(
            "connected_apps.open_in_chrome_or_default",
            return_value={"ok": True, "browser": "Sonu Native App"},
        ) as m_open:
            out = weather_action({"city": "Dhaka", "time": "today"}, player=None)
        self.assertIn("Dhaka", out)
        m_open.assert_called_once()
        self.assertIn("google.com/search", m_open.call_args.args[0])

    def test_weather_failure_is_honest(self):
        from actions.weather_report import weather_action

        with mock.patch(
            "connected_apps.open_in_chrome_or_default",
            return_value={"ok": False, "error": "boom"},
        ):
            out = weather_action({"city": "Dhaka"}, player=None)
        self.assertIn("couldn't open", out)


class CleanTempSafetyTest(unittest.TestCase):
    def test_stale_nonempty_temp_dir_survives_cleanup(self):
        # Regression (v2.9.3 CI): clean_temp_and_junk recursively deleted
        # every stale subdirectory of the SHARED temp root — including
        # pytest's basetemp mid-suite (126 setup errors) and, on user PCs,
        # other apps' temp workspaces. Only stale FILES and EMPTY dirs
        # may be pruned now.
        import os
        import tempfile
        import time

        from actions import computer_settings as cs

        root = Path(tempfile.gettempdir()) / "sonuai_clean_test_dir_keep"
        inner = root / "payload.bin"
        root.mkdir(exist_ok=True)
        inner.write_bytes(b"x" * 512)
        old_ts = time.time() - 600
        os.utime(inner, (old_ts, old_ts))
        os.utime(root, (old_ts, old_ts))
        try:
            out = cs.clean_temp_and_junk()
            self.assertIn("Cleaned", out)
            self.assertTrue(inner.exists(), "non-empty temp dir must survive")
            self.assertTrue(root.exists(), "non-empty temp dir must survive")
        finally:
            inner.unlink(missing_ok=True)
            try:
                root.rmdir()
            except OSError:
                pass


class GpuStudioNoChromeTest(unittest.TestCase):
    def test_gpu_engine_source_has_no_chrome_app_launch(self):
        src = (ROOT / "core" / "ui" / "gpu_engine.py").read_text(encoding="utf-8")
        self.assertNotIn("--app=", src)
        self.assertNotIn("webbrowser.open", src)
        self.assertNotIn("_discover_app_browser", src)
        self.assertIn("get_window_manager", src)
        self.assertIn('"gpu_studio"', src)


if __name__ == "__main__":
    unittest.main()
