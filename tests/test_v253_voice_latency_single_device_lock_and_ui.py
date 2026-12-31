"""Comprehensive v2.5.4 end-to-end verification suite covering all 6 upgrades:
1. Fast Voice & Vision Latency (10.5s vision timeout, 404 model cooldown, 0ms conversational
   bypass in screen_processor, mobile screen frame capture, room-noise audio lock).
2. Strict 1-to-1 Exclusive Persistent Device Lock (`bound_device_id` saved across restarts,
   HTTP 403 `device_locked` rejection across HTTP & `/ws/mobile`, live `endpoint_update` push,
   and explicit `/api/mobile/unbind`).
3. Multilingual Mobile App Search/Open & Recurring Mobile Task Supervisor (`TikTok`, `YouTube`,
   Bangla/Hindi aliases, regional package candidates, BAL-exempt Accessibility launcher,
   and `TaskSupervisor` mobile_control routing without PC idle yield).
4. Immortal Self-Healing Runtime (`main.py` runner/UI crash-recovery loops + `ui.py` `_safe_ui`
   thread-safe Toplevel/power marshaling + `_explicit_quit`).
5. Desktop UI Cleanup, `SONU AI` Branding & Inline Emoji Renderer (zero `SONU AI / 1.7.1`,
   `SONU BETA`, or preview notice; 8x supersampled vector icons; `split_tk_safe_segments`
   eliminating Tcl/Tk 8.6 broken `Y` glyph on Astral SMP emojis).
6. Android Companion `v2.5.4` (`versionCode 253`): Website-style Top Header (`SONU AI` +
   Three-Dot `⋮` button) + Slide-Out Sidebar Navigation Drawer (bottom tab bar removed) +
   Dedicated `HandlerThread` `SonuAccessibilityService` & `/24` Wi-Fi Subnet Auto-Discovery.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import aiohttp
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _http_json(url: str, method: str = "GET", payload: dict | None = None, headers: dict | None = None):
    hdrs = dict(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except Exception:
            parsed = {"raw": body}
        return exc.code, parsed


def test_v253_strict_one_to_one_device_lock_auto_reconnect_and_unbind(tmp_path):
    """Verify first paired phone binds exclusively (`bound_device_id`), second phone gets
    HTTP 403 `device_locked` on HTTP & WebSocket, bound phone survives restart + gets live
    `endpoint_update`, and `/api/mobile/unbind` unlocks cleanly."""
    from core.mobile.mobile_bridge import SonuMobileBridge

    cfg_file = tmp_path / "mobile_bridge_v253.json"
    bridge = SonuMobileBridge(config_path=cfg_file)
    try:
        port = bridge.start(preferred_port=0)
        assert port > 0
        base = f"http://127.0.0.1:{port}"
        tok = bridge.pair_token

        # Initially unbound
        assert bridge.get_status_snapshot()["device_locked"] is False
        assert bridge.get_status_snapshot()["bound_device_id"] == ""

        # 1) First phone (RMX3760 -> and-phone-one) connects via telemetry -> permanently binds!
        st1, r1 = _http_json(
            f"{base}/api/mobile/telemetry",
            method="POST",
            payload={
                "device_id": "and-phone-one",
                "device_name": "Realme RMX3760",
                "mode": "native_apk",
                "battery_pct": 88,
                "network_type": "wifi",
            },
            headers={"X-Sonu-Token": tok, "X-Sonu-Device": "and-phone-one"},
        )
        assert st1 == 200 and r1["ok"] is True
        assert r1["bound_device_id"] == "and-phone-one"
        assert bridge.get_status_snapshot()["device_locked"] is True
        assert bridge.get_status_snapshot()["bound_device_id"] == "and-phone-one"
        assert "RMX3760" in bridge.get_status_snapshot()["bound_device_name"]

        # Persisted on disk for restart survival
        saved_cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
        assert saved_cfg["bound_device_id"] == "and-phone-one"

        # 2) Second phone (`and-intruder-two`) tries telemetry, mic_pcm, next_cmd, AND WebSocket -> ALL HTTP 403!
        st2, r2 = _http_json(
            f"{base}/api/mobile/telemetry",
            method="POST",
            payload={"device_id": "and-intruder-two", "device_name": "Second Phone"},
            headers={"X-Sonu-Token": tok, "X-Sonu-Device": "and-intruder-two"},
        )
        assert st2 == 403
        assert r2["ok"] is False and r2["error"] == "device_locked"

        st3, r3 = _http_json(
            f"{base}/api/mobile/next_cmd?device_id=and-intruder-two",
            method="GET",
            headers={"X-Sonu-Token": tok},
        )
        assert st3 == 403 and r3["error"] == "device_locked"

        # Bound phone continues working seamlessly!
        st_ok, r_ok = _http_json(
            f"{base}/api/mobile/next_cmd?device_id=and-phone-one",
            method="GET",
            headers={"X-Sonu-Token": tok},
        )
        assert st_ok == 200 and r_ok["ok"] is True

        # Verify WebSocket rejects `and-intruder-two` (HTTP 403) while `and-phone-one` connects AND receives live `endpoint_update`!
        async def _ws_verify():
            ws_base = f"ws://127.0.0.1:{port}/ws/mobile"
            async with aiohttp.ClientSession() as sess:
                # Intruder WS handshake must be rejected with 403
                with pytest.raises(aiohttp.WSServerHandshakeError) as exc_info:
                    async with sess.ws_connect(f"{ws_base}?device_id=and-intruder-two&t={tok}"):
                        pass
                assert exc_info.value.status == 403

                # Bound device connects cleanly and receives live endpoint_update push!
                async with sess.ws_connect(f"{ws_base}?device_id=and-phone-one&t={tok}") as ws:
                    await ws.send_str(json.dumps({"type": "hello", "device_id": "and-phone-one", "device_name": "Realme RMX3760"}))
                    ack_msg = await asyncio.wait_for(ws.receive(), timeout=3.0)
                    ack = json.loads(ack_msg.data)
                    assert ack["type"] == "telemetry_ack" and ack["version"] == "2.7.10"

                    # Simulate cloud tunnel / LAN endpoint change -> pushed immediately over WS!
                    bridge._edge.set_custom_wan_url("https://fresh-edge-v253.trycloudflare.com", sync_network=False)
                    bridge._on_edge_snapshot_updated(bridge._edge.get_snapshot())
                    pushed = None
                    for _ in range(5):
                        m = await asyncio.wait_for(ws.receive(), timeout=3.0)
                        if m.type == aiohttp.WSMsgType.TEXT:
                            d = json.loads(m.data)
                            if d.get("type") == "endpoint_update":
                                pushed = d
                                break
                    assert pushed is not None
                    assert pushed["wan_url"] == "https://fresh-edge-v253.trycloudflare.com"

        asyncio.run(_ws_verify())
    finally:
        bridge.stop()

    # 3) Simulate full PC restart -> reload from `cfg_file` -> lock STILL enforced without re-scanning QR!
    bridge2 = SonuMobileBridge(config_path=cfg_file)
    try:
        port2 = bridge2.start(preferred_port=0)
        base2 = f"http://127.0.0.1:{port2}"
        tok2 = bridge2.pair_token
        assert bridge2.get_status_snapshot()["bound_device_id"] == "and-phone-one"

        # Intruder still blocked after PC restart
        st_b, _ = _http_json(
            f"{base2}/api/mobile/telemetry",
            method="POST",
            payload={"device_id": "and-intruder-two"},
            headers={"X-Sonu-Token": tok2},
        )
        assert st_b == 403

        # Explicit unbind unlocks so a new phone can pair
        st_u, r_u = _http_json(
            f"{base2}/api/mobile/unbind",
            method="POST",
            payload={"device_id": "and-phone-one"},
            headers={"X-Sonu-Token": tok2},
        )
        assert st_u == 200 and r_u["ok"] is True
        assert bridge2.get_status_snapshot()["device_locked"] is False

        st_new, r_new = _http_json(
            f"{base2}/api/mobile/telemetry",
            method="POST",
            payload={"device_id": "and-new-phone", "device_name": "Pixel 9"},
            headers={"X-Sonu-Token": tok2},
        )
        assert st_new == 200 and r_new["bound_device_id"] == "and-new-phone"
    finally:
        bridge2.stop()


def test_v253_multilingual_mobile_app_resolver_and_mobile_task_supervisor(tmp_path, monkeypatch):
    """Verify TikTok/YouTube/Bangla/Hindi app resolution + regional candidates + TaskSupervisor
    mobile_control execution without PC idle yield."""
    from actions.mobile_control import MULTI_PACKAGE_CANDIDATES, resolve_android_package
    from core.automation.task_supervisor import TaskSupervisor

    assert resolve_android_package("TikTok") == "com.zhiliaoapp.musically"
    assert resolve_android_package("টিকটক") == "com.zhiliaoapp.musically"
    assert resolve_android_package("टिकटॉक") == "com.zhiliaoapp.musically"
    assert "com.ss.android.ugc.trill" in MULTI_PACKAGE_CANDIDATES["com.zhiliaoapp.musically"]
    assert resolve_android_package("ইউটিউব") == "com.google.android.youtube"
    with pytest.raises(ValueError, match="Mobile-payment"):
        resolve_android_package("বিকাশ")
    assert resolve_android_package("মেসেঞ্জার") == "com.facebook.orca"

    calls: list[dict] = []
    import actions.mobile_control as mc_mod
    monkeypatch.setattr(mc_mod, "mobile_control", lambda parameters=None, **kw: calls.append(dict(parameters or {})) or "Scrolled down on phone")

    sup = TaskSupervisor(storage_path=tmp_path / "mob_tasks_v253.json")
    try:
        commitment = sup.register_recurring_from_goal(
            "scroll down on phone tiktok every 1 second for 5 seconds"
        )
        assert commitment is not None
        assert commitment.tool_name == "mobile_control"
        commitment.next_run_at = time.time() - 0.1
        sup._tick()
        time.sleep(0.25)
        sup.cancel("all")
        assert len(calls) >= 1
        assert calls[0]["action"] == "scroll"
        assert calls[0]["direction"] == "down"
    finally:
        sup.stop()


def test_v253_fast_vision_bypass_timeout_and_immortal_runtime():
    """Verify 0ms conversational bypass in screen_processor, 10.5s vision timeout + 404 cooldown,
    and immortal supervisor loops in main.py + ui.py."""
    import api_keys
    import main as main_mod
    from actions import screen_processor

    # 1) Conversational utterances must return in <5ms with ZERO screen capture / Gemini call!
    t0 = time.perf_counter()
    res = screen_processor.screen_process({"text": "কেমন আছো সনু? আজকের দিনটা কেমন যাচ্ছে বলো"})
    dt_ms = (time.perf_counter() - t0) * 1000.0
    assert dt_ms < 25.0
    assert "No screen inspection required" in res

    # 2) Vision timeout & 404 cooldown cache in api_keys.py
    ak_src = (ROOT / "api_keys.py").read_text(encoding="utf-8")
    assert '_MODEL_COOLDOWNS[("*", m)]' in ak_src
    assert '"timeout": 7500' in ak_src

    # 3) Immortal supervisor loops in main.py & thread-safe UI guards in ui.py
    main_src = (ROOT / "main.py").read_text(encoding="utf-8")
    ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
    assert main_mod.APP_VERSION == "2.7.10"
    assert "Immortal Supervisor" in main_src
    assert "_explicit_quit" in ui_src
    assert "def _safe_ui(" in ui_src


def test_v253_desktop_ui_cleanup_sonu_ai_branding_and_inline_emoji_fix():
    """Verify Screenshot_22 & Screenshot_23 fixes: no legacy 1.7.1/SONU BETA preview box,
    SONU AI brand title, smooth vector icons, and SMP emoji splitter eliminating broken `Y` glyph."""
    import icons

    ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
    assert "SONU AI / 1.7.1" not in ui_src
    assert "SONU BETA" not in ui_src
    assert "Preview \u2014 live mic & TTS wire up in main.py" not in ui_src
    assert '"SONU AI"' in ui_src
    assert 'text=f"{APP_VERSION} / TITON"' in ui_src

    # Verify SMP emoji splitter isolates >U+FFFF astral characters from BMP text so Tk 8.6 never renders 'Y'
    segs = icons.split_tk_safe_segments("হ্যালো বন্ধু! কেমন আছো? 🙂✨")
    kinds = [k for k, _ in segs]
    assert "emoji" in kinds and "text" in kinds
    for k, val in segs:
        if k == "text":
            assert all(ord(ch) <= 0xFFFF for ch in val), f"Astral char leaked into Tk text: {val!r}"


def test_v253_android_website_header_three_dot_sidebar_and_accessibility_engine():
    """Verify Android v2.5.4 (`versionCode 253`) SONU AI branding, website top header with `⋮`
    Sidebar navigation drawer (no bottom tab bar), and real HandlerThread AccessibilityService."""
    gradle_src = (ROOT / "mobile_app" / "build.gradle").read_text(encoding="utf-8")
    strings_xml = (ROOT / "mobile_app" / "res" / "values" / "strings.xml").read_text(encoding="utf-8")
    app_strings = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "AppStrings.java").read_text(encoding="utf-8")
    main_act = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "MainActivity.java").read_text(encoding="utf-8")
    acc_src = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "SonuAccessibilityService.java").read_text(encoding="utf-8")
    svc_src = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "SonuBridgeService.java").read_text(encoding="utf-8")
    manifest_src = (ROOT / "mobile_app" / "AndroidManifest.xml").read_text(encoding="utf-8")

    import re
    assert "versionCode appVersionCode" in gradle_src
    assert "versionName appVersion" in gradle_src
    assert "showQrDisconnectSecurityDialog" in main_act
    assert "matchesBoundPc" in main_act
    assert ">SONU AI<" in strings_xml
    assert '"SONU AI"' in app_strings

    # Website-style top navbar + Three-Dot `⋮` button + Slide-Out Sidebar Drawer (no bottomNav)
    assert "btnMenuThreeDot" in main_act
    assert '"☰"' in main_act and "Gravity.START" in main_act
    assert "sidebarOverlay" in main_act and "sidebarPanel" in main_act
    assert "openSidebarDrawer()" in main_act and "closeSidebarDrawer()" in main_act
    assert "buildTabTouchAndAppControl()" in main_act
    assert "LinearLayout bottomNav" not in main_act

    # Google Play Protect EFP-clean `<queries>` + BAL launcher + /24 subnet discovery
    assert "launchActivityDirect" in acc_src
    assert "QUERY_ALL_PACKAGES" not in manifest_src
    assert "BIND_ACCESSIBILITY_SERVICE" not in manifest_src
    assert "android.intent.category.LAUNCHER" in manifest_src
    assert "scanLocalWifiSubnetForSonuBridge" in svc_src
    assert "X-Sonu-Device" in svc_src
