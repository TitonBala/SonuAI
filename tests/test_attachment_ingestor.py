from __future__ import annotations

import hashlib
from pathlib import Path


def _write_pdf(path: Path, page_texts: list[str]) -> None:
    from reportlab.pdfgen import canvas

    document = canvas.Canvas(str(path))
    for text in page_texts:
        if text:
            document.drawString(72, 750, text)
        document.showPage()
    document.save()


def test_long_pdf_retrieval_finds_middle_fact_and_keeps_first_last_page_citations(tmp_path):
    from core.studio.attachment_ingestor import ingest_reference, retrieve_chunks, format_retrieved_context

    pages = [f"General project material on page {number}." for number in range(1, 106)]
    pages[0] = "FIRST_PAGE_REQUIRED_FEATURE: offline login must remain available."
    pages[52] = "UNIQUE_REQUIREMENT_HARBOR_TIDE_TABLE: export all daily tide observations."
    pages[-1] = "LAST_PAGE_REQUIRED_FEATURE: preserve the Bengali language option."
    pdf = tmp_path / "long-blueprint.pdf"
    _write_pdf(pdf, pages)
    original_hash = hashlib.sha256(pdf.read_bytes()).hexdigest()

    index = ingest_reference(pdf, chunk_chars=256, overlap=32)
    assert index["status"] == "ready"
    assert index["page_count"] == 105
    assert index["sha256"] == original_hash

    matched = retrieve_chunks(
        "UNIQUE_REQUIREMENT_HARBOR_TIDE_TABLE",
        index["chunks"],
        max_chunks=8,
        max_context_chars=3000,
    )
    assert any(chunk["page_number"] == 53 and "HARBOR_TIDE_TABLE" in chunk["text"] for chunk in matched)

    edge_chunks = retrieve_chunks(
        "project requirements",
        index["chunks"],
        max_chunks=4,
        max_context_chars=2000,
        include_page_edges=True,
    )
    context = format_retrieved_context(edge_chunks)
    assert "page 1" in context and "FIRST_PAGE_REQUIRED_FEATURE" in context
    assert "page 105" in context and "LAST_PAGE_REQUIRED_FEATURE" in context
    assert "HARBOR_TIDE_TABLE" not in context
    assert hashlib.sha256(pdf.read_bytes()).hexdigest() == original_hash


def test_reference_ingestor_reports_scanned_pdf_without_ocr(tmp_path):
    from core.studio.attachment_ingestor import ingest_reference

    pdf = tmp_path / "scanned.pdf"
    _write_pdf(pdf, [""])
    result = ingest_reference(pdf)
    assert result["status"] == "no_extractable_text"
    assert result["chunks"] == []
    assert any("OCR/cloud processing was not started" in str(error) for error in result["errors"])


def test_reference_ingestor_reports_oversized_and_missing_inputs(tmp_path):
    from core.studio.attachment_ingestor import ingest_reference

    text = tmp_path / "large.txt"
    text.write_text("0123456789", encoding="utf-8")
    assert ingest_reference(text, max_bytes=4)["status"] == "oversized"
    assert ingest_reference(tmp_path / "missing.pdf")["status"] == "missing"
