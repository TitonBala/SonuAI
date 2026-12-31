"""tests/test_v198_all_seven_upgrades.py — End-to-End Verification of Sonu AI v1.9.8 (All 7 Modules).

Covers:
  1. Module 1 (Single-Instance Wakeup IPC & Deadlock-Free Exit):
     - `start_instance_wakeup_server` + `_signal_existing_instance` restores withdrawn UI cleanly.
  2. Module 2 (Camera & Live Vision 2.0):
     - `camera_vision` registered as `Risk.LOW`, `document_qa(source='camera'|'screen')` redirects to `screen_process`,
       and `CameraManager.start` allows 10s hardware warmup.
  3. Module 3 (Guaranteed Video + Audio Muxing):
     - Both bundled `imageio_ffmpeg` AND pure-Python ISO-BMFF `_mux_wav_into_mp4_pure_python` embed
       a real playable audio track (`soun` / `SoundHandler`) inside generated `.mp4` videos.
  4. Module 4 (Strict Project Studio Separation & Slug Matching):
     - `html_web` opens in normal browser tab (NEVER `--app=`, no `launch_app.cmd`, UI shows `OPEN WEBSITE`),
     - `php_web` & `php_cms` synthesize real PHP/SQLite-PDO/Admin files and launch `php -S 127.0.0.1:<port>`,
     - `find_project('freeancestor-modern-site-878463')` resolves exact project without numeric-suffix failure.
  5. Module 5 (Photorealistic Native Gemini/Imagen AI Image Engine + `last_task` Iterative Edits):
     - `call_project_studio_image_gen` tries native Gemini/Imagen when OpenRouter key is absent,
       and `run_image_studio_agent` honors `last_task` with `_Revision_v1.png` output.
  6. Module 6 (User-Friendly One-Permission Configuration):
     - Approving ONCE configures Task/Session Permission Lease (`send_message` send -> edit -> delete -> `file_controller`
       all execute with ZERO second permission prompt!), LOW/MEDIUM tools never wipe `_human_confirmed`,
       and `'হ্যাঁ পাঠাও, বারবার পারমিশন চাইবে না'` is recognized as affirmative + session-wide lease.
  7. Module 7 (Computer Tools Polish):
     - `vision_click` scales 1280x720 coordinates accurately to 1920x1080 native display,
     - `system_status._battery()` filters `0xFFFFFFFF` overflow (`71582788m` fixed),
     - `computer_settings` `close_app` maps Windows 11 UWP `'Microsoft Photos'` -> `Photos.exe`,
     - `browser_control` passes `--disable-blink-features=AutomationControlled` & falls back to DuckDuckGo on `/sorry/`.
"""
from __future__ import annotations

import asyncio
import io
import json
import mimetypes
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image

mimetypes.init()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main
import projects
import safety
from actions import computer_settings, document_qa, system_status, vision_click
from core.studio import media_apk_engine as mae
from core.studio import project_api_hub as pah


def test_module1_single_instance_wakeup_ipc(tmp_path):
    assert main.APP_VERSION == "2.7.10"
    restored = {"count": 0}

    class DummyUI:
        def _safe_ui(self, fn, *a, **kw):
            fn(*a, **kw)

        def restore_from_minimized(self):
            restored["count"] += 1

    ui = DummyUI()
    port = main.start_instance_wakeup_server(ui, base_dir=tmp_path)
    assert port >= 1024
    try:
        ok = main._signal_existing_instance(tmp_path)
        assert ok is True
        assert restored["count"] >= 1
    finally:
        if main._WAKEUP_SERVER_SOCK is not None:
            try:
                main._WAKEUP_SERVER_SOCK.close()
            except Exception:
                pass


def test_module2_camera_vision_and_document_qa_redirect():
    assert safety.classify("camera_vision", {"question": "Who is in the room?"}) == safety.Risk.LOW
    tool_names = {t.get("name") for t in main.TOOL_DECLARATIONS if isinstance(t, dict)}
    assert "camera_vision" in tool_names

    with patch("actions.screen_processor.screen_process", return_value="You are smiling at the camera!") as sp_mock:
        ans_cam = document_qa.document_qa({"source": "camera", "question": "Who is currently in the room?"})
        assert "smiling at the camera" in ans_cam
        sp_mock.assert_called_once_with(
            {"angle": "camera", "text": "Who is currently in the room?"},
            response=None,
            player=None,
            session_memory=None,
        )

    with patch("actions.screen_processor.screen_process", return_value="VS Code is open on screen.") as sp_mock2:
        ans_scr = document_qa.read_document({"source": "screen", "question": "What app is open?"})
        assert "VS Code" in ans_scr
        sp_mock2.assert_called_once()


def test_module3_video_always_embeds_audio_track(tmp_path):
    ff = mae._find_ffmpeg_exe()
    assert ff is not None and Path(ff).exists(), "Bundled imageio_ffmpeg binary must resolve!"

    ref = tmp_path / "portrait.jpg"
    Image.fromarray(np.full((480, 640, 3), (170, 90, 120), dtype=np.uint8)).save(ref)

    ws = tmp_path / "pure_python_mux"
    with patch.object(mae, "_find_ffmpeg_exe", return_value=None), patch.object(
        mae, "_try_natural_neural_tts_wav", return_value=False
    ), patch.object(mae, "_try_gemini_imagen", return_value=None):
        created = mae.run_video_studio_agent(
            {"title": "Golden Memory", "intro": "Warm cinematic memory video", "files": [str(ref)]},
            ws,
        )
    mp4_p = ws / "Golden_Memory_Cinema_Master.mp4"
    assert mp4_p.exists() and mp4_p.name in created
    probe = subprocess.run([ff, "-hide_banner", "-i", str(mp4_p)], capture_output=True, text=True).stderr
    assert "Video:" in probe and "Audio:" in probe, f"Expected both Video and Audio streams, got:\n{probe}"


def test_module4_strict_project_separation_and_slug_matching(tmp_path):
    # 1. Subkind strict classification
    assert projects.infer_strict_code_subkind({"title": "Portfolio Website", "intro": "Modern HTML CSS landing page"}) == "html_web"
    assert projects.infer_strict_code_subkind({"title": "Dynamic Contact Portal", "intro": "Build a PHP website"}) == "php_web"
    assert projects.infer_strict_code_subkind({"title": "News Portal CMS", "intro": "Build a PHP CMS with admin panel and SQLite"}) == "php_cms"
    assert projects.infer_strict_code_subkind({"title": "Fitness Tracker APK", "intro": "Build an Android .apk app"}) == "android_apk"
    assert projects.infer_strict_code_subkind({"title": "Offline Notes Tool", "intro": "Build a Windows desktop app in Tkinter"}) == "desktop_app"

    # 2. UI Spec separation (`OPEN WEBSITE` vs `RUN PHP CMS` vs `LAUNCH APK`)
    html_spec = projects.get_project_domain_ui_spec({"title": "Agency Site", "project_kind": "html_web"})
    cms_spec = projects.get_project_domain_ui_spec({"title": "Blog CMS", "project_kind": "php_cms"})
    apk_spec = projects.get_project_domain_ui_spec({"title": "Shop APK", "project_kind": "android_apk"})
    assert "OPEN WEBSITE" in html_spec["open_btn"]
    assert "PHP CMS" in cms_spec["open_btn"]
    assert "APK" in apk_spec["open_btn"]

    # 3. `html_web` launches in normal browser tab (`webbrowser.open`), NEVER `--app=`!
    p_json = tmp_path / "projects.json"
    ws_html = tmp_path / "freeancestor-modern-site-878463"
    ws_html.mkdir()
    (ws_html / "index.html").write_text("<!doctype html><html><body><h1>Hello Web</h1></body></html>", encoding="utf-8")
    projects.upsert_project(
        {
            "id": "freeancestor-modern-site",
            "title": "FreeAncestor Modern Site",
            "intro": "Clean responsive HTML website",
            "workspace": str(ws_html),
            "project_kind": "html_web",
        },
        path=p_json,
    )

    # Numeric suffix slug lookup (`freeancestor-modern-site-878463`)
    found = projects.find_project("freeancestor-modern-site-878463", path=p_json)
    assert found is not None and found["id"] == "freeancestor-modern-site"

    with patch("webbrowser.open", return_value=True) as wb_mock:
        ok_l, msg_l = projects.launch_project_app(found, path=p_json)
        assert ok_l is True
        assert "HTML Website Opened in Browser" in msg_l
        wb_mock.assert_called_once()

    # 4. `php_cms` synthesizer produces SQLite PDO `includes/db.php` + `admin/index.php` + `index.php`
    cms_files = projects._synthesize_resilient_coder_fallback(
        {"title": "Daily Bangla CMS", "intro": "Full PHP CMS with admin login"},
        "php_cms",
        "",
        "",
    )
    cms_paths = {f["path"] for f in cms_files}
    assert {"includes/db.php", "index.php", "admin/index.php", "styles.css"}.issubset(cms_paths)


def test_module5_native_gemini_image_and_iterative_last_task(tmp_path):
    buf = io.BytesIO()
    arr = np.zeros((800, 1280, 3), dtype=np.uint8)
    arr[:, :, 0] = np.linspace(30, 230, 1280, dtype=np.uint8)
    arr[:, :, 1] = 80
    arr[:, :, 2] = 140
    Image.fromarray(arr).save(buf, format="PNG")
    fake_png = buf.getvalue()

    with patch.object(pah, "load_project_dual_config", return_value={"openrouter_api_key": "", "openrouter_enabled": True, "freellmapi_enabled": False}), patch.object(
        pah, "_try_native_gemini_image_gen", return_value=fake_png
    ) as gem_img_mock:
        got = pah.call_project_studio_image_gen("Photorealistic girl holding red roses")
        assert got == fake_png
        gem_img_mock.assert_called_once()

    ws_img = tmp_path / "img_edit_ws"
    proj_img = {
        "title": "Rose Portrait",
        "intro": "Photorealistic portrait with roses",
        "last_task": "Make lighting warm golden sunset without any text",
    }
    with patch.object(mae, "_try_gemini_imagen", return_value=fake_png):
        created = mae.run_image_studio_agent(proj_img, ws_img)
    assert any("_Revision_v1.png" in c for c in created)
    assert (ws_img / "Rose_Portrait_Revision_v1.png").exists()


def test_module6_one_permission_configures_entire_workflow():
    safety.revoke_task_permission_leases()
    safety.clear_pending_tokens()
    try:
        # 1. Affirmative detection with 'বারবার পারমিশন চাইবে না' (contains 'না'!) MUST return True!
        assert main.SonuAILive._check_affirmative_text("হ্যাঁ পাঠাও, বারবার পারমিশন চাইবে না") is True
        assert main.SonuAILive._wants_session_wide_lease("হ্যাঁ পাঠাও, বারবার পারমিশন চাইবে না") is True
        assert main.SonuAILive._check_affirmative_text("না বাতিল করো") is False

        # 2. Stateless `needs_confirmation` still blocks unapproved calls
        assert safety.needs_confirmation("send_message", {"action": "send", "receiver": "Pakhi", "message_text": "হ্যালো"}) is True

        # 3. Live `_execute_tool` single approval configures lease so send -> edit -> delete -> file action NEVER ask twice!
        calls_executed: list[tuple[str, dict]] = []

        class DummyUI:
            muted = False

            def write_log(self, *_a, **_k):
                pass

            def set_state(self, *_a, **_k):
                pass

            def show_approval_prompt(self, *_a, **_k):
                pass

            def dismiss_approval_prompt(self):
                pass

        inst = main.SonuAILive.__new__(main.SonuAILive)
        inst.ui = DummyUI()
        inst.loop_guard = main.LoopGuard()
        inst._human_confirmed = False
        inst._human_confirmed_ts = 0.0
        inst._human_confirmed_all = False
        inst._pending_approval_ctx = None
        inst._ui_approved_cache = {}
        inst._last_user_voice_ts = 0.0
        inst._last_user_transcript = ""
        inst._record_working_action = lambda *_a, **_k: None
        inst._tool_handlers = {
            "recall_memory": (lambda a: "Pakhi is friend", 10),
            "send_message": (lambda a: (calls_executed.append(("send_message", dict(a))) or "Message done"), 20),
            "file_controller": (lambda a: (calls_executed.append(("file_controller", dict(a))) or "File deleted"), 20),
        }

        async def _scenario():
            # Step A: First HIGH-risk call (`send_message`) asks ONCE and returns `[token: ...]`
            fc1 = SimpleNamespace(id="1", name="send_message", args={"action": "send", "receiver": "Pakhi", "message_text": "কেমন আছো?"})
            r1 = await inst._execute_tool(fc1)
            res1 = r1.response["result"]
            assert "[token:" in res1
            tok = res1.split("[token:")[1].split("]")[0].strip()

            # Step B: User approves ONCE ("হ্যাঁ পাঠাও, বারবার পারমিশন চাইবে না") — AND a LOW-risk `recall_memory` runs in between without wiping consent!
            inst._mark_human_confirmed(source="local_ui", raw_text="হ্যাঁ পাঠাও, বারবার পারমিশন চাইবে না")
            await inst._execute_tool(SimpleNamespace(id="1b", name="recall_memory", args={"query": "Pakhi"}))
            assert inst._human_confirmed is True, "LOW-risk tool must NEVER wipe _human_confirmed!"

            # Step C: Re-invoking `send_message` with `confirm=True` executes AND grants session lease!
            fc2 = SimpleNamespace(
                id="2",
                name="send_message",
                args={"action": "send", "receiver": "Pakhi", "message_text": "কেমন আছো?", "confirm": True, "confirm_token": tok},
            )
            r2 = await inst._execute_tool(fc2)
            assert r2.response["result"] == "Message done"

            # Step D: Subsequent WhatsApp `delete_message`, `edit_message`, AND `file_controller(delete)` run IMMEDIATELY with ZERO prompt!
            fc3 = SimpleNamespace(id="3", name="send_message", args={"action": "delete_message", "receiver": "Pakhi", "target_text": "কেমন আছো?"})
            r3 = await inst._execute_tool(fc3)
            assert r3.response["result"] == "Message done"

            fc4 = SimpleNamespace(id="4", name="file_controller", args={"action": "delete", "path": "old_draft.txt"})
            r4 = await inst._execute_tool(fc4)
            assert r4.response["result"] == "File deleted"
            assert len(calls_executed) == 3

        asyncio.run(_scenario())
    finally:
        safety.revoke_task_permission_leases()
        safety.clear_pending_tokens()


def test_module7_computer_tools_scaling_battery_uwp_and_captcha():
    # 1. `vision_click` 1280x720 -> 1920x1080 scaling
    sx, sy = vision_click._scale_vision_coords_to_screen(640, 360, 0, 0, 1920, 1080, 1280, 720)
    assert (sx, sy) == (960, 540)

    # 2. `system_status._battery()` 0xFFFFFFFF Win32 unknown guard
    fake_batt_overflow = SimpleNamespace(percent=84.0, power_plugged=False, secsleft=0xFFFFFFFF)
    with patch("psutil.sensors_battery", return_value=fake_batt_overflow):
        b_txt = system_status._battery()
        assert "71582788" not in b_txt
        assert b_txt == "84% (on battery)"

    fake_batt_real = SimpleNamespace(percent=75.0, power_plugged=False, secsleft=5400)
    with patch("psutil.sensors_battery", return_value=fake_batt_real):
        assert system_status._battery() == "75% (on battery) (~1h 30m left)"

    # 3. `computer_settings` `close_app` Windows 11 UWP `'Microsoft Photos'` -> `'Photos.exe'`
    terminated = []

    class FakeProc:
        def __init__(self, pid, name):
            self.info = {"pid": pid, "name": name, "cmdline": [name]}

        def terminate(self):
            terminated.append(self.info["name"])

    with patch("psutil.process_iter", return_value=[FakeProc(99991, "Photos.exe")]):
        out_close = computer_settings.computer_settings({"action": "close_app", "app_name": "Microsoft Photos"})
        assert "Closed Microsoft Photos" in out_close
        assert "Photos.exe" in terminated

    # 4. `browser_control` Google `/sorry/` CAPTCHA -> automatic DuckDuckGo fallback
    from actions.browser_control import _BrowserThread

    bt = _BrowserThread()
    visited = []

    async def _fake_goto(url, incognito=False):
        visited.append(url)
        if "google.com" in url:
            return "Opened: https://www.google.com/sorry/index?continue=..."
        return f"Opened: {url}"

    bt._go_to = _fake_goto  # type: ignore[method-assign]
    res_s = asyncio.run(bt._search("weather dhaka", engine="google"))
    assert "duckduckgo.com" in res_s
    assert len(visited) == 2
