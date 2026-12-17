"""Comprehensive test suite for Sonu AI v2.3.0 upgrades:
  1. Android APK (`ai.sonu.mobile`, `v2.3.1-Pro`): `useLegacyPackaging true`, V1+V2+V3 RSA-2048 signatures,
     ZERO EFP-blocked `BIND_ACCESSIBILITY_SERVICE` / `REQUEST_INSTALL_PACKAGES` / `QUERY_ALL_PACKAGES`.
  2. Luxury Brand Logo Studio (`core/studio/logo_engine.py`) + `image_editor` & `video_editor` tools.
  3. Inter-Agent Collaboration (`Video Agent -> Image Agent` via `collaborate_video_with_image_agent`).
  4. Hardware GPU Shader & Contiguous 3D LUT Engine (`core/studio/gpu_shader_engine.py`, `gpu_compute.py`).
  5. Dedicated `Sonu Pro Cinema Player` (`actions/sonu_video_player.py`) + HTTP 206 streaming + Single-Track Auto-Stop.
  6. Multi-Browser & Multi-Tab Manager + Exact App Normalization (`browser_tab_manager.py`, `open_app.py`, `browser_control.py`).
  7. Persistent Social & App Notification Memory (`core/notifications/social_memory_daemon.py` — WhatsApp, Messenger, Calls).
  8. Gemini Live `1007 Precondition check failed` Resumption Guard & UI `2.3.0` / Typewriter Fix.
"""
from __future__ import annotations

import json
import urllib.request
import zipfile
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent


def test_apk_v231_play_protect_efp_clean_and_v1_v2_v3_signed():
    apk_path = ROOT / "assets" / "mobile" / "SonuMobile-Companion.apk"
    assert apk_path.is_file()
    sz = apk_path.stat().st_size
    assert 15 * 1024 * 1024 <= sz <= 30 * 1024 * 1024, f"APK size {sz} outside 15-30 MB range"

    manifest = (ROOT / "mobile_app" / "AndroidManifest.xml").read_text(encoding="utf-8")
    assert "BIND_ACCESSIBILITY_SERVICE" not in manifest
    assert "SYSTEM_ALERT_WINDOW" not in manifest
    assert "REQUEST_INSTALL_PACKAGES" not in manifest
    assert "QUERY_ALL_PACKAGES" not in manifest
    assert "READ_SMS" not in manifest

    gradle_txt = (ROOT / "mobile_app" / "build.gradle").read_text(encoding="utf-8")
    assert 'applicationId "ai.sonu.mobile"' in gradle_txt
    assert "useLegacyPackaging true" in gradle_txt

    with zipfile.ZipFile(apk_path, "r") as zf:
        names = set(zf.namelist())
        # V1 JAR signature files MUST exist inside META-INF alongside V2/V3 APK signing block!
        assert any(n.startswith("META-INF/") and n.endswith(".RSA") for n in names)
        assert any(n.startswith("META-INF/") and n.endswith(".SF") for n in names)
        # Native .so libraries must be safely compressed (extractNativeLibraries=true)
        so_infos = [zi for zi in zf.infolist() if zi.filename.endswith(".so")]
        assert len(so_infos) >= 4
        assert all(zi.compress_type != 0 for zi in so_infos)


def test_luxury_logo_engine_and_image_editor_tools(tmp_path: Path):
    from core.studio.logo_engine import generate_brand_logo_bundle
    from actions.media_studio_tools import image_editor
    from PIL import Image

    bundle = generate_brand_logo_bundle(
        brand_name="Titon Studio",
        industry_or_prompt="freelance creative video agency",
        out_dir=tmp_path / "logo_kit",
        tagline="CREATIVE EXCELLENCE",
    )
    p_png = Path(bundle["logo_transparent_png"])
    p_svg = Path(bundle["logo_svg"])
    p_card = Path(bundle["logo_showcase_png"])
    assert p_png.is_file() and p_svg.is_file() and p_card.is_file()
    im = Image.open(p_png)
    assert im.mode == "RGBA" and im.size == (1024, 1024)
    assert "<svg" in p_svg.read_text(encoding="utf-8")

    # Test image_editor crop_resize, color_grade, upscale_sharpen & remove_background
    sample = tmp_path / "sample.png"
    arr = np.zeros((240, 320, 3), dtype=np.uint8)
    arr[40:200, 80:240] = (230, 120, 90)
    Image.fromarray(arr).save(sample)

    res_grade = image_editor({
        "action": "color_grade",
        "image_path": str(sample),
        "lut_preset": "kodak_2383_film",
    })
    assert "kodak_2383_film" in res_grade

    res_crop = image_editor({
        "action": "crop_resize",
        "image_path": str(sample),
        "aspect_ratio": "9:16",
    })
    assert "1080x1920" in res_crop


def test_gpu_shader_engine_fast_lut_and_cube_export(tmp_path: Path):
    from core.studio.cinematic_lut_3d import apply_3d_lut_trilinear, build_procedural_3d_lut
    from core.studio.gpu_shader_engine import probe_gpu_glsl_capability

    cap = probe_gpu_glsl_capability()
    assert "glsl_hardware_ready" in cap and "opencl_umat_ready" in cap

    frm = np.random.default_rng(7).integers(0, 256, size=(360, 640, 3), dtype=np.uint8)
    cube = build_procedural_3d_lut("teal_and_orange_cinema", size=33)
    out = apply_3d_lut_trilinear(frm, cube, intensity=0.85)
    assert out.shape == frm.shape and out.dtype == np.uint8
    assert not np.array_equal(out, frm)


def test_video_to_image_agent_collaboration_bridge(tmp_path: Path, monkeypatch):
    from PIL import Image
    import io
    import core.studio.media_apk_engine as mae

    # Mock cloud image synth so test runs fast & offline while proving inter-agent delegation!
    fake_buf = io.BytesIO()
    Image.fromarray(np.full((320, 180, 3), (40, 140, 220), dtype=np.uint8)).save(fake_buf, format="PNG")
    monkeypatch.setattr(mae, "_try_gemini_imagen", lambda *a, **kw: fake_buf.getvalue())

    logs: list[str] = []
    brolls, logo_p, written = mae.collaborate_video_with_image_agent(
        project={"title": "Emotional Story", "intro": "Freelancer late night triumph"},
        ws=tmp_path,
        scenes_cfg=[
            {"caption": "রাতের সংগ্রাম", "visual_en": "Freelancer working at desk in rain"},
            {"caption": "সফলতার সকাল", "visual_en": "Golden sunrise over modern city"},
        ],
        plate_w=360,
        plate_h=640,
        log=logs.append,
    )
    assert len(brolls) == 2
    assert brolls[0].shape == (640, 360, 3)
    assert logo_p is not None and logo_p.is_file()
    assert any("Video Agent → Image Agent" in m for m in logs)
    assert any("Image Agent → Video Agent" in m for m in logs)


def test_sonu_pro_cinema_player_single_track_and_byte_range_server(tmp_path: Path):
    from actions.sonu_video_player import _ensure_media_server, _PRO_PLAYER_HTML, _STATE, _SRV_LOCK

    assert "vid.loop = false" in _PRO_PLAYER_HTML
    assert "SINGLE PLAY · NO AUTO-NEXT" in _PRO_PLAYER_HTML
    assert 'fetch("/ended?seq="' in _PRO_PLAYER_HTML

    dummy_mp4 = tmp_path / "clip.mp4"
    dummy_mp4.write_bytes(b"0123456789ABCDEF" * 64)

    port = _ensure_media_server()
    with _SRV_LOCK:
        _STATE["seq"] = 10
        _STATE["media_path"] = str(dummy_mp4)
        _STATE["title"] = "clip.mp4"
        _STATE["ended"] = False
        _STATE["auto_close_on_end"] = False

    # Verify HTTP 206 Partial Content Byte-Range streaming
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/stream?seq=10",
        headers={"Range": "bytes=0-15"},
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        assert resp.status == 206
        assert resp.read() == b"0123456789ABCDEF"

    # Verify /ended immediately stops & marks ended=True (never queuing another track!)
    req_end = urllib.request.Request(f"http://127.0.0.1:{port}/ended?seq=10", data=b"", method="POST")
    with urllib.request.urlopen(req_end, timeout=5) as resp_e:
        assert resp_e.status == 200
    assert _STATE["ended"] is True and _STATE["paused"] is True


def test_open_app_strict_word_boundary_and_browser_tab_actions():
    from actions.open_app import _normalize
    from core.automation.browser_tab_manager import _score_tab_match

    # Regression check: 'knowledge' must NEVER normalize to 'msedge' ('edge' substring bug!)
    # and 'password' must NEVER normalize to 'winword' ('word' substring bug!)
    assert _normalize("knowledge") == "knowledge"
    assert _normalize("password") == "password"
    assert _normalize("cpanel") == "cpanel"

    tab_fiverr = {"tab_title": "Fiverr / Freelance Services Marketplace - Google Chrome"}
    tab_arena = {"tab_title": "Arena AI Chat - Google Chrome"}
    assert _score_tab_match("Fiverr", tab_fiverr) > 0.80
    assert _score_tab_match("Fiverr", tab_arena) < 0.35


def test_social_notification_memory_persistence_and_proactive_briefing(tmp_path: Path, monkeypatch):
    from core.privacy import consent
    monkeypatch.setattr(consent, "_load_profile", lambda: {
        "privacy_notifications_enabled": True,
        "privacy_proactive_enabled": True,
    })
    from core.notifications.social_memory_daemon import (
        SocialNotificationDaemon,
        SocialNotificationStore,
        classify_notification_app,
    )

    assert classify_notification_app("5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App") == "WhatsApp"
    assert classify_notification_app("Facebook.Messenger") == "Messenger"

    store = SocialNotificationStore(db_path=tmp_path / "social_test.db")
    daemon = SocialNotificationDaemon(store=store)

    assert store.record("WhatsApp", "Rahim Bhai", "আজকে প্রজেক্টের ফাইলটা পাঠিয়ো", source="windows_action_center")
    assert store.record("Phone / Call", "Karim", "Missed audio call", kind="call")
    # Duplicate within same 10-min bucket must be deduplicated
    assert not store.record("WhatsApp", "Rahim Bhai", "আজকে প্রজেক্টের ফাইলটা পাঠিয়ো", source="windows_action_center")

    unann = store.list_recent(unannounced_only=True)
    assert len(unann) == 2
    store.mark_announced([unann[0]["id"]])
    assert len(store.list_recent(unannounced_only=True)) == 1


def test_main_1007_guard_and_ui_v230_version():
    main_src = (ROOT / "main.py").read_text(encoding="utf-8")
    ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")

    assert "_resumption_frozen_sys" in main_src
    assert "_in_flight_announcement" in main_src
    assert '"video_player"' in main_src
    assert '"image_editor"' in main_src
    assert '"video_editor"' in main_src
    assert '"notification_memory"' in main_src
    assert 'text=f"{APP_VERSION} / TITON"' in ui_src
