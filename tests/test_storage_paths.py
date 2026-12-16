"""Regression tests for writable-data path selection and legacy migration."""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.storage import paths
from core.storage.migration import migrate_legacy_user_data


class UserDataPathTests(unittest.TestCase):
    def test_explicit_data_directory_override_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "custom-state"
            with mock.patch.dict(os.environ, {"SONUAI_DATA_DIR": str(root)}, clear=False):
                self.assertEqual(paths.get_user_data_dir(), root.resolve())
                self.assertEqual(paths.get_config_path("api_keys.json"), root / "config" / "api_keys.json")
                self.assertEqual(paths.get_state_dir("api_key_state.json"), root / "state" / "api_key_state.json")
                self.assertEqual(paths.get_state_dir("adb"), root / "state" / "adb")

    def test_capture_and_mobile_cache_paths_stay_under_private_user_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "SonuAI"
            with mock.patch.dict(os.environ, {"SONUAI_DATA_DIR": str(root)}, clear=False):
                captures = paths.get_vision_capture_dir(create=True)
                cache = paths.get_cache_dir("mobile", create=True)
            self.assertEqual(captures, root.resolve() / "vision" / "captures")
            self.assertEqual(cache, root.resolve() / "cache" / "mobile")
            if os.name != "nt":
                for directory in (root, captures, cache):
                    self.assertEqual(directory.stat().st_mode & 0o777, 0o700)

    def test_windows_defaults_to_local_app_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "Local"
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(local)}, clear=False):
                with mock.patch.object(paths.sys, "platform", "win32"):
                    with mock.patch.dict(os.environ, {"SONUAI_DATA_DIR": "", "SONUAI_PORTABLE": "0"}, clear=False):
                        self.assertEqual(paths.get_user_data_dir(), (local / "SonuAI").resolve())

    def test_portable_mode_is_explicit_and_config_names_cannot_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_root = Path(tmp) / "portable-app"
            with mock.patch.object(paths, "get_resource_dir", return_value=app_root):
                with mock.patch.dict(os.environ, {"SONUAI_DATA_DIR": "", "SONUAI_PORTABLE": "1"}, clear=False):
                    self.assertEqual(paths.get_user_data_dir(), (app_root / "user_data").resolve())
            with self.assertRaises(ValueError):
                paths.get_config_path("../outside.json")


class LegacyMigrationTests(unittest.TestCase):
    def test_json_and_sqlite_are_copied_atomically_and_idempotently(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "install"
            data = Path(tmp) / "LocalAppData" / "SonuAI"
            config = source / "config" / "api_keys.json"
            memory = source / "memory" / "characters" / "bestfriend" / "long_term.json"
            database = source / "data" / "vision" / "events.db"
            config.parent.mkdir(parents=True)
            memory.parent.mkdir(parents=True)
            database.parent.mkdir(parents=True)
            config.write_text(json.dumps({"gemini_api_key": "test-only-placeholder"}), encoding="utf-8")
            memory.write_text(json.dumps({"notes": {"test": "value"}}), encoding="utf-8")
            with sqlite3.connect(database) as conn:
                conn.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, label TEXT)")
                conn.execute("INSERT INTO events(label) VALUES ('fixture')")

            first = migrate_legacy_user_data(source, data)
            self.assertTrue(first.ok)
            self.assertEqual(len(first.copied), 3)
            self.assertTrue(config.exists(), "migration keeps the original for rollback")
            self.assertEqual((data / "config" / "api_keys.json").read_text(encoding="utf-8"), config.read_text(encoding="utf-8"))
            with sqlite3.connect(data / "data" / "vision" / "events.db") as conn:
                self.assertEqual(conn.execute("SELECT label FROM events").fetchone()[0], "fixture")

            # Existing destination wins; reruns do not overwrite or duplicate data.
            migrated_config = data / "config" / "api_keys.json"
            migrated_config.write_text('{"user_edit":"preserve"}', encoding="utf-8")
            second = migrate_legacy_user_data(source, data)
            self.assertTrue(second.ok)
            self.assertEqual(second.copied, [])
            self.assertIn("config/api_keys.json", second.already_present)
            self.assertEqual(json.loads(migrated_config.read_text(encoding="utf-8")), {"user_edit": "preserve"})

            # If a migrated destination is later missing, the marker must not
            # prevent a recovery copy from the retained original.
            migrated_memory = data / "memory" / "characters" / "bestfriend" / "long_term.json"
            migrated_memory.unlink()
            recovered = migrate_legacy_user_data(source, data)
            self.assertIn("memory/characters/bestfriend/long_term.json", recovered.copied)
            self.assertEqual(migrated_memory.read_text(encoding="utf-8"), memory.read_text(encoding="utf-8"))

    def test_invalid_legacy_json_is_left_in_place_and_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "install"
            data = Path(tmp) / "user-data"
            legacy = source / "config" / "guardian.json"
            legacy.parent.mkdir(parents=True)
            legacy.write_text("not-json", encoding="utf-8")
            result = migrate_legacy_user_data(source, data)
            self.assertTrue(result.ok)
            self.assertIn("config/guardian.json", result.skipped)
            self.assertTrue(legacy.exists())
            self.assertFalse((data / "config" / "guardian.json").exists())
            marker = json.loads((data / "state" / "legacy-migration.json").read_text(encoding="utf-8"))
            self.assertFalse(marker["complete"])

            # Invalid files are retried on a later launch after repair.
            legacy.write_text(json.dumps({"repaired": True}), encoding="utf-8")
            retried = migrate_legacy_user_data(source, data)
            self.assertIn("config/guardian.json", retried.copied)
            self.assertTrue(json.loads((data / "config" / "guardian.json").read_text(encoding="utf-8"))["repaired"])
            marker = json.loads((data / "state" / "legacy-migration.json").read_text(encoding="utf-8"))
            self.assertTrue(marker["complete"])
            if os.name != "nt":
                self.assertEqual(data.stat().st_mode & 0o777, 0o700)
                self.assertEqual((data / "state").stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
