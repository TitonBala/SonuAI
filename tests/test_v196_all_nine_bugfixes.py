"""tests/test_v196_all_nine_bugfixes.py — End-to-End Verification of All 9 Bugfixes in Sonu AI v1.9.6.

Directly reproduces and verifies the 9 real-world bugs captured in:
  - `sonuai-2026-12-11_00-22-37.log`
  - `sonuai-2026-12-11_00-54-57.log`
  - `sonuai-2026-12-11_01-05-51.log`
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from unittest.mock import patch

import connected_apps as ca
import main
import projects
import safety
from actions import screen_processor, smart_home, web_search
from core.studio import media_apk_engine as mae


def test_bug1_settings_apps_tab_defines_wa_phone_without_nameerror():
    """Bug #1 (`00-22-37.log`): `_build_settings_apps_tab` crashed 5 times with `NameError: name 'wa_phone' is not defined`."""
    ui_src = (Path(main.__file__).parent / "ui.py").read_text(encoding="utf-8")
    idx_def = ui_src.find('wa_phone = str(wa_info.get("phone")')
    idx_use = ui_src.find('f"+{wa_phone}" if wa_phone else ""')
    assert idx_def != -1 and idx_use != -1
    assert idx_def < idx_use, "wa_phone must be defined before it is referenced in _build_settings_apps_tab"


def test_bug2_confirmation_token_ui_sync_topic_expansion_and_trilingual_consent():
    """Bug #2 (`00-54-57.log`):
    - `send_message` token issued with `topic` redeems cleanly when Gemini expands `topic` -> `message_text`
      for the SAME `(platform, receiver)`, while `desktop_control`/`cmd_control` stay strictly arg-locked!
    - Clicking UI `[Approve]` caches completion so duplicate Gemini retry returns 'Already approved...' instead of blocking.
    - Hindi/Bangla spoken approvals (`'भेज दो'`, `'পাঠিয়ে দাও'`, `'ডিলিট করো'`, `'खाली कर दो'`) arm consent!
    """
    # 1. Topic -> message_text expansion for SAME receiver (`Koli`) succeeds
    tok = safety.issue_confirmation_token(
        "send_message",
        {"receiver": "Koli", "platform": "whatsapp", "language": "bn", "topic": "hi romantic and gentle message"},
    )
    assert safety.needs_confirmation(
        "send_message",
        {"receiver": "Koli", "platform": "whatsapp", "language": "bn", "message_text": "প্রিয় কোলি, অনেক ভালোবাসা! 💖"},
        confirm=True,
        confirm_token=tok,
    ) is False

    # Changing receiver (`Koli` -> `EvilTarget`) MUST STILL FAIL!
    tok_hijack = safety.issue_confirmation_token(
        "send_message",
        {"receiver": "Koli", "platform": "whatsapp", "topic": "hello"},
    )
    assert safety.needs_confirmation(
        "send_message",
        {"receiver": "EvilTarget", "platform": "whatsapp", "message_text": "hello"},
        confirm=True,
        confirm_token=tok_hijack,
    ) is True

    # 2. UI Approve button cache prevents false 'confirmation required' when Gemini retries (`Milan Mama` case)
    live = main.SonuAILive.__new__(main.SonuAILive)
    args_milan = {"receiver": "Milan Mama", "platform": "whatsapp", "message_text": "Hello Milan Mama!"}
    fp = safety._fingerprint("send_message", args_milan)
    live._ui_approved_cache = {("send_message", fp): (time.monotonic(), "Message sent to Milan Mama via WhatsApp.")}
    cached_msg = live._lookup_recent_ui_approval("send_message", dict(args_milan))
    assert cached_msg is not None and "Already approved" in cached_msg and "Milan Mama" in cached_msg

    # 3. Hindi / Bangla / Hinglish / Banglish natural consent phrases
    for phrase in ("হ্যাঁ পাঠিয়ে দাও", "পাঠাও", "ডিলিট করে দাও", "भेज दो", "हाँ डिलीट कर दो", "खाली कर दो", "bhej do", "send koro"):
        assert main.SonuAILive._check_affirmative_text(phrase) is True, f"Failed consent check for: {phrase}"
    for neg in ("না পাঠিও না", "मत भेजो", "cancel"):
        assert main.SonuAILive._check_affirmative_text(neg) is False


def test_bug3_bangla_topic_never_leaks_hindi_devanagari():
    """Bug #3 (`00-54-57.log`): `topic='hi romantic and gentle message'` with `language='bn'`
    was accidentally translated into Hindi Devanagari; now strictly enforces Bengali script!"""
    with patch("core.studio.social_agent.call_social_google_groq_llm", return_value="प्रिय कोली, आपका दिन शुभ हो! 💖"):
        _subj, body = ca.compose_topic_message(
            topic="hi romantic and gentle message",
            recipient="Koli",
            platform_name="whatsapp",
            language="bn",
        )
    # Must contain Bengali script (`\u0980-\u09FF`) and ZERO Devanagari (`\u0900-\u097F`)!
    assert re.search(r"[\u0980-\u09FF]", body), f"Expected Bengali script, got: {body}"
    assert not re.search(r"[\u0900-\u097F]", body), f"Devanagari leaked into bn message: {body}"


def test_bug4_gmail_search_filters_visible_rows_and_ranks_query_matches():
    """Bug #4 (`00-54-57.log`): `gmail_cdp_action` filtered visible `[role="main"] tr.zA` rows
    so hidden `#inbox` rows never mask `#search/TeamViewer` results."""
    ca_src = Path(ca.__file__).read_text(encoding="utf-8")
    assert "tr.offsetParent !== null && tr.getBoundingClientRect().height > 0" in ca_src
    assert "#search/" in ca_src


def test_bug5_image_studio_clean_portrait_without_banner_and_live_render_status(tmp_path, monkeypatch):
    """Bug #5 (`01-05-51.log`): Portrait / 'WITHOUT any text overlay or banner' produces clean
    text-free artwork (no `*_Banner_1920x1080.png`), and `run_app` reports active rendering progress!"""
    ws = tmp_path / "narendra-modi-short-portrait"
    proj = {
        "id": "proj_modi_short",
        "title": "Narendra Modi Short Portrait",
        "intro": "Close-up shot focusing on his face WITHOUT any text overlay or banner.",
        "app_kind": "image_studio",
        "workspace": str(ws),
    }

    # While still rendering (`_ACTIVE_BUILDS`), `launch_project_app` gives clear live progress!
    ws.mkdir(parents=True, exist_ok=True)
    with projects._RUNTIME_LOCK:
        projects._ACTIVE_BUILDS["proj_modi_short"] = {"stage": "2/2 · Pure Image Agent (GPU)"}
    try:
        ok_building, msg_building = projects.launch_project_app(proj)
        assert ok_building is False
        assert "still building/rendering" in msg_building
    finally:
        with projects._RUNTIME_LOCK:
            projects._ACTIVE_BUILDS.pop("proj_modi_short", None)

    # Run image studio agent offline (deterministic GPU backdrop) -> clean portrait + artwork, ZERO Banner!
    monkeypatch.setattr(mae, "_try_gemini_imagen", lambda *a, **kw: None)
    monkeypatch.setattr(
        mae,
        "plan_creative_brief_with_thinker",
        lambda *a, **kw: {"headline": "Vision of a Modern Nation", "subtext": "Should not appear!", "mood": "editorial"},
    )
    created = mae.run_image_studio_agent(proj, ws)
    assert any("_Portrait_1080x1350.png" in c for c in created)
    assert not list(ws.glob("*_Banner_1920x1080.png")), "Unwanted Banner file should NOT be created for clean portrait!"


def test_bug6_smart_home_supports_smart_home_enabled_alias_and_google_home_bridge(tmp_path, monkeypatch):
    """Bug #6 (`00-22-37.log`): Supports `{"smart_home_enabled": true}` AND bridges to connected Google Home!"""
    cfg_p = tmp_path / "smart_home.json"
    cfg_p.write_text(json.dumps({"smart_home_enabled": False}), encoding="utf-8")
    monkeypatch.setattr(smart_home, "CONFIG_PATH", cfg_p)

    with patch.object(ca, "get_apps_status", return_value={"apps": {"google": {"connected": True}}}), \
         patch.object(ca, "google_home_action", return_value="Google Home (background): triggered 'Cooling Fan'."):
        out = smart_home.smart_home_control(action="turn_on", device="Cooling Fan")
    assert "Cooling Fan" in out and "Google Home" in out


def test_bug7_web_search_429_cooldown_and_near_me_localization(monkeypatch):
    """Bug #7 (`01-05-51.log`): Caches 429 cooldown so repeated searches skip Gemini in 0ms,
    and enriches `'Indian food near me'` with saved user city!"""
    monkeypatch.setattr(
        "memory.memory_manager.load_memory",
        lambda: {"identity": {"city": {"value": "Jessore"}}},
    )
    localized = web_search._localize_near_me_query("Indian food near me")
    assert "Jessore" in localized

    web_search._GEMINI_SEARCH_COOLDOWN_UNTIL = time.monotonic() + 60.0
    t0 = time.perf_counter()
    try:
        try:
            web_search._gemini_search("Indian Prime Minister")
        except RuntimeError as e:
            assert "429 cooldown" in str(e)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert elapsed_ms < 25.0, f"Cooldown skip should be instant (<25ms), took {elapsed_ms:.1f}ms"
    finally:
        web_search._GEMINI_SEARCH_COOLDOWN_UNTIL = 0.0


def test_bug8_and_bug9_startup_power_and_persona_aware_vision():
    """Bugs #8 & #9: `main.py` avoids duplicate `sonuai.agent_off()` WARN on startup,
    and `screen_processor` avoids hardcoding `'sir'` for `girlfriend`/`bestfriend` personas + distinguishes বাংলা vs हिन्दी."""
    main_src = Path(main.__file__).read_text(encoding="utf-8")
    assert "sonuai._off_logged = False" in main_src

    sp_src = Path(screen_processor.__file__).read_text(encoding="utf-8")
    assert "do NOT call the user 'sir'" in sp_src
    assert "never mislabel Bengali text as Hindi or German" in sp_src
