"""Field-repair regressions (2026-12-30 user report):

1. Project work must start immediately when the user asks (no repeated
   prompting). v2.9.4: the Charter is auto-approved inside the builder
   from the user's own instruction — no approval round-trip at all.
2. Mood/mode changes must actually reach the Live voice (clear resumption
   handle + frozen prompt, schedule reload) with concrete delivery direction.
3. PC-action lines route to the separate actions feed, never into chat.
4. PC calibration reports honest stage progress for the animated window.
"""
import threading
import time
import types
import unittest
from unittest import mock


def _live_obj(ui=None):
    import main as mainmod
    obj = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
    obj.ui = ui or types.SimpleNamespace(
        write_log=lambda s: None, write_action=lambda s: None,
        set_state=lambda s: None, muted=False)
    obj._auto_project_start_ts = {}
    return obj


class ProjectAutoStartTest(unittest.TestCase):
    def _patch_projects(self, tool_results):
        import projects as pmod
        calls = {"tool": [], "decide": []}

        def fake_tool(params, ui=None):
            calls["tool"].append(dict(params))
            idx = min(len(calls["tool"]) - 1, len(tool_results) - 1)
            return tool_results[idx]

        proj = {"id": "p1", "title": "Snake Game", "updated_at": "2026-12-30T00:00:00"}
        patches = [
            mock.patch.object(pmod, "load_projects", return_value=[proj]),
            mock.patch.object(pmod, "project_manager_tool", fake_tool),
            mock.patch.object(pmod, "find_project", return_value={**proj, "charter_revision": 2}),
            mock.patch.object(pmod, "decide_project_charter",
                              lambda *a, **k: calls["decide"].append((a, k)) or {}),
        ]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])
        return calls

    def _wait_calls(self, calls, n, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if len(calls["tool"]) >= n:
                return True
            time.sleep(0.05)
        return False

    def test_start_intent_starts_named_project(self):
        calls = self._patch_projects(["Dispatched team for 'Snake Game'."])
        obj = _live_obj()
        started = obj._maybe_auto_start_project("প্রজেক্টের কাজ শুরু করো, Snake Game বানাও")
        self.assertTrue(started)
        self.assertTrue(self._wait_calls(calls, 1), calls)
        self.assertEqual(calls["tool"][0]["action"], "build")

    def test_no_intent_no_start(self):
        calls = self._patch_projects(["x"])
        obj = _live_obj()
        self.assertFalse(obj._maybe_auto_start_project("আমার প্রজেক্টগুলো দেখাও"))
        self.assertFalse(obj._maybe_auto_start_project("hello how are you"))
        self.assertEqual(calls["tool"], [])

    def test_one_instruction_builds_without_approval_roundtrip(self):
        # v2.9.4 user directive: ONE instruction runs the project to
        # completion. The builder auto-approves its Charter internally,
        # so main.py must fire exactly ONE build call and never do a
        # decide-and-retry approval round-trip (even if the tool text
        # mentions a block, the worker owns the whole flow now).
        calls = self._patch_projects([
            "Dispatched team for 'Snake Game'.",
        ])
        obj = _live_obj()
        started = obj._maybe_auto_start_project(
            "হ্যাঁ, অনুমতি দিচ্ছি। ডেভেলপমেন্ট শুরু করো, Snake Game প্রজেক্ট")
        self.assertTrue(started)
        self.assertTrue(self._wait_calls(calls, 1), calls)
        self.assertEqual(len(calls["tool"]), 1)
        self.assertEqual(calls["tool"][0]["action"], "build")
        self.assertEqual(calls["decide"], [])


class EmotionDeliveryTest(unittest.TestCase):
    def test_delivery_direction_per_mood(self):
        import main as mainmod
        calm = mainmod._delivery_direction("friend", "calm")
        self.assertIn("SLOW", calm)
        playful = mainmod._delivery_direction("crazy_friend", "playful")
        self.assertIn("lively", playful)
        romantic = mainmod._delivery_direction("girlfriend", "romantic")
        self.assertIn("breathy", romantic)
        strict = mainmod._delivery_direction("butler", "strict")
        self.assertIn("firm", strict)

    def test_style_reload_clears_frozen_prompt(self):
        obj = _live_obj()
        obj._resumption_handle = "handle-123"
        obj._resumption_frozen_sys = "OLD SYSTEM PROMPT"
        obj._planned_session_rotation = False
        obj._loop = object()
        reloaded = []
        obj._schedule_session_reload = lambda *a, **k: reloaded.append(True)
        obj._reload_live_with_new_style()
        self.assertIsNone(obj._resumption_handle)
        self.assertIsNone(obj._resumption_frozen_sys)
        self.assertTrue(obj._planned_session_rotation)
        self.assertEqual(reloaded, [True])


class ActionRoutingTest(unittest.TestCase):
    def test_action_line_classification(self):
        import ui as uimod
        cls = uimod.SonuAIUI
        self.assertTrue(cls._is_action_line("SYS: ▶ Starting project work now: X"))
        self.assertTrue(cls._is_action_line("✓ PC calibration complete"))
        self.assertTrue(cls._is_action_line("⚡ open_app → YouTube opened"))
        self.assertTrue(cls._is_action_line("🔌 [MCP] Auto-started"))
        self.assertFalse(cls._is_action_line("You: hello"))
        self.assertFalse(cls._is_action_line("Sonu AI: ঠিক আছে দোস্ত"))
        self.assertFalse(cls._is_action_line("SYS: Language switched to English."))
        self.assertFalse(cls._is_action_line("SYS: Agent is OFF"))


class CalibrationProgressTest(unittest.TestCase):
    def test_progress_stages_fire_in_order(self):
        from core.device import pc_calibrator as cal
        seen = []
        patches = [
            mock.patch.object(cal, "_pc_inventory_enabled", return_value=True),
            mock.patch.object(cal, "_detect_screen_geometry", return_value={}),
            mock.patch.object(cal, "_scan_posix_installed_apps", return_value=[]),
            mock.patch.object(cal, "_scan_windows_installed_apps", return_value=[]),
            mock.patch.object(cal, "_scan_essential_files_and_workspaces",
                              return_value=([], [], [])),
            mock.patch.object(cal, "_calibration_paths",
                              return_value=(types.SimpleNamespace(
                                  parent=types.SimpleNamespace(mkdir=lambda **k: None),
                                  write_text=lambda *a, **k: None),) * 2),
        ]
        for p in patches:
            p.start()
        try:
            snap = cal.run_full_pc_calibration(
                persist_to_memory=False,
                progress_cb=lambda stage, frac: seen.append((stage, frac)))
        finally:
            for p in patches:
                p.stop()
        stages = [s for s, _ in seen]
        self.assertEqual(stages, ["system", "apps", "files", "saving"])
        self.assertEqual(seen[-1][1], 1.0)
        self.assertEqual(snap.get("apps_count"), 0)


if __name__ == "__main__":
    unittest.main()
