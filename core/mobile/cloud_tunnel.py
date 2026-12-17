"""Sonu Hybrid Edge Network Manager for the cross-platform companion bridge.

Implements the Zero-Cost ($0 forever), Ultra-Lightweight 3-Tier Mobile-Laptop Bridge:
  - Tier 1 (LAN Fast-Path): Multi-interface local IPv4 (`2ms` latency, `0 MB` data).
  - Tier 2 (STUN P2P UDP): Pure-Python RFC-5389 STUN Binding discovery (`stun.l.google.com:19302`
    & `stun.cloudflare.com:3478`) + authenticated UDP keepalive/hole-punch responder.
  - Tier 3 (opt-in Cloudflare WSS/HTTPS Edge Tunnel):
    Works behind double CGNAT and public Wi-Fi over TLS without bundling a VPS.
    Automatic tunnel startup stays disabled until the user explicitly enables Internet Mode.
  - Encrypted Dead-Drop Auto-Sync: Publishes updated tunnel/STUN/LAN endpoints via `rendezvous.py`
    so the user scans the QR code ONCE and reconnects automatically forever.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

from core.mobile.rendezvous import derive_rendezvous_topic, publish_dead_drop
from core.version import __version__ as APP_VERSION

STUN_SERVERS: tuple[tuple[str, int], ...] = (
    ("stun.l.google.com", 19302),
    ("stun1.l.google.com", 19302),
    ("stun.cloudflare.com", 3478),
)

# Pinned Cloudflare release asset. Update the version and digest together only
# after independently checking the release asset's published SHA-256 digest.
_CLOUDFLARED_VERSION = "2026.12.1"
_CLOUDFLARED_WIN_URL = (
    "https://github.com/cloudflare/cloudflared/releases/download/"
    f"{_CLOUDFLARED_VERSION}/cloudflared-windows-amd64.exe"
)
_CLOUDFLARED_WIN_SHA256 = "a2d069c637a199e208a83fc38247ae7cccd128d90d2335ed74f31224cb83db3b"
_CLOUDFLARED_WIN_SIZE = 55_949_712
_TRYCLOUDFLARE_RE = re.compile(r"https://[a-z0-9.-]+\.trycloudflare\.com", re.IGNORECASE)


def _is_virtual_or_hypervisor_ip(ip: str) -> bool:
    """Identify VirtualBox (`192.168.56.x`), Windows ICS (`192.168.137.x`), WSL2/Hyper-V/Docker (`172.17..31.x`)."""
    if ip.startswith(("192.168.56.", "192.168.137.", "198.18.", "198.19.")):
        return True
    parts = ip.split(".")
    if len(parts) == 4 and parts[0] == "172":
        try:
            second = int(parts[1])
            if 17 <= second <= 31:
                return True
        except Exception:
            pass
    return False


def detect_all_lan_ipv4s() -> list[str]:
    """Return all active non-loopback local IPv4 addresses on Laptop, prioritizing real
    Wi-Fi / Ethernet router subnets over VirtualBox / WSL2 / Docker virtual adapters."""
    found: list[str] = []
    for target in (("192.168.1.1", 80), ("192.168.0.1", 80), ("8.8.8.8", 80), ("1.1.1.1", 80), ("10.0.0.1", 80)):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.30)
            s.connect(target)
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith(("127.", "169.254.")) and ip not in found:
                found.append(ip)
        except Exception:
            continue
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if ip and not ip.startswith(("127.", "169.254.")) and ip not in found:
                found.append(ip)
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if ip and not ip.startswith(("127.", "169.254.")) and ip not in found:
                found.append(ip)
    except Exception:
        pass
    real_lans = [ip for ip in found if not _is_virtual_or_hypervisor_ip(ip)]
    virt_lans = [ip for ip in found if _is_virtual_or_hypervisor_ip(ip)]
    ordered = real_lans + virt_lans
    return ordered or ["127.0.0.1"]


def probe_stun_public_endpoint(
    sock: Optional[socket.socket] = None,
    timeout: float = 1.6,
) -> Optional[dict[str, Any]]:
    """Pure-Python RFC-5389 STUN Binding Request (0 external dependencies!).
    Discovers `(public_ip, public_port)` mapped by the router/ISP NAT."""
    own_sock = sock is None
    udp = sock or socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.settimeout(timeout)
    magic_cookie = 0x2112A442
    tx_id = secrets.token_bytes(12)
    # STUN Binding Request (0x0001), body length 0
    pkt = struct.pack(">HHI", 0x0001, 0, magic_cookie) + tx_id

    try:
        for host, port in STUN_SERVERS:
            try:
                udp.sendto(pkt, (host, port))
                data, _ = udp.recvfrom(512)
                if len(data) < 20:
                    continue
                msg_type, msg_len, rx_cookie = struct.unpack(">HHI", data[:8])
                if msg_type != 0x0101 or rx_cookie != magic_cookie or data[8:20] != tx_id:
                    continue
                pos = 20
                end = min(len(data), 20 + msg_len)
                while pos + 4 <= end:
                    attr_type, attr_len = struct.unpack(">HH", data[pos : pos + 4])
                    val = data[pos + 4 : pos + 4 + attr_len]
                    # XOR-MAPPED-ADDRESS (0x0020)
                    if attr_type == 0x0020 and len(val) >= 8 and val[1] == 0x01:
                        xport = struct.unpack(">H", val[2:4])[0] ^ (magic_cookie >> 16)
                        cookie_bytes = struct.pack(">I", magic_cookie)
                        ip_bytes = bytes(val[4 + i] ^ cookie_bytes[i] for i in range(4))
                        pub_ip = socket.inet_ntoa(ip_bytes)
                        return {"public_ip": pub_ip, "public_port": int(xport), "stun_server": f"{host}:{port}"}
                    # MAPPED-ADDRESS (0x0001)
                    if attr_type == 0x0001 and len(val) >= 8 and val[1] == 0x01:
                        mport = struct.unpack(">H", val[2:4])[0]
                        pub_ip = socket.inet_ntoa(val[4:8])
                        return {"public_ip": pub_ip, "public_port": int(mport), "stun_server": f"{host}:{port}"}
                    # Attributes are padded to 4-byte boundaries
                    pos += 4 + ((attr_len + 3) & ~3)
            except Exception:
                continue
        return None
    finally:
        if own_sock:
            try:
                udp.close()
            except Exception:
                pass


def _sonu_bin_cache_dir() -> Path:
    from core.storage.paths import get_cache_dir
    return get_cache_dir("bin", create=True)


def _cloudflared_file_is_verified(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size != _CLOUDFLARED_WIN_SIZE:
            return False
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return secrets.compare_digest(digest.hexdigest(), _CLOUDFLARED_WIN_SHA256)
    except OSError:
        return False


def find_or_provision_cloudflared(auto_download: bool = False) -> Optional[str]:
    """Locate a system binary or verify a version-pinned Windows download by SHA-256."""
    sys_bin = shutil.which("cloudflared")
    if sys_bin:
        return sys_bin

    cached = _sonu_bin_cache_dir() / ("cloudflared.exe" if sys.platform == "win32" else "cloudflared")
    if sys.platform != "win32" and cached.is_file() and cached.stat().st_size > 2_000_000:
        return str(cached)
    if sys.platform == "win32" and _cloudflared_file_is_verified(cached):
        return str(cached)
    if sys.platform == "win32" and cached.exists():
        try:
            cached.unlink()
        except OSError:
            return None

    if not auto_download or sys.platform != "win32":
        return None

    tmp_dl = cached.with_name(cached.name + ".downloading")
    try:
        cached.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(
            _CLOUDFLARED_WIN_URL,
            headers={"User-Agent": f"SonuAI/{APP_VERSION}"},
        )
        digest = hashlib.sha256()
        size = 0
        with urllib.request.urlopen(req, timeout=120) as resp, tmp_dl.open("wb") as out_f:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > _CLOUDFLARED_WIN_SIZE:
                    raise ValueError("Cloudflared release asset size mismatch")
                digest.update(chunk)
                out_f.write(chunk)
            out_f.flush()
            os.fsync(out_f.fileno())
        if (size != _CLOUDFLARED_WIN_SIZE
                or not secrets.compare_digest(digest.hexdigest(), _CLOUDFLARED_WIN_SHA256)):
            raise ValueError("Cloudflared release asset SHA-256 mismatch")
        tmp_dl.replace(cached)
        return str(cached)
    except Exception:
        return None
    finally:
        try:
            tmp_dl.unlink(missing_ok=True)
        except OSError:
            pass


class HybridEdgeManager:
    """Orchestrates Tier-1 LAN + Tier-2 STUN P2P + Tier-3 Free Cloud WSS Tunnel + Encrypted Dead-Drop."""

    def __init__(
        self,
        pair_id: str,
        secret_hex: str,
        on_update: Optional[Callable[[dict[str, Any]], None]] = None,
        is_client_active_fn: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.pair_id = pair_id
        self.secret_hex = secret_hex
        self._on_update = on_update
        self._is_client_active_fn = is_client_active_fn
        self._lock = threading.RLock()
        self._local_port: int = 8765
        self._wan_url: str = ""
        self._tunnel_provider: str = "standby"
        self._stun_info: Optional[dict[str, Any]] = None
        self._p2p_udp_sock: Optional[socket.socket] = None
        self._p2p_udp_port: int = 0
        self._tunnel_proc: Optional[subprocess.Popen] = None
        self._stop_ev = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._last_rdv_ok: bool = False
        self._last_rdv_ts: float = 0.0
        self._last_net_pub_sig: Optional[tuple[Any, ...]] = None
        self._last_net_pub_ts: float = 0.0
        self._last_net_env: str = ""

    @property
    def rdv_topic(self) -> str:
        return derive_rendezvous_topic(self.pair_id)

    def update_credentials(self, pair_id: str, secret_hex: str) -> None:
        with self._lock:
            self.pair_id = pair_id
            self.secret_hex = secret_hex
            self._last_net_pub_sig = None
            self._last_net_pub_ts = 0.0

    def get_snapshot(self, local_port: Optional[int] = None) -> dict[str, Any]:
        port = int(local_port or self._local_port or 8765)
        lan_ips = detect_all_lan_ipv4s()
        lan_urls = [f"http://{ip}:{port}" for ip in lan_ips]
        primary_lan = lan_urls[0] if lan_urls else f"http://127.0.0.1:{port}"
        with self._lock:
            return {
                "architecture": "hybrid_edge_v2",
                "lan_url": primary_lan,
                "lan_urls": lan_urls,
                "wan_url": self._wan_url,
                "public_wss_url": self._wan_url,
                "tunnel_active": bool(self._wan_url),
                "tunnel_provider": self._tunnel_provider,
                "stun_endpoint": dict(self._stun_info) if self._stun_info else None,
                "p2p_udp_port": self._p2p_udp_port,
                "rdv_topic": self.rdv_topic,
                "rdv_synced": self._last_rdv_ok,
                "rdv_last_ts": self._last_rdv_ts,
            }

    def sync_dead_drop(self, use_network: bool = True, force: bool = False) -> tuple[bool, str]:
        snap = self.get_snapshot()
        lan_urls = snap["lan_urls"]
        primary_lan = snap["lan_url"]
        wan_url = snap["wan_url"]
        payload = {
            "lan_url": primary_lan,
            "lan_urls": lan_urls,
            "wan_url": wan_url,
            "public_wss_url": wan_url,
            "stun": snap["stun_endpoint"],
            "port": self._local_port,
        }
        now_t = time.time()
        sig = (tuple(lan_urls), wan_url, int(self._local_port))
        # Avoid spamming ntfy.sh every 25s (which triggers HTTP 429 rate-limit bans!):
        # Only POST over network when endpoints actually change, when forced, or every 20 minutes.
        actual_net = bool(use_network)
        if actual_net and not force:
            with self._lock:
                if (
                    self._last_net_pub_sig == sig
                    and self._last_rdv_ok
                    and (now_t - self._last_net_pub_ts) < 1200.0
                ):
                    return True, self._last_net_env
        ok, env = publish_dead_drop(
            self.pair_id,
            self.secret_hex,
            payload,
            use_network=actual_net,
        )
        with self._lock:
            self._last_rdv_ok = ok
            self._last_rdv_ts = now_t
            if actual_net and ok:
                self._last_net_pub_sig = sig
                self._last_net_pub_ts = now_t
            if env:
                self._last_net_env = env
        return ok, env

    def set_custom_wan_url(self, url: str, sync_network: bool = False) -> None:
        """Allow setting a permanent Free Cloudflare Zero-Trust Named Tunnel URL (or test mock URL)."""
        clean = (url or "").strip().rstrip("/")
        with self._lock:
            self._wan_url = clean
            self._tunnel_provider = "custom_cloudflare" if clean else "standby"
        self.sync_dead_drop(use_network=sync_network)
        if callable(self._on_update):
            try:
                self._on_update(self.get_snapshot())
            except Exception:
                pass

    def start_background(self, local_port: int, enable_cloud_tunnel: bool = True) -> None:
        with self._lock:
            self._local_port = int(local_port)
            if self._worker_thread and self._worker_thread.is_alive():
                return
            self._stop_ev.clear()
            t = threading.Thread(
                target=self._edge_loop,
                args=(enable_cloud_tunnel,),
                daemon=True,
                name="SonuHybridEdge",
            )
            self._worker_thread = t
            t.start()

    def stop(self) -> None:
        """Stop discovery/tunnel workers and reap the child process before returning."""
        self._stop_ev.set()
        with self._lock:
            worker = self._worker_thread
            usock = self._p2p_udp_sock
            self._p2p_udp_sock = None
        if usock is not None:
            try:
                usock.close()
            except Exception:
                pass
        with self._lock:
            proc = self._tunnel_proc
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2.0)
            except Exception:
                pass
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=3.0)
        worker_alive = bool(worker is not None and worker.is_alive())
        with self._lock:
            self._wan_url = ""
            self._tunnel_provider = "standby"
            self._stun_info = None
            self._p2p_udp_port = 0
            if not worker_alive:
                self._tunnel_proc = None
                self._worker_thread = None

    def _start_p2p_udp_responder(self) -> None:
        """Bind a lightweight UDP socket for STUN discovery + P2P NAT keepalive pings."""
        try:
            usock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            usock.bind(("0.0.0.0", 0))
            local_uport = int(usock.getsockname()[1])
            stun_res = probe_stun_public_endpoint(sock=usock, timeout=1.5)
            with self._lock:
                self._p2p_udp_sock = usock
                self._p2p_udp_port = local_uport
                self._stun_info = stun_res

            def _udp_ping_worker() -> None:
                usock.settimeout(1.0)
                while not self._stop_ev.is_set():
                    try:
                        data, addr = usock.recvfrom(1024)
                        if data.startswith(b"SONU_PING:"):
                            usock.sendto(b"SONU_PONG:" + data[10:42], addr)
                    except socket.timeout:
                        continue
                    except Exception:
                        break

            threading.Thread(target=_udp_ping_worker, daemon=True, name="SonuP2PUDP").start()
        except Exception:
            pass

    def _spawn_and_match_tunnel_url(
        self,
        cmd: list[str],
        pattern: re.Pattern[str],
        provider_starting: str,
        provider_ready: str,
        timeout_sec: float = 16.0,
    ) -> Optional[str]:
        """Launch a tunnel binary with non-blocking UTF-8 stdout draining so:
        1) `readline()` never blocks past `timeout_sec`,
        2) Windows `CONSOLE=False` GUI EXE never hits `WinError 6` (`stdin=DEVNULL`),
        3) Windows `cp1252` never crashes on UTF-8/ANSI banner glyphs (`errors='replace'`), and
        4) OS stdout pipe never fills up and deadlocks the tunnel after long uptime."""
        import queue as _queue

        kw: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        if sys.platform == "win32":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

        proc = subprocess.Popen(cmd, **kw)
        with self._lock:
            self._tunnel_proc = proc
            self._tunnel_provider = provider_starting

        line_q: "_queue.Queue[str]" = _queue.Queue(maxsize=256)

        def _drain_stdout() -> None:
            stream = proc.stdout
            if stream is None:
                return
            try:
                for raw_line in stream:
                    if not raw_line:
                        break
                    try:
                        if not line_q.full():
                            line_q.put_nowait(raw_line)
                    except Exception:
                        pass
            except Exception:
                pass

        threading.Thread(target=_drain_stdout, daemon=True, name="SonuTunnelDrain").start()

        deadline = time.time() + timeout_sec
        while time.time() < deadline and not self._stop_ev.is_set():
            if proc.poll() is not None and line_q.empty():
                break
            try:
                line = line_q.get(timeout=0.25)
            except _queue.Empty:
                continue
            m = pattern.search(line)
            if m:
                if self._stop_ev.is_set():
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    return None
                url = m.group(0).rstrip("/")
                with self._lock:
                    self._wan_url = url
                    self._tunnel_provider = provider_ready
                print(f"[SONUAI] Hybrid Edge Cloud Tunnel ONLINE ({provider_ready})")
                return url

        try:
            proc.terminate()
        except Exception:
            pass
        return None

    def _launch_cloudflare_tunnel(self) -> Optional[str]:
        """Start the checksum-pinned Cloudflare tunnel; fail closed if unavailable.

        The unauthenticated OpenSSH/localhost.run fallback was removed because it
        disabled host-key verification and could not authenticate the SSH server.
        """
        cf_bin = find_or_provision_cloudflared(auto_download=True)
        if self._stop_ev.is_set():
            return None
        if cf_bin:
            for proto_args in (["--protocol", "http2"], []):
                if self._stop_ev.is_set():
                    break
                try:
                    url = self._spawn_and_match_tunnel_url(
                        [
                            cf_bin,
                            "tunnel",
                            "--url",
                            f"http://127.0.0.1:{self._local_port}",
                            *proto_args,
                            "--no-autoupdate",
                        ],
                        _TRYCLOUDFLARE_RE,
                        "cloudflare_starting",
                        "cloudflare_edge",
                        timeout_sec=18.0,
                    )
                    if url:
                        return url
                except Exception as exc:
                    print(f"[SONUAI] cloudflared launch failed ({type(exc).__name__})")

        with self._lock:
            if not self._wan_url:
                self._tunnel_provider = "lan_and_stun"
        return None

    @staticmethod
    def _probe_tunnel_alive(wan_url: str) -> bool:
        if not wan_url:
            return False
        try:
            req = urllib.request.Request(
                f"{wan_url.rstrip('/')}/api/mobile/ping",
                headers={"User-Agent": f"SonuAI-EdgeProbe/{APP_VERSION}"},
            )
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                if resp.status == 200:
                    raw = resp.read(512).decode("utf-8", errors="ignore")
                    return "sonu_mobile_bridge" in raw
        except Exception:
            pass
        return False

    def _edge_loop(self, enable_cloud_tunnel: bool) -> None:
        # Step 1: Immediate STUN P2P endpoint discovery
        self._start_p2p_udp_responder()
        self.sync_dead_drop(use_network=enable_cloud_tunnel, force=True)

        # Step 2: Bring up Free WSS/HTTPS Outbound Tunnel if enabled and no custom URL set
        if enable_cloud_tunnel and not self._wan_url:
            found_url = self._launch_cloudflare_tunnel()
            if found_url:
                self.sync_dead_drop(use_network=True, force=True)
                if callable(self._on_update):
                    try:
                        self._on_update(self.get_snapshot())
                    except Exception:
                        pass

        # Step 3: Self-healing tunnel watchdog (NEVER kills an active mobile session!)
        probe_fail_streak = 0
        while not self._stop_ev.wait(timeout=45.0):
            if enable_cloud_tunnel:
                with self._lock:
                    proc = self._tunnel_proc
                    prov = self._tunnel_provider
                    cur_wan = self._wan_url
                proc_dead = (proc is not None and proc.poll() is not None)
                client_live = False
                if callable(self._is_client_active_fn):
                    try:
                        client_live = bool(self._is_client_active_fn())
                    except Exception:
                        client_live = False
                if cur_wan and not proc_dead and prov != "custom_cloudflare":
                    if client_live:
                        # Mobile device is actively exchanging traffic — never kill or rotate tunnel!
                        probe_fail_streak = 0
                    elif self._probe_tunnel_alive(cur_wan):
                        probe_fail_streak = 0
                    else:
                        probe_fail_streak += 1
                        if probe_fail_streak >= 3:
                            print("[SONUAI] Cloud tunnel unresponsive — rotating endpoint")
                            proc_dead = True
                            probe_fail_streak = 0
                            try:
                                if proc is not None:
                                    proc.terminate()
                            except Exception:
                                pass
                need_tunnel = (prov != "custom_cloudflare") and (not cur_wan or proc_dead)
                if need_tunnel:
                    with self._lock:
                        if proc_dead:
                            self._wan_url = ""
                    re_url = self._launch_cloudflare_tunnel()
                    if re_url:
                        self.sync_dead_drop(use_network=True, force=True)
                        if callable(self._on_update):
                            try:
                                self._on_update(self.get_snapshot())
                            except Exception:
                                pass
                else:
                    # Deduplicated Dead-Drop sync: publishes over network ONLY if LAN IP changed or 20m elapsed
                    self.sync_dead_drop(use_network=True, force=False)
