"""Thread-safe camera capture shared by SonuAI vision modules."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Any


@dataclass(slots=True)
class CameraConfig:
    index: int = 0
    width: int = 640
    height: int = 480
    fps: int = 30
    backend: int | None = None

    def __post_init__(self) -> None:
        self.index = max(0, int(self.index))
        self.width = max(160, min(3840, int(self.width)))
        self.height = max(120, min(2160, int(self.height)))
        self.fps = max(1, min(60, int(self.fps)))


@dataclass(slots=True)
class FramePacket:
    frame: Any
    sequence: int
    timestamp: float
    source: str | None = None


class CameraManager:
    """Own one capture thread and expose only the newest frame.

    Keeping a single newest frame prevents slow CV models from building an
    unbounded queue and ensures the assistant reacts to the current scene.
    OpenCV is imported lazily so unit tests and non-camera commands can run
    without importing the native camera dependency.
    """

    def __init__(self, config: CameraConfig | None = None):
        self.config = config or CameraConfig()
        self._lock = threading.Lock()
        self._latest: FramePacket | None = None
        self._capture = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._error: str | None = None
        self._sequence = 0

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def error(self) -> str | None:
        return self._error

    @staticmethod
    def _camera_consent_enabled() -> bool:
        try:
            from core.privacy import is_enabled

            return bool(is_enabled("camera"))
        except Exception:
            return False

    def start(self, on_frame: Callable[[FramePacket], None] | None = None) -> bool:
        """Start only after explicit camera opt-in; wait for hardware warmup."""
        if not self._camera_consent_enabled():
            self.stop()
            self._error = "Camera capture is disabled in Privacy settings"
            self._ready.set()
            return False
        if self.is_running:
            return True
        self._stop.clear()
        self._ready.clear()
        self._error = None
        self._thread = threading.Thread(
            target=self._capture_loop,
            args=(on_frame,),
            daemon=True,
            name="SonuAICamera",
        )
        self._thread.start()
        self._ready.wait(timeout=10.0)
        return self.is_running and self._error is None

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        with self._lock:
            self._latest = None
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None
        self._release_capture()

    def latest(self) -> FramePacket | None:
        with self._lock:
            return self._latest

    def status(self, max_frame_age_seconds: float = 5.0) -> dict[str, Any]:
        """Return capture health without exposing or retaining frame contents."""
        packet = None
        age = None
        if not self._camera_consent_enabled():
            state = "waiting_permission"
        elif self._error:
            state = "error"
        elif not self.is_running:
            state = "disabled"
        else:
            packet = self.latest()
            if packet is None:
                state = "no_frame"
            else:
                try:
                    age = max(0.0, time.time() - float(packet.timestamp))
                    state = "stale" if age > max(0.0, float(max_frame_age_seconds)) else "ready"
                except (TypeError, ValueError, OverflowError):
                    state = "stale"
        return {
            "state": state,
            "running": self.is_running,
            "last_sequence": packet.sequence if packet is not None else None,
            "frame_age_seconds": age,
            "error": self._error,
        }

    def _capture_loop(self, on_frame: Callable[[FramePacket], None] | None) -> None:
        try:
            if not self._camera_consent_enabled():
                self._error = "Camera consent could not be verified"
                self._ready.set()
                return
            import sys
            import cv2

            if self.config.backend is not None:
                candidates = [self.config.backend]
            elif sys.platform == "win32":
                # Try DirectShow first, then Windows Media Foundation (required by
                # many Windows 10/11 MIPI/IR/Studio webcams), then default backend.
                candidates = []
                for attr in ("CAP_DSHOW", "CAP_MSMF"):
                    val = getattr(cv2, attr, None)
                    if val is not None and val not in candidates:
                        candidates.append(val)
                candidates.append(None)
            else:
                candidates = [None]

            opened_cap = None
            first_frame = None
            dark_fallback = None
            for backend in candidates:
                if self._stop.is_set():
                    break
                cap = (cv2.VideoCapture(self.config.index, backend)
                       if backend is not None else cv2.VideoCapture(self.config.index))
                try:
                    if hasattr(cv2, "VideoWriter_fourcc"):
                        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
                except Exception:
                    pass
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.config.width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.config.height)
                cap.set(cv2.CAP_PROP_FPS, self.config.fps)
                if not cap.isOpened():
                    try:
                        cap.release()
                    except Exception:
                        pass
                    continue
                # Verify camera actually delivers non-black RGB frames on this backend
                # (22 warmup frames at 30ms lets Windows 11 USB/MIPI auto-exposure settle cleanly)
                got_frame = None
                got_bright = None
                for _ in range(22):
                    if self._stop.is_set():
                        break
                    if not self._camera_consent_enabled():
                        self._error = "Camera consent was revoked"
                        self._stop.set()
                        break
                    ok_probe, frm = cap.read()
                    if not self._camera_consent_enabled():
                        self._error = "Camera consent was revoked"
                        self._stop.set()
                        break
                    if ok_probe and frm is not None and getattr(frm, "size", 0) > 0:
                        got_frame = frm
                        try:
                            m_val = float(frm.mean())
                            s_val = float(frm.std()) if hasattr(frm, "std") else 2.0
                            if m_val > 3.0 and (s_val >= 1.0 or m_val > 12.0):
                                got_bright = frm
                                break
                        except Exception:
                            got_bright = frm
                            break
                    time.sleep(0.03)
                if got_bright is not None:
                    if dark_fallback is not None:
                        try:
                            dark_fallback[0].release()
                        except Exception:
                            pass
                        dark_fallback = None
                    opened_cap = cap
                    first_frame = got_bright
                    break
                if got_frame is not None and dark_fallback is None:
                    dark_fallback = (cap, got_frame)
                else:
                    try:
                        cap.release()
                    except Exception:
                        pass

            if opened_cap is None and dark_fallback is not None:
                opened_cap, first_frame = dark_fallback

            if opened_cap is None:
                self._error = f"Camera {self.config.index} could not be opened"
                self._ready.set()
                return

            self._capture = opened_cap
            if not self._camera_consent_enabled():
                self._error = "Camera consent was revoked"
                self._ready.set()
                return
            if first_frame is not None:
                self._sequence += 1
                pkt0 = FramePacket(first_frame, self._sequence, time.time(), source="camera")
                with self._lock:
                    self._latest = pkt0
            self._ready.set()
            while not self._stop.is_set():
                if not self._camera_consent_enabled():
                    self._error = "Camera consent was revoked"
                    with self._lock:
                        self._latest = None
                    self._stop.set()
                    break
                ok, frame = self._capture.read()
                if not self._camera_consent_enabled():
                    self._error = "Camera consent was revoked"
                    with self._lock:
                        self._latest = None
                    self._stop.set()
                    break
                if not ok:
                    time.sleep(0.02)
                    continue
                self._sequence += 1
                packet = FramePacket(frame, self._sequence, time.time(), source="camera")
                with self._lock:
                    self._latest = packet
                if on_frame:
                    try:
                        on_frame(packet)
                    except Exception:
                        # A detector must not be able to kill camera capture.
                        pass
        except Exception as exc:
            self._error = str(exc)
            self._ready.set()
        finally:
            self._release_capture()

    def _release_capture(self) -> None:
        capture = self._capture
        self._capture = None
        if capture is not None:
            try:
                capture.release()
            except Exception:
                pass
