"""Optional multimodal provider for high-quality captioning and VQA."""

from __future__ import annotations

from typing import Any


def _camera_cloud_vision_enabled() -> bool:
    """Require both camera-capture and cloud-vision consent at the send boundary."""
    try:
        from core.privacy import is_capability_enabled
        return is_capability_enabled("camera_vision")
    except Exception:
        return False


class MultimodalVision:
    """Use the configured Gemini API only when camera and cloud consent allow it."""

    def __init__(self, model: str = "gemini-3.8-flash"):
        self.model = model
        self._client = None
        self.error: str | None = None

    def _load(self) -> bool:
        if self._client is not None:
            return True
        try:
            from google import genai
            from api_keys import next_key
            self._client = genai.Client(api_key=next_key())
            return True
        except Exception as exc:
            self.error = f"Multimodal provider unavailable: {exc}"
            return False

    def ask(self, frame: Any, question: str = "Describe this image in detail.") -> str:
        if frame is None:
            return "No camera frame was provided."
        # Recheck capture consent immediately before any frame encoding/provider
        # setup. Camera permission may have been revoked after the frame was read.
        if not _camera_cloud_vision_enabled():
            self.error = (
                "Camera capture and cloud vision consent are required; "
                "no frame was sent."
            )
            return self.error
        if not self._load():
            return self.error or "Multimodal provider unavailable."
        try:
            import cv2
            from google.genai import types
            from api_keys import vision_generate
            ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 88])
            if not ok:
                return "Could not encode the camera frame."
            rich_q = (
                "You are SonuAI's live webcam vision analyzer. Even if indoor lighting is dim, "
                "carefully describe all visible details (person, posture, expression, clothing, "
                "objects, and room background) in 2 concise sentences.\n\n"
                f"Question: {question}"
            )
            # Retries 503/high-demand with backoff + key rotation, then a
            # lighter fallback model — a single spike must not kill vision.
            response = vision_generate(
                self.model,
                [types.Part.from_bytes(data=encoded.tobytes(),
                                       mime_type="image/jpeg"), rich_q],
                fallback_model="gemini-3.5-flash-lite",
                source="camera",
            )
            return (response.text or "No visual answer returned.").strip()
        except Exception as exc:
            msg = str(exc)
            if "503" in msg or "UNAVAILABLE" in msg:
                self.error = ("Vision is busy right now (high demand) — "
                              "please try again in a few seconds.")
            else:
                self.error = f"Multimodal inference failed: {msg[:160]}"
            return self.error
