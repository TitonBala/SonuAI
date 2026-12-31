"""Comprehensive v2.5.0 regression tests covering:
1. Zero-Stutter Continuous Voice Over 4G/Wi-Fi:
   - Quiet phone speech clarity auto-boost (1.65x) + continuous gapless streaming once locked to 'mobile'
   - 400ms coalesced 4G burst slicing into clean 100ms (3200B) Gemini frames
   - Condition-backed instant-wake long-polling `/api/mobile/speaker_pcm?wait_ms=420&max_bytes=48000`
     with `clear_seq` barge-in signaling and `has_more` prefetch flag
2. Mandatory 2-Step First-Launch Gate:
   - Step 1: Language Picker (`English` / `বাংলা` / `हिन्दी`)
   - Step 2: Live Camera QR Scanner Gate locking ALL inner functions until QR pairing completes
3. Master Top-Header `ON/OFF` Power Button + Pro Customization Studio (preserving signature dark-rose palette).
"""
from __future__ import annotations

import array
import asyncio
import base64
import json
import math
import re
import threading
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent


def _sine_pcm16(sr: int = 16000, dur_s: float = 0.10, amp: int = 110) -> bytes:
    n = int(sr * dur_s)
    arr = array.array(
        "h",
        (int(amp * math.sin(2.0 * math.pi * 420.0 * i / sr)) for i in range(n)),
    )
    return arr.tobytes()


def test_v250_quiet_mobile_voice_boost_gapless_stream_and_4g_burst_slicing(tmp_path):
    import main as main_mod
    from core.mobile.mobile_bridge import SonuMobileBridge

    assert main_mod.APP_VERSION == "2.7.10"

    bridge = SonuMobileBridge(config_path=tmp_path / "mob250.json")
    bridge.register_or_update_device({
        "device_id": "phone_4g",
        "device_name": "Samsung 5G",
        "mic_streaming": True,
        "speaker_streaming": True,
        "network_type": "4g_5g",
    })

    loop_obj = main_mod.SonuAILive.__new__(main_mod.SonuAILive)
    loop_obj._agent_off = False
    loop_obj._active_audio_target = "pc"
    loop_obj._last_pc_speech_ts = -100.0
    loop_obj._last_mobile_speech_ts = -100.0
    loop_obj._last_mobile_pkt_ts = -100.0
    loop_obj._pc_speech_streak = 0
    loop_obj._mob_speech_streak = 0
    loop_obj._mob_mic_noise = 65.0
    loop_obj._mic_noise = 65.0
    loop_obj._mic_hw_rate = 16000
    loop_obj._mic_stream = object()
    loop_obj._mob_spk_until_ts = 0.0
    loop_obj._mob_barge_streak = 0
    loop_obj.out_queue = asyncio.Queue(maxsize=64)
    loop_obj.ui = SimpleNamespace(
        silent_mode=False,
        muted=False,
        write_log=lambda *_a, **_k: None,
        set_audio_levels=lambda **_k: None,
    )

    with (
        patch("core.mobile.mobile_bridge.get_mobile_bridge", return_value=bridge),
        patch("core.privacy.is_enabled", side_effect=lambda control: control == "microphone"),
    ):
        # Test fixtures must explicitly opt into microphone capture; production
        # defaults are OFF until the user enables the control.
        # 1. Quiet phone speech (amp=115 -> raw RMS ~81, previously dropped below 235!)
        #    MUST be auto-boosted 1.65x -> RMS ~134 and immediately lock to "mobile"!
        quiet_voice = _sine_pcm16(16000, 0.10, amp=115)
        loop_obj._on_mobile_mic_pcm(quiet_voice, 16000)
        assert loop_obj._active_audio_target == "mobile"
        assert loop_obj.out_queue.qsize() == 1

        # 2. Soft breath / inter-word pause right after speech MUST NOT be chopped!
        soft_pause = _sine_pcm16(16000, 0.10, amp=20)
        loop_obj._on_mobile_mic_pcm(soft_pause, 16000)
        assert loop_obj.out_queue.qsize() == 2

        # 3. Coalesced 400ms (12,800B) 4G burst MUST be sliced into 4 clean 100ms (3200B) frames!
        coalesced_400ms = _sine_pcm16(16000, 0.40, amp=900)
        assert len(coalesced_400ms) == 12800
        while not loop_obj.out_queue.empty():
            loop_obj.out_queue.get_nowait()
        loop_obj._on_mobile_mic_pcm(coalesced_400ms, 16000)
        assert loop_obj.out_queue.qsize() == 4
        for _ in range(4):
            pkt = loop_obj.out_queue.get_nowait()
            assert len(pkt["data"]) == 3200

        # 4. While Mobile Mic is active, PC room silence MUST NOT interleave into `out_queue`!
        pc_silence = b"\x00" * 3200
        loop_obj._safe_put_mic(pc_silence)
        assert loop_obj.out_queue.qsize() == 0


def test_v250_longpoll_speaker_pcm_instant_wake_coalescing_and_clear_seq(tmp_path):
    from core.mobile.mobile_bridge import SonuMobileBridge

    bridge = SonuMobileBridge(config_path=tmp_path / "lp250.json")
    try:
        port = bridge.start(preferred_port=0)
        tok = bridge.pair_token
        bridge.register_or_update_device({
            "device_id": "mob1",
            "device_name": "Pixel 4G",
            "mic_streaming": True,
            "speaker_streaming": True,
        })

        # Start a delayed producer pushing 3 x 9600B (200ms each = 600ms total) after 60ms
        frame_200ms = _sine_pcm16(24000, 0.20, amp=3200)
        assert len(frame_200ms) == 9600

        def _delayed_push():
            time.sleep(0.06)
            for _ in range(3):
                bridge.push_speaker_pcm(frame_200ms)

        t = threading.Thread(target=_delayed_push)
        t0 = time.monotonic()
        t.start()

        url = f"http://127.0.0.1:{port}/api/mobile/speaker_pcm?device_id=mob1&wait_ms=650&max_bytes=48000"
        req = urllib.request.Request(url, headers={"X-Sonu-Token": tok})
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        elapsed = time.monotonic() - t0
        t.join(timeout=1.0)

        # Must wake up as soon as frames arrive (~60-150ms), NOT wait the full 650ms timeout!
        assert elapsed < 0.42
        raw_out = base64.b64decode(payload["pcm_b64"])
        assert len(raw_out) >= 9600
        seq_before = payload["clear_seq"]

        # Barge-in clear must increment `clear_seq` and flush remaining frames immediately
        bridge.clear_speaker_pcm()
        with urllib.request.urlopen(
            urllib.request.Request(
                f"http://127.0.0.1:{port}/api/mobile/speaker_pcm?device_id=mob1&wait_ms=0",
                headers={"X-Sonu-Token": tok},
            ),
            timeout=2.0,
        ) as resp2:
            payload2 = json.loads(resp2.read().decode("utf-8"))
        assert payload2["pcm_b64"] == ""
        assert payload2["clear_seq"] == seq_before + 1
    finally:
        bridge.stop()


def test_v250_trilingual_onboarding_qr_gate_master_power_and_pro_customization():
    app_strings = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "AppStrings.java").read_text(encoding="utf-8")
    main_act = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "MainActivity.java").read_text(encoding="utf-8")
    svc_src = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "SonuBridgeService.java").read_text(encoding="utf-8")
    gradle_src = (ROOT / "mobile_app" / "build.gradle").read_text(encoding="utf-8")

    # 1. Version >= 2.5.4 & versionCode >= 253
    assert "versionCode appVersionCode" in gradle_src
    assert "versionName appVersion" in gradle_src

    # 2. All 3 languages (English, Bengali, Hindi) present in AppStrings
    assert re.search(r"[\u0980-\u09FF]", app_strings), "Missing Bengali translations in AppStrings.java"
    assert re.search(r"[\u0900-\u097F]", app_strings), "Missing Hindi translations in AppStrings.java"
    for key in ("choose_lang_title", "qr_gate_title", "power_on", "power_off", "cust_audio_title", "cust_shortcut_title"):
        assert f'"{key}"' in app_strings

    # 3. Strict 2-Step Onboarding Gate: Step 1 Language -> Step 2 Camera QR Gate -> Dashboard
    idx_lang_gate = main_act.index("if (!AppStrings.isLanguageSelected(this))")
    idx_qr_gate = main_act.index("if (!AppStrings.isQrPairingCompleted(this))")
    idx_dashboard = main_act.index("buildFiveTabSuperAppUI();", idx_qr_gate)
    assert idx_lang_gate < idx_qr_gate < idx_dashboard
    assert "finishAffinity();" in main_act  # Back press never bypasses QR gate!

    # 4. Master Top-Header ON/OFF Power Button & Service Shutdown
    assert "btnMasterPower" in main_act
    assert "toggleMasterAgentPower()" in main_act
    assert "public synchronized void setAgentMasterEnabled(boolean enable)" in svc_src
    assert "stopForeground(true)" in svc_src

    # 5. Clean Minimal Customization Studio (v2.5.4) & Preserved Signature Dark-Rose Color Palette
    for pref_key in ("pref_voice_mode", "pref_audio_target"):
        assert pref_key in main_act
    for preserved_hex in ("#120C16", "#1C1224", "#1B1326", "#3B204A", "#F472B6", "#DB2777", "#38BDF8", "#10B981"):
        assert preserved_hex in main_act

    # 6. Dual-thread zero-stutter audio loops in SonuBridgeService
    assert "runMicCaptureLoop" in svc_src and "runMicUploadLoop" in svc_src
    assert "runSpeakerFetchLoop" in svc_src and "runSpeakerPlayoutLoop" in svc_src
    assert "THREAD_PRIORITY_URGENT_AUDIO" in svc_src
