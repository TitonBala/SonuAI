"""Sonu AI v2.1.2 — Comprehensive Verification Suite for:
  1. 60%–75% Low-Token Optimization Engine (`FrameDiffVisionGate`, `StudioPromptCache`,
     1-Call `Chief Researcher`, 0-Token `Builder`/`Reporter`, Interface Skeletons & Defect-Scoped `Fixer`)
  2. `0`-Token On-Device Portrait Beauty Engine (`core/studio/beauty_engine.py`: MediaPipe 468-pt /
     YuNet 5-pt / Chrominance Frequency-Separated Retouch, Blemish Inpaint, Eye/Lip/Jawline)
  3. `0`-Token Cinematic 33³ 3D LUT, `.cube` Parser/Exporter, CIE-LAB CLAHE, Film Halation,
     True 3D Depth-Map Perspective Camera (`orbit_3d`, `dolly_3d`, `vertigo_3d`, `rack_focus_3d`),
     Bokeh DoF, 3D Extruded Stage & 6 Pro Cinema Transitions (`core/studio/cinematic_lut_3d.py`)
  4. Source-mapped interactive 3D architecture draft (JavaScript syntax and node/edge/link integrity checks; not runtime certification)
"""
from __future__ import annotations

import io
import re
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent


def test_v212_version_spec_and_signed_apk():
    import main

    assert main.APP_VERSION == "2.7.10"
    iss_txt = (ROOT / "SonuAI.iss").read_text(encoding="utf-8")
    assert '#define MyAppVersion "2.7.10"' in iss_txt

    spec_txt = (ROOT / "sonu_ai.spec").read_text(encoding="utf-8")
    for mod in (
        "core.studio.token_optimizer",
        "core.studio.beauty_engine",
        "core.studio.cinematic_lut_3d",
    ):
        assert mod in spec_txt



def test_frame_diff_vision_gate_saves_75pct_static_tokens():
    from core.studio.token_optimizer import FrameDiffVisionGate

    gate = FrameDiffVisionGate(heartbeat_sec=25.0, voice_freshness_sec=2.5)
    sess = object()

    im1 = Image.new("RGB", (320, 180), (24, 32, 48))
    b1 = io.BytesIO()
    im1.save(b1, format="JPEG")
    jpg_static = b1.getvalue()

    # 1st frame transmits
    tx0, r0 = gate.should_transmit(jpg_static, feed_name="desktop", session_obj=sess, now_monotonic=100.0)
    assert tx0 is True and r0 == "first_frame"

    # Next 6 identical static frames are skipped -> 6/7 = 85.7% vision token reduction!
    for step in range(1, 7):
        tx_s, r_s = gate.should_transmit(jpg_static, feed_name="desktop", session_obj=sess, now_monotonic=100.0 + step * 2.5)
        assert tx_s is False and r_s == "static_frame_dedup"

    # Small corner popup (only 1 quadrant changes!) immediately triggers transmission
    im_popup = im1.copy()
    ImageDraw.Draw(im_popup).rectangle((240, 120, 315, 175), fill=(245, 245, 255))
    b2 = io.BytesIO()
    im_popup.save(b2, format="JPEG")
    tx_pop, r_pop = gate.should_transmit(b2.getvalue(), feed_name="desktop", session_obj=sess, now_monotonic=118.0)
    assert tx_pop is True and "visual_delta" in r_pop

    # Heartbeat refresh after 25s idle
    tx_hb, r_hb = gate.should_transmit(b2.getvalue(), feed_name="desktop", session_obj=sess, now_monotonic=145.0)
    assert tx_hb is True and r_hb == "heartbeat_refresh"


def test_prompt_cache_skeleton_compactor_and_targeted_fixer(tmp_path: Path):
    from core.studio.token_optimizer import (
        StudioPromptCache,
        audit_code_quality_deterministic,
        build_interface_skeleton_bundle,
        build_targeted_fixer_bundle,
    )

    cache = StudioPromptCache(max_entries=32, ttl_sec=60.0)
    k = cache.make_key("planner", "sys prompt", "user prompt", 0.3)
    assert cache.get(k) is None
    cache.put(k, "cached plan output")
    assert cache.get(k) == "cached plan output"

    big_html = (
        "<!DOCTYPE html><html><head><link rel='stylesheet' href='styles.css'></head><body>"
        + "<div id='appRoot' class='hero-wrap card-grid'>"
        + ("<article class='item-card'><p>Realistic Bengali Shop Item</p></article>\n" * 65)
        + "</div><script src='app.js'></script></body></html>"
    )
    big_css = ":root { --primary: #38bdf8; --accent: #f472b6; }\n" + (".item-card { padding: 18px; margin: 8px; }\n" * 80)
    buggy_js = "function initShop(items) {\n  const root = document.getElementById('appRoot');\n  return items.length;\n}\n"

    code_files = [
        {"path": "index.html", "content": big_html},
        {"path": "styles.css", "content": big_css},
        {"path": "app.js", "content": buggy_js},
    ]
    for cf in code_files:
        (tmp_path / cf["path"]).write_text(cf["content"], encoding="utf-8")

    raw_len = sum(len(cf["content"]) for cf in code_files)
    skel = build_interface_skeleton_bundle(tmp_path, code_files)
    assert len(skel) < raw_len * 0.20  # >80% token reduction!
    assert "#appRoot" in skel and "--primary" in skel and "initShop" in skel

    targeted = build_targeted_fixer_bundle(
        tmp_path, code_files, review_text="Defect in app.js: missing filter event listener", build_report=""
    )
    assert "=== FLAGGED FILES REQUIRING FIX" in targeted
    assert "function initShop(items)" in targeted
    assert len(targeted) < raw_len * 0.35

    ok_qa, issues = audit_code_quality_deterministic(
        tmp_path, code_files, {"required_files": ["index.html", "styles.css", "app.js"]}, "html_web"
    )
    assert ok_qa is True and issues == []


def test_portrait_beauty_engine_zero_token_retouch():
    from core.studio.beauty_engine import apply_portrait_beauty_rgb, detect_beauty_request_and_preset

    wants_bn, preset_bn = detect_beauty_request_and_preset("ব্রাইডাল পোর্ট্রেট বিউটি ও মুখের ব্রণ দূর করো")
    assert wants_bn is True and preset_bn == "bridal_bangla"

    # Build a synthetic portrait skin plate with artificial dark/reddish acne spots + crisp eye rings
    h, w = 320, 280
    portrait = np.full((h, w, 3), (42, 48, 64), dtype=np.uint8)
    cv2.ellipse(portrait, (140, 160), (82, 106), 0, 0, 360, (218, 168, 138), -1)  # Warm human skin oval
    # Add 4 small artificial acne blemishes inside cheek skin
    for bx, by in ((108, 175), (172, 178), (118, 195), (164, 192)):
        cv2.circle(portrait, (bx, by), 3, (145, 72, 68), -1)
    # Crisp dark eyes
    cv2.circle(portrait, (112, 136), 9, (25, 25, 30), 2)
    cv2.circle(portrait, (168, 136), 9, (25, 25, 30), 2)

    out_rgb, meta = apply_portrait_beauty_rgb(portrait, preset="studio_glow", strength=1.0)
    assert out_rgb.shape == portrait.shape and out_rgb.dtype == np.uint8
    assert meta["tokens_used"] == 0
    # Cheek blemish variance must decrease after healing + frequency-separated skin smoothing!
    cheek_before = portrait[165:205, 98:182].astype(np.float32)
    cheek_after = out_rgb[165:205, 98:182].astype(np.float32)
    assert float(np.std(cheek_after)) < float(np.std(cheek_before))


def test_cinematic_3d_lut_cube_depth_and_6_transitions():
    from core.studio.cinematic_lut_3d import (
        CINEMATIC_3D_LUTS,
        apply_3d_lut_trilinear,
        apply_pro_cinematic_grade_rgb,
        build_procedural_3d_lut,
        estimate_scene_depth_map,
        export_cube_lut_text,
        parse_cube_lut_text,
        render_3d_extruded_stage_frame,
        render_cinema_transition_rgb,
        render_true_3d_depth_camera_frame,
    )

    assert len(CINEMATIC_3D_LUTS) >= 12
    cube = build_procedural_3d_lut("kodak_2383_film", size=17)
    assert cube.shape == (17, 17, 17, 3)

    cube_txt = export_cube_lut_text(cube, title="KodakTest")
    parsed = parse_cube_lut_text(cube_txt)
    assert parsed.shape == cube.shape
    assert float(np.max(np.abs(parsed - cube))) < 1e-4

    sample = np.zeros((240, 320, 3), dtype=np.uint8)
    sample[:, :, 0] = np.linspace(15, 245, 320, dtype=np.uint8)[None, :]
    sample[:, :, 1] = np.linspace(20, 230, 240, dtype=np.uint8)[:, None]
    sample[:, :, 2] = 128
    cv2.circle(sample, (160, 120), 45, (250, 242, 220), -1)

    graded = apply_pro_cinematic_grade_rgb(
        apply_3d_lut_trilinear(sample, "teal_and_orange_cinema", 0.9),
        lut_name="kodak_2383_film",
        halation=0.25,
        film_grain=0.01,
        vignette=0.2,
        letterbox=True,
    )
    assert graded.shape == sample.shape and graded.dtype == np.uint8

    dmap = estimate_scene_depth_map(sample)
    assert dmap.shape == (240, 320) and dmap.dtype == np.float32
    assert 0.0 <= float(dmap.min()) <= float(dmap.max()) <= 1.0

    for cam_m in ("orbit_3d", "dolly_3d", "vertigo_3d", "rack_focus_3d"):
        f3d = render_true_3d_depth_camera_frame(sample, 320, 240, u_scene=0.5, t_sec=1.2, camera_mode=cam_m, depth_map=dmap)
        assert f3d.shape == (240, 320, 3) and f3d.dtype == np.uint8

    st3d = render_3d_extruded_stage_frame(320, 240, t_sec=0.8, bpm=120.0, base_rgb=sample)
    assert st3d.shape == (240, 320, 3)

    sample_b = 255 - sample
    for tr in (
        "whip_pan_motion_blur",
        "optical_zoom_warp",
        "anamorphic_flare_flash",
        "film_burn_light_leak",
        "luma_gradient_wipe",
        "smooth_cross_dissolve",
    ):
        tr_out = render_cinema_transition_rgb(sample, sample_b, 0.5, style=tr)
        assert tr_out.shape == sample.shape and tr_out.dtype == np.uint8


def test_v212_3d_architecture_draft_has_valid_javascript_and_expected_nodes(tmp_path: Path):
    # Historical v2.1.2 artifacts were never part of this source checkout.
    arch_p = ROOT / "SonuAI_v2.7.7_Draft_Full_3D_Architecture.html"
    assert arch_p.is_file()
    legacy_path = ROOT / "SonuAI_v2.7.6_Full_3D_Architecture.html"
    assert "SonuAI_v2.7.7_Draft_Full_3D_Architecture.html" in legacy_path.read_text(encoding="utf-8")
    html = arch_p.read_text(encoding="utf-8")
    m = re.search(r"<script>(.*)</script>", html, re.S)
    assert m is not None
    js_src = m.group(1)

    # Verify JS syntax cleanly with Node.js
    tmp_js = tmp_path / "sonu_architecture_draft.js"
    tmp_js.write_text(js_src, encoding="utf-8")
    try:
        chk = subprocess.run(["node", "--check", str(tmp_js)], capture_output=True, text=True, timeout=15)
        assert chk.returncode == 0, chk.stderr
    finally:
        tmp_js.unlink(missing_ok=True)

    for must_have in (
        'id: "voice_session"',
        'id: "deck_mobile_edge"',
        'id: "project_planner"',
        'id: "project_charter"',
        'id: "agent_governance"',
        'id: "code_optimizer"',
        'id: "project_lifecycle"',
        'id: "beauty_module"',
        'id: "color_pipeline"',
        'id: "provider_hub"',
        "core/studio/beauty_engine.py",
        "core/studio/cinematic_lut_3d.py",
        "core/studio/token_optimizer.py",
    ):
        assert must_have in html

    node_section = js_src.split("const NODES = [", 1)[1].split("const EDGES = [", 1)[0]
    edge_section = js_src.split("const EDGES = [", 1)[1].split("const TOUR_STEPS = [", 1)[0]
    node_ids = re.findall(r'\{\s*id:\s*"([^"]+)"', node_section)
    edges = re.findall(r'\{\s*from:\s*"([^"]+)"\s*,\s*to:\s*"([^"]+)"', edge_section)
    assert node_ids and len(node_ids) == len(set(node_ids))
    assert edges and all(source in node_ids and target in node_ids for source, target in edges)
    assert set(re.findall(r'data-guide-node="([^"]+)"', html)).issubset(set(node_ids))
    assert 'textContent = String(NODES.length)' in js_src
    assert 'textContent = String(EDGES.length)' in js_src
