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
        "Chrome/141.0.0.0 Safari/537.36"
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

# (The old Chromium network-layer ad-block patterns were removed with the
# native-player migration: in-video ads are served by YouTube itself and the
# native page suppresses related videos / autoplay upsells instead.)


def _get_api_key() -> str:
    from api_keys import next_key
    return next_key()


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
<title>Sonu AI • YouTube Player</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { width: 100vw; height: 100vh; overflow: hidden; background: #000000; font-family: "Segoe UI", sans-serif; }
  #yt-iframe { position: fixed; left: 0; right: 0; top: 0; bottom: 52px; width: 100vw; height: calc(100vh - 52px); border: 0; display: block; background: #000000; }
  #sonu-video { position: fixed; left: 0; right: 0; top: 0; bottom: 52px; width: 100vw; height: calc(100vh - 52px); border: 0; display: none; background: #000000; z-index: 1; }
  #sonu-bar { position: fixed; left: 0; right: 0; bottom: 0; height: 52px; display: flex; align-items: center; gap: 10px; padding: 0 12px; background: rgba(12, 10, 18, 0.94); border-top: 1px solid rgba(244, 114, 182, 0.35); color: #f8fafc; z-index: 10; }
  #sonu-bar .ttl { font-size: 12px; font-weight: 700; color: #f472b6; letter-spacing: 0.4px; white-space: nowrap; max-width: 240px; overflow: hidden; text-overflow: ellipsis; }
  #sonu-bar button { background: #2a2438; color: #f8fafc; border: 1px solid rgba(244, 114, 182, 0.4); border-radius: 8px; min-width: 36px; height: 34px; padding: 0 10px; font-size: 15px; cursor: pointer; }
  #sonu-bar button:hover { background: #3b2f52; }
  #sonu-bar input[type=range] { accent-color: #f472b6; cursor: pointer; }
  #seek { flex: 1; }
  #vol { width: 96px; }
  #times { font-size: 11px; color: #cbd5e1; min-width: 92px; text-align: center; font-variant-numeric: tabular-nums; }
</style>
</head>
<body>
<iframe
  id="yt-iframe"
  allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; fullscreen"
  allowfullscreen
  referrerpolicy="strict-origin-when-cross-origin"
></iframe>
<video id="sonu-video" playsinline preload="auto"></video>
<div id="sonu-bar">
  <span class="ttl" id="sonu-title">SONU&nbsp;AI</span>
  <button id="btn-play" title="Play / Pause">▶</button>
  <input id="seek" type="range" min="0" max="1000" value="0">
  <span id="times">0:00 / 0:00</span>
  <button id="btn-mute" title="Mute / Unmute">🔊</button>
  <input id="vol" type="range" min="0" max="100" value="100">
  <button id="btn-fs" title="Fullscreen">⛶</button>
  <button id="btn-close" title="Close player">✕</button>
</div>
<script>
(() => {
  const frame = document.getElementById("yt-iframe");
  const videoEl = document.getElementById("sonu-video");
  let playMode = "embed";  // "embed" (iframe) | "video" (direct stream)
  const qs = new URLSearchParams(location.search);
  let curVid = qs.get("v") || "";
  let curSeq = parseInt(qs.get("seq") || "0", 10);
  let curPaused = false;
  let curVol = 100;
  let curMuted = false;
  let lastState = -1, curTime = 0, durTime = 0, endedSent = false, seeking = false;
  let firstDur = 0, adSkipArmed = false, adSkipDone = false;
  let gotInfo = false, loadToken = 0, streamRetryDone = false;  // v3.0.0: one fresh-stream retry before giving up
  const triedVids = new Set();
  const originParam = encodeURIComponent(location.origin);
  const $ = (id) => document.getElementById(id);

  function loadIframe(vid) {
    if (!vid) return;
    curVid = vid;
    endedSent = false;
    lastState = -1; curTime = 0; durTime = 0;
    firstDur = 0; adSkipArmed = false; adSkipDone = false;
    gotInfo = false;
    hideFallback();
    setMode("embed");
    armPlayWatchdog(vid);
    frame.src = "https://www.youtube-nocookie.com/embed/" + encodeURIComponent(vid)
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
    if (playMode === "video") {
      try {
        videoEl.volume = Math.max(0, Math.min(1, curVol / 100));
        videoEl.muted = curMuted || curVol <= 0;
      } catch (_) {}
      return;
    }
    ytCmd("setVolume", [curVol]);
    ytCmd(curMuted || curVol <= 0 ? "mute" : "unMute");
  }

  function setMode(m) {
    playMode = m;
    if (m === "video") {
      try { ytCmd("pauseVideo"); } catch (_) {}
      frame.style.display = "none";
      videoEl.style.display = "block";
    } else {
      try { videoEl.pause(); } catch (_) {}
      videoEl.style.display = "none";
      frame.style.display = "block";
    }
  }

  function cmdPlay() {
    if (playMode === "video") {
      const p = videoEl.play();
      if (p && p.catch) p.catch(() => {
        try { videoEl.muted = true; } catch (_) {}
        const p2 = videoEl.play();
        if (p2 && p2.catch) p2.catch(() => {});
      });
    } else {
      ytCmd("playVideo");
    }
  }

  function cmdPause() {
    if (playMode === "video") {
      try { videoEl.pause(); } catch (_) {}
    } else {
      ytCmd("pauseVideo");
    }
  }

  function cmdSeek(t) {
    if (playMode === "video") {
      try { videoEl.currentTime = Number(t) || 0; } catch (_) {}
    } else {
      ytCmd("seekTo", [Number(t) || 0, true]);
    }
  }

  function hideFallback() {
    try {
      const el = document.getElementById("sonu-fallback");
      if (el) el.remove();
    } catch (_) {}
  }

  function showFallbackOverlay(vid) {
    hideFallback();
    const w = "https://www.youtube.com/watch?v=" + encodeURIComponent(vid);
    const ov = document.createElement("div");
    ov.id = "sonu-fallback";
    ov.innerHTML = "<div style='display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:100%;height:100%;background:#07080d;color:#f8fafc;font-family:Segoe UI,sans-serif;gap:12px;text-align:center;padding:20px;'>"
      + "<div style='font-size:19px;font-weight:700;'>Video did not start in the player</div>"
      + "<div style='font-size:13px;color:#94a3b8;max-width:520px;'>Tap Play once, retry the player, or open it on YouTube — the video itself is fine.</div>"
      + "<div style='display:flex;gap:10px;'>"
      + "<button id='sonu-fb-play' style='background:#e5094f;color:#fff;border:0;font-weight:700;font-size:13px;padding:10px 18px;border-radius:9px;cursor:pointer;'>▶ Play</button>"
      + "<button id='sonu-fb-retry' style='background:#2a2438;color:#f8fafc;border:1px solid rgba(244,114,182,0.4);font-weight:700;font-size:13px;padding:10px 18px;border-radius:9px;cursor:pointer;'>⟳ Retry player</button>"
      + "<a id='sonu-fb-open' href='" + w + "' target='_self' style='background:#2a2438;color:#f8fafc;border:1px solid rgba(244,114,182,0.4);font-weight:700;font-size:13px;padding:10px 18px;border-radius:9px;cursor:pointer;text-decoration:none;'>Open on YouTube ↗</a>"
      + "</div></div>";
    ov.style.cssText = "position:fixed;left:0;right:0;top:0;bottom:52px;z-index:9;background:#000;";
    document.body.appendChild(ov);
    const bp = document.getElementById("sonu-fb-play");
    if (bp) bp.addEventListener("click", () => { curMuted = false; cmdPlay(); applyAudioState(); });
    const br = document.getElementById("sonu-fb-retry");
    if (br) br.addEventListener("click", () => { hideFallback(); loadIframe(vid); });
  }

  // Autoplay policies can leave an embed paused at 0:00 with no visible
  // error. Retry playVideo a few times after each load, assist on the
  // first pointer press anywhere in the shell, and only if the player
  // never reports ANY state, show the visible fallback (never a silent
  // black window). Blocked-embedding videos still take the verified-
  // alternative path first — this overlay is a last resort.
  function armPlayWatchdog(vid) {
    const token = ++loadToken;
    setTimeout(() => {
      if (token !== loadToken || vid !== curVid) return;
      let tries = 0;
      const retry = setInterval(() => {
        if (token !== loadToken || lastState === 1 || lastState === 0) { clearInterval(retry); return; }
        if (++tries > 8) {
          clearInterval(retry);
          if (!gotInfo && lastState === -1 && playMode === "embed") {
            // The embed never reported anything (blocked/slow/policy):
            // fall back to the direct stream of the SAME video before
            // ever showing a dead-end overlay.
            tryStream(vid).then((ok) => { if (!ok) showFallbackOverlay(vid); });
          }
          return;
        }
        ytCmd("playVideo"); ytCmd("unMute");
      }, 1200);
    }, 3000);
  }

  function fmt(s) {
    s = Math.max(0, Math.floor(s || 0));
    const m = Math.floor(s / 60), r = s % 60;
    return m + ":" + (r < 10 ? "0" : "") + r;
  }

  function paint() {
    try {
      $("btn-play").textContent = (lastState === 1) ? "❚❚" : "▶";
      if (!seeking && durTime > 0) $("seek").value = String(Math.round(1000 * curTime / durTime));
      $("times").textContent = fmt(curTime) + " / " + fmt(durTime);
      $("vol").value = String(curVol);
      $("btn-mute").textContent = (curMuted || curVol <= 0) ? "🔇" : "🔊";
    } catch (_) {}
  }

  async function handleTrackEnded() {
    if (playMode === "embed" && adSkipArmed) { adSkipArmed = false; return; }  // an ad ending is not the track ending
    if (endedSent) return;
    endedSent = true;
    try { if (playMode === "video") { videoEl.pause(); } else { ytCmd("stopVideo"); } } catch (_) {}
    if (playMode === "embed") frame.src = "about:blank";
    document.body.innerHTML = "<div style='display:flex;flex-direction:column;align-items:center;justify-content:center;height:100vh;background:#07080d;color:#f8fafc;font-family:Segoe UI,sans-serif;gap:10px;'><div style='font-size:20px;font-weight:700;'>✓ Playback Completed</div><div style='font-size:13px;color:#94a3b8;'>Single-Track Mode — Stopped cleanly (No Auto-Next)</div></div>";
    try { await fetch("/ended", { method: "POST" }); } catch (_) {}
    setTimeout(() => { window.close(); }, 900);
  }

  function armVideoWatchdog(vid) {
    const token = ++loadToken;
    setTimeout(() => {
      if (token !== loadToken || vid !== curVid || playMode !== "video") return;
      if (lastState !== 1 && videoEl.readyState < 2) {
        // v3.0.0: a picked stream can still fail (expired/throttled
        // URL, ffmpeg hiccup) — re-extract FRESH once and retry
        // before showing the dead "did not start" overlay.
        if (!streamRetryDone) {
          streamRetryDone = true;
          tryStream(vid, true);
          armVideoWatchdog(vid);
          return;
        }
        showFallbackOverlay(vid);
      }
    }, 8000);
  }

  // Direct-stream playback for embedding-blocked videos: ask the
  // local server for a playable URL (yt-dlp), then play it in the
  // <video> element with the same Sonu control bar driving it.
  async function tryStream(vid, fresh) {
    if (!vid) return false;
    if (!fresh) streamRetryDone = false;
    try {
      const r = await fetch("/stream_info?vid=" + encodeURIComponent(vid) + (fresh ? "&fresh=1" : ""), { cache: "no-store" });
      if (!r.ok) return false;
      const st = await r.json();
      let src = "";
      if (st.mode === "file" && st.url) src = st.url;
      else if (st.mode === "proxy") src = "/stream_proxy?vid=" + encodeURIComponent(vid);
      if (!src) return false;
      setMode("video");
      try { videoEl.removeAttribute("src"); videoEl.load(); } catch (_) {}
      videoEl.src = src;
      applyAudioState();
      armVideoWatchdog(vid);
      cmdPlay();
      return true;
    } catch (_) {
      return false;
    }
  }

  videoEl.addEventListener("loadedmetadata", () => {
    if (videoEl.duration && isFinite(videoEl.duration)) {
      durTime = videoEl.duration;
      if (!firstDur) firstDur = durTime;
    }
    gotInfo = true;
    hideFallback();
    paint();
  });
  videoEl.addEventListener("timeupdate", () => {
    curTime = videoEl.currentTime || 0;
    if (videoEl.duration && isFinite(videoEl.duration)) durTime = videoEl.duration;
    paint();
  });
  videoEl.addEventListener("play", () => { lastState = 1; paint(); });
  videoEl.addEventListener("playing", () => { lastState = 1; gotInfo = true; hideFallback(); paint(); });
  videoEl.addEventListener("pause", () => { if (lastState === 1) lastState = 2; paint(); });
  videoEl.addEventListener("ended", () => { lastState = 0; handleTrackEnded(); });
  videoEl.addEventListener("error", () => {
    // v3.0.0: dead direct-stream URL (403/expired) — retry once fresh.
    if (playMode !== "video" || !curVid || !videoEl.getAttribute("src")) return;
    if (!streamRetryDone) {
      streamRetryDone = true;
      tryStream(curVid, true);
      armVideoWatchdog(curVid);
    }
  });

  async function handleEmbedBlocked(vid) {
    if (triedVids.has(vid)) { showBlockedOverlay(vid); return; }
    triedVids.add(vid);
    // v2.9.9: before hunting for another upload, play THIS video via
    // its direct stream (owners who block embedding still allow
    // plain playback) — inside Sonu's own window, same controls.
    if (await tryStream(vid)) return;
    // v3.2.8: one fresh re-extraction before giving up on this upload
    // (a transient network/extraction hiccup should not kill the track).
    if (await tryStream(vid, true)) return;
    try {
      const r = await fetch("/embed_blocked?vid=" + encodeURIComponent(vid)
        + "&tried=" + encodeURIComponent([...triedVids].join(",")), { cache: "no-store" });
      const st = await r.json();
      if (st && st.video_id && st.video_id !== vid && !triedVids.has(st.video_id)) {
        loadIframe(st.video_id);
        return;
      }
    } catch (_) {}
    showBlockedOverlay(vid);
  }

  function showBlockedOverlay(vid) {
    const w = "https://www.youtube.com/watch?v=" + encodeURIComponent(vid);
    frame.style.display = "none";
    const ov = document.createElement("div");
    ov.id = "sonu-blocked";
    ov.innerHTML = "<div style='display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:100%;height:100%;background:#07080d;color:#f8fafc;font-family:Segoe UI,sans-serif;gap:12px;text-align:center;padding:20px;'>"
      + "<div style='font-size:19px;font-weight:700;'>This video blocks playback inside apps</div>"
      + "<div style='font-size:13px;color:#94a3b8;max-width:520px;'>The owner disabled embedding, so Sonu cannot play it in the clean player. No other upload matched either.</div>"
      + "<div style='display:flex;gap:10px;'>"
      + "<a href='" + w + "' target='_self' style='background:#e5094f;color:#fff;text-decoration:none;font-weight:700;font-size:13px;padding:10px 18px;border-radius:9px;'>▶ Play on YouTube</a>"
      + "<button id='sonu-blocked-close' style='background:#2a2438;color:#f8fafc;border:1px solid rgba(244,114,182,0.4);font-weight:700;font-size:13px;padding:10px 18px;border-radius:9px;cursor:pointer;'>✕ Close player</button>"
      + "</div></div>";
    ov.style.cssText = "position:fixed;left:0;right:0;top:0;bottom:52px;z-index:9;background:#000;";
    document.body.appendChild(ov);
    const cb = document.getElementById("sonu-blocked-close");
    if (cb) cb.addEventListener("click", () => { try { fetch("/close", { method: "POST" }); } catch (_) {} });
  }

  window.sonuPlayer = {
    play: () => cmdPlay(),
    pause: () => cmdPause(),
    seekTo: (s) => cmdSeek(Number(s) || 0),
    setVolume: (v) => { curVol = Math.max(0, Math.min(100, Math.round(Number(v) || 0))); applyAudioState(); paint(); },
    mute: () => { curMuted = true; applyAudioState(); paint(); },
    unMute: () => { curMuted = false; applyAudioState(); paint(); },
    loadVideoById: (id) => loadIframe(id),
    getPlayerState: () => lastState,
    getCurrentTime: () => curTime,
    getDuration: () => durTime,
  };
  window.sonuLoad = (vid) => loadIframe(vid);

  window.addEventListener("message", (ev) => {
    if (!ev.data || typeof ev.data !== "string") return;
    let msg;
    try { msg = JSON.parse(ev.data); } catch (_) { return; }
    if (msg.event === "onReady") {
      applyAudioState();
      if (!curPaused) cmdPlay();
    } else if (msg.infoDelivery && msg.info) {
      gotInfo = true;
      hideFallback();
      const info = msg.info;
      if (typeof info.playerState === "number") {
        lastState = info.playerState;
        if (lastState === 0) { handleTrackEnded(); return; }
      }
      if (typeof info.currentTime === "number") curTime = info.currentTime;
      if (typeof info.duration === "number" && info.duration > 0) {
        durTime = info.duration;
        if (!firstDur) firstDur = info.duration;
        // Best-effort pre-roll ad skip: on a long video, a sudden short
        // "duration" is an ad rather than the track — seek past it once.
        if (!adSkipDone && firstDur > 180 && info.duration >= 5 && info.duration <= 60 && info.duration < firstDur * 0.5) {
          adSkipArmed = true;
        } else if (info.duration === firstDur) {
          adSkipArmed = false;
        }
        if (adSkipArmed && info.duration > 0 && (info.currentTime || 0) >= 3) {
          adSkipArmed = false; adSkipDone = true;
          ytCmd("seekTo", [Math.max(0, info.duration - 0.1), true]);
        }
      }
      paint();
    } else if (msg.event === "onStateChange") {
      lastState = msg.info;
      if (msg.info === 0) { handleTrackEnded(); return; }
      paint();
    } else if (msg.event === "onError" || (msg.info && typeof msg.info === "number")) {
      const code = typeof msg.info === "number" ? msg.info : msg.data;
      if ([100, 101, 150, 153].includes(code) && curVid) {
        handleEmbedBlocked(curVid);
      }
    }
  });

  document.addEventListener("pointerdown", () => {
    if (!curPaused && lastState !== 1 && lastState !== 0) {
      curMuted = false; cmdPlay(); applyAudioState();
    }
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

  $("btn-play").addEventListener("click", () => {
    if (lastState === 1) { cmdPause(); } else { curMuted = false; cmdPlay(); applyAudioState(); }
  });
  $("btn-mute").addEventListener("click", () => {
    curMuted = !curMuted;
    applyAudioState();
    paint();
  });
  $("btn-fs").addEventListener("click", () => {
    try {
      if (document.fullscreenElement) { document.exitFullscreen(); }
      else { document.documentElement.requestFullscreen(); }
    } catch (_) {}
  });
  $("btn-close").addEventListener("click", () => {
    try { fetch("/close", { method: "POST" }); } catch (_) {}
    try { window.close(); } catch (_) {}
  });
  const seekEl = $("seek");
  seekEl.addEventListener("input", () => { seeking = true; });
  seekEl.addEventListener("change", () => {
    const v = Number(seekEl.value) / 1000;
    if (durTime > 0) cmdSeek(v * durTime);
    seeking = false;
  });
  $("vol").addEventListener("input", (e) => {
    curVol = Math.max(0, Math.min(100, parseInt(e.target.value, 10) || 0));
    if (curVol > 0 && curMuted) curMuted = false;
    applyAudioState();
    paint();
  });

  document.addEventListener("keydown", (e) => {
    try {
      if (e.target && e.target.tagName === "INPUT" && e.target.type !== "range") return;
      const k = (e.key || "").toLowerCase();
      if (k === " " || k === "k") {
        e.preventDefault();
        if (lastState === 1) cmdPause(); else { curMuted = false; cmdPlay(); applyAudioState(); }
      } else if (k === "arrowright") {
        cmdSeek(curTime + 10);
      } else if (k === "arrowleft") {
        cmdSeek(Math.max(0, curTime - 10));
      } else if (k === "arrowup") {
        e.preventDefault(); curVol = Math.min(100, curVol + 10); applyAudioState(); paint();
      } else if (k === "arrowdown") {
        e.preventDefault(); curVol = Math.max(0, curVol - 10); applyAudioState(); paint();
      } else if (k === "m") {
        curMuted = !curMuted; applyAudioState(); paint();
      } else if (k === "f") {
        $("btn-fs").click();
      }
    } catch (_) {}
  });

  if (curVid) loadIframe(curVid);
  paint();

  setInterval(async () => {
    try {
      const r = await fetch("/state", { cache: "no-store" });
      if (!r.ok) return;
      const st = await r.json();
      try { if (st.title) $("sonu-title").textContent = st.title; } catch (_) {}
      if (typeof st.volume === "number" && st.volume !== curVol) {
        curVol = Math.max(0, Math.min(100, Math.round(st.volume)));
        applyAudioState();
      }
      if (Boolean(st.muted) !== curMuted) {
        curMuted = Boolean(st.muted);
        applyAudioState();
      }
      if (st.video_id && (st.video_id !== curVid || st.seq > curSeq)) {
        curSeq = st.seq;
        curPaused = false;
        loadIframe(st.video_id);
      } else if (Boolean(st.paused) !== curPaused) {
        curPaused = Boolean(st.paused);
        if (curPaused) cmdPause(); else cmdPlay();
      }
      paint();
    } catch (_) {}
  }, 260);
})();
</script>
</body>
</html>
"""



# ── Direct-stream playback for embedding-blocked videos (v2.9.9) ──────
# Owners can disable iframe embedding (embed error 150) — most music-
# label uploads do exactly that, so an embed-only player can NEVER play
# them (device report: "YouTube player still plays nothing"). The fix
# plays the SAME video inside Sonu's own player window via a direct
# stream URL extracted with yt-dlp: single-file MP4s go straight into
# the <video> element; split audio/video pairs are merged on the fly
# by the bundled ffmpeg and piped through /stream_proxy. The window
# stays Sonu's own pywebview window — never a system browser.
_STREAM_CACHE: dict[str, tuple[dict, float]] = {}
_STREAM_CACHE_LOCK = threading.Lock()
_STREAM_CACHE_TTL = 900.0


def _pick_stream_formats(formats, allow_proxy: bool = True) -> dict:
    """Choose playable stream(s) from yt-dlp format dicts (pure).

    v3.2.6: when a split adaptive pair is STRICTLY taller than the best
    muxed single (the innertube ANDROID list: 360p muxed + 1080p
    adaptive), prefer the proxy pair — but only when the caller says
    ffmpeg is available (`allow_proxy`); otherwise the muxed single
    keeps playback working. Audio-only lists (music) fall back to the
    best audio file instead of "none"."""
    cands = []
    for f in formats or []:
        if not isinstance(f, dict):
            continue
        url = str(f.get("url") or "")
        if not url.startswith("http"):
            continue
        vcodec = str(f.get("vcodec") or "none").lower()
        acodec = str(f.get("acodec") or "none").lower()
        try:
            height = int(f.get("height") or 0)
        except Exception:
            height = 0
        try:
            tbr = float(f.get("tbr") or 0)
        except Exception:
            tbr = 0.0
        cands.append({
            "url": url, "ext": str(f.get("ext") or "").lower(),
            "height": height, "tbr": tbr,
            "has_v": vcodec not in ("", "none"),
            "has_a": acodec not in ("", "none"),
            "headers": f.get("http_headers") or {},
        })
    singles = [c for c in cands if c["has_v"] and c["has_a"]]
    best_single = None
    if singles:
        def _skey(c):
            return (0 if c["ext"] == "mp4" else 1,
                    0 if (720 >= c["height"] > 0) else 1,
                    -min(c["height"], 1080))
        best_single = sorted(singles, key=_skey)[0]
    videos = [c for c in cands if c["has_v"] and not c["has_a"]]
    audios = [c for c in cands if c["has_a"] and not c["has_v"]]
    best_pair = None
    if videos and audios:
        def _vkey(c):
            return (0 if c["ext"] in ("mp4", "m4v") else 1,
                    0 if c["height"] <= 1080 else 1, -c["height"])
        def _akey(c):
            return (0 if c["ext"] in ("m4a", "mp4") else 1, -c["tbr"])
        best_pair = (sorted(videos, key=_vkey)[0], sorted(audios, key=_akey)[0])
    if best_pair is not None:
        _pv, _pa = best_pair
        if (best_single is None or not allow_proxy
                or _pv["height"] > best_single["height"]):
            if best_single is None or allow_proxy:
                hdrs = dict(_pv["headers"] or {})
                hdrs.update(_pa["headers"] or {})
                return {"mode": "proxy", "video_url": _pv["url"],
                        "audio_url": _pa["url"], "headers": hdrs}
    if best_single is not None:
        return {"mode": "file", "url": best_single["url"],
                "headers": best_single["headers"]}
    if best_pair is not None:
        _pv, _pa = best_pair
        hdrs = dict(_pv["headers"] or {})
        hdrs.update(_pa["headers"] or {})
        return {"mode": "proxy", "video_url": _pv["url"],
                "audio_url": _pa["url"], "headers": hdrs}
    if audios:
        def _akey2(c):
            return (0 if c["ext"] in ("m4a", "mp4") else 1, -c["tbr"])
        _a = sorted(audios, key=_akey2)[0]
        return {"mode": "file", "url": _a["url"], "headers": _a["headers"]}
    return {"mode": "none"}


def _ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg

        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and os.path.isfile(p):
            return p
    except Exception:
        pass
    import shutil

    return shutil.which("ffmpeg") or "ffmpeg"


def _ffmpeg_available() -> bool:
    """True only when an ffmpeg binary really exists on this machine
    (v3.2.6) — `_ffmpeg_exe()` falls back to the bare name "ffmpeg",
    which is truthy even when nothing is installed. The stream picker
    uses this to decide whether the adaptive proxy path is safe."""
    try:
        import shutil as _sh

        p = _ffmpeg_exe()
        return bool(p and (os.path.isfile(p) or _sh.which(p)))
    except Exception:
        return False


def _headers_arg(headers) -> str:
    parts = [f"{k}: {v}" for k, v in (headers or {}).items() if v]
    return "\r\n".join(parts) + ("\r\n" if parts else "")


def _proxy_cmd(video_url: str, audio_url: str, headers=None) -> list[str]:
    """ffmpeg argv: merge the split pair into fragmented MP4 on stdout."""
    h = _headers_arg(headers)
    cmd = [_ffmpeg_exe(), "-hide_banner", "-loglevel", "error"]
    if h:
        cmd += ["-headers", h]
    cmd += ["-i", str(video_url)]
    if h:
        cmd += ["-headers", h]
    cmd += ["-i", str(audio_url),
            "-map", "0:v:0", "-map", "1:a:0", "-c", "copy",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof+faststart",
            "-f", "mp4", "pipe:1"]
    return cmd


_STREAM_FAIL_LOGGED: set[str] = set()


def _log_stream_fail(vid: str, where: str, exc: Exception) -> None:
    """One loud line per video (v3.0.0: v2.9.9 swallowed every
    extraction exception, which is why the player 'just never
    started' on device with zero diagnosable trace)."""
    try:
        if vid in _STREAM_FAIL_LOGGED:
            return
        _STREAM_FAIL_LOGGED.add(vid)
        print(f"[YouTube] stream extraction failed ({where}) for {vid}: "
              f"{type(exc).__name__}: {str(exc)[:180]}")
    except Exception:
        pass


# Innertube JS-less player clients (v3.2.8). The bundle ships no JS
# runtime, so WEB-client cipher solving is impossible; yt-dlp itself
# falls back to these direct-URL clients when no JS runtime exists
# (versions/params mirrored from yt-dlp 2026.12). v3.2.7 and older
# used a single ANDROID 19.09.37 context that YouTube now rejects
# outright (LOGIN_REQUIRED / empty streamingData), which is why
# embedding-blocked videos silently never played on device.
_INNERTUBE_PLAYER_CLIENTS = (
    {"id": 101, "name": "VISIONOS",
     "ua": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 15_7_3) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) "
            "Version/26.0 Safari/605.1.15"),
     "client": {"clientName": "VISIONOS", "clientVersion": "1.02",
                "deviceMake": "Apple", "deviceModel": "RealityDevice17,1",
                "osName": "visionOS", "osVersion": "26.5.23O471",
                "hl": "en", "gl": "US"}},
    {"id": 28, "name": "ANDROID_VR",
     "ua": ("com.google.android.apps.youtube.vr.oculus/1.65.10 "
            "(Linux; U; Android 12L; eureka-user "
            "Build/SQ3A.220605.009.A1) gzip"),
     "client": {"clientName": "ANDROID_VR", "clientVersion": "1.65.10",
                "deviceMake": "Oculus", "deviceModel": "Quest 3",
                "androidSdkVersion": 32, "osName": "Android",
                "osVersion": "12L", "hl": "en", "gl": "US"}},
    {"id": 3, "name": "ANDROID",
     "ua": ("com.google.android.youtube/21.26.364 "
            "(Linux; U; Android 11) gzip"),
     "client": {"clientName": "ANDROID", "clientVersion": "21.26.364",
                "androidSdkVersion": 30, "osName": "Android",
                "osVersion": "11", "hl": "en", "gl": "US"}},
    {"id": 5, "name": "IOS",
     "ua": ("com.google.ios.youtube/21.26.4 "
            "(iPhone16,2; U; CPU iOS 18_3_2 like Mac OS X;)"),
     "client": {"clientName": "IOS", "clientVersion": "21.26.4",
                "deviceMake": "Apple", "deviceModel": "iPhone16,2",
                "osName": "iPhone", "osVersion": "18.3.2.22D82",
                "hl": "en", "gl": "US"}},
)
_INNERTUBE_UA = _INNERTUBE_PLAYER_CLIENTS[2]["ua"]


def _innertube_formats(video_id: str) -> list[dict]:
    """Format dicts from the innertube JS-less client ladder (v3.2.8).

    Clients return DIRECT media URLs with no JS signature solving;
    the first client answering playability OK with usable URLs wins.
    Every rejection (stale client, LOGIN_REQUIRED, cipher-only list)
    is logged once per video so a dead ladder is visible in the log
    instead of the old silent "player starts nothing".
    """
    import requests

    key = "AIzaSyAO_FJ2SlqU8QSTEHLGCilw_Y9_11qcW8Q"
    reasons: list[str] = []
    for _c in _INNERTUBE_PLAYER_CLIENTS:
        payload = {
            "context": {"client": dict(_c["client"])},
            "videoId": str(video_id),
            "playbackContext": {"contentPlaybackContext": {"vis": 0}},
            "racyCheckOk": True, "contentCheckOk": True,
        }
        try:
            r = requests.post(
                f"https://www.youtube.com/youtubei/v1/player?key={key}",
                json=payload, timeout=12,
                headers={"User-Agent": _c["ua"],
                         "Content-Type": "application/json",
                         "X-YouTube-Client-Name": str(_c["id"]),
                         "X-YouTube-Client-Version":
                             _c["client"]["clientVersion"]})
            r.raise_for_status()
            data = r.json() or {}
        except Exception as e:
            reasons.append(f"{_c['name']}: {type(e).__name__}")
            continue
        _ps = data.get("playabilityStatus") or {}
        _status = str(_ps.get("status") or "")
        sd = data.get("streamingData") or {}
        _raw = (list(sd.get("formats") or [])
                + list(sd.get("adaptiveFormats") or []))
        _usable = [f for f in _raw if isinstance(f, dict)
                   and str(f.get("url") or "").startswith("http")]
        if _status and _status != "OK":
            reasons.append(
                f"{_c['name']}: {_status} "
                f"{str(_ps.get('reason') or '')[:60]}".strip())
            continue
        if not _usable:
            reasons.append(
                f"{_c['name']}: no direct urls ({len(_raw)} ciphered/none)")
            continue
        out: list[dict] = []
        for f in _raw:
            if not isinstance(f, dict):
                continue
            mime = str(f.get("mimeType") or "")
            parts = mime.split(";")[0].split("/")
            maintype = parts[0].strip().lower() if parts else ""
            ext = parts[-1].strip().lower() if parts else ""
            has_v = maintype == "video"
            # Muxed formats carry audioChannels/audioQuality; adaptive
            # video-only formats carry neither.
            has_a = (maintype == "audio" or "audioChannels" in f
                     or bool(f.get("audioQuality")))
            try:
                bitrate = float(f.get("bitrate") or 0)
            except Exception:
                bitrate = 0.0
            try:
                height = int(f.get("height") or 0)
            except Exception:
                height = 0
            out.append({
                "url": str(f.get("url") or ""), "ext": ext,
                "height": height, "tbr": bitrate / 1000.0,
                "vcodec": "video" if has_v else "none",
                "acodec": "audio" if has_a else "none",
                "http_headers": {"User-Agent": _c["ua"]},
            })
        return out
    _log_stream_fail(str(video_id), "innertube-ladder",
                     RuntimeError("; ".join(reasons)[:180]
                                  or "no client answered"))
    return []

def _extract_streams(video_id: str, fresh: bool = False) -> dict:
    """Stream URLs for one video (cached; never raises).

    v3.0.0 chain: yt-dlp with the ANDROID player client first (its
    URLs need no JS signature solving), innertube ANDROID fallback
    second, failures logged loudly once per video. ``fresh=True``
    bypasses the cache (JS watchdog retry after a dead stream).
    """
    vid = str(video_id or "").strip()
    if not vid:
        return {"mode": "none"}
    now = time.time()
    if not fresh:
        with _STREAM_CACHE_LOCK:
            hit = _STREAM_CACHE.get(vid)
            if hit and hit[1] > now:
                return dict(hit[0])
    picked: dict = {"mode": "none"}
    try:
        import yt_dlp

        opts = {"quiet": True, "no_warnings": True, "noplaylist": True,
                "socket_timeout": 15, "retries": 2, "extract_flat": False,
                "extractor_args": {"youtube": {
                    "player_client": ["visionos", "android_vr", "android", "ios"]}}}
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(_watch_clean_url(vid), download=False)
        picked = _pick_stream_formats(
            (info or {}).get("formats") or [],
            allow_proxy=_ffmpeg_available())
        if picked.get("mode") == "none" and (info or {}).get("url"):
            picked = {"mode": "file", "url": str(info["url"]),
                      "headers": info.get("http_headers") or {}}
        if picked.get("mode") != "none" and not picked.get("headers"):
            picked["headers"] = (info or {}).get("http_headers") or {}
    except Exception as e:
        _log_stream_fail(vid, "yt-dlp", e)
    if picked.get("mode") == "none":
        try:
            picked = _pick_stream_formats(
                _innertube_formats(vid), allow_proxy=_ffmpeg_available())
        except Exception as e:
            _log_stream_fail(vid, "innertube", e)
    ttl = _STREAM_CACHE_TTL if picked.get("mode") != "none" else 45.0
    with _STREAM_CACHE_LOCK:
        _STREAM_CACHE[vid] = (dict(picked), now + ttl)
    return picked

def _serve_stream_proxy(handler, video_id: str) -> None:
    """Pipe an ffmpeg-merged MP4 for one embedding-blocked video."""
    info = _extract_streams(video_id)
    if info.get("mode") != "proxy":
        try:
            handler.send_response(409)
            handler.send_header("Cache-Control", "no-store")
            handler.end_headers()
        except Exception:
            pass
        return
    cmd = _proxy_cmd(info.get("video_url", ""), info.get("audio_url", ""),
                     info.get("headers"))
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
    except Exception:
        try:
            handler.send_response(502)
            handler.end_headers()
        except Exception:
            pass
        return

    # v3.0.0: ffmpeg stderr was DEVNULL — merge failures (403s, dead
    # URLs) were completely invisible. Drain + log the first lines.
    def _drain_ffmpeg_stderr() -> None:
        try:
            if proc.stderr is not None:
                _n = 0
                for _line in proc.stderr:
                    _n += 1
                    if _n <= 4:
                        print("[YouTubeProxy] ffmpeg: "
                              + _line.decode("utf-8", "replace").strip()[:200])
                    if _n > 200:
                        break
        except Exception:
            pass

    threading.Thread(target=_drain_ffmpeg_stderr, daemon=True,
                     name="SonuFFmpegLog").start()
    try:
        handler.send_response(200)
        handler.send_header("Content-Type", "video/mp4")
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        if proc.stdout is not None:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                handler.wfile.write(chunk)
                handler.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass
    except Exception:
        pass
    finally:
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            _rc = proc.wait(timeout=3)
            if _rc != 0:
                print(f"[YouTubeProxy] ffmpeg exited {_rc} for {video_id} "
                      "(ffmpeg stderr lines above)")
        except Exception:
            pass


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
                if parsed.path == "/close":
                    self.send_response(200)
                    self.end_headers()
                    threading.Timer(0.15, _close_native_window).start()
                    return
                if parsed.path == "/ended":
                    _PLAYER_STATE["paused"] = True
                    self.send_response(200)
                    self.end_headers()
                    def _auto_kill():
                        global _ACTIVE_PLAYER_PROC
                        with _PLAY_LOCK:
                            _ACTIVE_PLAYER_PROC = None
                        _close_native_window()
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
                if parsed.path == "/embed_blocked":
                    _qs = parse_qs(parsed.query)
                    _vid = (_qs.get("vid") or [""])[0]
                    _tried = set(filter(None, (_qs.get("tried") or [""])[0].split(",")))
                    _alt = _find_embeddable_alternative(_vid, exclude=_tried)
                    payload = json.dumps({"video_id": _alt or ""}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                if parsed.path == "/stream_info":
                    _qs = parse_qs(parsed.query)
                    _vid = (_qs.get("vid") or [""])[0]
                    _fresh = (_qs.get("fresh") or [""])[0] in ("1", "true")
                    payload = json.dumps(
                        _extract_streams(_vid, fresh=_fresh)).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                if parsed.path == "/stream_proxy":
                    _vid = (parse_qs(parsed.query).get("vid") or [""])[0]
                    _serve_stream_proxy(self, _vid)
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

def set_ad_shield(enabled: bool = True) -> bool:
    """Ad-shield preference flag. The native player page already suppresses
    related videos and autoplay upsells; ads inside the video itself are
    served by YouTube and cannot be removed by any player."""
    _PLAYER_STATE["ad_shield"] = bool(enabled)
    return _PLAYER_STATE["ad_shield"]



def _native_switch_track(video_id: str, seq: int = 0) -> bool:
    """Switch the already-open native player to a new video in place."""
    try:
        from core.media.native_window import get_native_window

        win = get_native_window()
        if not win.is_open():
            return False
        return win.evaluate(
            "window.sonuLoad && window.sonuLoad(%s)" % json.dumps(str(video_id or ""))
        )
    except Exception:
        return False



def _close_native_window() -> None:
    """Close Sonu's native YouTube player window (if open)."""
    try:
        from core.media.native_window import get_native_window

        get_native_window().close()
    except Exception:
        pass


def _close_previous_player() -> None:
    """Close Sonu's native YouTube player window (single-window rule)."""
    global _ACTIVE_PLAYER_PROC, _ACTIVE_CDP_PORT
    _ACTIVE_PLAYER_PROC = None
    _ACTIVE_CDP_PORT = 0
    _close_native_window()



def _open_player_window(url: str, seq: int = 0) -> str:
    """Open Sonu's OWN native YouTube player window (never a system browser)."""
    from core.media.native_window import get_native_window

    ok, err = get_native_window().show(
        url, title="Sonu AI • YouTube", width=1100, height=680
    )
    if not ok:
        raise RuntimeError(err or "Native YouTube player window could not start")
    return "native"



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


def _search_candidates(query: str, limit: int = 6) -> list[tuple[str, str]]:
    """Ordered (video_id, title) candidates from a YouTube search scrape."""
    if not _REQUESTS_OK or not (query or "").strip():
        return []
    try:
        r = requests.get(
            "https://www.youtube.com/results?search_query=" + quote(query),
            headers=HEADERS, timeout=12,
        )
        html = r.text
    except Exception:
        return []
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for m in re.finditer(r'"videoRenderer":\{"videoId":"([A-Za-z0-9_-]{11})"', html):
        vid = m.group(1)
        if vid in seen:
            continue
        seen.add(vid)
        block = html[m.start(): m.start() + 9500]
        tm = re.search(r'"title":\{"runs":\[\{"text":"' + _YT_STR_PAT + r'"', block)
        title = _unescape_yt_json_str(tm.group(1)) if tm else ""
        out.append((vid, title))
        if len(out) >= limit:
            break
    if not out:
        try:
            return _search_candidates_innertube(query, limit=limit)
        except Exception:
            return out
    return out


_INNERTUBE_KEY = "AIzaSyA8eiZmM1FaDVjRy-df2KTyQ_vz_yYM39w"


def _search_candidates_innertube(query: str, limit: int = 6) -> list[tuple[str, str]]:
    """YouTube search via the InnerTube JS-less client ladder — no
    cookies/session, so it survives the consent/bot walls that empty
    the HTML scrape (v3.2.8: ANDROID 19.09.37 is rejected by YouTube
    now; the ladder walks ANDROID → ANDROID_VR → VISIONOS until one
    answers with results).
    """
    if not _REQUESTS_OK or not (query or "").strip():
        return []
    _parse_order = (_INNERTUBE_PLAYER_CLIENTS[2],   # ANDROID
                    _INNERTUBE_PLAYER_CLIENTS[1],   # ANDROID_VR
                    _INNERTUBE_PLAYER_CLIENTS[0])   # VISIONOS
    for _c in _parse_order:
        try:
            r = requests.post(
                "https://www.youtube.com/youtubei/v1/search?key=" + _INNERTUBE_KEY,
                json={
                    "context": {"client": dict(_c["client"])},
                    "query": query,
                },
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": _c["ua"],
                    "X-YouTube-Client-Name": str(_c["id"]),
                    "X-YouTube-Client-Version":
                        _c["client"]["clientVersion"],
                },
                timeout=12,
            )
            data = r.json()
        except Exception:
            continue
        out: list[tuple[str, str]] = []
        seen: set[str] = set()

        def _walk(o) -> None:
            if len(out) >= limit:
                return
            if isinstance(o, dict):
                vr = o.get("videoRenderer")
                if isinstance(vr, dict):
                    vid = str(vr.get("videoId") or "")
                    title = ""
                    runs = ((vr.get("title") or {}).get("runs") or [])
                    if runs:
                        title = str(runs[0].get("text") or "")
                    if vid and vid not in seen:
                        seen.add(vid)
                        out.append((vid, title or query))
                for _v in o.values():
                    _walk(_v)
            elif isinstance(o, list):
                for _v in o:
                    _walk(_v)

        try:
            _walk(data)
        except Exception:
            pass
        if out:
            return out
    return []



_EMBED_CACHE: dict[str, tuple[bool, float]] = {}


def _is_embeddable(vid: str):
    """True/False = embeddable per YouTube oEmbed; None = unknown (network).

    oEmbed answers 200 for embeddable videos and 401/403 for videos whose
    owner disabled embedding — a cheap, reliable probe that lets the
    player pick a playable upload BEFORE hitting the blocked overlay.
    """
    vid = str(vid or "").strip()
    if not vid:
        return None
    hit = _EMBED_CACHE.get(vid)
    if hit is not None and (time.monotonic() - hit[1]) < 600:
        return hit[0]
    verdict = None
    if not _REQUESTS_OK:
        return None
    try:
        r = requests.get(
            "https://www.youtube.com/oembed?url="
            + quote(f"https://www.youtube.com/watch?v={vid}")
            + "&format=json",
            headers=HEADERS, timeout=6,
        )
        if r.status_code == 200:
            verdict = True
        elif r.status_code in (401, 403):
            verdict = False
    except Exception:
        verdict = None
    if verdict is not None:
        _EMBED_CACHE[vid] = (verdict, time.monotonic())
    return verdict


def _find_embeddable_alternative(blocked_vid: str, exclude=None) -> str | None:
    """Next upload of the same title worth trying in the embed.

    v2.9.5 trial chain: the player JS asks again after every embed
    error with the full tried-list, so candidates are walked in order
    (oEmbed-verified first, then unverified/False ones). On networks
    where oEmbed bot-walls every probe (401), the earlier
    verified-only logic returned None and showed the dead overlay
    even though perfectly embeddable uploads existed — now the embed
    attempt itself is the probe, and the chain only ends when the
    candidate list is truly exhausted."""
    blocked = str(blocked_vid or "").strip()
    title = str(_PLAYER_STATE.get("title") or "").strip()
    if not title:
        return None
    skip = {blocked} | {str(x).strip() for x in (exclude or set()) if str(x).strip()}
    variants: list[str] = []
    clean = re.split(r"\s*[|\u2013\u2014\-]\s*", title)[0].strip()
    for cand in (clean, title):
        if cand and cand not in variants:
            variants.append(cand)
    ordered: list[str] = []
    seen: set[str] = set()
    for query in variants:
        for vid, _ttl in _search_candidates(query, limit=8):
            if vid and vid not in seen:
                seen.add(vid)
                ordered.append(vid)
    fresh = [v for v in ordered if v not in skip]
    if not fresh:
        return None
    for vid in fresh:
        if _is_embeddable(vid) is True:
            return vid
    return fresh[0]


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
            # Prefer the best-ranked EMBEDDABLE upload (oEmbed probe) so
            # label-blocked videos are skipped up front instead of dying
            # on the in-shell blocked overlay (v2.9.5).
            picked = candidates[0]
            for cand in candidates[:4]:
                if _is_embeddable(cand[2]) is True:
                    picked = cand
                    break
            _, _, best_vid, best_title = picked
            _PLAYER_STATE["last_query"] = query
            return best_vid, best_title


        m = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', html)
        if not m:
            # v3.2.8: the HTML results page bot-walled/empty — fall
            # back to the innertube search ladder instead of telling
            # the user nothing was found.
            try:
                _cands2 = _search_candidates(query, limit=6)
            except Exception:
                _cands2 = []
            if _cands2:
                _picked2 = _cands2[0]
                for _vid2, _ttl2 in _cands2[:4]:
                    if _is_embeddable(_vid2) is True:
                        _picked2 = (_vid2, _ttl2)
                        break
                _PLAYER_STATE["last_query"] = query
                return _picked2[0], (_picked2[1] or query)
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

        if _native_switch_track(vid, seq):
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
    if not is_player_active():
        return "No active YouTube player window is open right now."
    try:
        from core.media.native_window import get_native_window

        fn = "pause" if is_pause else "play"
        get_native_window().evaluate(f"window.sonuPlayer && window.sonuPlayer.{fn}()")
    except Exception:
        pass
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
    return (
        "YouTube Ad-Shield on — Sonu's native player suppresses related "
        "videos and autoplay upsells. Ads inside the video itself are "
        "served by YouTube and cannot be removed."
    )



def is_player_active() -> bool:
    """True when Sonu's native YouTube player window/track is active."""
    try:
        from core.media.native_window import get_native_window

        if get_native_window().is_open():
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
    native_ok = False
    try:
        from core.media.native_window import get_native_window

        native_ok = bool(get_native_window().evaluate(js))
    except Exception:
        pass

    os_ok = _apply_os_player_audio(new_vol, new_muted)
    active = is_player_active() or native_ok or os_ok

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
