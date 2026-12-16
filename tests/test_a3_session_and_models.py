"""A3 tests — free-model dropdowns, readable small text, session-death fix.

Regression coverage for the 2026-12-07 conversation-death report:
  * providers: free-model catalogs + retired-model migration
  * main: routine-close classifier + dynamic text model + reload guard
  * main: supervision structure (no TaskGroup, capped teardown)
  * ui:  every theme's "dim" text colour is readable on its panel
"""
import asyncio
import pathlib
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import providers
import main as mainmod


def _rel_lum(hex_color: str) -> float:
    """WCAG relative luminance of a #rrggbb colour."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    def chan(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = chan(r), chan(g), chan(b)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(c1: str, c2: str) -> float:
    l1, l2 = _rel_lum(c1), _rel_lum(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


class ProviderModelCatalogTest(unittest.TestCase):
    """Free-model catalogs + retired-model migration (2026-12)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = providers.CONFIG_PATH
        providers.CONFIG_PATH = Path(self._tmp.name) / "providers.json"

    def tearDown(self):
        providers.CONFIG_PATH = self._old
        self._tmp.cleanup()

    def test_default_groq_model_is_current_free_model(self):
        # llama-3.3-70b-versatile went enterprise-only on 2026-08-16
        self.assertEqual(providers.DEFAULTS["groq_model"],
                         "openai/gpt-oss-120b")

    def test_groq_catalog_has_no_retired_ids(self):
        for m in providers.GROQ_MODELS:
            self.assertNotIn(m, providers._RETIRED_GROQ_MODELS, m)
        self.assertIn("openai/gpt-oss-120b", providers.GROQ_MODELS)
        self.assertIn("openai/gpt-oss-20b", providers.GROQ_MODELS)

    def test_gemini_catalog_default_present(self):
        self.assertIn(providers.DEFAULTS["gemini_text_model"],
                      providers.GEMINI_TEXT_MODELS)
        self.assertEqual(providers.DEFAULTS["gemini_text_model"],
                         "gemini-3.8-flash")

    def test_migrate_groq_model_known_retirees(self):
        cases = {
            "llama-3.3-70b-versatile": "openai/gpt-oss-120b",
            "llama-3.1-8b-instant": "openai/gpt-oss-20b",
            "qwen/qwen3.6-27b": "qwen/qwen3.8-27b",
            "moonshotai/kimi-k2-instruct-0905": "openai/gpt-oss-120b",
        }
        for old, new in cases.items():
            self.assertEqual(providers.migrate_groq_model(old), new, old)

    def test_migrate_groq_model_passthrough(self):
        self.assertEqual(providers.migrate_groq_model("openai/gpt-oss-20b"),
                         "openai/gpt-oss-20b")
        self.assertEqual(providers.migrate_groq_model(""), "")
        self.assertEqual(providers.migrate_groq_model(None), "")

    def test_load_config_migrates_stored_retired_model(self):
        providers.CONFIG_PATH.write_text(
            '{"agent_brain": "google", "groq_api_key": "", '
            '"groq_model": "llama-3.3-70b-versatile"}',
            encoding="utf-8")
        cfg = providers.load_config()
        self.assertEqual(cfg["groq_model"], "openai/gpt-oss-120b")

    def test_gemini_text_model_roundtrip(self):
        providers.save_config({"gemini_text_model": "gemini-3.6-flash"})
        self.assertEqual(providers.get_gemini_text_model(),
                         "gemini-3.6-flash")

    def test_gemini_text_model_default(self):
        self.assertEqual(providers.get_gemini_text_model(),
                         "gemini-3.8-flash")

    def test_zero_harm_unchanged(self):
        # dropdown work must not alter the router guarantees
        for kind in providers.ALL_KINDS:
            self.assertEqual(providers.route(kind), "google", kind)


class MainCloseClassifierTest(unittest.TestCase):
    """Routine-close codes must be recognised so backoff never grows."""

    def test_clean_1000_close(self):
        self.assertTrue(mainmod._looks_like_close("1000 None."))

    def test_goaway_1008(self):
        self.assertTrue(mainmod._looks_like_close(
            "1008 None. Connection aborted because the client failed to "
            "close the connection after receiving a GoAway signal "
            "once the session duration limit was reached"))

    def test_websockets_style_message(self):
        self.assertTrue(mainmod._looks_like_close(
            "sent 1000 (OK); then received 1000 (OK)"))
        self.assertTrue(mainmod._looks_like_close(
            "received 1008 (policy violation) Connection aborted"))

    def test_stream_end_runtime_error(self):
        self.assertTrue(mainmod._looks_like_close(
            "receive stream ended — reconnecting"))
        self.assertTrue(mainmod._looks_like_close("session task ended"))

    def test_transport_drop_1006(self):
        self.assertTrue(mainmod._looks_like_close("1006 None. abnormal closure"))

    def test_non_close_errors(self):
        self.assertFalse(mainmod._looks_like_close(
            "ResourceExhausted: 429 quota exceeded"))
        self.assertFalse(mainmod._looks_like_close(""))
        self.assertFalse(mainmod._looks_like_close(None))
        self.assertFalse(mainmod._looks_like_close("invalid argument"))

    def test_backoff_reset_path_takes_close_branch(self):
        # the exact strings run() stores in _last_session_exc
        for msg in ("1000 None.", "1008 None. ... GoAway ... session duration"):
            self.assertTrue(mainmod._looks_like_close(str(msg)))


class MainTextModelTest(unittest.TestCase):
    """Settings dropdown → Telegram/agent text model (voice untouched)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = providers.CONFIG_PATH
        providers.CONFIG_PATH = Path(self._tmp.name) / "providers.json"

    def tearDown(self):
        providers.CONFIG_PATH = self._old
        self._tmp.cleanup()

    def test_text_model_follows_config(self):
        providers.save_config({"gemini_text_model": "gemini-3.6-flash"})
        self.assertEqual(mainmod._text_model(), "gemini-3.6-flash")

    def test_text_model_default(self):
        self.assertEqual(mainmod._text_model(), "gemini-3.8-flash")

    def test_live_model_never_changes(self):
        self.assertEqual(mainmod.LIVE_MODEL,
                         "models/gemini-3.1-flash-live-preview")


class ReloadIdentityGuardTest(unittest.TestCase):
    """A late reload close() must never kill a NEWER session."""

    def _loop_thread(self):
        loop = asyncio.new_event_loop()
        t = threading.Thread(target=loop.run_forever, daemon=True)
        t.start()
        return loop, t

    class FakeSession:
        def __init__(self):
            self.closed = 0

        async def close(self):
            self.closed += 1

    def test_late_close_skips_replaced_session(self):
        app = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
        loop, th = self._loop_thread()
        try:
            old_sess = self.FakeSession()
            app._loop = loop
            app.session = old_sess
            app._schedule_session_reload()
            # run() reconnects before the 2.5 s reload timer fires:
            new_sess = self.FakeSession()
            app.session = new_sess
            time.sleep(3.2)
            self.assertEqual(old_sess.closed, 0,
                             "reload closed a session it no longer owns")
            self.assertEqual(new_sess.closed, 0)
        finally:
            loop.call_soon_threadsafe(loop.stop)
            th.join(timeout=3)

    def test_close_still_fires_for_current_session(self):
        app = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
        loop, th = self._loop_thread()
        try:
            sess = self.FakeSession()
            app._loop = loop
            app.session = sess
            app._schedule_session_reload()
            time.sleep(3.2)
            self.assertEqual(sess.closed, 1,
                             "reload must close the session it captured")
        finally:
            loop.call_soon_threadsafe(loop.stop)
            th.join(timeout=3)


class SupervisionStructureTest(unittest.TestCase):
    """run() must be wedge-proof: supervision + capped teardown."""

    def setUp(self):
        self.src = (ROOT / "main.py").read_text(encoding="utf-8")

    def test_no_taskgroup_in_run(self):
        # TaskGroup waited for EVERY task at teardown — one stalled sibling
        # (wedged PortAudio stop/close) froze the loop and killed reconnect.
        self.assertNotIn("asyncio.TaskGroup()", self.src)

    def test_first_death_supervision_present(self):
        self.assertIn("first_death", self.src)
        self.assertIn("await first_death.wait()", self.src)

    def test_capped_task_teardown(self):
        self.assertIn("await asyncio.wait(tasks, timeout=5)", self.src)

    def test_capped_session_close(self):
        self.assertIn("await asyncio.wait({_closer}, timeout=5)", self.src)

    def test_mic_open_and_close_off_loop(self):
        self.assertIn("asyncio.to_thread(_open_mic_stream)", self.src)
        self.assertIn("await asyncio.wait({closer}, timeout=5.0)", self.src)

    def test_connect_has_timeout(self):
        self.assertIn("__aenter__(), timeout=45)", self.src)

    def test_routine_close_resets_backoff(self):
        m = re.search(r"_looks_like_close\(str\(_exc\)\)", self.src)
        self.assertIsNotNone(m)


class ThemeContrastTest(unittest.TestCase):
    """Every theme's small text ("dim") must be readable on its panel."""

    @classmethod
    def setUpClass(cls):
        import ui as uimod
        cls.ui = uimod

    def test_single_theme_build_unchanged(self):
        self.assertEqual(self.ui._load_theme_name(), "rose")

    def test_dim_readable_on_panel_all_themes(self):
        for name, th in self.ui.THEMES.items():
            ratio = _contrast(th["dim"], th["panel"])
            # WCAG large-text floor is 3.0; hints are small so require more
            self.assertGreaterEqual(
                ratio, 3.8,
                f"{name}: dim {th['dim']} on panel {th['panel']} "
                f"contrast {ratio:.2f}")

    def test_rose_dim_strongly_readable(self):
        th = self.ui.THEMES["rose"]
        self.assertGreaterEqual(_contrast(th["dim"], th["panel"]), 5.0)
        # and still visually secondary to the main text colour
        self.assertLess(_contrast(th["dim"], th["panel"]),
                        _contrast(th["text"], th["panel"]))

    def test_rose_dim_distinct_from_panel(self):
        th = self.ui.THEMES["rose"]
        self.assertNotEqual(th["dim"].lower(), th["panel"].lower())


if __name__ == "__main__":
    unittest.main()
