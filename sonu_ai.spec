# -*- mode: python ; coding: utf-8 -*-
# =====================================================================
#  sonu_ai.spec — Sonu AI portable EXE builder (Windows / PyInstaller)
#
#  Used by  : build_exe.cmd   and   build_exe.ps1
#  Command  : pyinstaller sonu_ai.spec --clean --noconfirm
#  Output   : dist\SonuAI\SonuAI.exe   (the whole folder is portable)
#
#  Tips:
#    * App won't start?  Set CONSOLE = True below, rebuild, and read
#      the error messages in the console window that appears.
#    * Build too big?    Delete the `collect_submodules("vision")`
#      line to drop the computer-vision suite (several hundred MB).
# =====================================================================

CONSOLE = False                      # True -> keep a console window (debug)

import sys
from pathlib import Path

import PyInstaller
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH)                # project root = folder holding this spec


def _subs(pkg):
    """Sub-module names of `pkg` (empty list if the package is missing)."""
    try:
        return collect_submodules(pkg)
    except Exception:
        return []


def _data(pkg):
    """Data files shipped inside `pkg` (empty list if not installed)."""
    try:
        return collect_data_files(pkg)
    except Exception:
        return []


def _bins(pkg):
    """Native dynamic libraries (.dll/.so/.pyd) shipped inside `pkg`."""
    try:
        return collect_dynamic_libs(pkg)
    except Exception:
        return []


# ── Hidden imports ────────────────────────────────────────────────────────
# main.py loads the tool modules through importlib using *variable* names,
# so PyInstaller cannot discover them on its own — they must be listed here.
hiddenimports  = _subs("actions")     # all 53 desktop tools
hiddenimports += _subs("agent")       # planner / executor / loop guard
hiddenimports += _subs("core")        # v1.5.6 security / device / session / vision / observability
hiddenimports += _subs("memory")      # persistent episodic memory
hiddenimports += [
    "projects", "telegram_bot", "providers", "api_keys",
    "connected_apps", "google_oauth",
    "core.security.sandbox", "core.security.prompt_guard", "core.ui.gpu_engine", "core.ui.app_icons",
    "core.vision.camera_broker", "core.device.hardware", "core.device.gpu_compute", "core.device.pc_calibrator",
    "actions.pc_calibration",
    "core.studio", "core.studio.agent_protocol", "core.studio.project_api_hub", "core.studio.media_apk_engine", "core.studio.asset_bridge", "core.studio.domain_agents", "core.studio.social_agent", "core.studio.universal_polyglot_engine",
    "core.studio.unicode_text_renderer", "core.studio.music_composer", "core.studio.animation_engine", "core.studio.chief_researcher",
    "core.studio.token_optimizer", "core.studio.beauty_engine", "core.studio.cinematic_lut_3d",
    "core.studio.talking_avatar", "core.studio.runtime_verifier",
    "core.studio.worker_pool", "core.studio.dag_orchestrator",
    "core.studio.logo_engine", "core.studio.gpu_shader_engine",
    "core.studio.agent_skill_packs", "core.studio.pdf_writer",
    "core.automation", "core.automation.self_healing_dom", "core.automation.uia_bridge", "core.automation.browser_tab_manager", "core.automation.task_supervisor",
    "core.automation.hidden_logic",
    "core.notifications", "core.notifications.social_memory_daemon",
    "core.mobile", "core.mobile.mobile_bridge", "core.mobile.mobile_memory_ingestor", "core.mobile.qr_generator", "core.mobile.rendezvous", "core.mobile.cloud_tunnel", "core.mobile.adb_controller",
    "actions.mobile_control", "actions.voice_identity", "actions.social_post_agent",
    "actions.sonu_video_player", "actions.media_studio_tools", "vision.voice_identity",
    "icons", "fonts", "wizard", "user_profile", "safety",
]
hiddenimports += collect_submodules("vision")   # <-- delete this line for a lighter build

# Third-party packages that import their own sub-modules dynamically:
for _pkg in (
    "google.genai", "google.api_core",
    "google.auth", "google.oauth2", "google_auth_oauthlib", "googleapiclient",
    "edge_tts", "aiohttp", "imageio_ffmpeg",
    "openwakeword", "webview", "clr", "pythonnet", "cffi",
    "onnxruntime", "cv2", "PIL", "numpy", "sounddevice", "mss", "piper_tts",
    "pystray", "keyboard", "pyautogui", "pygetwindow", "pywinauto",
    "pycaw", "comtypes", "winotify", "requests", "bs4",
    "ddgs", "primp", "duckduckgo_search", "docx", "pptx", "openpyxl", "pypdf", "reportlab",
    "youtube_transcript_api", "pytesseract",
):
    hiddenimports += _subs(_pkg)

# ── Data files (they must end up NEXT TO SonuAI.exe) ──────────────────────
# main.py resolves resources as Path(sys.executable).parent / <folder>,
# therefore contents_directory="." (see below) keeps the classic flat layout.
datas = [
    (str(ROOT / "core" / "prompt.txt"), "core"),   # system prompt
]
# wake-word + CV models — runtime formats only (.onnx/.task/.tflite);
# .pt stays in the repo for dev re-export but never ships (saves MB).
# v3.2.7: mediapipe-only model files are NOT shipped — the mediapipe
# runtime itself is excluded (v3.2.0 diet, owner-confirmed dropped),
# so holistic_landmarker.task (13.7 MB) and face_detector.tflite were
# pure dead weight in every installer. Their consumers
# (vision_gesture / beauty_engine) already fall back gracefully.
_DEAD_MODELS = {"holistic_landmarker.task", "face_detector.tflite"}
for _mp in sorted((ROOT / "models").glob("*")):
    if _mp.name.lower() in _DEAD_MODELS:
        continue
    if _mp.suffix.lower() in (".onnx", ".task", ".tflite"):
        datas.append((str(_mp), "models"))
# Offline voice assets (ear+mouth) — staged by CI into assets/voice/;
# lands next to SonuAI.exe as assets/voice/<files> (flat onedir layout).
if (ROOT / "assets" / "voice").exists():
    datas.append((str(ROOT / "assets" / "voice"), "assets/voice"))
# Character persona overlays + language lock (wizard / character system)
if (ROOT / "core" / "persona").exists():
    datas.append((str(ROOT / "core" / "persona"), "core/persona"))
# v3.0.0 ROOT-CAUSE FIX: tiny-swara reads tiny_swara_vocab.json +
# tiny_swara_lexicon.json from core/voice/ at runtime, but PyInstaller
# never collects loose .json files next to .py modules — the frozen
# engine load ALWAYS failed and bn speech fell through to the Hindi
# voice (the device "robotic voice" report). Ship them explicitly.
for _swara_json in ("tiny_swara_vocab.json", "tiny_swara_lexicon.json"):
    _swara_src = ROOT / "core" / "voice" / _swara_json
    if _swara_src.exists():
        datas.append((str(_swara_src), "core/voice"))
# Character face art (skipped gracefully when absent)
if (ROOT / "assets" / "faces").exists():
    datas.append((str(ROOT / "assets" / "faces"), "assets/faces"))
if (ROOT / "assets" / "app_icons").exists():
    datas.append((str(ROOT / "assets" / "app_icons"), "assets/app_icons"))
if (ROOT / "assets" / "mobile").exists():
    datas.append((str(ROOT / "assets" / "mobile"), "assets/mobile"))
# Rose sidebar brand mark + Win32 window icon (sonuai.ico MUST exist at runtime!)
for _asset_name in ("brand-icon.png", "sonuai.ico"):
    if (ROOT / "assets" / _asset_name).exists():
        datas.append((str(ROOT / "assets" / _asset_name), "assets"))
# Config *templates* only — build_exe.cmd writes the real config\*.json
# afterwards, so a local API key can never leak into the built EXE.
for _example in sorted((ROOT / "config").glob("*.example.json")):
    datas.append((str(_example), "config"))

# v3.2.0 size diet: playwright driver (161 MB incl. bundled Node) NOT
# bundled — browser_control's _PLAYWRIGHT_OK=False fallback opens pages
# in the system browser; the excludes entry below enforces the removal.
datas += _data("webview")        # WebView2 managed DLLs + native loaders (native player windows)
datas += _data("pythonnet")      # Python.Runtime.dll (.NET bridge for pywebview)
datas += _data("clr")            # clr loader shim assets
datas += _data("openwakeword")   # wake-word resources
# Haar cascades for the local face-privacy blur; cv2 hook collection is
# unreliable across PyInstaller versions, so ship the two XMLs explicitly.
try:
    import cv2 as _cv2_spec

    _haar_dir = Path(_cv2_spec.data.haarcascades)
    for _haar_name in ("haarcascade_frontalface_default.xml", "haarcascade_profileface.xml"):
        _haar_file = _haar_dir / _haar_name
        if _haar_file.is_file():
            datas.append((str(_haar_file), "cv2/data"))
except Exception:
    pass
# piper-tts data, pruned hard for the 320 MiB offline-voice budget:
# drop unused phonemizer bundles (hebrew/tashkeel/lithuanian/train, ~29 MB)
# and every espeak *_dict except bn/hi/en (~18 MB). Inference never loads them.
_PIPER_PRUNE_DIRS = {"hebrew", "tashkeel", "lithuanian", "train"}
for _entry in _data("piper_tts"):
    _src = str(_entry[0]).replace("\\", "/").lower()
    _parts = _src.split("/")
    if any(_p in _PIPER_PRUNE_DIRS for _p in _parts):
        continue
    _leaf = _parts[-1]
    if _leaf.endswith("_dict") and not _leaf.startswith(("bn", "hi", "en")):
        continue
    datas.append(_entry)
# v3.2.0 size diet: mediapipe (63 MB) NOT bundled — beauty_engine
# falls back to YuNet+cv2 when the holistic landmarker is unavailable.
datas += _data("docx")           # python-docx default.docx OOXML template for frozen EXE
datas += _data("pptx")           # python-pptx default.pptx OOXML template for frozen EXE
datas += _data("reportlab")       # lazy local PDF rendering resources
datas += _data("imageio_ffmpeg") # Bundled standalone FFmpeg binary for guaranteed video+audio muxing
# v3.2.0 size diet: yt_dlp (26 MB) NOT bundled — youtube_video falls
# back to innertube stream extraction (device yt-dlp lacked a JS
# runtime, so ciphered URLs 403'd and innertube played them anyway).

binaries = []
# (mediapipe native binaries intentionally not bundled — see diet note)
binaries += _bins("onnxruntime") # DirectML.dll +onnxruntime_providers_shared.dll
binaries += _bins("imageio_ffmpeg")
binaries += _bins("webview")     # WebView2 native loader DLLs
binaries += _bins("pythonnet")
binaries += _bins("clr")

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # ── size trim: never ship dev/test/demo payloads ───────────────────────
    # polars (156 MB!) is only touched by ultralytics TRAINING/benchmark
    # helpers which this app never calls — excluded to keep the EXE small.
    excludes=[
        "idlelib", "turtledemo", "lib2to3", "pydoc", "doctest",
        "tkinter.test", "ensurepip", "test", "tests",
        "polars",
        # ── size trim (v11): runtime never needs these ──
        # torch/torchvision: only .pt loading (shipped model is .onnx),
        #   wake-word training (dev-only), GPU detect (has cpu fallback)
        "torch", "torchvision", "ultralytics",
        # scipy/sklearn: only openwakeword train/verifier (lazy-patched)
        "scipy", "sklearn",
        # deprecated SDK — code now uses google.genai via _genai_compat
        "google.generativeai", "grpc", "google.ai.generativelanguage",
        "gensim", "librosa",
        # ── size diet (v3.2.0): heavy deps with graceful fallbacks ──
        # playwright: browser_control opens pages in the system browser.
        # mediapipe: beauty_engine falls back to YuNet + cv2.
        # yt_dlp: youtube_video falls back to innertube streams.
        "playwright", "mediapipe", "yt_dlp",
    ],
    noarchive=False,
    optimize=1,                      # smaller/faster bytecode in the PYZ
)

# Strip development leftovers from collected data & binaries
# (tcl/tk demos, idlelib, test dirs — none of them are needed at runtime).
def _is_dev_toc(entry) -> bool:
    dest = str(entry[0]).replace("\\", "/").lower()
    if dest.endswith((".md", ".map", ".markdown", ".rst")):
        return True          # READMEs / source-maps never needed at runtime
    return any(seg in dest for seg in
               ("/demos/", "/idlelib", "/turtledemo", "/tests/", "/test/",
                ".dist-info/", "/licenses/", "/license/", "/docs/",
                "/.github/", "/examples/", "/node_modules/.bin/"))

a.datas    = [d for d in a.datas    if not _is_dev_toc(d)]
a.binaries = [b for b in a.binaries if not _is_dev_toc(b)]

pyz = PYZ(a.pure)

# PyInstaller >= 6.1 moves every supporting file into _internal\, but SonuAI
# loads core\, models\ and config\ from its own folder → force the classic
# flat layout ("." = files placed directly next to SonuAI.exe).
_exe_kwargs = {}
try:
    if tuple(int(p) for p in PyInstaller.__version__.split(".")[:2]) >= (6, 1):
        _exe_kwargs["contents_directory"] = "."
except Exception:
    pass
if sys.platform == "win32":
    _exe_kwargs["icon"] = str(ROOT / "assets" / "sonuai.ico")

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SonuAI",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                      # UPX trips antivirus false-positives
    console=CONSOLE,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    **_exe_kwargs,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="SonuAI",
)
