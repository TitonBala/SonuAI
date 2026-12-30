"""A5 tests — v11.4 field report (2026-12-08, Titon):

  * Python-CFFI dialog: 'SonuAILive' object has no attribute '_barge_until'
    → class-level defaults + hardened mic callback (never raises)
  * Agent ON / MUTE / OFF — the user can power the live agent down and
    wake it again (OFF closes the session; run() parks; ON reconnects)
  * Companion card: trimmed avatar text, agent chips, REAL-level voice
    wave (alive only when voice actually flows)
  * Projects: 900×600 manager, add-project form (title / intro /
    reference files / workspace), OpenRouter primary + FreeLLMAPI
    optional — project work ONLY
"""
import ast
import json
import sys
import threading
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main as mainmod
import projects as projmod
import providers as provmod

UI_SRC = (ROOT / "ui.py").read_text(encoding="utf-8")
MAIN_SRC = (ROOT / "main.py").read_text(encoding="utf-8")


def _ui_prov_refs():
    """Every PROJECT_PROVIDERS mention in ui.py (all go through mod.*)."""
    refs = []
    idx = 0
    while True:
        idx = UI_SRC.find("PROJECT_PROVIDERS", idx)
        if idx < 0:
            break
        refs.append(UI_SRC[max(0, idx - 4):idx + 20])
        idx += 1
    return refs


class _FakeUI:
    """Minimal UI surface for SonuAILive logic tests."""

    def __init__(self):
        self.muted = False
        self.silent_mode = False
        self.state = None
        self._state = "INITIALISING"
        self.power = True
        self.logs = []
        self._lvl = (None, None)

    def set_agent_power(self, on):
        self.power = bool(on)

    def set_state(self, state):
        self.state = state

    def write_log(self, msg):
        self.logs.append(msg)

    def set_audio_levels(self, mic=None, out=None):
        self._lvl = (mic, out)

    def set_connection(self, value):
        self.conn = value


def _bare_live(**attrs):
    """SonuAILive without __init__ — simulates the callback racing init."""
    obj = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
    obj.ui = _FakeUI()
    obj._is_speaking = False
    obj._speaking_lock = threading.Lock()
    obj._phase_lock = threading.Lock()
    obj._phase = 0
    obj.audio_in_queue = None
    for k, v in attrs.items():
        setattr(obj, k, v)
    return obj


class BargeAttrSafetyTest(unittest.TestCase):
    """The repeating Python-CFFI dialog — root cause and hardening."""

    def test_class_level_defaults_exist(self):
        self.assertEqual(mainmod.SonuAILive._barge_until, 0.0)
        self.assertEqual(mainmod.SonuAILive._barge_block_until, 0.0)
        self.assertEqual(mainmod.SonuAILive._echo_floor, 0.0)
        self.assertEqual(mainmod.SonuAILive._barge_hot, 0)
        self.assertIs(mainmod.SonuAILive._agent_off, False)

    def test_attr_available_before_init(self):
        obj = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
        self.assertEqual(obj._barge_until, 0.0)
        self.assertEqual(obj._barge_block_until, 0.0)
        self.assertEqual(obj._echo_floor, 0.0)
        self.assertEqual(obj._barge_hot, 0)

    def test_listen_audio_has_no_bare_barge_read(self):
        start = MAIN_SRC.index("async def _listen_audio")
        end = MAIN_SRC.index("def _open_mic_stream")
        body = MAIN_SRC[start:end]
        self.assertNotIn("self._barge_until", body,
                         "callback must read _barge_until via getattr only")
        self.assertIn('getattr(self, "_barge_until", 0.0)', body)

    def test_callback_wrapped_in_try_except(self):
        start = MAIN_SRC.index("def callback(indata, frames, time_info, "
                               "status):")
        end = MAIN_SRC.index("def _open_mic_stream")
        body = MAIN_SRC[start:end]
        self.assertIn("except Exception:", body)
        self.assertIn("bytes(len(indata))", body)

    def test_block_rms(self):
        zeros = bytes(4096)
        self.assertEqual(mainmod._block_rms(zeros), 0.0)
        self.assertGreaterEqual(mainmod._block_rms(b"\x00\xff" * 512), 0.0)
        self.assertEqual(mainmod._block_rms(b""), 0.0)


class AgentPowerTest(unittest.TestCase):
    """ON / MUTE / OFF — the agent must be powerable, not always-open."""

    def test_methods_exist(self):
        for name in ("agent_on", "agent_off", "_on_agent_control",
                     "_graceful_close_session", "_close_session_now",
                     "_block_rms"):
            self.assertTrue(
                any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and n.name == name
                    for n in ast.walk(ast.parse(MAIN_SRC))),
                f"main.py lost {name}")

    def test_run_loop_parks_when_off(self):
        run_start = MAIN_SRC.index("async def run(self):")
        connect = MAIN_SRC.index("[SONUAI] 🔌 Connecting...")
        body = MAIN_SRC[run_start:connect]
        self.assertIn('getattr(self, "_agent_off", False)', body)
        self.assertIn("self.ui.set_state(\"OFF\")", body)

    def test_user_stop_is_not_a_failure(self):
        teardown = MAIN_SRC[MAIN_SRC.index("if _exc is not None and "
                                           "_looks_like_close"):]
        self.assertIn('if getattr(self, "_agent_off", False):', teardown)

    def test_agent_off_state_flow(self):
        obj = _bare_live()
        obj.agent_off()
        self.assertIs(obj._agent_off, True)
        self.assertEqual(obj.agent_state, "off")
        self.assertEqual(obj.ui.state, "OFF")
        self.assertTrue(any("Agent OFF" in m for m in obj.ui.logs))

    def test_agent_on_clears_flag(self):
        obj = _bare_live()
        obj.agent_off()
        obj.agent_on()
        self.assertIs(obj._agent_off, False)
        self.assertEqual(obj.agent_state, "on")
        self.assertEqual(obj.ui.state, "THINKING")

    def test_agent_control_mapping(self):
        obj = _bare_live()
        obj._on_agent_control("off")
        self.assertIs(obj._agent_off, True)
        obj._on_agent_control("on")
        self.assertIs(obj._agent_off, False)
        obj._on_agent_control("mute")
        self.assertEqual(obj.agent_state, "mute")
        obj.agent_off()
        obj._on_agent_control("mute")     # mute is a no-op while OFF
        self.assertEqual(obj.agent_state, "off")

    def test_off_callback_sends_silence(self):
        obj = _bare_live()
        obj._agent_off = True
        # the mic callback checks the flag before anything else — source
        body = MAIN_SRC[MAIN_SRC.index("def callback(indata, frames, "
                                       "time_info, status):"):
                        MAIN_SRC.index("def _open_mic_stream")]
        self.assertIn('getattr(self, "_agent_off", False)', body)


class UiAgentPowerTest(unittest.TestCase):
    """PC AGENT chip = master switch; OFF shades avatar + blocks input."""

    def test_no_canvas_chips(self):
        for gone in ('"agent_on"', '"agent_mute"', '"agent_off"',
                     "_on_agent_chip"):
            self.assertNotIn(gone, UI_SRC,
                             "old voice-panel chips must be removed")

    def test_pc_agent_chip_is_master_switch(self):
        self.assertIn("self._agent_chip", UI_SRC)
        self.assertIn("PC AGENT ON", UI_SRC)
        self.assertIn("AGENT OFF", UI_SRC)
        body = UI_SRC[UI_SRC.index("def _toggle_agent_chip"):UI_SRC.index(
            "def _build_topbar_controls")]
        self.assertIn('self.on_agent_control("off")', body)
        self.assertIn('self.on_agent_control("on")', body)

    def test_set_agent_power_exists_and_wired(self):
        self.assertIn("def set_agent_power(self, on: bool):", UI_SRC)
        self.assertIn("self.ui.set_agent_power(True)", MAIN_SRC)
        self.assertIn("self.ui.set_agent_power(False)", MAIN_SRC)

    def test_off_shades_avatar_and_blocks_input(self):
        self.assertIn("_off_shade", UI_SRC)
        self.assertIn("AGENT OFF", UI_SRC)
        self.assertIn('state="disabled"', UI_SRC)
        body = UI_SRC[UI_SRC.index("def _on_input_submit"):]
        self.assertIn("press PC AGENT ON first", body)

    def test_api_metrics_live(self):
        self.assertIn("def add_api_stats(self", UI_SRC)
        self.assertIn("def _api_metrics(self", UI_SRC)
        self.assertIn("get_stats", UI_SRC)
        self.assertIn("add_api_stats(calls=1)", MAIN_SRC)
        self.assertIn("def get_stats()", (ROOT / "providers.py")
                      .read_text(encoding="utf-8"))

    def test_local_time_12h(self):
        self.assertIn('time.strftime("%I:%M %p")', UI_SRC)
        self.assertNotIn('time.strftime("%H:%M")', UI_SRC)

    def test_window_title_clean(self):
        # v1.5.1: root identity (title + dark bar + brand icon) flows
        # through _apply_window_identity().
        self.assertIn('_apply_window_identity(self.root, "Sonu AI Agent")', UI_SRC)

    def test_wave_premium_bars(self):
        start = UI_SRC.index("voice wave: REAL audio levels")
        body = UI_SRC[start:start + 2200]
        self.assertIn("_lvl_mic", body)
        self.assertIn("voice_on", body)
        # v1.5.2: the wave is USER-MIC only — the agent's voice animates
        # the avatar instead (user directive), never this wave.
        self.assertNotIn("_lvl_out", body)
        anim = UI_SRC[max(0, UI_SRC.index("target_scale = random.uniform(1.05") - 300):
                      UI_SRC.index("target_scale = random.uniform(1.05") + 200]
        self.assertIn("_lvl_out", anim)
        self.assertIn("target = 1.2", body)
        self.assertIn('capstyle="round"', body)
        self.assertIn("math.pi * i / (N - 1)", body)
        self.assertIn("width=4", body)


class BargeAdaptiveTest(unittest.TestCase):
    """Deep barge-in pass (v11.5): quiet mics must trigger too."""

    def test_quiet_mic_triggers_with_adaptive_noise(self):
        import struct
        app = mainmod.SonuAILive.__new__(mainmod.SonuAILive)
        app.ui = type("UI", (), {"muted": False, "silent_mode": False,
                                 "write_log": lambda s, t: None})()
        app._is_speaking = True
        app._echo_floor = 100.0
        app._mic_noise = 50.0
        app._barge_hot = 0
        app._trigger_barge_in = lambda: setattr(
            app, "_barge_fired", getattr(app, "_barge_fired", 0) + 1)
        block = struct.pack("<2048h", *([450] * 2048))   # quiet mic speech
        # old fixed floor (600) never triggered here; adaptive (400) must
        for _ in range(mainmod.BARGE_HOT_N + 4):
            app._barge_check(block)
        self.assertGreaterEqual(getattr(app, "_barge_fired", 0), 1,
                                "quiet mic still deaf — adaptive floor broke")

    def test_window_extends_while_user_talks(self):
        self.assertIn("BARGE_EXT_FACTOR", MAIN_SRC)
        self.assertIn("setattr(self, \"_barge_until\",\n                                    now + (BARGE_WINDOW_S", MAIN_SRC)

    def test_noise_calibration_present(self):
        self.assertIn("_mic_noise", MAIN_SRC)
        self.assertIn("BARGE_NOISE_MULT", MAIN_SRC)

    def test_scheduler_monitor_outlive_session(self):
        self.assertIn("sched_task = asyncio.create_task("
                      "self._scheduler_loop())", MAIN_SRC)
        self.assertNotIn("self._scheduler_loop(),", MAIN_SRC)
        self.assertNotIn("self._monitor_loop(),", MAIN_SRC)


class ProjectsStoreTest(unittest.TestCase):
    """config/projects.json store roundtrip + validation."""

    def setUp(self):
        import tempfile
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "projects.json"

    def test_empty_store(self):
        self.assertEqual(projmod.load_projects(self.path), [])

    def test_frozen_base_dir_beside_exe(self):
        """In the frozen exe __file__ is the temp _MEIPASS dir — the store
        must anchor on sys.executable so projects.json persists."""
        saved = getattr(projmod.sys, "frozen", None)
        saved_exec = projmod.sys.executable
        projmod.sys.frozen = True
        projmod.sys.executable = "C:/SonuAI/SonuAI/SonuAI.exe"
        try:
            base = projmod.get_base_dir()
            self.assertTrue(str(base).replace("\\", "/").endswith(
                "C:/SonuAI/SonuAI"), f"bad frozen base: {base}")
        finally:
            if saved is None:
                try:
                    del projmod.sys.frozen
                except Exception:
                    pass
            else:
                projmod.sys.frozen = saved
            projmod.sys.executable = saved_exec

    def test_upsert_roundtrip(self):
        items = projmod.upsert_project({
            "title": "Portfolio Site", "intro": "HTML+CSS portfolio",
            "files": ["/docs/brief.md"],
            "workspace": "D:\\Sonu Projects\\Portfolio",
            "provider": "openrouter", "api_key": "sk-or-1",
        }, self.path)
        self.assertEqual(len(items), 1)
        rec = items[0]
        self.assertEqual(rec["title"], "Portfolio Site")
        self.assertEqual(rec["provider"], "openrouter")
        self.assertEqual(rec["runs"], 0)
        again = projmod.load_projects(self.path)
        self.assertEqual(again[0]["id"], rec["id"])

    def test_update_same_id(self):
        items = projmod.upsert_project({"title": "A", "workspace": "w"},
                                       self.path)
        pid = items[0]["id"]
        items = projmod.upsert_project({"id": pid, "title": "A2",
                                        "workspace": "w2"}, self.path)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "A2")

    def test_invalid_provider_defaults_openrouter(self):
        rec = projmod.normalize_project({"title": "X",
                                         "provider": "chatgpt"})
        self.assertEqual(rec["provider"], "openrouter")

    def test_delete_project(self):
        items = projmod.upsert_project({"title": "A"}, self.path)
        pid = items[0]["id"]
        projmod.upsert_project({"title": "B"}, self.path)
        items = projmod.delete_project(pid, self.path)
        self.assertEqual([x["title"] for x in items], ["B"])

    def test_traversal_file_guard(self):
        import tempfile
        ws = Path(tempfile.mkdtemp())
        runner = projmod.ProjectRunner(
            {"title": "T", "workspace": str(ws)},
            log=lambda m: None, transport=lambda *a, **k: {})
        n = runner._write_files([
            {"path": "../evil.txt", "content": "x"},
            {"path": str(ws / "abs.txt"), "content": "x"},
            {"path": "src/ok.txt", "content": "hello"},
        ])
        self.assertEqual(n, 1)
        self.assertTrue((ws / "src" / "ok.txt").exists())
        self.assertFalse((ws.parent / "evil.txt").exists())


class ProjectRunnerTest(unittest.TestCase):
    """Five-agent serial team against a fake transport."""

    def _fake_transport(self, calls):
        def transport(url, payload, headers, timeout=None):
            calls.append((url, payload["model"]))
            sys_msg = payload["messages"][0]["content"]
            if "PLANNER" in sys_msg:
                return {"choices": [{"message": {"content":
                        "# Plan\n1. module"}}]}
            if "CODER" in sys_msg:
                return {"choices": [{"message": {"content": json.dumps(
                    {"files": [{"path": "index.html",
                                "content": "<!doctype html><title>Demo</title><h1>Demo tiny app</h1>"}]})}}]}
            if "REVIEWER" in sys_msg:
                return {"choices": [{"message": {"content": "APPROVED"}}]}
            if "FIXER" in sys_msg:
                return {"choices": [{"message": {"content": json.dumps(
                    {"files": []})}}]}
            return {"choices": [{"message": {"content":
                    "# Summary\nDone."}}]}
        return transport

    def test_serial_run_writes_outputs(self):
        import tempfile
        calls = []
        ws = Path(tempfile.mkdtemp())
        logs = []
        runner = projmod.ProjectRunner(
            {"title": "Demo", "intro": "tiny app",
             "workspace": str(ws), "provider": "openrouter",
             "api_key": "k", "model": "openrouter/auto"},
            log=logs.append, transport=self._fake_transport(calls))
        res = runner.run()
        self.assertTrue(res["ok"])
        stages = [s["stage"] for s in res["steps"]]
        self.assertEqual(stages, ["planner", "coder", "reviewer",
                                  "fixer", "reporter", "contract_acceptance"])
        self.assertEqual(res["files_written"], 1)
        self.assertTrue((ws / "sonuai_plan.md").exists())
        self.assertTrue((ws / "sonuai_review.md").exists())
        self.assertTrue((ws / "sonuai_summary.md").exists())
        self.assertTrue((ws / "index.html").exists())
        self.assertIn("🤖 [planner] thinking…", logs[0])
        self.assertTrue(calls and all("chat/completions" in u
                                      for u, _ in calls))
        auth = True

    def test_parse_files_json_tolerant(self):
        self.assertEqual(projmod.parse_files_json(
            'noise {"files":[{"path":"a.py","content":"x"}]} tail'),
            [{"path": "a.py", "content": "x"}])
        self.assertEqual(projmod.parse_files_json("no json here"), [])
        self.assertEqual(projmod.parse_files_json('{"files": "bad"}'), [])

    def test_provider_defaults(self):
        runner = projmod.ProjectRunner({"title": "T",
                                        "workspace": "w",
                                        "provider": "freellmapi"},
                                       log=lambda m: None,
                                       transport=lambda *a, **k: {})
        self.assertEqual(runner.base_url,
                         "http://127.0.0.1:31415/v1")
        self.assertEqual(runner.model, "auto")


class ProjectBestConfigTest(unittest.TestCase):
    """v11.5 five-agent team: reference content, approve-skip, retry."""

    def test_reference_content_injection(self):
        src = (ROOT / "projects.py").read_text(encoding="utf-8")
        self.assertIn("def _read_reference", src)
        self.assertIn("REF_MAX_PER_FILE", src)
        self.assertIn("REFERENCE CONTENT:", src)
        self.assertIn(".pdf", src)

    def test_fixer_skip_requires_structured_reviewer_and_builder_evidence(self):
        from core.studio.review_evidence import parse_review_report
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "sonuai_build_check.md").write_text(
                "Syntax and contract checks passed.\n", encoding="utf-8"
            )
            common = {
                "workspace": ws,
                "known_paths": ["index.html"],
                "require_builder_evidence": True,
                "builder_report": "Syntax and contract checks passed.",
            }
            # A bare APPROVED string is not evidence in the production parser.
            bare = parse_review_report("APPROVED", **common)
            self.assertEqual(bare["status"], "review_needed")

            structured = json.dumps({
                "status": "pass",
                "findings": [],
                "evidence_refs": ["sonuai_build_check.md"],
            })
            verified = parse_review_report(structured, **common)
            self.assertEqual(verified["status"], "pass")
            self.assertIn("sonuai_build_check.md", verified["evidence_refs"])

        src = (ROOT / "projects.py").read_text(encoding="utf-8")
        self.assertIn("parse_review_report", src)
        self.assertIn("Fixer skipped", src)

    def test_retry_and_big_code_budget(self):
        src = (ROOT / "projects.py").read_text(encoding="utf-8")
        self.assertIn("retrying in 2s", src)
        self.assertIn("8192 if stage in (\"coder\", \"fixer\")", src)

    def test_provider_from_settings_config(self):
        src = (ROOT / "projects.py").read_text(encoding="utf-8")
        self.assertIn("project_api_key", src)
        self.assertIn("project_base_url", src)
        self.assertIn("project_model", src)


class ProviderScopeTest(unittest.TestCase):
    """OpenRouter / FreeLLMAPI must NEVER leak into chat/live routing."""

    def test_chat_catalogs_untouched(self):
        joined = " ".join(provmod.GROQ_MODELS) + " " + \
            " ".join(provmod.GEMINI_TEXT_MODELS)
        self.assertNotIn("openrouter", joined.lower())
        self.assertNotIn("freellm", joined.lower())

    def test_project_providers_only_in_projects(self):
        self.assertIn("openrouter", projmod.PROJECT_PROVIDERS)
        self.assertIn("freellmapi", projmod.PROJECT_PROVIDERS)
        # ui.py may only reach them through the projects module (mod.*)
        self.assertNotIn("from projects import PROJECT_PROVIDERS", UI_SRC)
        self.assertTrue(all("mod.PROJECT_PROVIDERS" in s
                            for s in _ui_prov_refs()))
        psrc = (ROOT / "providers.py").read_text(encoding="utf-8")
        self.assertNotIn("freellmapi", psrc.lower())
        self.assertNotIn("openrouter", psrc.lower())

    def test_freellmapi_is_local_proxy(self):
        meta = projmod.PROJECT_PROVIDERS["freellmapi"]
        self.assertTrue(meta["base_url"].startswith("http://127.0.0.1"))
        self.assertIn("/v1", meta["base_url"])


class ProjectsWindowTest(unittest.TestCase):
    """900×600 manager + add-project form + provider config."""

    def test_window_geometry(self):
        self.assertIn('win.geometry("900x600")', UI_SRC)

    def test_add_project_button(self):
        self.assertIn("NEW PROJECT", UI_SRC)

    def test_form_fields_present(self):
        for token in ("1. PROJECT TITLE", "2. PROJECT INTRODUCTION",
                      "3. PROJECT REFERENCE FILES", "4. PROJECT WORKSPACE",
                      "SAVE PROJECT"):
            self.assertIn(token, UI_SRC)

    def test_provider_config_in_settings_not_form(self):
        # v11.5: API config lives in Settings → Project AI provider
        self.assertIn("Project AI provider", UI_SRC)
        self.assertIn("Save project provider", UI_SRC)
        self.assertIn("OpenRouter (primary)", UI_SRC)
        self.assertNotIn("PROJECT AI PROVIDER", UI_SRC)
        self.assertIn("configured in Settings", UI_SRC)

    def test_placeholders_and_optional_fields(self):
        self.assertIn("_ph_ws", UI_SRC)
        self.assertIn("e.g. Sonu Portfolio Website", UI_SRC)
        self.assertIn("PDF \u00b7 image \u00b7", UI_SRC)

    def test_runner_wired_to_window(self):
        self.assertIn("mod.ProjectRunner", UI_SRC)
        self.assertIn("mod.upsert_project", UI_SRC)
        self.assertIn("mod.delete_project", UI_SRC)


if __name__ == "__main__":
    unittest.main(verbosity=1)
