from __future__ import annotations

from pathlib import Path

import pytest


def _write_pdf(path: Path, page_texts: list[str]) -> None:
    from reportlab.pdfgen import canvas

    document = canvas.Canvas(str(path))
    for text in page_texts:
        if text:
            document.drawString(72, 750, text)
        document.showPage()
    document.save()


def test_page_extraction_keeps_one_based_citation_numbers_and_omits_blank_pages(tmp_path):
    from actions import pdf_reader

    pdf = tmp_path / "blueprint.pdf"
    _write_pdf(pdf, ["FIRST_PAGE_REQUIREMENT", "", "THIRD_PAGE_REQUIREMENT"])

    pages = pdf_reader.extract_pages(pdf)
    assert [page["page_number"] for page in pages] == [1, 2, 3]
    assert "FIRST_PAGE_REQUIREMENT" in pages[0]["text"]
    assert pages[1]["text"] == ""
    assert "THIRD_PAGE_REQUIREMENT" in pages[2]["text"]
    assert all(page["error"] == "" for page in pages)

    cited_text = pdf_reader.extract_text(pdf)
    assert "[PAGE 1]" in cited_text
    assert "[PAGE 2]" not in cited_text
    assert "[PAGE 3]" in cited_text
    assert "THIRD_PAGE_REQUIREMENT" in cited_text


def test_project_reference_reads_pdf_pages_with_citations(tmp_path):
    import projects

    pdf = tmp_path / "source-blueprint.pdf"
    _write_pdf(pdf, ["REQUIREMENT_FROM_PAGE_ONE", "REQUIREMENT_FROM_PAGE_TWO"])
    log_messages: list[str] = []
    budget = [20_000]

    reference = projects._read_reference(str(pdf), log_messages.append, budget)

    assert "[PAGE 1]" in reference
    assert "REQUIREMENT_FROM_PAGE_ONE" in reference
    assert "[PAGE 2]" in reference
    assert "REQUIREMENT_FROM_PAGE_TWO" in reference
    assert "REFERENCE FILE: source-blueprint.pdf" in reference
    assert budget[0] < 20_000
    assert not any("extraction unavailable" in message for message in log_messages)


def test_scanned_or_empty_pdf_is_reported_without_ocr_or_cloud_fallback(tmp_path):
    import projects

    pdf = tmp_path / "scan.pdf"
    _write_pdf(pdf, [""])
    log_messages: list[str] = []
    budget = [10_000]

    reference = projects._read_reference(str(pdf), log_messages.append, budget)

    assert reference == ""
    assert budget == [10_000]
    assert any("no extractable text" in message for message in log_messages)
    assert any("no OCR/cloud processing was started" in message for message in log_messages)


def test_missing_pdf_parser_fails_explicitly(monkeypatch, tmp_path):
    from actions import pdf_reader

    monkeypatch.setattr(pdf_reader, "_PYPdf", False)
    with pytest.raises(RuntimeError, match="pypdf is not installed"):
        pdf_reader.extract_pages(tmp_path / "unused.pdf")


def test_page_extraction_reports_individual_page_errors(monkeypatch, tmp_path):
    from actions import pdf_reader

    class BrokenPage:
        def extract_text(self):
            raise ValueError("page decoder failed")

    class FakeReader:
        pages = [BrokenPage()]

    monkeypatch.setattr(pdf_reader, "_PYPdf", True)
    monkeypatch.setattr(pdf_reader, "PdfReader", lambda _path: FakeReader())

    pages = pdf_reader.extract_pages(tmp_path / "synthetic.pdf")
    assert pages == [{
        "page_number": 1,
        "text": "",
        "error": "page decoder failed",
    }]
