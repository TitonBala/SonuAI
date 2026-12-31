"""End-to-end verification suite for Sonu AI v1.7.2.

Covers all user-reported bugs (from real Windows runtime logs
`sonuai-2026-12-09_19-25-05.log` & `sonuai-2026-12-09_19-47-17.log`) and
new v1.7.2 architectural upgrades:
  1. GPU Studio Engine Launcher (`launch()`, `sync_from_ui()`, browser fallback, GPU/CPU flags)
  2. Hardware GPU/CPU Engine (`create_ort_session`, `sonuai_wake` ONNX load) & OS Sandbox sync
  3. Avatar Exact `-5px` Shrink Rule (`ui.py::_update_geo`)
  4. Speaker Biometric Voice Recognition & Persistence (`vision/voice_identity.py` + `actions/voice_identity.py`)
  5. Exclusive 6-Agent Project Enforcement (`main.py`, `executor.py`, `dev_agent.py`, `code_helper.py`)
  6. Master 6-Agent Inter-Agent `TEAM_CONTRACT` & App Launcher (`launch_app.cmd`)
  7. Concurrent Multi-Project Execution + Animated Green Pulse (Running) & Red Dot (Stopped) UI
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _synth_human_voice(f0: float, formants: list[float], seed: int = 0, sec: float = 2.0, amp: float = 0.45) -> bytes:
    rng = np.random.default_rng(seed)
    sr = 16000
    t = np.arange(int(sr * sec), dtype=np.float32) / sr
    inst_f0 = f0 * (1.0 + 0.024 * np.sin(2.0 * np.pi * 5.1 * t))
    phase = 2.0 * np.pi * np.cumsum(inst_f0) / sr
    sig = np.zeros_like(t)
    for h in range(1, 28):
        hf = f0 * h
        if hf >= 7600:
            break
        gain = sum(np.exp(-0.5 * ((hf - fm) / (fm * 0.12)) ** 2) for fm in formants)
        sig += (gain / (h ** 0.55)) * np.sin(h * phase + rng.uniform(0.0, 0.2))
    env = 0.62 + 0.38 * np.sin(2.0 * np.pi * 3.2 * t + seed)
    sig = sig * env + rng.normal(0.0, 0.007, size=t.shape)
    sig = sig / (float(np.max(np.abs(sig))) + 1e-8) * amp
    return (sig * 32767.0).astype(np.int16).tobytes()


class GPULauncherAndHardwareV172Test(unittest.TestCase):
    def test_hardware_create_ort_session_loads_shipped_wake_models(self):
        from core.device.hardware import browser_gpu_flags, create_ort_session, provider_chain
        from actions import sonuai_wake

        chain = provider_chain()
        self.assertIn("CPUExecutionProvider", chain)
        flags = browser_gpu_flags()
        self.assertTrue(isinstance(flags, list) and len(flags) >= 1)

        mel_path = ROOT / "models" / "melspectrogram.onnx"
        if mel_path.is_file():
            sess = create_ort_session(mel_path)
            self.assertIsNotNone(sess)
            self.assertTrue(sonuai_wake._load_models())

    def test_gpu_engine_launch_returns_dict_and_falls_back_cleanly(self):
        from core.ui.gpu_engine import GPUStudioEngine

        class FakeUI:
            _state = "LISTENING"
            speaking = False
            muted = False
            silent_mode = False
            _agent_power = True
            _lvl_mic = 0.33
            _lvl_out = 0.0
            character_id = "sonu"
            _face_path = str(ROOT / "assets" / "faces" / "sonu.png")
            toggled_silent = False
            stopped = False

            def _toggle_silent_mode(self):
                self.toggled_silent = True

            def _toggle_stop(self):
                self.stopped = True

        fui = FakeUI()
        eng = GPUStudioEngine(fui)
        try:
            # v2.9.3: GPU Studio opens in Sonu's OWN native window —
            # the Chrome/Edge --app + webbrowser fallback is retired.
            mgr = mock.MagicMock()
            mgr.open_window.return_value = (True, "")
            with mock.patch("core.media.native_window.get_window_manager", return_value=mgr):
                res = eng.launch()
                self.assertIsInstance(res, dict)
                self.assertTrue(res["ok"])
                self.assertTrue(res["url"].startswith("http://127.0.0.1:"))
                self.assertIn("Native", res["engine"])
                self.assertEqual(mgr.open_window.call_args.args[0], "gpu_studio")

            mgr.open_window.return_value = (False, "boom")
            with mock.patch("core.media.native_window.get_window_manager", return_value=mgr):
                res2 = eng.launch()
                self.assertIsInstance(res2, dict)
                self.assertFalse(res2["ok"])

            eng.sync_from_ui()
            eng.dispatch_action({"action": "toggle_silent"})
            eng.dispatch_action({"action": "stop_speech"})
            self.assertTrue(fui.toggled_silent)
            self.assertTrue(fui.stopped)
        finally:
            eng.shutdown()


class GPUStudioMainStageAvatarTest(unittest.TestCase):
    def test_gpu_studio_avatar_and_lowered_controls_in_main_stage(self):
        ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
        self.assertIn("def _get_gpu_stage_aura_tk(", ui_src)
        self.assertIn("def _get_gpu_conic_face_tk(", ui_src)
        self.assertIn("self._gpu_particles", ui_src)
        self.assertNotIn("self._rrect(c, _vb_x0, _vb_y0", ui_src)


class SpeakerBiometricVoiceIdentityV172Test(unittest.TestCase):
    def test_voice_biometrics_enrolls_persists_matches_and_rejects_impostors(self):
        from vision.voice_identity import VoiceIdentityMatcher, VoiceProfileStore, VoiceStreamTracker
        from actions import voice_identity as vi_act

        with tempfile.TemporaryDirectory() as td:
            vp_file = Path(td) / "voice_profiles.json"
            tracker = VoiceStreamTracker(store_path=vp_file)

            titon_1 = _synth_human_voice(123.0, [505.0, 1430.0, 2430.0], seed=1, amp=0.55)
            titon_2_quiet = _synth_human_voice(125.0, [512.0, 1445.0, 2445.0], seed=11, amp=0.17)
            riya_1 = _synth_human_voice(216.0, [755.0, 2110.0, 3110.0], seed=3, amp=0.50)
            impostor_same_pitch = _synth_human_voice(124.0, [715.0, 2040.0, 3040.0], seed=7, amp=0.45)

            with (
                mock.patch("vision.voice_identity._microphone_capture_enabled", return_value=True),
                mock.patch("actions.voice_identity._microphone_capture_enabled", return_value=True),
                mock.patch("actions.voice_identity.get_voice_tracker", return_value=tracker),
            ):
                tracker.feed_pcm16(titon_1)
                enr_msg = vi_act.voice_identity_action({"action": "enroll", "name": "Titon"})
                self.assertIn("Titon", enr_msg)

                # Enroll second speaker
                tracker._ring.clear()
                tracker.feed_pcm16(riya_1)
                vi_act.voice_identity_action({"action": "enroll", "name": "Riya"})

                # Verify persistence across fresh reload (simulates app restart / GoAway session rebuild)
                reloaded_store = VoiceProfileStore(vp_file)
                reloaded_matcher = VoiceIdentityMatcher(reloaded_store)

                m_titon = reloaded_matcher.match_audio(titon_2_quiet)
                self.assertEqual(m_titon["matched"], "Titon")
                self.assertGreaterEqual(m_titon["score"], 0.85)

                m_imp = reloaded_matcher.match_audio(impostor_same_pitch)
                self.assertIsNone(m_imp["matched"])


class ExclusiveSixAgentAndConcurrentGreenPulseTest(unittest.TestCase):
    def test_workspace_path_never_double_nests_relative_prefixes(self):
        import projects

        p1 = projects.resolve_workspace_path("Documents/SonuAI/DemoProject", "DemoProject")
        self.assertNotIn("Documents", p1.parts[-3:-1])
        self.assertEqual(p1.name, "DemoProject")

    def test_all_competing_tools_route_projects_exclusively_to_six_agents(self):
        import projects
        from actions import code_helper as ch
        from actions import dev_agent as da
        from agent.executor import AgentExecutor

        with mock.patch.object(projects, "project_manager_tool", return_value="6-Agent Exclusively Handled") as m_pm:
            # 1. dev_agent -> routes to project_manager_tool(action="create_and_build")
            r1 = da.dev_agent({"description": "Build a modern expense tracker desktop app", "project_name": "ExpenseApp"})
            self.assertEqual(r1, "6-Agent Exclusively Handled")

            # 2. AgentExecutor -> intercepts project/app goals BEFORE step decomposition
            ex = AgentExecutor()
            r2 = ex.execute("Build me a complete portfolio website with dark mode and contact form")
            self.assertEqual(r2, "6-Agent Exclusively Handled")

            # 3. code_helper -> refuses project hijacks and routes to 6-Agent Team
            r3 = ch.code_helper({"action": "write", "description": "Create a full dashboard web app"})
            self.assertEqual(r3, "6-Agent Exclusively Handled")

            self.assertEqual(m_pm.call_count, 3)
            for c in m_pm.call_args_list:
                self.assertEqual(c.args[0]["action"], "create_and_build")

        prompt_txt = (ROOT / "core" / "prompt.txt").read_text(encoding="utf-8")
        self.assertIn("EXCLUSIVE 9-AGENT UNIVERSAL CREATION STUDIO", prompt_txt)
        self.assertNotIn('"create a project")', prompt_txt)

    def test_six_agent_contract_and_concurrent_multi_project_green_pulse_and_red_dot(self):
        import projects

        gate = threading.Event()
        both_started = threading.Barrier(3, timeout=10)

        def fake_transport(url, payload, headers, timeout=60):
            sys_msg = payload["messages"][0]["content"]
            if "Agent 1 — PLANNER" in sys_msg:
                try:
                    both_started.wait(timeout=3)
                except Exception:
                    pass
                gate.wait(timeout=5)
                content = (
                    "# Architecture Plan\nModern PWA App.\n===TEAM_CONTRACT===\n"
                    '{"app_type":"web_pwa","entry_point":"index.html",'
                    '"required_files":["index.html","app.js"],'
                    '"core_features":["Add task","Persist state"]}'
                )
            elif "Agent 2 — CODER" in sys_msg:
                content = json.dumps({
                    "files": [
                        {"path": "index.html", "content": "<!doctype html><script src='app.js'></script><h1>App</h1>"},
                        {"path": "app.js", "content": "console.log('ready');"},
                    ]
                })
            elif "Agent 3 — BUILDER" in sys_msg:
                content = json.dumps({"commands": [], "notes": "Syntax & links verified."})
            elif "Agent 4 — REVIEWER" in sys_msg:
                content = "APPROVED\nAll contract files and features verified."
            else:
                content = "# Summary\nReady to launch."
            return {"choices": [{"message": {"content": content}}]}

        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "projects.json"
            ws_a = Path(td) / "AppAlpha"
            ws_b = Path(td) / "AppBeta"
            saved = projects.save_projects(
                [
                    {"id": "alpha-1", "title": "Alpha App", "intro": "Task PWA", "workspace": str(ws_a)},
                    {"id": "beta-2", "title": "Beta App", "intro": "Notes PWA", "workspace": str(ws_b)},
                ],
                path=pfile,
            )

            # Initially BOTH projects are stopped -> RED DOT
            st0 = {s["id"]: s for s in projects.get_all_project_statuses(path=pfile)}
            self.assertFalse(st0["alpha-1"]["is_running"])
            self.assertEqual(st0["alpha-1"]["indicator"], "red_dot")
            self.assertEqual(st0["beta-2"]["indicator"], "red_dot")

            # Launch BOTH 6-Agent builds simultaneously!
            projects.start_project_build(saved[0], path=pfile, transport=fake_transport, wait=False)
            projects.start_project_build(saved[1], path=pfile, transport=fake_transport, wait=False)

            both_started.wait(timeout=5)
            st_live = {s["id"]: s for s in projects.get_all_project_statuses(path=pfile)}
            self.assertTrue(st_live["alpha-1"]["is_running"])
            self.assertTrue(st_live["beta-2"]["is_running"])
            self.assertEqual(st_live["alpha-1"]["indicator"], "green_pulse")
            self.assertEqual(st_live["beta-2"]["indicator"], "green_pulse")
            self.assertIn("1/9", st_live["alpha-1"]["active_agent"])
            self.assertIn(str(ws_a), st_live["alpha-1"]["where_located"])

            # Release gate so all 6 agents finish both projects
            gate.set()
            deadline = time.time() + 8.0
            while time.time() < deadline:
                st_done = {s["id"]: s for s in projects.get_all_project_statuses(path=pfile)}
                if not st_done["alpha-1"]["is_running"] and not st_done["beta-2"]["is_running"]:
                    break
                time.sleep(0.1)

            st_final = {s["id"]: s for s in projects.get_all_project_statuses(path=pfile)}
            self.assertEqual(st_final["alpha-1"]["indicator"], "red_dot")
            self.assertEqual(st_final["beta-2"]["indicator"], "red_dot")
            self.assertTrue((ws_a / "index.html").is_file())
            self.assertTrue((ws_b / "index.html").is_file())
            self.assertIn("Last ran:", st_final["alpha-1"]["when_ran"])


if __name__ == "__main__":
    unittest.main()
