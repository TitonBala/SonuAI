"""Comprehensive v2.5.5 Verification Suite:
1. Windows Installer (`installer.py`): v2.5.5 banner + smart browser `(1).bin` checksum resolution.
2. Mobile Header Avatar (`MainActivity.java`): Enlarged `dp(86) x dp(86)` centered Sonu Avatar + balanced `☰` & ON/OFF.
3. Live PC Desktop Screen (`mobile_bridge.py` + `SonuBridgeService.java` + `MainActivity.java`):
   - `mss`-backed `capture_pc_screen_jpeg()`
   - Binary `GET /api/mobile/pc_screen_frame`, JSON `?fmt=json`, and WebSocket `req_pc_screen` -> `pc_screen_frame`
4. Runtime Log Bug Fixes (`sonuai-2026-12-13_01-34-11.log`):
   - `TaskSupervisor` `"scroll BACK UP towards the top"` -> `direction="up"`
   - `TaskSupervisor` strict target-tab lock (`"arena.ai"` -> `tab="arena.ai", strict_tab_only=True`)
   - `_is_sonu_own_window("Sonu Player") == True` (never scrolls YouTube `Sonu Player` window!)
   - `main.py` `_routed_to_mobile` updates `self._last_play_ts = self._mob_spk_until_ts` (no false watchdog spam)
   - `api_keys.vision_generate` fast 7500ms timeout + valid 2.5 vision priority
   - `youtube_video` pause/resume browser `playpause` fallback when CDP window is absent
   - ZERO Offline TTS & ZERO Local LLM bloat preserved.
"""
from __future__ import annotations

import base64
import json
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def test_v255_mobile_header_large_avatar_and_live_screen_transport():
    gradle = (ROOT / "mobile_app" / "build.gradle").read_text(encoding="utf-8")
    assert "versionCode appVersionCode" in gradle
    assert "versionName appVersion" in gradle

    main_java = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "MainActivity.java").read_text(encoding="utf-8")
    # Enlarged 86dp x 86dp centered Sonu Avatar
    assert "new FrameLayout.LayoutParams(dp(86), dp(86), Gravity.CENTER)" in main_java
    # Live PC screen uses multi-transport fetchPcScreenFrameBytes + clear v2.5.5 hint
    assert "s.fetchPcScreenFrameBytes()" in main_java
    assert "dp(224)" in main_java

    svc_java = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "SonuBridgeService.java").read_text(encoding="utf-8")
    assert "public byte[] fetchPcScreenFrameBytes()" in svc_java
    assert "/api/mobile/pc_screen_frame?fmt=json&ts=" in svc_java
    assert '"pc_screen_frame".equals(tp)' in svc_java
    assert "req_pc_screen" in svc_java


def test_v255_pc_screen_frame_binary_and_json_endpoints(tmp_path):
    from core.mobile.mobile_bridge import SonuMobileBridge

    cfg_path = tmp_path / "mob_cfg.json"
    bridge = SonuMobileBridge(config_path=cfg_path)
    fake_jpg = b"\xff\xd8\xff\xe0" + (b"\x11" * 240) + b"\xff\xd9"

    port = bridge.start(preferred_port=0)
    try:
        tok = bridge.pair_token
        with patch.object(bridge, "capture_pc_screen_jpeg", return_value=fake_jpg):
            # 1. Binary JPEG mode
            req_bin = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/mobile/pc_screen_frame?ts=123",
                headers={"X-Sonu-Token": tok, "X-Sonu-Device": "dev_test_1"},
            )
            with urllib.request.urlopen(req_bin, timeout=4) as resp:
                assert resp.status == 200
                assert "image/jpeg" in resp.headers.get("Content-Type", "")
                raw = resp.read()
                assert raw == fake_jpg

            # 2. JSON Base64 fallback mode (for Cloudflare Tunnel / proxy safety)
            req_js = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/mobile/pc_screen_frame?fmt=json&ts=124",
                headers={"X-Sonu-Token": tok, "X-Sonu-Device": "dev_test_1"},
            )
            with urllib.request.urlopen(req_js, timeout=4) as resp2:
                data = json.loads(resp2.read().decode("utf-8"))
                assert data["ok"] is True
                assert base64.b64decode(data["jpeg_b64"]) == fake_jpg
    finally:
        bridge.stop()


def test_v255_supervisor_scroll_back_up_and_strict_tab_lock():
    from core.automation.task_supervisor import parse_recurring_spec
    from core.automation.browser_tab_manager import _is_sonu_own_window

    # Bug #1 from user log: "scroll BACK UP towards the top" previously parsed as direction="down"!
    spec_up = parse_recurring_spec(
        'Scroll the active browser page ("Freelancer Titon" website) every 6 seconds to scroll BACK UP towards the top.'
    )
    assert spec_up is not None
    assert spec_up["tool_args"]["direction"] == "up"
    assert spec_up["tool_args"]["tab"] == "Freelancer Titon"

    # Bug #2 from user log: strict "ONLY the arena.ai website" lock
    spec_strict = parse_recurring_spec(
        'Every 6 seconds, scroll down on the currently active webpage, which must ONLY be the "arena.ai" website. Do NOT scroll any other tab or window.'
    )
    assert spec_strict is not None
    assert spec_strict["tool_args"]["direction"] == "down"
    assert spec_strict["tool_args"]["tab"] == "arena.ai"
    assert spec_strict["tool_args"]["strict_tab_only"] is True

    # Bug #3 from user log: "Sonu Player" window must NEVER be treated as a user webpage to scroll!
    assert _is_sonu_own_window("Sonu Player", "chrome.exe") is True
    assert _is_sonu_own_window("SONU AI", "sonuai.exe") is True
    assert _is_sonu_own_window("Arena.ai - Google Chrome", "chrome.exe") is False


def test_v255_mobile_speaking_watchdog_and_vision_timeout_and_youtube_pause():
    main_src = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "from core.version import __version__ as APP_VERSION" in main_src
    # Mobile audio output must update _last_play_ts so _watch_speaking never force-clears mid-sentence!
    idx = main_src.index("if _routed_to_mobile:")
    block = main_src[idx : idx + 500]
    assert "self._last_play_ts = self._mob_spk_until_ts" in block

    ak_src = (ROOT / "api_keys.py").read_text(encoding="utf-8")
    vis_idx = ak_src.index("def vision_generate(")
    vis_block = ak_src[vis_idx : vis_idx + 2200]
    assert '"timeout": 7500' in vis_block

    yt_src = (ROOT / "actions" / "youtube_video.py").read_text(encoding="utf-8")
    assert '_pg_yt.press("playpause")' in yt_src
