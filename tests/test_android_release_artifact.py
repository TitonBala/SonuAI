"""Optional binary-level acceptance for a bundled Android release APK.

Source-level Android checks run in the regular suite. This test is deliberately
kept separate because the release APK is built outside this source checkout and
release-signing credentials must never be committed to the repository.
"""
from __future__ import annotations

import zipfile

import pytest


def test_bundled_companion_apk_is_signed_and_structurally_complete():
    from core.mobile.mobile_bridge import find_bundled_companion_apk

    apk_path = find_bundled_companion_apk()
    if apk_path is None:
        pytest.skip(
            "No built SonuMobile companion APK is bundled; run the Android build and supply its release artifact."
        )

    raw_apk = apk_path.read_bytes()
    assert 1_000_000 <= len(raw_apk) <= 100_000_000
    # Android APK Signature Scheme v2+ signing-block magic, plus the v1 JAR
    # signature files emitted by the app's release signing configuration.
    assert b"APK Sig Block 42" in raw_apk
    with zipfile.ZipFile(apk_path, "r") as archive:
        names = set(archive.namelist())
        assert "AndroidManifest.xml" in names
        assert "resources.arsc" in names
        dex_files = [name for name in names if name.endswith(".dex")]
        assert dex_files
        assert any(name.startswith("META-INF/") and name.endswith(".RSA") for name in names)
        assert any(name.startswith("META-INF/") and name.endswith(".SF") for name in names)
        assert not any("sonu_accessibility_service" in name for name in names)
        for dex_name in dex_files:
            assert b"Landroid/accessibilityservice/AccessibilityService;" not in archive.read(dex_name)
