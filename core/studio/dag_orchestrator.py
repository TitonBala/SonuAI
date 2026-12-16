"""core/studio/dag_orchestrator.py — Controlled Acyclic Multi-Domain DAG Chaining (Zero-Bloat).

Preserves 100% Strict Single-Domain Isolation by default:
  - Image request alone -> `[{'step': 1, 'domain': 'image'}]` (ZERO Coder, ZERO Video, ZERO Social)
  - Video request alone -> `[{'step': 1, 'domain': 'video'}]` (ZERO Image Gallery, ZERO Coder)

Controlled Multi-Domain Handoff ONLY when explicitly requested by the user in
Bangla (বাংলা), Hindi (हिन्दी), or English:
  - Example: "একটা ঈদের ব্যানার বানিয়ে ফেসবুকে পোস্ট করার প্রিভিউ রেডি করো"
  - Example: "एक प्रमोशनल वीडियो बनाकर इंस्टाग्राम पोस्ट ड्राफ्ट तैयार करो"
  - Example: "Create a product launch banner and prepare a LinkedIn post draft"

Execution Guarantee:
  Step 1 produces the pure root deliverable (`<Slug>_Banner_1920x1080.png` / `<Slug>_Cinema_Master.mp4` / `<Slug>_Report.docx`).
  Step 2 passes ONLY that verified primary artifact into `prepare_social_campaign(...)`,
  producing local `POST_PREVIEW.txt` + `SOCIAL_POST_READY.json` (`auto_published = False`),
  stopping cleanly at the `Risk.HIGH` User Permission Gate!
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from core.studio.domain_agents import classify_primary_domain

_SOCIAL_CHAIN_PATTERNS = (
    # English
    "facebook post", "post on facebook", "share on facebook", "fb post",
    "instagram post", "post on instagram", "share on instagram", "ig post",
    "linkedin post", "post on linkedin", "share on linkedin",
    "tweet this", "post on x", "social media post", "social post preview",
    "post draft", "caption for facebook", "caption for instagram",
    # বাংলা (Bangla)
    "ফেসবুকে পোস্ট", "ফেসবুক পোস্ট", "ইনস্টাগ্রামে পোস্ট", "ইনস্টাগ্রাম পোস্ট",
    "লিংকডইনে পোস্ট", "সোশ্যাল মিডিয়ায় পোস্ট", "সোশ্যাল পোস্ট", "পোস্ট করার প্রিভিউ",
    "পোস্ট ড্রাফট", "ক্যাপশন রেডি",
    # हिन्दी (Hindi)
    "फेसबुक पर पोस्ट", "फेसबुक पोस्ट", "इंस्टाग्राम पर पोस्ट", "इंस्टाग्राम पोस्ट",
    "लिंक्डइन पोस्ट", "सोशल मीडिया पोस्ट", "पोस्ट ड्राफ्ट", "कैप्शन तैयार",
)


def detect_target_social_platform(text: str) -> str:
    """Infer target social platform (`facebook` | `instagram` | `linkedin` | `x`) from trilingual text."""
    low = (text or "").lower()
    if any(k in low for k in ("instagram", "insta", "ig ", "ইনস্টাগ্রাম", "इंस्टाग्राम")):
        return "instagram"
    if any(k in low for k in ("linkedin", "লিংকডইন", "लिंक्डइन")):
        return "linkedin"
    if any(k in low for k in ("twitter", "tweet", "post on x", "টুইটার", "ट्विटर")):
        return "x"
    return "facebook"


def detect_explicit_social_handoff(project: dict[str, Any]) -> tuple[bool, str]:
    """Return `(should_chain_social_draft, platform)` for `project`."""
    title = str(project.get("title") or "")
    intro = str(project.get("intro") or "")
    combined = f"{title} {intro}".lower()

    if bool(project.get("chain_social_draft")):
        return True, detect_target_social_platform(combined)

    matched = any(pat in combined for pat in _SOCIAL_CHAIN_PATTERNS)
    return matched, detect_target_social_platform(combined)


def plan_domain_dag(project: dict[str, Any]) -> list[dict[str, Any]]:
    """Build a deterministic acyclic execution DAG (1 step by default; 2 steps ONLY
    when explicit cross-domain media/doc -> social draft handoff is requested)."""
    primary_domain, router_flag = classify_primary_domain(project)
    explicit_chain, platform = detect_explicit_social_handoff(project)
    wants_handoff = bool(router_flag or explicit_chain)

    steps: list[dict[str, Any]] = [
        {
            "step": 1,
            "domain": primary_domain,
            "isolated": True,
            "requires_gpu": primary_domain in ("image", "video"),
        }
    ]

    # Chain Step 2 ONLY when primary domain is a pure asset producer (`image`, `video`, `office`)
    # and the user explicitly requested a social draft/post handoff!
    if wants_handoff and primary_domain in ("image", "video", "office"):
        steps.append(
            {
                "step": 2,
                "domain": "social_handoff_draft",
                "platform": platform,
                "depends_on_step": 1,
                "auto_publish": False,
                "permission_gate": "Risk.HIGH_REQUIRED_FOR_PUBLISH",
            }
        )
    return steps


def run_controlled_social_handoff(
    project: dict[str, Any],
    workspace: Path,
    upstream_artifacts: list[str],
    platform: str = "facebook",
    log: Callable[[str], None] = lambda _m: None,
) -> list[str]:
    """Execute Step 2 of a Controlled DAG: attach the primary upstream deliverable
    (`.png` / `.mp4` / `.docx`) into a local `POST_PREVIEW.txt` + `SOCIAL_POST_READY.json`
    package via `prepare_social_campaign`. Strictly local (`auto_published = False`)."""
    from core.studio.social_agent import prepare_social_campaign

    ws = Path(workspace).resolve()
    preferred_media = ""
    # Prefer root-level primary deliverable first
    for ext in (".mp4", ".png", ".jpg", ".jpeg", ".docx"):
        cand = next(
            (a for a in upstream_artifacts if "/" not in a and a.lower().endswith(ext)),
            "",
        )
        if cand:
            preferred_media = cand
            break
    if not preferred_media and upstream_artifacts:
        preferred_media = upstream_artifacts[0]

    log(
        f"🔗 [Controlled DAG Step 2/2] Handing `{preferred_media or 'deliverable'}` "
        f"to Dedicated Social Agent ({platform.title()} preview — awaiting user approval)…"
    )
    return prepare_social_campaign(
        project=project,
        ws=ws,
        media_rel_or_abs=preferred_media,
        platform=platform,
        log=log,
    )
