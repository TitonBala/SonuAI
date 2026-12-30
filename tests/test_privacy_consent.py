"""Regression coverage for privacy boundaries and visual input policy."""
from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest


def test_privacy_choices_and_frame_sources_fail_closed():
    from core.privacy import (
        frame_source_control,
        is_capability_enabled,
        is_enabled,
        missing_consents,
        privacy_snapshot,
    )

    assert privacy_snapshot({}) == {
        "microphone": True,
        "screen": True,
        "camera": True,
        "cloud_vision": True,
        "cloud_project_documents": False,
        "cloud_memory": False,
        "memory": False,
        "pc_inventory": False,
        "notifications": False,
        "proactive": False,
    }
    assert not is_enabled("screen", {"privacy_screen_visible": "maybe"})
    assert is_enabled("screen", {"privacy_screen_visible": True})
    assert missing_consents("screen_process", {"privacy_cloud_vision_enabled": False})
    assert is_capability_enabled("screen_process", {})
    camera_profile = {
        "privacy_camera_enabled": True,
        "privacy_cloud_vision_enabled": False,
    }
    assert missing_consents("camera_vision", camera_profile)
    assert not is_capability_enabled("camera_vision", camera_profile)
    assert is_capability_enabled("vision_gesture", camera_profile)
    assert missing_consents("automatic_memory_cloud_extraction", {
        "privacy_memory_capture_enabled": True,
    })
    assert not is_capability_enabled("cloud_memory_embeddings", {})
    assert missing_consents("pc_inventory", {})
    assert not is_capability_enabled("pc_inventory", {})
    assert not is_capability_enabled("project_document_processing", {})
    assert is_capability_enabled(
        "project_document_processing",
        {"privacy_cloud_project_documents_enabled": True},
    )
    assert not is_capability_enabled("unregistered_capability", {})
    assert not is_capability_enabled("screen", {"privacy_screen_visible": False})
    assert is_capability_enabled("screen", {})
    assert is_capability_enabled("voice_identity", {})
    assert is_capability_enabled("app_qr_capture", {})
    assert frame_source_control("mobile_screen") == "screen"
    assert frame_source_control("mobile_camera") == "camera"
    assert frame_source_control("unknown-feed") is None


def test_fresh_profile_privacy_defaults_and_saved_choices_survive(
    tmp_path, monkeypatch
):
    import user_profile

    profile_path = tmp_path / "profile.json"
    monkeypatch.setattr(user_profile, "PROFILE_PATH", profile_path)
    fresh = user_profile.get_profile()
    assert all(
        fresh[key] is True
        for key in (
            "privacy_microphone_enabled",
            "privacy_screen_visible",
            "privacy_camera_enabled",
            "privacy_cloud_vision_enabled",
        )
    )
    assert all(
        fresh[key] is False
        for key in (
            "privacy_cloud_project_documents_enabled",
            "privacy_cloud_memory_enabled",
            "privacy_memory_capture_enabled",
            "privacy_pc_inventory_enabled",
            "privacy_notifications_enabled",
            "privacy_proactive_enabled",
        )
    )

    profile_path.write_text(
        json.dumps({
            "privacy_microphone_enabled": True,
            "privacy_screen_visible": False,
            "privacy_memory_capture_enabled": True,
        }),
        encoding="utf-8",
    )
    saved = user_profile.get_profile()
    assert saved["privacy_microphone_enabled"] is True
    assert saved["privacy_screen_visible"] is False
    assert saved["privacy_memory_capture_enabled"] is True
    assert saved["privacy_camera_enabled"] is True
    assert saved["privacy_cloud_memory_enabled"] is False
    assert saved["privacy_cloud_project_documents_enabled"] is False


def test_live_visual_feed_requires_source_and_cloud_opt_in():
    from core.vision.screen_feed import should_send_frame

    base = dict(
        agent_off=False,
        screen_visible=True,
        camera_visible=True,
        reconnecting=False,
        has_session=True,
        cloud_vision_enabled=True,
    )
    assert should_send_frame(**base, source="desktop")
    assert should_send_frame(**base, source="mobile_camera")
    assert not should_send_frame(**{**base, "cloud_vision_enabled": False}, source="screen")
    assert not should_send_frame(**{**base, "screen_visible": False}, source="mobile_screen")
    assert not should_send_frame(**base, source="unrecognized-source")


def test_mobile_frame_ingress_rejects_missing_unknown_and_wrongly_labeled_sources(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("SONUAI_DATA_DIR", str(tmp_path / "sonu-data"))
    from core.mobile import mobile_bridge

    monkeypatch.setattr(
        mobile_bridge,
        "_frame_consent_enabled",
        lambda source: source in {"screen", "camera_front", "mobile_camera"},
    )
    bridge = mobile_bridge.SonuMobileBridge(config_path=tmp_path / "bridge.json")
    frame_b64 = base64.b64encode(b"x" * 256).decode("ascii")

    assert not bridge.ingest_mobile_frame({"jpeg_b64": frame_b64})
    assert not bridge.ingest_mobile_frame(
        {"source": "unrecognized", "jpeg_b64": frame_b64}
    )
    assert not bridge.ingest_mobile_frame(
        {"source": "camera_" + "x" * 40, "jpeg_b64": frame_b64}
    )
    assert bridge.ingest_mobile_frame(
        {"device_id": "test-device", "source": "camera_front", "jpeg_b64": frame_b64}
    )
    image, meta = bridge.get_latest_frame()
    assert image == b"x" * 256
    assert meta["source"] == "camera_front"

    from actions.screen_processor import _frame_matches_source
    assert _frame_matches_source("mobile_camera", "camera")
    assert not _frame_matches_source("mobile_camera", "screen")


def test_mobile_screen_read_requires_cloud_vision_before_returning_provider_context(monkeypatch):
    from actions import mobile_control as action
    from core import privacy

    monkeypatch.setattr(
        privacy,
        "missing_consents",
        lambda capability: ("cloud vision is disabled",) if capability == "screen_process" else (),
    )
    monkeypatch.setattr(
        action,
        "get_mobile_bridge",
        lambda: (_ for _ in ()).throw(AssertionError("screen must not be read without cloud-vision opt-in")),
    )

    result = action.mobile_control({"action": "read_screen"})
    assert "stays local" in result.lower()
    assert "cloud vision" in result.lower()
    assert "no screen or camera was captured" in result.lower()


def test_mobile_memory_reads_and_writes_are_blocked_when_opted_out(tmp_path, monkeypatch):
    from core.mobile import mobile_memory_ingestor as ingestor

    memory_file = tmp_path / "memory" / "mobile_calibration.json"
    memory_file.parent.mkdir(parents=True)
    memory_file.write_text(
        json.dumps({
            "schema_version": 1,
            "device_name": "Test phone",
            "installed_apps": [{
                "name": "Secret App",
                "package": "com.example.secret",
                "compact": "secretapp",
            }],
            "recent_observations": [{
                "datetime": "2026-12-16 12:00",
                "app": "Secret App",
                "summary": "Private screen content",
            }],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(ingestor, "_memory_consent_enabled", lambda: False)
    ingestor._MEM_SNAPSHOT = None

    assert ingestor.sync_mobile_installed_apps(
        [{"name": "New App", "package": "com.example.new"}],
        base_dir=tmp_path,
    ) == 0
    assert ingestor.resolve_calibrated_mobile_app("Secret App", base_dir=tmp_path) is None
    assert ingestor.search_mobile_memories("Private", base_dir=tmp_path) == []
    assert ingestor.format_mobile_memory_for_prompt(base_dir=tmp_path) == ""
    assert not ingestor.ingest_mobile_screen_or_vision_memory(
        "Private screen content worth saving", base_dir=tmp_path
    )


def test_memory_revocation_between_extraction_stages_invalidates_stale_work(monkeypatch):
    import ast
    import threading
    from collections import deque
    from pathlib import Path

    # Exercise the real queue-policy functions without importing the desktop UI
    # (Linux CI may not provide tkinter/aiohttp).
    source_path = Path(__file__).resolve().parents[1] / "main.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {
        "_automatic_memory_enabled",
        "_cloud_memory_enabled",
        "_memory_work_allowed",
        "_revoke_automatic_memory_work",
        "_persist_automatic_memory",
        "_drain_memory_queue",
    }
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    namespace = {
        "_memory_lock": threading.Lock(),
        "_memory_running": True,
        "_memory_consent_epoch": 0,
        "_memory_queue": deque(maxlen=8),
        "_get_api_key": lambda: "test-key",
        "should_extract_memory": None,
        "extract_memory": None,
        "update_memory": None,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(source_path), "exec"), namespace)

    enabled = {"value": True}
    persisted = []
    extraction_started = []
    monkeypatch.setitem(namespace, "_automatic_memory_enabled", lambda: enabled["value"])
    monkeypatch.setitem(namespace, "_cloud_memory_enabled", lambda: True)
    monkeypatch.setitem(namespace, "_get_api_key", lambda: "test-key")

    def revoke_then_reenable(_user_text, _assistant_text, _api_key):
        enabled["value"] = False
        namespace["_revoke_automatic_memory_work"]()
        enabled["value"] = True
        return True

    monkeypatch.setitem(namespace, "should_extract_memory", revoke_then_reenable)
    monkeypatch.setitem(
        namespace,
        "extract_memory",
        lambda *_args: extraction_started.append(True) or {"notes": {"x": "y"}},
    )
    monkeypatch.setitem(
        namespace,
        "update_memory",
        lambda *_args, **_kwargs: persisted.append(True),
    )

    namespace["_memory_queue"].append(("My personal project", "Acknowledged"))
    namespace["_drain_memory_queue"]()
    assert extraction_started == []
    assert persisted == []


def test_automatic_memory_provider_extraction_requires_cloud_memory_opt_in(monkeypatch):
    import ast
    import threading
    from collections import deque
    from pathlib import Path

    source_path = Path(__file__).resolve().parents[1] / "main.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    names = {
        "_automatic_memory_enabled",
        "_cloud_memory_enabled",
        "_memory_work_allowed",
        "_revoke_automatic_memory_work",
        "_persist_automatic_memory",
        "_drain_memory_queue",
        "_update_memory_async",
    }
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    namespace = {
        "_memory_lock": threading.Lock(),
        "_memory_running": False,
        "_memory_consent_epoch": 0,
        "_memory_queue": deque(maxlen=8),
        "_last_memory_input": "",
        "_get_api_key": lambda: "test-key",
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(source_path), "exec"), namespace)

    consent = {"memory": True, "cloud": False}
    provider_calls = []
    stored = []
    monkeypatch.setitem(namespace, "_automatic_memory_enabled", lambda: consent["memory"])
    monkeypatch.setitem(namespace, "_cloud_memory_enabled", lambda: consent["cloud"])
    monkeypatch.setitem(namespace, "should_extract_memory", lambda *_: provider_calls.append("classify") or True)
    monkeypatch.setitem(namespace, "extract_memory", lambda *_: provider_calls.append("extract") or {"notes": {"fact": "value"}})
    monkeypatch.setitem(namespace, "update_memory", lambda *a, **k: stored.append((a, k)))

    namespace["_update_memory_async"]("I am building a personal project", "Got it")
    assert provider_calls == []
    assert stored == []
    assert not namespace["_memory_queue"]

    # Turning on the dedicated provider control restores the intended extraction path.
    consent["cloud"] = True
    namespace["_update_memory_async"]("My hometown is Satkhira", "I will remember that")
    assert provider_calls == ["classify", "extract"]
    assert len(stored) == 1


def test_studio_source_image_routes_stop_when_cloud_vision_is_off(monkeypatch):
    from core.studio import project_api_hub as studio

    monkeypatch.setattr(studio, "_cloud_vision_enabled", lambda: False)
    sent = []
    monkeypatch.setattr(studio, "_post_json", lambda *a, **k: sent.append(a) or {})

    info = studio.analyze_reference_image_for_studio(
        b"private image bytes" * 20,
        "Make a fresh version inspired by this picture",
    )
    assert info["subject_description"] == ""
    assert info["new_scene_prompt_en"] == "Make a fresh version inspired by this picture"
    assert studio.call_project_studio_image_edit(
        b"private image bytes" * 20, "Remove the background"
    ) is None
    assert sent == []


def test_notification_prompt_and_proactive_delivery_require_both_opt_ins(monkeypatch):
    from core.notifications import social_memory_daemon as notifications

    monkeypatch.setattr(notifications, "_notification_consent_enabled", lambda: True)
    monkeypatch.setattr(notifications, "_proactive_consent_enabled", lambda: False)
    monkeypatch.setattr(
        notifications,
        "get_social_daemon",
        lambda: (_ for _ in ()).throw(AssertionError("must not retrieve prompt data")),
    )
    assert notifications.format_social_memory_for_prompt() == ""
    assert notifications.pop_due_proactive_social_briefing(active_recent=True) is None

    monkeypatch.setattr(notifications, "_notification_consent_enabled", lambda: False)
    assert "disabled" in notifications.query_social_notifications().lower()


def test_desktop_screenshot_and_visual_targeting_fail_closed(monkeypatch, tmp_path):
    from actions import computer_control as control
    from actions import computer_settings as settings

    capture_calls = []
    monkeypatch.setattr(control, "_screen_capture_enabled", lambda: False)
    monkeypatch.setattr(control, "_screen_visual_analysis_enabled", lambda: False)
    monkeypatch.setattr(
        control, "_ensure_pyautogui", lambda: capture_calls.append("pyautogui")
    )
    assert "blocked" in control._screenshot(str(tmp_path / "blocked.png")).lower()
    assert "blocked" in control._click(image="target.png").lower()
    assert "blocked" in control._wait_for_image("target.png").lower()
    assert "blocked" in control.computer_control({"action": "screen_find"}).lower()
    assert "blocked" in control.computer_control({"action": "screen_click"}).lower()
    assert control._analyze_screen_for_element("password field") is None
    assert capture_calls == []
    assert not (tmp_path / "blocked.png").exists()

    # A user-requested local screenshot needs screen opt-in, not cloud-vision consent.
    class _FakeImage:
        def save(self, path):
            Path(path).write_bytes(b"local-only")

    class _FakePyAutoGUI:
        @staticmethod
        def screenshot():
            return _FakeImage()

    local_path = tmp_path / "local.png"
    monkeypatch.setattr(control, "_screen_capture_enabled", lambda: True)
    monkeypatch.setattr(control, "_ensure_pyautogui", lambda: None)
    monkeypatch.setattr(control, "_pg", lambda: _FakePyAutoGUI())
    assert "saved" in control._screenshot(str(local_path)).lower()
    assert local_path.read_bytes() == b"local-only"

    # Both the public dispatcher and the direct OS shortcut handler are guarded.
    monkeypatch.setattr(settings, "_screen_capture_enabled", lambda: False)
    monkeypatch.setattr(
        settings,
        "_pg",
        lambda: (_ for _ in ()).throw(AssertionError("must not open the screenshot UI")),
    )
    assert "disabled" in settings.take_screenshot().lower()
    assert "disabled" in settings.computer_settings({"action": "capture_screen"}).lower()


def test_local_browser_capture_and_conditional_ocr_fail_closed(monkeypatch):
    import sys
    import types
    from types import SimpleNamespace

    import core.privacy as privacy
    from core.automation import browser_tab_manager, task_supervisor, uia_bridge

    monkeypatch.setattr(privacy, "is_enabled", lambda _control: False)
    grabs = []
    fake_pil = types.ModuleType("PIL")
    fake_pil.ImageGrab = SimpleNamespace(
        grab=lambda **kwargs: grabs.append(kwargs) or object()
    )
    monkeypatch.setitem(sys.modules, "PIL", fake_pil)

    assert browser_tab_manager.capture_region_luma_grid() is None
    assert uia_bridge.compute_screen_dhash() is None
    assert grabs == []

    screen_checks = []
    ocr_calls = []
    monkeypatch.setattr(
        uia_bridge, "compute_screen_dhash", lambda: screen_checks.append(True)
    )
    monkeypatch.setattr(
        uia_bridge, "read_screen_text", lambda: ocr_calls.append(True)
    )
    supervisor = object.__new__(task_supervisor.TaskSupervisor)
    target = SimpleNamespace(stop_when_text="done", last_dhash=None)
    assert not supervisor._check_conditional_stop_target(target, "still running")
    assert screen_checks == []
    assert ocr_calls == []
    # Tool output is non-capture data and can still satisfy a stop target.
    assert supervisor._check_conditional_stop_target(target, "Done successfully")

    # With explicit screen consent, the real local OCR adapter is queried.
    monkeypatch.setattr(privacy, "is_enabled", lambda _control: True)
    monkeypatch.setattr(uia_bridge, "compute_screen_dhash", lambda: 123)
    monkeypatch.setattr(uia_bridge, "read_screen_text", lambda: ocr_calls.append(True) or "Done")
    target.last_dhash = None
    assert supervisor._check_conditional_stop_target(target, "still running")
    assert ocr_calls == [True]


def test_mobile_capture_commands_are_gated_at_bridge_boundary(tmp_path, monkeypatch):
    monkeypatch.setenv("SONUAI_DATA_DIR", str(tmp_path / "sonu-data"))
    from core.mobile import mobile_bridge

    monkeypatch.setattr(mobile_bridge, "_privacy_enabled", lambda _control: False)
    bridge = mobile_bridge.SonuMobileBridge(config_path=tmp_path / "bridge.json")
    for action, expected in (
        ("get_ui_tree", "screen"),
        ("take_screenshot", "screen"),
        ("start_screen_share", "screen"),
        ("take_photo", "camera"),
        ("start_video_record", "camera"),
        ("mic_on", "microphone"),
    ):
        result = bridge.send_command(action, wait_timeout=0)
        assert not result.get("ok")
        assert result.get("consent_required") == expected

    assert not mobile_bridge._required_consent_for_command(
        "switch_camera", {"facing": "off"}
    )
    assert not mobile_bridge._required_consent_for_command("stop_screen_share", {})


def test_visual_capture_helpers_reject_screen_camera_and_qr_when_disabled(monkeypatch):
    from actions import screen_processor
    from actions import vision_gesture

    monkeypatch.setattr(screen_processor, "_visual_consent", lambda _angle, **_kwargs: (False, ("consent",)))
    with pytest.raises(PermissionError):
        screen_processor._capture_screenshot()
    with pytest.raises(PermissionError):
        screen_processor._capture_camera()

    monkeypatch.setattr(vision_gesture, "_camera_consent_enabled", lambda: False)
    monkeypatch.setattr(
        vision_gesture._service,
        "_open_camera",
        lambda: (_ for _ in ()).throw(AssertionError("camera must remain closed")),
    )
    assert vision_gesture._service._capture_frames(1) == []


def test_camera_multimodal_rechecks_camera_and_cloud_consent_before_provider_setup(monkeypatch):
    import importlib.util
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "vision" / "multimodal.py"
    spec = importlib.util.spec_from_file_location("sonu_multimodal_under_test", source)
    assert spec is not None and spec.loader is not None
    multimodal = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(multimodal)
    analyzer = multimodal.MultimodalVision()
    monkeypatch.setattr(multimodal, "_camera_cloud_vision_enabled", lambda: False)
    monkeypatch.setattr(
        analyzer,
        "_load",
        lambda: (_ for _ in ()).throw(AssertionError("provider setup must not run without both consents")),
    )

    result = analyzer.ask(object(), "Describe this camera frame")
    assert "camera capture and cloud vision consent" in result.lower()
    assert "no frame was sent" in result.lower()


def test_visual_provider_rechecks_camera_source_consent_before_network_call(monkeypatch):
    import sys
    import types

    import api_keys
    from core import privacy

    source_checks = []
    provider_calls = []

    def _source_allowed(source):
        source_checks.append(source)
        # The fourth check occurs after client setup, immediately before sending.
        return len(source_checks) < 4

    class _Models:
        def generate_content(self, **kwargs):
            provider_calls.append(kwargs)
            return types.SimpleNamespace(text="should not be reached")

    class _Client:
        def __init__(self, **_kwargs):
            self.models = _Models()

    google_module = types.ModuleType("google")
    google_module.genai = types.SimpleNamespace(Client=_Client)
    monkeypatch.setitem(sys.modules, "google", google_module)
    monkeypatch.setattr(api_keys, "_require_cloud_vision_consent", lambda: None)
    monkeypatch.setattr(privacy, "is_frame_source_enabled", _source_allowed)
    monkeypatch.setattr(api_keys, "_expand_vision_model_chain", lambda *_a, **_k: ["test-vision-model"])
    monkeypatch.setattr(api_keys, "get_all_keys", lambda: ["test-key"])
    monkeypatch.setattr(api_keys, "_is_model_cooling", lambda *_a: False)

    with pytest.raises(PermissionError, match="Source capture consent"):
        api_keys.vision_generate("test-vision-model", ["camera frame"], source="camera")

    assert source_checks == ["camera"] * 4
    assert provider_calls == []


def test_mobile_pc_screen_capture_clears_cache_when_screen_opt_in_is_off(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("SONUAI_DATA_DIR", str(tmp_path / "sonu-data"))
    from core.mobile import mobile_bridge

    monkeypatch.setattr(mobile_bridge, "_privacy_enabled", lambda _control: False)
    bridge = mobile_bridge.SonuMobileBridge(config_path=tmp_path / "bridge.json")
    bridge._pc_screen_cache_ts = 123.0
    bridge._pc_screen_cache_bytes = b"previous private frame"

    assert bridge.capture_pc_screen_jpeg() == b""
    assert bridge._pc_screen_cache_ts == 0.0
    assert bridge._pc_screen_cache_bytes == b""


def test_mobile_ui_summaries_are_screen_gated_on_save_and_status_read(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("SONUAI_DATA_DIR", str(tmp_path / "sonu-data"))
    from core.mobile import mobile_bridge

    consent = {"screen": False}
    monkeypatch.setattr(
        mobile_bridge,
        "_privacy_enabled",
        lambda control: consent["screen"] if control == "screen" else True,
    )
    monkeypatch.setattr(
        mobile_bridge,
        "_frame_consent_enabled",
        lambda source: consent["screen"] if source == "mobile_screen" else True,
    )
    bridge = mobile_bridge.SonuMobileBridge(config_path=tmp_path / "bridge.json")
    rec = bridge.register_or_update_device({
        "device_id": "test-device",
        "ui_summary": "Private screen contents",
        "foreground_app": "Example App",
    })
    assert rec["ui_summary"] == ""
    assert bridge._devices["test-device"]["ui_summary"] == ""

    consent["screen"] = True
    rec = bridge.register_or_update_device({
        "device_id": "test-device",
        "ui_summary": "Private screen contents",
        "foreground_app": "Example App",
    })
    assert rec["ui_summary"] == "Private screen contents"

    # Status must hide already-cached text as soon as consent is revoked.
    consent["screen"] = False
    snapshot = bridge.get_status_snapshot()
    assert snapshot["primary_device"]["ui_summary"] == ""
    assert snapshot["all_devices"][0]["ui_summary"] == ""

    monkeypatch.setattr(bridge, "send_command", lambda *_a, **_k: {})
    bridge.apply_privacy_settings({"screen": False, "camera": True, "microphone": True})
    assert bridge._devices["test-device"]["ui_summary"] == ""

    bridge.record_command_result({
        "cmd_id": "result-1",
        "device_id": "test-device",
        "ui_summary": "Another private screen summary",
    })
    assert bridge._cmd_results["result-1"]["ui_summary"] == ""


def test_pc_inventory_requires_opt_in_and_revocation_prevents_persistence(
    tmp_path, monkeypatch
):
    from core.device import pc_calibrator
    import actions.pc_calibration as pc_action

    monkeypatch.setattr(pc_calibrator, "_pc_inventory_enabled", lambda: False)
    monkeypatch.setattr(pc_action, "_pc_inventory_enabled", lambda: False)
    monkeypatch.setattr(
        pc_calibrator,
        "_scan_windows_installed_apps",
        lambda: (_ for _ in ()).throw(AssertionError("scanner must stay idle")),
    )
    monkeypatch.setattr(
        pc_calibrator,
        "_scan_posix_installed_apps",
        lambda: (_ for _ in ()).throw(AssertionError("scanner must stay idle")),
    )
    assert pc_calibrator.run_full_pc_calibration(base_dir=tmp_path).get("consent_required")
    assert pc_calibrator.ensure_first_run_pc_calibration(base_dir=tmp_path).get("consent_required")
    assert pc_calibrator.load_pc_calibration(base_dir=tmp_path) is None
    assert pc_calibrator.format_pc_calibration_for_prompt(base_dir=tmp_path) == ""
    assert pc_calibrator.resolve_calibrated_app("browser", base_dir=tmp_path) is None
    assert pc_calibrator.resolve_calibrated_file("invoice", base_dir=tmp_path) == []
    assert "disabled" in pc_action.pc_calibration({"action": "calibrate"}).lower()
    assert not (tmp_path / "memory" / "pc_calibration.json").exists()
    assert not (tmp_path / ".Sonu_AI" / "pc_calibration.json").exists()

    enabled = {"value": True}
    monkeypatch.setattr(pc_calibrator, "_pc_inventory_enabled", lambda: enabled["value"])
    monkeypatch.setattr(pc_calibrator, "_detect_screen_geometry", lambda: {"screen_width": 1, "screen_height": 1})
    monkeypatch.setattr(pc_calibrator, "_scan_posix_installed_apps", lambda: [])
    monkeypatch.setattr(pc_calibrator, "_scan_windows_installed_apps", lambda: [])

    def revoke_during_file_scan(**_kwargs):
        enabled["value"] = False
        return [], [], {}

    monkeypatch.setattr(pc_calibrator, "_scan_essential_files_and_workspaces", revoke_during_file_scan)
    result = pc_calibrator.run_full_pc_calibration(base_dir=tmp_path, persist_to_memory=True)
    assert result.get("consent_required")
    assert not (tmp_path / "memory" / "pc_calibration.json").exists()
    assert not (tmp_path / ".Sonu_AI" / "pc_calibration.json").exists()


def test_pc_inventory_memory_facts_are_hidden_when_inventory_opt_in_is_off(
    tmp_path, monkeypatch
):
    import memory.memory_manager as memory
    import memory.lifelong_engine as lifelong

    monkeypatch.setattr(memory, "_pc_inventory_memory_enabled", lambda: False)
    monkeypatch.setattr(memory, "_lifelong_paths", lambda: (tmp_path / "isolated.db", None))
    sources = [{
        "notes": {
            "pc_installed_apps": {"value": "Private editor and browser"},
            "pc_key_workspaces": {"value": "Client folder"},
            "ordinary_note": {"value": "Favorite tea is jasmine"},
        }
    }]
    monkeypatch.setattr(memory, "_collect_memory_sources", lambda: sources)
    monkeypatch.setattr(lifelong, "_expand_semantic_terms", lambda _query: [])
    monkeypatch.setattr(
        lifelong,
        "search_lifelong_memory",
        lambda *_args, **_kwargs: [
            "notes/pc_installed_apps: Private editor and browser",
            "notes/ordinary_note: Favorite tea is jasmine",
        ],
    )

    prompt = memory.format_memory_for_prompt(sources[0])
    assert "Private editor" not in prompt
    assert "Client folder" not in prompt
    assert "Favorite tea is jasmine" in prompt

    recalled = memory.search_memory("Private editor")
    assert "Private editor" not in recalled


def test_voice_identity_pcm_and_fallback_capture_require_microphone_consent(
    monkeypatch, tmp_path
):
    from actions import voice_identity as action
    from vision import voice_identity as voice

    monkeypatch.setattr(action, "_microphone_capture_enabled", lambda: False)
    monkeypatch.setattr(voice, "_microphone_capture_enabled", lambda: False)
    monkeypatch.setattr(
        action,
        "get_voice_tracker",
        lambda: (_ for _ in ()).throw(AssertionError("must not inspect voice data")),
    )
    assert "disabled" in action.voice_identity_action(
        {"action": "enroll", "name": "Private User"}
    ).lower()
    assert action._capture_fallback_mic_pcm() == b""

    tracker = voice.VoiceStreamTracker(store_path=tmp_path / "voice_profiles.json")
    tracker.feed_pcm16((1000).to_bytes(2, "little", signed=True) * 16000)
    assert tracker.recent_pcm_bytes() == b""
    assert tracker.recent_duration_sec() == 0.0
    assert not tracker._ring

    # Consent revocation clears only the rolling audio/live identity state;
    # an explicit saved voice profile is not deleted by this operation.
    monkeypatch.setattr(voice, "_microphone_capture_enabled", lambda: True)
    tracker.feed_pcm16((1000).to_bytes(2, "little", signed=True) * 16000)
    assert tracker.recent_pcm_bytes()
    tracker.current_speaker = "Local Test Profile"
    tracker.current_score = 0.9
    tracker.clear_recent_audio()
    assert not tracker._ring
    assert tracker.current_speaker is None
    assert tracker.current_score == 0.0


def test_voice_enrollment_stops_after_consent_is_revoked(monkeypatch):
    from types import SimpleNamespace

    from actions import voice_identity as action

    consent = {"enabled": True}
    tracker = SimpleNamespace()
    tracker.clear_calls = 0
    tracker.clear_recent_audio = lambda: setattr(tracker, "clear_calls", tracker.clear_calls + 1)
    tracker.current_speaker = None
    tracker.current_score = 0.0
    tracker.last_verified_ts = 0.0

    def _enroll(*_args, **_kwargs):
        consent["enabled"] = False
        return True, "saved", {"samples": 1}

    tracker.store = SimpleNamespace(enroll_audio=_enroll)
    monkeypatch.setattr(action, "_microphone_capture_enabled", lambda: consent["enabled"])
    monkeypatch.setattr(action, "_ensure_pcm_sample", lambda *_args, **_kwargs: b"sample pcm")
    monkeypatch.setattr(action, "get_voice_tracker", lambda: tracker)

    result = action.voice_identity_action({"action": "enroll", "name": "Local User"})
    assert "revoked" in result.lower()
    assert tracker.current_speaker is None
    assert tracker.clear_calls == 1


def test_fallback_mic_stream_is_aborted_if_consent_is_revoked(monkeypatch):
    import sys
    import types

    from actions import voice_identity as action

    consent = {"enabled": True}
    events = []
    monkeypatch.setattr(action, "_microphone_capture_enabled", lambda: consent["enabled"])

    class _FakeInputStream:
        def __init__(self, **_kwargs):
            pass

        def start(self):
            events.append("start")

        def read(self, _frames):
            consent["enabled"] = False
            action.stop_fallback_mic_capture()
            raise RuntimeError("capture aborted on revocation")

        def abort(self):
            events.append("abort")

        def stop(self):
            events.append("stop")

        def close(self):
            events.append("close")

    fake_sounddevice = types.ModuleType("sounddevice")
    fake_sounddevice.InputStream = _FakeInputStream
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sounddevice)

    assert action._capture_fallback_mic_pcm(seconds=0.1) == b""
    assert "start" in events and "abort" in events and "close" in events
    assert action._FALLBACK_MIC_STREAM is None


def test_voice_profile_store_and_matcher_recheck_consent_at_data_boundary(
    monkeypatch, tmp_path
):
    from vision import voice_identity as voice

    monkeypatch.setattr(voice, "_microphone_capture_enabled", lambda: False)
    monkeypatch.setattr(
        voice,
        "extract_voice_embedding",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("audio must not be analyzed without consent")
        ),
    )
    store = voice.VoiceProfileStore(tmp_path / "voice_profiles.json")
    ok, message, record = store.enroll_audio("Private User", b"not-audio")
    assert not ok and "consent" in message.lower() and not record
    assert not store.path.exists()

    # If revocation lands during feature extraction, the profile is still not saved.
    state = {"enabled": True}
    monkeypatch.setattr(voice, "_microphone_capture_enabled", lambda: state["enabled"])

    def _extract_then_revoke(*_args, **_kwargs):
        state["enabled"] = False
        return voice.np.ones(8, dtype=voice.np.float32)

    monkeypatch.setattr(voice, "extract_voice_embedding", _extract_then_revoke)
    ok, message, record = store.enroll_audio(
        "Private User", b"sample", sample_rate=8000
    )
    assert not ok and "revoked" in message.lower() and not record
    assert not store.path.exists()

    result = voice.VoiceIdentityMatcher(store).match_audio(b"not-audio")
    assert not result["ok"]
    assert result["reason"] == "microphone_consent_required"


def test_app_qr_screenshot_preview_requires_screen_capture_consent(monkeypatch):
    import connected_apps

    monkeypatch.setattr(connected_apps, "_screen_capture_enabled", lambda: False)
    for session_type in (connected_apps.WhatsAppQRSession, connected_apps.TelegramQRSession):
        statuses = []
        session = session_type(on_status=statuses.append)
        session.start()
        assert session._thread is None
        assert statuses and "screen capture is off" in statuses[-1].lower()


def test_prompt_only_image_generation_does_not_require_cloud_vision_consent(monkeypatch):
    from core.studio import project_api_hub as studio

    monkeypatch.setattr(studio, "_cloud_vision_enabled", lambda: False)
    monkeypatch.setattr(studio, "load_project_dual_config", lambda: {
        "openrouter_api_key": "test-key",
        "openrouter_enabled": True,
        "freellmapi_enabled": False,
        "priority": "openrouter_first",
    })
    payloads = []
    monkeypatch.setattr(
        studio,
        "_post_json",
        lambda _url, payload, *_args, **_kwargs: payloads.append(payload) or {"ok": True},
    )
    monkeypatch.setattr(studio, "_extract_image_bytes_from_chat_response", lambda _resp: b"generated-image")

    result = studio.call_project_studio_image_gen("A sunrise over Satkhira")
    assert result == b"generated-image"
    assert payloads
    serialized = json.dumps(payloads[0])
    assert "A sunrise over Satkhira" in serialized
    assert "image_url" not in serialized
    assert "source_image" not in serialized
