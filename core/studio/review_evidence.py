"""Evidence-bound Reviewer report parsing for Project Studio."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def parse_review_report(
    raw: str,
    workspace: str | Path,
    *,
    known_paths: list[str],
    require_builder_evidence: bool = True,
    builder_report: str = "",
    allow_legacy_approved: bool = False,
) -> dict[str, Any]:
    """Return a normalized review report; bare APPROVED is never production evidence."""
    text = str(raw or "").strip()
    if allow_legacy_approved and text.upper().startswith("APPROVED"):
        return {
            "status": "pass",
            "findings": [],
            "evidence_refs": ["legacy_mock_transport"],
            "legacy_mock": True,
            "error": "",
        }

    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        return {"status": "review_needed", "findings": [], "evidence_refs": [], "error": "Reviewer did not return a structured evidence report."}
    try:
        payload = json.loads(match.group(0))
    except Exception:
        return {"status": "review_needed", "findings": [], "evidence_refs": [], "error": "Reviewer report JSON is invalid."}
    if not isinstance(payload, dict):
        return {"status": "review_needed", "findings": [], "evidence_refs": [], "error": "Reviewer report is not an object."}
    status = str(payload.get("status") or "").strip().lower()
    if status not in {"pass", "review_needed"}:
        return {"status": "review_needed", "findings": [], "evidence_refs": [], "error": "Reviewer status is missing or unsupported."}
    findings = payload.get("findings")
    evidence = payload.get("evidence_refs")
    if not isinstance(findings, list) or not isinstance(evidence, list):
        return {"status": "review_needed", "findings": [], "evidence_refs": [], "error": "Reviewer findings and evidence_refs must be arrays."}

    known = {str(item).replace("\\", "/").casefold() for item in known_paths if str(item).strip()}
    clean_findings = []
    for item in findings[:100]:
        if not isinstance(item, dict):
            return {"status": "review_needed", "findings": [], "evidence_refs": [], "error": "Reviewer finding is malformed."}
        path = str(item.get("path") or "").replace("\\", "/").strip()
        normalized = Path(path)
        if normalized.is_absolute() or ".." in normalized.parts or path.casefold() not in known:
            return {"status": "review_needed", "findings": [], "evidence_refs": [], "error": "Reviewer finding names an unknown or unsafe path."}
        if not str(item.get("summary") or "").strip() or not str(item.get("evidence") or "").strip():
            return {"status": "review_needed", "findings": [], "evidence_refs": [], "error": "Reviewer findings require a concrete summary and evidence."}
        clean_findings.append({
            "path": path,
            "severity": str(item.get("severity") or "medium")[:40],
            "summary": str(item.get("summary") or "")[:500],
            "evidence": str(item.get("evidence") or "")[:800],
        })

    ws = Path(workspace).resolve()
    clean_evidence = []
    for raw_ref in evidence[:100]:
        ref = str(raw_ref or "").strip().replace("\\", "/")
        if not ref:
            continue
        p_ref = Path(ref)
        if p_ref.is_absolute() or ".." in p_ref.parts:
            return {"status": "review_needed", "findings": [], "evidence_refs": [], "error": "Reviewer evidence path is unsafe."}
        target = (ws / p_ref).resolve()
        try:
            target.relative_to(ws)
        except ValueError:
            return {"status": "review_needed", "findings": [], "evidence_refs": [], "error": "Reviewer evidence path escapes the workspace."}
        if not target.is_file() or target.is_symlink():
            return {"status": "review_needed", "findings": [], "evidence_refs": [], "error": f"Reviewer evidence file is missing: {ref}"}
        clean_evidence.append(p_ref.as_posix())

    if status == "pass":
        if clean_findings:
            return {"status": "review_needed", "findings": clean_findings, "evidence_refs": clean_evidence, "error": "A pass report cannot include unresolved findings."}
        if require_builder_evidence:
            if "sonuai_build_check.md" not in {item.casefold() for item in clean_evidence}:
                return {"status": "review_needed", "findings": clean_findings, "evidence_refs": clean_evidence, "error": "Pass report must cite sonuai_build_check.md."}
            if not str(builder_report or "").strip():
                return {"status": "review_needed", "findings": clean_findings, "evidence_refs": clean_evidence, "error": "Builder produced no verification evidence."}
    elif not clean_findings:
        return {"status": "review_needed", "findings": [], "evidence_refs": clean_evidence, "error": "Review-needed report must identify at least one finding."}

    return {"status": status, "findings": clean_findings, "evidence_refs": clean_evidence, "error": ""}
