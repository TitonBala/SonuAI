from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from core.studio.agent_protocol import make_agent_result, validate_deliverables
from core.studio.task_contract import (
    build_task_contract,
    format_contract_prompt,
    validate_task_deliverables,
)


def _docx(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "word/document.xml",
            "<?xml version='1.0' encoding='UTF-8'?>"
            "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
        )


def test_task_contract_freezes_brief_latest_instruction_and_exact_office_formats():
    project = {
        "id": "p-1",
        "title": "Satkhira fisheries sales",
        "intro": "Prepare a Word report and Excel workbook about sales for the fisheries shop.",
        "last_task": "Only the requested Word report and Excel workbook; no PDF or slides.",
        "project_kind": "auto",
    }
    contract = build_task_contract(project, modalities={"office"})

    assert contract.brief_verbatim == project["intro"]
    assert contract.latest_instruction == project["last_task"]
    assert contract.required_deliverables == (".docx", ".xlsx")
    assert contract.explicit_formats == (".docx", ".xlsx")
    assert contract.allowed_extensions == (".docx", ".xlsx")
    assert contract.visual_assets_allowed is False
    with pytest.raises((AttributeError, TypeError)):
        contract.title = "mutated"

    prompt = format_contract_prompt(contract)
    assert project["intro"] in prompt
    assert project["last_task"] in prompt
    assert "no PDF" in prompt


def test_approved_charter_outputs_and_acceptance_criteria_are_frozen_into_task_contract():
    project = {
        "id": "charter-contract-1",
        "title": "Northstar",
        "intro": "Prepare a concise project report.",
        "project_kind": "office_docs",
    }
    charter = {
        "charter_revision": 3,
        "original_title": "Northstar",
        "refined_title": "Northstar Quarterly Report",
        "required_deliverables": ["reports/Northstar.docx", "PDF investor summary"],
        "acceptance_criteria": [
            "The report includes the approved quarterly totals.",
            "The PDF is searchable and page text is extractable.",
        ],
        "performance_baseline": (
            "Metric: render time\nBaseline: 420 ms\n"
            "Method: python -m pytest tests/perf/test_render.py -q\n"
            "Evidence: project_attachments/evidence/render-baseline.txt"
        ),
    }
    contract = build_task_contract(project, modalities={"office"}, charter=charter)

    assert contract.topic_anchor == "Northstar Quarterly Report"
    assert contract.required_deliverables == ("reports/Northstar.docx", ".pdf")
    assert contract.allowed_extensions == (".docx", ".pdf")
    assert contract.charter_revision == 3
    assert len(contract.charter_acceptance_criteria) == 2
    assert "Baseline: 420 ms" in contract.charter_performance_baseline
    prompt = format_contract_prompt(contract)
    assert "Approved Charter revision: 3" in prompt
    assert "approved quarterly totals" in prompt
    newer = build_task_contract(project, modalities={"office"}, charter={**charter, "charter_revision": 4})
    assert newer.contract_id != contract.contract_id


def test_latest_explicit_scope_switch_beats_old_project_domain():
    from core.studio.domain_agents import classify_primary_domain
    from core.studio.media_apk_engine import detect_project_modalities

    existing = {
        "title": "Bakery website",
        "intro": "Build a full bakery website with ordering and an admin panel.",
        "project_kind": "web_site",
        "last_task": "Now only create a bakery logo; no website update.",
        "files": [],
    }
    assert classify_primary_domain(existing)[0] == "image"
    assert detect_project_modalities(existing) == {"image"}

    ordinary_update = {
        **existing,
        "last_task": "Add a logo to the existing website navigation.",
    }
    assert classify_primary_domain(ordinary_update)[0] == "code"
    assert "code" in detect_project_modalities(ordinary_update)


def test_task_acceptance_rejects_wrong_domain_and_unrequested_office_file(tmp_path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    docx_path = ws / "sales_report.docx"
    _docx(docx_path, "Satkhira fisheries sales report")
    pdf_path = ws / "extra.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n" + b"x" * 128)

    project = {
        "id": "p-2",
        "title": "Satkhira fisheries sales",
        "intro": "Write a Word report on Satkhira fisheries sales.",
        "last_task": "Create only the Word report, no PDF.",
        "project_kind": "office_docs",
    }
    contract = build_task_contract(project, modalities={"office"})
    result = validate_task_deliverables(
        ws,
        ["sales_report.docx", "extra.pdf"],
        contract,
    )
    assert result["verified_files"] == ["sales_report.docx"]
    assert result["unrequested_artifacts"] == ["extra.pdf"]
    assert "unrequested_or_wrong_domain_artifacts" in result["errors"]
    assert result["topic_check"]["state"] == "pass"
    assert result["ok"] is False

    image_path = ws / "poster.png"
    image_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 256)
    code_contract = build_task_contract(
        {"title": "Fisheries inventory app", "intro": "Build a fisheries inventory app"},
        modalities={"code"},
    )
    wrong_domain = validate_task_deliverables(ws, ["poster.png"], code_contract)
    assert wrong_domain["verified_files"] == []
    assert "poster.png" in wrong_domain["unrequested_artifacts"]
    assert wrong_domain["ok"] is False


def test_bare_extension_is_required_and_requested_visual_paths_must_exist(tmp_path):
    ws = tmp_path / "acceptance"
    ws.mkdir()
    banner = ws / "banner.png"
    banner.write_bytes(b"\x89PNG\r\n\x1a\n" + b"pixels" * 64)
    image_contract = build_task_contract(
        {"title": "Satkhira banner", "intro": "Create a banner for Satkhira"},
        modalities={"image"},
    )
    image_result = validate_task_deliverables(ws, ["banner.png"], image_contract)
    assert image_result["missing_required_deliverables"] == []

    code_contract = build_task_contract(
        {
            "title": "Bakery website",
            "intro": "Build a bakery website with a logo.",
        },
        modalities={"code"},
    )
    assert code_contract.visual_asset_paths
    (ws / "index.html").write_text("<html><body>Bakery</body></html>", encoding="utf-8")
    code_result = validate_task_deliverables(ws, ["index.html"], code_contract)
    assert set(code_result["missing_required_deliverables"]) == set(code_contract.visual_asset_paths)
    assert code_result["ok"] is False


def test_worker_result_carries_contract_id_and_checks_domain_extension(tmp_path):
    ws = tmp_path / "worker"
    ws.mkdir()
    (ws / "render.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"pixels" * 40)
    (ws / "wrong.html").write_text("<p>not an image</p>", encoding="utf-8")

    result = make_agent_result(
        "image",
        ws,
        ["render.png", "wrong.html"],
        expected_domain="image",
        task_contract_id="stc_test_contract",
    )
    assert result["ok"] is True
    assert result["verified_files"] == ["render.png"]
    assert result["task_contract_id"] == "stc_test_contract"
    assert validate_deliverables(ws, ["wrong.html"], expected_domain="image") == []


@pytest.mark.parametrize(
    ("returned_domain", "returned_contract_id", "expected_reason"),
    [
        ("image", "stc_wrong_contract", "task_contract_id_mismatch"),
        ("code", "", "worker_domain_mismatch"),
    ],
)
def test_worker_parent_rejects_wrong_contract_identity_or_domain(
    tmp_path, monkeypatch, returned_domain, returned_contract_id, expected_reason
):
    from core.studio import worker_pool

    ws = tmp_path / "ipc-worker"
    ws.mkdir()
    (ws / "render.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"rendered-pixels" * 16)
    project = {"title": "Satkhira poster", "intro": "Create a poster", "project_kind": "image_studio"}
    contract = build_task_contract(project, modalities={"image"})
    project["_task_contract"] = contract.to_dict()

    payload = {
        "ok": True,
        "domain": returned_domain,
        "artifacts": ["render.png"],
        "verified_files": ["render.png"],
        "task_contract_id": returned_contract_id or contract.contract_id,
    }
    line = worker_pool._LOG_PREFIX + json.dumps({"type": "result", "data": payload}) + "\n"

    class _FakeProc:
        stdout = io.StringIO(line)

        @staticmethod
        def poll():
            return 0

        @staticmethod
        def wait(timeout=None):
            return 0

    monkeypatch.setattr(worker_pool.subprocess, "Popen", lambda *_args, **_kwargs: _FakeProc())
    result = worker_pool.run_isolated_studio_task(
        "image",
        project,
        ws,
        prefer_subprocess=True,
        auto_retry_safe_mode=False,
    )
    assert result["ok"] is False
    assert result["error_reason"] == expected_reason


def test_requested_logo_contract_limits_asset_bridge_paths():
    from core.studio.asset_bridge import infer_default_visual_assets

    project = {
        "title": "Bakery website",
        "intro": "Create the bakery website and a logo.",
        "last_task": "Add the requested logo only.",
    }
    contract = build_task_contract(project, modalities={"code"})
    project["_task_contract"] = contract.to_dict()
    assets = infer_default_visual_assets(
        project,
        {
            "app_type": "web_site",
            "entry_point": "index.html",
            "required_files": ["index.html", "styles.css"],
            "visual_assets": ["assets/logo.svg", "assets/logo.png", "assets/hero.png", "assets/favicon.ico"],
        },
        p_kind="web_site",
    )
    paths = {item["path"] for item in assets}
    assert paths == {"assets/logo.svg", "assets/logo.png"}
    assert set(contract.visual_asset_paths) == paths


def test_unrequested_logo_and_hero_are_not_created_for_website_only():
    from core.studio.asset_bridge import infer_default_visual_assets

    project = {
        "title": "Bakery website",
        "intro": "Build a responsive bakery website.",
        "last_task": "No logo, icon, poster, or extra image.",
    }
    contract = build_task_contract(project, modalities={"code"})
    project["_task_contract"] = contract.to_dict()
    assert not contract.visual_assets_allowed
    assert infer_default_visual_assets(
        project,
        {"app_type": "web_site", "entry_point": "index.html", "required_files": ["index.html"], "visual_assets": ["assets/logo.svg"]},
        p_kind="web_site",
    ) == []


def test_missing_asset_healer_does_not_create_paths_outside_visual_contract(tmp_path):
    from core.studio.asset_bridge import heal_missing_code_visual_assets

    project = {
        "title": "Bakery website",
        "intro": "Build a bakery website with a logo.",
    }
    contract = build_task_contract(project, modalities={"code"})
    project["_task_contract"] = contract.to_dict()
    ws = tmp_path / "healer"
    ws.mkdir()
    html = (
        '<link rel="icon" href="assets/favicon.ico">'
        '<img src="assets/logo.svg"><img src="assets/hero.png">'
    )
    healed = heal_missing_code_visual_assets(
        project,
        ws,
        [{"path": "index.html", "content": html}],
        team_contract={"app_type": "web_site"},
        allow_cloud_diffusion=False,
    )
    assert healed == ["assets/logo.svg"]
    assert (ws / "assets/logo.svg").is_file()
    assert not (ws / "assets/favicon.ico").exists()
    assert not (ws / "assets/hero.png").exists()


def test_local_pdf_writer_generates_extractable_requested_pdf(tmp_path, monkeypatch):
    pytest.importorskip("reportlab")
    pytest.importorskip("pypdf")
    import core.studio.project_api_hub as api_hub
    from core.studio.media_apk_engine import run_office_and_draft_bundler

    monkeypatch.setattr(api_hub, "call_project_studio_llm", lambda **kwargs: "Quarterly sales increased in Satkhira fisheries.")
    project = {
        "id": "p-pdf",
        "title": "Satkhira fisheries sales",
        "intro": "Create a PDF report about Satkhira fisheries sales.",
        "last_task": "Create only a PDF report. Do not create Word or slides.",
        "project_kind": "office_docs",
        "_task_contract": build_task_contract(
            {
                "id": "p-pdf",
                "title": "Satkhira fisheries sales",
                "intro": "Create a PDF report about Satkhira fisheries sales.",
                "last_task": "Create only a PDF report. Do not create Word or slides.",
                "project_kind": "office_docs",
            },
            modalities={"office"},
        ).to_dict(),
    }
    ws = tmp_path / "pdf-workspace"
    created = run_office_and_draft_bundler(
        project,
        ws,
        modalities={"office"},
        log=lambda _msg: None,
    )
    assert created == ["Satkhira_fisheries_sales_Report.pdf"]
    pdf_path = ws / created[0]
    from pypdf import PdfReader
    assert len(PdfReader(str(pdf_path)).pages) == 1
    assert "Satkhira fisheries" in " ".join(p.extract_text() or "" for p in PdfReader(str(pdf_path)).pages)


def test_bengali_pdf_fails_closed_when_no_shaping_font_is_available(tmp_path, monkeypatch):
    pytest.importorskip("reportlab")
    pytest.importorskip("pypdf")
    from core.studio import pdf_writer

    monkeypatch.setattr(pdf_writer, "_font_candidates", lambda: ())
    output = tmp_path / "bangla.pdf"
    with pytest.raises(RuntimeError, match="font is required"):
        pdf_writer.write_pdf_report(output, "সাতক্ষীরা", "নদীভাঙন", "বাংলা প্রতিবেদন")
    assert not output.exists()
