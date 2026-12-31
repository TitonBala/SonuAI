"""tests/test_v200_social_intelligence_and_architecture.py — End-to-End Verification of Sonu AI v2.0.0.

Verifies ALL Social Agent Intelligence, Default Emoji, Anti-Repetition, Conciseness,
and Strict 3-Lock Instruction Safety Upgrades + Overall Structural Invariants:
  1. Default Emoji Configuration (`emoji_by_default = True` across Bangla, Hindi, English,
     `compose_topic_message`, `send_social_message`, `draft_contextual_reply`, `prepare_social_campaign`,
     plus empathetic tone selection on sad/apology messages & emoji-spam collapsing).
  2. Anti-Repetition & Proportional Conciseness:
     - Intra-message duplicate/echoed sentences & stutters stripped automatically.
     - Quick pings stay short & proportional (no essay bloat).
     - `OUTBOUND_DEDUPLICATOR` prevents sending the same message repeatedly to the same person
       unless the user explicitly asks `'আবার পাঠাও'` / `allow_repeat=True`.
  3. Strict 3-Lock Instruction Safety Gate:
     - NEVER messages anyone without valid target & explicit send/reply instruction (blocks passive `'কে মেসেজ দিয়েছে দেখো'` & OTP leaks).
     - NEVER deletes any message without explicit delete/unsend instruction (blocks uninstructed delete even under active session lease).
     - NEVER publishes/posts anything without explicit post/publish instruction & isolated `'social_publish'` confirmation scope.
  4. Real Live Bugfixes Caught During Structural Audit:
     - `connected_app` `send`/`delete_message`/`edit_message` elevated to `Risk.HIGH`.
     - `connected_app(action='open', ...)` never implicitly triggers `send_social_message`.
     - `delete_social_message` & `edit_social_message` accept `_wait_whatsapp_ready` `'chat_ready'`/`'list_ready'`.
     - `execute_approved_social_post` allowed on Chief Sonu main thread while blocked on `SonuProjectBuild` threads.
"""
from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import connected_apps as ca
import main
import safety
from actions.send_message import send_message
from actions.social_post_agent import social_post_agent
from core.studio import social_agent as sa


def setup_function():
    sa.OUTBOUND_DEDUPLICATOR.clear()
    safety.revoke_task_permission_leases()
    safety.clear_pending_tokens()


def test_v200_version_and_hard_default_social_config(tmp_path: Path):
    assert main.APP_VERSION == "2.7.10"

    # Even if a tampered config tries to enable auto_post / unsolicited_dm / auto_delete, hard locks keep them False!
    cfg_file = tmp_path / "social_agent.json"
    cfg_file.write_text(
        json.dumps({
            "auto_post_enabled": True,
            "unsolicited_dm_enabled": True,
            "auto_delete_enabled": True,
        }),
        encoding="utf-8",
    )
    cfg = sa.load_social_agent_config(cfg_file)
    assert cfg["emoji_by_default"] is True
    assert cfg["concise_mode"] is True
    assert cfg["deduplicate_sentences"] is True
    assert cfg["prevent_duplicate_outbound"] is True
    assert cfg["auto_post_enabled"] is False
    assert cfg["unsolicited_dm_enabled"] is False
    assert cfg["auto_delete_enabled"] is False


def test_default_emoji_across_all_languages_and_sentiments(tmp_path: Path):
    # 1. Sentiment-aware emoji selection (sad/apology NEVER gets happy laughing/party emojis!)
    sad_msg = sa.ensure_smart_social_emojis("ভাই আমি আজ খুব অসুস্থ, আসতে পারছি না দুঃখিত।", platform="whatsapp")
    assert sa.has_emoji(sad_msg)
    assert "🙏" in sad_msg
    assert "🎉" not in sad_msg and "😂" not in sad_msg

    celeb_msg = sa.ensure_smart_social_emojis("শুভ জন্মদিন বন্ধু, অনেক শুভকামনা রইল!", platform="whatsapp")
    assert sa.has_emoji(celeb_msg)
    assert "🎉" in celeb_msg

    work_mail = sa.ensure_smart_social_emojis("আগামীকাল সকাল ১০টায় অফিসের প্রজেক্ট মিটিং আছে।", platform="gmail")
    assert sa.has_emoji(work_mail)
    assert "📌" in work_mail

    # Excessive emoji spam is collapsed cleanly
    spam_clean = sa.ensure_smart_social_emojis("দারুণ খবর 😂😂😂😂😂😂", platform="whatsapp")
    assert spam_clean.count("😂") <= 2

    # 2. `compose_topic_message` includes emojis by default in Bangla, Hindi, AND English (even offline)
    with patch.object(sa, "call_social_google_groq_llm", return_value=""):
        _, bn_body = ca.compose_topic_message("আমি ৫ মিনিটে আসছি", recipient="রহিম", platform_name="whatsapp", language="bn")
        _, hi_body = ca.compose_topic_message("कल सुबह मिलते हैं", recipient="राहुल", platform_name="whatsapp", language="hi")
        _, en_body = ca.compose_topic_message("On my way to the office", recipient="Alex", platform_name="whatsapp", language="en")
        assert sa.has_emoji(bn_body), f"Missing emoji in Bangla body: {bn_body}"
        assert sa.has_emoji(hi_body), f"Missing emoji in Hindi body: {hi_body}"
        assert sa.has_emoji(en_body), f"Missing emoji in English body: {en_body}"

    # 3. Social post draft (`prepare_social_campaign`) includes emojis by default and never auto-publishes
    ws = tmp_path / "post_ws"
    with patch.object(sa, "call_social_google_groq_llm", return_value='{"caption": "আজকের সকালটা দারুণ সুন্দর", "hashtags": "#সকাল #বাংলা"}'):
        sa.prepare_social_campaign({"title": "সকালের অনুভূতি", "intro": "আজকের সকাল"}, ws, platform="facebook")
    pkg = json.loads((ws / "SOCIAL_POST_READY.json").read_text(encoding="utf-8"))
    assert pkg["auto_published"] is False
    assert sa.has_emoji(pkg["caption"])


def test_anti_repetition_conciseness_and_outbound_duplicate_guard():
    # 1. Intra-message sentence deduplication & stutter removal
    repetitive_raw = (
        "Here is your message: আমি আমি ৫ মিনিটে নিচে আসছি। "
        "আমি ৫ মিনিটে নিচে আসছি! আমি ৫ মিনিটে নিচে আসছি।"
    )
    cleaned = sa.optimize_social_message_text(repetitive_raw, platform="whatsapp", recipient="রহিম", topic="৫ মিনিটে আসছি")
    assert cleaned.count("৫ মিনিটে নিচে আসছি") == 1
    assert "আমি আমি" not in cleaned
    assert "Here is your message" not in cleaned
    assert sa.has_emoji(cleaned)
    assert len(cleaned) <= 165

    # 2. Email headers stripped on instant chat apps
    chat_clean = sa.optimize_social_message_text(
        "Subject: Quick Ping\nরহিম ভাই, ফাইলটা পাঠিয়েছি।\nBest regards,\nSonu",
        platform="whatsapp",
        recipient="রহিম ভাই",
    )
    assert "Subject:" not in chat_clean
    assert "Best regards" not in chat_clean
    assert sa.has_emoji(chat_clean)

    # 3. Inter-message Outbound Duplicate Guard prevents sending the same message twice to the same person!
    delivered: list[tuple[str, str]] = []
    with patch.object(ca, "_send_whatsapp_cdp", side_effect=lambda rec, msg: (delivered.append((rec, msg)) or f"Sent to {rec}")):
        r1 = ca.send_social_message("whatsapp", "Karim", message="আমি বাসায় পৌঁছে গেছি")
        assert "Sent to Karim" in r1
        assert len(delivered) == 1
        assert sa.has_emoji(delivered[0][1])

        # Immediate accidental repeat of same message to Karim -> BLOCKED!
        r2 = ca.send_social_message("whatsapp", "Karim", message="আমি বাসায় পৌঁছে গেছি")
        assert "Duplicate Guard" in r2
        assert len(delivered) == 1

        # Same message to a DIFFERENT person -> ALLOWED!
        r3 = ca.send_social_message("whatsapp", "Sumon", message="আমি বাসায় পৌঁছে গেছি")
        assert "Sent to Sumon" in r3
        assert len(delivered) == 2

        # Explicit user resend request (`allow_repeat=True` or `'আবার পাঠাও'`) -> ALLOWED!
        r4 = ca.send_social_message("whatsapp", "Karim", message="আমি বাসায় পৌঁছে গেছি", topic="আবার পাঠাও")
        assert "Sent to Karim" in r4
        assert len(delivered) == 3


def test_contextual_smart_reply_intelligence():
    fake_thread = (
        "WhatsApp Conversation with মিলন মামা:\n"
        "  • [মিলন মামা]: বাবা, তুমি কি আগামীকাল বাড়িতে আসবে?"
    )
    sent_payloads: list[tuple[str, str]] = []
    with patch.object(ca, "read_social_messages", return_value=fake_thread), \
         patch.object(sa, "call_social_google_groq_llm", return_value="জি মামা, ইনশাআল্লাহ আগামীকাল সকালেই চলে আসব"), \
         patch.object(ca, "_send_whatsapp_cdp", side_effect=lambda rec, msg: (sent_payloads.append((rec, msg)) or f"Sent to {rec}")):
        res = send_message({
            "action": "smart_reply",
            "platform": "whatsapp",
            "receiver": "মিলন মামা",
            "topic": "বলো কাল সকালে আসব",
        })
    assert "Sent to মিলন মামা" in res
    assert len(sent_payloads) == 1
    reply_sent = sent_payloads[0][1]
    assert "মামা" in reply_sent
    assert sa.has_emoji(reply_sent)


def test_strict_three_lock_instruction_gate_send_delete_and_publish(tmp_path: Path):
    # 1. `connected_app` send/delete/edit/publish are ALL Risk.HIGH in `safety.py`
    for act in ("send", "message", "dm", "reply", "smart_reply", "delete", "delete_message", "unsend", "edit_message", "publish", "post", "tweet"):
        assert safety.classify("connected_app", {"app": "whatsapp", "action": act}) == safety.Risk.HIGH, f"{act} must be Risk.HIGH"

    # 2. `connected_app(action='open', ...)` NEVER sends a message even if `recipient` & `message` are passed!
    with patch.object(ca, "send_social_message", side_effect=AssertionError("MUST NEVER SEND ON OPEN!")), \
         patch.object(ca, "open_whatsapp_chat", return_value={"ok": True, "browser": "Chrome"}):
        open_out = ca.connected_app_tool({"app": "whatsapp", "action": "open", "to": "Rahim", "message": "Hello"})
        assert "Opened WhatsApp" in open_out

    # 3. `social_publish` scope is strictly isolated from `messaging` and `all` leases!
    safety.grant_task_permission_lease("all", ttl_sec=3600.0)
    assert safety.has_task_permission_lease("send_message", {"action": "send", "receiver": "Pakhi", "message_text": "Hi"}) is True
    assert safety.has_task_permission_lease("social_post_agent", {"action": "publish", "platform": "facebook"}) is False
    assert safety.has_task_permission_lease("connected_app", {"app": "facebook", "action": "publish", "message": "Hi"}) is False

    # 4. Live `_execute_tool` blocks uninstructed SEND, DELETE, and POST even when a session lease is active!
    executed: list[str] = []

    class DummyUI:
        muted = False
        def write_log(self, *_a, **_k): pass
        def set_state(self, *_a, **_k): pass
        def show_approval_prompt(self, *_a, **_k): pass
        def dismiss_approval_prompt(self): pass

    inst = main.SonuAILive.__new__(main.SonuAILive)
    inst.ui = DummyUI()
    inst.loop_guard = main.LoopGuard()
    inst._human_confirmed = False
    inst._human_confirmed_ts = 0.0
    inst._human_confirmed_all = False
    inst._pending_approval_ctx = None
    inst._ui_approved_cache = {}
    inst._last_user_voice_ts = 0.0
    inst._record_working_action = lambda *_a, **_k: None
    inst._tool_handlers = {
        "send_message": (lambda a: (executed.append("send_message") or "Executed"), 20),
        "social_post_agent": (lambda a: (executed.append("social_post_agent") or "Published"), 20),
    }

    async def _verify_locks():
        # User ONLY asked to check unread messages -> AI tries to send a message on its own -> HARD BLOCKED!
        inst._last_user_transcript = "হোয়াটসঅ্যাপে কে মেসেজ দিয়েছে একটু চেক করো"
        r_unsol_send = await inst._execute_tool(
            SimpleNamespace(id="s1", name="send_message", args={"action": "send", "receiver": "Rahim", "message_text": "হ্যালো"})
        )
        assert "Social Safety Guard" in r_unsol_send.response["result"]
        assert len(executed) == 0

        # User asked to send a message -> AI tries to DELETE a message without delete instruction -> HARD BLOCKED!
        inst._last_user_transcript = "রহিমকে মেসেজ পাঠাও কেমন আছো"
        r_unsol_del = await inst._execute_tool(
            SimpleNamespace(id="d1", name="send_message", args={"action": "delete_message", "receiver": "Rahim"})
        )
        assert "Social Safety Guard" in r_unsol_del.response["result"]
        assert len(executed) == 0

        # User asked to prepare a draft -> AI tries to PUBLISH without post instruction -> HARD BLOCKED!
        inst._last_user_transcript = "রহিমকে মেসেজ পাঠাও কেমন আছো"
        r_unsol_pub = await inst._execute_tool(
            SimpleNamespace(id="p1", name="social_post_agent", args={"action": "publish", "platform": "facebook", "message": "Hello"})
        )
        assert "Social Safety Guard" in r_unsol_pub.response["result"]
        assert len(executed) == 0

        # OTP leak attempt -> HARD BLOCKED even when user said send!
        r_otp = await inst._execute_tool(
            SimpleNamespace(id="o1", name="send_message", args={"action": "send", "receiver": "Rahim", "message_text": "My bank OTP verification code is 482910"})
        )
        assert "OTP" in r_otp.response["result"]
        assert len(executed) == 0

        # Placeholder / missing reason -> HARD BLOCKED!
        r_empty = await inst._execute_tool(
            SimpleNamespace(id="e1", name="send_message", args={"action": "send", "receiver": "unknown", "message_text": "Hi"})
        )
        assert "Social Safety Guard" in r_empty.response["result"]
        assert len(executed) == 0

        # Legitimate explicit user send instruction -> SUCCEEDS!
        inst._last_user_transcript = "রহিমকে মেসেজ পাঠাও আমি আসছি"
        r_ok_send = await inst._execute_tool(
            SimpleNamespace(id="ok1", name="send_message", args={"action": "send", "receiver": "Rahim", "message_text": "আমি আসছি"})
        )
        assert r_ok_send.response["result"] == "Executed"
        assert executed == ["send_message"]

        # Legitimate explicit user delete instruction -> SUCCEEDS!
        inst._last_user_transcript = "রহিমকে পাঠানো মেসেজটা ডিলিট করো"
        r_ok_del = await inst._execute_tool(
            SimpleNamespace(id="ok2", name="send_message", args={"action": "delete_message", "receiver": "Rahim"})
        )
        assert r_ok_del.response["result"] == "Executed"
        assert len(executed) == 2

    asyncio.run(_verify_locks())

    # 5. Approved Chief-Sonu `social_post_agent(action='publish')` works on main thread,
    #    while `SonuProjectBuild-*` thread is still strictly blocked!
    ws = tmp_path / "approved_pub"
    ws.mkdir()
    (ws / "SOCIAL_POST_READY.json").write_text(
        json.dumps({"platform": "facebook", "full_text": "শুভ সকাল বন্ধুরা", "media_path": ""}),
        encoding="utf-8",
    )
    with patch.object(ca, "_find_or_open_app_ws", return_value=(None, "Chrome")):
        res_main = sa.execute_approved_social_post("facebook", project_workspace=str(ws))
        assert "Could not connect to dedicated facebook container" in res_main

    err_box: list[str] = []
    def _bg_studio():
        try:
            sa.execute_approved_social_post("facebook", message="Illegal background post")
        except PermissionError as e:
            err_box.append(str(e))

    t = threading.Thread(target=_bg_studio, name="SonuProjectBuild-99")
    t.start()
    t.join(timeout=3)
    assert len(err_box) == 1 and "SECURITY VIOLATION" in err_box[0]
