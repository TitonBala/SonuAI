"""Focused regression checks from the vision/project/UI/log audit."""
from __future__ import annotations

import sys
import threading
import types
from pathlib import Path

import pytest


def _import_ui_without_display_dependencies(monkeypatch):
    """Import UI logic in lean CI images that omit the optional Tk package."""
    try:
        import tkinter  # noqa: F401
    except ModuleNotFoundError:
        tk_stub = types.ModuleType("tkinter")
        tk_stub.Canvas = type("Canvas", (), {})
        monkeypatch.setitem(sys.modules, "tkinter", tk_stub)
    import ui
    return ui


def test_ui_import_remains_headless_safe_and_fails_clearly_on_construction(monkeypatch):
    import ui

    monkeypatch.setattr(ui, "tk", None)
    monkeypatch.setattr(ui, "ImageTk", None)
    with pytest.raises(RuntimeError, match="requires Python with Tcl/Tk support"):
        ui.SonuAIUI("unused-face.png")


def test_vision_model_chain_avoids_models_unavailable_to_new_accounts(monkeypatch):
    import api_keys

    monkeypatch.setattr(api_keys, "_RESOLVED_MODELS", {})
    chain = api_keys._expand_vision_model_chain(
        "models/gemini-2.5-flash",
        fallback_model="models/gemini-2.5-flash-lite",
    )

    assert chain[:2] == ["gemini-3.8-flash", "gemini-3.6-flash"]
    assert "gemini-3.5-flash-lite" in chain
    assert not any(
        model.rsplit("/", 1)[-1] in {"gemini-2.5-flash", "gemini-2.5-flash-lite"}
        for model in chain
    )


def test_screen_camera_and_click_callers_no_longer_select_legacy_vision_models():
    root = Path(__file__).resolve().parents[1]
    for relative in (
        "actions/screen_processor.py",
        "actions/vision_click.py",
        "core/automation/self_healing_dom.py",
        "core/studio/social_agent.py",
    ):
        source = (root / relative).read_text(encoding="utf-8")
        assert "gemini-2.5-flash" not in source, relative


def test_video_gate_reads_task_and_does_not_trust_confirmation_flags():
    from core.studio.chief_researcher import check_pre_project_clarification_needed

    base = {
        "title": "Festival Story",
        "intro": "Create a short cinematic video with soft music.",
        "project_kind": "video_studio",
    }
    for bypass_flag in ("confirmed", "clarification_answered", "size_confirmed"):
        prompt = check_pre_project_clarification_needed({**base, bypass_flag: True})
        assert prompt and "VIDEO_SIZE_AND_PLATFORM" in prompt

    # The size may be supplied in the dedicated task field even when intro is set.
    assert check_pre_project_clarification_needed(
        {**base, "task": "Make it a 9:16 vertical Reels video."}
    ) is None


def test_latest_video_task_overrides_saved_project_ratio():
    from core.studio.animation_engine import first_explicit_video_size
    from core.studio.chief_researcher import check_pre_project_clarification_needed

    current_task = "Create a new 16:9 YouTube landscape cut."
    old_project = {
        "title": "Festival Reels Story",
        "project_kind": "video_studio",
        "intro": "Old cut was a 9:16 Reels video.",
        "last_task": "Use vertical 9:16 format.",
    }
    assert check_pre_project_clarification_needed(
        {
            "title": old_project["title"],
            "project_kind": "video_studio",
            "task": current_task,
        },
        existing_match=old_project,
    ) is None
    resolved = first_explicit_video_size(
        current_task, old_project["intro"], old_project["title"]
    )
    assert resolved["specified"] is True
    assert (resolved["width"], resolved["height"]) == (1920, 1080)


def test_saved_video_attachment_only_bypasses_size_for_an_explicit_edit(tmp_path):
    from core.studio.chief_researcher import check_pre_project_clarification_needed

    clip = tmp_path / "source.mp4"
    clip.write_bytes(b"source clip")
    project = {
        "title": "Festival Story",
        "project_kind": "video_studio",
        "intro": "A festival video project.",
        "files": [str(clip)],
    }
    new_video = check_pre_project_clarification_needed(
        {
            "title": project["title"],
            "project_kind": "video_studio",
            "task": "Create a new promotional video with warmer colors.",
        },
        existing_match=project,
    )
    assert new_video and "VIDEO_SIZE_AND_PLATFORM" in new_video

    edit = check_pre_project_clarification_needed(
        {
            "title": project["title"],
            "project_kind": "video_studio",
            "task": "Edit this clip to remove the first second.",
        },
        existing_match=project,
    )
    assert edit is None


def test_project_manager_preserves_title_intro_and_task_in_build_payload(tmp_path, monkeypatch):
    import projects

    captured = []

    def _capture(project, **_kwargs):
        captured.append(dict(project))
        return {"ok": True, "started": True, "files_written": 0}

    monkeypatch.setattr(projects, "start_project_build", _capture)
    result = projects.project_manager_tool(
        {
            "action": "create_and_build",
            "title": "Satkhira Flower Banner",
            "intro": "Create a Bengali-language rose banner for a local flower shop.",
            "task": "Keep the shop name readable and use a teal accent.",
            "project_kind": "image_studio",
        },
        path=tmp_path / "projects.json",
    )

    assert "Dispatched" in result
    assert len(captured) == 1
    project = captured[0]
    assert project["title"] == "Satkhira Flower Banner"
    assert "Bengali-language rose banner" in project["intro"]
    assert project["last_task"] == "Keep the shop name readable and use a teal accent."


def test_saved_video_project_without_target_is_not_silently_rebuilt(tmp_path, monkeypatch):
    import projects

    project_path = tmp_path / "projects.json"
    projects.upsert_project(
        {
            "id": "festival-story",
            "title": "Festival Story",
            "intro": "Create a short cinematic video with soft music.",
            "project_kind": "video_studio",
            "workspace": str(tmp_path / "festival-story"),
        },
        path=project_path,
    )

    def _unexpected_build(*_args, **_kwargs):
        raise AssertionError("video build must not start before size clarification")

    monkeypatch.setattr(projects, "start_project_build", _unexpected_build)
    result = projects.project_manager_tool(
        {
            "action": "build",
            "project": "Festival Story",
            "task": "Add a longer ending and softer music.",
            "confirmed": True,
        },
        path=project_path,
    )
    assert "[CLARIFICATION_REQUIRED: VIDEO_SIZE_AND_PLATFORM]" in result


def test_direct_ui_build_boundary_blocks_unqualified_video(tmp_path, monkeypatch):
    import projects

    build_log = []
    chat_log = []

    class _UI:
        def push_project_build_log(self, _pid, message):
            build_log.append(message)

        def write_log(self, message):
            chat_log.append(message)

    called = []
    monkeypatch.setattr(projects, "ProjectRunner", lambda *_a, **_kw: called.append(True))
    path = tmp_path / "projects.json"
    result = projects.start_project_build(
        {
            "id": "missing-size-video",
            "title": "Festival Story",
            "intro": "Make a cinematic video with soft music.",
            "project_kind": "video_studio",
            "workspace": str(tmp_path / "workspace"),
        },
        ui=_UI(),
        path=path,
        wait=False,
    )

    assert result["clarification_required"] is True
    assert "VIDEO_SIZE_AND_PLATFORM" in result["clarification"]
    assert not called
    assert build_log and chat_log


def test_chat_header_uses_compact_connection_state_and_separate_readiness(monkeypatch):
    import core.privacy as privacy
    ui_module = _import_ui_without_display_dependencies(monkeypatch)
    SonuAIUI = ui_module.SonuAIUI

    class _Label:
        def __init__(self):
            self.values = {}

        def configure(self, **kwargs):
            self.values.update(kwargs)

    ui = SonuAIUI.__new__(SonuAIUI)
    ui.col = {"green": "green", "dim": "dim", "mutcol": "red", "acc2": "yellow"}
    ui._chat_status_label = _Label()
    ui._chat_subtitle = _Label()
    ui._agent_power = True
    ui.connected = False
    ui.connecting = False
    ui.muted = False
    ui._mobile_connected = False
    monkeypatch.setattr(privacy, "is_enabled", lambda _name: False)

    ui._refresh_chat_status()
    assert ui._chat_status_label.values["text"] == "● Offline"
    # v2.7.10 appends the active voice engine (Live / Offline BN.. / text only)
    assert ui._chat_subtitle.values["text"].startswith("Microphone off · Mobile not linked")
    assert "🔊 Voice:" in ui._chat_subtitle.values["text"]

    ui.connected = True
    ui._mobile_connected = True
    monkeypatch.setattr(privacy, "is_enabled", lambda _name: True)
    ui._refresh_chat_status()
    assert ui._chat_status_label.values["text"] == "● Connected"
    assert ui._chat_subtitle.values["text"].startswith("Microphone ready · Mobile linked")
    assert "🔊 Voice: Live" in ui._chat_subtitle.values["text"]

    ui._agent_power = False
    ui._refresh_chat_status()
    assert ui._chat_status_label.values["text"] == "● Agent Off"
    assert "paused" in ui._chat_subtitle.values["text"].lower()


def test_settings_open_logs_uses_per_user_log_directory(tmp_path, monkeypatch):
    ui_module = _import_ui_without_display_dependencies(monkeypatch)
    SonuAIUI = ui_module.SonuAIUI

    monkeypatch.setenv("SONUAI_DATA_DIR", str(tmp_path / "sonu-data"))
    opened = []
    messages = []
    monkeypatch.setattr(ui_module.sys, "platform", "win32")
    monkeypatch.setattr(ui_module.os, "startfile", lambda path: opened.append(path), raising=False)

    ui = SonuAIUI.__new__(SonuAIUI)
    ui._main_thread = threading.current_thread()
    ui.write_log = messages.append
    ui._open_application_logs()

    expected = tmp_path / "sonu-data" / "logs"
    assert opened == [str(expected)]
    assert expected.is_dir()
    assert any(str(expected) in message for message in messages)


def test_vision_click_screenshot_fails_closed_before_hardware_access(monkeypatch):
    import core.privacy as privacy
    from actions import vision_click

    monkeypatch.setattr(privacy, "is_capability_enabled", lambda _capability: False)
    monkeypatch.setattr(vision_click, "_MSS", False)
    with pytest.raises(PermissionError, match="Enable screen capture"):
        vision_click._screenshot_jpeg_with_geometry()


def test_windows_pyinstaller_spec_explicitly_collects_mss():
    root = Path(__file__).resolve().parents[1]
    spec = (root / "sonu_ai.spec").read_text(encoding="utf-8")
    assert '"pycaw", "comtypes", "winotify", "requests", "bs4",' in spec
    assert '"onnxruntime", "cv2", "PIL", "numpy", "sounddevice", "mss",' in spec
