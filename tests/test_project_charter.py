from __future__ import annotations

import json
from pathlib import Path


def test_draft_charter_pdf_is_registered_separately_from_input_references(tmp_path):
    from core.studio.project_charter import write_project_charter_artifacts, load_project_charter

    source = tmp_path / "user-blueprint.pdf"
    source.write_bytes(b"user source must not be moved or overwritten")
    source_hash = __import__("hashlib").sha256(source.read_bytes()).hexdigest()
    project = {
        "id": "project-1",
        "title": "Satkhira Fisheries Dashboard",
        "intro": "Track daily fish stock and sales.",
        "files": [str(source)],
    }
    charter = {
        "schema_version": 1,
        "charter_revision": 1,
        "approval_status": "draft",
        "original_title": project["title"],
        "refined_title": "Satkhira Fisheries Dashboard",
        "original_introduction": project["intro"],
        "refined_introduction": project["intro"],
        "project_goal": "Track stock and sales by day.",
        "target_audience": "Local fish-market operators",
        "domain_summary": "A local-first operational dashboard.",
        "in_scope": ["Daily stock and sales entry"],
        "out_of_scope": ["Online payments"],
        "required_deliverables": ["Responsive web dashboard"],
        "acceptance_criteria": ["Daily totals can be reviewed."],
        "performance_baseline": (
            "Metric: p95 render time\nBaseline: 420 ms\n"
            "Method: python -m pytest tests/perf/test_render.py -q\n"
            "Evidence: project_attachments/evidence/render-baseline.txt"
        ),
        "requirements": [{
            "statement": "Keep the stock table exportable.",
            "filename": "user-blueprint.pdf",
            "page_number": 2,
            "sha256": "a" * 64,
        }],
        "source_citations": [{
            "claim": "Daily sales must be tracked.",
            "filename": "user-blueprint.pdf",
            "page_number": 2,
            "sha256": "a" * 64,
        }],
        "agent_goal_roster": [{
            "agent_id": "code_engineer",
            "mission": "Implement the approved dashboard.",
            "owned_scope": "src/ and tests/",
        }],
        "risks": ["Data-entry errors"],
        "open_questions": ["Should stock changes be reversible?"],
        "reference_sources": [{
            "filename": "user-blueprint.pdf",
            "sha256": "a" * 64,
            "size_bytes": 999,
            "page_count": 3,
            "status": "ready",
        }],
    }
    inventory = [{
        "path": str(source),
        "filename": source.name,
        "sha256": "a" * 64,
        "size_bytes": 999,
        "page_count": 3,
        "status": "ready",
    }]

    result = write_project_charter_artifacts(project, tmp_path / "workspace", charter, inventory)
    assert Path(result["blueprint_pdf_path"]).is_file()
    assert result["blueprint_pdf_page_count"] >= 1
    assert result["blueprint_pdf_sha256"]
    assert project["files"] == [str(source)]
    assert project["charter_status"] == "draft"
    assert result["charter"]["approval_status"] == "draft"
    charter_markdown = Path(result["charter_markdown_path"]).read_text(encoding="utf-8")
    assert "Optional performance baseline" in charter_markdown
    assert "Baseline: 420 ms" in charter_markdown

    attachments = project["project_attachments"]
    generated_pdf = next(item for item in attachments if item["kind"] == "generated_blueprint")
    input_ref = next(item for item in attachments if item["kind"] == "input_reference")
    assert generated_pdf["status"] == "draft"
    assert generated_pdf["relative_path"].endswith("project_blueprint-v1.pdf")
    assert input_ref["sha256"] == "a" * 64
    assert input_ref["relative_path"] == ""

    manifest_path = Path(result["manifest_path"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["approval_status"] == "draft"
    assert any(item["kind"] == "generated_blueprint" for item in manifest["attachments"])
    assert load_project_charter(tmp_path / "workspace", project["charter_path"])["project_id"] == "project-1"
    assert source.is_file()
    assert __import__("hashlib").sha256(source.read_bytes()).hexdigest() == source_hash


def test_draft_charter_citations_render_with_filename_and_page():
    from core.studio.project_charter import render_charter_markdown

    markdown = render_charter_markdown({
        "charter_revision": 4,
        "approval_status": "draft",
        "original_title": "Original",
        "source_citations": [{
            "claim": "The user requires Bengali language support.",
            "filename": "brief.pdf",
            "page_number": 12,
        }],
    })
    assert "page 12" in markdown
    assert "brief.pdf" in markdown
    assert "This is a draft" in markdown
