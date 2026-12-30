from __future__ import annotations

from pathlib import Path

import projects


def _accepted_result(workspace: Path) -> dict:
    return {
        "ok": True,
        "workspace": str(workspace),
        "files_written": 1,
        "acceptance": {
            "ok": True,
            "verified_files": ["index.html"],
            "errors": [],
        },
    }


def test_project_completion_requires_current_accepted_files_on_disk(tmp_path):
    workspace = tmp_path / "site"
    workspace.mkdir()
    (workspace / "index.html").write_text(
        "<!doctype html><title>Verified site</title><main>Real deliverable</main>",
        encoding="utf-8",
    )
    result = _accepted_result(workspace)

    check = projects.verify_project_build_artifacts(result)
    message = projects.format_project_build_result(
        result, title="Verified site", workspace=str(workspace), team="Studio team"
    )
    assert check["ok"] is True
    assert check["verified_files"] == ["index.html"]
    assert "completed" in message.lower()
    assert "rechecked on disk" in message

    (workspace / "index.html").unlink()
    missing_check = projects.verify_project_build_artifacts(result)
    missing_message = projects.format_project_build_result(
        result, title="Verified site", workspace=str(workspace), team="Studio team"
    )
    assert missing_check["ok"] is False
    assert "artifact_missing" in ",".join(missing_check["errors"])
    assert "NOT verified as complete" in missing_message
    assert "No completion is claimed" in missing_message


def test_project_completion_rejects_failed_acceptance_even_when_file_exists(tmp_path):
    workspace = tmp_path / "site"
    workspace.mkdir()
    (workspace / "index.html").write_text("<main>Output exists but tests failed</main>", encoding="utf-8")
    result = _accepted_result(workspace)
    result["ok"] = False
    result["acceptance"]["ok"] = False
    result["acceptance"]["errors"] = ["syntax_or_builder_check_failed"]

    check = projects.verify_project_build_artifacts(result)
    message = projects.format_project_build_result(
        result, title="Failed site", workspace=str(workspace), team="Studio team"
    )
    assert check["ok"] is False
    assert check["existing_files"] == ["index.html"]
    assert "NOT verified as complete" in message
    assert "syntax_or_builder_check_failed" in message


def test_project_completion_rejects_unsafe_artifact_paths(tmp_path):
    workspace = tmp_path / "site"
    workspace.mkdir()
    outside = tmp_path / "outside.html"
    outside.write_text("<main>Not inside the project workspace</main>", encoding="utf-8")
    result = _accepted_result(workspace)
    result["acceptance"]["verified_files"] = ["../outside.html"]

    check = projects.verify_project_build_artifacts(result)
    assert check["ok"] is False
    assert "unsafe_artifact_path" in check["errors"]
    assert check["verified_files"] == []
