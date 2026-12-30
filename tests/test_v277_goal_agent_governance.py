from __future__ import annotations

import json
from pathlib import Path

import pytest


def _acquire_lease_in_child(workspace: str, connection) -> None:
    from core.studio.ownership_guard import acquire_write_lease, release_write_lease

    try:
        token = acquire_write_lease(workspace, "child-project", "code_engineer", "src/cross-process.py")
    except PermissionError:
        connection.send("blocked")
    else:
        release_write_lease(workspace, "src/cross-process.py", token)
        connection.send("acquired")
    finally:
        connection.close()


def _record_ledger_events_in_child(project_id: str, workspace: str, count: int) -> None:
    from core.studio.project_agent_store import record_agent_event

    for index in range(count):
        record_agent_event(
            project_id, workspace, "project_architect", "working",
            progress_summary=f"child checkpoint {index}",
            event_type="multiprocess_test",
        )


def test_goal_profiles_are_versioned_and_domain_rosters_are_minimal():
    from core.studio.goal_agent_registry import build_agent_roster, validate_goal_profile

    projects = [
        ({"id": "code-1", "project_kind": "html_web"}, "code"),
        ({"id": "office-1", "project_kind": "office_docs", "intro": "Create an XLSX spreadsheet"}, "office"),
        ({"id": "image-1", "project_kind": "image_studio"}, "image"),
        ({"id": "video-1", "project_kind": "video_studio"}, "video"),
        ({"id": "social-1", "project_kind": "social_draft"}, "social"),
    ]
    for project, domain in projects:
        roster = build_agent_roster(project, domain=domain)
        assert roster
        assert len({row["agent_id"] for row in roster}) == len(roster)
        for profile in roster:
            assert profile["goal_version"] >= 1
            assert profile["memory_scope"] == "project"
            assert validate_goal_profile(profile) == []
    office_ids = {row["agent_id"] for row in build_agent_roster(projects[1][0], domain="office")}
    assert "spreadsheet_specialist" in office_ids
    assert "presentation_specialist" not in office_ids
    code_ids = {row["agent_id"] for row in build_agent_roster(projects[0][0], domain="code")}
    assert {"project_architect", "code_engineer", "builder_verifier", "reviewer", "fixer", "delivery_reporter"} <= code_ids
    assert "image_generator" not in code_ids
    assert "code_optimizer" not in code_ids
    optimized_project = {**projects[0][0], "last_task": "Optimize startup latency after recording a baseline."}
    optimized_roster = build_agent_roster(optimized_project, domain="code")
    optimized_ids = {row["agent_id"] for row in optimized_roster}
    assert "code_optimizer" in optimized_ids
    from core.studio.goal_agent_registry import validate_goal_profile
    optimizer_profile = next(row for row in optimized_roster if row["agent_id"] == "code_optimizer")
    assert validate_goal_profile(optimizer_profile) == []
    no_optimizer_project = {**optimized_project, "last_task": "No optimization; only fix the typo."}
    no_optimizer_ids = {row["agent_id"] for row in build_agent_roster(no_optimizer_project, domain="code")}
    assert "code_optimizer" not in no_optimizer_ids


def test_project_capability_gate_requires_static_and_project_scoped_allowlists(tmp_path):
    from core.studio.project_agent_store import initialize_project_ledger, ledger_path
    from core.studio.project_capability_gate import require_agent_capability

    workspace = tmp_path / "capability-project"
    project = {"id": "capability-project", "workspace": str(workspace), "project_kind": "html_web"}
    initialize_project_ledger(project, workspace, domain="code")

    allowed = require_agent_capability(
        project["id"], workspace, "code_engineer", "write_owned_code", require_registered=True,
    )
    assert allowed["source"] == "project_ledger"
    assert allowed["agent_id"] == "code_engineer"
    with pytest.raises(PermissionError, match="not allowed"):
        require_agent_capability(project["id"], workspace, "code_engineer", "publish_project")
    with pytest.raises(PermissionError, match="not an active role"):
        require_agent_capability(project["id"], workspace, "pdf_export_specialist", "write_owned_document")

    path = ledger_path(workspace)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["agents"]["code_engineer"]["allowed_tools"].remove("write_owned_code")
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(PermissionError, match="ledger does not grant"):
        require_agent_capability(project["id"], workspace, "code_engineer", "write_owned_code")


def test_governed_agent_write_requires_an_active_project_ledger_role(tmp_path):
    from core.studio.ownership_guard import write_agent_text
    from core.studio.project_agent_store import initialize_project_ledger

    workspace = tmp_path / "governed-write"
    workspace.mkdir()
    with pytest.raises(PermissionError, match="not registered"):
        write_agent_text(
            workspace, "governed-write", "code_engineer", "src/main.py", "blocked",
            require_registered=True,
        )

    project = {
        "id": "governed-write",
        "project_kind": "html_web",
        "last_task": "Build a web app.",
    }
    initialize_project_ledger(project, workspace, domain="code")
    target = write_agent_text(
        workspace, "governed-write", "code_engineer", "src/main.py", "registered",
        require_registered=True,
    )
    assert target.read_text(encoding="utf-8") == "registered"


def test_project_agent_write_guard_blocks_wrong_role_traversal_symlinks_and_conflicts(tmp_path):
    from core.studio.ownership_guard import (
        acquire_write_lease,
        authorize_agent_write,
        release_write_lease,
        write_agent_text,
    )

    workspace = tmp_path / "project"
    workspace.mkdir()
    wrote = write_agent_text(workspace, "project-1", "code_engineer", "src/main.py", "print('ok')\n")
    assert wrote.read_text(encoding="utf-8") == "print('ok')\n"

    with pytest.raises(PermissionError):
        authorize_agent_write(workspace, "reviewer", "src/main.py")
    with pytest.raises(PermissionError):
        write_agent_text(workspace, "project-1", "reviewer", "src/main.py", "overwrite")
    with pytest.raises(PermissionError):
        write_agent_text(workspace, "project-1", "fixer", "src/other.py", "bad", allowed_paths=["src/main.py"])
    write_agent_text(workspace, "project-1", "fixer", "src/main.py", "fixed", allowed_paths=["src/main.py"])
    assert wrote.read_text(encoding="utf-8") == "fixed"
    optimizer_report = write_agent_text(
        workspace, "project-1", "code_optimizer", "sonuai_optimization.md", "read-only report",
    )
    assert optimizer_report.is_file()
    with pytest.raises(PermissionError):
        write_agent_text(workspace, "project-1", "code_optimizer", "src/main.py", "must not overwrite source")

    for path in ("../outside.txt", "project_attachments/manifest.json", "README.md", "C:/outside.py"):
        with pytest.raises(PermissionError):
            authorize_agent_write(workspace, "code_engineer", path)

    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (workspace / "escape").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pass
    else:
        with pytest.raises(PermissionError):
            authorize_agent_write(workspace, "code_engineer", "escape/pwn.py")

    token = acquire_write_lease(workspace, "project-1", "code_engineer", "src/leased.py")
    with pytest.raises(PermissionError, match="Write conflict"):
        acquire_write_lease(workspace, "project-2", "code_engineer", "src/leased.py")
    assert not release_write_lease(workspace, "src/leased.py", "wrong-token")
    assert release_write_lease(workspace, "src/leased.py", token)
    token_two = acquire_write_lease(workspace, "project-2", "code_engineer", "src/leased.py")
    assert release_write_lease(workspace, "src/leased.py", token_two)


def test_project_write_lease_is_exclusive_across_processes(tmp_path):
    import multiprocessing
    from core.studio.ownership_guard import acquire_write_lease, release_write_lease

    workspace = tmp_path / "cross-process-workspace"
    workspace.mkdir()
    token = acquire_write_lease(workspace, "parent-project", "code_engineer", "src/cross-process.py")
    context = multiprocessing.get_context("spawn")

    def child_result():
        parent_conn, child_conn = context.Pipe(duplex=False)
        process = context.Process(target=_acquire_lease_in_child, args=(str(workspace), child_conn))
        process.start()
        child_conn.close()
        assert parent_conn.poll(15), "child process did not report its lease result"
        result = parent_conn.recv()
        process.join(15)
        if process.is_alive():
            process.terminate()
            process.join(5)
        assert process.exitcode == 0
        parent_conn.close()
        return result

    try:
        assert child_result() == "blocked"
    finally:
        assert release_write_lease(workspace, "src/cross-process.py", token)
    assert child_result() == "acquired"


def test_project_ledger_persists_goal_version_and_typed_handoff_is_project_scoped(tmp_path):
    from core.studio.project_agent_store import (
        initialize_project_ledger,
        load_project_ledger,
        record_agent_event,
        record_project_handoff,
        request_goal_change,
    )
    from core.studio.typed_handoff import create_typed_handoff, validate_typed_handoff

    workspace = tmp_path / "workspace"
    project = {"id": "project-A", "workspace": str(workspace), "project_kind": "html_web"}
    ledger = initialize_project_ledger(project, workspace, domain="code")
    assert ledger["project_id"] == "project-A"
    assert "project_architect" in ledger["agents"]
    assert "code_engineer" in ledger["agents"]

    record_agent_event(
        "project-A", workspace, "project_architect", "working",
        progress_summary="Planning the approved dashboard.",
        artifact_refs=["sonuai_plan.md"],
        evidence_refs=["project_attachments/manifest.json"],
    )
    source_version = ledger["agents"]["project_architect"]["goal_version"]
    handoff = create_typed_handoff(
        project_id="project-A",
        from_agent_id="planner",
        to_agent_id="coder",
        status="done",
        summary="The approved plan is ready.",
        goal_version=source_version,
        artifact_refs=["sonuai_plan.md"],
        evidence_refs=["project_attachments/manifest.json"],
    )
    assert validate_typed_handoff(handoff, expected_project_id="project-A")[0]
    record_project_handoff("project-A", workspace, handoff)
    assert len(load_project_ledger("project-A", workspace)["handoffs"]) == 1

    with pytest.raises(PermissionError):
        request_goal_change("project-A", workspace, "code_engineer", "A changed project goal", approved_by_user=False)
    changed = request_goal_change(
        "project-A", workspace, "code_engineer", "Implement the approved project requirements safely.", approved_by_user=True
    )
    assert changed["goal_version"] == 2
    reloaded = initialize_project_ledger(project, workspace, domain="code")
    assert reloaded["agents"]["code_engineer"]["goal_version"] == 2
    assert reloaded["agents"]["code_engineer"]["long_goal"] == "Implement the approved project requirements safely."

    with pytest.raises(PermissionError):
        load_project_ledger("project-B", workspace)
    with pytest.raises(ValueError):
        create_typed_handoff(
            project_id="project-A", from_agent_id="planner", to_agent_id="coder",
            status="done", summary="bad", goal_version=1, artifact_refs=["../outside"],
        )
    assert not validate_typed_handoff(handoff, expected_project_id="project-B")[0]


def test_project_ledger_updates_are_not_lost_across_processes(tmp_path):
    import multiprocessing
    from core.studio.project_agent_store import initialize_project_ledger, load_project_ledger

    workspace = tmp_path / "ledger-cross-process-workspace"
    project = {"id": "ledger-race", "workspace": str(workspace), "project_kind": "html_web"}
    initialize_project_ledger(project, workspace, domain="code")
    context = multiprocessing.get_context("spawn")
    processes = [
        context.Process(target=_record_ledger_events_in_child, args=(project["id"], str(workspace), 5))
        for _ in range(4)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(30)
        if process.is_alive():
            process.terminate()
            process.join(5)
            pytest.fail("ledger writer process timed out")
        assert process.exitcode == 0

    ledger = load_project_ledger(project["id"], workspace)
    test_events = [event for event in ledger["events"] if event.get("event_type") == "multiprocess_test"]
    assert len(test_events) == 20


def test_reviewer_needs_structured_builder_evidence_not_a_bare_approved_string(tmp_path):
    from core.studio.review_evidence import parse_review_report

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "src").mkdir()
    (workspace / "src/main.py").write_text("print('verified')\n", encoding="utf-8")
    (workspace / "sonuai_build_check.md").write_text("python -m py_compile src/main.py: exit 0\n", encoding="utf-8")

    bare = parse_review_report(
        "APPROVED", workspace,
        known_paths=["src/main.py"], builder_report="python -m py_compile: exit 0",
    )
    assert bare["status"] == "review_needed"

    valid = parse_review_report(
        json.dumps({
            "status": "pass",
            "findings": [],
            "evidence_refs": ["sonuai_build_check.md"],
        }),
        workspace,
        known_paths=["src/main.py"],
        builder_report="python -m py_compile: exit 0",
    )
    assert valid["status"] == "pass"

    unsafe = parse_review_report(
        json.dumps({
            "status": "review_needed",
            "findings": [{"path": "../outside.py", "severity": "high", "summary": "bad", "evidence": "bad path"}],
            "evidence_refs": ["sonuai_build_check.md"],
        }),
        workspace,
        known_paths=["src/main.py"],
        builder_report="python -m py_compile: exit 0",
    )
    assert unsafe["status"] == "review_needed"
    assert "unsafe path" in unsafe["error"]


def test_route_confidence_does_not_silently_route_unclear_or_mixed_projects_to_code():
    from core.studio.domain_agents import classify_primary_domain_with_confidence

    assert classify_primary_domain_with_confidence({"project_kind": "html_web"})["confidence"] == "explicit"
    assert classify_primary_domain_with_confidence({"title": "A new project", "intro": "Make something useful"})["confidence"] == "low"
    mixed = classify_primary_domain_with_confidence({"title": "Website and promo video", "intro": "Build a website and a promotional video"})
    assert mixed["confidence"] == "mixed"


def _charter_for_project(project: dict) -> dict:
    return {
        "schema_version": 1,
        "charter_revision": 1,
        "approval_status": "draft",
        "original_title": project["title"],
        "refined_title": project["title"],
        "original_introduction": project["intro"],
        "refined_introduction": project["intro"],
        "project_goal": "Build the approved project deliverable safely.",
        "target_audience": "Project users",
        "domain_summary": "Test project Charter.",
        "in_scope": ["The approved user request"],
        "out_of_scope": ["Unapproved scope changes"],
        "required_deliverables": ["Runnable project deliverable"],
        "acceptance_criteria": ["Actual output exists and passes its applicable checks."],
        "requirements": [],
        "source_citations": [],
        "agent_goal_roster": [],
        "risks": [],
        "open_questions": [],
        "reference_sources": [],
    }


def test_charter_revision_edit_approval_gate_and_manifest_hashes(tmp_path):
    from core.studio.project_charter import write_project_charter_artifacts
    import projects

    workspace = tmp_path / "project-workspace"
    records = tmp_path / "projects.json"
    project = {
        "id": "charter-project",
        "title": "Fish Market Dashboard",
        "intro": "Track local fish stock and sales.",
        "project_kind": "html_web",
        "workspace": str(workspace),
        "files": [],
        "charter_required": True,
        "schema_version": 2,
    }
    write_project_charter_artifacts(project, workspace, _charter_for_project(project), [])
    assert project["charter_status"] == "draft"
    assert projects._validate_project_charter_artifacts(project, workspace, expected_status="draft")[0]

    called = []
    blocked = projects.ProjectRunner(
        dict(project),
        transport=lambda *_args, **_kwargs: called.append(True) or {},
    ).run()
    assert blocked["pending_step"] == "charter_approval_required"
    assert blocked["files_written"] == 0
    assert called == []

    projects.upsert_project(project, path=records)
    edited = projects.edit_project_charter(
        project["id"], 1,
        {"project_goal": "Track daily fish stock, sales, and verified totals.", "acceptance_criteria": ["Daily totals are calculated and reviewable."]},
        path=records,
    )
    assert edited["charter"]["charter_revision"] == 2
    assert edited["project"]["charter_status"] == "draft"
    manifest = json.loads((workspace / "project_attachments/manifest.json").read_text(encoding="utf-8"))
    old_pdf = next(row for row in manifest["attachments"] if row.get("kind") == "generated_blueprint" and row.get("charter_revision") == 1)
    assert old_pdf["status"] == "stale"

    decided = projects.decide_project_charter(project["id"], 2, "approved", path=records, actor="test-user-ui")
    approved = decided["project"]
    assert approved["charter_status"] == "approved"
    assert approved["charter_approved_revision"] == 2
    assert approved["agent_ledger_path"].endswith("project_agent_ledger.json")
    assert projects._validate_project_charter_artifacts(approved, workspace, expected_status="approved")[0]
    assert Path(workspace / approved["agent_ledger_path"]).is_file()

    with pytest.raises(ValueError, match="changed"):
        projects.edit_project_charter(project["id"], 1, {"project_goal": "A stale edit should fail."}, path=records)

    pdf = workspace / "project_attachments/blueprint/project_blueprint-v2.pdf"
    pdf.write_bytes(pdf.read_bytes() + b"tamper")
    valid, reason = projects._validate_project_charter_artifacts(approved, workspace, expected_status="approved")
    assert not valid
    assert "hash" in reason.lower()
