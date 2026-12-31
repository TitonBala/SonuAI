"""Structured draft Charter and local Project attachment registration.

This module writes only inside a project's workspace. It never calls a model,
changes the user's original inputs, or treats a draft as approved.
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any


def _clean_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple, set)):
        return []
    return [str(item).strip() for item in value if str(item or "").strip()]


def _citation_label(item: dict[str, Any]) -> str:
    filename = Path(str(item.get("filename") or "source")).name
    page = item.get("page_number")
    return f"{filename}, page {page}" if page is not None else filename


def _format_citations(items: Any, claim_key: str) -> list[str]:
    if not isinstance(items, list):
        return []
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        claim = str(item.get(claim_key) or "").strip()
        if claim:
            rows.append(f"- {claim} — source: {_citation_label(item)}")
    return rows


def _introduction_preserved(original: Any, current: Any) -> bool:
    """True when the current intro still carries the Charter's original
    brief verbatim. The runtime appends build tasks / update briefs /
    reference notes to ``intro`` after Charter preparation (append-only
    growth keeps the original at the head) — that must not be treated
    as tampering. Rewriting or truncating the original still fails."""
    orig = str(original or "").strip()
    cur = str(current or "").strip()
    if not orig:
        return True
    return cur == orig or cur.startswith(orig)


def render_charter_markdown(charter: dict[str, Any]) -> str:
    title = str(charter.get("refined_title") or charter.get("original_title") or "Project Charter")
    sections: list[str] = [
        f"# Project Charter v{int(charter.get('charter_revision') or 1)} — {title}",
        f"- Status: **{str(charter.get('approval_status') or 'draft').upper()}**",
        f"- Project goal: {str(charter.get('project_goal') or 'Not specified')}",
        f"- Target audience: {str(charter.get('target_audience') or 'Not specified')}",
        "",
        "## Original and refined title",
        f"- Original: {str(charter.get('original_title') or '')}",
        f"- Proposed: {str(charter.get('refined_title') or charter.get('original_title') or '')}",
        "",
        "## Introduction",
        "### Original (verbatim)",
        str(charter.get("original_introduction") or "(none)"),
        "### Proposed refinement",
        str(charter.get("refined_introduction") or "(none)"),
        "",
        "## Research basis",
        str(charter.get("domain_summary") or "No source-grounded research summary was returned."),
    ]
    for heading, key in (
        ("In scope", "in_scope"),
        ("Out of scope", "out_of_scope"),
        ("Required deliverables", "required_deliverables"),
        ("Acceptance criteria", "acceptance_criteria"),
        ("Agent goal roster", "agent_goal_roster"),
        ("Risks", "risks"),
        ("Open questions", "open_questions"),
    ):
        sections.extend(["", f"## {heading}"])
        values = charter.get(key)
        if key == "agent_goal_roster" and isinstance(values, list):
            lines = []
            for item in values:
                if isinstance(item, dict):
                    lines.append(
                        f"- {item.get('agent_id', 'agent')}: {item.get('mission', '')} "
                        f"(owned scope: {item.get('owned_scope', 'not specified')})"
                    )
                elif str(item or "").strip():
                    lines.append(f"- {str(item).strip()}")
        else:
            lines = [f"- {item}" for item in _clean_list(values)]
        sections.extend(lines or ["- Not specified in this draft."])

    baseline = str(charter.get("performance_baseline") or "").strip()
    sections.extend([
        "",
        "## Optional performance baseline",
        baseline if baseline else "Not supplied; the Code Optimizer remains inactive until the user approves a measurable metric, baseline, method, and evidence reference.",
    ])
    sections.extend(["", "## Source-cited requirements"])
    requirements = _format_citations(charter.get("requirements"), "statement")
    sections.extend(requirements or ["- No verified source citations were returned."])
    sections.extend(["", "## Source map"])
    citations = _format_citations(charter.get("source_citations"), "claim")
    sections.extend(citations or ["- No verified source citations were returned."])
    sources = charter.get("reference_sources") if isinstance(charter.get("reference_sources"), list) else []
    if sources:
        sections.extend(["", "## Reference inventory"])
        for item in sources:
            if not isinstance(item, dict):
                continue
            pages = f", {item.get('page_count')} pages" if item.get("page_count") is not None else ""
            sections.append(
                f"- {Path(str(item.get('filename') or 'reference')).name}: "
                f"{item.get('status', 'unknown')}{pages}; SHA-256 `{item.get('sha256', '')}`"
            )
    sections.extend([
        "",
        "## Blueprint PDF",
        f"- Path: `{charter.get('blueprint_pdf_path') or 'not generated'}`",
        f"- Revision: {int(charter.get('charter_revision') or 1)}",
        f"- Status: {str(charter.get('approval_status') or 'draft').upper()}",
        "",
        "## Approval",
        (
            "The user approved this exact Charter revision."
            if str(charter.get("approval_status") or "draft").lower() == "approved"
            else "The user rejected this Charter revision."
            if str(charter.get("approval_status") or "draft").lower() == "rejected"
            else "This is a draft. Production project agents must not start until the user reviews and approves this exact revision."
        ),
    ])
    return "\n".join(sections).rstrip() + "\n"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def _input_attachment_refs(
    project: dict[str, Any],
    source_inventory: list[dict[str, Any]],
    project_id: str,
    revision: int,
    created_at: str,
) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    by_path = {
        str(item.get("path") or "").casefold(): item
        for item in source_inventory
        if isinstance(item, dict)
    }
    raw_files = project.get("files") or []
    if isinstance(raw_files, str):
        raw_files = [raw_files]
    for raw in raw_files if isinstance(raw_files, (list, tuple, set)) else []:
        path = Path(str(raw or "")).expanduser()
        meta = by_path.get(str(path).casefold(), {})
        digest = str(meta.get("sha256") or "")
        filename = str(meta.get("filename") or path.name or "reference")
        ref_id = f"input-{digest[:16]}" if digest else f"input-{uuid.uuid4().hex[:16]}"
        ext = path.suffix.lower()
        refs.append({
            "attachment_id": ref_id,
            "project_id": project_id,
            "kind": "input_reference",
            # Original inputs are intentionally not copied into the workspace.
            "relative_path": "",
            "display_name": filename,
            "media_type": mimetypes.guess_type(filename)[0] or "application/octet-stream",
            "sha256": digest,
            "size_bytes": int(meta.get("size_bytes") or 0),
            "page_count": meta.get("page_count"),
            "source_ref_ids": [],
            "charter_revision": revision,
            "status": str(meta.get("status") or "unavailable"),
            "created_by": "user",
            "created_at": created_at,
            "extension": ext,
        })
    return refs


def write_project_charter_artifacts(
    project: dict[str, Any],
    workspace: str | Path,
    charter: dict[str, Any],
    source_inventory: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Write draft Charter JSON/Markdown/Bengali-capable PDF and manifest locally."""
    root = Path(workspace).expanduser().resolve()
    if root == Path(root.anchor):
        raise PermissionError("Project workspace cannot be a filesystem root.")
    revision = max(1, int(charter.get("charter_revision") or 1))
    project_id = str(project.get("id") or "").strip()
    if not project_id:
        raise ValueError("A project id is required for Charter artifacts.")
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    folder = root / "project_attachments" / "blueprint"
    stem = f"project_blueprint-v{revision}"
    json_path = folder / f"project_charter-v{revision}.json"
    markdown_path = folder / f"PROJECT_CHARTER-v{revision}.md"
    pdf_path = folder / f"{stem}.pdf"
    attachments_dir = root / "project_attachments"
    if attachments_dir.is_symlink() or folder.is_symlink():
        raise PermissionError("Project attachment directory cannot be a symlink.")
    folder.mkdir(parents=True, exist_ok=True)
    folder.resolve().relative_to(root)
    from core.studio.ownership_guard import (
        acquire_write_lease,
        authorize_agent_write,
        release_write_lease,
        write_agent_text,
    )
    relative_paths = [path.relative_to(root).as_posix() for path in (json_path, markdown_path, pdf_path)]
    for relative_path in relative_paths:
        authorize_agent_write(root, "chief_researcher", relative_path)

    charter_record = dict(charter)
    charter_record["project_id"] = project_id
    charter_record["created_at"] = created_at
    charter_record["original_project_kind"] = str(project.get("project_kind") or project.get("app_kind") or "auto")
    charter_record["approval_status"] = "draft"
    charter_record["blueprint_pdf_path"] = pdf_path.relative_to(root).as_posix()
    markdown = render_charter_markdown(charter_record)

    brief = (
        f"Revision {revision} · DRAFT · Project goal: "
        f"{charter_record.get('project_goal') or 'Not specified'}"
    )
    from core.studio.pdf_writer import write_pdf_report
    pdf_lease = acquire_write_lease(root, project_id, "chief_researcher", relative_paths[2])
    render_path = pdf_path.with_name(pdf_path.stem + f".{uuid.uuid4().hex}.tmp.pdf")
    try:
        authorize_agent_write(root, "chief_researcher", render_path.relative_to(root).as_posix())
        write_pdf_report(
            render_path,
            f"Project Blueprint v{revision} — {charter_record.get('refined_title') or charter_record.get('original_title') or 'Project'}",
            brief,
            markdown.removeprefix(f"# Project Charter v{revision} — ").split("\n", 1)[-1],
            language_text=markdown,
        )

        from pypdf import PdfReader
        reader = PdfReader(str(render_path), strict=False)
        extracted = "\n".join((page.extract_text() or "") for page in reader.pages)
        expected = [
            "Project goal",
            "Acceptance criteria",
            "Source-cited requirements",
            "Approval",
        ]
        missing = [needle for needle in expected if needle.casefold() not in extracted.casefold()]
        if not reader.pages or missing:
            raise RuntimeError("Generated project blueprint PDF failed required-section verification.")
        os.replace(render_path, pdf_path)
    finally:
        render_path.unlink(missing_ok=True)
        release_write_lease(root, relative_paths[2], pdf_lease)

    pdf_hash = _sha256(pdf_path)
    charter_record["blueprint_pdf_sha256"] = pdf_hash
    charter_record["blueprint_pdf_page_count"] = len(reader.pages)
    write_agent_text(root, project_id, "chief_researcher", relative_paths[0], json.dumps(charter_record, ensure_ascii=False, indent=2) + "\n")
    write_agent_text(root, project_id, "chief_researcher", relative_paths[1], markdown)

    input_refs = _input_attachment_refs(
        project, source_inventory or [], project_id, revision, created_at
    )
    generated = []
    for path, kind, display_name, media_type in (
        (json_path, "charter_json", json_path.name, "application/json"),
        (markdown_path, "charter_markdown", markdown_path.name, "text/markdown"),
        (pdf_path, "generated_blueprint", pdf_path.name, "application/pdf"),
    ):
        relative = path.relative_to(root).as_posix()
        generated.append({
            "attachment_id": f"{kind}-v{revision}-{_sha256(path)[:12]}",
            "project_id": project_id,
            "kind": kind,
            "relative_path": relative,
            "display_name": display_name,
            "media_type": media_type,
            "sha256": _sha256(path),
            "size_bytes": path.stat().st_size,
            "page_count": len(reader.pages) if path == pdf_path else None,
            "source_ref_ids": [ref["attachment_id"] for ref in input_refs],
            "charter_revision": revision,
            "status": "draft",
            "created_by": "chief_researcher",
            "created_at": created_at,
        })

    manifest_path = root / "project_attachments" / "manifest.json"
    prior_attachments: list[dict[str, Any]] = []
    if manifest_path.is_file():
        try:
            prior_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if str(prior_manifest.get("project_id") or "") != project_id:
                raise PermissionError("Existing attachment manifest belongs to another project.")
            current_input_ids = {str(row.get("attachment_id") or "") for row in input_refs}
            for raw_item in prior_manifest.get("attachments") or []:
                if not isinstance(raw_item, dict):
                    continue
                item = dict(raw_item)
                item_revision = int(item.get("charter_revision") or 0)
                if item_revision >= revision:
                    continue
                if item.get("kind") == "input_reference":
                    if str(item.get("attachment_id") or "") in current_input_ids:
                        continue
                item["status"] = "stale"
                prior_attachments.append(item)
        except PermissionError:
            raise
        except Exception as exc:
            raise ValueError("Existing project attachment manifest is unreadable; refusing to overwrite it.") from exc

    # Keep older revisions registered as stale history; only the new version is a draft.
    unique_attachments: dict[str, dict[str, Any]] = {}
    for item in [*prior_attachments, *input_refs, *generated]:
        key = str(item.get("attachment_id") or "")
        if key:
            unique_attachments[key] = item
    attachments = list(unique_attachments.values())[-400:]
    manifest = {
        "schema_version": 1,
        "project_id": project_id,
        "project_title": str(project.get("title") or ""),
        "charter_revision": revision,
        "approval_status": "draft",
        "attachments": attachments,
    }
    _atomic_write(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    # Compatibility: keep project["files"] untouched as user input references.
    project["project_attachments"] = attachments
    project["charter_revision"] = revision
    project["charter_status"] = "draft"
    project["charter_path"] = str(json_path.relative_to(root).as_posix())
    return {
        "charter": charter_record,
        "project_attachments": attachments,
        "manifest_path": str(manifest_path),
        "charter_json_path": str(json_path),
        "charter_markdown_path": str(markdown_path),
        "blueprint_pdf_path": str(pdf_path),
        "blueprint_pdf_sha256": _sha256(pdf_path),
        "blueprint_pdf_page_count": len(reader.pages),
    }


def load_project_charter(workspace: str | Path, relative_path: str) -> dict[str, Any] | None:
    root = Path(workspace).resolve()
    raw = Path(str(relative_path or ""))
    if raw.is_absolute() or ".." in raw.parts:
        return None
    target = (root / raw).resolve()
    try:
        target.relative_to(root)
        if not target.is_file() or target.suffix.lower() != ".json":
            return None
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None

def set_project_charter_status(
    project: dict[str, Any],
    workspace: str | Path,
    status: str,
    *,
    expected_revision: int,
    actor: str = "user",
) -> dict[str, Any]:
    """Approve or reject exactly the visible draft revision and refresh its artifacts.

    The generated PDF is validated before publication. JSON, PDF, Markdown and
    attachment status must all name the same project and revision or the
    production gate will reject the Charter.
    """
    target_status = str(status or "").strip().lower()
    if target_status not in {"approved", "rejected"}:
        raise ValueError("Charter transition must be approved or rejected.")
    root = Path(workspace).expanduser().resolve()
    if root == Path(root.anchor):
        raise PermissionError("Project workspace cannot be a filesystem root.")
    rel = str(project.get("charter_path") or "")
    charter = load_project_charter(root, rel)
    if charter is None:
        raise FileNotFoundError("Project Charter draft is missing or outside its workspace.")
    if str(charter.get("project_id") or "") != str(project.get("id") or ""):
        raise PermissionError("Charter belongs to another project.")
    revision = int(charter.get("charter_revision") or 0)
    if revision <= 0 or revision != int(expected_revision):
        raise ValueError("The requested Charter revision is stale; reload and review the current draft.")
    if int(project.get("charter_revision") or 0) != revision:
        raise ValueError("Project metadata and Charter revision do not match.")
    current_status = str(charter.get("approval_status") or "draft").lower()
    if current_status != "draft":
        raise ValueError("Only a current draft Charter can be approved or rejected.")
    if str(charter.get("original_title") or "") != str(project.get("title") or ""):
        raise ValueError("Project title changed after this Charter draft was prepared.")
    if not _introduction_preserved(charter.get("original_introduction"), project.get("intro")):
        raise ValueError("Project introduction changed after this Charter draft was prepared.")
    if str(charter.get("original_project_kind") or "auto") != str(project.get("project_kind") or project.get("app_kind") or "auto"):
        raise ValueError("Project deliverable type changed after this Charter draft was prepared.")

    pdf_rel = Path(str(charter.get("blueprint_pdf_path") or ""))
    if pdf_rel.is_absolute() or ".." in pdf_rel.parts or pdf_rel.suffix.lower() != ".pdf":
        raise PermissionError("Charter PDF path is invalid.")
    pdf_path = (root / pdf_rel).resolve()
    try:
        pdf_path.relative_to(root)
    except ValueError as exc:
        raise PermissionError("Charter PDF path escaped the project workspace.") from exc
    if pdf_path.is_symlink() or not pdf_path.is_file():
        raise PermissionError("Charter PDF is missing or is a symlink.")

    manifest_path = root / "project_attachments" / "manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise FileNotFoundError("Project attachment manifest is missing or unsafe.")
    manifest_path.resolve().relative_to(root)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if str(manifest.get("project_id") or "") != str(project.get("id") or ""):
        raise PermissionError("Project attachment manifest belongs to another project.")
    if int(manifest.get("charter_revision") or 0) != revision or str(manifest.get("approval_status") or "").lower() != "draft":
        raise ValueError("Project attachment manifest does not match the current draft revision.")

    charter["approval_status"] = target_status
    charter["approval_actor"] = str(actor or "user")[:80]
    charter["approval_updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    markdown = render_charter_markdown(charter)
    from core.studio.ownership_guard import (
        acquire_write_lease,
        authorize_agent_write,
        release_write_lease,
        write_agent_text,
    )
    charter_json_rel = Path(rel).as_posix()
    markdown_rel = Path(rel).with_name(f"PROJECT_CHARTER-v{revision}.md")
    pdf_relative = pdf_path.relative_to(root).as_posix()
    authorize_agent_write(root, "chief_researcher", charter_json_rel)
    authorize_agent_write(root, "chief_researcher", markdown_rel.as_posix())
    authorize_agent_write(root, "chief_researcher", pdf_relative)
    pdf_lease = acquire_write_lease(root, str(project.get("id") or ""), "chief_researcher", pdf_relative)
    from core.studio.pdf_writer import write_pdf_report
    temporary_pdf = pdf_path.with_name(pdf_path.stem + f".{uuid.uuid4().hex}.status-update.tmp.pdf")
    try:
        authorize_agent_write(root, "chief_researcher", temporary_pdf.relative_to(root).as_posix())
        write_pdf_report(
            temporary_pdf,
            f"Project Blueprint v{revision} — {charter.get('refined_title') or charter.get('original_title') or 'Project'}",
            f"Revision {revision} · {target_status.upper()} · Project goal: {charter.get('project_goal') or 'Not specified'}",
            markdown,
            language_text=markdown,
        )
        from pypdf import PdfReader
        reader = PdfReader(str(temporary_pdf), strict=False)
        extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
        if not reader.pages or "Project goal" not in extracted or target_status.upper() not in extracted:
            raise RuntimeError("Charter status PDF failed text/structure verification.")
        os.replace(temporary_pdf, pdf_path)
    finally:
        temporary_pdf.unlink(missing_ok=True)
        release_write_lease(root, pdf_relative, pdf_lease)

    from pypdf import PdfReader
    charter["blueprint_pdf_sha256"] = _sha256(pdf_path)
    charter["blueprint_pdf_page_count"] = len(PdfReader(str(pdf_path), strict=False).pages)
    charter_json = (root / rel).resolve()
    charter_json.relative_to(root)
    markdown_path = (root / markdown_rel).resolve()
    markdown_path.relative_to(root)
    write_agent_text(root, str(project.get("id") or ""), "chief_researcher", markdown_rel.as_posix(), markdown)
    write_agent_text(root, str(project.get("id") or ""), "chief_researcher", charter_json_rel, json.dumps(charter, ensure_ascii=False, indent=2) + "\n")

    expected_files = {
        "charter_json": (charter_json, "application/json"),
        "charter_markdown": (markdown_path, "text/markdown"),
        "generated_blueprint": (pdf_path, "application/pdf"),
    }
    seen = set()
    updated_attachments = []
    for raw_item in manifest.get("attachments") or []:
        if not isinstance(raw_item, dict):
            continue
        row = dict(raw_item)
        kind = str(row.get("kind") or "")
        if (
            kind in expected_files
            and int(row.get("charter_revision") or 0) == revision
            and str(row.get("relative_path") or "") == expected_files[kind][0].relative_to(root).as_posix()
        ):
            target, media_type = expected_files[kind]
            row.update({
                "display_name": target.name,
                "media_type": media_type,
                "sha256": _sha256(target),
                "size_bytes": target.stat().st_size,
                "page_count": charter["blueprint_pdf_page_count"] if kind == "generated_blueprint" else None,
                "status": target_status,
                "approval_updated_at": charter["approval_updated_at"],
            })
            seen.add(kind)
        updated_attachments.append(row)
    missing = set(expected_files) - seen
    if missing:
        raise ValueError("Current revision is not fully registered: " + ", ".join(sorted(missing)))

    manifest["charter_revision"] = revision
    manifest["approval_status"] = target_status
    manifest["attachments"] = updated_attachments
    _atomic_write(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    project["charter_status"] = target_status
    project["charter_approved_revision"] = revision if target_status == "approved" else 0
    project["project_attachments"] = updated_attachments
    project["charter_error"] = ""
    return {"charter": charter, "attachments": updated_attachments, "manifest_path": str(manifest_path)}


def edit_project_charter_draft(
    project: dict[str, Any],
    workspace: str | Path,
    updates: dict[str, Any],
    *,
    expected_revision: int,
) -> dict[str, Any]:
    """Create a new, user-edited draft revision without changing source evidence."""
    root = Path(workspace).expanduser().resolve()
    charter = load_project_charter(root, str(project.get("charter_path") or ""))
    if charter is None or str(charter.get("project_id") or "") != str(project.get("id") or ""):
        raise FileNotFoundError("Current Project Charter could not be loaded safely.")
    revision = int(charter.get("charter_revision") or 0)
    if revision != int(expected_revision) or revision != int(project.get("charter_revision") or 0):
        raise ValueError("The Charter changed while it was being edited; reload the latest draft.")
    if str(charter.get("approval_status") or "").lower() not in {"draft", "rejected"}:
        raise PermissionError("Only an unapproved draft can be edited.")
    if str(charter.get("original_title") or "") != str(project.get("title") or ""):
        raise ValueError("The project title changed; refresh the Charter instead of editing this stale draft.")
    if not _introduction_preserved(charter.get("original_introduction"), project.get("intro")):
        raise ValueError("The project brief changed; refresh the Charter instead of editing this stale draft.")

    editable = {
        "refined_title": (str, 160),
        "refined_introduction": (str, 5000),
        "project_goal": (str, 4000),
        "target_audience": (str, 1000),
        "performance_baseline": (str, 2000),
    }
    for key, (expected_type, limit) in editable.items():
        if key in (updates or {}):
            value = (updates or {}).get(key)
            if not isinstance(value, expected_type):
                raise ValueError(f"{key} must be text.")
            value = value.strip()
            if len(value) > limit:
                raise ValueError(f"{key} exceeds {limit} characters.")
            if key in {"refined_title", "project_goal"} and len(value) < 3:
                raise ValueError(f"{key} cannot be empty or too short.")
            charter[key] = value

    list_fields = {"in_scope", "out_of_scope", "required_deliverables", "acceptance_criteria", "open_questions", "risks"}
    for key in list_fields:
        if key not in (updates or {}):
            continue
        raw_values = (updates or {}).get(key)
        if isinstance(raw_values, str):
            raw_values = raw_values.splitlines()
        if not isinstance(raw_values, (list, tuple)):
            raise ValueError(f"{key} must be a list of text lines.")
        clean = [str(item).strip()[:500] for item in raw_values if str(item).strip()][:40]
        if key in {"required_deliverables", "acceptance_criteria"} and not clean:
            raise ValueError(f"At least one {key.replace('_', ' ')} item is required.")
        charter[key] = clean

    charter["charter_revision"] = revision + 1
    charter["approval_status"] = "draft"
    charter["approval_actor"] = "user_edit"
    charter["approval_updated_at"] = ""
    charter["previous_revision"] = revision
    refs = project.get("files") or []
    if isinstance(refs, str):
        refs = [refs]
    from core.studio.attachment_ingestor import ingest_reference
    inventory = [ingest_reference(ref) for ref in refs]
    result = write_project_charter_artifacts(project, root, charter, inventory)
    project["charter_required"] = True
    project["charter_status"] = "draft"
    project["charter_revision"] = revision + 1
    project["charter_approved_revision"] = 0
    project["charter_error"] = ""
    return result
