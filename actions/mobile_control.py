"""Sonu Mobile Control Action — Full 29-App Mobile System Assistant.

Allows SONU AI on PC to inspect, remember, and fully control a QR-paired Android smartphone
over Wi-Fi, Hotspot, or 4G/5G Mobile Data without blocking Music, Video, or Phone Calls:
- Launch & operate the 29 flagship Social, Productivity & System Apps (`TikTok`, `YouTube`,
  `WhatsApp`, `Facebook`, `Messenger`, `Instagram`, `Threads`, `Telegram`, `X (Twitter)`,
  `Discord`, `LinkedIn`, `Chrome`, `Gmail`, `Google Maps`, `CapCut`, `Camera`, `Gallery`,
  `Files`, `Settings`, `Google Home`, `Clock`, `Fiverr`, `Calendar`, `Phone`, `Play Store`,
  `Drive`, `Contacts`, `Music`) plus eligible non-financial installed apps. Mobile-payment and
  financial apps are excluded from discovery, sync, launch, search, and remote control.
- Tap by coordinates or visible button text (`tap` / `click_text`), long-press, swipe, & scroll
- Type Unicode Bangla (`বাংলা`), Hindi (`हिन्दी`), or English text & send messages/chats
- Capture high-res photos (`take_photo`) & record MP4 video (`start_video_record` / `stop_video_record`)
- Read screen UI & silent Android 11+ screenshots; save observations only after separate
  screen-capture and local-memory opt-ins. Cloud-assisted recall needs cloud-memory opt-in.
- Control Phone Music (`play`, `pause`, `next`, `previous`), set Clock alarms/timers,
  navigate Google Maps, compose Gmail, add Calendar events, & adjust volume/flashlight.
"""
from __future__ import annotations

from typing import Any

from core.mobile.mobile_bridge import get_mobile_bridge
from core.mobile.mobile_memory_ingestor import (
    ingest_mobile_screen_or_vision_memory,
    resolve_calibrated_mobile_app,
    search_mobile_memories,
)
from core.mobile.payment_app_policy import (
    PAYMENT_APP_BLOCK_MESSAGE,
    is_mobile_payment_app,
)

COMMON_ANDROID_PACKAGES: dict[str, str] = {
    # 1. TikTok
    "tiktok": "com.zhiliaoapp.musically",
    "tik tok": "com.zhiliaoapp.musically",
    "টিকটক": "com.zhiliaoapp.musically",
    "टिकटॉक": "com.zhiliaoapp.musically",
    # 2. YouTube
    "youtube": "com.google.android.youtube",
    "ইউটিউব": "com.google.android.youtube",
    "यूट्यूब": "com.google.android.youtube",
    "youtube studio": "com.google.android.apps.youtube.creator",
    # 3. WhatsApp
    "whatsapp": "com.whatsapp",
    "হোয়াটসঅ্যাপ": "com.whatsapp",
    "হোয়াটসঅ্যাপ": "com.whatsapp",
    "व्हाट्सएप": "com.whatsapp",
    "whatsapp business": "com.whatsapp.w4b",
    # 4. Facebook
    "facebook": "com.facebook.katana",
    "ফেসবুক": "com.facebook.katana",
    "फेसबुक": "com.facebook.katana",
    "facebook lite": "com.facebook.lite",
    # 5. Messenger
    "messenger": "com.facebook.orca",
    "মেসেঞ্জার": "com.facebook.orca",
    "मैसेंजर": "com.facebook.orca",
    # 6. Instagram
    "instagram": "com.instagram.android",
    "ইনস্টাগ্রাম": "com.instagram.android",
    "इंस्टाग्राम": "com.instagram.android",
    # 7. Threads
    "threads": "com.instagram.barcelona",
    "থ্রেডস": "com.instagram.barcelona",
    "थ्रेड्स": "com.instagram.barcelona",
    # 8. Telegram
    "telegram": "org.telegram.messenger",
    "টেলিগ্রাম": "org.telegram.messenger",
    "टेलीग्राम": "org.telegram.messenger",
    # 9. X (Twitter)
    "x": "com.twitter.android",
    "twitter": "com.twitter.android",
    "x twitter": "com.twitter.android",
    "টুইটার": "com.twitter.android",
    "এক্স": "com.twitter.android",
    "ट्विटर": "com.twitter.android",
    # 10. Discord
    "discord": "com.discord",
    "ডিসকর্ড": "com.discord",
    "डिस्कॉर्ड": "com.discord",
    # 11. LinkedIn
    "linkedin": "com.linkedin.android",
    "লিংকডইন": "com.linkedin.android",
    "लिंक्डइन": "com.linkedin.android",
    # 12. Chrome
    "chrome": "com.android.chrome",
    "google chrome": "com.android.chrome",
    "ক্রোম": "com.android.chrome",
    "क्रोम": "com.android.chrome",
    "browser": "com.android.chrome",
    # 13. Gmail
    "gmail": "com.google.android.gm",
    "জিমেইল": "com.google.android.gm",
    "ইমেইল": "com.google.android.gm",
    "जीमेल": "com.google.android.gm",
    # 14. Google Maps
    "maps": "com.google.android.apps.maps",
    "google maps": "com.google.android.apps.maps",
    "ম্যাপস": "com.google.android.apps.maps",
    "গুগল ম্যাপস": "com.google.android.apps.maps",
    "गूगल मैप्स": "com.google.android.apps.maps",
    # 15. CapCut
    "capcut": "com.lemon.lvoverseas",
    "ক্যাপকট": "com.lemon.lvoverseas",
    "कैपकट": "com.lemon.lvoverseas",
    # 16. Camera
    "camera": "android.media.action.IMAGE_CAPTURE",
    "ক্যামেরা": "android.media.action.IMAGE_CAPTURE",
    "कैमरा": "android.media.action.IMAGE_CAPTURE",
    # 17. Gallery
    "gallery": "com.google.android.apps.photos",
    "photos": "com.google.android.apps.photos",
    "com.android.gallery3d": "com.google.android.apps.photos",
    "গ্যালারি": "com.google.android.apps.photos",
    "गैलरी": "com.google.android.apps.photos",
    # 18. Files
    "files": "com.google.android.apps.nbu.files",
    "file manager": "com.google.android.apps.nbu.files",
    "ফাইলস": "com.google.android.apps.nbu.files",
    "ফাইল ম্যানেজার": "com.google.android.apps.nbu.files",
    "फाइल्स": "com.google.android.apps.nbu.files",
    # 19. Settings
    "settings": "android.settings.SETTINGS",
    "সেটিংস": "android.settings.SETTINGS",
    "सेटिंग्स": "android.settings.SETTINGS",
    # 20. Google Home
    "google home": "com.google.android.apps.chromecast.app",
    "গুগল হোম": "com.google.android.apps.chromecast.app",
    "गूगल होम": "com.google.android.apps.chromecast.app",
    # 21. Clock
    "clock": "com.google.android.deskclock",
    "alarm": "com.google.android.deskclock",
    "ঘড়ি": "com.google.android.deskclock",
    "ঘড়ি": "com.google.android.deskclock",
    "অ্যালার্ম": "com.google.android.deskclock",
    "घड़ी": "com.google.android.deskclock",
    # 22. Fiverr
    "fiverr": "com.fiverr.fiverr",
    "ফাইভার": "com.fiverr.fiverr",
    "फाइवर": "com.fiverr.fiverr",
    # 23. Calendar
    "calendar": "com.google.android.calendar",
    "ক্যালেন্ডার": "com.google.android.calendar",
    "कैलेंडर": "com.google.android.calendar",
    # 24. Phone / Dialer
    "phone": "android.intent.action.DIAL",
    "dialer": "android.intent.action.DIAL",
    "ফোন": "android.intent.action.DIAL",
    "ডায়ালার": "android.intent.action.DIAL",
    "फ़ोन": "android.intent.action.DIAL",
    # 25. Play Store
    "play store": "com.android.vending",
    "google play": "com.android.vending",
    "প্লে স্টোর": "com.android.vending",
    "प्ले स्टोर": "com.android.vending",
    # 26. Google Drive
    "drive": "com.google.android.apps.docs",
    "google drive": "com.google.android.apps.docs",
    "ড্রাইভ": "com.google.android.apps.docs",
    "গুগল ড্রাইভ": "com.google.android.apps.docs",
    "गूगल ड्राइव": "com.google.android.apps.docs",
    # 27. Contacts
    "contacts": "com.google.android.contacts",
    "কন্টাক্টস": "com.google.android.contacts",
    "নম্বর": "com.google.android.contacts",
    "कॉन्टैक्ट्स": "com.google.android.contacts",
    # 28 & 29. Music (System Music / YouTube Music / Spotify)
    "music": "com.google.android.apps.youtube.music",
    "মিউজিক": "com.google.android.apps.youtube.music",
    "গান": "com.google.android.apps.youtube.music",
    "म्यूजिक": "com.google.android.apps.youtube.music",
    "youtube music": "com.google.android.apps.youtube.music",
    "yt music": "com.google.android.apps.youtube.music",
    "spotify": "com.spotify.music",
    "স্পটিফাই": "com.spotify.music",
    # Extra Popular Regional Apps
    "imo": "com.imo.android.imoim",
    "ইমো": "com.imo.android.imoim",
    "daraz": "com.daraz.android",
    "দারাজ": "com.daraz.android",
    "messages": "com.google.android.apps.messaging",
    "sms": "com.google.android.apps.messaging",
    "calculator": "com.google.android.calculator",
    "snapchat": "com.snapchat.android",
}

MULTI_PACKAGE_CANDIDATES: dict[str, list[str]] = {
    "com.zhiliaoapp.musically": [
        "com.zhiliaoapp.musically",
        "com.ss.android.ugc.trill",
        "com.zhiliaoapp.musically.go",
    ],
    "com.google.android.youtube": [
        "com.google.android.youtube",
        "app.revanced.android.youtube",
        "com.google.android.youtube.tv",
    ],
    "com.facebook.katana": ["com.facebook.katana", "com.facebook.lite"],
    "com.facebook.orca": ["com.facebook.orca", "com.facebook.mlite"],
    "com.instagram.android": ["com.instagram.android", "com.instagram.lite"],
    "com.instagram.barcelona": ["com.instagram.barcelona"],
    "org.telegram.messenger": [
        "org.telegram.messenger",
        "org.thunderdog.challegram",
        "tw.nekomimi.nekogram",
    ],
    "com.twitter.android": ["com.twitter.android", "com.twitter.android.lite"],
    "com.discord": ["com.discord"],
    "com.linkedin.android": ["com.linkedin.android", "com.linkedin.android.jobs.jobseeker"],
    "com.android.chrome": [
        "com.android.chrome",
        "com.sec.android.app.sbrowser",
        "com.brave.browser",
        "org.mozilla.firefox",
    ],
    "com.google.android.gm": ["com.google.android.gm"],
    "com.google.android.apps.maps": ["com.google.android.apps.maps"],
    "com.lemon.lvoverseas": ["com.lemon.lvoverseas", "com.lemon.lv"],
    "com.whatsapp": ["com.whatsapp", "com.whatsapp.w4b"],
    "com.google.android.apps.photos": [
        "com.coloros.gallery3d",
        "com.oplus.gallery",
        "com.google.android.apps.photos",
        "com.sec.android.gallery3d",
        "com.miui.gallery",
    ],
    "com.google.android.apps.nbu.files": [
        "com.google.android.apps.nbu.files",
        "com.coloros.filemanager",
        "com.oplus.filemanager",
        "com.sec.android.app.myfiles",
        "com.mi.android.globalFileexplorer",
        "com.android.documentsui",
    ],
    "com.google.android.apps.chromecast.app": ["com.google.android.apps.chromecast.app"],
    "com.google.android.deskclock": [
        "com.google.android.deskclock",
        "com.coloros.alarmclock",
        "com.oplus.alarmclock",
        "com.sec.android.app.clockpackage",
        "com.android.deskclock",
    ],
    "com.fiverr.fiverr": ["com.fiverr.fiverr"],
    "com.google.android.calendar": [
        "com.google.android.calendar",
        "com.coloros.calendar",
        "com.oplus.calendar",
        "com.samsung.android.calendar",
        "com.android.calendar",
    ],
    "com.android.vending": ["com.android.vending"],
    "com.google.android.apps.docs": ["com.google.android.apps.docs"],
    "com.google.android.contacts": [
        "com.google.android.contacts",
        "com.coloros.phonemanager",
        "com.samsung.android.app.contacts",
        "com.android.contacts",
    ],
    "com.google.android.apps.youtube.music": [
        "com.heytap.music",
        "com.oplus.music",
        "com.coloros.musiclink",
        "com.spotify.music",
        "com.google.android.apps.youtube.music",
        "com.miui.player",
        "com.sec.android.app.music",
    ],
}


_APP_TARGET_ACTIONS = frozenset({
    "open_app", "launch_app", "start_app", "search_in_app", "app_search",
    "send_message", "chat_message", "reply_message", "message_contact",
})


def _requests_payment_app(action: str, params: dict[str, Any]) -> bool:
    if action not in _APP_TARGET_ACTIONS:
        return False
    fields = ["app_name", "package", "target_app", "target_package"]
    if action in {"open_app", "launch_app", "start_app"}:
        # These are app-name aliases in the legacy tool schema, not message/search text.
        fields.extend(("text", "value"))
    for field in fields:
        value = str(params.get(field) or "").strip()
        if value and is_mobile_payment_app(package=value, name=value):
            return True
    candidates = params.get("candidates") or params.get("packages") or []
    if isinstance(candidates, (list, tuple, set)):
        return any(is_mobile_payment_app(package=str(value), name=str(value)) for value in candidates)
    return False


def resolve_android_package(app_name: str) -> str:
    clean = (app_name or "").strip()
    if is_mobile_payment_app(package=clean, name=clean):
        raise ValueError(PAYMENT_APP_BLOCK_MESSAGE)
    low = clean.lower()
    if low in COMMON_ANDROID_PACKAGES:
        return COMMON_ANDROID_PACKAGES[low]
    if "." in clean and " " not in clean:
        return clean
    cal = resolve_calibrated_mobile_app(clean)
    if cal and cal.get("package"):
        return cal["package"]
    for k, pkg in COMMON_ANDROID_PACKAGES.items():
        if len(k) >= 3 and (k in low or (len(low) >= 3 and low in k)):
            return pkg
    if low == "x":
        return "com.twitter.android"
    return clean


def mobile_control(
    parameters: dict[str, Any],
    response: Any = None,
    player: Any = None,
    session_memory: Any = None,
) -> str:
    """Execute a smartphone system-assistant action, camera photo/video capture,
    social/chat operation, or lifelong mobile memory query."""
    params = dict(parameters or {})
    raw_action = str(params.get("action") or "").strip().lower().replace("-", "_").replace(" ", "_")
    if _requests_payment_app(raw_action, params):
        return PAYMENT_APP_BLOCK_MESSAGE
    if raw_action in ("read_screen", "get_screen", "ui_tree", "inspect_screen"):
        try:
            from core.privacy import is_enabled
            if not is_enabled("screen"):
                return "Mobile screen capture is disabled in Settings → Privacy."
            if not is_enabled("cloud_vision"):
                return (
                    "Mobile screen content stays local. Enable Cloud vision in "
                    "Settings → Privacy before sending screen text to the assistant provider."
                )
        except Exception:
            return "Screen/cloud-vision permission could not be verified; no mobile screen was read."
    bridge = get_mobile_bridge()
    bridge.start()

    if raw_action in ("unbind", "unpair", "reset_pairing", "unbind_device"):
        bridge.unpair_device()
        return "Unbound paired mobile device. You can now scan a QR code to bind a new phone."

    if raw_action in ("open_qr", "open_qr_setup", "pair", "connect", "show_qr"):
        if player is not None and hasattr(player, "open_mobile_connect_modal"):
            try:
                player.open_mobile_connect_modal()
            except Exception:
                pass
        bound_nm = bridge.get_bound_device_name()
        if bridge.get_bound_device_id():
            return (
                f"SONU AI is permanently bound to '{bound_nm or 'Bound Phone'}' (1-to-1 Device Lock active). "
                "It will reconnect automatically over Wi-Fi or 4G/5G without rescanning any QR code."
            )
        url = bridge.get_pairing_url()
        return (
            f"Opened SONU AI Mobile Connect QR pairing dialog. Scan the QR code from your phone "
            f"(URL: {url}) once to permanently bind your phone."
        )

    if raw_action in ("recall_memory", "search_mobile_memory", "mobile_memory", "what_did_i_see"):
        try:
            from core.privacy import is_enabled
            if not is_enabled("memory"):
                return "Mobile memory lookup is disabled in Settings → Privacy."
            if not is_enabled("cloud_memory"):
                return (
                    "Saved mobile observations remain local. Enable Cloud memory in "
                    "Settings → Privacy before requesting cloud-assisted recall."
                )
        except Exception:
            return "Mobile memory permission could not be verified; no saved mobile data was read."
        q_mem = str(params.get("query") or params.get("text") or params.get("value") or "").strip()
        hits = search_mobile_memories(q_mem, limit=8)
        if not hits:
            return "No saved mobile screen or camera memories matched yet."
        lines = ["📱 Saved Mobile Screen & Camera Memories:"]
        for h in hits:
            lines.append(f"• [{h.get('datetime', '')} · {h.get('app', 'Phone')}] {h.get('summary', '')}")
        return "\n".join(lines)

    if raw_action in ("status", "info", "check", "battery", ""):
        snap = bridge.get_status_snapshot()
        if not snap["connected"]:
            return (
                f"No phone currently active (Server ready on {snap['lan_ip']}:{snap['port']}). "
                "Open Settings → Apps → Sonu Mobile Connect and scan the QR code from your phone."
            )
        dev = snap["primary_device"] or {}
        route_lbl = {
            "bluetooth_headset": "Bluetooth Earbuds / Headset",
            "wired_headset": "Wired Headphones / Headset",
            "phone_earpiece": "Phone Earpiece",
            "phone_speaker": "Phone Speaker",
        }.get(str(dev.get("audio_route") or ""), str(dev.get("audio_route") or "Auto"))
        if dev.get("headset_name"):
            route_lbl = f"{route_lbl} ({dev['headset_name']})"
        return (
            f"📱 Connected: {dev.get('device_name')} ({dev.get('model')}) · "
            f"Battery: {dev.get('battery_pct')}%{' ⚡' if dev.get('charging') else ''} · "
            f"Audio Route: {route_lbl} · "
            f"Mic: {'ON' if dev.get('mic_streaming') else 'OFF'} · "
            f"Speaker: {'ON' if dev.get('speaker_streaming') else 'OFF'} · "
            f"Camera: {dev.get('camera_facing', 'off')} · "
            f"Video Rec: {'REC' if dev.get('video_recording') else 'OFF'} · "
            f"Screen Share: {'ON' if dev.get('screen_sharing') else 'OFF'} · "
            f"Full Assistant (Accessibility): {'ACTIVE' if dev.get('accessibility_enabled') else 'Enable in Phone Control tab'}"
        )

    snap_now = bridge.get_status_snapshot()
    dev_now = snap_now.get("primary_device") or {}
    acc_ready = bool(dev_now.get("accessibility_enabled"))

    if raw_action in ("read_screen", "get_screen", "ui_tree", "inspect_screen"):
        # Prefer instant WebSocket Accessibility UI tree + silent Android 11+ screenshot first!
        res = bridge.send_command(
            "get_ui_tree",
            {"include_screenshot": True},
            wait_timeout=5.5,
        )
        ui_txt = str(res.get("ui_summary") or dev_now.get("ui_summary") or "").strip()
        fg_app = str(res.get("foreground_app") or dev_now.get("foreground_app") or "").strip()
        img_p = str(res.get("image_path") or "").strip()
        if not img_p:
            fp = bridge.get_latest_frame_path(max_age_sec=30.0)
            img_p = str(fp) if fp else ""
        if ui_txt and "not enabled" not in ui_txt.lower():
            ingest_mobile_screen_or_vision_memory(ui_txt, app_name=fg_app, kind="screen", image_path=img_p)
            frame_note = f"\n[Visual Screenshot Saved: {img_p}]" if img_p else ""
            app_hdr = f" ({fg_app})" if fg_app else ""
            return f"Mobile Screen UI Elements{app_hdr}:\n{ui_txt[:2800]}{frame_note}"

        from core.mobile.adb_controller import get_adb_controller
        adb_ui = get_adb_controller().read_screen_summary()
        if adb_ui:
            ingest_mobile_screen_or_vision_memory(adb_ui, app_name=fg_app or "Phone Screen", kind="screen")
            return f"Mobile Screen UI Elements:\n{adb_ui[:2800]}"
        return (
            "To read inside external apps, enable 'SONU Full Assistant (Accessibility)' once in "
            "SONU AI Mobile App → ☰ Menu → Phone Control (1-tap setup)."
        )

    from core.mobile.adb_controller import get_adb_controller
    adb = get_adb_controller()

    cmd_action = raw_action
    cmd_params: dict[str, Any] = {}

    if raw_action in ("open_app", "launch_app", "start_app"):
        app_q = str(
            params.get("app_name") or params.get("package") or params.get("text") or params.get("value") or ""
        ).strip()
        if not app_q:
            return "Please specify `app_name` to open on the phone."
        primary_pkg = resolve_android_package(app_q)
        cands = list(MULTI_PACKAGE_CANDIDATES.get(primary_pkg, [primary_pkg]))
        cal_hit = resolve_calibrated_mobile_app(app_q)
        if cal_hit and cal_hit.get("package") and cal_hit["package"] not in cands:
            cands.insert(0, cal_hit["package"])
        cmd_action = "open_app"
        cmd_params = {
            "app_name": app_q,
            "package": primary_pkg,
            "candidates": cands,
            "query": str(params.get("query") or "").strip(),
        }
        # FAST WEBSOCKET LAUNCH FIRST (< 80ms — works on both Wi-Fi & 4G/5G without ADB timeout!)
        res_open = bridge.send_command(cmd_action, cmd_params, wait_timeout=5.5)
        if res_open.get("ok"):
            return str(res_open.get("result") or f"Opened {app_q} on phone.")
        # Fallback to Wireless ADB if paired on LAN
        ok_adb, msg_adb = adb.open_package(cands)
        if ok_adb:
            return msg_adb
        return str(res_open.get("result") or res_open.get("error") or f"Could not open '{app_q}' on phone.")

    elif raw_action in ("search_in_app", "app_search"):
        cmd_action = "search_in_app"
        cmd_params = {
            "app_name": str(params.get("app_name") or params.get("package") or "youtube").strip(),
            "query": str(params.get("query") or params.get("text") or params.get("value") or "").strip(),
        }

    elif raw_action in ("send_message", "chat_message", "reply_message", "message_contact"):
        cmd_action = "send_message"
        cmd_params = {
            "app_name": str(params.get("app_name") or "whatsapp").strip(),
            "recipient": str(params.get("recipient") or params.get("contact") or params.get("to") or "").strip(),
            "phone": str(params.get("phone") or params.get("number") or "").strip(),
            "text": str(params.get("text") or params.get("message") or params.get("value") or "").strip(),
            "submit": bool(params.get("submit", True)),
        }

    elif raw_action in ("compose_email", "send_email", "gmail_compose"):
        cmd_action = "compose_email"
        cmd_params = {
            "to": str(params.get("to") or params.get("recipient") or "").strip(),
            "subject": str(params.get("subject") or "").strip(),
            "body": str(params.get("body") or params.get("text") or params.get("value") or "").strip(),
            "submit": bool(params.get("submit", False)),
        }

    elif raw_action in ("navigate_maps", "open_maps", "directions", "search_maps"):
        cmd_action = "navigate_maps"
        cmd_params = {
            "query": str(params.get("query") or params.get("destination") or params.get("text") or params.get("value") or "").strip(),
            "turn_by_turn": bool(params.get("turn_by_turn", False)),
        }

    elif raw_action in ("set_alarm", "create_alarm"):
        cmd_action = "set_alarm"
        cmd_params = {
            "hour": int(params.get("hour", 7)),
            "minute": int(params.get("minute", 0)),
            "message": str(params.get("message") or params.get("text") or "SONU AI Alarm").strip(),
        }

    elif raw_action in ("set_timer", "start_timer"):
        cmd_action = "set_timer"
        cmd_params = {
            "seconds": int(params.get("seconds") or params.get("duration_sec") or 60),
            "message": str(params.get("message") or params.get("text") or "SONU AI Timer").strip(),
        }

    elif raw_action in ("add_calendar_event", "schedule_event"):
        cmd_action = "add_calendar_event"
        cmd_params = {
            "title": str(params.get("title") or params.get("text") or "Event").strip(),
            "description": str(params.get("description") or "").strip(),
        }

    elif raw_action in ("media_control", "music_play", "music_pause", "music_next", "music_previous", "play_pause"):
        m_cmd = str(params.get("command") or params.get("value") or raw_action).lower()
        if "next" in m_cmd:
            m_cmd = "next"
        elif "prev" in m_cmd:
            m_cmd = "previous"
        elif "pause" in m_cmd and "play" not in m_cmd:
            m_cmd = "pause"
        elif "play" in m_cmd and "pause" not in m_cmd:
            m_cmd = "play"
        else:
            m_cmd = "play_pause"
        cmd_action = "media_control"
        cmd_params = {"command": m_cmd}

    elif raw_action in ("take_photo", "capture_photo", "click_photo", "snap_photo"):
        cmd_action = "take_photo"
        cmd_params = {"facing": str(params.get("facing") or params.get("value") or "back").lower()}

    elif raw_action in ("start_video_record", "record_video", "start_recording_video"):
        cmd_action = "start_video_record"
        cmd_params = {
            "facing": str(params.get("facing") or "back").lower(),
            "max_duration_sec": int(params.get("duration_sec") or params.get("max_duration_sec") or 60),
        }

    elif raw_action in ("stop_video_record", "stop_recording_video", "finish_video"):
        cmd_action = "stop_video_record"

    elif raw_action in ("tap", "click", "touch", "click_text"):
        btn_txt = str(params.get("text") or params.get("element") or params.get("description") or "").strip()
        if btn_txt and params.get("x") is None:
            if not acc_ready:
                ok_adb, msg_adb = adb.click_by_text(btn_txt)
                if ok_adb:
                    return msg_adb
            cmd_action = "click_text"
            cmd_params = {"text": btn_txt}
        else:
            tx = float(params.get("x", 540))
            ty = float(params.get("y", 960))
            if not acc_ready:
                ok_adb, msg_adb = adb.tap(int(tx), int(ty))
                if ok_adb:
                    return msg_adb
            cmd_action = "tap"
            cmd_params = {"x": tx, "y": ty}

    elif raw_action == "long_press":
        lx, ly = float(params.get("x", 540)), float(params.get("y", 960))
        ldur = int(params.get("duration_ms", 650))
        if not acc_ready:
            ok_adb, msg_adb = adb.long_press(int(lx), int(ly), ldur)
            if ok_adb:
                return msg_adb
        cmd_action = "long_press"
        cmd_params = {"x": lx, "y": ly, "duration_ms": ldur}

    elif raw_action == "swipe":
        x1 = float(params.get("x1", params.get("x", 540)))
        y1 = float(params.get("y1", params.get("y", 1400)))
        x2 = float(params.get("x2", 540))
        y2 = float(params.get("y2", 500))
        sdur = int(params.get("duration_ms", 320))
        if not acc_ready:
            ok_adb, msg_adb = adb.swipe(int(x1), int(y1), int(x2), int(y2), sdur)
            if ok_adb:
                return msg_adb
        cmd_action = "swipe"
        cmd_params = {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "duration_ms": sdur}

    elif raw_action in ("scroll", "scroll_down", "scroll_up", "scroll_left", "scroll_right"):
        direction = (
            raw_action.split("_", 1)[1]
            if "_" in raw_action
            else str(params.get("direction") or params.get("value") or "down").lower()
        )
        if not acc_ready:
            ok_adb, msg_adb = adb.scroll(direction)
            if ok_adb:
                return msg_adb
        cmd_action = "scroll"
        cmd_params = {"direction": direction}

    elif raw_action in ("type", "type_text", "input_text", "write"):
        txt = str(params.get("text") or params.get("value") or "").strip()
        if not txt:
            return "Please provide `text` to type on the mobile phone."
        sub_b = bool(params.get("submit", False))
        if not acc_ready:
            ok_adb, msg_adb = adb.type_text(txt, submit=sub_b)
            if ok_adb:
                return msg_adb
        cmd_action = "type_text"
        cmd_params = {"text": txt, "submit": sub_b}

    elif raw_action in ("back", "press_back", "go_back"):
        if not acc_ready:
            ok_adb, msg_adb = adb.keyevent(4, "Back")
            if ok_adb:
                return msg_adb
        cmd_action = "press_back"
    elif raw_action in ("home", "press_home", "go_home"):
        cmd_action = "press_home"
    elif raw_action in ("recents", "recent_apps", "open_recents"):
        cmd_action = "open_recents"
    elif raw_action in ("notifications", "open_notifications", "notification_shade"):
        cmd_action = "open_notifications"
    elif raw_action in ("quick_settings", "open_quick_settings"):
        cmd_action = "open_quick_settings"
    elif raw_action in ("lock", "lock_screen"):
        cmd_action = "lock_screen"
    elif raw_action in ("screenshot", "take_screenshot"):
        cmd_action = "take_screenshot"
    elif raw_action in ("camera_front", "front_camera", "selfie_camera"):
        cmd_action = "switch_camera"
        cmd_params = {"facing": "front"}
    elif raw_action in ("camera_back", "back_camera", "rear_camera", "camera_on"):
        cmd_action = "switch_camera"
        cmd_params = {"facing": "back"}
    elif raw_action in ("camera_off", "stop_camera"):
        cmd_action = "switch_camera"
        cmd_params = {"facing": "off"}
    elif raw_action in ("screen_share_on", "start_screen_share", "watch_phone_screen"):
        cmd_action = "start_screen_share"
    elif raw_action in ("screen_share_off", "stop_screen_share"):
        cmd_action = "stop_screen_share"
    elif raw_action in ("flashlight_on", "torch_on", "flashlight", "torch"):
        cmd_action = "toggle_flashlight"
        cmd_params = {"enable": raw_action != "flashlight_off"}
    elif raw_action in ("flashlight_off", "torch_off"):
        cmd_action = "toggle_flashlight"
        cmd_params = {"enable": False}
    elif raw_action in ("volume_set", "set_volume", "volume"):
        raw_v = params.get("value") if params.get("value") is not None else params.get("level")
        if raw_v is None:
            cmd_action = "volume_up"
            cmd_params = {"steps": 2}
        else:
            cmd_action = "set_volume"
            cmd_params = {"level": max(0, min(100, int(float(raw_v))))}
    elif raw_action in ("volume_up", "increase_volume", "louder", "turn_up_volume"):
        steps = max(1, min(10, int(float(params.get("value") or params.get("steps") or 2))))
        cmd_action = "volume_up"
        cmd_params = {"steps": steps}
    elif raw_action in ("volume_down", "decrease_volume", "quieter", "lower_volume", "turn_down_volume"):
        steps = max(1, min(10, int(float(params.get("value") or params.get("steps") or 2))))
        cmd_action = "volume_down"
        cmd_params = {"steps": steps}
    elif raw_action in ("volume_mute", "mute", "mute_volume", "unmute"):
        cmd_action = "volume_mute"
        cmd_params = {"mute": raw_action != "unmute"}
    elif raw_action in ("audio_route", "route_audio", "headphone_mode", "use_headphones", "use_bluetooth"):
        route_pref = str(params.get("value") or params.get("route") or "auto_headset").strip().lower()
        if "bluetooth" in raw_action:
            route_pref = "bluetooth"
        cmd_action = "route_audio"
        cmd_params = {"route": route_pref}
    elif raw_action in ("mic_on", "microphone_on", "enable_mic", "start_mic"):
        cmd_action = "mic_on"
    elif raw_action in ("mic_off", "microphone_off", "disable_mic", "stop_mic", "mute_mic"):
        cmd_action = "mic_off"
    elif raw_action in ("speaker_on", "enable_speaker", "start_speaker"):
        cmd_action = "speaker_on"
    elif raw_action in ("speaker_off", "disable_speaker", "stop_speaker"):
        cmd_action = "speaker_off"
    elif raw_action in ("open_mobile_accessibility_settings", "enable_assistant"):
        cmd_action = "open_accessibility_settings"
    elif raw_action in ("open_wireless_debugging", "setup_scroll"):
        cmd_action = "open_wireless_debugging"
    elif raw_action in ("dial", "call_number"):
        cmd_action = "dial_number"
        cmd_params = {"number": str(params.get("value") or params.get("text") or params.get("number") or "").strip()}
    elif raw_action in ("open_url", "browse"):
        cmd_action = "open_url"
        cmd_params = {"url": str(params.get("url") or params.get("value") or params.get("text") or "").strip()}
    else:
        cmd_params = {k: v for k, v in params.items() if k != "action"}

    res = bridge.send_command(cmd_action, cmd_params, wait_timeout=8.5)
    if not res.get("ok"):
        return str(res.get("error") or res.get("result") or f"Mobile command '{cmd_action}' failed.")
    out_msg = str(res.get("result") or res.get("detail") or f"Executed '{cmd_action}' on connected mobile device.")
    if res.get("image_path"):
        out_msg += f" [Saved capture: {res['image_path']}]"
    return out_msg
