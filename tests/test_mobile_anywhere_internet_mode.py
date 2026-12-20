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
