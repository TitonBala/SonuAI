"""Domain Gold Skill Packs & Few-Shot Agent Training Rubrics (`v2.5.4`).

Upgrades all 12 SONU AI Studio Specialist Agents with concrete domain architecture standards,
visual/UX design systems, retention storytelling structures, executive Office formula rubrics,
and resilient multi-file output parsing (Zero Local LLM / Zero Bloat).
"""
from __future__ import annotations

import json
import re
from typing import Any


STAGE_SKILL_PACKS: dict[str, str] = {
    "planner": (
        "\n[GOLD ARCHITECT TRAINING RUBRIC — v2.5.4]\n"
        "- Design modern, high-craft interfaces (Bento cards, subtle glassmorphism, crisp spacing >= 16px, WCAG AA contrast >= 4.5:1).\n"
        "- Include rich domain-authentic sample datasets (8–12 realistic items, metrics, categories) — NEVER generic 'Item 1 / Test'.\n"
        "- Specify complete interactive user flows: live search, category filter pills, detail modal/drawer, form validation, toast feedback, and localStorage/SQLite persistence.\n"
    ),
    "coder": (
        "\n[GOLD PRINCIPAL ENGINEER TRAINING RUBRIC — v2.5.4]\n"
        "- Write complete, production-grade code for EVERY required file — ZERO truncation, ZERO 'TODO', ZERO 'Lorem ipsum', ZERO dead buttons.\n"
        "- CSS Excellence: define `:root` color/spacing/radius tokens, smooth `0.18s ease` hover/focus states, responsive `@media (max-width: 768px)` rules, and clean Unicode font stack (`'Inter', 'Segoe UI', 'Hind Siliguri', 'Nirmala UI', sans-serif`).\n"
        "- JS/Python Excellence: wire every button, search box, filter chip, modal close (`Escape` + backdrop click), and state persistence cleanly with defensive null checks.\n"
    ),
    "reviewer": (
        "\n[GOLD QA & VISUAL CRITIC RUBRIC — v2.5.4]\n"
        "- Reject any file containing truncated functions, unwired event listeners, broken relative asset paths, poor contrast, overlapping headers, or placeholder dummy text.\n"
        "- Provide exact file-by-file surgical defect lines for Fixer when anything falls below commercial SaaS quality.\n"
    ),
    "fixer": (
        "\n[GOLD SELF-HEALING REFACTOR RUBRIC — v2.5.4]\n"
        "- Fix 100% of reported syntax, DOM, asset-link, and UX layout issues while preserving all working features and complete file contents.\n"
    ),
    "video_storyboard": (
        "\n[GOLD CINEMA & REELS STORYBOARD RUBRIC — v2.5.4]\n"
        "- Scene 1 (0–3s): High-impact Pattern-Interrupt Visual Hook + punchy headline (< 7 words).\n"
        "- Scenes 2–4: Escalating visual storytelling with concrete camera motion (dolly-in, parallax pan, dramatic rim lighting), cohesive color palette, and beat-synced transitions.\n"
        "- Final Scene: Memorable payoff + crisp Call-To-Action frame.\n"
    ),
    "image_brief": (
        "\n[GOLD ART DIRECTION & PHOTOGRAPHY RUBRIC — v2.5.4]\n"
        "- Specify exact subject focal point, lens & aperture aesthetic (e.g., 85mm f/1.4 portrait or 24mm architectural wide), three-point cinematic lighting (warm key, cool rim, volumetric haze), rich material textures, and balanced rule-of-thirds composition.\n"
    ),
    "office_planner": (
        "\n[GOLD EXECUTIVE OFFICE DELIVERABLE RUBRIC — v2.5.4]\n"
        "- Excel (.xlsx): Include KPI summary header, structured data rows with realistic domain figures, real Excel formulas (`=SUM(...)`, `=AVERAGE(...)`, `=IF(...)`), number/currency formatting, and chart-ready series.\n"
        "- PowerPoint (.pptx): Follow 1-idea-per-slide executive layout (bold insight title, 3–4 concise high-signal bullets or KPI callouts, clean visual balance — never walls of text).\n"
        "- Word (.docx): Executive Summary, structured headings, comparison tables, actionable recommendations, and clean typography.\n"
    ),
    "social_agent": (
        "\n[GOLD VIRAL CONTENT & COPYWRITING RUBRIC — v2.5.4]\n"
        "- Open with a scroll-stopping 1-line curiosity/value hook, deliver concrete scannable insights (short punchy lines), match platform-native tone, and end with an authentic engagement prompt + 5–8 targeted hashtags.\n"
    ),
}


def enrich_studio_system_prompt(stage: str, system_prompt: str) -> str:
    """Append the curated Domain Gold Skill Pack for `stage` if not already present."""
    base = str(system_prompt or "")
    st = (stage or "").strip().lower()
    pack = STAGE_SKILL_PACKS.get(st, "")
    if not pack:
        for k, v in STAGE_SKILL_PACKS.items():
            if k in st:
                pack = v
                break
    if pack and "[GOLD " not in base:
        return base + pack
    return base


_DELIM_FILE_RE = re.compile(
    r"===FILE:\s*([^\r\n=]+?)\s*===\r?\n(.*?)(?=\r?\n===END_FILE===|\r?\n===FILE:|\Z)",
    re.DOTALL,
)


def parse_agent_files_flexible(raw_text: str) -> list[dict[str, str]]:
    """Parse multi-file agent output from either `===FILE: path===` blocks OR JSON `{"files":[...]}`."""
    txt = str(raw_text or "").strip()
    if not txt:
        return []

    if "===FILE:" in txt:
        out: list[dict[str, str]] = []
        for m in _DELIM_FILE_RE.finditer(txt):
            p = m.group(1).strip().strip("`\"'")
            c = m.group(2)
            if p and c is not None:
                out.append({"path": p, "content": c})
        if out:
            return out

    # Strip optional markdown code fences around JSON
    cleaned = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    for candidate in (cleaned, txt):
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start >= 0 and end > start:
            try:
                obj: Any = json.loads(candidate[start : end + 1])
                if isinstance(obj, dict) and isinstance(obj.get("files"), list):
                    return [
                        {"path": str(it.get("path") or "").strip(), "content": str(it.get("content") or "")}
                        for it in obj["files"]
                        if isinstance(it, dict) and str(it.get("path") or "").strip()
                    ]
            except Exception:
                continue
    return []
