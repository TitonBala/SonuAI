"""Verification suite for Sonu AI Companion Pro APK (v2.3.0-Pro, Android 14/15 Hardened)
and Future-Proof SonuLink Universal Protocol v3 in `core/mobile/mobile_bridge.py`."""
from __future__ import annotations

import base64
import json
import socket
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_sonu_companion_pro_apk_security_hardening_and_sonu_avatar_icon():
    apk_path = ROOT / "assets" / "mobile" / "SonuMobile-Companion.apk"
    assert apk_path.is_file()
    sz = apk_path.stat().st_size
    # Must be a genuine full Jetpack/CameraX/MLKit/Material3 standard APK (>10 MB, <35 MB)
    assert 10 * 1024 * 1024 <= sz <= 35 * 1024 * 1024, f"Unexpected APK size: {sz}"

    # Permanent official RSA-2048 keystore must exist in repo so future updates never conflict
    jks = ROOT / "mobile_app" / "keystore" / "sonu_pro_rsa2048.jks"
    assert jks.is_file() and jks.stat().st_size > 1000

    # Manifest source must have ZERO `QUERY_ALL_PACKAGES` spyware trigger & proper Android 14 FGS perms
    manifest_xml = (ROOT / "mobile_app" / "AndroidManifest.xml").read_text(encoding="utf-8")
    assert "android.permission.QUERY_ALL_PACKAGES" not in manifest_xml
    assert "FOREGROUND_SERVICE_DATA_SYNC" in manifest_xml
    assert "FOREGROUND_SERVICE_MICROPHONE" in manifest_xml
    assert "FOREGROUND_SERVICE_CAMERA" in manifest_xml
    assert "FOREGROUND_SERVICE_MEDIA_PROJECTION" in manifest_xml
    assert "networkSecurityConfig" in manifest_xml

    # APK archive must bundle compiled resources.arsc (with sonu_avatar_master & ic_launcher_foreground) + MLKit native libs
    with zipfile.ZipFile(apk_path, "r") as zf:
        names = set(zf.namelist())
        arsc = zf.read("resources.arsc")
    assert b"sonu_avatar_master" in arsc
    assert b"ic_launcher_foreground" in arsc
    assert any("libbarhopper_v3.so" in n for n in names)


def test_sonulink_v3_future_proof_capabilities_udp_discovery_and_file_drop(tmp_path: Path, monkeypatch):
    from core.mobile.mobile_bridge import SonuMobileBridge

    monkeypatch.setenv("HOME", str(tmp_path))
    bridge = SonuMobileBridge(config_path=tmp_path / "mobile_companion.json")
    port = bridge.start(preferred_port=0)
    try:
        tok = bridge.pair_token
        hdr = {"X-Sonu-Token": tok, "Content-Type": "application/json"}

        # 1. Verify /api/mobile/capabilities returns protocol_min=1..3 & server-driven quick_actions
        req_cap = urllib.request.Request(f"http://127.0.0.1:{port}/api/mobile/capabilities", headers=hdr)
        with urllib.request.urlopen(req_cap, timeout=5) as resp:
            cap = json.loads(resp.read().decode("utf-8"))
        assert cap["ok"] is True
        assert cap["protocol_name"] == "SonuLink"
        assert cap["protocol_min"] == 1 and cap["protocol_max"] >= 3
        assert len(cap["quick_actions"]) >= 4

        # 2. Verify Zero-Config UDP 8766 LAN Auto-Discovery replies to matching pair_id
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.settimeout(2.0)
        try:
            probe = f"SONU_DISCOVER_V3:{bridge.pair_id}".encode("utf-8")
            udp.sendto(probe, ("127.0.0.1", 8766))
            data, _ = udp.recvfrom(512)
            reply = data.decode("utf-8")
            assert reply.startswith("SONU_HERE_V3|http://")
            assert f":{port}|" in reply
        finally:
            udp.close()

        # 3. Verify Instant Phone -> PC File Drop saves safely
        payload = json.dumps({
            "filename": "phone_note.txt",
            "data_b64": base64.b64encode(b"Hello from Sonu Companion Pro!").decode("ascii"),
        }).encode("utf-8")
        req_up = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/mobile/file_upload", data=payload, headers=hdr, method="POST"
        )
        with urllib.request.urlopen(req_up, timeout=5) as resp:
            up_res = json.loads(resp.read().decode("utf-8"))
        assert up_res["ok"] is True
        assert Path(up_res["saved_path"]).read_bytes() == b"Hello from Sonu Companion Pro!"
    finally:
        bridge.stop()
