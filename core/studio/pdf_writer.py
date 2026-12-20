"""Consent-free local PDF rendering for requested Office deliverables.

This module never calls a provider, downloads fonts, or installs system tools.
Bengali/Hindi content requires an installed Unicode TTF with shaping support;
when that prerequisite is missing, PDF generation fails closed instead of
silently replacing glyphs. Visual rendering still needs target-OS acceptance.
"""
from __future__ import annotations

import html
import os
import re
import sys
from pathlib import Path
from typing import Iterable


def _font_candidates() -> Iterable[Path]:
    env_path = str(os.environ.get("SONUAI_PDF_FONT") or "").strip()
    if env_path:
        yield Path(env_path).expanduser()
    if os.name == "nt":
        root = Path(os.environ.get("WINDIR") or r"C:\Windows") / "Fonts"
        for name in (
            "Nirmala.ttf", "NirmalaB.ttf", "NirmalaUI.ttf", "NirmalaUIB.ttf",
            "NotoSansBengali-Regular.ttf", "NotoSansBengali-Bold.ttf",
            "NotoSansDevanagari-Regular.ttf", "NotoSansDevanagari-Bold.ttf",
        ):
            yield root / name
    else:
        for raw in (
            "/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansBengali-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        ):
            yield Path(raw)


def _register_font(has_complex_script: bool) -> str:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    if not has_complex_script:
        return "Helvetica"
    candidates = [p for p in _font_candidates() if p.is_file()]
    if not candidates:
        raise RuntimeError(
            "A Bengali/Hindi-capable system font is required for PDF output; "
            "install Nirmala UI or Noto Sans Bengali, then retry."
        )
    for idx, font_path in enumerate(candidates):
        name = f"SonuUnicode{idx}"
        try:
            # ReportLab's shaping-capable TTFont path is required for Indic
            # conjuncts and vowel marks. Do not silently downgrade to unshaped text.
            pdfmetrics.registerFont(TTFont(name, str(font_path), shapable=True))
            return name
        except Exception:
            continue
    raise RuntimeError(
        "No installed Unicode font could be registered with complex-script shaping; "
        "PDF output was not written."
    )


def _paragraph(text: str, style):
    from reportlab.platypus import Paragraph
    safe = html.escape(str(text or "")).replace("\n", "<br/>")
    return Paragraph(safe, style)


def write_pdf_report(
    output: Path | str,
    title: str,
    brief: str,
    body: str,
    *,
    language_text: str = "",
) -> Path:
    """Render an executive report PDF and verify its page count and extractable text."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Spacer
    from pypdf import PdfReader

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    all_text = "\n".join((title or "", brief or "", body or "", language_text or ""))
    complex_script = bool(re.search(r"[\u0980-\u09ff\u0900-\u097f]", all_text))
    font_name = _register_font(complex_script)

    title_style = ParagraphStyle(
        "SonuTitle", fontName=font_name, fontSize=20, leading=27,
        textColor=colors.HexColor("#172554"), alignment=TA_LEFT, spaceAfter=12,
    )
    heading_style = ParagraphStyle(
        "SonuHeading", fontName=font_name, fontSize=14, leading=19,
        textColor=colors.HexColor("#1d4ed8"), spaceBefore=8, spaceAfter=6,
    )
    body_style = ParagraphStyle(
        "SonuBody", fontName=font_name, fontSize=10.5, leading=15,
        textColor=colors.HexColor("#172033"), spaceAfter=6,
    )
    bullet_style = ParagraphStyle(
        "SonuBullet", parent=body_style, leftIndent=13 * mm,
        firstLineIndent=-5 * mm, bulletIndent=5 * mm,
    )
    doc = SimpleDocTemplate(
        str(output), pagesize=A4,
        rightMargin=19 * mm, leftMargin=19 * mm,
        topMargin=18 * mm, bottomMargin=18 * mm,
        title=(title or "SonuAI Report")[:200],
        author="SonuAI Office Specialist",
    )
    story = [_paragraph(title or "Report", title_style)]
    if brief.strip():
        story.append(_paragraph(brief.strip(), body_style))
        story.append(Spacer(1, 4 * mm))
    for raw_line in (body or "").splitlines():
        line = raw_line.strip()
        if not line:
            story.append(Spacer(1, 2 * mm))
        elif line.startswith("### "):
            story.append(_paragraph(line[4:], heading_style))
        elif line.startswith("## "):
            story.append(_paragraph(line[3:], heading_style))
        elif line.startswith("# "):
            story.append(_paragraph(line[2:], heading_style))
        elif line.startswith(("- ", "* ", "• ")):
            story.append(_paragraph("• " + line[2:], bullet_style))
        else:
            story.append(_paragraph(line, body_style))
    doc.build(story)

    if not output.is_file() or output.stat().st_size < 128:
        output.unlink(missing_ok=True)
        raise RuntimeError("PDF writer produced no valid non-empty file.")
    try:
        reader = PdfReader(str(output), strict=False)
        if not reader.pages:
            raise ValueError("PDF has no pages")
        extracted = "\n".join((page.extract_text() or "") for page in reader.pages[:80])
        if complex_script and re.search(r"[\u0980-\u09ff\u0900-\u097f]", all_text) and not re.search(
            r"[\u0980-\u09ff\u0900-\u097f]", extracted
        ):
            raise ValueError("PDF text extraction lost Bengali/Hindi glyph mappings")
    except Exception as exc:
        output.unlink(missing_ok=True)
        raise RuntimeError(f"Generated PDF failed structural/text verification: {type(exc).__name__}") from exc
    return output
