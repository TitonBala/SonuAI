"""Memory CRUD must not report full success after a local store failure."""
from __future__ import annotations

import json

from memory import memory_manager as manager


def _memory_file(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "identity": {}, "preferences": {}, "projects": {},
        "relationships": {}, "wishes": {},
        "notes": {"private_note": {"value": "local detail"}},
    }), encoding="utf-8")
    return path


def _isolate_mobile_store(tmp_path, monkeypatch):
    from core.mobile import mobile_memory_ingestor as ingestor
    monkeypatch.setattr(
        ingestor,
        "_calibration_paths",
        lambda _base=None: (tmp_path / "mobile.json", tmp_path / "vault" / "mobile.json"),
    )
    monkeypatch.setattr(ingestor, "_MEM_SNAPSHOT", None)


def _raise_delete_failure(*_args, **_kwargs):
    raise OSError("test-only local deletion failure")


def test_forget_reports_failed_lifelong_delete_instead_of_success(tmp_path, monkeypatch):
    memory_file = _memory_file(tmp_path / "memory" / "long_term.json")
    monkeypatch.setattr(manager, "MEMORY_PATH", memory_file)
    monkeypatch.setattr(manager, "_lifelong_paths", lambda: (tmp_path / "missing.db", None))
    monkeypatch.setattr(manager, "_SCOPE", None)
    _isolate_mobile_store(tmp_path, monkeypatch)

    from memory import lifelong_engine as engine
    monkeypatch.setattr(engine, "delete_fact_from_db", _raise_delete_failure)

    result = manager.forget("private_note", "notes")
    assert result.startswith("Could not confirm deletion")
    assert "Forgotten:" not in result
    assert "lifelong-memory database" in result


def test_clear_reports_failed_database_deletion_instead_of_success(tmp_path, monkeypatch):
    memory_file = _memory_file(tmp_path / "memory" / "long_term.json")
    monkeypatch.setattr(manager, "MEMORY_PATH", memory_file)
    monkeypatch.setattr(manager, "_lifelong_paths", lambda: (tmp_path / "missing.db", None))
    monkeypatch.setattr(manager, "_SCOPE", None)
    _isolate_mobile_store(tmp_path, monkeypatch)

    from memory import lifelong_engine as engine
    monkeypatch.setattr(engine, "clear_scope_in_db", _raise_delete_failure)

    result = manager.clear_memory("notes")
    assert result.startswith("Could not confirm clearing")
    assert "Cleared 'notes' memory." not in result
    assert "lifelong-memory database" in result


def test_clear_all_reports_database_failure_instead_of_success(tmp_path, monkeypatch):
    memory_file = _memory_file(tmp_path / "memory" / "long_term.json")
    monkeypatch.setattr(manager, "MEMORY_PATH", memory_file)
    monkeypatch.setattr(manager, "_lifelong_paths", lambda: (tmp_path / "missing.db", None))
    monkeypatch.setattr(manager, "_SCOPE", None)
    _isolate_mobile_store(tmp_path, monkeypatch)

    from memory import lifelong_engine as engine
    monkeypatch.setattr(engine, "clear_scope_in_db", _raise_delete_failure)

    result = manager.clear_memory()
    assert result.startswith("Could not confirm complete memory deletion")
    assert "All memory cleared." not in result
    assert "lifelong-memory database" in result


def test_clear_all_reports_json_write_failure_instead_of_success(tmp_path, monkeypatch):
    memory_file = _memory_file(tmp_path / "memory" / "long_term.json")
    monkeypatch.setattr(manager, "MEMORY_PATH", memory_file)
    monkeypatch.setattr(manager, "_lifelong_paths", lambda: (tmp_path / "missing.db", None))
    monkeypatch.setattr(manager, "_SCOPE", None)
    _isolate_mobile_store(tmp_path, monkeypatch)
    monkeypatch.setattr(manager, "save_memory", lambda _memory: False)

    result = manager.clear_memory()
    assert result.startswith("Could not confirm complete memory deletion")
    assert "local memory file" in result
    assert "All memory cleared." not in result


def test_database_only_category_is_cleared(tmp_path, monkeypatch):
    from memory import lifelong_engine as engine

    memory_file = tmp_path / "memory" / "long_term.json"
    _memory_file(memory_file)
    db_path = tmp_path / "vault" / "lifelong_memory.db"
    backup_dir = tmp_path / "vault" / "backups"
    engine.upsert_facts_batch(
        db_path,
        "global",
        {"custom_notes": {"private_only_in_db": {"value": "database-only private detail"}}},
        backup_dir=backup_dir,
        enable_async_embed=False,
    )
    monkeypatch.setattr(manager, "MEMORY_PATH", memory_file)
    monkeypatch.setattr(manager, "_lifelong_paths", lambda: (db_path, backup_dir))
    monkeypatch.setattr(manager, "_SCOPE", None)
    _isolate_mobile_store(tmp_path, monkeypatch)

    result = manager.clear_memory("custom_notes")

    assert result == "Cleared 'custom_notes' memory from the lifelong-memory database."
    assert not engine.has_category_in_db(db_path, "global", "custom_notes", backup_dir)


def test_database_only_category_is_restored_from_snapshot_then_cleared(tmp_path, monkeypatch):
    from memory import lifelong_engine as engine

    memory_file = tmp_path / "memory" / "long_term.json"
    _memory_file(memory_file)
    db_path = tmp_path / "vault" / "lifelong_memory.db"
    backup_dir = tmp_path / "vault" / "backups"
    engine.upsert_facts_batch(
        db_path,
        "global",
        {"custom_notes": {"private_only_in_backup": {"value": "recoverable private detail"}}},
        backup_dir=backup_dir,
        enable_async_embed=False,
    )
    assert engine.create_rolling_backup(db_path, backup_dir, force=True) is not None
    db_path.unlink()
    monkeypatch.setattr(manager, "MEMORY_PATH", memory_file)
    monkeypatch.setattr(manager, "_lifelong_paths", lambda: (db_path, backup_dir))
    monkeypatch.setattr(manager, "_SCOPE", None)
    _isolate_mobile_store(tmp_path, monkeypatch)

    result = manager.clear_memory("custom_notes")

    assert result == "Cleared 'custom_notes' memory from the lifelong-memory database."
    assert len(list(backup_dir.glob("lifelong_backup_*.db.gz"))) == 1
    db_path.unlink()
    restored = engine.load_active_dict_from_db(db_path, "global", backup_dir)
    assert not restored.get("custom_notes")
