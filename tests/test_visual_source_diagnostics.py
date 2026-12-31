from __future__ import annotations

import base64
import sys
import time
import types


def test_live_visual_feed_defaults_off_when_profile_is_missing_or_malformed():
    import user_profile

    # v2.9.6 (user directive): vision is ALWAYS ON — a missing or
    # malformed pin defaults to the SCREEN live feed (capture remains
    # gated by the Privacy consents). Only an explicit saved "off"
    # (user switched it off in Privacy / by voice) stays off.
    normalized = user_profile._normalize_vision_preferences({})
    assert normalized["vision_live_source"] == "screen"
    normalized = user_profile._normalize_vision_preferences({"vision_live_source": "unknown"})
    assert normalized["vision_live_source"] == "screen"
    normalized = user_profile._normalize_vision_preferences({"vision_live_source": "off"})
    assert normalized["vision_live_source"] == "off"


def test_mobile_camera_pin_discards_legacy_pc_webcam_index(monkeypatch):
    import user_profile
    from actions import screen_processor

    normalized = user_profile._normalize_vision_preferences({
        "vision_camera_source": "mobile_camera_front",
        "vision_camera_device_id": "phone-1",
        "vision_camera_index": 2,
    })
    assert normalized["vision_camera_index"] is None

    monkeypatch.setattr(user_profile, "get_profile", lambda: {
        **normalized,
        "vision_camera_index": 2,  # Simulate an old on-disk profile before normalization.
    })
    source, device, index = screen_processor._selected_visual_source("camera")
    assert (source, device, index) == ("mobile_camera_front", "phone-1", None)
    assert screen_processor._visual_pin_is_current(
        "camera", "mobile_camera_front", "phone-1", camera_index=None
    )


def test_mobile_camera_preview_never_opens_the_pc_webcam(monkeypatch):
    from actions import screen_processor

    preview_calls: list[dict] = []
    fake_module = types.ModuleType("actions.vision_gesture")
    fake_module.vision_gesture = lambda args, **_kwargs: preview_calls.append(args)
    monkeypatch.setitem(sys.modules, "actions.vision_gesture", fake_module)
    monkeypatch.setattr(screen_processor, "_visual_consent", lambda _angle, **_kwargs: (True, ()))
    monkeypatch.setattr(
        screen_processor,
        "_selected_visual_source",
        lambda _kind: ("mobile_camera_front", "phone-1", None),
    )
    monkeypatch.setattr(screen_processor, "screen_process", lambda *_a, **_k: "mobile frame analyzed")

    assert screen_processor.camera_vision({"question": "What is in front of the phone?", "show_preview": True}) == "mobile frame analyzed"
    assert preview_calls == []


def test_mobile_camera_preview_is_blocked_without_capture_and_cloud_consent(monkeypatch):
    from actions import screen_processor

    monkeypatch.setattr(screen_processor, "_visual_consent", lambda _angle, **_kwargs: (False, ("camera", "cloud_vision")))
    monkeypatch.setattr(
        screen_processor,
        "screen_process",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("blocked preview must not continue")),
    )
    result = screen_processor.camera_vision({"question": "Describe the camera", "show_preview": True})
    assert "Camera preview is blocked" in result


def test_mobile_frame_status_reports_freshness_without_returning_image_bytes(tmp_path, monkeypatch):
    monkeypatch.setenv("SONUAI_DATA_DIR", str(tmp_path / "sonu-data"))
    from core.mobile import mobile_bridge

    monkeypatch.setattr(mobile_bridge, "_frame_consent_enabled", lambda _source: True)
    bridge = mobile_bridge.SonuMobileBridge(config_path=tmp_path / "bridge.json")
    frame = b"\xff\xd8\xff\xe0" + (b"x" * 300) + b"\xff\xd9"
    assert bridge.ingest_mobile_frame({
        "device_id": "phone-1",
        "source": "screen",
        "jpeg_b64": base64.b64encode(frame).decode("ascii"),
    })

    status = bridge.get_latest_frame_status(
        max_age_sec=5, source="mobile_screen", device_id="phone-1"
    )
    assert status["state"] == "fresh"
    assert status["age_seconds"] <= 5
    assert "jpeg" not in status and "bytes" not in status
    assert "device_id" not in status

    slot = bridge._frame_slots[("phone-1", "screen")]
    bridge._frame_slots[("phone-1", "screen")] = (
        slot[0], {**slot[1], "ts": time.time() - 30}
    )
    stale = bridge.get_latest_frame_status(
        max_age_sec=5, source="mobile_screen", device_id="phone-1"
    )
    assert stale["state"] == "stale"
    assert stale["age_seconds"] >= 29


def test_mobile_frame_ingress_requires_a_real_source_device_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("SONUAI_DATA_DIR", str(tmp_path / "sonu-data"))
    from core.mobile import mobile_bridge

    monkeypatch.setattr(mobile_bridge, "_frame_consent_enabled", lambda _source: True)
    bridge = mobile_bridge.SonuMobileBridge(config_path=tmp_path / "bridge.json")
    payload = {
        "source": "camera_front",
        "jpeg_b64": base64.b64encode(b"x" * 256).decode("ascii"),
    }
    assert not bridge.ingest_mobile_frame(payload)
    assert not bridge.ingest_mobile_frame({**payload, "device_id": ""})
    assert not bridge.ingest_mobile_frame({**payload, "device_id": "phone/../../other"})
    assert bridge.ingest_mobile_frame({**payload, "device_id": "phone-1"})


def test_phone_specific_screen_request_does_not_fall_back_to_pc_display(monkeypatch):
    from actions import screen_processor

    monkeypatch.setattr(screen_processor, "_visual_consent", lambda _angle, **_kwargs: (True, ()))
    monkeypatch.setattr(
        screen_processor,
        "_selected_visual_source",
        lambda _kind, *_args, **_kwargs: ("desktop", "", None),
    )
    monkeypatch.setattr(
        screen_processor,
        "_capture_screenshot",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("must not capture a different source")),
    )

    result = screen_processor.screen_process({
        "angle": "screen",
        "text": "Please read the screen on my phone",
    })
    assert "names the phone screen" in result
    assert "No screen was captured or substituted" in result


def test_phone_camera_request_does_not_fall_back_to_pc_webcam(monkeypatch):
    from actions import screen_processor

    monkeypatch.setattr(screen_processor, "_visual_consent", lambda _angle, **_kwargs: (True, ()))
    monkeypatch.setattr(
        screen_processor,
        "_selected_visual_source",
        lambda _kind, *_args, **_kwargs: ("webcam", "", None),
    )
    monkeypatch.setattr(
        screen_processor,
        "_capture_camera",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("must not open another camera")),
    )

    result = screen_processor.screen_process({
        "angle": "camera",
        "text": "What is in front of my phone camera?",
    })
    assert "names the phone camera" in result
    assert "No alternate camera was opened" in result


def test_vision_diagnostics_are_metadata_only_and_explain_phone_setup():
    from core.vision.diagnostics import format_vision_status, vision_status_snapshot

    class FakeBridge:
        def get_status_snapshot(self):
            return {"connected": True, "active_count": 1}

        def get_latest_frame_status(self, **_kwargs):
            return {"state": "unavailable", "age_seconds": None}

        def capture_pc_screen_jpeg(self, **_kwargs):
            raise AssertionError("status must not capture")

    profile = {
        "vision_screen_source": "mobile_screen",
        "vision_screen_device_id": "phone-1",
        "vision_camera_source": "mobile_camera_front",
        "vision_camera_device_id": "phone-1",
        "vision_live_source": "off",
        "privacy_screen_visible": True,
        "privacy_camera_enabled": True,
        "privacy_cloud_vision_enabled": True,
    }
    snapshot = vision_status_snapshot(profile=profile, bridge=FakeBridge())
    report = format_vision_status(snapshot)
    assert snapshot["capture_started"] is False
    assert snapshot["provider_contacted"] is False
    assert "Screen Share" in report
    assert "Paired phone: connected (1 active device(s))" in report
    assert "Background AI feed setting: off" in report
    assert "no fresh frame; Android OS access has not been confirmed" in report
    assert "phone-1" not in report


def test_vision_status_distinguishes_active_android_capture_from_permission_only():
    from core.vision.diagnostics import format_vision_status, vision_status_snapshot

    class ActivePhoneBridge:
        def get_status_snapshot(self):
            return {
                "connected": True,
                "active_count": 1,
                "primary_device": {"screen_sharing": True, "camera_facing": "off"},
            }

        def get_latest_frame_status(self, *, source, **_kwargs):
            if source == "mobile_screen":
                return {"state": "fresh", "age_seconds": 0.3}
            return {"state": "unavailable", "age_seconds": None}

    profile = {
        "privacy_screen_visible": True,
        "privacy_camera_enabled": True,
        "privacy_cloud_vision_enabled": True,
        "vision_live_source": "off",
    }
    snapshot = vision_status_snapshot(profile=profile, bridge=ActivePhoneBridge())
    report = format_vision_status(snapshot)
    assert snapshot["status_query_started_capture"] is False
    assert snapshot["mobile"]["screen_capture_active"] is True
    assert "Android OS capture is active; a fresh frame is available (0.3s old)" in report


def test_vision_status_reports_android_capture_without_reading_frames_when_sonu_permission_is_off():
    from core.vision.diagnostics import format_vision_status, vision_status_snapshot

    class ActiveScreenBridge:
        def get_status_snapshot(self):
            return {
                "connected": True,
                "active_count": 1,
                "primary_device": {"screen_sharing": True, "camera_facing": "off"},
            }

        def get_latest_frame_status(self, *, source, **_kwargs):
            if source == "mobile_screen":
                raise AssertionError("frame metadata must not be read after consent is revoked")
            return {"state": "unavailable", "age_seconds": None}

    profile = {
        "privacy_screen_visible": False,
        "privacy_camera_enabled": True,
        "privacy_cloud_vision_enabled": True,
        "vision_live_source": "off",
    }
    snapshot = vision_status_snapshot(profile=profile, bridge=ActiveScreenBridge())
    report = format_vision_status(snapshot)
    assert snapshot["mobile"]["inputs"]["mobile_screen"]["os_capture_active"] is True
    assert snapshot["mobile"]["inputs"]["mobile_screen"]["state"] == "capture_permission_off"
    assert "Android OS capture is active, but SonuAI permission is OFF; no frame was read" in report


def test_vision_status_reports_the_active_rear_camera_not_the_front_camera():
    from core.vision.diagnostics import format_vision_status, vision_status_snapshot

    class RearCameraBridge:
        def get_status_snapshot(self):
            return {
                "connected": True,
                "active_count": 1,
                "primary_device": {"screen_sharing": False, "camera_facing": "back"},
            }

        def get_latest_frame_status(self, *, source, **_kwargs):
            if source == "mobile_camera_back":
                return {"state": "fresh", "age_seconds": 0.4}
            return {"state": "unavailable", "age_seconds": None}

    profile = {
        "privacy_screen_visible": True,
        "privacy_camera_enabled": True,
        "privacy_cloud_vision_enabled": True,
        "vision_live_source": "off",
    }
    snapshot = vision_status_snapshot(profile=profile, bridge=RearCameraBridge())
    report = format_vision_status(snapshot)
    assert snapshot["mobile"]["camera_facing"] == "back"
    assert snapshot["mobile"]["inputs"]["mobile_camera_front"]["os_capture_active"] is False
    assert snapshot["mobile"]["inputs"]["mobile_camera_back"]["os_capture_active"] is True
    assert "phone camera: Android OS capture is active; a fresh frame is available (0.4s old)" in report


def test_phone_stream_tools_and_source_hints_are_registered():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    source = (root / "main.py").read_text(encoding="utf-8")
    prompt = (root / "core/prompt.txt").read_text(encoding="utf-8")
    assert '"name": "vision_status"' in source
    assert '"vision_status":     (_vision_status, 10)' in source
    assert "mobile_camera_front" in source and "mobile_screen" in source
    assert "Optional continuous/live feed defaults OFF" in prompt


def test_vision_status_reports_persisted_one_shot_sources_without_device_ids(monkeypatch):
    from core.vision import diagnostics

    seen = []

    class PinnedPhoneBridge:
        def get_status_snapshot(self):
            return {
                "connected": True,
                "active_count": 1,
                "primary_device": {"screen_sharing": False, "camera_facing": "off"},
            }

        def get_latest_frame_status(self, *, source, device_id=None, **_kwargs):
            seen.append((source, device_id))
            return {"state": "fresh", "age_seconds": 0.2}

        def capture_pc_screen_jpeg(self, **_kwargs):
            raise AssertionError("status must never capture a frame")

    monkeypatch.setattr(diagnostics, "_dependency_available", lambda _name: False)
    profile = {
        "vision_screen_source": "mobile_screen",
        "vision_screen_device_id": "phone-1",
        "vision_camera_source": "mobile_camera_back",
        "vision_camera_device_id": "phone-1",
        "vision_live_source": "off",
        "privacy_screen_visible": True,
        "privacy_camera_enabled": True,
        "privacy_cloud_vision_enabled": True,
    }
    snapshot = diagnostics.vision_status_snapshot(profile=profile, bridge=PinnedPhoneBridge())
    report = diagnostics.format_vision_status(snapshot)

    assert snapshot["screen"]["source"] == "mobile_screen"
    assert snapshot["camera"]["source"] == "mobile_camera_back"
    assert snapshot["screen"]["dependency_available"] is True
    assert snapshot["camera"]["dependency_available"] is True
    assert snapshot["screen"]["state"] == "fresh_mobile_frame_available"
    assert snapshot["camera"]["state"] == "fresh_mobile_frame_available"
    assert ("mobile_screen", "phone-1") in seen
    assert ("mobile_camera_back", "phone-1") in seen
    assert "PC desktop screen" not in report
    assert "PC webcam" not in report
    assert "phone-1" not in report
    assert snapshot["capture_started"] is False
    assert snapshot["provider_contacted"] is False
