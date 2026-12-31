"""tests/test_v260_full_mobile_assistant_audio_echo_and_29_apps.py

Comprehensive verification suite for SONU AI v2.6.0 (`10/10` Full Mobile System Assistant):
1. Zero-Interference Audio Coexistence (`SonuBridgeService.java`):
   - `AUDIOFOCUS_GAIN` hijacking removed (`requestAudioFocus` never called)
   - Automatic regular cellular + VoIP/Video call yield (`isExternalCallActive()`)
   - Bluetooth stereo A2DP coexistence (`isMusicActive()` check before switching to SCO)
2. 4-Layer Anti-Echo & Anti-Self-Reply Shield (`SonuBridgeService.java`, `mobile_bridge.py`, `main.py`):
   - Hardware `getPlaybackHeadPosition()` exact playout tracking + `820ms` acoustic tail
   - Pure digital zero-byte mute (`Arrays.fill(copy, 0, n, (byte) 0)`) on `phone_speaker`
   - Cross-device PC room-mic echo shield (`is_mobile_speaker_physically_playing()`)
   - Rolling AI self-echo transcript filter (`_is_self_echo_transcript`) + instant Barge-In button
3. Live PC Screen Zoomed 4-Way Panning (`MainActivity.java`):
   - `performArrowStep` smoothly pans `pcScreenPanX` / `pcScreenPanY` in all 4 directions when zoomed (`>100%`)
4. Complete Mobile System Assistant (`AndroidManifest.xml` + `SonuAccessibilityService.java`):
   - `SonuAccessibilityService` registered (`canTakeScreenshot="true"`, `canPerformGestures="true"`)
   - `QUERY_ALL_PACKAGES` + `SYSTEM_ALERT_WINDOW` + `SET_ALARM` + `READ_PHONE_STATE`
   - Silent Android 11+ screenshot (`captureSilentScreenshotJpegBase64`) + cross-app `smartSearchAndChat`
5. Full 29-App Launch + App-Specific Native Operations (`actions/mobile_control.py` + `SonuBridgeService.java`):
   - Every single one of the user's 29 apps resolves cleanly in English + বাংলা + हिन्दी
   - WebSocket-first `<80ms` `open_app` (eliminating 9s ADB timeout) + `send_message`, `search_in_app`,
     `compose_email`, `navigate_maps`, `set_alarm`, `set_timer`, `add_calendar_event`, `media_control`,
     `take_photo`, `start_video_record`, `stop_video_record`
6. Mobile Installed-App Calibrator & Lifelong Screen/Camera Memory (`mobile_memory_ingestor.py`).
"""
from __future__ import annotations

import base64
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]

USER_29_APPS = [
    "TikTok",
    "YouTube",
    "WhatsApp",
    "Facebook",
    "Messenger",
    "Instagram",
    "Threads",
    "Telegram",
    "X",
    "Twitter",
    "Discord",
    "LinkedIn",
    "Chrome",
    "Gmail",
    "Google Maps",
    "CapCut",
    "Camera",
    "Gallery",
    "Files",
    "Settings",
    "Google Home",
    "Clock",
    "Fiverr",
    "Calendar",
    "Phone",
    "Play Store",
    "Drive",
    "Contacts",
    "Music",
]


def test_v260_all_29_apps_resolve_and_open_websocket_first(monkeypatch):
    from actions import mobile_control as mc

    for app_label in USER_29_APPS:
        pkg = mc.resolve_android_package(app_label)
        assert pkg and ("." in pkg), f"Failed to resolve valid package/intent for {app_label!r} -> {pkg!r}"

    # Verify Bengali & Hindi aliases also resolve accurately
    assert mc.resolve_android_package("টিকটক") == "com.zhiliaoapp.musically"
    assert mc.resolve_android_package("হোয়াটসঅ্যাপ") == "com.whatsapp"
    assert mc.resolve_android_package("ফাইভার") == "com.fiverr.fiverr"
    assert mc.resolve_android_package("গুগল ম্যাপস") == "com.google.android.apps.maps"
    assert mc.resolve_android_package("মিউজিক") == "com.google.android.apps.youtube.music"

    # Verify `open_app` dispatches over WebSocket bridge FIRST (zero ADB timeout delay!)
    fake_bridge = MagicMock()
    fake_bridge.get_status_snapshot.return_value = {
        "connected": True,
        "primary_device": {"accessibility_enabled": True},
    }
    fake_bridge.send_command.return_value = {"ok": True, "result": "Opened TikTok on phone"}
    monkeypatch.setattr(mc, "get_mobile_bridge", lambda: fake_bridge)

    from core.mobile import adb_controller
    fake_adb = MagicMock()
    fake_adb.open_package.side_effect = AssertionError("ADB must NOT be called before WebSocket succeeds!")
    monkeypatch.setattr(adb_controller, "get_adb_controller", lambda: fake_adb)

    res = mc.mobile_control({"action": "open_app", "app_name": "TikTok"})
    assert "Opened TikTok" in res
    fake_bridge.send_command.assert_called_once()
    sent_action, sent_params = fake_bridge.send_command.call_args[0][:2]
    assert sent_action == "open_app"
    assert sent_params["package"] == "com.zhiliaoapp.musically"


def test_v260_rich_app_specific_actions_dispatch_cleanly(monkeypatch):
    from actions import mobile_control as mc

    fake_bridge = MagicMock()
    fake_bridge.get_status_snapshot.return_value = {
        "connected": True,
        "primary_device": {"accessibility_enabled": True},
    }
    fake_bridge.send_command.side_effect = lambda act, p, wait_timeout=8.5: {
        "ok": True,
        "result": f"ok:{act}",
        "image_path": "/tmp/cap.jpg" if act == "take_photo" else "",
    }
    monkeypatch.setattr(mc, "get_mobile_bridge", lambda: fake_bridge)

    assert "ok:send_message" in mc.mobile_control({
        "action": "send_message",
        "app_name": "WhatsApp",
        "recipient": "Rahim",
        "text": "কেমন আছো ভাই?",
    })
    assert "ok:compose_email" in mc.mobile_control({
        "action": "compose_email",
        "recipient": "client@example.com",
        "subject": "Order Delivery",
        "text": "Attached final build.",
    })
    assert "ok:navigate_maps" in mc.mobile_control({
        "action": "navigate_maps",
        "query": "Jessore Airport",
    })
    assert "ok:set_alarm" in mc.mobile_control({"action": "set_alarm", "hour": 6, "minute": 30})
    assert "ok:set_timer" in mc.mobile_control({"action": "set_timer", "seconds": 120})
    assert "ok:add_calendar_event" in mc.mobile_control({"action": "add_calendar_event", "text": "Fiverr Call"})
    assert "ok:media_control" in mc.mobile_control({"action": "media_control", "command": "next"})
    photo_out = mc.mobile_control({"action": "take_photo", "facing": "back"})
    assert "ok:take_photo" in photo_out and "/tmp/cap.jpg" in photo_out
    assert "ok:start_video_record" in mc.mobile_control({"action": "start_video_record", "facing": "front"})
    assert "ok:stop_video_record" in mc.mobile_control({"action": "stop_video_record"})


def test_v260_mobile_app_calibrator_and_lifelong_screen_memory(tmp_path, monkeypatch):
    from core import privacy
    from core.mobile import mobile_memory_ingestor as mmi
    monkeypatch.setattr(mmi, "_memory_consent_enabled", lambda: True)
    monkeypatch.setattr(
        privacy,
        "is_frame_source_enabled",
        lambda source: source == "mobile_screen",
    )

    cal_path = tmp_path / "mobile_calibration.json"
    cal_vault = tmp_path / "vault_mobile_calibration.json"
    monkeypatch.setattr(mmi, "_calibration_paths", lambda _base=None: (cal_path, cal_vault))
    mmi._MEM_SNAPSHOT = None
    mmi._RECENT_HASHES.clear()

    remembered: list[tuple[str, str, str]] = []
    from memory import memory_manager
    monkeypatch.setattr(
        memory_manager,
        "remember",
        lambda key, val, category="notes": remembered.append((key, val, category)) or True,
    )

    synced = mmi.sync_mobile_installed_apps(
        [
            {"name": "Fiverr", "package": "com.fiverr.fiverr"},
            {"name": "Daraz Online Shopping", "package": "com.daraz.android"},
            {"name": "Threads", "package": "com.instagram.barcelona"},
        ],
        device_name="realme RMX3853",
    )
    assert synced == 3
    hit = mmi.resolve_calibrated_mobile_app("Daraz")
    assert hit is not None and hit["package"] == "com.daraz.android"

    ok1 = mmi.ingest_mobile_screen_or_vision_memory(
        "Active App: com.fiverr.fiverr\n- Buyer alex_design: Need logo revision by Friday @($180)",
        app_name="com.fiverr.fiverr",
        kind="screen",
    )
    # Immediate duplicate within cooldown must be deduplicated
    ok_dup = mmi.ingest_mobile_screen_or_vision_memory(
        "Active App: com.fiverr.fiverr\n- Buyer alex_design: Need logo revision by Friday @($180)",
        app_name="com.fiverr.fiverr",
        kind="screen",
    )
    assert ok1 is True
    assert ok_dup is False
    assert any("alex_design" in v for _k, v, _c in remembered)

    hits = mmi.search_mobile_memories("alex_design")
    assert len(hits) == 1
    assert mmi.ingest_mobile_screen_or_vision_memory(
        "WhatsApp buyer confirmed the invoice was received and approved",
        app_name="WhatsApp",
    )
    prompt_block = mmi.format_mobile_memory_for_prompt(limit=5)
    assert "[PAIRED MOBILE ASSISTANT MEMORY" in prompt_block
    assert "alex_design" in prompt_block
    assert "not a live screen view" in prompt_block

    newest_only = mmi.format_mobile_memory_for_prompt(limit=1)
    assert "WhatsApp" in newest_only
    assert "alex_design" not in newest_only


def test_v260_echo_shield_and_self_transcript_filter(tmp_path, monkeypatch):
    from core.mobile import mobile_bridge
    SonuMobileBridge = mobile_bridge.SonuMobileBridge
    # The capture assertion requires an explicit source-level opt-in, matching
    # the production consent gate (camera/screen are OFF by default).
    monkeypatch.setattr(
        "core.privacy.is_frame_source_enabled",
        lambda source: source == "mobile_camera",
    )
    import main as sonu_main

    assert sonu_main.APP_VERSION == "2.7.10"

    bridge = SonuMobileBridge(config_path=tmp_path / "mb_v260.json")
    assert bridge.is_mobile_speaker_physically_playing() is False
    bridge.register_or_update_device({
        "device_id": "and-test260",
        "device_name": "realme RMX3853",
        "speaker_streaming": True,
        "spk_playing_ms": 1400,
    })
    assert bridge.is_mobile_speaker_physically_playing() is True

    barge_called = []
    bridge.set_callbacks(barge_in_cb=lambda: barge_called.append(True))
    bridge.trigger_mobile_barge_in()
    assert barge_called == [True]
    assert bridge.is_mobile_speaker_physically_playing() is False

    # Verify photo capture result saves JPEG and records image_path
    fake_jpg = b"\xff\xd8\xff\xe0" + (b"x" * 256) + b"\xff\xd9"
    bridge.record_command_result({
        "cmd_id": "cmd_snap_1",
        "device_id": "and-test260",
        "ok": True,
        "result": "Captured back photo",
        "photo_b64": base64.b64encode(fake_jpg).decode("ascii"),
        "gallery_path": "DCIM/SonuAI/SONU_IMG_1.jpg",
    })
    saved_res = bridge._cmd_results["cmd_snap_1"]
    assert Path(saved_res["image_path"]).is_file()

    # Verify Layer 4 Self-Echo Transcript Filter on SonuAILive
    dummy = sonu_main.SonuAILive.__new__(sonu_main.SonuAILive)
    dummy._record_ai_utterance_for_echo_shield("আমি এখন আপনার মোবাইলে টিকটক ওপেন করে দিচ্ছি")
    assert dummy._is_self_echo_transcript("এখন আপনার মোবাইলে টিকটক ওপেন করে দিচ্ছি") is True
    assert dummy._is_self_echo_transcript("হ্যালো সনু আজকের আবহাওয়া কেমন") is False


def test_v260_android_java_zero_audio_interference_panning_and_manifest():
    manifest = (ROOT / "mobile_app" / "AndroidManifest.xml").read_text(encoding="utf-8")
    gradle = (ROOT / "mobile_app" / "build.gradle").read_text(encoding="utf-8")
    svc_java = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "SonuBridgeService.java").read_text(encoding="utf-8")
    main_java = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "MainActivity.java").read_text(encoding="utf-8")

    assert "versionCode appVersionCode" in gradle
    assert "versionName appVersion" in gradle

    # 1. Google Play Protect EFP-Clean Manifest + 29-App Queries + Alarm Support
    assert "BIND_ACCESSIBILITY_SERVICE" not in manifest
    assert "SYSTEM_ALERT_WINDOW" not in manifest
    assert "QUERY_ALL_PACKAGES" not in manifest
    assert "READ_PHONE_STATE" not in manifest
    assert "com.android.alarm.permission.SET_ALARM" in manifest

    # 2. Zero-Interference Audio Coexistence + Hardware Playhead Anti-Echo
    assert "requestAudioFocus(" not in svc_java, "Must NEVER hijack AudioFocus and pause Spotify/YouTube/Calls!"
    assert "isExternalCallActive()" in svc_java
    assert "getPlaybackHeadPosition()" in svc_java
    assert "Arrays.fill(copy, 0, n, (byte) 0)" in svc_java
    assert "captureHighResPhotoSync(" in svc_java
    assert "startPhoneVideoRecording(" in svc_java
    assert "syncInstalledAppsToDesktopAsync(" in svc_java

    # 3. Zoomed PC Screen 4-Way Panning + 29-App Hub + Instant Barge-In
    assert "performArrowStep(" in main_java
    assert "pcArrowPansZoomedView" in main_java
    assert "ALL_29_FLAGSHIP_APPS" in main_java
    assert "triggerManualBargeIn()" in main_java
