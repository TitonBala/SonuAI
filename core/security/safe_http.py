"""HTTP fetching for user-supplied URLs with SSRF and DNS-rebinding defenses.

Only globally routable destinations are allowed. DNS is resolved once for each
hop, every returned address must be public, and the socket connects directly to
one of those checked addresses while preserving the original Host header and
TLS SNI/certificate hostname. Redirects are followed manually so every target
is revalidated before a connection is made.
"""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit


class UnsafeURL(ValueError):
    """The requested URL does not resolve exclusively to public addresses."""


class FetchError(RuntimeError):
    """The safe HTTP request failed or exceeded its configured limits."""


@dataclass(frozen=True)
class FetchResult:
    url: str
    status: int
    headers: dict[str, str]
    body: bytes


def _public_host_addresses(host: str, port: int) -> list[tuple[int, int, int, tuple]]:
    """Resolve a hostname and reject it if any answer is not globally routable."""
    if not host or host.endswith(".") and host == ".":
        raise UnsafeURL("URL must contain a valid public host")
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        try:
            ascii_host = host.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise UnsafeURL("URL host is invalid") from exc
        if not ascii_host or any(ch.isspace() for ch in ascii_host):
            raise UnsafeURL("URL host is invalid")
        try:
            infos = socket.getaddrinfo(ascii_host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise UnsafeURL("URL host could not be resolved safely") from exc
        checked: list[tuple[int, int, int, tuple]] = []
        seen: set[tuple] = set()
        for family, socktype, proto, _canonname, sockaddr in infos:
            try:
                address = ipaddress.ip_address(sockaddr[0].split("%", 1)[0])
            except ValueError as exc:
                raise UnsafeURL("URL resolved to an invalid address") from exc
            if not address.is_global:
                raise UnsafeURL("URL is off-limits: host resolves to a non-public/internal network")
            key = (family, socktype, proto, sockaddr)
            if key not in seen:
                seen.add(key)
                checked.append(key)
        if not checked:
            raise UnsafeURL("URL host has no public address")
        return checked

    if not literal.is_global:
        raise UnsafeURL("URL is off-limits: host is not a public address")
    family = socket.AF_INET6 if literal.version == 6 else socket.AF_INET
    sockaddr = (str(literal), port, 0, 0) if family == socket.AF_INET6 else (str(literal), port)
    return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, sockaddr)]


def validate_public_http_url(url: str) -> tuple[str, int, str, str]:
    """Validate URL syntax and DNS results; return (scheme, port, host, target)."""
    try:
        parsed = urlsplit(str(url or "").strip())
        scheme = parsed.scheme.lower()
        if scheme not in {"http", "https"}:
            raise UnsafeURL("Only HTTP and HTTPS URLs are supported")
        if parsed.username is not None or parsed.password is not None:
            raise UnsafeURL("URLs containing credentials are not allowed")
        host = parsed.hostname or ""
        if not host:
            raise UnsafeURL("URL must contain a host")
        port = parsed.port
        if port is None:
            port = 443 if scheme == "https" else 80
        if not 1 <= port <= 65535:
            raise UnsafeURL("URL port is invalid")
        target = urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        # Resolve and check before making any network request. The returned
        # results are resolved again by _open_once only if this was a caller
        # doing an explicit validation; fetch_public_url uses its own pinned
        # address list for the actual connection.
        _public_host_addresses(host, port)
        return scheme, port, host, target
    except UnsafeURL:
        raise
    except (TypeError, ValueError) as exc:
        raise UnsafeURL("Malformed or unsupported URL") from exc


def _connect_to_checked_address(addresses: list[tuple[int, int, int, tuple]], timeout: float) -> socket.socket:
    last_error: OSError | None = None
    for family, socktype, proto, sockaddr in addresses:
        sock: socket.socket | None = None
        try:
            sock = socket.socket(family, socktype, proto)
            sock.settimeout(timeout)
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            last_error = exc
            if sock is not None:
                sock.close()
    raise FetchError("Unable to connect to the validated public host") from last_error


def _open_once(
    url: str,
    *,
    timeout: float,
    headers: dict[str, str],
    max_bytes: int,
) -> FetchResult:
    try:
        parsed = urlsplit(str(url or "").strip())
        scheme = parsed.scheme.lower()
        if scheme not in {"http", "https"}:
            raise UnsafeURL("Only HTTP and HTTPS URLs are supported")
        if parsed.username is not None or parsed.password is not None:
            raise UnsafeURL("URLs containing credentials are not allowed")
        host = parsed.hostname or ""
        if not host:
            raise UnsafeURL("URL must contain a host")
        port = parsed.port
        if port is None:
            port = 443 if scheme == "https" else 80
        if not 1 <= port <= 65535:
            raise UnsafeURL("URL port is invalid")
        target = urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        addresses = _public_host_addresses(host, port)
        socket_host = host.encode("idna").decode("ascii") if ":" not in host else host
        sock = _connect_to_checked_address(addresses, timeout)
        if scheme == "https":
            try:
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=socket_host)
            except Exception:
                sock.close()
                raise

        conn_cls = http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
        conn_kwargs = {"timeout": timeout}
        if scheme == "https":
            conn_kwargs["context"] = ssl.create_default_context()
        conn = conn_cls(socket_host, port, **conn_kwargs)
        conn.sock = sock  # The socket is pinned to the DNS address validated above.
        request_headers = {"Accept-Encoding": "identity", "Connection": "close", **headers}
        if not any(key.lower() == "host" for key in request_headers):
            rendered_host = f"[{socket_host}]" if ":" in socket_host else socket_host
            default_port = 443 if scheme == "https" else 80
            request_headers["Host"] = rendered_host if port == default_port else f"{rendered_host}:{port}"
        try:
            conn.request("GET", target, headers=request_headers)
            response = conn.getresponse()
            response_headers = {key.lower(): value for key, value in response.getheaders()}
            body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise FetchError("URL response exceeded the configured size limit")
            return FetchResult(str(url), int(response.status), response_headers, body)
        finally:
            conn.close()
    except (UnsafeURL, FetchError):
        raise
    except (OSError, ssl.SSLError, http.client.HTTPException, UnicodeError, ValueError) as exc:
        raise FetchError("Unable to fetch the validated public URL") from exc


def fetch_public_url(
    url: str,
    *,
    timeout: float = 12.0,
    max_bytes: int = 250_000,
    max_redirects: int = 4,
    headers: dict[str, str] | None = None,
) -> FetchResult:
    """Fetch a public HTTP(S) URL, manually following only revalidated redirects."""
    if timeout <= 0 or max_bytes < 1 or max_redirects < 0:
        raise ValueError("timeout, max_bytes and max_redirects must be positive limits")
    current = str(url or "").strip()
    request_headers = {
        "User-Agent": "SonuAI/secure-web-fetch",
        **(headers or {}),
    }
    for hop in range(max_redirects + 1):
        # Validate each hop before opening a socket; _open_once re-resolves and
        # pins that exact answer to eliminate a validation/connect DNS race.
        validate_public_http_url(current)
        result = _open_once(
            current,
            timeout=timeout,
            headers=request_headers,
            max_bytes=max_bytes,
        )
        if result.status in {301, 302, 303, 307, 308}:
            location = result.headers.get("location", "").strip()
            if not location:
                raise FetchError("URL returned a redirect without a destination")
            if hop >= max_redirects:
                raise FetchError("Too many redirects")
            next_url = urljoin(current, location)
            old_scheme = urlsplit(current).scheme.lower()
            new_scheme = urlsplit(next_url).scheme.lower()
            if old_scheme == "https" and new_scheme == "http":
                raise UnsafeURL("HTTPS-to-HTTP redirects are not allowed; public redirect targets are revalidated")
            current = next_url
            continue
        if result.status < 200 or result.status >= 400:
            raise FetchError(f"Public URL returned HTTP {result.status}")
        return result
    raise FetchError("Too many redirects")
