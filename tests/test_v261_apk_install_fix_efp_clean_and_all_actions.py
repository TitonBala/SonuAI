"""Source-level Android regression checks for the v2.6.1-era mobile fixes.

The optional compiled-APK signature/archive/DEX checks live in
``tests/test_android_release_artifact.py`` and skip when no built APK is supplied.
Source checks do not claim signing-certificate identity or device installation
acceptance. The release APK must not be committed with signing credentials.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_v261_android_manifest_play_protect_permissions_and_resources():
    manifest = (ROOT / "mobile_app" / "AndroidManifest.xml").read_text(encoding="utf-8")
    for forbidden in (
        "BIND_ACCESSIBILITY_SERVICE",
        "SYSTEM_ALERT_WINDOW",
        "QUERY_ALL_PACKAGES",
        "READ_PHONE_STATE",
        "REQUEST_INSTALL_PACKAGES",
        "READ_SMS",
        "RECEIVE_SMS",
    ):
        assert forbidden not in manifest, f"EFP-blocked permission {forbidden} present in AndroidManifest.xml!"

    assert not (ROOT / "mobile_app" / "res" / "xml" / "sonu_accessibility_service.xml").exists()
    java_sources = list((ROOT / "mobile_app" / "src").rglob("*.java"))
    assert java_sources, "Android Java sources should exist for source-level security checks"
    for source in java_sources:
        java_text = source.read_text(encoding="utf-8")
        assert not re.search(r"(?<![\w$])AccessibilityService\b", java_text), source
        assert not re.search(
            r"(?m)^\s*import\s+android\.accessibilityservice\.\*\s*;", java_text
        ), source


def test_v261_all_remote_commands_wired_in_sonu_bridge_service():
    svc_java = (
        ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "SonuBridgeService.java"
    ).read_text(encoding="utf-8")

    for required_cmd in (
        '"open_app".equals(action)',
        '"search_in_app".equals(action)',
        '"send_message".equals(action)',
        '"compose_email".equals(action)',
        '"navigate_maps".equals(action)',
        '"set_alarm".equals(action)',
        '"set_timer".equals(action)',
        '"add_calendar_event".equals(action)',
        '"media_control".equals(action)',
        '"take_photo".equals(action)',
        '"start_video_record".equals(action)',
        '"stop_video_record".equals(action)',
        '"sync_apps".equals(action)',
    ):
        assert required_cmd in svc_java, f"Missing command handler in executeRemoteCommand: {required_cmd}"

    assert 'HandlerThread("SonuVideoRec")' in svc_java
    assert "activeVideoPfd" in svc_java
    assert "MODE_BACKGROUND_ACTIVITY_START_ALLOWED" in svc_java
    assert "TelephonyManager" not in svc_java


def test_v276_capabilities_report_shared_version():
    from core.mobile.mobile_bridge import SonuMobileBridge
    from core.version import VERSION_CODE, __version__
    import main as sonu_main

    assert sonu_main.APP_VERSION == __version__ == "2.7.10"
    b = SonuMobileBridge()
    caps = b.get_sonulink_capabilities()
    assert caps["desktop_version"] == __version__
    assert caps["apk_version_code"] == VERSION_CODE
    assert caps["apk_version_name"] == __version__
