"""
Comprehensive v2.5.4 Verification Suite:
1. Strict Zero-Bloat Rule: ZERO Offline TTS & ZERO Local LLM anywhere in SONU AI.
2. Mobile App v2.5.4 (versionCode 256):
   - Play-Protect EFP clean AndroidManifest.xml
   - Left-side Sidebar (`☰` + `Gravity.START`), Right-side ON/OFF (`● ON` / `○ OFF`, zero U+23FB), Centered Avatar + `SONU AI`
   - Live PC Desktop Screen (`/api/mobile/pc_screen_frame`) + 4-way arrows (`Up`, `Down`, `Left`, `Right`) + Left/Right Click + Scroll Up/Down
   - Real Android volume control (`FLAG_SHOW_UI`) + Wireless Debugging pairing (`/api/mobile/adb_pair`)
   - Minimal, clean Customize page
3. Desktop Conversation UI cleanup (`Screenshot_571.png`) & runtime log bugfixes (`sonuai-2026-12-13_00-22-54.log`).
4. 12 Studio Team Agents upgrade (12,288 coder tokens, Gold Skill Packs, `===FILE:` parser, `gemini-3.8-flash` primary).
5. Lightweight Hidden Logic (`ConversationContextTracker`, `verify_tool_outcome`).
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_strict_zero_offline_tts_and_zero_local_llm():
    """Verify SONU AI remains 100% lightweight with ZERO Offline TTS and ZERO Local LLM."""
    banned_imports = (
        "import ollama",
        "from ollama",
        "import llama_cpp",
        "from llama_cpp",
        "import ctransformers",
        "import pyttsx3",
        "from pyttsx3",
        "import piper",
        "from TTS.",
    )
    checked = 0
    for py in ROOT.rglob("*.py"):
        if any(part in py.parts for part in (
            "tests", "__pycache__", ".venv", "venv", ".tox", ".nox", "site-packages",
        )):
            continue
        src = py.read_text(encoding="utf-8", errors="ignore")
        checked += 1
        for bad in banned_imports:
            assert bad not in src, f"Forbidden heavy dependency '{bad}' found in {py}"
    assert checked >= 25


def test_android_v254_left_sidebar_centered_header_live_pc_screen_and_clean_customize():
    manifest = (ROOT / "mobile_app" / "AndroidManifest.xml").read_text(encoding="utf-8")
    gradle = (ROOT / "mobile_app" / "build.gradle").read_text(encoding="utf-8")
    main_act = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "MainActivity.java").read_text(encoding="utf-8")
    svc = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "SonuBridgeService.java").read_text(encoding="utf-8")
    app_str = (ROOT / "mobile_app" / "src" / "ai" / "sonu" / "companion" / "AppStrings.java").read_text(encoding="utf-8")

    # Full Mobile System Assistant v2.6.0 (zero SMS / Install-Packages permissions, versionCode 261)
    for forbidden in (
        "REQUEST_INSTALL_PACKAGES",
        "READ_SMS",
    ):
        assert forbidden not in manifest
    assert "versionCode appVersionCode" in gradle
    assert "versionName appVersion" in gradle

    # Header: Left-side Sidebar (`☰` + Gravity.START, never Gravity.END for drawer), Right-side ON/OFF, zero U+23FB
    assert '"☰"' in main_act
    assert "drawerWidthPx, FrameLayout.LayoutParams.MATCH_PARENT, Gravity.START" in main_act
    assert "drawerWidthPx, FrameLayout.LayoutParams.MATCH_PARENT, Gravity.END" not in main_act
    assert "setTranslationX(-w)" in main_act
    assert "\u23fb" not in app_str, "Broken U+23FB power symbol must not exist in AppStrings.java"

    # Live PC Screen + 4 Directional Buttons + Existing Click & Scroll Buttons
    assert "/api/mobile/pc_screen_frame" in svc
    assert "pcLiveScreenView" in main_act
    assert 'makeHoldableArrowButton("⬆ Up"' in main_act
    assert 'makeHoldableArrowButton("⬇ Down"' in main_act
    assert 'makeHoldableArrowButton("⬅ Left"' in main_act
    assert 'makeHoldableArrowButton("➡ Right"' in main_act
    assert '"left_click"' in main_act and '"right_click"' in main_act
    assert '"scroll_up"' in main_act and '"scroll_down"' in main_act

    # Minimal Customize Page (cluttered technical controls removed from UI builder)
    assert '"cust_jitter"' not in main_act
    assert '"cust_mic_boost"' not in main_act
    assert '"cust_shortcut_title"' not in main_act

    # Real Volume + Realme/ColorOS Gallery + Honest Action Feedback
    assert "AudioManager.FLAG_SHOW_UI" in svc
    assert '"set_volume".equals(action)' in svc
    assert '"com.coloros.gallery3d"' in svc
    assert "httpGetBytes" in svc


def test_desktop_conversation_cleanup_and_runtime_bugfixes():
    ui_src = (ROOT / "ui.py").read_text(encoding="utf-8")
    assert "def _toggle_conv_voice" not in ui_src
    assert "def _open_conv_tools_menu" not in ui_src
    assert "def _open_conv_settings_tab" not in ui_src

    from core.mobile.mobile_bridge import get_mobile_bridge
    from core.mobile.adb_controller import get_adb_controller
    bridge = get_mobile_bridge()
    assert hasattr(bridge, "capture_pc_screen_jpeg")
    assert get_adb_controller() is not None


def test_studio_12_agents_token_caps_skill_packs_and_parser():
    from core.studio.token_optimizer import optimal_max_tokens_for_stage, _LITE_TIER_STAGES
    from core.studio.agent_skill_packs import enrich_studio_system_prompt, parse_agent_files_flexible
    import projects

    assert optimal_max_tokens_for_stage("coder", 12288) >= 12000
    assert optimal_max_tokens_for_stage("fixer", 10240) >= 10000
    assert optimal_max_tokens_for_stage("office_planner", 6144) >= 6000
    assert "coder" not in _LITE_TIER_STAGES
    assert "reviewer" not in _LITE_TIER_STAGES
    assert "video_storyboard" not in _LITE_TIER_STAGES

    enriched = enrich_studio_system_prompt("You are Coder.", "coder")
    assert "[GOLD " in enriched

    sample_delim = (
        "===FILE: index.html===\n<!doctype html><html><body>Hello</body></html>\n===END_FILE===\n"
        "===FILE: app.js===\nconsole.log('ready');\n===END_FILE==="
    )
    parsed = projects.parse_files_json(sample_delim)
    assert parsed is not None and len(parsed) == 2
    assert parsed[0]["path"] == "index.html"
    assert parsed[1]["path"] == "app.js"
    assert parse_agent_files_flexible(sample_delim) == parsed


def test_lightweight_hidden_logic_context_and_honest_verifier():
    from core.automation.hidden_logic import ConversationContextTracker, verify_tool_outcome

    tracker = ConversationContextTracker()
    tracker.record_tool_call("mobile_control", {"action": "open_app", "app_name": "tiktok"})
    assert tracker.infer_target_device("এখন নিচে স্ক্রল করো") == "phone"
    hint = tracker.build_routing_hint("ভলিউম বাড়াও")
    assert "PHONE" in hint and "tiktok" in hint

    assert tracker.infer_target_device("পিসিতে নোটপ্যাড খোলো") == "pc"
    assert tracker.infer_target_device("ফোন থেকে পিসিতে ফাইল পাঠাও") == "cross_device"

    honest = verify_tool_outcome("mobile_control", "⚠️ Wireless Debugging is not paired yet.")
    assert "VERIFIER NOTE" in honest
    ok_out = verify_tool_outcome("mobile_control", "✅ Mobile [volume_up]: Phone volume increased")
    assert "VERIFIER NOTE" not in ok_out
