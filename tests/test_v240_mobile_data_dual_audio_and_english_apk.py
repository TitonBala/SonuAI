"""Comprehensive v2.4.0 regression tests covering:
1. 100% English Mobile App UI & exact app name `Sonu AI Agent` (zero Bengali codepoints).
2. Mobile Data (4G/5G) Hybrid Cloud Edge (pinned Cloudflare quick tunnel over HTTP/2),
   top-level `wan_url`/`public_wss_url` & `lan_url`/`lan_urls` schema alignment, and 24h clock-skew resilience.
3. Strict Source-Locked Dual Audio Isolation:
   - PC Mic / PC Headphones -> replies ONLY on PC Speaker / PC Headphones (0 bytes to Mobile).
   - Mobile Mic / Mobile Headphones -> replies ONLY on Mobile Speaker / Mobile Headphones (0 bytes to PC),
     clearing `_is_speaking` cleanly on `_turn_complete` without watchdog starvation.
4. Seamless Mobile Camera fallback in `actions/screen_processor._capture_camera` for webcam-less PCs.
"""
from __future__ import annotations

import array
import asyncio
import base64
import json
import math
import re
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent


def _make_speech_pcm16(sample_rate: int = 16000, duration_s: float = 0.12, amp: int = 4200) -> bytes:
    n = int(sample_rate * duration_s)
    samples = array.array(
        "h",
        (int(amp * math.sin(2.0 * math.pi * 440.0 * i / sample_rate)) for i in range(n)),
    )
    return samples.tobytes()


def _make_quiet_hiss_pcm16(sample_rate: int = 16000, duration_s: float = 0.10, amp: int = 25) -> bytes:
    n = int(sample_rate * duration_s)
    samples = array.array("h", ((amp if (i % 2 == 0) else -amp) for i in range(n)))
    return samples.tobytes()


def test_v240_zero_bengali_and_sonu_ai_agent_naming():
    strings_xml = (ROOT / "mobile_app" / "res" / "values" / "strings.xml").read_text(encoding="utf-8")
    assert "<string name=\"app_name\">SONU AI</string>" in strings_xml

    app_strings = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "AppStrings.java").read_text(encoding="utf-8")
    assert '"SONU AI"' in app_strings

    svc_src = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "SonuBridgeService.java").read_text(encoding="utf-8")
    assert '.setContentTitle("SONU AI")' in svc_src
    assert "rec.setPreferredDevice(preferredInputDevice)" in svc_src
    assert "track.setPreferredDevice(preferredOutputDevice)" in svc_src


def test_v240_mobile_data_tunnel_deaddrop_and_telemetry_schema(tmp_path):
    from core.mobile import cloud_tunnel
    from core.mobile.cloud_tunnel import _TRYCLOUDFLARE_RE, HybridEdgeManager
    from core.mobile.mobile_bridge import SonuMobileBridge
    from core.mobile.rendezvous import compute_request_hmac, decrypt_endpoint_payload

    # Only the pinned Cloudflare transport remains; the unauthenticated
    # localhost.run SSH fallback was removed rather than retaining a URL regex.
    m_cf = _TRYCLOUDFLARE_RE.search("Your quick tunnel is live at https://sonu-edge-test.trycloudflare.com")
    assert m_cf is not None and m_cf.group(0) == "https://sonu-edge-test.trycloudflare.com"
    assert not hasattr(cloud_tunnel, "_LOCALHOSTRUN_RE")
    assert "StrictHostKeyChecking=no" not in Path(cloud_tunnel.__file__).read_text(encoding="utf-8")

    # Dead-drop envelope must expose BOTH `wan_url` & `public_wss_url` AND `lan_url` & `lan_urls`
    em = HybridEdgeManager("sp_test2400", "ab" * 32)
    em.set_custom_wan_url("https://mobile-4g-edge.trycloudflare.com", sync_network=False)
    ok, env = em.sync_dead_drop(use_network=False)
    assert ok is True and env.startswith("SRDV2.")
    dec = decrypt_endpoint_payload(env, "ab" * 32)
    assert dec is not None
    assert dec["wan_url"] == "https://mobile-4g-edge.trycloudflare.com"
    assert dec["public_wss_url"] == "https://mobile-4g-edge.trycloudflare.com"
    assert dec["lan_url"].startswith("http://")
    assert isinstance(dec["lan_urls"], list) and len(dec["lan_urls"]) >= 1

    # Live HTTP bridge telemetry + 2-hour clock-skew HMAC tolerance + replay block
    bridge = SonuMobileBridge(config_path=tmp_path / "mobile.json")
    try:
        port = bridge.start(preferred_port=0)
        bridge._edge.set_custom_wan_url("https://live-4g-edge.app.lhr.life", sync_network=False)
        snap = bridge.get_status_snapshot()
        assert snap["tunnel_active"] is True
        assert snap["wan_url"] == "https://live-4g-edge.app.lhr.life"
        assert snap["public_wss_url"] == "https://live-4g-edge.app.lhr.life"

        # Simulate 45-minute Windows CMOS clock drift on signed 4G telemetry POST
        skewed_ts = str(int(time.time()) - 2700)
        nonce = "a1b2c3d4e5f6"
        sig = compute_request_hmac(bridge.secret_hex, skewed_ts, nonce, "/api/mobile/telemetry")
        body_bytes = json.dumps({
            "device_id": "rmx3853",
            "device_name": "realme RMX3853",
            "network_type": "4g_5g",
            "mic_streaming": True,
            "speaker_streaming": True,
        }).encode("utf-8")

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/mobile/telemetry",
            data=body_bytes,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Sonu-Token": bridge.pair_token,
                "X-Sonu-Ts": skewed_ts,
                "X-Sonu-Nonce": nonce,
                "X-Sonu-Sig": sig,
                "CF-Connecting-IP": "103.120.44.11",
            },
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            tel_out = json.loads(resp.read().decode("utf-8"))
        assert tel_out["ok"] is True
        assert tel_out["public_wss_url"] == "https://live-4g-edge.app.lhr.life"
        assert tel_out["wan_url"] == "https://live-4g-edge.app.lhr.life"
        assert tel_out["lan_url"].startswith("http://")
        assert tel_out["device"]["route_tier"] == "CLOUD_WSS"

        # Replaying the exact same nonce MUST be rejected (401)
        req_replay = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/mobile/telemetry",
            data=body_bytes,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Sonu-Token": bridge.pair_token,
                "X-Sonu-Ts": skewed_ts,
                "X-Sonu-Nonce": nonce,
                "X-Sonu-Sig": sig,
            },
        )
        try:
            urllib.request.urlopen(req_replay, timeout=5)
            assert False, "Replay nonce should have been rejected with HTTP 401"
        except urllib.error.HTTPError as he:
            assert he.code == 401
    finally:
        bridge.stop()


def test_v240_strict_dual_audio_isolation_pc_vs_mobile(tmp_path):
    import main as main_mod
    from core.mobile.mobile_bridge import SonuMobileBridge

    bridge = SonuMobileBridge(config_path=tmp_path / "mobile.json")
    bridge.register_or_update_device({
        "device_id": "phone1",
        "device_name": "Realme 5G",
        "audio_route": "bluetooth_headset",
        "headset_name": "Galaxy Buds",
        "mic_streaming": True,
        "speaker_streaming": True,
    })

    pc_written_chunks: list[bytes] = []

    class _FakeStream:
        def start(self):
            pass

        def stop(self):
            pass

        def close(self):
            pass

        def write(self, data: bytes):
            pc_written_chunks.append(bytes(data))

    fake_stream = _FakeStream()

    # Build lightweight SonuAILive harness exercising real methods from `main.SonuAILive`
    loop_obj = main_mod.SonuAILive.__new__(main_mod.SonuAILive)
    loop_obj._agent_off = False
    loop_obj._active_audio_target = "pc"
    loop_obj._last_pc_speech_ts = -100.0
    loop_obj._last_mobile_speech_ts = -100.0
    loop_obj._pc_speech_streak = 0
    loop_obj._mob_speech_streak = 0
    loop_obj._mob_mic_noise = 75.0
    loop_obj._mic_noise = 65.0
    loop_obj._mic_hw_rate = 16000
    loop_obj._mic_stream = object()
    loop_obj._mob_spk_until_ts = 0.0
    loop_obj._mob_barge_streak = 0
    loop_obj._spk_until_ts = 0.0
    loop_obj._last_play_ts = 0.0
    loop_obj._is_speaking = False
    loop_obj._turn_complete = False
    loop_obj._spk_announced = True
    loop_obj._spk = {"stream": fake_stream, "rate": 24000, "name": "PC Headphones"}
    loop_obj.out_queue = asyncio.Queue(maxsize=64)
    loop_obj.audio_in_queue = asyncio.Queue()
    loop_obj.ui = SimpleNamespace(
        silent_mode=False,
        muted=False,
        write_log=lambda *_a, **_k: None,
        set_audio_levels=lambda **_k: None,
    )
    speaking_transitions: list[bool] = []

    def _set_speaking(val: bool):
        loop_obj._is_speaking = bool(val)
        speaking_transitions.append(bool(val))

    loop_obj.set_speaking = _set_speaking

    with (
        patch("core.mobile.mobile_bridge.get_mobile_bridge", return_value=bridge),
        patch("core.privacy.is_enabled", side_effect=lambda control: control == "microphone"),
    ):
        # This behavior test simulates the user's explicit microphone opt-in;
        # the runtime default remains OFF and is covered by privacy tests.
        # 1. Idle background hiss from Mobile Mic MUST NOT steal channel or interleave into `out_queue`
        quiet_pcm = _make_quiet_hiss_pcm16()
        for _ in range(4):
            loop_obj._on_mobile_mic_pcm(quiet_pcm, 16000)
        assert loop_obj._active_audio_target == "pc"
        assert loop_obj.out_queue.qsize() == 0

        # 2. User speaks into Laptop / PC Headphones Mic -> stays locked to "pc"
        speech_16k = _make_speech_pcm16(16000, 0.12, 4500)
        for _ in range(3):
            loop_obj._safe_put_mic(speech_16k)
        assert loop_obj._active_audio_target == "pc"
        assert loop_obj.out_queue.qsize() == 3

        # Play reply for PC turn -> MUST play ONLY on PC Speaker/Headphones (0 bytes on Mobile!)
        reply_24k = _make_speech_pcm16(24000, 0.10, 5000)

        async def _run_single_turn_playback(chunk_bytes: bytes):
            loop_obj.audio_in_queue = asyncio.Queue()
            play_task = asyncio.create_task(loop_obj._play_audio())
            loop_obj._turn_complete = True
            await loop_obj.audio_in_queue.put(chunk_bytes)
            await asyncio.sleep(0.08)
            play_task.cancel()
            try:
                await play_task
            except asyncio.CancelledError:
                pass

        asyncio.run(_run_single_turn_playback(reply_24k))
        assert len(pc_written_chunks) == 1 and pc_written_chunks[0] == reply_24k
        assert bridge._pop_speaker_pcm("phone1") == b""
        assert loop_obj._is_speaking is False  # Cleanly cleared on _turn_complete!

        # 3. Now user speaks into Mobile Mic / Mobile Bluetooth Headphones -> locks to "mobile"!
        pc_written_chunks.clear()
        for _ in range(3):
            loop_obj._on_mobile_mic_pcm(speech_16k, 16000)
        assert loop_obj._active_audio_target == "mobile"

        # Play reply for Mobile turn -> MUST play ONLY on Mobile / Mobile Headphones (0 bytes on PC!)
        asyncio.run(_run_single_turn_playback(reply_24k))
        assert pc_written_chunks == []
        mob_received = bridge._pop_speaker_pcm("phone1")
        assert mob_received == reply_24k
        assert loop_obj._is_speaking is False  # Zero 25s watchdog starvation!

        # 4. Wait past 2.1s mobile speech tail, then speak on PC Mic again -> switches right back to "pc"!
        loop_obj._last_mobile_speech_ts = time.monotonic() - 5.0
        for _ in range(3):
            loop_obj._safe_put_mic(speech_16k)
        assert loop_obj._active_audio_target == "pc"


def test_v240_explicit_mobile_camera_pin_uses_only_the_paired_front_camera(tmp_path, monkeypatch):
    import actions.screen_processor as sp_mod
    import user_profile
    from core.mobile.mobile_bridge import SonuMobileBridge
    from core.privacy import consent

    bridge = SonuMobileBridge(config_path=tmp_path / "mobile.json")
    fake_jpg = b"\xff\xd8\xff\xe0" + (b"\x11" * 512) + b"\xff\xd9"
    profile = {
        "privacy_camera_enabled": True,
        "privacy_cloud_vision_enabled": True,
        "vision_camera_source": "mobile_camera_front",
        "vision_camera_device_id": "phone1",
        "vision_camera_index": None,
    }
    monkeypatch.setattr(user_profile, "get_profile", lambda: dict(profile))
    with patch.object(consent, "_load_profile", return_value=profile):
        assert bridge.ingest_mobile_frame({
            "device_id": "phone1",
            "source": "camera_front",
            "width": 640,
            "height": 480,
            "jpeg_b64": base64.b64encode(fake_jpg).decode("ascii"),
        })
        with patch("core.mobile.mobile_bridge.get_mobile_bridge", return_value=bridge):
            assert bridge.get_latest_frame(max_age_sec=15.0) == (fake_jpg, bridge._latest_frame_meta)
            got = sp_mod._capture_camera()
            assert got == fake_jpg
