from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import projects


def _wait_until(predicate, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.03)
    return bool(predicate())


def _restart_resume_transport(_url, payload, _headers, timeout=60):
    system = payload["messages"][0]["content"]
    if "Agent 2 — CODER" in system:
        content = json.dumps({"files": [{
            "path": "index.html",
            "content": "<!doctype html><title>Restart Site</title><h1>Restart Site</h1>",
        }]})
    elif "Agent 3 — BUILDER" in system:
        content = json.dumps({"commands": [], "notes": "Restarted checkpoint build checks recorded."})
    elif "READ-ONLY REVIEWER" in system:
        content = json.dumps({
            "status": "pass", "findings": [], "evidence_refs": ["sonuai_build_check.md"],
        })
    elif "REPORTER" in system:
        content = "# Restart Site\n\nBuild resumed from a persisted checkpoint."
    else:
        content = "Unexpected stage in restart-resume worker."
    return {"choices": [{"message": {"content": content}}]}


def _resume_after_process_restart(record_path: str, project_id: str, connection) -> None:
    try:
        ok, message = projects.resume_project(
            project_id,
            path=Path(record_path),
            transport=_restart_resume_transport,
            wait=True,
        )
        connection.send((ok, message))
    except Exception as exc:
        connection.send((False, f"{type(exc).__name__}: {exc}"))
    finally:
        connection.close()


def test_project_build_pauses_at_stage_boundary_and_resumes_without_replanning(tmp_path):
    record_path = tmp_path / "projects.json"
    workspace = tmp_path / "budget-tracker-workspace"
    project = {
        "id": "lifecycle-budget-tracker",
        "title": "Budget Tracker",
        "intro": "Build a small budget tracker website.",
        "project_kind": "html_web",
        "workspace": str(workspace),
    }
    projects.save_projects([project], path=record_path)
    planner_entered = threading.Event()
    release_planner = threading.Event()
    call_counts = {}

    def fake_transport(_url, payload, _headers, timeout=60):
        system = payload["messages"][0]["content"]
        stage = next((name for name, marker in (
            ("planner", "Agent 1 — PLANNER"),
            ("coder", "Agent 2 — CODER"),
            ("builder", "Agent 3 — BUILDER"),
            ("reviewer", "Agent 4 — READ-ONLY REVIEWER"),
            ("fixer", "Agent 5 — FIXER"),
            ("reporter", "Agent 6 — REPORTER"),
        ) if marker in system), "unknown")
        call_counts[stage] = call_counts.get(stage, 0) + 1
        if stage == "planner":
            planner_entered.set()
            release_planner.wait(8)
            content = (
                '# Budget Tracker Plan\nBuild a compact tracker.\n'
                '===TEAM_CONTRACT===\n'
                '{"app_type":"web_app","entry_point":"index.html",'
                '"required_files":["index.html","script.js"],'
                '"core_features":["Budget totals"]}'
            )
        elif stage == "coder":
            content = json.dumps({"files": [
                {"path": "index.html", "content": (
                    "<!doctype html><title>Budget Tracker</title><h1>Budget Tracker</h1>"
                    "<script src='script.js'></script>"
                )},
                {"path": "script.js", "content": "document.body.dataset.ready = 'Budget Tracker';"},
            ]})
        elif stage == "builder":
            content = json.dumps({"commands": [], "notes": "Local checks completed."})
        elif stage == "reviewer":
            content = "APPROVED\nAll test artifacts were inspected."
        elif stage == "fixer":
            content = json.dumps({"files": []})
        else:
            content = "# Budget Tracker\n\nVerification report."
        return {"choices": [{"message": {"content": content}}]}

    try:
        started = projects.start_project_build(
            project, path=record_path, transport=fake_transport, wait=False,
        )
        assert started.get("started")
        assert planner_entered.wait(5)

        ok_pause, pause_message = projects.pause_project(project["id"], path=record_path)
        assert ok_pause
        assert "Pause requested" in pause_message
        release_planner.set()
        assert _wait_until(lambda: not projects.get_project_status(
            project["id"], path=record_path)["is_running"])

        paused = projects.find_project(project["id"], path=record_path)
        assert paused["last_status"] == "paused"
        assert paused["pending_step"] == "coder"
        assert "planner" in paused["completed_steps"]
        status = projects.get_project_status(project["id"], path=record_path)
        assert status["is_paused"]
        assert status["resume_available"]

        ok_resume, resume_message = projects.resume_project(
            project["id"], path=record_path, transport=fake_transport, wait=False,
        )
        assert ok_resume
        assert "checkpoint coder" in resume_message
        assert _wait_until(lambda: not projects.get_project_status(
            project["id"], path=record_path)["is_running"])

        completed = projects.find_project(project["id"], path=record_path)
        assert completed["last_status"] == "completed"
        assert completed["pending_step"] == ""
        assert call_counts.get("planner") == 1, "resume must not replay the already-completed Planner stage"
        assert call_counts.get("coder") == 1
        assert (workspace / "index.html").is_file()
        assert "Budget Tracker" in (workspace / "index.html").read_text(encoding="utf-8")
    finally:
        release_planner.set()
        if projects.get_project_status(project["id"], path=record_path).get("is_running"):
            projects.stop_project(project["id"], path=record_path)
            _wait_until(lambda: not projects.get_project_status(
                project["id"], path=record_path)["is_running"])


def test_paused_code_checkpoint_resumes_in_a_fresh_process_from_persisted_state(tmp_path):
    import multiprocessing
    from core.studio.task_contract import build_task_contract, format_contract_prompt

    record_path = tmp_path / "projects.json"
    workspace = tmp_path / "restart-site-workspace"
    project = projects.normalize_project({
        "id": "lifecycle-process-restart",
        "title": "Restart Site",
        "intro": "Build a small Restart Site.",
        "project_kind": "html_web",
        "workspace": str(workspace),
        "last_status": "paused",
        "pending_step": "coder",
        "completed_steps": ["planner"],
    })
    workspace.mkdir()
    contract = build_task_contract(project, modalities={"code"})
    (workspace / "sonuai_brief.md").write_text(
        "# Restart Site\n\n" + format_contract_prompt(contract), encoding="utf-8",
    )
    (workspace / "sonuai_plan.md").write_text(
        "# Restart Site Plan\n===TEAM_CONTRACT===\n"
        '{"app_type":"web_app","entry_point":"index.html","required_files":["index.html"],"core_features":["Restart Site"]}\n',
        encoding="utf-8",
    )
    (workspace / "index.html").write_text(
        "<!doctype html><title>Restart Site</title><h1>Restart Site draft</h1>", encoding="utf-8",
    )
    projects.save_projects([project], path=record_path)

    context = multiprocessing.get_context("spawn")
    parent_conn, child_conn = context.Pipe(duplex=False)
    process = context.Process(
        target=_resume_after_process_restart,
        args=(str(record_path), project["id"], child_conn),
    )
    process.start()
    child_conn.close()
    try:
        assert parent_conn.poll(45), "fresh process did not resume the persisted project checkpoint"
        ok, message = parent_conn.recv()
    finally:
        process.join(45)
        if process.is_alive():
            process.terminate()
            process.join(5)
        parent_conn.close()
    assert process.exitcode == 0
    assert ok, message

    completed = projects.find_project(project["id"], path=record_path)
    assert completed["last_status"] == "completed"
    assert completed["pending_step"] == ""
    assert (workspace / "index.html").is_file()
    assert "Restart Site" in (workspace / "index.html").read_text(encoding="utf-8")


def test_cancel_keeps_the_build_registered_until_safe_exit_and_blocks_new_provider_stages(tmp_path):
    record_path = tmp_path / "projects.json"
    project = {
        "id": "lifecycle-cancel-project",
        "title": "Cancel Checkpoint",
        "intro": "Build a small website.",
        "project_kind": "html_web",
        "workspace": str(tmp_path / "cancel-workspace"),
    }
    projects.save_projects([project], path=record_path)
    planner_entered = threading.Event()
    release_planner = threading.Event()
    calls = []

    def fake_transport(_url, payload, _headers, timeout=60):
        system = payload["messages"][0]["content"]
        calls.append(system)
        if "Agent 1 — PLANNER" in system:
            planner_entered.set()
            release_planner.wait(8)
            content = '# Plan\n===TEAM_CONTRACT===\n{"entry_point":"index.html","required_files":["index.html"]}'
        else:
            content = "{}"
        return {"choices": [{"message": {"content": content}}]}

    try:
        started = projects.start_project_build(
            project, path=record_path, transport=fake_transport, wait=False,
        )
        assert started.get("started")
        assert planner_entered.wait(5)
        ok_cancel, cancel_message = projects.stop_project(project["id"], path=record_path)
        assert ok_cancel
        assert "cancel requested" in cancel_message.lower()
        status = projects.get_project_status(project["id"], path=record_path)
        assert status["is_running"]
        assert status["cancel_requested"]

        second_start = projects.start_project_build(
            project, path=record_path, transport=fake_transport, wait=False,
        )
        assert second_start.get("already_running")
        release_planner.set()
        assert _wait_until(lambda: not projects.get_project_status(
            project["id"], path=record_path)["is_running"])

        canceled = projects.find_project(project["id"], path=record_path)
        assert canceled["last_status"] == "canceled"
        assert canceled["pending_step"] == "coder"
        assert not any("Agent 2 — CODER" in system for system in calls)
    finally:
        release_planner.set()
        if projects.get_project_status(project["id"], path=record_path).get("is_running"):
            projects.stop_project(project["id"], path=record_path)
            _wait_until(lambda: not projects.get_project_status(
                project["id"], path=record_path)["is_running"])


def test_domain_resume_reloads_only_manifested_owned_artifacts_before_acceptance(tmp_path):
    from docx import Document
    from core.studio.media_apk_engine import write_deliverables_manifest
    from core.studio.task_contract import build_task_contract

    workspace = tmp_path / "office-workspace"
    artifact = workspace / "documents/Northstar_Report.docx"
    artifact.parent.mkdir(parents=True)
    document = Document()
    document.add_heading("Northstar Report", level=1)
    document.add_paragraph("The Northstar Report contains its validated project summary.")
    document.save(str(artifact))
    project = {
        "id": "domain-resume-office",
        "title": "Northstar Report",
        "intro": "Create a Northstar Report in Word.",
        "project_kind": "office_docs",
        "workspace": str(workspace),
        "required_deliverables": ["documents/Northstar_Report.docx"],
    }
    normalized_project = projects.normalize_project(project)
    contract = build_task_contract(normalized_project, primary_domain="office", modalities={"office"})
    write_deliverables_manifest(
        project, workspace, {"office"}, ["documents/Northstar_Report.docx"],
        task_contract=contract.to_dict(),
    )
    runner = projects.ProjectRunner(
        project, transport=lambda *_args, **_kwargs: {}, include_builder=True,
        resume_from_stage="contract_acceptance",
    )
    result = runner.run()
    assert result["ok"]
    assert result["studio_artifacts"] == ["documents/Northstar_Report.docx"]
    assert result["acceptance"]["topic_check"]["state"] == "pass"


def test_interrupted_checkpoint_can_be_paused_then_explicitly_canceled(tmp_path):
    record_path = tmp_path / "projects.json"
    project = {
        "id": "interrupted-checkpoint",
        "title": "Interrupted Checkpoint",
        "intro": "A recoverable project.",
        "workspace": str(tmp_path / "interrupted-workspace"),
        "last_status": "running",
        "pending_step": "reviewer",
        "completed_steps": ["planner", "coder", "builder"],
    }
    projects.save_projects([project], path=record_path)
    ok_pause, _ = projects.pause_project(project["id"], path=record_path)
    assert ok_pause
    saved = projects.find_project(project["id"], path=record_path)
    assert saved["last_status"] == "paused"
    assert projects.get_project_status(project["id"], path=record_path)["resume_available"]

    ok_cancel, message = projects.stop_project(project["id"], path=record_path)
    assert ok_cancel
    assert "no longer resumable" in message
    canceled = projects.find_project(project["id"], path=record_path)
    assert canceled["last_status"] == "canceled"
    assert canceled["pending_step"] == ""
    ok_resume, resume_message = projects.resume_project(project["id"], path=record_path)
    assert not ok_resume
    assert "safe resume checkpoint" in resume_message


def test_resume_rejects_unknown_or_stale_checkpoint(tmp_path):
    record_path = tmp_path / "projects.json"
    project = {
        "id": "unsafe-resume-project",
        "title": "Unsafe Resume",
        "intro": "A project checkpoint test.",
        "workspace": str(tmp_path / "workspace"),
        "last_status": "paused",
        "pending_step": "execute_arbitrary_shell",
    }
    projects.save_projects([project], path=record_path)
    ok, message = projects.resume_project(project["id"], path=record_path)
    assert not ok
    assert "safe resume checkpoint" in message
