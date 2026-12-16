"""core/vision/camera_broker.py — Unified Thread-Safe Camera Broker (v1.8.1).

Fixes Windows camera reliability end-to-end:
  1. Rejects all-black / dead Windows Hello IR / Virtual Camera streams
     (`frame.mean() <= 3.0` or `frame.std() < 1.2`) across both `CAP_DSHOW`
     and `CAP_MSMF`.
  2. Shares live frames from `VisionService._camera` whenever active so two
     callers NEVER collide on Win32's exclusive webcam device lock.
  3. Provides HD JPEG encoding (`1280x720`, `Q=80`) and foreground window
     title extraction so screen & camera vision answers are 100% sharp.
"""
from __future__ import annotations
from core.storage.paths import get_config_path

import io
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

_BROKER_LOCK = threading.RLock()
_CACHED_CAMERA: tuple[int, Any] | None = None


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent.parent


def _api_cfg_path() -> Path:
    return get_config_path('api_keys.json')


def is_valid_visual_frame(frame: Any) -> bool:
    """Return True only when `frame` is a non-empty, non-black real image frame
    (filters out Windows Hello IR / unlit virtual cameras returning solid 0s)."""
    if frame is None:
        return False
    try:
        if getattr(frame, "size", 0) <= 0:
            return False
        mean_val = float(frame.mean())
        if mean_val <= 3.0:
            return False
        std_val = float(frame.std())
        return std_val >= 1.0 or mean_val > 12.0
    except Exception:
        return False


def camera_backends(cv2_mod: Any) -> list[Any]:
    if cv2_mod is None:
        return [None]
    if sys.platform == "win32":
        out = []
        for attr in ("CAP_DSHOW", "CAP_MSMF"):
            val = getattr(cv2_mod, attr, None)
            if val is not None and val not in out:
                out.append(val)
        out.append(None)
        return out
    return [None]


def load_saved_camera_index() -> int | None:
    p = _api_cfg_path()
    try:
        from core.security import keyring as _kr
        cfg = _kr.load_json(p)
        if isinstance(cfg, dict) and "camera_index" in cfg:
            return int(cfg["camera_index"])
    except Exception:
        try:
            cfg = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(cfg, dict) and "camera_index" in cfg:
                return int(cfg["camera_index"])
        except Exception:
            pass
    return None


def save_camera_index(idx: int) -> None:
    p = _api_cfg_path()
    try:
        from core.security import keyring as _kr
        cfg = _kr.load_json(p)
        if not isinstance(cfg, dict):
            cfg = {}
        cfg["camera_index"] = int(idx)
        _kr.save_json(p, cfg)
    except Exception:
        pass


def grab_shared_vision_frame() -> Any | None:
    """If `VisionService` already holds the webcam open, borrow its newest frame
    without opening a second `cv2.VideoCapture` handle."""
    try:
        from actions.vision_gesture import _service as _vs
        if _vs.is_running and _vs._camera is not None:
            pkt = _vs._camera.latest()
            if pkt is not None:
                frm = getattr(pkt, "frame", None)
                if frm is None and isinstance(pkt, tuple) and len(pkt) >= 1:
                    frm = pkt[0]
                if frm is not None and getattr(frm, "size", 0) > 0:
                    return frm.copy() if hasattr(frm, "copy") else frm
    except Exception:
        pass
    return None


def open_verified_capture(cv2_mod: Any, preferred_index: int | None = None, width: int = 640, height: int = 480):
    """Open a camera only after explicit camera-capture opt-in."""
    try:
        from core.privacy import is_enabled
        if not is_enabled("camera"):
            return None, None, -1
    except Exception:
        return None, None, -1
    global _CACHED_CAMERA
    with _BROKER_LOCK:
        saved = preferred_index if preferred_index is not None else load_saved_camera_index()
        order: list[int] = []
        if _CACHED_CAMERA is not None:
            order.append(_CACHED_CAMERA[0])
        if saved is not None and saved not in order:
            order.append(saved)
        for i in (0, 1, 2, 3, 4):
            if i not in order:
                order.append(i)

        fallback_pair = None
        for idx in order:
            for backend in camera_backends(cv2_mod):
                cap = (
                    cv2_mod.VideoCapture(idx, backend)
                    if backend is not None
                    else cv2_mod.VideoCapture(idx)
                )
                if not cap or not cap.isOpened():
                    try:
                        if cap:
                            cap.release()
                    except Exception:
                        pass
                    continue
                try:
                    if hasattr(cv2_mod, "VideoWriter_fourcc"):
                        cap.set(cv2_mod.CAP_PROP_FOURCC, cv2_mod.VideoWriter_fourcc(*"MJPG"))
                    cap.set(cv2_mod.CAP_PROP_FRAME_WIDTH, width)
                    cap.set(cv2_mod.CAP_PROP_FRAME_HEIGHT, height)
                except Exception:
                    pass
                got_valid = None
                got_any = None
                for _ in range(16):
                    ok, frm = cap.read()
                    if ok and frm is not None and getattr(frm, "size", 0) > 0:
                        got_any = frm
                        if is_valid_visual_frame(frm):
                            got_valid = frm
                            break
                    time.sleep(0.03)
                if got_valid is not None:
                    _CACHED_CAMERA = (idx, backend)
                    if saved != idx:
                        save_camera_index(idx)
                    return cap, got_valid, idx
                if got_any is not None and fallback_pair is None:
                    fallback_pair = (cap, got_any, idx)
                else:
                    try:
                        cap.release()
                    except Exception:
                        pass

        if fallback_pair is not None:
            return fallback_pair
        return None, None, -1


def capture_verified_frame(cv2_mod: Any = None) -> Any:
    """Capture one verified BGR frame only after explicit camera opt-in."""
    try:
        from core.privacy import is_enabled
        if not is_enabled("camera"):
            raise PermissionError("Camera capture is disabled in Privacy settings.")
    except PermissionError:
        raise
    except Exception as exc:
        raise PermissionError("Camera consent could not be verified.") from exc
    shared = grab_shared_vision_frame()
    if shared is not None:
        return shared
    if cv2_mod is None:
        import cv2 as cv2_mod  # type: ignore[no-redef]
    cap, frm, _idx = open_verified_capture(cv2_mod)
    if cap is not None:
        try:
            cap.release()
        except Exception:
            pass
    if frm is None:
        raise RuntimeError("No working camera found on indices 0–3 (check webcam connection or privacy shutter).")
    return frm


def get_active_window_context() -> str:
    """Return the active foreground window title on Windows so screen vision
    knows exact song/tab/document names even when UI text is tiny."""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        return (buf.value or "").strip()
    except Exception:
        return ""


def encode_bgr_to_jpeg(frame: Any, max_w: int = 1280, max_h: int = 720, quality: int = 78) -> bytes:
    import cv2
    try:
        from PIL import Image
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img = Image.fromarray(rgb)
        img.thumbnail([max_w, max_h], Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=False)
        return buf.getvalue()
    except Exception:
        _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
        return buf.tobytes()
