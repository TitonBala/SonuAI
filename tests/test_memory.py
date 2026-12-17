"""Tests for memory/memory_manager.py — CRUD, pruning, secret filtering.

Uses a temp file so the user's real memory/long_term.json is never touched.
Run: python -m unittest tests.test_memory -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import memory.memory_manager as mm


class MemoryTest(unittest.TestCase):

    def setUp(self):
        self.temp_root = tempfile.TemporaryDirectory(prefix="sonu-memory-test-")
        self.root = Path(self.temp_root.name)
        self.memory_dir = self.root / "memory"
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self.original_paths = (mm.MEMORY_PATH, mm.BASE_DIR, mm.DEFAULT_BASE_DIR)
        self.original_scope = mm.get_character_scope()
        from core.mobile import mobile_memory_ingestor as mobile_memory
        self.mobile_memory = mobile_memory
        self.original_mobile_calibration_paths = mobile_memory._calibration_paths
        self.original_mobile_snapshot = mobile_memory._MEM_SNAPSHOT
        self.original_recent_hashes = dict(mobile_memory._RECENT_HASHES)
        mobile_memory._calibration_paths = lambda _base=None: (
            self.memory_dir / "mobile_calibration.json",
            self.memory_dir / "vault" / "mobile_calibration.json",
        )
        mobile_memory._MEM_SNAPSHOT = None
        mobile_memory._RECENT_HASHES.clear()
        mm.BASE_DIR = self.root
        mm.DEFAULT_BASE_DIR = self.root
        mm._SCOPE = None
        mm.MEMORY_PATH = self.memory_dir / "long_term.json"

    def tearDown(self):
        mm.MEMORY_PATH, mm.BASE_DIR, mm.DEFAULT_BASE_DIR = self.original_paths
        mm._SCOPE = self.original_scope
        self.mobile_memory._calibration_paths = self.original_mobile_calibration_paths
        self.mobile_memory._MEM_SNAPSHOT = self.original_mobile_snapshot
        self.mobile_memory._RECENT_HASHES.clear()
        self.mobile_memory._RECENT_HASHES.update(self.original_recent_hashes)
        self.temp_root.cleanup()

    def test_remember_and_search(self):
        mm.remember("favorite_food", "pizza", "preferences")
        self.assertIn("pizza", mm.search_memory("pizza"))

    def test_forget(self):
        mm.remember("favorite_food", "pizza", "preferences")
        res = mm.forget("favorite_food", "preferences")
        self.assertIn("Forgotten", res)
        result = mm.search_memory("pizza")
        self.assertIn("don't have anything", result.lower())

    def test_clear_all(self):
        mm.remember("favorite_food", "pizza", "preferences")
        mm.remember("name", "Ali", "identity")
        res = mm.clear_memory()
        self.assertIn("All memory cleared", res)
        self.assertEqual(mm.load_memory()["preferences"], {})
        self.assertEqual(mm.load_memory()["identity"], {})

    def test_secrets_never_stored(self):
        mm.remember("api_key", "AIzaSyINVALIDTESTKEY-NOT-A-REAL-KEY-12345", "notes")
        mm.remember("wifi_password", "hunter2secret", "notes")
        mem = mm.load_memory()
        self.assertNotIn("api_key", mem["notes"])
        self.assertNotIn("wifi_password", mem["notes"])

    def test_prune_keeps_recent(self):
        for i in range(50):
            mm.remember(f"key_{i}", f"value_{i}", "notes")
        mem = mm.load_memory()
        self.assertLessEqual(len(mem["notes"]), 40)

    def test_truncate_long_values(self):
        mm.remember("long_note", "x" * 500, "notes")
        mem = mm.load_memory()
        val = mem["notes"]["long_note"]["value"]
        self.assertLessEqual(len(val), mm.MAX_VALUE_LENGTH + 1)


if __name__ == "__main__":
    unittest.main()