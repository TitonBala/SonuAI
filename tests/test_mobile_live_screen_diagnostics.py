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
    assert "int screenWidth = fastWifi ? 1600 : (constrained ? 1120 : 1280);" in service
    assert "int screenQuality = fastWifi ? 84 : (constrained ? 74 : 80);" in service
    assert "mapPcScreenTouchToNorm" in activity
    assert "FIT_CENTER" in activity
    assert "imageX / sourceWidth" in activity and "imageY / sourceHeight" in activity
    assert "float[] normalized = mapPcScreenTouchToNorm(ev.getX(), ev.getY());" in activity
    assert "unzoomedX" not in activity and "unzoomedY" not in activity


def test_normalized_pc_remote_taps_preserve_edges_and_reject_nonfinite_coordinates(
    tmp_path, monkeypatch
):
    import sys
    import types
    from core.mobile.mobile_bridge import SonuMobileBridge

    calls = []
    fake_pyautogui = types.ModuleType("pyautogui")
    fake_pyautogui.FAILSAFE = True
    fake_pyautogui.size = lambda: (1920, 1080)
    fake_pyautogui.moveTo = lambda x, y, **_kwargs: calls.append(("move", x, y))
    fake_pyautogui.click = lambda **_kwargs: calls.append(("click",))
    fake_pyautogui.rightClick = lambda **_kwargs: calls.append(("right",))
    monkeypatch.setitem(sys.modules, "pyautogui", fake_pyautogui)
    bridge = SonuMobileBridge(config_path=tmp_path / "remote-touch.json")
    try:
        top_left = bridge.execute_pc_remote_input({
            "action": "tap_norm", "nx": 0.0, "ny": 0.0,
        })
        assert top_left == {"ok": True, "action": "tap_norm", "x": 0, "y": 0}
        assert calls[:2] == [("move", 0, 0), ("click",)]

        bottom_right = bridge.execute_pc_remote_input({
            "action": "tap_norm", "nx": 1.0, "ny": 1.0,
        })
        assert bottom_right == {"ok": True, "action": "tap_norm", "x": 1919, "y": 1079}
        assert calls[2:4] == [("move", 1919, 1079), ("click",)]

        before = list(calls)
        invalid = bridge.execute_pc_remote_input({
            "action": "tap_norm", "nx": float("nan"), "ny": 0.5,
        })
        assert invalid["ok"] is False
        assert calls == before
    finally:
        bridge.stop()
