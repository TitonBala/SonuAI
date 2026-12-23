"""INVARIANTS — the four guarantees the user set for the whole project.

No phase, feature, or refactor may ship with any of these broken:
  INV-1  Agent ON/OFF always works (OFF powers down audio + parks session)
  INV-2  Mute/Unmute works instantly, both directions, without touching
         the connection state
  INV-3  Live screen only when agent ON + privacy ON + connected
  INV-4  No data leaves the computer — endpoint allowlist guards the code
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

MAIN_SRC = (ROOT / "main.py").read_text(encoding="utf-8")
UI_SRC = (ROOT / "ui.py").read_text(encoding="utf-8")


class Inv1AgentPowerTest(unittest.TestCase):
    """Agent ON/OFF must always work."""

    def test_off_powers_down_audio_hardware(self):
        self.assertIn("def agent_off", MAIN_SRC)
        self.assertIn("self._close_audio_streams()", MAIN_SRC,
                      "OFF must close PortAudio streams (CPU 30% bug guard)")
        self.assertIn("self._stop_playback()", MAIN_SRC)

    def test_off_parks_session(self):
        self.assertIn('self._fsm.to("PARKED")', MAIN_SRC)
        self.assertIn("self._graceful_close_session", MAIN_SRC)

    def test_on_restores(self):
        self.assertIn("def agent_on", MAIN_SRC)
        self.assertIn('self._fsm.to("CONNECTING")', MAIN_SRC)
        self.assertIn("self._agent_resume.set()", MAIN_SRC)

    def test_off_is_final_visible_state(self):
        self.assertIn('self.ui.set_state("OFF")', MAIN_SRC)


class Inv2MuteTest(unittest.TestCase):
    """Mute/Unmute instant, both directions, connection untouched."""

    def test_mute_toggle_exists(self):
        self.assertIn("_toggle_mute", UI_SRC)
        self.assertIn("MUTED", MAIN_SRC,
                      "muted state must be visible in the status pill")

    def test_mute_never_reconnects(self):
        """Mute path must not tear down or rebuild the session (the
        v1.5.0 rule: only the mic state changes)."""
        self.assertNotIn('self._fsm.to("RECONNECTING")', UI_SRC,
                         "mute must live in UI/audio, never in session FSM")
        self.assertNotIn("agent_off()", UI_SRC,
                         "mute must never power the agent off")

    def test_agent_on_respects_mute(self):
        self.assertIn("if self.ui.muted:", MAIN_SRC)


class Inv3LiveScreenTest(unittest.TestCase):
    """Live screen only when: agent ON + privacy ON + connected."""

    def test_gate_is_in_the_watch_loop(self):
        self.assertIn("screen_visible_from_profile", MAIN_SRC)
        self.assertIn("screen_frames_skipped", MAIN_SRC)
        self.assertIn("_capture_screen_frame", MAIN_SRC)

    def test_screen_watch_pauses_while_reconnecting(self):
        self.assertIn('if sess is None or getattr(self, "_reconnecting", False):\n'
                      '                    continue', MAIN_SRC)

    def test_gate_covers_agent_off_and_privacy(self):
        from core.vision.screen_feed import should_send_frame
        base = dict(agent_off=False, screen_visible=True,
                    reconnecting=False, has_session=True,
                    cloud_vision_enabled=True)
        self.assertTrue(should_send_frame(**base))
        self.assertFalse(should_send_frame(**{**base, "agent_off": True}))
        self.assertFalse(should_send_frame(**{**base, "screen_visible": False}))


ALLOWED_DOMAIN_SUFFIXES = (
    # ── the brain (voice/live + text) ──
    "googleapis.com",           # generativelanguage + aiplatform + oauth2
    # ── agent-brain alternates (Projects only) ──
    "openrouter.ai", "groq.com",            # api + console (user docs)
    # ── YouTube search/play (agent's own player) ──
    "youtube.com", "youtube-nocookie.com", "ytimg.com",
    # ── Google web opens: search, flights, maps ──
    "google.com",
    # ── web-search actions (user-facing searches) ──
    "duckduckgo.com", "bing.com",
    # ── game updater ──
    "steampowered.com",
    # ── OAuth local redirect + XML namespaces (no real endpoint) ──
    "schemas.microsoft.com", "sonuai.local",
    # ── user's own social & connected apps opens ──
    "instagram.com", "whatsapp.com", "wa.me", "x.com", "twitter.com",
    "facebook.com", "messenger.com", "github.com", "linkedin.com", "discord.com",
    # ── Telegram Web (user-requested Connected App) & Bot API ──
    "telegram.org", "t.me", "api.telegram.org",
    # ── docs shown to the user + user-requested developer credit link ──
    "aistudio.google.com", "console.cloud.google.com",
    "freelancertiton.me",
    # ── user-approved v2.1.1 / v2.2.0 Hybrid Edge Mobile Connect (SRDV2. encrypted ciphertext multi-relay dead-drop + free WSS tunnel) ──
    "ntfy.sh", "ntfy.envs.net", "ntfy.tedomum.net", "trycloudflare.com", "localhost.run",
)


class Inv4PrivacyAllowlistTest(unittest.TestCase):
    """No data leaves the computer: every outbound URL in the shipped
    source must belong to the allowlist. A NEW domain anywhere in the
    code fails the build until the user approves it explicitly."""

    def test_all_urls_are_allowlisted(self):
        viol = []
        for py in ROOT.rglob("*.py"):
            if any(part in py.parts for part in (
                "dist", "build", "tests", "__pycache__", "docs",
                ".venv", "venv", ".tox", ".nox", "site-packages",
            )):
                continue
            try:
                text = py.read_text(encoding="utf-8")
            except Exception:
                continue
            for url in re.findall(r"https?://[A-Za-z0-9.\-_]+", text):
                host = url.split("://", 1)[1].strip("/").lower()
                if host in ("localhost", "127.0.0.1", "0.0.0.0"):
                    continue                      # local redirect — never leaves
                if not any(host == d or host.endswith("." + d)
                           for d in ALLOWED_DOMAIN_SUFFIXES):
                    viol.append(f"{py.name}: {url}")
        self.assertEqual(viol, [],
                         "non-allowlisted outbound domains found — "
                         "data could leave the computer:\n" + "\n".join(viol))

    def test_no_telemetry_endpoints(self):
        """No telemetry DOMAIN may appear anywhere (the word 'analytics'
        is fine — it appears in the comment that DISABLES YOLO telemetry)."""
        blob = (MAIN_SRC + UI_SRC).lower()
        for bad in ("sentry.io", "posthog.com", "mixpanel.com",
                    "segment.io", "amplitude.com", "datadoghq.com",
                    "bugsnag.com", "crashlytics.com"):
            self.assertNotIn(bad, blob)

    def test_secrets_never_in_urls(self):
        """API keys must travel in headers, never in query strings."""
        for url in re.findall(r"https?://[^\s\"']*api[^\s\"']*=[^\s\"']*key",
                              MAIN_SRC + UI_SRC, re.I):
            self.fail(f"key-like token in URL: {url}")

    def test_memory_and_profile_stay_local(self):
        """No outbound HTTP imports in the memory/profile modules."""
        for mod in ("user_profile.py",):
            src = (ROOT / mod).read_text(encoding="utf-8")
            for banned in ("requests", "urllib.request", "http.client",
                           "socket.socket"):
                self.assertNotIn(banned, src,
                                 f"{mod} must never talk to the network")


if __name__ == "__main__":
    unittest.main()
