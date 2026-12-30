"""One-shot visual requests keep cloud consent, source pins, and transient frame grants."""
from __future__ import annotations

import base64
import time
from types import SimpleNamespace


def test_one_shot_capture_requires_source_and_cloud_permissions(monkeypatch):
    from core import privacy
    from actions import screen_processor

    allowed = {"screen", "camera", "cloud_vision"}
    monkeypatch.setattr(
        privacy,
        "missing_consents",
        lambda capability: tuple(
            name for name in privacy.CAPABILITY_REQUIREMENTS[capability]
            if name not in allowed
        ),
    )
    assert screen_processor._visual_consent("screen", request_driven=True) == (True, ())
    assert screen_processor._visual_consent("camera", request_driven=True) == (True, ())

    allowed.remove("screen")
    assert not screen_processor._visual_consent("screen", request_driven=True)[0]
    assert screen_processor._visual_consent("camera", request_driven=True)[0]
    allowed.remove("camera")
    assert not screen_processor._visual_consent("camera", request_driven=True)[0]
    allowed.remove("cloud_vision")
    assert not screen_processor._visual_consent("screen", request_driven=True)[0]


def test_pc_webcam_one_shot_gate_requires_camera_and_cloud_vision(monkeypatch):
    from core import privacy
    from core.vision.camera_broker import _capture_permission_ok

    allowed = {"camera", "cloud_vision"}
    monkeypatch.setattr(privacy, "is_enabled", lambda control: control in allowed)
    assert _capture_permission_ok(request_driven=True) is True
    allowed.remove("camera")
    assert _capture_permission_ok(request_driven=True) is False
    assert _capture_permission_ok(request_driven=False) is False
    allowed.add("camera")
    allowed.remove("cloud_vision")
    assert _capture_permission_ok(request_driven=True) is False
    assert _capture_permission_ok(request_driven=False) is True


def test_runtime_visual_revocation_overrides_stale_profile_opt_ins(monkeypatch):
    from core.privacy import consent

    monkeypatch.setattr(consent, "_RUNTIME_DISABLED_CONTROLS", set())
    legacy_profile = {
        "privacy_screen_visible": True,
        "privacy_camera_enabled": True,
        "privacy_cloud_vision_enabled": True,
    }
    assert consent.set_runtime_disabled("screen", True)
    assert consent.set_runtime_disabled("camera", True)
    assert not consent.is_enabled("screen", legacy_profile)
    assert not consent.is_enabled("camera", legacy_profile)
    assert not consent.is_capability_enabled("screen_process", legacy_profile)
    assert not consent.is_frame_source_enabled("mobile_camera_front", legacy_profile)
    assert consent.is_enabled("cloud_vision", legacy_profile)


def test_request_text_pins_phone_camera_and_screen_to_the_authenticated_pair(monkeypatch):
    from core.mobile import mobile_bridge
    from actions import screen_processor

    paired = SimpleNamespace(
        get_bound_device_id=lambda: "phone-1",
        get_status_snapshot=lambda: {"primary_device": {"camera_facing": "back"}},
    )
    monkeypatch.setattr(mobile_bridge, "get_mobile_bridge", lambda: paired)

    screen, device, camera_index = screen_processor._selected_visual_source(
        "screen", "Read the screen on my paired phone", request_driven=True
    )
    assert (screen, device, camera_index) == ("mobile_screen", "phone-1", None)
    camera, device, camera_index = screen_processor._selected_visual_source(
        "camera", "Look through my paired phone rear camera", request_driven=True
    )
    assert (camera, device, camera_index) == ("mobile_camera_back", "phone-1", None)
    screen, device, _ = screen_processor._selected_visual_source(
        "screen", "Inspect my phone, then read its screen", request_driven=True
    )
    assert (screen, device) == ("mobile_screen", "phone-1")
    assert screen_processor._visual_pin_is_current(
        "screen", "mobile_screen", "phone-1", request_driven=True
    )
    assert not screen_processor._visual_pin_is_current(
        "screen", "mobile_screen", "other-phone", request_driven=True
    )


def test_request_driven_pc_webcam_passes_a_verified_device_index_through_capture(monkeypatch):
    from core import privacy
    from core.vision import camera_broker
    from actions import screen_processor

    monkeypatch.setattr(privacy, "is_enabled", lambda control: control == "cloud_vision")
    monkeypatch.setattr(screen_processor, "_visual_consent", lambda _angle, **_kwargs: (True, ()))
    monkeypatch.setattr(camera_broker, "load_saved_camera_index", lambda: 3)
    calls = []

    def _capture(**kwargs):
        calls.append(kwargs)
        return object(), 123.0, 3

    monkeypatch.setattr(camera_broker, "capture_verified_frame", _capture)
    monkeypatch.setattr(screen_processor, "_encode_frame_jpeg", lambda *_args, **_kwargs: b"safe-jpeg")

    jpeg, meta = screen_processor._capture_camera(
        source="webcam",
        device_id="",
        camera_index=None,
        return_meta=True,
        request_driven=True,
        user_text="Inspect my PC webcam",
    )
    assert jpeg == b"safe-jpeg"
    assert meta["camera_index"] == 3
    assert meta["timestamp"] == 123.0
    assert len(calls) == 1
    assert calls[0]["request_driven"] is True
    assert calls[0]["return_index"] is True


def test_explicit_mobile_commands_bypass_persisted_capture_toggle_only_for_one_shots():
    from core.mobile.mobile_bridge import _required_consent_for_command

    assert _required_consent_for_command("start_screen_share", {}) == "screen"
    assert _required_consent_for_command(
        "start_screen_share", {"sonu_request_driven_capture": True}
    ) == ""
    assert _required_consent_for_command("switch_camera", {"facing": "back"}) == "camera"
    assert _required_consent_for_command(
        "switch_camera",
        {"facing": "back", "sonu_request_driven_capture": True},
    ) == ""
    assert _required_consent_for_command(
        "switch_camera",
        {"facing": "back", "sonu_request_driven_capture": "true"},
    ) == "camera"


def test_mobile_frame_grant_is_exact_source_device_fresh_and_memory_only(tmp_path, monkeypatch):
    monkeypatch.setenv("SONUAI_DATA_DIR", str(tmp_path / "sonu-data"))
    from core.mobile import mobile_bridge

    monkeypatch.setattr(mobile_bridge, "_frame_consent_enabled", lambda _source: False)
    bridge = mobile_bridge.SonuMobileBridge(config_path=tmp_path / "bridge.json")
    image = b"\xff\xd8\xff\xe0" + (b"x" * 300) + b"\xff\xd9"
    now = time.time()
    with bridge._lock:
        bridge._request_visual_frames[("phone-1", "screen")] = now

    try:
        payload = {
            "device_id": "phone-1",
            "source": "screen",
            "jpeg_b64": base64.b64encode(image).decode("ascii"),
        }
        assert not bridge.ingest_mobile_frame({**payload, "device_id": "other-phone"})
        assert not bridge.ingest_mobile_frame({**payload, "source": "camera_front"})
        assert bridge.ingest_mobile_frame(payload)
        assert not bridge._rolling_frame_path.exists()

        frame, meta = bridge.get_latest_frame(
            max_age_sec=5, source="mobile_screen", device_id="phone-1"
        )
        assert frame == image
        assert meta["source"] == "screen"
        assert meta["device_id"] == "phone-1"
        assert meta["ts"] >= now

        with bridge._lock:
            bridge._request_visual_frames.clear()
        frame, meta = bridge.get_latest_frame(
            max_age_sec=5, source="mobile_screen", device_id="phone-1"
        )
        assert frame is None and meta == {}
        assert not bridge._rolling_frame_path.exists()
    finally:
        bridge.stop()


def test_generic_one_shot_uses_persisted_screen_camera_and_webcam_pins(monkeypatch):
    import user_profile
    from actions import screen_processor

    profile = {
        "vision_screen_source": "mobile_screen",
        "vision_screen_device_id": "phone-1",
        "vision_camera_source": "mobile_camera_back",
        "vision_camera_device_id": "phone-1",
        "vision_camera_index": None,
    }
    monkeypatch.setattr(user_profile, "get_profile", lambda: dict(profile))
    monkeypatch.setattr(
        __import__("core.mobile.mobile_bridge", fromlist=["get_mobile_bridge"]),
        "get_mobile_bridge",
        lambda: SimpleNamespace(get_bound_device_id=lambda: "phone-1"),
    )

    screen = screen_processor._selected_visual_source(
        "screen", "What is visible on the screen?", request_driven=True
    )
    camera = screen_processor._selected_visual_source(
        "camera", "Describe what the camera sees", request_driven=True
    )
    assert screen == ("mobile_screen", "phone-1", None)
    assert camera == ("mobile_camera_back", "phone-1", None)
    assert screen_processor._request_uses_persisted_pin("screen", "Read my screen", True)

    profile.update({
        "vision_camera_source": "webcam",
        "vision_camera_device_id": "",
        "vision_camera_index": 3,
    })
    assert screen_processor._selected_visual_source(
        "camera", "Describe what the camera sees", request_driven=True
    ) == ("webcam", "", 3)


def test_explicit_visual_target_overrides_pin_for_one_request_only(monkeypatch):
    import user_profile
    from core.mobile import mobile_bridge
    from actions import screen_processor

    profile = {
        "vision_screen_source": "desktop",
        "vision_screen_device_id": "",
        "vision_camera_source": "mobile_camera_front",
        "vision_camera_device_id": "phone-1",
        "vision_camera_index": None,
    }
    monkeypatch.setattr(user_profile, "get_profile", lambda: dict(profile))
    monkeypatch.setattr(
        mobile_bridge,
        "get_mobile_bridge",
        lambda: SimpleNamespace(get_bound_device_id=lambda: "phone-1", get_status_snapshot=lambda: {"primary_device": {"camera_facing": "front"}}),
    )

    assert screen_processor._selected_visual_source(
        "screen", "Read my paired phone screen", request_driven=True
    ) == ("mobile_screen", "phone-1", None)
    assert screen_processor._selected_visual_source(
        "camera", "Look through my phone rear camera", request_driven=True
    ) == ("mobile_camera_back", "phone-1", None)
    assert screen_processor._selected_visual_source(
        "camera", "Inspect my PC webcam", request_driven=True
    ) == ("webcam", "", None)
    assert profile["vision_screen_source"] == "desktop"
    assert profile["vision_camera_source"] == "mobile_camera_front"
    assert not screen_processor._request_uses_persisted_pin("screen", "Read my phone screen", True)


def test_persisted_pin_change_is_rechecked_for_request_driven_capture(monkeypatch):
    import user_profile
    from core.mobile import mobile_bridge
    from actions import screen_processor

    profile = {
        "vision_screen_source": "mobile_screen",
        "vision_screen_device_id": "phone-1",
        "vision_camera_source": "webcam",
        "vision_camera_device_id": "",
        "vision_camera_index": None,
    }
    monkeypatch.setattr(user_profile, "get_profile", lambda: dict(profile))
    monkeypatch.setattr(
        mobile_bridge,
        "get_mobile_bridge",
        lambda: SimpleNamespace(get_bound_device_id=lambda: "phone-1"),
    )
    assert screen_processor._visual_pin_is_current(
        "screen", "mobile_screen", "phone-1",
        request_driven=True, enforce_source_pin=True,
    )
    profile["vision_screen_source"] = "desktop"
    assert not screen_processor._visual_pin_is_current(
        "screen", "mobile_screen", "phone-1",
        request_driven=True, enforce_source_pin=True,
    )
    # An explicit one-shot phone request remains permitted by its own route
    # selection even when the saved default points at the desktop.
    assert screen_processor._visual_pin_is_current(
        "screen", "mobile_screen", "phone-1",
        request_driven=True, enforce_source_pin=False,
    )
