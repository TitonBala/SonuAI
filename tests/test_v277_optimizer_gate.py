from __future__ import annotations

import json
from pathlib import Path

import pytest

import projects
from core.studio.optimizer_gate import validate_performance_baseline


def _baseline(evidence: str) -> str:
    return (
        "Metric: p95 render time\n"
        "Baseline: 420 ms\n"
        "Method: python -m pytest tests/perf/test_render.py -q\n"
        f"Evidence: {evidence}\n"
    )


def test_optimizer_requires_measured_baseline_and_matching_workspace_evidence(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    absent, reason = validate_performance_baseline("", workspace)
    assert absent is None
    assert "No user-approved" in reason

    evidence = workspace / "project_attachments/evidence/render-baseline.txt"
    evidence.parent.mkdir(parents=True)
    evidence.write_text("Metric: p95 render time\nBaseline: 420 ms\n", encoding="utf-8")
    record, error = validate_performance_baseline(
        _baseline("project_attachments/evidence/render-baseline.txt"), workspace
    )
    assert error == ""
    assert record["metric"] == "p95 render time"
    assert record["baseline"] == "420 ms"
    assert record["evidence_ref"] == "project_attachments/evidence/render-baseline.txt"
    assert len(record["evidence_sha256"]) == 64


def test_explicit_optimizer_request_blocks_before_optimizer_provider_call_without_baseline(tmp_path):
    calls = []
    project = {
        "id": "optimizer-no-baseline",
        "title": "Render Demo",
        "intro": "Build a small demo.",
        "last_task": "Optimize render latency after measuring it.",
        "project_kind": "html_web",
        "workspace": str(tmp_path / "workspace"),
    }

    def transport(_url, payload, _headers, timeout=60):
        system = payload["messages"][0]["content"]
        calls.append(system)
        return {"choices": [{"message": {"content":
            "# Render Demo Plan\\n===TEAM_CONTRACT===\\n"
            '{"entry_point":"index.html","required_files":["index.html"]}'
        }}]}

    result = projects.ProjectRunner(project, transport=transport).run()
    assert result["ok"] is False
    assert result["pending_step"] == "optimizer_baseline_required"
    assert result["optimization_status"] == "blocked"
    assert len(calls) == 1
    assert "Agent 1 — PLANNER" in calls[0]
    assert not (Path(project["workspace"]) / "sonuai_optimization.md").exists()


def test_optimizer_does_not_read_source_files_through_workspace_symlinks(tmp_path):
    workspace = tmp_path / "symlink-project"
    workspace.mkdir()
    evidence = workspace / "project_attachments/evidence/baseline.txt"
    evidence.parent.mkdir(parents=True)
    evidence.write_text("Metric: request time\nBaseline: 100 ms\n", encoding="utf-8")
    outside = tmp_path / "outside-source.html"
    outside.write_text("PRIVATE OUTSIDE WORKSPACE SOURCE", encoding="utf-8")
    try:
        (workspace / "index.html").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available on this platform")

    calls = []
    project = {
        "id": "optimizer-symlink-source",
        "title": "Symlink Review",
        "intro": "Build a page.",
        "last_task": "Optimize request time using the baseline.",
        "project_kind": "html_web",
        "workspace": str(workspace),
        "performance_baseline": _baseline("project_attachments/evidence/baseline.txt").replace("p95 render time", "request time").replace("420 ms", "100 ms"),
    }

    def transport(_url, payload, _headers, timeout=60):
        calls.append(payload)
        return {"choices": [{"message": {"content":
            "# Symlink Review Plan\\n===TEAM_CONTRACT===\\n"
            '{"entry_point":"index.html","required_files":["index.html"]}'
        }}]}

    result = projects.ProjectRunner(project, transport=transport).run()
    assert result["pending_step"] == "optimizer_source_required"
    assert len(calls) == 1
    assert "PRIVATE OUTSIDE WORKSPACE SOURCE" not in json.dumps(calls)


def test_optimizer_report_is_read_only_and_project_remains_pending_reverification(tmp_path):
    workspace = tmp_path / "existing-project"
    evidence = workspace / "project_attachments/evidence/render-baseline.txt"
    evidence.parent.mkdir(parents=True)
    evidence.write_text("Metric: p95 render time\nBaseline: 420 ms\n", encoding="utf-8")
    (workspace / "index.html").write_text(
        "<!doctype html><title>Render Demo</title><h1>Render Demo</h1>", encoding="utf-8",
    )
    project = {
        "id": "optimizer-positive",
        "title": "Render Demo",
        "intro": "Build a small Render Demo.",
        "last_task": "Optimize render latency using the recorded baseline.",
        "project_kind": "html_web",
        "workspace": str(workspace),
        "performance_baseline": _baseline("project_attachments/evidence/render-baseline.txt"),
    }
    stages = []

    def transport(_url, payload, _headers, timeout=60):
        system = payload["messages"][0]["content"]
        if "Agent 1 — PLANNER" in system:
            stages.append("planner")
            content = (
                "# Render Demo Plan\\n===TEAM_CONTRACT===\\n"
                '{"app_type":"web_app","entry_point":"index.html","required_files":["index.html"],"core_features":["Render Demo"]}'
            )
        elif "Code Optimizer" in system:
            stages.append("optimizer")
            content = (
                '{"status":"proposal","metric":"p95 render time","baseline":"420 ms",'
                '"recommendations":[{"path":"index.html","change":"Reduce repeated layout work.",'
                '"expected_effect":"Hypothesis only; measure again after the change."}],'
                '"limitations":["Post-change benchmark still required."]}'
            )
        elif "Agent 2 — CODER" in system:
            stages.append("coder")
            content = '{"files":[{"path":"index.html","content":"<!doctype html><title>Render Demo</title><h1>Render Demo optimized candidate</h1>"}]}'
        elif "Agent 3 — BUILDER" in system:
            stages.append("builder")
            content = '{"commands":[],"notes":"Local syntax checks recorded."}'
        elif "READ-ONLY REVIEWER" in system:
            stages.append("reviewer")
            content = '{"status":"pass","findings":[],"evidence_refs":["sonuai_build_check.md"]}'
        elif "REPORTER" in system:
            stages.append("reporter")
            content = "# Render Demo\\n\\nCandidate delivered; performance metric remains unverified."
        else:
            raise AssertionError("unexpected optimizer pipeline stage")
        return {"choices": [{"message": {"content": content}}]}

    result = projects.ProjectRunner(project, transport=transport, include_builder=True).run()
    report_path = workspace / "sonuai_optimization.md"
    assert stages == ["planner", "optimizer", "coder", "builder", "reviewer", "reporter"], result
    assert result["optimization_status"] == "proposal"
    assert report_path.is_file()
    report = report_path.read_text(encoding="utf-8")
    assert '"source_write_performed": false' in report
    assert '"post_change_metric_verified": false' in report
    assert result["ok"] is False
    assert result["pending_step"] == "optimization_reverification_required"
    assert "optimization_reverification_required" in result["acceptance"]["errors"]


def test_optimizer_baseline_rejects_traversal_symlink_missing_or_mismatched_evidence(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    assert validate_performance_baseline(_baseline("../outside.txt"), workspace)[0] is None
    assert validate_performance_baseline(_baseline("missing.txt"), workspace)[0] is None

    outside = tmp_path / "outside.txt"
    outside.write_text("Metric: p95 render time\nBaseline: 420 ms\n", encoding="utf-8")
    try:
        (workspace / "linked.txt").symlink_to(outside)
    except (OSError, NotImplementedError):
        pass
    else:
        assert validate_performance_baseline(_baseline("linked.txt"), workspace)[0] is None

    evidence = workspace / "mismatch.txt"
    evidence.write_text("Metric: p95 render time\nBaseline: 300 ms\n", encoding="utf-8")
    record, reason = validate_performance_baseline(_baseline("mismatch.txt"), workspace)
    assert record is None
    assert "declared metric and measured baseline" in reason
