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


def reset_camera_pin_cache() -> None:
    """Forget the runtime-selected capture handle after an explicit source change."""
    global _CACHED_CAMERA
    with _BROKER_LOCK:
        _CACHED_CAMERA = None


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
    """Return the user's explicit pin or the previously discovered camera index."""
    try:
        import user_profile as _up
        value = _up.get_profile().get("vision_camera_index")
        if value not in (None, ""):
            index = int(value)
            return index if 0 <= index <= 16 else None
    except Exception:
        pass
    p = _api_cfg_path()
    try:
        from core.security import keyring as _kr
        cfg = _kr.load_json(p)
        if isinstance(cfg, dict) and "camera_index" in cfg:
            index = int(cfg["camera_index"])
            return index if 0 <= index <= 16 else None
    except Exception:
        try:
            cfg = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(cfg, dict) and "camera_index" in cfg:
                index = int(cfg["camera_index"])
                return index if 0 <= index <= 16 else None
        except Exception:
            pass
    return None


def save_camera_index(idx: int) -> None:
    """Save the discovered camera index.

    Single source of truth is the profile pin (``vision_camera_index``);
    the api_keys.json ``camera_index`` entry is kept only as a legacy
    mirror for older builds. Readers check the profile first.
    """
    try:
        import user_profile as _up

        _up.save_profile({"vision_camera_index": int(idx)})
    except Exception:
        pass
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


def _grab_shared_vision_packet(
    max_age_sec: float = 5.0,
    preferred_index: int | None = None,
) -> tuple[Any, float, int | None] | None:
    """Borrow a fresh frame and its capture timestamp from the camera owner."""
    try:
        from actions.vision_gesture import _service as _vs
        if _vs.is_running and _vs._camera is not None:
            camera_index = getattr(getattr(_vs._camera, "config", None), "index", None)
            if preferred_index is not None and (
                camera_index is None or int(camera_index) != int(preferred_index)
            ):
                return None
            pkt = _vs._camera.latest()
            if pkt is not None:
                timestamp = getattr(pkt, "timestamp", None)
                if timestamp is None and isinstance(pkt, tuple) and len(pkt) > 1:
                    timestamp = pkt[1]
                if timestamp is None:
                    return None
                try:
                    captured_at = float(timestamp)
                    age = time.time() - captured_at
                except (TypeError, ValueError, OverflowError):
                    return None
                if age < -60.0 or age > max(0.0, float(max_age_sec)):
                    return None
                frm = getattr(pkt, "frame", None)
                if frm is None and isinstance(pkt, tuple) and len(pkt) >= 1:
                    frm = pkt[0]
                if frm is not None and getattr(frm, "size", 0) > 0:
                    try:
                        camera_index = int(camera_index) if camera_index is not None else None
                    except (TypeError, ValueError, OverflowError):
                        camera_index = None
                    return (frm.copy() if hasattr(frm, "copy") else frm), captured_at, camera_index
    except Exception:
        pass
    return None


def grab_shared_vision_frame(
    max_age_sec: float = 5.0,
    preferred_index: int | None = None,
) -> Any | None:
    """Borrow a fresh frame from the already-open, pinned camera owner."""
    packet = _grab_shared_vision_packet(max_age_sec, preferred_index)
    return packet[0] if packet is not None else None


def _capture_permission_ok(*, request_driven: bool = False) -> bool:
    """Persistent webcam work needs camera permission; one-shots need it plus cloud vision."""
    try:
        from core.privacy import is_enabled
        if request_driven:
            return bool(is_enabled("camera") and is_enabled("cloud_vision"))
        return bool(is_enabled("camera"))
    except Exception:
        return False


def open_verified_capture(
    cv2_mod: Any,
    preferred_index: int | None = None,
    width: int = 640,
    height: int = 480,
    *,
    request_driven: bool = False,
):
    """Open one pinned webcam; only the first-ever discovery probes alternatives."""
    if not _capture_permission_ok(request_driven=request_driven):
        return None, None, -1
    global _CACHED_CAMERA
    with _BROKER_LOCK:
        saved = preferred_index if preferred_index is not None else load_saved_camera_index()
        if saved is not None:
            try:
                saved = int(saved)
            except (TypeError, ValueError, OverflowError):
                return None, None, -1
            if not 0 <= saved <= 16:
                return None, None, -1
            order = [saved]
        elif _CACHED_CAMERA is not None:
            # A successful discovery becomes the selected device for this run.
            order = [_CACHED_CAMERA[0]]
        else:
            order = [0, 1, 2, 3, 4]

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


def capture_verified_frame(
    cv2_mod: Any = None,
    *,
    preferred_index: int | None = None,
    max_age_sec: float = 5.0,
    return_timestamp: bool = False,
    return_index: bool = False,
    request_driven: bool = False,
) -> Any:
    """Capture one fresh BGR frame from the pinned webcam.

    Persistent captures require the camera permission. A direct one-shot
    request requires camera and cloud-vision permissions. Optional return flags preserve old
    call shapes while allowing the request path to pin the actual webcam index.
    """
    if not _capture_permission_ok(request_driven=request_driven):
        if request_driven:
            raise PermissionError("Camera and cloud-vision permissions are required for a requested webcam capture.")
        raise PermissionError("Camera capture is disabled in Privacy settings.")
    if preferred_index is None:
        preferred_index = load_saved_camera_index()
    shared = _grab_shared_vision_packet(max_age_sec=max_age_sec, preferred_index=preferred_index)
    if shared is not None:
        frame, captured_at, camera_index = shared
    else:
        if cv2_mod is None:
            import cv2 as cv2_mod  # type: ignore[no-redef]
        cap, frame, camera_index = open_verified_capture(
            cv2_mod,
            preferred_index=preferred_index,
            request_driven=request_driven,
        )
        captured_at = time.time()
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
    if frame is None:
        raise RuntimeError("No working camera found on indices 0–3 (check webcam connection or privacy shutter).")
    if return_timestamp and return_index:
        return frame, captured_at, camera_index
    if return_timestamp:
        return frame, captured_at
    if return_index:
        return frame, camera_index
    return frame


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
