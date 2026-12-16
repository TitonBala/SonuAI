# SonuAI V2.7.6 implementation status

**State: work in progress; not a validated release.** This note records repository changes and test evidence on the active branch. Architecture labels and file presence are not proof of end-to-end behavior.

## Implemented in this branch

- `core/version.py` is the version source (`2.7.6`, Android version code `20706`). Desktop UI, the agent/vision/memory/mobile package metadata, Gemini/studio/mobile User-Agents, mobile bridge protocol metadata, Android Gradle metadata, and the NSIS include generator read from it. `pyproject.toml` uses the dynamic version.
- Writable application data defaults to `%LOCALAPPDATA%\SonuAI` on Windows, the macOS Application Support directory, or the XDG user data directory on Linux. `SONUAI_DATA_DIR` is an explicit override; `SONUAI_PORTABLE=1` opts into app-adjacent storage. POSIX user-data roots/config directories are restricted to mode `0700`, and keyring JSON files to `0600`.
- Startup creates the user-data and state directories before taking the per-user instance lock. Legacy config, memory, and structured data files are copied atomically, verified, and retained at source. Invalid JSON is skipped and retried later; an existing destination wins. Migration tests cover retry and recovery when a destination disappears.
- Windows keyring persistence uses DPAPI for named secret fields. Gemini and provider API-key stores, Telegram settings, OAuth tokens, mobile pair tokens, and dead-drop secrets use the keyring for reads/writes; the direct plaintext fallbacks in provider, camera-setting, and Telegram config readers were removed. Undecryptable DPAPI values fail closed, and provider saves preflight the existing protected file so unrelated setting changes cannot overwrite credentials. The UI no longer falls back to plaintext if secure key saving fails. Non-Windows development mode remains unencrypted; private POSIX storage permissions apply there.
- Mobile explicit photo/screen captures are routed under the per-user `vision/captures` directory; the rolling latest-frame file is in a per-user cache directory.
- The NSIS MUI2 per-user installer (`sonu_installer.nsi`) has a generated shared-version include, creates `Uninstall.exe`, and configures the SonuAI icon for both setup (`MUI_ICON`) and uninstaller (`MUI_UNICON`); the Windows installed-app entry and Start Menu uninstaller shortcut point to the branded uninstaller. User data remains outside the install directory and is preserved by uninstall. The Windows Actions workflow built the onedir app and installer on `windows-latest`; its silent install/uninstall smoke test confirmed `Uninstall.exe`, the branded display-icon registration, and removal of the installed-app registry entry. The workflow uploads the setup EXE as an artifact. Interactive Windows upgrade/launch acceptance still requires a standard-user Windows test account.

## Validation performed

- Focused Gemini-key, secret-storage, mobile-pairing, storage/migration, version-consistency, provider-router, and v1.6.1 project-upgrade tests: **57 passed, 1 skipped**. Coverage includes provider-store encryption wiring, no-plaintext-fallback/decryption-failure behavior, shared brain/vision/memory/mobile package versions, and the NSIS header bitmap assertion.
- Selected vision history, pipeline, recorder, face-profile, and model tests: **17 passed** (temporary test dependencies were installed under `/tmp`, not into the repository).
- `python -m compileall -q .`: passed; `pyproject.toml` parses with the standard TOML parser.
- `git diff --check` and a trailing-whitespace scan across tracked and untracked text files: clean.
- `version.nsh` generated for `2.7.6` / `20706`; it is generated and ignored.

The full suite has not been validated. A focused legacy regression collection is blocked by missing `aiohttp`; importing the desktop entry point is blocked by missing system `tkinter`. This Linux environment has no `makensis`, Gradle, or PyInstaller. Windows Actions run `49848410616` successfully built the V2.7.6 installer, smoke-tested a silent install/uninstall, verified the PE output, and uploaded the installer artifact. No Android APK was rebuilt. Camera, microphone, GPU, real provider/API, Android device, interactive upgrade, and launch acceptance remain unrun.

## Still incomplete or awaiting decisions

- The existing `.Sonu_AI` lifelong-memory vault and the new per-user application-data root remain separate. Do not migrate, merge, or delete vault data until its canonical location and copy/backup policy are approved.
- The supplied 3D architecture does not define the C4–C8 components or provide an implementable mapping for them. Existing `agent/`, `vision/`, `memory/`, and `core/mobile/` packages now expose the shared V2.7.6 version, but no speculative architecture modules or duplicate orchestration layer have been invented or enabled.
- Camera, screen, microphone, wake-word, notification, and cloud-caption permission/default behavior is unresolved. No new always-on capture, fallback, or cloud-caption behavior is claimed as implemented.
- The architecture calls the studio “12-action” while listing 14 image and 17 video actions. The canonical action inventory and release scope are unresolved.
- Memory retention/compression and uninstall data deletion are unresolved. Current installer draft preserves data; this is not a user-approved retention policy.
- Full dependency-backed regression, security, packaging, and real-device acceptance remain to be completed.

## Required choices before completing gated work

1. Set the default/consent policy separately for camera, screen capture, microphone, wake word, notifications, and cloud captions.
2. Choose the canonical lifelong-memory vault location and whether migration is copy-only with a retained backup.
3. Choose retention and uninstall behavior (including whether uninstall offers an explicit data-delete option).
4. Confirm the C1–C9 mapping/release scope and reconcile the 12/14/17 studio action counts.
