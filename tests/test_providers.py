"""Dual-provider router tests — Google default, Grok opt-in, zero network."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import providers


class RouteDefaultTest(unittest.TestCase):
    """Default config must route EVERYTHING to Google (zero harm)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = providers.CONFIG_PATH
        providers.CONFIG_PATH = Path(self._tmp.name) / "providers.json"

    def tearDown(self):
        providers.CONFIG_PATH = self._old
        self._tmp.cleanup()

    def test_defaults_route_all_google(self):
        for kind in providers.ALL_KINDS:
            self.assertEqual(providers.route(kind), "google", kind)

    def test_unknown_kind_is_google(self):
        self.assertEqual(providers.route("whatever"), "google")

    def test_voice_vision_never_leave_google_even_if_grok_on(self):
        providers.save_config({
            "agent_brain": "groq",
            "groq_api_key": "xai-test-key",
        })
        for kind in providers.GOOGLE_ONLY_KINDS:
            self.assertEqual(providers.route(kind), "google", kind)
        # brain kinds do route to grok
        self.assertEqual(providers.route("plan"), "groq")
        self.assertEqual(providers.route("agent_text"), "groq")

    def test_grok_toggle_without_key_stays_google(self):
        providers.save_config({"agent_brain": "groq", "groq_api_key": ""})
        self.assertEqual(providers.route("plan"), "google")
        self.assertEqual(providers.route("agent_text"), "google")

    def test_set_brain_invalid_value_falls_back(self):
        providers.set_brain("skynet")
        self.assertEqual(providers.load_config()["agent_brain"], "google")

    def test_config_roundtrip(self):
        # llama-3.3-70b-versatile was retired by Groq (2026-08-16) — the
        # free default is now openai/gpt-oss-120b.
        providers.set_grok_key("ggsk-test", model="openai/gpt-oss-120b")
        providers.set_brain("groq")
        cfg = providers.load_config()
        self.assertEqual(cfg["groq_api_key"], "ggsk-test")
        self.assertEqual(cfg["groq_model"], "openai/gpt-oss-120b")
        self.assertEqual(cfg["agent_brain"], "groq")
        self.assertTrue(providers.groq_configured())


class BrainGenerateTest(unittest.TestCase):
    """brain_generate must never hit the network in tests."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = providers.CONFIG_PATH
        providers.CONFIG_PATH = Path(self._tmp.name) / "providers.json"

    def tearDown(self):
        providers.CONFIG_PATH = self._old
        self._tmp.cleanup()

    def test_google_route_calls_generate_text(self):
        sentinel = object()
        with patch.object(providers, "route", return_value="google"), \
             patch("api_keys.generate_text", return_value=sentinel) as gt:
            out = providers.brain_generate("plan", "m", "hello",
                                          system_instruction="sys")
            self.assertIs(out, sentinel)
            gt.assert_called_once_with("m", "hello", system_instruction="sys")

    def test_grok_route_uses_grok_then_returns(self):
        sentinel = object()
        with patch.object(providers, "route", return_value="groq"), \
             patch.object(providers, "grok_chat", return_value=sentinel) as gc:
            out = providers.brain_generate("agent_text", "m", "hi")
            self.assertIs(out, sentinel)
            gc.assert_called_once()

    def test_grok_failure_falls_back_to_google(self):
        """Zero-harm: Groq down → Google path, never raises."""
        sentinel = object()
        with patch.object(providers, "route", return_value="groq"), \
             patch.object(providers, "grok_chat",
                          side_effect=RuntimeError("boom")), \
             patch("api_keys.generate_text", return_value=sentinel) as gt:
            out = providers.brain_generate("plan", "m", "hi")
            self.assertIs(out, sentinel)
            gt.assert_called_once()


class GrokChatShapeTest(unittest.TestCase):
    """Payload construction + response parsing with a fake urlopen."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = providers.CONFIG_PATH
        providers.CONFIG_PATH = Path(self._tmp.name) / "providers.json"
        providers.save_config({"groq_api_key": "gsk-test",
                               "groq_model": "openai/gpt-oss-120b"})

    def tearDown(self):
        providers.CONFIG_PATH = self._old
        self._tmp.cleanup()

    def test_missing_key_raises(self):
        providers.save_config({"groq_api_key": ""})
        with self.assertRaises(Exception):
            providers.grok_chat("hi")

    def test_successful_parse_returns_text(self):
        class FakeResp:
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def read(self):
                return json.dumps({
                    "choices": [{"message": {"content": "PLAN-OK"}}]
                }).encode()

        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["auth"] = req.get_header("Authorization")
            captured["body"] = json.loads(req.data.decode())
            return FakeResp()

        with patch.object(providers.urllib.request, "urlopen", fake_urlopen):
            r = providers.grok_chat("hello", system_instruction="sys")
        self.assertEqual(r.text, "PLAN-OK")
        self.assertIn("api.groq.com", captured["url"])
        self.assertEqual(captured["auth"], "Bearer gsk-test")
        self.assertEqual(captured["body"]["model"], "openai/gpt-oss-120b")
        self.assertEqual(captured["body"]["messages"][0]["role"], "system")
        self.assertEqual(captured["body"]["messages"][1]["content"], "hello")

    def test_status_summary_shape(self):
        s = providers.status_summary()
        self.assertIn("agent_brain", s)
        self.assertIn("plan_route", s)
        self.assertEqual(s["voice_vision"], "google (always)")


class PlannerWiringTest(unittest.TestCase):
    """Planner must go through brain_generate(kind='plan')."""

    def test_create_plan_calls_brain_generate(self):
        from agent import planner
        fake_resp = type("R", (), {"text": json.dumps(
            {"goal": "g", "steps": [{"step": 1, "tool": "web_search",
                                     "description": "d",
                                     "parameters": {"query": "q"}}]})})()
        with patch("providers.brain_generate", return_value=fake_resp) as bg:
            plan = planner.create_plan("test goal")
        self.assertEqual(len(plan["steps"]), 1)
        bg.assert_called_once()
        self.assertEqual(bg.call_args[0][0], "plan")

    def test_executor_summarize_uses_agent_text(self):
        # verify source wiring without running full executor
        import inspect
        from agent import executor
        src = inspect.getsource(executor.Executor._summarize) \
            if hasattr(executor, "Executor") else ""
        if not src:
            # fall back to module source
            src = inspect.getsource(executor)
        self.assertIn('brain_generate(\n                "agent_text"',
                      src.replace("\r", ""))


if __name__ == "__main__":
    unittest.main()
