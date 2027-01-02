"""Live-session language gate (default-language lock + explicit switch).

SonuAI's language policy allows only ``hi`` (fallback default), ``en`` and
``bn``. This module is the pure, testable core behind the Live chat rules:

* Only text in the *currently selected default language* is shown and
  acted on in the live conversation. Speech/text detected in any other
  language is skipped entirely.
* An explicit switch command ("now speak in English", "ভাষা পরিবর্তন করে
  হিন্দি করো", "अब हिंदी में बात करो") changes the default; afterwards the
  new language is the locked one.

Detection is deliberately conservative: ambiguous short Latin text returns
``"unknown"`` and is allowed through, while a clear script (Bengali /
Devanagari / any other script) or strong romanized keyword evidence in a
non-default language is rejected.
"""
from __future__ import annotations

import re

_ALLOWED = ("hi", "en", "bn")

# ISO codes handed to the Live SpeechConfig.
LIVE_LANGUAGE_CODES = {"bn": "bn-BD", "hi": "hi-IN", "en": "en-US"}

_BENGALI_RANGE = (0x0980, 0x09FF)
_DEVANAGARI_RANGE = (0x0900, 0x097F)
_OTHER_SCRIPT_RANGES = (
    (0x0600, 0x06FF),  # Arabic
    (0x0750, 0x077F),  # Arabic supplement
    (0x0590, 0x05FF),  # Hebrew
    (0x0400, 0x04FF),  # Cyrillic
    (0x0370, 0x03FF),  # Greek
    (0x4E00, 0x9FFF),  # Han
    (0x3040, 0x30FF),  # Hiragana/Katakana
    (0xAC00, 0xD7AF),  # Hangul syllables
    (0x0E00, 0x0E7F),  # Thai
    (0x0B80, 0x0BFF),  # Tamil
    (0x0A80, 0x0AFF),  # Gujarati
    (0x0A00, 0x0A7F),  # Gurmukhi
    (0x0C80, 0x0CFF),  # Kannada
    (0x0C00, 0x0C7F),  # Telugu
    (0x0D00, 0x0D7F),  # Malayalam
    (0x1000, 0x109F),  # Myanmar
    (0x1780, 0x17FF),  # Khmer
    (0x10A0, 0x10FF),  # Georgian
)

_EN_STOPWORDS = frozenset({
    "the", "is", "are", "you", "your", "please", "thanks", "thank",
    "hello", "hi", "what", "how", "can", "could", "would", "should",
    "and", "for", "with", "this", "that", "have", "has", "will",
    "now", "today", "good", "morning", "evening", "tell", "me",
    "about", "open", "play", "song", "video", "make", "create",
    # v3.2.9: pronouns/auxiliaries + "name" — without these, plain
    # English like "my name is rahul" scored a single hit and came
    # back "unknown" (lock kept Hindi). Romanized bn/hi use distinct
    # tokens (nam/naam), so these cannot steal their detections.
    "my", "mine", "i", "am", "was", "were", "been", "do", "does", "did",
    "he", "she", "they", "we", "it", "name", "want", "know", "like",
    "very", "just", "also",
})
# Romanized Bengali (Banglish) keywords — distinctive enough that two hits
# outweigh generic English stopwords.
_BN_ROMANIZED = frozenset({
    "ami", "amake", "amar", "tumi", "tomake", "tomar", "apni", "apnake",
    "kemon", "kothay", "keno", "kivabe", "kivabe", "kore", "koro", "korun",
    "ache", "bhalo", "valo", "dhonnobad", "assalamu", "assalam", "obossoi",
    "ekhon", "naa", "hobe", "bolo", "bolun", "bolchi", "bujhi", "bujhlam",
    "accha", "acha", "se", "ora", "eder", "amader", "tomader",
})
_BN_ROMANIZED_STRONG = frozenset({
    "kemon", "kivabe", "kothay", "dhonnobad", "assalamu", "amake", "tomake",
})
_HI_ROMANIZED = frozenset({
    "mujhe", "mera", "meri", "mere", "kya", "kaise", "kyun", "kyon",
    "nahi", "kijiye", "kar", "karo", "aap", "tum", "main", "mein",
    "raha", "rahi", "rahe", "bahut", "shukriya", "dhanyavaad", "namaste",
    "kaun", "kahan", "batao", "samajh", "accha", "theek", "hai",
})
_HI_ROMANIZED_STRONG = frozenset({
    "mujhe", "kaise", "shukriya", "dhanyavaad", "namaste", "kijiye",
})

_TOKEN_RE = re.compile(r"[a-z']+")


def _script_counts(text: str) -> tuple[int, int, int, int]:
    """Return (bengali, devanagari, other_script, latin) letter counts."""
    bn = hi = other = latin = 0
    for ch in text:
        code = ord(ch)
        if _BENGALI_RANGE[0] <= code <= _BENGALI_RANGE[1]:
            bn += 1
        elif _DEVANAGARI_RANGE[0] <= code <= _DEVANAGARI_RANGE[1]:
            hi += 1
        elif ("a" <= ch.lower() <= "z") and code < 128:
            latin += 1
        elif ch.isalpha() and any(lo <= code <= hi_ for lo, hi_ in _OTHER_SCRIPT_RANGES):
            other += 1
    return bn, hi, other, latin


def detect_text_language(text: str) -> str:
    """Return ``hi`` | ``en`` | ``bn`` | ``other`` | ``unknown`` for `text`."""
    raw = str(text or "").strip()
    if not raw:
        return "unknown"
    bn, hi, other, latin = _script_counts(raw)
    letters = bn + hi + other + latin
    if letters == 0:
        return "unknown"

    # A dominant non-Latin script decides the language outright.
    for count, code in ((bn, "bn"), (hi, "hi"), (other, "other")):
        if count >= 2 and count >= 0.5 * letters:
            return code

    if latin == 0:
        return "unknown"

    tokens = _TOKEN_RE.findall(raw.lower())
    if not tokens:
        return "unknown"
    en_hits = sum(1 for t in tokens if t in _EN_STOPWORDS)
    bn_hits = sum(1 for t in tokens if t in _BN_ROMANIZED)
    hi_hits = sum(1 for t in tokens if t in _HI_ROMANIZED)
    bn_strong = any(t in _BN_ROMANIZED_STRONG for t in tokens)
    hi_strong = any(t in _HI_ROMANIZED_STRONG for t in tokens)

    if bn_hits >= 2 and bn_hits > en_hits and bn_hits >= hi_hits:
        return "bn"
    if hi_hits >= 2 and hi_hits > en_hits and hi_hits > bn_hits:
        return "hi"
    if bn_strong and en_hits == 0:
        return "bn"
    if hi_strong and en_hits == 0:
        return "hi"
    if en_hits >= 2:
        return "en"
    if bn_hits == 1 and en_hits == 0 and len(tokens) <= 4:
        return "bn"
    if hi_hits == 1 and en_hits == 0 and len(tokens) <= 4:
        return "hi"
    return "unknown"


def text_matches_language(text: str, default_lang: str) -> bool:
    """True when `text` may be shown/acted on under the default-language lock."""
    default = str(default_lang or "").strip().lower()
    if default not in _ALLOWED:
        default = "hi"
    detected = detect_text_language(text)
    if detected == "unknown":
        return True
    return detected == default


# ── Explicit language-switch commands ───────────────────────────────────────
# Ordered by specificity; the earliest-occurring alias in the text wins.
_SWITCH_ALIASES: tuple[tuple[str, str], ...] = (
    ("english", "en"), ("angrezi", "en"), ("angrezii", "en"),
    ("ইংরেজি", "en"), ("ইংরেজী", "en"), ("ইংলিশ", "en"), ("ইংরেজিতে", "en"),
    ("अंग्रेज़ी", "en"), ("अंग्रेजी", "en"), ("इंग्लिश", "en"), ("इंग्लिश में", "en"),
    ("hindi", "hi"), ("হিন্দি", "hi"), ("হিন্দী", "hi"), ("হিন্দিতে", "hi"),
    ("हिंदी", "hi"), ("हिन्दी", "hi"),
    ("bengali", "bn"), ("bangla", "bn"), ("বাংলা", "bn"), ("বাংলায়", "bn"),
    ("বাঙালি", "bn"), ("বাংলাতে", "bn"), ("बंगाली", "bn"), ("বাংলা ভাষা", "bn"),
)

_SWITCH_INTENT_TOKENS = (
    "switch", "change", "speak", "talk", "reply", "respond", "language",
    "lang", "from now", "now speak", "now talk",
    "পরিবর্তন", "বদল", "পাল্টা", "কথা বলো", "কথা বলুন",
    "বলো", "বলুন", "এখন থেকে", "ভাষার মডেল",
    "बदल", "बात करो", "में बात", "से बात", "बोलो", "अब से",
)


# v3.2.7: bare "say" tokens are too generic to flip the lock alone
# ("বাংলা গান বাজাও বলো" = "play a Bengali song, tell me" — not a
# switch). With only a bare-say intent, require a locative language
# form ("হিন্দিতে বলো" = "say it in Hindi"). Compound intents such as
# "কথা বলো" count as strong. The bare word ভাষা/भाषा was likewise
# removed from the intent list: "what is বাংলা ভাষা" must not switch.
_BARE_SAY_TOKENS = frozenset({"বলো", "বলুন", "बोलो"})
_LOCATIVE_SWITCH_ALIASES = frozenset({
    "ইংরেজিতে", "হিন্দিতে", "বাংলায়", "বাংলাতে", "इंग्लिश में",
})


def detect_language_switch(text: str) -> str | None:
    """Return the target language code when `text` asks to switch, else None.

    Requires both a language name (English/Hindi/Bengali in Latin, Bengali
    or Devanagari script) *and* a switch/speak intent token, so merely
    discussing a language does not flip the lock.
    """
    raw = str(text or "")
    if not raw.strip():
        return None
    lowered = raw.lower()
    matched_intents = [
        token for token in _SWITCH_INTENT_TOKENS
        if token in lowered or token in raw
    ]
    if not matched_intents:
        return None
    best: tuple[int, str, str] | None = None
    for alias, code in _SWITCH_ALIASES:
        pos = lowered.find(alias) if alias == alias.lower() and alias.isascii() else raw.find(alias)
        if pos < 0:
            continue
        # v3.2.7: at equal positions the LONGEST alias wins, so the
        # locative "হিন্দিতে" beats the base form "হিন্দি" it contains
        # (the bare-say gate below depends on that distinction).
        if (best is None or pos < best[0]
                or (pos == best[0] and len(alias) > len(best[2]))):
            best = (pos, code, alias)
    if best is None:
        return None
    if set(matched_intents) <= _BARE_SAY_TOKENS:
        if best[2] not in _LOCATIVE_SWITCH_ALIASES:
            return None
    return best[1]


def live_language_code(default_lang: str) -> str:
    """SpeechConfig language code for the selected default language."""
    code = str(default_lang or "").strip().lower()
    return LIVE_LANGUAGE_CODES.get(code, LIVE_LANGUAGE_CODES["hi"])
