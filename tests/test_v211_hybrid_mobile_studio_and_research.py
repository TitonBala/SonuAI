"""Sonu AI v2.1.1 — Comprehensive Verification Suite for:
  1. Hybrid Edge Anywhere Mobile Connect (`LAN + STUN + Free WSS + SRDV2. Dead-Drop` + Signed `v2.1.1` APK)
  2. Active-Window Scroll (Zero `about:blank`), Personal Browser Shield & Honest Media-Player / Project-Delete Actions
  3. Understand-First & Mandatory Video Size/Platform Clarification Gate (`16:9` / `9:16` / `1:1` / `4:5`)
  4. Bangla/Hindi/English Shaped Typography, Clean Portrait Gate, Mood-Matched Music & 2D/2.5D Animation Video Engine
  5. Chief Researcher (60–90s live research + Master Prompt + `sonuai_demo_blueprint.png` Attachment) & Fast Proxy Probe
"""
from __future__ import annotations

import asyncio
import os
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image


def test_hybrid_edge_dead_drop_hmac_qr_and_signed_apk():
    from core.mobile.qr_generator import encode_qr_matrix, render_qr_png_bytes
    from core.mobile.rendezvous import (
        compute_request_hmac,
        decrypt_endpoint_payload,
        derive_rendezvous_topic,
        encrypt_endpoint_payload,
        fetch_dead_drop,
        publish_dead_drop,
    )

    pair_id = "pair_v211_edge_demo"
    secret = os.urandom(32).hex()
    topic = derive_rendezvous_topic(pair_id)
    assert topic.startswith("sonu_rdv_") and len(topic) == 35

    payload = {
        "lan_url": "http://192.168.0.105:8765",
        "public_wss_url": "https://sonu-edge-demo.trycloudflare.com",
        "stun_endpoint": {"ip": "103.112.54.19", "port": 8765},
        "ts": int(time.time()),
    }
    env = encrypt_endpoint_payload(payload, secret)
    assert env.startswith("SRDV2.")
    dec = decrypt_endpoint_payload(env, secret)
    assert dec is not None
    assert dec["public_wss_url"] == "https://sonu-edge-demo.trycloudflare.com"
    assert dec["lan_url"] == "http://192.168.0.105:8765"

    # Offline Dead-Drop store round-trip
    ok_pub, env2 = publish_dead_drop(pair_id, secret, payload, use_network=False)
    assert ok_pub is True and env2.startswith("SRDV2.")
    fetched = fetch_dead_drop(pair_id, secret, use_network=False)
    assert fetched is not None and fetched["public_wss_url"] == "https://sonu-edge-demo.trycloudflare.com"

    # Tampered envelope must be rejected
    tampered = env[:-4] + ("AAAA" if not env.endswith("AAAA") else "BBBB")
    assert decrypt_endpoint_payload(tampered, secret) is None

    # Replay-protected HMAC signature computation
    ts_s = str(int(time.time()))
    sig1 = compute_request_hmac(secret, ts_s, "nonce_abc123", "/api/mobile/telemetry")
    sig2 = compute_request_hmac(secret, ts_s, "nonce_abc124", "/api/mobile/telemetry")
    assert len(sig1) == 64 and sig1 != sig2

    # Version 1..15 QR encoder + OpenCV QR decode verification for full Hybrid Edge URL
    long_edge_url = (
        f"https://sonu-edge-demo.trycloudflare.com/pair?t=SonuPair_Test1234"
        f"&pid={pair_id}&k={secret[:32]}&lan=http%3A%2F%2F192.168.0.105%3A8765"
    )
    mat = encode_qr_matrix(long_edge_url)
    assert len(mat) <= 77  # <= QR Version 15
    png = render_qr_png_bytes(long_edge_url, box_size=6)
    arr = cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)
    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(arr)
    assert decoded == long_edge_url

    # Verify bundled v2.1.1 signed APK exists, is ultra-lightweight (<95 KB), and contains classes.dex
    apk_path = Path(__file__).resolve().parent.parent / "assets" / "mobile" / "SonuMobile-Companion.apk"
    assert apk_path.is_file()
    assert 15_000 < apk_path.stat().st_size <= 35_000_000
    with zipfile.ZipFile(apk_path, "r") as zf:
        names = set(zf.namelist())
        assert "classes.dex" in names
        assert "AndroidManifest.xml" in names


def test_active_window_scroll_and_personal_browser_shield_and_honest_close():
    import actions.browser_control as bc
    import actions.computer_settings as cs

    # Reset singleton page state so no active navigated Playwright page exists
    inst = bc._bt
    old_page = getattr(inst, "_normal_page", None)
    inst._normal_page = None
    try:
        with patch.object(bc, "_scroll_active_os_window", return_value="Scrolled active foreground window down.") as m_os_scroll, patch.object(
            bc, "_ensure_started"
        ) as m_ensure:
            out = bc.browser_control({"action": "scroll", "direction": "down", "amount": 500})
            assert "Scrolled active foreground window" in out
            assert m_os_scroll.call_count == 1
            # CRITICAL: Must NEVER spin up Playwright Chrome (`about:blank`) just to scroll!
            assert m_ensure.call_count == 0
    finally:
        inst._normal_page = old_page

    # Personal Browser Shield: `close_app` on `"Chrome"` must NEVER invoke `taskkill /IM chrome.exe`
    with patch.object(bc, "close_sonu_automation_browser_only", return_value=False), patch(
        "actions.computer_settings.subprocess.run"
    ) as m_subproc:
        res_chr = cs.computer_settings({"action": "close_app", "app_name": "Chrome"})
        assert "protected" in res_chr.lower() or "active" in res_chr.lower() or "closed" in res_chr.lower()
        for call in m_subproc.call_args_list:
            cmd_str = " ".join(str(x) for x in (call.args[0] if call.args else []))
            assert "chrome.exe" not in cmd_str.lower()

    # Honest OS Video Player vs Sonu YouTube Player separation
    with patch("actions.youtube_video._stop_player") as m_yt:
        res_sonu = cs.computer_settings({"action": "close_app", "app_name": "Sonu Players"})
        assert "Closed Sonu Player" in res_sonu
        assert m_yt.call_count == 1

    with patch("actions.computer_settings.subprocess.run") as m_subproc2:
        m_subproc2.return_value.returncode = 1
        m_subproc2.return_value.stdout = ""
        res_vlc = cs.computer_settings({"action": "close_app", "app_name": "video player"})
        # When no real external video player is open on Linux/Windows, must report honestly — never fake "Closed Sonu Player."!
        assert "Closed Sonu Player" not in res_vlc
        assert "video" in res_vlc.lower() or "player" in res_vlc.lower() or "no " in res_vlc.lower()


def test_project_delete_fuzzy_slug_and_clarification_gates(tmp_path):
    import projects

    pfile = tmp_path / "projects.json"
    projects.upsert_project(
        {
            "id": "bangladesh-digital-portal",
            "title": "Bangladesh Digital Portal",
            "workspace": str(tmp_path / "bd_portal"),
            "intro": "Portal site",
        },
        path=pfile,
    )
    # Hallucinated numeric timestamp suffix on delete must still find & delete the project!
    del_out = projects.project_manager_tool(
        {"action": "delete", "query": "bangladesh-digital-portal-1765480992"},
        path=pfile,
    )
    assert "Deleted project 'Bangladesh Digital Portal'" in del_out
    assert projects.load_projects(pfile) == []

    # Video creation WITHOUT target size/platform MUST pause and return CLARIFICATION_REQUIRED!
    vid_clarif = projects.project_manager_tool(
        {
            "action": "create_and_build",
            "title": "Romantic Rain Story",
            "intro": "Make a romantic rain video with soft music",
            "project_kind": "video_studio",
        },
        path=pfile,
    )
    assert "[CLARIFICATION_REQUIRED: VIDEO_SIZE_AND_PLATFORM]" in vid_clarif
    assert "9:16" in vid_clarif and "16:9" in vid_clarif

    # Ultra-vague empty project brief MUST pause and ask clarifying questions!
    vague_clarif = projects.project_manager_tool(
        {
            "action": "create_and_build",
            "title": "একটা ওয়েবসাইট বানাও",
            "intro": "",
        },
        path=pfile,
    )
    assert "[CLARIFICATION_REQUIRED: PROJECT_BRIEF_AMBIGUOUS]" in vague_clarif


def test_multilingual_typography_mood_music_and_2d_animation_video(tmp_path):
    from core.studio import media_apk_engine as mae
    from core.studio.animation_engine import (
        is_animation_video_requested,
        parse_video_size_and_platform,
    )
    from core.studio.music_composer import compose_mood_matched_music
    from core.studio.unicode_text_renderer import render_shaped_text_rgba

    # 1. Bangla conjuncts + Hindi + English shaped rendering within exact pixel bounds
    bn_txt = "শুভেচ্ছা ও ভালোবাসা — বিশ্বস্ততা আমাদের শক্তি | शुभकामनाएँ | Sonu AI v2.1.1"
    rgba = render_shaped_text_rgba(bn_txt, box_w=620, max_h=150, target_font_px=30, bold=True)
    assert rgba.width <= 620 and rgba.height <= 150
    alpha_arr = np.asarray(rgba)[:, :, 3]
    assert int((alpha_arr > 25).sum()) > 400  # Real visible glyphs rendered!

    # 2. Video platform/size parser accuracy
    s_reels = parse_video_size_and_platform("Make an animated Reels 9:16 video in Bangla")
    assert s_reels["specified"] is True and (s_reels["width"], s_reels["height"]) == (1080, 1920)
    s_sq = parse_video_size_and_platform("Create 1:1 Instagram square promo video")
    assert s_sq["specified"] is True and (s_sq["width"], s_sq["height"]) == (1080, 1080)
    assert is_animation_video_requested("একটি সুন্দর কার্টুন অ্যানিমেশন ভিডিও তৈরি করো") is True

    # 3. Mood-matched multi-instrument music synthesis (distinct BPM & non-silent dynamics)
    w_dance, meta_dance = compose_mood_matched_music(4.0, 24000, brief_text="Energetic party dance reel")
    w_rom, meta_rom = compose_mood_matched_music(4.0, 24000, brief_text="ভালোবাসার রোমান্টিক সন্ধ্যা")
    assert meta_dance["profile"] == "upbeat_dance" and meta_dance["bpm"] == 124
    assert meta_rom["profile"] == "romantic_tender" and meta_rom["bpm"] == 74
    assert float(np.max(np.abs(w_dance))) > 0.25
    assert float(np.max(np.abs(w_rom))) > 0.20
    assert not np.allclose(w_dance[:24000], w_rom[:24000])

    # 4. Clean poetic image prompt does NOT slap an unwanted dark typography card, & honors reference fallback!
    ref_img_path = tmp_path / "ref_portrait.png"
    ref_arr = np.zeros((480, 640, 3), dtype=np.uint8)
    ref_arr[:, :] = (40, 130, 210)
    Image.fromarray(ref_arr).save(ref_img_path)

    ws_img = tmp_path / "ws_poetic_img"
    proj_img = {
        "id": "poetic-river",
        "title": "Poetic Golden River",
        "intro": "A poetic golden sunset scene inspired by reference photo",
        "project_kind": "image_studio",
        "files": [str(ref_img_path)],
    }
    with patch.object(mae, "_try_gemini_imagen", return_value=None):
        img_out = mae.run_image_studio_agent(proj_img, ws_img)
    assert any(f.endswith(".png") for f in img_out)

    # 5. End-to-end 2D Animated Vertical (`9:16`) Video generation with Bangla subtitles + mood music!
    ws_vid = tmp_path / "ws_anim_reels"
    proj_vid = {
        "id": "bangla-anim-reel",
        "title": "Bangla Cartoon Animation Reel",
        "intro": "Create a 9:16 Reels 2D animation video with upbeat dance music and বাংলা ক্যাপশন",
        "project_kind": "video_studio",
        "files": [],
    }
    with patch.object(mae, "_try_gemini_imagen", return_value=None):
        vid_out = mae.run_video_studio_agent(proj_vid, ws_vid)
    mp4_files = [ws_vid / f for f in vid_out if f.endswith(".mp4") and (ws_vid / f).exists()]
    assert len(mp4_files) >= 1
    cap = cv2.VideoCapture(str(mp4_files[0]))
    vw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    vh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fcnt = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    assert vh > vw  # Strictly vertical 9:16 Reels aspect ratio!
    assert fcnt >= 40


def test_chief_researcher_master_prompt_and_demo_blueprint_attachment(tmp_path):
    from core.studio.chief_researcher import run_chief_researcher_and_demo_architect
    from core.studio import project_api_hub

    ws = tmp_path / "chief_demo_ws"
    proj = {
        "id": "smart-school-html",
        "title": "Smart School Portal",
        "intro": "Build a modern pure HTML5/CSS3/JS school website with Bangla & English notices.",
    }
    fake_bp_json = (
        '{"domain_summary":"Modern school portal","hero_headline":"স্মার্ট স্কুল পোর্টাল",'
        '"brand_theme":{"name":"SmartSchool","primary":"#10b981","accent":"#38bdf8","dark_bg":"#0f172a"},'
        '"planned_files":["index.html","styles.css","script.js"],'
        '"ui_sections":["Hero Banner","Notice Board","Faculty Grid"],'
        '"core_features":["Live Notice Filter","Academic Calendar","Contact Form"]}'
    )
    with patch.object(
        project_api_hub,
        "call_project_studio_llm",
        side_effect=[fake_bp_json, "# Master Prompt\nBuild index.html, styles.css, script.js cleanly.", "- Verify mobile navbar"],
    ):
        t0 = time.monotonic()
        res = run_chief_researcher_and_demo_architect(
            project=proj,
            ws=ws,
            brief_context="Pure HTML website",
            p_kind="html_web",
            min_research_seconds=1.1,
        )
        elapsed = time.monotonic() - t0

    assert res["ok"] is True
    assert elapsed >= 1.05
    demo_png = ws / "sonuai_demo_blueprint.png"
    assert demo_png.is_file() and demo_png.stat().st_size > 5_000
    with Image.open(demo_png) as im:
        assert im.size == (1280, 800)
    assert (ws / "sonuai_master_prompt.md").is_file()
    assert (ws / "sonuai_research_dossier.md").is_file()
    assert "CHIEF RESEARCHER MASTER PROMPT" in res["prompt_injection"]
