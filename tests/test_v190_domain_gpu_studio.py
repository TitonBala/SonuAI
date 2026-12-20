"""tests/test_v190_domain_gpu_studio.py — Comprehensive v1.9.0 Verification Suite.

Verifies:
  1. Strict Domain Isolation (Image != Coder, Video != Image/Coder, Zero HTML in Media projects).
  2. Mandatory Hardware GPU Compute + VRAM-Aware Scaling (`core.device.gpu_compute`).
  3. 2-Layer Hybrid Bangla/English Image Studio + Vision Critic (`1920x1080` & `1080x1080` root PNGs).
  4. Pure GPU Cinema Video Studio + Auto-Ducked Voiceover Audio (`root .mp4`, zero `.html`).
  5. Dedicated Social Media Agent (`draft` = Risk.LOW, `publish` = Risk.HIGH mandatory permission gate).
  6. All runtime bug fixes from `sonuai-2026-12-10_14-25-56.log` (BUG-03, BUG-04, BUG-06, BUG-07).
"""
from __future__ import annotations

import json
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


def test_strict_domain_isolation_router():
    from core.studio.domain_agents import classify_primary_domain

    # 1. Pure Image -> 'image' ONLY
    dom, soc = classify_primary_domain({
        "title": "Flower Banner for Partner",
        "intro": "Create a romantic flower banner with Bengali message for Pakhi",
        "project_kind": "image_studio",
    })
    assert dom == "image"
    assert soc is False

    # 2. Pure Video -> 'video' ONLY (even if brief mentions flowers/visuals)
    dom_v, soc_v = classify_primary_domain({
        "title": "Mountain Promo Video",
        "intro": "Create a 12-second cinematic video teaser with flowers and voiceover",
    })
    assert dom_v == "video"
    assert soc_v is False

    # 3. Controlled Handoff ONLY when explicitly requested
    dom_h, soc_h = classify_primary_domain({
        "title": "Rose Banner + FB",
        "intro": "Create a romantic rose poster image and also prepare a Facebook post caption",
    })
    assert dom_h == "image"
    assert soc_h is True

    # 4. Software / Website -> 'code' ONLY
    dom_c, _ = classify_primary_domain({
        "title": "Expense Tracker Web App",
        "intro": "Build an interactive full-stack dashboard website with charts",
    })
    assert dom_c == "code"


def test_pure_image_project_zero_html_and_zero_coder(tmp_path):
    from PIL import Image
    from projects import ProjectRunner

    ws = tmp_path / "pakhi_banner"
    proj = {
        "id": "proj-img-190",
        "title": "Flower Banner for Pakhi",
        "workspace": str(ws),
        "project_kind": "image_studio",
        "intro": "পাখি, আমার প্রতিটি অনুভূতিতে শুধু তুমি — romantic rose floral banner in Bengali",
        "files": [],
    }
    logs: list[str] = []
    with patch("core.studio.media_apk_engine._try_gemini_imagen", return_value=None):
        runner = ProjectRunner(proj, log=logs.append, include_builder=True)
        res = runner.run()

    # Binary media is structurally verified but remains pending until a human or
    # explicitly consented vision reviewer confirms the subject/topic.
    assert res["ok"] is False
    assert res["pending_step"] == "manual_topic_review"
    assert res["acceptance"]["topic_check"]["state"] == "manual_review_required"
    assert "missing_required_deliverables" not in res["acceptance"]["errors"]
    assert res["auto_published"] is False
    assert res["modalities"] == ["image"]
    # Coder MUST NEVER run on an image project!
    stage_names = [s["stage"] for s in res["steps"]]
    assert stage_names == ["pure_image_agent", "contract_acceptance"]

    # Root-level 1920x1080 PNG & 1080x1080 PNG must exist directly in workspace!
    root_pngs = sorted(ws.glob("*.png"))
    assert len(root_pngs) >= 2
    banner_p = next(p for p in root_pngs if "1920x1080" in p.name)
    im = Image.open(banner_p)
    assert im.size == (1920, 1080)

    # ZERO .html, .css, .js, .cmd, or sonuai_*.md clutter anywhere in workspace!
    assert list(ws.rglob("*.html")) == []
    assert list(ws.rglob("*.css")) == []
    assert list(ws.rglob("*.js")) == []
    assert list(ws.glob("*.cmd")) == []


def test_pure_video_project_zero_html_and_audio_master(tmp_path):
    from projects import ProjectRunner

    ws = tmp_path / "cinema_teaser"
    proj = {
        "id": "proj-vid-190",
        "title": "Romantic Bangla Teaser",
        "workspace": str(ws),
        "project_kind": "video_studio",
        "intro": "ভালোবাসার ফুলের স্নিগ্ধ ভিডিও টিজার তৈরি করো",
        "files": [],
    }
    with patch("core.studio.media_apk_engine._try_gemini_imagen", return_value=None), \
         patch("core.studio.media_apk_engine._try_natural_neural_tts_wav", return_value=False):
        runner = ProjectRunner(proj, include_builder=True)
        res = runner.run()

    # A valid MP4 is not a claim that its story matches the user topic; without
    # explicit vision review it must remain pending rather than report READY.
    assert res["ok"] is False
    assert res["pending_step"] == "manual_topic_review"
    assert res["acceptance"]["topic_check"]["state"] == "manual_review_required"
    assert "missing_required_deliverables" not in res["acceptance"]["errors"]
    assert "unrequested_or_wrong_domain_artifacts" not in res["acceptance"]["errors"]
    assert res["auto_published"] is False
    assert res["modalities"] == ["video"]
    assert [s["stage"] for s in res["steps"]] == ["pure_video_agent", "contract_acceptance"]

    assert (ws / "video" / "soundtrack_voiceover.wav").exists()
    assert (ws / "video" / "soundtrack_voiceover.wav").stat().st_size > 10_000
    assert (ws / "video" / "captions.srt").exists()
    root_mp4s = list(ws.glob("*.mp4"))
    assert len(root_mp4s) >= 1 or (ws / "video" / "studio_preview.gif").exists()
    # ZERO .html clutter!
    assert list(ws.rglob("*.html")) == []


def test_gpu_compute_vram_and_compositor():
    from core.device.gpu_compute import (
        get_gpu_profile,
        gpu_animate_video_frame,
        gpu_render_artistic_backdrop,
    )

    prof = get_gpu_profile(force_refresh=True)
    assert "gpu_available" in prof
    assert "vram_mb" in prof
    assert prof["vram_tier"] in ("high_vram", "mid_vram", "low_vram", "cpu_only")

    plate1 = gpu_render_artistic_backdrop(width=640, height=360, mood="romantic_rose", seed=1)
    plate2 = gpu_render_artistic_backdrop(width=640, height=360, mood="golden_sunset", seed=2)
    assert plate1.shape == (360, 640, 3)

    frame = gpu_animate_video_frame(plate1, plate2, u=0.5, crossfade_alpha=0.25, out_w=640, out_h=360, motion_style="zoom_in", frame_idx=15, fps=30)
    assert frame.shape == (360, 640, 3)


def test_dedicated_social_agent_draft_and_permission_gate(tmp_path):
    import safety
    from actions.social_post_agent import social_post_agent

    # 1. Preparing a draft/preview is Risk.LOW and NEVER auto-publishes
    assert safety.needs_confirmation("social_post_agent", {"action": "draft", "platform": "facebook"}) is False
    out = social_post_agent({
        "action": "draft",
        "platform": "facebook",
        "title": "Spring Rose Collection",
        "message": "ভালোবাসার রঙিন মুহূর্ত 🌸",
    })
    assert "POST PREVIEW" in out

    # 2. Publishing is Risk.HIGH and strictly blocked until challenge token is redeemed!
    pub_args = {"action": "publish", "platform": "facebook", "message": "Hello world!"}
    assert safety.needs_confirmation("social_post_agent", pub_args) is True
    assert safety.needs_confirmation("social_post_agent", pub_args, confirm=True, confirm_token="forged") is True
    real_tok = safety.issue_confirmation_token("social_post_agent", pub_args)
    assert safety.needs_confirmation("social_post_agent", pub_args, confirm=True, confirm_token=real_tok) is False


def test_all_14_25_56_log_bugfixes(tmp_path):
    # BUG-03: project_manager_tool with missing `action` auto-infers `create_and_build`!
    import projects as _pj
    reg_file = tmp_path / "projects.json"
    with patch.object(_pj, "start_project_build", return_value={"ok": True, "result": {"files_written": 2, "entry_point": "banner.png"}}):
        msg = _pj.project_manager_tool(
            {"app_kind": "image_studio", "title": "Auto Inferred Banner"},
            path=reg_file,
        )
    assert "Pure Image Studio Agent" in msg
    assert "No projects exist yet" not in msg

    # BUG-04: pycaw modern `AudioDevice.EndpointVolume` compatibility
    import actions.computer_settings as _cs
    fake_ep = MagicMock()
    fake_audio_device = types.SimpleNamespace(EndpointVolume=fake_ep)  # No `.Activate` attribute!
    fake_pycaw_mod = types.SimpleNamespace(
        AudioUtilities=types.SimpleNamespace(GetSpeakers=lambda: fake_audio_device),
        IAudioEndpointVolume=MagicMock(),
    )
    with patch.dict("sys.modules", {
        "comtypes": types.SimpleNamespace(CoInitialize=lambda: None, CLSCTX_ALL=0),
        "pycaw": types.SimpleNamespace(pycaw=fake_pycaw_mod),
        "pycaw.pycaw": fake_pycaw_mod,
    }):
        ep_res = _cs._get_win_endpoint_volume()
        assert ep_res is fake_ep

    # BUG-06a: YouTube search ranks real 4-min song above 48-min bedtime story
    import actions.youtube_video as _yt
    fake_yt_html = (
        '"videoRenderer":{"videoId":"STORY111111","title":{"runs":[{"text":"ঘুমের গল্প | Bedtime Story"}]},"lengthText":{"simpleText":"48:15"}}'
        + ("x" * 200)
        + '"videoRenderer":{"videoId":"SONG2222222","title":{"runs":[{"text":"Golpo Shunbi Ay | Official Bangla Song"}]},"lengthText":{"simpleText":"4:05"}}'
    )
    fake_resp = MagicMock(text=fake_yt_html)
    with patch.object(_yt, "_REQUESTS_OK", True), patch("requests.get", return_value=fake_resp):
        vid, vtitle = _yt._resolve_search("golpo shunbi ay")
    assert vid == "SONG2222222"
    assert "Official Bangla Song" in vtitle

    # BUG-06b: send_message blocks active YouTube song query accidentally passed as `receiver`
    from actions.send_message import send_message
    _yt._PLAYER_STATE["last_query"] = "golpo shunbi ay"
    guard_msg = send_message({"platform": "whatsapp", "receiver": "GOLPO SHUNBI AY", "message": "Hi"})
    assert "matches the currently playing YouTube track" in guard_msg

    # BUG-07: task_manager(action="status") without task_id returns live summary instead of error
    from actions.task_manager import task_manager
    st_msg = task_manager({"action": "status"})
    assert "Please provide a task_id" not in st_msg
    assert "Background Agent Tasks:" in st_msg
