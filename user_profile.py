"""
user_profile.py — SonuAI first-run profile, character registry & 3-language policy.
=================================================================================
- config/profile.json      → wizard output (language, active character, name/age)
- config/characters.json   → 4 companion characters (voice / mode / theme / face)
- core/persona/*.txt       → per-character prompt overlays + LANGUAGE LOCK

Language policy: ONLY hi (default) | en | bn.  Nothing else is ever spoken,
written, or accepted by set_language / translate.
"""
from core.storage.paths import get_config_dir

import json
import os
import sys
from pathlib import Path


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


BASE_DIR        = get_base_dir()
CONFIG_DIR      = get_config_dir()
PROFILE_PATH    = CONFIG_DIR / "profile.json"
CHARACTERS_PATH = CONFIG_DIR / "characters.json"
PERSONA_DIR     = BASE_DIR / "core" / "persona"
# Static app resources (persona overlays) — follow the code/exe location, NOT
# the user-data BASE_DIR that tests may redirect to a temp directory.
RESOURCE_DIR    = BASE_DIR

# ── Language policy ──────────────────────────────────────────────────────────
ALLOWED_LANGS = ("hi", "en", "bn")
DEFAULT_LANG  = "hi"                       # हिन्दी is ALWAYS the fallback
LANG_NAMES    = {"hi": "हिन्दी", "en": "English", "bn": "বাংলা"}
LANG_SAMPLES  = {
    "hi": "नमस्ते! मैं आपकी सहायक हूँ।",
    "en": "Hello! I'm your assistant.",
    "bn": "হ্যালো! আমি আপনার সহকারী।",
}

# ── SINGLE voice / SINGLE face policy (user decision 2026-12-05) ─────────────
# All four companions share ONE female voice and ONE face image.
# Personality differs only via persona overlay / mode / mood / theme.
# Change these two constants to re-skin the whole app later — every reader
# (registry, migration, build-config, UI) pulls from here.
SINGLE_VOICE = "Zephyr"
SINGLE_FACE  = "assets/faces/sonu.png"

# ── Character registry (defaults) ────────────────────────────────────────────
DEFAULT_CHARACTERS = {
    "bestfriend": {
        "display": {"hi": "बेस्ट फ्रेंड", "en": "Best Friend", "bn": "বেস্ট ফ্রেন্ড"},
        "voice": SINGLE_VOICE, "mode": "crazy_friend", "mood": "playful",
        "theme": "neonrose", "face": SINGLE_FACE,
        "overlay": "core/persona/bestfriend.txt",
    },
    "girlfriend": {
        "display": {"hi": "गर्लफ्रेंड", "en": "Girlfriend", "bn": "গার্লফ্রেন্ড"},
        "voice": SINGLE_VOICE, "mode": "girlfriend", "mood": "romantic",
        "theme": "sunset", "face": SINGLE_FACE,
        "overlay": "core/persona/girlfriend.txt",
    },
    "daughter": {
        "display": {"hi": "बेटी", "en": "Daughter", "bn": "মেয়ে"},
        "voice": SINGLE_VOICE, "mode": "friend", "mood": "calm",
        "theme": "aurora", "face": SINGLE_FACE,
        "overlay": "core/persona/daughter.txt",
        "min_age_guard": 13,
    },
    "sister": {
        "display": {"hi": "बहन", "en": "Sister", "bn": "বোন"},
        "voice": SINGLE_VOICE, "mode": "casual", "mood": "calm",
        "theme": "ocean", "face": SINGLE_FACE,
        "overlay": "core/persona/sister.txt",
    },
}
CHARACTER_IDS = tuple(DEFAULT_CHARACTERS.keys())

# ── Time-zone catalog (wizard §Identity dropdown) ────────────────────────────
# v1.5.2: user request — default INDIA, user picks any country. Entries are
# "Country · UTC±HH:MM (City)" so the model can reason about the user's
# local time without an IANA database on Windows (no tzdata dependency).
TIMEZONES = (
    "India · UTC+05:30 (Kolkata)",
    "Bangladesh · UTC+06:00 (Dhaka)",
    "Pakistan · UTC+05:00 (Karachi)",
    "Nepal · UTC+05:45 (Kathmandu)",
    "Sri Lanka · UTC+05:30 (Colombo)",
    "Bhutan · UTC+06:00 (Thimphu)",
    "Maldives · UTC+05:00 (Malé)",
    "Myanmar · UTC+06:30 (Naypyidaw)",
    "Thailand · UTC+07:00 (Bangkok)",
    "Vietnam · UTC+07:00 (Hanoi)",
    "Indonesia · UTC+07:00 (Jakarta)",
    "Malaysia · UTC+08:00 (Kuala Lumpur)",
    "Singapore · UTC+08:00 (Singapore)",
    "Philippines · UTC+08:00 (Manila)",
    "China · UTC+08:00 (Beijing)",
    "Hong Kong · UTC+08:00 (Hong Kong)",
    "Taiwan · UTC+08:00 (Taipei)",
    "Japan · UTC+09:00 (Tokyo)",
    "South Korea · UTC+09:00 (Seoul)",
    "Australia (East) · UTC+10:00 (Sydney)",
    "Australia (West) · UTC+08:00 (Perth)",
    "New Zealand · UTC+12:00 (Auckland)",
    "UAE · UTC+04:00 (Dubai)",
    "Saudi Arabia · UTC+03:00 (Riyadh)",
    "Qatar · UTC+03:00 (Doha)",
    "Turkey · UTC+03:00 (Istanbul)",
    "Iraq · UTC+03:00 (Baghdad)",
    "Iran · UTC+03:30 (Tehran)",
    "Israel · UTC+02:00 (Tel Aviv)",
    "Egypt · UTC+02:00 (Cairo)",
    "South Africa · UTC+02:00 (Johannesburg)",
    "Kenya · UTC+03:00 (Nairobi)",
    "Nigeria · UTC+01:00 (Lagos)",
    "Morocco · UTC+01:00 (Casablanca)",
    "Greece · UTC+02:00 (Athens)",
    "Italy · UTC+01:00 (Rome)",
    "Germany · UTC+01:00 (Berlin)",
    "France · UTC+01:00 (Paris)",
    "Spain · UTC+01:00 (Madrid)",
    "Netherlands · UTC+01:00 (Amsterdam)",
    "Switzerland · UTC+01:00 (Zurich)",
    "Sweden · UTC+01:00 (Stockholm)",
    "Poland · UTC+01:00 (Warsaw)",
    "United Kingdom · UTC+00:00 (London)",
    "Ireland · UTC+00:00 (Dublin)",
    "Portugal · UTC+00:00 (Lisbon)",
    "Iceland · UTC+00:00 (Reykjavík)",
    "Brazil · UTC−03:00 (São Paulo)",
    "Argentina · UTC−03:00 (Buenos Aires)",
    "Chile · UTC−04:00 (Santiago)",
    "Colombia · UTC−05:00 (Bogotá)",
    "Mexico · UTC−06:00 (Mexico City)",
    "USA Eastern · UTC−05:00 (New York)",
    "USA Central · UTC−06:00 (Chicago)",
    "USA Mountain · UTC−07:00 (Denver)",
    "USA Pacific · UTC−08:00 (Los Angeles)",
    "Canada Eastern · UTC−05:00 (Toronto)",
    "Canada Pacific · UTC−08:00 (Vancouver)",
)
DEFAULT_TIMEZONE = TIMEZONES[0]          # India — user's standing default


# ── tiny JSON helpers ────────────────────────────────────────────────────────
def _read_json(path: Path) -> dict:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception as e:
        print(f"[Profile] ⚠️ read {path.name}: {e}")
    return {}


def _write_json(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, path)
    except Exception as e:
        print(f"[Profile] ⚠️ write {path.name}: {e}")


# ── characters registry ──────────────────────────────────────────────────────
def load_characters() -> dict:
    """config/characters.json if present, else the embedded defaults."""
    stored = _read_json(CHARACTERS_PATH)
    merged = {}
    for cid, defaults in DEFAULT_CHARACTERS.items():
        entry = dict(defaults)
        if isinstance(stored.get(cid), dict):
            entry.update(stored[cid])
        merged[cid] = entry
    return merged


def ensure_characters() -> dict:
    """Create config/characters.json on first run; migrate older files to the
    single-voice / single-face policy (SINGLE_VOICE / SINGLE_FACE)."""
    if not CHARACTERS_PATH.exists():
        _write_json(CHARACTERS_PATH, DEFAULT_CHARACTERS)
    else:
        chars = load_characters()
        changed = False
        for cid in DEFAULT_CHARACTERS:
            ch = chars.get(cid)
            if not isinstance(ch, dict):
                continue
            if ch.get("voice") != SINGLE_VOICE:
                ch["voice"] = SINGLE_VOICE
                changed = True
            if ch.get("face") != SINGLE_FACE:
                ch["face"] = SINGLE_FACE
                changed = True
        if changed:
            _write_json(CHARACTERS_PATH, chars)
    return load_characters()


def character_of(profile: dict | None) -> dict:
    cid = str((profile or {}).get("active_character") or CHARACTER_IDS[0])
    chars = load_characters()
    return dict(chars.get(cid) or DEFAULT_CHARACTERS[CHARACTER_IDS[0]])


def display_name(cid: str, lang: str = "en") -> str:
    ch = load_characters().get(cid) or DEFAULT_CHARACTERS.get(cid) or {}
    disp = ch.get("display") or {}
    return str(disp.get(lang) or disp.get("en") or cid)


# ── profile ──────────────────────────────────────────────────────────────────
def _default_profile() -> dict:
    return {
        "wizard_completed": False,
        "language": DEFAULT_LANG,            # हिन्दी — always the fallback
        "active_character": CHARACTER_IDS[0],
        # Data collection/capture is opt-in on a fresh profile. Existing files
        # with explicit values are merged below and keep their prior choices.
        "privacy_microphone_enabled": False,
        "privacy_screen_visible": False,
        "privacy_camera_enabled": False,
        "privacy_cloud_vision_enabled": False,
        "privacy_cloud_memory_enabled": False,
        "privacy_memory_capture_enabled": False,
        "privacy_pc_inventory_enabled": False,
        "privacy_notifications_enabled": False,
        "privacy_proactive_enabled": False,
        "user": {"name": "", "age": ""},
        "created_at": "",
    }


def get_profile() -> dict:
    data = _default_profile()
    data.update(_read_json(PROFILE_PATH))
    if data.get("language") not in ALLOWED_LANGS:
        data["language"] = DEFAULT_LANG
    if data.get("active_character") not in CHARACTER_IDS:
        data["active_character"] = CHARACTER_IDS[0]
    # v1.5.3 Phase-0: profiles made before the timezone dropdown have no
    # user.timezone — migrate them to the India default IN-MEMORY (never
    # writes to disk from a read; next save persists it).
    _user = data.get("user") or {}
    if not str(_user.get("timezone") or "").strip():
        _user["timezone"] = DEFAULT_TIMEZONE
        data["user"] = _user
    return data


def load_profile() -> dict:
    """Backward-compatible flat profile reader used by Telegram & companion helpers."""
    p = get_profile()
    u = p.get("user") if isinstance(p.get("user"), dict) else {}
    return {
        "name": u.get("name") or p.get("name") or "",
        "age": u.get("age") or p.get("age") or "",
        "language": p.get("language") or DEFAULT_LANG,
        "character": p.get("active_character") or p.get("character") or CHARACTER_IDS[0],
        "wizard_completed": bool(p.get("wizard_completed")),
        "user": dict(u),
    }


def save_profile(updates: dict) -> dict:
    data = get_profile()
    data.update(updates or {})
    if data.get("language") not in ALLOWED_LANGS:
        data["language"] = DEFAULT_LANG
    if data.get("active_character") not in CHARACTER_IDS:
        data["active_character"] = CHARACTER_IDS[0]
    if not data.get("created_at"):
        from datetime import datetime
        data["created_at"] = datetime.now().isoformat(timespec="seconds")
    _write_json(PROFILE_PATH, data)
    return data


def is_setup_complete() -> bool:
    return _read_json(PROFILE_PATH).get("wizard_completed") is True


# ── language helpers ─────────────────────────────────────────────────────────
def normalize_lang(value) -> str:
    """Map user input to 'hi'|'en'|'bn' — '' when the language is not allowed."""
    v = str(value or "").strip().lower()
    aliases = {
        "hi": "hi", "hin": "hi", "hindi": "hi", "हिन्दी": "hi", "हिंदी": "hi",
        "हिन्दी": "hi", "devanagari": "hi",
        "en": "en", "eng": "en", "english": "en",
        "bn": "bn", "ben": "bn", "bengali": "bn", "bangla": "bn",
        "বাংলা": "bn", "beng": "bn",
    }
    return aliases.get(v, "")


# ── prompt assembly (pure, unit-testable) ────────────────────────────────────
def _read_persona(rel: str) -> str:
    try:
        p = RESOURCE_DIR / rel
        if p.exists():
            return p.read_text(encoding="utf-8").strip()
    except Exception as e:
        print(f"[Profile] ⚠️ persona {rel}: {e}")
    return ""


def language_lock_text(lang: str = DEFAULT_LANG) -> str:
    lang = lang if lang in ALLOWED_LANGS else DEFAULT_LANG
    txt = _read_persona("core/persona/LANGUAGE_LOCK.txt")
    if not txt:                                # hard fallback — never empty
        txt = ("LANGUAGE LOCK: speak ONLY Hindi, English or Bengali. "
               "Default Hindi. Reply in Hindi if any other language is used.")
    return txt.replace("{{LANGUAGE}}", f"{LANG_NAMES[lang]} ({lang})")


def character_overlay(cid: str) -> str:
    ch = (load_characters().get(cid)
          or DEFAULT_CHARACTERS.get(cid)
          or DEFAULT_CHARACTERS[CHARACTER_IDS[0]])
    return _read_persona(str(ch.get("overlay") or f"core/persona/{cid}.txt"))


_TZ_OFFSET_RE = None   # compiled lazily


def local_time_context(now=None, tz_label: str = "") -> dict:
    """The user's LOCAL time + part-of-day, computed from the saved
    timezone label ("Bangladesh · UTC+06:00 (Dhaka)" → parse the UTC
    offset). No IANA/tzdata dependency — Windows-safe, works offline.
    v1.5.3 Phase-0: the agent must KNOW when it is day and when night
    at the user's location (user directive)."""
    import re as _re
    global _TZ_OFFSET_RE
    try:
        from datetime import datetime as _dt, timedelta as _td,             timezone as _tzmod
        now = now or _dt.now(_tzmod.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=_tzmod.utc)
        if _TZ_OFFSET_RE is None:
            _TZ_OFFSET_RE = _re.compile(r"UTC([+-])(\d{1,2}):(\d{2})")
        m = _TZ_OFFSET_RE.search(tz_label or "")
        if m:
            sign = 1 if m.group(1) == "+" else -1
            off = _td(hours=int(m.group(2)), minutes=int(m.group(3))) * sign
            off_s = f"UTC{m.group(1)}{int(m.group(2)):02d}:{m.group(3)}"
        else:
            off = _td(hours=5, minutes=30)          # India default
            off_s = "UTC+05:30"
        local = now.astimezone(_tzmod(off))
        h = local.hour
        part = ("night" if (h < 5 or h >= 22)
                else "morning" if h < 12
                else "afternoon" if h < 17
                else "evening")
        return {"clock": local.strftime("%I:%M %p").lstrip("0"),
                "date": local.strftime("%d %b %Y"),
                "part_of_day": part,
                "offset": off_s}
    except Exception:
        return {}


def prompt_extras(profile: dict | None) -> str:
    """[LANGUAGE LOCK] + [ACTIVE CHARACTER] + [YOUR USER] — inserted into the
    Live system_instruction right before the base prompt."""
    profile = profile or get_profile()
    lang  = profile.get("language") if profile.get("language") in ALLOWED_LANGS else DEFAULT_LANG
    cid   = profile.get("active_character") if profile.get("active_character") in CHARACTER_IDS else CHARACTER_IDS[0]
    user  = profile.get("user") or {}
    name  = str(user.get("name") or "").strip()
    age   = str(user.get("age") or "").strip()

    parts = ["[LANGUAGE LOCK]", language_lock_text(lang), ""]

    parts.append("[ACTIVE CHARACTER]")
    parts.append(f"Character id: {cid} | Display: {display_name(cid, lang)}"
                 f" | Default voice: {load_characters().get(cid, {}).get('voice', SINGLE_VOICE)}")
    overlay = character_overlay(cid)
    if overlay:
        parts.append(overlay)
    parts.append("")

    dob = str(user.get("dob") or "").strip()
    tz  = str(user.get("timezone") or "").strip()
    if name or age or dob or tz:
        parts.append("[YOUR USER]")
        if name:
            parts.append(f"The user's name is: {name}")
        if age:
            parts.append(f"The user's age: {age}")
        # v1.5.2: the agent could never READ the date of birth — it was
        # stored in profile.json but never surfaced to the model. Now the
        # full DOB (and the timezone) is always in the system instruction.
        if dob:
            parts.append(f"The user's date of birth: {dob} (DD/MM/YYYY) — "
                         "you may wish them happy birthday and compute "
                         "their exact age from it")
        if tz:
            parts.append(f"The user's time zone: {tz}")
        parts.append("")
        # v1.5.3: computed LOCAL TIME — the agent greets by the time of
        # day and knows day vs night at the user's location.
        try:
            _tc = local_time_context(tz_label=tz)
            if _tc:
                parts.append("[LOCAL TIME]")
                parts.append(f"The user's local time is {_tc['clock']} on "
                             f"{_tc['date']} ({_tc['part_of_day']}, "
                             f"{_tc['offset']}). Greet by the time of day "
                             "and reason about day vs night accordingly.")
                parts.append("")
        except Exception:
            pass

    return "\n".join(parts).strip()


# ── memory seeding (per-character identity) ──────────────────────────────────
def seed_character_memories(name: str = "", age: str = "",
                            lang: str = DEFAULT_LANG,
                            dob: str = "", timezone: str = "") -> None:
    """Write the wizard-provided identity into ALL four character memories so
    every companion knows the user from the very first conversation."""
    try:
        import memory.memory_manager as mm
    except Exception as e:
        print(f"[Profile] ⚠️ seed import: {e}")
        return
    seed: dict = {"identity": {}}
    if name:
        seed["identity"]["name"] = {"value": name}
    if age:
        seed["identity"]["age"] = {"value": str(age)}
    if dob:
        seed["identity"]["date_of_birth"] = {"value": str(dob)}
    if timezone:
        seed["identity"]["timezone"] = {"value": str(timezone)}
    if lang in ALLOWED_LANGS:
        seed["identity"]["language"] = {"value": lang}
    prev_scope = mm.get_character_scope()
    try:
        for cid in CHARACTER_IDS:
            mm.ensure_character_memory(cid, seed if seed["identity"] else None)
    finally:
        mm.set_character_scope(prev_scope)
