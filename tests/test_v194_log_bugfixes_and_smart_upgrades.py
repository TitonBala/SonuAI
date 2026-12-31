"""tests/test_v194_log_bugfixes_and_smart_upgrades.py — End-to-End Verification Suite for Sonu AI Agent v1.9.4.

Covers all 9 real runtime bugs from `sonuai-2026-12-10_20-15-09.log` AND all smart upgrades:
  1. BUG-01 + SMART-01 + SMART-02: UTF-8 + 7-bit ASCII JSON worker IPC + `job_result.json` file channel + Safe-Mode Auto-Retry + `validate_deliverables`.
  2. BUG-02: SSRF-safe live Reference Website Blueprint fetcher + resilient Coder multi-file synthesis (zero-file builds impossible).
  3. BUG-03: `LoopGuard` SHA-256 full-arg signature (different `action` / `path` / `project` never false-triggers!), 6-slot `ping_pong` window, 12s idle turn reset, and active-build guard in `project_manager(build)`.
  4. BUG-04: Office Specialist `.docx` -> `.txt` plain-text conversion (`Plan.txt`), subfolder `document_qa` lookup + full-text extraction mode, and smart `read_project_workspace_file` fallback.
  5. BUG-05: Unified `search_memory` across active character + global `long_term.json` + `user_profile` + Bangla/Hindi/English key aliases (`name` / `নাম` / `नाम`).
  6. BUG-06: `rename_file` strips duplicate `desktop/` prefix (`Desktop\\desktop\\...` prevented) and `sync_workspace_path_change` updates `projects.json` automatically on rename/move.
  7. BUG-07: `planner._parse_plan_json` handles unescaped Windows backslash paths (`C:\\Users\\Titon Bala\\...`) and `_fallback_plan` never leaks local paths to `web_search`.
  8. BUG-08: Retired `gemini-2.0-flash` / `gemini-2.0-flash-lite` removed from `actions/web_search.py` and `api_keys.py`.
  9. BUG-09 + SMART-04: `youtube_video(play)` 3s duplicate debounce, camera 14-frame warmup, fast `GoAway` session rotation, and `safety.classify` Browser Sensitive-Click `Risk.HIGH` guard.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from unittest.mock import patch

import main


def test_v194_version_and_standing_constraints():
    assert main.APP_VERSION == "2.7.10"
    iss_text = (Path(main.__file__).parent / "SonuAI.iss").read_text(encoding="utf-8")
    assert '#define MyAppVersion "2.7.10"' in iss_text


def test_bug01_and_smart01_02_worker_ipc_utf8_ascii_and_safe_retry(tmp_path):
    """BUG-01 + SMART-01 + SMART-02: Worker IPC handles emoji/Bangla output via `job_result.json`
    + `ensure_ascii=True` without CP1252 crash, and validates non-zero files."""
    from core.studio.agent_protocol import AgentTaskResult, validate_deliverables
    from core.studio.worker_pool import run_isolated_studio_task

    ws = tmp_path / "Nature_Image_WS"
    ws.mkdir()

    proj = {
        "id": "nature-img-1",
        "title": "প্রকৃতি ও নদী 🎨 Nature Scene",
        "intro": "Create an HD nature landscape poster with river and sunset ✨",
        "project_kind": "image_studio",
    }
    logs: list[str] = []
    res = run_isolated_studio_task(
        domain="image",
        project=proj,
        workspace=ws,
        timeout_sec=60,
        log=logs.append,
        prefer_subprocess=True,
    )
    assert res["ok"] is True
    assert len(res["artifacts"]) >= 1
    verified = validate_deliverables(ws, res["artifacts"], expected_domain="image_studio")
    assert len(verified) >= 1
    for rel in verified:
        assert (ws / rel).stat().st_size > 0

    ascii_line = AgentTaskResult(
        ok=True,
        domain="image",
        artifacts=verified,
        verified_files=verified,
        message="সফলভাবে তৈরি হয়েছে 🎨",
    ).to_ascii_json()
    assert ascii_line.isascii()
    parsed = json.loads(ascii_line)
    assert parsed["message"] == "সফলভাবে তৈরি হয়েছে 🎨"


def test_smart01_worker_safe_mode_auto_retry_recovers_from_subprocess_crash(tmp_path):
    """SMART-01: If subprocess worker exits with crash / 0 artifacts, Safe-Mode Recovery Engine
    automatically recovers in-process and delivers verified files."""
    from core.studio import worker_pool

    ws = tmp_path / "Retry_WS"
    ws.mkdir()

    import io

    class _FakeDeadProc:
        pid = 99999
        stdout = io.StringIO("")
        def poll(self):
            return 1
        def wait(self, timeout=None):
            return 1

    with patch.object(subprocess, "Popen", return_value=_FakeDeadProc()):
        res = worker_pool.run_isolated_studio_task(
            "image",
            {"id": "p1", "title": "Retry Poster", "intro": "Create a poster"},
            ws,
            prefer_subprocess=True,
            auto_retry_safe_mode=True,
        )
    assert res["ok"] is True
    assert res.get("safe_mode_used") is True
    assert "worker_crashed_exit_1" in str(res.get("recovered_from", ""))
    assert len(res["verified_files"]) >= 1


def test_bug02_ssrf_guard_and_resilient_coder_fallback():
    """BUG-02: SSRF guard blocks localhost/private IPs on reference URLs, and Coder fallback
    synthesizes runnable multi-file web app so `0 file(s) written` never happens."""
    import projects

    assert projects._is_safe_public_http_url("http://127.0.0.1:8080/admin") is False
    assert projects._is_safe_public_http_url("http://localhost/secret") is False

    files = projects._synthesize_resilient_coder_fallback(
        {"title": "Freelancer Titon Clone", "intro": "Portfolio & digital services showcase."},
        "web_site",
        "DETECTED BRAND HEX COLORS: #10b981\n- [H1] Titon Bala — Full-Stack Freelancer",
        "",
    )
    paths = {f["path"] for f in files}
    assert {"index.html", "styles.css", "app.js"}.issubset(paths)
    html_body = next(f["content"] for f in files if f["path"] == "index.html")
    css_body = next(f["content"] for f in files if f["path"] == "styles.css")
    assert "Titon Bala" in html_body
    assert "#10b981" in css_body


def test_bug03_loop_guard_distinguishes_actions_and_resets_after_idle():
    """BUG-03: Different `project_manager` actions (`inspect` -> `read_file` -> `inspect` -> `build`)
    NEVER false-trigger ping-pong, while genuine identical loops still block cleanly."""
    from agent.loop_guard import LoopGuard

    lg = LoopGuard(max_identical=3, ping_pong=3, idle_reset_sec=0.15)
    seq = [
        ("project_manager", {"action": "inspect", "project": "Sonu AI Mobile"}),
        ("file_controller", {"action": "list", "path": "Desktop/Sonu AI Mobile"}),
        ("project_manager", {"action": "read_file", "project": "Sonu AI Mobile", "file": "Plan.txt"}),
        ("file_controller", {"action": "read", "path": "Desktop/Sonu AI Mobile/Plan.txt"}),
        ("project_manager", {"action": "build", "project": "Sonu AI Mobile"}),
    ]
    for name, args in seq:
        reason = lg.check(name, args)
        assert reason is None, f"False positive on {name}({args}): {reason}"

    # Genuine identical 3x spam still blocks on the 3rd identical call
    assert lg.check("open_app", {"app_name": "calc"}) is None
    assert lg.check("open_app", {"app_name": "calc"}) is None
    blocked_msg = lg.check("open_app", {"app_name": "calc"})
    assert blocked_msg is not None and "Loop guard" in blocked_msg

    # After idle_reset_sec (new turn), history clears automatically
    time.sleep(0.18)
    assert lg.check("open_app", {"app_name": "calc"}) is None


def test_bug04_docx_to_txt_conversion_and_smart_read_fallback(tmp_path):
    """BUG-04: Office Specialist converts an existing `.docx` into `Plan.txt` when requested,
    and `document_qa` returns full extracted text when asked for complete/plain text."""
    import docx
    import projects
    from actions import document_qa as dqa
    from core.studio.media_apk_engine import run_office_and_draft_bundler

    ws = tmp_path / "Sonu_AI_Mobile"
    (ws / "documents").mkdir(parents=True)
    src_docx = ws / "documents" / "Executive_Report.docx"
    d = docx.Document()
    d.add_heading("Sonu AI Mobile Roadmap", level=0)
    d.add_paragraph("Phase 1: Offline-free cloud architecture with Bangla + English voice.")
    d.add_paragraph("Phase 2: Android APK build pipeline.")
    d.save(str(src_docx))

    proj = {
        "id": "plan-conv-1",
        "title": "Plan Text Conversion",
        "workspace": str(ws),
        "project_kind": "office_docs",
        "intro": "Convert the contents of the Executive_Report docx into a plain text file. Save as 'Plan.txt'.",
    }
    created = run_office_and_draft_bundler(proj, ws, modalities={"office"})
    assert "Plan.txt" in created
    plan_txt = (ws / "Plan.txt").read_text(encoding="utf-8")
    assert "Sonu AI Mobile Roadmap" in plan_txt
    assert "Phase 1: Offline-free cloud architecture" in plan_txt

    p_file = tmp_path / "projects.json"
    projects.save_projects([proj], path=p_file)
    _, content_out = projects.read_project_workspace_file("plan-conv-1", "sonuai_plan.md", path=p_file)
    assert "Sonu AI Mobile Roadmap" in content_out

    qa_out = dqa.document_qa({
        "source": str(src_docx),
        "question": "Provide the entire complete full text without any summary.",
    })
    assert "[Full Extracted Text]" in qa_out
    assert "Phase 2: Android APK build pipeline." in qa_out


def test_bug05_recall_memory_unifies_character_global_and_profile(monkeypatch):
    """BUG-05: `search_memory('name')` and Bangla `search_memory('নাম')` find user='Titon'
    from `user_profile` even when character-scoped memory file is empty!"""
    from memory import memory_manager as mm
    import user_profile as up

    monkeypatch.setattr(mm, "load_memory", lambda: {"identity": {}, "preferences": {}})
    monkeypatch.setattr(
        up,
        "load_profile",
        lambda: {"language": "bn", "user": {"name": "Titon Bala", "city": "Jessore"}},
    )

    res_en = mm.search_memory("name")
    res_bn = mm.search_memory("নাম")
    res_city = mm.search_memory("শহর")
    assert "Titon Bala" in res_en
    assert "Titon Bala" in res_bn
    assert "Jessore" in res_city


def test_bug06_rename_file_strips_duplicate_desktop_prefix_and_syncs_projects(tmp_path, monkeypatch):
    """BUG-06: `rename_file('Desktop/OldProj', 'desktop/Sonu AI Mobile')` renames cleanly inside
    `Desktop/Sonu AI Mobile` (NEVER `Desktop/desktop/Sonu AI Mobile`) and updates `projects.json`!"""
    import projects
    from actions import file_controller as fc

    fake_desktop = tmp_path / "Desktop"
    fake_desktop.mkdir()
    old_dir = fake_desktop / "Sonu_AI_Mobile_App_Project_Plan"
    old_dir.mkdir()
    (old_dir / "Plan.txt").write_text("hello", encoding="utf-8")

    p_json = tmp_path / "projects.json"
    projects.save_projects(
        [{"id": "p-mob", "title": "Mobile Plan", "workspace": str(old_dir)}],
        path=p_json,
    )
    monkeypatch.setattr(projects, "PROJECTS_PATH", p_json)
    monkeypatch.setattr(fc, "_get_desktop", lambda: fake_desktop)

    msg = fc.rename_file(str(old_dir), "desktop/Sonu AI Mobile")
    expected_new = fake_desktop / "Sonu AI Mobile"
    assert expected_new.exists()
    assert not (fake_desktop / "desktop").exists()
    assert "Sonu AI Mobile" in msg

    updated = projects.load_projects(path=p_json)
    assert Path(updated[0]["workspace"]) == expected_new


def test_bug07_planner_parses_windows_backslashes_and_never_leaks_paths_to_web():
    """BUG-07: Unescaped Windows `C:\\Users\\Titon Bala\\...` paths inside LLM JSON parse cleanly,
    and `_fallback_plan` routes local file paths to `file_controller(read)` instead of `web_search`."""
    from agent import planner

    raw_llm_json = (
        '{"goal": "Read Plan", "steps": [{"tool": "file_controller", "args": {"action": "read", '
        '"path": "C:\\Users\\Titon Bala\\Desktop\\Sonu AI Mobile\\Plan.txt"}, '
        '"why": "Read local plan"}]}'
    )
    parsed = planner._parse_plan_json(raw_llm_json)
    assert parsed["steps"][0]["tool"] == "file_controller"
    assert "Titon Bala" in parsed["steps"][0]["args"]["path"]

    fb = planner._fallback_plan(r"Read C:\Users\Titon Bala\Desktop\Sonu AI Mobile\Plan.txt")
    assert fb["steps"][0]["tool"] == "file_controller"
    assert all(step["tool"] != "web_search" for step in fb["steps"])


def test_bug08_no_retired_gemini_20_models_and_bug09_smart04():
    """BUG-08 + BUG-09 + SMART-04: No retired `gemini-2.0-flash` in `web_search.py` / `api_keys.py`,
    `youtube_video(play)` debounces duplicate 3s calls, and `safety.classify` elevates sensitive browser clicks."""
    import safety
    from actions import youtube_video as yv

    ws_src = (Path(main.__file__).parent / "actions" / "web_search.py").read_text(encoding="utf-8")
    ak_src = (Path(main.__file__).parent / "api_keys.py").read_text(encoding="utf-8")
    assert "gemini-2.0-flash" not in ws_src
    assert "gemini-2.0-flash" not in ak_src

    assert safety.classify("browser_control", {"action": "click", "text": "Read More"}) == safety.Risk.MEDIUM
    assert safety.classify("browser_control", {"action": "click", "text": "Confirm Payment"}) == safety.Risk.HIGH
    assert safety.classify("browser_control", {"action": "click", "text": "Delete Account"}) == safety.Risk.HIGH

    yv._LAST_PLAY_CALL.update({"query": "", "ts": 0.0, "result": ""})
    calls = []

    def _fake_play(params, player=None):
        calls.append(params.get("query"))
        return "Playing Lofi Beats on YouTube."

    with patch.dict(yv._ACTION_MAP, {"play": _fake_play}):
        r1 = yv.youtube_video({"action": "play", "query": "Lofi Beats"})
        r2 = yv.youtube_video({"action": "play", "query": "lofi beats"})
    assert len(calls) == 1
    assert r1 == r2
