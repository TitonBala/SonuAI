"""Regression tests for SSRF, redirect validation and DNS-pinned HTTP fetches."""
from __future__ import annotations

import socket
from unittest.mock import Mock, patch

import pytest

from core.security import safe_http


PUBLIC_IP = "93.184.216.34"


def _resolve(host: str, port: int, type: int = socket.SOCK_STREAM):
    if host in {"example.com", "mixed.example"}:
        results = [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (PUBLIC_IP, port))]
        if host == "mixed.example":
            results.append((socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("10.0.0.8", port)))
        return results
    if host == "127.0.0.1":
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", port))]
    raise socket.gaierror("not found")


def test_rejects_non_http_schemes_and_embedded_credentials():
    with pytest.raises(safe_http.UnsafeURL):
        safe_http.validate_public_http_url("file:///etc/passwd")
    with pytest.raises(safe_http.UnsafeURL):
        safe_http.validate_public_http_url("https://user:pass@example.com/private")
    with pytest.raises(safe_http.UnsafeURL):
        safe_http.validate_public_http_url("https://example.com:0/private")


def test_rejects_literal_internal_and_metadata_addresses_without_connecting():
    for url in (
        "http://127.0.0.1:8000/",
        "http://10.1.2.3/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[fc00::1]/",
    ):
        with pytest.raises(safe_http.UnsafeURL):
            safe_http.fetch_public_url(url)


def test_rejects_mixed_public_and_private_dns_answers():
    with patch.object(safe_http.socket, "getaddrinfo", side_effect=_resolve):
        with pytest.raises(safe_http.UnsafeURL, match="non-public/internal"):
            safe_http.validate_public_http_url("https://mixed.example/path")


def test_rejects_redirect_to_private_host_before_second_request():
    first = safe_http.FetchResult(
        "http://example.com/start", 302,
        {"location": "http://127.0.0.1:8080/metadata"}, b"",
    )
    with patch.object(safe_http.socket, "getaddrinfo", side_effect=_resolve), \
         patch.object(safe_http, "_open_once", return_value=first) as open_once:
        with pytest.raises(safe_http.UnsafeURL, match="not a public"):
            safe_http.fetch_public_url("http://example.com/start")
    assert open_once.call_count == 1


def test_rejects_https_downgrade_redirect():
    first = safe_http.FetchResult(
        "https://example.com/start", 302,
        {"location": "http://example.com/plain"}, b"",
    )
    public_answer = [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (PUBLIC_IP, 443))]
    with patch.object(safe_http.socket, "getaddrinfo", return_value=public_answer), \
         patch.object(safe_http, "_open_once", return_value=first) as open_once:
        with pytest.raises(safe_http.UnsafeURL, match="HTTPS-to-HTTP"):
            safe_http.fetch_public_url("https://example.com/start")
    assert open_once.call_count == 1


def test_rechecks_dns_answer_before_connect_to_prevent_rebinding():
    answers = iter([
        [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (PUBLIC_IP, 443))],
        [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 443))],
    ])
    with patch.object(safe_http.socket, "getaddrinfo", side_effect=lambda *a, **k: next(answers)), \
         patch.object(safe_http.socket, "socket") as make_socket:
        with pytest.raises(safe_http.UnsafeURL, match="non-public/internal"):
            safe_http.fetch_public_url("https://example.com/secret")
    make_socket.assert_not_called()


def test_connects_to_validated_ip_while_preserving_host_header():
    class FakeSocket:
        def __init__(self):
            self.connected_to = None
            self.closed = False

        def settimeout(self, _timeout):
            pass

        def connect(self, sockaddr):
            self.connected_to = sockaddr

        def close(self):
            self.closed = True

    response = Mock(status=200)
    response.getheaders.return_value = [("Content-Type", "text/plain")]
    response.read.return_value = b"ok"
    fake_conn = Mock()
    fake_conn.getresponse.return_value = response
    fake_sock = FakeSocket()
    with patch.object(safe_http.socket, "getaddrinfo", side_effect=_resolve), \
         patch.object(safe_http.socket, "socket", return_value=fake_sock), \
         patch.object(safe_http.http.client, "HTTPConnection", return_value=fake_conn):
        result = safe_http._open_once(
            "http://example.com/resource?q=1", timeout=3, headers={}, max_bytes=32,
        )

    assert result.status == 200
    assert result.body == b"ok"
    assert fake_sock.connected_to == (PUBLIC_IP, 80)
    assert fake_conn.request.call_args.args == ("GET", "/resource?q=1")
    assert fake_conn.request.call_args.kwargs["headers"]["Host"] == "example.com"


def test_caps_response_size():
    response = Mock(status=200)
    response.getheaders.return_value = []
    response.read.return_value = b"x" * 12
    fake_conn = Mock()
    fake_conn.getresponse.return_value = response
    fake_sock = Mock()
    with patch.object(safe_http.socket, "getaddrinfo", side_effect=_resolve), \
         patch.object(safe_http.socket, "socket", return_value=fake_sock), \
         patch.object(safe_http.http.client, "HTTPConnection", return_value=fake_conn):
        with pytest.raises(safe_http.FetchError, match="size limit"):
            safe_http._open_once("http://example.com/large", timeout=3, headers={}, max_bytes=8)
