"""Idempotent migration of legacy writable files from an install directory.

Copies are verified and atomic; the old file is never deleted. A failed copy
leaves the old file untouched and can be retried on the next launch.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .paths import ensure_private_dir, get_state_dir, get_user_data_dir

MIGRATION_SCHEMA_VERSION = 1
_MIGRATION_LOCK = threading.Lock()


@dataclass
class MigrationResult:
    copied: list[str] = field(default_factory=list)
    already_present: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _is_inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(parent.resolve(strict=False))
        return True
    except (OSError, ValueError):
        return False


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sqlite_snapshot(source: Path, destination: Path) -> None:
    """Use SQLite's online backup API so a legacy WAL database is consistent."""
    source_uri = source.resolve().as_uri() + "?mode=ro"
    src = sqlite3.connect(source_uri, uri=True, timeout=5.0)
    dst = sqlite3.connect(str(destination), timeout=5.0)
    try:
        src.backup(dst)
        check = dst.execute("PRAGMA quick_check").fetchone()
        if not check or str(check[0]).lower() != "ok":
            raise sqlite3.DatabaseError("legacy database failed integrity check")
    finally:
        dst.close()
        src.close()


def _copy_verified(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        try:
            destination.parent.chmod(0o700)
        except OSError:
            pass

    fd, tmp_name = tempfile.mkstemp(prefix=".sonuai-migrate-", suffix=".tmp", dir=destination.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        suffix = source.suffix.lower()
        if suffix in {".db", ".sqlite", ".sqlite3"}:
            tmp.unlink(missing_ok=True)
            _sqlite_snapshot(source, tmp)
        else:
            with source.open("rb") as src, tmp.open("wb") as dst:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    dst.write(chunk)
                dst.flush()
                os.fsync(dst.fileno())
            if _sha256(source) != _sha256(tmp):
                raise OSError("legacy file verification failed")

        if os.name != "nt":
            try:
                tmp.chmod(0o600)
            except OSError:
                pass
        os.replace(tmp, destination)
    finally:
        tmp.unlink(missing_ok=True)


def _legacy_candidates(resource_root: Path) -> Iterable[tuple[Path, Path]]:
    """Yield only mutable config, memory, and structured app-state files."""
    specs = (
        ("config", {".json", ".txt"}),
        ("memory", {".json", ".db", ".sqlite", ".sqlite3"}),
        ("data", {".json", ".db", ".sqlite", ".sqlite3"}),
    )
    for dirname, extensions in specs:
        source_root = resource_root / dirname
        if not source_root.is_dir():
            continue
        for source in sorted(source_root.rglob("*")):
            if not source.is_file() or source.is_symlink():
                continue
            if source.suffix.lower() not in extensions or source.name.endswith(".example.json"):
                continue
            if not _is_inside(source, source_root):
                continue
            relative = source.relative_to(resource_root)
            yield source, relative


def migrate_legacy_user_data(
    resource_root: str | Path | None = None,
    data_root: str | Path | None = None,
) -> MigrationResult:
    """Move legacy writable config/state into the current user's data folder.

    This is a copy-only migration. Existing destinations always win. The source
    is retained for rollback, and a versioned marker records filenames only—
    never data contents or secret values.
    """
    source_root = Path(resource_root or Path(__file__).resolve().parents[2]).resolve(strict=False)
    target_root = Path(data_root) if data_root is not None else get_user_data_dir()
    target_root = target_root.resolve(strict=False)
    result = MigrationResult()
    if source_root == target_root:
        return result

    ensure_private_dir(target_root)
    state_dir = ensure_private_dir(target_root / "state")
    marker = state_dir / "legacy-migration.json"
    with _MIGRATION_LOCK:
        try:
            previous = json.loads(marker.read_text(encoding="utf-8"))
            if (isinstance(previous, dict)
                    and previous.get("schema_version") == MIGRATION_SCHEMA_VERSION
                    and previous.get("resource_root") == str(source_root)
                    and previous.get("complete") is True):
                known = {
                    value for key in ("copied", "already_present")
                    for value in previous.get(key, [])
                    if isinstance(value, str)
                }
                missing = False
                for value in sorted(known):
                    destination = target_root.joinpath(*value.split("/"))
                    if _is_inside(destination, target_root) and destination.exists():
                        result.already_present.append(value)
                    else:
                        missing = True
                if not missing:
                    result.skipped.extend(
                        value for value in previous.get("skipped", [])
                        if isinstance(value, str)
                    )
                    return result
        except (OSError, ValueError, TypeError):
            pass

        for source, relative in _legacy_candidates(source_root):
            destination = target_root / relative
            if not _is_inside(destination, target_root):
                result.errors.append(f"unsafe destination: {relative.as_posix()}")
                continue
            if destination.exists():
                result.already_present.append(relative.as_posix())
                continue
            # JSON should be syntactically valid before it is migrated; a broken
            # legacy file remains available for manual recovery.
            if source.suffix.lower() == ".json":
                try:
                    json.loads(source.read_text(encoding="utf-8"))
                except (OSError, UnicodeError, ValueError):
                    result.skipped.append(relative.as_posix())
                    continue
            try:
                _copy_verified(source, destination)
                result.copied.append(relative.as_posix())
            except Exception as exc:
                result.errors.append(f"{relative.as_posix()}: {type(exc).__name__}")

        if result.ok:
            payload = {
                "schema_version": MIGRATION_SCHEMA_VERSION,
                "resource_root": str(source_root),
                "complete": not result.skipped,
                "copied": sorted(result.copied),
                "already_present": sorted(result.already_present),
                "skipped": sorted(result.skipped),
            }
            fd, tmp_name = tempfile.mkstemp(prefix=".sonuai-migration-", suffix=".tmp", dir=state_dir)
            tmp = Path(tmp_name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    json.dump(payload, stream, ensure_ascii=False, indent=2)
                    stream.flush()
                    os.fsync(stream.fileno())
                if os.name != "nt":
                    tmp.chmod(0o600)
                os.replace(tmp, marker)
            finally:
                tmp.unlink(missing_ok=True)
    return result
