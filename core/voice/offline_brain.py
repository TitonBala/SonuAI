"""Local offline responder — memory-grounded template intelligence.

Used when Gemini Live (and the REST fallback) are unreachable, e.g. in
airplane mode. Answers come from the user's own long-term memory
(``memory_manager``), the rolling conversation context, and a small set
of built-in intent handlers (time/date, simple math, greetings, jokes,
help, remember/forget). Returns ``None`` when it has no grounded answer
— the caller then queues the message for delivery on reconnect.

This is deliberately NOT an LLM (project policy bans local LLM runtimes):
it answers honestly from stored facts and says so when it does not know.
Never raises.
"""

from __future__ import annotations

import ast
import re
from datetime import datetime

_STOPWORDS = {
    # English
    "what", "when", "where", "who", "which", "why", "how", "tell", "please",
    "the", "is", "are", "was", "were", "do", "does", "did", "you", "your",
    "sonu", "me", "my", "mine", "show", "say", "saying", "said",
    # Bengali
    "আমি", "আমার", "আমাকে", "আমায়", "আপনি", "আপনার", "তুমি", "তোমার",
    "কী", "কি", "কে", "কোথায়", "কখন", "কেন", "কীভাবে", "হয়", "হচ্ছে",
    "আছে", "বলো", "বলুন", "বলেছি", "বলেছিলাম", "মনে", "রেখেছো",
    # Hindi
    "मेरा", "मेरी", "मुझे", "आप", "आपका", "आपकी", "क्या", "कौन", "कहाँ",
    "कब", "कैसे", "है", "हैं", "था", "थी", "बताओ", "बताइए", "बताया",
}

_SKIP_LEAF_KEYS = {
    "ts", "timestamp", "updated_at", "created_at", "modified_at",
    "path", "hash", "count", "_rev",
}


def _lang_code(lang: str | None) -> str:
    code = str(lang or "").strip().lower()
    if code.startswith("bn"):
        return "bn"
    if code.startswith("hi"):
        return "hi"
    if code.startswith("en"):
        return "en"
    return "hi"  # v3.2.3: agent default language is Hindi (user mandate)


def _tokens(text: str) -> list[str]:
    # Split on whitespace/punctuation ONLY (v3.2.9): the old
    # ``[^\W_]+`` regex shattered Bengali/Hindi words at their
    # combining vowel signs (not matched by \w), leaving recall
    # with single-char fragments for bn/hi queries.
    words = re.findall(
        r"[^\s,;:!?।\.\"'()\[\]{}<>|/\\=+*#@~%]+",
        str(text or "").lower())
    out: list[str] = []
    for _w in words:
        w = _w.strip("।.!?,;:\"'()[]{}")
        if len(w) >= 2 and w not in _STOPWORDS:
            out.append(w)
    return out


def _flatten_memory(memory, prefix: str = "") -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    if isinstance(memory, dict):
        for key, val in memory.items():
            path = f"{prefix}/{key}" if prefix else str(key)
            leaf = str(key).strip().lower()
            if leaf in _SKIP_LEAF_KEYS:
                continue
            if isinstance(val, dict):
                if "value" in val and set(val.keys()) <= {"value", "ts", "source", "category"}:
                    pairs.append((path, str(val.get("value") or "").strip()))
                else:
                    pairs.extend(_flatten_memory(val, path))
            elif isinstance(val, (list, tuple)):
                for item in val:
                    if isinstance(item, (str, int, float)) and str(item).strip():
                        pairs.append((path, str(item).strip()))
            elif isinstance(val, (str, int, float)) and str(val).strip():
                pairs.append((path, str(val).strip()))
    return [(k, v) for k, v in pairs if v]


def _has(text: str, markers) -> bool:
    return any(m in text for m in markers)


def _has_any_lang(text: str, table: dict) -> bool:
    """True when any language's marker set matches (v3.2.7)."""
    low = str(text or "").lower()
    return any(m in low for markers in table.values() for m in markers)


def _marker_lang(text: str, table: dict, preferred: str) -> str:
    """Language whose marker set matches `text` (preferred first, then
    bn/hi/en) — v3.2.7: the offline brain must honour store/forget
    commands in ANY of the three languages, not only the locked one
    (a Bengali "মনে রাখো" spoken while the default is Hindi must
    still save). The reply then uses the matched marker language."""
    low = str(text or "").lower()
    order = [preferred] + [_l for _l in ("bn", "hi", "en") if _l != preferred]
    for _l in order:
        if any(m in low for m in table.get(_l, ())):
            return _l
    return preferred


def _slug(text: str, max_len: int = 40) -> str:
    # v3.2.9: whitespace/punctuation runs only — [^\w]+ inserted "_"
    # inside Bengali/Hindi words at combining marks, garbling keys.
    slug = re.sub(r"[\s\"'.,;:!?()\[\]{}<>|/\\=+*#@~%]+", "_",
                  str(text or "").strip().lower()).strip("_")
    return slug[:max_len] or "note"


# ── intent handlers (return None = no grounded answer) ──────────────────

_STORE_MARKERS = {
    "bn": ("মনে রাখো", "মনে রেখো", "মনে রাখিস"),
    "hi": ("याद रखो", "याद रखना", "याद रखिए"),
    "en": ("remember that", "please remember", "remember:",
           "remember my", "remember this", "remember it"),
}
_FORGET_MARKERS = {
    "bn": ("ভুলে যাও", "ভুলে যেয়ো"),
    "hi": ("भूल जाओ", "भुला दो", "भूलिए"),
    "en": ("forget ",),
}
_ASSISTANT_NAME_MARKERS = {
    "bn": ("তোমার নাম", "আপনার নাম", "তুমি কে", "আপনি কে"),
    "hi": ("आपका नाम", "आप कौन", "तुम कौन"),
    "en": ("your name", "who are you"),
}
_TIME_MARKERS = {
    # v3.2.9: bare "কয়টা" dropped — it hijacked "কয়টা গান বাজাও"
    # ("play how many songs") into a time answer.
    "bn": ("কয়টা বাজে", "কটা বাজে", "সময় কত", "এখন কয়টা", "এখন সময়"),
    "hi": ("समय क्या", "कितने बजे", "अभी का समय"),
    # v3.2.9: bare "the time" dropped — it substring-matched
    # "the timeline" and hijacked history questions into clock replies.
    "en": ("what time", "current time", "time is it", "what's the time",
           "tell me the time", "the time now", "time right now"),
}
_DATE_MARKERS = {
    "bn": ("কী বার", "কি বার", "তারিখ কত", "আজকের তারিখ"),
    "hi": ("कौन सा दिन", "तारीख़ क्या", "तारीख क्या", "आज कौन"),
    "en": ("what day", "what's the date", "what is the date", "today's date", "todays date"),
}
_GREETING_MARKERS = {
    "bn": ("হ্যালো", "সালাম", "আসসালামু", "নমস্কার", "কেমন আছো", "কেমন আছেন"),
    "hi": ("नमस्ते", "हैलो", "कैसे हो", "कैसे हैं"),
    "en": ("hello", "good morning", "good afternoon", "good evening", "how are you"),
}
_THANKS_MARKERS = {
    "bn": ("ধন্যবাদ",),
    "hi": ("धन्यवाद", "शुक्रिया"),
    "en": ("thank you", "thanks"),
}
_JOKE_MARKERS = {
    "bn": ("জোক বলো", "মজা বলো", "হাসাও"),
    "hi": ("चुटकुला", "मज़ाक सुनाओ", "हँसाओ"),
    "en": ("tell me a joke", "make me laugh", "a joke"),
}
_HELP_MARKERS = {
    "bn": ("কী করতে পারো", "কি করতে পারো", "সাহায্য করো", "তোমার ক্ষমতা"),
    "hi": ("क्या कर सकते हो", "मदद करो", "आप क्या कर सकते"),
    "en": ("what can you do", "help me", "your abilities", "offline help"),
}
_USER_NAME_MARKERS = {
    "bn": ("আমার নাম",),
    "hi": ("मेरा नाम",),
    "en": ("my name",),
}
_SUMMARY_MARKERS = {
    "bn": ("মনে আছে", "মনে রেখেছো", "আমার সম্পর্কে কী"),
    "hi": ("क्या याद है", "मेरे बारे में क्या"),
    "en": ("what do you remember", "remember about me", "do you remember me"),
}

_JOKES = {
    "bn": [
        "একটা কম্পিউটার কখনো ঠান্ডা হয় না — কারণ ওর সবসময়ই ফ্যান চলে!",
        "সোনু: আমি offline হলেও হাসতে পারি। জোকটা শুনে হাসলেন তো?",
    ],
    "hi": [
        "कंप्यूटर कभी ठंडा नहीं होता — क्योंकि उसका पंखा हमेशा चलता रहता है!",
    ],
    "en": [
        "Why did the computer catch a cold? It left its Windows open!",
        "I told my computer I needed a break — now it won't stop sending me KitKat ads... offline, though.",
    ],
}


def _tail_after(text: str, markers) -> str | None:
    low = text.lower()
    for m in markers:
        idx = low.find(m)
        if idx >= 0:
            tail = text[idx + len(m):].strip(" :—-।.!,")
            return tail if len(tail) >= 3 else None
    return None


def _do_store(lang: str, text: str) -> str | None:
    lang = _marker_lang(text, _STORE_MARKERS, lang)  # v3.2.7 cross-language
    tail = _tail_after(text, _STORE_MARKERS[lang])
    if not tail and "?" not in text and "？" not in text:
        # Trailing-marker form: "<fact> মনে রাখো" / "<fact>, remember it"
        # (v3.2.1 audit fix: the natural word order used to store
        # nothing and silently fall through to no answer).
        _low2 = text.lower()
        for _m in _STORE_MARKERS[lang]:
            _idx2 = _low2.find(_m)
            if _idx2 > 0:
                _head = text[:_idx2].strip(" :—-।.!,")
                if len(_head) >= 3:
                    tail = _head
                break
    if not tail:
        return None
    low = text.lower()
    if low.startswith(("what", "কী", "কি ", "क्या")):
        return None  # it was a recall question, not a store command
    try:
        from memory.memory_manager import remember

        key = _slug(" ".join(_tokens(tail)[:3]) or tail)
        result = str(remember(key, tail, category="notes") or "")
    except Exception:
        return None
    if result.startswith("Remembered"):
        return {
            "bn": f"মনে রাখলাম: {tail}",
            "hi": f"याद रख लिया: {tail}",
            "en": f"Got it — I'll remember: {tail}",
        }[lang]
    if "secret" in result.lower():
        return {
            "bn": "দুঃখিত, সেটি গোপনীয় মনে হচ্ছে (password/key) — আমি সংরক্ষণ করলাম না।",
            "hi": "माफ़ कीजिए, यह गुप्त लगता है (password/key) — मैंने सहेजा नहीं।",
            "en": "Sorry — that looks like a secret (password/key), so I didn't store it.",
        }[lang]
    return {
        "bn": "দুঃখিত, সেটি এখন সংরক্ষণ করতে পারলাম না। Settings → Privacy-তে memory ON আছে তো দেখুন।",
        "hi": "माफ़ कीजिए, मैं उसे अभी सहेज नहीं पाया। Settings → Privacy में memory ON देखें।",
        "en": "Sorry, I couldn't save that just now. Check Settings → Privacy → memory is ON.",
    }[lang]


def _do_forget(lang: str, text: str) -> str | None:
    lang = _marker_lang(text, _FORGET_MARKERS, lang)  # v3.2.7 cross-language
    tail = _tail_after(text, _FORGET_MARKERS[lang])
    if not tail and "?" not in text and "？" not in text:
        # Trailing-marker form: "<thing> ভুলে যাও" / "<thing> भूल जाओ"
        # (v3.2.7 audit: forget only understood the prefix order, so the
        # natural trailing word order silently did nothing).
        _low2 = text.lower()
        for _m in _FORGET_MARKERS[lang]:
            _idx2 = _low2.find(_m)
            if _idx2 > 0:
                _head = text[:_idx2].strip(" :—-।.!,,")
                if len(_head) >= 3:
                    tail = _head
                break
    if not tail:
        return None
    try:
        from memory.memory_manager import forget

        key = _slug(" ".join(_tokens(tail)[:3]) or tail)
        result = str(forget(key, category="notes") or "").lower()
    except Exception:
        return None
    ok = any(w in result for w in ("forgotten", "removed", "deleted", "forget:"))
    if ok:
        return {
            "bn": f"ভুলে গেলাম: {tail}",
            "hi": f"भूल गया: {tail}",
            "en": f"Forgotten: {tail}",
        }[lang]
    return {
        "bn": "সেই নামে কিছু পাইনি — হয়তো অন্য নামে সংরক্ষিত ছিল।",
        "hi": "उस नाम से कुछ नहीं मिला — शायद किसी और नाम से सहेजा था।",
        "en": "I couldn't find that exact memory — it may be stored under a different name.",
    }[lang]


def _time_date_replies(lang: str, text: str) -> str | None:
    now = datetime.now()
    t12 = now.strftime("%I:%M %p").lstrip("0")
    d_long = now.strftime("%A, %d %B %Y")
    # v3.2.9 cross-language: a Bengali time question under the Hindi
    # default (or vice versa) still gets a clock answer, in the
    # language it was asked in — same rule as store/forget (v3.2.7).
    _tl = _marker_lang(text, _TIME_MARKERS, lang)
    _dl = _marker_lang(text, _DATE_MARKERS, lang)
    _has_t = _has(text, _TIME_MARKERS[_tl])
    _has_d = _has(text, _DATE_MARKERS[_dl])
    if _has_d and not _has_t:
        return {
            "bn": f"আজ {d_long}।",
            "hi": f"आज {d_long} है।",
            "en": f"Today is {d_long}.",
        }[_dl]
    if _has_t:
        return {
            "bn": f"এখন {t12} বাজে। তারিখ: {d_long}।",
            "hi": f"अभी {t12} बजे हैं। तारीख़: {d_long}।",
            "en": f"It's {t12}. Date: {d_long}.",
        }[_tl]
    return None


def _safe_eval_math(expr: str) -> float | None:
    try:
        tree = ast.parse(expr, mode="eval")

        def _ev(node):
            if isinstance(node, ast.Expression):
                return _ev(node.body)
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
                return float(node.value)
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                val = _ev(node.operand)
                return val if isinstance(node.op, ast.UAdd) else -val
            if isinstance(node, ast.BinOp):
                a, b = _ev(node.left), _ev(node.right)
                if isinstance(node.op, ast.Add):
                    return a + b
                if isinstance(node.op, ast.Sub):
                    return a - b
                if isinstance(node.op, ast.Mult):
                    return a * b
                if isinstance(node.op, ast.Div):
                    return a / b if b else None
                if isinstance(node.op, ast.Mod):
                    return a % b if b else None
            return None

        return _ev(tree)
    except Exception:
        return None


def _do_math(lang: str, text: str) -> str | None:
    low = text.lower()
    triggers = ("calculate", "হিসাব", "যোগ", "বিয়োগ", "গুণ", "ভাগ",
                "हिसाब", "जोड़", "घटाओ", "गुणा", "भाग", "+", "×", "÷", "*")
    if not any(t in low for t in triggers):
        return None
    # v3.2.9: Bengali/Devanagari digits (৫, ५) match \d in the regex
    # but the ast evaluator rejects them — transliterate to ASCII so
    # "৫+৫ হিসাব করো" actually computes.
    text = "".join(str(int(_c)) if _c.isdecimal() else _c
                   for _c in str(text))
    cand = re.search(r"-?\d[\d\s\.\+\-\*/%x×÷()]*\d|-?\d+", text)
    if not cand:
        return None
    expr = cand.group(0).strip().replace("x", "*").replace("×", "*").replace("÷", "/")
    expr = re.sub(r"\s+", "", expr)
    if not any(op in expr for op in "+-*/%") or not re.search(r"\d.*\d", expr):
        return None
    val = _safe_eval_math(expr)
    if val is None:
        return None
    shown = f"{val:.10g}"
    return {
        "bn": f"{expr} = {shown}",
        "hi": f"{expr} = {shown}",
        "en": f"{expr} = {shown}",
    }[lang]


def _recall(lang: str, text: str, memory, rolling: str) -> str | None:
    pairs = _flatten_memory(memory or {})
    toks = set(_tokens(text))
    best: tuple[int, int, int, str, str] | None = None
    for key, value in pairs:
        kl = key.lower()
        vl = value.lower()
        kh = sum(1 for tok in toks if tok in kl)
        vh = sum(1 for tok in toks if tok in vl)
        score = kh * 3 + vh
        if score > 0 and (best is None or score > best[0]):
            best = (score, kh, vh, key, value)
    if best is not None:
        _score, _kh, _vh, key, value = best
        # v3.2.9 acceptance bar: a lone value-token hit among several
        # query tokens is coincidence, not recall ("গান বাজাও" must
        # not answer a note that merely mentions songs). Accept on a
        # key hit, two value hits, or a single-token query hit.
        if not (_kh >= 1 or _vh >= 2 or (len(toks) <= 1 and _vh >= 1)):
            best = None
    if best is not None:
        leaf = key.replace("/", " ").replace("_", " ").strip()
        val = value if len(value) <= 180 else value[:177] + "…"
        return {
            "bn": f"মেমরি থেকে: {leaf} — {val}",
            "hi": f"याद से: {leaf} — {val}",
            "en": f"From my memory: {leaf} — {val}",
        }[lang]
    # Fall back to the recent rolling conversation.
    if rolling:
        rl = rolling.lower()
        for tok in toks:
            idx = rl.find(tok)
            if idx >= 0:
                snip = rolling[max(0, idx - 40): idx + 80].replace("\n", " ").strip()
                return {
                    "bn": f"আমাদের সাম্প্রতিক কথায় ছিল: …{snip}…",
                    "hi": f"हमारी हाल की बात में था: …{snip}…",
                    "en": f"In our recent chat: …{snip}…",
                }[lang]
    return None


def _summary_recall(lang: str, memory) -> str | None:
    pairs = _flatten_memory(memory or {})
    if not pairs:
        return {
            "bn": "আমার কাছে এখন আপনার সম্পর্কে সংরক্ষিত কিছু নেই। আমাকে কিছু মনে রাখতে বলুন (যেমন: মনে রাখো আমার পছন্দের রঙ নীল)।",
            "hi": "मेरे पास अभी आपके बारे में कुछ सहेजा नहीं है। मुझे कुछ याद रखने को कहें (जैसे: याद रखो मेरा पसंदीदा रंग नीला है)।",
            "en": "I don't have anything stored about you yet. Ask me to remember something (e.g. \"remember that my favourite colour is blue\").",
        }[lang]
    picked = pairs[:3]
    body = "; ".join(
        f"{k.replace('/', ' ').replace('_', ' ').strip()}: {v[:90]}" for k, v in picked
    )
    return {
        "bn": f"আপনার সম্পর্কে মনে আছে — {body}",
        "hi": f"आपके बारे में याद है — {body}",
        "en": f"I remember about you — {body}",
    }[lang]



# ── Screen-question detection (v3.2.4, master-plan P2.2) ─────────────────
# Screen *understanding* needs a vision model, so it stays online-only
# (no local LLM — project policy). What offline CAN do is recognise the
# intent instantly, save the question, and tell the user honestly that
# the screen will be looked at the moment the internet returns (the
# deliver path queues the words for the reconnect flush). Capture
# itself is local; understanding rides the reconnect.
_SCREEN_WORDS = ("स्क्रीन", "স্ক্রিন", "screen", "পর্দা")
_SCREEN_VERBS = ("क्या", "দেখ", "देख", "दिखा", "बता", "কী", "কি", "বলো",
                 "kya", "batao", "dikhao", "dekho",
                 "what", "see", "show", "look", "tell", "on the")


def looks_like_screen_question(text: str) -> bool:
    """True when the utterance asks what is on the screen (bn/hi/en)."""
    try:
        t = str(text or "").lower()
        if not t:
            return False
        return (any(w in t for w in _SCREEN_WORDS)
                and any(v in t for v in _SCREEN_VERBS))
    except Exception:
        return False


def offline_reply(text: str, *, lang: str | None = None,
                  memory=None, rolling: str = "") -> str | None:
    """Best grounded local answer for `text`, or None when unknown."""
    try:
        raw = str(text or "").strip()
        if not raw:
            return None
        t = raw.lower()
        code = _lang_code(lang)
        # Store / forget imperatives first.
        stored = _do_store(code, raw)
        if stored:
            return stored
        forgotten = _do_forget(code, raw)
        if forgotten:
            return forgotten
        if _has_any_lang(t, _ASSISTANT_NAME_MARKERS):
            return {
                "bn": "আমি Sonu AI — আপনার offline সঙ্গী। ইন্টারনেট না থাকলেও আমি নিজের মেমরি থেকে কথা বলতে পারি।",
                "hi": "मैं Sonu AI हूँ — आपका ऑफ़लाइन साथी। इंटरनेट न होने पर भी मैं अपनी मेमोरी से बात कर सकता हूँ।",
                "en": "I'm Sonu AI — your offline companion. Even without internet I can talk from my own memory.",
            }[code]
        td = _time_date_replies(code, t)
        if td:
            return td
        math = _do_math(code, raw)
        if math:
            return math
        if _has_any_lang(t, _USER_NAME_MARKERS):
            named = _recall(code, "name নাম नाम", memory, rolling)
            if named:
                return named
        if _has_any_lang(t, _SUMMARY_MARKERS):
            return _summary_recall(code, memory)
        # v3.2.9: thanks/joke/help/greeting honour ANY of bn/hi/en
        # (reply in the matched language), like store/forget since
        # v3.2.7 — a spoken "thank you" under the Bengali lock must
        # not fall through to silence.
        _thl = _marker_lang(t, _THANKS_MARKERS, code)
        if _has(t, _THANKS_MARKERS[_thl]):
            return {"bn": "স্বাগতম!", "hi": "आपका स्वागत है!", "en": "You're welcome!"}[_thl]
        _jl = _marker_lang(t, _JOKE_MARKERS, code)
        if _has(t, _JOKE_MARKERS[_jl]):
            jokes = _JOKES[_jl]
            return jokes[len(raw) % len(jokes)] if jokes else None
        _hl = _marker_lang(t, _HELP_MARKERS, code)
        if _has(t, _HELP_MARKERS[_hl]):
            return {
                "bn": "Offline-এ আমি পারি: সময়/তারিখ বলা, সহজ হিসাব, আপনার মেমরি মনে করা ও নতুন কিছু মনে রাখা, হাসানো। বড়/সৃজনশীল প্রশ্নের জন্য internet দরকার — সেগুলো আমি save করে রাখি, connection ফিরলেই উত্তর দিই।",
                "hi": "ऑफ़लाइन मैं कर सकता हूँ: समय/तारीख़ बताना, आसान हिसाब, आपकी मेमोरी याद करना और नई बातें याद रखना, मज़ाक करना। बड़े सवालों के लिए इंटरनेट चाहिए — मैं उन्हें सहेज लेता हूँ, कनेक्शन आते ही जवाब दूँगा।",
                "en": "Offline I can: tell the time/date, simple math, recall your memory and remember new things, and jokes. Bigger questions need internet — I save those and answer as soon as you're back online.",
            }[_hl]
        _gl = _marker_lang(t, _GREETING_MARKERS, code)
        if _has(t, _GREETING_MARKERS[_gl]) or re.match(r"(hi|hello|hey)\b", t):
            return {
                "bn": "হ্যালো! আমি এখন offline আছি, তবু নিজের মেমরি থেকে কথা বলতে পারি। জিজ্ঞেস করুন — আমি আপনার সম্পর্কে কী মনে রেখেছি, সময় কত, বা কিছু মনে রাখতে বলুন।",
                "hi": "नमस्ते! मैं अभी ऑफ़लाइन हूँ, फिर भी अपनी मेमोरी से बात कर सकता हूँ। पूछिए — मैंने आपके बारे में क्या याद रखा है, समय कितना है, या कुछ याद रखने को कहिए।",
                "en": "Hello! I'm offline right now, but I can still talk from my own memory. Ask me what I remember about you, the time, or tell me something to remember.",
            }[_gl]
        return _recall(code, raw, memory, rolling)
    except Exception:
        return None
