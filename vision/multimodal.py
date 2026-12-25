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

    def ask(
        self,
        frame: Any,
        question: str = "Describe this image in detail.",
        *,
        captured_at: float | None = None,
        source: str = "webcam",
        device_id: str | None = None,
        camera_index: int | None = None,
    ) -> str:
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
        if captured_at is None:
            self.error = "The camera frame capture time could not be verified; no frame was sent."
            return self.error
        try:
            from core.vision.source_selection import selected_device_id, selected_source
            import user_profile as _up
            profile = _up.get_profile()
            if selected_source(profile, "camera") != str(source or "").strip().lower():
                self.error = "The selected camera source changed; no frame was sent."
                return self.error
            if str(source or "").startswith("mobile_") and (
                not device_id or selected_device_id(profile, "camera") != str(device_id)
            ):
                self.error = "The selected paired camera changed or is unpinned; no frame was sent."
                return self.error
            if camera_index is not None and profile.get("vision_camera_index") != camera_index:
                self.error = "The selected webcam index changed; no frame was sent."
                return self.error
        except Exception:
            self.error = "The selected camera source could not be verified; no frame was sent."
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
            response = vision_generate(
                self.model,
                [types.Part.from_bytes(data=encoded.tobytes(), mime_type="image/jpeg"), rich_q],
                fallback_model="gemini-3.5-flash-lite",
                source=source,
                captured_at=captured_at,
                pinned_source=source,
                device_id=device_id,
                camera_index=camera_index,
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
