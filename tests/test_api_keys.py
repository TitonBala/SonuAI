"""Tests for api_keys.py — multi-key loading + env var support.

Uses temp config files so the user's real config/api_keys.json is untouched.
Run: python -m unittest tests.test_api_keys -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import api_keys
from core.security import keyring


class ApiKeysTest(unittest.TestCase):

    def setUp(self):
        self._old_path = api_keys.CONFIG_PATH
        self._old_env_key = os.environ.get("SONUAI_GEMINI_API_KEY")
        self._old_env_keys = os.environ.get("SONUAI_GEMINI_API_KEYS")
        if self._old_env_key is None:
            os.environ.pop("SONUAI_GEMINI_API_KEY", None)
        if self._old_env_keys is None:
            os.environ.pop("SONUAI_GEMINI_API_KEYS", None)

    def tearDown(self):
        api_keys.CONFIG_PATH = self._old_path
        for name in ("SONUAI_GEMINI_API_KEY", "SONUAI_GEMINI_API_KEYS"):
            if name == "SONUAI_GEMINI_API_KEY" and self._old_env_key is not None:
                os.environ[name] = self._old_env_key
            elif name == "SONUAI_GEMINI_API_KEYS" and self._old_env_keys is not None:
                os.environ[name] = self._old_env_keys
            else:
                os.environ.pop(name, None)

    def _write_config(self, data):
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        with open(path, "w", encoding="utf-8") as f:
            import json
            json.dump(data, f)
        api_keys.CONFIG_PATH = Path(os.path.abspath(path))
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))

    def test_loads_single_key(self):
        self._write_config({"gemini_api_key": "AIzaA"})
        self.assertEqual(api_keys.get_all_keys(), ["AIzaA"])

    def test_loads_multi_key_dedup(self):
        self._write_config({
            "gemini_api_key": "AIzaA",
            "gemini_api_keys": ["AIzaB", "AIzaA"],
        })
        self.assertEqual(api_keys.get_all_keys(), ["AIzaA", "AIzaB"])

    def test_add_key_uses_keyring_storage(self):
        original_crypto = (keyring._dpapi_protect, keyring._dpapi_unprotect, keyring.is_windows)
        keyring._dpapi_protect = lambda value: value[::-1]
        keyring._dpapi_unprotect = lambda value: value[::-1]
        keyring.is_windows = lambda: True
        keyring._MIGRATED.clear()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                api_keys.CONFIG_PATH = Path(tmp) / "app" / "api_keys.json"
                with mock.patch.dict(os.environ, {
                    "SONUAI_GEMINI_API_KEY": "",
                    "SONUAI_GEMINI_API_KEYS": "",
                }, clear=False):
                    self.assertEqual(api_keys.add_key("AIzaTestKey"), 1)
                    raw = api_keys.CONFIG_PATH.read_text(encoding="utf-8")
                    self.assertNotIn("AIzaTestKey", raw)
                    self.assertEqual(api_keys.get_all_keys(), ["AIzaTestKey"])
        finally:
            keyring._dpapi_protect, keyring._dpapi_unprotect, keyring.is_windows = original_crypto
            keyring._MIGRATED.clear()

    def test_undecryptable_config_key_is_not_returned_as_credential(self):
        original_crypto = keyring._dpapi_unprotect
        keyring._dpapi_unprotect = lambda _value: (_ for _ in ()).throw(OSError("test failure"))
        keyring._MIGRATED.clear()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                api_keys.CONFIG_PATH = Path(tmp) / "api_keys.json"
                api_keys.CONFIG_PATH.write_text(
                    '{"gemini_api_key":"dpapi:bm90LWFjdHVhbC1jaXBoZXJ0ZXh0"}',
                    encoding="utf-8",
                )
                with mock.patch.dict(os.environ, {
                    "SONUAI_GEMINI_API_KEY": "",
                    "SONUAI_GEMINI_API_KEYS": "",
                }, clear=False):
                    self.assertEqual(api_keys.get_all_keys(), [])
        finally:
            keyring._dpapi_unprotect = original_crypto
            keyring._MIGRATED.clear()

    def test_env_key_included(self):
        self._write_config({"gemini_api_key": "AIzaA"})
        os.environ["SONUAI_GEMINI_API_KEY"] = "AIzaEnv"
        self.assertIn("AIzaEnv", api_keys.get_all_keys())

    def test_env_list_included(self):
        self._write_config({"gemini_api_key": "AIzaA"})
        os.environ["SONUAI_GEMINI_API_KEYS"] = "AIzaEnv1,AIzaEnv2"
        keys = api_keys.get_all_keys()
        self.assertIn("AIzaEnv1", keys)
        self.assertIn("AIzaEnv2", keys)

    def test_no_keys_raises(self):
        self._write_config({})
        with self.assertRaises(KeyError):
            api_keys.next_key()


if __name__ == "__main__":
    unittest.main()