# SonuAI v2.7.6

SonuAI is a Windows desktop voice assistant with a Python source tree, optional Android companion, local automation tools, persistent memory, and computer-vision components. Live language-model features require a user-supplied provider key and may send the request content needed for that feature to the selected provider. Feature behavior depends on installed dependencies, operating-system permissions, and device support.

**This repository is source code, not a validated V2.7.6 release.** The current implementation and its known acceptance gaps are documented in [`docs/SONUAI_V2.7.6_STATUS.md`](docs/SONUAI_V2.7.6_STATUS.md). Do not treat architecture diagrams or source comments as proof that a feature has passed runtime testing.

## Quick start (Windows)

1. Install Python 3.11 or newer and use a standard (non-administrator) account.
2. Run `setup.py` or install dependencies from `requirements.txt` in a virtual environment.
3. Start the application with `python main.py` and enter provider credentials through the first-run wizard or Settings.
4. See [`BUILD.md`](BUILD.md) for the onedir executable, NSIS installer/uninstaller, and Android companion instructions.

The Rose-branded conversation header’s **Aa** control customizes transcript font, spacing, message treatment, timestamps, and speaker badges. Accent colors remain derived from the Rose palette; `Input box…` opens the separate composer controls.

The desktop app’s writable configuration, state, logs, cache, and app data default to `%LOCALAPPDATA%\SonuAI`. `SONUAI_DATA_DIR` explicitly overrides that location; `SONUAI_PORTABLE=1` opts into an app-adjacent `user_data` folder. Do not put secrets, user data, signing keys, or generated installers in Git.

## Version and builds

`core/version.py` is the shared source for desktop, module, and Android version metadata. Windows packaging is performed on Windows; `sonu_installer.nsi` builds the primary NSIS/MUI2 installer and branded uninstaller. The Windows Actions workflow builds and uploads the installer artifact for pull requests. Release signing values must be provided outside the repository. Android APKs are supplied separately and are not rebuilt by that workflow.

## Tests

The repository contains `unittest` and `pytest` tests. Run the focused checks with:

```sh
python -m unittest discover -s tests -p 'test_version_consistency.py'
python -m unittest discover -s tests -p 'test_storage_paths.py'
python -m unittest discover -s tests -p 'test_mobile_pair_token.py'
python -m unittest discover -s tests -p 'test_secret_storage_wiring.py'
```

For the broader suite, install the project’s development/test dependencies and run `python -m pytest -q`. Hardware, provider, Windows installer, and Android device acceptance require their respective environments and are not replaced by these unit tests.

## Privacy and data handling

Windows secret fields use user-scoped DPAPI through the keyring. On POSIX development systems, application data directories are restricted to the current user; secret values are not encrypted there by DPAPI. Legacy data migration copies and verifies files without deleting the source. Camera, screen, microphone, wake-word, notification, cloud-caption, and cloud-memory defaults are opt-in. Memory capture and provider processing are separate controls: memory facts/search stay local unless the dedicated cloud-memory setting is enabled. Explicit forget/clear invalidates pre-delete rolling snapshots before changing SQLite so an older recovery copy cannot restore the deleted fact; creation of a new post-delete snapshot is best-effort. The lifelong-memory vault location, scheduled retention, at-rest encryption, physical secure erasure, and uninstall deletion policy still need explicit decisions. No new always-on capture behavior is claimed as complete.

## License

MIT. See [`LICENSE`](LICENSE).
