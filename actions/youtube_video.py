from core.storage.paths import get_config_path
import base64
import json
import os
import platform
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

try:
    import requests
    _REQUESTS_OK = True
except ImportError:
    _REQUESTS_OK = False

try:
    from youtube_transcript_api import YouTubeTranscriptApi
    _TRANSCRIPT_OK = True
except ImportError:
    _TRANSCRIPT_OK = False


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR        = get_base_dir()
API_CONFIG_PATH = get_config_path('api_keys.json')

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

_PLAY_LOCK          = threading.Lock()
_IFRAME_SRV_LOCK    = threading.Lock()
_IFRAME_HTTPD: ThreadingHTTPServer | None = None
_IFRAME_PORT        = 0
_ACTIVE_PLAYER_PROC = None
_ACTIVE_CDP_PORT    = 0
_PLAYER_STATE       = {
    "seq": 0,
    "video_id": "",
    "title": "",
    "paused": False,
    "volume": 100,
    "muted": False,
    "ad_shield": True,
}

# Wildcard URL patterns blocked at the Chromium network layer (INV-4 clean)
_YT_AD_BLOCK_PATTERNS = [
    "*doubleclick.net*",
    "*googlesyndication.com*",
    "*googleadservices.com*",
    "*adservice.google.*",
    "*youtube.com/api/stats/ads*",
    "*youtube.com/pagead/*",
    "*youtube.com/get_midroll_*",
    "*youtube.com/ptracking*",
]


def _get_api_key() -> str:
    from api_keys import next_key
    return next_key()


def _player_profile_dir() -> str:
    from core.storage.paths import get_user_data_dir
    return str(get_user_data_dir("youtube_player", create=True))


def _pick_free_local_port() -> int:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])
    except Exception:
        return 0


def _dedicated_profile_args(exe_path: str, cdp_port: int = 0) -> list:
    """Launch args that give the player ITS OWN isolated profile + local
    DevTools port so Sonu can switch tracks in-place inside ONE pure iFrame window."""
    profile_dir = _player_profile_dir()
    try:
        os.makedirs(profile_dir, exist_ok=True)
    except Exception:
        return []
    name = os.path.basename(exe_path or "").lower()
    if "firefox" in name:
        return ["-profile", profile_dir, "-new-instance"]
    args = [
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-sync",
        "--disable-translate",
        "--autoplay-policy=no-user-gesture-required",
        "--enable-features=MediaEngagementBypassAutoplayPolicies,PreloadMediaEngagementData",
        "--disable-features=Translate,CalculateNativeWinOcclusion",
    ]
    try:
        from core.device.hardware import browser_gpu_flags
        args.extend(browser_gpu_flags())
    except Exception:
        pass
    if cdp_port > 0:
        args.extend([
            f"--remote-debugging-port={cdp_port}",
            "--remote-allow-origins=*",
        ])
    return args


def _find_player_exe() -> str | None:
    """Prefer Google Chrome if installed (per user preference), then Edge
    (ships with every Windows 10/11 install), then Brave/Opera."""
    import shutil
    try:
        import connected_apps as _ca
        ch = _ca.find_chrome_exe()
        if ch:
            return ch
    except Exception:
        pass
    for exe in ("chrome", "msedge", "brave", "opera"):
        p = shutil.which(exe) or shutil.which(exe + ".exe")
        if p:
            return p
    pf86 = os.environ.get("ProgramFiles(x86)") or ""
    pf = os.environ.get("ProgramFiles") or ""
    local_app = os.environ.get("LOCALAPPDATA") or ""
    for cand in (
        os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(local_app, "Google", "Chrome", "Application", "chrome.exe"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        os.path.join(pf, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
    ):
        if cand and Path(cand).exists():
            return cand
    return None


def _embed_url(video_id: str) -> str:
    """Privacy-enhanced embed URL with minimal valid YouTube parameters."""
    return (f"https://www.youtube-nocookie.com/embed/{video_id}"
            "?autoplay=1&rel=0&modestbranding=1&playsinline=1")


def _watch_clean_url(video_id: str) -> str:
    """Direct first-party YouTube watch URL helper (retained for music-label
    fallback and backwards compatibility)."""
    return f"https://www.youtube.com/watch?v={video_id}"


# ── Localhost Pure Video-Only iFrame Host (Zero Surrounding Videos/UI) ───────

_PURE_IFRAME_PAGE_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="referrer" content="strict-origin-when-cross-origin">
<title>Sonu Player</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    width: 100vw;
    height: 100vh;
    overflow: hidden;
    background: #000000;
  }
  #yt-iframe {
    position: fixed;
    inset: 0;
    width: 100vw;
    height: 100vh;
    border: 0;
    display: block;
    background: #000000;
  }
</style>
</head>
<body>
<iframe
  id="yt-iframe"
  allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; fullscreen"
  allowfullscreen
  referrerpolicy="strict-origin-when-cross-origin"
></iframe>
<script>
(() => {
  const frame = document.getElementById("yt-iframe");
  const qs = new URLSearchParams(location.search);
  let curVid = qs.get("v") || "";
  let curSeq = parseInt(qs.get("seq") || "0", 10);
  let curPaused = false;
  let curVol = 100;
  let curMuted = false;
  const originParam = encodeURIComponent(location.origin);

  function loadIframe(vid) {
    if (!vid) return;
    curVid = vid;
    frame.src = "https://www.youtube.com/embed/" + encodeURIComponent(vid)
      + "?autoplay=1&controls=1&rel=0&modestbranding=1"
      + "&fs=1&playsinline=1&disablekb=0&enablejsapi=1&origin=" + originParam;
  }

  function ytCmd(func, args = []) {
    if (!frame.contentWindow) return;
    frame.contentWindow.postMessage(JSON.stringify({
      event: "command", func, args
    }), "*");
  }

  function applyAudioState() {
    ytCmd("setVolume", [curVol]);
    ytCmd(curMuted || curVol <= 0 ? "mute" : "unMute");
  }

  // Listen to YouTube IFrame API events — STRICT SINGLE-VIDEO MODE:
  // When the requested song/video finishes (playerState === 0), STOP immediately,
  // blank the iframe so NO related videos appear, and close the player cleanly!
  let endedSent = false;
  async function handleTrackEnded() {
    if (endedSent) return;
    endedSent = true;
    try { ytCmd("stopVideo"); } catch (_) {}
    frame.src = "about:blank";
    document.body.innerHTML = "<div style='display:flex;flex-direction:column;align-items:center;justify-content:center;height:100vh;background:#07080d;color:#f8fafc;font-family:Segoe UI,sans-serif;gap:10px;'><div style='font-size:20px;font-weight:700;'>✓ Playback Completed</div><div style='font-size:13px;color:#94a3b8;'>Single-Track Mode — Stopped cleanly (No Auto-Next)</div></div>";
    try { await fetch("/ended", { method: "POST" }); } catch (_) {}
    setTimeout(() => { window.close(); }, 900);
  }

  window.addEventListener("message", (ev) => {
    if (!ev.data || typeof ev.data !== "string") return;
    try {
      const msg = JSON.parse(ev.data);
      if (msg.event === "onReady") {
        applyAudioState();
        if (!curPaused) ytCmd("playVideo");
      } else if (
        (msg.event === "onStateChange" && msg.info === 0) ||
        (msg.event === "infoDelivery" && msg.info && msg.info.playerState === 0)
      ) {
        handleTrackEnded();
      } else if (msg.event === "onError" || (msg.info && typeof msg.info === "number")) {
        const code = typeof msg.info === "number" ? msg.info : msg.data;
        if ([100, 101, 150, 153].includes(code) && curVid) {
          location.replace("https://www.youtube.com/watch?v=" + encodeURIComponent(curVid) + "&sonu_iframe=1");
        }
      }
    } catch (_) {}
  });

  frame.addEventListener("load", () => {
    try {
      frame.contentWindow.postMessage(JSON.stringify({ event: "listening", id: 1 }), "*");
      setTimeout(() => {
        applyAudioState();
        if (!curPaused) ytCmd("playVideo");
      }, 250);
    } catch (_) {}
  });

  if (curVid) loadIframe(curVid);

  setInterval(async () => {
    try {
      const r = await fetch("/state", { cache: "no-store" });
      if (!r.ok) return;
      const st = await r.json();
      if (typeof st.volume === "number" && st.volume !== curVol) {
        curVol = Math.max(0, Math.min(100, Math.round(st.volume)));
        ytCmd("setVolume", [curVol]);
      }
      if (Boolean(st.muted) !== curMuted) {
        curMuted = Boolean(st.muted);
        ytCmd(curMuted || curVol <= 0 ? "mute" : "unMute");
      }
      if (st.video_id && (st.video_id !== curVid || st.seq > curSeq)) {
        curSeq = st.seq;
        curPaused = false;
        loadIframe(st.video_id);
      } else if (Boolean(st.paused) !== curPaused) {
        curPaused = Boolean(st.paused);
        ytCmd(curPaused ? "pauseVideo" : "playVideo");
      }
    } catch (_) {}
  }, 260);
})();
</script>
</body>
</html>
"""


def _ensure_iframe_server() -> int:
    """Start the persistent localhost (`127.0.0.1`) pure iFrame server once."""
    global _IFRAME_HTTPD, _IFRAME_PORT
    with _IFRAME_SRV_LOCK:
        if _IFRAME_HTTPD is not None and _IFRAME_PORT > 0:
            return _IFRAME_PORT

        class _IframeHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                parsed = urlparse(self.path)
                if parsed.path == "/ended":
                    _PLAYER_STATE["paused"] = True
                    self.send_response(200)
                    self.end_headers()
                    def _auto_kill():
                        global _ACTIVE_PLAYER_PROC
                        with _PLAY_LOCK:
                            p = _ACTIVE_PLAYER_PROC
                            _ACTIVE_PLAYER_PROC = None
                        if p is not None:
                            try:
                                p.terminate()
                            except Exception:
                                pass
                    threading.Timer(0.7, _auto_kill).start()
                    return
                self.send_response(204)
                self.end_headers()

            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path in ("/", "/player"):
                    body = _PURE_IFRAME_PAGE_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if parsed.path == "/state":
                    payload = json.dumps({
                        "seq": _PLAYER_STATE.get("seq", 0),
                        "video_id": _PLAYER_STATE.get("video_id", ""),
                        "title": _PLAYER_STATE.get("title", ""),
                        "paused": bool(_PLAYER_STATE.get("paused", False)),
                        "volume": int(_PLAYER_STATE.get("volume", 100)),
                        "muted": bool(_PLAYER_STATE.get("muted", False)),
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                self.send_response(204)
                self.end_headers()

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _IframeHandler)
        srv.daemon_threads = True
        _IFRAME_PORT = int(srv.server_address[1])
        _IFRAME_HTTPD = srv
        threading.Thread(target=srv.serve_forever, daemon=True, name="SonuYTIframeSrv").start()
        return _IFRAME_PORT


def _iframe_player_url(video_id: str, seq: int = 1) -> str:
    """Return the local `127.0.0.1` URL that renders ONLY a full-window YouTube `<iframe>`."""
    port = _ensure_iframe_server()
    watch = _watch_clean_url(video_id)
    return f"http://127.0.0.1:{port}/player?v={quote(video_id)}&seq={int(seq)}&ref={watch}"


# ── Minimal Local-Only CDP Client (Single-Window Track Switching & Shield) ───

def _ws_send_command(ws_url: str, commands: list[dict], timeout: float = 2.0) -> bool:
    """Send JSON-RPC commands to Chromium's 127.0.0.1 DevTools WebSocket."""
    parsed = urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    if not port or host not in ("127.0.0.1", "localhost"):
        return False

    key = base64.b64encode(os.urandom(16)).decode("ascii")
    handshake = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n"
    ).encode("ascii")

    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(handshake)
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                return False
            buf += chunk
        if b"101" not in buf.split(b"\r\n", 1)[0]:
            return False

        mask_key = os.urandom(4)
        for cmd in commands:
            payload = json.dumps(cmd).encode("utf-8")
            n = len(payload)
            header = bytearray([0x81])
            if n < 126:
                header.append(0x80 | n)
            elif n < 65536:
                header.append(0x80 | 126)
                header.extend(struct.pack("!H", n))
            else:
                header.append(0x80 | 127)
                header.extend(struct.pack("!Q", n))
            header.extend(mask_key)
            masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
            sock.sendall(bytes(header) + masked)
            try:
                sock.recv(4096)
            except Exception:
                pass
    return True


def _cdp_find_all_player_ws(cdp_port: int) -> list[str]:
    """Return WebSocket debugger URLs for BOTH the top player page AND any
    cross-origin YouTube embed OOPiF targets (`type` in ('page', 'iframe'))."""
    if cdp_port <= 0:
        return []
    out: list[str] = []
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{cdp_port}/json",
            headers={"Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=1.2) as resp:
            items = json.loads(resp.read().decode("utf-8", errors="replace"))
        if not isinstance(items, list):
            return []
        for it in items:
            ws = it.get("webSocketDebuggerUrl")
            if not ws:
                continue
            ttype = str(it.get("type") or "")
            u = str(it.get("url") or "")
            if "devtools://" in u or "extension://" in u:
                continue
            if ttype in ("page", "iframe", "other") and (
                ttype == "page" or "youtube" in u or "127.0.0.1" in u
            ):
                ws_s = str(ws)
                if ws_s not in out:
                    out.append(ws_s)
    except Exception:
        return []
    return out


def _cdp_find_page_ws(cdp_port: int) -> str | None:
    """Return the WebSocket debugger URL of the top-level player page, or None."""
    if cdp_port <= 0:
        return None
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{cdp_port}/json",
            headers={"Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=1.2) as resp:
            items = json.loads(resp.read().decode("utf-8", errors="replace"))
        if not isinstance(items, list):
            return None
        for it in items:
            if it.get("type") == "page" and it.get("webSocketDebuggerUrl"):
                u = str(it.get("url") or "")
                if "devtools://" not in u and "extension://" not in u:
                    return str(it["webSocketDebuggerUrl"])
    except Exception:
        return None
    return None


# Pure iFrame Isolation + 3-Layer Ad-Shield:
# Even if a restricted music-label song triggers onError fallback onto youtube.com,
# this CSS locks the viewport to 100vw×100vh video ONLY — ZERO header, ZERO sidebar
# recommended videos, ZERO comments, ZERO endscreen cards, ZERO ads!
_YT_AD_SHIELD_JS = """
(() => {
  try {
    document.title = "Sonu Player";
    const isYTWatch = location.hostname.includes("youtube.com") && location.pathname.startsWith("/watch");
    if (!document.getElementById("__sonu_yt_ad_css")) {
      const st = document.createElement("style");
      st.id = "__sonu_yt_ad_css";
      st.textContent = `
        #player-ads, ytd-ad-slot-renderer, ytd-display-ad-renderer,
        ytd-companion-slot-renderer, ytd-promoted-sparkles-web-renderer,
        ytd-in-feed-ad-layout-renderer, ytd-banner-promo-renderer,
        .ytp-ad-overlay-container, .ytp-ad-image-overlay, .ytp-ad-text-overlay,
        .ytp-pause-overlay, .ytp-ce-element, .ytp-endscreen-content,
        .ytp-cards-teaser, .ytp-paid-content-overlay,
        tp-yt-paper-dialog:has(ytd-enforcement-message-view-model) {
          display: none !important;
          visibility: hidden !important;
          opacity: 0 !important;
          pointer-events: none !important;
        }
      ` + (isYTWatch ? `
        /* Pure Video-Only Viewport Isolation: hide ALL surrounding YouTube page elements! */
        #masthead-container, ytd-masthead, #secondary, #secondary-inner,
        #related, #below, #comments, #guide, tp-yt-app-drawer,
        ytd-mini-guide-renderer, #chat, ytd-merch-shelf-renderer,
        ytd-watch-metadata, #info-contents, #meta-contents {
          display: none !important;
          visibility: hidden !important;
          width: 0 !important;
          height: 0 !important;
          overflow: hidden !important;
        }
        html, body, ytd-app, #content, #page-manager, ytd-watch-flexy {
          margin: 0 !important;
          padding: 0 !important;
          overflow: hidden !important;
          background: #000000 !important;
          width: 100vw !important;
          height: 100vh !important;
        }
        #player-container-outer, #player-container-inner, #player-container,
        #ytd-player, #movie_player, .html5-video-player {
          position: fixed !important;
          inset: 0 !important;
          top: 0 !important;
          left: 0 !important;
          width: 100vw !important;
          height: 100vh !important;
          max-width: 100vw !important;
          max-height: 100vh !important;
          z-index: 2147483647 !important;
          background: #000000 !important;
        }
        video.html5-main-video, .html5-video-container {
          width: 100vw !important;
          height: 100vh !important;
          left: 0 !important;
          top: 0 !important;
          object-fit: contain !important;
        }
      ` : ``);
      (document.head || document.documentElement).appendChild(st);
    }

    const sweepAdsAndEnsurePlay = () => {
      try {
        const player = document.getElementById("movie_player") || document.querySelector(".html5-video-player");
        const v = document.querySelector("video.html5-main-video") || document.querySelector("video");
        const skipSelectors = [
          "button.ytp-ad-skip-button",
          "button.ytp-ad-skip-button-modern",
          "button.ytp-skip-ad-button",
          ".ytp-ad-skip-button-slot button",
          ".ytp-ad-skip-button-container button",
          ".ytp-ad-overlay-close-button"
        ];
        for (const sel of skipSelectors) {
          const btn = document.querySelector(sel);
          if (btn) { try { btn.click(); } catch (_) {} }
        }

        // STRICT ad check: ONLY true when YouTube's player explicitly has ad-showing / ad-interrupting!
        // Never match hidden .ytp-ad-player-overlay placeholders (which exist when NO ad is playing).
        const inAd = !!(player && (
          player.classList.contains("ad-showing") ||
          player.classList.contains("ad-interrupting")
        ));

        if (inAd && v) {
          window.__sonuWasInAd = true;
          v.muted = true;
          try { v.playbackRate = 16.0; } catch (_) {}
          if (Number.isFinite(v.duration) && v.duration > 0.25 && v.currentTime < v.duration - 0.1) {
            try { v.currentTime = Math.max(0, v.duration - 0.05); } catch (_) {}
          }
          if (v.paused) { v.play().catch(() => {}); }
        } else if (v) {
          const targetVol = typeof window.__sonuTargetVolume === "number" ? window.__sonuTargetVolume : 1.0;
          const targetMuted = Boolean(window.__sonuTargetMuted);
          if (window.__sonuWasInAd) {
            window.__sonuWasInAd = false;
            try { v.playbackRate = 1.0; } catch (_) {}
          }
          // Continuously guarantee clear audible sound when not user-muted!
          if (!targetMuted && targetVol > 0) {
            if (v.muted) { v.muted = false; }
            if (Math.abs((v.volume || 0) - targetVol) > 0.03) {
              try { v.volume = targetVol; } catch (_) {}
            }
            if (player && typeof player.unMute === "function") {
              try {
                if (typeof player.isMuted === "function" && player.isMuted()) {
                  player.unMute();
                }
                if (typeof player.setVolume === "function") {
                  player.setVolume(Math.round(targetVol * 100));
                }
              } catch (_) {}
            }
            const unmuteBtn = document.querySelector(".ytp-unmute");
            if (unmuteBtn && unmuteBtn.offsetParent !== null) {
              try { unmuteBtn.click(); } catch (_) {}
            }
          } else {
            v.muted = true;
          }
          if (!window.__sonuInitialPlayDone) {
            window.__sonuInitialPlayDone = true;
            if (v.paused && !window.__sonuTargetPaused) { v.play().catch(() => {}); }
          }
        }

        // STRICT SINGLE-TRACK ENFORCER (`v2.3.0` — NEVER autoplay next song/video!):
        const autonavBtn = document.querySelector("button.ytp-autonav-toggle-button[aria-checked='true']");
        if (autonavBtn) { try { autonavBtn.click(); } catch (_) {} }
        const cancelNext = document.querySelector(".ytp-autonav-endscreen-upnext-cancel-button");
        if (cancelNext && cancelNext.offsetParent !== null) { try { cancelNext.click(); } catch (_) {} }

        if (isYTWatch) {
          const curParams = new URLSearchParams(location.search);
          const curV = curParams.get("v") || "";
          if (!window.__sonuLockedVideoId && curV) {
            window.__sonuLockedVideoId = curV;
          }
          // If YouTube tried to advance to a second video OR the single song finished, STOP & CLOSE!
          if (
            (window.__sonuLockedVideoId && curV && curV !== window.__sonuLockedVideoId) ||
            (!inAd && v && v.ended && v.currentTime > 1.5)
          ) {
            if (v) { try { v.pause(); v.src = ""; } catch (_) {} }
            location.replace("about:blank");
            setTimeout(() => { window.close(); }, 300);
            return;
          }
        }

        const confirmBtn = document.querySelector("yt-confirm-dialog-renderer #confirm-button button");
        if (confirmBtn && confirmBtn.offsetParent !== null) {
          confirmBtn.click();
        }
      } catch (_) {}
    };

    sweepAdsAndEnsurePlay();
    if (!window.__sonuAdShieldTimer) {
      window.__sonuAdShieldTimer = setInterval(sweepAdsAndEnsurePlay, 150);
    }
  } catch (_) {}
})();
"""

_AUTOPLAY_JS = _YT_AD_SHIELD_JS


def set_ad_shield(enabled: bool = True) -> bool:
    """Enable or disable the built-in CDP YouTube Ad-Shield."""
    _PLAYER_STATE["ad_shield"] = bool(enabled)
    return _PLAYER_STATE["ad_shield"]


def _arm_cdp_ad_shield(ws: str) -> None:
    """Install network-level ad blocking + pure video viewport isolation
    across both the top page and embedded YouTube iFrames."""
    cmds = []
    if _PLAYER_STATE.get("ad_shield", True):
        cmds.extend([
            {"id": 10, "method": "Network.enable", "params": {}},
            {"id": 11, "method": "Network.setBlockedURLs",
             "params": {"urls": _YT_AD_BLOCK_PATTERNS}},
            {"id": 12, "method": "Page.enable", "params": {}},
            {"id": 13, "method": "Page.addScriptToEvaluateOnNewDocument",
             "params": {"source": _YT_AD_SHIELD_JS}},
        ])
    cmds.append({
        "id": 20,
        "method": "Runtime.evaluate",
        "params": {"expression": _YT_AD_SHIELD_JS, "userGesture": True},
    })
    _ws_send_command(ws, cmds)


def _nudge_autoplay_async(cdp_port: int, expected_seq: int) -> None:
    """Background helper: arm CDP Ad-Shield + guaranteed audio unmute across BOTH
    top page and cross-origin YouTube embed iFrame targets + Windows WASAPI mixer."""
    def _worker():
        for delay in (0.45, 0.85, 1.3, 2.0):
            time.sleep(delay)
            if _PLAYER_STATE.get("seq") != expected_seq:
                return
            vol = int(_PLAYER_STATE.get("volume", 100))
            muted = bool(_PLAYER_STATE.get("muted", False))
            _apply_os_player_audio(vol, muted)
            targets = _cdp_find_all_player_ws(cdp_port)
            if not targets:
                ws_single = _cdp_find_page_ws(cdp_port)
                if ws_single:
                    targets = [ws_single]
            sync_js = (
                f"window.__sonuTargetVolume = {max(0.0, min(1.0, vol / 100.0)):.2f}; "
                f"window.__sonuTargetMuted = {'true' if muted else 'false'}; "
                f"window.__sonuTargetPaused = {'true' if _PLAYER_STATE.get('paused') else 'false'};"
            )
            for ws in targets:
                try:
                    _ws_send_command(ws, [{
                        "id": 19,
                        "method": "Runtime.evaluate",
                        "params": {"expression": sync_js, "userGesture": True},
                    }])
                    _arm_cdp_ad_shield(ws)
                except Exception:
                    pass
    threading.Thread(target=_worker, daemon=True, name="SonuYTAdShield").start()


def _cdp_switch_track_in_place(url: str, seq: int) -> bool:
    """Switch track inside our existing single pure iFrame player window."""
    port = int(_ACTIVE_CDP_PORT or 0)
    if port <= 0:
        return False
    ws = _cdp_find_page_ws(port)
    if not ws:
        return False
    try:
        ok = _ws_send_command(ws, [
            {
                "id": 1,
                "method": "Runtime.evaluate",
                "params": {
                    "expression": (
                        "(() => { const v = document.querySelector('video'); "
                        "if (v) { v.pause(); v.src = ''; } })();"
                    )
                },
            },
            {
                "id": 2,
                "method": "Page.navigate",
                "params": {"url": url},
            },
            {
                "id": 3,
                "method": "Page.bringToFront",
                "params": {},
            },
        ])
        if ok:
            _nudge_autoplay_async(port, seq)
            return True
    except Exception:
        pass
    return False


def _close_previous_player() -> None:
    """Kill ALL processes and windows belonging to our dedicated `youtube_player`
    so ONLY ONE YouTube player window can EVER exist on screen and `stop` ALWAYS closes it."""
    global _ACTIVE_PLAYER_PROC, _ACTIVE_CDP_PORT

    # 1. Close gracefully via CDP FIRST (before zeroing `_ACTIVE_CDP_PORT`!)
    port_to_close = int(_ACTIVE_CDP_PORT or 0)
    _ACTIVE_CDP_PORT = 0
    if port_to_close > 0:
        try:
            for ws_u in _cdp_find_all_player_ws(port_to_close):
                try:
                    with _YTCDPClient(str(ws_u), timeout=0.8) as p_cdp:
                        p_cdp.call(
                            "Runtime.evaluate",
                            {
                                "expression": "(() => { document.querySelectorAll('video,audio').forEach(m => { try { m.pause(); m.src=''; } catch(_){} }); try { window.close(); } catch(_){} })()",
                                "returnByValue": True,
                            },
                        )
                except Exception:
                    pass
            req_v = urllib.request.Request(
                f"http://127.0.0.1:{port_to_close}/json/version",
                headers={"Accept": "application/json"},
            )
            with urllib.request.urlopen(req_v, timeout=0.7) as rv:
                ver_info = json.loads(rv.read().decode("utf-8", errors="replace"))
            b_ws = ver_info.get("webSocketDebuggerUrl") if isinstance(ver_info, dict) else None
            if b_ws:
                with _YTCDPClient(str(b_ws), timeout=0.8) as b_cdp:
                    b_cdp.call("Browser.close")
        except Exception:
            pass

    # 2. Close any visible "Sonu Player" / "Sonu Video Player" top-level window (catches delegated Chrome/Edge windows!)
    try:
        import pygetwindow as _gw
        for w_obj in _gw.getAllWindows():
            wt = (getattr(w_obj, "title", "") or "").strip().lower()
            if wt and any(lbl in wt for lbl in ("sonu player", "sonu video player", "sonuai youtube")):
                try:
                    w_obj.close()
                except Exception:
                    pass
    except Exception:
        pass

    killed_pids: set[int] = set()
    me = os.getpid()

    proc = _ACTIVE_PLAYER_PROC
    _ACTIVE_PLAYER_PROC = None
    if proc is not None:
        try:
            if proc.poll() is None:
                if platform.system() == "Windows":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        capture_output=True, timeout=4,
                    )
                proc.kill()
                killed_pids.add(proc.pid)
        except Exception:
            pass

    try:
        import psutil
    except Exception:
        psutil = None

    if psutil is not None:
        targets = []
        try:
            for pr in psutil.process_iter(["pid", "cmdline", "name"]):
                try:
                    pid = pr.info.get("pid")
                    if not pid or pid == me:
                        continue
                    cmd = " ".join(pr.info.get("cmdline") or []).lower()
                    if "youtube_player" in cmd:
                        targets.append(pr)
                except Exception:
                    continue
            for pr in targets:
                try:
                    for ch in pr.children(recursive=True):
                        try:
                            ch.kill()
                            killed_pids.add(ch.pid)
                        except Exception:
                            pass
                    pr.kill()
                    killed_pids.add(pr.pid)
                except Exception:
                    pass
            if targets:
                psutil.wait_procs(targets, timeout=2.0)
        except Exception:
            pass
    elif platform.system() == "Windows":
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command",
                 "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'youtube_player' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
                capture_output=True, timeout=6,
            )
        except Exception:
            pass

    try:
        pdir = Path(_player_profile_dir())
        for lk in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
            lp = pdir / lk
            if lp.exists() or lp.is_symlink():
                lp.unlink(missing_ok=True)
    except Exception:
        pass

    if killed_pids:
        print(f"[YouTube] ♻️ Closed {len(killed_pids)} previous player process(es)")
        time.sleep(0.35)


def _open_player_window(url: str, seq: int = 0) -> str:
    """Open the compact 16:9 Pure iFrame YouTube Player window."""
    global _ACTIVE_PLAYER_PROC, _ACTIVE_CDP_PORT
    exe = _find_player_exe()
    if exe:
        cdp_port = _pick_free_local_port()
        try:
            _ACTIVE_PLAYER_PROC = subprocess.Popen(
                [exe, f"--app={url}", "--window-size=768,452",
                 *_dedicated_profile_args(exe, cdp_port=cdp_port)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            _ACTIVE_CDP_PORT = cdp_port
            if cdp_port > 0:
                _nudge_autoplay_async(cdp_port, seq)
            print(f"[YouTube] ✅ Pure iFrame player ({Path(exe).stem}) → {url}")
            return Path(exe).stem
        except Exception as e:
            print(f"[YouTube] ⚠️ Player exe failed: {e}")
    try:
        import connected_apps as _ca
        res = _ca.open_in_chrome_or_default(url, app_window=True)
        if res.get("ok"):
            return str(res.get("browser") or "browser")
    except Exception:
        pass
    try:
        os.startfile(url)
    except Exception:
        import webbrowser
        webbrowser.open(url)
    return "default"


def _unescape_yt_json_str(raw: str) -> str:
    if not raw:
        return ""
    try:
        return str(json.loads(f'"{raw}"')).strip()
    except Exception:
        return raw.replace('\\"', '"').replace("\\\\", "\\").strip()


_YT_STR_PAT = r'((?:[^"\\]|\\.)+)'


def _parse_yt_duration_sec(dur_str: str) -> int:
    if not dur_str:
        return 0
    parts = [int(x) for x in dur_str.strip().split(":") if x.isdigit()]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return parts[0] if len(parts) == 1 else 0


def _resolve_search(query: str) -> tuple[str | None, str | None]:
    """Search YouTube and return `(video_id, title)` of the best playable video,
    preferring actual songs/music videos over 45-minute spoken stories unless requested."""
    if not _REQUESTS_OK:
        return None, None
    _BAD_UI_TITLES = {
        "search filters", "filters", "youtube", "sign in", "home", "shorts",
        "subscriptions", "history", "watch later",
    }
    q_low = (query or "").lower().strip()
    q_tokens = [t for t in re.split(r"\W+", q_low) if len(t) >= 2]
    wants_long_story = any(
        w in q_low for w in ("podcast", "audiobook", "bedtime story", "ঘুমের গল্প", "full movie", "1 hour", "lecture")
    )
    try:
        r = requests.get(
            "https://www.youtube.com/results?search_query=" + quote(query),
            headers=HEADERS, timeout=12,
        )
        html = r.text
        candidates: list[tuple[int, int, str, str]] = []
        for idx, vr_m in enumerate(re.finditer(r'"videoRenderer":\{"videoId":"([A-Za-z0-9_-]{11})"', html)):
            if idx >= 8:
                break
            vid = vr_m.group(1)
            if not vid:
                continue
            block = html[vr_m.start(): vr_m.start() + 9500]
            title = ""
            tm_runs = re.search(r'"title":\{"runs":\[\{"text":"' + _YT_STR_PAT + r'"', block)
            if tm_runs:
                title = _unescape_yt_json_str(tm_runs.group(1))
            if not title:
                tm_simple = re.search(r'"title":\{"simpleText":"' + _YT_STR_PAT + r'"', block)
                if tm_simple:
                    title = _unescape_yt_json_str(tm_simple.group(1))
            if title and title.lower().strip() in _BAD_UI_TITLES:
                title = ""

            dur_m = re.search(r'"lengthText":\{(?:"accessibility":\{[^}]+\},)?"simpleText":"([0-9:]+)"', block)
            dur_sec = _parse_yt_duration_sec(dur_m.group(1)) if dur_m else 0

            score = max(0, 20 - idx * 3)
            t_low = title.lower()
            for tok in q_tokens:
                if tok in t_low:
                    score += 8
            if not wants_long_story:
                if 95 <= dur_sec <= 540:
                    score += 18  # Music track sweet-spot (1.5m - 9m)
                elif dur_sec >= 1200:
                    score -= 22  # Avoid 20m+ bedtime stories / compilations when user asked for a song
                if any(k in t_low for k in ("official", "song", "music", "lyric", "audio", "গান")):
                    score += 14
                if any(k in t_low for k in ("ঘুমের গল্প", "bedtime story", "horror story", "রূপকথার গল্প")):
                    score -= 28

            candidates.append((score, -idx, vid, title or query))

        if candidates:
            candidates.sort(reverse=True)
            _, _, best_vid, best_title = candidates[0]
            _PLAYER_STATE["last_query"] = query
            return best_vid, best_title


        m = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', html)
        if not m:
            return None, None
        vid = m.group(1)
        block = html[m.start(): m.start() + 3500]
        tm = re.search(r'"title":\{"runs":\[\{"text":"' + _YT_STR_PAT + r'"', block)
        cand_title = _unescape_yt_json_str(tm.group(1)) if tm else ""
        if cand_title.lower().strip() in _BAD_UI_TITLES:
            cand_title = ""
        return vid, (cand_title or query)
    except Exception as e:
        print(f"[YouTube] ⚠️ Search resolve failed: {e}")
        return None, None


def _extract_video_id(url: str) -> str | None:
    patterns = [r"(?:v=|\/v\/|youtu\.be\/|\/embed\/|\/shorts\/)([A-Za-z0-9_-]{11})"]
    for pattern in patterns:
        match = re.search(pattern, url or "")
        if match:
            return match.group(1)
    return None


def _is_valid_youtube_url(url: str) -> bool:
    return bool(re.search(r"(youtube\.com|youtu\.be)", url or ""))


def _ask_for_url(prompt_text: str = "YouTube video URL:") -> str | None:
    try:
        import tkinter as tk
        from tkinter import simpledialog

        root = tk._default_root
        if root is None:
            root = tk.Tk()
            try:
                from core.ui.window_chrome import apply_window_chrome
                apply_window_chrome(root, "Sonu AI")
            except Exception:
                pass
            root.withdraw()

        url = simpledialog.askstring("SonuAI", prompt_text, parent=root)
        return url.strip() if url else None
    except Exception as e:
        print(f"[YouTube] ⚠️ URL dialog failed: {e}")
        return None


def _get_transcript(video_id: str) -> str | None:
    if not _TRANSCRIPT_OK:
        return None
    try:
        transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)
        transcript = None
        try:
            transcript = transcript_list.find_manually_created_transcript(
                ["en", "bn", "hi", "tr", "de", "fr", "es", "it", "pt", "ru", "ja", "ko", "ar", "zh"]
            )
        except Exception:
            pass
        if transcript is None:
            try:
                transcript = transcript_list.find_generated_transcript(
                    ["en", "bn", "hi", "tr", "de", "fr", "es", "it", "pt", "ru", "ja", "ko", "ar", "zh"]
                )
            except Exception:
                for t in transcript_list:
                    transcript = t
                    break
        if transcript is None:
            return None
        fetched = transcript.fetch()
        return " ".join(entry["text"] for entry in fetched)
    except Exception as e:
        print(f"[YouTube] ⚠️ Transcript fetch failed: {e}")
        return None


def _summarize_with_gemini(transcript: str, video_url: str) -> str:
    from agent import _genai_compat as genai

    genai.configure(api_key=_get_api_key())
    model = genai.GenerativeModel(
        model_name="gemini-3.5-flash-lite",
        system_instruction=(
            "You are SonuAI, a sharp and efficient AI assistant. "
            "Summarize YouTube video transcripts clearly and concisely. "
            "Structure: 1-sentence overview, then 3-5 key points. "
            "Be direct. Match the language of the transcript."
        ),
    )
    max_chars = 80000
    truncated = transcript[:max_chars] + ("..." if len(transcript) > max_chars else "")
    response = model.generate_content(
        f"Please summarize this YouTube video transcript:\n\n{truncated}"
    )
    return response.text.strip()


def _save_to_notepad(content: str, video_url: str) -> str:
    from datetime import datetime

    ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"youtube_summary_{ts}.txt"
    desktop  = Path.home() / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    filepath = desktop / filename

    header = (
        f"SonuAI — YouTube Summary\n"
        f"{'─' * 50}\n"
        f"URL    : {video_url}\n"
        f"Date   : {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
        f"{'─' * 50}\n\n"
    )
    filepath.write_text(header + content, encoding="utf-8")

    system = platform.system()
    open_fn = {
        "Windows": lambda p: subprocess.Popen(["notepad.exe", str(p)]),
        "Darwin":  lambda p: subprocess.Popen(["open", "-t", str(p)]),
        "Linux":   lambda p: subprocess.Popen(["xdg-open", str(p)]),
    }
    opener = open_fn.get(system)
    if opener:
        opener(filepath)
    return str(filepath)


def _scrape_video_info(video_id: str) -> dict:
    if not _REQUESTS_OK:
        return {}
    url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        r    = requests.get(url, headers=HEADERS, timeout=12)
        html = r.text
        info = {}
        title_match = re.search(r'"title":\{"runs":\[\{"text":"' + _YT_STR_PAT + r'"', html)
        if title_match:
            info["title"] = _unescape_yt_json_str(title_match.group(1))
        channel_match = re.search(r'"ownerChannelName":"' + _YT_STR_PAT + r'"', html)
        if channel_match:
            info["channel"] = _unescape_yt_json_str(channel_match.group(1))
        views_match = re.search(r'"viewCount":"(\d+)"', html)
        if views_match:
            info["views"] = f"{int(views_match.group(1)):,}"
        duration_match = re.search(r'"lengthSeconds":"(\d+)"', html)
        if duration_match:
            secs = int(duration_match.group(1))
            info["duration"] = f"{secs // 60}:{secs % 60:02d}"
        likes_match = re.search(r'"label":"([0-9,]+ likes)"', html)
        if likes_match:
            info["likes"] = likes_match.group(1)
        return info
    except Exception as e:
        print(f"[YouTube] ⚠️ Info scrape failed: {e}")
        return {}


def _scrape_trending(region: str = "IN", max_results: int = 8) -> list[dict]:
    if not _REQUESTS_OK:
        return []
    url = f"https://www.youtube.com/feed/trending?gl={region.upper()}"
    try:
        r    = requests.get(url, headers=HEADERS, timeout=12)
        html = r.text
        titles   = re.findall(r'"title":\{"runs":\[\{"text":"' + _YT_STR_PAT + r'"\}\]', html)
        channels = re.findall(r'"ownerText":\{"runs":\[\{"text":"' + _YT_STR_PAT + r'"', html)
        results, seen = [], set()
        for i, raw_title in enumerate(titles):
            title = _unescape_yt_json_str(raw_title)
            if title in seen or len(title) < 5:
                continue
            seen.add(title)
            channel = _unescape_yt_json_str(channels[i]) if i < len(channels) else "Unknown"
            results.append({"rank": len(results) + 1, "title": title, "channel": channel})
            if len(results) >= max_results:
                break
        return results
    except Exception as e:
        print(f"[YouTube] ⚠️ Trending scrape failed: {e}")
        return []


def _handle_play(parameters: dict, player) -> str:
    """Play ONE specific video strictly inside Sonu's Pure `iFrame` Video Player:
    - Hosted on `127.0.0.1:<port>/player?v=<id>` with a `100vw × 100vh` `<iframe>`
      so ONLY the video plays — zero sidebar videos, zero comments, zero search bar!
    - If a music label restricts `/embed/` (onError 101/150), auto-recovers inside
      the exact same window with Full-Viewport Video-Only CSS Isolation + Ad-Shield.
    """
    query = (parameters.get("query") or parameters.get("url") or "").strip()
    if not query:
        return "Please tell me what song or video you'd like to play."

    if player:
        player.write_log(f"[YouTube] Player: {query}")

    vid = _extract_video_id(query)
    title = None
    if not vid:
        vid, title = _resolve_search(query)
    if not vid:
        return (f"I couldn't find a YouTube video for \"{query}\". "
                "Try naming the song differently.")

    shown = title or query

    with _PLAY_LOCK:
        seq = int(_PLAYER_STATE.get("seq", 0)) + 1
        _PLAYER_STATE["seq"] = seq
        _PLAYER_STATE["video_id"] = vid
        _PLAYER_STATE["title"] = shown
        _PLAYER_STATE["paused"] = False
        # Guarantee every newly requested song starts audible & unmuted!
        _PLAYER_STATE["muted"] = False
        if int(_PLAYER_STATE.get("volume", 100)) <= 0:
            _PLAYER_STATE["volume"] = 100
        target_url = _iframe_player_url(vid, seq=seq)

        if _cdp_switch_track_in_place(target_url, seq):
            print(f"[YouTube] 🔁 Switched in-place inside pure iFrame player → \"{shown}\"")
            return f"Now playing: {shown}"

        _close_previous_player()
        engine = _open_player_window(target_url, seq=seq)
        print(f"[YouTube] ▶ Playing \"{shown}\" in pure iFrame player ({engine})")
        return f"Now playing: {shown}"


def _handle_pause_resume(parameters: dict, player, speak=None) -> str:
    act = (parameters.get("action") or "pause").lower().strip()
    is_pause = (act == "pause")
    _PLAYER_STATE["paused"] = is_pause
    ws = _cdp_find_page_ws(int(_ACTIVE_CDP_PORT or 0))
    if not ws:
        # Fallback: If user is playing YouTube in Firefox/Chrome/Edge directly (`01-34-11.log`),
        # toggle system media play/pause cleanly instead of failing!
        try:
            import pyautogui as _pg_yt
            _pg_yt.FAILSAFE = False
            _pg_yt.press("playpause")
            return "Toggled YouTube / media play-pause on active browser."
        except Exception:
            return "No active YouTube player window is open right now."
    js = (
        "(() => { "
        "const f = document.getElementById('yt-iframe'); "
        "if (f && f.contentWindow) { f.contentWindow.postMessage(JSON.stringify({event:'command',func:'pauseVideo',args:[]}),'*'); } "
        "const v = document.querySelector('video'); if (v) v.pause(); "
        "})();"
        if is_pause else
        "(() => { "
        "const f = document.getElementById('yt-iframe'); "
        "if (f && f.contentWindow) { f.contentWindow.postMessage(JSON.stringify({event:'command',func:'playVideo',args:[]}),'*'); } "
        "const v = document.querySelector('video'); if (v) { v.muted=false; v.play(); } "
        "})();"
    )
    _ws_send_command(ws, [{"id": 9, "method": "Runtime.evaluate", "params": {"expression": js, "userGesture": True}}])
    return "Paused YouTube playback." if is_pause else "Resumed YouTube playback."


def _stop_player() -> str:
    """Direct programmatic helper used by close_app('Sonu Player') and internal shutdown."""
    return _handle_stop({}, None)


def _handle_stop(parameters: dict, player, speak=None) -> str:
    """Stop playback and close the single YouTube player window."""
    with _PLAY_LOCK:
        _PLAYER_STATE["seq"] = int(_PLAYER_STATE.get("seq", 0)) + 1
        _PLAYER_STATE["video_id"] = ""
        _PLAYER_STATE["title"] = "Stopped"
        _PLAYER_STATE["paused"] = False
        _close_previous_player()
    if player:
        player.write_log("[YouTube] Player stopped & closed.")
    return "Stopped the YouTube player."


def _handle_summarize(parameters: dict, player, speak) -> str:
    if not _TRANSCRIPT_OK:
        return "youtube-transcript-api is not installed. Run: pip install youtube-transcript-api"

    url = (parameters.get("url") or "").strip() or _ask_for_url("Please paste the YouTube video URL:")
    if not url:
        return "No URL provided, sir. Summary cancelled."
    if not _is_valid_youtube_url(url):
        return "That doesn't appear to be a valid YouTube URL, sir."

    video_id = _extract_video_id(url)
    if not video_id:
        return "Could not extract video ID from that URL, sir."

    if player:
        player.write_log(f"[YouTube] Summarizing: {url}")
    if speak:
        speak("Fetching the transcript now, sir. One moment.")

    transcript = _get_transcript(video_id)
    if not transcript:
        return "I couldn't retrieve a transcript for that video, sir."

    if speak:
        speak("Transcript retrieved. Generating summary now.")

    try:
        summary = _summarize_with_gemini(transcript, url)
    except Exception as e:
        return f"Summary generation failed, sir: {e}"

    if speak:
        speak(summary)

    if parameters.get("save", False):
        saved_path = _save_to_notepad(summary, url)
        return f"Summary complete and saved to Desktop: {saved_path}"
    return summary


def _handle_get_info(parameters: dict, player, speak) -> str:
    url = parameters.get("url", "").strip() or _ask_for_url("Please paste the YouTube video URL:")
    if not url or not _is_valid_youtube_url(url):
        return "Please provide a valid YouTube URL, sir."

    video_id = _extract_video_id(url)
    if not video_id:
        return "Could not extract video ID, sir."

    if player:
        player.write_log(f"[YouTube] Getting info: {url}")

    info = _scrape_video_info(video_id)
    if not info:
        return "Could not retrieve video information, sir."

    lines = [f"{k.capitalize()}: {info[k]}" for k in ("title", "channel", "views", "duration", "likes") if k in info]
    result = "\n".join(lines)
    if speak:
        speak(f"Here's the video info, sir. {result.replace(chr(10), '. ')}")
    return result


def _handle_trending(parameters: dict, player, speak) -> str:
    region = parameters.get("region", "IN").upper()
    if player:
        player.write_log(f"[YouTube] Trending: {region}")
    trending = _scrape_trending(region=region, max_results=8)
    if not trending:
        return f"Could not fetch trending videos for region {region}, sir."

    lines = [f"Top trending videos in {region}:"] + [
        f"{item['rank']}. {item['title']} — {item['channel']}" for item in trending
    ]
    result = "\n".join(lines)
    if speak:
        spoken = "Here are the top trending videos, sir. " + ". ".join(
            f"Number {v['rank']}: {v['title']} by {v['channel']}" for v in trending[:3]
        )
        speak(spoken)
    return result


def _handle_ad_shield(parameters: dict, player, speak=None) -> str:
    act = (parameters.get("action") or "skip_ad").lower().strip()
    if act in ("ad_free_off", "disable_ad_shield"):
        set_ad_shield(False)
        return "YouTube Ad-Shield disabled."
    set_ad_shield(True)
    ws = _cdp_find_page_ws(int(_ACTIVE_CDP_PORT or 0))
    if ws:
        try:
            _arm_cdp_ad_shield(ws)
        except Exception:
            pass
    return "YouTube Ad-Shield active — ads are automatically blocked and skipped."


def is_player_active() -> bool:
    """True when Sonu's dedicated YouTube player currently has an open window or track."""
    proc = _ACTIVE_PLAYER_PROC
    if proc is not None:
        try:
            if proc.poll() is None:
                return True
        except Exception:
            pass
    return bool(_PLAYER_STATE.get("video_id"))


def _apply_os_player_audio(vol: int, muted: bool) -> bool:
    """Adjust Windows Audio Mixer session for the dedicated player process tree via pycaw."""
    if platform.system() != "Windows":
        return False
    try:
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass
        from pycaw.pycaw import AudioUtilities

        proc = _ACTIVE_PLAYER_PROC
        player_pids: set[int] = set()
        if proc is not None and getattr(proc, "pid", None):
            root_pid = int(proc.pid)
            player_pids.add(root_pid)
            try:
                import psutil
                for ch in psutil.Process(root_pid).children(recursive=True):
                    player_pids.add(int(ch.pid))
            except Exception:
                pass

        sessions = AudioUtilities.GetAllSessions()
        matched = []
        for sess in sessions:
            try:
                sp = sess.Process
                if not sp:
                    continue
                if player_pids and int(sp.pid) in player_pids:
                    matched.append(sess)
            except Exception:
                continue

        if not matched:
            for sess in sessions:
                try:
                    pname = (sess.Process and sess.Process.name().lower()) or ""
                    if any(b in pname for b in ("chrome", "msedge", "brave", "opera")):
                        matched.append(sess)
                except Exception:
                    continue

        if not matched:
            return False

        scalar = max(0.0, min(1.0, float(vol) / 100.0))
        mute_flag = 1 if (muted or vol <= 0) else 0
        for sess in matched:
            sess.SimpleAudioVolume.SetMasterVolume(scalar, None)
            sess.SimpleAudioVolume.SetMute(mute_flag, None)
        return True
    except Exception:
        return False


def set_player_volume(
    level: int | None = None,
    delta: int | None = None,
    mute: bool | None = None,
) -> tuple[bool, str]:
    """Control Sonu's Pure iFrame YouTube player's volume (0-100) and mute state
    across all 3 layers: (1) localhost /state + YouTube IFrame postMessage API,
    (2) immediate CDP Runtime.evaluate, and (3) Windows pycaw audio session."""
    cur_vol = int(_PLAYER_STATE.get("volume", 100))
    cur_muted = bool(_PLAYER_STATE.get("muted", False))

    if level is not None:
        new_vol = max(0, min(100, int(level)))
        new_muted = (new_vol == 0) if mute is None else bool(mute)
    elif delta is not None:
        base = 0 if cur_muted else cur_vol
        new_vol = max(0, min(100, base + int(delta)))
        new_muted = (new_vol == 0) if mute is None else bool(mute)
    elif mute is not None:
        new_vol = cur_vol if cur_vol > 0 else 50
        new_muted = bool(mute)
    else:
        return False, "No volume change specified."

    _PLAYER_STATE["volume"] = new_vol
    _PLAYER_STATE["muted"] = new_muted

    js = (
        "(() => { "
        f"const vol = {new_vol}; const muted = {'true' if new_muted else 'false'}; "
        "window.__sonuTargetVolume = vol / 100.0; window.__sonuTargetMuted = muted; "
        "const f = document.getElementById('yt-iframe'); "
        "if (f && f.contentWindow) { "
        "  f.contentWindow.postMessage(JSON.stringify({event:'command',func:'setVolume',args:[vol]}),'*'); "
        "  f.contentWindow.postMessage(JSON.stringify({event:'command',func: (muted || vol <= 0) ? 'mute' : 'unMute',args:[]}),'*'); "
        "} "
        "const v = document.querySelector('video'); "
        "if (v) { v.volume = Math.max(0, Math.min(1, vol / 100.0)); v.muted = (muted || vol <= 0); } "
        "})();"
    )
    targets = _cdp_find_all_player_ws(int(_ACTIVE_CDP_PORT or 0))
    if not targets:
        ws_single = _cdp_find_page_ws(int(_ACTIVE_CDP_PORT or 0))
        if ws_single:
            targets = [ws_single]
    cdp_ok = False
    for ws in targets:
        try:
            if _ws_send_command(
                ws,
                [{"id": 12, "method": "Runtime.evaluate", "params": {"expression": js, "userGesture": True}}],
            ):
                cdp_ok = True
        except Exception:
            pass

    os_ok = _apply_os_player_audio(new_vol, new_muted)
    active = is_player_active() or cdp_ok or os_ok

    if new_muted and mute is True and level is None and delta is None:
        return active, "Muted the YouTube player."
    if not new_muted and mute is False and level is None and delta is None:
        return active, f"Unmuted the YouTube player ({new_vol}%)."
    return active, f"YouTube player volume set to {new_vol}%."


def _handle_volume(parameters: dict, player, speak=None) -> str:
    act = (parameters.get("action") or "set_volume").lower().strip()
    raw_val = parameters.get("volume")
    if raw_val is None:
        for k in ("value", "level", "volume_level", "percent"):
            if parameters.get(k) is not None:
                raw_val = parameters.get(k)
                break

    step = 15
    if raw_val is not None:
        try:
            parsed = int(float(str(raw_val).replace("%", "").strip()))
        except Exception:
            parsed = None
    else:
        parsed = None

    if act == "mute":
        _, msg = set_player_volume(mute=True)
        return msg
    if act == "unmute":
        _, msg = set_player_volume(mute=False)
        return msg
    if act in ("volume_up", "louder", "increase_volume"):
        _, msg = set_player_volume(delta=parsed if (parsed is not None and parsed <= 30) else step)
        return msg
    if act in ("volume_down", "quieter", "decrease_volume"):
        _, msg = set_player_volume(delta=-(parsed if (parsed is not None and parsed <= 30) else step))
        return msg
    if parsed is None:
        parsed = 50
    _, msg = set_player_volume(level=parsed)
    return msg


_ACTION_MAP = {
    "play":            _handle_play,
    "pause":           _handle_pause_resume,
    "resume":          _handle_pause_resume,
    "stop":            _handle_stop,
    "close":           _handle_stop,
    "volume":          _handle_volume,
    "set_volume":      _handle_volume,
    "volume_set":      _handle_volume,
    "volume_up":       _handle_volume,
    "louder":          _handle_volume,
    "volume_down":     _handle_volume,
    "quieter":         _handle_volume,
    "mute":            _handle_volume,
    "unmute":          _handle_volume,
    "skip_ad":         _handle_ad_shield,
    "ad_free_on":      _handle_ad_shield,
    "ad_free_off":     _handle_ad_shield,
    "summarize":       _handle_summarize,
    "get_info":        _handle_get_info,
    "trending":        _handle_trending,
}


_LAST_PLAY_CALL: dict[str, object] = {"query": "", "ts": 0.0, "result": ""}


def youtube_video(
    parameters:     dict,
    response=None,
    player=None,
    session_memory=None,
    speak=None,
) -> str:
    params = parameters or {}
    action = params.get("action", "play").lower().strip()

    # BUG-09c Fix: Debounce identical duplicate `play` calls fired within 3.0s
    # (prevents Gemini Live double-launching the same YouTube video twice in one turn!)
    if action == "play":
        q_sig = str(params.get("query") or params.get("url") or params.get("topic") or "").strip().lower()
        now_t = time.monotonic()
        if q_sig and q_sig == _LAST_PLAY_CALL["query"] and (now_t - float(_LAST_PLAY_CALL["ts"])) < 3.0:
            return str(_LAST_PLAY_CALL["result"] or f"Already playing '{q_sig}', sir.")

    if player:
        player.write_log(f"[YouTube] Action: {action}")

    print(f"[YouTube] ▶️ Action: {action}  Params: {params}")

    handler = _ACTION_MAP.get(action)
    if handler is None:
        return (f"Unknown YouTube action: '{action}'. Available: play, pause, resume, "
                "stop, set_volume, volume_up, volume_down, mute, unmute, summarize, get_info, trending.")

    try:
        if action == "play":
            res_play = handler(params, player) or "Done."
            q_sig = str(params.get("query") or params.get("url") or params.get("topic") or "").strip().lower()
            _LAST_PLAY_CALL.update({"query": q_sig, "ts": time.monotonic(), "result": res_play})
            return res_play
        return handler(params, player, speak) or "Done."
    except Exception as e:
        print(f"[YouTube] ❌ Error in {action}: {e}")
        return f"YouTube {action} failed, sir: {e}"
