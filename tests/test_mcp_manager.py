"""MCP server manager: free per-domain registry, lazy auto-start,
auto-stop (idle + explicit), failure isolation, per-agent skills."""
import sys
import time
import unittest
from pathlib import Path

from core.studio import mcp_manager as mm

FAKE = Path(__file__).resolve().parent / "fixtures" / "fake_mcp_server.py"


def _fake_spec(**over):
    spec = {
        "display": "Fake",
        "domains": ("coding", "general"),
        "runtime": "python",
        "command": [sys.executable, str(FAKE)],
        "description": "test double",
        "enabled": True,
    }
    spec.update(over)
    return spec


class MCPRegistryTest(unittest.TestCase):
    def setUp(self):
        self.mgr = mm.MCPServerManager(idle_timeout_s=0.3)

    def tearDown(self):
        self.mgr.close()

    def test_free_servers_cover_all_domains(self):
        domains = set()
        for spec in mm.DEFAULT_MCP_SERVERS.values():
            domains.update(spec.get("domains") or ())
        self.assertTrue({"coding", "image", "video", "office", "general"} <= domains)

    def test_media_servers_are_opt_in(self):
        for sid in ("comfyui", "ffmpeg"):
            spec = mm.DEFAULT_MCP_SERVERS[sid]
            self.assertFalse(spec["enabled_by_default"], sid)

    def test_core_coding_servers_enabled_by_default(self):
        for sid in ("filesystem", "git", "context7", "memory"):
            self.assertTrue(mm.DEFAULT_MCP_SERVERS[sid]["enabled_by_default"], sid)
            self.assertIn(sid, self.mgr.servers_for_domain(
                mm.DEFAULT_MCP_SERVERS[sid]["domains"][0]))

    def test_every_goal_agent_has_mcp_bindings(self):
        from core.studio.goal_agent_registry import _GOAL_PROFILES, get_goal_profile
        for agent_id in _GOAL_PROFILES:
            profile = get_goal_profile(agent_id)
            self.assertIn("mcp_servers", profile, agent_id)
            self.assertTrue(profile["mcp_servers"], f"{agent_id} has no MCP skills")
            for sid in profile["mcp_servers"]:
                self.assertIn(sid, mm.DEFAULT_MCP_SERVERS, f"{agent_id} -> unknown {sid}")

    def test_agent_bindings_by_domain(self):
        code = self.mgr.servers_for_agent("code_engineer")
        self.assertIn("git", code)
        self.assertIn("filesystem", code)
        image = self.mgr.servers_for_agent("image_generator")
        self.assertIn("filesystem", image)
        video = self.mgr.servers_for_agent("video_editor")
        self.assertIn("filesystem", video)
        # comfyui/ffmpeg opt-in: excluded while disabled, included when enabled
        self.assertNotIn("comfyui", self.mgr.servers_for_agent("image_generator"))


class MCPProcessLifecycleTest(unittest.TestCase):
    def setUp(self):
        self.mgr = mm.MCPServerManager(idle_timeout_s=0.3)
        self.mgr._specs["fake"] = _fake_spec()
        self.addCleanup(self.mgr.close)

    def test_lazy_start_lists_tools_and_calls(self):
        self.assertEqual(self.mgr.status("fake")["state"], "stopped")
        self.assertTrue(self.mgr.ensure_started("fake", workspace="."))
        st = self.mgr.status("fake")
        self.assertEqual(st["state"], "running")
        self.assertEqual(set(st["tools"]), {"ping", "echo", "crash"})
        res = self.mgr.call_tool("fake", "ping", {})
        self.assertTrue(res["ok"])
        self.assertEqual(res["text"], "pong")
        res2 = self.mgr.call_qualified("mcp__fake__echo", {"text": "hello"})
        self.assertEqual(res2["text"], "hello")

    def test_auto_stop_on_idle(self):
        self.assertTrue(self.mgr.ensure_started("fake", workspace="."))
        self.assertEqual(self.mgr.status("fake")["state"], "running")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self.mgr.status("fake")["state"] != "running":
                break
            self.mgr.stop_idle()
            time.sleep(0.1)
        self.assertNotEqual(self.mgr.status("fake")["state"], "running")

    def test_stop_all(self):
        self.assertTrue(self.mgr.ensure_started("fake", workspace="."))
        self.mgr.stop_all(["fake"])
        self.assertNotEqual(self.mgr.status("fake")["state"], "running")

    def test_crash_is_isolated_and_restarts_on_next_call(self):
        self.assertTrue(self.mgr.ensure_started("fake", workspace="."))
        crashed = self.mgr.call_tool("fake", "crash", {}, timeout=5)
        self.assertFalse(crashed["ok"])
        # Next call auto-restarts the server instead of wedging the pool.
        again = self.mgr.call_tool("fake", "ping", {}, timeout=10)
        self.assertTrue(again["ok"], again)
        self.assertEqual(again["text"], "pong")

    def test_missing_runtime_fails_softly(self):
        self.mgr._specs["gone"] = _fake_spec(
            runtime="definitely-missing-binary-sonuai-xyz",
            command=["definitely-missing-binary-sonuai-xyz"],
        )
        self.assertEqual(self.mgr.status("gone")["state"], "unavailable")
        self.assertFalse(self.mgr.ensure_started("gone", workspace="."))
        res = self.mgr.call_tool("gone", "ping", {})
        self.assertFalse(res["ok"])

    def test_mcp_context_for_agent(self):
        orig = mm.AGENT_MCP_BINDINGS["code_engineer"]
        mm.AGENT_MCP_BINDINGS["code_engineer"] = orig + ("fake",)
        try:
            ctx = self.mgr.mcp_context_for_agent("code_engineer", workspace=".", auto_start=True)
            self.assertIn("[MCP SKILLS", ctx)
            self.assertIn("mcp__fake__*", ctx)
            self.assertIn("ping", ctx)
            self.assertEqual(self.mgr.status("fake")["state"], "running")
        finally:
            mm.AGENT_MCP_BINDINGS["code_engineer"] = orig


class MCPProjectRunHookTest(unittest.TestCase):
    """ProjectRunner.run auto-starts domain servers and auto-stops them."""

    def test_run_wrapper_starts_and_stops(self):
        import projects as pmod

        calls = {}

        class FakeMgr:
            def ensure_for_project(self, project, workspace="."):
                calls["start"] = (project, workspace)
                return ["fake"]

            def stop_all(self, ids):
                calls["stop"] = list(ids)

        orig = mm.get_mcp_manager
        mm.get_mcp_manager = lambda: FakeMgr()
        try:
            runner = object.__new__(pmod.ProjectRunner)
            runner.project = {"id": "p1", "title": "Demo", "workspace": str(Path.cwd())}
            runner.transport = pmod._default_transport
            runner.log = lambda msg: None
            runner._run_impl = lambda: {"ok": True, "files_written": 1}
            result = runner.run()
        finally:
            mm.get_mcp_manager = orig
        self.assertTrue(result["ok"])
        self.assertIn("start", calls)
        self.assertEqual(calls.get("stop"), ["fake"])

    def test_run_wrapper_survives_mcp_failure(self):
        import projects as pmod

        def boom():
            raise RuntimeError("manager down")

        orig = mm.get_mcp_manager
        mm.get_mcp_manager = boom
        try:
            runner = object.__new__(pmod.ProjectRunner)
            runner.project = {"id": "p1", "title": "Demo", "workspace": str(Path.cwd())}
            runner.transport = pmod._default_transport
            runner.log = lambda msg: None
            runner._run_impl = lambda: {"ok": True}
            result = runner.run()
        finally:
            mm.get_mcp_manager = orig
        self.assertTrue(result["ok"])


if __name__ == "__main__":
    unittest.main()
