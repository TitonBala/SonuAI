"""actions/sonu_video_player.py — Sonu Pro Cinema Player (v2.3.0).

Dedicated Advanced Built-In Video & Audio Workstation for Sonu AI:
  • ALWAYS opens local/project/downloaded videos & songs inside Sonu's own sleek
    standalone Rose-Obsidian Cinema App Window (reusing a single instance — NEVER
    spawning multiple OS players or random browser tabs).
  • Pro Features: HTTP 206 Byte-Range instant seeking, WebAudio 200% Volume Booster,
    Live 24-Band Frequency Spectrum HUD, Speed Control (0.5x–2x), Frame-Step, Fullscreen.
  • STRICT SINGLE-ITEM RULE: Plays ONLY the 1 requested video/song (`loop=false`,
    `autoplayNext=false`). The moment playback finishes (`ended`), it stops cleanly
    and auto-closes the player window — NEVER auto-advancing to another track/video!
"""
from __future__ import annotations

import json
import mimetypes
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote, urlparse

MEDIA_VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v", ".wmv", ".flv", ".mpeg"}
MEDIA_AUDIO_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac", ".opus"}
ALL_SONU_PLAYER_EXTS = MEDIA_VIDEO_EXTS | MEDIA_AUDIO_EXTS

_SRV_LOCK = threading.RLock()
_HTTPD: Optional[ThreadingHTTPServer] = None
_SRV_PORT: int = 0
_PLAYER_PROC: Optional[subprocess.Popen] = None

_STATE: dict[str, Any] = {
    "seq": 0,
    "media_path": "",
    "title": "",
    "is_audio": False,
    "paused": False,
    "volume": 100,
    "speed": 1.0,
    "seek_to": -1.0,
    "seek_seq": 0,
    "ended": False,
    "auto_close_on_end": True,
}

_PRO_PLAYER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sonu Pro Cinema Player</title>
<style>
  :root {
    --bg: #07080d;
    --glass: rgba(15, 18, 28, 0.86);
    --accent: #f43f7e;
    --accent2: #8b5cf6;
    --txt: #f8fafc;
    --muted: #94a3b8;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; user-select: none; }
  html, body {
    width: 100%; height: 100%; overflow: hidden;
    background: radial-gradient(circle at 50% 25%, #161224 0%, #07080d 75%);
    font-family: "Segoe UI", Inter, system-ui, sans-serif;
    color: var(--txt);
  }
  #stage {
    position: relative; width: 100vw; height: 100vh;
    display: flex; align-items: center; justify-content: center;
  }
  video {
    width: 100%; height: 100%; object-fit: contain; background: #000;
  }
  #top-bar {
    position: absolute; top: 0; left: 0; right: 0;
    padding: 14px 22px;
    background: linear-gradient(180deg, rgba(7,8,13,0.92) 0%, rgba(7,8,13,0) 100%);
    display: flex; align-items: center; justify-content: space-between;
    transition: opacity 0.3s ease; z-index: 20;
  }
  .brand-pill {
    display: inline-flex; align-items: center; gap: 10px;
    background: rgba(244, 63, 126, 0.14);
    border: 1px solid rgba(244, 63, 126, 0.38);
    padding: 5px 13px; border-radius: 999px;
    font-size: 12px; font-weight: 700; letter-spacing: 0.5px; color: #fda4af;
  }
  #media-title {
    font-size: 14px; font-weight: 600; color: #f1f5f9;
    max-width: 56vw; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .single-lock {
    font-size: 11px; font-weight: 700; color: #34d399;
    background: rgba(16, 185, 129, 0.12);
    border: 1px solid rgba(52, 211, 153, 0.34);
    padding: 4px 11px; border-radius: 999px;
  }
  #viz-canvas {
    position: absolute; bottom: 84px; left: 50%; transform: translateX(-50%);
    width: min(640px, 86vw); height: 74px; pointer-events: none; opacity: 0.85; z-index: 12;
  }
  #hud {
    position: absolute; bottom: 14px; left: 18px; right: 18px;
    background: var(--glass);
    backdrop-filter: blur(16px);
    border: 1px solid rgba(255,255,255,0.11);
    border-radius: 16px;
    padding: 12px 18px;
    display: flex; flex-direction: column; gap: 9px;
    transition: opacity 0.3s ease; z-index: 20;
    box-shadow: 0 16px 40px rgba(0,0,0,0.55);
  }
  body.idle #top-bar, body.idle #hud { opacity: 0; pointer-events: none; }
  body.idle { cursor: none; }
  #seek-bar {
    width: 100%; accent-color: var(--accent); cursor: pointer; height: 5px;
  }
  .ctrl-row {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
  }
  .btn-group { display: flex; align-items: center; gap: 8px; }
  button, select {
    background: rgba(255,255,255,0.08);
    color: var(--txt);
    border: 1px solid rgba(255,255,255,0.13);
    border-radius: 9px;
    padding: 6px 12px;
    font-size: 12.5px; font-weight: 600; cursor: pointer;
    transition: all 0.15s ease;
  }
  button:hover, select:hover { background: rgba(244, 63, 126, 0.28); border-color: var(--accent); }
  button.primary { background: linear-gradient(135deg, var(--accent), var(--accent2)); border: none; padding: 6px 15px; }
  .time-lbl { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; min-width: 105px; }
  #vol-range { width: 92px; accent-color: var(--accent); cursor: pointer; }
  #ended-overlay {
    position: absolute; inset: 0; background: rgba(7,8,13,0.94);
    display: none; flex-direction: column; align-items: center; justify-content: center;
    gap: 12px; z-index: 40;
  }
  #ended-overlay.show { display: flex; }
  .end-badge {
    font-size: 20px; font-weight: 700; color: #f8fafc;
  }
  .end-sub { font-size: 13px; color: #94a3b8; }
</style>
</head>
<body>
<div id="stage">
  <div id="top-bar">
    <div class="brand-pill">● SONU PRO CINEMA PLAYER</div>
    <div id="media-title">Loading media...</div>
    <div class="single-lock">SINGLE PLAY · NO AUTO-NEXT</div>
  </div>

  <video id="vid" playsinline preload="auto"></video>
  <canvas id="viz-canvas" width="640" height="74"></canvas>

  <div id="hud">
    <input id="seek-bar" type="range" min="0" max="1000" value="0" step="1">
    <div class="ctrl-row">
      <div class="btn-group">
        <button id="btn-play" class="primary">Pause</button>
        <button id="btn-back">-10s</button>
        <button id="btn-fwd">+10s</button>
        <button id="btn-step">Frame +1</button>
        <span class="time-lbl" id="time-txt">00:00 / 00:00</span>
      </div>
      <div class="btn-group">
        <span style="font-size:12px;color:#cbd5e1;" id="vol-lbl">Vol 100%</span>
        <input id="vol-range" type="range" min="0" max="200" value="100">
        <select id="speed-sel">
          <option value="0.5">0.5x</option>
          <option value="0.75">0.75x</option>
          <option value="1" selected>1.0x</option>
          <option value="1.25">1.25x</option>
          <option value="1.5">1.5x</option>
          <option value="2">2.0x</option>
        </select>
        <button id="btn-fs">Fullscreen</button>
        <button id="btn-stop">Close</button>
      </div>
    </div>
  </div>

  <div id="ended-overlay">
    <div class="end-badge">✓ Playback Completed</div>
    <div class="end-sub">Single-Video Mode — Auto-Next is strictly disabled. Closing player...</div>
  </div>
</div>

<script>
(() => {
  const vid = document.getElementById("vid");
  const titleEl = document.getElementById("media-title");
  const seekBar = document.getElementById("seek-bar");
  const btnPlay = document.getElementById("btn-play");
  const btnBack = document.getElementById("btn-back");
  const btnFwd = document.getElementById("btn-fwd");
  const btnStep = document.getElementById("btn-step");
  const btnFs = document.getElementById("btn-fs");
  const btnStop = document.getElementById("btn-stop");
  const volRange = document.getElementById("vol-range");
  const volLbl = document.getElementById("vol-lbl");
  const speedSel = document.getElementById("speed-sel");
  const timeTxt = document.getElementById("time-txt");
  const endedOverlay = document.getElementById("ended-overlay");
  const vizCanvas = document.getElementById("viz-canvas");
  const vctx = vizCanvas.getContext("2d");

  // STRICT SINGLE-PLAY GUARANTEE: Never loop, never queue next!
  vid.loop = false;
  vid.autoplay = true;

  let curSeq = -1;
  let lastSeekSeq = 0;
  let audioCtx = null, gainNode = null, analyser = null, freqData = null;
  let idleTimer = null;

  function fmt(sec) {
    if (!isFinite(sec) || sec < 0) return "00:00";
    const m = Math.floor(sec / 60), s = Math.floor(sec % 60);
    return String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0");
  }

  function ensureAudioGraph() {
    if (audioCtx) return;
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      audioCtx = new AC();
      const src = audioCtx.createMediaElementSource(vid);
      gainNode = audioCtx.createGain();
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 64;
      freqData = new Uint8Array(analyser.frequencyBinCount);
      src.connect(gainNode);
      gainNode.connect(analyser);
      analyser.connect(audioCtx.destination);
    } catch (_) {}
  }

  function setBoostVolume(pct) {
    const p = Math.max(0, Math.min(200, Number(pct) || 100));
    volRange.value = p;
    volLbl.textContent = "Vol " + Math.round(p) + "%";
    if (p <= 100) {
      vid.volume = p / 100;
      if (gainNode) gainNode.gain.value = 1.0;
    } else {
      ensureAudioGraph();
      vid.volume = 1.0;
      if (gainNode) gainNode.gain.value = p / 100;
    }
  }

  function drawSpectrum() {
    requestAnimationFrame(drawSpectrum);
    vctx.clearRect(0, 0, vizCanvas.width, vizCanvas.height);
    if (!analyser || vid.paused || vid.ended) return;
    analyser.getByteFrequencyData(freqData);
    const bars = 24;
    const bw = (vizCanvas.width / bars) - 4;
    for (let i = 0; i < bars; i++) {
      const v = freqData[i] / 255;
      const h = Math.max(3, v * vizCanvas.height * 0.9);
      vctx.fillStyle = `rgba(244, 63, 126, ${0.35 + v * 0.55})`;
      vctx.fillRect(i * (bw + 4), vizCanvas.height - h, bw, h);
    }
  }
  drawSpectrum();

  function loadTrack(seq, title, isAudio) {
    curSeq = seq;
    endedOverlay.classList.remove("show");
    titleEl.textContent = title || "Sonu Media";
    vizCanvas.style.opacity = isAudio ? "0.95" : "0.42";
    vid.src = "/stream?seq=" + seq + "&t=" + Date.now();
    vid.load();
    vid.play().then(() => {
      ensureAudioGraph();
      if (audioCtx && audioCtx.state === "suspended") audioCtx.resume();
    }).catch(() => {});
  }

  vid.addEventListener("play", () => { btnPlay.textContent = "Pause"; });
  vid.addEventListener("pause", () => { btnPlay.textContent = "Play"; });
  vid.addEventListener("timeupdate", () => {
    if (vid.duration > 0) {
      seekBar.value = Math.round((vid.currentTime / vid.duration) * 1000);
      timeTxt.textContent = fmt(vid.currentTime) + " / " + fmt(vid.duration);
    }
  });

  // STRICT SINGLE-VIDEO END HANDLER: Stop immediately & notify Python server to close cleanly!
  vid.addEventListener("ended", async () => {
    vid.pause();
    endedOverlay.classList.add("show");
    try {
      await fetch("/ended?seq=" + curSeq, { method: "POST" });
    } catch (_) {}
    setTimeout(() => { window.close(); }, 950);
  });

  seekBar.addEventListener("input", () => {
    if (vid.duration > 0) vid.currentTime = (seekBar.value / 1000) * vid.duration;
  });
  btnPlay.addEventListener("click", () => { vid.paused ? vid.play() : vid.pause(); });
  btnBack.addEventListener("click", () => { vid.currentTime = Math.max(0, vid.currentTime - 10); });
  btnFwd.addEventListener("click", () => { vid.currentTime = Math.min(vid.duration || 0, vid.currentTime + 10); });
  btnStep.addEventListener("click", () => { vid.pause(); vid.currentTime += (1 / 30); });
  volRange.addEventListener("input", () => setBoostVolume(volRange.value));
  speedSel.addEventListener("change", () => { vid.playbackRate = Number(speedSel.value) || 1.0; });
  btnFs.addEventListener("click", () => {
    if (!document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {});
    else document.exitFullscreen().catch(() => {});
  });
  btnStop.addEventListener("click", async () => {
    vid.pause();
    try { await fetch("/ended?seq=" + curSeq + "&manual=1", { method: "POST" }); } catch (_) {}
    window.close();
  });

  function resetIdle() {
    document.body.classList.remove("idle");
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => { if (!vid.paused) document.body.classList.add("idle"); }, 3200);
  }
  window.addEventListener("mousemove", resetIdle);
  window.addEventListener("keydown", (e) => {
    resetIdle();
    if (e.code === "Space") { e.preventDefault(); vid.paused ? vid.play() : vid.pause(); }
    else if (e.code === "ArrowRight") vid.currentTime += 5;
    else if (e.code === "ArrowLeft") vid.currentTime -= 5;
    else if (e.code === "Escape") btnStop.click();
  });

  setInterval(async () => {
    try {
      const r = await fetch("/state", { cache: "no-store" });
      if (!r.ok) return;
      const st = await r.json();
      if (st.seq > 0 && st.seq !== curSeq) {
        loadTrack(st.seq, st.title, st.is_audio);
      }
      if (st.seek_seq > lastSeekSeq && st.seek_to >= 0) {
        lastSeekSeq = st.seek_seq;
        vid.currentTime = st.seek_to;
      }
      if (typeof st.volume === "number" && Math.abs(st.volume - Number(volRange.value)) >= 2) {
        setBoostVolume(st.volume);
      }
      if (typeof st.speed === "number" && Math.abs(st.speed - vid.playbackRate) > 0.04) {
        vid.playbackRate = st.speed;
        speedSel.value = String(st.speed);
      }
      if (!st.ended) {
        if (st.paused && !vid.paused) vid.pause();
        else if (!st.paused && vid.paused && vid.readyState >= 2) vid.play().catch(() => {});
      }
    } catch (_) {}
  }, 280);
})();
</script>
</body>
</html>
"""


def _terminate_player_proc() -> None:
    global _PLAYER_PROC
    with _SRV_LOCK:
        proc = _PLAYER_PROC
        _PLAYER_PROC = None
    if proc is not None:
        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _ensure_media_server() -> int:
    global _HTTPD, _SRV_PORT
    with _SRV_LOCK:
        if _HTTPD is not None and _SRV_PORT > 0:
            return _SRV_PORT

        class _MediaHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                parsed = urlparse(self.path)
                if parsed.path == "/ended":
                    with _SRV_LOCK:
                        _STATE["ended"] = True
                        _STATE["paused"] = True
                        should_close = bool(_STATE.get("auto_close_on_end", True))
                    self.send_response(200)
                    self.end_headers()
                    if should_close:
                        threading.Timer(0.65, _terminate_player_proc).start()
                    return
                self.send_response(204)
                self.end_headers()

            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path in ("/", "/player"):
                    body = _PRO_PLAYER_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                if parsed.path == "/state":
                    with _SRV_LOCK:
                        payload = json.dumps(
                            {
                                "seq": _STATE["seq"],
                                "title": _STATE["title"],
                                "is_audio": _STATE["is_audio"],
                                "paused": _STATE["paused"],
                                "volume": _STATE["volume"],
                                "speed": _STATE["speed"],
                                "seek_to": _STATE["seek_to"],
                                "seek_seq": _STATE["seek_seq"],
                                "ended": _STATE["ended"],
                            }
                        ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return

                if parsed.path == "/stream":
                    with _SRV_LOCK:
                        mp = str(_STATE.get("media_path") or "")
                    fp = Path(mp) if mp else None
                    if not fp or not fp.is_file():
                        self.send_error(404, "Media not found")
                        return

                    fsize = fp.stat().st_size
                    ctype, _ = mimetypes.guess_type(str(fp))
                    if not ctype:
                        ctype = "video/mp4" if fp.suffix.lower() in MEDIA_VIDEO_EXTS else "audio/mpeg"

                    range_hdr = self.headers.get("Range")
                    start_b = 0
                    end_b = max(0, fsize - 1)
                    status = 200
                    if range_hdr and range_hdr.startswith("bytes="):
                        m = re.match(r"bytes=(\d*)-(\d*)", range_hdr)
                        if m:
                            if m.group(1):
                                start_b = min(fsize - 1, int(m.group(1)))
                            if m.group(2):
                                end_b = min(fsize - 1, int(m.group(2)))
                            status = 206

                    length = max(0, end_b - start_b + 1)
                    self.send_response(status)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Accept-Ranges", "bytes")
                    if status == 206:
                        self.send_header("Content-Range", f"bytes {start_b}-{end_b}/{fsize}")
                    self.send_header("Content-Length", str(length))
                    self.end_headers()

                    try:
                        with open(fp, "rb") as f:
                            f.seek(start_b)
                            rem = length
                            while rem > 0:
                                chunk = f.read(min(262144, rem))
                                if not chunk:
                                    break
                                self.wfile.write(chunk)
                                rem -= len(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    return

                self.send_response(204)
                self.end_headers()

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _MediaHandler)
        srv.daemon_threads = True
        _SRV_PORT = int(srv.server_address[1])
        _HTTPD = srv
        threading.Thread(target=srv.serve_forever, daemon=True, name="SonuProCinemaSrv").start()
        return _SRV_PORT


def _find_app_host_browser() -> Optional[str]:
    """Find Chrome / Edge / Brave to host the borderless `--app=` Sonu Pro Cinema window."""
    if sys.platform == "win32":
        cands = [
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe"),
        ]
        for c in cands:
            if os.path.isfile(c):
                return c
    for b in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
        found = shutil.which(b)
        if found:
            return found
    return None


def _player_profile_dir() -> str:
    from core.storage.paths import get_user_data_dir
    return str(get_user_data_dir("sonu_pro_cinema_profile", create=True))


def play_media_file(file_path: str | Path) -> str:
    """Open `file_path` inside the dedicated Sonu Pro Cinema Player (single-track, auto-stop on end)."""
    global _PLAYER_PROC
    fp = Path(file_path).expanduser()
    if not fp.is_file():
        try:
            from actions.file_controller import _resolve_path
            fp = _resolve_path(str(file_path), fuzzy_existing=True)
        except Exception:
            pass
    if not fp.is_file():
        return f"Media file not found: {file_path}"

    port = _ensure_media_server()
    with _SRV_LOCK:
        _STATE["seq"] = int(_STATE["seq"]) + 1
        _STATE["media_path"] = str(fp.resolve())
        _STATE["title"] = fp.name
        _STATE["is_audio"] = fp.suffix.lower() in MEDIA_AUDIO_EXTS
        _STATE["paused"] = False
        _STATE["ended"] = False
        seq = _STATE["seq"]

    url = f"http://127.0.0.1:{port}/player?seq={seq}"

    # Reuse existing running Sonu Pro Cinema window if alive!
    with _SRV_LOCK:
        alive = _PLAYER_PROC is not None and _PLAYER_PROC.poll() is None

    if not alive:
        exe = _find_app_host_browser()
        if exe:
            args = [
                exe,
                f"--user-data-dir={_player_profile_dir()}",
                f"--app={url}",
                "--window-size=1120,680",
                "--no-first-run",
                "--no-default-browser-check",
                "--autoplay-policy=no-user-gesture-required",
                "--disable-extensions",
            ]
            try:
                from core.device.hardware import browser_gpu_flags
                args.extend(browser_gpu_flags())
            except Exception:
                pass
            kw: dict[str, Any] = {
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
            }
            if sys.platform == "win32":
                kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            with _SRV_LOCK:
                _PLAYER_PROC = subprocess.Popen(args, **kw)
        else:
            return f"Sonu Pro Cinema Server ready at {url} for '{fp.name}' (no Chromium/Edge host binary detected)."

    return (
        f"Playing '{fp.name}' inside dedicated Sonu Pro Cinema Player "
        "(Single-Video Mode: will stop & close cleanly when finished — no auto-next)."
    )


def _search_local_media(query: str) -> Optional[Path]:
    """Search Projects, Downloads, Videos, Music, and Desktop for a matching local video/song."""
    q = (query or "").strip().lower()
    if not q:
        return None
    home = Path.home()
    roots = [
        Path(__file__).resolve().parent.parent / "projects",
        home / "Videos",
        home / "Downloads",
        home / "Music",
        home / "Desktop",
    ]
    best: tuple[float, Optional[Path]] = (0.0, None)
    tokens = [t for t in re.split(r"[\s_\-]+", q) if len(t) >= 2]
    for r in roots:
        if not r.is_dir():
            continue
        try:
            for p in r.rglob("*"):
                if p.is_file() and p.suffix.lower() in ALL_SONU_PLAYER_EXTS:
                    nm = p.stem.lower()
                    if nm == q or p.name.lower() == q:
                        return p
                    score = sum(1.0 for tok in tokens if tok in nm)
                    if q in nm:
                        score += 2.0
                    if score > best[0]:
                        best = (score, p)
        except Exception:
            continue
    return best[1] if best[0] >= 1.0 else None


def sonu_video_player(parameters: dict, response=None, player=None, session_memory=None) -> str:
    """Live Tool Handler for `video_player` — controls Sonu Pro Cinema Player."""
    params = parameters or {}
    action = str(params.get("action") or "play").strip().lower()

    if action in ("play", "open"):
        raw_target = str(params.get("path") or params.get("query") or params.get("url") or "").strip()
        if not raw_target:
            return "Please provide a video/audio file path or title to play."
        # Route YouTube queries/URLs to `youtube_video` (which also enforces strict single-track stop!)
        if any(k in raw_target.lower() for k in ("youtube.com", "youtu.be")) or (
            not os.path.exists(raw_target) and _search_local_media(raw_target) is None
        ):
            from actions.youtube_video import youtube_video
            return youtube_video({"action": "play", "query": raw_target}, player=player)

        cand = Path(raw_target)
        if not cand.is_file():
            found = _search_local_media(raw_target)
            if found is not None:
                cand = found
        res = play_media_file(cand)
        if player:
            player.write_log(f"[sonu_player] {cand.name}")
        return res

    if action == "pause":
        with _SRV_LOCK:
            _STATE["paused"] = True
        return "Paused Sonu Pro Cinema Player."

    if action == "resume":
        with _SRV_LOCK:
            _STATE["paused"] = False
        return "Resumed Sonu Pro Cinema Player."

    if action in ("stop", "close"):
        with _SRV_LOCK:
            _STATE["ended"] = True
            _STATE["paused"] = True
        _terminate_player_proc()
        # Also stop YouTube player if open
        try:
            from actions.youtube_video import youtube_video
            youtube_video({"action": "close"})
        except Exception:
            pass
        return "Stopped and closed Sonu Pro Cinema Player."

    if action == "volume":
        vol = max(0, min(200, int(params.get("volume", 100))))
        with _SRV_LOCK:
            _STATE["volume"] = vol
        return f"Set Sonu Pro Cinema Player volume to {vol}%."

    if action == "speed":
        spd = max(0.25, min(3.0, float(params.get("speed", 1.0))))
        with _SRV_LOCK:
            _STATE["speed"] = spd
        return f"Set playback speed to {spd:.2f}x."

    if action == "seek":
        sec = max(0.0, float(params.get("seconds", 0.0)))
        with _SRV_LOCK:
            _STATE["seek_to"] = sec
            _STATE["seek_seq"] = int(_STATE["seek_seq"]) + 1
        return f"Seeked to {sec:.1f}s."

    return f"Unknown video_player action: {action}"
