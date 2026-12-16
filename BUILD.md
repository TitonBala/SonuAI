# SonuAI 2.7.6 — Windows build and packaging

`core/version.py` is the shared version source for the desktop app, the agent,
vision, memory, and mobile bridge packages. Windows executables must be built
on Windows; PyInstaller does not cross-compile Windows binaries from Linux.

## Build the onedir application

Requirements: Windows 10/11, Python 3.11 or newer, and internet access for
Python, Playwright, and model/runtime dependencies.

```bat
build_exe.cmd
```

This creates `.venv`, installs `requirements.txt`, installs Playwright Chromium,
and builds `dist\SonuAI\SonuAI.exe` with `sonu_ai.spec`. It does not copy API
keys or user configuration into the application folder. Enter credentials via
the first-run wizard or SonuAI Settings.

Writable state defaults to `%LOCALAPPDATA%\SonuAI`. `SONUAI_DATA_DIR` explicitly
overrides that location; `SONUAI_PORTABLE=1` opts into an app-adjacent
`user_data` directory and should only be used when it is writable.

## Build the NSIS MUI2 installer

Install NSIS 3.x with the Modern UI 2 headers, build the onedir app above, then
run:

```bat
build_installer.cmd
```

The script generates `version.nsh` from `core/version.py` and invokes `makensis`
on `sonu_installer.nsi`. The installer uses `assets\sonuai.ico` for its setup
icon. NSIS MUI2's `MUI_UNICON` embeds that same SonuAI icon in the generated
`Uninstall.exe`; the uninstaller shortcut and Windows installed-app entry use
that branded executable as their icon. The package includes a working
uninstall program and installs per-user without elevation. User data remains
outside the install directory and is not removed by the uninstaller.

The output is `installer\SonuAI-Setup-2.7.6.exe`. The GitHub Actions workflow
`.github/workflows/windows-installer.yml` builds the onedir app and installer on
a Windows runner for pull requests, verifies the EXE, smoke-tests install and
uninstall, and uploads it as the
`SonuAI-V2.7.6-Windows-Installer` artifact (retained for 14 days). You can also
start it manually from the repository's Actions tab. The Linux development
container cannot compile or interactively test Windows installation and
uninstallation.

## Android companion

The APK is supplied separately and is not rebuilt by the Windows installer
workflow. If an APK is already available, keep it out of Git; this workflow does
not bundle or rebuild it. Android builds use Android Gradle Plugin 8.5.2 and
Android SDK 34 from `mobile_app/`; version name/code derive from
`core/version.py`. Release signing material must be supplied outside Git using
the `SONUAI_RELEASE_*` environment variables documented in
`mobile_app/build.gradle`.

## Validation and release notes

- Use a Windows standard-user account to verify install, upgrade, launch,
  permissions, uninstaller branding, uninstall, and data preservation.
- The installer is unsigned unless a signing certificate is provided outside
  the repository.
- License: MIT (`LICENSE`).
