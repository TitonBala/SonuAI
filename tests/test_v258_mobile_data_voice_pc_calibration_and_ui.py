"""Comprehensive SONU AI v2.5.8 End-to-End Verification Suite:
1. Mobile Data (4G/5G) Zero-Drop Voice Engine:
   - `cloud_tunnel.py`: `--protocol http2` prioritized first (carrier UDP/QUIC firewall bypass).
   - `mobile_bridge.py`: `_BufferedWsSocket` preserves pipelined post-101 bytes without blocking handshake,
     RFC-6455 continuation fragmentation (`FIN=0` -> `opcode=0x00, FIN=1`) reassembly, PCM16 2-byte alignment,
     audio remains disabled until local-state telemetry explicitly opts in, command-priority WS writer,
     `9600B` (200ms) speaker frames, and `45.0s` active mobile speaker window.
   - `main.py`: `_on_mobile_mic_pcm` uses `self._loop.call_soon_threadsafe(...)` to wake Windows IOCP
     `asyncio.Queue` instantaneously + `_mic_ring` buffers speech during Gemini Live reconnects.
   - `SonuBridgeService.java`: Dedicated `wsOkClient` (`readTimeout(0)`, `pingInterval(12s)`), dual-mode
     4G/5G + Hotspot parallel route race, and locally consent-gated incoming `0x02` speaker audio.
2. Opted-In PC Inventory Engine (`core/device/pc_calibrator.py` + `actions/pc_calibration.py`):
   - Indexes installed apps and selected file/workspace metadata only after the independent PC-inventory opt-in;
     tests use isolated temporary data roots and never touch the real `.Sonu_AI` vault.
   - `open_app` and `file_controller` resolve calibrated apps & files immediately.
3. Android Companion UI v2.5.8 (`versionCode 259`, `versionName "2.5.8"`):
   - Unique dark-rose luxury header (`headerCrownGlow`, `avatarHaloFrame` around `86dp` Avatar, glass capsules).
   - Moderately enlarged buttons across all tabs (`makeActionButton` `12.8f` / `44dp` minHeight).
   - Live PC Screen `ON/OFF` button moved to the RIGHT side (`Gravity.END`, default `false`) + Zoom In / Out
     (`100%–400%`) + Pinch-to-Zoom (`ScaleGestureDetector`) + Zoom-aware click coordinate mapping.
"""
from __future__ import annotations

import asyncio
import base64
from collections import deque
import hashlib
import json
import os
import socket
import struct
import threading
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def _make_masked_ws_frame(opcode: int, payload: bytes, fin: bool = True) -> bytes:
    mask_key = b"\x37\xfa\x21\x3d"
    b0 = (0x80 if fin else 0x00) | (opcode & 0x0F)
    ln = len(payload)
    hdr = bytearray([b0])
    if ln < 126:
        hdr.append(0x80 | ln)
    elif ln < 65536:
        hdr.append(0x80 | 126)
        hdr.extend(struct.pack("!H", ln))
    else:
        hdr.append(0x80 | 127)
        hdr.extend(struct.pack("!Q", ln))
    hdr.extend(mask_key)
    masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return bytes(hdr) + masked


def _recv_exact(sock: socket.socket, n: int, buffered: bytearray | None = None) -> bytes:
    buf = buffered if buffered is not None else bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("socket closed")
        buf.extend(chunk)
    data = bytes(buf[:n])
    del buf[:n]
    return data


def _read_server_ws_frame(
    sock: socket.socket, buffered: bytearray | None = None
) -> tuple[int, bytes]:
    hdr = _recv_exact(sock, 2, buffered)
    opcode = hdr[0] & 0x0F
    ln = hdr[1] & 0x7F
    if ln == 126:
        ln = struct.unpack("!H", _recv_exact(sock, 2, buffered))[0]
    elif ln == 127:
        ln = struct.unpack("!Q", _recv_exact(sock, 8, buffered))[0]
    return opcode, _recv_exact(sock, ln, buffered)


def test_v258_ws_pipelined_upgrade_fragmented_frames_and_audio_opt_in(tmp_path, monkeypatch):
    """Verify pipelined mobile mic frames work but speaker output stays off until explicitly opted in.

    The client sends a fragmented RFC-6455 mic frame in the same TCP write as the
    WebSocket upgrade. PCM16 alignment is checked, and speaker delivery is checked
    first while disabled, then after an explicit speaker-enabled telemetry update.
    """
    from core.mobile import mobile_bridge

    # This transport test opts in to microphone ingestion; other capture controls stay off.
    monkeypatch.setattr(
        mobile_bridge, "_privacy_enabled", lambda control: control == "microphone"
    )
    SonuMobileBridge = mobile_bridge.SonuMobileBridge
    received_pcm: list[bytes] = []
    bridge = SonuMobileBridge(config_path=tmp_path / "mob_v258.json")
    bridge.set_callbacks(mic_pcm_cb=lambda pcm, sr: received_pcm.append(pcm))
    port = bridge.start(preferred_port=0)
    try:
        tok = bridge.pair_token
        # Simulate stale persisted ON state from an earlier connection. A fresh
        # WebSocket must reset it until the phone reasserts its local controls.
        bridge.register_or_update_device({
            "device_id": "cell_4g_phone",
            "mic_streaming": True,
            "speaker_streaming": True,
        })
        assert bridge._devices["cell_4g_phone"]["speaker_streaming"] is True
        stale_speaker_pcm = b"\x50\x01" * 1200
        assert bridge.push_speaker_pcm(stale_speaker_pcm) is True
        raw_key = base64.b64encode(os.urandom(16)).decode("ascii")
        expected_accept = base64.b64encode(
            hashlib.sha1((raw_key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")

        # Build 0x01 + 3201 bytes (intentionally odd length to verify PCM16 alignment!)
        full_mic_payload = b"\x01" + (b"\x2a\x01" * 1600) + b"\x7f"
        frag1 = _make_masked_ws_frame(0x02, full_mic_payload[:1100], fin=False)
        frag2 = _make_masked_ws_frame(0x00, full_mic_payload[1100:2300], fin=False)
        frag3 = _make_masked_ws_frame(0x00, full_mic_payload[2300:], fin=True)

        upgrade_req = (
            f"GET /ws/mobile?device_id=cell_4g_phone&t={tok} HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {raw_key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("utf-8")

        with socket.create_connection(("127.0.0.1", port), timeout=5.0) as s:
            # Pipeline HTTP Upgrade + microphone frames in ONE TCP write. They must be
            # discarded because the phone has not sent local mic-enabled telemetry yet.
            s.sendall(upgrade_req + frag1 + frag2 + frag3)

            resp_buf = b""
            while b"\r\n\r\n" not in resp_buf:
                resp_buf += s.recv(1024)
            hdr_part, extra = resp_buf.split(b"\r\n\r\n", 1)
            assert b"101 Switching Protocols" in hdr_part
            assert expected_accept.encode("ascii") in hdr_part
            ws_buffer = bytearray(extra)
            time.sleep(0.12)
            assert received_pcm == []
            assert bridge._devices["cell_4g_phone"]["mic_streaming"] is False
            assert bridge._devices["cell_4g_phone"]["speaker_streaming"] is False
            assert not bridge._speaker_queues["cell_4g_phone"]

            # Local controls are represented by explicit telemetry, not inferred from
            # the arrival of a microphone packet or a WebSocket connection.
            hello = {
                "type": "hello",
                "device_id": "cell_4g_phone",
                "mic_streaming": True,
                "speaker_streaming": False,
            }
            s.sendall(_make_masked_ws_frame(0x1, json.dumps(hello).encode("utf-8")))
            ack = None
            ack_deadline = time.time() + 2.0
            while ack is None and time.time() < ack_deadline:
                op, payload = _read_server_ws_frame(s, ws_buffer)
                if op == 0x1:
                    msg = json.loads(payload.decode("utf-8"))
                    if msg.get("type") == "telemetry_ack":
                        ack = msg
            assert ack is not None and ack["device"]["mic_streaming"] is True

            # Replay the fragmented odd-length mic packet after explicit local opt-in.
            s.sendall(frag1 + frag2 + frag3)
            deadline = time.time() + 3.0
            while not received_pcm and time.time() < deadline:
                time.sleep(0.03)
            assert len(received_pcm) == 1
            assert len(received_pcm[0]) == 3200
            assert len(received_pcm[0]) % 2 == 0
            assert bridge._devices["cell_4g_phone"]["mic_streaming"] is True
            assert bridge._devices["cell_4g_phone"]["speaker_streaming"] is False
            assert bridge.should_mute_laptop_speaker() is False

            # A WebSocket alone may not activate audio output. Only explicit local
            # speaker-enabled telemetry permits the server to queue voice.
            spk_pcm = b"\x10\x02" * 2400  # 4800 bytes
            assert bridge.push_speaker_pcm(spk_pcm) is False
            speaker_on = dict(hello, type="telemetry", speaker_streaming=True)
            s.sendall(_make_masked_ws_frame(0x1, json.dumps(speaker_on).encode("utf-8")))
            ack = None
            ack_deadline = time.time() + 2.0
            while ack is None and time.time() < ack_deadline:
                op, payload = _read_server_ws_frame(s, ws_buffer)
                if op == 0x1:
                    msg = json.loads(payload.decode("utf-8"))
                    if msg.get("type") == "telemetry_ack":
                        ack = msg
            assert ack is not None and ack["device"]["speaker_streaming"] is True
            assert bridge.should_mute_laptop_speaker() is True
            assert bridge.push_speaker_pcm(spk_pcm) is True

            got_pcm = None
            speaker_deadline = time.time() + 2.0
            while got_pcm is None and time.time() < speaker_deadline:
                op, payload = _read_server_ws_frame(s, ws_buffer)
                if op == 0x02 and payload.startswith(b"\x02"):
                    got_pcm = payload[1:]
            assert got_pcm == spk_pcm
    finally:
        bridge.stop()


def test_v258_threadsafe_asyncio_mobile_mic_wakeup_and_ring_buffer():
    """Verify `_on_mobile_mic_pcm` wakes the asyncio event loop thread-safely via
    `call_soon_threadsafe` AND preserves speech in `_mic_ring` during session reconnects.
    """
    import main as main_mod

    assert main_mod.APP_VERSION == "2.7.10"
    live = main_mod.SonuAILive.__new__(main_mod.SonuAILive)
    live._mob_mic_last_ts = 0.0
    live._last_user_speech_ts = 0.0
    live._is_speaking = False
    live._mob_spk_until_ts = 0.0
    live._mic_ring = deque(maxlen=15)

    async def _exercise():
        live._loop = asyncio.get_running_loop()
        live.out_queue = asyncio.Queue(maxsize=32)

        # Push loud speech PCM from a background worker thread (just like MobileBridge WS thread!)
        pcm_sample = b"\x80\x0c" * 1600
        t = threading.Thread(target=live._on_mobile_mic_pcm, args=(pcm_sample, 16000))
        t.start()
        t.join(timeout=2.0)

        item = await asyncio.wait_for(live.out_queue.get(), timeout=1.5)
        assert item["mime_type"].startswith("audio/pcm")
        assert item["data"] == pcm_sample

        # Now simulate temporary 4G Gemini reconnect (`live.out_queue = None`) -> must buffer in `_mic_ring`!
        live.out_queue = None
        live._mic_ring.clear()
        live._on_mobile_mic_pcm(pcm_sample, 16000)
        await asyncio.sleep(0.05)
        assert len(live._mic_ring) == 1
        assert live._mic_ring[0] == pcm_sample

    with patch("core.privacy.is_enabled", side_effect=lambda control: control == "microphone"):
        asyncio.run(_exercise())


def test_v258_cloud_tunnel_http2_priority_and_mobile_java_dual_route():
    tunnel_src = (ROOT / "core" / "mobile" / "cloud_tunnel.py").read_text(encoding="utf-8")
    assert 'for proto_args in (["--protocol", "http2"], []):' in tunnel_src

    svc_java = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "SonuBridgeService.java").read_text(encoding="utf-8")
    assert "private final OkHttpClient wsOkClient" in svc_java
    assert "wsOkClient.newWebSocket(" in svc_java
    assert "ensureWebSocketConnected();" in svc_java
    assert "prefAutoVoiceOnConnect" not in svc_java
    assert "kind == 0x02 && agentMasterEnabled && speakerStreaming" in svc_java
    assert "privateUnreachableOnCellular" in svc_java
    assert "rec.setPreferredDevice(preferredInputDevice)" in svc_java
    assert "track.setPreferredDevice(preferredOutputDevice)" in svc_java
    assert "addNetworkInterceptor(sonuAuthInterceptor)" in svc_java
    assert "speakerJitterQueue.poll(680" in svc_java


def test_v258_first_run_pc_calibration_and_smart_app_file_resolution(tmp_path, monkeypatch):
    """Verify opted-in PC inventory scanning/resolution uses only isolated test data."""
    from core.device import pc_calibrator
    import actions.pc_calibration as pc_action

    # This test exercises the opted-in scan path with isolated temporary data.
    monkeypatch.setattr(pc_calibrator, "_pc_inventory_enabled", lambda: True)
    monkeypatch.setattr(pc_action, "_pc_inventory_enabled", lambda: True)

    docs = tmp_path / "Documents"
    docs.mkdir()
    budget_xlsx = docs / "Client_Invoice_2026.xlsx"
    budget_xlsx.write_bytes(b"PK\x03\x04fake_xlsx")
    fake_app_exe = tmp_path / "SuperEditorPro.exe"
    fake_app_exe.write_bytes(b"MZfake_exe")

    fake_apps = [
        {
            "name": "SuperEditor Pro",
            "key": "supereditor pro",
            "compact": "supereditorpro",
            "launch_target": str(fake_app_exe),
            "launch_kind": "exe",
            "exe_name": "SuperEditorPro.exe",
            "aliases": ["supereditor", "super editor pro"],
            "source": "test",
        }
    ]
    monkeypatch.setattr(pc_calibrator, "_scan_posix_installed_apps", lambda: fake_apps)
    monkeypatch.setattr(pc_calibrator, "_scan_windows_installed_apps", lambda: fake_apps)

    snap = pc_calibrator.run_full_pc_calibration(
        base_dir=tmp_path,
        custom_roots=[docs],
        persist_to_memory=False,
    )
    assert snap["apps_count"] == 1
    assert snap["files_count"] >= 1
    assert (tmp_path / "memory" / "pc_calibration.json").exists()

    app_hit = pc_calibrator.resolve_calibrated_app("SuperEditor", base_dir=tmp_path)
    assert app_hit is not None
    assert app_hit["launch_target"] == str(fake_app_exe)

    file_hits = pc_calibrator.resolve_calibrated_file("Client_Invoice_2026", base_dir=tmp_path)
    assert len(file_hits) >= 1
    assert file_hits[0]["path"] == str(budget_xlsx)

    prompt_txt = pc_calibrator.format_pc_calibration_for_prompt(base_dir=tmp_path)
    assert "[CALIBRATED PC ENVIRONMENT" in prompt_txt
    assert "SuperEditor Pro" in prompt_txt
    assert "Client_Invoice_2026.xlsx" in prompt_txt

    st_out = pc_action.pc_calibration({"action": "status"})
    assert "PC Calibration" in st_out or "apps" in st_out.lower()


def test_v258_mobile_ui_stylish_header_larger_buttons_right_toggle_and_zoom():
    gradle = (ROOT / "mobile_app" / "build.gradle").read_text(encoding="utf-8")
    assert "versionCode appVersionCode" in gradle
    assert "versionName appVersion" in gradle

    main_java = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "MainActivity.java").read_text(encoding="utf-8")
    # 1. Stylish dark-rose header with crown glow + 96dp halo medallion around 86dp Avatar
    assert "headerCrownGlow" in main_java
    assert "avatarHaloFrame" in main_java
    assert "new FrameLayout.LayoutParams(dp(86), dp(86), Gravity.CENTER)" in main_java
    # 2. Moderately enlarged buttons (`12.8f` text, `dp(44)` minHeight)
    assert "b.setTextSize(12.8f);" in main_java
    assert "b.setMinimumHeight(dp(44));" in main_java
    # 3. Live PC Screen ON/OFF moved to RIGHT side (`Gravity.END`), default OFF, + Zoom In / Out + Pinch-to-Zoom
    assert "private volatile boolean pcLiveScreenEnabled = false;" in main_java
    assert "tglLp.gravity = Gravity.END | Gravity.CENTER_VERTICAL;" in main_java
    assert "ScaleGestureDetector" in main_java
    assert "adjustPcScreenZoom(-0.5f)" in main_java
    assert "adjustPcScreenZoom(0.5f)" in main_java
    assert "applyPcScreenZoomAndPan()" in main_java
