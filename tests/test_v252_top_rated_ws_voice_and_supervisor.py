"""Comprehensive v2.5.2 verification suite covering:
1. P1–P6 Architecture Upgrades:
   - P1: Target Window Pinning (`pinned_hwnd`, `pinned_title`) & `GetLastInputInfo` auto-yield
   - P2 & P5: Zero-cursor UIA ScrollPattern attempt + per-window Spatial Scroll-Zone Learning
   - P3: Conditional Visual Watchdog (`stop_when_text` in EN/BN/HI + 64-bit `dHash` gate)
   - P4: Crash-Durable `TaskQueue` atomic checkpointing & automatic restart recovery
   - Live Active-Task Status Pill (`get_live_badge_text()`) on Desktop & Mobile + 1-tap Stop
2. SonuLink v4 PC <-> Mobile Connectivity Overhaul:
   - VirtualBox/WSL/Docker adapter filtering in `detect_all_lan_ipv4s()`
   - Compact QR URL (zero duplicate `wan=`) + `Image.Resampling.NEAREST` crisp rendering
   - Full-Duplex RFC-6455 `/ws/mobile` WebSocket (`0x01` 16kHz mic, `0x02` 24kHz speaker, `clear_speaker`, `stop_tasks`)
   - Signed `v2.5.2` Android APK (`versionCode 253`, `SonuDnsResolver` DoH `1.1.1.1`/`8.8.8.8`, `sonuAuthInterceptor`)
3. Zero-Chop Voice Engine & P6 Polite Voice Reporting:
   - 3-tap anti-aliased `48kHz -> 16kHz` decimation + slewed smooth AGC (`<= 2.05x`)
   - Soft-knee mobile clarity gain (zero triple-gain clipping on loud speech)
   - Anti-breath-leak `_echo_gate()` (`>= 0.95s` hold mid-turn) & `_watch_screen()` voice lane priority
"""
from __future__ import annotations

import array
import asyncio
import base64
import hashlib
import json
import math
import os
import socket
import struct
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent


def _ws_send_masked_frame(sock: socket.socket, opcode: int, payload: bytes) -> None:
    mask_key = b"\x37\xfa\x21\x3d"
    plen = len(payload)
    b0 = 0x80 | (opcode & 0x0F)
    if plen < 126:
        hdr = bytes((b0, 0x80 | plen))
    elif plen < 65536:
        hdr = struct.pack("!BBH", b0, 0x80 | 126, plen)
    else:
        hdr = struct.pack("!BBQ", b0, 0x80 | 127, plen)
    masked = bytes(payload[i] ^ mask_key[i % 4] for i in range(plen))
    sock.sendall(hdr + mask_key + masked)


def _ws_recv_unmasked_frame(sock: socket.socket) -> tuple[int, bytes]:
    hdr = sock.recv(2)
    assert len(hdr) == 2
    opcode = hdr[0] & 0x0F
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", sock.recv(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", sock.recv(8))[0]
    buf = bytearray()
    while len(buf) < length:
        chunk = sock.recv(length - len(buf))
        if not chunk:
            break
        buf.extend(chunk)
    return opcode, bytes(buf)


def test_v252_p1_to_p5_supervisor_conditional_stop_and_durable_task_queue(tmp_path):
    from agent.task_queue import TaskPriority, TaskQueue
    from core.automation.browser_tab_manager import _LEARNED_SCROLL_ZONES, verified_scroll_viewport
    from core.automation.task_supervisor import TaskSupervisor, parse_recurring_spec
    from core.automation.uia_bridge import get_seconds_since_last_human_input, hamming_distance_64

    # P3: Conditional `stop_when_text` parsing in English & Bengali
    spec_en = parse_recurring_spec("Scroll down every 12 seconds until Submit Button appears")
    assert spec_en is not None
    assert spec_en["domain"] == "scroll"
    assert "submit button" in spec_en["stop_when_text"].lower()

    spec_bn = parse_recurring_spec("প্রতি ১৫ সেকেন্ড পর স্ক্রল করো যতক্ষণ না ফলাফল দেখা যায়")
    assert spec_bn is not None
    assert spec_bn["domain"] == "scroll"
    assert "ফলাফল" in spec_bn["stop_when_text"]

    assert hamming_distance_64(0b101101, 0b100100) == 2
    assert get_seconds_since_last_human_input() >= 0.0

    # P2 + P5: Zero-cursor UIA ScrollPattern & spatial scroll zone learning
    fake_win = {
        "hwnd": 4242,
        "title": "Docs Portal - Google Chrome",
        "exe": "chrome.exe",
        "browser_label": "Google Chrome",
        "is_sonu": False,
        "is_browser": True,
        "is_foreground": True,
        "is_minimized": False,
        "rect": {"left": 0, "top": 0, "width": 1280, "height": 800},
    }
    with patch("core.automation.browser_tab_manager.list_visible_windows", return_value=[fake_win]), patch(
        "core.automation.browser_tab_manager.capture_region_luma_grid", side_effect=[[10] * 16, [45] * 16]
    ), patch("core.automation.uia_bridge.try_uia_scroll_window", return_value=(True, "UIA.ScrollPattern(v=42%)")):
        msg = verified_scroll_viewport("down", 550, pinned_hwnd=4242)
        assert "UIA zero-cursor" in msg
        assert any(v == "uia_pattern" for v in _LEARNED_SCROLL_ZONES.values())

    # P1 + P3 + Live Badge in TaskSupervisor
    sup = TaskSupervisor(storage_path=tmp_path / "active_tasks.json")
    try:
        with patch("core.automation.browser_tab_manager.list_visible_windows", return_value=[fake_win]):
            tc = sup.register_recurring_from_goal(
                "Scroll down every 10 seconds until Payment Complete appears",
                run_first_cycle_now=False,
            )
            assert tc is not None
            assert tc.pinned_hwnd == 4242
            assert "Docs Portal" in tc.pinned_title
            badge = sup.get_live_badge_text()
            assert "Scroll" in badge and "Verified" in badge

        # Trigger cycle where tool output contains conditional stop target -> auto-completes!
        announced: list[str] = []
        sup.configure_callbacks(speak_cb=lambda m: announced.append(m))
        with patch.object(
            sup,
            "_execute_single_tool",
            return_value="Screen-Verified: Scrolled down — Payment Complete banner visible",
        ):
            sup._execute_and_verify_cycle(tc)
        assert tc.status == "completed"
        assert len(announced) == 1 and "Payment Complete" in announced[0]
        assert sup.get_live_badge_text() == ""
    finally:
        sup.stop()

    # P4: Crash-Durable TaskQueue checkpointing & automatic restart recovery
    ckpt_file = tmp_path / "task_queue_state.json"
    q1 = TaskQueue(max_concurrent=1, storage_path=ckpt_file)
    tid = q1.submit("Generate quarterly sales summary report", priority=TaskPriority.HIGH)
    assert ckpt_file.is_file()
    q2 = TaskQueue(max_concurrent=1, storage_path=ckpt_file)
    assert q2.pending_count() == 1
    st = q2.get_status(tid)
    assert st is not None and st["goal"] == "Generate quarterly sales summary report"


def test_v252_sonulink_v4_websocket_duplex_compact_qr_and_signed_apk(tmp_path, monkeypatch):
    from core.mobile.cloud_tunnel import _is_virtual_or_hypervisor_ip
    from core.mobile import mobile_bridge

    # This transport test explicitly opts in to desktop microphone ingestion.
    monkeypatch.setattr(mobile_bridge, "_privacy_enabled", lambda control: control == "microphone")
    monkeypatch.setattr("core.privacy.is_enabled", lambda control: control == "microphone")
    SonuMobileBridge = mobile_bridge.SonuMobileBridge

    # VirtualBox / WSL2 / Docker virtual IPs must be identified and deprioritized
    assert _is_virtual_or_hypervisor_ip("192.168.56.1") is True
    assert _is_virtual_or_hypervisor_ip("172.24.0.1") is True
    assert _is_virtual_or_hypervisor_ip("192.168.1.105") is False

    received_mic: list[bytes] = []
    bridge = SonuMobileBridge(config_path=tmp_path / "mob_v252.json")
    bridge.set_callbacks(mic_pcm_cb=lambda pcm, _sr: received_mic.append(pcm))
    port = bridge.start(preferred_port=0)
    try:
        bridge.set_anywhere_internet_mode(
            True,
            custom_wan_url="https://sonu-v252-edge.trycloudflare.com",
        )
        pair_url = bridge.get_pairing_url()
        # Compact QR check: WAN URL must NOT be duplicated in `&wan=`!
        assert pair_url.startswith("https://sonu-v252-edge.trycloudflare.com/pair?")
        assert "&wan=" not in pair_url and "?wan=" not in pair_url

        # Full-Duplex RFC-6455 WebSocket `/ws/mobile` verification
        raw_key = base64.b64encode(os.urandom(16)).decode("ascii")
        expected_accept = base64.b64encode(
            hashlib.sha1((raw_key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")

        ws = socket.create_connection(("127.0.0.1", port), timeout=5.0)
        try:
            req = (
                f"GET /ws/mobile?device_id=ws_phone_1&t={bridge.pair_token} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {raw_key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii")
            ws.sendall(req)
            resp_hdr = b""
            while b"\r\n\r\n" not in resp_hdr:
                resp_hdr += ws.recv(1024)
            assert b"101 Switching Protocols" in resp_hdr
            assert expected_accept.encode("ascii") in resp_hdr

            # 1) Send JSON hello telemetry -> receive telemetry_ack v2.5.2
            _ws_send_masked_frame(
                ws,
                0x1,
                json.dumps({
                    "type": "hello",
                    "device_id": "ws_phone_1",
                    "device_name": "Pixel 9 Pro",
                    "mic_streaming": True,
                    "speaker_streaming": True,
                }).encode("utf-8"),
            )
            ack = None
            for _ in range(4):
                op, pl = _ws_recv_unmasked_frame(ws)
                if op == 0x1:
                    cand = json.loads(pl.decode("utf-8"))
                    if cand.get("type") == "telemetry_ack":
                        ack = cand
                        break
            assert ack is not None and ack["version"] == "2.7.10"

            # 2) Send Binary 0x01 + 16kHz Mic PCM -> delivered straight to `mic_pcm_cb`!
            mic_sample = b"\x10\x02" * 1600
            _ws_send_masked_frame(ws, 0x2, b"\x01" + mic_sample)
            deadline = time.time() + 2.0
            while not received_mic and time.time() < deadline:
                time.sleep(0.03)
            assert len(received_mic) == 1 and received_mic[0] == mic_sample

            # 3) Push 24kHz Speaker PCM on PC -> delivered immediately as Binary 0x02 frame!
            spk_sample = b"\x24\x08" * 1200
            assert bridge.push_speaker_pcm(spk_sample) is True
            got_spk = b""
            for _ in range(5):
                op, pl = _ws_recv_unmasked_frame(ws)
                if op == 0x2 and pl.startswith(b"\x02"):
                    got_spk = pl[1:]
                    break
            assert got_spk == spk_sample

            # 4) Barge-in `clear_speaker_pcm()` -> pushes instant `clear_speaker` JSON frame!
            bridge.clear_speaker_pcm()
            got_clear = False
            for _ in range(5):
                op, pl = _ws_recv_unmasked_frame(ws)
                if op == 0x1 and json.loads(pl.decode("utf-8")).get("type") == "clear_speaker":
                    got_clear = True
                    break
            assert got_clear is True
        finally:
            ws.close()
    finally:
        bridge.stop()

    # Verify DoH + Auth Interceptor source wiring; compiled APK validation is
    # centralized in test_android_release_artifact.py.
    dns_src = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "SonuDnsResolver.java").read_text(encoding="utf-8")
    assert "1.1.1.1/dns-query" in dns_src and "8.8.8.8/resolve" in dns_src
    svc_src = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "SonuBridgeService.java").read_text(encoding="utf-8")
    assert "addNetworkInterceptor(sonuAuthInterceptor)" in svc_src
    assert "/ws/mobile" in svc_src
    assert "speakerJitterQueue.poll(680" in svc_src


def test_v252_zero_chop_voice_dsp_echo_gate_and_soft_knee_gain(monkeypatch):
    import main as main_mod

    # Exercise the opted-in capture path; default microphone state is OFF.
    monkeypatch.setattr("core.privacy.is_enabled", lambda control: control == "microphone")

    assert main_mod.APP_VERSION == "2.7.10"

    # 1. 48kHz -> 16kHz 3-tap anti-aliased decimation + smooth-envelope AGC (<= 2.05x)
    n48 = 4800  # 100ms @ 48kHz -> 1600 samples (3200 B) @ 16kHz
    tone48 = array.array(
        "h",
        (int(400 * math.sin(2.0 * math.pi * 440.0 * i / 48000)) for i in range(n48)),
    ).tobytes()
    out16 = main_mod.SonuAILive._normalize_and_resample_mic(tone48, 48000)
    assert len(out16) == 3200

    # 2. Loud mobile speech must be soft-kneed (NEVER hard-clipped to 32767 across flat plateaus!)
    loop_obj = main_mod.SonuAILive.__new__(main_mod.SonuAILive)
    loop_obj._agent_off = False
    loop_obj._active_audio_target = "mobile"
    loop_obj._last_pc_speech_ts = -100.0
    loop_obj._last_mobile_speech_ts = time.monotonic()
    loop_obj._last_mobile_pkt_ts = time.monotonic()
    loop_obj._pc_speech_streak = 0
    loop_obj._mob_speech_streak = 2
    loop_obj._mob_mic_noise = 60.0
    loop_obj._mic_noise = 60.0
    loop_obj._mic_hw_rate = 16000
    loop_obj._mic_stream = object()
    loop_obj._mob_spk_until_ts = 0.0
    loop_obj._mob_barge_streak = 0
    loop_obj.out_queue = asyncio.Queue(maxsize=32)
    loop_obj.ui = SimpleNamespace(
        silent_mode=False,
        muted=False,
        write_log=lambda *_a, **_k: None,
        set_audio_levels=lambda **_k: None,
    )
    loud_pcm = array.array(
        "h",
        (int(1950 * math.sin(2.0 * math.pi * 380.0 * i / 16000)) for i in range(1600)),
    ).tobytes()
    loop_obj._on_mobile_mic_pcm(loud_pcm, 16000)
    pkt = loop_obj.out_queue.get_nowait()["data"]
    out_samples = array.array("h")
    out_samples.frombytes(pkt)
    assert max(abs(v) for v in out_samples) <= 32700

    # 3. Anti-Breath-Leak `_echo_gate`: holds >= 0.95s while mid-turn (`_is_speaking` & not `_turn_complete`)
    loop_obj._fast_handoff = True
    loop_obj._echo_tail_cache = None
    loop_obj._is_speaking = True
    loop_obj._turn_complete = False
    loop_obj._last_play_ts = time.monotonic() - 0.72  # 720ms inter-clause pause (> 0.58s fast tail, < 0.95s mid-turn guard!)
    assert loop_obj._echo_gate() is True
    loop_obj._turn_complete = True
    assert loop_obj._echo_gate() is False
