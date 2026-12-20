"""core/studio/social_agent.py — Intelligent Social Media, Messaging & Folder-Post Agent (v2.0.0).

Exclusive Dual-Engine Cloud Architecture (100% Free-First · Zero Offline LLM/TTS):
  - Primary #1  : Google Gemini (`api_keys` — Multi-Key Free Pool + Multimodal Image Vision
                  for inspecting unedited photos/files picked from ANY folder on the PC!)
  - Secondary #2: Groq API (`providers.grok_chat` — Ultra-fast sub-second generation & instant
                  automatic failover whenever Gemini is cooling down or `agent_brain == 'groq'`)

v2.0.0 Master Social Intelligence & Safety Guarantees:
  1. Default Context-Aware Emoji Configuration (`emoji_by_default = True` by default):
     Every message, reply, email, and social post written/formatted by Social Agent includes
     natural, sentiment- & relationship-appropriate emojis automatically (and caps emoji spam).
  2. Proportional Conciseness & Anti-Repetition (`concise_mode = True`, `deduplicate_sentences = True`):
     Writes ONLY as much as needed (1 crisp sentence for quick pings, 1-2 for chat, 2-4 for
     emails/posts), strips repeated/echoed sentences & robotic filler, and blocks sending
     duplicate messages to the same contact (`SocialOutboundDeduplicator`).
  3. Strict 3-Lock Instruction Safety Gate (`check_social_instruction_gate`):
     - NEVER messages anyone without explicit user send/reply instruction (`unsolicited_dm_enabled = False`).
     - NEVER deletes/unsends any message without explicit user delete instruction (`auto_delete_enabled = False`).
     - NEVER publishes/posts/shares anything until explicitly instructed & approved (`auto_post_enabled = False`).
"""
from __future__ import annotations

from core.storage.paths import get_config_path

import difflib
import json
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}

# ── Default Social Agent Configuration (Emoji ON, Concise ON, Unsolicited Actions HARD OFF) ──
DEFAULT_SOCIAL_CONFIG: dict[str, Any] = {
    "emoji_by_default": True,
    "max_emojis_added": 2,
    "max_emoji_cluster": 3,
    "concise_mode": True,
    "deduplicate_sentences": True,
    "prevent_duplicate_outbound": True,
    "duplicate_cooldown_sec": 300.0,
    "require_explicit_send_instruction": True,
    "require_explicit_delete_instruction": True,
    "require_explicit_post_instruction": True,
    "auto_post_enabled": False,
    "unsolicited_dm_enabled": False,
    "auto_delete_enabled": False,
}


def _social_config_path() -> Path:
    return get_config_path("social_agent.json")


def load_social_agent_config(path: Path | None = None) -> dict[str, Any]:
    """Load Social Agent config with safe defaults enforced."""
    cfg = dict(DEFAULT_SOCIAL_CONFIG)
    p = Path(path or _social_config_path())
    try:
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
    except Exception:
        pass
    # Hard safety locks: autonomous unsolicited DM, delete, and auto-post can NEVER be enabled!
    cfg["auto_post_enabled"] = False
    cfg["unsolicited_dm_enabled"] = False
    cfg["auto_delete_enabled"] = False
    return cfg


def save_social_agent_config(overrides: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    """Persist user-tunable Social Agent preferences while preserving hard safety locks."""
    cfg = load_social_agent_config(path)
    if isinstance(overrides, dict):
        cfg.update(overrides)
    cfg["auto_post_enabled"] = False
    cfg["unsolicited_dm_enabled"] = False
    cfg["auto_delete_enabled"] = False
    p = Path(path or _social_config_path())
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return cfg


# ── Unicode Emoji Detection & Context-Aware Smart Emoji Engine ───────────────
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F5FF"  # Misc Symbols and Pictographs
    "\U0001F600-\U0001F64F"  # Emoticons
    "\U0001F680-\U0001F6FF"  # Transport & Map
    "\U0001F700-\U0001F77F"
    "\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF"
    "\U0001F900-\U0001F9FF"  # Supplemental Symbols and Pictographs
    "\U0001FA00-\U0001FAFF"  # Symbols and Pictographs Extended-A
    "\U00002600-\U000026FF"  # Misc symbols (☀, ❤, ⚡, etc.)
    "\U00002700-\U000027BF"  # Dingbats (✅, ✨, ❤, etc.)
    "]",
    flags=re.UNICODE,
)

_REPEATED_SAME_EMOJI_RE = re.compile(r"([\U0001F300-\U0001FAFF\u2600-\u27BF])(?:\uFE0F?\1){2,}")


def has_emoji(text: str) -> bool:
    """Return True if `text` contains at least one Unicode emoji."""
    return bool(_EMOJI_RE.search(str(text or "")))


def select_contextual_emojis(
    text: str,
    platform: str = "whatsapp",
    recipient: str = "",
) -> str:
    """Choose 1-2 natural, culturally & emotionally appropriate emojis for `text`."""
    blob = f"{text or ''} {recipient or ''}".lower()
    plat = (platform or "whatsapp").strip().lower()
    is_formal_plat = plat in ("gmail", "email", "mail", "linkedin")

    # 1. Sadness / Condolence / Apology / Illness -> respectful empathy (NEVER happy smiley!)
    if any(
        w in blob
        for w in (
            "দুঃখিত", "ক্ষমা", "শোক", "ইন্নালিল্লাহ", "অসুস্থ", "জ্বর", "হাসপাতাল", "খারাপ লাগছে",
            "sorry", "apologize", "apologies", "condolence", "rip", "passed away", "sick", "unwell",
            "माफ़", "क्षमा", "दुख", "बीमार",
        )
    ):
        return "🙏" if is_formal_plat else "🙏🤍"

    # 2. Deep affection / Romantic / Close care
    if any(
        w in blob
        for w in (
            "ভালোবাসি", "ভালোবাসা", "প্রিয়তমা", "প্রিয়তমা", "মিস করছি", "মিস করি", "জান", "হৃদয়",
            "love you", "miss you", "sweetheart", "darling", "romantic", "प्यार", "मोहब्बत",
        )
    ):
        return "❤️" if is_formal_plat else "❤️✨"

    # 3. Celebration / Birthday / Eid / Puja / New Year / Congrats
    if any(
        w in blob
        for w in (
            "শুভ জন্মদিন", "জন্মদিনের", "অভিনন্দন", "ঈদ মোবারক", "শুভ নববর্ষ", "পূজার শুভেচ্ছা", "শুভেচ্ছা",
            "happy birthday", "congratulations", "congrats", "eid mubarak", "happy new year", "celebrate",
            "जन्मदिन", "बधाई", "शुभकामनाएं",
        )
    ):
        return "🎉" if is_formal_plat else "🎉✨"

    # 4. Gratitude / Thank you
    if any(
        w in blob
        for w in (
            "ধন্যবাদ", "কৃতজ্ঞ", "শুকরিয়া", "অসংখ্য ধন্যবাদ",
            "thank you", "thanks", "grateful", "appreciate", "धन्यवाद", "शुक्रिया",
        )
    ):
        return "🙏" if is_formal_plat else "🙏😊"

    # 5. Good night / Rest
    if any(
        w in blob
        for w in ("শুভ রাত্রি", "গুড নাইট", "ঘুমাও", "good night", "sweet dreams", "शुभ रात्रि")
    ):
        return "🌙✨"

    # 6. Professional / Office / Email / Meeting / Deadline
    if is_formal_plat or any(
        w in blob
        for w in (
            "মিটিং", "প্রজেক্ট", "ফাইল", "রিপোর্ট", "অফিস", "ডেডলাইন", "ইনভয়েস", "শিডিউল",
            "meeting", "project", "report", "deadline", "invoice", "schedule", "attached", "proposal",
            "मीटिंग", "प्रोजेक्ट", "रिपोर्ट",
        )
    ):
        return "📌" if is_formal_plat else "📌✅"

    # 7. Quick arrival / Urgent / On the way
    if any(
        w in blob
        for w in (
            "আসছি", "পৌঁছে গেছি", "বের হয়েছি", "বের হয়েছি", "৫ মিনিটে", "দাঁড়িয়ে আছি", "জলদি",
            "on my way", "reaching", "arrived", "coming in", "urgent",
        )
    ):
        return "🙂⚡"

    # 8. Respectful Elder / Family / Boss honorifics
    rec_low = (recipient or "").lower()
    if any(
        h in blob or h in rec_low
        for h in ("মামা", "চাচা", "খালু", "ফুফা", "আঙ্কেল", "আন্টি", "মা", "বাবা", "স্যার", "বস", "mama", "uncle", "sir", "boss")
    ):
        return "🙏😊"

    # 9. Morning / General Warm Greeting
    if any(
        w in blob
        for w in (
            "শুভ সকাল", "সুপ্রভাত", "আসসালামু আলাইকুম", "নমস্কার", "কেমন আছো", "কেমন আছেন",
            "good morning", "hello", "hi ", "hey ", "how are you", "सुप्रभात", "नमस्ते",
        )
    ):
        return "😊🌸"

    # 10. Question / Inquiry
    if "?" in (text or "") or any(w in blob for w in ("কখন", "কোথায়", "কীভাবে", "জানাবে")):
        return "🙂✨"

    return "😊✨"


def ensure_smart_social_emojis(
    text: str,
    platform: str = "whatsapp",
    recipient: str = "",
    config: dict[str, Any] | None = None,
) -> str:
    """Guarantee that Social Agent text contains tasteful, context-aware emojis by default
    (`emoji_by_default = True`), while capping excessive repeated emoji spam."""
    clean = str(text or "").strip()
    if not clean:
        return clean

    cfg = config if isinstance(config, dict) else load_social_agent_config()
    # Collapse 4+ identical consecutive emojis down to 2 so messages never look spammy
    clean = _REPEATED_SAME_EMOJI_RE.sub(r"\1\1", clean)

    if not cfg.get("emoji_by_default", True):
        return clean

    if has_emoji(clean):
        return clean

    chosen = select_contextual_emojis(clean, platform=platform, recipient=recipient)
    max_add = max(1, int(cfg.get("max_emojis_added", 2) or 2))
    # Slice by emoji grapheme count safely
    em_chars = _EMOJI_RE.findall(chosen)
    if len(em_chars) > max_add:
        chosen = "".join(em_chars[:max_add])
    return f"{clean} {chosen}".strip()


# ── Anti-Repetition & Proportional Conciseness Engine ────────────────────────

_META_PREFIX_RE = re.compile(
    r"^(?:here(?:'s| is) (?:your |the )?(?:message|reply|draft|text)\s*[:\-–]\s*|"
    r"sure[,!]?\s*here(?:'s| is)[^:\n]*:\s*|"
    r"নিচে (?:আপনার )?মেসেজ(?:টি)? দেওয়া হলো\s*[:\-–]\s*|"
    r"মেসেজ\s*[:\-–]\s*)",
    flags=re.IGNORECASE,
)

_STUTTER_WORD_RE = re.compile(
    r"(?<!\S)([^\s,।!?.:;]+)(?:\s+\1)+(?=\s|[।!?.:;]|$)",
    flags=re.IGNORECASE,
)


def _norm_sentence_for_dedup(s: str) -> str:
    no_em = _EMOJI_RE.sub("", s or "")
    no_punct = re.sub(r"[^\w\u0980-\u09FF\u0900-\u097F\s]+", " ", no_em.lower())
    return re.sub(r"\s+", " ", no_punct).strip()


def deduplicate_and_trim_sentences(
    text: str,
    max_sentences: int = 3,
    max_chars: int = 320,
) -> str:
    """Remove repeated/near-duplicate sentences inside `text` and enforce proportional length
    so Social Agent NEVER writes the same sentence twice or pads unnecessary fluff."""
    raw = str(text or "").strip()
    if not raw:
        return ""

    raw = _META_PREFIX_RE.sub("", raw).strip().strip('"').strip("'")
    raw = _STUTTER_WORD_RE.sub(r"\1", raw)
    raw = re.sub(r"\n{3,}", "\n\n", raw)

    # Split preserving sentence-ending punctuation (।, !, ?, ., newline)
    parts = re.split(r"(?<=[।!?.])\s+|\n+", raw)
    kept: list[str] = []
    kept_norms: list[str] = []

    for part in parts:
        seg = part.strip()
        if not seg:
            continue
        norm = _norm_sentence_for_dedup(seg)
        if not norm:
            # Pure emoji segment — attach to last sentence if possible
            if kept and not has_emoji(kept[-1]):
                kept[-1] = f"{kept[-1]} {seg}"
            elif not kept:
                kept.append(seg)
            continue

        is_dup = False
        for prev_norm in kept_norms:
            if norm == prev_norm:
                is_dup = True
                break
            if len(norm) >= 10 and len(prev_norm) >= 10:
                if norm in prev_norm or prev_norm in norm:
                    is_dup = True
                    break
                if difflib.SequenceMatcher(None, norm, prev_norm).ratio() >= 0.82:
                    is_dup = True
                    break
        if is_dup:
            continue

        kept.append(seg)
        kept_norms.append(norm)
        if max_sentences > 0 and len(kept) >= max_sentences:
            break

    joined = " ".join(kept).strip() if "\n\n" not in raw else "\n".join(kept).strip()
    if max_chars > 0 and len(joined) > max_chars:
        # Trim cleanly at the last sentence boundary before max_chars when possible
        cut = joined[:max_chars]
        best_end = max(cut.rfind("।"), cut.rfind("!"), cut.rfind("?"), cut.rfind(". "))
        if best_end >= int(max_chars * 0.45):
            joined = cut[: best_end + 1].strip()
        else:
            joined = cut.rsplit(" ", 1)[0].strip()
    return joined


def optimize_social_message_text(
    text: str,
    platform: str = "whatsapp",
    recipient: str = "",
    topic: str = "",
    is_post: bool = False,
    config: dict[str, Any] | None = None,
) -> str:
    """Master pipeline applied to Social Agent texts:
      1. Strips meta-prefixes, chat email-headers ('Subject:', 'Dear ...' on chat apps), & stutters
      2. Deduplicates repeated sentences/ideas
      3. Enforces proportional conciseness ('প্রয়োজন যতটুকু ততটুকুই লিখবে')
      4. Injects natural context-aware emojis by default (`emoji_by_default = True`)
    """
    cfg = config if isinstance(config, dict) else load_social_agent_config()
    clean = str(text or "").strip()
    if not clean:
        return ""

    plat = (platform or "whatsapp").strip().lower()
    is_email = plat in ("gmail", "email", "mail")
    is_chat = (not is_post) and (not is_email)

    if is_chat:
        # Strip accidental email headers on instant-messaging apps
        clean = re.sub(r"(?im)^subject\s*:.*$", "", clean).strip()
        clean = re.sub(r"(?im)\n*(?:best regards|warm regards|sincerely|ইতি|বিনীত)[,\s]*.*$", "", clean).strip()

    # Determine proportional sentence & character budget ("প্রয়োজন যতটুকু ততটুকুই লিখবে")
    seed_ref = (topic or clean).strip()
    wants_detailed = any(
        k in seed_ref.lower()
        for k in ("বিস্তারিত", "বড় করে", "বড় করে", "লম্বা", "detailed", "long", "full paragraph", "explain")
    )
    word_count = len(seed_ref.split())

    if is_post:
        if plat in ("x", "twitter"):
            max_sent, max_ch = (3, 255)
        else:
            max_sent, max_ch = ((6, 700) if wants_detailed else (4, 420))
    elif is_email:
        max_sent, max_ch = ((6, 900) if wants_detailed else (4, 480))
    else:
        # Instant messaging (WhatsApp / Messenger / Instagram / Telegram): crisp & human!
        if wants_detailed:
            max_sent, max_ch = (5, 500)
        elif word_count <= 6:
            max_sent, max_ch = (2, 165)
        else:
            max_sent, max_ch = (3, 270)

    if cfg.get("deduplicate_sentences", True) or cfg.get("concise_mode", True):
        if not cfg.get("concise_mode", True):
            max_sent, max_ch = (12, 2000)
        clean = deduplicate_and_trim_sentences(clean, max_sentences=max_sent, max_chars=max_ch)

    return ensure_smart_social_emojis(clean, platform=plat, recipient=recipient, config=cfg)


# ── Outbound Anti-Duplicate Ledger (Never Send the Same Message Repeatedly!) ─

class SocialOutboundDeduplicator:
    """Thread-safe rolling ledger preventing identical or near-identical outbound
    messages/posts from being sent repeatedly to the same recipient/platform."""

    def __init__(self, max_entries: int = 256):
        self._lock = threading.Lock()
        self._history: list[dict[str, Any]] = []
        self._max_entries = max_entries

    @staticmethod
    def _norm_recipient(rec: str) -> str:
        s = re.sub(r"\s+", " ", str(rec or "").strip().lower())
        digits = re.sub(r"\D+", "", s)
        if len(digits) >= 8 and digits == re.sub(r"[\s+\-()]", "", s):
            return f"phone:{digits[-10:]}"
        return s

    @staticmethod
    def _norm_body(body: str) -> str:
        return _norm_sentence_for_dedup(body)

    def check_and_record(
        self,
        platform: str,
        recipient: str,
        message: str,
        cooldown_sec: float | None = None,
        allow_repeat: bool = False,
    ) -> tuple[bool, str]:
        """Return `(allowed_to_send, block_reason_if_false)`."""
        cfg = load_social_agent_config()
        if allow_repeat or not cfg.get("prevent_duplicate_outbound", True):
            return True, ""

        cd = float(cfg.get("duplicate_cooldown_sec", 300.0) if cooldown_sec is None else cooldown_sec)
        if cd <= 0:
            return True, ""

        plat = (platform or "whatsapp").strip().lower()
        r_key = self._norm_recipient(recipient or "public_feed")
        b_norm = self._norm_body(message)
        if not b_norm:
            return True, ""

        now = time.monotonic()
        with self._lock:
            self._history = [h for h in self._history if (now - h["ts"]) <= max(cd, 600.0)]
            for item in reversed(self._history):
                if item["platform"] != plat or item["recipient"] != r_key:
                    continue
                age = now - item["ts"]
                if age > cd:
                    continue
                prev = item["body"]
                same = (b_norm == prev) or (
                    len(b_norm) >= 8
                    and len(prev) >= 8
                    and difflib.SequenceMatcher(None, b_norm, prev).ratio() >= 0.90
                )
                if same:
                    return (
                        False,
                        f"Duplicate Guard: একই মেসেজ একটু আগেই ({int(age)}s আগে) '{recipient}'-কে পাঠানো হয়েছে — "
                        "বারবার একই মেসেজ পাঠানো স্বয়ংক্রিয়ভাবে আটকানো হয়েছে।",
                    )

            self._history.append({
                "platform": plat,
                "recipient": r_key,
                "body": b_norm,
                "ts": now,
            })
            if len(self._history) > self._max_entries:
                self._history = self._history[-self._max_entries:]
        return True, ""

    def clear(self) -> None:
        with self._lock:
            self._history.clear()


OUTBOUND_DEDUPLICATOR = SocialOutboundDeduplicator()


def user_explicitly_requested_repeat(text: str) -> bool:
    """Return True only if the user explicitly asked to resend/repeat a message."""
    low = str(text or "").lower()
    return any(
        p in low
        for p in (
            "আবার পাঠাও", "পুনরায় পাঠাও", "পুনরায় পাঠাও", "আরেকবার পাঠাও", "রিসেন্ড",
            "send again", "resend", "send it again", "repeat the message",
        )
    )


# ── Strict 3-Lock Social Instruction Firewall ────────────────────────────────
# Guarantees:
#   1. বিনা কারণে কাউকে মেসেজ দেবে না (No unsolicited / uninstructed messaging)
#   2. বিনা কারণে কোন মেসেজ ডিলেট করবে না (No uninstructed message deletion)
#   3. কখনো পোস্ট করবে না যতক্ষণ না পর্যন্ত নির্দেশনা দেয়া হচ্ছে (No uninstructed posting)

_PLACEHOLDER_RECIPIENTS = frozenset({
    "", "none", "null", "undefined", "unknown", "n/a", "recipient", "receiver",
    "contact", "user", "someone", "anyone", "friend_name", "test_recipient",
    "all", "everyone", "*",
})

_OTP_SECRET_LEAK_RE = re.compile(
    r"(?i)\b(?:otp|one[\-\s]?time\s+password|verification\s+code|security\s+code|login\s+code|গোপন\s*পিন|ভেরিফিকেশন\s*কোড)\b.*?\b\d{4,8}\b"
)

_POST_INTENT_KEYWORDS = (
    "পোস্ট", "পাবলিশ", "শেয়ার", "শেয়ার", "স্ট্যাটাস", "টুইট", "আপলোড", "রিল", "স্টোরি",
    "post", "publish", "share", "tweet", "upload", "story", "reel", "status",
)

_DELETE_INTENT_KEYWORDS = (
    "ডিলিট", "মুছে", "মুছুন", "মুছো", "আনসেন্ড", "রিমুভ", "কেটে দাও", "তুলে নাও", "বাতিল",
    "delete", "unsend", "remove", "erase", "retract", "discard", "হটাও", "डिलीट", "हटाओ",
)

_SEND_INTENT_KEYWORDS = (
    "পাঠাও", "পাঠিয়ে", "পাঠিয়ে", "পাঠান", "মেসেজ দাও", "মেসেজ কর", "মেসেজ পাঠাও",
    "লিখে দাও", "লিখো", "লেখো", "বলো", "জানাও", "জানিয়ে", "জানিয়ে", "রিপ্লাই", "উত্তর দাও",
    "ইমেইল কর", "মেইল কর", "মেইল পাঠাও", "নক দাও", "শুভেচ্ছা জানাও", "উইশ কর", "শিডিউল", "পরে পাঠাও",
    "send", "message", "text ", "reply", "tell ", "inform", "notify", "write to", "schedule",
    "dm ", "email", "mail ", "wish ", "ping ", "भेजो", "मैसेज", "बताओ",
)

_PASSIVE_READ_ONLY_KEYWORDS = (
    "পড়ো", "পড়ো", "দেখো", "চেক", "কে মেসেজ", "কী মেসেজ", "কি মেসেজ", "ইনবক্স", "খোলো", "ওপেন",
    "read", "check", "inbox", "unread", "open", "show", "who messaged", "any message",
    "weather", "আবহাওয়া", "সময়", "কয়টা বাজে",
)


def classify_social_operation(tool_name: str, args: dict | None) -> str:
    """Classify `(tool_name, args)` into `'publish'`, `'delete'`, `'send'`, `'edit'`, or `'safe'`."""
    a = args or {}
    act = str(a.get("action") or "").strip().lower()

    if tool_name == "social_post_agent":
        if act in ("publish", "post", "share"):
            return "publish"
        return "safe"

    if tool_name == "connected_app":
        if act in (
            "publish", "publish_post", "post", "create_post", "share",
            "tweet", "upload", "story", "reel", "status_post", "comment",
            "reply_post", "broadcast",
        ):
            return "publish"
        if act in ("delete", "delete_message", "unsend", "remove_message"):
            return "delete"
        if act in ("send", "message", "dm", "chat", "reply", "smart_reply", "compose"):
            return "send"
        if act in ("edit", "edit_message"):
            return "edit"
        return "safe"

    if tool_name == "send_message":
        if act in ("", "send", "reply", "smart_reply", "dm"):
            return "send"
        if act in ("delete", "delete_message", "unsend", "remove_message"):
            return "delete"
        if act in ("edit", "edit_message"):
            return "edit"
        return "safe"

    if tool_name == "schedule_message":
        if act in ("", "schedule"):
            return "send"
        return "safe"

    if tool_name == "gmail":
        if act in ("", "send", "compose", "reply"):
            return "send"
        if act in ("delete", "remove"):
            return "delete"
        return "safe"

    return "safe"


def check_social_instruction_gate(
    tool_name: str,
    args: dict | None,
    user_transcript: str = "",
    is_token_redemption: bool = False,
) -> tuple[bool, str]:
    """Enforce the 3 Mandatory Social Safety Locks before executing any social tool:
      1. Never message anyone without valid recipient, reason, & explicit send instruction.
      2. Never delete any message without explicit delete instruction (and never mass-delete).
      3. Never publish/post anything unless explicitly instructed by the user.

    Returns `(allowed, block_message)`.
    """
    op = classify_social_operation(tool_name, args)
    if op == "safe":
        return True, ""

    cfg = load_social_agent_config()
    a = args or {}
    utxt = str(user_transcript or "").strip()
    utxt_low = utxt.lower()

    # ── Structural Sanity Checks (Always active, even in headless calls) ─────
    if op == "send":
        raw_rec = a.get("receivers")
        if isinstance(raw_rec, (list, tuple)) and raw_rec:
            rec_str = ", ".join(str(x).strip() for x in raw_rec if str(x).strip())
        else:
            rec_str = str(
                a.get("receiver") or a.get("to") or a.get("recipient")
                or a.get("contact") or a.get("phone") or a.get("username") or ""
            ).strip()
        if rec_str.lower() in _PLACEHOLDER_RECIPIENTS:
            return (
                False,
                "⛔ Social Safety Guard: বিনা কারণে বা অনির্দিষ্ট প্রাপককে মেসেজ পাঠানো সম্পূর্ণ নিষিদ্ধ। অনুগ্রহ করে সঠিক ব্যক্তির নাম বা নম্বর বলুন।",
            )
        msg_body = str(
            a.get("message_text") or a.get("message") or a.get("text")
            or a.get("body") or a.get("topic") or ""
        ).strip()
        if op == "send" and str(a.get("action") or "send").lower() != "smart_reply" and not msg_body:
            return (
                False,
                "⛔ Social Safety Guard: খালি বা কারণবিহীন মেসেজ পাঠানো নিষিদ্ধ। কী বিষয়ে মেসেজ পাঠাতে চান তা উল্লেখ করুন।",
            )
        if _OTP_SECRET_LEAK_RE.search(msg_body):
            return (
                False,
                "⛔ Social Security Guard: গোপন OTP বা ভেরিফিকেশন কোড মেসেজে ফরওয়ার্ড করা নিরাপত্তার স্বার্থে ব্লক করা হয়েছে।",
            )

    elif op == "delete":
        rec_del = str(a.get("receiver") or a.get("contact") or a.get("to") or "").strip().lower()
        if rec_del in ("all", "everyone", "*"):
            return (
                False,
                "⛔ Social Safety Guard: একসাথে সব চ্যাটের মেসেজ ডিলিট করা নিষিদ্ধ। নির্দিষ্ট ব্যক্তির চ্যাট উল্লেখ করুন।",
            )

    elif op == "publish":
        has_payload = any(
            str(a.get(k) or "").strip()
            for k in ("message", "caption", "text", "topic", "query", "media_path", "file", "project")
        )
        if not has_payload:
            return (
                False,
                "⛔ Social Safety Guard: খালি বা অনির্দিষ্ট পোস্ট পাবলিশ করা নিষিদ্ধ।",
            )

    # If the user just redeemed a single-use cryptographic confirmation token (`confirm=True`),
    # they explicitly approved the exact pending action card!
    if is_token_redemption or not utxt:
        return True, ""

    # ── Live User-Instruction Intent Verification ────────────────────────────
    if op == "publish" and cfg.get("require_explicit_post_instruction", True):
        if not any(kw in utxt_low for kw in _POST_INTENT_KEYWORDS):
            return (
                False,
                "⛔ Social Safety Guard: আপনার স্পষ্ট নির্দেশনা ছাড়া সোশ্যাল মিডিয়ায় কোনো কিছু পোস্ট বা শেয়ার করা সম্পূর্ণ নিষিদ্ধ। "
                "(Prepared as draft only until you instruct to post.)",
            )

    if op == "delete" and cfg.get("require_explicit_delete_instruction", True):
        if not any(kw in utxt_low for kw in _DELETE_INTENT_KEYWORDS):
            return (
                False,
                "⛔ Social Safety Guard: আপনার স্পষ্ট ডিলিট/আনসেন্ড নির্দেশনা ছাড়া কোনো মেসেজ মুছে ফেলা হবে না।",
            )

    if op == "send" and cfg.get("require_explicit_send_instruction", True):
        has_send_kw = any(kw in utxt_low for kw in _SEND_INTENT_KEYWORDS)
        has_passive_only = any(pk in utxt_low for pk in _PASSIVE_READ_ONLY_KEYWORDS)
        if not has_send_kw and has_passive_only:
            return (
                False,
                "⛔ Social Safety Guard: আপনি শুধুমাত্র মেসেজ দেখতে বা অ্যাপ খুলতে বলেছেন—বিনা নির্দেশনায় কাউকে মেসেজ পাঠানো ব্লক করা হয়েছে।",
            )

    return True, ""


# ── Dual-Engine Cloud LLM Caller & Intelligent Reply/Post Generators ─────────

def call_social_google_groq_llm(
    system: str,
    user: str,
    media_path: str = "",
) -> str:
    """Unified Google Gemini (Primary + Vision) <-> Groq API Engine for Social Posts,
    Folder-File Captions, Contextual Smart Replies, Messaging, and Email Drafting (`v2.0.0`)."""
    mpath = Path(media_path) if media_path else None
    has_image = bool(mpath and mpath.is_file() and mpath.suffix.lower() in _IMAGE_EXTS)
    try:
        from core.privacy import is_enabled
        cloud_vision_allowed = is_enabled("cloud_vision")
    except Exception:
        cloud_vision_allowed = False

    if has_image and mpath is not None and cloud_vision_allowed:
        try:
            import api_keys

            img_bytes = mpath.read_bytes()
            if 64 < len(img_bytes) <= 15 * 1024 * 1024:
                _ext_mime = {
                    ".png": "image/png",
                    ".webp": "image/webp",
                    ".gif": "image/gif",
                    ".bmp": "image/bmp",
                }
                mime_t = _ext_mime.get(mpath.suffix.lower(), "image/jpeg")
                try:
                    from google.genai import types as gtypes
                    part_img = gtypes.Part.from_bytes(data=img_bytes, mime_type=mime_t)
                except Exception:
                    class _InlineData:
                        def __init__(self, d: bytes, m: str):
                            self.data = d
                            self.mime_type = m
                    class _PartShim:
                        def __init__(self, d: bytes, m: str):
                            self.inline_data = _InlineData(d, m)
                    part_img = _PartShim(img_bytes, mime_t)
                full_q = (
                    f"{system}\n\n{user}\n\n"
                    "Analyze the attached image carefully and craft a concise, authentic response "
                    "with fitting emojis and zero repetition."
                )
                try:
                    from core.privacy import is_enabled
                    if not is_enabled("cloud_vision"):
                        raise PermissionError("cloud_vision consent was revoked")
                except PermissionError:
                    raise
                except Exception:
                    raise PermissionError("cloud_vision consent is unavailable")
                v_resp = api_keys.vision_generate(
                    "gemini-3.8-flash",
                    [part_img, full_q],
                    fallback_model="gemini-3.6-flash",
                )
                v_txt = str(getattr(v_resp, "text", "") or "").strip()
                if v_txt:
                    return v_txt
        except Exception:
            pass

    def _try_google() -> str:
        try:
            import api_keys
            if api_keys.get_all_keys():
                resp = api_keys.generate_text(
                    "gemini-3.5-flash-lite",
                    user,
                    system_instruction=system,
                )
                return str(getattr(resp, "text", "") or "").strip()
        except Exception:
            pass
        return ""

    def _try_groq() -> str:
        try:
            import providers as _prov
            pcfg = _prov.load_config()
            if (pcfg.get("groq_api_key") or "").strip():
                gresp = _prov.grok_chat(user, system_instruction=system, timeout=25.0)
                return str(getattr(gresp, "text", "") or "").strip()
        except Exception:
            pass
        return ""

    prefer_groq_first = False
    try:
        import providers as _prov
        pcfg = _prov.load_config()
        prefer_groq_first = (pcfg.get("agent_brain") == "groq" and bool((pcfg.get("groq_api_key") or "").strip()))
    except Exception:
        prefer_groq_first = False

    chain = (_try_groq, _try_google) if prefer_groq_first else (_try_google, _try_groq)
    for fn in chain:
        out = fn()
        if out:
            return out
    return ""


def draft_contextual_reply(
    incoming_context: str,
    recipient: str = "",
    platform: str = "whatsapp",
    instruction: str = "",
    language: str = "",
) -> str:
    """Read the incoming conversation snippet (`incoming_context`) and craft an
    intelligent, human-like, concise, non-repetitive reply with natural emojis."""
    ctx_clean = str(incoming_context or "").strip()
    inst_clean = str(instruction or "").strip()
    rec_clean = str(recipient or "").strip()
    combined = f"{inst_clean} {ctx_clean} {rec_clean}"

    raw_lang = (language or "").strip().lower()
    if raw_lang.startswith("bn") or raw_lang in ("bangla", "bengali", "বাংলা"):
        lang = "bn"
    elif raw_lang.startswith("hi") or raw_lang in ("hindi", "हिन्दी", "हिंदी"):
        lang = "hi"
    elif raw_lang.startswith("en") or raw_lang in ("english", "eng"):
        lang = "en"
    elif re.search(r"[\u0980-\u09FF]", combined):
        lang = "bn"
    elif re.search(r"[\u0904-\u0939\u0958-\u0961]", combined):
        lang = "hi"
    else:
        lang = "en"

    respectful = any(
        h in combined.lower()
        for h in ("মামা", "চাচা", "স্যার", "বস", "আঙ্কেল", "আন্টি", "মা", "বাবা", "আপনি", "mama", "sir", "boss", "uncle")
    )
    tone_hint = (
        "Use respectful honorific pronouns ('আপনি' in Bangla / 'आप' in Hindi / polite tone)."
        if respectful
        else "Use warm, natural friendly tone ('তুমি' in Bangla / 'तुम' in Hindi / warm casual)."
    )
    lang_map = {
        "bn": "Write STRICTLY in fluent natural Bengali script (বাংলা). NEVER output Devanagari.",
        "hi": "Write STRICTLY in fluent natural Hindi Devanagari script (हिन्दी).",
        "en": "Write in clear, natural conversational English.",
    }
    sys_prompt = (
        "You are Sonu AI's Intelligent Social Reply Specialist. "
        f"{lang_map[lang]} {tone_hint} "
        "CRITICAL RULES:\n"
        "1. Include 1-2 natural, context-fitting emojis.\n"
        "2. Write ONLY as much as needed (1-2 short sentences max). NEVER repeat the sender's words back verbatim and NEVER repeat sentences.\n"
        "3. Return ONLY the ready-to-send reply text (no quotes, no labels)."
    )
    user_prompt = (
        f"Platform: {platform}\n"
        f"Contact: {rec_clean or 'Contact'}\n"
        f"Recent Incoming Messages:\n{ctx_clean[:900]}\n"
        f"User's Reply Guidance: {inst_clean or 'Reply naturally and helpfully to their latest message.'}\n"
    )
    raw = call_social_google_groq_llm(system=sys_prompt, user=user_prompt).strip()
    if raw:
        has_deva = bool(re.search(r"[\u0904-\u0939\u0958-\u0961]", raw))
        if not (lang == "bn" and (has_deva or not re.search(r"[\u0980-\u09FF]", raw))):
            return optimize_social_message_text(raw, platform=platform, recipient=rec_clean, topic=inst_clean)

    # Smart offline fallback
    if lang == "bn":
        if inst_clean and re.search(r"[\u0980-\u09FF]", inst_clean):
            fb = inst_clean
        elif respectful:
            fb = "আপনার মেসেজটি পেয়েছি, অসংখ্য ধন্যবাদ। আমি বিষয়টি দেখে জানাচ্ছি"
        else:
            fb = "তোমার মেসেজটা পেয়েছি, একটু পরেই বিস্তারিত জানাচ্ছি"
    elif lang == "hi":
        fb = inst_clean if (inst_clean and re.search(r"[\u0900-\u097F]", inst_clean)) else "आपका संदेश मिल गया, धन्यवाद! मैं जल्द ही बताता हूँ"
    else:
        fb = inst_clean if inst_clean else "Got your message, thank you! I will get back to you shortly"
    return optimize_social_message_text(fb, platform=platform, recipient=rec_clean, topic=inst_clean)


def _generate_social_copy(
    platform: str,
    title: str,
    brief: str,
    media_path: str = "",
    contract_context: str = "",
) -> dict[str, str]:
    """Use Google Gemini (Primary + Folder Image Vision) <-> Groq API to craft
    concise, non-repetitive, emoji-rich Bangla, Hindi, or English social copy + hashtags."""
    combined_txt = f"{title} {brief}"
    has_bn = bool(re.search(r"[\u0980-\u09FF]", combined_txt)) or any(
        w in combined_txt.lower() for w in ("bangla", "bengali", "বাংলা")
    )
    has_hi = (not has_bn) and (
        bool(re.search(r"[\u0904-\u0939\u0958-\u0961]", combined_txt))
        or any(w in combined_txt.lower() for w in ("hindi", "हिन्दी", "हिंदी"))
    )
    if has_bn:
        lang_hint = "Write the main caption in fluent emotional Bengali script (বাংলা)"
    elif has_hi:
        lang_hint = "Write the main caption in fluent natural Hindi Devanagari script (हिन्दी)"
    else:
        lang_hint = "Write the main caption in engaging natural English"

    plat_clean = (platform or "facebook").strip().lower()
    sys_prompt = (
        "You are Sonu AI Agent's Dedicated Social Media Specialist (powered by Google Gemini + Groq). "
        "Craft authentic, concise, high-impact social media captions and hashtags. "
        "RULES: (1) MUST include natural fitting emojis in the caption by default; "
        "(2) Write ONLY as much as needed (2-3 crisp sentences, zero repeated sentences or filler); "
        "(3) Return ONLY valid JSON: {\"caption\": \"...\", \"hashtags\": \"#tag1 #tag2 ...\", \"hook\": \"...\"}."
    )
    user_prompt = (
        f"Platform: {plat_clean}\n"
        f"Topic / Title: {title}\n"
        f"Details / Brief: {brief}\n"
        f"{contract_context}\n"
        f"Attached Folder Media: {Path(media_path).name if media_path else 'None'}\n"
        f"Instruction: {lang_hint}. Keep it vivid, concise, non-repetitive, and emoji-enriched."
    )

    raw_txt = call_social_google_groq_llm(
        system=sys_prompt,
        user=user_prompt,
        media_path=media_path,
    )

    if raw_txt and "{" in raw_txt and "}" in raw_txt:
        try:
            j_str = raw_txt[raw_txt.find("{"):raw_txt.rfind("}") + 1]
            parsed = json.loads(j_str)
            if isinstance(parsed, dict) and parsed.get("caption"):
                cap_clean = optimize_social_message_text(
                    str(parsed["caption"]).strip(),
                    platform=plat_clean,
                    topic=brief or title,
                    is_post=True,
                )
                return {
                    "caption": cap_clean,
                    "hashtags": str(parsed.get("hashtags") or "").strip(),
                    "hook": str(parsed.get("hook") or title).strip(),
                }
        except Exception:
            pass

    if has_bn:
        base_cap = brief.strip() if re.search(r"[\u0980-\u09FF]", brief) else f"✨ {title} — হৃদয়ের গভীর অনুভূতি ও ভালোবাসায় সাজানো একটি মুহূর্ত। 🌸❤️"
        tags = "#ভালোবাসা #বাংলা #অনুভূতি #স্মৃতি #SonuCreative"
    elif has_hi:
        base_cap = brief.strip() if re.search(r"[\u0900-\u097F]", brief) else f"✨ {title} — दिल की गहराइयों और रचनात्मकता से सजा एक खास पल। 🌸❤️"
        tags = "#हिन्दी #रचनात्मकता #प्रेरणा #SonuCreative"
    else:
        base_cap = brief.strip()[:280] if brief.strip() else f"✨ {title} — crafted with passion, clarity, and creative vision. 🌟"
        tags = "#Inspiration #Creative #Moments #Vision"

    cap = optimize_social_message_text(base_cap, platform=plat_clean, topic=brief or title, is_post=True)
    return {"caption": cap, "hashtags": tags, "hook": title}


def prepare_social_campaign(
    project: dict,
    ws: Path,
    media_rel_or_abs: str = "",
    platform: str = "facebook",
    log: Callable[[str], None] = lambda _m: None,
) -> list[str]:
    """Run the Dedicated Social Media Agent (`Google Gemini + Groq`) inside `ws` to prepare
    a ready-to-approve post package (`POST_PREVIEW.txt` + `SOCIAL_POST_READY.json`).
    NEVER auto-publishes — awaits explicit user instruction & confirmation!"""
    ws.mkdir(parents=True, exist_ok=True)
    title = str(project.get("title") or "Social Post").strip()
    intro = str(project.get("intro") or "").strip()
    latest_instruction = str(project.get("last_task") or project.get("task") or "").strip()
    if latest_instruction and latest_instruction not in intro:
        intro = f"{intro}\n\nLatest user instruction (verbatim):\n{latest_instruction}".strip()
    contract_context = ""
    task_contract = project.get("_task_contract")
    if isinstance(task_contract, dict):
        try:
            from core.studio.task_contract import format_contract_prompt
            contract_context = format_contract_prompt(task_contract)
        except Exception:
            contract_context = ""
    plat = (platform or str(project.get("target_platform") or "facebook")).strip().lower()

    media_abs = ""
    if media_rel_or_abs:
        cand = Path(media_rel_or_abs) if Path(media_rel_or_abs).is_absolute() else (ws / media_rel_or_abs)
        if cand.exists():
            media_abs = str(cand.resolve())
    if not media_abs:
        for fp_raw in (project.get("files") or []):
            fp_cand = Path(str(fp_raw))
            if fp_cand.exists() and fp_cand.is_file():
                media_abs = str(fp_cand.resolve())
                break
    if not media_abs:
        for ext in ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.mp4", "*.mov"):
            hits = sorted(ws.glob(ext))
            if hits:
                media_abs = str(hits[0].resolve())
                break

    log(f"📣 [Social Media Agent · Google Gemini + Groq] Crafting {plat.title()} post copy & hashtags…")
    copy_data = _generate_social_copy(
        plat,
        title,
        intro,
        media_path=media_abs,
        contract_context=contract_context,
    )
    full_post_text = f"{copy_data['caption']}\n\n{copy_data['hashtags']}".strip()

    pkg = {
        "agent": "DedicatedSocialPublishingAgent",
        "engine": "google+groq",
        "version": "2.0.0",
        "platform": plat,
        "title": title,
        "caption": copy_data["caption"],
        "hashtags": copy_data["hashtags"],
        "full_text": full_post_text,
        "media_path": media_abs,
        "status": "READY_AWAITING_USER_APPROVAL",
        "auto_published": False,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    json_p = ws / "SOCIAL_POST_READY.json"
    txt_p = ws / "POST_PREVIEW.txt"
    json_p.write_text(json.dumps(pkg, indent=2, ensure_ascii=False), encoding="utf-8")
    preview_doc = (
        f"=== {plat.upper()} POST PREVIEW (GOOGLE + GROQ · AWAITING YOUR PERMISSION) ===\n\n"
        f"{full_post_text}\n\n"
        f"Attached Media: {media_abs or 'Text-only post'}\n"
        f"Status: Ready — Say 'হ্যাঁ পাবলিশ করো' / 'Publish now' or click Approve in Sonu AI Agent to post!\n"
    )
    txt_p.write_text(preview_doc, encoding="utf-8")
    log(f"📣 [Social Media Agent] Post package ready in {txt_p.name} (awaiting explicit user approval).")
    return ["POST_PREVIEW.txt", "SOCIAL_POST_READY.json"]


def execute_approved_social_post(
    platform: str,
    message: str = "",
    media_path: str = "",
    project_workspace: str = "",
) -> str:
    """Publish a prepared or direct post via `connected_apps.publish_social_content`.
    Must ONLY be invoked from main Chief Sonu tool execution after `safety.needs_confirmation`
    AND `check_social_instruction_gate` pass!"""
    if project_workspace and not message:
        pkg_file = Path(project_workspace) / "SOCIAL_POST_READY.json"
        if pkg_file.exists():
            try:
                data = json.loads(pkg_file.read_text(encoding="utf-8"))
                message = str(data.get("full_text") or data.get("caption") or "").strip()
                media_path = media_path or str(data.get("media_path") or "").strip()
                platform = platform or str(data.get("platform") or "facebook").strip()
            except Exception:
                pass
    if message:
        message = optimize_social_message_text(message, platform=platform or "facebook", is_post=True)
    import connected_apps as _ca
    return _ca.publish_social_content(
        app=platform or "facebook",
        text=message,
        media_path=media_path,
    )
