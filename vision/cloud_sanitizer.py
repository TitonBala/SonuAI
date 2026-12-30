"""Local best-effort face blurring before an opted-in image reaches a provider.

This module does not capture frames or make network calls. It fails closed if
capture/cloud consent, freshness, decoding, or the face-blur pipeline cannot be
verified. The local Haar detector is a privacy aid, not a guarantee that every
face or other sensitive item will be redacted.
"""
from __future__ import annotations

import itertools
import threading
import time
from typing import Any

from vision.camera_manager import FramePacket
from vision.face_privacy import FacePrivacyProcessor
from vision.runtime import RuntimeConfig
from vision.vision_pipeline import VisionPipeline

_PIPELINE: VisionPipeline | None = None
_PIPELINE_LOCK = threading.Lock()
_SEQUENCE = itertools.count(1)


def _pipeline() -> VisionPipeline:
    global _PIPELINE
    with _PIPELINE_LOCK:
        if _PIPELINE is None:
            _PIPELINE = VisionPipeline(
                privacy=FacePrivacyProcessor(),
                runtime_config=RuntimeConfig(
                    max_fps=30,
                    max_frame_age_seconds=5.0,
                    cache_enabled=False,
                    cache_max_entries=0,
                ),
            )
        return _PIPELINE


def _consent_allows(source: str, *, request_driven: bool = False) -> bool:
    try:
        from core.privacy import is_enabled, is_frame_source_enabled, frame_source_control
        if not is_enabled("cloud_vision"):
            return False
        control = frame_source_control(source)
        if control:
            return bool(request_driven or is_frame_source_enabled(source))
        return str(source or "").strip().lower().replace("-", "_") in {
            "manual", "user_image", "image_file", "upload"
        }
    except Exception:
        return False


def sanitize_image_for_cloud(
    image: bytes | bytearray | memoryview | Any,
    *,
    source: str,
    timestamp: float | None = None,
    max_age_sec: float = 5.0,
    request_driven: bool = False,
) -> tuple[bytes | None, str]:
    """Return a JPEG with locally detected faces blurred, or ``None`` + reason.

    ``source`` must be a known consented sensor label (desktop/webcam/mobile) or
    an explicitly user-provided still-image label. Original bytes are never
    stored, logged, cached, or returned by this helper.
    """
    source = str(source or "").strip().lower().replace("-", "_").replace(" ", "_")
    if not _consent_allows(source, request_driven=request_driven):
        return None, "consent_not_enabled"

    try:
        captured_at = time.time() if timestamp is None else float(timestamp)
        age = time.time() - captured_at
        max_age = max(0.0, float(max_age_sec))
    except (TypeError, ValueError, OverflowError):
        return None, "invalid_timestamp_or_freshness_policy"
    if age < -60.0 or age > max_age:
        return None, "stale_frame"

    try:
        import cv2
        import numpy as np
        if isinstance(image, (bytes, bytearray, memoryview)):
            raw = bytes(image)
            if not raw or len(raw) > 24 * 1024 * 1024:
                return None, "invalid_image"
            frame = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        else:
            frame = image
        if frame is None or not hasattr(frame, "shape") or len(frame.shape) < 2:
            return None, "invalid_image"
        if int(frame.shape[0]) <= 0 or int(frame.shape[1]) <= 0:
            return None, "invalid_image"
    except Exception:
        return None, "image_decoder_unavailable"

    # The frame was received NOW; its embedded timestamp may come from a
    # phone clock skewed minutes from this PC. The pipeline enforces its own
    # 5s freshness window, so clamp very old (but caller-allowed) timestamps
    # to receipt time instead of failing every mobile capture.
    packet_ts = captured_at if age <= 4.0 else time.time()
    packet = FramePacket(
        frame=frame,
        sequence=next(_SEQUENCE),
        timestamp=packet_ts,
        source=source,
    )
    try:
        result = _pipeline().process(packet)
    except Exception:
        return None, "privacy_pipeline_failed"
    if result.skipped_reason or result.sanitized_frame is None:
        return None, result.skipped_reason or "privacy_processing_failed"
    # Consent may be revoked while local inference is running. Check again at
    # the egress boundary, after processing and immediately before encoding.
    if not _consent_allows(source, request_driven=request_driven):
        return None, "consent_revoked"
    try:
        ok, encoded = cv2.imencode(
            ".jpg", result.sanitized_frame,
            [cv2.IMWRITE_JPEG_QUALITY, 82],
        )
        if not ok or encoded is None:
            return None, "image_encoding_failed"
        return encoded.tobytes(), "ready"
    except Exception:
        return None, "image_encoding_failed"
