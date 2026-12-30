from __future__ import annotations

import json
from pathlib import Path

import pytest

import projects
from core.studio.optimizer_gate import (
    validate_performance_baseline,
    validate_performance_remeasurement,
)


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


def _remeasurement(evidence: str, after: str = "180 ms", direction: str = "") -> str:
    lines = [
        "Metric: p95 render time",
        f"After: {after}",
        "Method: python -m pytest tests/perf/test_render.py -q",
        f"Evidence: {evidence}",
    ]
    if direction:
        lines.append(f"Direction: {direction}")
    return "\n".join(lines) + "\n"


def _seed_baseline(workspace: Path) -> dict:
    evidence = workspace / "project_attachments/evidence/render-baseline.txt"
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text("Metric: p95 render time\nBaseline: 420 ms\n", encoding="utf-8")
    record, error = validate_performance_baseline(
        _baseline("project_attachments/evidence/render-baseline.txt"), workspace
    )
    assert error == "" and record is not None
    return record


def test_remeasurement_validates_separate_improved_evidence(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    baseline = _seed_baseline(workspace)
    after = workspace / "project_attachments/evidence/render-after.txt"
    after.write_text("Metric: p95 render time\nAfter: 180 ms\n", encoding="utf-8")

    record, error = validate_performance_remeasurement(
        _remeasurement("project_attachments/evidence/render-after.txt"),
        workspace,
        baseline_record=baseline,
    )
    assert error == ""
    assert record["improved"] is True
    assert record["direction"] == "lower_is_better"
    assert record["evidence_ref"] == "project_attachments/evidence/render-after.txt"
    assert record["evidence_sha256"] != baseline["evidence_sha256"]


def test_remeasurement_rejects_repeated_baseline_and_worse_values(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    baseline = _seed_baseline(workspace)

    repeated, reason = validate_performance_remeasurement(
        _remeasurement("project_attachments/evidence/render-baseline.txt", after="420 ms"),
        workspace,
        baseline_record=baseline,
    )
    assert repeated is None
    assert "repeats the baseline evidence" in reason

    worse_evidence = workspace / "project_attachments/evidence/render-worse.txt"
    worse_evidence.write_text("Metric: p95 render time\nAfter: 500 ms\n", encoding="utf-8")
    worse, error = validate_performance_remeasurement(
        _remeasurement("project_attachments/evidence/render-worse.txt", after="500 ms"),
        workspace,
        baseline_record=baseline,
    )
    assert error == ""
    assert worse["improved"] is False


def test_remeasurement_seconds_convert_to_ms_and_unjudged_direction(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    baseline = _seed_baseline(workspace)
    after = workspace / "project_attachments/evidence/render-after.txt"
    after.write_text("Metric: p95 render time\nAfter: 0.18 s\n", encoding="utf-8")
    record, error = validate_performance_remeasurement(
        _remeasurement("project_attachments/evidence/render-after.txt", after="0.18 s"),
        workspace,
        baseline_record=baseline,
    )
    assert error == "" and record["improved"] is True

    odd_evidence = workspace / "project_attachments/evidence/odd.txt"
    odd_evidence.write_text("Metric: mystery widgets\nAfter: 9 blobs\n", encoding="utf-8")
    odd_baseline = dict(baseline, metric="mystery widgets", baseline="3 blobs")
    odd, odd_error = validate_performance_remeasurement(
        "Metric: mystery widgets\nAfter: 9 blobs\nMethod: manual check\n"
        "Evidence: project_attachments/evidence/odd.txt\n",
        workspace,
        baseline_record=odd_baseline,
    )
    # No declared/inferable direction: the measurement is recorded but the
    # gate must not guess whether it is an improvement.
    assert odd_error == ""
    assert odd is not None and odd["improved"] is None and odd["direction"] == "unjudged"


def _run_optimizer_pipeline(tmp_path, *, after_value: str):
    workspace = tmp_path / "existing-project"
    evidence = workspace / "project_attachments/evidence/render-baseline.txt"
    evidence.parent.mkdir(parents=True)
    evidence.write_text("Metric: p95 render time\nBaseline: 420 ms\n", encoding="utf-8")
    (workspace / "project_attachments/evidence/render-after.txt").write_text(
        f"Metric: p95 render time\nAfter: {after_value}\n", encoding="utf-8"
    )
    (workspace / "index.html").write_text(
        "<!doctype html><title>Render Demo</title><h1>Render Demo</h1>", encoding="utf-8",
    )
    project = {
        "id": "optimizer-reverified",
        "title": "Render Demo",
        "intro": "Build a small Render Demo.",
        "last_task": "Optimize render latency using the recorded baseline.",
        "project_kind": "html_web",
        "workspace": str(workspace),
        "performance_baseline": _baseline("project_attachments/evidence/render-baseline.txt"),
        "performance_remeasurement": _remeasurement(
            "project_attachments/evidence/render-after.txt", after=after_value
        ),
    }

    def transport(_url, payload, _headers, timeout=60):
        system = payload["messages"][0]["content"]
        if "Agent 1 — PLANNER" in system:
            content = (
                "# Render Demo Plan\\n===TEAM_CONTRACT===\\n"
                '{"app_type":"web_app","entry_point":"index.html","required_files":["index.html"],"core_features":["Render Demo"]}'
            )
        elif "Code Optimizer" in system:
            content = (
                '{"status":"proposal","metric":"p95 render time","baseline":"420 ms",'
                '"recommendations":[{"path":"index.html","change":"Reduce repeated layout work.",'
                '"expected_effect":"Hypothesis only; measure again after the change."}],'
                '"limitations":["Post-change benchmark still required."]}'
            )
        elif "Agent 2 — CODER" in system:
            content = '{"files":[{"path":"index.html","content":"<!doctype html><title>Render Demo</title><h1>Render Demo optimized</h1>"}]}'
        elif "Agent 3 — BUILDER" in system:
            content = '{"commands":[],"notes":"Local syntax checks recorded."}'
        elif "READ-ONLY REVIEWER" in system:
            content = '{"status":"pass","findings":[],"evidence_refs":["sonuai_build_check.md"]}'
        elif "REPORTER" in system:
            content = "# Render Demo\n\nCandidate delivered after optimization."
        else:
            raise AssertionError("unexpected optimizer pipeline stage")
        return {"choices": [{"message": {"content": content}}]}

    result = projects.ProjectRunner(project, transport=transport, include_builder=True).run()
    return result, workspace


def test_optimizer_reverification_clears_pending_when_measurement_improves(tmp_path):
    result, workspace = _run_optimizer_pipeline(tmp_path, after_value="180 ms")
    assert result["optimization_status"] == "verified", result
    assert result["optimization_metric_verified"] is True
    assert result["ok"] is True
    assert result["pending_step"] == ""
    assert "optimization_reverification_required" not in result["acceptance"]["errors"]
    report = (workspace / "sonuai_optimization.md").read_text(encoding="utf-8")
    assert '"post_change_metric_verified": true' in report
    assert '"after": "180 ms"' in report


def test_optimizer_reverification_stays_pending_when_measurement_worsens(tmp_path):
    result, _workspace = _run_optimizer_pipeline(tmp_path, after_value="500 ms")
    assert result["ok"] is False
    assert result["optimization_metric_verified"] is False
    assert "optimization_measurement_not_improved" in result["acceptance"]["errors"]
    assert "optimization_reverification_required" not in result["acceptance"]["errors"]
