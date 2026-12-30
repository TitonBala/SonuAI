"""Tests for zip-slip protection and reminder script generation.

file_controller's _unzip_path must reject members that escape the target dir.
Run: python -m unittest tests.test_file_controller -v
"""

import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from actions import file_controller


class ZipSlipTest(unittest.TestCase):

    def test_legitimate_extract_ok(self):
        with tempfile.TemporaryDirectory() as d:
            zpath = os.path.join(d, "safe.zip")
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("readme.txt", "hello")
            res = file_controller._unzip_path(zpath, os.path.join(d, "out"))
            self.assertIn("Extracted", res)
            self.assertTrue(os.path.exists(os.path.join(d, "out", "readme.txt")))

    def test_zip_slip_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            zpath = os.path.join(d, "evil.zip")
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("../../escape.txt", "pwned")
            res = file_controller._unzip_path(zpath, os.path.join(d, "out"))
            self.assertIn("blocked", res.lower())


class FileOperationSafetyTest(unittest.TestCase):
    def test_listing_search_and_largest_skip_sensitive_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            ssh = root / ".ssh"
            ssh.mkdir()
            (ssh / "id_rsa").write_text("secret", encoding="utf-8")
            (root / ".env").write_text("SECRET=1", encoding="utf-8")
            (root / "visible.txt").write_text("hello", encoding="utf-8")

            self.assertIn("Security Firewall", file_controller.list_files(str(ssh)))
            found = file_controller.find_files(path=str(root), max_results=20)
            self.assertIn("visible.txt", found)
            self.assertNotIn("id_rsa", found)
            self.assertNotIn(".env", found)

            largest = file_controller.get_largest_files(path=str(root), count=10)
            self.assertIn("visible.txt", largest)
            self.assertNotIn("id_rsa", largest)

    def test_create_move_and_copy_refuse_overwrites(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            existing = root / "existing.txt"
            existing.write_text("original", encoding="utf-8")
            source = root / "source.txt"
            source.write_text("replacement", encoding="utf-8")

            self.assertIn("already exists", file_controller.create_file(str(existing), "changed"))
            self.assertEqual(existing.read_text(encoding="utf-8"), "original")

            self.assertIn("already exists", file_controller.move_file(str(source), str(existing)))
            self.assertEqual(existing.read_text(encoding="utf-8"), "original")
            self.assertTrue(source.exists())

            self.assertIn("already exists", file_controller.copy_file(str(source), str(existing)))
            self.assertEqual(existing.read_text(encoding="utf-8"), "original")

    def test_copy_folder_skips_env_file(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = root / "project"
            src.mkdir()
            (src / "ok.txt").write_text("ok", encoding="utf-8")
            (src / ".env").write_text("SECRET=1", encoding="utf-8")
            dst = root / "project-copy"

            res = file_controller.copy_file(str(src), str(dst))
            self.assertIn("skipped", res)
            self.assertTrue((dst / "ok.txt").exists())
            self.assertFalse((dst / ".env").exists())

    def test_organize_folder_skips_protected_key_and_undo_stays_in_scope(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            scope = root / "scope"
            scope.mkdir()
            (scope / "photo.jpg").write_bytes(b"jpg")
            (scope / "private.pem").write_text("secret", encoding="utf-8")
            log_path = root / "organize_log.json"

            with patch.object(file_controller, "ORGANIZE_LOG_PATH", log_path):
                res = file_controller.organize_folder(scope=str(scope), mode="by_type")
                self.assertIn("Moved 1 file(s)", res)
                self.assertTrue((scope / "Images" / "photo.jpg").exists())
                self.assertTrue((scope / "private.pem").exists())

                undo_res = file_controller.undo_organize()
                self.assertIn("Restored 1 file(s)", undo_res)
                self.assertTrue((scope / "photo.jpg").exists())

                outside = root / "outside.txt"
                outside.write_text("outside", encoding="utf-8")
                log_path.write_text(
                    '[{"scope": "%s", "mode": "by_type", "moves": '
                    '[{"from": "%s", "to": "%s"}]}]'
                    % (scope, scope / "photo.jpg", outside),
                    encoding="utf-8",
                )
                blocked = file_controller.undo_organize()
                self.assertIn("outside its recorded folder", blocked)
                self.assertTrue(outside.exists())
                self.assertTrue((scope / "photo.jpg").exists())

    def test_unzip_preflights_before_extracting_any_member(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            zpath = root / "mixed.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("safe.txt", "safe")
                zf.writestr("../escape.txt", "pwned")
            out = root / "out"

            res = file_controller._unzip_path(str(zpath), str(out))
            self.assertIn("blocked", res.lower())
            self.assertFalse((out / "safe.txt").exists())
            self.assertFalse((root / "escape.txt").exists())

    def test_unzip_blocks_symlink_member(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            zpath = root / "link.zip"
            info = zipfile.ZipInfo("link")
            info.create_system = 3
            info.external_attr = 0o120777 << 16
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr(info, "/etc/passwd")
            out = root / "out"

            res = file_controller._unzip_path(str(zpath), str(out))
            self.assertIn("symlink", res.lower())
            self.assertFalse((out / "link").exists())

    def test_zip_refuses_to_overwrite_existing_archive(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root / "note.txt"
            source.write_text("hello", encoding="utf-8")
            archive = root / "existing.zip"
            archive.write_bytes(b"original")

            res = file_controller._zip_path(source, str(archive))
            self.assertIn("already exists", res)
            self.assertEqual(archive.read_bytes(), b"original")

    def test_prompt_guard_blocks_windows_trailing_dot_and_allows_env_template(self):
        from core.security.prompt_guard import check_sensitive_file_access

        allowed, _reason = check_sensitive_file_access(r"C:\Users\me\api_keys.json.", mode="read")
        self.assertFalse(allowed)

        with tempfile.TemporaryDirectory() as d:
            allowed, _reason = check_sensitive_file_access(
                Path(d) / ".env.example", mode="read"
            )
            self.assertTrue(allowed)

    def test_desktop_organizer_skips_protected_files_and_code_is_disabled(self):
        from actions import desktop

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            desk = root / "Desktop"
            desk.mkdir()
            (desk / "photo.jpg").write_bytes(b"jpg")
            (desk / "private.pem").write_text("secret", encoding="utf-8")

            with patch.object(desktop, "_get_desktop", return_value=desk):
                res = desktop.organize_desktop(mode="by_type")
            self.assertIn("1 files moved", res)
            self.assertTrue((desk / "Images" / "photo.jpg").exists())
            self.assertTrue((desk / "private.pem").exists())
            self.assertIn("disabled", desktop._execute_generated_code("import os; os.remove('x')"))

    def test_safety_classify_elevates_executable_open_and_rename(self):
        from safety import Risk, classify

        self.assertEqual(
            classify("file_controller", {"action": "open", "path": "Desktop/setup.exe"}),
            Risk.HIGH,
        )
        self.assertEqual(
            classify("file_controller", {"action": "open", "path": "Desktop/notes.txt"}),
            Risk.MEDIUM,
        )
        self.assertEqual(
            classify(
                "file_controller",
                {"action": "rename", "path": "notes.txt", "new_name": "evil.bat"},
            ),
            Risk.HIGH,
        )


if __name__ == "__main__":
    unittest.main()