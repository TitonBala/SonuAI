"""Sonu Mobile Companion Bridge for the cross-platform SonuAI client.

Provides secure QR-Code LAN pairing (`Settings -> Apps -> 4 · Sonu Mobile Connect`),
persistent auto-reconnect, live Android screen + front/back camera streaming,
bidirectional 16kHz/24kHz wireless voice conversation with automatic Wired Headset &
Bluetooth Earbud (`AudioManager` SCO / BLE Audio) routing, and full Android control
(`AccessibilityService` gestures, Unicode Bangla/English text entry, app launching,
UI tree reading, flashlight, volume, & system navigation).
"""
from __future__ import annotations

import base64
import collections
import hashlib
import html
import json
import math
import os
import re
import secrets
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional

from core.mobile.qr_generator import render_qr_png_bytes
from core.mobile.rendezvous import (
    compute_request_hmac,
    derive_rendezvous_topic,
    fetch_dead_drop,
)
from core.mobile.cloud_tunnel import HybridEdgeManager, detect_all_lan_ipv4s
from core.storage.paths import get_cache_dir, get_vision_capture_dir
from core.version import __version__ as APP_VERSION, VERSION_CODE

DEFAULT_MOBILE_PORT = 8765
_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_FIREWALL_CHECKED = False
_BRIDGE_SINGLETON: Optional["SonuMobileBridge"] = None
_SINGLETON_LOCK = threading.Lock()


def _privacy_enabled(control: str) -> bool:
    try:
        from core.privacy import is_enabled
        return is_enabled(control)
    except Exception:
        return False


def _frame_consent_enabled(source: str) -> bool:
    try:
        from core.privacy import is_frame_source_enabled
        return is_frame_source_enabled(source)
    except Exception:
        return False


_MOBILE_FRAME_SOURCES = frozenset({
    "screen", "mobile_screen", "camera", "camera_front", "camera_back",
    "mobile_camera", "photo", "mobile_photo",
})


def _request_requires_hmac(headers: Any, client_host: str) -> bool:
    """Require HMAC for TLS/proxy and non-LAN clients; token-only is LAN-only."""
    try:
        if (headers.get("CF-Connecting-IP") or "").strip() or (headers.get("X-Forwarded-For") or "").strip():
            return True
        origin = (headers.get("Origin") or "").strip().lower()
        if origin.startswith("https://"):
            return True
        import ipaddress
        address = ipaddress.ip_address(str(client_host or "").split("%", 1)[0])
        return not (address.is_private or address.is_loopback or address.is_link_local)
    except Exception:
        return True


def _required_consent_for_command(action: str, params: dict[str, Any]) -> str:
    """Return the control required for a capture command; empty means harmless/stop."""
    action = str(action or "").strip().lower()
    request_capture = (params or {}).get("sonu_request_driven_capture") is True
    if action == "start_screen_share":
        return "" if request_capture else "screen"
    if action in {"get_ui_tree", "take_screenshot"}:
        return "screen"
    if action in {"take_photo", "start_video_record"}:
        return "camera"
    if action == "switch_camera":
        return "" if str((params or {}).get("facing") or "").lower() == "off" or request_capture else "camera"
    if action == "mic_on":
        return "microphone"
    return ""


def _ws_accept_key(sec_key: str) -> str:
    digest = hashlib.sha1((sec_key.strip() + _WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


class _BufferedWsSocket:
    """Socket wrapper that first drains any bytes already buffered in `BaseHTTPRequestHandler.rfile`
    behind HTTP Upgrade headers (prevents losing early pipelined frames over Cloudflare HTTP/2->1.1 proxy!)."""

    def __init__(self, sock: socket.socket, prebuffer: bytes = b"") -> None:
        self._sock = sock
        self._pre = bytearray(prebuffer or b"")

    def recv(self, n: int) -> bytes:
        if self._pre:
            take = min(n, len(self._pre))
            out = bytes(self._pre[:take])
            del self._pre[:take]
            return out
        return self._sock.recv(n)


def _extract_rfile_buffered_bytes(handler: BaseHTTPRequestHandler) -> bytes:
    """Non-blockingly drain ONLY bytes already buffered inside `handler.rfile` (`BufferedReader`)
    without ever waiting on the underlying socket!"""
    sock = getattr(handler, "connection", None)
    try:
        if sock is not None:
            sock.setblocking(False)
        rf = getattr(handler, "rfile", None)
        if rf is not None and hasattr(rf, "peek"):
            peeked = rf.peek(1)
            if peeked:
                return rf.read1(len(peeked)) if hasattr(rf, "read1") else rf.read(len(peeked))
    except (BlockingIOError, ssl.SSLError if "ssl" in globals() else OSError, OSError, Exception):
        pass
    finally:
        try:
            if sock is not None:
                sock.settimeout(30.0)
        except Exception:
            pass
    return b""


def _sock_recv_exact(sock: Any, n: int) -> Optional[bytes]:
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except socket.timeout:
            if not buf:
                raise
            continue
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def _ws_read_raw_frame(sock: Any) -> Optional[tuple[bool, int, bytes]]:
    """Read a single raw RFC-6455 frame `(fin, opcode, payload)`."""
    hdr = _sock_recv_exact(sock, 2)
    if hdr is None:
        return None
    b0, b1 = hdr[0], hdr[1]
    fin = bool(b0 & 0x80)
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    length = b1 & 0x7F
    if length == 126:
        ext = _sock_recv_exact(sock, 2)
        if ext is None:
            return None
        length = struct.unpack("!H", ext)[0]
    elif length == 127:
        ext = _sock_recv_exact(sock, 8)
        if ext is None:
            return None
        length = struct.unpack("!Q", ext)[0]
    if length > 16 * 1024 * 1024:
        return None
    mask_key = _sock_recv_exact(sock, 4) if masked else b""
    if masked and mask_key is None:
        return None
    payload = _sock_recv_exact(sock, length) if length > 0 else b""
    if payload is None:
        return None
    if masked and payload:
        plen = len(payload)
        mask_rep = (mask_key * ((plen // 4) + 1))[:plen]
        payload = (int.from_bytes(payload, "big") ^ int.from_bytes(mask_rep, "big")).to_bytes(plen, "big")
    return fin, opcode, payload


def _ws_read_frame(
    sock: Any,
    on_control: Optional[Callable[[int, bytes], None]] = None,
) -> Optional[tuple[int, bytes]]:
    """Read a complete RFC-6455 WebSocket message (`(opcode, full_payload)`), transparently
    reassembling Cloudflare / mobile-proxy `FIN=0` + `opcode=0x0` continuation fragments!"""
    frag_opcode: Optional[int] = None
    frag_buf = bytearray()
    while True:
        raw = _ws_read_raw_frame(sock)
        if raw is None:
            return None
        fin, opcode, payload = raw
        # Control frames (`0x8` Close, `0x9` Ping, `0xA` Pong) may arrive mid-fragmentation per RFC-6455 §5.4
        if opcode >= 0x8:
            if frag_opcode is not None and on_control is not None and opcode in (0x9, 0xA):
                on_control(opcode, payload)
                continue
            return opcode, payload
        if opcode == 0x0:
            # Continuation frame
            if frag_opcode is None:
                continue
            frag_buf.extend(payload)
            if len(frag_buf) > 16 * 1024 * 1024:
                return None
            if fin:
                return frag_opcode, bytes(frag_buf)
        else:
            if fin:
                return opcode, payload
            frag_opcode = opcode
            frag_buf.clear()
            frag_buf.extend(payload)


def _ws_pack_frame(opcode: int, payload: bytes) -> bytes:
    """Pack an unmasked server->client RFC-6455 WebSocket frame."""
    plen = len(payload)
    b0 = 0x80 | (opcode & 0x0F)
    if plen < 126:
        return bytes((b0, plen)) + payload
    if plen < 65536:
        return struct.pack("!BBH", b0, 126, plen) + payload
    return struct.pack("!BBQ", b0, 127, plen) + payload


def ensure_windows_firewall_ports(tcp_port: int, udp_port: int = 8766) -> None:
    """Open bridge ports only to LocalSubnet on the Private firewall profile."""
    global _FIREWALL_CHECKED
    if _FIREWALL_CHECKED or os.name != "nt" or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    _FIREWALL_CHECKED = True

    def _worker() -> None:
        try:
            cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            # Remove legacy rules that permitted inbound traffic on Public/Domain profiles.
            for legacy_name in ("SonuAI Mobile Bridge", "SonuAI Mobile Discovery UDP"):
                subprocess.run(
                    ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={legacy_name}"],
                    capture_output=True,
                    timeout=4.0,
                    creationflags=cflags,
                )
            tcp_rule = "SonuAI Mobile Bridge (Private LAN)"
            udp_rule = "SonuAI Mobile Discovery (Private LAN)"
            chk = subprocess.run(
                ["netsh", "advfirewall", "firewall", "show", "rule", f"name={tcp_rule}"],
                capture_output=True,
                text=True,
                timeout=4.0,
                creationflags=cflags,
            )
            if chk.returncode != 0 or str(tcp_port) not in (chk.stdout or ""):
                subprocess.run(
                    [
                        "netsh", "advfirewall", "firewall", "add", "rule",
                        f"name={tcp_rule}", "dir=in", "action=allow", "protocol=TCP",
                        f"localport={tcp_port}", "profile=private", "remoteip=LocalSubnet",
                    ],
                    capture_output=True,
                    timeout=4.0,
                    creationflags=cflags,
                )
            chk_udp = subprocess.run(
                ["netsh", "advfirewall", "firewall", "show", "rule", f"name={udp_rule}"],
                capture_output=True,
                text=True,
                timeout=4.0,
                creationflags=cflags,
            )
            if chk_udp.returncode != 0 or str(udp_port) not in (chk_udp.stdout or ""):
                subprocess.run(
                    [
                        "netsh", "advfirewall", "firewall", "add", "rule",
                        f"name={udp_rule}", "dir=in", "action=allow", "protocol=UDP",
                        f"localport={udp_port}", "profile=private", "remoteip=LocalSubnet",
                    ],
                    capture_output=True,
                    timeout=4.0,
                    creationflags=cflags,
                )
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True, name="SonuFirewallEnsure").start()


def _config_file_path() -> Path:
    from core.storage.paths import get_config_path
    return get_config_path("mobile_companion.json")


def detect_lan_ipv4() -> str:
    """Detect the laptop's active Wi-Fi / Ethernet LAN IPv4 address (filtering virtual adapters)."""
    all_ips = detect_all_lan_ipv4s()
    return all_ips[0] if all_ips else "127.0.0.1"


def find_bundled_companion_apk() -> Optional[Path]:
    """Locate `SonuMobile-Companion.apk` alongside `SonuAI.exe`, workspace, or assets."""
    here = Path(__file__).resolve().parent.parent.parent
    search_paths = [
        here / "assets" / "mobile" / "SonuMobile-Companion.apk",
        here / "SonuMobile-Companion.apk",
        here.parent / "SonuMobile-Companion.apk",
        Path.cwd() / "SonuMobile-Companion.apk",
        Path.cwd() / "assets" / "mobile" / "SonuMobile-Companion.apk",
    ]
    if getattr(os.sys, "frozen", False):
        exe_dir = Path(os.sys.executable).resolve().parent
        search_paths.insert(0, exe_dir / "SonuMobile-Companion.apk")
        search_paths.insert(1, exe_dir / "_internal" / "assets" / "mobile" / "SonuMobile-Companion.apk")
    for p in search_paths:
        try:
            if p.is_file() and p.stat().st_size > 1024:
                return p
        except Exception:
            continue
    return None


def _build_web_companion_html(
    pair_token: str,
    laptop_name: str,
    has_apk: bool,
    secret_hex: str = "",
) -> str:
    """Zero-install companion portal; remote HTTPS requests receive replay-protected HMAC."""
    token = str(pair_token or "")
    secret = str(secret_hex or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,256}", token):
        raise ValueError("invalid mobile pairing token")
    if secret and not re.fullmatch(r"[A-Fa-f0-9]{64}", secret):
        raise ValueError("invalid mobile pairing secret")
    safe_host = html.escape(laptop_name or "Sonu AI Laptop")
    safe_tok = html.escape(token, quote=True)
    safe_tok_js = json.dumps(token, ensure_ascii=True)
    safe_secret_js = json.dumps(secret, ensure_ascii=True)
    apk_banner = (
        '<a class="apk-btn" href="/download/SonuMobile-Companion.apk?t=' + safe_tok + '">'
        '📲 Download Sonu AI Agent Android App (APK) — Full Voice, Vision & Remote Control'
        '</a>'
        if has_apk
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>Sonu AI Agent</title>
<style>
  :root {{ --bg:#080c16; --card:#101829; --line:#1f2e4d; --cyan:#22d3ee; --green:#22c55e; --txt:#f1f5f9; --sub:#94a3b8; }}
  * {{ box-sizing:border-box; font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif; }}
  body {{ margin:0; background:radial-gradient(circle at top,#13203b,#080c16 68%); color:var(--txt); padding:16px; }}
  .hdr {{ display:flex; align-items:center; justify-content:space-between; padding:14px 16px; background:var(--card); border:1px solid var(--line); border-radius:16px; margin-bottom:14px; }}
  .dot {{ width:10px; height:10px; border-radius:50%; background:var(--green); display:inline-block; box-shadow:0 0 10px var(--green); margin-right:8px; }}
  .apk-btn {{ display:block; text-align:center; text-decoration:none; background:linear-gradient(135deg,#0284c7,#7c3aed); color:#fff; font-weight:700; padding:13px 14px; border-radius:14px; margin-bottom:14px; font-size:14px; border:1px solid rgba(255,255,255,0.18); }}
  .grid {{ display:grid; grid-template-columns:1fr 1fr; gap:10px; margin-bottom:14px; }}
  button.ctrl {{ background:var(--card); color:var(--txt); border:1px solid var(--line); border-radius:14px; padding:14px 10px; font-size:14px; font-weight:600; cursor:pointer; }}
  button.ctrl.active {{ border-color:var(--cyan); background:#0c2b3d; color:#67e8f9; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:16px; padding:14px; margin-bottom:14px; }}
  video {{ width:100%; max-height:220px; border-radius:12px; background:#000; display:none; object-fit:cover; }}
  .row {{ display:flex; gap:8px; margin-top:8px; }}
  input[type=text] {{ flex:1; background:#09101d; color:#fff; border:1px solid var(--line); border-radius:10px; padding:11px 12px; font-size:14px; }}
  .send {{ background:var(--cyan); color:#04131d; border:none; border-radius:10px; padding:0 16px; font-weight:700; }}
  .sub {{ color:var(--sub); font-size:12px; line-height:1.45; }}
</style>
</head>
<body>
  <div class="hdr">
    <div><span class="dot"></span><strong>Sonu AI Agent</strong><div class="sub">Paired to {safe_host}</div></div>
    <div id="routeBadge" class="sub">🎧 Auto Audio</div>
  </div>
  {apk_banner}
  <div class="grid">
    <button id="btnMic" class="ctrl" onclick="toggleMic()">🎙️ Phone / Headset Mic</button>
    <button id="btnSpk" class="ctrl" onclick="toggleSpeaker()">🔊 Phone / Headset Audio</button>
    <button id="btnCamBack" class="ctrl" onclick="startCam('environment')">📷 Back Camera</button>
    <button id="btnCamFront" class="ctrl" onclick="startCam('user')">🤳 Front Camera</button>
  </div>
  <div class="card">
    <video id="camPreview" autoplay playsinline muted></video>
    <canvas id="camCanvas" width="640" height="480" style="display:none"></canvas>
    <div id="statusTxt" class="sub">✅ Connected to Sonu AI Agent! Wired headphones & Bluetooth headsets connected to your phone work automatically.</div>
    <div class="row">
      <input id="chatInp" type="text" placeholder="Type a message to Sonu AI Agent...">
      <button class="send" onclick="sendChat()">Send</button>
    </div>
  </div>
<script>
const TOKEN = {safe_tok_js};
const SECRET_HEX = {safe_secret_js};
const DEV_ID = localStorage.getItem("sonu_dev_id") || ("web-" + Math.random().toString(36).slice(2, 10));
localStorage.setItem("sonu_dev_id", DEV_ID);
let micStream = null, micCtx = null, micRequested = false, micRequestGeneration = 0;
let camStream = null, camTimer = null, spkActive = false, spkCtx = null;
let speakerGeneration = 0, speakerAbortController = null;
let replyAudioOptOut = localStorage.getItem("sonu_reply_audio_opt_out") === "true";
let replyAudioAutoEnabled = false;
const speakerSources = new Set();
let audioStateSeq = Number(localStorage.getItem("sonu_audio_state_seq") || "0");
if (!Number.isSafeInteger(audioStateSeq) || audioStateSeq < 0) audioStateSeq = 0;
function bumpAudioStateSeq() {{
  audioStateSeq = Math.min(Number.MAX_SAFE_INTEGER, audioStateSeq + 1);
  localStorage.setItem("sonu_audio_state_seq", String(audioStateSeq));
}}
// A reloaded portal starts with both streams OFF; publish a newer OFF epoch so
// late telemetry from the previous page cannot resurrect either stream.
bumpAudioStateSeq();

async function requestAuthHeaders(path) {{
  if (!SECRET_HEX || !window.crypto || !crypto.subtle) return {{}};
  try {{
    const ts = String(Math.floor(Date.now() / 1000));
    const nonceBytes = crypto.getRandomValues(new Uint8Array(12));
    const nonce = Array.from(nonceBytes).map(b => b.toString(16).padStart(2, "0")).join("");
    const rawKey = new Uint8Array(SECRET_HEX.match(/.{{2}}/g).map(x => parseInt(x, 16)));
    const hmacKey = await crypto.subtle.importKey("raw", rawKey, {{name:"HMAC", hash:"SHA-256"}}, false, ["sign"]);
    const msg = new TextEncoder().encode(ts + ":" + nonce + ":" + path);
    const signature = await crypto.subtle.sign("HMAC", hmacKey, msg);
    const sig = Array.from(new Uint8Array(signature)).map(b => b.toString(16).padStart(2, "0")).join("");
    return {{"X-Sonu-Ts":ts, "X-Sonu-Nonce":nonce, "X-Sonu-Sig":sig}};
  }} catch (e) {{ return {{}}; }}
}}

async function apiPost(path, body) {{
  const auth = await requestAuthHeaders(path);
  return fetch(path + "?t=" + encodeURIComponent(TOKEN), {{
    method: "POST",
    headers: Object.assign({{"Content-Type": "application/json", "X-Sonu-Token": TOKEN}}, auth),
    body: JSON.stringify(Object.assign({{device_id: DEV_ID}}, body))
  }}).then(r => r.json()).catch(() => ({{}}));
}}

async function detectAudioRoute() {{
  try {{
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return "speaker";
    const devs = await navigator.mediaDevices.enumerateDevices();
    const lbls = devs.map(d => (d.label || "").toLowerCase()).join(" ");
    if (lbls.includes("bluetooth") || lbls.includes("airpods") || lbls.includes("buds") || lbls.includes("tws")) {{
      document.getElementById("routeBadge").textContent = "🎧 Bluetooth Earbuds";
      return "bluetooth_headset";
    }}
    if (lbls.includes("headset") || lbls.includes("wired") || lbls.includes("headphone")) {{
      document.getElementById("routeBadge").textContent = "🎧 Wired Headset";
      return "wired_headset";
    }}
  }} catch (e) {{}}
  return "phone_speaker";
}}

async function pairNow() {{
  const route = await detectAudioRoute();
  let batPct = 100, charging = false;
  try {{
    if (navigator.getBattery) {{
      const b = await navigator.getBattery();
      batPct = Math.round((b.level || 1) * 100);
      charging = !!b.charging;
    }}
  }} catch (e) {{}}
  await apiPost("/api/mobile/pair", {{
    device_name: navigator.platform || "Mobile Companion",
    model: (navigator.userAgent.match(/\\(([^)]+)\\)/) || [,"Mobile Web"])[1].slice(0, 48),
    mode: "web_portal",
    battery_pct: batPct,
    charging: charging,
    audio_route: route,
    mic_streaming: micRequested,
    speaker_streaming: spkActive,
    audio_state_seq: audioStateSeq
  }});
}}
pairNow();
setInterval(pairNow, 4000);
if (navigator.mediaDevices) navigator.mediaDevices.ondevicechange = pairNow;

async function startCam(facing) {{
  if (camStream) {{ camStream.getTracks().forEach(t => t.stop()); camStream = null; clearInterval(camTimer); }}
  const vid = document.getElementById("camPreview");
  try {{
    camStream = await navigator.mediaDevices.getUserMedia({{video: {{facingMode: facing, width: 640, height: 480}}, audio: false}});
    vid.srcObject = camStream; vid.style.display = "block";
    document.getElementById("btnCamBack").classList.toggle("active", facing === "environment");
    document.getElementById("btnCamFront").classList.toggle("active", facing === "user");
    const cv = document.getElementById("camCanvas"), ctx = cv.getContext("2d");
    camTimer = setInterval(() => {{
      if (!vid.videoWidth) return;
      cv.width = 640; cv.height = Math.round(640 * vid.videoHeight / vid.videoWidth);
      ctx.drawImage(vid, 0, 0, cv.width, cv.height);
      const b64 = cv.toDataURL("image/jpeg", 0.68).split(",")[1];
      apiPost("/api/mobile/frame", {{source: facing === "user" ? "camera_front" : "camera_back", jpeg_b64: b64, width: cv.width, height: cv.height}});
    }}, 850);
  }} catch (e) {{ document.getElementById("statusTxt").textContent = "Camera note: " + e.message; }}
}}

function stopMicTracks() {{
  if (micStream) {{ micStream.getTracks().forEach(t => t.stop()); micStream = null; }}
  if (micCtx) {{ try {{ micCtx.close(); }} catch (e) {{}} micCtx = null; }}
}}

async function toggleMic() {{
  const btn = document.getElementById("btnMic");
  if (micRequested) {{
    micRequestGeneration++;
    micRequested = false;
    bumpAudioStateSeq();
    stopMicTracks();
    btn.classList.remove("active");
    void pairNow();
    return;
  }}
  const generation = ++micRequestGeneration;
  micRequested = true;
  bumpAudioStateSeq();
  btn.classList.add("active");
  // A mic-started conversation should return Sonu's voice to this phone by
  // default; a deliberate speaker-button OFF is remembered and respected.
  if (!replyAudioOptOut && !spkActive) {{
    replyAudioAutoEnabled = true;
    void toggleSpeaker(false);
  }}
  void pairNow();
  try {{
    const stream = await navigator.mediaDevices.getUserMedia({{audio: {{echoCancellation:true, noiseSuppression:true, autoGainControl:true}}}});
    if (generation !== micRequestGeneration || !micRequested) {{
      stream.getTracks().forEach(t => t.stop());
      return;
    }}
    micStream = stream;
    replyAudioAutoEnabled = false;
    micCtx = new (window.AudioContext || window.webkitAudioContext)({{sampleRate: 16000}});
    const src = micCtx.createMediaStreamSource(micStream);
    const proc = micCtx.createScriptProcessor(4096, 1, 1);
    proc.onaudioprocess = (ev) => {{
      if (!micRequested || generation !== micRequestGeneration) return;
      const f32 = ev.inputBuffer.getChannelData(0);
      const i16 = new Int16Array(f32.length);
      for (let i = 0; i < f32.length; i++) i16[i] = Math.max(-32768, Math.min(32767, f32[i] * 32767));
      const u8 = new Uint8Array(i16.buffer);
      let bin = ""; for (let i = 0; i < u8.length; i++) bin += String.fromCharCode(u8[i]);
      apiPost("/api/mobile/mic_pcm", {{pcm_b64: btoa(bin), sample_rate: 16000}});
    }};
    src.connect(proc); proc.connect(micCtx.destination);
  }} catch (e) {{
    if (generation === micRequestGeneration) {{
      micRequested = false;
      bumpAudioStateSeq();
      stopMicTracks();
      btn.classList.remove("active");
      if (replyAudioAutoEnabled && !replyAudioOptOut && spkActive) {{
        replyAudioAutoEnabled = false;
        void toggleSpeaker(false);
      }}
      void pairNow();
      document.getElementById("statusTxt").textContent = "Mic note: " + e.message;
    }}
  }}
}}

async function toggleSpeaker(fromUser = true) {{
  spkActive = !spkActive;
  if (fromUser) {{
    replyAudioOptOut = !spkActive;
    localStorage.setItem("sonu_reply_audio_opt_out", String(replyAudioOptOut));
    replyAudioAutoEnabled = false;
  }}
  const generation = ++speakerGeneration;
  if (speakerAbortController) {{ speakerAbortController.abort(); speakerAbortController = null; }}
  if (!spkActive) {{
    for (const source of speakerSources) {{ try {{ source.stop(); }} catch (e) {{}} }}
    speakerSources.clear();
    bumpAudioStateSeq();
  }} else {{
    bumpAudioStateSeq();
    if (!spkCtx) spkCtx = new (window.AudioContext || window.webkitAudioContext)({{sampleRate: 24000}});
  }}
  document.getElementById("btnSpk").classList.toggle("active", spkActive);
  if (fromUser) void pairNow();
  while (spkActive && generation === speakerGeneration) {{
    const controller = new AbortController();
    speakerAbortController = controller;
    try {{
      const r = await fetch("/api/mobile/speaker_pcm?t=" + encodeURIComponent(TOKEN) + "&device_id=" + DEV_ID, {{signal: controller.signal}});
      const j = await r.json();
      if (!spkActive || generation !== speakerGeneration) break;
      if (j.pcm_b64 && spkCtx) {{
        const bin = atob(j.pcm_b64);
        const u8 = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
        const i16 = new Int16Array(u8.buffer);
        const buf = spkCtx.createBuffer(1, i16.length, j.sample_rate || 24000);
        const ch = buf.getChannelData(0);
        for (let i = 0; i < i16.length; i++) ch[i] = i16[i] / 32768.0;
        const src = spkCtx.createBufferSource();
        speakerSources.add(src);
        src.onended = () => speakerSources.delete(src);
        src.buffer = buf; src.connect(spkCtx.destination); src.start();
      }} else {{
        await new Promise(res => setTimeout(res, 140));
      }}
    }} catch (e) {{
      if (!spkActive || generation !== speakerGeneration) break;
      await new Promise(res => setTimeout(res, 400));
    }} finally {{
      if (speakerAbortController === controller) speakerAbortController = null;
    }}
  }}
}}

window.addEventListener("pagehide", () => {{
  micRequestGeneration++;
  micRequested = false;
  stopMicTracks();
  spkActive = false;
  speakerGeneration++;
  if (speakerAbortController) speakerAbortController.abort();
  for (const source of speakerSources) {{ try {{ source.stop(); }} catch (e) {{}} }}
  speakerSources.clear();
  bumpAudioStateSeq();
  // Best-effort final OFF telemetry, in addition to the persistent OFF epoch.
  try {{
    fetch(TOKEN ? "/api/mobile/pair?t=" + encodeURIComponent(TOKEN) : "/api/mobile/pair", {{
      method: "POST", keepalive: true, headers: {{"Content-Type": "application/json"}},
      body: JSON.stringify({{device_id: DEV_ID, mic_streaming: false, speaker_streaming: false, audio_state_seq: audioStateSeq}})
    }});
  }} catch (e) {{}}
}});

async function sendChat() {{
  const el = document.getElementById("chatInp");
  const txt = (el.value || "").trim();
  if (!txt) return;
  el.value = "";
  await apiPost("/api/mobile/chat", {{text: txt}});
  document.getElementById("statusTxt").textContent = "📨 Sent to Sonu AI: " + txt;
}}
</script>
</body>
</html>"""


class SonuMobileBridge:
    """Thread-safe Laptop <-> Mobile Companion server, pairing manager, audio router,
    live vision receiver, and Android Accessibility/Control dispatcher."""

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self._cfg_path = config_path or _config_file_path()
        self._lock = threading.RLock()
        self._server: Optional[ThreadingHTTPServer] = None
        self._server_thread: Optional[threading.Thread] = None
        self._bound_port: int = DEFAULT_MOBILE_PORT

        self._cfg = self._load_config()
        self._devices: dict[str, dict[str, Any]] = {}
        for d in (self._cfg.get("paired_devices") or []):
            if isinstance(d, dict) and d.get("device_id"):
                rec_d = dict(d)
                rec_d["last_seen_ts"] = 0.0
                self._devices[str(d["device_id"])] = rec_d
        self._ws_senders: list[Callable[[dict[str, Any]], bool]] = []

        # Live Vision state (screen / front cam / back cam)
        self._latest_frame_jpeg: Optional[bytes] = None
        self._latest_frame_meta: dict[str, Any] = {}
        # Keep only the newest frame for each source/device pair so a pinned
        # source cannot accidentally receive the last frame from another feed.
        self._frame_slots: collections.OrderedDict[
            tuple[str, str], tuple[bytes, dict[str, Any]]
        ] = collections.OrderedDict()
        # Short-lived, exact-source grants opened only while an explicit one-shot
        # request waits for a fresh paired-phone frame. Keyed by bound device +
        # source; never persisted and never used by background status/collection.
        self._request_visual_frames: dict[tuple[str, str], float] = {}
        self._rolling_frame_path = get_cache_dir("mobile", create=True) / "latest_vision.jpg"

        # Command queue & completion results (`cmd_id -> result dict`)
        self._cmd_queues: dict[str, collections.deque[dict[str, Any]]] = {}
        self._cmd_events: dict[str, threading.Event] = {}
        self._cmd_results: dict[str, dict[str, Any]] = {}

        # Audio callbacks & speaker ring buffer (24kHz mono PCM16)
        self._mic_pcm_cb: Optional[Callable[[bytes, int], None]] = None
        self._chat_text_cb: Optional[Callable[[str, str], None]] = None
        self._status_change_cb: Optional[Callable[[dict[str, Any]], None]] = None
        self._barge_in_cb: Optional[Callable[[], None]] = None
        self._mobile_spk_phys_until_ts: float = 0.0
        self._captures_dir = get_vision_capture_dir(create=True)
        self._speaker_queues: dict[str, collections.deque[bytes]] = {}
        self._spk_cond = threading.Condition(self._lock)
        self._spk_clear_seq: int = 0

        # Replay-protection nonce cache (`nonce -> ts`) for public network (4G/Public Wi-Fi) safety
        self._seen_nonces: collections.OrderedDict[str, float] = collections.OrderedDict()

        # Hybrid Edge Manager (Tier-1 LAN + Tier-2 STUN P2P + Tier-3 Free Cloud WSS + Encrypted Dead-Drop)
        self._edge = HybridEdgeManager(
            pair_id=str(self._cfg.get("pair_id") or ""),
            secret_hex=str(self._cfg.get("secret_hex") or ""),
            on_update=self._on_edge_snapshot_updated,
            is_client_active_fn=lambda: self.has_connected_mobile(max_idle_sec=55.0),
        )
        if self._cfg.get("custom_wan_url"):
            self._edge.set_custom_wan_url(str(self._cfg["custom_wan_url"]), sync_network=False)

    def _on_edge_snapshot_updated(self, snap: dict[str, Any]) -> None:
        self._broadcast_ws_json({
            "type": "endpoint_update",
            "lan_url": snap.get("lan_url", ""),
            "lan_urls": snap.get("lan_urls", []),
            "wan_url": snap.get("wan_url", ""),
            "public_wss_url": snap.get("wan_url", ""),
            "rdv_topic": snap.get("rdv_topic", ""),
        })
        self._emit_status()

    def _broadcast_ws_json(self, obj: dict[str, Any]) -> None:
        with self._lock:
            senders = list(self._ws_senders)
        for fn in senders:
            try:
                fn(obj)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Configuration & Pairing Token Management
    # ------------------------------------------------------------------
    _PLACEHOLDER_DEVICE_IDS = {"", "default", "mob_ws", "mobile", "unknown"}

    def _load_config(self) -> dict[str, Any]:
        default_cfg: dict[str, Any] = {
            "enabled": True,
            "anywhere_internet_mode": False,
            "anywhere_internet_mode_user_opt_in": False,
            "custom_wan_url": "",
            "port": DEFAULT_MOBILE_PORT,
            "pair_id": "sp_" + secrets.token_hex(8),
            "secret_hex": secrets.token_hex(32),
            "pair_token": "SonuPair_" + secrets.token_urlsafe(18),
            "bound_device_id": "",
            "bound_device_name": "",
            "audio_output_mode": "mobile_when_streaming",  # mobile_when_streaming | both | laptop_only
            "paired_devices": [],
        }
        try:
            from core.security import keyring as _kr
            raw = _kr.load_json(self._cfg_path)
            if isinstance(raw, dict):
                default_cfg.update(raw)
                # Pre-v2.7.6 defaults enabled WAN exposure for new installs, so
                # a persisted legacy True is not evidence of user consent.
                # Require an explicit opt-in marker set by the Internet Mode UI.
                internet_opt_in = raw.get("anywhere_internet_mode_user_opt_in") is True
                default_cfg["anywhere_internet_mode_user_opt_in"] = internet_opt_in
                default_cfg["anywhere_internet_mode"] = bool(
                    internet_opt_in and raw.get("anywhere_internet_mode", False)
                )
        except Exception:
            # Never bypass the keyring with a plaintext read/write fallback.
            # A fresh in-memory pairing config is safer than exposing secrets.
            pass
        pair_token = str(default_cfg.get("pair_token") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,256}", pair_token):
            # Discard malformed legacy tokens instead of embedding them in HTML/JS.
            default_cfg["pair_token"] = "SonuPair_" + secrets.token_urlsafe(24)
            default_cfg["bound_device_id"] = ""
            default_cfg["bound_device_name"] = ""
            default_cfg["paired_devices"] = []
        if not str(default_cfg.get("pair_id") or "").strip():
            default_cfg["pair_id"] = "sp_" + secrets.token_hex(8)
        secret_hex = str(default_cfg.get("secret_hex") or "").strip()
        if not re.fullmatch(r"[A-Fa-f0-9]{64}", secret_hex):
            default_cfg["secret_hex"] = secrets.token_hex(32)
            default_cfg["bound_device_id"] = ""
            default_cfg["bound_device_name"] = ""
            default_cfg["paired_devices"] = []
        # Migrate existing single paired phone to strict 1-to-1 permanent device bond
        if not str(default_cfg.get("bound_device_id") or "").strip():
            for pd in (default_cfg.get("paired_devices") or []):
                if isinstance(pd, dict):
                    cand_id = str(pd.get("device_id") or "").strip()
                    if cand_id and cand_id not in self._PLACEHOLDER_DEVICE_IDS:
                        default_cfg["bound_device_id"] = cand_id
                        default_cfg["bound_device_name"] = str(pd.get("device_name") or "Bound Android Phone")[:64]
                        break
        self._save_config(default_cfg)
        return default_cfg

    def _save_config(self, cfg: Optional[dict[str, Any]] = None) -> None:
        try:
            target = cfg if cfg is not None else self._cfg
            self._cfg_path.parent.mkdir(parents=True, exist_ok=True)
            from core.security import keyring as _kr
            _kr.save_json(self._cfg_path, target)
        except Exception:
            # Keep pairing secrets out of plaintext if secure storage fails.
            pass

    @property
    def pair_token(self) -> str:
        with self._lock:
            return str(self._cfg.get("pair_token") or "")

    @property
    def pair_id(self) -> str:
        with self._lock:
            return str(self._cfg.get("pair_id") or "")

    @property
    def secret_hex(self) -> str:
        with self._lock:
            return str(self._cfg.get("secret_hex") or "")

    @property
    def edge_manager(self) -> HybridEdgeManager:
        return self._edge

    def regenerate_pair_token(self) -> str:
        """Issue a fresh 256-bit QR pairing token + Dead-Drop secret & clear 1-to-1 device lock."""
        with self._lock:
            new_tok = "SonuPair_" + secrets.token_urlsafe(18)
            new_pid = "sp_" + secrets.token_hex(8)
            new_sk = secrets.token_hex(32)
            self._cfg["pair_token"] = new_tok
            self._cfg["pair_id"] = new_pid
            self._cfg["secret_hex"] = new_sk
            self._cfg["bound_device_id"] = ""
            self._cfg["bound_device_name"] = ""
            self._devices.clear()
            self._cfg["paired_devices"] = []
            self._save_config()
        self._edge.update_credentials(new_pid, new_sk)
        return new_tok

    def get_bound_device_id(self) -> str:
        with self._lock:
            return str(self._cfg.get("bound_device_id") or "").strip()

    def get_bound_device_name(self) -> str:
        with self._lock:
            return str(self._cfg.get("bound_device_name") or "").strip()

    def is_device_allowed(self, device_id: str) -> bool:
        """Enforce strict 1-to-1 Single-Device Exclusive Lock (`v2.5.4`):
        Once the first real phone pairs, NO second/other device_id can ever connect
        until explicitly unbound by the user."""
        cand = str(device_id or "").strip()
        with self._lock:
            bound = str(self._cfg.get("bound_device_id") or "").strip()
        if not bound:
            return True
        if cand in self._PLACEHOLDER_DEVICE_IDS:
            return True
        return secrets.compare_digest(cand, bound)

    def verify_request_security(
        self,
        token: str,
        headers: Any = None,
        path: str = "",
        require_hmac: bool = False,
    ) -> bool:
        """Verify token on LAN and HMAC-SHA256 + nonce on remote/proxied requests."""
        if not self.verify_token(token):
            return False
        if headers is None:
            return not require_hmac
        sig = (headers.get("X-Sonu-Sig") or "").strip()
        ts_s = (headers.get("X-Sonu-Ts") or "").strip()
        nonce = (headers.get("X-Sonu-Nonce") or "").strip()
        forwarded = bool(
            (headers.get("CF-Connecting-IP") or "").strip()
            or (headers.get("X-Forwarded-For") or "").strip()
        )
        if not sig and not ts_s and not nonce:
            return not (forwarded or require_hmac)  # Token-only requests are LAN-only.
        if not sig or not ts_s or not nonce:
            return False
        try:
            ts_val = float(ts_s)
            # Allow up to 24h PC/Phone CMOS clock skew while enforcing strict HMAC-SHA256 + 1024-nonce replay protection
            if abs(time.time() - ts_val) > 86400.0:
                return False
            expected = compute_request_hmac(self.secret_hex, ts_s, nonce, path)
            if not secrets.compare_digest(sig.lower(), expected.lower()):
                return False
            with self._lock:
                if nonce in self._seen_nonces:
                    return False
                self._seen_nonces[nonce] = ts_val
                while len(self._seen_nonces) > 1024:
                    self._seen_nonces.popitem(last=False)
            return True
        except Exception:
            return False

    def unpair_device(self, device_id: str = "") -> int:
        with self._lock:
            if not device_id:
                n = len(self._devices)
                self._devices.clear()
                self._cfg["bound_device_id"] = ""
                self._cfg["bound_device_name"] = ""
            else:
                n = 1 if self._devices.pop(device_id, None) else 0
                if str(self._cfg.get("bound_device_id") or "") == device_id:
                    self._cfg["bound_device_id"] = ""
                    self._cfg["bound_device_name"] = ""
            self._cfg["paired_devices"] = list(self._devices.values())
            self._save_config()
        self._emit_status()
        return n

    def verify_token(self, token: str) -> bool:
        t = (token or "").strip()
        if not t:
            return False
        with self._lock:
            expected = str(self._cfg.get("pair_token") or "")
        return secrets.compare_digest(t, expected)

    # ------------------------------------------------------------------
    # Server Lifecycle & QR Pairing Payload
    # ------------------------------------------------------------------
    def start(self, preferred_port: Optional[int] = None) -> int:
        with self._lock:
            if self._server is not None and self._server_thread and self._server_thread.is_alive():
                return self._bound_port

            base_port = int(preferred_port or self._cfg.get("port") or DEFAULT_MOBILE_PORT)
            bridge_ref = self

            class _Handler(BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"

                def log_message(self, format: str, *args: Any) -> None:
                    return  # Quiet high-frequency frame/audio polling

                def _send_json(self, obj: dict[str, Any], code: int = 200) -> None:
                    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    self.wfile.write(raw)

                def _extract_token(self, parsed_q: dict[str, list[str]]) -> str:
                    hdr = (self.headers.get("X-Sonu-Token") or "").strip()
                    if hdr:
                        return hdr
                    auth = (self.headers.get("Authorization") or "").strip()
                    if auth.lower().startswith("bearer "):
                        return auth[7:].strip()
                    return (parsed_q.get("t") or [""])[0].strip()

                def _read_json_body(self) -> dict[str, Any]:
                    length = int(self.headers.get("Content-Length") or "0")
                    if length <= 0 or length > 35 * 1024 * 1024:
                        return {}
                    data = self.rfile.read(length)
                    try:
                        parsed = json.loads(data.decode("utf-8"))
                        return parsed if isinstance(parsed, dict) else {}
                    except Exception:
                        return {}

                def do_OPTIONS(self) -> None:
                    self.send_response(204)
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header(
                        "Access-Control-Allow-Headers",
                        "Content-Type, X-Sonu-Token, X-Sonu-Device, X-Sonu-Sig, X-Sonu-Ts, X-Sonu-Nonce, Authorization",
                    )
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                    self.send_header("Content-Length", "0")
                    self.end_headers()

                def do_GET(self) -> None:
                    parsed = urllib.parse.urlparse(self.path)
                    q = urllib.parse.parse_qs(parsed.query)
                    tok = self._extract_token(q)
                    # The scanned pairing URL is a one-time bootstrap carrying both QR credentials.
                    # The web page signs subsequent proxied API requests with HMAC.
                    bootstrap_secret = (q.get("sk") or [""])[0].strip()
                    is_pairing_bootstrap = (
                        parsed.path in ("/", "/pair", "/companion")
                        and bridge_ref.verify_token(tok)
                        and bool(bootstrap_secret)
                        and secrets.compare_digest(bootstrap_secret, bridge_ref.secret_hex)
                    )

                    if parsed.path == "/api/mobile/ping":
                        self._send_json({
                            "ok": True,
                            "service": "sonu_mobile_bridge",
                            "app_name": "SONU AI",
                            "version": APP_VERSION,
                            "architecture": "sonulink_v5_permanent_bond",
                            "host": socket.gethostname(),
                            "pair_id": bridge_ref.pair_id,
                            "device_locked": bool(bridge_ref.get_bound_device_id()),
                            "apk_available": find_bundled_companion_apk() is not None,
                        })
                        return

                    if not is_pairing_bootstrap and not bridge_ref.verify_request_security(
                        tok, self.headers, parsed.path,
                        require_hmac=_request_requires_hmac(self.headers, self.client_address[0]),
                    ):
                        self._send_json({"ok": False, "error": "Invalid or expired QR pairing token."}, code=401)
                        return

                    req_dev_id = (
                        (q.get("device_id") or [""])[0].strip()
                        or (self.headers.get("X-Sonu-Device") or "").strip()
                    )
                    if req_dev_id and not bridge_ref.is_device_allowed(req_dev_id):
                        self._send_json(
                            {
                                "ok": False,
                                "error": "device_locked",
                                "bound_device_name": bridge_ref.get_bound_device_name(),
                                "detail": (
                                    f"SONU AI is permanently locked to '{bridge_ref.get_bound_device_name() or 'Bound Phone'}'. "
                                    "No second device can connect while bound."
                                ),
                            },
                            code=403,
                        )
                        return

                    if parsed.path == "/ws/mobile":
                        sec_ws_key = (self.headers.get("Sec-WebSocket-Key") or "").strip()
                        if sec_ws_key:
                            dev_id = req_dev_id or "mob_ws"
                            bridge_ref._handle_websocket_session(self, sec_ws_key, dev_id)
                            return
                        self._send_json({"ok": False, "error": "WebSocket Upgrade required."}, code=426)
                        return

                    if parsed.path == "/api/mobile/edge_info":
                        self._send_json({"ok": True, **bridge_ref._edge.get_snapshot(bridge_ref._bound_port)})
                        return

                    if parsed.path in ("/", "/pair", "/companion"):
                        bound_id = bridge_ref.get_bound_device_id()
                        if bound_id and req_dev_id != bound_id:
                            locked_html = (
                                "<!doctype html><html><head><meta charset='utf-8'>"
                                "<meta name='viewport' content='width=device-width,initial-scale=1'>"
                                "<title>SONU AI — Device Locked</title>"
                                "<style>body{background:#0D0914;color:#F8FAFC;font-family:system-ui,sans-serif;"
                                "display:flex;align-items:center;justify-content:center;min-height:92vh;margin:0;padding:20px}"
                                ".card{max-width:420px;background:#1A1225;border:1px solid #EC4899;border-radius:18px;padding:24px;text-align:center}"
                                "h2{margin:0 0 10px;color:#F472B6}p{color:#CBD5E1;line-height:1.5;font-size:14px}</style></head>"
                                "<body><div class='card'><h2>🔒 SONU AI — 1-to-1 Device Lock Active</h2>"
                                f"<p>This desktop is permanently paired with <b>{bridge_ref.get_bound_device_name() or 'Bound Phone'}</b>.</p>"
                                "<p>No second device can connect unless you explicitly click <b>Unbind Device</b> in SONU AI Desktop Settings.</p>"
                                "</div></body></html>"
                            ).encode("utf-8")
                            self.send_response(403)
                            self.send_header("Content-Type", "text/html; charset=utf-8")
                            self.send_header("Content-Length", str(len(locked_html)))
                            self.end_headers()
                            self.wfile.write(locked_html)
                            return
                        apk_p = find_bundled_companion_apk()
                        html_doc = _build_web_companion_html(
                            pair_token=tok,
                            laptop_name=socket.gethostname(),
                            has_apk=apk_p is not None,
                            secret_hex=bridge_ref.secret_hex,
                        ).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(html_doc)))
                        self.end_headers()
                        self.wfile.write(html_doc)
                        return

                    if parsed.path == "/download/SonuMobile-Companion.apk":
                        apk_p = find_bundled_companion_apk()
                        if apk_p is None or not apk_p.is_file():
                            self._send_json({"ok": False, "error": "Companion APK file not found."}, code=404)
                            return
                        apk_bytes = apk_p.read_bytes()
                        self.send_response(200)
                        self.send_header("Content-Type", "application/vnd.android.package-archive")
                        self.send_header("Content-Disposition", 'attachment; filename="SonuMobile-Companion.apk"')
                        self.send_header("Content-Length", str(len(apk_bytes)))
                        self.end_headers()
                        self.wfile.write(apk_bytes)
                        return

                    if parsed.path == "/api/mobile/next_cmd":
                        dev_id = (q.get("device_id") or ["default"])[0]
                        bridge_ref._touch_device(dev_id)
                        cmd = bridge_ref._pop_command_for_device(dev_id)
                        self._send_json({"ok": True, "command": cmd})
                        return

                    if parsed.path == "/api/mobile/speaker_pcm":
                        dev_id = (q.get("device_id") or ["default"])[0]
                        try:
                            wait_ms = max(0, min(900, int((q.get("wait_ms") or ["0"])[0])))
                        except Exception:
                            wait_ms = 0
                        try:
                            max_bytes = max(4096, min(96000, int((q.get("max_bytes") or ["48000"])[0])))
                        except Exception:
                            max_bytes = 48000
                        bridge_ref._touch_device(dev_id)
                        chunk, clear_seq, has_more = bridge_ref._pop_speaker_pcm_ex(
                            dev_id, wait_ms=wait_ms, max_bytes=max_bytes
                        )
                        if chunk:
                            self._send_json({
                                "ok": True,
                                "pcm_b64": base64.b64encode(chunk).decode("ascii"),
                                "sample_rate": 24000,
                                "clear_seq": clear_seq,
                                "has_more": has_more,
                            })
                        else:
                            self._send_json({
                                "ok": True,
                                "pcm_b64": "",
                                "sample_rate": 24000,
                                "clear_seq": clear_seq,
                                "has_more": False,
                            })
                        return

                    if parsed.path == "/api/mobile/status":
                        self._send_json({"ok": True, **bridge_ref.get_status_snapshot()})
                        return

                    if parsed.path == "/api/mobile/capabilities":
                        self._send_json({"ok": True, **bridge_ref.get_sonulink_capabilities()})
                        return

                    if parsed.path == "/api/mobile/clipboard":
                        self._send_json({"ok": True, "text": bridge_ref._read_pc_clipboard()})
                        return

                    if parsed.path == "/api/mobile/pc_screen_frame":
                        bridge_ref._touch_device(req_dev_id)
                        try:
                            screen_width = int((q.get("w") or ["960"])[0])
                        except (TypeError, ValueError, OverflowError):
                            screen_width = 960
                        try:
                            screen_quality = int((q.get("q") or ["68"])[0])
                        except (TypeError, ValueError, OverflowError):
                            screen_quality = 68
                        if not _privacy_enabled("screen"):
                            # Keep the consent boundary visible to the paired
                            # client instead of disguising it as a stuck stream.
                            bridge_ref.capture_pc_screen_jpeg(
                                max_width=screen_width,
                                quality=screen_quality,
                            )  # clears any cached frame while consent is OFF
                            self._send_json({
                                "ok": False,
                                "error": "screen_consent_required",
                                "message": "Enable live screen capture in Sonu AI Privacy settings.",
                            }, code=403)
                            return
                        jpg_bytes = bridge_ref.capture_pc_screen_jpeg(
                            max_width=screen_width,
                            quality=screen_quality,
                        )
                        if not jpg_bytes:
                            self._send_json({
                                "ok": False,
                                "error": "screen_capture_unavailable",
                                "message": "No desktop frame is currently available.",
                            }, code=503)
                            return
                        if (q.get("fmt") or [""])[0].strip().lower() == "json":
                            self._send_json({
                                "ok": True,
                                "jpeg_b64": base64.b64encode(jpg_bytes).decode("ascii"),
                                "size": len(jpg_bytes),
                                "ts": time.time(),
                            })
                            return
                        self.send_response(200)
                        self.send_header("Content-Type", "image/jpeg")
                        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                        self.send_header("Pragma", "no-cache")
                        self.send_header("Content-Length", str(len(jpg_bytes)))
                        self.end_headers()
                        self.wfile.write(jpg_bytes)
                        return

                    if parsed.path == "/api/mobile/adb_status":
                        from core.mobile.adb_controller import get_adb_controller
                        client_ip = str(self.client_address[0] or "")
                        lan_hint = client_ip if client_ip.startswith(("192.168.", "10.", "172.")) else ""
                        self._send_json({"ok": True, **get_adb_controller().get_status(phone_ip=lan_hint)})
                        return

                    self._send_json({"ok": False, "error": "Unknown endpoint"}, code=404)

                def do_POST(self) -> None:
                    parsed = urllib.parse.urlparse(self.path)
                    q = urllib.parse.parse_qs(parsed.query)
                    tok = self._extract_token(q)
                    body = self._read_json_body()
                    if not tok:
                        tok = str(body.get("token") or "").strip()

                    if not bridge_ref.verify_request_security(
                        tok, self.headers, parsed.path,
                        require_hmac=_request_requires_hmac(self.headers, self.client_address[0]),
                    ):
                        self._send_json({"ok": False, "error": "Invalid or expired QR pairing token."}, code=401)
                        return

                    post_dev_id = (
                        str(body.get("device_id") or "").strip()
                        or (self.headers.get("X-Sonu-Device") or "").strip()
                    )
                    if post_dev_id and not bridge_ref.is_device_allowed(post_dev_id):
                        self._send_json(
                            {
                                "ok": False,
                                "error": "device_locked",
                                "bound_device_name": bridge_ref.get_bound_device_name(),
                                "detail": (
                                    f"SONU AI is permanently locked to '{bridge_ref.get_bound_device_name() or 'Bound Phone'}'. "
                                    "No second device can connect while bound."
                                ),
                            },
                            code=403,
                        )
                        return

                    if parsed.path == "/api/mobile/unbind":
                        bridge_ref.unpair_device()
                        self._send_json({"ok": True, "unbound": True})
                        return

                    if parsed.path in ("/api/mobile/pair", "/api/mobile/telemetry"):
                        # Detect whether request came via Cloud Edge Tunnel (`CF-Connecting-IP` / `X-Forwarded-For`) or Direct LAN!
                        fwd_ip = (self.headers.get("CF-Connecting-IP") or self.headers.get("X-Forwarded-For") or "").strip()
                        if fwd_ip and not body.get("route_tier"):
                            body["route_tier"] = "CLOUD_WSS"
                        elif not body.get("route_tier"):
                            body["route_tier"] = "LAN"
                        try:
                            dev = bridge_ref.register_or_update_device(body)
                        except PermissionError:
                            self._send_json(
                                {
                                    "ok": False,
                                    "error": "device_locked",
                                    "bound_device_name": bridge_ref.get_bound_device_name(),
                                },
                                code=403,
                            )
                            return
                        edge_snap = bridge_ref._edge.get_snapshot(bridge_ref._bound_port)
                        sup_badge, sup_tasks = bridge_ref._get_supervisor_summary()
                        self._send_json({
                            "ok": True,
                            "device": dev,
                            "app_name": "SONU AI",
                            "laptop_name": socket.gethostname(),
                            "version": APP_VERSION,
                            "bound_device_id": bridge_ref.get_bound_device_id(),
                            "bound_device_name": bridge_ref.get_bound_device_name(),
                            "lan_url": edge_snap.get("lan_url", ""),
                            "lan_urls": edge_snap.get("lan_urls", []),
                            "wan_url": edge_snap.get("wan_url", ""),
                            "public_wss_url": edge_snap.get("wan_url", ""),
                            "rdv_topic": edge_snap.get("rdv_topic", ""),
                            "pair_id": bridge_ref.pair_id,
                            "active_tasks_badge": sup_badge,
                            "active_tasks": sup_tasks,
                            "edge": edge_snap,
                        })
                        return

                    if parsed.path == "/api/mobile/stop_tasks":
                        dom = str(body.get("domain") or "all").strip().lower()
                        stopped_n = bridge_ref._stop_supervisor_tasks(dom)
                        self._send_json({"ok": True, "stopped": stopped_n})
                        return

                    if parsed.path == "/api/mobile/frame":
                        if post_dev_id:
                            body.setdefault("device_id", post_dev_id)
                        ok_f = bridge_ref.ingest_mobile_frame(body)
                        self._send_json({"ok": ok_f})
                        return

                    if parsed.path == "/api/mobile/mic_pcm":
                        ok_m = bridge_ref.ingest_mobile_mic_pcm(body)
                        self._send_json({"ok": ok_m})
                        return

                    if parsed.path == "/api/mobile/cmd_result":
                        bridge_ref.record_command_result(body)
                        self._send_json({"ok": True})
                        return

                    if parsed.path == "/api/mobile/chat":
                        txt = str(body.get("text") or "").strip()
                        dev_id = str(body.get("device_id") or "mobile")
                        if txt and bridge_ref._chat_text_cb:
                            try:
                                bridge_ref._chat_text_cb(txt, dev_id)
                            except Exception:
                                pass
                        self._send_json({"ok": bool(txt)})
                        return

                    if parsed.path == "/api/mobile/pc_remote":
                        res_rc = bridge_ref.execute_pc_remote_input(body)
                        self._send_json(res_rc)
                        return

                    if parsed.path == "/api/mobile/sync_apps":
                        apps_list = body.get("apps") if isinstance(body.get("apps"), list) else []
                        dev_nm = str(body.get("device_name") or "")
                        cnt = bridge_ref.sync_installed_apps_from_phone(apps_list, dev_nm)
                        self._send_json({"ok": True, "synced": cnt})
                        return

                    if parsed.path == "/api/mobile/barge_in":
                        bridge_ref.trigger_mobile_barge_in()
                        self._send_json({"ok": True})
                        return

                    if parsed.path == "/api/mobile/adb_pair":
                        from core.mobile.adb_controller import get_adb_controller
                        client_ip = str(self.client_address[0] or "")
                        phone_ip = str(body.get("phone_ip") or "").strip()
                        if not phone_ip and client_ip.startswith(("192.168.", "10.", "172.")):
                            phone_ip = client_ip
                        pair_port = int(body.get("pair_port") or 0)
                        pair_code = str(body.get("pair_code") or "").strip()
                        connect_port = int(body.get("connect_port") or 0)
                        res_adb = get_adb_controller().pair_and_connect_wireless(
                            phone_ip=phone_ip,
                            pair_port=pair_port,
                            pair_code=pair_code,
                            connect_port=connect_port,
                        )
                        self._send_json(res_adb)
                        return

                    if parsed.path == "/api/mobile/file_upload":
                        res_fu = bridge_ref.receive_mobile_file_drop(body)
                        self._send_json(res_fu)
                        return

                    if parsed.path == "/api/mobile/clipboard":
                        ok_cb = bridge_ref._write_pc_clipboard(str(body.get("text") or ""))
                        self._send_json({"ok": ok_cb})
                        return

                    if parsed.path == "/api/mobile/notification":
                        from core.notifications import ingest_external_notification
                        ok_nf = ingest_external_notification(
                            app_name=str(body.get("app") or "Mobile"),
                            sender=str(body.get("sender") or body.get("title") or ""),
                            message_text=str(body.get("text") or body.get("body") or ""),
                            source="sonulink_mobile",
                            kind=str(body.get("kind") or ""),
                        )
                        self._send_json({"ok": ok_nf})
                        return

                    self._send_json({"ok": False, "error": "Unknown endpoint"}, code=404)

            bound_srv = None
            for cand_port in [base_port] + [p for p in range(8765, 8782) if p != base_port]:
                try:
                    bound_srv = ThreadingHTTPServer(("0.0.0.0", cand_port), _Handler)
                    bound_srv.daemon_threads = True
                    self._bound_port = cand_port
                    break
                except OSError:
                    continue

            if bound_srv is None:
                # Ephemeral OS port fallback
                bound_srv = ThreadingHTTPServer(("0.0.0.0", 0), _Handler)
                bound_srv.daemon_threads = True
                self._bound_port = int(bound_srv.server_address[1])

            self._server = bound_srv
            self._cfg["port"] = self._bound_port
            self._save_config()

            t = threading.Thread(target=bound_srv.serve_forever, daemon=True, name="SonuMobileBridgeHTTP")
            t.start()
            self._server_thread = t

            ensure_windows_firewall_ports(self._bound_port, 8766)

            # Start Zero-Config UDP LAN Discovery Responder (`UDP 8766`) so future PC updates / router IP changes
            # are auto-discovered in <50ms on Wi-Fi without ever rescanning the QR code!
            if not getattr(self, "_udp_thread", None) or not self._udp_thread.is_alive():
                ut = threading.Thread(target=self._run_udp_discovery_responder, daemon=True, name="SonuLanDiscoveryUDP")
                ut.start()
                self._udp_thread = ut

            # Start Hybrid Edge background worker (STUN P2P + Free Cloud WSS Tunnel + Encrypted Dead-Drop)
            # Skipped automatically inside offline unit tests (`PYTEST_CURRENT_TEST`) unless explicitly requested.
            if (not os.environ.get("PYTEST_CURRENT_TEST")
                    and bool(self._cfg.get("anywhere_internet_mode_user_opt_in", False))
                    and bool(self._cfg.get("anywhere_internet_mode", False))):
                self._edge.start_background(self._bound_port, enable_cloud_tunnel=True)
            else:
                self._edge._local_port = self._bound_port
                self._edge.sync_dead_drop(use_network=False)

            return self._bound_port

    def stop(self) -> None:
        self._edge.stop()
        with self._lock:
            srv = self._server
            self._server = None
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass

    def set_anywhere_internet_mode(self, enabled: bool, custom_wan_url: str = "") -> dict[str, Any]:
        """Enable or update Hybrid Edge Anywhere Mode (4G/5G Mobile Data + Public Wi-Fi)."""
        with self._lock:
            self._cfg["anywhere_internet_mode"] = bool(enabled)
            self._cfg["anywhere_internet_mode_user_opt_in"] = True
            if custom_wan_url is not None:
                self._cfg["custom_wan_url"] = str(custom_wan_url or "").strip().rstrip("/")
            self._save_config()
        if custom_wan_url:
            self._edge.set_custom_wan_url(custom_wan_url, sync_network=bool(enabled) and not os.environ.get("PYTEST_CURRENT_TEST"))
        if enabled:
            port = self.start()
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                self._edge.start_background(port, enable_cloud_tunnel=True)
        else:
            self._edge.stop()
        return self.get_status_snapshot()

    def get_pairing_url(self) -> str:
        """Generate Compact SonuLink v4 One-Scan QR URL (~35% denser/crisper modules!):
        - Eliminates redundant `wan=` duplication when `primary_base` is already the WAN URL
        - Embeds `lans` (comma-separated real Wi-Fi/Ethernet IPs) so multi-adapter PCs connect in 1 race!"""
        port = self.start()
        all_ips = detect_all_lan_ipv4s()
        ip = all_ips[0] if all_ips else "127.0.0.1"
        lan_base = f"http://{ip}:{port}"
        snap = self._edge.get_snapshot(port)
        wan_base = str(snap.get("wan_url") or "").strip().rstrip("/")
        with self._lock:
            remote_mode_requested = bool(
                self._cfg.get("anywhere_internet_mode_user_opt_in", False)
                and self._cfg.get("anywhere_internet_mode", False)
            )
        try:
            parsed_wan = urllib.parse.urlsplit(wan_base)
            valid_https_wan = bool(
                parsed_wan.scheme.lower() == "https"
                and parsed_wan.hostname
                and parsed_wan.username is None
                and parsed_wan.password is None
                and not parsed_wan.query
                and not parsed_wan.fragment
                and parsed_wan.path in ("", "/")
            )
            # Force port parsing here so malformed values such as :bad cannot
            # be treated as a published tunnel endpoint.
            _ = parsed_wan.port
        except (TypeError, ValueError):
            valid_https_wan = False
        if remote_mode_requested and not valid_https_wan:
            # Never hand a mobile-data user a LAN-only or cleartext/public QR
            # while Anywhere Mode is enabled. Wait until a real HTTPS base URL
            # is published by the tunnel manager.
            raise RuntimeError(
                "Anywhere Internet Mode is enabled, but the HTTPS tunnel is not ready yet."
            )
        # Respect the opt-in on both directions: a stale/custom WAN endpoint
        # must not leak into a QR after Anywhere Internet Mode has been disabled.
        primary_base = wan_base if remote_mode_requested and valid_https_wan else lan_base
        params: dict[str, str] = {
            "t": self.pair_token,
            "pid": self.pair_id,
            "sk": self.secret_hex,
            "lan": lan_base,
        }
        extra_ips = [x for x in all_ips[1:3] if x and x != ip]
        if extra_ips:
            params["lans"] = ",".join(extra_ips)
        return f"{primary_base}/pair?{urllib.parse.urlencode(params)}"

    def get_pairing_qr_png(self, box_size: int = 7) -> bytes:
        return render_qr_png_bytes(self.get_pairing_url(), box_size=box_size, border=4)

    # ------------------------------------------------------------------
    # Callbacks Registration (`main.py` <-> `SonuMobileBridge`)
    # ------------------------------------------------------------------
    def set_callbacks(
        self,
        mic_pcm_cb: Optional[Callable[[bytes, int], None]] = None,
        chat_text_cb: Optional[Callable[[str, str], None]] = None,
        status_change_cb: Optional[Callable[[dict[str, Any]], None]] = None,
        barge_in_cb: Optional[Callable[[], None]] = None,
    ) -> None:
        with self._lock:
            if mic_pcm_cb is not None:
                self._mic_pcm_cb = mic_pcm_cb
            if chat_text_cb is not None:
                self._chat_text_cb = chat_text_cb
            if status_change_cb is not None:
                self._status_change_cb = status_change_cb
            if barge_in_cb is not None:
                self._barge_in_cb = barge_in_cb

    def clear_disallowed_frame_cache(self) -> None:
        """Discard frames without persistent consent or a live one-shot request grant."""
        remove_path = False
        now = time.time()
        with self._lock:
            for key, started in list(self._request_visual_frames.items()):
                if now - float(started or 0.0) > 30.0:
                    self._request_visual_frames.pop(key, None)
            for key, (_raw, meta) in list(self._frame_slots.items()):
                source = str(meta.get("source") or "")
                try:
                    captured = float(meta.get("ts") or 0.0)
                except (TypeError, ValueError, OverflowError):
                    captured = 0.0
                request_started = float(self._request_visual_frames.get(key) or 0.0)
                request_allowed = bool(request_started and captured >= request_started and now - request_started <= 30.0)
                if not _frame_consent_enabled(source) and not request_allowed:
                    self._frame_slots.pop(key, None)
            latest_source = str(self._latest_frame_meta.get("source") or "")
            latest_device = str(self._latest_frame_meta.get("device_id") or "")
            latest_key = (latest_device, latest_source)
            try:
                latest_ts = float(self._latest_frame_meta.get("ts") or 0.0)
            except (TypeError, ValueError, OverflowError):
                latest_ts = 0.0
            latest_request_started = float(self._request_visual_frames.get(latest_key) or 0.0)
            latest_request_allowed = bool(
                latest_request_started
                and latest_ts >= latest_request_started
                and now - latest_request_started <= 30.0
            )
            if not latest_source or (
                not _frame_consent_enabled(latest_source) and not latest_request_allowed
            ):
                self._latest_frame_jpeg = None
                self._latest_frame_meta = {}
                remove_path = True
        if remove_path:
            try:
                self._rolling_frame_path.unlink(missing_ok=True)
            except Exception:
                pass

    def apply_privacy_settings(self, prefs: dict[str, bool] | None = None) -> None:
        """Apply revocations to the paired phone and ephemeral local frame cache."""
        if not isinstance(prefs, dict):
            try:
                from core.privacy import privacy_snapshot
                prefs = privacy_snapshot()
            except Exception:
                prefs = {}
        allowed = lambda key: bool(prefs.get(key, False))
        self.clear_disallowed_frame_cache()
        if not allowed("screen"):
            self._pc_screen_cache_ts = 0.0
            self._pc_screen_cache_bytes = b""
            self._pc_screen_cache_profile = None
            with self._lock:
                summaries_cleared = False
                for device in self._devices.values():
                    device["screen_sharing"] = False
                    if device.get("ui_summary"):
                        device["ui_summary"] = ""
                        summaries_cleared = True
                if summaries_cleared:
                    self._cfg["paired_devices"] = list(self._devices.values())
                    self._save_config()
        # Device-side capture should stop too; server-side ingress checks remain
        # authoritative if the device is offline or has not processed the command.
        for enabled, action, params in (
            (allowed("screen"), "stop_screen_share", {}),
            (allowed("camera"), "switch_camera", {"facing": "off"}),
            (allowed("microphone"), "mic_off", {}),
        ):
            if not enabled:
                try:
                    self.send_command(action, params, wait_timeout=0)
                except Exception:
                    pass

    def trigger_mobile_barge_in(self) -> None:
        """Immediately flush mobile speaker queue & invoke desktop `_stop_playback`."""
        self.clear_speaker_pcm()
        with self._lock:
            self._mobile_spk_phys_until_ts = 0.0
        cb = self._barge_in_cb
        if callable(cb):
            try:
                cb()
            except Exception:
                pass

    def is_mobile_speaker_physically_playing(self) -> bool:
        """True while the paired phone's loudspeaker is physically outputting Sonu's voice
        (plus acoustic room tail), preventing PC room-mic cross-device echo interruption."""
        with self._lock:
            if time.time() < self._mobile_spk_phys_until_ts:
                return True
            for q in self._speaker_queues.values():
                if q:
                    return True
        return False

    def sync_installed_apps_from_phone(self, apps: list[dict[str, Any]], device_name: str = "") -> int:
        try:
            from core.mobile.mobile_memory_ingestor import sync_mobile_installed_apps
            return sync_mobile_installed_apps(apps, device_name=device_name or self.get_bound_device_name())
        except Exception:
            return 0

    def _emit_status(self) -> None:
        cb = self._status_change_cb
        if callable(cb):
            try:
                cb(self.get_status_snapshot())
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Device Telemetry, Vision, Audio & Headphone Routing
    # ------------------------------------------------------------------
    def register_or_update_device(
        self,
        payload: dict[str, Any],
        *,
        allow_audio_state_reset: bool = False,
        allow_equal_audio_seq: bool = False,
    ) -> dict[str, Any]:
        dev_id = str(payload.get("device_id") or "").strip() or ("mob-" + secrets.token_hex(4))
        now = time.time()
        with self._lock:
            bound_id = str(self._cfg.get("bound_device_id") or "").strip()
            if dev_id not in self._PLACEHOLDER_DEVICE_IDS:
                if bound_id and not secrets.compare_digest(dev_id, bound_id):
                    raise PermissionError("device_locked")
                if not bound_id:
                    self._cfg["bound_device_id"] = dev_id
                    self._cfg["bound_device_name"] = str(payload.get("device_name") or "Bound Android Phone")[:64]
            existing = dict(self._devices.get(dev_id) or {})
            previous_audio_seq = existing.get("audio_state_seq")
            try:
                previous_audio_seq = int(previous_audio_seq) if previous_audio_seq is not None else None
                if previous_audio_seq is not None and not 0 <= previous_audio_seq <= 9_007_199_254_740_991:
                    previous_audio_seq = None
            except (TypeError, ValueError, OverflowError):
                previous_audio_seq = None
            incoming_audio_seq: int | None = None
            if "audio_state_seq" in payload and (
                "mic_streaming" in payload or "speaker_streaming" in payload
            ):
                try:
                    parsed_seq = int(payload.get("audio_state_seq"))
                    if 0 <= parsed_seq <= 9_007_199_254_740_991:
                        incoming_audio_seq = parsed_seq
                except (TypeError, ValueError, OverflowError):
                    pass

            mic_streaming = bool(payload.get("mic_streaming", existing.get("mic_streaming", False)))
            speaker_streaming = bool(payload.get("speaker_streaming", existing.get("speaker_streaming", False)))
            audio_seq = previous_audio_seq
            if incoming_audio_seq is not None:
                audio_seq = incoming_audio_seq if previous_audio_seq is None else max(previous_audio_seq, incoming_audio_seq)
                stale_seq = previous_audio_seq is not None and incoming_audio_seq < previous_audio_seq
                same_seq_conflict = (
                    previous_audio_seq is not None
                    and incoming_audio_seq == previous_audio_seq
                    and not allow_equal_audio_seq
                    and (
                        ("mic_streaming" in payload and mic_streaming != bool(existing.get("mic_streaming", False)))
                        or (
                            "speaker_streaming" in payload
                            and speaker_streaming != bool(existing.get("speaker_streaming", False))
                        )
                    )
                )
                if stale_seq or same_seq_conflict:
                    # A delayed/reordered audio telemetry packet can never undo a
                    # newer explicit local OFF. Equal-sequence reassertion is only
                    # allowed on the first hello after a new socket reset.
                    mic_streaming = bool(existing.get("mic_streaming", False))
                    speaker_streaming = bool(existing.get("speaker_streaming", False))
            elif previous_audio_seq is not None and not allow_audio_state_reset:
                # Once a device has sequence-protected state, sequence-less legacy
                # packets cannot change either audio control.
                mic_streaming = bool(existing.get("mic_streaming", False))
                speaker_streaming = bool(existing.get("speaker_streaming", False))

            rec = {
                "device_id": dev_id,
                "device_name": str(payload.get("device_name") or existing.get("device_name") or "Android Phone")[:64],
                "model": str(payload.get("model") or existing.get("model") or "Android")[:64],
                "android_version": str(payload.get("android_version") or existing.get("android_version") or "")[:24],
                "mode": str(payload.get("mode") or existing.get("mode") or "native_apk")[:24],
                "battery_pct": int(payload.get("battery_pct", existing.get("battery_pct", 100))),
                "charging": bool(payload.get("charging", existing.get("charging", False))),
                # Audio route: "bluetooth_headset" | "wired_headset" | "phone_earpiece" | "phone_speaker"
                "audio_route": str(payload.get("audio_route") or existing.get("audio_route") or "phone_speaker")[:36],
                "headset_name": str(payload.get("headset_name") or existing.get("headset_name") or "")[:64],
                "mic_streaming": mic_streaming,
                "speaker_streaming": speaker_streaming,
                "audio_state_seq": audio_seq,
                "camera_facing": str(payload.get("camera_facing") or existing.get("camera_facing") or "off")[:16],
                "screen_sharing": bool(payload.get("screen_sharing", existing.get("screen_sharing", False))),
                "accessibility_enabled": bool(payload.get("accessibility_enabled", existing.get("accessibility_enabled", False))),
                "overlay_enabled": bool(payload.get("overlay_enabled", existing.get("overlay_enabled", False))),
                "video_recording": bool(payload.get("video_recording", existing.get("video_recording", False))),
                "call_yield_active": bool(payload.get("call_yield_active", existing.get("call_yield_active", False))),
                "foreground_app": str(payload.get("foreground_app") or existing.get("foreground_app") or "")[:96],
                "network_type": str(payload.get("network_type") or existing.get("network_type") or "wifi")[:24],
                "route_tier": str(payload.get("route_tier") or existing.get("route_tier") or "LAN")[:24],
                "data_saver": bool(payload.get("data_saver", existing.get("data_saver", False))),
                "ui_summary": (
                    str(payload.get("ui_summary") or existing.get("ui_summary") or "")[:4000]
                    if _privacy_enabled("screen") else ""
                ),
                "paired_at": existing.get("paired_at") or time.strftime("%Y-%m-%d %H:%M:%S"),
                "last_seen_ts": now,
                "last_seen": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            if dev_id == str(self._cfg.get("bound_device_id") or "").strip():
                self._cfg["bound_device_name"] = rec["device_name"]
            # Keep _devices clean: remove placeholder mob_ws entries once real device_id binds
            if dev_id not in self._PLACEHOLDER_DEVICE_IDS:
                for ph in list(self._devices.keys()):
                    if ph in self._PLACEHOLDER_DEVICE_IDS:
                        self._devices.pop(ph, None)
            # Recheck at the bridge-config persistence boundary; older cached
            # summaries are erased too when screen consent has been revoked.
            if not _privacy_enabled("screen"):
                rec["ui_summary"] = ""
            was_speaker_enabled = bool(existing.get("speaker_streaming", False))
            self._devices[dev_id] = rec
            self._cfg["paired_devices"] = list(self._devices.values())
            self._save_config()
            self._cmd_queues.setdefault(dev_id, collections.deque(maxlen=64))
            speaker_queue = self._speaker_queues.setdefault(dev_id, collections.deque(maxlen=640))
            if not rec["speaker_streaming"]:
                speaker_queue.clear()
                if was_speaker_enabled:
                    self._spk_clear_seq += 1
                    self._mobile_spk_phys_until_ts = 0.0
                    self._spk_cond.notify_all()
            elif not was_speaker_enabled:
                # Wake a long-poll/WebSocket writer waiting for explicit local opt-in.
                self._spk_cond.notify_all()
            spk_rem_ms = int(payload.get("spk_playing_ms") or 0)
            if rec["speaker_streaming"] and spk_rem_ms > 0:
                self._mobile_spk_phys_until_ts = max(
                    self._mobile_spk_phys_until_ts,
                    now + (min(spk_rem_ms, 15000) / 1000.0) + 0.55,
                )
        if isinstance(payload.get("installed_apps"), list) and payload["installed_apps"]:
            self.sync_installed_apps_from_phone(payload["installed_apps"], rec["device_name"])
        if rec.get("ui_summary"):
            try:
                from core.mobile.mobile_memory_ingestor import ingest_mobile_screen_or_vision_memory
                ingest_mobile_screen_or_vision_memory(
                    rec["ui_summary"],
                    app_name=rec.get("foreground_app", ""),
                    kind="screen",
                )
            except Exception:
                pass
        self._emit_status()
        return rec

    def _touch_device(self, dev_id: str) -> None:
        with self._lock:
            if dev_id in self._devices:
                self._devices[dev_id]["last_seen_ts"] = time.time()
                self._devices[dev_id]["last_seen"] = time.strftime("%Y-%m-%d %H:%M:%S")

    def get_active_devices(self, max_idle_sec: float = 20.0) -> list[dict[str, Any]]:
        now = time.time()
        with self._lock:
            devices = [
                dict(d)
                for d in self._devices.values()
                if (now - float(d.get("last_seen_ts") or 0.0)) <= max_idle_sec
            ]
        if not _privacy_enabled("screen"):
            for device in devices:
                device["ui_summary"] = ""
        return devices

    def is_connected(self, max_idle_sec: float = 20.0) -> bool:
        return len(self.get_active_devices(max_idle_sec=max_idle_sec)) > 0

    def get_status_snapshot(self) -> dict[str, Any]:
        active = self.get_active_devices()
        primary = active[0] if active else None
        with self._lock:
            all_devs = [dict(d) for d in self._devices.values()]
            port = self._bound_port
            running = bool(self._server is not None and self._server_thread and self._server_thread.is_alive())
            frame_age = (
                round(time.time() - float(self._latest_frame_meta.get("ts") or 0.0), 1)
                if self._latest_frame_meta.get("ts")
                else None
            )
        if not _privacy_enabled("screen"):
            for device in all_devs:
                device["ui_summary"] = ""
        edge_snap = self._edge.get_snapshot(port)
        sup_badge, sup_tasks = self._get_supervisor_summary()
        return {
            "server_running": running,
            "lan_ip": detect_lan_ipv4(),
            "lan_url": edge_snap["lan_url"],
            "lan_urls": edge_snap["lan_urls"],
            "wan_url": edge_snap["wan_url"],
            "public_wss_url": edge_snap["wan_url"],
            "tunnel_active": bool(edge_snap["wan_url"]),
            "tunnel_provider": edge_snap["tunnel_provider"],
            "stun_endpoint": edge_snap["stun_endpoint"],
            "rdv_topic": edge_snap["rdv_topic"],
            "anywhere_internet_mode": bool(self._cfg.get("anywhere_internet_mode", False)),
            "anywhere_internet_mode_user_opt_in": bool(
                self._cfg.get("anywhere_internet_mode_user_opt_in", False)
            ),
            "port": port,
            "connected": bool(primary),
            "bound_device_id": self.get_bound_device_id(),
            "bound_device_name": self.get_bound_device_name(),
            "device_locked": bool(self.get_bound_device_id()),
            "active_count": len(active),
            "paired_count": len(all_devs),
            "primary_device": primary,
            "all_devices": all_devs,
            "latest_frame_source": self._latest_frame_meta.get("source", ""),
            "latest_frame_age_s": frame_age,
            "active_tasks_badge": sup_badge,
            "active_tasks": sup_tasks,
            "apk_bundled": find_bundled_companion_apk() is not None,
        }

    @staticmethod
    def _get_supervisor_summary() -> tuple[str, list[dict[str, Any]]]:
        try:
            from core.automation.task_supervisor import get_task_supervisor
            sup = get_task_supervisor()
            return sup.get_live_badge_text(), sup.get_active_tasks()
        except Exception:
            return "", []

    @staticmethod
    def _stop_supervisor_tasks(domain: str = "all") -> int:
        try:
            from core.automation.task_supervisor import get_task_supervisor
            return int(get_task_supervisor().stop_by_domain(domain or "all"))
        except Exception:
            return 0

    # ------------------------------------------------------------------
    # Vision Ingestion (`screen` | `camera_front` | `camera_back`)
    # ------------------------------------------------------------------
    def ingest_mobile_frame(self, payload: dict[str, Any]) -> bool:
        if not isinstance(payload, dict):
            return False
        raw_source = payload.get("source")
        if not isinstance(raw_source, str):
            self.clear_disallowed_frame_cache()
            return False
        source = raw_source.strip().lower().replace("-", "_").replace(" ", "_")
        if not source or len(source) > 32 or source not in _MOBILE_FRAME_SOURCES:
            self.clear_disallowed_frame_cache()
            return False
        dev_id = str(payload.get("device_id") or "").strip()
        if not dev_id or len(dev_id) > 96 or not re.fullmatch(r"[A-Za-z0-9._:-]+", dev_id):
            # Source/device identity is part of the privacy pin. Never turn a
            # missing phone identity into a shared "default" device slot.
            return False
        with self._lock:
            request_started = float(self._request_visual_frames.get((dev_id, source)) or 0.0)
        request_allowed = bool(request_started and 0.0 <= time.time() - request_started <= 30.0)
        if not _frame_consent_enabled(source) and not request_allowed:
            self.clear_disallowed_frame_cache()
            return False
        b64 = str(payload.get("jpeg_b64") or "").strip()
        if not b64:
            return False
        try:
            raw_jpg = base64.b64decode(b64)
            if len(raw_jpg) < 128:
                return False
        except Exception:
            return False

        self._touch_device(dev_id)
        now = time.time()
        with self._lock:
            request_started = float(self._request_visual_frames.get((dev_id, source)) or 0.0)
            request_allowed = bool(request_started and 0.0 <= now - request_started <= 30.0)
            if not _frame_consent_enabled(source) and not request_allowed:
                return False
            meta = {
                "device_id": dev_id,
                "source": source,
                "width": int(payload.get("width") or 0),
                "height": int(payload.get("height") or 0),
                "ts": now,
            }
            self._latest_frame_jpeg = raw_jpg
            self._latest_frame_meta = meta
            slot_key = (dev_id, source)
            self._frame_slots[slot_key] = (raw_jpg, dict(meta))
            self._frame_slots.move_to_end(slot_key)
            while len(self._frame_slots) > 24:
                self._frame_slots.popitem(last=False)
            if dev_id in self._devices:
                try:
                    from core.privacy import frame_source_control
                    source_control = frame_source_control(source)
                except Exception:
                    source_control = None
                if source_control == "screen":
                    self._devices[dev_id]["screen_sharing"] = True
                elif source_control == "camera":
                    self._devices[dev_id]["camera_facing"] = "front" if "front" in source else "back"
        if not _frame_consent_enabled(source) and not request_allowed:
            self.clear_disallowed_frame_cache()
            return False
        # Explicit one-shot requests may need a frame in memory while the
        # provider privacy gate runs, but they must not leave raw image bytes
        # in the rolling frame file when persistent sensor consent is OFF.
        if _frame_consent_enabled(source):
            try:
                self._rolling_frame_path.write_bytes(raw_jpg)
            except Exception:
                pass
        else:
            try:
                self._rolling_frame_path.unlink(missing_ok=True)
            except Exception:
                pass
        return True

    def get_latest_frame(
        self,
        max_age_sec: float = 6.0,
        *,
        source: str | None = None,
        device_id: str | None = None,
    ) -> tuple[Optional[bytes], dict[str, Any]]:
        """Return a consented fresh frame, optionally pinned to source/device.

        The no-selector form preserves legacy "latest frame" callers. A
        selector never falls back to a different source or paired device.
        """
        try:
            max_age = max(0.0, float(max_age_sec))
        except (TypeError, ValueError, OverflowError):
            return None, {}
        requested_device = str(device_id or "").strip()
        source_labels = None
        if source is not None:
            try:
                from core.vision.source_selection import mobile_source_aliases
                source_labels = mobile_source_aliases(source)
            except Exception:
                source_labels = frozenset({str(source or "").strip().lower()})
            if not source_labels:
                return None, {}

        with self._lock:
            selected: tuple[bytes, dict[str, Any]] | None = None
            if source_labels is None and not requested_device:
                if self._latest_frame_jpeg and self._latest_frame_meta:
                    selected = (self._latest_frame_jpeg, dict(self._latest_frame_meta))
            else:
                for (cached_device, cached_source), (raw, cached_meta) in reversed(self._frame_slots.items()):
                    if requested_device and cached_device != requested_device:
                        continue
                    if source_labels is not None and cached_source not in source_labels:
                        continue
                    selected = (raw, dict(cached_meta))
                    break
            if selected is None:
                return None, {}
            raw, meta = selected
            try:
                age = time.time() - float(meta.get("ts") or 0.0)
            except (TypeError, ValueError, OverflowError):
                return None, {}
            if age < -60.0 or age > max_age:
                return None, {}

        source_label = str(meta.get("source") or "")
        key = (str(meta.get("device_id") or ""), source_label)
        with self._lock:
            request_started = float(self._request_visual_frames.get(key) or 0.0)
            try:
                captured_at = float(meta.get("ts") or 0.0)
            except (TypeError, ValueError, OverflowError):
                captured_at = 0.0
            request_allowed = bool(
                request_started
                and captured_at >= request_started
                and 0.0 <= time.time() - request_started <= 30.0
            )
            if not _frame_consent_enabled(source_label) and not request_allowed:
                self._frame_slots.pop(key, None)
                if self._latest_frame_meta == meta:
                    self._latest_frame_jpeg = None
                    self._latest_frame_meta = {}
                request_allowed = False
        if not _frame_consent_enabled(source_label) and not request_allowed:
            self.clear_disallowed_frame_cache()
            return None, {}
        return raw, meta

    def get_latest_frame_status(
        self,
        max_age_sec: float = 6.0,
        *,
        source: str,
        device_id: str | None = None,
    ) -> dict[str, Any]:
        """Report availability/freshness of a cached frame without returning image bytes.

        This is intentionally metadata-only for UI/tool diagnostics. It never
        captures a device and does not expose the paired device ID.
        """
        try:
            max_age = max(0.0, float(max_age_sec))
            labels = __import__(
                "core.vision.source_selection", fromlist=["mobile_source_aliases"]
            ).mobile_source_aliases(source)
        except Exception:
            return {"state": "invalid_source", "age_seconds": None}
        if not labels:
            return {"state": "invalid_source", "age_seconds": None}
        requested_device = str(device_id or "").strip()
        with self._lock:
            selected_meta = None
            for (cached_device, cached_source), (_raw, cached_meta) in reversed(self._frame_slots.items()):
                if requested_device and cached_device != requested_device:
                    continue
                if cached_source not in labels:
                    continue
                selected_meta = dict(cached_meta)
                break
        if selected_meta is None:
            return {"state": "unavailable", "age_seconds": None}
        observed_source = str(selected_meta.get("source") or "")
        if not _frame_consent_enabled(observed_source):
            self.clear_disallowed_frame_cache()
            return {"state": "capture_consent_off", "age_seconds": None}
        try:
            age = time.time() - float(selected_meta.get("ts") or 0.0)
        except (TypeError, ValueError, OverflowError):
            return {"state": "stale", "age_seconds": None}
        if age < -60.0:
            return {"state": "stale", "age_seconds": None}
        age = max(0.0, age)
        return {
            "state": "fresh" if age <= max_age else "stale",
            "age_seconds": round(age, 2),
        }

    def get_latest_frame_path(
        self,
        max_age_sec: float = 15.0,
        *,
        source: str | None = None,
        device_id: str | None = None,
    ) -> Optional[Path]:
        raw, meta = self.get_latest_frame(
            max_age_sec=max_age_sec, source=source, device_id=device_id
        )
        if not raw or not self._rolling_frame_path.is_file():
            return None
        # The legacy on-disk rolling path contains only the globally latest
        # frame. Never return it for a different pinned slot.
        with self._lock:
            if self._latest_frame_meta != meta:
                return None
        return self._rolling_frame_path

    # ------------------------------------------------------------------
    # Wireless Mic & Speaker + Wired/Bluetooth Headphone Audio Bridge
    # ------------------------------------------------------------------
    def ingest_mobile_mic_pcm_raw(
        self, dev_id: str, pcm: bytes, sample_rate: int = 16000, audio_route: str = ""
    ) -> bool:
        if not _privacy_enabled("microphone") or not pcm:
            return False
        # Strict 16-bit PCM byte alignment (2 bytes/sample) — guards against any odd-byte tunnel slice
        if len(pcm) & 1:
            pcm = pcm[:-1]
        if not pcm:
            return False
        clean_dev = (dev_id or "").strip() or "mob_ws"
        with self._lock:
            # Audio packets never grant microphone consent. The paired device must
            # first report an explicit local mic-enabled telemetry state.
            record = self._devices.get(clean_dev)
            if record is None or not record.get("mic_streaming", False):
                return False
            record["last_seen_ts"] = time.time()
            record["last_seen"] = time.strftime("%Y-%m-%d %H:%M:%S")
            if audio_route:
                record["audio_route"] = str(audio_route)[:36]
            cb = self._mic_pcm_cb
        if callable(cb):
            try:
                cb(pcm, int(sample_rate or 16000))
            except Exception:
                pass
        return True

    def ingest_mobile_mic_pcm(self, payload: dict[str, Any]) -> bool:
        if not _privacy_enabled("microphone"):
            return False
        b64 = str(payload.get("pcm_b64") or "").strip()
        if not b64:
            return False
        try:
            pcm = base64.b64decode(b64)
        except Exception:
            return False
        if not pcm:
            return False
        sr = int(payload.get("sample_rate") or 16000)
        dev_id = str(payload.get("device_id") or "default")
        return self.ingest_mobile_mic_pcm_raw(
            dev_id, pcm, sr, str(payload.get("audio_route") or "")
        )

    def _handle_websocket_session(self, handler: BaseHTTPRequestHandler, sec_ws_key: str, initial_dev_id: str) -> None:
        """Full-Duplex RFC-6455 WebSocket (`/ws/mobile`) — eliminates HTTP polling overhead & Cloudflare 429 stalls!
        - Binary `0x01 + pcm`: 16kHz Phone -> PC Mic stream (zero Base64 overhead, full RFC-6455 fragment reassembly)
        - Binary `0x02 + pcm`: 24kHz PC -> Phone Speaker stream (instant condition wake, 200ms cellular-friendly frames)
        - Text JSON: telemetry, chat, commands, `clear_speaker` barge-in, & live `active_tasks` pill."""
        sock = handler.connection
        accept_val = _ws_accept_key(sec_ws_key)
        handshake = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept_val}\r\n"
            "\r\n"
        ).encode("ascii")
        try:
            sock.sendall(handshake)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            pre_buffered = _extract_rfile_buffered_bytes(handler)
            sock.settimeout(30.0)
        except Exception:
            return
        ws_reader = _BufferedWsSocket(sock, pre_buffered)

        write_lock = threading.Lock()
        closed_ev = threading.Event()
        dev_box = [initial_dev_id or "mob_ws"]

        def _ws_send(opcode: int, payload: bytes) -> bool:
            if closed_ev.is_set():
                return False
            frame = _ws_pack_frame(opcode, payload)
            with write_lock:
                try:
                    sock.sendall(frame)
                    return True
                except Exception:
                    closed_ev.set()
                    return False

        def _ws_send_json(obj: dict[str, Any]) -> bool:
            return _ws_send(0x1, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

        with self._lock:
            self._ws_senders.append(_ws_send_json)

        # Reset stream flags on every new socket, including reconnects. The client
        # must re-assert its current local controls with hello telemetry before any
        # audio is accepted or queued; persisted server state is not consent.
        if dev_box[0] not in self._PLACEHOLDER_DEVICE_IDS:
            if not self.is_device_allowed(dev_box[0]):
                _ws_send_json({"type": "error", "error": "device_locked", "bound_device_name": self.get_bound_device_name()})
                _ws_send(0x8, b"")
                with self._lock:
                    if _ws_send_json in self._ws_senders:
                        self._ws_senders.remove(_ws_send_json)
                return
            try:
                self.register_or_update_device({
                    "device_id": dev_box[0],
                    "speaker_streaming": False,
                    "mic_streaming": False,
                }, allow_audio_state_reset=True)
            except PermissionError:
                _ws_send_json({"type": "error", "error": "device_locked", "bound_device_name": self.get_bound_device_name()})
                _ws_send(0x8, b"")
                with self._lock:
                    if _ws_send_json in self._ws_senders:
                        self._ws_senders.remove(_ws_send_json)
                return

        def _writer_loop() -> None:
            last_clear = self._spk_clear_seq
            last_meta_ts = 0.0
            last_badge = None
            while not closed_ev.is_set() and self._server is not None:
                cur_dev = dev_box[0]
                # Dispatch pending control commands (e.g. `enable_speaker_stream`) BEFORE speaker audio frames!
                cmd = self._pop_command_for_device(cur_dev)
                if cmd is not None:
                    if not _ws_send_json({"type": "command", "command": cmd}):
                        break
                # 9600 bytes = smooth 200ms @ 24kHz PCM16 frame — traverses 4G cellular tunnels with minimal jitter!
                chunk, clear_seq, _ = self._pop_speaker_pcm_ex(cur_dev, wait_ms=95, max_bytes=9600)
                if clear_seq != last_clear:
                    last_clear = clear_seq
                    if not _ws_send_json({"type": "clear_speaker", "clear_seq": clear_seq}):
                        break
                if chunk:
                    if not _ws_send(0x2, b"\x02" + chunk):
                        break
                    self._touch_device(cur_dev)
                now_t = time.time()
                if (now_t - last_meta_ts) >= 2.5:
                    last_meta_ts = now_t
                    badge, tasks = self._get_supervisor_summary()
                    if badge != last_badge:
                        last_badge = badge
                        if not _ws_send_json({"type": "active_tasks", "badge": badge, "tasks": tasks}):
                            break

        writer_t = threading.Thread(target=_writer_loop, daemon=True, name="SonuMobileWSWriter")
        writer_t.start()

        def _handle_interleaved_ctrl(ctrl_op: int, ctrl_pl: bytes) -> None:
            if ctrl_op == 0x9:
                _ws_send(0xA, ctrl_pl[:125])
            elif ctrl_op == 0xA:
                self._touch_device(dev_box[0])

        try:
            while not closed_ev.is_set() and self._server is not None:
                try:
                    frm = _ws_read_frame(ws_reader, on_control=_handle_interleaved_ctrl)
                except socket.timeout:
                    if not _ws_send(0x9, b"keepalive"):
                        break
                    continue
                except Exception:
                    break
                if frm is None:
                    break
                opcode, payload = frm
                if opcode == 0x8:  # Close
                    _ws_send(0x8, b"")
                    break
                if opcode == 0x9:  # Ping -> Pong
                    self._touch_device(dev_box[0])
                    _ws_send(0xA, payload[:125])
                    continue
                if opcode == 0xA:  # Pong
                    self._touch_device(dev_box[0])
                    continue
                if opcode == 0x2 and len(payload) > 1:  # Binary frame
                    kind = payload[0]
                    if kind == 0x01:
                        self.ingest_mobile_mic_pcm_raw(dev_box[0], payload[1:], 16000)
                    continue
                if opcode == 0x1 and payload:  # Text JSON frame
                    try:
                        msg = json.loads(payload.decode("utf-8", errors="ignore"))
                    except Exception:
                        continue
                    if not isinstance(msg, dict):
                        continue
                    mtype = str(msg.get("type") or "").lower()
                    if msg.get("device_id"):
                        cand_ws_dev = str(msg["device_id"]).strip()
                        if cand_ws_dev and not self.is_device_allowed(cand_ws_dev):
                            _ws_send_json({
                                "type": "error",
                                "error": "device_locked",
                                "bound_device_name": self.get_bound_device_name(),
                            })
                            _ws_send(0x8, b"")
                            break
                        dev_box[0] = cand_ws_dev
                    if mtype in ("hello", "telemetry", "pair"):
                        fwd_ip = (handler.headers.get("CF-Connecting-IP") or handler.headers.get("X-Forwarded-For") or "").strip()
                        if fwd_ip and not msg.get("route_tier"):
                            msg["route_tier"] = "CLOUD_WSS"
                        try:
                            dev = self.register_or_update_device(
                                msg,
                                allow_equal_audio_seq=(mtype == "hello"),
                            )
                        except PermissionError:
                            _ws_send_json({"type": "error", "error": "device_locked"})
                            _ws_send(0x8, b"")
                            break
                        edge_snap = self._edge.get_snapshot(self._bound_port)
                        badge, tasks = self._get_supervisor_summary()
                        _ws_send_json({
                            "type": "telemetry_ack",
                            "ok": True,
                            "device": dev,
                            "laptop_name": socket.gethostname(),
                            "version": APP_VERSION,
                            "bound_device_id": self.get_bound_device_id(),
                            "bound_device_name": self.get_bound_device_name(),
                            "lan_url": edge_snap.get("lan_url", ""),
                            "lan_urls": edge_snap.get("lan_urls", []),
                            "wan_url": edge_snap.get("wan_url", ""),
                            "public_wss_url": edge_snap.get("wan_url", ""),
                            "rdv_topic": edge_snap.get("rdv_topic", ""),
                            "active_tasks_badge": badge,
                            "active_tasks": tasks,
                        })
                    elif mtype == "sync_installed_apps":
                        apps_l = msg.get("apps") if isinstance(msg.get("apps"), list) else []
                        cnt_s = self.sync_installed_apps_from_phone(apps_l, str(msg.get("device_name") or ""))
                        _ws_send_json({"type": "sync_apps_ack", "ok": True, "synced": cnt_s})
                    elif mtype == "barge_in":
                        self.trigger_mobile_barge_in()
                        _ws_send_json({"type": "barge_in_ack", "ok": True})
                    elif mtype == "spk_status":
                        rem_ms = int(msg.get("spk_playing_ms") or 0)
                        with self._lock:
                            speaker_allowed = bool(
                                self._devices.get(dev_box[0], {}).get("speaker_streaming", False)
                            )
                            if speaker_allowed and rem_ms > 0:
                                self._mobile_spk_phys_until_ts = max(
                                    self._mobile_spk_phys_until_ts,
                                    time.time() + (min(rem_ms, 15000) / 1000.0) + 0.55,
                                )
                            elif not speaker_allowed:
                                self._mobile_spk_phys_until_ts = 0.0
                            else:
                                self._mobile_spk_phys_until_ts = min(self._mobile_spk_phys_until_ts, time.time() + 0.45)
                    elif mtype == "chat":
                        txt = str(msg.get("text") or "").strip()
                        if txt and self._chat_text_cb:
                            try:
                                self._chat_text_cb(txt, dev_box[0])
                            except Exception:
                                pass
                        _ws_send_json({"type": "chat_ack", "ok": bool(txt)})
                    elif mtype == "stop_tasks":
                        stopped_n = self._stop_supervisor_tasks(str(msg.get("domain") or "all"))
                        badge, tasks = self._get_supervisor_summary()
                        _ws_send_json({"type": "active_tasks", "badge": badge, "tasks": tasks, "stopped": stopped_n})
                    elif mtype == "cmd_result":
                        self.record_command_result(msg)
                    elif mtype == "frame":
                        frame_msg = dict(msg)
                        frame_msg.setdefault("device_id", dev_box[0])
                        self.ingest_mobile_frame(frame_msg)
                    elif mtype == "req_pc_screen":
                        self._touch_device(dev_box[0])
                        try:
                            screen_width = int(msg.get("max_width", 960))
                        except (TypeError, ValueError, OverflowError):
                            screen_width = 960
                        try:
                            screen_quality = int(msg.get("quality", 68))
                        except (TypeError, ValueError, OverflowError):
                            screen_quality = 68
                        jpg_ws = self.capture_pc_screen_jpeg(
                            max_width=screen_width,
                            quality=screen_quality,
                        )
                        if jpg_ws:
                            _ws_send_json({
                                "type": "pc_screen_frame",
                                "jpeg_b64": base64.b64encode(jpg_ws).decode("ascii"),
                                "ts": time.time(),
                            })
                    elif mtype == "ping":
                        self._touch_device(dev_box[0])
                        _ws_send_json({"type": "pong", "ts": time.time()})
        finally:
            closed_ev.set()
            with self._lock:
                if _ws_send_json in self._ws_senders:
                    self._ws_senders.remove(_ws_send_json)
            with self._spk_cond:
                self._spk_cond.notify_all()
            handler.close_connection = True

    def is_mobile_mic_streaming(self, max_idle_sec: float = 15.0) -> bool:
        """Return True if the bound mobile phone is actively streaming microphone audio."""
        now = time.time()
        with self._lock:
            for d in self._devices.values():
                if d.get("mic_streaming") and (now - float(d.get("last_seen_ts") or 0.0)) <= max_idle_sec:
                    return True
        return False

    def has_connected_mobile(self, max_idle_sec: float = 35.0) -> bool:
        """Return True if at least one paired phone is actively connected right now."""
        now = time.time()
        with self._lock:
            for d in self._devices.values():
                if (now - float(d.get("last_seen_ts") or 0.0)) <= max_idle_sec:
                    return True
        return False

    def ensure_mobile_speaker_ready(self) -> None:
        """Compatibility no-op: only the phone's local speaker control grants playback consent."""
        return None

    def push_speaker_pcm(self, pcm_24k_mono: bytes) -> bool:
        """Queue voice only for recent phones whose local speaker control opted in."""
        if not pcm_24k_mono:
            return False
        if len(pcm_24k_mono) & 1:
            pcm_24k_mono = pcm_24k_mono[:-1]
        if not pcm_24k_mono:
            return False
        pushed = False
        now = time.time()
        with self._spk_cond:
            for dev_id, d in self._devices.items():
                age = now - float(d.get("last_seen_ts") or 0.0)
                if age <= 45.0 and d.get("speaker_streaming"):
                    q = self._speaker_queues.setdefault(dev_id, collections.deque(maxlen=640))
                    q.append(bytes(pcm_24k_mono))
                    pushed = True
            if pushed:
                dur_s = len(pcm_24k_mono) / 48000.0
                with self._lock:
                    base_t = max(self._mobile_spk_phys_until_ts, now + 0.35)
                    self._mobile_spk_phys_until_ts = min(now + 14.0, base_t + dur_s)
                self._spk_cond.notify_all()
        return pushed

    def _pop_speaker_pcm_ex(
        self, dev_id: str, wait_ms: int = 0, max_bytes: int = 48000
    ) -> tuple[bytes, int, bool]:
        with self._spk_cond:
            clean_dev = (dev_id or "").strip() or "default"
            if (
                clean_dev not in self._devices
                and clean_dev not in self._PLACEHOLDER_DEVICE_IDS
                and self.is_device_allowed(clean_dev)
            ):
                self._devices[clean_dev] = {
                    "device_id": clean_dev,
                    "device_name": self.get_bound_device_name() or "Android Phone",
                    "speaker_streaming": False,
                    "mic_streaming": False,
                    "last_seen_ts": time.time(),
                    "last_seen": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
            q = self._speaker_queues.setdefault(clean_dev, collections.deque(maxlen=640))
            record = self._devices.get(clean_dev)
            if record is None or not record.get("speaker_streaming", False):
                q.clear()
                if wait_ms > 0:
                    self._spk_cond.wait(timeout=wait_ms / 1000.0)
                record = self._devices.get(clean_dev)
                if record is None or not record.get("speaker_streaming", False):
                    return b"", int(self._spk_clear_seq), False
            if not q and wait_ms > 0:
                self._spk_cond.wait(timeout=wait_ms / 1000.0)
            # Micro-coalesce 22ms on long-polled WAN requests so initial short frames bundle into smooth audio blocks
            if q and wait_ms > 0 and sum(len(x) for x in q) < 9600:
                self._spk_cond.wait(timeout=0.022)
            clear_seq = int(self._spk_clear_seq)
            if not q:
                return b"", clear_seq, False
            chunks: list[bytes] = []
            total = 0
            cap = max(4096, int(max_bytes))
            while q and total < cap:
                c = q.popleft()
                chunks.append(c)
                total += len(c)
            return b"".join(chunks), clear_seq, bool(q)

    def _pop_speaker_pcm(self, dev_id: str) -> bytes:
        data, _, _ = self._pop_speaker_pcm_ex(dev_id, wait_ms=0, max_bytes=32768)
        return data

    def clear_speaker_pcm(self) -> None:
        """Flush buffered mobile speaker audio immediately on user barge-in!"""
        with self._spk_cond:
            self._spk_clear_seq += 1
            for q in self._speaker_queues.values():
                q.clear()
            self._spk_cond.notify_all()

    def should_mute_laptop_speaker(self) -> bool:
        """When the user is listening via their phone or phone-connected headphones/earbuds,
        automatically mute laptop speaker playback to prevent acoustic echo."""
        with self._lock:
            mode = str(self._cfg.get("audio_output_mode") or "mobile_when_streaming")
            if mode != "mobile_when_streaming":
                return False
            now = time.time()
            for d in self._devices.values():
                if d.get("speaker_streaming") and (now - float(d.get("last_seen_ts") or 0.0)) <= 12.0:
                    return True
        return False

    # ------------------------------------------------------------------
    # Full Android Control Command Queue (`mobile_control` tool)
    # ------------------------------------------------------------------
    def send_command(
        self,
        action: str,
        params: Optional[dict[str, Any]] = None,
        device_id: str = "",
        wait_timeout: float = 6.0,
    ) -> dict[str, Any]:
        required = _required_consent_for_command(action, params or {})
        if required and not _privacy_enabled(required):
            return {
                "ok": False,
                "error": f"Mobile {required} capture is disabled in Privacy settings.",
                "consent_required": required,
            }
        active = self.get_active_devices(max_idle_sec=30.0)
        if not active:
            return {
                "ok": False,
                "error": (
                    "No mobile phone is currently connected. Open Settings → Apps → "
                    "Sonu Mobile Connect and scan the QR code from your phone first."
                ),
            }

        target_dev = device_id or str(active[0]["device_id"])
        cmd_id = "cmd_" + secrets.token_hex(6)
        cmd_obj = {
            "cmd_id": cmd_id,
            "action": str(action or "").strip().lower(),
            "params": dict(params or {}),
            "ts": time.time(),
        }
        ev = threading.Event()
        with self._lock:
            q = self._cmd_queues.setdefault(target_dev, collections.deque(maxlen=64))
            q.append(cmd_obj)
            self._cmd_events[cmd_id] = ev

        if wait_timeout <= 0:
            return {"ok": True, "dispatched": True, "cmd_id": cmd_id, "device_id": target_dev}

        finished = ev.wait(timeout=wait_timeout)
        with self._lock:
            self._cmd_events.pop(cmd_id, None)
            res = self._cmd_results.pop(cmd_id, None)

        if finished and isinstance(res, dict):
            return res
        return {
            "ok": True,
            "dispatched": True,
            "cmd_id": cmd_id,
            "device_id": target_dev,
            "detail": f"Command '{action}' sent to {active[0].get('device_name', 'phone')}.",
        }

    def _pop_command_for_device(self, dev_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            q = self._cmd_queues.get(dev_id)
            if q:
                return q.popleft()
            # Also check wildcard queue if single device connected
            if len(self._devices) == 1:
                for k, alt_q in self._cmd_queues.items():
                    if alt_q:
                        return alt_q.popleft()
        return None

    def record_command_result(self, payload: dict[str, Any]) -> None:
        cmd_id = str(payload.get("cmd_id") or "").strip()
        dev_id = str(payload.get("device_id") or "")
        saved_img_path = ""
        photo_b64 = str(payload.get("photo_b64") or "").strip()
        screenshot_b64 = str(payload.get("screenshot_b64") or "").strip()
        raw_img_b64 = photo_b64 or screenshot_b64
        kind_tag = "photo" if photo_b64 else "screen"
        source_label = "mobile_camera" if kind_tag == "photo" else "mobile_screen"
        if raw_img_b64 and _frame_consent_enabled(source_label):
            try:
                img_bytes = base64.b64decode(raw_img_b64)
                if len(img_bytes) > 128 and _frame_consent_enabled(source_label):
                    cap_file = self._captures_dir / f"sonu_mob_{kind_tag}_{int(time.time() * 1000)}.jpg"
                    cap_file.write_bytes(img_bytes)
                    saved_img_path = str(cap_file)
                    with self._lock:
                        meta = {
                            "device_id": dev_id or "mobile",
                            "source": source_label,
                            "ts": time.time(),
                        }
                        self._latest_frame_jpeg = img_bytes
                        self._latest_frame_meta = meta
                        slot_key = (str(meta["device_id"]), source_label)
                        self._frame_slots[slot_key] = (img_bytes, dict(meta))
                        self._frame_slots.move_to_end(slot_key)
                        while len(self._frame_slots) > 24:
                            self._frame_slots.popitem(last=False)
                    try:
                        self._rolling_frame_path.write_bytes(img_bytes)
                    except Exception:
                        pass
            except Exception:
                pass

        # A command result can carry accessibility text even when no image is
        # attached. Treat it as screen-derived data and avoid persisting it
        # unless screen capture is explicitly enabled.
        summary_kind = "camera" if photo_b64 else "screen"
        summary_source_label = "mobile_camera" if photo_b64 else "mobile_screen"
        ui_sum = str(payload.get("ui_summary") or "")[:4000]
        if ui_sum and not _frame_consent_enabled(summary_source_label):
            ui_sum = ""
        fg_app = str(payload.get("foreground_app") or "")[:96]
        if dev_id:
            with self._lock:
                if not _frame_consent_enabled(summary_source_label):
                    ui_sum = ""
                    device = self._devices.get(dev_id)
                    if device and device.get("ui_summary"):
                        device["ui_summary"] = ""
                        self._cfg["paired_devices"] = list(self._devices.values())
                        self._save_config()
                elif ui_sum and dev_id in self._devices:
                    self._devices[dev_id]["ui_summary"] = ui_sum
                    if fg_app:
                        self._devices[dev_id]["foreground_app"] = fg_app
        if ui_sum and not _frame_consent_enabled(summary_source_label):
            ui_sum = ""
        if ui_sum:
            try:
                from core.mobile.mobile_memory_ingestor import ingest_mobile_screen_or_vision_memory
                ingest_mobile_screen_or_vision_memory(
                    ui_sum,
                    app_name=fg_app,
                    kind=summary_kind,
                    image_path=saved_img_path,
                )
            except Exception:
                pass
        if not cmd_id:
            return
        if ui_sum and not _frame_consent_enabled(summary_source_label):
            ui_sum = ""
        with self._lock:
            self._cmd_results[cmd_id] = {
                "ok": bool(payload.get("ok", True)),
                "result": str(payload.get("result") or payload.get("detail") or "Done"),
                "ui_summary": ui_sum,
                "foreground_app": fg_app,
                "image_path": saved_img_path,
                "gallery_path": str(payload.get("gallery_path") or ""),
            }
            ev = self._cmd_events.get(cmd_id)
        if ev is not None:
            ev.set()

    # ------------------------------------------------------------------
    # SonuLink Universal Protocol v3 — Future-Proof Discovery, Capabilities,
    # Wireless PC Trackpad/Remote, File Drop & Clipboard Sync
    # ------------------------------------------------------------------
    def _run_udp_discovery_responder(self) -> None:
        """Respond to `SONU_DISCOVER_V3:<pair_id>` UDP broadcasts on port 8766 so the mobile app
        instantly discovers the laptop's current LAN IP & port across all future Sonu AI updates."""
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.settimeout(1.5)
            sock.bind(("0.0.0.0", 8766))
            while self._server is not None:
                try:
                    data, addr = sock.recvfrom(512)
                except socket.timeout:
                    continue
                except Exception:
                    break
                msg = data.decode("utf-8", errors="ignore").strip()
                if not msg.startswith("SONU_DISCOVER_V3:"):
                    continue
                req_pid = msg.split(":", 1)[1].strip()
                if req_pid and secrets.compare_digest(req_pid, self.pair_id):
                    lan_ip = detect_lan_ipv4()
                    reply = f"SONU_HERE_V3|http://{lan_ip}:{self._bound_port}|{socket.gethostname()}|{APP_VERSION}"
                    try:
                        sock.sendto(reply.encode("utf-8"), addr)
                    except Exception:
                        pass
        except Exception:
            pass
        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass

    def get_sonulink_capabilities(self) -> dict[str, Any]:
        """Return version-independent SonuLink v3 capability contract, server-driven quick actions,
        live PC health, and OTA APK metadata so future desktop updates immediately surface in the app."""
        apk_p = find_bundled_companion_apk()
        apk_sz = apk_p.stat().st_size if (apk_p and apk_p.is_file()) else 0
        cpu_pct, ram_pct = 0.0, 0.0
        try:
            import psutil
            cpu_pct = round(float(psutil.cpu_percent(interval=None)), 1)
            ram_pct = round(float(psutil.virtual_memory().percent), 1)
        except Exception:
            pass
        return {
            "protocol_name": "SonuLink",
            "protocol_min": 1,
            "protocol_max": 5,
            "app_name": "SONU AI",
            "desktop_version": APP_VERSION,
            "laptop_name": socket.gethostname(),
            "bound_device_id": self.get_bound_device_id(),
            "bound_device_name": self.get_bound_device_name(),
            "device_locked": bool(self.get_bound_device_id()),
            "apk_available": bool(apk_sz > 0),
            "apk_version_code": VERSION_CODE,
            "apk_version_name": APP_VERSION,
            "apk_size_bytes": apk_sz,
            "ota_download_path": "/download/SonuMobile-Companion.apk",
            "ws_endpoint": "/ws/mobile",
            "pc_health": {"cpu_pct": cpu_pct, "ram_pct": ram_pct},
            "supported_languages": ["en", "bn", "hi"],
            "capabilities": [
                "websocket_duplex_v4",
                "voice_duplex_pcm16",
                "longpoll_jitter_free_audio_v2",
                "strict_dual_source_audio_isolation",
                "trilingual_ui_en_bn_hi",
                "vision_stream_jpeg",
                "chat_multilingual",
                "pc_remote_trackpad",
                "live_pc_screen_v2",
                "file_drop_v1",
                "clipboard_sync_v1",
                "udp_lan_discovery_8766",
                "multi_relay_deaddrop_v2",
                "dynamic_quick_actions",
                "active_task_supervisor_pill_v1",
                "ota_self_update",
            ],
            "quick_actions": [
                {
                    "id": "screen_look",
                    "label": "👀 Check PC Screen",
                    "label_en": "👀 Check PC Screen",
                    "label_bn": "👀 পিসি স্ক্রিন দেখুন",
                    "label_hi": "👀 पीसी स्क्रीन देखें",
                    "prompt": "Look at my PC screen and tell me what is running right now",
                },
                {
                    "id": "yt_music",
                    "label": "🎵 Play Music",
                    "label_en": "🎵 Play Music",
                    "label_bn": "🎵 গান চালান",
                    "label_hi": "🎵 गाना चलाएं",
                    "prompt": "Play a nice relaxing song on YouTube",
                },
                {
                    "id": "studio_img",
                    "label": "✨ AI Portrait Studio",
                    "label_en": "✨ AI Portrait Studio",
                    "label_bn": "✨ এআই পোর্ট্রেট স্টুডিও",
                    "label_hi": "✨ एआई पोर्ट्रेट स्टूडियो",
                    "prompt": "Create a cinematic portrait photo in Project Studio",
                },
                {
                    "id": "talking_vid",
                    "label": "🗣️ Talking Video",
                    "label_en": "🗣️ Talking Video",
                    "label_bn": "🗣️ টকিং ভিডিও",
                    "label_hi": "🗣️ टॉकिंग वीडियो",
                    "prompt": "Start a talking portrait lip-sync video project",
                },
                {
                    "id": "sys_clean",
                    "label": "⚡ PC Health Check",
                    "label_en": "⚡ PC Health Check",
                    "label_bn": "⚡ পিসি হেলথ চেক",
                    "label_hi": "⚡ पीसी हेल्थ चेक",
                    "prompt": "Check my laptop CPU, RAM, and battery health",
                },
            ],
        }

    def capture_pc_screen_jpeg(self, max_width: int = 960, quality: int = 68) -> bytes:
        """Capture a consent-gated desktop JPEG with bounded, caller-selected profiles."""
        try:
            max_width = max(480, min(1600, int(max_width)))
        except (TypeError, ValueError, OverflowError):
            max_width = 960
        try:
            quality = max(45, min(88, int(quality)))
        except (TypeError, ValueError, OverflowError):
            quality = 68
        profile = (max_width, quality)
        if not _privacy_enabled("screen"):
            self._pc_screen_cache_ts = 0.0
            self._pc_screen_cache_bytes = b""
            self._pc_screen_cache_profile = None
            return b""
        now_cap = time.monotonic()
        cached_ts = float(getattr(self, "_pc_screen_cache_ts", 0.0) or 0.0)
        cached_bytes = getattr(self, "_pc_screen_cache_bytes", b"") or b""
        cached_profile = getattr(self, "_pc_screen_cache_profile", None)
        if cached_bytes and cached_profile == profile and (now_cap - cached_ts) < 0.085:
            return cached_bytes

        try:
            import io
            from PIL import Image, ImageDraw

            img = None
            mon_left, mon_top = 0, 0
            try:
                import mss
                with (getattr(mss, "MSS", None) or mss.mss)() as sct:
                    idx = 1 if len(sct.monitors) > 1 else 0
                    mon = sct.monitors[idx]
                    mon_left = int(mon.get("left", 0) or 0)
                    mon_top = int(mon.get("top", 0) or 0)
                    raw = sct.grab(mon)
                    img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            except Exception:
                img = None

            if img is None:
                from PIL import ImageGrab
                img = ImageGrab.grab()

            sw, sh = img.size
            try:
                mx, my = -1, -1
                if sys.platform == "win32":
                    import ctypes

                    class _PT(ctypes.Structure):
                        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

                    pt = _PT()
                    if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                        mx = int(pt.x) - mon_left
                        my = int(pt.y) - mon_top
                if mx < 0 or my < 0:
                    import pyautogui
                    px, py = pyautogui.position()
                    mx, my = int(px) - mon_left, int(py) - mon_top
                if 0 <= mx < sw and 0 <= my < sh:
                    draw = ImageDraw.Draw(img)
                    r = max(12, sw // 130)
                    draw.ellipse((mx - r, my - r, mx + r, my + r), outline="#F472B6", width=max(3, r // 3))
                    draw.ellipse((mx - 5, my - 5, mx + 5, my + 5), fill="#38BDF8", outline="#FFFFFF")
            except Exception:
                pass

            if sw > max_width:
                nh = max(1, int(round(sh * (max_width / float(sw)))))
                resample_op = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
                img = img.resize((max_width, nh), resample_op)
            if img.mode != "RGB":
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=False)
            out_jpg = buf.getvalue()
            if out_jpg:
                self._pc_screen_cache_ts = now_cap
                self._pc_screen_cache_bytes = out_jpg
                self._pc_screen_cache_profile = profile
            return out_jpg
        except Exception as e:
            print(f"[MobileBridge] ⚠️ capture_pc_screen_jpeg error: {e}")
            return b""

    def execute_pc_remote_input(self, body: dict[str, Any]) -> dict[str, Any]:
        """Execute safe wireless live-screen cursor / media / keyboard actions sent from the paired phone."""
        cmd = str(body.get("action") or "").strip().lower()
        try:
            import pyautogui
            pyautogui.FAILSAFE = False
        except Exception:
            pyautogui = None

        try:
            if cmd == "move" and pyautogui is not None:
                dx = max(-600, min(600, int(float(body.get("dx") or 0))))
                dy = max(-600, min(600, int(float(body.get("dy") or 0))))
                pyautogui.moveRel(dx, dy, _pause=False)
                return {"ok": True, "action": cmd}
            if cmd in ("move_norm", "tap_norm") and pyautogui is not None:
                coords = []
                for key in ("nx", "ny"):
                    raw_coord = body.get(key)
                    if isinstance(raw_coord, bool) or raw_coord is None:
                        return {"ok": False, "error": "Normalized pointer coordinates must include finite nx and ny values."}
                    try:
                        coord = float(raw_coord)
                    except (TypeError, ValueError, OverflowError):
                        return {"ok": False, "error": "Normalized pointer coordinates must include finite nx and ny values."}
                    if not math.isfinite(coord):
                        return {"ok": False, "error": "Normalized pointer coordinates must include finite nx and ny values."}
                    coords.append(max(0.0, min(1.0, coord)))
                sw, sh = pyautogui.size()
                if int(sw) <= 0 or int(sh) <= 0:
                    return {"ok": False, "error": "The PC display has no valid coordinate space."}
                nx, ny = coords
                tx, ty = int(round(nx * (int(sw) - 1))), int(round(ny * (int(sh) - 1)))
                pyautogui.moveTo(tx, ty, _pause=False)
                if cmd == "tap_norm":
                    btn = str(body.get("button") or "left").lower()
                    if btn == "right":
                        pyautogui.rightClick(_pause=False)
                    else:
                        pyautogui.click(_pause=False)
                return {"ok": True, "action": cmd, "x": tx, "y": ty}
            if cmd == "click" and pyautogui is not None:
                btn = str(body.get("button") or "left").lower()
                if btn == "double":
                    pyautogui.doubleClick(_pause=False)
                elif btn == "right":
                    pyautogui.rightClick(_pause=False)
                else:
                    pyautogui.click(_pause=False)
                return {"ok": True, "action": cmd}
            if cmd == "scroll" and pyautogui is not None:
                dy = max(-1200, min(1200, int(float(body.get("dy") or 0))))
                pyautogui.scroll(dy, _pause=False)
                return {"ok": True, "action": cmd}
            if cmd == "type":
                txt = str(body.get("text") or "")[:500]
                if txt:
                    self._write_pc_clipboard(txt)
                    if pyautogui is not None:
                        pyautogui.hotkey("ctrl", "v")
                return {"ok": True, "action": cmd}
            if cmd == "key" and pyautogui is not None:
                key_name = str(body.get("key") or "").lower()
                allowed_keys = {
                    "playpause", "volumedown", "volumeup", "volumemute",
                    "nexttrack", "prevtrack", "enter", "backspace", "esc", "space", "up", "down", "left", "right",
                }
                if key_name in allowed_keys:
                    pyautogui.press(key_name)
                    return {"ok": True, "action": cmd, "key": key_name}
            return {"ok": False, "error": f"Unsupported or unavailable remote action: {cmd}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def receive_mobile_file_drop(self, body: dict[str, Any]) -> dict[str, Any]:
        """Save a file uploaded from the paired phone into `~/Downloads/Sonu_Mobile_Drops/`."""
        raw_name = Path(str(body.get("filename") or "mobile_file.bin")).name
        safe_name = "".join(ch for ch in raw_name if ch.isalnum() or ch in ("-", "_", ".", " ")).strip() or "mobile_drop.bin"
        b64 = str(body.get("data_b64") or "").strip()
        if not b64:
            return {"ok": False, "error": "Empty file payload"}
        try:
            raw_bytes = base64.b64decode(b64)
            drop_dir = Path.home() / "Downloads" / "Sonu_Mobile_Drops"
            drop_dir.mkdir(parents=True, exist_ok=True)
            dest = drop_dir / safe_name
            if dest.exists():
                dest = drop_dir / f"{dest.stem}_{int(time.time())}{dest.suffix}"
            dest.write_bytes(raw_bytes)
            return {"ok": True, "saved_path": str(dest), "size": len(raw_bytes)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @staticmethod
    def _read_pc_clipboard() -> str:
        try:
            import pyperclip
            return str(pyperclip.paste() or "")[:8000]
        except Exception:
            return ""

    @staticmethod
    def _write_pc_clipboard(text: str) -> bool:
        try:
            import pyperclip
            pyperclip.copy(str(text or "")[:8000])
            return True
        except Exception:
            return False


def get_mobile_bridge() -> SonuMobileBridge:
    global _BRIDGE_SINGLETON
    with _SINGLETON_LOCK:
        if _BRIDGE_SINGLETON is None:
            _BRIDGE_SINGLETON = SonuMobileBridge()
        return _BRIDGE_SINGLETON
