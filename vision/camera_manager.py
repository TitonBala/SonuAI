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


@dataclass(slots=True)
class FramePacket:
    frame: Any
    sequence: int
    timestamp: float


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

    def start(self, on_frame: Callable[[FramePacket], None] | None = None) -> bool:
        """Start capture and wait up to 10s for Windows DSHOW/MSMF webcam hardware warmup."""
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
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None
        self._release_capture()

    def latest(self) -> FramePacket | None:
        with self._lock:
            return self._latest

    def _capture_loop(self, on_frame: Callable[[FramePacket], None] | None) -> None:
        try:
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
                    ok_probe, frm = cap.read()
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
            if first_frame is not None:
                self._sequence += 1
                pkt0 = FramePacket(first_frame, self._sequence, time.time())
                with self._lock:
                    self._latest = pkt0
            self._ready.set()
            while not self._stop.is_set():
                ok, frame = self._capture.read()
                if not ok:
                    time.sleep(0.02)
                    continue
                self._sequence += 1
                packet = FramePacket(frame, self._sequence, time.time())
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
