"""Regression tests for explicit mobile-data pairing and WAN tunnel readiness."""
from __future__ import annotations

import socket
from urllib.parse import parse_qs, urlsplit

import pytest

from core.mobile.mobile_bridge import SonuMobileBridge


def _free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_anywhere_mode_is_explicit_and_remote_pairing_waits_for_https_tunnel(tmp_path):
    bridge = SonuMobileBridge(config_path=tmp_path / "mobile.json")
    try:
        assert bridge._cfg["anywhere_internet_mode"] is False
        assert bridge._cfg["anywhere_internet_mode_user_opt_in"] is False

        port = _free_local_port()
        bridge._cfg["port"] = port
        bridge.set_anywhere_internet_mode(True)
        assert bridge._cfg["anywhere_internet_mode"] is True
        assert bridge._cfg["anywhere_internet_mode_user_opt_in"] is True

        # The configuration can be enabled before the asynchronous tunnel is ready,
        # but a remote pairing QR must not silently fall back to an unreachable LAN URL.
        with pytest.raises(RuntimeError, match="HTTPS tunnel is not ready"):
            bridge.get_pairing_url()

        bridge.edge_manager.set_custom_wan_url(
            "http://edge.example.test", sync_network=False
        )
        with pytest.raises(RuntimeError, match="HTTPS tunnel is not ready"):
            bridge.get_pairing_url()

        bridge.edge_manager.set_custom_wan_url(
            "https://edge.example.test", sync_network=False
        )
        remote_url = bridge.get_pairing_url()
        parsed = urlsplit(remote_url)
        assert parsed.scheme == "https"
        assert parsed.netloc == "edge.example.test"
        assert parsed.path == "/pair"
        assert parse_qs(parsed.query)["lan"][0].startswith("http://")

        bridge.set_anywhere_internet_mode(False)
        # Even a stale/custom WAN URL must not survive the explicit OFF switch.
        bridge.edge_manager.set_custom_wan_url(
            "https://stale.example.test", sync_network=False
        )
        local_url = bridge.get_pairing_url()
        assert urlsplit(local_url).scheme == "http"
        assert urlsplit(local_url).hostname not in {"stale.example.test", "edge.example.test"}
        assert bridge._cfg["anywhere_internet_mode"] is False
    finally:
        bridge.stop()


def test_single_qr_uses_https_primary_across_any_wifi_with_lan_fallback():
    source = (
        __import__("pathlib").Path("mobile_app/src/ai/sonu/companion/MainActivity.java")
        .read_text(encoding="utf-8")
    )
    start = source.index("// A Wi-Fi connection does not prove")
    route_block = source[start : source.index("boolean unsafeCleartextEndpoint", start)]
    assert 'if (wanParam != null && !wanParam.isEmpty())' in route_block
    assert 'BridgeUrlPolicy.isAllowed(wanParam)' in source
    assert 'BridgeUrlPolicy.isAllowed(fullLan)' in source
    assert 'boolean unsafeCleartextEndpoint = !BridgeUrlPolicy.isAllowed(base);' in source
    assert 'base = wanParam;' in route_block
    assert 'else if (lanParam != null && !lanParam.isEmpty())' in route_block
    assert 'base = lanParam;' in route_block
    assert 'onWifi' not in route_block

    desktop_ui = __import__("pathlib").Path("ui.py").read_text(encoding="utf-8")
    assert 'One QR · any network' in desktop_ui
    assert 'bridge.set_anywhere_internet_mode(True)' in desktop_ui
    assert 'threading.Thread(target=_enable_remote_worker' in desktop_ui
    modal_start = desktop_ui.index("def open_mobile_connect_modal")
    modal_end = desktop_ui.index("def _settings_rerun_wizard", modal_start)
    modal = desktop_ui[modal_start:modal_end]
    assert 'if remote_pending["value"]:\n            _start_cross_network_pairing(already_confirmed=True)' in modal
    assert 'No LAN-only QR was substituted.' in modal
