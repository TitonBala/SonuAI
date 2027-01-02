# actions/send_message.py
"""Universal DIRECT Messaging Dispatcher (WhatsApp, Telegram, Messenger, Instagram, Facebook, X, LinkedIn, Discord).

v2.0.1 Strict Architectural Guarantees:
  1. STRICT DIRECT-ONLY FIREWALL:
     `send_message` is 100% EXCLUSIVELY for IMMEDIATE Direct Actions (`send`, `read`,
     `smart_reply`, `edit_message`, `delete_message`, `clear_draft`).
     It NEVER triggers `schedule_message`, Windows Task Scheduler (`reminder`), or `schedule`!
     If scheduling parameters (`scheduled_time`, `schedule_at`, `delay_minutes`, `action='schedule'`)
     are mistakenly passed to `send_message`, it blocks cleanly and instructs the caller to use
     the separate `schedule_message` tool.
  2. ZERO BLIND DESKTOP KEYSTROKES:
     Routes WhatsApp, Telegram, Messenger, Instagram, Facebook, X/Twitter, LinkedIn, and Discord
     through Sonu's Dedicated Persistent Browser Session (`connected_apps.py`) with fuzzy Bangla/English
     contact matching (`"Pakhi"` <-> `"পাখি"`), Lexical composer verification, and outgoing bubble check!
  3. MANDATORY SOCIAL INTELLIGENCE:
     Applies `optimize_social_message_text` (default emojis ON, proportional conciseness, zero repetition)
     and `OUTBOUND_DEDUPLICATOR` across every platform!
"""

import re
import time
from pathlib import Path
import sys


def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_SOCIAL_PLATFORMS = {
    "whatsapp": "whatsapp",
    "wa": "whatsapp",
    "হোয়াটসঅ্যাপ": "whatsapp",
    "व्हाट्सएप": "whatsapp",
    "व्हाट्सऐप": "whatsapp",
    "telegram": "telegram",
    "tg": "telegram",
    "টেলিগ্রাম": "telegram",
    "टेलीग्राम": "telegram",
    "messenger": "messenger",
    "fb messenger": "messenger",
    "facebook messenger": "messenger",
    "মেসেঞ্জার": "messenger",
    "मैसेंजर": "messenger",
    "instagram": "instagram",
    "insta": "instagram",
    "ig": "instagram",
    "ইনস্টাগ্রাম": "instagram",
    "इंस्टाग्राम": "instagram",
    "इन्स्टाग्राम": "instagram",
    "facebook": "facebook",
    "fb": "facebook",
    "ফেসবুক": "facebook",
    "फेसबुक": "facebook",
    "x": "x",
    "twitter": "x",
    "টুইটার": "x",
    "linkedin": "linkedin",
    "লিংকডইন": "linkedin",
    "discord": "discord",
    "ডিসকর্ড": "discord",
}


def _normalize_platform(raw: str) -> str:
    clean = (raw or "whatsapp").strip().lower()
    return _SOCIAL_PLATFORMS.get(clean, clean or "whatsapp")


def _send_telegram_direct(receiver: str, message_text: str) -> str:
    """Send an immediate Telegram message:
      1. If Telegram Bot API (`telegram_bot.json`) is configured AND `receiver` is a numeric
         chat_id, `@channel`, or matches `"me"`/`"owner"`, deliver via Bot API in <300ms.
      2. Otherwise deliver via Sonu's Dedicated Persistent Telegram Web Session
         (`connected_apps.send_social_message("telegram", ...)` — QR/Browser Login + CDP)!
      NEVER falls back to blind `pyautogui` Win-key typing!"""
    try:
        from telegram_bot import load_bot_config, send_bot_message

        cfg = load_bot_config()
        rec_clean = (receiver or "").strip()
        is_bot_target = (
            rec_clean.lstrip("-").isdigit()
            or rec_clean.lower() in ("me", "self", "owner", "default", "bot")
        )
        if cfg.get("bot_token") and is_bot_target:
            chat_id = (
                cfg.get("default_chat_id", "")
                if rec_clean.lower() in ("me", "self", "owner", "default", "bot")
                else rec_clean
            )
            if chat_id:
                ok, info = send_bot_message(cfg["bot_token"], chat_id, message_text)
                if ok:
                    return f"Message sent to {receiver} via Telegram Bot API: \"{message_text}\""
    except Exception:
        pass

    import connected_apps as _ca
    return _ca.send_social_message(
        "telegram",
        receiver,
        message=message_text,
        allow_repeat=True,
        verbatim=True,
    )


def _draft_social_message_with_ai(
    topic_or_prompt: str,
    receiver: str,
    platform: str,
    language: str = "",
) -> str:
    """Draft a natural, concise, non-repetitive Bangla (`বাংলা`), Hindi (`हिन्दी`), or English
    message via Sonu's Google Gemini (Primary) <-> Groq API Social Engine (`v2.0.1`),
    complete with context-fitting emojis by default."""
    seed = (topic_or_prompt or "").strip()
    if not seed:
        return ""

    raw_lang = (language or "").strip().lower()
    if raw_lang.startswith("bn") or raw_lang in ("bangla", "bengali", "বাংলা"):
        lang = "bn"
    elif raw_lang.startswith("hi") or raw_lang in ("hindi", "हिन्दी", "हिंदी"):
        lang = "hi"
    elif raw_lang.startswith("en") or raw_lang in ("english", "eng"):
        lang = "en"
    elif re.search(r"[\u0980-\u09FF]", f"{seed} {receiver}"):
        lang = "bn"
    elif re.search(r"[\u0904-\u0939\u0958-\u0961]", f"{seed} {receiver}"):
        lang = "hi"
    else:
        lang = "en"

    lang_rules = {
        "bn": (
            "Write STRICTLY in natural, warm, authentic Bengali script (বাংলা) — "
            "NEVER output Hindi/Devanagari characters! Keep respectful/warm Bangla tone "
            "(e.g., use 'মামা/আপনি' respectfully for elders/relatives and warm friendly 'তুমি' for friends)."
        ),
        "hi": "Write STRICTLY in natural, warm Hindi Devanagari script (हिन्दी).",
        "en": "Write in natural, clear, friendly conversational English.",
    }
    sys_inst = (
        "You are Sonu AI's Intelligent Social Messaging Specialist. "
        f"{lang_rules.get(lang, lang_rules['en'])} "
        "CRITICAL RULES:\n"
        "1. Include 1-2 natural, context-appropriate emojis by default.\n"
        "2. Write ONLY as much as needed (1 crisp sentence for short pings, 1-2 short sentences for normal messages — zero filler, zero repeated sentences!).\n"
        "3. Output ONLY the ready-to-send message body itself — NO quotation marks, NO 'Subject:', and NO meta explanation."
    )
    user_q = (
        f"Platform: {platform}\n"
        f"Recipient: {receiver}\n"
        f"What the user wants to say / topic: {seed}\n"
        "Write the exact concise ready-to-send message now:"
    )

    drafted = ""
    try:
        from core.studio.social_agent import call_social_google_groq_llm
        drafted = call_social_google_groq_llm(system=sys_inst, user=user_q).strip().strip('"').strip("'")
        if drafted:
            has_deva = bool(re.search(r"[\u0904-\u0939\u0958-\u0961]", drafted))
            if lang == "bn" and (has_deva or not re.search(r"[\u0980-\u09FF]", drafted)):
                drafted = ""
    except Exception:
        drafted = ""

    if not drafted:
        if lang == "bn" and not re.search(r"[\u0980-\u09FF]", seed):
            drafted = f"আসসালামু আলাইকুম {receiver}, আশা করি ভালো আছেন। {seed}"
        else:
            drafted = seed

    try:
        from core.studio.social_agent import optimize_social_message_text
        return optimize_social_message_text(drafted, platform=platform, recipient=receiver, topic=seed)
    except Exception:
        return drafted


def send_message(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Universal DIRECT Messaging Tool (`send` | `read` | `smart_reply` | `edit_message` | `delete_message` | `clear_draft`).
    STRICTLY SEPARATE FROM SCHEDULED MESSAGING (`schedule_message`)!
    """
    params = dict(parameters or {})
    from_scheduler = bool(params.pop("_from_scheduler", False))
    action = str(params.get("action") or "send").strip().lower()
    platform = _normalize_platform(str(params.get("platform") or "whatsapp"))

    # ── STRICT DIRECT-VS-SCHEDULE SEPARATION FIREWALL (v2.0.1) ───────────────
    has_sched_param = any(
        params.get(k) not in (None, "", 0, "0", False)
        for k in ("scheduled_time", "schedule_at", "send_at", "delay_minutes")
    )
    if not from_scheduler and (action in ("schedule", "schedule_message", "scheduled") or has_sched_param):
        return (
            "⛔ Direct vs Schedule Separation: `send_message` is strictly for IMMEDIATE Direct Messages "
            "and NEVER schedules messages. To schedule a message for a future time, call `schedule_message`; "
            "to send this message right now, call `send_message(action='send')` WITHOUT any schedule parameters."
        )

    # Support multi-recipient list (`receivers: ["Rahim", "Karim"]`) or comma-separated `receiver`
    raw_receivers = params.get("receivers")
    receiver_single = str(
        params.get("receiver") or params.get("to") or params.get("recipient") or params.get("contact") or ""
    ).strip()
    message_text = str(params.get("message_text") or params.get("message") or params.get("text") or "").strip()
    topic = str(params.get("topic") or params.get("prompt") or "").strip()
    target_text = str(params.get("target_text") or params.get("old_text") or "").strip()
    language = str(params.get("language") or params.get("lang") or "").strip()

    import connected_apps as _ca

    # ── 1. READ MESSAGES / UNREAD CHATS ──────────────────────────────────────
    if action in ("read", "check", "inbox", "unread", "read_messages", "get_messages"):
        query = str(params.get("query") or receiver_single or "").strip()
        limit = int(params.get("limit") or 10)
        if player:
            player.write_log(f"[Msg] Reading {platform} messages ({query or 'recent'})…")
        return _ca.read_social_messages(platform, contact=query, limit=limit)

    # ── 2. CLEAR MISTYPED COMPOSER DRAFT ─────────────────────────────────────
    if action in ("clear_draft", "clear_composer", "cancel_draft"):
        if player:
            player.write_log(f"[Msg] Clearing unsent draft on {platform}…")
        return _ca.delete_social_message(platform, contact=receiver_single, clear_draft_only=True)

    # ── 3. DELETE / UNSEND SENT MESSAGE ──────────────────────────────────────
    if action in ("delete", "delete_message", "unsend", "remove_message"):
        if not receiver_single:
            return "Please specify which contact/chat (`receiver`) to delete the message from."
        if player:
            player.write_log(f"[Msg] Deleting message in {platform} chat with {receiver_single}…")
        return _ca.delete_social_message(
            platform,
            contact=receiver_single,
            target_text=target_text or message_text,
            clear_draft_only=False,
        )

    # ── 4. EDIT SENT MESSAGE / DRAFT ─────────────────────────────────────────
    if action in ("edit", "edit_message", "update_message", "edit_draft"):
        if not receiver_single:
            return "Please specify which contact/chat (`receiver`) to edit the message in."
        if not message_text and topic:
            message_text = _draft_social_message_with_ai(topic, receiver_single, platform, language=language)
        elif message_text:
            try:
                from core.studio.social_agent import optimize_social_message_text
                message_text = optimize_social_message_text(
                    message_text, platform=platform, recipient=receiver_single, topic=topic
                )
            except Exception:
                pass
        if not message_text:
            return "Please specify the updated `message_text` to edit the message to."
        if player:
            player.write_log(f"[Msg] Editing message in {platform} chat with {receiver_single}…")
        return _ca.edit_social_message(
            platform,
            contact=receiver_single,
            new_text=message_text,
            target_text=target_text,
        )

    # ── 5. CONTEXT-AWARE SMART REPLY (Reads chat -> Drafts human reply -> Sends) ─
    if action == "smart_reply":
        if not receiver_single:
            return "Please specify which contact/chat (`receiver`) to reply to."
        if player:
            player.write_log(f"[Msg] Reading {platform} context from {receiver_single} for smart reply…")
        incoming_ctx = _ca.read_social_messages(platform, contact=receiver_single)
        from core.studio.social_agent import draft_contextual_reply
        message_text = draft_contextual_reply(
            incoming_context=incoming_ctx,
            recipient=receiver_single,
            platform=platform,
            instruction=topic or message_text,
            language=language,
        )

    # ── 6. IMMEDIATE DIRECT SEND (Single or Multi-Recipient) ─────────────────
    recipients: list[str] = []
    if isinstance(raw_receivers, (list, tuple)):
        recipients = [str(x).strip() for x in raw_receivers if str(x).strip()]
    elif isinstance(raw_receivers, str) and raw_receivers.strip():
        recipients = [x.strip() for x in re.split(r"[,;\n]+", raw_receivers) if x.strip()]
    if not recipients and receiver_single:
        if "," in receiver_single and not receiver_single.startswith("+"):
            recipients = [x.strip() for x in receiver_single.split(",") if x.strip()]
        else:
            recipients = [receiver_single]

    if not recipients:
        return "Please specify who to send the message to, sir."

    # Guard against active YouTube song query/title accidentally passed as `receiver` (BUG-06b)
    try:
        from actions import youtube_video as _yt_guard
        yt_q = str(_yt_guard._PLAYER_STATE.get("last_query") or "").strip().lower()
        yt_t = str(_yt_guard._PLAYER_STATE.get("last_title") or "").strip().lower()
        for r_chk in recipients:
            rc_low = r_chk.strip().lower()
            if len(rc_low) >= 4 and (
                (yt_q and rc_low == yt_q)
                or (yt_t and len(yt_t) >= 6 and (rc_low == yt_t or rc_low in yt_t))
            ):
                return (
                    f"Blocked accidental message: receiver '{r_chk}' matches the currently playing YouTube track "
                    f"('{yt_q or yt_t}'). Please confirm the exact contact name."
                )
    except Exception:
        pass

    subject = str(params.get("subject") or "").strip()

    if not message_text and topic:
        message_text = _draft_social_message_with_ai(topic, recipients[0], platform, language=language)
    elif message_text:
        try:
            from core.studio.social_agent import optimize_social_message_text
            message_text = optimize_social_message_text(
                message_text,
                platform=platform,
                recipient=recipients[0],
                topic=topic,
            )
        except Exception:
            pass

    if not message_text:
        return "Please specify the message text (or `topic` to draft from), sir."

    allow_repeat = bool(params.get("allow_repeat", False))
    try:
        from core.studio.social_agent import OUTBOUND_DEDUPLICATOR
    except Exception:
        OUTBOUND_DEDUPLICATOR = None  # type: ignore[assignment]

    results: list[str] = []
    for idx, rec in enumerate(recipients[:12]):
        msg_for_rec = (
            _draft_social_message_with_ai(topic, rec, platform, language=language)
            if (topic and len(recipients) > 1 and not params.get("message_text"))
            else message_text
        )
        if OUTBOUND_DEDUPLICATOR is not None and not from_scheduler:
            ok_dedup, dedup_reason = OUTBOUND_DEDUPLICATOR.check_and_record(
                platform=platform,
                recipient=rec,
                message=msg_for_rec,
                allow_repeat=allow_repeat,
            )
            if not ok_dedup:
                results.append(dedup_reason)
                continue

        if player:
            player.write_log(f"[Direct Msg] Sending via {platform} → {rec} ({idx + 1}/{len(recipients)})")

        if platform == "telegram":
            res = _send_telegram_direct(rec, msg_for_rec)
        else:
            res = _ca.send_social_message(
                platform,
                rec,
                message=msg_for_rec,
                subject=subject,
                allow_repeat=True,
                verbatim=True,
            )

        results.append(res)
        if idx + 1 < len(recipients):
            time.sleep(0.5)

    return "\n".join(results)
