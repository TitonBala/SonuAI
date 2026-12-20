"""Regression coverage for V2.7.6 project routing, Live vision, and local memory backups.

All project and memory files created by these tests live below pytest's temporary directory.
No real user vault, account data, or external provider is accessed.
"""
from __future__ import annotations

import asyncio
import gzip
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from actions import computer_control
from core.studio.chief_researcher import check_pre_project_clarification_needed
from core.studio.domain_agents import infer_studio_project_kind
from memory import lifelong_engine as le
from memory import memory_manager as mm
import projects
import safety


def test_unmatched_project_query_never_selects_first_project(tmp_path):
    path = tmp_path / "projects.json"
    saved = projects.upsert_project(
        {"title": "Existing Image", "project_kind": "image_studio"}, path=path
    )

    assert projects.find_project("not the saved project", path=path) is None
    assert projects.find_project(saved[-1]["id"], path=path)["title"] == "Existing Image"
    # Keep the intentional empty-query convenience for callers that explicitly use it.
    assert projects.find_project("", path=path)["title"] == "Existing Image"


def test_new_video_project_infers_and_persists_video_kind(tmp_path, monkeypatch):
    path = tmp_path / "projects.json"
    workspace = tmp_path / "workspaces" / "video-project"
    reference = tmp_path / "still-photo.jpg"
    reference.write_bytes(b"test reference only")
    monkeypatch.setattr(projects, "resolve_workspace_path", lambda _raw, _title: str(workspace))

    result = projects.project_manager_tool(
        {
            "action": "create",
            "title": "Festival Reel",
            "intro": "Create a vertical 9:16 TikTok video from my reference photos.",
            "reference_path": str(reference),
        },
        path=path,
    )

    saved = projects.find_project("Festival Reel", path=path)
    assert "created in left sidebar" in result
    assert saved is not None
    assert saved["project_kind"] == "video_studio"
    assert infer_studio_project_kind("", "Make a polished poster image for a festival") == "image_studio"


def test_existing_image_project_switches_to_requested_video_on_build(tmp_path, monkeypatch):
    path = tmp_path / "projects.json"
    saved = projects.upsert_project(
        {"title": "Festival Artwork", "project_kind": "image_studio"}, path=path
    )
    workspace = tmp_path / "workspaces" / "festival"
    monkeypatch.setattr(projects, "resolve_workspace_path", lambda _raw, _title: str(workspace))
    started = {}

    def _start(proj, **_kwargs):
        started["project"] = dict(proj)
        return {"ok": True, "result": {"files_written": 1}}

    monkeypatch.setattr(projects, "start_project_build", _start)
    result = projects.project_manager_tool(
        {
            "action": "build",
            "project": "Festival Artwork",
            "task": "Create a 9:16 TikTok video from my photos with a soft fade.",
        },
        path=path,
    )

    current = projects.find_project(saved[-1]["id"], path=path)
    assert current["project_kind"] == "video_studio"
    assert started["project"]["project_kind"] == "video_studio"
    assert "Pure GPU Cinema Video Agent" in result


def test_existing_video_project_switches_to_requested_image_not_reference_extension(tmp_path, monkeypatch):
    path = tmp_path / "projects.json"
    saved = projects.upsert_project(
        {"title": "Festival Film", "project_kind": "video_studio"}, path=path
    )
    reference = tmp_path / "source.mp4"
    reference.write_bytes(b"test reference only")
    workspace = tmp_path / "workspaces" / "festival"
    monkeypatch.setattr(projects, "resolve_workspace_path", lambda _raw, _title: str(workspace))
    started = {}

    def _start(proj, **_kwargs):
        started["project"] = dict(proj)
        return {"ok": True, "result": {"files_written": 1}}

    monkeypatch.setattr(projects, "start_project_build", _start)
    result = projects.project_manager_tool(
        {
            "action": "build",
            "project": "Festival Film",
            "task": "Create a polished poster image for the event.",
            "reference_path": str(reference),
        },
        path=path,
    )

    current = projects.find_project(saved[-1]["id"], path=path)
    assert current["project_kind"] == "image_studio"
    assert started["project"]["project_kind"] == "image_studio"
    assert "Pure Image Studio Agent" in result


def test_existing_image_project_switches_to_video_on_create_and_build(tmp_path, monkeypatch):
    path = tmp_path / "projects.json"
    saved = projects.upsert_project(
        {"title": "Festival Artwork", "project_kind": "image_studio"}, path=path
    )
    workspace = tmp_path / "workspaces" / "festival"
    monkeypatch.setattr(projects, "resolve_workspace_path", lambda _raw, _title: str(workspace))
    started = {}

    def _start(proj, **_kwargs):
        started["project"] = dict(proj)
        return {"ok": True, "result": {"files_written": 1}}

    monkeypatch.setattr(projects, "start_project_build", _start)
    result = projects.project_manager_tool(
        {
            "action": "create_and_build",
            "title": "Festival Artwork",
            "intro": "Create a YouTube 16:9 cinematic video from my photos.",
        },
        path=path,
    )

    current = projects.find_project(saved[-1]["id"], path=path)
    assert current["project_kind"] == "video_studio"
    assert started["project"]["project_kind"] == "video_studio"
    assert "Pure GPU Cinema Video Agent" in result


def test_unmatched_video_build_creates_video_project_not_first_image(tmp_path, monkeypatch):
    path = tmp_path / "projects.json"
    projects.upsert_project(
        {"title": "Old Image Project", "project_kind": "image_studio"}, path=path
    )
    workspace_root = tmp_path / "workspaces"
    monkeypatch.setattr(
        projects, "resolve_workspace_path",
        lambda _raw, title: str(workspace_root / projects._slugify(title)),
    )
    # Exercise routing without starting a GPU/agent build in the test process.
    monkeypatch.setattr(projects, "start_project_build", lambda *_a, **_kw: {})

    result = projects.project_manager_tool(
        {
            "action": "build",
            "project": "New Romantic Video",
            "task": "Create a vertical 9:16 TikTok video with a soft fade.",
        },
        path=path,
    )

    created = projects.find_project("New Romantic Video", path=path)
    assert created is not None
    assert created["title"] == "New Romantic Video"
    assert created["project_kind"] == "video_studio"
    assert "Pure GPU Cinema Video Agent" in result
    assert created["title"] != "Old Image Project"


def test_auto_video_intent_still_requires_size_or_platform_clarification():
    prompt = check_pre_project_clarification_needed(
        {"title": "Festival Story", "description": "Create a short cinematic video from photos."}
    )
    assert prompt and "VIDEO_SIZE_AND_PLATFORM" in prompt


def test_hotkeys_alias_preserves_dispatch_and_dangerous_key_safeguard(monkeypatch):
    calls = []
    monkeypatch.setattr(
        computer_control, "_hotkey",
        lambda *keys: calls.append(tuple(keys)) or "Pressed shortcut",
    )

    result = computer_control.computer_control(
        {"action": "hotkeys", "keys": "ctrl+shift+p"}
    )

    assert result == "Pressed shortcut"
    assert calls == [("ctrl", "shift", "p")]
    assert safety.classify(
        "computer_control", {"action": "hotkeys", "keys": "win+r"}
    ) == safety.Risk.HIGH
    assert safety.classify(
        "computer_control", {"action": "hotkeys", "keys": ["shift", "control", "escape"]}
    ) == safety.Risk.HIGH


def test_vision_fallback_chain_skips_legacy_flash_models():
    import api_keys

    chain = api_keys._expand_vision_model_chain(
        "gemini-2.5-flash", fallback_model="gemini-2.5-flash-lite"
    )
    assert chain[:2] == ["gemini-3.8-flash", "gemini-3.6-flash"]
    assert "gemini-3.5-flash-lite" in chain
    assert "gemini-2.5-flash" not in chain
    assert "gemini-2.5-flash-lite" not in chain


def test_automatic_memory_only_reports_persisted_after_a_store_confirms(monkeypatch):
    import main

    monkeypatch.setattr(main, "_memory_consent_epoch", 913)
    monkeypatch.setattr(main, "_automatic_memory_enabled", lambda: True)
    monkeypatch.setattr(main, "_cloud_memory_enabled", lambda: True)

    def _update_without_persistence(*_args, **kwargs):
        kwargs["persist_status"].update({"persisted": False})

    monkeypatch.setattr(main, "update_memory", _update_without_persistence)
    assert not main._persist_automatic_memory({"notes": {"fact": "value"}}, "ctx", 913)

    def _update_with_persistence(*_args, **kwargs):
        kwargs["persist_status"].update({"persisted": True})

    monkeypatch.setattr(main, "update_memory", _update_with_persistence)
    assert main._persist_automatic_memory({"notes": {"fact": "value"}}, "ctx", 913)


def test_live_save_memory_tool_surfaces_backup_failure(monkeypatch, capsys):
    import main

    from memory import memory_manager as mm

    class _UI:
        muted = True

        def set_state(self, *_args):
            pass

        def write_log(self, *_args):
            pass

    def _persist_save(*_args, **kwargs):
        kwargs["persist_status"].update({"persisted": True})
        return {}

    monkeypatch.setattr(main, "update_memory", _persist_save)
    monkeypatch.setattr(
        mm, "backup_lifelong_memory",
        lambda: {"ok": False, "error": "test backup permission failure"},
    )
    live = main.SonuAILive.__new__(main.SonuAILive)
    live.ui = _UI()
    response = asyncio.run(live._execute_tool(SimpleNamespace(
        id="memory-save-test",
        name="save_memory",
        args={"category": "notes", "key": "test", "value": "isolated"},
    )))

    assert "Saved, but no verified local backup was created" in response.response["result"]
    assert "isolated" not in capsys.readouterr().out
    assert "test backup permission failure" in response.response["result"]


def test_studio_reference_vision_path_uses_current_multimodal_models():
    source = (Path(__file__).resolve().parents[1] / "core" / "studio" / "project_api_hub.py").read_text(
        encoding="utf-8"
    )
    vision_path = source.split("def analyze_reference_image_for_studio", 1)[1].split("\ndef ", 1)[0]
    assert 'for gm in ("gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite")' in vision_path
    assert "gemini-2.5-flash" not in vision_path


def test_screen_watch_timeout_constant_prevents_unawaited_send_coroutine():
    import ast
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    timeout = next(
        node.value for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "FRAME_TIMEOUT_S" for target in node.targets)
    )

    # The missing timeout name was evaluated after send_realtime_input(...) had
    # already created its coroutine, which produced the runtime warning.
    assert isinstance(timeout, ast.Constant)
    assert isinstance(timeout.value, (int, float)) and timeout.value > 0


def test_forced_memory_backup_is_compressed_and_integrity_checked_in_isolation(tmp_path, monkeypatch):
    db_path = tmp_path / "isolated" / "lifelong_memory.db"
    backup_dir = tmp_path / "isolated" / "backups"
    db_path.parent.mkdir(parents=True)
    monkeypatch.setattr(mm, "_lifelong_paths", lambda: (db_path, backup_dir))

    le.upsert_facts_batch(
        db_path,
        "test-scope",
        {"preferences": {"favorite_color": {"value": "blue"}}},
        backup_dir=backup_dir,
        enable_async_embed=False,
    )
    result = mm.backup_lifelong_memory()

    assert result["ok"] is True
    assert result["verified"] is True
    snapshot = Path(result["path"])
    assert snapshot.parent == backup_dir
    assert snapshot.is_file() and snapshot.stat().st_size > 0
    with gzip.open(snapshot, "rb") as src:
        restored_db = tmp_path / "isolated" / "snapshot-check.db"
        restored_db.write_bytes(src.read())

    conn = sqlite3.connect(str(restored_db))
    try:
        assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        row = conn.execute(
            "SELECT fact_value FROM memories WHERE scope = ? AND fact_key = ? AND is_active = 1",
            ("test-scope", "favorite_color"),
        ).fetchone()
        assert row == ("blue",)
    finally:
        conn.close()

    status = mm.lifelong_memory_backup_status()
    assert status["ok"] is True
    assert status["count"] >= 1
    assert status["latest"] == snapshot.name
