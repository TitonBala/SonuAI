"""Explicit forget/clear must not be undone by an older rolling snapshot."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from memory import lifelong_engine as engine
from memory import memory_manager as manager


def _store(db_path: Path, backup_dir: Path, *, include_other: bool = False) -> None:
    facts = {"notes": {"private_note": {"value": "A private saved detail"}}}
    if include_other:
        facts["preferences"] = {"favorite_color": {"value": "rose"}}
    engine.upsert_facts_batch(
        db_path,
        "global",
        facts,
        backup_dir=backup_dir,
        enable_async_embed=False,
    )
    assert engine.create_rolling_backup(db_path, backup_dir, force=True) is not None


def _value_exists(db_path: Path, fact_key: str) -> bool:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(
            "SELECT 1 FROM memories WHERE scope = 'global' AND fact_key = ? LIMIT 1",
            (fact_key,),
        ).fetchone() is not None
    finally:
        conn.close()


def test_forget_purges_stale_snapshots_before_deleting_and_restoring(tmp_path):
    db_path = tmp_path / "lifelong_memory.db"
    backup_dir = tmp_path / "backups"
    _store(db_path, backup_dir)
    old_snapshots = list(backup_dir.glob("lifelong_backup_*.db.gz"))
    assert old_snapshots
    interrupted_raw = backup_dir / ".snap_interrupted.tmp"
    interrupted_gzip = backup_dir / ".snap_interrupted.db.gz.tmp"
    stray_copy = backup_dir / "stale_copy.db"
    interrupted_raw.write_bytes(b"private temp data")
    interrupted_gzip.write_bytes(b"private compressed temp data")
    stray_copy.write_bytes(b"stale database copy")

    removed = engine.delete_fact_from_db(
        db_path, "global", "notes", "private_note", backup_dir=backup_dir
    )
    assert removed >= 1
    assert not _value_exists(db_path, "private_note")

    fresh_snapshots = list(backup_dir.glob("lifelong_backup_*.db.gz"))
    assert len(fresh_snapshots) == 1
    assert not interrupted_raw.exists() and not interrupted_gzip.exists() and not stray_copy.exists()
    db_path.unlink()
    restored = engine.load_active_dict_from_db(db_path, "global", backup_dir)
    assert "private_note" not in restored.get("notes", {})


def test_forget_restores_missing_database_from_snapshot_before_deleting(tmp_path):
    db_path = tmp_path / "lifelong_memory.db"
    backup_dir = tmp_path / "backups"
    _store(db_path, backup_dir)
    db_path.unlink()

    removed = engine.delete_fact_from_db(
        db_path, "global", "notes", "private_note", backup_dir=backup_dir
    )

    assert removed >= 1
    assert db_path.is_file()
    assert len(list(backup_dir.glob("lifelong_backup_*.db.gz"))) == 1
    db_path.unlink()
    restored = engine.load_active_dict_from_db(db_path, "global", backup_dir)
    assert "private_note" not in restored.get("notes", {})


def test_stale_snapshot_is_refreshed_even_if_live_fact_is_already_absent(tmp_path):
    db_path = tmp_path / "lifelong_memory.db"
    backup_dir = tmp_path / "backups"
    _store(db_path, backup_dir)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "DELETE FROM memories WHERE scope = 'global' AND fact_key = 'private_note';"
        )
        conn.commit()
    finally:
        conn.close()

    removed = engine.delete_fact_from_db(
        db_path, "global", "notes", "private_note", backup_dir=backup_dir
    )

    assert removed == 0
    assert len(list(backup_dir.glob("lifelong_backup_*.db.gz"))) == 1
    conn = sqlite3.connect(str(db_path))
    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM memories_fts WHERE lower(fact_key) LIKE '%private%';"
        ).fetchone()[0] == 0
    finally:
        conn.close()
    db_path.unlink()
    restored = engine.load_active_dict_from_db(db_path, "global", backup_dir)
    assert "private_note" not in restored.get("notes", {})


def test_category_clear_removes_unclassified_chapters_but_keeps_other_facts(tmp_path):
    db_path = tmp_path / "lifelong_memory.db"
    backup_dir = tmp_path / "backups"
    _store(db_path, backup_dir, include_other=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "INSERT INTO monthly_chapters(scope, year_month, summary, fact_count, updated_at) "
            "VALUES ('global', '2025-01', 'private_note: A private saved detail', 1, '2025-01-01');"
        )
        conn.commit()
    finally:
        conn.close()
    assert engine.create_rolling_backup(db_path, backup_dir, force=True) is not None

    removed = engine.clear_scope_in_db(db_path, "global", category="notes", backup_dir=backup_dir)
    assert removed >= 2  # The note plus its unclassified chapter summary.
    assert not _value_exists(db_path, "private_note")
    assert _value_exists(db_path, "favorite_color")
    conn = sqlite3.connect(str(db_path))
    try:
        assert conn.execute("SELECT COUNT(*) FROM monthly_chapters WHERE scope = 'global'").fetchone()[0] == 0
    finally:
        conn.close()

    db_path.unlink()
    restored = engine.load_active_dict_from_db(db_path, "global", backup_dir)
    assert "private_note" not in restored.get("notes", {})
    assert restored.get("preferences", {}).get("favorite_color", {}).get("value") == "rose"


def test_snapshot_cleanup_failure_aborts_database_deletion(tmp_path, monkeypatch):
    db_path = tmp_path / "lifelong_memory.db"
    backup_dir = tmp_path / "backups"
    _store(db_path, backup_dir)
    original_unlink = Path.unlink

    def _deny_snapshot_unlink(path, *args, **kwargs):
        if path.name.startswith("lifelong_backup_"):
            raise PermissionError("test-only locked snapshot")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", _deny_snapshot_unlink)
    with pytest.raises(engine.MemoryDeletionPersistenceError):
        engine.delete_fact_from_db(
            db_path, "global", "notes", "private_note", backup_dir=backup_dir
        )
    assert _value_exists(db_path, "private_note")
    assert list(backup_dir.glob("lifelong_backup_*.db.gz"))
