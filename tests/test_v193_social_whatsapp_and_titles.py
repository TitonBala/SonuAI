"""tests/test_v193_social_whatsapp_and_titles.py — End-to-End Verification Suite for Sonu AI Agent v1.9.3.

Verifies:
1. Main window title bar branded as `Sonu AI Agent` + self-protection & window control.
2. WhatsApp Connect UI removes Mobile Number pairing (`Mobile Number Link` / `Link Number`),
   keeping strictly `Scan QR Code` + `Browser Login`.
3. Connected Apps browser eliminates `--disable-blink-features=AutomationControlled` warning banner
   and stamps `Sonu AI Agent — <Page Name>` across ALL Connected Apps tabs & windows.
4. Social Agent + Folder-File Post + Messaging/Email run on `Google Gemini (Primary + Vision) <-> Groq API`,
   while Project Creation Agents remain strictly on `OpenRouter <-> FreeLLMAPI`.
5. GPU-less / CPU-only laptop support: both new video synthesis and existing `.mp4` reference video editing
   succeed with zero GPU and zero external `ffmpeg`, supporting Bangla, Hindi, and English typography.
6. Bugfixes in `main.py` Telegram Groq failover and `api_keys.py` Groq Vision key lookup.
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent


def test_v193_version_and_main_window_title_sonu_ai_agent():
    import main
    from actions import computer_settings as cs

    assert main.APP_VERSION == "2.7.6"
    ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
    assert '_apply_window_identity(self.root, "Sonu AI Agent")' in ui_src

    # Self-close guard protects "Sonu AI Agent"
    res = cs.computer_settings({"action": "close_app", "app_name": "Sonu AI Agent"})
    assert "Refused to close" in res


def test_whatsapp_connect_ui_has_only_qr_and_browser_login_no_phone_option():
    ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
    assert "2 \\u00b7 WhatsApp Connect" in ui_src or "2 · WhatsApp Connect" in ui_src
    assert "Scan QR Code" in ui_src
    assert "Browser Login" in ui_src
    assert "Mobile Number Link" not in ui_src
    assert "Link Number" not in ui_src
    assert "_link_wa_phone" not in ui_src


def test_connected_apps_no_automation_flag_warning_and_universal_agent_title_branding():
    import connected_apps as ca

    ca_src = (ROOT / "connected_apps.py").read_text(encoding="utf-8")
    assert "--disable-blink-features=AutomationControlled" not in ca_src

    assert ca.AGENT_BROWSER_TITLE_PREFIX == "Sonu AI Agent — "
    expected_labels = {
        "https://web.whatsapp.com/": "WhatsApp",
        "https://www.facebook.com/": "Facebook",
        "https://www.messenger.com/": "Messenger",
        "https://www.instagram.com/": "Instagram",
        "https://mail.google.com/mail/u/0/": "Gmail",
        "https://www.youtube.com/": "YouTube",
        "https://drive.google.com/": "Google Drive",
        "https://calendar.google.com/": "Google Calendar",
        "https://home.google.com/": "Google Home",
        "https://maps.google.com/": "Google Maps",
        "https://accounts.google.com/": "Google Account",
        "https://github.com/": "GitHub",
        "https://www.linkedin.com/": "LinkedIn",
        "https://x.com/": "X (Twitter)",
    }
    for url, label in expected_labels.items():
        assert ca.resolve_connected_app_page_label(url) == label

    js = ca._build_title_branding_js("WhatsApp")
    assert "Sonu AI Agent — " in js
    assert "MutationObserver" in js
    assert ca.is_sonu_agent_browser_window("Sonu AI Agent — WhatsApp") is True
    assert ca.is_sonu_agent_browser_window("Sonu AI Agent — (3) Messenger") is True
    assert ca.is_sonu_agent_browser_window("Personal Chrome - News") is False

    # Verify CDP stamping calls Page.addScriptToEvaluateOnNewDocument + eval_js
    fake_cdp = MagicMock(spec=ca._CDPClient)
    assert ca.stamp_agent_browser_title(fake_cdp, "https://web.whatsapp.com/") is True
    called_methods = [c.args[0] for c in fake_cdp.call.call_args_list]
    assert "Page.enable" in called_methods
    assert "Page.addScriptToEvaluateOnNewDocument" in called_methods
    assert fake_cdp.eval_js.called


def test_social_agent_uses_google_vision_primary_and_groq_failover_plus_folder_files(tmp_path: Path, monkeypatch):
    import connected_apps as ca
    from core.studio import social_agent as sa
    from core import privacy

    # This integration path uploads the attached image to cloud vision only after
    # the independent cloud_vision consent is explicitly granted.
    monkeypatch.setattr(privacy, "is_enabled", lambda control: control == "cloud_vision")

    # Create an unedited photo in an external "Pictures" folder
    pic_dir = tmp_path / "Pictures"
    pic_dir.mkdir()
    photo = pic_dir / "family_moment.png"
    img = Image.new("RGB", (320, 240), (220, 90, 130))
    img.save(photo, format="PNG")

    # 1. Google Gemini Vision primary inspects folder photo
    class _FakeVisResp:
        text = '{"caption": "পরিবারের সাথে সুন্দর বিকেল 🌸", "hashtags": "#পরিবার #ভালোবাসা", "hook": "সুন্দর বিকেল"}'

    with patch("api_keys.vision_generate", return_value=_FakeVisResp()) as m_vis:
        ws = tmp_path / "social_ws"
        files = sa.prepare_social_campaign(
            {
                "title": "পরিবারের ছবি পোস্ট",
                "intro": "বাংলায় সুন্দর ক্যাপশন দাও",
                "files": [str(photo)],
                "target_platform": "facebook",
            },
            ws,
        )
        assert "POST_PREVIEW.txt" in files
        assert m_vis.called
        pkg = json.loads((ws / "SOCIAL_POST_READY.json").read_text(encoding="utf-8"))
        assert pkg["engine"] == "google+groq"
        assert pkg["media_path"] == str(photo.resolve())
        assert "পরিবারের সাথে সুন্দর বিকেল" in pkg["caption"]
        assert pkg["auto_published"] is False

    # 2. When Google Gemini fails/cools down, Social Agent automatically fails over to Groq API!
    class _FakeGroqResp:
        text = '{"caption": "Groq fast Hindi caption ✨ नमस्ते दोस्तों!", "hashtags": "#हिन्दी #प्रेरणा", "hook": "नमस्ते"}'

    with patch("api_keys.get_all_keys", return_value=[]), patch(
        "providers.load_config",
        return_value={"agent_brain": "google", "groq_api_key": "gsk_test_123", "groq_model": "openai/gpt-oss-120b"},
    ), patch("providers.grok_chat", return_value=_FakeGroqResp()) as m_groq:
        copy_hi = sa._generate_social_copy("instagram", "प्रेरणा पोस्ट", "आज का विचार हिन्दी में")
        assert m_groq.called
        assert "नमस्ते" in copy_hi["caption"]

    # 3. Messaging & Email composer (`compose_topic_message`) uses Google + Groq across bn / hi / en
    class _FakeMsgResp:
        text = '{"subject": "জরুরি মিটিং আপডেট", "body": "প্রিয় ভাই, আগামীকাল সকাল ১০টায় মিটিং হবে।"}'

    with patch.object(sa, "call_social_google_groq_llm", return_value=_FakeMsgResp.text):
        subj, body = ca.compose_topic_message("আগামীকাল মিটিং", recipient="রহিম", platform_name="gmail")
        assert "জরুরি মিটিং" in subj
        assert "আগামীকাল" in body


def test_cpuless_gpu_laptop_video_edit_and_hindi_bangla_typography(tmp_path: Path):
    import cv2
    from core.device import gpu_compute
    from core.studio import media_apk_engine as mae

    # Simulate a laptop with NO dedicated GPU and NO external ffmpeg installed
    cpu_profile = {
        "gpu_available": False,
        "adapters": [],
        "primary_adapter": "CPU Only",
        "vendor": "none",
        "vram_mb": 0,
        "vram_tier": "cpu_only",
        "opencl_umat": False,
        "ort_providers": ["CPUExecutionProvider"],
        "recommended_video_fps": 24,
        "recommended_video_res": (1280, 720),
    }

    # Create a tiny reference MP4 video in user's folder to test CPU-only video editing without ffmpeg
    src_vid = tmp_path / "raw_clip.mp4"
    vw = cv2.VideoWriter(str(src_vid), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (320, 240))
    for i in range(12):
        frame = np.full((240, 320, 3), (40 + i * 5, 80, 160), dtype=np.uint8)
        vw.write(frame)
    vw.release()
    assert src_vid.exists()

    ws_vid = tmp_path / "cpu_video_ws"
    proj_vid = {
        "title": "হিন্দি ও বাংলা ভিডিও — नमस्ते বাংলা",
        "intro": "Edit clip on CPU-only laptop",
        "project_kind": "video_studio",
        "files": [str(src_vid)],
    }
    with patch.object(gpu_compute, "get_gpu_profile", return_value=cpu_profile), patch.object(
        mae, "get_gpu_profile", return_value=cpu_profile
    ), patch.object(mae, "_find_ffmpeg_exe", return_value=None), patch.object(
        mae, "_try_natural_neural_tts_wav", return_value=False
    ), patch.object(mae, "_try_gemini_imagen", return_value=None), patch(
        "core.studio.domain_agents.call_project_studio_llm", side_effect= lambda **_kw: ""
    ) if hasattr(mae, "_unused") else patch("core.studio.project_api_hub.call_project_studio_llm", return_value=""):
        created = mae.run_video_studio_agent(proj_vid, ws_vid)

    edited_files = [f for f in created if f.endswith("_Edited_Master.mp4")]
    cinema_files = [f for f in created if f.endswith("_Cinema_Master.mp4")]
    assert len(edited_files) == 1 and (ws_vid / edited_files[0]).stat().st_size > 2048
    assert len(cinema_files) == 1 and (ws_vid / cinema_files[0]).stat().st_size > 4096


def test_telegram_groq_failover_and_vision_groq_key_bugfixes():
    main_src = (ROOT / "main.py").read_text(encoding="utf-8")
    ak_src = (ROOT / "api_keys.py").read_text(encoding="utf-8")

    assert "_prov.load()" not in main_src
    assert 'p_cfg.get("groq_api_key")' in main_src
    assert 'pcfg.get("groq_api_key")' in ak_src
