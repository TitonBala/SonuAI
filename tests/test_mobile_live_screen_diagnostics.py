"""HTTP diagnostics for the paired-phone live PC screen endpoint."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from unittest.mock import patch


def _get_error(port: int, token: str, path: str) -> tuple[int, dict]:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        headers={"X-Sonu-Token": token, "X-Sonu-Device": "diagnostic-phone"},
    )
    try:
        response = urllib.request.urlopen(req, timeout=4)
    except urllib.error.HTTPError as exc:
        response = exc
    try:
        return response.code, json.loads(response.read().decode("utf-8"))
    finally:
        response.close()


def test_pc_screen_endpoint_returns_a_specific_error_when_screen_consent_is_off(
    tmp_path, monkeypatch
):
    from core.mobile import mobile_bridge

    monkeypatch.setenv("SONUAI_DATA_DIR", str(tmp_path / "sonu-data"))
    monkeypatch.setattr(mobile_bridge, "_privacy_enabled", lambda name: name != "screen")
    bridge = mobile_bridge.SonuMobileBridge(config_path=tmp_path / "bridge.json")
    bridge._pc_screen_cache_ts = 123.0
    bridge._pc_screen_cache_bytes = b"private stale frame"
    port = bridge.start(preferred_port=0)
    try:
        status, body = _get_error(port, bridge.pair_token, "/api/mobile/pc_screen_frame?ts=1")
        assert status == 403
        assert body["error"] == "screen_consent_required"
        assert bridge._pc_screen_cache_bytes == b""
        assert bridge._pc_screen_cache_ts == 0.0
    finally:
        bridge.stop()


def test_pc_screen_endpoint_distinguishes_unavailable_capture_from_missing_endpoint(
    tmp_path, monkeypatch
):
    from core.mobile import mobile_bridge

    monkeypatch.setenv("SONUAI_DATA_DIR", str(tmp_path / "sonu-data"))
    monkeypatch.setattr(mobile_bridge, "_privacy_enabled", lambda _name: True)
    bridge = mobile_bridge.SonuMobileBridge(config_path=tmp_path / "bridge.json")
    port = bridge.start(preferred_port=0)
    try:
        with patch.object(bridge, "capture_pc_screen_jpeg", return_value=b""):
            status, body = _get_error(
                port, bridge.pair_token, "/api/mobile/pc_screen_frame?ts=2"
            )
        assert status == 503
        assert body["error"] == "screen_capture_unavailable"
    finally:
        bridge.stop()


def test_android_live_screen_ui_explains_consent_and_connection_failures():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    service = (root / "mobile_app/src/ai/sonu/companion/SonuBridgeService.java").read_text(
        encoding="utf-8"
    )
    activity = (root / "mobile_app/src/ai/sonu/companion/MainActivity.java").read_text(
        encoding="utf-8"
    )
    assert '"screen_consent_required".equalsIgnoreCase(apiError)' in service
    assert '"screen_capture_unavailable".equalsIgnoreCase(apiError)' in service
    assert "else if (code == 401)" in service
    assert "Allow screen capture in PC Sonu AI privacy settings" in activity
    assert "Can't reach the PC" in activity
    assert "No PC screen frame received" in activity
