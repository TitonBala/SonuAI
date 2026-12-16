"""Security checks for UI and mobile credential persistence wiring."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.security import keyring
from core.storage.paths import get_config_dir

ROOT = Path(__file__).resolve().parents[1]


class SecretStorageWiringTests(unittest.TestCase):
    def test_ui_key_save_does_not_fall_back_to_plaintext(self):
        source = (ROOT / "ui.py").read_text(encoding="utf-8")
        start = source.index("    def _save_api_keys(self):")
        method = source[start:]
        self.assertIn("_kr.save_json(API_FILE, cfg)", method)
        self.assertIn("Plaintext fallback is disabled.", method)
        self.assertNotIn('open(API_FILE, "w"', method)

    def test_mobile_pairing_config_uses_the_keyring(self):
        source = (ROOT / "core/mobile/mobile_bridge.py").read_text(encoding="utf-8")
        self.assertIn("raw = _kr.load_json(self._cfg_path)", source)
        self.assertIn("_kr.save_json(self._cfg_path, target)", source)
        self.assertNotIn("self._cfg_path.write_text(json.dumps(target", source)

    def test_provider_key_saves_use_keyring_without_plaintext_fallback(self):
        import providers

        original_path = providers.CONFIG_PATH
        original_crypto = (keyring._dpapi_protect, keyring._dpapi_unprotect, keyring.is_windows)
        keyring._dpapi_protect = lambda value: value[::-1]
        keyring._dpapi_unprotect = lambda value: value[::-1]
        keyring.is_windows = lambda: True
        keyring._MIGRATED.clear()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                providers.CONFIG_PATH = Path(tmp) / "app" / "providers.json"
                providers.save_config({"groq_api_key": "gsk-placeholder-test"})
                stored = json.loads(providers.CONFIG_PATH.read_text(encoding="utf-8"))
                self.assertTrue(stored["groq_api_key"].startswith("dpapi:"))
                self.assertEqual(keyring.load_json(providers.CONFIG_PATH)["groq_api_key"], "gsk-placeholder-test")
        finally:
            providers.CONFIG_PATH = original_path
            keyring._dpapi_protect, keyring._dpapi_unprotect, keyring.is_windows = original_crypto
            keyring._MIGRATED.clear()

    def test_project_provider_key_saves_use_keyring(self):
        import projects
        import providers

        original_path = providers.CONFIG_PATH
        original_crypto = (keyring._dpapi_protect, keyring._dpapi_unprotect, keyring.is_windows)
        keyring._dpapi_protect = lambda value: value[::-1]
        keyring._dpapi_unprotect = lambda value: value[::-1]
        keyring.is_windows = lambda: True
        keyring._MIGRATED.clear()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                providers.CONFIG_PATH = Path(tmp) / "app" / "providers.json"
                config_path = Path(tmp) / "app" / "project_providers.json"
                projects.save_dual_provider_config(
                    {"openrouter_api_key": "sk-or-test-placeholder"}, path=config_path
                )
                stored = json.loads(config_path.read_text(encoding="utf-8"))
                self.assertTrue(stored["openrouter_api_key"].startswith("dpapi:"))
                self.assertEqual(keyring.load_json(config_path)["openrouter_api_key"], "sk-or-test-placeholder")
        finally:
            providers.CONFIG_PATH = original_path
            keyring._dpapi_protect, keyring._dpapi_unprotect, keyring.is_windows = original_crypto
            keyring._MIGRATED.clear()

    def test_keyring_load_fails_closed_when_dpapi_decryption_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "api_keys.json"
            protected = "dpapi:bm90LWFjdHVhbC1jaXBoZXJ0ZXh0"
            for data in (
                {"gemini_api_key": protected},
                {"gemini_api_keys": [protected]},
            ):
                with self.subTest(field=next(iter(data))):
                    config_path.write_text(json.dumps(data), encoding="utf-8")
                    with mock.patch.object(keyring, "_dpapi_unprotect", side_effect=OSError("test failure")):
                        with self.assertRaisesRegex(ValueError, "protected configuration field"):
                            keyring.load_json(config_path)

    def test_telegram_reader_never_returns_undecryptable_ciphertext(self):
        import telegram_bot

        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / "config"
            config_dir.mkdir()
            (config_dir / "api_keys.json").write_text(
                json.dumps({"telegram_bot_token": "dpapi:bm90LWFjdHVhbC1jaXBoZXJ0ZXh0"}),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"SONUAI_DATA_DIR": tmp}, clear=False):
                with mock.patch.object(keyring, "_dpapi_unprotect", side_effect=OSError("test failure")):
                    self.assertEqual(telegram_bot.load_config(), {})

    def test_provider_save_does_not_write_plaintext_when_dpapi_fails(self):
        import providers

        original_path = providers.CONFIG_PATH
        original_crypto = (keyring._dpapi_protect, keyring.is_windows)
        keyring.is_windows = lambda: True
        keyring._dpapi_protect = lambda _value: (_ for _ in ()).throw(OSError("test failure"))
        try:
            with tempfile.TemporaryDirectory() as tmp:
                providers.CONFIG_PATH = Path(tmp) / "providers.json"
                with self.assertRaises(OSError):
                    providers.save_config({"groq_api_key": "gsk-placeholder-test"})
                self.assertFalse(providers.CONFIG_PATH.exists())
        finally:
            providers.CONFIG_PATH = original_path
            keyring._dpapi_protect, keyring.is_windows = original_crypto

    def test_provider_save_preserves_existing_file_if_dpapi_cannot_decrypt(self):
        import providers

        original_path = providers.CONFIG_PATH
        original_crypto = (keyring._dpapi_unprotect, keyring.is_windows)
        keyring.is_windows = lambda: True
        keyring._dpapi_unprotect = lambda _value: (_ for _ in ()).throw(OSError("test failure"))
        try:
            with tempfile.TemporaryDirectory() as tmp:
                providers.CONFIG_PATH = Path(tmp) / "providers.json"
                providers.CONFIG_PATH.write_text(
                    json.dumps({"groq_api_key": "dpapi:bm90LWFjdHVhbC1jaXBoZXJ0ZXh0"}),
                    encoding="utf-8",
                )
                original = providers.CONFIG_PATH.read_bytes()
                with self.assertRaisesRegex(ValueError, "protected configuration field"):
                    providers.save_config({"groq_model": "openai/gpt-oss-20b"})
                self.assertEqual(providers.CONFIG_PATH.read_bytes(), original)
        finally:
            providers.CONFIG_PATH = original_path
            keyring._dpapi_unprotect, keyring.is_windows = original_crypto

    def test_keyring_save_uses_private_posix_directory_and_file_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app-data"
            with mock.patch.dict(os.environ, {"SONUAI_DATA_DIR": str(root)}, clear=False):
                config_dir = get_config_dir(create=True)
                config_path = config_dir / "secrets.json"
                keyring.save_json(config_path, {"pair_token": "test-token"})
                self.assertEqual(keyring.load_json(config_path), {"pair_token": "test-token"})
            if os.name != "nt":
                self.assertEqual(root.stat().st_mode & 0o777, 0o700)
                self.assertEqual(config_dir.stat().st_mode & 0o777, 0o700)
                self.assertEqual(config_path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
