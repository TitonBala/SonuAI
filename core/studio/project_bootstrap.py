"""Draft-only Project kickoff preparation with explicit document egress boundaries."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable


def _default_deliverables(project: dict[str, Any], domain: str) -> list[str]:
    kind = str(project.get("project_kind") or project.get("app_kind") or "auto").lower()
    by_kind = {
        "html_web": ["Responsive HTML/CSS/JavaScript website"],
        "modern_js_web": ["Runnable modern JavaScript web application"],
        "php_web": ["Runnable PHP website"],
        "php_cms": ["PHP CMS with authenticated administration and persistent storage"],
        "laravel_web": ["Runnable Laravel MVC application"],
        "android_apk": ["Android application source and validated APK when the platform build is available"],
        "office_docs": ["The explicitly requested Office document format(s)"],
        "image_studio": ["User-approved image file in the requested dimensions and format"],
        "video_studio": ["Decoded video file with the requested aspect ratio, duration, and audio requirements"],
        "social_draft": ["Local, unpublished campaign draft"],
    }
    if kind in by_kind:
        return by_kind[kind]
    if domain == "video":
        return ["User-approved video file with verified duration, codec, and audio track"]
    if domain == "image":
        return ["User-approved image file with verified dimensions and format"]
    if domain == "office":
        return ["User-requested editable Office deliverable with format-specific validation"]
    if domain == "social":
        return ["Local social draft; publication remains a separate user action"]
    return ["Runnable software deliverable with the approved entry point and tests"]


def _goal_roster(project: dict[str, Any], domain: str) -> list[dict[str, Any]]:
    from core.studio.goal_agent_registry import build_agent_roster

    rows = []
    for profile in build_agent_roster(project, domain=domain):
        writes = profile.get("write_scopes") or []
        owned = ", ".join(str(item) for item in writes) if writes else "read-only / evidence-only"
        rows.append({
            "agent_id": str(profile["agent_id"]),
            "mission": str(profile["mission"]),
            "owned_scope": owned,
            "goal_version": int(profile.get("goal_version") or 1),
            "allowed_tools": list(profile.get("allowed_tools") or []),
            "prohibited_actions": list(profile.get("prohibited_actions") or []),
        })
    return rows


def _local_draft(
    project: dict[str, Any],
    domain: str,
    inventory: list[dict[str, Any]],
    *,
    reason: str,
) -> dict[str, Any]:
    title = str(project.get("title") or "Project").strip()
    intro = str(project.get("intro") or "").strip()
    chunks = [
        chunk
        for item in inventory if isinstance(item, dict)
        for chunk in (item.get("chunks") or []) if isinstance(chunk, dict)
    ]
    try:
        from core.studio.attachment_ingestor import retrieve_chunks
        evidence_chunks = retrieve_chunks(
            f"{title} {intro} requirements goals deliverables success criteria",
            chunks,
            max_chunks=8,
            max_context_chars=4500,
            include_page_edges=True,
        )
    except Exception:
        evidence_chunks = []
    cited_requirements = []
    source_citations = []
    for chunk in evidence_chunks:
        excerpt = " ".join(str(chunk.get("text") or "").split())[:420]
        if not excerpt:
            continue
        cite = {
            "filename": str(chunk.get("filename") or "reference"),
            "page_number": chunk.get("page_number"),
            "sha256": str(chunk.get("sha256") or ""),
            "evidence_type": "quoted_untrusted_source",
        }
        cited_requirements.append({
            "statement": f"Candidate source requirement for user review: {excerpt}",
            **cite,
        })
        source_citations.append({
            "claim": f"Unreviewed source evidence excerpt: {excerpt}",
            **cite,
        })
    return {
        "schema_version": 1,
        "charter_revision": max(1, int(project.get("charter_revision") or 0) + 1),
        "approval_status": "draft",
        "original_title": title,
        "refined_title": title,
        "original_introduction": intro,
        "refined_introduction": intro,
        "project_goal": intro or f"Deliver the user-approved outcome for {title}.",
        "target_audience": "Not specified; confirm during review.",
        "domain_summary": f"Local-only {domain} project draft. {reason}",
        "in_scope": [intro] if intro else [],
        "out_of_scope": ["Requirements not stated by the user or not approved in this Charter"],
        "required_deliverables": _default_deliverables(project, domain),
        "acceptance_criteria": [
            "The approved deliverables exist at the registered project paths.",
            "Applicable syntax/build/tests and format-specific checks have recorded results.",
            "The delivery report distinguishes verified results from limitations.",
        ],
        "performance_baseline": "",
        "requirements": cited_requirements,
        "source_citations": source_citations,
        "agent_goal_roster": _goal_roster(project, domain),
        "risks": ["This draft was not model-reviewed; inspect requirements and citations before approval."],
        "open_questions": [reason],
        "reference_sources": [
            {
                "filename": str(item.get("filename") or ""),
                "sha256": str(item.get("sha256") or ""),
                "size_bytes": int(item.get("size_bytes") or 0),
                "page_count": item.get("page_count"),
                "status": str(item.get("status") or "unknown"),
            }
            for item in inventory
        ],
    }


def prepare_project_charter_draft(
    project: dict[str, Any],
    workspace: str | Path,
    *,
    log: Callable[[str], None] = lambda _message: None,
    on_stage: Callable[[str, str], None] | None = None,
    cancel_event: Any = None,
    pause_event: Any = None,
) -> dict[str, Any]:
    """Prepare a draft Charter and governance-PDF attachment; never starts a build."""
    p = dict(project or {})
    root = Path(workspace).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    p["workspace"] = str(root)
    p["charter_required"] = True
    p["schema_version"] = max(2, int(p.get("schema_version") or 1))

    def _control_result(step: str) -> dict[str, Any] | None:
        if cancel_event is not None and cancel_event.is_set():
            return {"ok": False, "canceled": True, "pending_step": step, "error": "Charter preparation canceled at a safe checkpoint."}
        if pause_event is not None and pause_event.is_set():
            return {"ok": False, "paused": True, "pending_step": step, "error": "Charter preparation paused at a safe checkpoint."}
        return None

    initial_control = _control_result("charter_preparation")
    if initial_control:
        return initial_control

    from core.studio.domain_agents import classify_primary_domain_with_confidence
    from core.studio.attachment_ingestor import ingest_reference
    route = classify_primary_domain_with_confidence(p)
    if route.get("confidence") in {"low", "mixed"}:
        return {
            "ok": False,
            "clarification_required": True,
            "pending_step": "project_domain_clarification",
            "error": str(route.get("reason") or "Please confirm the primary deliverable type before the Charter is prepared."),
            "options": ["Software / website / app", "Office document", "Image", "Video", "Social draft"],
            "reference_inventory": [],
        }
    domain = str(route.get("domain") or "")
    refs = p.get("files") or []
    if isinstance(refs, str):
        refs = [refs] if refs.strip() else []
    inventory = [ingest_reference(ref) for ref in refs]
    intake_control = _control_result("charter_preparation")
    if intake_control:
        intake_control["reference_inventory"] = inventory
        return intake_control
    unreadable_pdfs = [
        item for item in inventory
        if Path(str(item.get("filename") or "")).suffix.lower() == ".pdf"
        and item.get("status") != "ready"
    ]
    if unreadable_pdfs:
        details = "; ".join(f"{item.get('filename')}: {item.get('status')}" for item in unreadable_pdfs)
        return {
            "ok": False,
            "pending_step": "unreadable_project_pdf",
            "error": f"Attached PDF could not be read locally ({details}); no OCR/provider fallback was started.",
            "reference_inventory": inventory,
        }

    cloud_docs_allowed = False
    if refs:
        try:
            from core.privacy import is_enabled
            cloud_docs_allowed = bool(is_enabled("cloud_project_documents"))
        except Exception:
            cloud_docs_allowed = False

    if callable(on_stage):
        try:
            on_stage("0/1 · Chief Researcher", "Creating source-aware Charter draft; no specialist build will start before approval.")
        except Exception:
            pass

    blueprint: dict[str, Any] | None = None
    local_only_reason = ""
    if refs and not cloud_docs_allowed:
        # Local extraction and file metadata are permitted; reference text is
        # deliberately not included in any provider prompt while consent is OFF.
        local_only_reason = (
            "Project-document cloud consent is OFF, so source text was not sent to a model. "
            "Review the local reference inventory and add/correct requirements before approving."
        )
    else:
        try:
            from core.studio.chief_researcher import run_chief_researcher_and_demo_architect
            kind = str(p.get("project_kind") or p.get("app_kind") or "auto")
            research = run_chief_researcher_and_demo_architect(
                project=p,
                ws=root,
                brief_context=f"Project title: {p.get('title', '')}\nProject introduction: {p.get('intro', '')}",
                p_kind=kind,
                min_research_seconds=0,
                cancel_event=cancel_event,
                on_stage=on_stage,
                log=log,
                pure_media_domain=False,
                persist_legacy_artifacts=False,
            )
            if research.get("ok") and isinstance(research.get("blueprint"), dict):
                blueprint = dict(research["blueprint"])
                inventory = list(research.get("reference_inventory") or inventory)
            elif research.get("error"):
                return {"ok": False, "pending_step": "chief_research", "error": str(research["error"]), "reference_inventory": inventory}
        except PermissionError as exc:
            # The API hub must fail before provider/config/cache access. A local
            # draft is allowed only when the separate consent remains OFF.
            if refs:
                try:
                    from core.privacy import is_enabled
                    still_allowed = bool(is_enabled("cloud_project_documents"))
                except Exception:
                    still_allowed = False
                if still_allowed:
                    return {"ok": False, "pending_step": "project_document_consent", "error": str(exc), "reference_inventory": inventory}
                local_only_reason = (
                    "Project-document cloud consent is OFF; no reference text was sent to a provider. "
                    "This is a local-only draft and needs user review."
                )
            else:
                return {"ok": False, "pending_step": "chief_research", "error": str(exc), "reference_inventory": inventory}
        except Exception as exc:
            log(f"⚠️ [Chief Researcher] Draft research did not complete: {type(exc).__name__}: {exc}")
            if not blueprint:
                local_only_reason = (
                    "Chief Researcher did not return a verified Charter; this deterministic fallback is not research. "
                    "Review and edit the draft before approval."
                )

    research_control = _control_result("charter_preparation")
    if research_control:
        research_control["reference_inventory"] = inventory
        return research_control

    if blueprint is None:
        blueprint = _local_draft(p, domain, inventory, reason=local_only_reason or "Model research was unavailable; review this local draft.")
    else:
        # The registry, not an LLM response, is authoritative for role identity
        # and write ownership. Keep user-authored input verbatim.
        blueprint["schema_version"] = 1
        blueprint["charter_revision"] = max(1, int(p.get("charter_revision") or 0) + 1)
        blueprint["approval_status"] = "draft"
        blueprint["original_title"] = str(p.get("title") or "").strip()
        blueprint["title"] = str(p.get("title") or "").strip()
        blueprint["original_introduction"] = str(p.get("intro") or "").strip()
        if not str(blueprint.get("refined_title") or "").strip():
            blueprint["refined_title"] = blueprint["original_title"]
        if not str(blueprint.get("refined_introduction") or "").strip():
            blueprint["refined_introduction"] = blueprint["original_introduction"]
        if not str(blueprint.get("project_goal") or "").strip():
            blueprint["project_goal"] = blueprint["original_introduction"] or f"Deliver the approved outcome for {p.get('title', 'Project')}."
        if not isinstance(blueprint.get("required_deliverables"), list) or not blueprint.get("required_deliverables"):
            blueprint["required_deliverables"] = _default_deliverables(p, domain)
        if not isinstance(blueprint.get("acceptance_criteria"), list) or not blueprint.get("acceptance_criteria"):
            blueprint["acceptance_criteria"] = [
                "Approved deliverables exist and pass applicable syntax/build/format checks.",
                "The delivery report contains actual artifacts and verification evidence.",
            ]
        baseline = blueprint.get("performance_baseline")
        blueprint["performance_baseline"] = str(baseline or "").strip()[:2000] if isinstance(baseline, str) else ""
        blueprint["agent_goal_roster"] = _goal_roster(p, domain)
        blueprint["reference_sources"] = [
            {
                "filename": str(item.get("filename") or ""),
                "sha256": str(item.get("sha256") or ""),
                "size_bytes": int(item.get("size_bytes") or 0),
                "page_count": item.get("page_count"),
                "status": str(item.get("status") or "unknown"),
            }
            for item in inventory
        ]
        blueprint.setdefault("open_questions", [])
        blueprint.setdefault("risks", [])

    blueprint["agent_goal_roster"] = _goal_roster(p, domain)
    try:
        from core.studio.project_charter import write_project_charter_artifacts
        result = write_project_charter_artifacts(p, root, blueprint, inventory)
    except Exception as exc:
        return {
            "ok": False,
            "pending_step": "charter_artifact_generation",
            "error": f"Charter artifacts could not be safely generated: {type(exc).__name__}: {exc}",
            "reference_inventory": inventory,
        }

    p["schema_version"] = 2
    p["charter_required"] = True
    p["charter_status"] = "draft"
    p["charter_revision"] = int(result["charter"]["charter_revision"])
    p["charter_approved_revision"] = 0
    p["charter_path"] = str(result["charter_json_path"] and Path(result["charter_json_path"]).relative_to(root).as_posix())
    p["project_attachments"] = result["project_attachments"]
    p["charter_error"] = local_only_reason
    p["agent_goal_roster"] = _goal_roster(p, domain)
    p["route_decision"] = {
        "domain": domain,
        "confidence": str(route.get("confidence") or "clear"),
        "reason": str(route.get("reason") or "Domain selected for Charter draft; review before approval."),
    }
    return {
        "ok": True,
        "charter_prepared": True,
        "charter_approval_required": True,
        "charter_revision": p["charter_revision"],
        "charter_status": "draft",
        "project": p,
        "artifacts": result,
        "reference_inventory": inventory,
        "local_only_reason": local_only_reason,
    }
