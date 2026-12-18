"""Comprehensive v2.5.7 Android Companion Verification Suite:
1. Clean Fresh v2.5.5 UI Preserved (ZERO `quickTopPills` duplicate sidebar bar, zero tab clutter).
2. Header Side Buttons Pushed Far-Left (`Gravity.START`) & Far-Right (`Gravity.END`) with `dp(6)` outer padding around `86dp` center Sonu Avatar.
3. Compact Mini Top-Left Live Screen ON/OFF Button (`9.5f`, `"⚪ OFF"` / `"🟢 ON"`, strict default `pcLiveScreenEnabled = false`).
4. Deep Sound Anti-Drop Overhaul (`WIFI_MODE_FULL_LOW_LATENCY`, `PARTIAL_WAKE_LOCK`, `AudioFocusRequest`, `USAGE_MEDIA` + `MODE_NORMAL` on `phone_speaker`, `speakerPlayoutUntilMs` + `computePcm16Rms` Speakerphone Echo-Shield, `96000` 2.0s `AudioTrack`, `2048` jitter queue, `getUnderrunCount()` recovery).
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_v257_clean_fresh_v255_ui_mini_live_toggle_and_far_edge_header():
    gradle = (ROOT / "mobile_app" / "build.gradle").read_text(encoding="utf-8")
    assert "versionCode appVersionCode" in gradle
    assert "versionName appVersion" in gradle

    main_java = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "MainActivity.java").read_text(encoding="utf-8")

    # 1. Zero duplicate top navigation pills duplicating the sidebar
    assert "quickTopPills" not in main_java
    assert "showCreateCustomShortcutDialog" not in main_java

    # 2. Stylish dark-rose header buttons pushed far-left & far-right around 86dp centered avatar
    assert "Gravity.START | Gravity.CENTER_VERTICAL" in main_java
    assert "Gravity.END | Gravity.CENTER_VERTICAL" in main_java
    assert "new FrameLayout.LayoutParams(dp(86), dp(86), Gravity.CENTER)" in main_java

    # 3. Right-side Live Screen ON/OFF Button (strictly default OFF) + Zoom In/Out
    assert "private volatile boolean pcLiveScreenEnabled = false;" in main_java
    assert "tglLp.gravity = Gravity.END | Gravity.CENTER_VERTICAL;" in main_java
    assert 'pcLiveScreenEnabled ? "🟢 LIVE ON" : "⚪ LIVE OFF"' in main_java


def test_v257_deep_sound_anti_drop_engine():
    svc_java = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "SonuBridgeService.java").read_text(encoding="utf-8")

    # 1. Low-latency Wi-Fi lock + CPU WakeLock + AudioFocus
    assert "WifiManager.WIFI_MODE_FULL_LOW_LATENCY" in svc_java
    assert "PowerManager.PARTIAL_WAKE_LOCK" in svc_java
    assert "AudioFocusRequest" in svc_java

    # 2. Phone loudspeaker uses MODE_NORMAL + USAGE_MEDIA (never VoIP NLP fan-chopping)
    assert "AudioAttributes.USAGE_MEDIA" in svc_java
    assert "buildSpeakerAudioTrack(" in svc_java
    assert "Math.max(minBuf * 6, 96000)" in svc_java
    assert "new LinkedBlockingQueue<>(2048)" in svc_java

    # 3. Speakerphone Acoustic Echo-Shield prevents false PC `clear_speaker` self-cutout
    assert "speakerPlayoutUntilMs" in svc_java
    assert "computePcm16Rms(" in svc_java
    assert "track.getUnderrunCount()" in svc_java

    # 4. Removed false 210ms gap congestion detector that dropped mic chunks
    assert "gap > 210L" not in svc_java
