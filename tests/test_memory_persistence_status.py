"""Memory save/forget operations must reflect the durable stores they changed."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from memory import memory_manager as manager


def _write_memory(path: Path, **facts) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = manager._empty_memory()
    data["notes"].update({
        key: {"value": value, "updated": "2026-12-16"}
        for key, value in facts.items()
    })
    path.write_text(json.dumps(data), encoding="utf-8")


def _scoped_memory(tmp_path, monkeypatch):
    memory_root = tmp_path / "memory"
    active_path = memory_root / "characters" / "bestfriend" / "long_term.json"
    global_path = memory_root / "long_term.json"
    monkeypatch.setattr(manager, "get_memory_dir", lambda: memory_root)
    monkeypatch.setattr(manager, "_SCOPE", "bestfriend")
    monkeypatch.setattr(manager, "MEMORY_PATH", active_path)
    db_path = tmp_path / "lifelong_memory.db"
    backup_dir = tmp_path / "backups"
    monkeypatch.setattr(manager, "_lifelong_paths", lambda: (db_path, backup_dir))
    return memory_root, active_path, global_path, db_path, backup_dir


def _db_scopes(db_path: Path) -> set[str]:
    if not db_path.is_file():
        return set()
    with sqlite3.connect(db_path) as conn:
        return {row[0] for row in conn.execute("SELECT DISTINCT scope FROM memories")}


def test_remember_does_not_claim_success_when_both_local_stores_fail(tmp_path, monkeypatch):
    monkeypatch.setattr(manager, "MEMORY_PATH", tmp_path / "read-only" / "long_term.json")
    monkeypatch.setattr(manager, "_SCOPE", None)
    monkeypatch.setattr(manager, "save_memory", lambda _memory: False)
    monkeypatch.setattr(manager, "_lifelong_paths", lambda: (tmp_path / "missing.db", None))

    from memory import lifelong_engine
    monkeypatch.setattr(
        lifelong_engine,
        "upsert_facts_batch",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk unavailable")),
    )

    result = manager.remember("favorite_food", "jasmine rice", "preferences")

    assert "couldn't confirm" in result.lower()
    assert not result.startswith("Remembered:")


def test_memory_save_status_accepts_a_successful_sqlite_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(manager, "MEMORY_PATH", tmp_path / "memory.json")
    monkeypatch.setattr(manager, "_SCOPE", None)
    monkeypatch.setattr(manager, "save_memory", lambda _memory: False)
    monkeypatch.setattr(manager, "_lifelong_paths", lambda: (tmp_path / "memory.db", None))
    from memory import lifelong_engine
    monkeypatch.setattr(lifelong_engine, "upsert_facts_batch", lambda *_a, **_k: 1)

    status = {}
    manager.update_memory({"notes": {"project": {"value": "mobile client"}}}, persist_status=status)

    assert status == {"local_json": False, "lifelong_database": True, "persisted": True}


def test_same_value_canonical_update_persists_removal_of_legacy_alias(tmp_path, monkeypatch):
    memory_path = tmp_path / "long_term.json"
    memory = manager._empty_memory()
    memory["identity"] = {
        "name": {"value": "Titon", "updated": "2026-12-16"},
        "user_name": {"value": "Titon", "updated": "2026-12-16"},
    }
    memory_path.write_text(json.dumps(memory), encoding="utf-8")
    monkeypatch.setattr(manager, "MEMORY_PATH", memory_path)
    monkeypatch.setattr(manager, "_SCOPE", None)
    monkeypatch.setattr(manager, "_lifelong_paths", lambda: (tmp_path / "memory.db", None))

    manager.update_memory({"identity": {"name": {"value": "Titon"}}})

    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    assert saved["identity"]["name"]["value"] == "Titon"
    assert "user_name" not in saved["identity"]


def test_rejected_secret_update_does_not_remove_existing_canonical_alias(tmp_path, monkeypatch):
    memory_path = tmp_path / "long_term.json"
    memory = manager._empty_memory()
    memory["identity"] = {"user_name": {"value": "Titon", "updated": "2026-12-16"}}
    memory_path.write_text(json.dumps(memory), encoding="utf-8")
    monkeypatch.setattr(manager, "MEMORY_PATH", memory_path)
    monkeypatch.setattr(manager, "_SCOPE", None)
    monkeypatch.setattr(manager, "_lifelong_paths", lambda: (tmp_path / "memory.db", None))

    status = {}
    manager.update_memory(
        {"identity": {"name": {"value": "password=do-not-store-this"}}},
        persist_status=status,
    )

    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    assert saved["identity"]["user_name"]["value"] == "Titon"
    assert "name" not in saved["identity"]
    assert status["persisted"] is False


def test_forget_removes_shared_global_and_active_character_copy(tmp_path, monkeypatch):
    from memory import lifelong_engine

    _, active_path, global_path, db_path, backup_dir = _scoped_memory(tmp_path, monkeypatch)
    _write_memory(active_path, shared_goal="finish the mobile app")
    _write_memory(global_path, shared_goal="finish the mobile app")
    for scope in ("bestfriend", "global"):
        lifelong_engine.upsert_facts_batch(
            db_path,
            scope,
            {"notes": {"shared_goal": {"value": "finish the mobile app"}}},
            backup_dir=backup_dir,
            enable_async_embed=False,
        )

    result = manager.forget("shared_goal", "notes")

    assert result == "Forgotten: notes/shared_goal"
    assert "shared_goal" not in json.loads(active_path.read_text(encoding="utf-8"))["notes"]
    assert "shared_goal" not in json.loads(global_path.read_text(encoding="utf-8"))["notes"]
    assert not _db_scopes(db_path)


def test_clear_category_clears_shared_global_and_active_character_copy(tmp_path, monkeypatch):
    from memory import lifelong_engine
    from core.mobile import mobile_memory_ingestor

    _, active_path, global_path, db_path, backup_dir = _scoped_memory(tmp_path, monkeypatch)
    _write_memory(active_path, active_note="active-only")
    _write_memory(global_path, shared_note="shared fact")
    for scope, key, value in (
        ("bestfriend", "active_note", "active-only"),
        ("global", "shared_note", "shared fact"),
    ):
        lifelong_engine.upsert_facts_batch(
            db_path,
            scope,
            {"notes": {key: {"value": value}}},
            backup_dir=backup_dir,
            enable_async_embed=False,
        )
    monkeypatch.setattr(
        mobile_memory_ingestor,
        "clear_mobile_memory",
        lambda **_kwargs: {"observations": 0, "apps": 0, "persisted": True},
    )

    result = manager.clear_memory("notes")

    assert "Cleared 'notes' memory" in result
    assert not json.loads(active_path.read_text(encoding="utf-8"))["notes"]
    assert not json.loads(global_path.read_text(encoding="utf-8"))["notes"]
    assert not _db_scopes(db_path)


def test_clear_all_clears_shared_global_json_and_database_scope(tmp_path, monkeypatch):
    from memory import lifelong_engine
    from core.mobile import mobile_memory_ingestor

    _, active_path, global_path, db_path, backup_dir = _scoped_memory(tmp_path, monkeypatch)
    _write_memory(active_path, active_note="active-only")
    _write_memory(global_path, shared_note="shared fact")
    for scope, key, value in (
        ("bestfriend", "active_note", "active-only"),
        ("global", "shared_note", "shared fact"),
    ):
        lifelong_engine.upsert_facts_batch(
            db_path,
            scope,
            {"notes": {key: {"value": value}}},
            backup_dir=backup_dir,
            enable_async_embed=False,
        )
    monkeypatch.setattr(
        mobile_memory_ingestor,
        "clear_mobile_memory",
        lambda **_kwargs: {"observations": 0, "apps": 0, "persisted": True},
    )

    result = manager.clear_memory()

    assert result.startswith("All memory cleared.")
    assert not any(json.loads(path.read_text(encoding="utf-8"))["notes"] for path in (active_path, global_path))
    assert not _db_scopes(db_path)
