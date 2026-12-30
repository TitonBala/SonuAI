"""Focused regressions for persona assembly, visual source pins, and voice status."""
from __future__ import annotations

import ast
import base64
import json
import time
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_runtime_style_helpers():
    import user_profile as up

    source_path = ROOT / "main.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    names = {
        "_normalize_mode",
        "_get_style_from_memory",
        "_get_voice_from_memory",
        "_romantic_style_allowed",
        "_character_runtime_style",
    }
    nodes = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    namespace = {"up": up, "VOICE_NAMES": [up.SINGLE_VOICE]}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source_path), "exec"), namespace)
    return up, namespace["_character_runtime_style"]


def test_all_character_overlays_are_assembled_without_role_blending():
    import user_profile as up

    profile_user = {"name": "Ayesha", "age": "24"}
    overlays = {cid: up.character_overlay(cid) for cid in up.CHARACTER_IDS}
    assert all(overlays.values())
    for cid in up.CHARACTER_IDS:
        prompt = up.prompt_extras({
            "language": "en",
            "active_character": cid,
            "user": profile_user,
        })
        assert f"Character id: {cid}" in prompt
        assert overlays[cid] in prompt
        for other in up.CHARACTER_IDS:
            if other != cid:
                assert overlays[other] not in prompt

    assert "fully platonic and non-romantic" not in up.prompt_extras({
        "active_character": "girlfriend", "language": "en", "user": profile_user,
    })
    missing_age = up.prompt_extras({
        "active_character": "girlfriend", "language": "en", "user": {},
    })
    assert "fully platonic and non-romantic" in missing_age
    assert "non-romantic/non-sexual at all times" in up.prompt_extras({
        "active_character": "sister", "language": "en", "user": profile_user,
    })


def test_registered_adult_check_fails_closed_for_ambiguous_or_inconsistent_age():
    import user_profile as up
    from datetime import date

    assert up.registered_user_is_adult({"age": "24"})
    assert up.registered_user_is_adult({"dob": "01/01/2000"})
    assert not up.registered_user_is_adult({})
    assert not up.registered_user_is_adult({"age": "17"})
    assert not up.registered_user_is_adult({"age": "18.5"})
    assert not up.registered_user_is_adult({"age": "121"})
    assert not up.registered_user_is_adult({"age": "24", "dob": "not-a-date"})
    assert not up.registered_user_is_adult({"age": "24", "dob": "01/01/2000"})
    assert not up.registered_user_is_adult({"dob": date.today().isoformat()})


def test_runtime_style_defaults_and_romantic_guard_follow_selected_character():
    up, resolve_style = _load_runtime_style_helpers()
    for cid in up.CHARACTER_IDS:
        profile = {"active_character": cid, "user": {"age": "24"}}
        mode, mood, voice = resolve_style(profile, {})
        char = up.DEFAULT_CHARACTERS[cid]
        if cid == "girlfriend":
            assert (mode, mood) == ("girlfriend", "romantic")
        else:
            assert (mode, mood) == (char["mode"], char["mood"])
        assert voice == up.SINGLE_VOICE

    # Explicit persisted settings cannot bypass family/age boundaries.
    prefs = {"preferences": {
        "assistant_mode": {"value": "girlfriend"},
        "assistant_mood": {"value": "romantic"},
    }}
    assert resolve_style({"active_character": "girlfriend", "user": {}}, prefs)[:2] == ("friend", "calm")
    assert resolve_style({"active_character": "sister", "user": {"age": "24"}}, prefs)[:2] == ("friend", "calm")
    assert resolve_style({"active_character": "girlfriend", "user": {"age": "24"}}, prefs)[:2] == ("girlfriend", "romantic")


def test_source_selection_normalizes_and_persists_first_mobile_device(tmp_path, monkeypatch):
    import user_profile as up
    from core.vision.source_selection import (
        remember_mobile_device_if_unset,
        selected_device_id,
        selected_source,
    )

    monkeypatch.setattr(up, "PROFILE_PATH", tmp_path / "profile.json")
    profile = up.save_profile({"vision_screen_source": "mobile_screen"})
    assert selected_source(profile, "screen") == "mobile_screen"
    assert remember_mobile_device_if_unset("screen", "mobile_screen", "phone-A") == "phone-A"
    assert selected_device_id(up.get_profile(), "screen") == "phone-A"
    assert remember_mobile_device_if_unset("screen", "desktop", "phone-B") == ""

    # If persistence fails while no device is pinned, the caller must reject
    # the frame rather than claim an in-memory device pin was safely stored.
    up.save_profile({"vision_screen_device_id": ""})
    monkeypatch.setattr(up, "_write_json", lambda *_args, **_kwargs: None)
    assert remember_mobile_device_if_unset("screen", "mobile_screen", "phone-B") == ""


def test_mobile_frame_slots_are_source_device_and_freshness_pinned(tmp_path, monkeypatch):
    monkeypatch.setenv("SONUAI_DATA_DIR", str(tmp_path / "sonu-data"))
    from core.mobile import mobile_bridge

    monkeypatch.setattr(mobile_bridge, "_frame_consent_enabled", lambda _source: True)
    bridge = mobile_bridge.SonuMobileBridge(config_path=tmp_path / "mobile.json")
    jpg_screen = b"S" * 256
    jpg_camera = b"C" * 256
    for device, source, raw in (
        ("phone-A", "screen", jpg_screen),
        ("phone-B", "camera_front", jpg_camera),
    ):
        assert bridge.ingest_mobile_frame({
            "device_id": device,
            "source": source,
            "jpeg_b64": base64.b64encode(raw).decode("ascii"),
        })

    assert bridge.get_latest_frame(source="mobile_screen", device_id="phone-A")[0] == jpg_screen
    assert bridge.get_latest_frame(source="mobile_camera_front", device_id="phone-B")[0] == jpg_camera
    assert bridge.get_latest_frame(source="mobile_screen", device_id="phone-B") == (None, {})
    assert bridge.get_latest_frame(source="mobile_camera_back", device_id="phone-B") == (None, {})

    slot = bridge._frame_slots[("phone-A", "screen")]
    bridge._frame_slots[("phone-A", "screen")] = (
        slot[0], {**slot[1], "ts": time.time() - 60.0}
    )
    assert bridge.get_latest_frame(source="mobile_screen", device_id="phone-A", max_age_sec=1.0) == (None, {})


def test_cloud_sanitizer_rejects_missing_consent_and_stale_frames(monkeypatch):
    from core import privacy
    from vision.cloud_sanitizer import sanitize_image_for_cloud

    monkeypatch.setattr(privacy, "is_enabled", lambda control: control == "cloud_vision")
    monkeypatch.setattr(privacy, "is_frame_source_enabled", lambda source: source == "desktop")
    fresh = time.time()
    assert sanitize_image_for_cloud(b"not-decoded", source="desktop", timestamp=fresh - 20, max_age_sec=5) == (None, "stale_frame")

    monkeypatch.setattr(privacy, "is_enabled", lambda _control: False)
    assert sanitize_image_for_cloud(b"not-decoded", source="desktop", timestamp=fresh) == (None, "consent_not_enabled")


def test_vision_generate_sanitizes_image_and_rechecks_source_pin_at_egress(monkeypatch, tmp_path):
    import api_keys
    import user_profile as up
    from vision import cloud_sanitizer

    profile = {
        "active_character": "bestfriend",
        "vision_screen_source": "desktop",
        "vision_screen_device_id": "",
        "vision_camera_source": "webcam",
        "vision_camera_device_id": "",
        "vision_camera_index": None,
    }
    monkeypatch.setattr(up, "get_profile", lambda: dict(profile))
    monkeypatch.setattr(api_keys, "_require_visual_source_consent", lambda _source=None, **_kwargs: None)
    sanitized_inputs = []

    def _fake_sanitize(image, **_kwargs):
        sanitized_inputs.append(image)
        return b"safe-blurred-jpeg", "ready"

    monkeypatch.setattr(cloud_sanitizer, "sanitize_image_for_cloud", _fake_sanitize)

    class _Part:
        def __init__(self, data, mime_type="image/jpeg"):
            self.inline_data = SimpleNamespace(data=data, mime_type=mime_type)

        @classmethod
        def from_bytes(cls, *, data, mime_type):
            return cls(data, mime_type)

    google_package = types.ModuleType("google")
    genai_module = types.ModuleType("google.genai")
    genai_module.types = SimpleNamespace(Part=_Part)
    provider_seen = []

    class _Models:
        def generate_content(self, **kwargs):
            provider_seen.append(kwargs)
            return SimpleNamespace(text="ok")

    class _Client:
        def __init__(self, **_kwargs):
            self.models = _Models()

    google_package.genai = SimpleNamespace(Client=lambda **kwargs: _Client(**kwargs))
    monkeypatch.setitem(__import__("sys").modules, "google", google_package)
    monkeypatch.setitem(__import__("sys").modules, "google.genai", genai_module)
    monkeypatch.setattr(api_keys, "get_all_keys", lambda: ["test-key"])
    monkeypatch.setattr(api_keys, "_expand_vision_model_chain", lambda *_args, **_kwargs: ["vision-test"])
    monkeypatch.setattr(api_keys, "_is_model_cooling", lambda *_args: False)

    captured_at = time.time()
    result = api_keys.vision_generate(
        "vision-test",
        [_Part(b"original-image"), "inspect"],
        source="desktop",
        captured_at=captured_at,
        pinned_source="desktop",
    )
    assert result.text == "ok"
    assert sanitized_inputs == [b"original-image"]
    sent_part = provider_seen[0]["contents"][0]
    assert sent_part.inline_data.data == b"safe-blurred-jpeg"

    # A pin changed by provider setup is caught before its generate_content call.
    provider_seen.clear()

    class _ChangingClient:
        def __init__(self, **_kwargs):
            profile["vision_screen_source"] = "mobile_screen"
            self.models = _Models()

    google_package.genai = SimpleNamespace(Client=lambda **kwargs: _ChangingClient(**kwargs))
    with pytest.raises(PermissionError, match="selected visual source changed"):
        api_keys.vision_generate(
            "vision-test",
            [_Part(b"original-image"), "inspect"],
            source="desktop",
            captured_at=time.time(),
            pinned_source="desktop",
        )
    assert provider_seen == []


def test_request_driven_provider_boundary_rechecks_persisted_pin_only_when_used(monkeypatch):
    import api_keys
    import user_profile as up
    from core.mobile import mobile_bridge

    profile = {
        "vision_screen_source": "mobile_screen",
        "vision_screen_device_id": "phone-1",
        "vision_camera_source": "webcam",
        "vision_camera_device_id": "",
        "vision_camera_index": None,
    }
    monkeypatch.setattr(up, "get_profile", lambda: dict(profile))
    monkeypatch.setattr(
        mobile_bridge,
        "get_mobile_bridge",
        lambda: SimpleNamespace(get_bound_device_id=lambda: "phone-1"),
    )

    kwargs = {
        "source": "mobile_screen",
        "pinned_source": "mobile_screen",
        "device_id": "phone-1",
        "camera_index": None,
        "request_driven": True,
        "enforce_source_pin": True,
    }
    api_keys._require_selected_visual_pin(**kwargs)
    profile["vision_screen_source"] = "desktop"
    with pytest.raises(PermissionError, match="selected visual source changed"):
        api_keys._require_selected_visual_pin(**kwargs)

    # An explicitly named phone source is a one-shot override; it still must
    # match the authenticated device but does not rewrite or enforce the default pin.
    api_keys._require_selected_visual_pin(**{**kwargs, "enforce_source_pin": False})


def test_wake_word_status_is_truthful_and_does_not_open_audio(monkeypatch):
    from actions import wake_word

    service = wake_word.WakeWordService(model_file="missing-test-model.onnx")
    monkeypatch.setattr(wake_word, "_microphone_consent_enabled", lambda: False)
    monkeypatch.setattr(wake_word, "_get_oww", lambda: None)
    monkeypatch.setattr(wake_word, "sd", None)
    monkeypatch.setattr(wake_word, "_PYAUDIO", False)
    status = service.status()
    assert "microphone consent=OFF" in status
    assert "listener=blocked" in status
    assert "model=missing" in status
    assert "starting" not in status
    assert "disabled" in service.start().lower()
    assert service._thread is None


def test_persona_tool_declarations_and_voice_status_are_wired():
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    tool_names = {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    assert "set_vision_source" in tool_names
    assert "voice_status" in tool_names
    assert "def _character_runtime_style(" in source
    assert "speech gate=RMS/noise-floor thresholds with echo/barge-in heuristics" in source
    assert "not a dedicated neural VAD" in source
