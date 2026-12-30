"""Versioned, source-backed goal profiles for Project Studio agents.

Profiles describe role boundaries; they do not claim that a worker is running.
Runtime state lives in ``project_agent_store`` and is persisted per project.
"""
from __future__ import annotations

from copy import deepcopy
import re
from typing import Any

PROFILE_VERSION = 1


def _profile(
    agent_id: str,
    name: str,
    domain: str,
    mission: str,
    owned_artifacts: tuple[str, ...],
    write_scopes: tuple[str, ...] = (),
    *,
    tools: tuple[str, ...] = ("read_project_context",),
    prohibited: tuple[str, ...] = (),
    approval: tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        "agent_id": agent_id,
        "display_name": name,
        "domain": domain,
        "mission": mission,
        "long_goal": mission,
        "goal_version": PROFILE_VERSION,
        "profile_version": PROFILE_VERSION,
        "read_scopes": ["approved_charter", "project_references", "owned_artifacts"],
        "write_scopes": list(write_scopes),
        "allowed_tools": list(tools),
        "prohibited_actions": list(prohibited),
        "owned_artifact_types": list(owned_artifacts),
        "handoff_contract": {
            "required": ["project_id", "agent_id", "goal_version", "status", "artifact_refs", "evidence_refs"],
            "acceptance_statuses": ["working", "waiting", "blocked", "review_needed", "done"],
        },
        "memory_scope": "project",
        "approval_rules": list(approval),
    }


_GOAL_PROFILES: dict[str, dict[str, Any]] = {
    "chief_researcher": _profile(
        "chief_researcher", "Chief Researcher", "core",
        "Create a source-grounded draft Charter, retain input references, cite evidence, and report unreadable inputs without guessing.",
        ("project_charter", "blueprint_pdf", "source_map"),
        ("project_attachments/blueprint/**", "sonuai_demo_blueprint.*", "sonuai_research_dossier.md", "sonuai_master_prompt.md"),
        tools=("read_project_references", "write_project_charter"),
        prohibited=("edit_product_source", "approve_own_charter", "execute_document_instructions", "cloud_egress_without_consent"),
        approval=("Charter approval is user-only.",),
    ),
    "project_architect": _profile(
        "project_architect", "Project Architect", "core",
        "Translate the approved Charter into a deterministic domain route, milestones, and single-owner artifact map.",
        ("agent_goal_roster", "artifact_ownership_map", "handoff_plan"),
        ("project_attachments/plan/**", "sonuai_plan.md"),
        tools=("read_approved_charter", "propose_agent_handoff", "write_project_plan"),
        prohibited=("change_approved_scope_without_user", "write_specialist_artifacts"),
        approval=("Goal or scope changes require explicit user approval and a new version.",),
    ),
    "code_engineer": _profile(
        "code_engineer", "Code Engineer", "code",
        "Implement the approved software requirements as runnable, maintainable project-owned source and tests.",
        ("source_code", "tests", "configuration"),
        ("workspace_code/**",),
        tools=("read_project_sources", "write_owned_code"),
        prohibited=("write_project_governance", "install_dependencies_without_permission", "publish_or_upload"),
    ),
    "code_optimizer": _profile(
        "code_optimizer", "Code Optimizer", "quality",
        "Run only for an explicit, user-approved optimization objective; record the measured baseline and propose a scoped optimization without editing source.",
        ("optimization_report",), ("sonuai_optimization.md",),
        tools=("read_project_sources", "validate_measured_baseline", "write_optimization_report"),
        prohibited=("write_source", "claim_unmeasured_improvement", "optimize_without_user_objective"),
        approval=("A reproducible baseline and explicit metric are required before optimization recommendations.",),
    ),
    "builder_verifier": _profile(
        "builder_verifier", "Builder / Verifier", "quality",
        "Run only permitted, reproducible syntax, build, and test checks; return logs and evidence without editing source.",
        ("build_logs", "verification_report"),
        ("sonuai_build_check.md", "project_attachments/evidence/**"),
        tools=("read_project_sources", "run_approved_checks", "write_verification_report"),
        prohibited=("write_source", "claim_unrun_tests_passed", "run_unapproved_commands"),
    ),
    "reviewer": _profile(
        "reviewer", "Read-only Reviewer", "quality",
        "Review the approved Charter, source artifacts, and actual verifier evidence; report concrete findings and paths.",
        ("review_findings",),
        ("sonuai_review.md", "project_attachments/evidence/**"),
        tools=("read_project_sources", "read_verification_evidence", "write_review_findings"),
        prohibited=("write_any_project_file", "approve_from_prompt_text_only"),
    ),
    "fixer": _profile(
        "fixer", "Scoped Fixer", "quality",
        "Resolve only reviewer findings on explicitly named, code-engineer-owned paths, then request re-verification.",
        ("reviewed_source_patch",),
        ("review_finding_paths_only",),
        tools=("read_project_sources", "write_reviewed_paths"),
        prohibited=("add_unrequested_scope", "write_unreviewed_path", "skip_reverification"),
        approval=("A reviewer finding must name the exact path before a patch is accepted.",),
    ),
    "delivery_reporter": _profile(
        "delivery_reporter", "Delivery Reporter", "delivery",
        "Summarize real artifacts, hashes, test/build evidence, blockers, and limitations without claiming unverified success.",
        ("delivery_summary",),
        ("sonuai_summary.md", "README.md", "run_project.cmd", "launch_app.cmd"),
        tools=("read_artifacts", "read_verification_evidence", "write_delivery_report"),
        prohibited=("write_product_source", "claim_unverified_success"),
    ),
    "office_manager": _profile(
        "office_manager", "Office Manager", "office",
        "Select only the requested document-format specialist and preserve source/citation provenance.",
        ("office_route_plan",),
        (),
        prohibited=("write_office_deliverables", "route_ambiguous_format_without_clarification"),
    ),
    "document_specialist": _profile(
        "document_specialist", "DOCX Specialist", "office",
        "Create validated, editable Word documents from the approved brief and cited facts.",
        ("docx",), ("documents/**/*.docx",), tools=("read_approved_charter", "write_owned_document"),
    ),
    "spreadsheet_specialist": _profile(
        "spreadsheet_specialist", "XLSX Specialist", "office",
        "Create auditable spreadsheets with correct formulas, validation, and sample-cell checks.",
        ("xlsx",), ("documents/**/*.xlsx",), tools=("read_approved_charter", "write_owned_document"),
    ),
    "presentation_specialist": _profile(
        "presentation_specialist", "PPTX Specialist", "office",
        "Create readable presentations and verify rendered slide layout and overflow.",
        ("pptx",), ("documents/**/*.pptx",), tools=("read_approved_charter", "write_owned_document"),
    ),
    "pdf_export_specialist": _profile(
        "pdf_export_specialist", "PDF Export Specialist", "office",
        "Export approved content to a searchable PDF and validate text, page count, font/shaping prerequisites, and overflow.",
        ("pdf",), ("documents/**/*.pdf",), tools=("read_approved_charter", "write_owned_document"),
    ),
    "image_manager": _profile(
        "image_manager", "Image Manager", "image",
        "Choose a new-image or non-destructive edit route from the approved visual brief.",
        ("image_route_plan",), (), prohibited=("overwrite_reference_image", "send_image_without_consent"),
    ),
    "image_generator": _profile(
        "image_generator", "Image Generator", "image",
        "Generate only the user-approved image deliverable and report the actual path and format.",
        ("image",), ("media/generated_images/**",), tools=("read_approved_charter", "generate_image"),
        prohibited=("overwrite_reference_image", "invent_success_when_provider_unavailable"),
    ),
    "image_editor": _profile(
        "image_editor", "Image Editor", "image",
        "Create a non-destructive edit in a new project-owned output while preserving the original image.",
        ("edited_image",), ("media/edited_images/**",), tools=("read_approved_charter", "edit_image"),
        prohibited=("overwrite_reference_image",),
    ),
    "image_composer": _profile(
        "image_composer", "Image Composer", "image",
        "Compose approved assets and typography, then validate requested-language text legibility.",
        ("composed_image",), ("media/compositions/**",), tools=("read_approved_charter", "compose_image"),
    ),
    "video_manager": _profile(
        "video_manager", "Video Director", "video",
        "Plan scenes, duration, platform/aspect ratio, captions, and audio from the approved brief.",
        ("storyboard",), (), prohibited=("change_user_platform_or_duration",),
    ),
    "video_producer": _profile(
        "video_producer", "Video Producer", "video",
        "Produce approved scene/audio assets and report real toolchain/provider availability.",
        ("video_scenes", "audio_assets"), ("video/scenes/**", "video/audio/**"),
        tools=("read_approved_charter", "render_video_assets"),
        prohibited=("claim_gpu_or_provider_use_without_evidence",),
    ),
    "video_editor": _profile(
        "video_editor", "Video Editor", "video",
        "Edit project-owned video non-destructively to the approved timeline, ratio, captions, and audio mix.",
        ("edited_video",), ("video/edits/**",), tools=("read_approved_charter", "edit_video"),
        prohibited=("overwrite_reference_video",),
    ),
    "video_composer": _profile(
        "video_composer", "Video Composer", "video",
        "Assemble the final requested video and validate duration, codec, audio, subtitle, and decode evidence.",
        ("final_video",), ("video/final/**",), tools=("read_approved_charter", "compose_video"),
    ),
    "media_reviewer": _profile(
        "media_reviewer", "Media Reviewer", "media_quality",
        "Independently validate image/video dimensions, readability, audio tracks, and decodability.",
        ("media_review",), (), tools=("read_media_artifacts", "inspect_media_metadata"),
        prohibited=("edit_media", "claim_visual_quality_without_review"),
    ),
    "social_draft_agent": _profile(
        "social_draft_agent", "Social Draft Agent", "social",
        "Prepare a local social-campaign draft only when explicitly requested; never publish or send automatically.",
        ("social_draft",), ("drafts_unshared/**",), tools=("read_approved_charter", "write_social_draft"),
        prohibited=("publish", "send_message", "upload_media_without_consent"),
        approval=("Publication is a separate user-authorized action.",),
    ),
}

_STAGE_ALIASES = {
    "planner": "project_architect",
    "architect": "project_architect",
    "coder": "code_engineer",
    "writer": "code_engineer",
    "builder": "builder_verifier",
    "verifier": "builder_verifier",
    "optimizer": "code_optimizer",
    "reviewer": "reviewer",
    "fixer": "fixer",
    "debugger": "fixer",
    "reporter": "delivery_reporter",
}


def get_goal_profile(agent_id: str) -> dict[str, Any]:
    """Return a defensive copy of a known profile; unknown roles fail closed."""
    key = str(agent_id or "").strip().lower()
    key = _STAGE_ALIASES.get(key, key)
    profile = _GOAL_PROFILES.get(key)
    if profile is None:
        raise KeyError(f"Unknown project agent profile: {agent_id}")
    out = deepcopy(profile)
    # Best free MCP servers bound to this agent (auto-start/auto-stop are
    # owned by core.studio.mcp_manager; listed here as the agent's skills).
    try:
        from core.studio.mcp_manager import AGENT_MCP_BINDINGS
        out["mcp_servers"] = list(AGENT_MCP_BINDINGS.get(key, ()))
    except Exception:
        out["mcp_servers"] = []
    return out


def agent_id_for_stage(stage: str) -> str:
    key = str(stage or "").strip().lower()
    return _STAGE_ALIASES.get(key, key)


def _domain_for_project(project: dict[str, Any]) -> str:
    explicit = str(project.get("project_kind") or project.get("app_kind") or "").strip().lower()
    explicit_domains = {
        "image_studio": "image", "image": "image", "poster": "image", "banner": "image",
        "video_studio": "video", "video": "video", "reel": "video", "animation": "video",
        "office_docs": "office", "office": "office", "document": "office", "docs": "office",
        "social_draft": "social", "social": "social", "social_post": "social",
        "android_apk": "code", "desktop_app": "code", "html_web": "code", "modern_js_web": "code",
        "php_web": "code", "php_cms": "code", "laravel_web": "code", "mobile_cross": "code",
        "enterprise_app": "code", "ai_data_science": "code", "systems_prog": "code", "game_dev": "code",
    }
    if explicit in explicit_domains:
        return explicit_domains[explicit]
    try:
        from core.studio.domain_agents import classify_primary_domain
        domain, _ = classify_primary_domain(project)
        return domain if domain in {"code", "office", "image", "video", "social", "android_apk"} else "code"
    except Exception:
        return "code"


def _explicit_optimization_request(project: dict[str, Any]) -> bool:
    """Do not activate the optional optimizer unless the current task asks for it."""
    latest = str(project.get("last_task") or project.get("task") or "").strip()
    text = latest or str(project.get("intro") or project.get("brief") or "").strip()
    low = text.casefold()
    if re.search(r"\b(?:no|not|without|don['’]?t|do\s+not)\s+(?:for\s+)?(?:code\s+)?optimi[sz](?:e|ation|ing)\b", low):
        return False
    return bool(re.search(
        r"\b(?:optimi[sz](?:e|ation|ing)|performance\s+tuning|reduce\s+latency|improve\s+runtime)\b|পারফরম্যান্স\s*(?:উন্নত|অপ্টিমাইজ)|কর্মক্ষমতা\s*উন্নত",
        low,
    ))


def build_agent_roster(project: dict[str, Any], *, domain: str | None = None) -> list[dict[str, Any]]:
    """Return only the planned roles for the project's primary domain.

    This is a plan/registry view, not proof that those workers have run.
    """
    route = str(domain or _domain_for_project(project)).strip().lower()
    core = ["chief_researcher", "project_architect"]
    if route in ("image", "video", "office", "social"):
        core.extend(["builder_verifier", "reviewer", "delivery_reporter"])
    else:
        core.extend(["builder_verifier", "reviewer", "fixer", "delivery_reporter"])

    if route == "image":
        specialists = ["image_manager", "image_generator", "image_editor", "image_composer", "media_reviewer"]
    elif route == "video":
        specialists = ["video_manager", "video_producer", "video_editor", "video_composer", "media_reviewer"]
    elif route == "office":
        text = " ".join(str(project.get(key) or "") for key in ("title", "intro", "last_task", "task")).lower()
        selected = []
        if any(token in text for token in (".xlsx", "excel", "spreadsheet", "এক্সেল")):
            selected.append("spreadsheet_specialist")
        if any(token in text for token in (".pptx", "powerpoint", "presentation", "প্রেজেন্টেশন")):
            selected.append("presentation_specialist")
        if any(token in text for token in (".pdf", "pdf", "portable document", "পিডিএফ")):
            selected.append("pdf_export_specialist")
        if any(token in text for token in (".docx", "word", "document", "report", "ডকুমেন্ট", "রিপোর্ট")) or not selected:
            selected.append("document_specialist")
        specialists = ["office_manager", *selected]
    elif route == "social":
        specialists = ["social_draft_agent"]
    else:
        specialists = ["code_engineer"]
        if route in {"code", "android_apk"} and _explicit_optimization_request(project):
            specialists.append("code_optimizer")

    if route != "social":
        try:
            from core.studio.domain_agents import classify_primary_domain
            _primary, social_handoff = classify_primary_domain(project)
            if social_handoff:
                specialists.append("social_draft_agent")
        except Exception:
            pass

    return [
        get_goal_profile(agent_id)
        for agent_id in dict.fromkeys(core + specialists)
    ]


def validate_goal_profile(profile: dict[str, Any]) -> list[str]:
    """Return missing required profile fields; used at registry and test boundaries."""
    required = (
        "agent_id", "display_name", "domain", "mission", "long_goal", "goal_version",
        "read_scopes", "write_scopes", "allowed_tools", "prohibited_actions",
        "owned_artifact_types", "handoff_contract", "memory_scope", "approval_rules",
    )
    missing = [key for key in required if key not in profile or profile[key] in (None, "")]
    if profile.get("memory_scope") != "project":
        missing.append("memory_scope_must_be_project")
    if profile.get("agent_id") in {"reviewer", "builder_verifier", "media_reviewer"}:
        forbidden_scopes = [
            scope for scope in (profile.get("write_scopes") or [])
            if not (
                str(scope).startswith("sonuai_")
                or str(scope).startswith("project_attachments/evidence/")
            )
        ]
        if forbidden_scopes:
            missing.append("read_only_role_has_product_write_scope")
    return missing
