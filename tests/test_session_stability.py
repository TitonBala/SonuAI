"""Regression tests for the session-stability root causes (v8).

Covers:
  * main.py must import `re` — its absence raised NameError inside
    _receive_audio on EVERY turn (the reconnect-loop root cause).
  * Text commands must never raise out of _on_text_command.
  * Language / character switches must be idempotent: re-asserting the
    current value (e.g. the model calling set_mode each turn) must NOT
    schedule a session reload (= reconnect).
  * The status pill must never render OFFLINE (user rule: after install
    the app never goes offline; only mute/unmute changes state).
"""
import pathlib
import unittest

import main as mainmod
import user_profile as up


ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestSessionStability(unittest.TestCase):

    def test_re_module_imported(self):
        """main.py must have a usable module-level `re`."""
        self.assertTrue(hasattr(mainmod, "re"), "main.py lost `import re`")
        self.assertEqual(mainmod.re.findall(r"\w+", "Yes, please"), ["Yes", "please"])

    def test_text_command_never_raises(self):
        """_on_text_command must swallow internal errors (text always works)."""
        app = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
        app._loop = None
        app.session = None
        app._send_lock = None
        app._mark_human_confirmed = lambda: None
        # neither a normal message, an affirmative one, nor None may raise
        app._on_text_command("hello there")
        app._on_text_command("yes please")
        app._on_text_command(None)

    def test_language_switch_same_value_is_noop(self):
        """Re-asserting the active language must not reload the session."""
        app = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
        reloaded = []
        app._schedule_session_reload = lambda: reloaded.append(True)
        cur = up.get_profile().get("language", "hi")
        msg = app._switch_language(cur)
        self.assertIn("already", str(msg).lower())
        self.assertEqual(reloaded, [], "same language triggered a reload")

    def test_character_switch_same_value_is_noop(self):
        """Re-asserting the active character must not reload the session."""
        app = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
        reloaded = []
        app._schedule_session_reload = lambda: reloaded.append(True)
        cur = up.get_profile().get("active_character", "bestfriend")
        msg = app._switch_character(cur)
        self.assertIn("already", str(msg).lower())
        self.assertEqual(reloaded, [], "same character triggered a reload")

    def test_status_pill_never_offline(self):
        """ui.py must render RECONNECTING instead of OFFLINE."""
        src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertNotIn('pill_txt, pill_col = "OFFLINE"', src,
                         "status pill must never say OFFLINE")
        self.assertIn('pill_txt, pill_col = "RECONNECTING"', src)

    def test_youtube_uses_native_window(self):
        """Song playback opens Sonu's OWN native window — never a system
        browser (user directive 2026-12-31: every agent app is its own app)."""
        import actions.youtube_video as yv

        src = pathlib.Path(yv.__file__).read_text(encoding="utf-8")
        self.assertIn("get_native_window().show(", src)
        self.assertNotIn("--user-data-dir=", src)
        self.assertNotIn("--app=", src)
        self.assertFalse(hasattr(yv, "_dedicated_profile_args"))
        self.assertFalse(hasattr(yv, "_find_player_exe"))

    def test_browser_tool_declares_routing(self):
        """Schema must expose browser_name + forbid songs in browser tool."""
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('"browser_name"', src)
        self.assertIn("this tool to play songs", src)
        self.assertIn("NEVER use browser_control to", src)

    def test_reconnect_is_silent_after_first_connect(self):
        """After the first 'SonuAI online.', reconnects never chat-log."""
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("Session reconnected (silent)", src)
        self.assertNotIn(
            'self.ui.set_connection(False)   # real OFFLINE', src)

    def test_monitor_imports_are_guarded(self):
        """A missing actions.* import must not kill the asyncio TaskGroup."""
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("monitor imports unavailable", src)

    # ── v10: self-reply (echo) fix ──────────────────────────────────────────

    def test_echo_gate_exists_and_gates_mic(self):
        """The mic must send silence while Sonu's own voice is playing.
        (v11.3: one exception — the smart barge-in window, which re-opens
        the mic for real audio only AFTER the user's interruption.)"""
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("def _echo_gate", src)
        self.assertIn("not self._echo_gate()", src)
        self.assertIn('or now < getattr(self, "_barge_until", 0.0)', src)
        self.assertIn("ECHO_TAIL_S", src)

    def test_echo_gate_is_timestamp_based_not_flag(self):
        """Gate on the last PLAYED FRAME — a stuck speaking flag must
        never be able to keep the mic closed forever."""
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        i = src.index("def _echo_gate")
        body = src[i:i + 900]
        self.assertIn("_last_play_ts", body)
        self.assertIn("time.monotonic()", body)
        # The gate must NOT depend on the possibly-stuck speaking flag.
        self.assertNotIn("_is_speaking", body)

    def test_wake_detector_never_hears_sonu(self):
        """The wake-word service uses the same echo gate (silence pad)."""
        src = (ROOT / "actions/wake_word.py").read_text(encoding="utf-8")
        self.assertIn("echo_gate", src)
        self.assertIn("np.zeros_like(block)", src)
        main_src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("wake_service.echo_gate = self._echo_gate", main_src)

    # ── v10: security hardening ─────────────────────────────────────────────

    def test_ultralytics_telemetry_hard_disabled(self):
        """No vision library may phone home: offline + no auto-install."""
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('os.environ.setdefault("YOLO_OFFLINE", "1")', src)
        self.assertIn('os.environ.setdefault("YOLO_AUTOINSTALL", "0")', src)

    # ── v10: UI radius / shadow / dark title bar ────────────────────────────

    def test_dark_titlebar_on_every_window(self):
        """Windows caption must be dark — never the default white bar.
        v1.5.1: identity helper applies dark bar + brand icon + title to
        every window (root + all Toplevels)."""
        src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertIn("def _dark_titlebar", src)
        self.assertIn("def _apply_window_identity", src)
        self.assertIn('_apply_window_identity(self.root, "Sonu AI Agent")', src)
        # 4 Toplevel call sites (projects/preview/arcade/settings) route
        # through the identity helper — the module-level def must not count.
        self.assertGreaterEqual(
            src.count("\n        _apply_window_identity(win, win.title())"), 4,
            "some Toplevels still have a white title bar")
        self.assertIn("_apply_window_identity(self._tools_win,", src)

    def test_rounded_cards_and_shadows_present(self):
        """Template border-radius + box-shadow ported to the Tk canvas."""
        src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertIn("def _rrect", src)
        self.assertIn("shadow=16", src)          # companion card shadow
        # v1.5.2: presence chip removed from the avatar (user directive)
        self.assertNotIn("presence-chip", src)
        self.assertIn("_geo_inp_bar", src)       # rounded composer bar
        self.assertIn("_round_img", src)         # rounded gradient brand mark

    def test_composer_widgets_flat_for_rounding(self):
        """Input/attach/send must not draw sharp native borders over the
        rounded canvas cards."""
        src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertIn("highlightthickness=0,   # rounded bar", src)
        self.assertIn('relief="flat", cursor="hand2"', src)


if __name__ == "__main__":
    unittest.main()
