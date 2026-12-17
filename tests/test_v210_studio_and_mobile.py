"""tests/test_v210_studio_and_mobile.py — Comprehensive v2.1.0 Verification Suite.

Verifies all v2.1.0 Studio, Sub-Agent, Vision-Reference, Completion-Reply, GPU/CPU,
and Sonu Mobile Companion (QR Pairing + Full Control + Camera/Screen + Headphones + Signed APK) upgrades.
"""
from __future__ import annotations

import base64
import io
import json
import time
import urllib.request
import zipfile
from collections import deque
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import cv2
import numpy as np
from PIL import Image


def test_v210_version_and_iss_alignment():
    import main
    assert main.APP_VERSION == "2.7.6"
    iss_txt = (Path(__file__).resolve().parent.parent / "SonuAI.iss").read_text(encoding="utf-8")
    assert '#define MyAppVersion "2.7.6"' in iss_txt


def test_v210_proactive_completion_listener_and_reconnect_safe_speak(tmp_path):
    import main
    import projects

    events_received = []
    projects.register_project_completion_listener(lambda ev: events_received.append(ev), clear_existing=True)

    proj_json = tmp_path / "projects.json"
    ws_dir = tmp_path / "my_html_site"

    def _fake_transport(_url, _payload, _headers, timeout=30):
        return {
            "choices": [{
                "message": {
                    "content": json.dumps({
                        "files": [{"path": "index.html", "content": "<!doctype html><h1>Ready</h1>"}]
                    })
                }
            }]
        }

    p_rec = {
        "id": "demo-site-210",
        "title": "Demo Site 210",
        "intro": "Build a clean static HTML landing page",
        "project_kind": "html_web",
        "workspace": str(ws_dir),
    }
    projects.upsert_project(p_rec, path=proj_json)
    res = projects.start_project_build(p_rec, path=proj_json, wait=False, transport=_fake_transport)
    assert res["started"] is True

    deadline = time.time() + 12.0
    while not events_received and time.time() < deadline:
        time.sleep(0.1)

    assert len(events_received) >= 1
    ev = events_received[-1]
    assert ev["project_id"] == "demo-site-210"
    assert ev["ok"] is True
    assert ev["files_written"] >= 1

    # Verify SonuAILive queues completion announcements safely if Live WebSocket is mid-reconnect
    dummy = MagicMock()
    dummy._agent_off = False
    dummy._pending_announcements = deque(maxlen=16)
    dummy._loop = None
    dummy.session = None
    dummy._send_lock = None
    dummy._ready = False
    dummy._reconnecting = True
    dummy.ui = MagicMock()
    dummy.speak = lambda txt: main.SonuAILive.speak(dummy, txt)

    main.SonuAILive._on_project_completion_event(dummy, ev)
    dummy.ui.write_log.assert_called_once()
    assert len(dummy._pending_announcements) == 1
    assert "PROJECT WORK COMPLETED" in dummy._pending_announcements[0]
    projects.register_project_completion_listener(None, clear_existing=True)


def test_v210_last_task_preservation_and_concurrent_followup_queue(tmp_path):
    import projects
    from core.studio import domain_agents

    norm = projects.normalize_project({
        "title": "Art Studio",
        "intro": "Initial brief",
        "last_task": "Make sunset golden with dramatic clouds",
        "_live_screen_frame_path": "/tmp/screen.jpg",
    })
    assert norm["last_task"] == "Make sunset golden with dramatic clouds"
    assert norm["_live_screen_frame_path"] == "/tmp/screen.jpg"

    captured_prompts = []

    def _mock_llm(system, user, **_kw):
        captured_prompts.append(user)
        return json.dumps({
            "scene_prompt_en": "Golden sunset over river with dramatic clouds, NO TEXT, NO WORDS, NO WATERMARK",
            "headline": "Golden Sunset",
            "subtext": "Warm evening glow",
            "scenes": [{"caption": "S1", "narration": "N1", "motion": "zoom_in"}],
        })

    with patch("core.privacy.is_enabled", return_value=True), patch(
        "core.studio.project_api_hub.call_project_studio_llm", side_effect=_mock_llm
    ):
        domain_agents.plan_creative_brief_with_thinker(
            {
                "title": "Art Studio",
                "intro": "Initial brief",
                "last_task": "Add wooden boat on emerald river",
                "_vision_ref_summary": "widescreen landscape composition with warm golden palette",
            },
            domain="image",
        )
    assert captured_prompts
    assert "Project Title: Art Studio" in captured_prompts[0]
    assert "User Brief:\nInitial brief" in captured_prompts[0]
    assert "Latest Priority User Command / Task (HIGHEST PRIORITY):\nAdd wooden boat on emerald river" in captured_prompts[0]
    assert "widescreen landscape composition" in captured_prompts[0]

    # Verify queueing follow-up while project is marked active
    q_count = projects.enqueue_project_followup(
        "art-1",
        task="Create a new version with sapphire neon palette",
        files=[str(tmp_path / "ref.webp")],
    )
    assert q_count >= 1
    with projects._RUNTIME_LOCK:
        popped = projects._PENDING_FOLLOWUP_TASKS.pop("art-1", [])
    assert popped and "sapphire neon palette" in popped[0]["task"]


def test_v210_webp_reference_extraction_vision_inspired_gen_and_double_ext_lookup(tmp_path):
    import projects
    from core.studio import media_apk_engine as mae
    from core.studio import project_api_hub as pah

    # Create a real .webp reference image (simulating `GettyImages-2290961356.webp`)
    webp_dir = tmp_path / "Titon Bala" / "Downloads"
    webp_dir.mkdir(parents=True)
    webp_path = webp_dir / "GettyImages-2290961356.webp"
    im_src = Image.new("RGB", (320, 240), (210, 95, 45))
    im_src.save(webp_path, format="WEBP")

    # 1. Verify `.webp` normalizes cleanly to valid PNG bytes
    norm_png, norm_mime = pah._normalize_image_bytes_to_png(webp_path.read_bytes())
    assert norm_mime == "image/png"
    assert norm_png[:8] == b"\x89PNG\r\n\x1a\n"

    # 2. Verify embedded file path extraction from natural text with spaces
    task_txt = f"Create a new image with a cyan color scheme based on the reference image found in file {webp_path}"
    extracted = mae._extract_media_paths_from_text(task_txt)
    assert len(extracted) == 1
    assert extracted[0].resolve() == webp_path.resolve()

    # 3. Verify `run_image_studio_agent` runs Vision analysis & calls new AI scene generation (`_try_gemini_imagen`)
    ws_img = tmp_path / "ws_inspired"
    gen_buf = io.BytesIO()
    Image.new("RGB", (1280, 720), (20, 160, 210)).save(gen_buf, format="PNG")
    fake_cloud_png = gen_buf.getvalue()

    imagen_calls = []

    def _fake_imagen(prompt, **_kw):
        imagen_calls.append(prompt)
        return fake_cloud_png

    with patch.object(pah, "call_project_studio_llm", return_value=""), patch.object(
        pah, "call_project_studio_image_edit", return_value=None
    ), patch.object(mae, "_try_gemini_imagen", side_effect=_fake_imagen):
        created = mae.run_image_studio_agent(
            {
                "title": "Inspired Cyan Masterpiece",
                "intro": "Initial artwork",
                "last_task": task_txt,
                "files": [],  # Empty! Must auto-discover `webp_path` from `last_task`!
                "project_kind": "image_studio",
            },
            ws=ws_img,
        )

    assert len(imagen_calls) >= 1, "Must call new AI scene generator for 'create a new image ... based on reference'!"
    assert any(c.endswith(".png") for c in created)
    # Both `edited_1_GettyImages-2290961356.png` AND `.webp.png` alias must resolve!
    assert (ws_img / "media" / "edited_1_GettyImages-2290961356.png").is_file()
    assert (ws_img / "media" / "edited_1_GettyImages-2290961356.webp.png").is_file()

    proj_json = tmp_path / "projects.json"
    projects.upsert_project(
        {
            "id": "inspired-cyan",
            "title": "Inspired Cyan Masterpiece",
            "workspace": str(ws_img),
            "project_kind": "image_studio",
        },
        path=proj_json,
    )
    _, read_out = projects.read_project_workspace_file(
        "inspired-cyan",
        "media/edited_1_GettyImages-2290961356.webp.png",
        path=proj_json,
    )
    assert "File not found" not in read_out


def test_v210_bangla_prompt_translation_and_workspace_root_isolation():
    import projects
    from core.studio.media_apk_engine import _sanitize_layer1_visual_prompt

    sanitized = _sanitize_layer1_visual_prompt("সূর্যাস্তে নদীর তীরে নৌকা এবং পাহাড়")
    assert "golden sunset" in sanitized.lower()
    assert "serene river" in sanitized.lower()
    assert "wooden boat" in sanitized.lower()
    assert "blooming roses" not in sanitized.lower()

    # Shared `Desktop\SonuAI` container must isolate into `<container>/<slug>`
    iso = projects.resolve_workspace_path(r"C:\Users\Titon Bala\Desktop\SonuAI", "Creative Image Generation")
    assert iso.name == "creative-image-generation"


def test_v210_qr_iso18004_mobile_bridge_headphones_and_camera_mic(tmp_path, monkeypatch):
    from actions.mobile_control import mobile_control
    from core.mobile.mobile_bridge import SonuMobileBridge
    from core.mobile.qr_generator import render_qr_png_bytes
    import core.privacy as privacy

    # This integration-style test simulates a user who explicitly opted in to
    # camera and microphone feeds; production defaults remain fail-closed.
    monkeypatch.setattr(privacy, "is_frame_source_enabled", lambda source: source == "camera_front")
    monkeypatch.setattr(privacy, "is_enabled", lambda control: control in {"camera", "microphone"})

    # 1. Verify Pure-Python ISO-18004 QR Code decodes 100% via OpenCV QRCodeDetector
    bridge = SonuMobileBridge(config_path=tmp_path / "mobile_companion.json")
    try:
        port = bridge.start(preferred_port=0)
        assert port > 0
        pair_url = f"http://127.0.0.1:{port}/pair?t={bridge.pair_token}"
        qr_png = render_qr_png_bytes(pair_url)
        qr_img = cv2.imdecode(np.frombuffer(qr_png, dtype=np.uint8), cv2.IMREAD_COLOR)
        decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(qr_img)
        assert decoded == pair_url

        # 2. Pair simulated Android phone with Bluetooth Earbuds connected
        mic_received = []
        chats_received = []
        bridge.set_callbacks(
            mic_pcm_cb=lambda pcm, sr: mic_received.append((len(pcm), sr)),
            chat_text_cb=lambda txt, dev: chats_received.append((txt, dev)),
        )

        def _post(path: str, payload: dict) -> dict:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-Sonu-Token": bridge.pair_token},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as r:
                return json.loads(r.read().decode("utf-8"))

        def _get(path: str) -> dict:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",
                headers={"X-Sonu-Token": bridge.pair_token},
            )
            with urllib.request.urlopen(req, timeout=5) as r:
                return json.loads(r.read().decode("utf-8"))

        pair_res = _post("/api/mobile/pair", {
            "device_id": "galaxy-s24",
            "device_name": "Samsung Galaxy S24",
            "model": "SM-S921B",
            "battery_pct": 88,
            "charging": True,
            "audio_route": "bluetooth_headset",
            "headset_name": "Galaxy Buds2 Pro",
            "mic_streaming": True,
            "speaker_streaming": True,
            "accessibility_enabled": True,
        })
        assert pair_res["ok"] is True
        assert bridge.should_mute_laptop_speaker() is True

        # 3. Stream live Front Camera frame + 16kHz Headset Mic PCM + 24kHz Earbud Speaker PCM
        cam_buf = io.BytesIO()
        Image.new("RGB", (320, 240), (30, 180, 120)).save(cam_buf, format="JPEG")
        f_res = _post("/api/mobile/frame", {
            "device_id": "galaxy-s24",
            "source": "camera_front",
            "width": 320,
            "height": 240,
            "jpeg_b64": base64.b64encode(cam_buf.getvalue()).decode("ascii"),
        })
        assert f_res["ok"] is True
        raw_frm, meta = bridge.get_latest_frame()
        assert raw_frm and meta["source"] == "camera_front"

        fake_pcm16 = b"\x10\x00" * 800
        _post("/api/mobile/mic_pcm", {
            "device_id": "galaxy-s24",
            "pcm_b64": base64.b64encode(fake_pcm16).decode("ascii"),
            "sample_rate": 16000,
        })
        assert mic_received and mic_received[0] == (len(fake_pcm16), 16000)

        assert bridge.push_speaker_pcm(b"\x20\x00" * 1200) is True
        spk_out = _get("/api/mobile/speaker_pcm?device_id=galaxy-s24")
        assert spk_out["ok"] is True and len(base64.b64decode(spk_out["pcm_b64"])) == 2400

        # 4. Verify `mobile_control` round-trip command execution (Bangla typing & WhatsApp launch)
        import threading as _th

        def _phone_poller():
            for _ in range(20):
                nxt = _get("/api/mobile/next_cmd?device_id=galaxy-s24")
                cmd = nxt.get("command")
                if cmd:
                    _post("/api/mobile/cmd_result", {
                        "cmd_id": cmd["cmd_id"],
                        "device_id": "galaxy-s24",
                        "ok": True,
                        "result": f"Executed {cmd['action']} ({cmd['params']})",
                    })
                    return
                time.sleep(0.05)

        with patch("actions.mobile_control.get_mobile_bridge", return_value=bridge):
            st_txt = mobile_control({"action": "status"})
            assert "Galaxy Buds2 Pro" in st_txt
            assert "88%" in st_txt

            t_poll = _th.Thread(target=_phone_poller, daemon=True)
            t_poll.start()
            act_txt = mobile_control({"action": "type", "text": "কেমন আছো বন্ধু 😊"})
            t_poll.join(timeout=3.0)
            assert "type_text" in act_txt and "কেমন আছো" in act_txt
    finally:
        bridge.stop()


def test_v210_bundled_companion_apk_is_signed_when_present():
    from core.mobile.mobile_bridge import find_bundled_companion_apk

    apk_path = find_bundled_companion_apk()
    if apk_path is None:
        pytest.skip("Optional externally built Android APK is not included in this source checkout.")

    apk_raw = apk_path.read_bytes()
    assert len(apk_raw) > 10000
    assert b"APK Sig Block 42" in apk_raw, "APK must contain official Android V2/V3 Signature Block!"
    with zipfile.ZipFile(apk_path, "r") as zf:
        names = set(zf.namelist())
        assert "AndroidManifest.xml" in names
        assert "classes.dex" in names
        assert "resources.arsc" in names
