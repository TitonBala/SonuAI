"""Optional YOLO object detection adapter for the shared vision pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from time import time
from typing import Any

from .vision_events import VisionEvent


@dataclass(slots=True)
class DetectorConfig:
    model_path: str | Path | None = None
    confidence: float = 0.45
    iou: float = 0.50
    classes: set[str] | None = None
    device: str = "auto"


class ObjectDetector:
    """Run YOLO when an optional model/runtime is available.

    The detector is deliberately lazy: importing SonuAI never loads a large
    neural model. A missing model or optional ``ultralytics`` package produces
    a readable status instead of breaking the camera or assistant.
    """

    def __init__(self, config: DetectorConfig | None = None):
        self.config = config or DetectorConfig()
        self._model: Any = None
        self._names: dict[int, str] | None = None
        self._input_name: str = ""
        self._backend = "unavailable"
        self._active_providers: tuple[str, ...] = ()
        self._error: str | None = None
        self._loaded = False
        self._last_events: list[VisionEvent] = []

    @property
    def is_ready(self) -> bool:
        return self._loaded and self._model is not None

    @property
    def backend(self) -> str:
        return self._backend

    @property
    def error(self) -> str | None:
        return self._error

    def status(self) -> dict[str, Any]:
        model_path = Path(self.config.model_path) if self.config.model_path else None
        if model_path is None or not model_path.exists():
            state = "model_missing"
        elif self._error:
            state = "degraded" if "not installed" in self._error.lower() else "error"
        elif self.is_ready:
            state = "ready"
        else:
            state = "degraded"
        return {
            "state": state,
            "ready": self.is_ready,
            "backend": self._backend,
            "active_provider": self._active_providers[0] if self._active_providers else None,
            "providers": list(self._active_providers),
            "model": model_path.name if model_path else None,
            "error": self._error,
            "detections": len(self._last_events),
        }

    def load(self) -> bool:
        """Load a configured model, returning False when setup is incomplete."""
        if self._loaded:
            return self.is_ready
        self._loaded = True
        model_path = Path(self.config.model_path) if self.config.model_path else None
        if model_path is None:
            self._error = "No YOLO model configured"
            return False
        if not model_path.exists():
            self._error = f"YOLO model not found: {model_path}"
            return False

        # Preferred: ONNX via onnxruntime (no torch/ultralytics needed —
        # keeps ~200 MB out of the packaged EXE).
        if model_path.suffix.lower() == ".onnx":
            try:
                # Reuse the shared hardware owner for GPU selection and CPU
                # fallback; model sessions remain lazy and are not redownloaded.
                from core.device.hardware import create_ort_session

                self._model = create_ort_session(
                    model_path, preferred=self.config.device
                )
                self._names = self._names_from_session(self._model)
                self._input_name = self._model.get_inputs()[0].name
                active = tuple(getattr(self._model, "get_providers", lambda: [])() or ())
                self._active_providers = active
                self._backend = (
                    "onnxruntime-gpu"
                    if any(provider != "CPUExecutionProvider" for provider in active)
                    else "onnxruntime"
                )
                self._error = None
                return True
            except ImportError:
                self._error = "onnxruntime is not installed; install it to enable YOLO"
                return False
            except Exception as exc:
                self._error = f"ONNX model load failed: {exc}"
                self._model = None
                return False

        # Legacy .pt path (dev machines only — torch is not shipped).
        try:
            from ultralytics import YOLO
        except ImportError:
            self._error = "ultralytics is not installed; install it to enable YOLO"
            return False

        try:
            self._model = YOLO(str(model_path))
            self._names = None
            self._backend = "ultralytics"
            self._error = None
            return True
        except Exception as exc:
            self._error = f"YOLO model load failed: {exc}"
            self._model = None
            return False

    @staticmethod
    def _names_from_session(session: Any) -> dict[int, str]:
        """Read COCO class names from ONNX runtime metadata (no onnx pkg)."""
        try:
            raw = session.get_modelmeta().custom_metadata_map.get("names", "")
            if isinstance(raw, str) and raw.startswith("{"):
                import ast
                return {int(k): str(v) for k, v in ast.literal_eval(raw).items()}
        except Exception:
            pass
        return {}

    def detect(self, frame: Any, timestamp: float | None = None) -> list[VisionEvent]:
        """Return normalized events for one BGR/RGB frame."""
        if not self.load() or frame is None:
            self._last_events = []
            return []

        try:
            if self._backend.startswith("onnxruntime"):
                events = self._detect_onnx(frame, timestamp)
            else:
                events = self._detect_ultralytics(frame, timestamp)
            self._last_events = events
            return events
        except Exception as exc:
            self._error = f"YOLO inference failed: {exc}"
            self._last_events = []
            return []

    # ── ONNX path (shipped build — no torch) ───────────────────────────
    def _detect_onnx(self, frame: Any, timestamp: float | None) -> list[VisionEvent]:
        import cv2
        import numpy as np

        h0, w0 = frame.shape[:2]
        # letterbox to 640×640 (stride-32 model input)
        inp = self._letterbox(frame, 640)
        blob = inp.astype(np.float32) / 255.0
        blob = blob.transpose(2, 0, 1)[None]  # NCHW
        outs = self._model.run(None, {self._input_name: blob})[0]  # (1, 84, 8400)
        pred = outs[0].T  # (8400, 84): cx cy w h + 80 class scores

        boxes_xywh = pred[:, :4]
        scores_all = pred[:, 4:]
        cls_ids = scores_all.argmax(axis=1)
        confs = scores_all[np.arange(len(scores_all)), cls_ids]

        keep = confs >= float(self.config.confidence)
        boxes_xywh, cls_ids, confs = boxes_xywh[keep], cls_ids[keep], confs[keep]
        if len(boxes_xywh) == 0:
            return []

        # xywh (center, model space) → xyxy (original frame space)
        scale, pad_x, pad_y = self._letterbox_meta
        xyxy = boxes_xywh.copy()
        xyxy[:, 0] = (boxes_xywh[:, 0] - boxes_xywh[:, 2] / 2 - pad_x) / scale
        xyxy[:, 1] = (boxes_xywh[:, 1] - boxes_xywh[:, 3] / 2 - pad_y) / scale
        xyxy[:, 2] = (boxes_xywh[:, 0] + boxes_xywh[:, 2] / 2 - pad_x) / scale
        xyxy[:, 3] = (boxes_xywh[:, 1] + boxes_xywh[:, 3] / 2 - pad_y) / scale
        xyxy[:, 0::2] = np.clip(xyxy[:, 0::2], 0, w0)
        xyxy[:, 1::2] = np.clip(xyxy[:, 1::2], 0, h0)

        # class-aware NMS
        idxs = cv2.dnn.NMSBoxes(
            [[int(x1), int(y1), int(x2 - x1), int(y2 - y1)]
             for x1, y1, x2, y2 in xyxy],
            [float(c) for c in confs],
            float(self.config.confidence),
            float(self.config.iou),
        )
        if idxs is None or len(idxs) == 0:
            return []
        names = self._names or {}
        events: list[VisionEvent] = []
        for i in np.asarray(idxs).flatten():
            cls_id = int(cls_ids[i])
            label = str(names.get(cls_id, cls_id))
            if self.config.classes and label not in self.config.classes:
                continue
            x1, y1, x2, y2 = (int(round(v)) for v in xyxy[i])
            events.append(VisionEvent(
                type="object_detected",
                timestamp=timestamp if timestamp is not None else time(),
                label=label,
                confidence=float(confs[i]),
                bbox=(x1, y1, x2 - x1, y2 - y1),
            ))
        return events

    def _letterbox(self, frame: Any, size: int) -> Any:
        """Resize preserving aspect ratio + pad; stores scale/pad for inverse."""
        import cv2
        import numpy as np
        h0, w0 = frame.shape[:2]
        scale = min(size / w0, size / h0)
        nw, nh = int(round(w0 * scale)), int(round(h0 * scale))
        resized = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
        pad_x, pad_y = (size - nw) // 2, (size - nh) // 2
        canvas = np.full((size, size, 3), 114, dtype=np.uint8)
        canvas[pad_y:pad_y + nh, pad_x:pad_x + nw] = resized
        self._letterbox_meta = (scale, pad_x, pad_y)
        return canvas

    # ── Legacy ultralytics path (dev machines) ─────────────────────────
    def _detect_ultralytics(self, frame: Any, timestamp: float | None) -> list[VisionEvent]:
        kwargs = {
            "conf": self.config.confidence,
            "iou": self.config.iou,
            "verbose": False,
        }
        if self.config.device != "auto":
            kwargs["device"] = self.config.device
        result = self._model.predict(frame, **kwargs)[0]
        names = result.names or {}
        events: list[VisionEvent] = []
        boxes = getattr(result, "boxes", None)
        if boxes is None:
            return []
        for box in boxes:
            cls_id = int(box.cls[0].item())
            label = str(names.get(cls_id, cls_id))
            if self.config.classes and label not in self.config.classes:
                continue
            xyxy = [int(round(value)) for value in box.xyxy[0].tolist()]
            confidence = float(box.conf[0].item())
            events.append(VisionEvent(
                type="object_detected",
                timestamp=timestamp if timestamp is not None else time(),
                label=label,
                confidence=confidence,
                bbox=(xyxy[0], xyxy[1], xyxy[2] - xyxy[0], xyxy[3] - xyxy[1]),
            ))
        return events


def default_detector(model_path: str | Path | None = None) -> ObjectDetector:
    """Create a detector with conservative defaults for SonuAI."""
    return ObjectDetector(DetectorConfig(model_path=model_path))
