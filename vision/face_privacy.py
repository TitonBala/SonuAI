"""Local face detection and privacy-preserving blur processor."""

from __future__ import annotations

from dataclasses import dataclass
from time import time
from typing import Any

from .vision_events import VisionEvent


@dataclass(slots=True)
class FacePrivacyConfig:
    scale_factor: float = 1.1
    min_neighbors: int = 5
    blur_strength: int = 31
    padding: float = 0.12


class FacePrivacyProcessor:
    """Detect faces with OpenCV Haar cascades and blur them locally."""

    def __init__(self, config: FacePrivacyConfig | None = None):
        self.config = config or FacePrivacyConfig()
        self._classifier = None
        self._error: str | None = None
        # Degraded = cascade file unavailable (common in packaged builds).
        # Face blur is a best-effort privacy aid: degraded processing must
        # NOT fail the whole vision pipeline (consent/pin/freshness gates
        # upstream remain fully enforced).
        self.degraded: bool = False
        self.degraded_reason: str = ""

    @property
    def error(self) -> str | None:
        return self._error

    def _cascade_candidates(self) -> list[str]:
        import os
        import sys
        name = "haarcascade_frontalface_default.xml"
        paths: list[str] = []
        try:
            import cv2
            base = str(getattr(cv2.data, "haarcascades", "") or "")
            if base:
                paths.append(os.path.join(base, name))
        except Exception:
            pass
        meipass = getattr(sys, "_MEIPASS", "")
        roots = [meipass, os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else ""]
        for root in roots:
            if root:
                paths.append(os.path.join(root, "cv2", "data", name))
                paths.append(os.path.join(root, "cv2", "haarcascades", name))
        return [p for p in paths if p]

    def _load(self) -> bool:
        if self._classifier is not None:
            self._error = None
            self.degraded = False
            return True
        try:
            import cv2
            last_exc: Exception | None = None
            for path in self._cascade_candidates():
                try:
                    clf = cv2.CascadeClassifier(path)
                    if not clf.empty():
                        self._classifier = clf
                        self._error = None
                        self.degraded = False
                        self.degraded_reason = ""
                        return True
                except Exception as exc:  # keep trying other locations
                    last_exc = exc
            raise RuntimeError(f"Haar cascade not found ({last_exc})") if last_exc else RuntimeError("Haar cascade not found")
        except Exception as exc:
            # Best-effort aid unavailable → degraded pass-through, not failure.
            self._error = None
            self.degraded = True
            self.degraded_reason = f"Face privacy degraded (no cascade): {exc}"
            return False

    def detect(self, frame: Any) -> list[VisionEvent]:
        if frame is None or not self._load():
            return []
        try:
            import cv2
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = self._classifier.detectMultiScale(
                gray, scaleFactor=self.config.scale_factor,
                minNeighbors=self.config.min_neighbors,
            )
            self._error = None
            return [VisionEvent(
                type="face_detected", timestamp=time(), label="face",
                confidence=1.0, bbox=(int(x), int(y), int(w), int(h)),
                metadata={"privacy": "blurred"},
            ) for x, y, w, h in faces]
        except Exception as exc:
            self._error = f"Face detection failed: {exc}"
            return []

    def blur(self, frame: Any) -> tuple[Any, list[VisionEvent]]:
        """Return a blurred copy and the corresponding face events."""
        if frame is None:
            return frame, []
        events = self.detect(frame)
        if not events:
            return frame.copy(), events
        try:
            import cv2
            result = frame.copy()
            height, width = result.shape[:2]
            kernel = max(3, int(self.config.blur_strength) | 1)
            for event in events:
                x, y, w, h = event.bbox
                pad_x, pad_y = int(w * self.config.padding), int(h * self.config.padding)
                x0, y0 = max(0, x - pad_x), max(0, y - pad_y)
                x1, y1 = min(width, x + w + pad_x), min(height, y + h + pad_y)
                result[y0:y1, x0:x1] = cv2.GaussianBlur(
                    result[y0:y1, x0:x1], (kernel, kernel), 0
                )
            return result, events
        except Exception as exc:
            self._error = f"Face blur failed: {exc}"
            return frame.copy(), []
