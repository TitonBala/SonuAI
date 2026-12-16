"""Security regression tests for per-install mobile pairing credentials."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.mobile.mobile_bridge import SonuMobileBridge, _build_web_companion_html
from core.security import keyring


class MobilePairTokenTests(unittest.TestCase):
    def _load_config_without_constructing_bridge(self, path: Path) -> dict:
        bridge = SonuMobileBridge.__new__(SonuMobileBridge)
        bridge._cfg_path = path
        return bridge._load_config()

    def test_companion_page_uses_the_current_validated_pair_token(self):
        token = "SonuPair_test-token_123"
        page = _build_web_companion_html(token, "Test laptop", has_apk=True)
        self.assertIn(f'const TOKEN = "{token}";', page)
        self.assertIn(f"/download/SonuMobile-Companion.apk?t={token}", page)

    def test_companion_page_rejects_script_injection_in_pair_token(self):
        with self.assertRaises(ValueError):
            _build_web_companion_html('bad</script><script>alert(1)</script>', "Test", False)

    def test_pair_token_and_dead_drop_secret_use_keyring_storage(self):
        original = (keyring._dpapi_protect, keyring._dpapi_unprotect, keyring.is_windows)
        keyring._dpapi_protect = lambda value: value[::-1]
        keyring._dpapi_unprotect = lambda value: value[::-1]
        keyring.is_windows = lambda: True
        keyring._MIGRATED.clear()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                config_path = Path(tmp) / "mobile_companion.json"
                loaded = self._load_config_without_constructing_bridge(config_path)
                stored = json.loads(config_path.read_text(encoding="utf-8"))
                self.assertTrue(stored["pair_token"].startswith("dpapi:"))
                self.assertTrue(stored["secret_hex"].startswith("dpapi:"))
                decoded = keyring.unprotect_config(stored)
                self.assertEqual(decoded["pair_token"], loaded["pair_token"])
                self.assertEqual(decoded["secret_hex"], loaded["secret_hex"])
        finally:
            keyring._dpapi_protect, keyring._dpapi_unprotect, keyring.is_windows = original
            keyring._MIGRATED.clear()

    def test_legacy_plaintext_pairing_secrets_migrate_without_losing_pairing(self):
        original = (keyring._dpapi_protect, keyring._dpapi_unprotect, keyring.is_windows)
        keyring._dpapi_protect = lambda value: value[::-1]
        keyring._dpapi_unprotect = lambda value: value[::-1]
        keyring.is_windows = lambda: True
        keyring._MIGRATED.clear()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                config_path = Path(tmp) / "mobile_companion.json"
                old_token = "SonuPair_existing-token_123"
                old_secret = "ab" * 32
                config_path.write_text(json.dumps({
                    "pair_id": "sp_existing",
                    "pair_token": old_token,
                    "secret_hex": old_secret,
                    "bound_device_id": "device-1",
                    "bound_device_name": "Test phone",
                }), encoding="utf-8")
                loaded = self._load_config_without_constructing_bridge(config_path)
                stored = json.loads(config_path.read_text(encoding="utf-8"))
                decoded = keyring.unprotect_config(stored)
                self.assertEqual(loaded["pair_token"], old_token)
                self.assertEqual(loaded["secret_hex"], old_secret)
                self.assertEqual(loaded["bound_device_id"], "device-1")
                self.assertEqual(decoded["pair_token"], old_token)
                self.assertEqual(decoded["secret_hex"], old_secret)
                self.assertNotIn(old_token, config_path.read_text(encoding="utf-8"))
                self.assertNotIn(old_secret, config_path.read_text(encoding="utf-8"))
        finally:
            keyring._dpapi_protect, keyring._dpapi_unprotect, keyring.is_windows = original
            keyring._MIGRATED.clear()


if __name__ == "__main__":
    unittest.main()
