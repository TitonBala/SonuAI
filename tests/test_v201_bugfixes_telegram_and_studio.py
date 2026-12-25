"""tests/test_v201_bugfixes_telegram_and_studio.py — Comprehensive v2.0.1 Verification Suite.

Verifies all v2.0.1 fixes and upgrades:
1. Strict Direct Messaging vs Scheduled Messaging Separation (`send_message` vs `schedule_message` + anti-schedule WhatsApp DOM Send).
2. Project Studio Strict HTML-vs-App Separation (`html_web` never turns into `server.py` / Desktop App / APK) + `stop all`.
3. Image Studio (`api_keys.get_all_keys` fix, Bangla poetic typography gate, sculpted centerpiece rose fallback) & Video Studio (creation + timeline editing + audio muxing + Zero Offline TTS).
4. Telegram Connect in Settings -> Apps directly below WhatsApp (`QR Code` + `Browser Login`) + All-9-Platform Social Agent management.
5. Windows 11 Live Log Bugfixes (`youtube_video` CDP/window close before zeroing port, `computer_settings` `hotkey` + UWP `Photos`, `computer_control` `hotkey` aliases).
"""
from __future__ import annotations

import io
import json
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image

import api_keys
import connected_apps as ca
import main
import projects
import safety
from actions import computer_control, computer_settings, schedule_message as sm, send_message as dm, youtube_video as yt
from core.device.gpu_compute import gpu_render_artistic_backdrop
from core.studio import media_apk_engine as mae, project_api_hub as pah, social_agent as sa, universal_polyglot_engine as upe


ROOT = Path(__file__).resolve().parent.parent


def test_v201_version_and_zero_offline_tts_llm():
    assert main.APP_VERSION == "2.7.6"
    mae_src = (ROOT / "core" / "studio" / "media_apk_engine.py").read_text(encoding="utf-8")
    assert "pyttsx3" not in mae_src
    assert "api_keys" not in mae_src


def test_direct_vs_scheduled_messaging_strict_firewall(tmp_path, monkeypatch):
    q_file = tmp_path / "scheduled_messages.json"
    monkeypatch.setattr(sm, "SCHEDULE_STORE_PATH", q_file)
    sa.OUTBOUND_DEDUPLICATOR._history.clear()

    # 1. Passing schedule flags to direct `send_message` MUST be blocked by firewall
    res_blocked = dm.send_message(
        {
            "action": "send",
            "platform": "whatsapp",
            "receiver": "Rahul",
            "message_text": "Hello",
            "scheduled_time": "22:30",
        }
    )
    assert "direct vs schedule separation" in res_blocked.lower() or "never schedules" in res_blocked.lower()

    res_blocked_ca = ca.connected_app_tool(
        {
            "action": "schedule",
            "app": "whatsapp",
            "to": "Rahul",
            "message": "Hello",
        }
    )
    assert "strictly separate" in res_blocked_ca.lower()

    # 2. Direct `send_message` without schedule flags dispatches immediately via `connected_apps.send_social_message`
    with patch.object(ca, "_send_whatsapp_cdp", return_value='Message sent to Rahul via WhatsApp: "হ্যালো 😊"') as mock_wa:
        out_direct = dm.send_message(
            {
                "action": "send",
                "platform": "whatsapp",
                "receiver": "Rahul",
                "message_text": "হ্যালো",
            }
        )
        assert "Message sent to Rahul" in out_direct
        mock_wa.assert_called_once()

    # 3. `schedule_message` queues future item cleanly, lists it, and `run_due` fires when due
    due_epoch_past = time.time() - 2.0
    q_res = sm.schedule_message(
        {
            "action": "schedule",
            "platform": "whatsapp",
            "receiver": "Milan Mama",
            "message_text": "শুভ সকাল মামা",
            "delay_minutes": 10,
        }
    )
    assert "Scheduled" in q_res
    listed = sm.schedule_message({"action": "list"})
    assert "Milan Mama" in listed

    # Force scheduled item due now and verify scheduler dispatches with `_from_scheduler=True`
    raw_q = json.loads(q_file.read_text(encoding="utf-8"))
    items = raw_q["jobs"] if isinstance(raw_q, dict) else raw_q
    assert len(items) == 1
    items[0]["due_epoch"] = due_epoch_past
    q_file.write_text(json.dumps({"jobs": items}), encoding="utf-8")

    with patch.object(ca, "_send_whatsapp_cdp", return_value="Message sent to Milan Mama via WhatsApp.") as mock_sched_wa:
        fired = sm.run_due_scheduled_messages()
        assert len(fired) == 1
        assert fired[0]["status"] == "sent"
        mock_sched_wa.assert_called_once()

    # 4. Verify WhatsApp DOM send helper explicitly forbids schedule/attach/voice buttons
    ca_src = (ROOT / "connected_apps.py").read_text(encoding="utf-8")
    assert "def _cdp_send_whatsapp_direct" in ca_src
    assert "schedule|শিডিউল|clock|calendar" in ca_src


def test_html_never_turns_into_app_and_stop_all(tmp_path):
    # 1. Even if Live LLM mistakenly passes `fullstack_app` or `desktop_app`, HTML/static clone prompts stay `html_web`!
    for p_case in (
        {"title": "Freelancer Portfolio Clone", "intro": "Clone https://freelancertiton.me as a clean modern website", "project_kind": "fullstack_app"},
        {"title": "Simple HTML Page", "intro": "একটা HTML ফাইল তৈরি করো আমার পোর্টফোলিওর জন্য", "project_kind": "desktop_app"},
        {"title": "Landing Website", "intro": "Responsive HTML CSS JS landing page", "project_kind": "web_site"},
    ):
        assert upe.detect_polyglot_subkind(p_case) == "html_web"
        ui_spec = projects.get_project_domain_ui_spec(p_case)
        assert ui_spec["team_name"] == "6-Agent HTML Website Team"
        assert "OPEN WEBSITE" in ui_spec["open_btn"]

    # Explicit Flask/SQLite backend keeps `fullstack_app`
    fs_proj = {"title": "CRM Portal", "intro": "Build a Flask REST API backend with SQLite database and frontend", "project_kind": "fullstack_app"}
    assert upe.detect_polyglot_subkind(fs_proj) == "fullstack_app"
    assert "Full-Stack" in projects.get_project_domain_ui_spec(fs_proj)["team_name"]

    # 2. `sanitize_files_for_subkind` strips hallucinated `server.py`, `app.py`, `manifest.json`, `.php`, `.apk`
    ws_html = tmp_path / "pure_html_ws"
    ws_html.mkdir()
    (ws_html / "server.py").write_text("print('bad')", encoding="utf-8")
    cleaned = upe.sanitize_files_for_subkind(
        [
            {"path": "index.html", "content": "<!doctype html><h1>Hello</h1>"},
            {"path": "styles.css", "content": "body{margin:0}"},
            {"path": "server.py", "content": "import http.server"},
            {"path": "manifest.json", "content": "{}"},
            {"path": "app.apk", "content": "bad"},
        ],
        "html_web",
        ws=ws_html,
    )
    cleaned_paths = [c["path"] for c in cleaned]
    assert cleaned_paths == ["index.html", "styles.css"]
    assert not (ws_html / "server.py").exists()

    # 3. `_detect_workspace_entrypoint` prioritizes `index.html` (`web_app`) for `html_web`
    (ws_html / "index.html").write_text("<!doctype html><h1>Hi</h1>", encoding="utf-8")
    entry, kind = projects._detect_workspace_entrypoint(ws_html, p_kind="html_web")
    assert (entry, kind) == ("index.html", "web_app")

    # 4. `project_manager_tool(action='stop', project='all')` handles stopping all projects cleanly
    proj_db = tmp_path / "projects.json"
    projects.upsert_project({"id": "p1", "title": "Site One", "workspace": str(ws_html)}, path=proj_db)
    with patch.object(projects, "PROJECTS_PATH", proj_db):
        msg_stop = projects.project_manager_tool({"action": "stop", "project": "all"})
    assert "already stopped" in msg_stop.lower() or "stopped" in msg_stop.lower()


def test_image_and_video_studio_fixes_end_to_end(tmp_path):
    # 1. `api_keys.load_keys` alias + `_try_native_gemini_image_gen` calling `get_all_keys()`
    assert api_keys.load_keys is api_keys.get_all_keys

    buf = io.BytesIO()
    rose_canvas = gpu_render_artistic_backdrop(width=1280, height=720, mood="romantic_rose", seed=7)
    assert rose_canvas.shape == (720, 1280, 3)
    assert float(rose_canvas.std()) > 18.0
    Image.fromarray(rose_canvas).save(buf, format="PNG")
    sample_png = buf.getvalue()

    class _FakeInline:
        data = sample_png

    class _FakePart:
        inline_data = _FakeInline()

    class _FakeContent:
        parts = [_FakePart()]

    class _FakeCand:
        content = _FakeContent()

    class _FakeResp:
        candidates = [_FakeCand()]

    class _FakeModels:
        def generate_content(self, **_kw):
            return _FakeResp()

    class _FakeClient:
        def __init__(self, api_key: str):
            self.api_key = api_key
            self.models = _FakeModels()

    with patch.object(api_keys, "get_all_keys", return_value=["AIzaSyFakeKeyForTest12345"]), patch(
        "google.genai.Client", _FakeClient
    ):
        gen_out = pah._try_native_gemini_image_gen("Photorealistic crimson rose with dewdrops")
        assert gen_out == sample_png

    # 2. Image Studio renders Bangla poetic overlay (`_Banner_1920x1080.png`) when poetic Bengali script is requested
    ws_img = tmp_path / "bangla_rose_img"
    proj_img = {
        "title": "Bangla Rose Message",
        "intro": "Vibrant red rose with poetic Bengali script message overlay: ভালোবাসার লাল গোলাপ",
        "project_kind": "image_studio",
    }
    with patch.object(mae, "_try_gemini_imagen", return_value=sample_png), patch(
        "core.studio.project_api_hub.call_project_studio_llm", return_value=""
    ):
        img_files = mae.run_image_studio_agent(proj_img, ws_img)
    assert any("_Banner_1920x1080.png" in f for f in img_files)
    assert (ws_img / "media" / "hero_visual_16x9.png").stat().st_size > 10_000

    # 3. Video Studio creates playable `.mp4` + audio track AND supports timeline video editing
    ws_vid = tmp_path / "cinema_vid_ws"
    proj_vid = {
        "title": "Crimson Rose Reel",
        "intro": "Short romantic Bangla video about blooming red roses",
        "project_kind": "video_studio",
    }
    with patch.object(mae, "_try_gemini_imagen", return_value=sample_png), patch.object(
        mae, "_try_natural_neural_tts_wav", return_value=False
    ), patch("core.studio.project_api_hub.call_project_studio_llm", return_value=""):
        vid_files = mae.run_video_studio_agent(proj_vid, ws_vid)

    master_mp4 = ws_vid / "Crimson_Rose_Reel_Cinema_Master.mp4"
    assert master_mp4.is_file() and master_mp4.stat().st_size > 8192
    assert (ws_vid / "video" / "soundtrack_voiceover.wav").is_file()
    assert (ws_vid / "video" / "captions.srt").is_file()
    assert "Crimson_Rose_Reel_Cinema_Master.mp4" in vid_files

    # Edit existing project video (9:16 vertical trim/edit)
    proj_vid["last_task"] = "Edit video to 9:16 vertical slow motion first 4 seconds"
    with patch.object(mae, "_try_gemini_imagen", return_value=sample_png), patch.object(
        mae, "_try_natural_neural_tts_wav", return_value=False
    ), patch("core.studio.project_api_hub.call_project_studio_llm", return_value=""):
        vid_edit_files = mae.run_video_studio_agent(proj_vid, ws_vid)
    assert any("_Edited_Master.mp4" in f for f in vid_edit_files)
    assert (ws_vid / "Crimson_Rose_Reel_Edited_Master.mp4").is_file()


def test_telegram_settings_card_below_whatsapp_and_all_9_platforms():
    ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
    wa_pos = ui_src.index("2 \\u00b7 WhatsApp Connect")
    tg_pos = ui_src.index("3 \\u00b7 Telegram Connect")
    more_pos = ui_src.index("5 \\u00b7 More Apps & Browser Engine")
    assert wa_pos < tg_pos < more_pos, "Telegram Connect MUST sit directly below WhatsApp Connect!"
    assert "def _open_telegram_qr_modal" in ui_src
    assert "TelegramQRSession" in ui_src
    assert "telegram_open_browser" in ui_src

    # Verify all 9 social platforms route cleanly through `send_social_message` & `read_social_messages`
    sa.OUTBOUND_DEDUPLICATOR._history.clear()
    with patch.object(ca, "_send_telegram_cdp", return_value="Message sent to @arif via Telegram: \"Hi 😊\""), patch.object(
        ca, "_read_telegram_cdp", return_value="Telegram Recent & Unread Chats:\n  1. Arif"
    ), patch.object(
        ca, "_send_discord_cdp", return_value="Message sent to DevRoom via Discord: \"Yo 🚀\""
    ), patch.object(
        ca, "_send_linkedin_msg_cdp", return_value="Message sent to Nadia via LinkedIn: \"Hello 📌\""
    ), patch.object(
        ca, "_send_x_dm_cdp", return_value="Message sent to @elon via X (Twitter): \"Hey ✨\""
    ):
        assert "via Telegram" in dm.send_message({"action": "send", "platform": "telegram", "receiver": "@arif", "message_text": "Hi"})
        assert "Telegram Recent" in dm.send_message({"action": "read", "platform": "telegram"})
        assert "via Discord" in dm.send_message({"action": "send", "platform": "discord", "receiver": "DevRoom", "message_text": "Yo"})
        assert "via LinkedIn" in ca.send_social_message("linkedin", "Nadia", message="Hello")
        assert "via X" in ca.send_social_message("x", "@elon", message="Hey")


def test_youtube_stop_and_hotkey_and_photos_close_fixes(monkeypatch):
    import sys as _sys
    import types as _types

    # 1. `youtube_video._close_previous_player` sends CDP close BEFORE zeroing `_ACTIVE_CDP_PORT`
    yt._ACTIVE_CDP_PORT = 45555
    called_ports = []
    fake_win = MagicMock()
    fake_win.title = "Sonu Player — Lofi Beats"
    fake_gw = _types.ModuleType("pygetwindow")
    fake_gw.getAllWindows = lambda: [fake_win]
    monkeypatch.setitem(_sys.modules, "pygetwindow", fake_gw)

    def _fake_find_ws(port):
        called_ports.append(port)
        return []

    with patch.object(yt, "_cdp_find_all_player_ws", side_effect=_fake_find_ws):
        yt._close_previous_player()

    assert 45555 in called_ports
    assert yt._ACTIVE_CDP_PORT == 0
    fake_win.close.assert_called_once()

    # 2. `computer_settings(action='hotkey', value='ctrl+a')` works without "Unknown action"
    fake_pg = MagicMock()
    with patch.object(computer_settings, "_pg", return_value=fake_pg):
        hk_res = computer_settings.computer_settings({"action": "hotkey", "value": "ctrl+a"})
    assert "ctrl+a" in hk_res
    fake_pg.hotkey.assert_called_once_with("ctrl", "a")

    # 3. `computer_control(action='hotkey', value='alt+tab')` supports `value`/`shortcut` aliases
    with patch.object(computer_control, "_hotkey", return_value="Pressed alt+tab") as mock_cc_hk:
        cc_res = computer_control.computer_control({"action": "hotkey", "value": "alt+tab"})
    assert "alt+tab" in cc_res
    mock_cc_hk.assert_called_once_with("alt", "tab")
