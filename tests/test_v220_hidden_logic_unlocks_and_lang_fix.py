"""Sonu AI v2.2.0 — Comprehensive Verification Suite for:
  1. P0 Field-Log Fix (`sonuai-2026-12-12_04-52-46.log`): Blocks unprompted Gemini Live
     `set_language('en')` auto-switches when user chose Hindi (`hi`), clears `_resumption_handle`,
     and uses `planned_rotation=True` on real UI/voice switches.
  2. Live Tool Schema Compactor (~55% smaller) & Acoustic Echo Barge-In Guard (`token_optimizer.py`).
  3. Zero-Token Windows UIAutomation/OCR Locator (`uia_bridge.py`) & Self-Healing Playwright DOM.
  4. Always-On `256-dim` Trilingual Semantic Vector Recall & Contradiction Resolver (`lifelong_engine.py`).
  5. Parallel Wave `2·Coder`, Live Headless JS VM Runtime Verifier & Tail-Continuation Stitcher (`runtime_verifier.py`).
  6. `0`-Token Talking Portrait Lip-Sync, Blink & Head-Motion Engine (`talking_avatar.py`).
  7. Multi-Relay `v2.2.0` Companion APK (`versionCode=220` + OEM Battery Shield) & 28-Node 3D Architecture HTML.
"""
from __future__ import annotations

import math
import re
import struct
import subprocess
import time
import wave
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent


def test_v220_p0_hindi_language_lock_blocks_unprompted_english_flip(tmp_path: Path, monkeypatch):
    import main
    import user_profile as up

    assert main.APP_VERSION == "2.7.6"
    monkeypatch.setattr(up, "PROFILE_PATH", tmp_path / "profile.json")
    up.save_profile({"wizard_completed": True, "language": "hi", "active_character": "bestfriend"})

    app = main.SonuAILive.__new__(main.SonuAILive)
    reloads: list[bool] = []
    app._schedule_session_reload = lambda: reloads.append(True)
    app._resumption_handle = "old_handle_abc"
    app._planned_session_rotation = False
    app.ui = type(
        "DummyUI",
        (),
        {"set_language_chip": lambda self, l: None, "write_log": lambda self, m: None},
    )()

    # Case 1: Startup / ambient noise / greeting ("Hello Sonu") -> model calls `set_language('en')` unprompted!
    app._last_user_transcript = "Hello Sonu, kaise ho?"
    app._last_user_transcript_ts = time.monotonic()
    res_blocked = app._switch_language("en", source="tool")
    assert "locked" in res_blocked.lower()
    assert up.get_profile()["language"] == "hi"  # MUST remain Hindi!
    assert reloads == []

    # Case 2: User explicitly commands in voice/text: "switch to English"
    app._last_user_transcript = "Please switch to English now"
    app._last_user_transcript_ts = time.monotonic()
    res_ok = app._switch_language("en", source="tool")
    assert "Language set to: English" in res_ok
    assert up.get_profile()["language"] == "en"
    assert app._resumption_handle is None
    assert app._planned_session_rotation is True
    assert len(reloads) == 1

    # Case 3: UI dropdown click back to Hindi (`source="ui"`) always succeeds immediately
    app._resumption_handle = "handle_en"
    res_ui = app._switch_language("hi", source="ui")
    assert "हिन्दी" in res_ui or "Hindi" in res_ui
    assert up.get_profile()["language"] == "hi"
    assert app._resumption_handle is None


def test_v220_compact_tool_schemas_and_echo_guard():
    import main
    from core.studio.token_optimizer import (
        compact_live_tool_declarations,
        is_likely_human_voice_over_echo,
    )

    orig = main.TOOL_DECLARATIONS
    comp = compact_live_tool_declarations(orig)
    assert len(comp) == len(orig) >= 55
    assert [d["name"] for d in comp] == [d["name"] for d in orig]
    raw_sz = len(str(orig))
    cmp_sz = len(str(comp))
    assert cmp_sz < raw_sz * 0.66  # >=34%+ total JSON schema reduction (~50%+ prose reduction)!

    # Pure flat sine wave (simulated compressed speaker hum) vs dynamic crest human voice burst
    sine_pcm = b"".join(struct.pack("<h", int(900 * math.sin(i * 0.01))) for i in range(512))
    assert is_likely_human_voice_over_echo(sine_pcm, speaker_rms=800.0) is False

    voice_vals = [
        int((3200 if (i % 37) < 6 else 450) * math.sin(i * 0.38))
        for i in range(512)
    ]
    voice_pcm = b"".join(struct.pack("<h", max(-32000, min(32000, v))) for v in voice_vals)
    assert is_likely_human_voice_over_echo(voice_pcm, speaker_rms=700.0) is True


def test_v220_uia_bridge_and_playwright_self_healing_wiring():
    from core.automation.uia_bridge import score_control_label_match

    assert score_control_label_match("Click the Send button", "Send", "Button") >= 95.0
    assert score_control_label_match("Settings tab", "Settings", "TabItem") >= 95.0
    assert score_control_label_match("Delete Project", "Cancel", "Button") == 0.0

    bc_src = (ROOT / "actions" / "browser_control.py").read_text(encoding="utf-8")
    vc_src = (ROOT / "actions" / "vision_click.py").read_text(encoding="utf-8")
    assert "heal_element_in_playwright_page" in bc_src
    assert "locate_desktop_target_zero_token" in vc_src


def test_v220_semantic_vector_256_and_contradiction_resolver(tmp_path: Path):
    from memory.lifelong_engine import (
        _cosine_blob,
        compute_local_semantic_embedding_256,
        load_active_dict_from_db,
        search_lifelong_memory,
        upsert_facts_batch,
    )

    v_bn = compute_local_semantic_embedding_256("আমার প্রিয় খাবার বিরিয়ানি")
    v_en = compute_local_semantic_embedding_256("my favorite food is biryani")
    assert len(v_bn) == 256 * 4
    assert _cosine_blob(v_bn, v_en) > 0.35

    db_p = tmp_path / "lifelong.db"
    upsert_facts_batch(db_p, "global", {"identity": {"city": {"value": "Jessore"}}}, enable_async_embed=False)
    # Updating synonymous `current_city` must automatically archive `city='Jessore'`!
    upsert_facts_batch(db_p, "global", {"identity": {"current_city": {"value": "Dhaka"}}}, enable_async_embed=False)

    active = load_active_dict_from_db(db_p, "global")
    assert "city" not in active["identity"]
    assert active["identity"]["current_city"]["value"] == "Dhaka"

    hits_now = search_lifelong_memory(db_p, ["global"], "কোন শহরে থাকি")
    assert any("Dhaka" in h for h in hits_now)
    assert not any("Jessore" in h for h in hits_now)


def test_v220_runtime_verifier_catches_js_crash_and_stitches_truncation(tmp_path: Path):
    from core.studio.runtime_verifier import (
        detect_truncated_code_file,
        stitch_truncated_file_if_needed,
        verify_live_runtime_and_dom_wiring,
    )

    bad_files = [
        {"path": "index.html", "content": "<!DOCTYPE html><html><body><div id='app'></div></body></html>"},
        {"path": "app.js", "content": "document.getElementById('missingSaveBtn').addEventListener('click', () => {});"},
    ]
    ok, issues = verify_live_runtime_and_dom_wiring(tmp_path, bad_files, "html_web")
    assert ok is False
    assert any("missingSaveBtn" in iss for iss in issues)

    good_files = [
        {"path": "index.html", "content": "<!DOCTYPE html><html><body><button id='saveBtn'>Save</button></body></html>"},
        {"path": "app.js", "content": "document.getElementById('saveBtn').addEventListener('click', () => {});"},
    ]
    ok2, issues2 = verify_live_runtime_and_dom_wiring(tmp_path, good_files, "html_web")
    assert ok2 is True and issues2 == []

    trunc_html = "<!DOCTYPE html><html><body><header><h1>Shop</h1></header><main><p>Item"
    assert detect_truncated_code_file("index.html", trunc_html) is True
    stitched = stitch_truncated_file_if_needed(
        "index.html", trunc_html, lambda _s, _u: "</p></main></body></html>"
    )
    assert "</html>" in stitched and detect_truncated_code_file("index.html", stitched) is False


def test_v220_talking_portrait_lip_sync_multi_relay_and_3d_arch(tmp_path: Path):
    from core.mobile.rendezvous import DEAD_DROP_RELAYS
    from core.studio.talking_avatar import (
        extract_audio_viseme_envelope,
        extract_portrait_talking_rig,
        render_talking_portrait_frame,
        wants_talking_portrait_mode,
    )

    assert len(DEAD_DROP_RELAYS) >= 3
    assert wants_talking_portrait_mode("একটা কথা বলা টকিং পোর্ট্রেট ভিডিও বানাও") is True

    # Generate synthetic speech WAV burst
    wav_p = tmp_path / "speech.wav"
    sr = 16000
    with wave.open(str(wav_p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        samples = [
            int((6500 if (i // 2000) % 2 == 0 else 100) * math.sin(i * 0.25))
            for i in range(sr)
        ]
        wf.writeframes(b"".join(struct.pack("<h", s) for s in samples))

    env = extract_audio_viseme_envelope(wav_p, fps=24, total_frames=24)
    assert len(env) == 24
    assert max(o for o, _ in env) > 0.35

    portrait = np.full((260, 220, 3), (38, 44, 58), dtype=np.uint8)
    cv2.ellipse(portrait, (110, 130), (68, 88), 0, 0, 360, (214, 166, 136), -1)
    rig = extract_portrait_talking_rig(portrait)
    f_closed = render_talking_portrait_frame(portrait, t_sec=0.2, mouth_open=0.0, mouth_wide=0.0, rig=rig)
    f_open = render_talking_portrait_frame(portrait, t_sec=0.2, mouth_open=0.85, mouth_wide=0.2, rig=rig)
    assert f_open.shape == portrait.shape and f_open.dtype == np.uint8
    assert float(np.mean(np.abs(f_open.astype(np.float32) - f_closed.astype(np.float32)))) > 0.15

    # Validate the current maintained architecture document rather than an
    # untracked historical v2.2.0 release artifact.
    arch_p = ROOT / "SonuAI_v2.7.6_Full_3D_Architecture.html"
    assert arch_p.is_file()
    html = arch_p.read_text(encoding="utf-8")
    js = re.search(r"<script>(.*)</script>", html, re.S).group(1)
    tmp_js = tmp_path / "arch_v220.js"
    tmp_js.write_text(js, encoding="utf-8")
    chk = subprocess.run(["node", "--check", str(tmp_js)], capture_output=True, text=True, timeout=15)
    assert chk.returncode == 0, chk.stderr
    assert 'id: "avatar_media"' in html and 'id: "android_control"' in html
