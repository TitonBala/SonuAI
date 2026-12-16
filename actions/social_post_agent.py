"""actions/social_post_agent.py — Dedicated Social Media Campaign & Publishing Agent Tool (v1.9.0).

Actions:
  - `draft` / `prepare` / `preview` (Risk.LOW):
      Runs `DedicatedSocialPublishingAgent` to craft platform-ready Bangla or English
      captions, hashtags, and attach local/project image or video media into a preview
      package (`POST_PREVIEW.txt` + `SOCIAL_POST_READY.json`) — NEVER publishes automatically!
  - `publish` / `post` / `share` (Risk.HIGH — requires explicit user permission token & UI approval!):
      Publishes the prepared or provided post to Facebook, Instagram, LinkedIn, or X!
"""
from __future__ import annotations

from pathlib import Path


def social_post_agent(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    action = str(params.get("action") or "draft").strip().lower()
    platform = str(params.get("platform") or params.get("app") or "facebook").strip().lower()
    title = str(params.get("title") or params.get("topic") or "Social Campaign").strip()
    message = str(params.get("message") or params.get("caption") or params.get("text") or "").strip()
    media_path = str(params.get("media_path") or params.get("file") or "").strip()
    project_q = str(params.get("project") or "").strip()

    ws_path = ""
    if project_q:
        try:
            import projects as _pj
            proj = _pj.find_project(project_q)
            if proj:
                ws_path = str(_pj.resolve_workspace_path(proj.get("workspace") or "", proj.get("title", "")))
                if not title or title == "Social Campaign":
                    title = str(proj.get("title") or title)
                if not message:
                    message = str(proj.get("intro") or "")
        except Exception:
            ws_path = ""

    from core.studio.social_agent import execute_approved_social_post, prepare_social_campaign

    if action in ("publish", "post", "share"):
        return execute_approved_social_post(
            platform=platform,
            message=message,
            media_path=media_path,
            project_workspace=ws_path,
        )

    # Default: prepare / preview ready-to-approve social post package
    target_ws = Path(ws_path) if ws_path else (Path.home() / "Documents" / "SonuProjects" / "Social_Campaigns")
    prepare_social_campaign(
        project={"title": title, "intro": message or title, "target_platform": platform},
        ws=target_ws,
        media_rel_or_abs=media_path,
        platform=platform,
    )
    prev_p = target_ws / "POST_PREVIEW.txt"
    preview_txt = prev_p.read_text(encoding="utf-8") if prev_p.exists() else f"Prepared {platform} post."
    return (
        f"Dedicated Social Media Agent prepared your {platform.title()} post preview (saved in {target_ws}):\n\n"
        f"{preview_txt}\n"
        "Ask the user for explicit permission before calling `social_post_agent(action='publish', ...)`!"
    )
