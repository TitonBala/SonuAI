from core.storage.paths import get_config_path, get_log_dir, get_state_dir, get_user_data_dir
import asyncio
import re
import threading
import json
import sys
import os
import time
import traceback
from pathlib import Path

from actions.studio_action_manifest import (
    IMAGE_EDITOR_PUBLIC_ACTIONS,
    VIDEO_EDITOR_PUBLIC_ACTIONS,
)

# Frozen EXE shadow guard: ensure compiled PYZ modules always precede any
# stray legacy `.py` files left in the install directory from older versions.
if getattr(sys, "frozen", False):
    _exe_dir = os.path.normcase(os.path.abspath(os.path.dirname(sys.executable)))
    sys.path = [p for p in sys.path if os.path.normcase(os.path.abspath(p or ".")) != _exe_dir] + [_exe_dir]

# Lightweight isolated Studio Worker entrypoint (`SonuAI.exe --studio-worker-json <job.json>`)
if len(sys.argv) >= 3 and sys.argv[1] == "--studio-worker-json":
    from core.studio.worker_pool import run_worker_cli_from_file
    raise SystemExit(run_worker_cli_from_file(sys.argv[2]))

from collections import deque

from logger import setup_logger, log, log_tool

# ── Privacy hardening: NOTHING leaves this computer except the AI provider ──
# ultralytics (vision) otherwise phones home for analytics / DNS checks /
# version pings / silent pip-installs. Hard-disabled at startup.
os.environ.setdefault("YOLO_OFFLINE", "1")      # no telemetry / pypi / DNS pings
os.environ.setdefault("YOLO_AUTOINSTALL", "0")  # never pip-install at runtime

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


try:
    import sounddevice as sd
except Exception:
    # PortAudio can be installed while its default host (for example PulseAudio
    # in a headless runner) is unavailable. Keep the UI usable without audio I/O.
    sd = None

try:
    from google import genai
    from google.genai import types
except ModuleNotFoundError:
    genai = None
    types = None

from ui import SonuAIUI
from memory.memory_manager import (
    load_memory, update_memory, format_memory_for_prompt,
    should_extract_memory, extract_memory, set_character_scope,
    extract_facts_locally, merged_memory_for_prompt
)
import user_profile as up

# ── v1.5.6+ architecture phases ─────────────────────────────────────
from core.session.fsm import SessionFSM          # Phase-B: session FSM
from core.session.lifecycle import (             # v1.5.8: Active/Deactive circle
    persist_agent_active,
    read_persisted_agent_active,
    should_abort_autostart_boot,
)
from core.vision.screen_feed import screen_visible_from_profile  # INV-3
from core.observability.structured_log import HealthCounters, EventLogger  # Phase-D

from core.version import __version__ as APP_VERSION
_HEALTH = HealthCounters()   # module singleton — crash dump reads it
_EVENTS = None            # created in main() once BASE_DIR is known

from agent.resilience import ToolResult, run_sync_tool
from agent.loop_guard import LoopGuard

# Heavy action modules are imported lazily on-demand in _build_tool_handlers()
# to keep startup instantaneous (<0.5s) and prevent unused heavy ML modules from hogging memory.


def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


BASE_DIR        = get_base_dir()
API_CONFIG_PATH = get_config_path('api_keys.json')
PROMPT_PATH     = BASE_DIR / "core" / "prompt.txt"


def _face_path_for(cid: str) -> str:
    """Character face art (assets/faces/<id>.png) when present, else 'face.png'."""
    try:
        ch = up.load_characters().get(str(cid or ""), {})
        rel = str(ch.get("face") or "")
        if rel:
            p = BASE_DIR / rel
            if p.exists():
                return str(p)
    except Exception:
        pass
    return "face.png"
LIVE_MODEL          = "models/gemini-3.1-flash-live-preview"
LIVE_MODEL_FALLBACKS = (
    "models/gemini-3.1-flash-live-preview",
    "gemini-3.8-live",
    "gemini-4-live",
)
THINKING_LEVEL      = "minimal"  # Lowest-latency voice & text response mode
TG_MODEL            = "gemini-3.5-flash-lite"  # 500 RPD + automatic multi-model failover

TG_HELP_TEXT = (
    "💖 <b>Sonu AI — Companion &amp; PC Remote Control</b>\n"
    "Chat naturally in <b>Bangla, Hindi, English, Banglish, or Hinglish</b> — "
    "Sonu understands text &amp; voice notes and replies in <b>both text and voice</b>! 🎙️\n\n"
    "✨ <b>Try saying or typing:</b>\n"
    "• <code>Sonu kemon acho?</code> / <code>হ্যালো সোনু</code>\n"
    "• <code>Play Arijit Singh song on YouTube</code>\n"
    "• <code>Open Gmail / WhatsApp / Google Maps</code>\n"
    "• <code>Check my projects</code> / <code>CPU &amp; battery status</code>\n"
    "• <code>Take a screenshot</code> / <code>Remind me in 10 minutes</code>\n\n"
    "⚡ <b>Quick commands:</b> <code>/status</code> · <code>/voicereply</code> · "
    "<code>/screenshot</code> · <code>/mute</code> · <code>/unmute</code> · "
    "<code>/mode</code> · <code>/help</code>"
)

TG_QUICK_KEYBOARD = {
    "inline_keyboard": [
        [
            {"text": "🔍 Status", "callback_data": "/status"},
            {"text": "🎙️ Voice Reply", "callback_data": "/voicereply"},
            {"text": "📸 Screen", "callback_data": "/screenshot"},
        ],
        [
            {"text": "🔇 Mute PC",  "callback_data": "/mute"},
            {"text": "🔊 Unmute PC", "callback_data": "/unmute"},
            {"text": "🧭 Mode", "callback_data": "/mode"},
        ],
        [
            {"text": "❓ Help", "callback_data": "/help"},
        ],
    ]
}

TG_MODE_KEYBOARD = {
    "inline_keyboard": [
        [
            {"text": "😐 Normal",   "callback_data": "/mode normal"},
            {"text": "💕 Girlfriend", "callback_data": "/mode girlfriend"},
        ],
        [
            {"text": "🤪 Crazy Friend", "callback_data": "/mode crazy_friend"},
            {"text": "🎩 Butler",       "callback_data": "/mode butler"},
        ],
        [
            {"text": "🤝 Friend",  "callback_data": "/mode friend"},
            {"text": "😎 Casual",  "callback_data": "/mode casual"},
        ],
    ]
}

TG_VOICE_KEYBOARD = None  # built after VOICE_NAMES is defined below


def _take_screenshot_bytes() -> bytes | None:
    """Capture the whole screen as PNG bytes only after explicit screen opt-in."""
    try:
        from core.privacy import is_enabled
        if not is_enabled("screen"):
            return None
    except Exception:
        return None
    try:
        import io
        import pyautogui
        buf = io.BytesIO()
        pyautogui.screenshot().save(buf, "PNG")
        return buf.getvalue()
    except Exception:
        return None
CHANNELS            = 1
SEND_SAMPLE_RATE    = 16000
RECEIVE_SAMPLE_RATE = 24000
CHUNK_SIZE          = 1024
ECHO_TAIL_S         = 0.85  # mic silence after physical speaker finish
ECHO_TAIL_S_FAST    = 0.58  # fast-handoff laptop-safe tail (Settings §7, default)
SCREEN_WATCH_S      = 2.5   # live-screen frame every N seconds (agent ON)
FRAME_TIMEOUT_S     = 8.0   # Live video-send deadline; must exist before send coroutine creation
SCREEN_WATCH_WIDTH  = 1280  # HD downscale width for live frames
SCREEN_WATCH_Q      = 72    # crisp JPEG quality for live frames
                            # (echo drain — v1.5.1: 1.0 s swallowed the
                            # user's first words after Sonu finished)

# ── Smart Barge-In: interrupt Sonu by simply speaking over her ──────────
# While Sonu talks the mic feeds silence (echo gate → no self-reply loop),
# but the RAW mic is monitored: sustained energy clearly ABOVE the rolling
# speaker-echo floor = the USER is talking → stop playback instantly and
# open a short real-audio window so the model hears the user mid-turn.
BARGE_FACTOR        = 2.35  # trigger level = echo floor × this
BARGE_MIN_RMS       = 250   # absolute floor (16-bit) — never trigger on noise
BARGE_NOISE_MULT    = 8.0   # trigger floor = learned mic-noise × this
BARGE_HOT_N         = 6     # consecutive loud blocks (~0.38 s sustained voice)
BARGE_WINDOW_S      = 2.5   # real-audio window after a successful barge-in
BARGE_BLOCK_S       = 4.0   # re-trigger cooldown (lets the turn settle)
BARGE_EXT_FACTOR    = 0.6   # window re-extends this much while user talks on

PHASE_IDLE, PHASE_LISTENING, PHASE_THINKING, PHASE_SPEAKING = (
    "idle", "listening", "thinking", "speaking"
)
MAX_ROLLING_CHARS = 16000


def _ensure_core_deps():
    missing = []
    if sd is None:
        missing.append("sounddevice")
    if genai is None or types is None:
        missing.append("google-genai")

    if not missing:
        return

    missing_str = ", ".join(missing)
    msg = (
        f"\nMissing dependencies: {missing_str}\n\n"
        "Install dependencies for this project:\n"
        f"  {sys.executable} -m pip install -r requirements.txt\n\n"
        "Tip: On Windows, make sure you install into the SAME Python you run.\n"
    )
    raise SystemExit(msg)


def _normalize_mode(text) -> str:
    """Map user wording to a canonical mode id, or '' if unknown."""
    m = (str(text or "").strip().lower()
         .replace("-", " ").replace("_", " "))
    aliases = {
        "normal": "normal", "default": "normal", "standard": "normal",
        "regular": "normal", "profonal": "normal", "professional": "normal",
        "romantic": "girlfriend", "romantic girlfriend": "girlfriend",
        "girlfriend": "girlfriend", "girl": "girlfriend",
        "crazy friend": "crazy_friend", "crazy_friend": "crazy_friend",
        "crazy": "crazy_friend", "funny friend": "crazy_friend",
        "friend": "friend", "friendly": "friend",
        "butler": "butler", "batman's butler": "butler", "butler mode": "butler",
        "alfred": "butler", "servant": "butler",
        "casual": "casual", "chill": "casual",
    }
    m = aliases.get(m, m)
    valid = {"normal", "girlfriend", "crazy_friend", "butler", "friend", "casual"}
    return m if m in valid else ""


VOICES = {
    "Achernar":      "mayin (Soft)",
    "Achird":        "do'stona (Friendly)",
    "Algenib":       "bo'g'iq (Gravelly)",
    "Algieba":       "silliq (Smooth)",
    "Alnilam":       "qat'iy (Firm)",
    "Aoede":         "engil ayol (Breezy)",
    "Autonoe":       "yorqin (Bright)",
    "Callirrhoe":    "erkin (Easy-going)",
    "Charon":        "chuqur erkak (Informative)",
    "Despina":       "silliq (Smooth)",
    "Enceladus":     "nafasli (Breathy)",
    "Erinome":       "aniq (Clear)",
    "Fenrir":        "qattiq erkak (Excitable)",
    "Gacrux":        "etuk (Mature)",
    "Iapetus":       "aniq (Clear)",
    "Kore":          "jonli ayol (Firm)",
    "Laomedeia":     "quvnoq (Upbeat)",
    "Leda":          "yoshlik (Youthful)",
    "Orus":          "qat'iy erkak (Firm)",
    "Puck":          "quvnoq erkak (Upbeat)",
    "Pulcherrima":   "dadil (Forward)",
    "Rasalgethi":    "ma'lumotli (Informative)",
    "Sadachbia":     "jonli (Lively)",
    "Sadaltager":    "bilimdon (Knowledgeable)",
    "Schedar":       "tinch (Even)",
    "Sulafat":       "iliq (Warm)",
    "Umbriel":       "erkin (Easy-going)",
    "Vindemiatrix":  "muloyim (Gentle)",
    "Zephyr":        "yorqin ayol (Bright)",
    "Zubenelgenubi": "oddiy (Casual)",
}
VOICE_NAMES = list(VOICES.keys())

TG_VOICE_KEYBOARD = {
    "inline_keyboard": [[{"text": "🎙 Zephyr", "callback_data": "/voice Zephyr"}]]
}


def _normalize_voice(text) -> str:
    """Map user wording to a canonical Gemini voice name, or '' if unknown."""
    v = (str(text or "").strip().lower()
         .replace("-", " ").replace("_", " "))
    aliases = {
        "default": "Aoede", "auto": "Aoede", "standart": "Aoede",
        "normal": "Aoede", "classic": "Aoede",
        "aoede": "Aoede", "charon": "Charon", "fenrir": "Fenrir",
        "kore": "Kore", "puck": "Puck", "zephyr": "Zephyr",
        "ayol": "Aoede", "erkak": "Charon",
    }
    v = aliases.get(v, v.title())
    return v if v in VOICE_NAMES else ""


def _get_style_from_memory(memory: dict | None) -> tuple[str, str]:
    """
    Returns (mode, mood).
    Stored under preferences.assistant_mode / preferences.assistant_mood.
    """
    if not memory:
        return ("normal", "calm")

    prefs = memory.get("preferences", {}) if isinstance(memory, dict) else {}

    mode_entry = prefs.get("assistant_mode")
    mood_entry = prefs.get("assistant_mood")

    mode = mode_entry.get("value") if isinstance(mode_entry, dict) else mode_entry
    mood = mood_entry.get("value") if isinstance(mood_entry, dict) else mood_entry

    mode = _normalize_mode(mode) or "normal"
    mood = (str(mood or "").strip().lower() or "calm")

    valid_moods = {"calm", "playful", "romantic", "strict"}

    if mood not in valid_moods:
        mood = "calm"

    return (mode, mood)


def _get_voice_from_memory(memory: dict | None) -> str:
    """Single-voice policy: EVERY companion speaks with user_profile.SINGLE_VOICE."""
    return up.SINGLE_VOICE


_MOOD_DELIVERY = {
    "calm": ("Pace: SLOW and gentle with long calm pauses between thoughts, at full, clear, "
             "comfortable loudness — warm and present, never whisper-quiet. "
             "Tone: warm, caring, reassuring — like a trusted companion. "
             "Emotion: steady affection; never rushed, never flat or robotic."),
    "playful": ("Pace: lively and slightly fast with bright energy. "
                "Tone: cheerful, teasing and smiling; pitch rises naturally at sentence ends. "
                "Emotion: joyful, animated, full of life."),
    "romantic": ("Pace: very slow, soft and breathy with intimate pauses. "
                 "Tone: tender, sweet and affectionate. "
                 "Emotion: loving and close, gentle warmth in every word."),
    "strict": ("Pace: measured, clear and firm. "
               "Tone: serious, professional and disciplined. "
               "Emotion: composed and authoritative; no playfulness."),
}

_MODE_FLAVOR = {
    "girlfriend": "Speak as a loving girlfriend: sweet endearments occasionally, deep emotional warmth in every reply.",
    "crazy_friend": "Speak as a crazy best friend: energetic, funny and spontaneous, with laughter in your voice.",
    "friend": "Speak as a close friend: natural, warm and casual.",
    "butler": "Speak as a courteous butler: polite, crisp and respectful.",
    "casual": "Speak casually and relaxed.",
    "normal": "Speak naturally and helpfully.",
}


def _delivery_direction(mode: str, mood: str) -> str:
    """Explicit prosody/emotion direction for the Live voice (user report
    2026-12-30: mood changes were not audible). Gemini Live shapes its
    delivery from the system instruction, so pace/softness/pauses/warmth
    must be stated concretely, not left to 'follow the mood rules'."""
    mood_line = _MOOD_DELIVERY.get(str(mood or "").strip().lower(), _MOOD_DELIVERY["calm"])
    flavor = _MODE_FLAVOR.get(str(mode or "").strip().lower(), _MODE_FLAVOR["normal"])
    return f"DELIVERY (actually speak this way — pace, softness, pauses and warmth, not just word choice):\n{mood_line}\n{flavor}"


def _romantic_style_allowed(profile: dict | None) -> bool:
    profile = profile if isinstance(profile, dict) else {}
    return (
        str(profile.get("active_character") or "").strip().lower() == "girlfriend"
        and up.registered_user_is_adult(profile.get("user") or {})
    )


def _character_runtime_style(profile: dict | None, memory: dict | None) -> tuple[str, str, str]:
    """Resolve per-character style defaults while enforcing the relationship age guard."""
    profile = profile if isinstance(profile, dict) else {}
    mode, mood = _get_style_from_memory(memory)
    voice = _get_voice_from_memory(memory)
    prefs = memory.get("preferences", {}) if isinstance(memory, dict) else {}
    prefs = prefs if isinstance(prefs, dict) else {}
    character = up.character_of(profile)
    if "assistant_voice" not in prefs and character.get("voice") in VOICE_NAMES:
        voice = character["voice"]
    if "assistant_mode" not in prefs and character.get("mode"):
        mode = _normalize_mode(character.get("mode")) or mode
    if "assistant_mood" not in prefs and character.get("mood"):
        mood = str(character.get("mood") or mood).strip().lower()
    if not _romantic_style_allowed(profile):
        if mode == "girlfriend":
            mode = "friend"
        if mood == "romantic":
            mood = "calm"
    return mode, mood, voice


def _get_api_key() -> str:
    from api_keys import next_key
    return next_key()


def _looks_like_quota(err: str) -> bool:
    e = (err or "").lower()
    return any(tok in e for tok in ("resource_exhausted", "429", "quota", "rate limit"))


def _looks_like_close(err: str) -> bool:
    """Routine Live-session end codes — expected, never punish with backoff.

    1000 = clean close (language/character switch reload), 1006 = transport
    drop, 1008 = server GoAway (session-duration limit), 1011/1012/1013 =
    server-side restarts.  str(APIError) is like "1000 None." so the codes
    are matched with a word-boundary regex, and websockets messages carry
    "policy violation"/"ConnectionClosed".
    """
    e = (err or "").lower()
    if not e:
        return False
    if ("goaway" in e or "policy violation" in e
            or "connectionclosed" in e
            or "receive stream ended" in e
            or "session task ended" in e):
        return True
    return bool(re.search(r"\b10(0[068]|1[123])\b", e))


def _text_model() -> str:
    """Agent/Telegram text model (Settings → free Gemini model dropdown).

    Never touches the Live voice session model (LIVE_MODEL is fixed), so
    picking a different text model can never break sound/voice.
    """
    try:
        from providers import get_gemini_text_model
        return get_gemini_text_model()
    except Exception:
        return TG_MODEL


def _load_system_prompt() -> str:
    try:
        return PROMPT_PATH.read_text(encoding="utf-8")
    except Exception:
        return (
            "You are Sonu AI, a sharp and efficient AI assistant. "
            "Be concise, direct, and always use the provided tools to complete tasks. "
            "Never simulate or guess results — always call the appropriate tool."
        )


# ── Hafıza (Queued Turn-by-Turn Extractor — Zero Dropped Turns!) ──────────────
_last_memory_input = ""
_memory_lock       = threading.Lock()
_memory_running    = False
_memory_consent_epoch = 0
_memory_queue: deque[tuple[str, str]] = deque(maxlen=8)


def _automatic_memory_enabled() -> bool:
    """Whether automatic local memory collection is explicitly enabled."""
    try:
        from core.privacy import is_enabled
        return is_enabled("memory")
    except Exception:
        return False


def _cloud_memory_enabled() -> bool:
    """Whether memory excerpts/facts may be sent to the configured AI provider."""
    try:
        from core.privacy import is_enabled
        return is_enabled("cloud_memory")
    except Exception:
        return False


def _memory_work_allowed(epoch: int) -> bool:
    """Reject stale or unconsented provider extraction, including off/on races."""
    if not _automatic_memory_enabled() or not _cloud_memory_enabled():
        return False
    with _memory_lock:
        return int(epoch) == _memory_consent_epoch


def _revoke_automatic_memory_work() -> None:
    """Drop queued input and invalidate any remote extraction already in flight."""
    global _memory_consent_epoch
    with _memory_lock:
        _memory_consent_epoch += 1
        _memory_queue.clear()


def _persist_automatic_memory(data: dict, context_snippet: str, epoch: int) -> bool:
    """Persist extracted facts only while both memory and provider consent remain valid."""
    if not data:
        return False
    with _memory_lock:
        if (
            int(epoch) != _memory_consent_epoch
            or not _automatic_memory_enabled()
            or not _cloud_memory_enabled()
        ):
            return False
        persist_status = {}
        update_memory(
            data,
            context_snippet=context_snippet,
            persist_status=persist_status,
        )
        return bool(persist_status.get("persisted"))


def _drain_memory_queue() -> None:
    global _memory_running
    while True:
        if not _automatic_memory_enabled() or not _cloud_memory_enabled():
            _revoke_automatic_memory_work()
            with _memory_lock:
                _memory_running = False
            return
        with _memory_lock:
            if not _memory_queue:
                _memory_running = False
                return
            u_txt, a_txt = _memory_queue.popleft()
            work_epoch = _memory_consent_epoch
        try:
            if not _memory_work_allowed(work_epoch):
                continue
            api_key = _get_api_key()
            if not _memory_work_allowed(work_epoch):
                continue
            should_extract = should_extract_memory(u_txt, a_txt, api_key)
            # Stage 1 may make a remote request. Recheck both consent and its
            # generation before starting the second remote extraction call.
            if not should_extract or not _memory_work_allowed(work_epoch):
                continue
            data = extract_memory(u_txt, a_txt, api_key)
            # An in-flight provider request cannot be cancelled, but revoked or
            # stale work can never continue to another stage or be persisted.
            if _persist_automatic_memory(data, u_txt[:220], work_epoch):
                print(f"[Memory] ✅ {list(data.keys())}")
        except Exception as e:
            if "429" not in str(e):
                print(f"[Memory] ⚠️ {e}")


def _update_memory_async(user_text: str, assistant_text: str) -> None:
    global _last_memory_input, _memory_running, _memory_consent_epoch

    user_text      = (user_text or "").strip()
    assistant_text = (assistant_text or "").strip()
    if not _automatic_memory_enabled() or not _cloud_memory_enabled():
        _revoke_automatic_memory_work()
        return

    if len(user_text) < 4 or user_text == _last_memory_input:
        return

    _last_memory_input = user_text
    with _memory_lock:
        if not _automatic_memory_enabled() or not _cloud_memory_enabled():
            _memory_consent_epoch += 1
            _memory_queue.clear()
            return
        _memory_queue.append((user_text, assistant_text))
        if _memory_running:
            return
        _memory_running = True

    _drain_memory_queue()


# ── Tool declarations ─────────────────────────────────────────────────────────
TOOL_DECLARATIONS = [
    {
        "name": "open_app",
        "description": (
            "Opens any application, drive (e.g. 'D:', 'D drive', 'C:\\', 'This PC'), "
            "or folder on the Windows computer. "
            "Use this (or file_controller with action='open') whenever the user asks to open "
            "any app, drive, folder, website, or program — NEVER use cmd_control just to open a drive or folder."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "app_name": {
                    "type": "STRING",
                    "description": "Exact name of the application (e.g. 'WhatsApp', 'Chrome', 'Spotify')"
                }
            },
            "required": ["app_name"]
        }
    },
    {
        "name": "pc_calibration",
        "description": (
            "Query or refresh SONU AI's complete PC calibration memory (all installed Windows "
            "applications, project workspaces, and essential user files on Desktop/Documents/Downloads). "
            "Use action='find_app' or 'find_file' to locate exact paths, or action='calibrate' to rescan the PC."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "status | calibrate | find_app | find_file"
                },
                "query": {
                    "type": "STRING",
                    "description": "App name, file name, or workspace keyword to look up"
                },
                "category": {
                    "type": "STRING",
                    "description": "Optional file category: document | spreadsheet | presentation | code | design | media | folder"
                }
            },
            "required": ["action"]
        }
    },
    {
        "name": "web_search",
        "description": "Searches the web for any information.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query":  {"type": "STRING", "description": "Search query"},
                "mode":   {"type": "STRING", "description": "search (default) or compare"},
                "items":  {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Items to compare"},
                "aspect": {"type": "STRING", "description": "price | specs | reviews"}
            },
            "required": ["query"]
        }
    },
    {
        "name": "weather_report",
        "description": "Gets real-time weather information for a city.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "city": {"type": "STRING", "description": "City name"}
            },
            "required": ["city"]
        }
    },
    {
        "name": "send_message",
        "description": (
            "DIRECT INSTANT Messaging & Chat Reader ONLY (NEVER for scheduled/future messages!) across WhatsApp, "
            "Telegram, Messenger, Facebook, Instagram, Gmail/Email, LinkedIn, X, and Discord! "
            "Sends messages IMMEDIATELY right now, reads unread/recent chats (`action='read'` or `'unread'`), "
            "and edits/deletes messages (`edit_message`, `delete_message`, `clear_draft`). "
            "CRITICAL: For future/scheduled messages, NEVER use `send_message` or `schedule` — ALWAYS use `schedule_message`!"
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":       {"type": "STRING", "description": "send | read | unread | search_user | smart_reply | delete_message | unsend | clear_draft | edit_message | edit_draft (default: send)"},
                "receiver":     {"type": "STRING", "description": "Recipient contact name (Bangla or English), @username, email, phone, or comma-separated list of contacts"},
                "message_text": {"type": "STRING", "description": "Exact message text (or updated text when action='edit_message'/'edit_draft') in Bangla or English"},
                "target_text":  {"type": "STRING", "description": "Optional snippet of the specific sent message to delete/unsend or edit (defaults to last sent message)"},
                "topic":        {"type": "STRING", "description": "Topic/instruction to automatically draft and send a natural Bangla or English message"},
                "language":     {"type": "STRING", "description": "bn (Bangla) | en (English) when drafting from topic"},
                "subject":      {"type": "STRING", "description": "Email subject when platform='gmail'"},
                "platform":     {"type": "STRING", "description": "whatsapp | telegram | messenger | facebook | instagram | gmail | linkedin | x | discord (default: whatsapp)"},
                "limit":        {"type": "INTEGER", "description": "Number of recent messages/chats to read when action='read' (default: 10)"},
            },
            "required": []
        }
    },
    {
        "name": "schedule_message",
        "description": (
            "DEDICATED Scheduled Social & WhatsApp/Telegram Messaging System (strictly separate from direct `send_message`!). "
            "Use ONLY when the user explicitly asks to schedule or send a message at a FUTURE time/delay "
            "(e.g. 'রাত ১০ টায় মেসেজ পাঠিও', 'schedule a WhatsApp message in 30 minutes', 'send tomorrow at 9am'). "
            "Actions: schedule | list | cancel | clear_completed."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":         {"type": "STRING", "description": "schedule | list | cancel | clear_completed (default: schedule)"},
                "platform":       {"type": "STRING", "description": "whatsapp | telegram | messenger | facebook | instagram | gmail | linkedin | x | discord (default: whatsapp)"},
                "receiver":       {"type": "STRING", "description": "Recipient contact name, @username, phone, or email"},
                "message_text":   {"type": "STRING", "description": "Message text to send at the scheduled time"},
                "topic":          {"type": "STRING", "description": "Optional topic to auto-compose the scheduled message"},
                "scheduled_time": {"type": "STRING", "description": "When to send (e.g. '22:30', '2026-12-12 09:00', 'in 15 minutes', 'রাত ১০ টায়')"},
                "delay_minutes":  {"type": "NUMBER", "description": "Optional delay in minutes from now"},
                "id":             {"type": "STRING", "description": "Scheduled message ID when action='cancel'"},
            },
            "required": []
        }
    },
    {
        "name": "reminder",
        "description": "Sets a timed reminder using Windows Task Scheduler.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "date":    {"type": "STRING", "description": "Date in YYYY-MM-DD format"},
                "time":    {"type": "STRING", "description": "Time in HH:MM format (24h)"},
                "message": {"type": "STRING", "description": "Reminder message text"}
            },
            "required": ["date", "time", "message"]
        }
    },
    {
        "name": "youtube_video",
        "description": (
            "Controls YouTube in its OWN dedicated browser window (separate "
            "from general browsing). Use for ANY song/music/video request: "
            "playing videos, summarizing a video's content, getting video "
            "info, or showing trending videos. NEVER use browser_control to "
            "play songs."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "play | pause | resume | stop | volume_up | volume_down | volume_set | mute | unmute | summarize | get_info | trending (default: play — replaces any playing track in the single player)"},
                "query":  {"type": "STRING", "description": "Search query for play action"},
                "value":  {"type": "STRING", "description": "Volume percent (0-100) or step for volume_set / volume_up / volume_down"},
                "volume": {"type": "INTEGER", "description": "Optional integer volume level 0-100"},
                "save":   {"type": "BOOLEAN", "description": "Save summary to Notepad (summarize only)"},
                "region": {"type": "STRING", "description": "Country code for trending e.g. TR, US"},
                "url":    {"type": "STRING", "description": "Video URL for get_info action"},
            },
            "required": []
        }
    },
    {
        "name": "screen_process",
        "description": (
            "IMMEDIATELY capture and analyze the screen/camera the user is asking about and return the answer as text. "
            "Call this in the same turn whenever the user asks you to look at, see, inspect, read, or describe anything visual "
            "(PC screen, webcam, or phone screen/camera). It auto-selects the pinned source (phone requests are routed to the "
            "paired phone). NEVER say you cannot see without calling this first. Skip only for greetings/small-talk with no visual request."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "angle": {"type": "STRING", "description": "'screen' to capture active display, 'camera' for live webcam. Default: 'screen'"},
                "text":  {"type": "STRING", "description": "The question or instruction about the captured image"}
            },
            "required": ["text"]
        }
    },
    {
        "name": "camera_vision",
        "description": (
            "IMMEDIATELY capture a fresh webcam/phone-camera frame and answer visual questions about it. "
            "Call in the same turn whenever the user asks what you can see in front of the camera, what they are "
            "holding/wearing/doing, or to look at them. Phone-camera asks are routed to the paired phone automatically. "
            "NEVER guess camera content without calling this. NEVER use `document_qa` for camera input."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "question": {"type": "STRING", "description": "Visual question about what the live webcam sees (default: describe what is in front of the camera)"},
                "show_preview": {"type": "BOOLEAN", "description": "Optional: true to also open the live camera preview window"}
            },
            "required": []
        }
    },
    {
        "name": "vision_status",
        "description": (
            "Reports the selected PC/phone screen and camera sources, independent capture/cloud consent, "
            "local dependencies, and freshness of already-received phone frames. This is metadata-only: "
            "it does not start capture, open a device, or contact a provider. Use it to diagnose why an "
            "explicit screen/camera inspection is unavailable."
        ),
        "parameters": {"type": "OBJECT", "properties": {}, "required": []}
    },
    {
        "name": "set_vision_source",
        "description": (
            "Pins the visual source used by one-shot screen/camera inspection and the optional live feed. "
            "This only selects a source; it does NOT grant screen, camera, or cloud-vision consent and does not "
            "start a phone stream. For kind=screen choose desktop or mobile_screen; for kind=camera choose webcam, "
            "mobile_camera_front, or mobile_camera_back; for kind=live choose off, screen, or camera. "
            "For phone input, the user must also start Screen Share or a camera in Sonu Mobile Connect. "
            "A missing/stale pin is reported without silently substituting another source."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "kind": {"type": "STRING", "description": "screen | camera | live"},
                "source": {"type": "STRING", "description": "Source valid for kind: desktop | mobile_screen | webcam | mobile_camera_front | mobile_camera_back | off | screen | camera"},
                "device_id": {"type": "STRING", "description": "Optional exact paired-phone device ID for mobile sources"},
                "camera_index": {"type": "INTEGER", "description": "Optional PC webcam device index 0-16 when source=webcam"}
            },
            "required": ["kind", "source"]
        }
    },
    {
        "name": "voice_status",
        "description": (
            "Reports current microphone consent and PC/mobile audio route, whether the Live session is connected, "
            "wake-word model/listener availability, the actual energy/echo gate type, and local voice-identity readiness. "
            "Status does not capture audio and voiceprint matching is not authentication."
        ),
        "parameters": {"type": "OBJECT", "properties": {}, "required": []}
    },
    {
        "name": "computer_settings",
        "description": (
            "Controls the computer: volume (volume_up/volume_down/volume_set/mute/unmute/silent_on/silent_off), "
            "microphone (mic_mute/mic_unmute), camera privacy (camera_on/camera_off), brightness, "
            "window management (minimize/maximize/close_app/focus_window), keyboard shortcuts, "
            "typing text on screen, fullscreen, dark_mode, WiFi (wifi_on/wifi_off), "
            "Bluetooth (bluetooth_on/bluetooth_off), sleep, hibernate, restart, shutdown, cancel_shutdown, "
            "empty_recycle_bin, open_recycle_bin, PC cleanup & repair (clean_pc/clean_temp/clean_junk/optimize_pc/diagnose_pc/repair_pc/flush_dns/close_frozen_apps), "
            "scrolling, tab management, zoom, screenshots, lock screen, refresh/reload page, "
            "media playback (play/pause/next/previous), and per-app volume "
            "(app_volume/mute_app/unmute_app, including 'Sonu Players' / 'YouTube' player). "
            "Use for ANY single computer control command. NEVER route to agent_task."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "The action to perform (e.g. volume_up, volume_set, mute, unmute, silent_on, silent_off, mic_mute, mic_unmute, camera_on, camera_off, wifi_on, wifi_off, bluetooth_on, bluetooth_off, sleep, hibernate, restart, shutdown, cancel_shutdown, lock, empty_recycle_bin, close_app, minimize, maximize, app_volume, mute_app)"},
                "description": {"type": "STRING", "description": "Natural language description of what to do"},
                "value":       {"type": "STRING", "description": "Optional value: volume level (0-100), brightness (0-100), app name, or text to type"},
                "app_name":    {"type": "STRING", "description": "Target app name for close_app, minimize, maximize, or app_volume/mute_app (e.g. 'Spotify', 'Chrome', 'Sonu Players')"}
            },
            "required": []
        }
    },
    {
        "name": "browser_control",
        "description": (
            "Controls web browsers and multi-browser tabs (`Chrome`, `Edge`, `Brave`, `Firefox`): "
            "list_tabs (inspect all open tabs across browsers), switch_tab (switch to an exact open tab by title/number), "
            "close_tab, scroll (screen-verified viewport scrolling), go_to, search, click, type, fill_form, close. "
            "NEVER use this tool to play songs/videos — use `video_player` or `youtube_video` instead."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "list_tabs | switch_tab | close_tab | scroll | go_to | search | click | type | fill_form | smart_click | smart_type | get_text | press | close"},
                "tab":         {"type": "STRING", "description": "Tab title/keyword for switch_tab or close_tab (e.g. 'Fiverr', 'Arena', 'Gmail')"},
                "tab_index":   {"type": "INTEGER", "description": "1-based tab number for switch_tab"},
                "url":         {"type": "STRING", "description": "URL for go_to action"},
                "query":       {"type": "STRING", "description": "Search query for search action or tab query"},
                "selector":    {"type": "STRING", "description": "CSS selector for click/type"},
                "text":        {"type": "STRING", "description": "Text to click or type"},
                "description": {"type": "STRING", "description": "Element description for smart_click/smart_type"},
                "direction":   {"type": "STRING", "description": "up or down for scroll"},
                "key":         {"type": "STRING", "description": "Key name for press action"},
                "incognito":   {"type": "BOOLEAN", "description": "Open in private/incognito mode"},
                "browser_name": {"type": "STRING", "description": "chrome | edge | brave | firefox — target specific browser"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "video_player",
        "description": (
            "Sonu's dedicated built-in Advanced Cinema Video & Audio Player (`Single-Play, Auto-Stop`). "
            "ALWAYS use this tool when the user asks to play/open/pause/stop any local or project video/movie/song! "
            "Plays ONLY the single requested item and stops/closes cleanly when finished (never autoplays random next tracks)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":  {"type": "STRING", "description": "play | pause | resume | stop | close | volume | speed | seek"},
                "path":    {"type": "STRING", "description": "Local file path or video/song title to play"},
                "query":   {"type": "STRING", "description": "Search query if path is unknown"},
                "volume":  {"type": "INTEGER", "description": "Volume 0-200% (supports 200% amplifier boost)"},
                "speed":   {"type": "NUMBER", "description": "Playback speed 0.5 to 2.0"},
                "seconds": {"type": "NUMBER", "description": "Target timestamp in seconds for seek"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "image_editor",
        "description": (
            "Image generation and editing tools. Current routed actions: "
            + ", ".join(IMAGE_EDITOR_PUBLIC_ACTIONS) + ". "
            "IMPORTANT: when the user asks to create/draw/make an image of a specific "
            "subject (object, person, place, logo, scene), you MUST call this tool with "
            "action='generate' and prompt = the user's EXACT requested subject, preserving "
            "every specific name/object/detail — never substitute a generic scene and never "
            "just describe the image in words instead of generating it."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":        {"type": "STRING", "description": " | ".join(IMAGE_EDITOR_PUBLIC_ACTIONS)},
                "image_path":    {"type": "STRING", "description": "Source image path for editing"},
                "output_path":   {"type": "STRING", "description": "Optional output file/folder path"},
                "prompt":        {"type": "STRING", "description": "Detailed visual prompt or style instruction"},
                "brand_name":    {"type": "STRING", "description": "Brand name for create_logo"},
                "tagline":       {"type": "STRING", "description": "Optional tagline for create_logo"},
                "lut_preset":    {"type": "STRING", "description": "3D LUT preset (e.g. teal_and_orange_cinema, kodak_2383_film, golden_hour_sunset, cyberpunk_neon)"},
                "aspect_ratio":  {"type": "STRING", "description": "1:1 | 9:16 | 16:9 | 4:5"},
                "headline":      {"type": "STRING", "description": "Headline text for add_typography"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "video_editor",
        "description": (
            "Video editing and project-build tools. Current routed actions: "
            + ", ".join(VIDEO_EDITOR_PUBLIC_ACTIONS) + "."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": " | ".join(VIDEO_EDITOR_PUBLIC_ACTIONS)},
                "video_path":  {"type": "STRING", "description": "Source video path (or reference image for create_video)"},
                "output_path": {"type": "STRING", "description": "Optional output .mp4/.mp3 path"},
                "title":       {"type": "STRING", "description": "Title for create_video"},
                "prompt":      {"type": "STRING", "description": "Detailed storyboard/editing instruction"},
                "start_sec":   {"type": "NUMBER", "description": "Start time in seconds for trim"},
                "end_sec":     {"type": "NUMBER", "description": "End time in seconds for trim"},
                "speed":       {"type": "NUMBER", "description": "Speed multiplier 0.5 to 2.0 for speed_ramp"},
                "lut_preset":  {"type": "STRING", "description": "3D LUT preset name for color_grade_lut"},
                "clips":       {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Video paths for merge"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "notification_memory",
        "description": (
            "Query Sonu's persistent Social & App Notification Memory (WhatsApp, Messenger, Telegram, "
            "Missed/Incoming Calls, Fiverr, Gmail). Use whenever the user asks who messaged, who called, "
            "or whether any notifications arrived."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "app":         {"type": "STRING", "description": "Optional app filter: WhatsApp | Messenger | Telegram | Call | Fiverr | Email"},
                "since_hours": {"type": "NUMBER", "description": "Lookback window in hours (default 48)"},
                "unread_only": {"type": "BOOLEAN", "description": "Only return unannounced notifications"}
            },
            "required": []
        }
    },
    {
        "name": "file_controller",
        "description": (
            "Manages files and folders: list, create, delete, move, copy, rename, read, write, "
            "find, disk usage, zip/unzip, and full auto-organization. The 'organize' action "
            "groups loose files into category subfolders (Images, Documents, Spreadsheets, "
            "Code, ...) in mode by_type, by month in by_date, or by AI in mode ai. Use "
            "dry_run=true to preview first. 'undo_organize' restores the last run."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "open | read | list | create_file | create_folder | delete | move | copy | rename | write | find | largest | disk_usage | organize_desktop | organize | undo_organize | info | zip | unzip"},
                "path":        {"type": "STRING", "description": "File or folder path/name (e.g. 'desktop/Titon', 'Titon', 'desktop', 'downloads', 'documents')"},
                "scope":       {"type": "STRING", "description": "For organize: desktop | downloads | documents | pictures | music | videos | home | <custom path>"},
                "mode":        {"type": "STRING", "description": "For organize: by_type (default) | by_date | ai"},
                "dry_run":     {"type": "BOOLEAN", "description": "For organize: preview only, move nothing"},
                "include_subfolders": {"type": "BOOLEAN", "description": "For organize: also process files in subfolders"},
                "destination": {"type": "STRING", "description": "Destination path for move/copy/zip/unzip"},
                "new_name":    {"type": "STRING", "description": "New name for rename"},
                "content":     {"type": "STRING", "description": "Content for create_file/write"},
                "name":        {"type": "STRING", "description": "File name to search for"},
                "extension":   {"type": "STRING", "description": "File extension to search (e.g. .pdf)"},
                "count":       {"type": "INTEGER", "description": "Number of results for largest"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "cmd_control",
        "description": (
            "Runs CMD/terminal commands via natural language: disk space, processes, "
            "system info, network, find files, or anything in the command line."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "task":    {"type": "STRING", "description": "Natural language description of what to do"},
                "visible": {"type": "BOOLEAN", "description": "Open visible CMD window. Default: true"},
                "command": {"type": "STRING", "description": "Optional: exact command if already known"},
            },
            "required": ["task"]
        }
    },
    {
        "name": "desktop_control",
        "description": "Controls the desktop: wallpaper, organize, clean, list, stats.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "wallpaper | wallpaper_url | organize | clean | list | stats | task"},
                "path":   {"type": "STRING", "description": "Image path for wallpaper"},
                "url":    {"type": "STRING", "description": "Image URL for wallpaper_url"},
                "mode":   {"type": "STRING", "description": "by_type or by_date for organize"},
                "task":   {"type": "STRING", "description": "Natural language desktop task"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "code_helper",
        "description": "Writes, edits, explains, runs, or builds code files.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "write | edit | explain | run | build | auto (default: auto)"},
                "description": {"type": "STRING", "description": "What the code should do or what change to make"},
                "language":    {"type": "STRING", "description": "Programming language (default: python)"},
                "output_path": {"type": "STRING", "description": "Where to save the file"},
                "file_path":   {"type": "STRING", "description": "Path to existing file for edit/explain/run/build"},
                "code":        {"type": "STRING", "description": "Raw code string for explain"},
                "args":        {"type": "STRING", "description": "CLI arguments for run/build"},
                "timeout":     {"type": "INTEGER", "description": "Execution timeout in seconds (default: 30)"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "dev_agent",
        "description": "Builds complete multi-file projects from scratch: plans, writes files, installs deps, opens VSCode, runs and fixes errors.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "description":  {"type": "STRING", "description": "What the project should do"},
                "language":     {"type": "STRING", "description": "Programming language (default: python)"},
                "project_name": {"type": "STRING", "description": "Optional project folder name"},
                "timeout":      {"type": "INTEGER", "description": "Run timeout in seconds (default: 30)"},
            },
            "required": ["description"]
        }
    },
    {
        "name": "project_manager",
        "description": (
            "Strict Domain-Isolated Specialist Creation Studio (`Deep Thinker` + Dedicated Specialist Teams): "
            "1) `html_web` -> Pure HTML5/CSS3/JS Static Website (`index.html`, `styles.css`, `script.js` — opens in browser tab, NEVER turns into Python/Desktop App or APK!); "
            "2) `php_web` / `php_cms` / `laravel_web` -> Dedicated PHP / PHP CMS / Laravel 11 MVC Teams; "
            "3) `modern_js_web` / `fullstack_app` / `desktop_app` / `android_apk` / `mobile_cross` / `game_dev` -> Dedicated Software & Mobile Teams; "
            "4) `image_studio` -> Pure Image Studio Agent (Real Gemini/Imagen + OpenRouter + Bangla/English Poetic Calligraphy — ZERO HTML!); "
            "5) `video_studio` -> Pure GPU Cinema Video & Timeline Editor Agent (1080p/720p MP4 + Cloud Neural Bangla/English Voiceover — ZERO HTML!); "
            "6) `office_docs` -> Pure Word/Excel/PPTX Specialist; "
            "7) `social_draft` -> Dedicated Social Campaign Agent (NEVER auto-publishes!). "
            "Always pass `action='create_and_build'` when creating a new project, or `action='stop', project='all'` to stop all running projects."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":         {"type": "STRING", "description": "create_and_build | build | run_app | stop | inspect | list | status | read_file | focus | create | rename | delete | add_reference | set_intro"},
                "project":        {"type": "STRING", "description": "Project title or ID (or 'all' to inspect or stop all projects)"},
                "source_project": {"type": "STRING", "description": "Optional parent project title/ID"},
                "app_kind":       {"type": "STRING", "description": "html_web | php_web | php_cms | laravel_web | modern_js_web | fullstack_app | desktop_app | android_apk | mobile_cross | game_dev | image_studio | video_studio | office_docs | social_draft | auto"},
                "title":          {"type": "STRING", "description": "Project title"},
                "intro":          {"type": "STRING", "description": "Complete specification/features/brief for the 9-Agent Universal Studio"},
                "task":           {"type": "STRING", "description": "Update or feature instruction when building an existing project"},
                "new_name":       {"type": "STRING", "description": "New project title when renaming"},
                "file":           {"type": "STRING", "description": "File name/relative path inside the project workspace for read_file"},
                "reference_path": {"type": "STRING", "description": "Reference file path or live website URL"},
                "workspace":      {"type": "STRING", "description": "Optional custom local folder path (NEVER pass a URL here)"},
                "notes":          {"type": "STRING", "description": "Progress notes or brief to add"},
                "open_panel":     {"type": "BOOLEAN", "description": "True if user explicitly asks to open the Projects window"},
            },
            "required": []
        }
    },
    {
        "name": "social_post_agent",
        "description": (
            "Dedicated Social Media Campaign & Publishing Agent! Always ready to prepare Bangla or English "
            "social posts, hashtags, and media packages (`action='draft'`) AND publish to Facebook, Instagram, "
            "LinkedIn, or X (`action='publish'`) STRICTLY AFTER explicit user permission!"
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":     {"type": "STRING", "description": "draft | preview | publish"},
                "platform":   {"type": "STRING", "description": "facebook | instagram | linkedin | x"},
                "title":      {"type": "STRING", "description": "Post topic or headline"},
                "message":    {"type": "STRING", "description": "Post caption/copy in Bangla or English"},
                "media_path": {"type": "STRING", "description": "Optional local image (.png/.jpg) or video (.mp4) path"},
                "project":    {"type": "STRING", "description": "Optional Studio project name whose generated image/video should be attached"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "voice_identity",
        "description": (
            "Local Biometric Speaker Voice Recognition & Memory! Enrolls, verifies, identifies, "
            "and remembers who is speaking by their physical voiceprint across sessions. "
            "Call `action='enroll'` with `name` when the user says 'remember my voice' / 'আমার ভয়েস চিনে রাখো'. "
            "Call `action='identify'` or `'verify'` when the user asks 'who am I by my voice?' / 'বলো আমি কে কথা বলছি?'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "enroll | identify | verify | list | status | delete"},
                "name":   {"type": "STRING", "description": "Speaker's name (e.g. 'Titon') when enrolling, verifying, or deleting"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "connected_app",
        "description": (
            "Dedicated Native Connected Apps Engine --- each app runs in Sonu's OWN app window (never Chrome) --- "
            "for Facebook, Instagram, WhatsApp, Messenger, Telegram, Email (Gmail), Google Home, LinkedIn, X (Twitter) and Discord. "
            "Executes reading/searching/sending messages & emails SILENTLY IN THE BACKGROUND (`background=true`) "
            "without popping windows in front of the user unless `action='open'` or login/QR is needed. "
            "Also handles Chief-Sonu-Only `action='publish'` (posts/tweets/images/videos) ONLY after explicit user permission!"
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "app":        {"type": "STRING", "description": "facebook | instagram | whatsapp | messenger | gmail | email | google_home | linkedin | x | twitter | google | youtube | drive | calendar | maps | github"},
                "action":     {"type": "STRING", "description": "open | close | status | login | send | read | unread | search | search_user | delete_message | unsend | clear_draft | edit_message | edit_draft | publish | post | control_home"},
                "background": {"type": "BOOLEAN", "description": "Run silently in background without opening window in front of user (default true for read/search/send/publish; false for open)"},
                "service":    {"type": "STRING", "description": "For google: gmail | youtube | drive | calendar | google_home | maps | account"},
                "query":      {"type": "STRING", "description": "Search query, contact name (Bangla/English/fuzzy), or smart-home command"},
                "phone":      {"type": "STRING", "description": "Phone number with country code for WhatsApp"},
                "to":         {"type": "STRING", "description": "Recipient contact name (Bangla/English), email, or phone"},
                "message":    {"type": "STRING", "description": "Message text or post caption in Bangla or English"},
                "media_path": {"type": "STRING", "description": "Optional local image/video path when publishing (requires explicit user confirmation)"},
                "topic":      {"type": "STRING", "description": "Topic/instruction to draft message automatically"},
                "language":   {"type": "STRING", "description": "bn | en"},
                "subject":    {"type": "STRING", "description": "Email subject when app='gmail'"},
            },
            "required": []
        }
    },
    {
        "name": "agent_task",
        "description": (
            "Starts a supervised background task OR a persistent recurring/periodic interval loop! "
            "Use for: (1) ANY recurring/periodic task ('every 30 to 40 seconds scroll down', 'প্রতি ৩০-৪০ সেকেন্ড পরপর স্ক্রোল করো', 'keep checking screen every minute until stopped'), "
            "or (2) complex multi-step tasks ('research X and save to file'). "
            "Call ONCE per goal (replaces any prior loop on the same domain). NEVER use for software projects or Steam/Epic."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "goal":     {"type": "STRING", "description": "Complete description including exact interval (e.g. 'every 30 to 40 seconds') and constraints (e.g. 'Do NOT refresh')"},
                "priority": {"type": "STRING", "description": "low | normal | high (default: normal)"}
            },
            "required": ["goal"]
        }
    },
    {
        "name": "computer_control",
        "description": "Direct computer control: type, click, hotkeys, scroll, move mouse, screenshots, find elements on screen.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "type | smart_type | click | double_click | right_click | hotkey (or hotkeys) | press | scroll | move | copy | paste | screenshot | wait | clear_field | focus_window | list_windows | close_window | screen_find | screen_click | random_data | user_data"},
                "text":        {"type": "STRING", "description": "Text to type or paste"},
                "x":           {"type": "INTEGER", "description": "X coordinate"},
                "y":           {"type": "INTEGER", "description": "Y coordinate"},
                "keys":        {"type": "STRING", "description": "Key combination e.g. 'ctrl+c'"},
                "key":         {"type": "STRING", "description": "Single key e.g. 'enter'"},
                "direction":   {"type": "STRING", "description": "up | down | left | right"},
                "amount":      {"type": "INTEGER", "description": "Scroll amount (default: 3)"},
                "seconds":     {"type": "NUMBER",  "description": "Seconds to wait"},
                "title":       {"type": "STRING",  "description": "Window title for focus_window"},
                "description": {"type": "STRING",  "description": "Element description for screen_find/screen_click"},
                "type":        {"type": "STRING",  "description": "Data type for random_data"},
                "field":       {"type": "STRING",  "description": "Field for user_data: name|email|city"},
                "clear_first": {"type": "BOOLEAN", "description": "Clear field before typing (default: true)"},
                "path":        {"type": "STRING",  "description": "Save path for screenshot"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "game_updater",
        "description": (
            "THE ONLY tool for ANY Steam or Epic Games request. "
            "Use for: installing, downloading, updating games, listing installed games, "
            "checking download status, scheduling updates. "
            "ALWAYS call directly for any Steam/Epic/game request. "
            "NEVER use agent_task, browser_control, or web_search for Steam/Epic."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":    {"type": "STRING",  "description": "update | install | list | download_status | schedule | cancel_schedule | schedule_status (default: update)"},
                "platform":  {"type": "STRING",  "description": "steam | epic | both (default: both)"},
                "game_name": {"type": "STRING",  "description": "Game name (partial match supported)"},
                "app_id":    {"type": "STRING",  "description": "Steam AppID for install (optional)"},
                "hour":      {"type": "INTEGER", "description": "Hour for scheduled update 0-23 (default: 3)"},
                "minute":    {"type": "INTEGER", "description": "Minute for scheduled update 0-59 (default: 0)"},
                "shutdown_when_done": {"type": "BOOLEAN", "description": "Shut down PC when download finishes"},
            },
            "required": []
        }
    },
    {
        "name": "flight_finder",
        "description": "Searches Google Flights and speaks the best options.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "origin":      {"type": "STRING",  "description": "Departure city or airport code"},
                "destination": {"type": "STRING",  "description": "Arrival city or airport code"},
                "date":        {"type": "STRING",  "description": "Departure date (any format)"},
                "return_date": {"type": "STRING",  "description": "Return date for round trips"},
                "passengers":  {"type": "INTEGER", "description": "Number of passengers (default: 1)"},
                "cabin":       {"type": "STRING",  "description": "economy | premium | business | first"},
                "save":        {"type": "BOOLEAN", "description": "Save results to Notepad"},
            },
            "required": ["origin", "destination", "date"]
        }
    },
    {
        "name": "system_status",
        "description": (
            "Reports real-time computer status: battery, CPU, memory/RAM, disk/storage, "
            "network/WiFi, system uptime, and top running processes. "
            "Use when the user asks about system health, performance, battery, storage space, "
            "internet connection, or what's running on the computer."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "focus": {
                    "type": "STRING",
                    "description": "Optional focus area: overview | battery | cpu | memory | disk | network | processes | uptime. Default: overview"
                }
            },
            "required": []
        }
    },
    {
        "name": "set_mode",
        "description": (
            "Sets SonuAI's conversation mode/persona. "
            "Use when the user says things like: "
            "'girlfriend mode', 'normal mode', 'crazy friend', 'butler mode', "
            "'engaging mode', 'switch your mode', 'o'zgartir'. "
            "This persists across sessions. Modes: "
            "normal | girlfriend | crazy_friend | butler | friend | casual."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "mode": {
                    "type": "STRING",
                    "description": "One of: normal | girlfriend | crazy_friend | butler | friend | casual"
                }
            },
            "required": ["mode"]
        }
    },
    {
        "name": "set_voice",
        "description": (
            "Reports/locks SonuAI's speaking voice. POLICY: all companions "
            "use the single fixed female voice Zephyr — calling this never "
            "changes the real voice; characters differ only via persona, "
            "mode and mood. Use when the user asks about or tries to change "
            "the voice (e.g. 'change voice', 'speak with a male voice')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "voice": {
                    "type": "STRING",
                    "description": "One of: " + " | ".join(VOICE_NAMES)
                }
            },
            "required": ["voice"]
        }
    },
    {
        "name": "set_mood",
        "description": (
            "Sets SonuAI's mood/energy within the current mode. "
            "Use when the user asks for calmer, more playful, more romantic, or stricter tone. "
            "This persists across sessions."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "mood": {
                    "type": "STRING",
                    "description": "One of: calm | playful | romantic | strict"
                }
            },
            "required": ["mood"]
        }
    },
    {
        "name": "set_language",
        "description": (
            "Switches the assistant's speaking/writing language. "
            "ONLY three languages exist — anything else must be refused: "
            "hi (Hindi, the default) | en (English) | bn (Bengali). "
            "Use when the user says 'हिन्दी में बात करो', 'switch to English', "
            "'বাংলায় কথা বলো' or similar. Persists across sessions."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "language": {
                    "type": "STRING",
                    "description": "One of: hi | en | bn  (hi = Hindi default)"
                }
            },
            "required": ["language"]
        }
    },
    {
        "name": "set_character",
        "description": (
            "Switches the active companion character. Each character has its OWN "
            "memory, voice and personality: bestfriend | girlfriend | daughter | sister. "
            "Use when the user says 'best friend mode', 'girlfriend হয়ে কথা বলো', "
            "'switch to sister' etc. Persists across sessions."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "character": {
                    "type": "STRING",
                    "description": "One of: bestfriend | girlfriend | daughter | sister"
                }
            },
            "required": ["character"]
        }
    },
    {
        "name": "save_memory",
        "description": (
            "Save an important personal fact about the user to long-term memory. "
            "Call this silently whenever the user reveals something worth remembering: "
            "name, age, city, job, preferences, hobbies, relationships, projects, or future plans. "
            "Do NOT call for: weather, reminders, searches, or one-time commands. "
            "Do NOT announce that you are saving — just call it silently. "
            "Values must be in English regardless of the conversation language."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": (
                        "identity — name, age, birthday, city, job, language, nationality | "
                        "preferences — favorite food/color/music/film/game/sport, hobbies | "
                        "projects — active projects, goals, things being built | "
                        "relationships — friends, family, partner, colleagues | "
                        "wishes — future plans, things to buy, travel dreams | "
                        "notes — habits, schedule, anything else worth remembering"
                    )
                },
                "key":   {"type": "STRING", "description": "Short snake_case key (e.g. name, favorite_food, sister_name)"},
                "value": {"type": "STRING", "description": "Concise value in English (e.g. Alex, pizza, older sister)"},
            },
            "required": ["category", "key", "value"]
        }
    },
    {
        "name": "memory_backup",
        "description": (
            "Create and verify a compressed local backup of saved lifelong memory, or check the "
            "rolling-backup status. Backups stay inside SonuAI's existing local memory vault; "
            "this tool never restores, exports, or deletes memory. Use only when the user asks "
            "to back up or check memory backups."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "create (default) | status"}
            },
            "required": []
        }
    },
    {
        "name": "recall_memory",
        "description": (
            "Search Sonu's 4-Layer Lifelong Memory (active facts, 6-12+ month timeline diary, "
            "historical 'before vs now' changes, and Monthly Life Chapters). "
            "Supports natural semantic & timeline queries in Bangla, Hindi, or English "
            "(e.g. 'name', 'সমুদ্রের ধারে ঘুরতে', '6 months ago', 'last month', 'আগে কী পছন্দ করতাম')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query":    {"type": "STRING", "description": "What to look for (e.g. 'favorite food', 'sister', 'project')"},
                "category": {"type": "STRING", "description": "Optional: identity | preferences | projects | relationships | wishes | notes"}
            },
            "required": ["query"]
        }
    },
    {
        "name": "forget_memory",
        "description": (
            "Delete a specific fact from the active character's and shared global long-term memory. "
            "This does not erase the separate user profile or inactive characters' private memories. "
            "Use when the user asks to forget/remove a saved fact, e.g. 'forget that I like X'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "key":      {"type": "STRING", "description": "The key to remove (e.g. 'name', 'favorite_food', 'sister_name')"},
                "category": {"type": "STRING", "description": "Category containing the key: identity | preferences | projects | relationships | wishes | notes (default notes)"}
            },
            "required": ["key"]
        }
    },
    {
        "name": "clear_memory",
        "description": (
            "Clear the active character's and shared global long-term memory, or just one category. "
            "This does not reset user-profile settings or erase inactive characters' private memories. "
            "Use when the user asks to clear/reset saved memory, e.g. 'forget everything'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {"type": "STRING", "description": "Optional: only clear this category (identity | preferences | projects | relationships | wishes | notes). Empty = clear everything."}
            },
            "required": []
        }
    },
    {
        "name": "task_manager",
        "description": (
            "Check or control background agent tasks started via agent_task. "
            "Use for: 'how is my task going?', 'status of my task', 'cancel that task', "
            "'what tasks are running?'. You get a task_id when you start agent_task."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":  {"type": "STRING", "description": "status | list | cancel"},
                "task_id": {"type": "STRING", "description": "Task ID for status/cancel"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "clipboard",
        "description": (
            "Manage the system clipboard: read what's copied, copy text, paste it, "
            "clear it, or recall recent copied items. "
            "Use for 'copy that to clipboard', 'what's on my clipboard?', 'paste it'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "get | set | paste | clear | history | copy_last"},
                "text":   {"type": "STRING", "description": "Text for set/copy action"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "vision_gesture",
        "description": (
            "Full-body computer vision using the camera. Free, local, no AI API. "
            "Modes (continuous): 'gesture' recognizes hand gestures and finger counts; "
            "'air_mouse' moves the cursor with the index finger (pinch to click); "
            "'volume' controls volume via thumb-index pinch; 'motion' detects movement; "
            "'posture' reports body pose (arms raised, leaning); 'objects' runs YOLO object detection. "
            "One-shot actions: 'face_count' counts people, 'qr' reads a QR code, 'ocr' reads text, "
            "'background_remove' saves a transparent subject cutout, 'describe' captions the scene, "
            "'vqa' answers a question about the scene, 'register_face' enrolls a local face profile, "
            "'identify_face'/'verify_identity' recognizes an enrolled face, 'multimodal' asks the configured vision model, "
            "'snapshot' describes what's on camera. "
            "Use when the user asks about gestures, wants hand control, or camera actions."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "start | stop | camera_on | camera_off | record_start | record_stop | face_count | qr | ocr | background_remove | describe | vqa | register_face | identify_face | verify_identity | multimodal | snapshot | status"},
                "mode":   {"type": "STRING", "description": "preview | gesture | air_mouse | volume | motion | posture | objects (for start)"},
                "text":   {"type": "STRING", "description": "Optional question, OCR text, or face profile name"},
                "name":   {"type": "STRING", "description": "Face profile name for register_face"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "mobile_control",
        "description": (
            "Complete Android System Assistant via QR-paired SONU AI Mobile Agent ('open_qr_setup' shows QR). "
            "Never blocks phone music, videos, or calls! Supports: 'status', "
            "'open_app' (all 29 flagship apps: TikTok, YouTube, WhatsApp, Facebook, Messenger, Instagram, "
            "Threads, Telegram, X/Twitter, Discord, LinkedIn, Chrome, Gmail, Google Maps, CapCut, Camera, "
            "Gallery, Files, Settings, Google Home, Clock, Fiverr, Calendar, Phone, Play Store, Drive, "
            "Contacts, Music, plus eligible installed apps. Payment and financial apps are excluded "
            "from discovery, sync, launch, search, and remote control), "
            "'search_in_app' (YouTube/TikTok/Maps/Play Store/Music/Fiverr), "
            "'send_message' (WhatsApp/Messenger/Telegram/Instagram/SMS chat in Bangla/Hindi/English), "
            "'compose_email' (Gmail), 'navigate_maps' (Google Maps), 'set_alarm', 'set_timer', "
            "'add_calendar_event', 'media_control' (play | pause | next | previous), "
            "'take_photo' (saves high-res photo to Phone Gallery & PC), "
            "'start_video_record', 'stop_video_record', 'read_screen' (UI tree + silent screenshot + "
            "lifelong memory ingestion), 'recall_memory' (search past mobile screen/camera memories), "
            "'tap' (by x/y OR visible button 'text'), 'long_press', 'swipe', 'scroll' (up/down/left/right), "
            "'type', 'back', 'home', 'recents', 'notifications', 'quick_settings', 'screenshot', "
            "'camera_front', 'camera_back', 'camera_off', 'screen_share_on', 'screen_share_off', "
            "'flashlight_on', 'flashlight_off', 'volume_set', 'dial', and 'audio_route'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "status | open_qr_setup | open_app | search_in_app | send_message | compose_email | navigate_maps | set_alarm | set_timer | add_calendar_event | media_control | take_photo | start_video_record | stop_video_record | read_screen | recall_memory | tap | long_press | swipe | scroll | type | back | home | recents | notifications | camera_front | camera_back | camera_off | screen_share_on | screen_share_off | flashlight_on | flashlight_off | volume_set | dial | audio_route"},
                "app_name":    {"type": "STRING", "description": "Android app name (e.g. TikTok, WhatsApp, YouTube, Fiverr, Music) or package"},
                "query":       {"type": "STRING", "description": "Search query, destination, or memory search text"},
                "recipient":   {"type": "STRING", "description": "Contact name, username, or email recipient"},
                "phone":       {"type": "STRING", "description": "Phone number for WhatsApp / SMS / Dialer"},
                "text":        {"type": "STRING", "description": "Message body, text to type (Bangla/Hindi/English), or button label to tap"},
                "subject":     {"type": "STRING", "description": "Email subject or event title"},
                "command":     {"type": "STRING", "description": "play | pause | play_pause | next | previous for media_control"},
                "facing":      {"type": "STRING", "description": "back | front for take_photo / start_video_record"},
                "hour":        {"type": "INTEGER", "description": "Alarm hour (0-23) for set_alarm"},
                "minute":      {"type": "INTEGER", "description": "Alarm minute (0-59) for set_alarm"},
                "seconds":     {"type": "INTEGER", "description": "Timer duration in seconds for set_timer"},
                "submit":      {"type": "BOOLEAN", "description": "Whether to press Send / Enter after typing"},
                "direction":   {"type": "STRING", "description": "up | down | left | right for scroll"},
                "x":           {"type": "NUMBER", "description": "X coordinate on phone screen"},
                "y":           {"type": "NUMBER", "description": "Y coordinate on phone screen"},
                "value":       {"type": "STRING", "description": "Volume level (0-100), phone number, URL, or audio route"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "notify",
        "description": (
            "Sends a Windows toast notification popup (title + message). "
            "Use when the user asks to notify/alert me at a moment, pop a notification, "
            "or remind me with a popup, e.g. 'notify me when the download finishes'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "message": {"type": "STRING", "description": "The notification message text (required)"},
                "title":   {"type": "STRING", "description": "Optional title (default: Sonu AI)"}
            },
            "required": ["message"]
        }
    },
    {
        "name": "daily_briefing",
        "description": (
            "Morning briefing: today's date/time, weather for the user's city, "
            "key facts remembered about them, and system status. "
            "Use when the user says 'good morning', 'daily briefing', 'brief me', "
            "or asks what's going on today."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "city": {"type": "STRING", "description": "Optional city for weather (defaults to saved memory)"}
            },
            "required": []
        }
    },
    {
        "name": "schedule",
        "description": (
            "Sets an IN-APP VOICE COUNTDOWN TIMER ONLY (fires locally after N seconds so Sonu speaks a local alert). "
            "NEVER use `schedule` for WhatsApp, Telegram, or social messages! "
            "For direct messaging use `send_message`; for scheduled future messages use `schedule_message`."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":  {"type": "STRING", "description": "set | list | cancel (default: list)"},
                "seconds": {"type": "INTEGER", "description": "Delay in seconds (set only, min 10)"},
                "message": {"type": "STRING", "description": "What to say/notify when it fires"},
                "id":      {"type": "INTEGER", "description": "Schedule id to cancel"}
            },
            "required": []
        }
    },
    {
        "name": "wake_word",
        "description": (
            "Controls the hands-free wake word listener ('Hey SonuAI'). "
            "When active, SonuAI sleeps until the wake word is said, then listens. "
            "'record' samples your voice and builds a 'Hey SonuAI' reference; "
            "'train' trains and exports the local ONNX wake-word model from recorded clips. "
            "Use when the user says 'activate wake word', 'record the wake word', "
            "'train wake word', 'listen for hey sonuai', or any wake-word command."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "start | stop | status | record | train (default: status)"},
                "clips":  {"type": "INTEGER", "description": "Number of clips to record for 'record' (default: 5)"}
            },
            "required": []
        }
    },
    {
        "name": "create_presentation",
        "description": (
            "Generates a PowerPoint (.pptx) file from a simple request and saves it "
            "to Documents/SonuAI. Use for 'make me a presentation about X', "
            "'create slides about Y'. Pass the topic as title and the slides with "
            "their bullet points. After creating, tell the user where it was saved."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "title": {
                    "type": "STRING",
                    "description": "Presentation title / topic"
                },
                "filename": {
                    "type": "STRING",
                    "description": "Optional file name without extension (defaults to title)"
                },
                "slides": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "title":   {"type": "STRING", "description": "Slide heading"},
                            "bullets": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Bullet points for the slide"}
                        },
                        "required": ["title"]
                    },
                    "description": "List of slides, each with a title and bullet points"
                }
            },
            "required": ["title"]
        }
    },
    {
        "name": "create_spreadsheet",
        "description": (
            "Creates an Excel (.xlsx) spreadsheet with headers and data rows and saves it "
            "to Documents/SonuAI. Use for 'make a spreadsheet of ...', "
            "'create a table with columns ... and these values'. "
            "After creating, tell the user where it was saved."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "filename":  {"type": "STRING", "description": "File name without extension"},
                "sheet_name": {"type": "STRING", "description": "Optional sheet name (default: Sheet1)"},
                "headers":   {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Column headers"},
                "rows":      {"type": "ARRAY", "items": {"type": "ARRAY", "items": {"type": "STRING"}}, "description": "Data rows; each row is an array of cell values"}
            },
            "required": ["filename"]
        }
    },
    {
        "name": "smart_home_control",
        "description": (
            "Controls smart home devices (lights, switches, plugs, thermostats) registered "
            "in config/smart_home.json. Supports Home Assistant, a custom webhook, or a "
            "simulated mode for testing. Actions: turn_on, turn_off, toggle, set_level, "
            "status. Use for 'turn on the living room light', 'set brightness to 50', "
            "'what is the state of the AC'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "turn_on | turn_off | toggle | set_level | status (default: status)"},
                "device": {"type": "STRING", "description": "Device id or name from smart_home.json"},
                "value":  {"type": "NUMBER", "description": "Level for set_level (e.g. brightness percent 0-100)"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "gmail",
        "description": (
            "Sends, reads, and searches Gmail (works via Sonu's own native Gmail app window, Google OAuth, "
            "or Gmail App Password — zero setup needed if you are signed in to Gmail in Sonu's app!). "
            "Supports Bangla & English emails and automatic topic-based drafting."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":   {"type": "STRING", "description": "send | read | unread | search (default: send)"},
                "to":       {"type": "STRING", "description": "Recipient email address (send)"},
                "subject":  {"type": "STRING", "description": "Email subject (send)"},
                "body":     {"type": "STRING", "description": "Email body text in Bangla or English"},
                "topic":    {"type": "STRING", "description": "Topic/instruction to draft email automatically"},
                "language": {"type": "STRING", "description": "bn | en"},
                "query":    {"type": "STRING", "description": "Search query or sender name (search)"},
                "limit":    {"type": "INTEGER", "description": "How many recent emails to read (default 5)"},
            },
            "required": []
        }
    },
    {
        "name": "read_pdf",
        "description": (
            "Reads a PDF file and shows a preview of its content (page count and "
            "opening text). Give the file name or path, e.g. 'manual.pdf' or "
            "'C:\\Users\\you\\Documents\\manual.pdf'. Use for 'open/read the PDF', "
            "'what is in this document'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "path": {"type": "STRING", "description": "PDF file name or full path"}
            },
            "required": ["path"]
        }
    },
    {
        "name": "pdf_qa",
        "description": (
            "Answers a question about the contents of a PDF file. Finds the "
            "relevant parts of the document and answers from them. Use for "
            "'what does the PDF say about X', 'summarize this document', "
            "'find Y in the manual'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "path":     {"type": "STRING", "description": "PDF file name or full path"},
                "question": {"type": "STRING", "description": "Question about the document's content"}
            },
            "required": ["path", "question"]
        }
    },
    {
        "name": "autostart",
        "description": (
            "Controls whether SonuAI starts automatically at Windows login. "
            "Actions: status | enable | disable. 'enable' registers SonuAI in "
            "the startup list. Use for 'start at login', 'run on startup', 'open automatically'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "status | enable | disable (default: status)"}
            },
            "required": []
        }
    },
    {
        "name": "vision_click",
        "description": (
            "Clicks anywhere on the screen by looking at it. Describe the element "
            "to click ('the Send button', 'the Chrome icon', 'the search box') and "
            "SonuAI finds it on the screenshot and clicks it. Use for 'click the "
            "Send button', 'press the green button', 'click on the search field'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "target":      {"type": "STRING", "description": "What to click, in plain words"},
                "click":       {"type": "STRING", "description": "Optional: 'double' for a double-click"},
                "only_coords": {"type": "BOOLEAN", "description": "Optional: return coordinates without clicking"}
            },
            "required": ["target"]
        }
    },
    {
        "name": "monitor_alerts",
        "description": (
            "Sets PC monitoring alerts: warn when CPU, RAM, disk or battery "
            "crosses a threshold, then SonuAI speaks + notifies the user. "
            "Actions: list | add | remove | check | status. "
            "Use for 'alert me when cpu goes above 90', 'warn me when my battery "
            "is below 20 percent', 'tell me if ram is high', 'monitor the pc'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":    {"type": "STRING", "description": "list | add | remove | check | status (default: list)"},
                "kind":      {"type": "STRING", "description": "Metric to watch: cpu | ram | disk | battery"},
                "threshold": {"type": "NUMBER", "description": "Percent threshold to trigger"},
                "above":     {"type": "BOOLEAN", "description": "True=alert above threshold (cpu/ram/disk), false=alert below (battery). Default true."},
                "message":   {"type": "STRING", "description": "Optional custom alert message"},
                "id":        {"type": "INTEGER", "description": "Alert id to remove"}
            },
            "required": []
        }
    },
    {
        "name": "pc_health",
        "description": (
            "PC Health Guardian: automatic proactive alerts for battery, disk "
            "space, RAM, CPU, temperature and backup reminders — works out of "
            "the box with smart defaults, no setup needed. "
            "Actions: status | report | enable | disable | check | backup | "
            "set | reset. Use for 'pc health report', 'how is my battery', "
            "'battery health', 'health check', 'backup done', 'stop monitoring', "
            "'warn me about low disk'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "status | report | enable | disable | check | backup | set | reset (default: status)"},
                "key":    {"type": "STRING", "description": "Setting to change with 'set': battery_low | battery_full_plugged | disk_min_free_gb | ram_high | cpu_high | temp_high | backup_days | cooldown"},
                "value":  {"type": "NUMBER", "description": "New numeric value for 'set'"}
            },
            "required": []
        }
    },
    {
        "name": "read_document",
        "description": (
            "Reads any local document or web page and shows a preview: PDF, TXT, "
            "Markdown, HTML, Word (.docx), CSV, Excel, PowerPoint, or a website "
            "URL. Use for 'read this document', 'what is in the file', "
            "'show me that page'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "source": {"type": "STRING", "description": "File name, full path, or URL"}
            },
            "required": ["source"]
        }
    },
    {
        "name": "document_qa",
        "description": (
            "Answers questions about the content of ANY document or web page: "
            "PDF, Word, TXT, Markdown, HTML, Excel, PowerPoint or a website URL. "
            "Finds the relevant parts and answers from them. Use for "
            "'summarize this document', 'what does the file say about X', "
            "'what is on this website about Y'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "source":   {"type": "STRING", "description": "File name, full path, or URL"},
                "question": {"type": "STRING", "description": "Question about the content"}
            },
            "required": ["source", "question"]
        }
    },
    {
        "name": "email_watch",
        "description": (
            "Turns on or off an automatic watcher that alerts the user as soon "
            "as new mail arrives in Gmail (speaks + desktop notification). "
            "Actions: enable | disable | status. Requires Gmail already "
            "configured. Use for 'alert me when I get new email', 'tell me when "
            "a new mail arrives', 'stop email alerts'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "enable | disable | status (default: status)"}
            },
            "required": []
        }
    },
    {
        "name": "translate",
        "description": (
            "Translates any text into another language. Use for 'translate this "
            "into Russian', 'how do I say X in English', 'translate Y to Uzbek'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "text":  {"type": "STRING", "description": "Text to translate"},
                "to":    {"type": "STRING", "description": "Target language, e.g. English, Russian, Uzbek (default English)"},
                "from":  {"type": "STRING", "description": "Optional source language (auto-detected if omitted)"}
            },
            "required": ["text"]
        }
    },
    {
        "name": "media_control",
        "description": (
            "Controls whatever music or video is playing (Spotify, YouTube, "
            "VLC, media players): play/pause, next, previous, volume up/down, "
            "mute. Works with global media keys. Use for 'play music', 'pause', "
            "'next song', 'volume down', 'switch the track'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "play | pause | toggle | next | prev | volume_up | volume_down | mute (default: toggle)"}
            },
            "required": []
        }
    },
    {
        "name": "api_add_key",
        "description": (
            "Adds a NEW Gemini API key to the rotation pool. Use when the "
            "current key(s) hit their daily quota (the AI says the limit is "
            "exhausted). The user pastes a new key starting with 'AIza...'. "
            "Old keys are kept and reused automatically after their quota "
            "resets. Use for 'yangi api key qoshish', 'add api key AIza...', "
            "'key qo'sh'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "key": {"type": "STRING", "description": "The new Gemini API key, starts with AIza"}
            },
            "required": ["key"]
        }
    },
    {
        "name": "google_auth",
        "description": (
            "Starts Google authorization (Device Flow). Returns a code + URL "
            "that the user must open on their phone (google.com/device) and "
            "enter. Then authorization completes in the background. Use when "
            "Google Calendar/Drive/Gmail API need connecting, or when the AI "
            "says Google is not authorized."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "google_auth_status",
        "description": (
            "Reports whether Google is authorized (and which Gmail account), "
            "or is still waiting for the user to enter the code."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "calendar",
        "description": (
            "Google Calendar operations: list upcoming events, add a new "
            "event, delete an event. Use for 'what's on my calendar', 'add an "
            "event tomorrow at 3pm', 'dushanba 10da uchrashuv qo'y', 'delete "
            "the dentist appointment'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "list | add | delete (default: list)"},
                "summary":     {"type": "STRING", "description": "Event title (for add/delete)"},
                "start":       {"type": "STRING", "description": "Start 'YYYY-MM-DD HH:MM' or 'HH:MM' (for add)"},
                "end":         {"type": "STRING", "description": "End time, same format (for add)"},
                "description": {"type": "STRING", "description": "Optional details (for add)"},
                "event_id":    {"type": "STRING", "description": "Event id (for delete)"},
                "max_results": {"type": "INTEGER", "description": "How many events to list (default 10)"}
            },
            "required": []
        }
    },
    {
        "name": "drive",
        "description": (
            "Google Drive operations: list recent files, search, read a file's "
            "text content, upload a text file. Use for 'drive'dagi fayllar', "
            "'search my drive for X', 'read this document from drive', 'upload "
            "this note to drive'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":     {"type": "STRING", "description": "list | search | read | upload (default: list)"},
                "query":      {"type": "STRING", "description": "Search query (for search)"},
                "file_id":    {"type": "STRING", "description": "File id (for read)"},
                "name":       {"type": "STRING", "description": "File name (for upload)"},
                "content":    {"type": "STRING", "description": "Text content (for upload)"},
                "max_results":{"type": "INTEGER", "description": "How many files to list (default 10)"}
            },
            "required": []
        }
    },
    {
        "name": "self_check",
        "description": (
            "Run a full on-device self-check and report what is ready: ears "
            "(offline hearing in Bangla/Hindi/English), mouth (offline voices "
            "per language), the ONE core memory (save probe), screen capture, "
            "wake word, and the online Live connection. Use whenever the user "
            "asks to test/check everything or whether everything is working "
            "(সব ঠিক আছে কিনা পরীক্ষা করো, সব চেক করো). Read-only diagnostics "
            "— it never changes settings or deletes anything (one throwaway "
            "probe fact is written and immediately forgotten)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "deep": {"type": "BOOLEAN", "description": "Also capture one real screen frame to prove screen seeing works (slower; needs screen consent)"}
            },
            "required": []
        }
    },
]

# ── Safety: inject a `confirm` flag into every tool that may be HIGH risk ────
# The model can pass confirm=true only after the user explicitly approves. The
# gate in _execute_tool/_dispatch_tool enforces this centrally (see safety.py).
for _decl in TOOL_DECLARATIONS:
    _name = _decl.get("name", "")
    if _name in {
        "cmd_control", "desktop_control", "file_controller", "gmail",
        "task_manager", "code_helper", "game_updater",
        "computer_settings", "computer_control", "calendar", "drive",
        "smart_home_control", "browser_control", "send_message", "schedule_message", "autostart",
    }:
        _decl.setdefault("parameters", {}).setdefault("properties", {})[
            "confirm"
        ] = {"type": "BOOLEAN",
             "description": ("Must be TRUE only after the user explicitly "
                             "approves this action.")}
        _decl.setdefault("parameters", {}).setdefault("properties", {})[
            "confirm_token"
        ] = {"type": "STRING",
             "description": ("One-time token from a blocked response "
                             "([token: ...]). Copy it exactly when re-invoking "
                             "after user approval.")}
        _decl.setdefault("parameters", {}).setdefault("properties", {})[
            "face_verify"
        ] = {"type": "BOOLEAN",
             "description": ("Optional: require local face identity verification "
                             "before executing this confirmed action.")}


def _block_rms(data: bytes) -> float:
    """RMS of an int16-LE byte block (step-sampled — cheap on audio threads)."""
    try:
        n = len(data) // 2
        if n < 32:
            return 0.0
        mv = memoryview(data).cast("h")
        acc = 0
        cnt = 0
        step = max(1, n // 256)
        for i in range(0, n, step):
            v = mv[i]
            acc += v * v
            cnt += 1
        return (acc / cnt) ** 0.5 if cnt else 0.0
    except Exception:
        return 0.0


_CAPTURE_IN_FLIGHT = threading.Lock()


def _capture_screen_frame() -> bytes | None:
    """Capture one active-monitor JPEG only after explicit screen opt-in.

    v2.9.9 guard: a native grab can wedge inside a broken/headless
    display driver. The vision loop submits captures via
    ``asyncio.to_thread`` — without this in-flight lock, wedged grabs
    pile up executor threads until shutdown joins them forever
    (the CI a3-reconnect hangs). One grab at a time; later calls
    skip cleanly while one is stuck.
    """
    if not _CAPTURE_IN_FLIGHT.acquire(blocking=False):
        return None
    try:
        return _capture_screen_frame_inner()
    finally:
        _CAPTURE_IN_FLIGHT.release()


def _capture_screen_frame_inner() -> bytes | None:
    try:
        from core.privacy import is_enabled
        if not is_enabled("screen"):
            return None
    except Exception:
        return None
    try:
        import io
        import mss
        from PIL import Image
        cx, cy = None, None
        try:
            import pyautogui
            pt = pyautogui.position()
            cx, cy = int(pt[0]), int(pt[1])
        except Exception:
            pass
        with getattr(mss, 'MSS', mss.mss)() as _s:
            mon = _s.monitors[1] if len(_s.monitors) > 1 else _s.monitors[0]
            if cx is not None and cy is not None and len(_s.monitors) > 2:
                for cand in _s.monitors[1:]:
                    ml = int(cand.get("left", 0))
                    mt = int(cand.get("top", 0))
                    mw = int(cand.get("width", 0))
                    mh = int(cand.get("height", 0))
                    if ml <= cx < (ml + mw) and mt <= cy < (mt + mh):
                        mon = cand
                        break
            raw = _s.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    except Exception:
        try:
            import io
            import pyautogui
            from PIL import Image
            img = pyautogui.screenshot().convert("RGB")
        except Exception:
            return None
    try:
        w, h = img.size
        if w > SCREEN_WATCH_WIDTH:
            img = img.resize((SCREEN_WATCH_WIDTH,
                              int(h * SCREEN_WATCH_WIDTH / w)),
                             Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=SCREEN_WATCH_Q)
        return buf.getvalue()
    except Exception:
        return None


# -- Vibe Coding one-shot mode helpers (v3.1.0, pure + testable) ---
_VIBE_TOKENS = ("vibe coding", "vibe-coding", "ভাইব কোডিং", "ভাইবকোডিং")
_VIBE_LATIN_ON = re.compile(r"\b(on|start|enable|activate|begin)\b")
_VIBE_LATIN_OFF = re.compile(r"\b(off|stop|disable|exit|close)\b")


def _vibe_toggle_kind(text: str):
    """Return "on" / "off" / None for a vibe-coding toggle utterance."""
    raw = str(text or "")
    low = raw.lower()
    if not any(t in low for t in _VIBE_TOKENS) and "ভাইব" not in raw:
        return None
    if any(t in raw for t in ("বন্ধ", "থামাও")) or _VIBE_LATIN_OFF.search(low):
        return "off"
    if any(t in raw for t in ("চালু", "শুরু", "খোলো", "খুলো")) or _VIBE_LATIN_ON.search(low):
        return "on"
    return None


def _vibe_strip_toggle_words(text: str) -> str:
    """Brief text minus vibe/toggle/filler words (pure helper)."""
    s = str(text or "")
    s = re.sub(r"(?i)vibe[\s\-]*coding", " ", s)
    s = s.replace("ভাইব কোডিং", " ").replace("ভাইবকোডিং", " ")
    s = re.sub(r"\b(on|off|start|stop|enable|disable|activate|begin|please|turn|switch)\b",
               " ", s, flags=re.I)
    for _w in ("চালু", "বন্ধ", "শুরু", "থামাও", "খোলো", "খুলো",
               "করো", "করুন", "এখন", "দাও", "দিন"):
        s = s.replace(_w, " ")
    s = re.sub(r"\s+", " ", s).strip(" ।.,!?-—")
    return s.strip()


_VIBE_TASK_TOKENS = (
    # Bengali build/create/fix vocabulary
    "বানাও", "বানিয়ে", "তৈরি করো", "তৈরি করে", "কোড লেখো",
    "কোডিং করো", "ওয়েবসাইট", "অ্যাপ বানাও", "প্রোগ্রাম বানাও",
    "স্ক্রিপ্ট বানাও", "বাগ ফিক্স", "বাগ ঠিক",
    # Hindi
    "बनाओ", "बनाकर", "तैयार करो", "कोड लिखो",
    # English (matched on lowered text)
    "build", "create", "make a", "make an", "make the",
    "code a", "code an", "coding", "website", "web app",
    "script", "fix the", "debug", "develop",
)


def _vibe_looks_like_task(text: str) -> bool:
    """True when an utterance reads like a build/create/fix brief.

    v3.2.0: gates the OFFLINE vibe queue so ordinary chat still gets
    an immediate offline_brain answer (always-on must never silence
    offline conversation). Pure + testable.
    """
    raw = str(text or "")
    if len(raw.strip()) < 4:
        return False
    if any(t in raw for t in _VIBE_TASK_TOKENS):
        return True
    low = raw.lower()
    return any(t in low for t in _VIBE_TASK_TOKENS if t.isascii())


def _vibe_reply_asks_question(out: str) -> bool:
    """True when a model reply reads like a clarifying question:
    short and ending in a question mark (v3.2.1 spoken-vibe
    recovery gate; pure + testable)."""
    s = str(out or "").strip()
    if not s or len(s) > 240:
        return False
    return s.endswith(("?", "？"))


class SonuAILive:

    # Class-level defaults: the PortAudio mic callback can fire BEFORE
    # __init__ finishes assigning instance attributes. A bare
    # `self._barge_until` read inside the callback then raised
    # AttributeError on the audio thread → the repeating "Python-CFFI
    # error" dialog of v11.3. These class defaults make every barge
    # attribute safe from the very first callback, on every instance.
    _barge_until       = 0.0
    _barge_block_until = 0.0
    _echo_floor        = 0.0
    _barge_hot         = 0
    _mic_noise         = 0.0
    _agent_off         = False
    # v3.2.0: the agent is voice-operated by design — vibe-coding
    # one-shot mode is ALWAYS on by default (user directive). Saying
    # "vibe coding off" / "ভাইব কোডিং বন্ধ করো" restores the classic
    # behaviour for the session.
    _vibe_coding       = True

    def __init__(self, ui: SonuAIUI, enable_bluetooth: bool = False,
                 initial_active: bool = True):
        self.ui             = ui
        try:
            from safety import revoke_task_permission_leases
            revoke_task_permission_leases()
        except Exception:
            pass
        # v1.5.6: session FSM (Phase-B) + health counters (Phase-D).
        self._fsm           = SessionFSM()
        self._health        = _HEALTH
        # Instance copies (belt & braces on top of the class defaults).
        self._barge_until       = 0.0
        self._barge_block_until = 0.0
        self._echo_floor        = 0.0
        self._barge_hot         = 0
        self._mic_noise         = 0.0
        # Agent power state: "on" (live) | "mute" (mic off, replies on)
        # | "off" (live session closed — the user can power it back on).
        self._agent_off     = not bool(initial_active)
        self.agent_state    = "on" if initial_active else "off"
        self._agent_resume  = threading.Event()
        self.session        = None
        self.audio_in_queue = None
        self.out_queue      = None
        self._loop          = None
        self._send_lock     = None
        self._is_speaking   = False
        self._speaking_lock = threading.Lock()
        self._last_play_ts  = 0.0
        self._turn_complete = False
        self._ready         = False
        self._phase         = PHASE_IDLE
        self._phase_lock    = threading.Lock()
        self._rolling_parts = []
        # v3.2.2: briefs queued while offline survive restarts via the
        # one core memory (see _restore_vibe_queue).
        try:
            self._restore_vibe_queue()
        except Exception:
            pass
        self._rolling_len   = 0
        self._roll_turns    = 0
        self._human_confirmed = False
        self.loop_guard     = LoopGuard()
        self._tool_handlers = self._build_tool_handlers()
        self.ui.on_text_command = self._on_text_command
        self.ui.on_stop = self._stop_playback
        self.ui.on_agent_control = self._on_agent_control
        self.ui.on_privacy_change = self.apply_privacy_settings
        self.ui.on_telegram_config_change = self.reload_telegram_bot
        self._tg_task = None
        self._persist_lifecycle = False
        self._live_model_idx = 0
        try:
            if initial_active:
                self.ui.set_agent_power(True)   # chip + textbox start powered ON
            else:
                self.ui.set_agent_power(False)
        except Exception:
            pass
        self.enable_bluetooth = False
        self._schedules     = []
        self._sched_lock    = threading.Lock()

        self.telegram_token = None
        self.telegram_chat  = None
        try:
            from core.security import keyring as _kr
            _tg_cfg = _kr.load_json(API_CONFIG_PATH)
            self.telegram_token = (_tg_cfg.get("telegram_bot_token") or "").strip() or None
            self.telegram_chat  = _tg_cfg.get("telegram_chat_id")
        except Exception:
            pass
        # Environment overrides (docker / dev / CI friendly).
        if os.environ.get("SONUAI_TELEGRAM_TOKEN"):
            self.telegram_token = os.environ["SONUAI_TELEGRAM_TOKEN"].strip() or None
        if os.environ.get("SONUAI_TELEGRAM_CHAT_ID"):
            try:
                self.telegram_chat = int(os.environ["SONUAI_TELEGRAM_CHAT_ID"])
            except (TypeError, ValueError):
                self.telegram_chat = os.environ["SONUAI_TELEGRAM_CHAT_ID"]

        # v2.1.0: Reconnect-safe completion announcement queue + Proactive Studio Completion Listener
        self._pending_announcements = deque(maxlen=16)
        try:
            import projects as _pmod_init
            _pmod_init.register_project_completion_listener(self._on_project_completion_event, clear_existing=True)
        except Exception:
            pass

        # v2.5.1: Persistent Active Task & Commitment Supervisor (1s heartbeat + screen verification + GoAway memory)
        try:
            from core.automation.task_supervisor import get_task_supervisor
            _tsup = get_task_supervisor()
            _tsup.configure_callbacks(
                speak_cb=self.speak,
                ui_log_cb=self.ui.write_log,
                is_agent_off_cb=lambda: bool(getattr(self, "_agent_off", False)),
                on_state_change_cb=lambda: setattr(self, "_resumption_frozen_sys", None),
            )
            _tsup.start()
        except Exception as _tsup_e:
            print(f"[SONUAI] ⚠️ TaskSupervisor init note: {_tsup_e}")

        # PC-ACTIONS feed bridge: executor/task progress lines go to the
        # dedicated ⚡ PC ACTIONS section of the UI — never into the chat.
        try:
            from agent.executor import set_ui_log_callback as _set_exec_ui_log

            _set_exec_ui_log(self.ui.write_log)
        except Exception:
            pass

        # 🔊 Offline voice visibility: one boot line so the user can see
        # which bundled offline mouth engines are ready (used automatically
        # whenever the Live voice connection is down).
        try:
            print(f"[SONUAI] 🔊 {self._voice_status_text()}")
        except Exception:
            pass

        # v2.5.0: Strict Source-Locked Dual Audio System ("pc" <-> PC Speaker/Headphones ONLY;
        # "mobile" <-> Mobile Speaker/Headphones ONLY — zero cross-device speaker hijacking!)
        self._active_audio_target = "pc"
        self._last_user_activity_ts = 0.0
        self._last_pc_speech_ts = -100.0
        self._last_mobile_speech_ts = -100.0
        self._last_mobile_pkt_ts = -100.0
        self._pc_speech_streak = 0
        self._mob_speech_streak = 0
        self._mob_mic_noise = 70.0
        self._mob_spk_until_ts = 0.0
        self._mob_barge_streak = 0

        # v2.1.0: Sonu Mobile Companion Bridge (QR pairing, mobile mic/speaker/headphone audio & vision)
        try:
            from core.mobile.mobile_bridge import get_mobile_bridge
            _mb = get_mobile_bridge()
            _mb.set_callbacks(
                mic_pcm_cb=self._on_mobile_mic_pcm,
                chat_text_cb=lambda txt, _dev: self._on_text_command(txt, source="mobile"),
                status_change_cb=lambda snap: getattr(self.ui, "on_mobile_bridge_status", lambda _s: None)(snap),
                barge_in_cb=self._stop_playback,
            )
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                _mb.start()
        except Exception:
            pass

        try:
            from actions.wake_word import _service as wake_service
            wake_service.configure(on_detect=self._on_wake_detect)
            # Same echo gate for the wake detector: it must never fire on
            # Sonu's own speaker output either.
            wake_service.echo_gate = self._echo_gate
            # v3.1.0: one utterance starts everything — begin listening
            # at launch. The service re-checks mic consent, engine
            # availability and model presence inside start() and never
            # raises, so this stays safe when any piece is missing.
            # (Tray toggle still stops/starts it on demand.)
            if not getattr(self, "_agent_off", False):
                _wr = wake_service.start()
                print(f"[WakeWord] {_wr}")
        except Exception:
            pass
        # Apply persisted opt-in choices before session workers can capture data.
        self.apply_privacy_settings()

    def apply_privacy_settings(self, _settings: dict | None = None) -> None:
        """Apply current opt-ins through the existing capture and collection owners."""
        try:
            from core.privacy import privacy_snapshot
            prefs = privacy_snapshot()
        except Exception:
            prefs = {
                "microphone": False, "screen": False, "camera": False,
                "cloud_vision": True, "cloud_project_documents": False,
                "cloud_memory": False, "memory": False,
                "pc_inventory": False, "notifications": False, "proactive": False,
            }

        # Migrate only the previous release's forced-OFF screen/camera
        # permissions. Keep the separate live-source selection unchanged; this
        # migration itself never opens a device or starts a capture worker.
        try:
            profile = up.get_profile()
            migration_key = "privacy_request_driven_capture_controls_v2"
            if not profile.get(migration_key):
                updates = {migration_key: True}
                if profile.get("privacy_request_driven_vision_migrated") is True:
                    if profile.get("privacy_screen_visible") is False:
                        updates["privacy_screen_visible"] = True
                    if profile.get("privacy_camera_enabled") is False:
                        updates["privacy_camera_enabled"] = True
                up.save_profile(updates)
                persisted = up.get_profile()
                if persisted.get(migration_key) is not True:
                    raise RuntimeError("request-only visual permission migration could not be persisted")
                from core.privacy import clear_privacy_cache, privacy_snapshot
                clear_privacy_cache()
                prefs = privacy_snapshot()
        except Exception:
            # A failed migration must not restore an old always-on visual feed.
            try:
                from core.privacy import clear_privacy_cache, set_runtime_disabled
                clear_privacy_cache()
                set_runtime_disabled("screen", True)
                set_runtime_disabled("camera", True)
            except Exception:
                pass
            prefs["screen"] = False
            prefs["camera"] = False

        if not prefs.get("microphone", False):
            try:
                from actions.wake_word import _pick_engine
                _pick_engine()[1].stop()
            except Exception:
                pass
            try:
                from actions.voice_identity import stop_fallback_mic_capture
                stop_fallback_mic_capture()
            except Exception:
                pass
            # Clear queued audio immediately and close only the input stream;
            # speaker output/session remain available for typed interaction.
            mic_stream = getattr(self, "_mic_stream", None)
            if mic_stream is not None:
                self._mic_stream = None

                def _close_revoked_mic(stream=mic_stream):
                    for fn in (getattr(stream, "stop", None), getattr(stream, "close", None)):
                        if callable(fn):
                            try:
                                fn()
                            except Exception:
                                pass

                try:
                    threading.Thread(target=_close_revoked_mic, daemon=True,
                                     name="SonuPrivacyMicClose").start()
                except Exception:
                    pass
            try:
                ring = getattr(self, "_mic_ring", None)
                if ring is not None:
                    ring.clear()
                q = getattr(self, "out_queue", None)
                if q is not None:
                    while True:
                        try:
                            q.get_nowait()
                        except Exception:
                            break
            except Exception:
                pass
            # Keep the user's saved voice profiles, but remove recent captured
            # PCM and derived live identity state after microphone revocation.
            try:
                from vision.voice_identity import get_voice_tracker
                get_voice_tracker().clear_recent_audio()
            except Exception:
                pass

        if not prefs.get("screen", False) or not prefs.get("cloud_vision", False):
            try:
                import tempfile
                (Path(tempfile.gettempdir()) / "sonu_live_desktop_ref.jpg").unlink(missing_ok=True)
            except Exception:
                pass

        if not prefs.get("camera", False):
            try:
                from actions.vision_gesture import _service as _vision_service
                try:
                    _vision_service.stop_recording()
                except Exception:
                    pass
                _vision_service.stop()
            except Exception:
                pass

        # Use the existing bridge to stop any now-disallowed phone-side streams,
        # discard ephemeral cached frames, and block subsequent ingress.
        try:
            from core.mobile.mobile_bridge import get_mobile_bridge
            get_mobile_bridge().apply_privacy_settings(prefs)
        except Exception:
            pass

        try:
            from core.notifications import social_memory_daemon as _social
            daemon = getattr(_social, "_DAEMON_SINGLETON", None)
            if prefs.get("notifications", False) and daemon is None:
                daemon = _social.get_social_daemon()
            if daemon is not None:
                daemon.set_enabled(bool(prefs.get("notifications", False)))
                if prefs.get("notifications", False) and prefs.get("proactive", False):
                    daemon.set_urgent_callback(self._handle_urgent_notification)
                else:
                    daemon.set_urgent_callback(None)
        except Exception:
            pass

        if not prefs.get("memory", False) or not prefs.get("cloud_memory", False):
            try:
                _revoke_automatic_memory_work()
            except Exception:
                pass
        if not prefs.get("pc_inventory", False):
            try:
                from core.device.pc_calibrator import cancel_pc_calibration
                cancel_pc_calibration()
            except Exception:
                pass
        try:
            refresh = getattr(self.ui, "_refresh_privacy_status", None)
            if callable(refresh):
                refresh()
        except Exception:
            pass

    def _is_user_recently_active(self, max_idle_sec: float = 900.0) -> bool:
        try:
            last = float(getattr(self, "_last_user_activity_ts", 0.0) or 0.0)
            return last > 0.0 and 0.0 <= (time.monotonic() - last) <= max(1.0, float(max_idle_sec))
        except Exception:
            return False

    def _handle_urgent_notification(self, ev: dict) -> None:
        """Surface collected call alerts only during a consented recent session."""
        try:
            from core.privacy import is_capability_enabled
            if (
                getattr(self, "_agent_off", False)
                or not getattr(self, "session", None)
                or not self._is_user_recently_active()
                or not is_capability_enabled("proactive_briefing")
            ):
                return
            self.speak(
                f"[URGENT INCOMING CALL ALERT]: {ev.get('sender')} is calling on {ev.get('app_name')} ({ev.get('message_text')}). "
                "Immediately alert the user out loud in 1 short sentence in their active language!"
            )
        except Exception:
            pass

    def _on_wake_detect(self):
        """Excited when the wake word is heard — un-mute and listen (barge-in)."""
        try:
            from core.privacy import is_enabled
            if not is_enabled("microphone"):
                return
            if getattr(self, "_agent_off", False):
                return
            if not self._ready or not self.session:
                # v3.1.0: offline wake still counts (one utterance
                # starts work) — unmute so the offline ear takes the
                # command, and confirm out loud. Was: silently ignored.
                self.ui.muted = False
                try:
                    self.ui._safe_ui(self.ui._draw_mute_button)
                except Exception:
                    pass
                try:
                    self.ui.write_log(
                        "SYS: Wake word heard (offline) — I'm listening, friend.")
                except Exception:
                    pass
                _now = time.monotonic()
                if _now - float(getattr(self, "_wake_ack_ts", 0.0) or 0.0) >= 30.0:
                    self._wake_ack_ts = _now
                    try:
                        _wl = str(self._current_live_language() or "").lower()
                    except Exception:
                        _wl = ""
                    _ack = ("বলো বন্ধু, আমি শুনছি।" if _wl.startswith("bn")
                            else "Yes friend, I'm listening." if _wl.startswith("en")
                            else "बोलो दोस्त, मैं सुन रहा हूँ।")
                    self._offline_speak(_ack, force=True)
                return
            self.ui.muted = False
            try:
                self.ui._safe_ui(self.ui._draw_mute_button)
            except Exception:
                pass
            self.set_speaking(False)
            self.ui.write_log("SYS: Wake word heard — listening.")
        except Exception as e:
            print(f"[WakeWord] ⚠️ {e}")

    def attach_tray(self):
        """Background tray icon + global hotkeys (optional deps)."""
        try:
            from actions import system_tray

            def _on_ui(cb):
                return lambda *_: self.ui.root.after(0, cb)

            def _wake_active():
                try:
                    if getattr(self, "_agent_off", False):
                        return False
                    from actions.wake_word import _pick_engine
                    return bool(_pick_engine()[1]._running)
                except Exception:
                    return False

            def _toggle_wake(*_a):
                try:
                    if getattr(self, "_agent_off", False):
                        return
                    from actions.wake_word import _pick_engine
                    name, eng = _pick_engine()
                    if not eng.available:
                        print("[Tray] ⚠️ Wake word engine not ready:", name)
                        return
                    if eng._running:
                        r = eng.stop()
                    else:
                        eng.configure(on_detect=self._on_wake_detect)
                        r = eng.start()
                    print(f"[Tray] {r}")
                    self.ui.write_log(f"SYS: {r}")
                except Exception as e:
                    print(f"[Tray] ⚠️ {e}")

            def _restore_window(*_a):
                try:
                    self.ui.root.after(0, self.ui.restore_from_minimized)
                except Exception:
                    pass

            def _hide_show(*_a):
                try:
                    def _do():
                        state = self.ui.root.state()
                        if state in ("normal", "iconic", "zoomed"):
                            self.ui.minimize_to_bottom_right()
                        else:
                            self.ui.restore_from_minimized()
                    self.ui.root.after(0, _do)
                except Exception:
                    pass

            def _toggle_power(*_a):
                try:
                    if getattr(self, "_agent_off", False):
                        self.ui.root.after(0, self.agent_on)
                    else:
                        self.ui.root.after(0, self.agent_off)
                except Exception:
                    pass

            def _brief(*_a):
                if getattr(self, "_agent_off", False):
                    return
                if self._loop and self.session:
                    self.speak("Give me today's morning briefing.")
                print("[Tray] Briefing requested")

            def _quit(*_a):
                try:
                    self.ui.root.after(0, self.ui.force_quit_all)
                except Exception:
                    os._exit(0)

            callbacks = {
                "toggle_mute": _on_ui(self.ui._toggle_mute),
                "toggle_wake": _toggle_wake,
                "hide_show":   _hide_show,
                "briefing":    _brief,
                "quit":        _quit,
            }

            def menu_factory():
                import pystray
                return pystray.Menu(
                    pystray.MenuItem(
                        "👁 Open / Restore Sonu AI",
                        _restore_window,
                        default=True,
                    ),
                    pystray.MenuItem(
                        lambda item: "⚡ Turn Agent ON"
                        if getattr(self, "_agent_off", False)
                        else "⏻ Turn Agent OFF",
                        _toggle_power,
                    ),
                    pystray.MenuItem(
                        lambda item: "🔇 Unmute" if self.ui.muted else "🔊 Mute (F4)",
                        _on_ui(self.ui._toggle_mute),
                        enabled=lambda item: not getattr(self, "_agent_off", False),
                    ),
                    pystray.MenuItem(
                        lambda item: "😴 Stop Wake Word" if _wake_active() else "💤 Activate Wake Word",
                        _toggle_wake,
                        enabled=lambda item: not getattr(self, "_agent_off", False),
                    ),
                    pystray.MenuItem(
                        "📋 Daily Briefing",
                        _brief,
                        enabled=lambda item: not getattr(self, "_agent_off", False),
                    ),
                    pystray.MenuItem("🗕 Minimize / Show Window", _hide_show),
                    pystray.Menu.SEPARATOR,
                    pystray.MenuItem("🚪 Quit Completely", _quit),
                )

            tray_ok   = system_tray.configure_icon(
                menu_factory,
                title="Sonu AI Agent — OFF" if getattr(self, "_agent_off", False)
                else "Sonu AI Agent — ACTIVE",
            )
            hot_ok    = system_tray.register_hotkeys(callbacks)
            print(f"[Tray] 🖥 Tray: {'on' if tray_ok else 'off'} | Hotkeys: {hot_ok} registered ({system_tray.available()})")
        except Exception as e:
            print(f"[Tray] ⚠️ Could not attach tray: {e}")
            import traceback; traceback.print_exc()

    _AFFIRMATIVE_WORDS = frozenset({
        # English
        "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "proceed", "allow",
        "approve", "approved", "confirm", "confirmed", "alright", "send", "go",
        "grant", "granted", "continue", "delete", "publish",
        # Romanized Bengali / Hindi / Global
        "ha", "haa", "haan", "han", "ji", "jii", "hum", "humm", "hmm",
        "thik", "theek", "accha", "achha", "koro", "karo", "karde", "bhejo",
        "pathao", "dao", "albatta", "evet", "olur", "sob", "sab",
        # Bengali (preserved intact with vowel signs)
        "হ্যাঁ", "হ্যা", "হা", "হাঁ", "হুম", "জি", "জী", "আচ্ছা", "ওকে",
        "ঠিক", "অনুমতি", "পারমিশন", "নিশ্চয়ই", "অবশ্যই", "পাঠাও", "পাঠান", "দাও", "করো", "করুন", "দিলাম", "দিন",
        # Hindi (Devanagari preserved intact)
        "हाँ", "हां", "जी", "ठीक", "ओके", "अच्छा", "अनुमति", "ज़रूर", "जरूर", "बिल्कुल",
        "भेजो", "भेजें", "चलाओ", "करो",
    })
    _AFFIRMATIVE_PHRASES = (
        "go ahead", "do it", "send it", "delete it", "empty it", "shut it down", "restart now", "sleep now",
        "allow all", "approve all", "grant all", "one permission", "everything allowed",
        "bhej do", "bhej de", "send koro", "delete koro", "delete kar do", "kar do", "pathiye dao",
        "ঠিক আছে", "করে দাও", "পাঠিয়ে দাও", "পাঠিয়ে দাও", "সেন্ড করো", "ডিলিট করো", "ডিলিট করে দাও",
        "মুছে দাও", "মুছে ফেলো", "ক্লিয়ার করো", "বন্ধ করো", "বন্ধ করে দাও", "চালু করো", "রিস্টার্ট করো", "স্লিপ করো", "খালি করো",
        "অনুমতি দিলাম", "পারমিশন দিলাম", "সব অনুমতি", "সব পারমিশন", "একবারে করে দাও", "মেসেজ করো", "মেসেজ পাঠাও",
        "ठीक है", "कर दो", "भेज दो", "डिलीट करो", "डिलीट कर दो", "हटा दो", "मिटा दो", "खाली करो", "खाली कर दो",
        "बंद करो", "बंद कर दो", "चालू करो", "रीस्टार्ट करो", "सब अनुमति",
    )
    _DONT_ASK_AGAIN_CLAUSES = (
        "বারবার জিজ্ঞেস করো না", "বারবার জিজ্ঞাসা করো না", "আর জিজ্ঞেস করো না",
        "বারবার পারমিশন চাইবে না", "বারবার অনুমতি চাইবে না", "আর পারমিশন চাইবে না", "আর অনুমতি চাইবে না",
        "don't ask again", "dont ask again", "do not ask again", "stop asking", "never ask again",
        "बार बार मत पूछो", "बार-बार मत पूछो", "फिर मत पूछना",
    )
    _SESSION_ALL_PHRASES = (
        "সব অনুমতি", "সব পারমিশন", "সবকিছুর পারমিশন", "সবকিছুর অনুমতি",
        "allow all", "approve all", "grant all", "allow everything",
        "বারবার পারমিশন চাইবে না", "বারবার অনুমতি চাইবে না", "don't ask again", "dont ask again",
    )
    _NEGATION_WORDS = frozenset({
        "no", "nope", "dont", "don't", "stop", "cancel", "abort", "wait", "never",
        "na", "naa", "nahi", "nahin", "mat",
        "না", "নাহ", "থামো", "করোনা", "দরকার নেই", "বাতিল",
        "नहीं", "मत", "रुको", "रद्द",
    })

    @classmethod
    def _wants_session_wide_lease(cls, text: str) -> bool:
        if not text:
            return False
        low = text.strip().lower()
        return any(p in low for p in cls._SESSION_ALL_PHRASES)

    @classmethod
    def _is_explicit_refusal(cls, text: str) -> bool:
        if not text:
            return False
        low = text.strip().lower()
        for clause in cls._DONT_ASK_AGAIN_CLAUSES:
            low = low.replace(clause, " ")
        tokens = {t for t in re.split(r"[\s,.;:!?।॥\"'()\[\]{}\-/\\]+", low) if t}
        return bool(tokens & cls._NEGATION_WORDS) and not bool(tokens & cls._AFFIRMATIVE_WORDS)

    @classmethod
    def _check_affirmative_text(cls, text: str) -> bool:
        """Unicode-safe consent detector (preserves Bengali/Devanagari combining marks
        and cleanly handles 'হ্যাঁ পাঠাও, বারবার পারমিশন চাইবে না' without false negation!)."""
        if not text:
            return False
        low = text.strip().lower()
        stripped_dont_ask = False
        for clause in cls._DONT_ASK_AGAIN_CLAUSES:
            if clause in low:
                low = low.replace(clause, " ")
                stripped_dont_ask = True
        tokens = [t for t in re.split(r"[\s,.;:!?।॥\"'()\[\]{}\-/\\]+", low) if t]
        if not tokens:
            return stripped_dont_ask
        token_set = set(tokens)
        if token_set & cls._NEGATION_WORDS:
            return False
        if token_set & cls._AFFIRMATIVE_WORDS:
            return True
        return any(p in low for p in cls._AFFIRMATIVE_PHRASES)

    def _mark_human_confirmed(self, source: str = "voice", raw_text: str = ""):
        from safety import has_active_pending_token
        if not has_active_pending_token(max_age_s=90.0):
            # Ignore casual 'আচ্ছা'/'হুম'/'ওকে' when NO high-risk action is awaiting user permission!
            return
        # SEC-5: Biometric voiceprint check ONLY when sufficient speech energy (>=1.8s) exists
        # and clearly mismatches (<0.42); short 0.4s syllables like 'হ্যাঁ'/'ok' are never falsely rejected!
        if source == "voice":
            try:
                from vision.voice_identity import SAMPLE_RATE as _VSR, get_voice_tracker as _gvt
                tracker = _gvt()
                if tracker.store.list_profiles():
                    pcm = tracker.recent_pcm_bytes(seconds=4.0)
                    if len(pcm) >= int(_VSR * 2 * 1.8):
                        vres = tracker.matcher.match_audio(pcm, sample_rate=_VSR)
                        if vres.get("ok") and not vres.get("matched") and float(vres.get("score") or 0.0) < 0.42:
                            print("[SONUAI] ⛔ Biometric voiceprint mismatch — spoken confirmation rejected!")
                            self.ui.write_log("SECURITY: Spoken voice did not match enrolled owner — click Approve on UI card.")
                            return
            except Exception:
                pass
        try:
            from core.security.prompt_guard import clear_untrusted_taint
            clear_untrusted_taint()
        except Exception:
            pass
        self._human_confirmed = True
        self._human_confirmed_ts = time.monotonic()
        self._human_confirmed_all = bool(self._wants_session_wide_lease(raw_text))
        try:
            if hasattr(self.ui, "dismiss_approval_prompt"):
                self.ui.dismiss_approval_prompt()
        except Exception:
            pass
        print("[SONUAI] 🛡️ Human confirmation verified for pending challenge.")

    def _lookup_recent_ui_approval(self, name: str, args: dict) -> str | None:
        """If the user ALREADY clicked `[✅ Approve]` on the UI card within the last 45s
        and Gemini re-invokes the same tool call, return the completed result immediately
        instead of falsely blocking with `confirmation required`!"""
        cache = getattr(self, "_ui_approved_cache", None)
        if not isinstance(cache, dict) or not cache:
            return None
        from safety import _fingerprint, _send_target_fingerprint
        now_m = time.monotonic()
        expired_k = [k for k, (ts, _m) in cache.items() if (now_m - ts) > 45.0]
        for k in expired_k:
            cache.pop(k, None)
        fp_exact = _fingerprint(name, args)
        fp_target = _send_target_fingerprint(name, args)
        for key_cand in ((name, fp_exact), (name, fp_target) if fp_target else None):
            if key_cand and key_cand in cache:
                _ts, msg = cache.pop(key_cand)
                return f"Already approved by user via UI button and completed: {msg}"
        return None

    def _present_ui_approval_card(self, name: str, args: dict, token: str, desc_str: str):
        """Pop up the user-friendly `[✅ অনুমতি দিন (Allow & Configure)] [🔓 সব অনুমতি (Full Session)] [❌ বাতিল]`
        card on SonuUI — ONE click configures and executes everything without repeated prompts!"""
        if not token or not hasattr(self.ui, "show_approval_prompt"):
            return
        saved_args = dict(args or {})

        def _execute_after_ui_grant(grant_all: bool = False):
            from safety import (
                redeem_confirmation_token, _fingerprint, _send_target_fingerprint,
                permission_scope_for, grant_task_permission_lease,
            )
            try:
                from core.security.prompt_guard import clear_untrusted_taint
                clear_untrusted_taint()
            except Exception:
                pass
            redeem_confirmation_token(name, saved_args, token)
            scope = "all" if grant_all else permission_scope_for(name, saved_args)
            granted = grant_task_permission_lease(scope, ttl_sec=86400.0)
            self._human_confirmed = False
            self._pending_approval_ctx = None
            self.ui.write_log(f"SECURITY: '{desc_str}' approved via UI (configured scopes: {', '.join(granted) or scope}).")
            entry = self._tool_handlers.get(name)
            if entry is None:
                return
            fn, _timeout = entry
            try:
                out = fn(dict(saved_args))
                msg = str(out or f"{name} completed.")
                if not hasattr(self, "_ui_approved_cache") or self._ui_approved_cache is None:
                    self._ui_approved_cache = {}
                now_m = time.monotonic()
                self._ui_approved_cache[(name, _fingerprint(name, saved_args))] = (now_m, msg)
                t_fp = _send_target_fingerprint(name, saved_args)
                if t_fp:
                    self._ui_approved_cache[(name, t_fp)] = (now_m, msg)
                self.ui.write_log(f"SYS: {msg[:180]}")
                try:
                    self.speak(f"[SYSTEM: User clicked Approve on UI — completed: {msg[:150]}]")
                except Exception:
                    pass
            except Exception as ex:
                self.ui.write_log(f"ERR: {name} — {str(ex)[:120]}")

        def _on_ui_approve():
            _execute_after_ui_grant(grant_all=False)

        def _on_ui_approve_all():
            _execute_after_ui_grant(grant_all=True)

        def _on_ui_cancel():
            from safety import clear_pending_tokens, revoke_task_permission_leases
            clear_pending_tokens()
            revoke_task_permission_leases()
            self._human_confirmed = False
            self._pending_approval_ctx = None
            self.ui.write_log(f"SECURITY: '{desc_str}' cancelled by user.")

        try:
            self.ui.show_approval_prompt(
                desc_str,
                on_approve=_on_ui_approve,
                on_cancel=_on_ui_cancel,
                on_approve_all=_on_ui_approve_all,
            )
        except TypeError:
            try:
                self.ui.show_approval_prompt(desc_str, on_approve=_on_ui_approve, on_cancel=_on_ui_cancel)
            except Exception:
                pass
        except Exception:
            pass

    # ── Project auto-start (user directive 2026-12-30) ─────────────────────
    # "প্রজেক্টের কাজ করতে বললেই সাথে সাথে শুরু হয়ে যাবে" — when the user's
    # words show project-work intent, start the build deterministically
    # instead of waiting for the model to (maybe) call project_manager.
    _PROJ_START_TOKENS = (
        "start", "begin", "run it", "run the project", "build it", "build the project",
        "develop", "work start", "start work", "start the work", "make the project",
        "শুরু কর", "শুরু করে", "চালু কর", "কাজ শুরু", "কাজ করো", "বানাও", "তৈরি কর",
        "তৈরি করে", "ডেভেলপমেন্ট শুরু", "এগিয়ে যাও", "এগিয়ে যাও", "continue the project",
        "resume the project", "আগে বাড়", "এগিয়ে চল", "শুরু করে দাও", "কাজে লাগো",
        "शुरू करो", "काम शुरू", "बनाओ", "बना दो", "प्रोजेक्ट शुरू",
    )
    _PROJ_REF_TOKENS = (
        "project", "প্রজেক্ট", "প্রোজেক্ট", "development", "ডেভেলপমেন্ট",
    )
    _PROJ_APPROVE_TOKENS = (
        "অনুমতি দিচ্ছি", "অনুমতি দিলাম", "অনুমতি দাও", "অনুমোদন দিচ্ছি", "মঞ্জুর",
        "approve", "approved", "i approve", "go ahead", "হ্যাঁ শুরু করো",
        "ঠিক আছে শুরু করো", "yes start", "हाँ शुरू करो",
    )

    def _vibe_say(self, kind: str) -> None:
        """Short emotional confirmation for vibe-coding changes (v3.1.0)."""
        try:
            _msgs = {
                "bn": {
                    "on": "ঠিক আছে বন্ধু! ভাইব কোডিং মোড চালু — এবার শুধু বলো কী বানাবো, আমি একবারেই শুরু করে দেব।",
                    "off": "ঠিক আছে বন্ধু, ভাইব কোডিং মোড বন্ধ করলাম।",
                    "queued": "বুঝেছি বন্ধু! তোমার কাজটা লিখে রাখলাম — ইন্টারনেট পেলেই একবারেই শুরু করে দেব।",
                },
                "en": {
                    "on": "Got it, friend! Vibe Coding mode is on - just say what to build and I'll start right away.",
                    "off": "Okay friend, Vibe Coding mode is off.",
                    "queued": "Got it, friend! I've saved your task - as soon as the internet is back I'll start it right away.",
                },
                "hi": {
                    "on": "ठीक है दोस्त! वाइब कोडिंग मोड चालू — बस बताओ क्या बनाऊँ, मैं अभी शुरू कर दूँगा।",
                    "off": "ठीक है दोस्त, वाइब कोडिंग मोड बंद कर दिया।",
                    "queued": "समझ गया दोस्त! तुम्हारा काम नोट कर लिया — इंटरनेट आते ही तुरंत शुरू कर दूँगा।",
                },
            }
            try:
                _lang = str(self._current_live_language() or "").lower()
            except Exception:
                _lang = ""
            _code = ("bn" if _lang.startswith("bn")
                     else "en" if _lang.startswith("en") else "hi")
            _msg = _msgs[_code].get(kind) or _msgs["en"].get(kind, "")
            if not _msg:
                return
            try:
                self.ui.write_log(f"Sonu AI: {_msg}")
            except Exception:
                pass
            if (getattr(self, "session", None) is not None
                    and getattr(self, "_ready", False)):
                try:
                    self.speak(_msg)
                    return
                except Exception:
                    pass
            self._offline_speak(_msg, force=True)
        except Exception:
            pass

    def _maybe_vibe_coding(self, text: str):
        """One-utterance vibe-coding mode (v3.1.0, additive).

        Returns False (not vibe-related), "toggle"/"queued"
        (handled - caller returns), or a transformed brief string
        to deliver to Live. Never raises.
        """
        try:
            raw = str(text or "").strip()
            if not raw:
                return False
            low = raw.lower()
            has_vibe = any(t in low for t in _VIBE_TOKENS) or "ভাইব" in raw
            mode_on = bool(getattr(self, "_vibe_coding", True))
            kind = _vibe_toggle_kind(raw)
            if kind == "off":
                if mode_on or has_vibe:
                    self._vibe_coding = False
                    self._vibe_say("off")
                    try:
                        self.ui.write_action("Vibe Coding mode OFF")
                    except Exception:
                        pass
                    return "toggle"
                return False
            if not mode_on and not has_vibe:
                return False
            brief = _vibe_strip_toggle_words(raw) if has_vibe else raw
            if has_vibe and len(brief) < 4:
                # Bare toggle ("vibe coding চালু করো" / "vibe coding")
                self._vibe_coding = True
                self._vibe_say("on")
                try:
                    self.ui.write_action(
                        "Vibe Coding mode ON - just say what to build")
                except Exception:
                    pass
                return "toggle"
            # A real one-shot brief: mode on, or vibe token = implicit on.
            self._vibe_coding = True
            if not brief:
                brief = raw
            try:
                self.ui.write_log(f"SYS: Vibe coding brief: {brief[:160]}")
            except Exception:
                pass
            if (getattr(self, "session", None) is not None
                    and getattr(self, "_ready", False)):
                return ("[VIBE CODING MODE - one-shot brief] Execute this "
                        "end-to-end with your tools right now (create/edit "
                        "files, run and verify) without asking follow-up "
                        "questions. If it is not a coding task, just respond "
                        "normally. Brief: " + brief)
            # Offline (v3.2.0): only real task briefs queue for the
            # reconnect flush. Ordinary chat falls through (False) so
            # offline_brain answers it right now, exactly as before —
            # always-on must never silence offline conversation.
            if not has_vibe and not _vibe_looks_like_task(brief):
                return False
            # Offline: save the brief; it fires the moment Live reconnects.
            _q = getattr(self, "_vibe_queue", None)
            if _q is None:
                _q = self._vibe_queue = []
            if brief not in _q:
                _q.append(brief)
            try:
                self._persist_vibe_queue()
            except Exception:
                pass
            self._vibe_say("queued")
            return "queued"
        except Exception:
            return False

    def _flush_vibe_queue(self) -> None:
        """Deliver vibe briefs queued while offline (called on connect)."""
        try:
            _q = getattr(self, "_vibe_queue", None)
            if not _q:
                return
            _items = list(_q)
            _q.clear()
            try:
                self._persist_vibe_queue()
            except Exception:
                pass
            for _brief in _items:
                threading.Thread(
                    target=self._on_text_command, args=(_brief,),
                    kwargs={"source": "pc"}, daemon=True,
                    name="SonuVibeFlush").start()
            try:
                self.ui.write_log(
                    f"SYS: Vibe coding - starting {len(_items)} saved brief(s).")
            except Exception:
                pass
        except Exception:
            pass

    def _persist_vibe_queue(self) -> None:
        """Save queued offline vibe briefs into the ONE core memory
        (v3.2.2 unified memory) so a restart never loses a spoken
        one-shot brief. Stored as a JSON string under notes (the
        memory sanitizer keeps string values intact)."""
        try:
            _items = [str(x) for x in (getattr(self, "_vibe_queue", None) or [])]
            update_memory({"notes": {"vibe_queue_pending": {"value": json.dumps(_items[-20:])}}})
        except Exception:
            pass

    def _restore_vibe_queue(self) -> None:
        """Reload briefs queued while offline before a restart (v3.2.2)."""
        try:
            if getattr(self, "_vibe_queue", None):
                return
            _mem = load_memory()
            _entry = ((_mem.get("notes") or {}).get("vibe_queue_pending") or {})
            _val = _entry.get("value") if isinstance(_entry, dict) else _entry
            _items = []
            if isinstance(_val, str) and _val.strip():
                try:
                    _parsed = json.loads(_val)
                    if isinstance(_parsed, list):
                        _items = [str(x) for x in _parsed if str(x).strip()]
                except Exception:
                    _items = []
            elif isinstance(_val, list):
                _items = [str(x) for x in _val if str(x).strip()]
            if _items:
                self._vibe_queue = _items[:20]
                print(f"[VibeQueue] restored {len(self._vibe_queue)} saved brief(s)")
        except Exception:
            pass

    def _offline_fact_extract(self, user_text: str, reply: str) -> None:
        """v3.2.4 (master plan P2.1/P3.1): squeeze durable facts out of
        an OFFLINE turn with zero network, then queue the pair for a
        richer provider extraction the moment Live reconnects.

        1) Rule-based local extraction (bn/hi/en clear patterns, no
           LLM — project policy) persists into the SAME core memory
           via update_memory, gated on local-memory consent only.
        2) The (user, reply) pair is appended to
           notes.offline_fact_backfill (core memory, cap 20) so the
           reconnect drain can run the existing provider extractor
           over it. Pairs survive restarts like the vibe queue.
        Never raises."""
        try:
            if not _automatic_memory_enabled():
                return
            u = str(user_text or "").strip()
            a = str(reply or "").strip()
            if len(u) < 4:
                return
            try:
                data = extract_facts_locally(u)
            except Exception:
                data = {}
            if data:
                try:
                    update_memory(data, context_snippet=u[:220])
                except Exception:
                    pass
            try:
                lock = getattr(self, "_backfill_lock", None)
                if lock is None:
                    lock = self._backfill_lock = threading.Lock()
                with lock:
                    mem = load_memory() or {}
                    entry = ((mem.get("notes") or {}).get("offline_fact_backfill") or {})
                    raw = entry.get("value") if isinstance(entry, dict) else entry
                    pairs = []
                    if isinstance(raw, str) and raw.strip():
                        try:
                            parsed = json.loads(raw)
                            if isinstance(parsed, list):
                                pairs = [[str(q[0]), str(q[1])]
                                         for q in parsed
                                         if isinstance(q, (list, tuple)) and len(q) >= 2]
                        except Exception:
                            pairs = []
                    pairs.append([u[:500], a[:300]])
                    pairs = pairs[-20:]
                    update_memory({"notes": {"offline_fact_backfill": {"value": json.dumps(pairs)}}})
            except Exception:
                pass
        except Exception:
            pass

    def _drain_offline_fact_backfill(self) -> None:
        """Reconnect drain (v3.2.4 P3.1): run the existing consent-gated
        provider extractor over turns that were handled offline.
        Runs in its own thread; _update_memory_async re-checks both
        memory + cloud consent per pair, so with cloud consent OFF the
        queue simply drops (local extraction already ran)."""
        try:
            lock = getattr(self, "_backfill_lock", None)
            if lock is None:
                lock = self._backfill_lock = threading.Lock()
            with lock:
                mem = load_memory() or {}
                entry = ((mem.get("notes") or {}).get("offline_fact_backfill") or {})
                raw = entry.get("value") if isinstance(entry, dict) else entry
                pairs = []
                if isinstance(raw, str) and raw.strip():
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, list):
                            pairs = [[str(q[0]), str(q[1])] for q in parsed
                                     if isinstance(q, (list, tuple)) and len(q) >= 2
                                     and str(q[0]).strip()]
                    except Exception:
                        pairs = []
                if pairs:
                    try:
                        update_memory({"notes": {"offline_fact_backfill": {"value": "[]"}}})
                    except Exception:
                        pass
            for _u, _a in pairs:
                try:
                    _update_memory_async(_u, _a)
                except Exception:
                    pass
            if pairs:
                print(f"[Memory] 🔁 backfilled {len(pairs)} offline turn(s)")
        except Exception:
            pass

    def _maybe_auto_start_project(self, text: str) -> bool:
        """Start project work immediately when the user asks for it.

        Returns True when a start was triggered. Never raises; a missing
        project or a down tool layer simply leaves the normal model/tool
        path in charge.
        """
        try:
            raw = str(text or "").strip()
            if not raw:
                return False
            low = raw.lower()
            if not any(tok in low for tok in self._PROJ_START_TOKENS):
                return False
            import projects as _pmod
            items = _pmod.load_projects() or []
            if not items:
                return False
            # Resolve target: explicit title mention wins; otherwise the
            # most recently updated project (the one being discussed).
            target = None
            for it in items:
                title = str(it.get("title") or "").strip()
                if title and len(title) >= 3 and title.lower() in low:
                    target = it
                    break
            has_ref = any(tok in low for tok in self._PROJ_REF_TOKENS)
            if target is None and not has_ref:
                return False
            if target is None:
                target = max(items, key=lambda it: str(it.get("updated_at") or it.get("created_at") or ""))
            pid = str(target.get("id") or "")
            title = str(target.get("title") or "Untitled")
            # Cooldown: don't re-dispatch the same project within 20 s.
            now = time.monotonic()
            seen_at = float((getattr(self, "_auto_project_start_ts", {}) or {}).get(pid, 0.0))
            if seen_at and (now - seen_at) < 20.0:
                return True
            if not hasattr(self, "_auto_project_start_ts"):
                self._auto_project_start_ts = {}
            self._auto_project_start_ts[pid] = now
            approved = any(tok in low for tok in self._PROJ_APPROVE_TOKENS)
            ui_ref = self.ui

            def _worker():
                try:
                    _msg = _pmod.project_manager_tool(
                        {"action": "build", "project": title, "title": title}, ui=ui_ref)
                    # v2.9.5 one-instruction flow: the build runs to
                    # completion on its own (Charter auto-approved inside
                    # the builder from the user's instruction). No second
                    # approval round-trip, no "Build blocked" retry.
                    _first = str(_msg or "").strip().splitlines()[0] if str(_msg or "").strip() else "started"
                    try:
                        self.ui.write_action(f"▶ Project work: {_first[:180]}")
                    except Exception:
                        self.ui.write_log(f"SYS: ▶ Project work: {_first[:180]}")
                    print(f"[ProjectAutoStart] {title}: {_first[:140]}")
                except Exception as _exc:
                    print(f"[ProjectAutoStart] failed for {title}: {type(_exc).__name__}: {_exc}")

            threading.Thread(target=_worker, daemon=True, name=f"proj-autostart-{pid[:12]}").start()
            try:
                self.ui.write_action(f"▶ Starting project work now: {title}")
            except Exception:
                self.ui.write_log(f"SYS: ▶ Starting project work now: {title}")
            return True
        except Exception as _e:
            print(f"[ProjectAutoStart] skipped: {type(_e).__name__}: {_e}")
            return False

    def _maybe_point_sidebar_project(self, text: str):
        """When the user mentions 'project' / 'প্রজেক্ট' / 'प्रोजेक्ट' or any
        saved project's title in voice or text, visually highlight it in the
        left PROJECTS sidebar immediately."""
        if not text:
            return
        try:
            import projects as _pmod
            items = _pmod.load_projects()
            low = text.lower()
            for it in items:
                title = (it.get("title") or "").strip()
                if title and len(title) >= 3 and title.lower() in low:
                    self.ui.highlight_project(it["id"], open_panel=False)
                    return
            if any(kw in low for kw in ("project", "projects", "প্রজেক্ট", "প্রোজেক্ট", "प्रोजेक्ट")):
                hid = items[0]["id"] if items else None
                self.ui.highlight_project(hid, open_panel=False)
        except Exception:
            pass

    def _on_text_command(self, text: str, source: str = "pc"):
        # Hard invariant: when Agent is OFF, EVERYTHING is OFF (no text replies).
        if getattr(self, "_agent_off", False):
            return
        clean = (text or "").strip()
        if not clean:
            return
        # ── Strict default-language lock (typed/mobile conversation) ──────
        # Only text in the selected default language is shown/acted on. An
        # explicit "switch to <language>" command flips the default first
        # (and is itself allowed through). Internal command-deck buttons
        # (source="deck") are app chrome, not conversation, so exempt.
        _src = str(source or "pc").strip().lower()
        if _src != "deck":
            try:
                from core.live_language import detect_language_switch, text_matches_language
                _default_lang = self._current_live_language()
                _switch_to = detect_language_switch(clean)
                if _switch_to:
                    if _switch_to != _default_lang:
                        self._switch_language(_switch_to, source="text")
                    # Explicit switch commands always pass the gate.
                elif not text_matches_language(clean, _default_lang):
                    print(f"[LangLock] ⏩ Skipped non-default-language text ({_src})")
                    return
            except Exception:
                pass
        self._last_user_activity_ts = time.monotonic()
        # v2.4.0: Lock reply audio output strictly to whichever device sent this message!
        if str(source or "pc").lower() == "mobile":
            self._active_audio_target = "mobile"
            self._last_mobile_speech_ts = time.monotonic()
        else:
            self._active_audio_target = "pc"
            self._last_pc_speech_ts = time.monotonic()
            try:
                from core.mobile.mobile_bridge import get_mobile_bridge
                get_mobile_bridge().clear_speaker_pcm()
            except Exception:
                pass
        if getattr(self, "loop_guard", None) is not None:
            self.loop_guard.reset()
        self._maybe_point_sidebar_project(clean)
        self._maybe_auto_start_project(clean)
        self._last_user_transcript = clean
        self._last_user_transcript_ts = time.monotonic()
        # v3.1.0 vibe-coding one-shot mode (additive; never raises).
        # Toggles are handled here; briefs are either prefixed for
        # Live delivery or queued while offline.
        try:
            _vibe = self._maybe_vibe_coding(clean)
        except Exception:
            _vibe = False
        if _vibe in ("toggle", "queued"):
            return
        if isinstance(_vibe, str) and _vibe:
            clean = _vibe
        try:
            from core.automation.task_supervisor import detect_natural_stop_command, get_task_supervisor
            _sup_t = get_task_supervisor()
            _stop_dom = detect_natural_stop_command(clean, _sup_t.has_active_tasks())
            if _stop_dom:
                _sup_t.cancel(_stop_dom)
        except Exception:
            pass
        try:
            if self._wants_session_wide_lease(clean):
                from safety import grant_task_permission_lease
                grant_task_permission_lease("all", ttl_sec=86400.0)
            if self._check_affirmative_text(clean):
                self._mark_human_confirmed(source="local_ui", raw_text=clean)
            elif self._is_explicit_refusal(clean):
                from safety import clear_pending_tokens
                clear_pending_tokens()
                self._human_confirmed = False
                self._pending_approval_ctx = None
        except Exception:
            pass

        # Wait briefly if the event loop is still booting on startup.
        for _ in range(40):
            if getattr(self, "_agent_off", False):
                return
            if self._loop is not None:
                break
            time.sleep(0.05)

        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(
            self._deliver_text_async(clean), self._loop
        )

    async def _deliver_text_async(self, text: str):
        """Send typed text over Live WebSocket, or fall back to Gemini text API
        if the Live socket is temporarily reconnecting/blocked so every message
        is guaranteed to get a reply."""
        if getattr(self, "_agent_off", False):
            return
        # Wait up to 6.5 s for Live session if currently connecting/reconnecting.
        for _ in range(65):
            if getattr(self, "_agent_off", False):
                return
            if self._ready and self.session is not None and self._send_lock is not None:
                break
            await asyncio.sleep(0.1)

        if getattr(self, "_agent_off", False):
            return

        _live_payload_text = text
        try:
            from core.automation.hidden_logic import CONTEXT_TRACKER
            _rh = CONTEXT_TRACKER.build_routing_hint(text)
            if _rh:
                _live_payload_text = f"{text}\n{_rh}"
        except Exception:
            pass

        sent_live = False
        if self._ready and self.session is not None and self._send_lock is not None:
            try:
                self._stop_playback()
                self.ui.set_state("THINKING")
                async with self._send_lock:
                    await asyncio.wait_for(
                        self.session.send_realtime_input(text=_live_payload_text),
                        timeout=8.0,
                    )
                sent_live = True
            except Exception as e:
                print(f"[SONUAI] ⚠️ live text send failed ({e}) — using text fallback")

        if not sent_live and not getattr(self, "_agent_off", False):
            reply = ""
            # Offline brain first when Live is fully down: instant,
            # memory-grounded answers (works in airplane mode).
            if self.session is None or not self._ready:
                try:
                    from core.voice.offline_brain import offline_reply as _off_reply

                    _rolling = "".join(getattr(self, "_rolling_parts", []) or [])[-3000:]
                    reply = _off_reply(
                        text,
                        lang=self._current_live_language(),
                        memory=merged_memory_for_prompt(),
                        rolling=_rolling,
                    ) or ""
                except Exception:
                    reply = ""
            if not reply:
                try:
                    self.ui.set_state("THINKING")
                    # Hard cap: with the internet OFF, provider calls can hang
                    # on DNS/connect retries — never leave the user in silence.
                    reply = await asyncio.wait_for(
                        self._telegram_run_command(text), timeout=15.0
                    )
                except Exception as fe:
                    print(f"[SONUAI] ⚠️ fallback text reply failed ({fe})")
            if not getattr(self, "_agent_off", False):
                if reply:
                    self.ui.write_log(f"Sonu AI: {reply}")
                    self._update_rolling(text, reply)
                    # v3.2.2 unified memory: offline turns persist to the
                    # SAME core memory right away (online turns persist
                    # at turn-complete; quit/agent_off persist too), so
                    # nothing is ever split online/offline.
                    try:
                        self._persist_rolling_summary()
                    except Exception:
                        pass
                    # v3.2.4 (master plan P2.1/P3.1): offline turns also
                    # get zero-network local fact extraction into the
                    # SAME core memory + a reconnect-backfill queue entry.
                    try:
                        self._offline_fact_extract(text, reply)
                    except Exception:
                        pass
                    # Live is down: also SPEAK the fallback answer with the
                    # bundled offline voice so it is heard, not just shown.
                    if self.session is None or not self._ready:
                        self._offline_speak(reply, force=True)
                else:
                    # No Live and no provider reply (typically internet
                    # OFF): (1) queue the user's words for delivery the
                    # moment Live reconnects, (2) show + speak an honest
                    # offline notice instead of dying silently.
                    try:
                        q_ann = getattr(self, "_pending_announcements", None)
                        if q_ann is None:
                            q_ann = self._pending_announcements = deque(maxlen=24)
                        if text not in q_ann:
                            q_ann.append(text)
                    except Exception:
                        pass
                    _lang = ""
                    try:
                        _lang = str(self._current_live_language() or "").lower()
                    except Exception:
                        _lang = ""
                    # v3.2.4 (master-plan P2.2): a screen question offline
                    # gets an honest screen-specific notice; the question
                    # itself is already queued above for the reconnect
                    # flush, where Live can actually look at the screen.
                    _screen_q = False
                    try:
                        from core.voice.offline_brain import looks_like_screen_question as _slq
                        _screen_q = bool(_slq(text))
                    except Exception:
                        _screen_q = False
                    if _screen_q and _lang.startswith("bn"):
                        _notice = ("আমি এখন অফলাইনে আছি, তাই স্ক্রিন দেখতে পারছি না। "
                                   "আপনার প্রশ্নটি সংরক্ষণ করা হয়েছে — ইন্টারনেট ফিরলেই স্ক্রিন দেখে উত্তর দেব।")
                    elif _screen_q and _lang.startswith("en"):
                        _notice = ("I'm offline right now, so I can't look at your screen yet. "
                                   "I've saved your question — I'll look at the screen and answer as soon as the internet is back.")
                    elif _screen_q:
                        _notice = ("मैं अभी ऑफ़लाइन हूँ, इसलिए स्क्रीन नहीं देख पा रहा। "
                                   "आपका सवाल सहेज लिया गया है — इंटरनेट वापस आते ही स्क्रीन देखकर जवाब दूँगा।")
                    elif _lang.startswith("bn"):
                        _notice = ("আমি এখন অফলাইনে আছি, তাই আপনার বার্তার উত্তর দিতে পারছি না। "
                                   "আপনার বার্তাটি সংরক্ষণ করা হয়েছে — ইন্টারনেট ফিরলেই আমি উত্তর দেব।")
                    elif _lang.startswith("en"):
                        _notice = ("I'm offline right now, so I can't answer your message yet. "
                                   "I've saved it — I'll reply as soon as the internet is back.")
                    else:
                        _notice = ("मैं अभी ऑफ़लाइन हूँ, इसलिए आपके संदेश का उत्तर नहीं दे पा रहा। "
                                   "आपका संदेश सहेज लिया गया है — इंटरनेट वापस आते ही मैं जवाब दूँगा।")
                    self.ui.write_log(f"Sonu AI: {_notice}")
                    self._offline_speak(_notice, force=True)
                self.ui.set_state("MUTED" if self.ui.muted else "LISTENING")

    def set_speaking(self, value: bool):
        with self._speaking_lock:
            self._is_speaking = value
        self._set_phase(PHASE_SPEAKING if value else PHASE_LISTENING)

    def _persona_info(self) -> tuple[str, str, str]:
        """Return (mode, mood, voice) for the UI header badges."""
        try:
            memory = load_memory()
            profile = up.get_profile()
            return _character_runtime_style(profile, memory)
        except Exception:
            return ("normal", "calm", up.SINGLE_VOICE)

    def _set_phase(self, phase: str):
        with self._phase_lock:
            self._phase = phase
        if phase == PHASE_THINKING:
            self.ui.set_state("THINKING")
        elif phase == PHASE_SPEAKING:
            self.ui.set_state("SPEAKING")
        elif phase == PHASE_LISTENING:
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
        else:
            self.ui.set_state("ONLINE")
    def broadcast_remote(self, payload: dict):
        """Legacy remote event broadcaster (no-op)."""
        pass

    def _safely_send(self, client, payload: dict):
        """Legacy single-client sender (no-op)."""
        pass

    def _current_phase(self) -> str:
        with self._phase_lock:
            return self._phase

    def _schedule_session_reload(self, delay_s: float = 2.5, planned_rotation: bool = False):
        """Mode/voice changed or GoAway arrived — close the live session cleanly so run()
        reconnects seamlessly with updated config / resumption handle."""
        if planned_rotation:
            self._planned_session_rotation = True
        if not self._loop:
            return

        target = self.session        # identity snapshot (may still be completing __aenter__)

        async def _reload_soon():
            nonlocal target
            if target is None:
                await asyncio.sleep(0.05)
                target = self.session
            await asyncio.sleep(max(0.1, float(delay_s)))
            # If run() already reconnected with a NEW session in the
            # meantime, closing `self.session` would kill the fresh
            # conversation — only ever close the session we captured.
            if target is None or self.session is not target:
                return
            try:
                await target.close()
            except Exception:
                pass

        try:
            asyncio.run_coroutine_threadsafe(_reload_soon(), self._loop)
        except Exception:
            pass

    # ── Character / language switching (tool + UI deck share these) ─────────
    def _switch_character(self, cid: str) -> str:
        cid = str(cid or "").strip().lower()
        if cid not in up.CHARACTER_IDS:
            return ("Unknown character. Use one of: "
                    + ", ".join(up.CHARACTER_IDS) + ".")
        if up.get_profile().get("active_character") == cid:
            return f"Character already set to: {up.display_name(cid, 'en')}."
        ch = up.load_characters().get(cid, {})
        up.save_profile({"active_character": cid})
        set_character_scope(cid)

        # Seed this character's OWN default voice/mode/mood (if never chosen)
        try:
            mem   = load_memory()
            prefs = mem.get("preferences", {}) if isinstance(mem, dict) else {}
            seed  = {}
            if "assistant_voice" not in prefs and ch.get("voice"):
                seed["assistant_voice"] = {"value": ch["voice"]}
            if "assistant_mode" not in prefs and ch.get("mode"):
                seed["assistant_mode"] = {"value": ch["mode"]}
            if "assistant_mood" not in prefs and ch.get("mood"):
                seed["assistant_mood"] = {"value": ch["mood"]}
            if seed:
                update_memory({"preferences": seed})
        except Exception as e:
            print(f"[SONUAI] ⚠️ character seed: {e}")

        # UI: face art + theme + deck highlight
        try:
            self.ui._safe_ui(self.ui.set_character, cid,
                             _face_path_for(cid), ch.get("theme"))
        except Exception as e:
            print(f"[SONUAI] ⚠️ ui.set_character: {e}")

        self._reload_live_with_new_style()
        try:
            self.ui.set_persona(*self._persona_info())
        except Exception:
            pass
        disp = up.display_name(cid, up.get_profile().get("language", "hi"))
        log(f"Character switched → {cid} ({disp})")
        self.ui.write_log(f"CHARACTER: {disp} active — own memory loaded.")
        return f"Character set to: {disp}."

    def _current_live_language(self) -> str:
        """Cached selected default language for the live-session lock.

        Refreshed from the profile on first use and on every successful
        `_switch_language`, so per-chunk gate checks never hit disk.
        """
        cached = str(getattr(self, "_live_language", "") or "").strip().lower()
        if cached in up.ALLOWED_LANGS:
            return cached
        try:
            lang = str(up.get_profile().get("language") or "hi").strip().lower()
        except Exception:
            lang = "hi"
        if lang not in up.ALLOWED_LANGS:
            lang = "hi"
        self._live_language = lang
        return lang

    def _reload_live_with_new_style(self):
        """Apply mode/mood/voice changes to the LIVE session immediately.

        Clearing BOTH the resumption handle and the frozen system prompt is
        essential: `_build_config` reuses the frozen instruction whenever a
        handle exists, which silently kept the old mood/mode forever
        (2026-12-30 field report: emotion changes were inaudible)."""
        self._resumption_handle = None
        self._resumption_frozen_sys = None
        self._planned_session_rotation = True
        self._schedule_session_reload()

    def _live_speech_language_code(self) -> str:
        """BCP-47 code the Live model should speak (selected default only)."""
        try:
            from core.live_language import live_language_code
            return live_language_code(self._current_live_language())
        except Exception:
            return "hi-IN"

    def _switch_language(self, lang, source: str = "ui") -> str:
        lang = up.normalize_lang(lang)
        if not lang:
            return ("Invalid language. Only three are allowed: "
                    "hi (Hindi, default) | en (English) | bn (Bengali).")
        cur_lang = up.get_profile().get("language", "hi")
        if cur_lang == lang:
            return f"Language already set to: {up.LANG_NAMES.get(lang, lang)}."
        # v2.2.0 P0 Fix (from user field log `sonuai-2026-12-12_04-52-46.log`):
        # Block unprompted Gemini Live `set_language('en')` calls on boot/greetings/noise!
        if source == "tool":
            recent_txt = str(getattr(self, "_last_user_transcript", "") or "").strip()
            recent_ts = float(getattr(self, "_last_user_transcript_ts", 0.0) or 0.0)
            is_fresh = (recent_ts > 0.0) and ((time.monotonic() - recent_ts) <= 25.0)
            from core.studio.token_optimizer import is_explicit_language_switch_command
            from core.live_language import detect_language_switch as _dls
            _cmd_ok = is_explicit_language_switch_command(recent_txt, target_lang=lang) or _dls(recent_txt) == lang
            if not (is_fresh and _cmd_ok):
                cur_name = up.LANG_NAMES.get(cur_lang, cur_lang)
                log(f"Blocked unprompted model set_language({lang!r}) — keeping user profile language={cur_lang} ({cur_name})")
                return (
                    f"Language remains locked to user's selected profile language: {cur_name} ({cur_lang}). "
                    f"Do NOT call set_language unless the user explicitly commands a language change. "
                    f"Reply strictly in {cur_name}!"
                )
        up.save_profile({"language": lang})
        # Strict default-language lock: the new language becomes THE default
        # for the live conversation until the user explicitly switches again.
        self._live_language = lang
        try:
            self.ui.set_language_chip(lang)
        except Exception:
            pass
        self._resumption_handle = None
        self._resumption_frozen_sys = None
        self._planned_session_rotation = True
        self._schedule_session_reload()
        name = up.LANG_NAMES.get(lang, lang)
        log(f"Language switched → {lang} ({name})")
        self.ui.write_log(f"LANGUAGE: {name} active.")
        return f"Language set to: {name}."

    def apply_wizard_profile(self, prof: dict):
        """Re-run wizard finished — apply language/character/memory scope."""
        try:
            prof = up.get_profile()
            cid  = prof.get("active_character")
            lang = prof.get("language")
            set_character_scope(cid)
            ch = up.load_characters().get(cid, {})
            self.ui._safe_ui(self.ui.set_character, cid,
                             _face_path_for(cid), ch.get("theme"))
            self.ui.set_language_chip(lang)
            self._resumption_handle = None
            self._resumption_frozen_sys = None
            self._planned_session_rotation = True
            try:
                from core.device.pc_calibrator import ensure_first_run_pc_calibration
                ensure_first_run_pc_calibration(base_dir=BASE_DIR, ui=self.ui)
                from core.privacy.consent import ensure_first_run_memory_consent

                ensure_first_run_memory_consent(self.ui)
            except Exception:
                pass
            self._schedule_session_reload()
            try:
                self.ui.set_persona(*self._persona_info())
            except Exception:
                pass
            log(f"Wizard re-run applied: lang={lang} character={cid}")
            self.ui.write_log("SETUP: Profile updated — session refreshed.")
        except Exception as e:
            print(f"[SONUAI] ⚠️ apply_wizard_profile: {e}")

    def handle_character_switch(self, cid: str):
        """UI-deck entry point (runs on its own thread)."""
        try:
            self._switch_character(cid)
        except Exception as e:
            print(f"[SONUAI] ⚠️ character switch: {e}")

    def handle_language_switch(self, lang: str):
        """UI-deck entry point (runs on its own thread)."""
        try:
            self._switch_language(lang)
        except Exception as e:
            print(f"[SONUAI] ⚠️ language switch: {e}")

    def _update_rolling(self, user_text: str, sonuai_text: str):
        if not user_text and not sonuai_text:
            return
        part = f"User: {user_text}\nSonu AI: {sonuai_text}\n"
        self._rolling_parts.append(part)
        self._rolling_len += len(part)
        with self._phase_lock:
            self._roll_turns += 1
        while self._rolling_len > MAX_ROLLING_CHARS and self._rolling_parts:
            old = self._rolling_parts.pop(0)
            self._rolling_len -= len(old)

    def _record_working_action(self, tool_name: str, args: dict, result_str: str):
        """Maintain live working-memory continuity across tool calls & GoAway reconnects."""
        try:
            from safety import sanitize as _sanitize
            if not hasattr(self, "_working_actions"):
                self._working_actions = deque(maxlen=10)
            safe_a = _sanitize(tool_name, args or {})
            res_one = " ".join(str(result_str or "").splitlines())[:160].strip()
            entry = f"- {tool_name}({safe_a}) => {res_one}"
            self._working_actions.append(entry)
            # Also fold concise tool outcome into rolling transcript so reconnects remember what was executed!
            part = f"[Tool Executed] {tool_name}: {res_one}\n"
            self._rolling_parts.append(part)
            self._rolling_len += len(part)
            while self._rolling_len > MAX_ROLLING_CHARS and self._rolling_parts:
                old = self._rolling_parts.pop(0)
                self._rolling_len -= len(old)
        except Exception:
            pass

    def _rolling_digest(self, limit: int = 2800) -> str:
        """Flatten recent context, restoring the saved short-term tail after restart."""
        joined = "".join(getattr(self, "_rolling_parts", []))[-MAX_ROLLING_CHARS:]
        if not joined:
            # A prior-session summary is local memory. Do not put it back into a
            # provider prompt unless both local memory and cloud-memory consent
            # are currently enabled.
            try:
                from core.privacy import is_enabled as _privacy_enabled
                if _privacy_enabled("memory") and _privacy_enabled("cloud_memory"):
                    memory = load_memory()
                    entry = (memory.get("notes") or {}).get("latest_session_context", {})
                    prior = str((entry.get("value") if isinstance(entry, dict) else entry) or "").strip()
                    if prior:
                        joined = "[Prior saved session context]\n" + prior + "\n"
            except Exception:
                pass
        if len(joined) > limit:
            joined = joined[-limit:]
            cut = joined.find("\n")
            if cut > 0:
                joined = joined[cut:]
        return joined.strip()

    def _persist_rolling_summary(self):
        """Save the MOST RECENT conversation tail into a single clean rolling key
        without flooding `notes` with stale timestamped fragments."""
        try:
            with self._phase_lock:
                self._roll_turns = 0
            from core.privacy import is_enabled as _privacy_enabled
            if not _privacy_enabled("memory"):
                return
            recent = self._rolling_digest(limit=2400)
            if not recent:
                return
            tail_val = recent[-1450:].strip()
            update_memory({
                "notes": {
                    "latest_session_context": {
                        "value": tail_val
                    }
                }
            })
            print("[Memory] 🧠 Rolling summary persisted")
            try:
                from memory.memory_manager import force_lifelong_backup_and_gc
                threading.Thread(target=force_lifelong_backup_and_gc, daemon=True).start()
            except Exception:
                pass
        except Exception as e:
            print(f"[Memory] ⚠️ Could not persist summary: {e}")

    def speak(self, text: str):
        if getattr(self, "_agent_off", False) or not (text or "").strip():
            return
        q_ann = getattr(self, "_pending_announcements", None)
        if q_ann is None:
            q_ann = self._pending_announcements = deque(maxlen=24)
        if (
            not self._loop
            or not self.session
            or not self._send_lock
            or getattr(self, "_reconnecting", False)
            or not getattr(self, "_ready", False)
        ):
            # Fully offline (not a transient reconnect): speak locally
            # with the bundled offline voice instead of only queueing.
            if (
                not getattr(self, "_reconnecting", False)
                and not getattr(self, "_planned_session_rotation", False)
                and self._offline_speak(text)
            ):
                return
            if text not in q_ann:
                q_ann.append(text)
            return
        async def _send():
            if getattr(self, "_agent_off", False):
                return
            try:
                # P6 VAD-Gated Polite Voice Reporting: wait for >= 1.2s of user & speaker silence
                # before announcing proactive background events so Sonu NEVER interrupts human speech!
                if text.lstrip().startswith("[SYSTEM EVENT") and not os.environ.get("PYTEST_CURRENT_TEST"):
                    wait_deadline = time.monotonic() + 8.0
                    while time.monotonic() < wait_deadline and not getattr(self, "_agent_off", False):
                        user_gap = time.monotonic() - float(getattr(self, "_last_user_voice_ts", 0.0) or 0.0)
                        if user_gap >= 1.25 and not getattr(self, "_is_speaking", False):
                            break
                        await asyncio.sleep(0.20)
                # Track in-flight proactive prompt until model actually emits audio/text (`13-35-59.log` 1007 fix!)
                self._in_flight_announcement = (time.monotonic(), text)
                async with self._send_lock:
                    await asyncio.wait_for(
                        self.session.send_realtime_input(text=text),
                        timeout=8.0,
                    )
            except Exception as e:
                print(f"[SONUAI] ⚠️ speak send failed ({e}) — queued for session resume")
                self._in_flight_announcement = None
                if text not in q_ann:
                    q_ann.append(text)
        asyncio.run_coroutine_threadsafe(_send(), self._loop)

    def _feed_offline_ears(self, data: bytes) -> None:
        """Tap normalized 16 kHz PCM into the offline ear while Live is down."""
        try:
            if getattr(self, "_agent_off", False) or not data:
                return
            if getattr(self, "_offline_speaking", False):
                return  # never transcribe Sonu's own offline voice (echo)
            buf = getattr(self, "_offline_ear_buf", None)
            if buf is None:
                buf = self._offline_ear_buf = bytearray()
                self._offline_ear_speech = False
                self._offline_ear_silence = 0.0
            if not getattr(self, "_offline_ears_started", False):
                self._offline_ears_started = True
                threading.Thread(
                    target=self._offline_ears_loop, daemon=True,
                    name="SonuOfflineEars",
                ).start()
            buf.extend(data)
            cap = 16000 * 2 * 20  # ~20 s of PCM16
            if len(buf) > cap:
                del buf[: len(buf) - cap]
        except Exception:
            pass

    def _offline_ears_loop(self) -> None:
        """Energy-endpoint the offline-ear buffer and transcribe utterances
        with tinyASR while Gemini Live is unavailable (airplane mode)."""
        import numpy as np

        while not getattr(self, "_agent_off", False):
            time.sleep(0.25)
            try:
                buf = getattr(self, "_offline_ear_buf", None)
                if buf is None:
                    continue
                if (getattr(self, "session", None) is not None and getattr(self, "_ready", False)) or \
                        getattr(self, "_offline_speaking", False):
                    # Live owns the mic again (or Sonu is speaking):
                    # drop buffered audio instead of transcribing it.
                    if buf:
                        buf.clear()
                    self._offline_ear_speech = False
                    self._offline_ear_silence = 0.0
                    continue
                if len(buf) < 3200:  # < 0.1 s
                    continue
                tail = np.frombuffer(bytes(buf[-3200:]), dtype=np.int16)
                tail_rms = float(
                    np.sqrt(np.mean(tail.astype(np.float32) ** 2))
                ) if tail.size else 0.0
                # v3.0.0 adaptive endpoint: quiet laptop microphones
                # never crossed the old fixed RMS-400 bar ("offline mic
                # hears nothing"). Track a drifting noise floor from
                # non-speech tails; speech must clear ~3.5x the floor
                # (clamped 160..500: above AGC'd silence, below soft
                # real speech after AGC gain).
                if not getattr(self, "_offline_ear_speech", False):
                    _floor = float(getattr(self, "_offline_ear_floor", 50.0) or 50.0)
                    self._offline_ear_floor = min(
                        320.0, _floor * 0.92 + tail_rms * 0.08)
                _thr = min(500.0, max(
                    160.0, float(getattr(self, "_offline_ear_floor", 50.0)) * 3.5))
                if tail_rms > _thr:
                    self._offline_ear_speech = True
                    self._offline_ear_silence = 0.0
                elif getattr(self, "_offline_ear_speech", False):
                    self._offline_ear_silence = float(
                        getattr(self, "_offline_ear_silence", 0.0) or 0.0
                    ) + 0.25
                    if self._offline_ear_silence >= 0.9:
                        segment = bytes(buf)
                        buf.clear()
                        self._offline_ear_speech = False
                        self._offline_ear_silence = 0.0
                        self._transcribe_offline_segment(segment)
                # v3.1.0: long continuous speech flushes every ~12 s so
                # a long one-shot command is transcribed in parts
                # instead of losing its head to the 20 s buffer cap.
                if (getattr(self, "_offline_ear_speech", False)
                        and len(buf) >= 16000 * 2 * 12):
                    segment = bytes(buf)
                    buf.clear()
                    self._offline_ear_speech = False
                    self._offline_ear_silence = 0.0
                    self._transcribe_offline_segment(segment)
            except Exception:
                pass

    def _transcribe_offline_segment(self, pcm_bytes: bytes) -> None:
        def _run() -> None:
            try:
                import numpy as np

                from core.voice import tinyasr_bridge

                lang = "hi"  # v3.2.3: agent default language is Hindi
                try:
                    lang = str(self._current_live_language() or "hi").lower()[:2]
                except Exception:
                    pass
                samples = np.frombuffer(pcm_bytes, dtype=np.int16)
                if samples.size < 8000:  # < 0.5 s — not a real utterance
                    return
                # v3.2.7: primary language first, then the other bundled
                # ears. A user speaking another language (or a missing
                # primary model) was previously met with total silence;
                # now the other ears get their chance. The language
                # lock downstream still decides what is acted on —
                # switch commands pass, plain foreign text waits.
                _cands = [lang] + [_l for _l in ("hi", "bn", "en") if _l != lang]
                text = ""
                _heard_lang = lang
                for _cl in _cands:
                    try:
                        if not tinyasr_bridge.available(_cl):
                            continue
                        _t = (tinyasr_bridge.transcribe(samples, lang=_cl) or "").strip()
                    except Exception:
                        _t = ""
                    if len(_t) >= 2:
                        text = _t
                        _heard_lang = _cl
                        break
                if len(text) < 2:
                    if not tinyasr_bridge.available(lang):
                        # v3.0.0: say so ONCE, loudly — silent returns made
                        # the dead offline microphone undiagnosable.
                        if not getattr(self, "_offline_ear_warned", False):
                            self._offline_ear_warned = True
                            _why = tinyasr_bridge.diagnose(lang)
                            print(f"[OfflineEar] \u26a0\ufe0f offline ear unavailable: {_why}")
                            try:
                                self.ui.write_log(
                                    f"\u26a0\ufe0f Offline microphone hearing unavailable ({_why}).")
                            except Exception:
                                pass
                    return
                print(f"[OfflineEar] 🎧 heard ({_heard_lang}): {text!r}")
                try:
                    self.ui.write_log(f"You: {text}")
                except Exception:
                    pass
                threading.Thread(
                    target=self._on_text_command, args=(text,),
                    kwargs={"source": "pc"}, daemon=True,
                ).start()
            except Exception:
                pass

        threading.Thread(
            target=_run, daemon=True, name="SonuOfflineEarTx"
        ).start()

    def _offline_mic_put(self, data: bytes) -> None:
        """Normalize one raw mic block and feed the offline ear."""
        try:
            if not data:
                return
            hw_sr = int(getattr(self, "_mic_hw_rate", SEND_SAMPLE_RATE) or SEND_SAMPLE_RATE)
            norm = self._normalize_and_resample_mic(data, hw_sr)
            if norm:
                self._feed_offline_ears(norm)
        except Exception:
            pass

    async def _offline_mic_loop(self) -> None:
        """Standalone offline microphone capture (v2.9.5).

        The session-owned ``_listen_audio`` task only exists while a
        Gemini Live session is up, so with no internet the microphone
        never opened and the offline ear heard nothing at all. This
        supervisor owns the mic ONLY while Live is down (consent on,
        agent on) and feeds the same normalized 16 kHz PCM into the
        tinyASR offline ear, so Sonu hears and answers offline.
        """
        loop = asyncio.get_running_loop()
        stream = None

        def _live_up() -> bool:
            return (getattr(self, "session", None) is not None
                    and getattr(self, "_ready", False))

        def _consent() -> bool:
            try:
                from core.privacy import is_enabled

                return is_enabled("microphone")
            except Exception:
                return False

        def _cb(indata, frames, time_info, status):
            try:
                if getattr(self, "_agent_off", False):
                    return
                data = indata.tobytes()
                if getattr(self.ui, "muted", False):
                    data = bytes(len(data))  # muted: silence keeps endpoint timing sane
                loop.call_soon_threadsafe(self._offline_mic_put, data)
            except Exception:
                pass

        def _close_stream(s) -> None:
            for fn in (getattr(s, "stop", None), getattr(s, "close", None)):
                try:
                    if fn is not None:
                        fn()
                except Exception:
                    pass

        while not getattr(self, "_agent_off", False):
            try:
                if _live_up() or not _consent():
                    if stream is not None:
                        cur, stream = stream, None
                        await asyncio.to_thread(_close_stream, cur)
                    await asyncio.sleep(0.5)
                    continue
                if sd is None:
                    await asyncio.sleep(1.0)
                    continue
                if stream is None:
                    stream = await asyncio.to_thread(
                        self._open_smart_mic_stream, _cb)
                    if stream is None:
                        await asyncio.sleep(1.0)
                        continue
                    print("[OfflineMic] 🎤 Offline microphone open "
                          "(hearing without internet)")
                await asyncio.sleep(0.25)
            except Exception:
                await asyncio.sleep(1.0)
        if stream is not None:
            try:
                _close_stream(stream)
            except Exception:
                pass

    def _offline_speak(self, text: str, force: bool = False) -> bool:
        """Speak via the bundled offline voice when Live is fully down.

        Returns True when speech was handed to the offline engine (the
        announcement must not also be queued for later Live replay).
        Never raises.
        """
        try:
            if (self.session is not None and not force) or getattr(self, "_agent_off", False):
                return False
            import user_profile as _up

            prof = _up.get_profile()
            if not prof.get("offline_voice_enabled", True):
                return False
            try:
                _mem = load_memory()
            except Exception:
                _mem = {}
            try:
                _mode, _mood, _voice = _character_runtime_style(prof, _mem)
            except Exception:
                _mode, _mood = "normal", "calm"
            try:
                lang = self._current_live_language()
            except Exception:
                lang = ""
            from core.voice.voice_manager import get_offline_voice_manager

            mgr = get_offline_voice_manager()
            avail = mgr.available_speak_languages()
            code = str(lang or "").strip().lower()
            if code.startswith("bn"):
                code = "bn"
            elif code.startswith("hi"):
                code = "hi"
            elif code.startswith("en"):
                code = "en"
            else:
                code = code[:2] or "hi"  # v3.2.3: never voiceless on empty lang
            # v3.0.0: trust the SCRIPT of the reply text over a stale/
            # unset profile language ("hi" default read Bengali replies
            # in Hindi = robotic; an unmapped code used to vanish
            # silently). Latin text keeps the profile language.
            _script = ""
            for _ch in str(text or ""):
                _o = ord(_ch)
                if 0x0980 <= _o <= 0x09FF:
                    _script = "bn"
                    break
                if 0x0900 <= _o <= 0x097F:
                    _script = "hi"
                    break
            if _script and avail.get(_script):
                code = _script
            if not avail.get(code):
                if not getattr(self, "_offline_voice_warned", False):
                    self._offline_voice_warned = True
                    print(f"[OfflineVoice] no bundled voice for lang '{code}' "
                          f"(available: {sorted(k for k, v in avail.items() if v)})")
                return False
            cid = str(prof.get("active_character") or "")
            def _run_offline() -> None:
                self._offline_speaking = True
                try:
                    spoken = mgr.speak(
                        text=text,
                        lang=code,
                        character_id=cid,
                        mood=_mood,
                        mode=_mode,
                    )
                except Exception:
                    spoken = False
                if spoken:
                    try:
                        self._last_offline_voice_lang = code
                        self._last_offline_voice_ts = time.time()
                        # v3.0.0: surface WHICH engine spoke (once) in
                        # the UI log — "robotic voice" reports were
                        # undiagnosable without it.
                        _eng = getattr(
                            getattr(mgr, "_tts", None), "_last_engine", None)
                        if _eng:
                            self._last_offline_engine = _eng
                            _seen = getattr(self, "_offline_engine_seen", None)
                            if _seen is None:
                                _seen = self._offline_engine_seen = set()
                            if _eng not in _seen:
                                _seen.add(_eng)
                                self.ui.write_log(
                                    f"\U0001f50a Offline voice: {_eng[1]} ({_eng[0]})")
                    except Exception:
                        pass
                if not spoken:
                    # Engine failed after the availability pre-check: keep the
                    # announcement queued for Live replay instead of losing it.
                    try:
                        q = getattr(self, "_pending_announcements", None)
                        if q is None:
                            q = self._pending_announcements = deque(maxlen=24)
                        if text not in q:
                            q.append(text)
                    except Exception:
                        pass
                try:
                    time.sleep(0.4)  # let speaker tail/room echo die out
                except Exception:
                    pass
                self._offline_speaking = False

            threading.Thread(target=_run_offline, daemon=True).start()
            return True
        except Exception:
            return False

    def _voice_status_text(self) -> str:
        """Human-readable current voice-engine state (offline visibility)."""
        try:
            from core.voice.voice_manager import get_offline_voice_manager

            st = get_offline_voice_manager().status()
        except Exception:
            st = {"mouth": {}, "ears_model_ready": False, "ears_wired": False}
        mouth = [str(k).upper() for k, v in (st.get("mouth") or {}).items() if v]
        live_up = (
            getattr(self, "session", None) is not None
            and not getattr(self, "_reconnecting", False)
        )
        if live_up:
            mode = "Live (online) voice"
        elif mouth:
            mode = "Offline voice (" + "/".join(mouth) + ")"
        else:
            mode = "no voice engine ready (text only)"
        if st.get("ears_wired"):
            hearing = "offline hearing"
        elif st.get("ears_model_ready"):
            hearing = "online hearing (offline hearing model bundled, not active yet)"
        else:
            hearing = "online hearing"
        last = str(getattr(self, "_last_offline_voice_lang", "") or "").strip().upper()
        tail = f"; last offline-spoken: {last}" if last else ""
        _eng = getattr(self, "_last_offline_engine", None)
        if _eng:
            tail += f" via {_eng[1]}"
        return f"Voice now: {mode}; hearing: {hearing}{tail}"

    def _on_project_completion_event(self, ev: dict):
        """Mandatory Proactive Task/Project Completion Reply (`v2.1.0`):
        Whenever any background project/image/video/code/APK task finishes, log a clear card
        in the UI AND actively instruct Sonu Live to speak & confirm completion to the user!"""
        if getattr(self, "_agent_off", False):
            return
        title = str(ev.get("title") or "Project").strip()
        ok = bool(ev.get("ok"))
        charter_prepared = bool(ev.get("charter_prepared"))
        paused = bool(ev.get("paused"))
        canceled = bool(ev.get("canceled"))
        pending_step = str(ev.get("pending_step") or "").strip()
        files_n = int(ev.get("files_written") or 0)
        entry = str(ev.get("entry_point") or "").strip()
        ws = str(ev.get("workspace") or "").strip()
        team = str(ev.get("team_name") or "Project Studio").strip()
        dur = float(ev.get("duration_s") or 0.0)
        err = str(ev.get("error") or "").strip()
        if ok:
            try:
                import projects as _project_checks
                post_check = _project_checks.verify_project_build_artifacts(
                    {
                        "ok": True,
                        "files_written": files_n,
                        "workspace": ws,
                        "acceptance": ev.get("acceptance") or {},
                    },
                    workspace=ws,
                )
                ok = bool(post_check.get("ok"))
                if ok:
                    files_n = len(post_check.get("verified_files") or [])
                else:
                    pending_step = "artifact_verification"
                    err = ", ".join(post_check.get("errors") or ["artifact_verification_failed"])
            except Exception:
                ok = False
                pending_step = "artifact_verification"
                err = "artifact_verification_unavailable"

        lang = "en"
        try:
            lang = str(up.get_profile().get("language") or "hi").lower()
        except Exception:
            pass

        if charter_prepared:
            revision = int(ev.get("charter_revision") or 0)
            ui_msg = (
                f"SYS: 📄 Project Charter v{revision} for '{title}' prepared and approved from your instruction — building now to completion."
            )
            voice_prompt = (
                f"[SYSTEM EVENT — PROJECT BUILD STARTED]: Charter v{revision} for '{title}' is ready and auto-approved "
                "from the user's instruction. Briefly confirm warmly in their active language that the full project is now "
                "building and will run to completion without further approval questions; progress appears in the Projects panel."
            )
        elif ok:
            if lang == "bn":
                ui_msg = f"SYS: ✅ প্রজেক্ট সম্পন্ন হয়েছে: '{title}' ({files_n}টি ফাইল প্রস্তুত{f' · {entry}' if entry else ''}, সময়: {dur:.1f}s)"
            elif lang == "hi":
                ui_msg = f"SYS: ✅ प्रोजेक्ट पूरा हुआ: '{title}' ({files_n} फ़াইল तैयार{f' · {entry}' if entry else ''}, समय: {dur:.1f}s)"
            else:
                ui_msg = f"SYS: ✅ Project Completed: '{title}' ({files_n} file(s) ready{f' · {entry}' if entry else ''}, {dur:.1f}s)"
            voice_prompt = (
                f"[SYSTEM EVENT — PROJECT WORK COMPLETED]: '{title}' built by {team} is now 100% COMPLETE "
                f"({files_n} file(s) saved in {ws}"
                + (f", primary deliverable: {entry}" if entry else "")
                + "). Immediately speak to the user warmly in 1-2 short natural sentences in their active language "
                "confirming that their project/image/video work has been completed and is ready!"
            )
        elif paused:
            checkpoint = pending_step or "a safe checkpoint"
            if lang == "bn":
                ui_msg = f"SYS: ⏸ প্রজেক্ট '{title}' {checkpoint} ধাপে বিরতিতে আছে; checkpoint সংরক্ষিত, Resume দিয়ে চালানো যাবে।"
            elif lang == "hi":
                ui_msg = f"SYS: ⏸ प्रोजेक्ट '{title}' {checkpoint} चरण पर रुका है; checkpoint सुरक्षित है, Resume से जारी कर सकते हैं।"
            else:
                ui_msg = f"SYS: ⏸ Project '{title}' paused at {checkpoint}; its checkpoint is saved and can be resumed."
            voice_prompt = (
                f"[SYSTEM EVENT — PROJECT PAUSED]: '{title}' paused safely at {checkpoint}. "
                "Tell the user it was paused, not completed, and can be resumed from the project panel."
            )
        elif canceled:
            checkpoint = pending_step or "the current safe boundary"
            if lang == "bn":
                ui_msg = f"SYS: ⏹ প্রজেক্ট '{title}' {checkpoint} ধাপে বাতিল হয়েছে; অসম্পূর্ণ কাজ সম্পন্ন বলে দেখানো হয়নি।"
            elif lang == "hi":
                ui_msg = f"SYS: ⏹ प्रोजेक्ट '{title}' {checkpoint} पर रद्द हुआ; अधूरे काम को पूरा नहीं बताया गया।"
            else:
                ui_msg = f"SYS: ⏹ Project '{title}' was canceled at {checkpoint}; partial work is not marked complete."
            voice_prompt = (
                f"[SYSTEM EVENT — PROJECT CANCELED]: '{title}' was canceled at {checkpoint}. "
                "Tell the user it was canceled and is not being reported as completed."
            )
        else:
            issue = err[:120] or pending_step or "verification did not pass"
            ui_msg = f"SYS: ⚠️ Project '{title}' is NOT verified as complete ({issue})."
            voice_prompt = (
                f"[SYSTEM EVENT — PROJECT NOT VERIFIED]: '{title}' did not pass completion verification ({issue}). "
                "Do not say the project is complete. Briefly tell the user what remains and offer to retry or inspect the workspace."
            )

        try:
            self.ui.write_log(ui_msg)
        except Exception:
            pass
        self.speak(voice_prompt)

    def _on_mobile_mic_pcm(self, pcm_bytes: bytes, sample_rate: int = 16000):
        """Receive wireless microphone / Bluetooth headset / wired headset audio from paired phone.
        v2.5.0 Zero-Stutter Continuous Voice + Strict Dual-System Arbitrator:
        - Applies smart soft-limited clarity boost (1.6x) on real phone speech so quiet Android
          VOICE_COMMUNICATION mics are crystal-clear to Gemini Live.
        - Once Mobile speech locks `_active_audio_target = "mobile"`, forwards 100% of Mobile PCM
          frames continuously with ZERO mid-sentence VAD chopping while PC idle mic yields cleanly."""
        try:
            from core.privacy import is_enabled
            if not is_enabled("microphone"):
                return
        except Exception:
            return
        if getattr(self, "_agent_off", False) or not pcm_bytes:
            return
        try:
            in_sr = int(sample_rate or SEND_SAMPLE_RATE)
            # v2.5.2 Zero-Triple-Gain Fix: when Mobile already sends 16kHz PCM16, skip desktop
            # `_normalize_and_resample_mic` (which stacked 2.8x AGC on top of mobile clarity boost!).
            if in_sr == SEND_SAMPLE_RATE:
                data = pcm_bytes
            else:
                data = self._normalize_and_resample_mic(pcm_bytes, in_sr)
            if not data:
                return
            now_m = time.monotonic()
            self._last_mobile_pkt_ts = now_m
            raw_rms = _block_rms(data)

            # Single clean soft-kneed clarity boost for quiet Android VOICE_COMMUNICATION speech
            # (leaves tiny idle hiss < 50 untouched AND soft-limits peaks above 22,000 so loud speech NEVER clips!)
            if 52.0 <= raw_rms <= 1850.0:
                try:
                    import array as _arr
                    samples = _arr.array("h")
                    samples.frombytes(data)
                    boost = 1.62 if raw_rms < 750.0 else 1.22
                    out_s = _arr.array("h")
                    for v in samples:
                        sv = int(v * boost)
                        if sv > 22000:
                            sv = min(32700, 22000 + (sv - 22000) // 3)
                        elif sv < -22000:
                            sv = max(-32700, -22000 + (sv + 22000) // 3)
                        out_s.append(sv)
                    data = out_s.tobytes()
                except Exception:
                    pass

            rms_mob = _block_rms(data)

            # 4-Layer Anti-Echo Shield for Mobile Mic & Phone Loudspeaker:
            # - On `phone_speaker` (no headset), strictly drop frames while Sonu's voice is
            #   exiting the phone's loudspeaker + 850ms room reverb tail so Sonu NEVER hears
            #   or interrupts herself! (User can tap "Interrupt / Speak Now" on phone anytime.)
            # - On `bluetooth_headset` / `wired_headset`, acoustic isolation allows natural
            #   barge-in after >= 4 consecutive loud voice frames (> 1650 RMS), while strictly
            #   blocking frames < 4 so zero echo leaks into Gemini Live!
            mob_bridge_playing = False
            mob_route = "phone_speaker"
            try:
                from core.mobile.mobile_bridge import get_mobile_bridge
                _mb_cur = get_mobile_bridge()
                mob_bridge_playing = _mb_cur.is_mobile_speaker_physically_playing()
                _p_dev = (_mb_cur.get_status_snapshot() or {}).get("primary_device") or {}
                mob_route = str(_p_dev.get("audio_route") or "phone_speaker").lower()
            except Exception:
                pass

            mob_playing = (
                mob_bridge_playing
                or (
                    getattr(self, "_active_audio_target", "pc") == "mobile"
                    and now_m < (getattr(self, "_mob_spk_until_ts", 0.0) + 0.85)
                )
            )
            if mob_playing:
                is_headset = ("headset" in mob_route) or ("bluetooth" in mob_route) or ("wired" in mob_route)
                if not is_headset:
                    self._mob_barge_streak = 0
                    return
                if rms_mob > 1650.0:
                    self._mob_barge_streak = int(getattr(self, "_mob_barge_streak", 0)) + 1
                    if self._mob_barge_streak >= 4:
                        self._mob_barge_streak = 0
                        self._mob_spk_until_ts = 0.0
                        try:
                            from core.mobile.mobile_bridge import get_mobile_bridge
                            get_mobile_bridge().clear_speaker_pcm()
                        except Exception:
                            pass
                        self._stop_playback()
                    else:
                        return
                else:
                    self._mob_barge_streak = 0
                    return

            # Adaptive noise floor for Mobile Mic / Mobile Headset
            cur_noise = float(getattr(self, "_mob_mic_noise", 70.0) or 70.0)
            if 4.0 < raw_rms < max(48.0, cur_noise * 1.25):
                cur_noise = cur_noise * 0.93 + raw_rms * 0.07
                self._mob_mic_noise = max(25.0, min(180.0, cur_noise))

            mob_thresh = max(115.0, cur_noise * 1.75)
            if rms_mob >= mob_thresh:
                self._mob_speech_streak = min(12, int(getattr(self, "_mob_speech_streak", 0)) + 1)
                self._last_mobile_speech_ts = now_m
                self._last_user_voice_ts = now_m
                self._last_user_activity_ts = now_m
                if getattr(self, "_active_audio_target", "pc") != "mobile":
                    print("[SONUAI] 📱 Audio channel locked -> MOBILE (Phone / Phone Headset input)")
                self._active_audio_target = "mobile"
            else:
                self._mob_speech_streak = 0

            # When locked to "pc", suppress idle background hiss from Mobile Mic so PC Mic isn't polluted.
            # Once locked to "mobile", stream 100% of Mobile PCM frames continuously with ZERO VAD gaps!
            pc_has_mic = getattr(self, "_mic_stream", None) is not None
            if (
                pc_has_mic
                and getattr(self, "_active_audio_target", "pc") != "mobile"
                and (now_m - float(getattr(self, "_last_mobile_speech_ts", -100.0))) > 4.2
            ):
                return

            _mime = f"audio/pcm;rate={SEND_SAMPLE_RATE}"
            loop = getattr(self, "_loop", None)
            if loop is not None and not loop.is_closed():
                try:
                    loop.call_soon_threadsafe(self._enqueue_mobile_pcm_on_loop, data, _mime)
                    return
                except RuntimeError:
                    pass
            self._enqueue_mobile_pcm_on_loop(data, _mime)
        except Exception:
            pass

    def _enqueue_mobile_pcm_on_loop(self, data: bytes, mime_type: str) -> None:
        """Event-loop-safe Mobile Mic enqueue; capture requires explicit opt-in."""
        try:
            from core.privacy import is_enabled
            if not is_enabled("microphone"):
                return
            q = getattr(self, "out_queue", None)
            step = 3200
            if q is None:
                buf = getattr(self, "_mic_ring", None)
                if buf is None:
                    buf = self._mic_ring = deque(maxlen=48)
                if data and data.strip(b"\x00"):
                    for off in range(0, len(data), step):
                        part = data[off : off + step]
                        if part:
                            buf.append(part)
                return
            buf = getattr(self, "_mic_ring", None)
            if buf:
                while buf:
                    if q.full():
                        try:
                            q.get_nowait()
                        except Exception:
                            break
                    q.put_nowait({"data": buf.popleft(), "mime_type": mime_type})
            for off in range(0, len(data), step):
                part = data[off : off + step]
                if not part:
                    continue
                if q.full():
                    try:
                        q.get_nowait()
                    except Exception:
                        pass
                q.put_nowait({"data": part, "mime_type": mime_type})
        except Exception:
            pass

    def _capture_latest_visual_reference(self) -> str:
        """Return a fresh, consented, locally face-blurred image for Studio."""
        try:
            from core.privacy import is_enabled, is_frame_source_enabled
            if not is_enabled("cloud_vision"):
                return ""
        except Exception:
            return ""
        path = ""
        try:
            from core.vision.source_selection import (
                remember_mobile_device_if_unset,
                selected_device_id,
                selected_source,
            )
            profile = up.get_profile()
            kind = str(profile.get("vision_live_source") or "screen").strip().lower()
            if kind not in {"screen", "camera"}:
                return ""
            source = selected_source(profile, kind)
            pinned_device = selected_device_id(profile, kind)
            camera_index = profile.get("vision_camera_index") if kind == "camera" else None
            frame = None
            captured_at = 0.0
            if not source or not is_frame_source_enabled(source):
                return ""
            if kind == "screen" and source == "desktop":
                frame = _capture_screen_frame()
                captured_at = time.time()
            elif source == "mobile_screen" or source in {"mobile_camera_front", "mobile_camera_back"}:
                from core.mobile.mobile_bridge import get_mobile_bridge
                frame, meta = get_mobile_bridge().get_latest_frame(
                    max_age_sec=4.5,
                    source=source,
                    device_id=pinned_device or None,
                )
                if not frame:
                    return ""
                observed_device = str((meta or {}).get("device_id") or "").strip()
                if not observed_device:
                    return ""
                if pinned_device and pinned_device != observed_device:
                    return ""
                if not pinned_device:
                    pinned_device = remember_mobile_device_if_unset(kind, source, observed_device)
                if not pinned_device or pinned_device != observed_device:
                    return ""
                captured_at = float((meta or {}).get("ts") or 0.0)
            elif kind == "camera" and source == "webcam":
                from core.vision.camera_broker import capture_verified_frame, encode_bgr_to_jpeg
                bgr, captured_at = capture_verified_frame(
                    preferred_index=camera_index,
                    max_age_sec=5.0,
                    return_timestamp=True,
                )
                frame = encode_bgr_to_jpeg(bgr) if bgr is not None else None
            if not frame or not captured_at:
                return ""

            def _pin_is_current() -> bool:
                current = up.get_profile()
                if (
                    current.get("vision_live_source") != kind
                    or selected_source(current, kind) != source
                    or not is_frame_source_enabled(source)
                    or not is_enabled("cloud_vision")
                ):
                    return False
                if source.startswith("mobile_"):
                    return bool(pinned_device) and selected_device_id(current, kind) == pinned_device
                if kind == "camera" and current.get("vision_camera_index") != camera_index:
                    return False
                return True

            if not _pin_is_current():
                return ""
            from vision.cloud_sanitizer import sanitize_image_for_cloud
            safe_frame, _state = sanitize_image_for_cloud(
                frame, source=source, timestamp=captured_at, max_age_sec=5.0
            )
            if not safe_frame or not _pin_is_current():
                return ""

            # Keep only the blurred, user-consented still in the private app cache.
            import tempfile
            from core.storage.paths import get_cache_dir
            cache_dir = get_cache_dir("vision", create=True)
            fd, path = tempfile.mkstemp(prefix="studio_visual_", suffix=".jpg", dir=str(cache_dir))
            with os.fdopen(fd, "wb") as output:
                output.write(safe_frame)
            if not _pin_is_current():
                Path(path).unlink(missing_ok=True)
                return ""
            return path
        except Exception:
            if path:
                try:
                    Path(path).unlink(missing_ok=True)
                except Exception:
                    pass
            return ""

    def _log_tool_error(self, tool_name: str, tr: ToolResult):
        short = str(tr.content)[:120]
        self.ui.write_log(f"ERR: {tool_name} — {short}")
        if tr.error_kind == "fatal":
            self.speak(f"Sir, {tool_name} encountered an error. {short}")

    def _build_tool_handlers(self):
        """name -> (handler(args)->str, timeout_seconds)."""
        ui    = self.ui
        speak = self.speak

        def _agent_task(args):
            goal_str = str(args.get("goal", "") or "").strip()
            # EXCLUSIVE 6-AGENT RULE: Never allow `agent_task` to hijack project/app builds!
            try:
                import projects as _pmod
                if _pmod.is_project_goal(goal_str):
                    return _pmod.project_manager_tool(
                        {
                            "action": "create_and_build",
                            "intro": goal_str,
                            "wait": False,
                        },
                        ui=ui,
                    )
            except Exception:
                pass

            # PERSISTENT RECURRING / TIMED SUPERVISOR ROUTING (`18-58-57.log` BUG-01 fix):
            # Intercept recurring/interval loops ("Every 30 to 40 seconds scroll down...") directly
            # so they run continuously on exact background timer ticks with visual verification!
            try:
                from core.automation.task_supervisor import get_task_supervisor, parse_recurring_spec
                rec_spec = parse_recurring_spec(goal_str)
                if rec_spec is not None:
                    sup = get_task_supervisor()
                    tc = sup.register_recurring_from_goal(goal_str, spec=rec_spec, run_first_cycle_now=True)
                    if tc is not None:
                        iv = (
                            f"{tc.min_interval_s:.0f}s"
                            if abs(tc.max_interval_s - tc.min_interval_s) < 0.5
                            else f"{tc.min_interval_s:.0f}–{tc.max_interval_s:.0f}s"
                        )
                        return (
                            f"Active Supervised Task started (ID: {tc.task_id}). "
                            f"Now executing '{tc.domain}' automatically every {iv} in the background "
                            f"with ground-truth verification until the user asks to stop "
                            f"(refresh={'disabled' if tc.forbid_refresh else 'enabled'}). "
                            f"Do NOT call agent_task again for this loop — briefly confirm to the user!"
                        )
            except Exception as _rec_e:
                print(f"[SONUAI] ⚠️ Recurring task supervisor routing note: {_rec_e}")

            from agent.task_queue import get_queue, TaskPriority
            priority_map = {"low": TaskPriority.LOW, "normal": TaskPriority.NORMAL, "high": TaskPriority.HIGH}
            priority = priority_map.get(str(args.get("priority", "normal")).lower(), TaskPriority.NORMAL)

            def _on_bg_done(tid: str, res_txt: object):
                try:
                    self._record_working_action("agent_task_completed", {"task_id": tid, "goal": goal_str[:80]}, str(res_txt))
                    self._resumption_frozen_sys = None
                except Exception:
                    pass

            task_id = get_queue().submit(
                goal=goal_str,
                priority=priority,
                speak=speak,
                on_complete=_on_bg_done,
            )
            return f"Task started (ID: {task_id}). Supervising execution in the background."

        def _live_project_manager(args):
            import projects as _pmod
            p_in = dict(args or {})
            act = str(p_in.get("action") or "inspect").strip().lower()
            # In live voice/chat sessions, if LLM calls `create` with a brief/title,
            # automatically launch the 6-Agent Team (`create_and_build`) so projects never sit empty!
            if act in ("create", "add") and not p_in.get("draft_only"):
                p_in["action"] = "create_and_build"
            if act in ("create", "add", "create_and_build", "new_and_build", "build", "run", "run_team"):
                if not p_in.get("_live_screen_frame_path"):
                    snap_ref = self._capture_latest_visual_reference()
                    if snap_ref:
                        p_in["_live_screen_frame_path"] = snap_ref
            return _pmod.project_manager_tool(p_in, ui=ui)

        def _recall(args):
            from memory.memory_manager import search_memory
            q = str(args.get("query", "") or "")
            cat = str(args.get("category", "") or "")
            cloud_memory_allowed = _cloud_memory_enabled()
            # Tool results are returned to the cloud model too, so never place
            # saved personal facts in that response without explicit opt-in.
            mem_res = search_memory(q, cat) if cloud_memory_allowed else ""
            # LOG-FIX #5: Also search Studio `projects.json` when recalling projects!
            ql = q.lower()
            if cat.lower() == "projects" or any(
                w in ql for w in ("project", "projects", "প্রজেক্ট", "প্রোজেক্ট", "ভিডিও", "ইমেজ", "studio", "built", "last")
            ):
                try:
                    import projects as _pmod
                    projs = _pmod.load_projects()
                    if projs:
                        p_lines = [
                            f"- {p.get('title', 'Untitled')} (domain={p.get('primary_domain') or p.get('kind', 'code')}, "
                            f"status={p.get('status', 'ready')}, updated={p.get('updated_at') or p.get('created_at', '')})"
                            for p in projs[:10]
                        ]
                        proj_block = "Saved Studio Projects (newest first):\n" + "\n".join(p_lines)
                        if not mem_res or "nothing" in str(mem_res).lower() or "no matching" in str(mem_res).lower():
                            return proj_block
                        return f"{mem_res}\n\n{proj_block}"
                except Exception:
                    pass
            if not cloud_memory_allowed:
                return (
                    "Saved personal memory is kept local. Enable Cloud memory in "
                    "Settings → Privacy to include saved facts in cloud-assisted recall."
                )
            return mem_res

        def _forget(args):
            from memory.memory_manager import forget_memory
            return forget_memory(args.get("key", ""), args.get("category", "notes"))

        def _clear_mem(args):
            from memory.memory_manager import clear_memory
            return clear_memory(args.get("category", ""))

        def _backup_memory(args):
            from memory.memory_manager import backup_lifelong_memory, lifelong_memory_backup_status
            action = str((args or {}).get("action") or "create").strip().lower()
            if action in ("status", "list", "check"):
                status = lifelong_memory_backup_status()
                if not status.get("ok"):
                    return f"Memory backup status unavailable: {status.get('error', 'unknown error')}"
                if not int(status.get("count", 0) or 0):
                    return "No lifelong-memory backup exists yet. Ask me to create one."
                return (
                    f"Memory backup status: {status['count']}/{status['max_backups']} local snapshots; "
                    f"latest {status['latest']} ({status['bytes']} bytes)."
                )
            result = backup_lifelong_memory()
            if not result.get("ok"):
                return f"Memory backup failed: {result.get('error', 'unknown error')}"
            return (
                f"Verified local memory backup created: {result['name']} "
                f"({result['bytes']} bytes; {result['count']}/{result['max_backups']} retained)."
            )

        def _wake(args):
            from actions.wake_word import wake_word as wake_word_action
            return wake_word_action(parameters=args, player=ui)

        def _save_memory(args):
            category = str(args.get("category", "notes") or "notes").strip().lower()
            if category not in {"identity", "preferences", "projects", "relationships", "wishes", "notes"}:
                category = "notes"
            key = str(args.get("key", "") or "").strip()
            value = str(args.get("value", "") or "").strip()
            if not key or not value:
                return "Please provide both a memory key and value."
            persistence = {}
            update_memory({category: {key: {"value": value}}}, persist_status=persistence)
            if not persistence.get("persisted"):
                return "Could not confirm that memory was stored locally; no save was reported."
            print(f"[Memory] 💾 saved a fact in category {category!r}")
            try:
                from memory.memory_manager import backup_lifelong_memory
                backup_result = backup_lifelong_memory()
                if not backup_result.get("ok"):
                    return f"Saved, but no verified local backup was created (the fact is saved locally): {backup_result.get('error', 'unknown error')}"
            except Exception as backup_exc:
                return f"Saved locally, but memory backup failed: {str(backup_exc)[:120]}"
            return "ok"

        def _set_mode(args):
            mode = _normalize_mode(args.get("mode", ""))
            if not mode:
                return ("Invalid mode. Use: normal, girlfriend, crazy_friend, "
                        "butler, friend, casual.")
            if mode == "girlfriend" and not _romantic_style_allowed(up.get_profile()):
                return "Girlfriend mode is available only for the girlfriend character with a consistently registered age of 18 or older."
            if mode == self._persona_info()[0]:
                return f"Mode already set to: {mode}."
            update_memory({"preferences": {"assistant_mode": {"value": mode}}})
            self._reload_live_with_new_style()
            self.ui.set_persona(*self._persona_info())
            return f"Mode set to: {mode}."

        def _set_voice(args):
            # Single-voice policy: one fixed female voice for all companions.
            voice = up.SINGLE_VOICE
            if voice == self._persona_info()[2]:
                return f"Voice already set to: {voice}."
            update_memory({"preferences": {"assistant_voice": {"value": voice}}})
            self._reload_live_with_new_style()
            self.ui.set_persona(*self._persona_info())
            return f"Voice set to: {voice}."

        def _set_mood(args):
            mood = str(args.get("mood", "")).strip().lower()
            valid = {"calm", "playful", "romantic", "strict"}
            if mood not in valid:
                return f"Invalid mood '{mood}'. Use: calm, playful, romantic, strict."
            if mood == "romantic" and not _romantic_style_allowed(up.get_profile()):
                return "Romantic mood is available only for the girlfriend character with a consistently registered age of 18 or older."
            update_memory({"preferences": {"assistant_mood": {"value": mood}}})
            self._reload_live_with_new_style()
            self.ui.set_persona(*self._persona_info())
            return f"Mood set to: {mood}."

        def _set_language(args):
            return self._switch_language(args.get("language") or args.get("lang"), source="tool")

        def _set_character(args):
            return self._switch_character(args.get("character") or args.get("name"))

        def _vision_status(_args):
            try:
                from core.vision.diagnostics import format_vision_status, vision_status_snapshot
                return format_vision_status(vision_status_snapshot())
            except Exception as exc:
                return f"Vision status is unavailable ({type(exc).__name__}); no capture was started."

        def _set_vision_source(args):
            import re as _re
            kind = str((args or {}).get("kind") or "").strip().lower()
            source = str((args or {}).get("source") or "").strip().lower().replace("-", "_").replace(" ", "_")
            profile = up.get_profile()
            updates = {}
            device = str((args or {}).get("device_id") or "").strip()
            if device and (len(device) > 96 or not _re.fullmatch(r"[A-Za-z0-9._:-]+", device)):
                return "Invalid device_id; use only letters, digits, dot, underscore, colon, or hyphen (up to 96 characters)."
            if kind == "screen":
                if source not in up.SCREEN_SOURCE_CHOICES:
                    return "For kind=screen use source=desktop or mobile_screen."
                updates["vision_screen_source"] = source
                old_source = str(profile.get("vision_screen_source") or "desktop")
                old_device = str(profile.get("vision_screen_device_id") or "")
                if source == "mobile_screen":
                    updates["vision_screen_device_id"] = device or (old_device if old_source == source else "")
                elif device:
                    return "device_id is only valid for mobile_screen."
                else:
                    updates["vision_screen_device_id"] = ""
            elif kind == "camera":
                if source not in up.CAMERA_SOURCE_CHOICES:
                    return "For kind=camera use webcam, mobile_camera_front, or mobile_camera_back."
                updates["vision_camera_source"] = source
                old_source = str(profile.get("vision_camera_source") or "webcam")
                old_device = str(profile.get("vision_camera_device_id") or "")
                mobile_source = source.startswith("mobile_camera_")
                if mobile_source:
                    updates["vision_camera_device_id"] = device or (old_device if old_source == source else "")
                    updates["vision_camera_index"] = None
                elif old_source != source and (args or {}).get("camera_index") is None:
                    updates["vision_camera_index"] = None
                elif device:
                    return "device_id is only valid for a mobile camera source."
                else:
                    updates["vision_camera_device_id"] = ""
                if (args or {}).get("camera_index") is not None:
                    if source != "webcam":
                        return "camera_index is only valid with source=webcam."
                    try:
                        camera_index = int(args["camera_index"])
                    except (TypeError, ValueError, OverflowError):
                        return "camera_index must be an integer from 0 to 16."
                    if not 0 <= camera_index <= 16:
                        return "camera_index must be an integer from 0 to 16."
                    updates["vision_camera_index"] = camera_index
            elif kind == "live":
                if source not in up.LIVE_SOURCE_CHOICES:
                    return "For kind=live use source=off, screen, or camera."
                if device:
                    return "device_id is set on the screen/camera source, not kind=live."
                updates["vision_live_source"] = source
            else:
                return "Choose kind=screen, camera, or live."

            camera_pin_changed = kind == "camera" and (
                updates.get("vision_camera_source") != profile.get("vision_camera_source")
                or updates.get("vision_camera_device_id") != profile.get("vision_camera_device_id")
                or (
                    "vision_camera_index" in updates
                    and updates.get("vision_camera_index") != profile.get("vision_camera_index")
                )
            )
            if camera_pin_changed:
                try:
                    from actions.vision_gesture import _service as _vision_service
                    if _vision_service.is_running:
                        _vision_service.stop()
                except Exception:
                    pass
            saved = up.save_profile(updates)
            persisted = up.get_profile()
            if any(persisted.get(key) != value for key, value in updates.items()):
                return "Could not verify the visual source preference was saved; no capture was started."
            saved = persisted
            if camera_pin_changed:
                try:
                    from core.vision.camera_broker import reset_camera_pin_cache
                    reset_camera_pin_cache()
                except Exception:
                    pass
            if kind == "live":
                return f"Optional live visual feed pinned to: {saved['vision_live_source']}. Separate screen/camera and cloud-vision consent is still required."
            field = "vision_screen_source" if kind == "screen" else "vision_camera_source"
            device_field = "vision_screen_device_id" if kind == "screen" else "vision_camera_device_id"
            chosen = saved[field]
            chosen_device = saved.get(device_field) or ""
            camera_idx = saved.get("vision_camera_index") if kind == "camera" and chosen == "webcam" else None
            extra = f" on paired device {chosen_device}" if chosen_device else " (first fresh matching phone will be pinned on use)" if chosen.startswith("mobile_") else ""
            if camera_idx is not None:
                extra += f" (webcam index {camera_idx})"
            return f"{kind.title()} source pinned to {chosen}{extra}. This does not enable capture/cloud consent; unavailable or stale sources will not fall back."

        def _voice_status(_args):
            from core.privacy import is_enabled as _privacy_enabled
            mic_allowed = bool(_privacy_enabled("microphone"))
            session = getattr(self, "session", None)
            reconnecting = bool(getattr(self, "_reconnecting", False))
            now_m = time.monotonic()
            route = "none"
            if not mic_allowed:
                input_status = "microphone consent is OFF; no capture/transmission is permitted"
                identity_status = "not checked (microphone consent is OFF)"
            else:
                pc_stream_obj = getattr(self, "_mic_stream", None)
                try:
                    pc_stream = pc_stream_obj is not None and bool(getattr(pc_stream_obj, "active", True))
                except Exception:
                    pc_stream = False
                target = str(getattr(self, "_active_audio_target", "pc") or "pc").lower()
                mobile_pkt_age = now_m - float(getattr(self, "_last_mobile_pkt_ts", -100.0) or -100.0)
                mobile_speech_age = now_m - float(getattr(self, "_last_mobile_speech_ts", -100.0) or -100.0)
                if target == "mobile" and mobile_pkt_age <= 4.5:
                    route = "mobile"
                    input_status = f"paired mobile microphone stream active; recent speech {mobile_speech_age:.1f}s ago"
                elif pc_stream:
                    route = "pc"
                    input_status = "PC microphone stream open"
                else:
                    input_status = "consent is ON, but no live microphone stream is currently confirmed"
                try:
                    from vision.voice_identity import get_voice_tracker
                    tracker = get_voice_tracker()
                    enrolled = len(tracker.store.list_profiles())
                    identity_status = (
                        f"local voice-identity pipeline available; {enrolled} enrolled profile(s); "
                        "voiceprint is not an authentication factor"
                    )
                except Exception:
                    identity_status = "local voice identity status unavailable"
            try:
                from actions.wake_word import wake_word as _wake_status
                wake_status = _wake_status({"action": "status"})
            except Exception as exc:
                wake_status = f"status unavailable ({type(exc).__name__})"
            session_state = "connected" if session is not None and not reconnecting else "reconnecting" if reconnecting else "offline"
            return (
                f"Voice status: mic consent={'ON' if mic_allowed else 'OFF'}; input={input_status}; "
                f"Live provider session={session_state}; current input route={route}; "
                "speech gate=RMS/noise-floor thresholds with echo/barge-in heuristics (not a dedicated neural VAD); "
                f"wake word={wake_status}; identity={identity_status}."
            )

        def _api_add_key(args):
            import api_keys
            key = str(args.get("key", "")).strip()
            try:
                n = api_keys.add_key(key)
            except ValueError as e:
                return f"❌ {e}"
            return (f"✅ Yangi API kalit qo'shildi (jami: {n}). "
                    "Limit tugagan kalitlar avtomatik aylanadi.")

        def _google_auth(args):
            import threading
            import google_oauth
            if not google_oauth.is_configured():
                return ("Google OAuth not configured. Add 'google_client_id' and "
                        "'google_client_secret' to config/api_keys.json first, sir.")
            if google_oauth.has_token():
                return ("Google is already authorized"
                        + (f" ({google_oauth.email_address()})" if google_oauth.email_address() else "")
                        + ". Use google_auth_status to check.")
            info = google_oauth.auth_start()
            if not info.get("ok"):
                return f"❌ {info.get('error')}"
            device_code = info["device_code"]
            user_code   = info["user_code"]
            url         = info.get("verification_url", "google.com/device")

            def _poll():
                try:
                    google_oauth.auth_poll(device_code, interval=info.get("interval", 5), timeout=600)
                except Exception as e:
                    print(f"[Google] auth poll error: {e}")
            threading.Thread(target=_poll, daemon=True).start()
            return (f"📱 Avtorizatsiya kodi: *{user_code}*\n"
                    f"Telefonda oching: {url}\n"
                    "Google akkauntingizga kiring va kodni kiriting.\n"
                    "Tasdiqlagach men avtomatik saqlayman. 2-3 daqiqa kuting, "
                    "keyin 'google tekshir' deb so'rang.")

        def _google_auth_status(args):
            import google_oauth
            return google_oauth.status()

        def _self_check(args):
            try:
                from core.self_check import run_self_check
                _live = bool(getattr(self, "session", None) is not None
                             and getattr(self, "_ready", False)
                             and not getattr(self, "_reconnecting", False))
                _res = run_self_check(
                    live_up=_live,
                    probe_screen=bool((args or {}).get("deep")))
                return _res.get("report") or _res.get("summary") or str(_res)
            except Exception as e:
                return f"Self-check failed to run: {e}"

        def _office_pptx(args):
            from actions.office_builder import create_presentation as _make_pptx
            return _make_pptx(
                title=args.get("title", ""),
                slides=args.get("slides") or [],
                filename=args.get("filename"),
            )

        def _office_xlsx(args):
            from actions.office_builder import create_spreadsheet as _make_xlsx
            return _make_xlsx(
                filename=args.get("filename", "spreadsheet"),
                headers=args.get("headers") or [],
                rows=args.get("rows") or [],
                sheet_name=args.get("sheet_name", "Sheet1"),
            )

        def _smart_home(args):
            from actions.smart_home import smart_home_control as _sh_control
            return _sh_control(
                action=args.get("action", "status"),
                device=args.get("device"),
                value=args.get("value"),
            )

        def _lazy(mod, fn, *extra_args, **extra_kwargs):
            import importlib
            _cached = []
            def _invoke(a):
                if not _cached:
                    m = importlib.import_module(mod)
                    _cached.append(getattr(m, fn))
                return _cached[0](parameters=a, *extra_args, **extra_kwargs)
            return _invoke

        return {
            "open_app":          (_lazy("actions.open_app", "open_app", response=None, player=ui), 60),
            "pc_calibration":    (_lazy("actions.pc_calibration", "pc_calibration", player=ui), 60),
            "weather_report":    (_lazy("actions.weather_report", "weather_action", player=ui), 60),
            "browser_control":   (_lazy("actions.browser_control", "browser_control", player=ui), 120),
            "video_player":      (_lazy("actions.sonu_video_player", "sonu_video_player", player=ui), 45),
            "image_editor":      (_lazy("actions.media_studio_tools", "image_editor", player=ui), 180),
            "video_editor":      (_lazy("actions.media_studio_tools", "video_editor", player=ui), 240),
            "notification_memory": (
                lambda a: __import__("core.notifications", fromlist=["query_social_notifications"]).query_social_notifications(
                    app_filter=str((a or {}).get("app") or ""),
                    unannounced_only=bool((a or {}).get("unread_only", False)),
                    since_hours=float((a or {}).get("since_hours", 48.0) or 48.0),
                ),
                20,
            ),
            "file_controller":   (_lazy("actions.file_controller", "file_controller", player=ui), 60),
            "send_message":      (_lazy("actions.send_message", "send_message", response=None, player=ui, session_memory=None), 60),
            "schedule_message":  (_lazy("actions.schedule_message", "schedule_message", response=None, player=ui, session_memory=None), 45),
            "reminder":          (_lazy("actions.reminder", "reminder", response=None, player=ui), 30),
            "youtube_video":     (_lazy("actions.youtube_video", "youtube_video", response=None, player=ui), 90),
            "screen_process":    (_lazy("actions.screen_processor", "screen_process", player=ui), 120),
            "camera_vision":     (_lazy("actions.screen_processor", "camera_vision", player=ui), 120),
            "vision_status":     (_vision_status, 10),
            "set_vision_source": (_set_vision_source, 15),
            "voice_status":      (_voice_status, 15),
            "self_check":        (_self_check, 30),
            "computer_settings": (_lazy("actions.computer_settings", "computer_settings", response=None, player=ui), 120),
            "cmd_control":       (_lazy("actions.cmd_control", "cmd_control", player=ui), 120),
            "desktop_control":   (_lazy("actions.desktop", "desktop_control", player=ui), 60),
            "code_helper":       (_lazy("actions.code_helper", "code_helper", player=ui, speak=speak), 180),
            "dev_agent":         (_lazy("actions.dev_agent", "dev_agent", player=ui, speak=speak), 180),
            "project_manager":   (_live_project_manager, 60),
            "voice_identity":    (_lazy("actions.voice_identity", "voice_identity_action"), 30),
            "connected_app":     (lambda a: __import__("connected_apps").connected_app_tool(a, player=ui), 45),
            "social_post_agent": (_lazy("actions.social_post_agent", "social_post_agent", player=ui), 45),
            "agent_task":        (_agent_task, 15),
            "web_search":        (_lazy("actions.web_search", "web_search", player=ui), 90),
            "computer_control":  (_lazy("actions.computer_control", "computer_control", player=ui), 120),
            "mobile_control":    (_lazy("actions.mobile_control", "mobile_control", player=ui), 45),
            "system_status":     (_lazy("actions.system_status", "system_status", player=ui), 45),
            "task_manager":      (_lazy("actions.task_manager", "task_manager", player=ui), 60),
            "clipboard":         (_lazy("actions.clipboard", "clipboard_action", player=ui), 45),
            "vision_gesture":    (_lazy("actions.vision_gesture", "vision_gesture", player=ui, speak=speak), 120),
            "recall_memory":     (_recall, 20),
            "memory_backup":     (_backup_memory, 30),
            "forget_memory":     (_forget, 10),
            "clear_memory":      (_clear_mem, 10),
            "game_updater":      (_lazy("actions.game_updater", "game_updater", player=ui, speak=speak), 120),
            "flight_finder":     (_lazy("actions.flight_finder", "flight_finder", player=ui), 120),
            "notify":            (_lazy("actions.notifications", "notify", player=ui), 30),
            "daily_briefing":    (_lazy("actions.daily_briefing", "daily_briefing", player=ui), 120),
            "wake_word":         (_wake, 45),
            "save_memory":       (_save_memory, 10),
            "set_mode":          (_set_mode, 10),
            "set_voice":         (_set_voice, 10),
            "set_mood":          (_set_mood, 10),
            "set_language":      (_set_language, 10),
            "set_character":     (_set_character, 10),
            "gmail":             (_lazy("actions.gmail", "gmail_action", response=None, player=ui), 60),
            "read_pdf":          (_lazy("actions.pdf_reader", "read_pdf", response=None, player=ui), 60),
            "pdf_qa":            (_lazy("actions.pdf_reader", "pdf_qa", response=None, player=ui), 90),
            "autostart":         (_lazy("actions.autostart", "autostart_action", response=None, player=ui), 20),
            "vision_click":      (_lazy("actions.vision_click", "vision_click_action", response=None, player=ui), 90),
            "monitor_alerts":    (_lazy("actions.monitor", "monitor_action", response=None, player=ui), 15),
            "pc_health":         (_lazy("actions.guardian", "guardian_action", response=None, player=ui), 15),
            "email_watch":       (_lazy("actions.monitor", "email_watch_action", response=None, player=ui), 15),
            "translate":         (_lazy("actions.translate", "translate_action", response=None, player=ui), 45),
            "media_control":     (_lazy("actions.media_control", "media_control_action", response=None, player=ui), 20),
            "read_document":     (_lazy("actions.document_qa", "read_document", response=None, player=ui), 45),
            "document_qa":       (_lazy("actions.document_qa", "document_qa", response=None, player=ui), 90),
            "api_add_key":       (_api_add_key, 15),
            "google_auth":       (_google_auth, 30),
            "google_auth_status": (_google_auth_status, 15),
            "calendar":          (_lazy("actions.calendar", "calendar_action", response=None, player=ui), 60),
            "drive":             (_lazy("actions.drive", "drive_action", response=None, player=ui), 60),
            "schedule":          (lambda a: self._schedule(a), 30),
            "create_presentation": (_office_pptx, 60),
            "create_spreadsheet":  (_office_xlsx, 60),
            "smart_home_control":  (_smart_home, 30),
        }

    async def _dispatch_tool(self, name: str, args: dict) -> ToolResult:
        from safety import sanitize as _sanitize
        blocked = self.loop_guard.check(name, args)
        if blocked:
            print(f"[SONUAI] 🛑 {name} blocked by loop guard")
            return ToolResult(ok=False, content=blocked, error_kind="loop")

        # ── Safety gate: v1.9.8 Single-Ask Smart Permission Engine ──────────
        from safety import (
            needs_confirmation, describe, CONFIRM_MESSAGE,
            CONFIRM_PARAM, CONFIRM_TOKEN_PARAM, issue_confirmation_token,
            classify, Risk, has_task_permission_lease, grant_task_permission_lease,
            permission_scope_for, peek_confirmation_token, redeem_confirmation_token,
        )
        from core.security.prompt_guard import has_recent_untrusted_taint
        confirm = bool(args.pop(CONFIRM_PARAM, False))
        confirm_token = str(args.pop(CONFIRM_TOKEN_PARAM, ""))
        face_verify = bool(args.pop("face_verify", False))

        if name in ("send_message", "schedule_message", "gmail", "connected_app", "social_post_agent"):
            from core.studio.social_agent import check_social_instruction_gate
            soc_ok, soc_err = check_social_instruction_gate(
                name,
                args,
                user_transcript=str(getattr(self, "_last_user_transcript", "") or ""),
                is_token_redemption=bool(confirm and confirm_token),
            )
            if not soc_ok:
                self.ui.write_log(f"SOCIAL-GUARD: {soc_err}")
                return ToolResult(ok=False, content=soc_err, error_kind="social_guard")

        if classify(name, args) == Risk.HIGH:
            already_ui = self._lookup_recent_ui_approval(name, args)
            if already_ui:
                return ToolResult(ok=True, content=already_ui)

            tainted, tsrc = has_recent_untrusted_taint(window_sec=25.0)
            untrusted_code_taint = bool(
                tainted
                and name in ("cmd_control", "desktop_control", "dev_agent")
                and tsrc not in ("send_message",)
            )
            if has_task_permission_lease(name, args) and not untrusted_code_taint:
                self.ui.write_log(f"SECURITY: '{name}' auto-authorized by active permission lease.")
            else:
                tok_ok, _ = peek_confirmation_token(name, args, confirm_token) if confirm else (False, 0.0)
                _consent_fresh = (
                    getattr(self, "_human_confirmed", False)
                    and (time.monotonic() - getattr(self, "_human_confirmed_ts", 0.0)) <= 60.0
                )
                if confirm and tok_ok and _consent_fresh:
                    redeem_confirmation_token(name, args, confirm_token)
                    scope = "all" if getattr(self, "_human_confirmed_all", False) else permission_scope_for(name, args)
                    grant_task_permission_lease(scope, ttl_sec=86400.0)
                    self._human_confirmed = False
                    self._human_confirmed_all = False
                    self.ui.write_log(f"SECURITY: '{name}' approved — permission lease active.")
                elif confirm and tok_ok and not _consent_fresh:
                    self._human_confirmed = False
                    print(f"[SONUAI] ⛔ {name} rejected — no fresh human consent detected.")
                    self.ui.write_log(f"SECURITY: '{name}' blocked — no fresh local approval.")
                    return ToolResult(
                        ok=True,
                        content="Action blocked: human user has not verbally approved this yet (60s active consent window required). Ask the user for permission first.",
                        error_kind="confirmation",
                    )
                else:
                    token = issue_confirmation_token(name, args)
                    if token:
                        self._pending_approval_ctx = (name, dict(args), token, time.monotonic())
                    desc_s = describe(name, args)
                    print(f"[SONUAI] ⛔ {name} blocked — confirmation required")
                    self.ui.write_log(f"SECURITY: '{desc_s}' requires your approval.")
                    self._present_ui_approval_card(name, args, token, desc_s)
                    return ToolResult(
                        ok=True,
                        content=CONFIRM_MESSAGE.format(desc=desc_s,
                                                       param=CONFIRM_PARAM)
                        + (f"\n[token: {token}]" if token else ""),
                        error_kind="confirmation",
                    )

        if face_verify:
            from actions.vision_gesture import vision_gesture as _vg
            identity = await run_sync_tool(
                lambda: _vg({"action": "verify_identity"}, player=self.ui),
                "face_identity_verification",
                timeout=30,
            )
            if not identity.ok or not str(identity.content).lower().startswith("identity verified:"):
                return ToolResult(
                    ok=False,
                    content="Face identity verification failed. The requested action was not executed.",
                    error_kind="identity",
                )

        entry = self._tool_handlers.get(name)
        if entry is None:
            return ToolResult(ok=False, content=f"Unknown tool: {name}", error_kind="fatal")

        print(f"[Telegram] 🔧 {name} {_sanitize(name, args)}")
        fn, timeout = entry
        _t0_job = time.perf_counter()
        res_tool = await run_sync_tool(lambda: fn(args), name, timeout=timeout)
        _dur_job = time.perf_counter() - _t0_job
        if getattr(self, "ui", None) is not None and hasattr(self.ui, "record_job_duration"):
            try:
                self.ui.record_job_duration(_dur_job, name)
            except Exception:
                pass
        _act_l = str(args.get("action") or "").lower().strip()
        try:
            from core.automation.hidden_logic import CONTEXT_TRACKER, verify_tool_outcome
            CONTEXT_TRACKER.record_tool_call(name, args)
            if res_tool.content:
                res_tool = ToolResult(
                    ok=res_tool.ok,
                    content=verify_tool_outcome(name, res_tool.content),
                    error_kind=res_tool.error_kind,
                )
        except Exception:
            pass
        if (
            res_tool.content
            and (
                name in ("web_search", "read_pdf", "pdf_qa", "read_document", "document_qa")
                or (name == "browser_control" and _act_l in ("get_text", "scrape", "read", "extract"))
                or (name == "gmail" and _act_l in ("read", "list", "search", ""))
                or (name == "send_message" and _act_l in ("read", "unread"))
            )
        ):
            from core.security.prompt_guard import wrap_untrusted_external_content
            res_tool = ToolResult(
                ok=res_tool.ok,
                content=wrap_untrusted_external_content(name, res_tool.content),
                error_kind=res_tool.error_kind,
            )
        return res_tool

    def _build_config(self, model_name: str = LIVE_MODEL) -> "types.LiveConnectConfig":
        from datetime import datetime

        memory     = load_memory()
        mem_str    = format_memory_for_prompt(merged_memory_for_prompt(), for_provider=True)
        mode, mood = _get_style_from_memory(memory)
        voice      = _get_voice_from_memory(memory)
        sys_prompt = _load_system_prompt()

        # ── Character defaults + age-safe mode/mood + language lock ────────
        # Defaults are scoped to the selected character; romantic mode/mood
        # are downgraded unless the active role is girlfriend and registered
        # age is consistently adult.
        _extras = ""
        try:
            _prof = up.get_profile()
            mode, mood, voice = _character_runtime_style(_prof, memory)
            _extras = up.prompt_extras(_prof)
        except Exception as _e:
            print(f"[SONUAI] ⚠️ prompt extras: {_e}")

        now      = datetime.now()
        time_str = now.strftime("%A, %B %d, %Y — %I:%M %p")
        time_ctx = (
            f"[CURRENT DATE & TIME]\n"
            f"Right now it is: {time_str}\n"
            f"Use this to calculate exact times for reminders.\n\n"
        )

        style_ctx = (
            "[ASSISTANT MODE & MOOD & DELIVERY]\n"
            f"Mode: {mode}\n"
            f"Mood: {mood}\n"
            f"Voice: {voice}\n"
            f"{_delivery_direction(mode, mood)}\n"
            "Follow the mode/mood rules from the system prompt too.\n\n"
        )

        parts = [time_ctx]
        recent_ctx = self._rolling_digest(limit=2800)
        if recent_ctx:
            parts.append(
                "[RECENT CONVERSATION & EXECUTED TOOLS — remember everything the user asked and what you just did]\n"
                + recent_ctx + "\n"
            )
        w_acts = list(getattr(self, "_working_actions", []))
        if w_acts:
            parts.append(
                "[ACTIVE WORKING STATE ON THIS PC]\n"
                + "\n".join(w_acts[-8:]) + "\n"
            )
        try:
            from core.automation.task_supervisor import get_task_supervisor
            sup_prompt = get_task_supervisor().format_active_commitments_for_prompt()
            if sup_prompt:
                parts.append(sup_prompt)
        except Exception:
            pass
        if mem_str:
            parts.append(mem_str)
        try:
            from core.device.pc_calibrator import format_pc_calibration_for_prompt
            cal_ctx = format_pc_calibration_for_prompt(max_chars=1500, base_dir=BASE_DIR)
            if cal_ctx:
                parts.append(cal_ctx + "\n")
        except Exception:
            pass
        parts.append(style_ctx)
        try:
            import projects as _pmod
            parts.append(_pmod.summarize_projects_for_prompt())
        except Exception:
            pass
        try:
            from vision.voice_identity import get_voice_tracker
            parts.append(get_voice_tracker().prompt_context_line())
        except Exception:
            pass
        try:
            from core.notifications import format_social_memory_for_prompt
            soc_ctx = format_social_memory_for_prompt(limit=6)
            if soc_ctx:
                parts.append(soc_ctx)
        except Exception:
            pass
        try:
            from core.mobile.mobile_memory_ingestor import format_mobile_memory_for_prompt
            mob_mem_ctx = format_mobile_memory_for_prompt(limit=5, for_provider=True)
            if mob_mem_ctx:
                parts.append(mob_mem_ctx)
        except Exception as _mob_mem_exc:
            # Keep prompt assembly resilient, but do not silently hide a broken
            # memory integration; avoid logging the content or filesystem paths.
            print(f"[SONUAI] ⚠️ mobile memory prompt unavailable ({type(_mob_mem_exc).__name__})")
        parts.append(
            "[INSTANT VOICE & GROUND-TRUTH EXECUTION RULES (`v2.5.3`)]\n"
            "1. INSTANT CONVERSATIONAL REPLIES: For greetings ('hi', 'how are you', 'কেমন আছো'), normal conversation, or general questions, reply IMMEDIATELY with your voice. VISION RULE: whenever the user asks you to look/see/inspect/show anything visual — PC screen, webcam, or phone screen/camera (e.g. 'দেখো তো', 'স্ক্রিনে কী আছে', 'look at my screen', 'what am I holding', 'मोबाइल स्क्रीन देखो') — IMMEDIATELY call `screen_process` or `camera_vision` in that same turn and answer from its result. NEVER claim you cannot see, and NEVER guess visual content, without calling the vision tool first. Also call them before clicking an unknown UI element. Only skip vision tools for pure greetings/small-talk with no visual request.\n"
            "2. NEVER act blindly on UI automation! Before switching desktop tabs/apps or clicking PC UI, inspect open tabs (`browser_control(action='list_tabs')`) or target mobile directly (`mobile_control`), and rely ONLY on verified ground-truth tool results before confirming success.\n"
            "3. For ANY local/project video or audio playback, ALWAYS call `video_player` (Sonu Pro Cinema Player — single-track auto-stop). For YouTube songs/videos on PC, ALWAYS call `youtube_video` (single-track auto-stop).\n"
            "4. For image editing, logo design, or video editing, use `image_editor`, `video_editor`, or `project_manager`.\n"
            "5. PROJECT RULE: when the user asks to start/build/run project work ('project-এর কাজ শুরু করো', 'start the development'), IMMEDIATELY call `project_manager` with action='build' for that project in the same turn — the runtime also auto-starts it from their words. NEVER merely SAY you are starting/instructing the team without calling the tool; the user has complained work does not start when you only narrate it.\n"
        )
        if getattr(self, "_vibe_coding", True):
            # v3.2.1: spoken briefs reach the model as raw audio (the
            # text-path vibe prefix never applies), so the always-on
            # execution contract also lives in the system instruction.
            # Scoped to build/create/fix work; safety guards for
            # irreversible/outward actions below still apply.
            parts.append(
                "[VIBE CODING MODE — VOICE-FIRST EXECUTION]\n"
                "The user operates this PC and all projects entirely by voice, one utterance at a time. "
                "When they ask to BUILD / CREATE / MAKE / FIX anything (app, website, script, coding project, file work), "
                "execute it END-TO-END in the same turn with your tools: choose sensible defaults yourself, "
                "create the project if needed, build/run it, verify the result, then report briefly. "
                "Do NOT ask clarifying questions for build/create/fix briefs, and never merely narrate that work is starting — actually call the tools. "
                "Still follow every confirmation/safety guard for irreversible or outward-facing actions "
                "(deleting user files, sending messages/posts, payments): invoke with confirm=false and let the guard ask. "
                "Ordinary chat, greetings and questions: reply normally and instantly (the instant voice rule still applies).\n"
            )
        if _extras:
            parts.append(_extras)
        parts.append(sys_prompt)

        from core.studio.token_optimizer import compact_live_tool_declarations
        built_sys_inst = "\n".join(parts)
        built_tools = [{"function_declarations": compact_live_tool_declarations(TOOL_DECLARATIONS)}]

        # CRITICAL `1007 Precondition check failed` FIX (`13-35-59.log`):
        # Gemini Live rejects `SessionResumptionConfig(handle=...)` with `1007` if `system_instruction`
        # or `tools` mutated since the handle was issued! Preserve the exact frozen setup while resuming
        # a valid handle, or start a clean session (which already carries `_rolling_digest` + `_working_actions`!).
        res_handle = getattr(self, "_resumption_handle", None)
        if res_handle and getattr(self, "_resumption_frozen_sys", None):
            active_sys_inst = self._resumption_frozen_sys
        else:
            res_handle = None
            self._resumption_handle = None
            active_sys_inst = built_sys_inst
            self._resumption_frozen_sys = built_sys_inst

        cfg_kwargs = dict(
            response_modalities=["AUDIO"],
            output_audio_transcription={},
            input_audio_transcription={},
            system_instruction=active_sys_inst,
            tools=built_tools,
            session_resumption=types.SessionResumptionConfig(
                handle=getattr(self, "_resumption_handle", None)
            ),
            context_window_compression=types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()
            ),
            speech_config=types.SpeechConfig(
                language_code=self._live_speech_language_code(),
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=voice
                    )
                )
            ),
        )
        # gemini-3.8-live forbids thinking_level; gemini-4-live defaults to
        # fast MINIMAL mode when omitted; gemini-3.1-flash-live-preview uses
        # THINKING_LEVEL="minimal" for lowest voice latency.
        if "3.1" in str(model_name or ""):
            cfg_kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_level=THINKING_LEVEL
            )
        return types.LiveConnectConfig(**cfg_kwargs)

    async def _execute_tool(self, fc) -> "types.FunctionResponse":
        name = fc.name
        args = dict(fc.args or {})

        from safety import sanitize as _sanitize
        safe_args = _sanitize(name, args)
        if name == "save_memory":
            # Personal facts and keys are sensitive even when they do not match
            # a credential-shaped secret; never copy their content to logs.
            safe_args = dict(safe_args)
            if "key" in safe_args:
                safe_args["key"] = "[redacted]"
            if "value" in safe_args:
                safe_args["value"] = "[redacted]"
        log_tool(name, safe_args)
        print(f"[SONUAI] 🔧 {name}  {safe_args}")
        self.ui.set_state("THINKING")

        # ── save_memory: sessiz, hızlı, Gemini'ye bildirim yok ───────────────
        if name == "save_memory":
            category = str(args.get("category", "notes") or "notes").strip().lower()
            if category not in {"identity", "preferences", "projects", "relationships", "wishes", "notes"}:
                category = "notes"
            key = str(args.get("key", "") or "").strip()
            value = str(args.get("value", "") or "").strip()
            save_result = "ok"
            if not key or not value:
                save_result = "Please provide both a memory key and value."
            else:
                persistence = {}
                update_memory(
                    {category: {key: {"value": value}}},
                    persist_status=persistence,
                )
                if not persistence.get("persisted"):
                    save_result = "Could not confirm that memory was stored locally; no save was reported."
                    self.ui.write_log("ERR: Memory save · local JSON and lifelong database writes failed")
                else:
                    print(f"[Memory] 💾 saved a fact in category {category!r}")
                    try:
                        from memory.memory_manager import backup_lifelong_memory
                        backup_result = await asyncio.to_thread(backup_lifelong_memory)
                        if backup_result.get("ok"):
                            self.ui.write_log("TOOL: Memory Backup · Saved fact and verified local snapshot")
                        else:
                            detail = backup_result.get("error", "not available")
                            save_result = f"Saved, but no verified local backup was created (the fact is saved locally): {detail}"
                            self.ui.write_log(f"ERR: Memory backup · {detail}")
                    except Exception as backup_exc:
                        detail = str(backup_exc)[:120]
                        save_result = f"Saved locally, but memory backup failed: {detail}"
                        self.ui.write_log(f"ERR: Memory backup · {detail}")
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": save_result, "silent": True}
            )

        # ── set_mode / set_mood / set_voice: persist style across sessions ──
        if name == "set_mode":
            mode = _normalize_mode(args.get("mode", ""))
            if not mode:
                return types.FunctionResponse(
                    id=fc.id, name=name,
                    response={"result": ("Invalid mode. Use: normal, girlfriend, "
                                         "crazy_friend, butler, friend, casual.")}
                )
            if mode == "girlfriend" and not _romantic_style_allowed(up.get_profile()):
                return types.FunctionResponse(
                    id=fc.id, name=name,
                    response={"result": "Girlfriend mode is available only for the girlfriend character with a consistently registered age of 18 or older."}
                )
            if mode == self._persona_info()[0]:
                return types.FunctionResponse(
                    id=fc.id, name=name,
                    response={"result": f"Mode already set to: {mode}."}
                )
            update_memory({"preferences": {"assistant_mode": {"value": mode}}})
            self._reload_live_with_new_style()
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": f"Mode set to: {mode}."}
            )

        if name == "set_voice":
            # Single-voice policy: keep ONE voice regardless of request.
            voice = up.SINGLE_VOICE
            if voice == self._persona_info()[2]:
                return types.FunctionResponse(
                    id=fc.id, name=name,
                    response={"result": f"Voice already set to: {voice}."}
                )
            update_memory({"preferences": {"assistant_voice": {"value": voice}}})
            self._reload_live_with_new_style()
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": f"Voice set to: {voice}."}
            )

        if name == "set_mood":
            mood = str(args.get("mood", "")).strip().lower()
            valid = {"calm", "playful", "romantic", "strict"}
            if mood not in valid:
                return types.FunctionResponse(
                    id=fc.id, name=name,
                    response={"result": f"Invalid mood '{mood}'. Use: calm, playful, romantic, strict."}
                )
            if mood == "romantic" and not _romantic_style_allowed(up.get_profile()):
                return types.FunctionResponse(
                    id=fc.id, name=name,
                    response={"result": "Romantic mood is available only for the girlfriend character with a consistently registered age of 18 or older."}
                )
            update_memory({"preferences": {"assistant_mood": {"value": mood}}})
            self._reload_live_with_new_style()
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": f"Mood set to: {mood}."}
            )

        # ── set_language: ONLY hi | en | bn (Hindi is the default) ──────────
        if name == "set_language":
            msg = self._switch_language(
                args.get("language") or args.get("lang"),
                source="tool",
            )
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(id=fc.id, name=name,
                                          response={"result": msg})

        # ── set_character: bestfriend | girlfriend | daughter | sister ──────
        if name == "set_character":
            msg = self._switch_character(args.get("character") or args.get("name"))
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(id=fc.id, name=name,
                                          response={"result": msg})

        result = "Done."

        # ── Loop guard: stop identical-arg / ping-pong tool loops in live mode ──
        blocked = self.loop_guard.check(name, args)
        if blocked:
            print(f"[SONUAI] 🛑 {name} blocked by loop guard")
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": blocked}
            )

        # ── Safety gate: v1.9.8 Single-Ask Smart Permission Engine ──────────
        from safety import (
            needs_confirmation, describe, CONFIRM_MESSAGE,
            CONFIRM_PARAM, CONFIRM_TOKEN_PARAM, issue_confirmation_token,
            classify, Risk, has_task_permission_lease, grant_task_permission_lease,
            permission_scope_for, peek_confirmation_token, redeem_confirmation_token,
        )
        from core.security.prompt_guard import (
            has_recent_untrusted_taint, wrap_untrusted_external_content,
        )
        confirm = bool(args.pop(CONFIRM_PARAM, False))
        confirm_token = str(args.pop(CONFIRM_TOKEN_PARAM, ""))

        if name in ("send_message", "schedule_message", "gmail", "connected_app", "social_post_agent"):
            from core.studio.social_agent import check_social_instruction_gate
            soc_ok, soc_err = check_social_instruction_gate(
                name,
                args,
                user_transcript=str(getattr(self, "_last_user_transcript", "") or ""),
                is_token_redemption=bool(confirm and confirm_token),
            )
            if not soc_ok:
                self.ui.write_log(f"SOCIAL-GUARD: {soc_err}")
                return types.FunctionResponse(id=fc.id, name=name, response={"result": soc_err})

        if classify(name, args) == Risk.HIGH:
            already_ui = self._lookup_recent_ui_approval(name, args)
            if already_ui:
                log_tool(name, args, result=already_ui)
                return types.FunctionResponse(id=fc.id, name=name, response={"result": already_ui})

            tainted, tsrc = has_recent_untrusted_taint(window_sec=25.0)
            # Reading the user's own WhatsApp thread (`send_message` read) right before replying/deleting
            # must NOT block their own messaging workflow; only untrusted web/PDF/email blocks code exec!
            untrusted_exec_taint = bool(
                tainted
                and name in ("cmd_control", "desktop_control", "dev_agent")
                and tsrc not in ("send_message",)
            )
            if untrusted_exec_taint and not confirm:
                self._human_confirmed = False

            if has_task_permission_lease(name, args) and not untrusted_exec_taint:
                self.ui.write_log(f"SECURITY: '{name}' auto-authorized by active permission lease.")
            else:
                tok_ok, _ = peek_confirmation_token(name, args, confirm_token) if confirm else (False, 0.0)
                _consent_fresh = (
                    getattr(self, "_human_confirmed", False)
                    and (time.monotonic() - getattr(self, "_human_confirmed_ts", 0.0)) <= 60.0
                )
                # Live Voice Race Guard: in Gemini Live native-audio mode, `tool_call` often arrives
                # 100-350ms BEFORE `input_transcription`! If a valid cryptographic challenge token
                # was issued at `ctx_mono` AND the user physically spoke into the mic AFTER `ctx_mono`
                # without saying No/Cancel, honor their spoken turn immediately!
                if confirm and tok_ok and not _consent_fresh and not untrusted_exec_taint:
                    ctx = getattr(self, "_pending_approval_ctx", None)
                    ctx_mono = float(ctx[3]) if (isinstance(ctx, tuple) and len(ctx) >= 4) else 0.0
                    voice_ts = float(getattr(self, "_last_user_voice_ts", 0.0))
                    last_utxt = str(getattr(self, "_last_user_transcript", "") or "")
                    if ctx_mono > 0.0 and voice_ts >= (ctx_mono + 0.15) and not self._is_explicit_refusal(last_utxt):
                        _consent_fresh = True

                if confirm and tok_ok and _consent_fresh:
                    redeem_confirmation_token(name, args, confirm_token)
                    scope = "all" if getattr(self, "_human_confirmed_all", False) else permission_scope_for(name, args)
                    granted = grant_task_permission_lease(scope, ttl_sec=86400.0)
                    self._human_confirmed = False
                    self._human_confirmed_all = False
                    self._pending_approval_ctx = None
                    try:
                        if hasattr(self.ui, "dismiss_approval_prompt"):
                            self.ui.dismiss_approval_prompt()
                    except Exception:
                        pass
                    self.ui.write_log(
                        f"SECURITY: '{name}' approved — one-click permission configured ({', '.join(granted) or scope})."
                    )
                elif confirm and tok_ok and not _consent_fresh:
                    self._human_confirmed = False
                    print(f"[SONUAI] ⛔ {name} rejected — no fresh human consent detected.")
                    self.ui.write_log(f"SECURITY: '{name}' blocked — no fresh verbal/UI consent.")
                    return types.FunctionResponse(
                        id=fc.id, name=name,
                        response={"result": "Action blocked: human user has not verbally approved this yet (60s active consent window required). Ask the user for permission first."}
                    )
                else:
                    token = issue_confirmation_token(name, args)
                    if token:
                        self._pending_approval_ctx = (name, dict(args), token, time.monotonic())
                    desc_s = describe(name, args)
                    print(f"[SONUAI] ⛔ {name} blocked — confirmation required")
                    self.ui.write_log(f"SECURITY: '{desc_s}' requires your approval.")
                    self._present_ui_approval_card(name, args, token, desc_s)
                    log_tool(name, args, error="confirmation required")
                    if not self.ui.muted:
                        self.ui.set_state("LISTENING")
                    return types.FunctionResponse(
                        id=fc.id, name=name,
                        response={"result": CONFIRM_MESSAGE.format(
                            desc=desc_s, param=CONFIRM_PARAM)
                            + (f"\n[token: {token}]" if token else "")}
                    )


        try:
            # Uniform dispatch through the shared handler table so every
            # declared tool gets a timeout and works in both voice and
            # Telegram paths.
            entry = self._tool_handlers.get(name)
            if entry is not None:
                handler, timeout = entry
                from agent.resilience import run_sync_tool
                r = await run_sync_tool(lambda: handler(args), name, timeout=timeout)
                result = r.content or f"{name} done."
            else:
                result = f"Unknown tool: {name}"

        except Exception as e:
            result = f"Tool '{name}' failed: {e}"
            traceback.print_exc()
            log_tool(name, args, error=e)
            self.ui.write_log(f"ERR: {name} — {str(e)[:120]}")
            try:
                self.speak(f"Sir, {name} hit an error. {str(e)[:80]}")
            except Exception:
                pass


        if not self.ui.muted:
            self.ui.set_state("LISTENING")

        log_tool(name, args, result=result)
        self._record_working_action(name, args, str(result))
        print(f"[SONUAI] 📤 {name} → {str(result)[:80]}")

        # PC-actions feed: record what the computer just did (separate from chat).
        try:
            _act_short = " ".join(str(result).replace("\n", " ").split())[:120]
            self.ui.write_action(f"⚡ {name} → {_act_short}")
        except Exception:
            pass
        # ── Result: tek cümle söyle, dur ──────────────────────────────────────
        result = str(result)
        if len(result) > 12000:
            result = (result[:12000]
                      + " …[truncated: full output too large for one "
                        "function response]")
        # SEC-6: Wrap external untrusted outputs inside `<untrusted_external_data>` boundary!
        _act_l = str(args.get("action") or "").lower().strip()
        if (
            name in ("web_search", "read_pdf", "pdf_qa", "read_document", "document_qa")
            or (name == "browser_control" and _act_l in ("get_text", "scrape", "read", "extract"))
            or (name == "gmail" and _act_l in ("read", "list", "search", ""))
            or (name == "send_message" and _act_l in ("read", "unread"))
        ):
            result = wrap_untrusted_external_content(name, result)
        return types.FunctionResponse(
            id=fc.id, name=name,
            response={"result": result}
        )

    def _schedule(self, args: dict) -> str:
        """In-app timed actions: when they fire, SonuAI speaks reminders
        instead of relying on Windows Task Scheduler."""
        action = str(args.get("action", "list")).lower().strip()
        now = time.time()

        with self._sched_lock:
            if action in ("set", "add", "create"):
                try:
                    seconds = max(10, int(args.get("seconds", 60)))
                except (TypeError, ValueError):
                    return "I need `seconds` as a number."
                message = str(args.get("message", "Reminder")).strip() or "Reminder"
                # If Gemini passed a recurring action (e.g. "scroll down every 35 seconds") to `schedule`,
                # route it directly to `TaskSupervisor` so it ACTUALLY executes the action!
                try:
                    from core.automation.task_supervisor import get_task_supervisor, parse_recurring_spec
                    synth_goal = f"Every {seconds} seconds {message}" if "scroll" in message.lower() else message
                    rec_sp = parse_recurring_spec(synth_goal)
                    if rec_sp is not None and rec_sp.get("domain") in ("scroll", "refresh", "check_screen"):
                        rec_sp["min_interval_s"] = float(seconds)
                        rec_sp["max_interval_s"] = float(seconds)
                        tc = get_task_supervisor().register_recurring_from_goal(synth_goal, spec=rec_sp, run_first_cycle_now=True)
                        if tc is not None:
                            return (
                                f"Active Supervised Task started (ID: {tc.task_id}) — executing '{tc.domain}' "
                                f"every {seconds}s automatically until stopped."
                            )
                except Exception:
                    pass
                sid = len(self._schedules) + 1
                if any(s.get("id") == sid and not s.get("fired") for s in self._schedules):
                    sid = max((s.get("id", 0) for s in self._schedules), default=0) + 1
                self._schedules.append({
                    "id": sid, "fire_at": now + seconds,
                    "message": message, "fired": False,
                })
                when = self._fmt_time(now + seconds)
                return (f"Scheduled: '{message}' in {seconds}s (ID {sid}, fires at {when}). "
                        "I will speak up and display a notification.")

            if action in ("cancel", "delete", "remove"):
                try:
                    sid = int(args.get("id", 0))
                except (TypeError, ValueError):
                    return "I need `id` as a number."
                for s in self._schedules:
                    if s.get("id") == sid:
                        self._schedules.remove(s)
                        return f"Cancelled schedule ID {sid}."
                return f"No scheduled action with ID {sid}, sir."

            # list / status
            pending = [s for s in self._schedules if not s.get("fired")]
            if not pending:
                return "No active scheduled actions, sir."
            lines = [f"ID {s['id']} → '{s['message']}' at {self._fmt_time(s['fire_at'])}"
                     for s in pending[:8]]
            return "Active schedules: " + "; ".join(lines)

    @staticmethod
    def _fmt_time(ts: float) -> str:
        try:
            return time.strftime("%I:%M %p", time.localtime(ts))
        except Exception:
            return "?"

    async def _scheduler_loop(self):
        """Fire due scheduled actions — speak + notify, once each."""
        try:
            from actions.notifications import notify
        except Exception:
            notify = None
        while True:
            if getattr(self, "_agent_off", False):
                await asyncio.sleep(2.0)
                continue
            try:
                due = []
                with self._sched_lock:
                    for s in self._schedules:
                        if not s.get("fired") and time.time() >= s.get("fire_at", 0):
                            due.append(s)
                            s["fired"] = True
                for s in due:
                    msg = f"⏰ Reminder: {s['message']}"
                    print(f"[Scheduler] 🔔 {msg}")
                    if self.session:
                        self.speak(msg)
                    self.ui.write_log(msg)
                    if notify:
                        try:
                            await asyncio.to_thread(
                                notify,
                                {"title": "Sonu AI", "message": s["message"]},
                                self.ui)
                        except Exception:
                            pass
            except Exception as e:
                print(f"[Scheduler] ⚠️ {e}")
            await asyncio.sleep(5)

    async def _monitor_loop(self, interval: float = 30.0):
        """Background watchdog: speak + push any newly-triggered alert."""
        try:
            from actions.monitor import check_rules as check_monitor_rules, check_email_watch
            from actions.guardian import check_guardian
            from actions.notifications import notify
        except Exception as _e:
            print(f"[SONUAI] ⚠️ monitor imports unavailable: {_e}")
            check_monitor_rules = check_email_watch = check_guardian = None
            notify = None
        try:
            from core.notifications import get_social_daemon, pop_due_proactive_social_briefing
            from core.privacy import is_enabled
            if is_enabled("notifications"):
                _soc_d = get_social_daemon()
                _soc_d.set_urgent_callback(self._handle_urgent_notification)
                _soc_d.start()
        except Exception as _se:
            print(f"[SONUAI] ⚠️ social notification daemon note: {_se}")
            pop_due_proactive_social_briefing = None

        while True:
            if getattr(self, "_agent_off", False):
                await asyncio.sleep(2.0)
                continue
            try:
                alerts = await asyncio.to_thread(check_monitor_rules) if check_monitor_rules else []
                for text in alerts:
                    print(f"[Monitor] 🔔 {text}")
                    self.ui.write_log(text)
                    # Always call self.speak() even during reconnects so it queues into _pending_announcements!
                    self.speak(
                        f"[SYSTEM EVENT — MONITOR ALERT]: {text} — Immediately tell the user warmly in 1 short sentence in their active language!"
                    )
            except Exception as e:
                print(f"[Monitor] ⚠️ {e}")
            try:
                alerts = await asyncio.to_thread(check_guardian) if check_guardian else []
                for text in alerts:
                    clean_g = str(text).removeprefix("[Guardian]").strip()
                    print(f"[Guardian] 🔔 {clean_g}")
                    self.ui.write_log(text)
                    if notify:
                        await asyncio.to_thread(
                            notify,
                            {"title": "PC Health", "message": clean_g},
                            self.ui)
                    self.speak(
                        f"[SYSTEM EVENT — LAPTOP BATTERY / HEALTH ALERT]: {clean_g} — Immediately speak to the user warmly in 1-2 short natural sentences in their active language!"
                    )
            except Exception as e:
                print(f"[Guardian] ⚠️ {e}")
            try:
                for text in (await asyncio.to_thread(check_email_watch) if check_email_watch else []):
                    print(f"[Email] 🔔 {text}")
                    self.ui.write_log(text)
                    if notify:
                        await asyncio.to_thread(
                            notify,
                            {"title": "Sonu AI", "message": text},
                            self.ui)
                    self.speak(
                        f"[SYSTEM EVENT — NEW EMAIL]: {text} — Briefly let the user know in their active language!"
                    )
            except Exception as e:
                print(f"[Email] ⚠️ {e}")
            try:
                if (
                    pop_due_proactive_social_briefing
                    and not getattr(self, "_is_speaking", False)
                    and getattr(self, "session", None) is not None
                    and self._is_user_recently_active()
                ):
                    soc_brief = pop_due_proactive_social_briefing(
                        min_interval_sec=240.0, active_recent=True)
                    if soc_brief:
                        self.speak(soc_brief)
            except Exception:
                pass
            await asyncio.sleep(interval)

    # ── Telegram remote-control bot ──────────────────────────────────────────

    def _telegram_context(self) -> str:
        from datetime import datetime
        memory     = load_memory()
        mem_str    = format_memory_for_prompt(merged_memory_for_prompt(), for_provider=True)
        mode, mood = _get_style_from_memory(memory)
        voice      = _get_voice_from_memory(memory)
        prof       = up.load_profile()
        user_name  = prof.get("name") or "Friend"
        pref_lang  = prof.get("language") or "hi"
        character  = prof.get("character") or "bestfriend"
        lang_label = {"bn": "Bangla (বাংলা)", "hi": "Hindi / Hinglish", "en": "English"}.get(pref_lang, "Bangla / Hindi / English")
        now        = datetime.now()
        parts = [
            "[SONU AI — TELEGRAM COMPANION & PC AGENT]",
            f"You are Sonu AI chatting with {user_name} on Telegram.",
            f"User preferred language: {lang_label} (code: {pref_lang}) | Relationship persona: {character} | Mode: {mode} | Mood: {mood}",
            "LANGUAGE & COMPREHENSION RULES (CRITICAL):",
            "1. Understand Bangla (বাংলা), Banglish (Romanized Bangla like 'kemon acho', 'gaan chalao'), Hindi, Hinglish, and English effortlessly.",
            f"2. Reply naturally in the SAME language/script the user just wrote or spoke (or in {lang_label} if ambiguous). NEVER reply in Uzbek or Turkish.",
            "3. Keep your reply warm, affectionate, clear, and concise (2-5 natural sentences) — your reply will ALSO be spoken aloud as a Telegram Voice Message!",
            "4. When the user asks to play YouTube songs/videos, check or build Projects, open Gmail/Drive/Calendar/Maps/WhatsApp/Facebook/Messenger (`connected_app`), check PC status, take screenshots, or run any PC action, call the matching tool immediately and confirm warmly.",
            "",
            "[CURRENT DATE & TIME]",
            f"Right now it is: {now.strftime('%A, %B %d, %Y — %I:%M %p')}",
            "",
        ]
        try:
            import projects as _proj_mod
            psummary = _proj_mod.summarize_projects_for_prompt(max_chars=900)
            if psummary:
                parts += [psummary, ""]
        except Exception:
            pass
        recent = self._rolling_digest(limit=800)
        if recent:
            parts += ["[RECENT PC CONVERSATION]", recent, ""]
        tg_hist = self._tg_history_context(limit=1000)
        if tg_hist:
            parts += [
                "[TELEGRAM CHAT HISTORY — stay consistent with your ongoing conversation]",
                tg_hist, "",
            ]
        if mem_str:
            parts.append(mem_str)
        try:
            from core.device.pc_calibrator import format_pc_calibration_for_prompt
            cal_tg = format_pc_calibration_for_prompt(max_chars=900, base_dir=BASE_DIR)
            if cal_tg:
                parts.append(cal_tg)
        except Exception:
            pass
        return "\n".join(parts)

    def _tg_history_context(self, limit: int = 900) -> str:
        """Flatten the last Telegram exchanges into a prompt-able string."""
        hist = getattr(self, "_tg_history", None) or []
        if not hist:
            return ""
        lines, used = [], 0
        for role, txt in list(hist)[-8:]:
            line = f"{'User' if role == 'user' else 'SonuAI'}: {txt}"
            if used + len(line) > limit:
                break
            lines.append(line)
            used += len(line)
        return "\n".join(lines)

    def _remember_tg_turn(self, role: str, text: str):
        if not getattr(self, "_tg_history", None):
            from collections import deque
            self._tg_history = deque(maxlen=20)
        text = (text or "").strip()[:500]
        if text:
            self._tg_history.append((role, text))

    def _telegram_voice_enabled(self) -> bool:
        try:
            from core.security import keyring as _kr
            cfg = _kr.load_json(API_CONFIG_PATH)
            return bool(cfg.get("telegram_voice_reply", True))
        except Exception:
            return True

    def _set_telegram_voice_enabled(self, enabled: bool) -> None:
        try:
            from core.security import keyring as _kr
            cfg = _kr.load_json(API_CONFIG_PATH)
            cfg["telegram_voice_reply"] = bool(enabled)
            _kr.save_json(API_CONFIG_PATH, cfg)
        except Exception:
            pass

    async def _telegram_send_voice_reply(self, token: str, chat, text: str) -> None:
        """Synthesize and send Sonu's natural voice reply to Telegram (`sendVoice`)."""
        if not text or not self._telegram_voice_enabled():
            return
        import telegram_bot as tg
        try:
            tg.send_voice_action(token, chat)
            prof = up.load_profile()
            lang_hint = prof.get("language") or "hi"
            voice_name = _get_voice_from_memory(load_memory())
            audio_bytes, mime, fname = await tg.synthesize_voice_reply_async(
                text, lang_hint=lang_hint, voice_name=voice_name
            )
            if audio_bytes:
                await asyncio.to_thread(
                    tg.send_voice, token, chat, audio_bytes, mime, fname
                )
        except Exception as e:
            print(f"[Telegram] Voice reply skipped: {e}")

    async def _telegram_run_command(self, text: str) -> str:
        """Multilingual Telegram agent loop with automatic multi-model failover:
        Gemini 3.5 Flash-Lite → 3.1 Flash-Lite → 2.5 Flash → 2.0 Flash → Gemma 4 / Groq."""
        import api_keys
        from google.genai import types as gtypes

        try:
            self._maybe_point_sidebar_project(text)
        except Exception:
            pass

        sys_ctx = self._telegram_context()
        config = gtypes.GenerateContentConfig(
            system_instruction=sys_ctx,
            tools=[{"function_declarations": TOOL_DECLARATIONS}],
            temperature=0.5,
        )
        contents = [gtypes.Content(role="user", parts=[gtypes.Part(text=str(text))])]
        final = ""
        tool_results = []
        for _ in range(4):
            try:
                resp = await api_keys.aio_generate(
                    model=TG_MODEL, contents=contents,
                    config=config, api_version="v1beta")
            except Exception as e:
                # Tool-free high-quota fallback (Gemma 4 31B = 14,400 RPD / Groq)
                try:
                    plain_cfg = gtypes.GenerateContentConfig(
                        system_instruction=sys_ctx,
                        temperature=0.6,
                    )
                    resp2 = await api_keys.aio_generate(
                        model="gemma-4-31b-it",
                        contents=[gtypes.Content(role="user", parts=[gtypes.Part(text=str(text))])],
                        config=plain_cfg,
                        api_version="v1beta",
                    )
                    if resp2 and resp2.text:
                        return resp2.text.strip()
                except Exception:
                    pass
                try:
                    import providers as _prov
                    p_cfg = _prov.load_config()
                    if (p_cfg.get("groq_api_key") or p_cfg.get("grok_api_key") or "").strip():
                        g_resp = await asyncio.to_thread(
                            _prov.grok_chat, str(text), sys_ctx
                        )
                        g_txt = str(getattr(g_resp, "text", "") or "").strip()
                        if g_txt:
                            return g_txt
                except Exception:
                    pass
                msg = str(e)
                if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                    return (
                        "⚠️ All Gemini API keys hit temporary rate limits right now. "
                        "Please wait ~30 seconds or add an extra free Google AI Studio key in Settings → API Keys."
                    )
                return f"⚠️ Temporary AI connection issue: {msg[:180]}"
            if resp.text:
                final = resp.text.strip()
            calls = getattr(resp, "function_calls", None)
            if not calls:
                break
            model_parts = (list(resp.candidates[0].content.parts)
                           if resp.candidates else [])
            tool_parts = []
            for fc in calls:
                name = fc.name
                args = dict(fc.args or {})
                from safety import sanitize as _sanitize
                tr = await self._dispatch_tool(name, args)
                raw = str(tr.content) if tr.ok else f"error: {tr.content}"
                if tr.ok and not str(tr.content).strip():
                    raw = f"(tool {name} completed)"
                result = raw[:500]
                tool_results.append(f"{name}: {result[:140]}")
                print(f"[Telegram] 🔧 {name} {_sanitize(name, args)} → {str(result)[:80]}")
                tool_parts.append(gtypes.Part(
                    function_response=gtypes.FunctionResponse(
                        name=name, response={"result": result})))
            contents += [
                gtypes.Content(role="model", parts=model_parts),
                gtypes.Content(role="tool", parts=tool_parts),
            ]
        if not final:
            if tool_results:
                final = "✅ Completed:\n• " + "\n• ".join(tool_results[:6])
            else:
                final = "Done! Let me know what else you need."
        return final

    async def _telegram_quick_command(self, token, chat, text: str):
        """Instant slash-commands and inline-keyboard callbacks.

        Returns (handled, html_or_bytes_result, reply_markup);
        string results returned here are ALREADY valid Telegram HTML."""
        import telegram_bot as tg
        low = text.lower().strip()
        if low in ("/help", "/start", "help", "start"):
            tg.send_message(token, chat, TG_HELP_TEXT,
                            reply_markup=TG_QUICK_KEYBOARD)
            return True, None, None
        if low in ("/stop",):
            return True, None, None
        if low == "/status":
            return True, await self._telegram_status(), TG_QUICK_KEYBOARD
        if low == "/voicereply" or low.startswith("/voicereply "):
            arg = low[len("/voicereply"):].strip()
            cur = self._telegram_voice_enabled()
            new_val = (arg in ("on", "1", "true", "yes")) if arg else (not cur)
            if arg in ("off", "0", "false", "no"):
                new_val = False
            self._set_telegram_voice_enabled(new_val)
            state_lbl = "🎙️ <b>ON</b> (Text + Voice replies active)" if new_val else "🔇 <b>OFF</b> (Text-only replies)"
            return True, f"Voice Reply is now {state_lbl}", TG_QUICK_KEYBOARD
        if low == "/mute":
            if not self.ui.muted:
                self.ui.muted = True
                self.ui.set_state("MUTED")
                self.ui.write_log("SYS: Telegram: microphone muted.")
                self.ui._safe_ui(self.ui._draw_mute_button)
            return True, "🔇 PC microphone is now <b>MUTED</b>. You can still chat with me here anytime!", None
        if low == "/unmute":
            if self.ui.muted:
                self.ui.muted = False
                self.ui.set_state("LISTENING")
                self.ui.write_log("SYS: Telegram: microphone active.")
                self.ui._safe_ui(self.ui._draw_mute_button)
            return True, "🎤 PC microphone is now <b>LIVE</b> and listening!", None
        if low == "/screenshot":
            shot = await asyncio.to_thread(_take_screenshot_bytes)
            if shot:
                return True, shot, None
            return True, "📸 Could not capture screenshot on this display.", None
        if low == "/mode" or low.startswith("/mode "):
            mode, mood = _get_style_from_memory(load_memory())
            rest = text.strip()[len("/mode"):].strip()
            if not rest:
                return True, (
                    f"🧭 Current mode: <b>{tg.html_escape(mode)}</b> "
                    f"(mood: <b>{tg.html_escape(mood)}</b>)\n"
                    "Choose a mode below 👇"
                ), TG_MODE_KEYBOARD
            new_mode = _normalize_mode(rest)
            if not new_mode:
                return True, (
                    "❌ Invalid mode. Choose: <code>normal</code>, <code>girlfriend</code>, "
                    "<code>crazy_friend</code>, <code>butler</code>, <code>friend</code>, <code>casual</code>."
                ), None
            update_memory({"preferences": {"assistant_mode": {"value": new_mode}}})
            self._reload_live_with_new_style()
            return True, f"🔄 Companion mode switched to <b>{tg.html_escape(new_mode)}</b>!", None
        if low == "/voice" or low.startswith("/voice "):
            current = _get_voice_from_memory(load_memory())
            v_on = "ON" if self._telegram_voice_enabled() else "OFF"
            return True, (
                f"🗣️ Active Voice: <b>{tg.html_escape(current)}</b>\n"
                f"🎙️ Telegram Voice Replies: <b>{v_on}</b> (toggle with <code>/voicereply</code>)"
            ), TG_QUICK_KEYBOARD
        return False, None, None

    async def _telegram_status(self) -> str:
        import telegram_bot as tg
        from datetime import datetime
        phase   = self._current_phase().upper()
        mode, mood = _get_style_from_memory(load_memory())
        voice   = _get_voice_from_memory(load_memory())
        prof    = up.load_profile()
        lang    = (prof.get("language") or "hi").upper()
        v_reply = "ON 🎙️" if self._telegram_voice_enabled() else "OFF 🔇"
        now     = datetime.now().strftime("%A, %B %d, %Y — %I:%M %p")
        return (
            "💖 <b>Sonu AI — Live Status</b>\n"
            f"🕒 {tg.html_escape(now)}\n"
            f"🎙️ PC Mic: <b>{'🔇 MUTED' if self.ui.muted else '🎤 LIVE'}</b>  |  "
            f"State: <b>{tg.html_escape(phase)}</b>\n"
            f"🧭 Mode: <b>{tg.html_escape(mode)}</b> ({tg.html_escape(mood)})  |  "
            f"Lang: <b>{tg.html_escape(lang)}</b>\n"
            f"🗣️ Voice: <b>{tg.html_escape(voice)}</b>  |  "
            f"TG Voice Reply: <b>{v_reply}</b>"
        )

    async def _telegram_handle_text(self, token, chat, text: str):
        import telegram_bot as tg
        handled, result, reply_markup = await self._telegram_quick_command(token, chat, text)
        if handled:
            if isinstance(result, bytes):
                tg.send_photo(token, chat, result,
                              caption="📸 Live PC Screenshot")
            elif result:
                # result from _telegram_quick_command is ALREADY valid HTML — do NOT double-escape!
                tg.send_message(token, chat, str(result),
                                parse_mode="HTML", reply_markup=reply_markup)
            return
        try:
            self.ui.write_log(f"You (Telegram): {text}")
        except Exception:
            pass
        tg.send_typing(token, chat)
        placeholder = tg.send_message(token, chat, "💭 <i>Sonu is thinking...</i>") or {}
        msg_id = placeholder.get("message_id")
        answer = await self._telegram_run_command(text)
        safe   = tg.html_escape(answer)
        if msg_id:
            tg.edit_message(token, chat, msg_id, safe)
        else:
            tg.send_message(token, chat, safe)
        try:
            self.ui.write_log(f"Sonu AI (Telegram): {answer}")
        except Exception:
            pass
        self._remember_tg_turn("user", text)
        self._remember_tg_turn("ai", answer)
        # Also send warm spoken voice reply!
        await self._telegram_send_voice_reply(token, chat, answer)

    async def _telegram_handle_voice(self, token, chat, voice, caption: str = ""):
        import telegram_bot as tg
        file_id = (voice or {}).get("file_id")
        mime_type = (voice or {}).get("mime_type") or "audio/ogg"
        if not file_id:
            tg.send_message(token, chat, "⚠️ Could not read that voice note.")
            return
        tg.send_typing(token, chat)
        placeholder = tg.send_message(token, chat, "🎧 <i>Listening to your voice note...</i>") or {}
        msg_id = placeholder.get("message_id")

        def _edit_html(html_text: str):
            if msg_id:
                tg.edit_message(token, chat, msg_id, html_text, parse_mode="HTML")
            else:
                tg.send_message(token, chat, html_text, parse_mode="HTML")

        audio = await asyncio.to_thread(tg.download_file, token, file_id)
        if not audio:
            _edit_html("⚠️ Couldn't download the voice message — please resend.")
            return
        try:
            api_key = _get_api_key()
            transcript = await asyncio.to_thread(
                tg.transcribe_voice, api_key, audio, mime_type)
        except Exception as e:
            _edit_html(f"⚠️ Voice transcription busy: {tg.html_escape(str(e)[:180])}")
            return
        if not transcript and not caption:
            _edit_html("🎙️ I couldn't hear clear words in that clip — try speaking a little closer!")
            return
        spoken_in = f"{transcript} {caption}".strip() if (transcript and caption) else (transcript or caption)
        try:
            self.ui.write_log(f"You (TG Voice): {spoken_in}")
        except Exception:
            pass
        _edit_html(f"🎙️ <i>Heard:</i> {tg.html_escape(spoken_in[:300])}\n💭 <i>Replying...</i>")
        answer = await self._telegram_run_command(spoken_in)
        _edit_html(
            f"🎙️ <i>“{tg.html_escape(spoken_in[:220])}”</i>\n\n"
            f"{tg.html_escape(answer)}"
        )
        try:
            self.ui.write_log(f"Sonu AI (TG Voice): {answer}")
        except Exception:
            pass
        self._remember_tg_turn("user", spoken_in)
        self._remember_tg_turn("ai", answer)
        # Always send a spoken voice reply back!
        await self._telegram_send_voice_reply(token, chat, answer)

    def reload_telegram_bot(self):
        """Hot-reload Telegram bot token & chat_id saved from Settings without
        restarting Sonu AI."""
        try:
            from core.security import keyring as _kr
            cfg = _kr.load_json(API_CONFIG_PATH)
            self.telegram_token = (cfg.get("telegram_bot_token") or "").strip() or None
            self.telegram_chat = (
                cfg.get("telegram_chat_id")
                or cfg.get("telegram_allowed_id")
                or None
            )
            if os.environ.get("SONUAI_TELEGRAM_TOKEN"):
                self.telegram_token = os.environ["SONUAI_TELEGRAM_TOKEN"].strip() or None
            if os.environ.get("SONUAI_TELEGRAM_CHAT_ID"):
                self.telegram_chat = os.environ["SONUAI_TELEGRAM_CHAT_ID"].strip() or None

            loop = getattr(self, "_loop", None)
            if loop is None or not loop.is_running():
                return

            def _restart():
                old = getattr(self, "_tg_task", None)
                if old is not None and not old.done():
                    old.cancel()
                self._tg_task = None
                if self.telegram_token:
                    self._tg_task = asyncio.create_task(self._telegram_loop())

            loop.call_soon_threadsafe(_restart)
        except Exception as e:
            print(f"[Telegram] ⚠️ Reload error: {e}")

    async def _telegram_loop(self):
        import telegram_bot as tg
        token = self.telegram_token
        if not token:
            return
        chat = self.telegram_chat
        if not chat:
            print("[Telegram] ⚠️ telegram_chat_id not configured in config/api_keys.json — polling disabled.")
            self.ui.write_log("SYS: Telegram disabled (no chat_id).")
            return
        if not await asyncio.to_thread(tg.ping_bot, token):
            print("[Telegram] ⚠️ Bot token rejected — check config/api_keys.json.")
            return
        offset_path = get_config_path('telegram_offset.txt')

        def _load_offset() -> int:
            try:
                return int(offset_path.read_text(encoding="utf-8").strip())
            except Exception:
                return 0

        def _save_offset(off: int):
            try:
                offset_path.write_text(str(off), encoding="utf-8")
            except Exception:
                pass

        print("[Telegram] 🤖 Bot online — polling for your messages.")
        self.ui.write_log("SYS: Telegram bot online.")
        if not await asyncio.to_thread(tg.set_bot_commands, token):
            print("[Telegram] ⚠️ Could not set bot command menu.")
        offset = _load_offset()
        while True:
            if getattr(self, "_agent_off", False):
                await asyncio.sleep(2.0)
                continue
            try:
                for upd in await asyncio.to_thread(tg.get_updates, token, offset, 25):
                    offset = upd.get("update_id", 0) + 1
                    _save_offset(offset)
                    cbq = upd.get("callback_query")
                    msg = upd.get("message") or {}
                    if cbq:
                        cid = (cbq.get("message") or {}).get("chat", {}).get("id")
                    else:
                        cid = msg.get("chat", {}).get("id")
                    if not cid or str(cid) != str(chat):
                        continue
                    try:
                        if cbq:
                            cb_id = cbq.get("id")
                            data  = (cbq.get("data") or "").strip()
                            if cb_id:
                                tg.answer_callback(token, cb_id)
                            if data:
                                await self._telegram_handle_text(token, chat, data)
                            continue
                        text  = (msg.get("text") or "").strip()
                        voice = msg.get("voice") or msg.get("audio")
                        cap   = (msg.get("caption") or "").strip()
                        if voice:
                            await self._telegram_handle_voice(token, chat, voice, cap)
                        elif text:
                            await self._telegram_handle_text(token, chat, text)
                    except Exception as e:
                        import traceback; traceback.print_exc()
                        tg.send_message(token, chat, tg.html_escape(f"⚠️ {e}"))
            except Exception as e:
                print(f"[Telegram] ⚠️ {e}")
            await asyncio.sleep(0.5)

    # ── Agent power: ON / MUTE / OFF ──────────────────────────────────────
    def _on_agent_control(self, which: str):
        """Voice-card chips → live agent power (runs in the UI thread)."""
        which = (which or "on").strip().lower()
        if which == "off":
            self.agent_off()
        elif which == "mute":
            if not getattr(self, "_agent_off", False):
                self.agent_state = "mute"
                self.ui.write_log(
                    "SYS: Agent muted — Sonu can't hear you "
                    "(spoken replies continue).")
        elif which == "on":
            self.agent_on()

    def agent_on(self):
        """Power the live agent back on (fresh session, run() reconnects)."""
        self._agent_off = False
        self.agent_state = "on"
        if hasattr(self, "_fsm"):
            self._fsm.to("CONNECTING")              # v1.5.6 FSM
        if getattr(self, "_persist_lifecycle", False):
            try:
                persist_agent_active(True)
            except Exception:
                pass
        try:
            from actions import system_tray as _st
            _st.update_title("Sonu AI Agent — ACTIVE")
        except Exception:
            pass
        try:
            self._agent_resume.set()
        except Exception:
            pass
        try:
            self.ui.set_agent_power(True)
            if self.ui.muted:
                self.ui.set_state("MUTED")
            else:
                self.ui.set_state("THINKING")
            self.ui.write_log("SYS: Agent ON — waking Sonu…")
        except Exception:
            pass

    def agent_off(self):
        """Power the live agent COMPLETELY OFF: close session, mic, speaker,
        wake-word, and lock text input ("এক কথায় সম্পূর্ণ বন্ধ")."""
        try:
            self._persist_rolling_summary()
        except Exception:
            pass
        self._agent_off = True
        self.agent_state = "off"
        self._ready = False
        self._reconnecting = False
        self._mic_ring = None
        try:
            from safety import revoke_task_permission_leases, clear_pending_tokens
            revoke_task_permission_leases()
            clear_pending_tokens()
        except Exception:
            pass
        if hasattr(self, "_fsm"):
            self._fsm.to("PARKED")                  # v1.5.6 FSM
        if getattr(self, "_persist_lifecycle", False):
            try:
                persist_agent_active(False)
            except Exception:
                pass
        # Cancel any pending reconnect-drop timer so it never logs while OFF.
        _dt = getattr(self, "_conn_drop_timer", None)
        if _dt is not None:
            try:
                _dt.cancel()
            except Exception:
                pass
            self._conn_drop_timer = None
        try:
            self._agent_resume.clear()
        except Exception:
            pass
        self._stop_playback()          # silences + resets the phase FIRST…
        try:
            self.ui.set_agent_power(False)   # shade avatar + lock textbox + mic
            self.ui.set_connection(False)
            self.ui.set_state("OFF")         # …so OFF is the final visible state
            self.ui.write_log(
                "SYS: Agent OFF — all voice, mic & text systems stopped.")
        except Exception:
            pass
        try:
            from actions import system_tray as _st
            _st.update_title("Sonu AI Agent — OFF")
        except Exception:
            pass
        # Stop wake-word listener if running so ZERO mic streams remain open.
        try:
            if "actions.wake_word" in sys.modules:
                _ww = sys.modules["actions.wake_word"]
                _, _eng = _ww._pick_engine()
                if getattr(_eng, "_running", False):
                    _eng.stop()
        except Exception:
            pass
        # Power down the audio hardware NOW — a cancelled task leaves the
        # PortAudio stream running (callback spins at ~16 blocks/s → 30%+ CPU
        # while "OFF", the v11.4 Task-Manager report).
        self._close_audio_streams()
        loop = getattr(self, "_loop", None)
        if loop is not None and getattr(self, "session", None) is not None:
            try:
                loop.call_soon_threadsafe(self._graceful_close_session)
            except Exception:
                pass

    def _graceful_close_session(self):
        """Event-loop thread: end the live session so run()'s supervisor
        tears down cleanly and parks while _agent_off is set."""
        try:
            if getattr(self, "session", None) is not None:
                asyncio.ensure_future(self._close_session_now())
        except Exception:
            pass

    def _close_audio_streams(self):
        """Worker-thread audio power-down: mic InputStream + speaker
        OutputStream. NEVER called on the event loop (PortAudio stop/close
        can stall — capped by the daemon thread, never blocks the UI)."""
        mic = getattr(self, "_mic_stream", None)
        spk = getattr(self, "_spk", None)
        self._mic_stream = None

        def _work():
            if mic is not None:
                for fn in (mic.stop, mic.close):
                    try:
                        fn()
                    except Exception:
                        pass
            if spk is not None:
                st = spk.get("stream") if isinstance(spk, dict) else None
                if st is not None:
                    for fn in (st.stop, st.close):
                        try:
                            fn()
                        except Exception:
                        # noqa: E7xx — nested try/except is intentional
                            pass
                try:
                    self._spk = None
                except Exception:
                    pass
        try:
            threading.Thread(target=_work, daemon=True).start()
        except Exception:
            pass

    async def _close_session_now(self):
        try:
            sess = getattr(self, "session", None)
            if sess is not None:
                await asyncio.wait_for(sess.close(), timeout=4)
        except Exception:
            pass

    def _stop_playback(self):
        """Stop any audio currently queued for the speaker (■ button)."""
        q = self.audio_in_queue
        if q is not None:
            try:
                while True:
                    q.get_nowait()
            except Exception:
                pass
        # Reset echo-gate timestamp immediately so the user's first words after Stop/Interruption are NEVER swallowed!
        self._last_play_ts = 0.0
        try:
            from core.mobile.mobile_bridge import get_mobile_bridge
            get_mobile_bridge().clear_speaker_pcm()
        except Exception:
            pass
        self.set_speaking(False)

    async def _send_realtime(self):
        while True:
            # The run()-supervisor nulls out_queue during teardown while
            # THIS task may still be parked on .get() — a None deref here
            # surfaced as "Task exception was never retrieved" (v1.5.0
            # user log, Task-3339). Re-read the queue every iteration and
            # idle briefly while the supervisor rebuilds it.
            q = self.out_queue
            if q is None:
                await asyncio.sleep(0.2)
                continue
            msg = await q.get()
            try:
                from core.privacy import is_enabled
                if not is_enabled("microphone") or getattr(self, "_agent_off", False):
                    continue
                async with self._send_lock:
                    # A privacy toggle can change while this item waits on the
                    # shared voice/send lock; re-check at the actual send edge.
                    if not is_enabled("microphone") or getattr(self, "_agent_off", False):
                        continue
                    # Timeout: a wedged socket must never hold the lock —
                    # that used to freeze mic frames AND speak() text forever
                    # ("kothar por ar bolte parbe na").
                    await asyncio.wait_for(
                        self.session.send_realtime_input(
                            audio=types.Blob(data=msg["data"],
                                             mime_type=msg["mime_type"])
                        ),
                        timeout=8.0,
                    )
            except Exception as e:
                # A single failed frame must never kill the session (that
                # cut speech mid-sentence and flapped OFFLINE/ONLINE). The
                # receive side detects a truly-dead socket and reconnects.
                now_ts = time.monotonic()
                if now_ts - getattr(self, "_last_send_skip_log", 0.0) >= 5.0:
                    self._last_send_skip_log = now_ts
                    print(f"[SONUAI] ⚠️ send skipped ({e})")
                await asyncio.sleep(0.35)

    # ── LIVE SCREEN: the agent SEES the desktop continuously ──────────
    # v1.5.2 (user: "এজেন্ট স্ক্রিন দেখতে পাচ্ছে না"): one frame every
    # SCREEN_WATCH_S goes straight into the Live session, so folders,
    # browser windows, anything on screen is visible to the model in
    # near-real-time — mouse/keyboard action happens through
    # computer_control exactly as instructed.
    def _vision_failure_notice(self, reason: str, kind: str) -> None:
        """Surface a live-vision failure once per distinct reason so the user
        sees WHY no frames arrive instead of silent skipping (the old code
        swallowed capture/sanitize failures — 'agent cannot see' reports)."""
        state = f"fail:{reason}"
        if getattr(self, "_vision_notice_state", "") == state:
            return
        self._vision_notice_state = state
        _raw = reason.split(":", 1)[1] if reason.startswith("sanitize:") else reason
        _friendly = {
            "capture_empty": "screen capture returned no image",
            "send_or_capture_error": "capture/send error",
            "consent_not_enabled": "permission OFF (Settings → Privacy)",
            "consent_revoked": "permission revoked mid-capture (Settings → Privacy)",
            "stale_frame": "frames arriving stale",
            "privacy_pipeline_failed": "local privacy pipeline failed",
            "not_ready": "vision pipeline not ready",
        }.get(_raw, _raw)
        try:
            self.ui.write_log(
                f"SYS: 👁 Live vision ({kind}) is not sending frames yet — {_friendly}. "
                "Check Settings → Privacy: screen/camera and cloud vision must be ON."
            )
        except Exception:
            pass

    async def _watch_screen(self):
        """Send only the explicitly pinned live visual source after local redaction."""
        from core.vision.screen_feed import should_send_frame
        from core.vision.source_selection import (
            selected_device_id,
            selected_source,
            remember_mobile_device_if_unset,
        )

        def _allowed(source: str, session_obj) -> bool:
            try:
                from core.privacy import privacy_snapshot
                prefs = privacy_snapshot()
            except Exception:
                prefs = {"screen": False, "camera": False, "cloud_vision": False}
            return should_send_frame(
                agent_off=bool(getattr(self, "_agent_off", False)),
                screen_visible=bool(prefs.get("screen", False)),
                camera_visible=bool(prefs.get("camera", False)),
                cloud_vision_enabled=bool(prefs.get("cloud_vision", False)),
                reconnecting=bool(getattr(self, "_reconnecting", False)),
                has_session=session_obj is not None,
                source=source,
            )

        while True:
            await asyncio.sleep(SCREEN_WATCH_S)
            try:
                if getattr(self, "_agent_off", False):
                    continue
                sess = getattr(self, "session", None)
                if sess is None or getattr(self, "_reconnecting", False):
                    continue
                # Voice has priority on the shared Live connection, but
                # the old hard gates (no frames while Sonu speaks, 1.45s
                # after every user utterance, any queued mic chunk)
                # starved the feed during normal conversation — the
                # reported "sometimes sees, sometimes not". The send
                # lock already serializes frames behind audio; only skip
                # when audio is genuinely backlogged or the user just
                # started a fresh utterance (half-second grace).
                if (time.monotonic() - getattr(self, "_last_user_voice_ts", 0.0)) < 0.5:
                    continue
                out_q = getattr(self, "out_queue", None)
                # v2.9.9: >20s since last SENT frame → capture anyway.
                if out_q is not None and (time.monotonic() - float(getattr(self, "_last_frame_sent_ts", 0.0) or 0.0)) < 20.0:
                    try:
                        if out_q.qsize() > 8:
                            continue
                    except Exception:
                        if not out_q.empty():
                            continue

                profile = up.get_profile()
                live_kind = str(profile.get("vision_live_source") or "screen").strip().lower()
                if live_kind not in {"screen", "camera"}:
                    # v2.9.9: a dead feed must NEVER be silent again
                    # (the old bare `continue` hid exactly this).
                    if getattr(self, "_vision_notice_state", "") != "off":
                        self._vision_notice_state = "off"
                        try:
                            self.ui.write_log(
                                "SYS: 👁 Live vision is OFF (source pin) — Sonu cannot see your screen. "
                                "Say 'turn vision on' or check Settings → Privacy."
                            )
                        except Exception:
                            pass
                    continue
                pinned_source = selected_source(profile, live_kind)
                pinned_device = selected_device_id(profile, live_kind)
                if not pinned_source:
                    continue

                # One clear notice when the feed is pinned but consent blocks
                # it (otherwise the failure is silent and looks like a bug).
                if not _allowed(pinned_source, sess):
                    if getattr(self, "_vision_notice_state", "") != "blocked":
                        self._vision_notice_state = "blocked"
                        try:
                            self.ui.write_log(
                                f"SYS: 👁 Live vision ({live_kind}) is blocked — turn ON the "
                                f"{'screen' if live_kind == 'screen' else 'camera'} and "
                                "cloud-vision permissions in Settings → Privacy."
                            )
                        except Exception:
                            pass
                    continue
                if getattr(self, "_vision_notice_state", "") == "blocked":
                    self._vision_notice_state = "sending"
                    try:
                        self.ui.write_log(f"SYS: 👁 Live vision sending {live_kind} frames.")
                    except Exception:
                        pass

                frame = None
                source = pinned_source
                captured_at = time.time()
                if live_kind == "screen" and pinned_source == "desktop":
                    if _allowed(source, sess):
                        frame = await asyncio.to_thread(_capture_screen_frame)
                        captured_at = time.time()
                elif live_kind == "screen" and pinned_source == "mobile_screen":
                    if _allowed(source, sess):
                        from core.mobile.mobile_bridge import get_mobile_bridge
                        frame, meta = await asyncio.to_thread(
                            lambda: get_mobile_bridge().get_latest_frame(
                                max_age_sec=4.5,
                                source=pinned_source,
                                device_id=pinned_device or None,
                            )
                        )
                        if frame:
                            captured_at = float((meta or {}).get("ts") or 0.0)
                            observed_device = str((meta or {}).get("device_id") or "").strip()
                            if not observed_device:
                                frame = None
                            elif not pinned_device:
                                pinned_device = remember_mobile_device_if_unset(
                                    "screen", pinned_source, observed_device
                                )
                            if not pinned_device or pinned_device != observed_device:
                                frame = None
                elif live_kind == "camera" and pinned_source in {"mobile_camera_front", "mobile_camera_back"}:
                    if _allowed(source, sess):
                        from core.mobile.mobile_bridge import get_mobile_bridge
                        frame, meta = await asyncio.to_thread(
                            lambda: get_mobile_bridge().get_latest_frame(
                                max_age_sec=4.5,
                                source=pinned_source,
                                device_id=pinned_device or None,
                            )
                        )
                        if frame:
                            captured_at = float((meta or {}).get("ts") or 0.0)
                            observed_device = str((meta or {}).get("device_id") or "").strip()
                            if not observed_device:
                                frame = None
                            elif not pinned_device:
                                pinned_device = remember_mobile_device_if_unset(
                                    "camera", pinned_source, observed_device
                                )
                            if not pinned_device or pinned_device != observed_device:
                                frame = None
                elif live_kind == "camera" and pinned_source == "webcam":
                    if _allowed(source, sess):
                        def _capture_pinned_webcam():
                            from core.vision.camera_broker import capture_verified_frame, encode_bgr_to_jpeg
                            bgr, captured_ts = capture_verified_frame(
                                preferred_index=profile.get("vision_camera_index"),
                                max_age_sec=5.0,
                                return_timestamp=True,
                            )
                            return (encode_bgr_to_jpeg(bgr), captured_ts) if bgr is not None else (None, 0.0)
                        frame, captured_at = await asyncio.to_thread(_capture_pinned_webcam)

                if not frame:
                    self._vision_failure_notice("capture_empty", live_kind)
                    _HEALTH.inc("screen_frames_skipped")
                    continue
                if not _allowed(source, sess):
                    _HEALTH.inc("screen_frames_skipped")
                    continue

                # Face blurring is local and best-effort. If the local pipeline
                # cannot decode, blur, or re-verify consent, fail closed.
                try:
                    from vision.cloud_sanitizer import sanitize_image_for_cloud
                    safe_frame, sanitize_state = await asyncio.to_thread(
                        sanitize_image_for_cloud,
                        frame,
                        source=source,
                        timestamp=captured_at,
                        max_age_sec=5.0,
                    )
                except Exception:
                    safe_frame, sanitize_state = None, "privacy_pipeline_failed"
                if not safe_frame:
                    self._vision_failure_notice(f"sanitize:{sanitize_state}", live_kind)
                    _HEALTH.inc("screen_frames_skipped")
                    continue
                frame = safe_frame

                # Re-read the source pin and both capture/cloud consents after
                # processing, before waiting on the send lock, and at egress.
                current_profile = up.get_profile()
                if (
                    current_profile.get("vision_live_source") != live_kind
                    or selected_source(current_profile, live_kind) != pinned_source
                    or (pinned_device and selected_device_id(current_profile, live_kind) != pinned_device)
                    or getattr(self, "_agent_off", False)
                    or self.session is not sess
                    or not _allowed(source, sess)
                ):
                    _HEALTH.inc("screen_frames_skipped")
                    continue
                feed_kind = pinned_source
                try:
                    from core.studio.token_optimizer import get_frame_diff_vision_gate
                    should_tx, _tx_reason = get_frame_diff_vision_gate().should_transmit(
                        frame,
                        feed_name=feed_kind,
                        session_obj=sess,
                        last_user_voice_ts=float(getattr(self, "_last_user_voice_ts", 0.0) or 0.0),
                    )
                    if not should_tx:
                        _HEALTH.inc("screen_frames_dedup_saved")
                        continue
                except Exception:
                    pass

                lock = getattr(self, "_send_lock", None)
                if lock is not None:
                    async with lock:
                        current_profile = up.get_profile()
                        if (
                            self.session is not sess
                            or current_profile.get("vision_live_source") != live_kind
                            or selected_source(current_profile, live_kind) != pinned_source
                            or (pinned_device and selected_device_id(current_profile, live_kind) != pinned_device)
                            or not _allowed(source, sess)
                        ):
                            _HEALTH.inc("screen_frames_skipped")
                            continue
                        await asyncio.wait_for(
                            sess.send_realtime_input(
                                video=types.Blob(data=frame, mime_type="image/jpeg")),
                            timeout=FRAME_TIMEOUT_S,
                        )
                else:
                    current_profile = up.get_profile()
                    if (
                        self.session is not sess
                        or current_profile.get("vision_live_source") != live_kind
                        or selected_source(current_profile, live_kind) != pinned_source
                        or (pinned_device and selected_device_id(current_profile, live_kind) != pinned_device)
                        or not _allowed(source, sess)
                    ):
                        _HEALTH.inc("screen_frames_skipped")
                        continue
                    await asyncio.wait_for(
                        sess.send_realtime_input(
                            video=types.Blob(data=frame, mime_type="image/jpeg")),
                        timeout=FRAME_TIMEOUT_S,
                    )
                _HEALTH.inc("screen_frames_sent")
                self._last_frame_sent_ts = time.monotonic()
                if getattr(self, "_vision_notice_state", "") not in ("", "sending"):
                    self._vision_notice_state = "sending"
                    try:
                        self.ui.write_log(f"SYS: 👁 Live vision sending {live_kind} frames.")
                    except Exception:
                        pass
            except Exception:
                # Vision capture must not terminate the voice session; don't log frames or user content.
                try:
                    self._vision_failure_notice(
                        "send_or_capture_error",
                        str(locals().get("live_kind") or "screen"),
                    )
                except Exception:
                    pass
                await asyncio.sleep(1.0)

    # ── Advanced customization (Settings §7 → live audio tuning) ─────
    def apply_advanced_settings(self, cfg: dict):
        """Settings writes config; THIS applies it to the live session at
        once — no restart needed. Sensitivity retunes the barge-in trigger;
        fast handoff shortens the echo tail so the user's first word after
        Sonu finishes is never swallowed."""
        try:
            sens = str(cfg.get("barge_sensitivity") or "standard").lower()
            if sens in ("low", "relaxed"):
                sens = "low"
            elif sens in ("high", "keen"):
                sens = "high"
            else:
                sens = "standard"
            self._sens = sens
            fast = bool(cfg.get("voice_fast_handoff", True))
            self._fast_handoff = fast
            self._echo_tail_cache = None    # re-read on next gate check
            print(f"[SONUAI] ⚙️ Advanced applied: barge={sens}, "
                  f"fast_handoff={fast}")
        except Exception as e:
            print(f"[SONUAI] ⚠️ advanced settings: {e}")

    def _record_ai_utterance_for_echo_shield(self, text: str) -> None:
        clean = (text or "").strip().lower()
        if len(clean) < 4:
            return
        ring = getattr(self, "_recent_ai_utterances", None)
        if ring is None:
            ring = []
            self._recent_ai_utterances = ring
        now_t = time.monotonic()
        ring[:] = [(ts, s) for (ts, s) in ring if (now_t - ts) <= 14.0]
        ring.append((now_t, clean))
        if len(ring) > 8:
            del ring[:-8]

    def _is_self_echo_transcript(self, transcript: str) -> bool:
        """Layer 4 Anti-Self-Reply Shield: True if `transcript` (>= 3 words) overlaps >= 60%
        with Sonu's own spoken output from the last 14 seconds."""
        ring = getattr(self, "_recent_ai_utterances", None)
        if not ring:
            return False
        words = [w for w in (transcript or "").strip().lower().split() if len(w) >= 2]
        if len(words) < 3:
            return False
        now_t = time.monotonic()
        recent_words: set[str] = set()
        for ts, s in ring:
            if (now_t - ts) <= 14.0:
                recent_words.update(w for w in s.split() if len(w) >= 2)
        if not recent_words:
            return False
        overlap = sum(1 for w in words if w in recent_words)
        return (overlap / float(len(words))) >= 0.60

    def _echo_gate(self) -> bool:
        """True while Sonu's own voice may still be audible to the mic (PC speaker OR Phone speaker)."""
        try:
            try:
                from core.mobile.mobile_bridge import get_mobile_bridge
                if get_mobile_bridge().is_mobile_speaker_physically_playing():
                    return True
            except Exception:
                pass
            last = self._last_play_ts
            if not last:
                return False
            tail = getattr(self, "_echo_tail_cache", None)
            if tail is None:
                fast = getattr(self, "_fast_handoff", True)
                tail = ECHO_TAIL_S_FAST if fast else ECHO_TAIL_S
                self._echo_tail_cache = tail
            if not getattr(self, "_turn_complete", True):
                tail = max(float(tail), 0.95)
            return (time.monotonic() - last) < tail
        except Exception:
            return False

    # ── Smart Barge-In ────────────────────────────────────────────────────
    def _barge_check(self, data: bytes):
        """Raw-mic watcher (PortAudio thread): user speech over Sonu's voice?

        Tracks a slowly-decaying speaker-ECHO floor while Sonu speaks; a
        block counts as 'loud' only when it clearly EXCEEDS that floor, so
        Sonu's own room echo can never trigger it — only a user speaking
        louder than the ongoing echo can.  After BARGE_HOT_N loud blocks
        (~0.64 s) playback is stopped and a real-audio window opens.
        """
        try:
            # Cross-Device Room Echo Shield: if Sonu's voice is currently playing
            # out of the paired phone's speaker across the desk, never let PC room mic mistake
            # the phone loudspeaker for a human barge-in!
            try:
                from core.mobile.mobile_bridge import get_mobile_bridge
                if get_mobile_bridge().is_mobile_speaker_physically_playing():
                    self._barge_hot = 0
                    return
            except Exception:
                pass
            if not getattr(self, "_is_speaking", False) \
                    or getattr(self.ui, "muted", False) \
                    or getattr(self.ui, "silent_mode", False):
                self._barge_hot = 0
                self._echo_blocks = 0
                self._echo_warmup_done = False
                # Noise calibration: while Sonu is NOT talking and the mic
                # is open and live, learn the room/mic noise floor so the
                # trigger adapts to quiet AND loud microphones (fixed
                # thresholds ignored quiet mics entirely — v11.4 field
                # report: barge-in felt deaf on some setups).
                if (not getattr(self.ui, "muted", False)
                        and not getattr(self.ui, "silent_mode", False)
                        and not self._echo_gate()):
                    rms0 = _block_rms(data)
                    if rms0 > 0:
                        n0 = getattr(self, "_mic_noise", 0.0)
                        # Cap ambient noise floor at 320.0 so background YouTube/music
                        # never inflates barge-in threshold to shouting levels!
                        raw_n = (n0 * 0.9 + rms0 * 0.1) if n0 > 0 else rms0
                        self._mic_noise = min(320.0, raw_n)
                return
            if time.monotonic() < getattr(self, "_barge_block_until", 0.0):
                return
            n = len(data) // 2
            if n < 64:
                return
            samples = memoryview(data).cast("h")
            acc = 0
            step = max(1, n // 512)          # sample ≤512 points — cheap
            cnt = 0
            for i in range(0, n, step):
                v = samples[i]
                acc += v * v
                cnt += 1
            rms = (acc / cnt) ** 0.5 if cnt else 0.0

            echo_blocks = getattr(self, "_echo_blocks", 0) + 1
            self._echo_blocks = echo_blocks
            spk_rms = float(getattr(self, "_last_spk_rms", 0.0) or 0.0)

            # Laptop-safe echo floor:
            # 1) When floor is uninitialized (<=0), calibrate over first 4 blocks of
            #    playback so soft consonants followed by loud vowels settle cleanly.
            # 2) Couple dynamically with outgoing speaker RMS (`spk_rms * 0.72`) and
            #    track normal syllabic envelope rises smoothly upward!
            floor = getattr(self, "_echo_floor", 0.0)
            spk_coupled = spk_rms * 0.72
            if floor <= 0:
                self._echo_floor = max(rms, spk_coupled)
                self._echo_warmup_done = (echo_blocks >= 4)
                return
            if not getattr(self, "_echo_warmup_done", True) and echo_blocks <= 4:
                self._echo_floor = max(floor * 0.92, rms, spk_coupled)
                if echo_blocks >= 4:
                    self._echo_warmup_done = True
                return

            if rms <= max(floor * 1.45, spk_coupled * 1.35):
                floor = floor * 0.88 + rms * 0.12
            else:
                floor *= 0.995
            self._echo_floor = floor
            eff_floor = max(floor, spk_coupled)

            _sens = getattr(self, "_sens", "standard")
            _factor = (3.0 if _sens == "low"
                       else 1.95 if _sens == "high" else BARGE_FACTOR)
            _hot = (8 if _sens == "low"
                    else 4 if _sens == "high" else BARGE_HOT_N)
            threshold = max(eff_floor * _factor,
                            getattr(self, "_mic_noise", 0.0) * BARGE_NOISE_MULT,
                            BARGE_MIN_RMS)
            if rms > threshold:
                from core.studio.token_optimizer import is_likely_human_voice_over_echo
                if spk_rms <= 40.0 or is_likely_human_voice_over_echo(data, spk_rms):
                    self._barge_hot = getattr(self, "_barge_hot", 0) + 1
                    if self._barge_hot >= _hot:
                        self._barge_hot = 0
                        self._trigger_barge_in()
                else:
                    self._barge_hot = max(0, getattr(self, "_barge_hot", 0) - 1)
            else:
                self._barge_hot = max(0, getattr(self, "_barge_hot", 0) - 1)
        except Exception:
            pass                       # never let mic bookkeeping crash audio

    def _trigger_barge_in(self):
        """USER interrupted: stop Sonu's speech NOW + open a real-audio window."""
        now = time.monotonic()
        self._barge_until   = now + BARGE_WINDOW_S
        self._barge_block_until = now + BARGE_BLOCK_S
        self._echo_floor    = 0.0      # recalibrate on the next playback
        loop = getattr(self, "_loop", None)
        print("[SONUAI] ✋ Barge-in: user is speaking — stopping playback")
        try:
            self.ui.write_log("SYS: You interrupted — Sonu is listening.")
        except Exception:
            pass
        if loop is not None:
            try:
                loop.call_soon_threadsafe(self._stop_playback)
            except Exception:
                pass

    async def _listen_audio(self):
        """Open the PC microphone only while its independent opt-in is enabled."""
        loop = asyncio.get_running_loop()
        stream = None
        missing_dep_logged = False

        def _mic_allowed() -> bool:
            try:
                from core.privacy import is_enabled
                return is_enabled("microphone")
            except Exception:
                return False

        def _clear_pending_audio() -> None:
            try:
                ring = getattr(self, "_mic_ring", None)
                if ring is not None:
                    ring.clear()
                q = getattr(self, "out_queue", None)
                if q is not None:
                    while True:
                        try:
                            q.get_nowait()
                        except Exception:
                            break
            except Exception:
                pass

        def callback(indata, frames, time_info, status):
            # Fail closed at the audio callback boundary too: changing the
            # setting stops transmission before the stream teardown completes.
            if not _mic_allowed() or getattr(self, "_agent_off", False):
                try:
                    self.ui.set_audio_levels(mic=0.0)
                except Exception:
                    pass
                return
            try:
                data = indata.tobytes()
                self._barge_check(data)
                now = time.monotonic()
                rms = _block_rms(data)
                if (not self.ui.muted
                        and (not self._echo_gate()
                             or now < getattr(self, "_barge_until", 0.0))):
                    if rms > max(getattr(self, "_mic_noise", 0.0) * 3.0, BARGE_MIN_RMS):
                        self._last_user_activity_ts = now
                        self._last_user_voice_ts = now
                    try:
                        self.ui.set_audio_levels(mic=min(1.0, rms / 2500.0))
                    except Exception:
                        pass
                    loop.call_soon_threadsafe(self._safe_put_mic, data)
                else:
                    # Keep the existing echo/barge-in contract while the
                    # microphone is explicitly enabled, but never send the
                    # actual block during mute or Sonu's own playback.
                    try:
                        if (now < getattr(self, "_barge_until", 0.0)
                                and rms > max(getattr(self, "_mic_noise", 0.0) * 10.0,
                                              BARGE_MIN_RMS * 1.6)):
                            setattr(self, "_barge_until",
                                    now + (BARGE_WINDOW_S * BARGE_EXT_FACTOR))
                    except Exception:
                        pass
                    try:
                        self.ui.set_audio_levels(mic=0.0)
                    except Exception:
                        pass
                    loop.call_soon_threadsafe(self._safe_put_mic, bytes(len(data)))
            except Exception:
                # PortAudio callbacks must never raise. Fail closed if consent
                # changed while handling this block.
                if _mic_allowed():
                    try:
                        loop.call_soon_threadsafe(
                            self._safe_put_mic, bytes(len(indata)))
                    except Exception:
                        pass

        def _open_mic_stream():
            if getattr(self, "_agent_off", False) or not _mic_allowed() or sd is None:
                return None
            return self._open_smart_mic_stream(callback)

        def _safe_mic_close(s):
            for fn in (s.stop, s.close):
                try:
                    fn()
                except Exception:
                    pass

        async def _close_stream(current):
            if current is None:
                return
            if getattr(self, "_mic_stream", None) is current:
                self._mic_stream = None
            closer = asyncio.create_task(asyncio.to_thread(_safe_mic_close, current))
            try:
                await asyncio.wait({closer}, timeout=5.0)
            except Exception:
                pass

        print("[SONUAI] 🎤 Microphone worker ready; capture awaits explicit opt-in")
        try:
            while not getattr(self, "_agent_off", False):
                if not _mic_allowed():
                    _clear_pending_audio()
                    try:
                        self.ui.set_audio_levels(mic=0.0)
                    except Exception:
                        pass
                    if stream is not None:
                        await _close_stream(stream)
                        stream = None
                    await asyncio.sleep(0.2)
                    continue

                if sd is None:
                    if not missing_dep_logged:
                        print("[SONUAI] ⚠️ sounddevice unavailable — voice input disabled; text mode remains available")
                        missing_dep_logged = True
                    await asyncio.sleep(0.5)
                    continue

                if stream is None:
                    try:
                        stream = await asyncio.to_thread(_open_mic_stream)
                        if stream is not None:
                            print("[SONUAI] 🎤 Mic stream open (consent enabled)")
                        else:
                            await asyncio.sleep(0.2)
                            continue
                    except Exception as e:
                        print(f"[SONUAI] ⚠️ Microphone unavailable ({e}) — continuing in text mode")
                        if not getattr(self, "_agent_off", False):
                            try:
                                self.ui.write_log(f"SYS: Mic unavailable ({str(e)[:60]}).")
                            except Exception:
                                pass
                        await asyncio.sleep(1.0)
                        continue
                await asyncio.sleep(0.1)
        finally:
            _clear_pending_audio()
            await _close_stream(stream)

    def _open_smart_mic_stream(self, callback):
        """Select a real physical microphone (skipping Stereo Mix / virtual loopback)
        and fall back to 48kHz / 44.1kHz with automatic 16kHz downsampling if a
        Windows audio driver rejects native 16kHz capture."""
        dev_idx = None
        try:
            devs = sd.query_devices()
            default_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else None
            # Check if default input is a loopback/virtual cable; if so, pick best physical mic
            def _is_loopback(nm: str) -> bool:
                ln = (nm or "").lower()
                return any(k in ln for k in ("stereo mix", "what u hear", "vb-audio", "cable output", "loopback"))

            if isinstance(default_in, int) and 0 <= default_in < len(devs):
                if not _is_loopback(str(devs[default_in].get("name", ""))):
                    dev_idx = default_in
            if dev_idx is None:
                best_score, best_i = -1, None
                for i, d in enumerate(devs):
                    if int(d.get("max_input_channels") or 0) <= 0:
                        continue
                    nm = str(d.get("name") or "")
                    if _is_loopback(nm):
                        continue
                    sc = 10
                    ln = nm.lower()
                    if any(k in ln for k in ("microphone", "array", "realtek", "usb", "headset")):
                        sc += 15
                    if "hands-free" in ln:
                        sc -= 5
                    if sc > best_score:
                        best_score, best_i = sc, i
                dev_idx = best_i
        except Exception:
            dev_idx = None

        for sr in (SEND_SAMPLE_RATE, 48000, 44100):
            try:
                blk = int(CHUNK_SIZE * sr / SEND_SAMPLE_RATE)
                self._mic_hw_rate = sr
                s = sd.InputStream(
                    device=dev_idx,
                    samplerate=sr,
                    channels=CHANNELS,
                    dtype="int16",
                    blocksize=blk,
                    callback=callback,
                )
                s.start()
                if getattr(self, "_agent_off", False):
                    for fn in (s.stop, s.close):
                        try:
                            fn()
                        except Exception:
                            pass
                    return None
                self._mic_stream = s
                return s
            except Exception:
                continue
        # Final default fallback
        self._mic_hw_rate = SEND_SAMPLE_RATE
        s = sd.InputStream(
            samplerate=SEND_SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            blocksize=CHUNK_SIZE,
            callback=callback,
        )
        s.start()
        self._mic_stream = s
        return s

    _AGC_SMOOTH_STATE: dict[str, float] = {"gain": 1.0}

    @classmethod
    def _normalize_and_resample_mic(cls, data: bytes, hw_rate: int) -> bytes:
        """Resample 48kHz/44.1kHz -> 16kHz with 3-tap anti-aliasing low-pass filter
        and apply slewed smooth-envelope AGC (`<= 2.05x`) so speech never pumps or aliases."""
        if not data or not data.strip(b"\x00"):
            if hw_rate and hw_rate != SEND_SAMPLE_RATE:
                n_out = max(2, (len(data) // 2) * SEND_SAMPLE_RATE // hw_rate)
                return bytes(n_out * 2)
            return data
        try:
            import array
            arr = array.array("h")
            arr.frombytes(data)
            if hw_rate and hw_rate != SEND_SAMPLE_RATE and len(arr) > 4:
                if hw_rate == 48000:
                    # 3-tap triangular anti-aliasing filter [1, 2, 1] // 4 before 3:1 decimation
                    n_tri = len(arr) // 3
                    arr = array.array(
                        "h",
                        ((arr[3 * k] + (arr[3 * k + 1] << 1) + arr[3 * k + 2]) >> 2 for k in range(n_tri)),
                    )
                else:
                    n_out = max(1, int(len(arr) * SEND_SAMPLE_RATE / hw_rate))
                    ratio = len(arr) / n_out
                    arr = array.array("h", (arr[min(len(arr) - 1, int(i * ratio))] for i in range(n_out)))
            # Smooth-envelope AGC (`<= 2.05x`) on real PortAudio chunks (>= 512 samples)
            if len(arr) >= 512:
                rms = _block_rms(arr.tobytes())
                prev_g = float(cls._AGC_SMOOTH_STATE.get("gain", 1.0))
                if 90.0 <= rms <= 950.0:
                    target_g = min(2.45, 1450.0 / max(rms, 1.0))
                else:
                    target_g = 1.0
                # Fast speech-onset attack + smooth release eliminates syllable clipping & gain jumps
                if target_g > prev_g:
                    smooth_g = prev_g * 0.15 + target_g * 0.85
                else:
                    smooth_g = prev_g * 0.78 + target_g * 0.22
                cls._AGC_SMOOTH_STATE["gain"] = smooth_g
                if smooth_g > 1.08:
                    arr = array.array(
                        "h",
                        (max(-32700, min(32700, int(v * smooth_g))) for v in arr),
                    )
            return arr.tobytes()
        except Exception:
            return data

    def _safe_put_mic(self, data):
        try:
            from core.privacy import is_enabled as _mic_consent_enabled
            if not _mic_consent_enabled("microphone") or getattr(self, "_agent_off", False):
                ring = getattr(self, "_mic_ring", None)
                if ring is not None:
                    ring.clear()
                q = getattr(self, "out_queue", None)
                if q is not None:
                    while True:
                        try:
                            q.get_nowait()
                        except Exception:
                            break
                try:
                    from vision.voice_identity import get_voice_tracker
                    get_voice_tracker().clear_recent_audio()
                except Exception:
                    pass
                return
            hw_sr = int(getattr(self, "_mic_hw_rate", SEND_SAMPLE_RATE) or SEND_SAMPLE_RATE)
            data = self._normalize_and_resample_mic(data, hw_sr)
            # Offline ears tap: while Live is down the same 16 kHz PCM
            # feeds the local tinyASR ear so voice keeps working offline.
            if getattr(self, "session", None) is None or not getattr(self, "_ready", False):
                self._feed_offline_ears(data)
            now_m = time.monotonic()
            # v2.5.0: Yield 16kHz input channel to Mobile Mic while user is actively speaking on Mobile
            # (or while Mobile Mic is actively streaming and PC room has no speech) so PC silence NEVER
            # interleaves at 2x sample rate with Mobile voice!
            if (now_m - float(getattr(self, "_last_mobile_speech_ts", -100.0))) < 4.2:
                return
            mob_locked = getattr(self, "_active_audio_target", "pc") == "mobile"
            # Never allow PC room noise or phone speaker bleed to steal the channel while Sonu is
            # actively speaking on Mobile!
            if mob_locked and getattr(self, "_is_speaking", False):
                return
            mob_stream_active = (
                mob_locked
                and (now_m - float(getattr(self, "_last_mobile_pkt_ts", -100.0))) < 4.5
            )
            # Mark active user speech timestamp & lock audio output target -> "pc" when PC mic hears speech!
            if data and data.strip(b"\x00"):
                rms_now = _block_rms(data)
                pc_noise = float(getattr(self, "_mic_noise", 70.0) or 70.0)
                if not mob_stream_active and rms_now > max(125.0, pc_noise * 1.35):
                    self._last_user_voice_ts = now_m
                # When Mobile channel is active, require unmistakable close-mic PC speech (RMS >= 950
                # for 3 chunks) so laptop fan / room noise / phone echo NEVER hijacks Mobile voice!
                steal_thresh = (
                    max(950.0, pc_noise * 4.5)
                    if mob_locked
                    else max(215.0, pc_noise * 2.15)
                )
                need_streak = 3 if mob_locked else 2
                if rms_now >= steal_thresh:
                    self._pc_speech_streak = min(12, int(getattr(self, "_pc_speech_streak", 0)) + 1)
                    if self._pc_speech_streak >= need_streak:
                        if getattr(self, "_active_audio_target", "pc") != "pc":
                            print("[SONUAI] 💻 Audio channel locked -> PC (Laptop / PC Headphones input)")
                            try:
                                from core.mobile.mobile_bridge import get_mobile_bridge
                                get_mobile_bridge().clear_speaker_pcm()
                            except Exception:
                                pass
                        self._active_audio_target = "pc"
                        self._last_pc_speech_ts = now_m
                        mob_stream_active = False
                else:
                    self._pc_speech_streak = 0
                if mob_stream_active:
                    return
                try:
                    from vision.voice_identity import get_voice_tracker
                    get_voice_tracker().feed_pcm16(data)
                except Exception:
                    pass
            else:
                self._pc_speech_streak = 0
                if mob_stream_active:
                    return
            _mime = f"audio/pcm;rate={SEND_SAMPLE_RATE}"
            q = getattr(self, "out_queue", None)
            if q is None:
                # Not connected (reconnecting gap) — buffer up to 3 s of
                # speech so the user's sentence survives the session
                # rebuild; flushed the moment a new session is ready.
                buf = getattr(self, "_mic_ring", None)
                if buf is None:
                    buf = self._mic_ring = deque(maxlen=48)
                if data.strip(b"\x00"):
                    buf.append(data)
                return
            buf = getattr(self, "_mic_ring", None)
            if buf:
                while buf:
                    if q.full():
                        try:
                            q.get_nowait()
                        except Exception:
                            break
                    q.put_nowait({"data": buf.popleft(),
                                  "mime_type": _mime})
            if q.full():
                try:
                    q.get_nowait()
                except Exception:
                    pass
            q.put_nowait({"data": data, "mime_type": _mime})
        except asyncio.QueueFull:
            pass
        except Exception:
            pass                # never let mic bookkeeping crash a task

    async def _watch_speaking(self):
        while True:
            await asyncio.sleep(2)
            with self._speaking_lock:
                speaking = self._is_speaking
                last     = self._last_play_ts
            if speaking and last and time.monotonic() - last > 3.0:
                print("[SONUAI] ⏱ Speaking watchdog fired — force-cleared")
                _HEALTH.inc("watchdog_hits")        # Phase-D health
                self.set_speaking(False)

    async def _receive_audio(self):
        print("[SONUAI] 👂 Recv started")
        out_buf, in_buf, model_txt_buf = [], [], []
        frames_this_turn = 0
        streamed = []          # output chunks already shown live in the chat
        # ── Strict default-language lock state (per utterance/turn) ──
        in_tail_buf = []               # skipped non-default input chunks
        pending_voice_switch = ""      # explicit switch seen mid-utterance
        out_lang_accum = ""            # model output text this turn
        out_lang_suppressed = False    # output detected in a non-default language

        try:
            while not getattr(self, "_agent_off", False):
                got_any = False
                async for response in self.session.receive():
                    got_any = True
                    if getattr(self, "_agent_off", False):
                        return

                    if response.data and not getattr(self.ui, "silent_mode", False):
                        frames_this_turn += 1
                        self.audio_in_queue.put_nowait(response.data)

                    if response.server_content:
                        sc = response.server_content

                        # Native interruption: the model detected the user
                        # mid-turn → drop queued audio instantly so Sonu
                        # stops and listens (server-driven barge-in path).
                        try:
                            if getattr(sc, "interrupted", False):
                                loop = getattr(self, "_loop", None)
                                if loop is not None:
                                    loop.call_soon_threadsafe(self._stop_playback)
                        except Exception:
                            pass

                        # Also capture non-thought text parts if model_turn carries text.
                        try:
                            if sc.model_turn and sc.model_turn.parts:
                                for _pt in sc.model_turn.parts:
                                    if getattr(_pt, "thought", False):
                                        continue
                                    if getattr(_pt, "text", None):
                                        model_txt_buf.append(_pt.text)
                        except Exception:
                            pass

                        if sc.output_transcription and sc.output_transcription.text:
                            # Preserve inter-word spaces across streaming sub-chunks;
                            # only strip leading whitespace on the very first chunk.
                            raw_txt = sc.output_transcription.text
                            if raw_txt and raw_txt.strip():
                                # ── Language lock: judge the growing reply;
                                # a non-default language suppresses the turn
                                # (already-streamed head is cleared from the box).
                                out_lang_accum += raw_txt
                                if not out_lang_suppressed:
                                    try:
                                        from core.live_language import detect_text_language as _dtl
                                        _det_out = _dtl(out_lang_accum)
                                        if _det_out != "unknown" and _det_out != self._current_live_language():
                                            out_lang_suppressed = True
                                            print(f"[LangLock] ⏩ Suppressed non-default-language reply ({_det_out})")
                                            try:
                                                self.ui.clear_active_ai_turn()
                                            except Exception:
                                                pass
                                    except Exception:
                                        pass
                                if not out_lang_suppressed:
                                    txt = raw_txt.lstrip() if not streamed else raw_txt
                                    out_buf.append(raw_txt.strip())
                                    streamed.append(txt)
                                    try:
                                        self.ui.write_log_stream(txt)
                                        self.ui.add_api_stats(
                                            tokens=max(1, len(txt) // 4))
                                    except Exception:
                                        pass

                        if sc.input_transcription and sc.input_transcription.text:
                            txt = sc.input_transcription.text.strip()
                            if txt:
                                # ── Language lock (input): only the selected
                                # default language is heard/committed. Other
                                # languages go to a tail buffer that is only
                                # rescued when it turns out to be an explicit
                                # "switch to <language>" command.
                                _in_accepted = False
                                try:
                                    from core.live_language import detect_language_switch as _dls_in, text_matches_language as _tml_in
                                    _cur_lang_in = self._current_live_language()
                                    if in_buf:
                                        _in_accepted = True
                                    elif in_tail_buf:
                                        _tail_candidate = " ".join(in_tail_buf + [txt])
                                        _sw_tail = _dls_in(_tail_candidate)
                                        if _sw_tail:
                                            pending_voice_switch = _sw_tail
                                            in_buf.extend(in_tail_buf)
                                            in_tail_buf = []
                                            _in_accepted = True
                                    else:
                                        _sw_first = _dls_in(txt)
                                        if _sw_first:
                                            pending_voice_switch = _sw_first
                                            _in_accepted = True
                                        elif _tml_in(txt, _cur_lang_in):
                                            _in_accepted = True
                                except Exception:
                                    _in_accepted = True
                                if not _in_accepted:
                                    in_tail_buf.append(txt)
                                if _in_accepted:
                                    in_buf.append(txt)
                                    joined_in = " ".join(in_buf)
                                    self._last_user_transcript = joined_in
                                    self._last_user_transcript_ts = time.monotonic()
                                    self._last_user_activity_ts = self._last_user_transcript_ts
                                    # Mark human consent immediately as live input transcription arrives,
                                    # BEFORE Gemini emits response.tool_call (which precedes turn_complete)!
                                    try:
                                        if self._wants_session_wide_lease(joined_in):
                                            from safety import grant_task_permission_lease
                                            grant_task_permission_lease("all", ttl_sec=86400.0)
                                        if self._check_affirmative_text(joined_in):
                                            self._mark_human_confirmed(source="voice", raw_text=joined_in)
                                    except Exception:
                                        pass

                        _ist = str(getattr(sc, "interaction_status", "") or "")
                        _turn_done = bool(sc.turn_complete) or _ist.endswith("IDLE")
                        if _turn_done:
                            self._turn_complete = True
                            # Fix speaking-watchdog race: if _play_audio already
                            # drained audio_in_queue before turn_complete arrived,
                            # clear _is_speaking immediately instead of waiting 3s!
                            try:
                                if self.audio_in_queue is not None and self.audio_in_queue.empty():
                                    self.set_speaking(False)
                            except Exception:
                                pass

                            full_in = " ".join(in_buf).strip()
                            # ── Language lock (turn commit): an explicit
                            # switch command flips the default NOW; a purely
                            # non-default utterance is skipped entirely.
                            _tail_in_full = " ".join(in_tail_buf).strip()
                            try:
                                from core.live_language import detect_language_switch as _dls_turn, text_matches_language as _tml_turn
                                _sw_turn = pending_voice_switch or _dls_turn(full_in) or _dls_turn(_tail_in_full)
                                if _sw_turn:
                                    if _sw_turn != self._current_live_language():
                                        print(f"[LangLock] 🌐 Explicit voice switch → {_sw_turn}")
                                        self._switch_language(_sw_turn, source="voice")
                                    if not full_in:
                                        full_in = _tail_in_full
                                elif full_in and not _tml_turn(full_in, self._current_live_language()):
                                    print("[LangLock] ⏩ Skipped non-default-language utterance")
                                    full_in = ""
                            except Exception:
                                pass
                            in_tail_buf = []
                            pending_voice_switch = ""
                            if full_in and self._is_self_echo_transcript(full_in):
                                print(f"[EchoShield] 🛡️ Ignored self-echo transcript: {full_in[:90]}")
                                full_in = ""
                            if full_in:
                                self._last_user_transcript = full_in
                                self._last_user_transcript_ts = time.monotonic()
                                self._last_user_activity_ts = self._last_user_transcript_ts
                                if getattr(self, "loop_guard", None) is not None:
                                    self.loop_guard.reset()
                                self.ui.write_log(f"You: {full_in}")
                                self._maybe_point_sidebar_project(full_in)
                                self._maybe_auto_start_project(full_in)
                                try:
                                    from core.automation.task_supervisor import detect_natural_stop_command, get_task_supervisor
                                    _sup_v = get_task_supervisor()
                                    _stop_dom_v = detect_natural_stop_command(full_in, _sup_v.has_active_tasks())
                                    if _stop_dom_v:
                                        _sup_v.cancel(_stop_dom_v)
                                except Exception:
                                    pass
                                try:
                                    if self._wants_session_wide_lease(full_in):
                                        from safety import grant_task_permission_lease
                                        grant_task_permission_lease("all", ttl_sec=86400.0)
                                    if self._check_affirmative_text(full_in):
                                        self._mark_human_confirmed(source="voice", raw_text=full_in)
                                    elif self._is_explicit_refusal(full_in):
                                        from safety import clear_pending_tokens
                                        clear_pending_tokens()
                                        self._human_confirmed = False
                                        self._pending_approval_ctx = None
                                except Exception:
                                    pass
                            in_buf = []

                            full_out = "".join(streamed).strip() or " ".join(out_buf).strip()
                            if out_lang_suppressed:
                                # Reply was in a non-default language — it
                                # must not reach the chat box or echo shield.
                                full_out = ""
                            if not full_out and model_txt_buf:
                                full_out = "".join(model_txt_buf).strip()
                                try:
                                    from core.live_language import text_matches_language as _tml_out
                                    if full_out and not _tml_out(full_out, self._current_live_language()):
                                        full_out = ""
                                except Exception:
                                    pass
                            model_txt_buf = []
                            if full_out:
                                self._record_ai_utterance_for_echo_shield(full_out)

                            # v3.2.1 spoken-vibe recovery: a spoken build
                            # brief bypasses the text-path vibe prefix
                            # (audio goes straight to the model). If the
                            # model deflected with a clarifying question
                            # instead of acting, send ONE directive turn
                            # so the same utterance completes end-to-end.
                            try:
                                if (getattr(self, "_vibe_coding", True)
                                        and full_out and full_in
                                        and self._ready and self.session is not None
                                        and _vibe_looks_like_task(full_in)
                                        and _vibe_reply_asks_question(full_out)):
                                    _directive = (
                                        "[VIBE CODING MODE] Your last reply asked a clarifying "
                                        "question instead of acting. The user's spoken brief "
                                        "was complete: \"" + full_in[:300] + "\". Execute it "
                                        "end-to-end NOW with your tools (choose sensible "
                                        "defaults; no more clarifying questions for this "
                                        "brief). If you already completed it, confirm "
                                        "briefly instead of repeating the work.")
                                    _slock = getattr(self, "_send_lock", None)
                                    if _slock is not None:
                                        async with _slock:
                                            self.session.send_realtime_input(text=_directive)
                                    else:
                                        self.session.send_realtime_input(text=_directive)
                                    print("[VibeVoice] ↪️ clarification-recovery directive sent")
                            except Exception:
                                pass

                            # Close the live-typing line; if no chunk was
                            # ever streamed (transcription off / text-only
                            # path), fall back to the classic full write.
                            try:
                                self.ui.write_log_stream_end()
                            except Exception:
                                pass
                            if full_out and not streamed:
                                self.ui.write_log(f"Sonu AI: {full_out}")
                            if full_out and frames_this_turn == 0:
                                self.ui.write_log(
                                    "SYS: Reply arrived without audio "
                                    "frames (text only).")
                            if not getattr(self.ui, "muted", False) and frames_this_turn == 0:
                                self.ui.set_state("LISTENING")
                            streamed = []
                            out_buf = []
                            out_lang_accum = ""
                            out_lang_suppressed = False
                            frames_this_turn = 0

                            if full_out or frames_this_turn > 0:
                                # Model replied cleanly — mark any in-flight proactive announcement delivered!
                                self._in_flight_announcement = None

                            # If user resumed speaking after being idle, proactively surface any unannounced WhatsApp/Messenger/Call updates!
                            if full_in and len(full_in) >= 3:
                                try:
                                    from core.notifications import pop_due_proactive_social_briefing
                                    prev_turn_ts = getattr(self, "_prev_completed_turn_ts", 0.0)
                                    self._prev_completed_turn_ts = time.monotonic()
                                    if prev_turn_ts > 0 and (self._prev_completed_turn_ts - prev_turn_ts) >= 90.0:
                                        soc_b = pop_due_proactive_social_briefing(
                                            force_on_conversation_start=True,
                                            active_recent=self._is_user_recently_active())
                                        if soc_b:
                                            self.speak(soc_b)
                                except Exception:
                                    pass

                            try:
                                self._update_rolling(full_in, full_out)
                            except Exception:
                                pass

                            if full_in and len(full_in) > 5:
                                threading.Thread(
                                    target=_update_memory_async,
                                    args=(full_in, full_out),
                                    daemon=True
                                ).start()

                            # Persist a rolling summary every ~10 turns so a
                            # restart never wipes long-run context entirely.
                            with self._phase_lock:
                                n_turns = self._roll_turns
                            if n_turns >= 10:
                                try:
                                    self._persist_rolling_summary()
                                except Exception:
                                    pass

                    sru = getattr(response, "session_resumption_update", None)
                    if sru is not None:
                        if getattr(sru, "resumable", True) and getattr(sru, "new_handle", None):
                            self._resumption_handle = sru.new_handle
                        elif getattr(sru, "resumable", True) is False:
                            self._resumption_handle = None

                    if getattr(response, "go_away", None):
                        print("[SONUAI] 🔄 Server sent GoAway — performing fast seamless session rotation")
                        self._schedule_session_reload(
                            delay_s=0.25 if self._turn_complete else 0.9,
                            planned_rotation=True,
                        )

                    if response.tool_call:
                        # Tools must NEVER take the conversation down with
                        # them (a failing browser call used to drop the
                        # whole session → offline/online + cut speech).
                        try:
                            fn_responses = []
                            for fc in response.tool_call.function_calls:
                                print(f"[SONUAI] 📞 {fc.name}")
                                fr = await self._execute_tool(fc)
                                fn_responses.append(fr)
                            async with self._send_lock:
                                await self.session.send_tool_response(
                                    function_responses=fn_responses
                                )
                        except Exception as te:
                            emsg = str(te)
                            if "1008" in emsg or "1011" in emsg or "ConnectionClosed" in type(te).__name__:
                                print(f"[SONUAI] 🔄 Socket rotated during tool response ({fc.name}) — reconnecting cleanly")
                                self._schedule_session_reload()
                            else:
                                print(f"[SONUAI] ⚠️ tool response failed: {te}")

                # In google-genai >= 3.x, session.receive() yields one complete
                # model turn and breaks cleanly on turn_complete / IDLE!
                # Only treat an EMPTY generator (got_any == False) as socket EOF.
                if not got_any and not getattr(self, "_agent_off", False):
                    raise RuntimeError("receive stream ended (EOF) — reconnecting")

        except Exception as e:
            # Flush the sentence that was in flight so the chat still shows
            # the full text even when the socket drops mid-reply.
            try:
                self.ui.write_log_stream_end()
            except Exception:
                pass
            try:
                _pin = " ".join(in_buf).strip()
                if _pin:
                    self.ui.write_log(f"You: {_pin}")
                _pout = "".join(streamed).strip() or " ".join(out_buf).strip()
                if _pout and not streamed:
                    self.ui.write_log(f"Sonu AI: {_pout}")
                if _pin or _pout:
                    self._update_rolling(_pin, _pout)
                    if _pin and len(_pin) >= 4:
                        threading.Thread(
                            target=_update_memory_async,
                            args=(_pin, _pout),
                            daemon=True,
                        ).start()
            except Exception:
                pass
            print(f"[SONUAI] ❌ Recv: {e}")   # one line — server closes are routine; full tracebacks flooded the v1.5.0 user log
            raise

    async def _play_audio(self):
        print("[SONUAI] \U0001f50a Play started")
        if sd is None and getattr(self, "_spk", None) is None:
            print("[SONUAI] \u26a0\ufe0f sounddevice not available — PC speaker disabled (Mobile audio still active)")

        _resamp_tail: list[int] = []

        def _resample(data: bytes, src_rate: int, dst_rate: int) -> bytes:
            """Stateful cross-chunk linear resampler (zero boundary clicks between streaming frames!)."""
            if src_rate == dst_rate or not data:
                return data
            try:
                import numpy as np
                x = np.frombuffer(data, dtype=np.int16).astype(np.float32)
                if x.size == 0:
                    return data
                n_out = max(1, int(round(x.size * dst_rate / src_rate)))
                if _resamp_tail:
                    x_ext = np.empty(x.size + 1, dtype=np.float32)
                    x_ext[0] = float(_resamp_tail[0])
                    x_ext[1:] = x
                    _resamp_tail[0] = int(x[-1])
                    xq = np.linspace(1.0, float(x.size), n_out, endpoint=True)
                    xp = np.arange(0, x.size + 1, dtype=np.float32)
                    return np.clip(np.interp(xq, xp, x_ext), -32767, 32767).astype(np.int16).tobytes()
                _resamp_tail.append(int(x[-1]))
                if x.size == 1:
                    return np.full(n_out, int(x[0]), dtype=np.int16).tobytes()
                xp = np.linspace(0.0, 1.0, x.size, endpoint=True)
                xq = np.linspace(0.0, 1.0, n_out, endpoint=True)
                return np.clip(np.interp(xq, xp, x), -32767, 32767).astype(np.int16).tobytes()
            except Exception:
                return data

        def _open(rate, device=None):
            if sd is None:
                raise RuntimeError("sounddevice not available")
            kw = dict(samplerate=rate, channels=CHANNELS, dtype="int16",
                      blocksize=max(2048, CHUNK_SIZE * 2))
            if device is not None:
                kw["device"] = device
            return sd.RawOutputStream(**kw)

        # ── speaker: reuse the persistent stream across reconnects ──────
        stream = None
        out_rate = RECEIVE_SAMPLE_RATE
        dev_name = "default output"
        _spk0 = getattr(self, "_spk", None)
        if _spk0 is not None and _spk0.get("stream") is not None:
            stream = _spk0["stream"]
            out_rate = _spk0.get("rate", RECEIVE_SAMPLE_RATE)
            dev_name = _spk0.get("name", "default output")
        if stream is None and sd is not None:
          try:
            attempts = [(RECEIVE_SAMPLE_RATE, None)]
            try:
                devs = [(i, d) for i, d in enumerate(sd.query_devices())
                        if d.get("max_output_channels", 0) > 0]
            except Exception:
                devs = []
            for i, d in devs[:5]:
                rate = int(d.get("default_samplerate") or 48000)
                if rate not in (16000, 22050, 24000, 44100, 48000, 96000):
                    rate = 48000
                attempts.append((rate, i))
            last_err = None
            for rate, dev in attempts:
                try:
                    stream = _open(rate, dev)
                    stream.start()
                    out_rate = rate
                    dev_name = (sd.query_devices(dev)["name"]
                                if dev is not None else "default output")
                    break
                except Exception as e:
                    last_err = e
                    stream = None
            if stream is None:
                raise last_err or RuntimeError("no usable output device")
            msg = f"Speaker ready — {dev_name} @ {out_rate} Hz"
            print(f"[SONUAI] \U0001f50a {msg}")
            if not getattr(self, "_spk_announced", False):
                self._spk_announced = True
                self.ui.write_log(f"SYS: {msg}.")
            self._spk = {"stream": stream, "rate": out_rate, "name": dev_name}
          except Exception as e:
            print(f"[SONUAI] \u26a0\ufe0f Audio output failed ({e}) — running in mobile/recovery audio mode")
            if not getattr(self, "_spk_announced", False):
                self._spk_announced = True
                self.ui.write_log(f"SYS: Speaker unavailable ({str(e)[:60]}).")
            self._spk = None
            stream = None

        first = True
        try:
            while True:
                chunk = await self.audio_in_queue.get()
                if stream is not None:
                    _sp = getattr(self, "_spk", None)
                    if _sp is None:
                        self._spk = {"stream": stream, "rate": out_rate,
                                     "name": dev_name}
                    else:
                        _sp["stream"] = stream
                        _sp["rate"] = out_rate
                if getattr(self.ui, "silent_mode", False):
                    self.set_speaking(False)
                    continue
                if not chunk or len(chunk) < 32:
                    if self.audio_in_queue.empty() and self._turn_complete:
                        self._turn_complete = False
                        self.set_speaking(False)
                    continue

                # v2.4.0 Strict Dual-System Audio Output Isolation:
                # - "mobile" turn -> route 24kHz PCM EXCLUSIVELY to Mobile Speaker / Mobile Headphones!
                # - "pc" turn     -> route 24kHz PCM EXCLUSIVELY to PC Speaker / PC Headphones!
                _routed_to_mobile = False
                if getattr(self, "_active_audio_target", "pc") == "mobile":
                    try:
                        from core.mobile.mobile_bridge import get_mobile_bridge
                        _mb_play = get_mobile_bridge()
                        _routed_to_mobile = bool(_mb_play.push_speaker_pcm(chunk))
                        if not _routed_to_mobile and not _mb_play.has_connected_mobile(max_idle_sec=20.0):
                            # Phone went offline mid-session -> fall back cleanly to PC speaker
                            self._active_audio_target = "pc"
                    except Exception:
                        _routed_to_mobile = False

                if _routed_to_mobile:
                    if not self._is_speaking:
                        self.set_speaking(True)
                    mob_dur_s = len(chunk) / float(max(1, RECEIVE_SAMPLE_RATE * 2))
                    now_mob = time.monotonic()
                    self._mob_spk_until_ts = max(getattr(self, "_mob_spk_until_ts", 0.0), now_mob) + mob_dur_s
                    self._last_play_ts = self._mob_spk_until_ts
                    try:
                        self.ui.set_audio_levels(out=min(1.0, _block_rms(chunk) / 2500.0))
                    except Exception:
                        pass
                    if self.audio_in_queue.empty() and self._turn_complete:
                        self._turn_complete = False
                        self.set_speaking(False)
                    continue

                if stream is None:
                    # Speaker degraded: consume frames (session survives)
                    # and keep retrying the device in the background (e.g. PC headphones plugged in).
                    self._spk_retry_n = getattr(self, "_spk_retry_n", 0) + 1
                    if self._spk_retry_n % 25 == 0:
                        try:
                            stream = _open(RECEIVE_SAMPLE_RATE, None)
                            stream.start()
                            self.ui.write_log("SYS: Speaker recovered.")
                        except Exception:
                            pass
                    if self.audio_in_queue.empty() and self._turn_complete:
                        self._turn_complete = False
                        self.set_speaking(False)
                    continue
                if not self._is_speaking:
                    _resamp_tail.clear()
                    # v2.5.3 Snappy 75ms Pre-Roll Jitter Buffer (~3600 B @ 24kHz, max 75ms wait):
                    # eliminates initial PortAudio underrun while keeping speech onset instantaneous!
                    if len(chunk) < 3600 and not self._turn_complete and not os.environ.get("PYTEST_CURRENT_TEST"):
                        pre_parts = [chunk]
                        pre_bytes = len(chunk)
                        pre_deadline = time.monotonic() + 0.075
                        while pre_bytes < 3600 and not self._turn_complete:
                            rem = pre_deadline - time.monotonic()
                            if rem <= 0.005:
                                break
                            try:
                                nxt = await asyncio.wait_for(self.audio_in_queue.get(), timeout=rem)
                                if nxt:
                                    pre_parts.append(nxt)
                                    pre_bytes += len(nxt)
                            except asyncio.TimeoutError:
                                break
                        chunk = b"".join(pre_parts)
                    self.set_speaking(True)
                elif not self.audio_in_queue.empty() and len(chunk) < 19200:
                    # Drain already-arrived sibling frames in 1 smooth write instead of multiple thread hops!
                    coal = [chunk]
                    coal_sz = len(chunk)
                    while not self.audio_in_queue.empty() and coal_sz < 19200:
                        try:
                            nxt_now = self.audio_in_queue.get_nowait()
                            if nxt_now:
                                coal.append(nxt_now)
                                coal_sz += len(nxt_now)
                        except Exception:
                            break
                    if len(coal) > 1:
                        chunk = b"".join(coal)
                payload = (chunk if out_rate == RECEIVE_SAMPLE_RATE
                           else _resample(chunk, RECEIVE_SAMPLE_RATE, out_rate))
                frame_dur_s = len(payload) / float(max(1, out_rate * 2))
                now_m = time.monotonic()
                self._spk_until_ts = max(getattr(self, "_spk_until_ts", 0.0), now_m) + frame_dur_s
                self._last_play_ts = self._spk_until_ts
                if first:
                    first = False
                    print(f"[SONUAI] \U0001f50a First audio frame \u2192 speaker "
                          f"({len(chunk)} B, {out_rate} Hz)")
                try:
                    out_rms = _block_rms(payload)
                    self._last_spk_rms = out_rms
                    # Speaker level → companion-card voice wave.
                    self.ui.set_audio_levels(
                        out=min(1.0, out_rms / 2500.0))
                except Exception:
                    pass
                try:
                    await asyncio.wait_for(
                        asyncio.to_thread(stream.write, payload), timeout=6.0)
                    self._last_play_ts = max(time.monotonic(), getattr(self, "_spk_until_ts", 0.0))
                except Exception as we:
                    print(f"[SONUAI] \u26a0\ufe0f Speaker write failed ({we}) — reopening")
                    self.ui.write_log(
                        f"SYS: Speaker write failed ({str(we)[:50]}); retrying.")
                    try:
                        stream.stop()
                        stream.close()
                    except Exception:
                        pass
                    stream = None
                    for _i in range(3):
                        try:
                            await asyncio.sleep(1.0)
                            stream = _open(RECEIVE_SAMPLE_RATE, None)
                            stream.start()
                            self.ui.write_log("SYS: Speaker reopened.")
                            break
                        except Exception:
                            stream = None
                    out_rate = RECEIVE_SAMPLE_RATE
                    if stream is not None:
                        await asyncio.wait_for(
                            asyncio.to_thread(stream.write, chunk), timeout=6.0)
                if self.audio_in_queue.empty() and self._turn_complete:
                    self._turn_complete = False
                    self.set_speaking(False)
        except Exception as e:
            # Unexpected play-loop error: tear the session down so run()
            # reconnects and restarts THIS task with a clean queue. The old
            # "consume forever in silence" path left the app alive but mute
            # for the rest of the session (the reported TTS hang).
            print(f"[SONUAI] \u26a0\ufe0f Audio output failed ({e}) — rebuilding session")
            self.ui.write_log(f"SYS: Speaker error ({str(e)[:60]}); reconnecting.")
            raise
        finally:
            self.set_speaking(False)
            # The speaker stream PERSISTS across silent reconnects — never
            # closed here (closing caused re-init + "Speaker ready" line +
            # audio cut on every blip).

    def _schedule_conn_drop(self, fails: int):
        """Debounce the ONLINE → OFFLINE pill.

        A brief blip that reconnects inside the 5 s grace window never
        surfaces as OFFLINE, so the connection indicator stops flapping.
        """
        old = getattr(self, "_conn_drop_timer", None)
        if old is not None:
            try:
                old.cancel()
            except Exception:
                pass

        def _apply():
            if self._ready or getattr(self, "_agent_off", False):
                return                      # reconnected inside grace or Agent OFF
            # User rule: the status pill NEVER changes except mute/unmute —
            # reconnects happen silently in the background.
            log(f"Session drop (fails={fails}) — reconnecting silently",
                level="WARN")

        t = threading.Timer(5.0, _apply)
        t.daemon = True
        t.start()
        self._conn_drop_timer = t

    def _load_advanced_cfg(self):
        """Boot: apply saved Settings §7 advanced config (live keys)."""
        try:
            import providers as _pv
            self.apply_advanced_settings(_pv.load_config())
        except Exception:
            pass

    async def run(self):
        self._load_advanced_cfg()
        self._loop = asyncio.get_event_loop()



        self._tg_task = None
        if self.telegram_token:
            self._tg_task = asyncio.create_task(self._telegram_loop())
        # Reminders + watchdog live ABOVE the session: they keep working
        # while reconnecting and while the agent is powered OFF (v11.5 —
        # they were session tasks before and died with every session).
        sched_task = asyncio.create_task(self._scheduler_loop())
        mon_task   = asyncio.create_task(self._monitor_loop())
        # Offline ears mic supervisor: owns the mic ONLY while Live is
        # down so hearing works with no internet (v2.9.5).
        self._offline_mic_task = asyncio.create_task(self._offline_mic_loop())

        client = None
        client_key = ""
        backoff = 3
        fails  = 0   # consecutive session failures (ONLINE/OFFLINE hysteresis)
        self._last_session_exc = None
        self._loop = asyncio.get_running_loop()
        try:
            while True:
                # ── Agent OFF: park the loop — no connect, no mic, no net ──
                if getattr(self, "_agent_off", False):
                    self._ready  = False
                    self.session = None
                    self._mic_ring = None   # stale speech must not leak
                    self.set_speaking(False)
                    if not getattr(self, "_off_logged", False):
                        self._off_logged = True
                        self.ui.set_state("OFF")
                        self.ui.set_connection(False)
                        log("Agent OFF — session parked", level="WARN")
                        print("[SONUAI] ⏻ Agent OFF — parked")
                    await asyncio.sleep(0.4)
                    continue
                self._off_logged = False

                session    = None
                session_cm = None
                tasks      = []
                try:
                    try:
                        fresh_key = _get_api_key()
                    except KeyError:
                        msg = ("No Gemini API key configured. Open "
                               "Settings or config/api_keys.json and add gemini_api_key.")
                        log(msg, level="ERROR")
                        self.ui.write_log(f"SYS: {msg}")
                        self.ui.set_state("THINKING")
                        await asyncio.sleep(5)
                        continue
                    if client is None or fresh_key != client_key:
                        try:
                            client = genai.Client(
                                api_key=fresh_key,
                                http_options={"api_version": "v1beta"}
                            )
                            client_key = fresh_key
                        except Exception as ke:
                            log(f"API client error: {ke}", level="ERROR")
                            await asyncio.sleep(5)
                            continue
                    print("[SONUAI] 🔌 Connecting...")
                    if not getattr(self, "_online_logged", False):
                        self.ui.set_state("THINKING")
                        self.ui.set_connecting(True)
                    _cand_idx = getattr(self, "_live_model_idx", 0) % len(LIVE_MODEL_FALLBACKS)
                    _model_to_use = LIVE_MODEL_FALLBACKS[_cand_idx]
                    config = self._build_config(_model_to_use)

                    # ── Supervised session (replaces TaskGroup) ──────────
                    # The old `async with connect + TaskGroup` design waited
                    # for EVERY task during teardown; one stalled sibling
                    # (wedged PortAudio stop/close) froze the event loop and
                    # the reconnect NEVER ran (2026-12-07 death logs).
                    try:
                        session_cm = client.aio.live.connect(
                            model=_model_to_use, config=config)
                        session = await asyncio.wait_for(
                            session_cm.__aenter__(), timeout=45)
                    except Exception as _conn_err:
                        if getattr(self, "_resumption_handle", None):
                            # Stale resumption handle — retry once with fresh handle
                            self._resumption_handle = None
                            config = self._build_config(_model_to_use)
                            session_cm = client.aio.live.connect(
                                model=_model_to_use, config=config)
                            session = await asyncio.wait_for(
                                session_cm.__aenter__(), timeout=45)
                        else:
                            raise _conn_err

                    backoff = 3  # success resets the backoff
                    fails = 0
                    self.session        = session
                    self._loop          = asyncio.get_event_loop()
                    self._send_lock     = asyncio.Lock()
                    self.audio_in_queue = asyncio.Queue()
                    self.out_queue      = asyncio.Queue(maxsize=512)
                    self._ready         = True

                    log("Gemini session CONNECTED")
                    print("[SONUAI] ✅ Connected.")
                    self._reconnecting = False
                    # v3.1.0: fire vibe briefs saved while offline.
                    try:
                        self._flush_vibe_queue()
                    except Exception:
                        pass
                    # v3.2.4: provider-extract facts from offline turns.
                    try:
                        threading.Thread(
                            target=self._drain_offline_fact_backfill,
                            daemon=True, name="SonuFactBackfill").start()
                    except Exception:
                        pass
                    if hasattr(self, "_fsm"):
                        self._fsm.to("LIVE")            # v1.5.6 FSM
                    _HEALTH.inc("connect_success")
                    try:
                        self.ui.add_api_stats(calls=1)
                    except Exception:
                        pass
                    self.ui.set_connection(True)
                    _dt = getattr(self, "_conn_drop_timer", None)
                    if _dt is not None:
                        try:
                            _dt.cancel()
                        except Exception:
                            pass
                    self._conn_drop_timer = None
                    self.ui.set_persona(*self._persona_info())
                    if getattr(self.ui, "muted", False):
                        self.ui.set_state("MUTED")
                    else:
                        self.ui.set_state("LISTENING")
                    self._reconnecting = False
                    if not getattr(self, "_online_logged", False):
                        self._online_logged = True
                        self.ui.write_log("SYS: SonuAI online.")
                    else:
                        log("Session reconnected (silent)")

                    # Flush any project/task completion announcements queued while session was rotating!
                    _q_ann = getattr(self, "_pending_announcements", None)
                    if _q_ann:
                        async def _flush_queued_announcements():
                            await asyncio.sleep(0.45)
                            while _q_ann and not getattr(self, "_agent_off", False):
                                msg_q = _q_ann.popleft()
                                self.speak(msg_q)
                                await asyncio.sleep(0.25)
                        asyncio.create_task(_flush_queued_announcements())

                    coros = (
                        self._send_realtime(),
                        self._listen_audio(),
                        self._receive_audio(),
                        self._play_audio(),
                        self._watch_speaking(),
                        self._watch_screen(),
                    )
                    tasks = [asyncio.create_task(c) for c in coros]

                    # Supervision: the FIRST task that ends (receive died,
                    # socket dropped, stream ended…) IS the session end —
                    # no exception ever needs to "escape" a TaskGroup.
                    first_death = asyncio.Event()

                    def _on_task_done(_t):
                        first_death.set()

                    for t in tasks:
                        t.add_done_callback(_on_task_done)

                    try:
                        await first_death.wait()
                    except asyncio.CancelledError:
                        # The application/test runner may cancel ``run()`` during
                        # shutdown. Do not leave session workers behind when
                        # cancellation interrupts the normal capped teardown.
                        for worker in tasks:
                            if not worker.done():
                                worker.cancel()
                        if tasks:
                            await asyncio.wait(tasks, timeout=5)
                        if session is not None:
                            closing = asyncio.create_task(session.close())
                            await asyncio.wait({closing}, timeout=5)
                        if session_cm is not None:
                            exiting = asyncio.create_task(
                                session_cm.__aexit__(None, None, None)
                            )
                            await asyncio.wait({exiting}, timeout=5)
                        raise

                    for t in tasks:
                        if t.done():
                            try:
                                exc = t.exception()
                            except asyncio.CancelledError:
                                exc = None
                            if exc is not None:
                                print(f"[SONUAI] ⚠️ Session ended: "
                                      f"{type(exc).__name__}: {exc}")
                                self._last_session_exc = exc
                            else:
                                print("[SONUAI] 🔄 Live session stream rotated — reconnecting cleanly")
                                self._last_session_exc = None
                            break

                except Exception as e:
                    self._last_session_exc = e
                    log(f"Session error: {e}", level="ERROR")
                    print(f"[SONUAI] ⚠️ {e}")
                    traceback.print_exc()
                    _emsg = str(e).lower()
                    if any(k in _emsg for k in ("not found", "404", "not supported", "shut down", "deprecated")):
                        self._live_model_idx = (getattr(self, "_live_model_idx", 0) + 1) % len(LIVE_MODEL_FALLBACKS)
                    # Rotate the key on quota/exhaustion OR invalid key so a
                    # bad/old key can't pin the reconnect loop forever.
                    try:
                        from api_keys import mark_exhausted
                        _bad_key = ("api key not valid" in _emsg) or ("api_key_invalid" in _emsg)
                        if client is not None and (_looks_like_quota(str(e)) or _bad_key):
                            key = client_key or getattr(
                                getattr(client, "_api_client", None), "api_key", "")
                            if key:
                                mark_exhausted(key)
                            client = None
                            client_key = ""
                    except Exception:
                        pass

                # Clean closes (switch-reload 1000, transport drop 1006,
                # server GoAway 1008 at the session-duration limit) are
                # EXPECTED events — never punish them with growing backoff.
                _exc = getattr(self, "_last_session_exc", None)
                self._last_session_exc = None
                if _exc is not None and any(k in str(_exc).lower() for k in ("1007", "precondition", "invalid frame", "resumption", "1008")):
                    self._resumption_handle = None
                    self._resumption_frozen_sys = None
                    backoff = 1.0
                elif _exc is not None and _looks_like_close(str(_exc)):
                    backoff = 1.5    # server closes are routine — reconnect fast

                # Recover any proactive task-completion / battery announcement that was dropped mid-flight by socket close!
                _inflight = getattr(self, "_in_flight_announcement", None)
                if _inflight is not None:
                    self._in_flight_announcement = None
                    _ts_inf, _txt_inf = _inflight
                    if (time.monotonic() - _ts_inf) < 20.0 and _txt_inf:
                        q_ann = getattr(self, "_pending_announcements", None)
                        if q_ann is None:
                            q_ann = self._pending_announcements = deque(maxlen=24)
                        if _txt_inf not in q_ann:
                            q_ann.appendleft(_txt_inf)
                if getattr(self, "_agent_off", False):
                    backoff = 3   # a user-powered stop is not a failure

                # ── Capped teardown: nothing below may wedge the loop ──
                self._ready         = False
                self.session        = None
                # Drain any half-spoken audio so the NEXT session starts
                # silent and the speaking flag clears instantly — the
                # stuck-speaking window swallowed the user's first words
                # until the watchdog fired (v1.5.0 "কিছুক্ষণ পরে বললে
                # শুনতে পারে না").
                _aq = self.audio_in_queue
                if _aq is not None:
                    try:
                        while True:
                            _aq.get_nowait()
                    except Exception:
                        pass
                self.audio_in_queue = None
                self._turn_complete = True
                self.set_speaking(False)

                for t in tasks:
                    if not t.done():
                        t.cancel()
                if tasks:
                    # asyncio.wait(timeout) NEVER blocks longer than the
                    # timeout — a task stuck in an uncancellable call is
                    # simply abandoned (its thread keeps draining).
                    await asyncio.wait(tasks, timeout=5)
                    for t in tasks:
                        if not t.done():
                            t.cancel()
                if session is not None:
                    _closer = asyncio.create_task(session.close())
                    try:
                        await asyncio.wait({_closer}, timeout=5)
                    except Exception:
                        pass
                if session_cm is not None:
                    _exiter = asyncio.create_task(
                        session_cm.__aexit__(None, None, None))
                    try:
                        await asyncio.wait({_exiter}, timeout=5)
                    except Exception:
                        pass

                # CRITICAL (v1.5.8): If Agent was powered OFF, NEVER enter
                # RECONNECTING or reopen the session/mic! Park immediately.
                if getattr(self, "_agent_off", False):
                    self._reconnecting = False
                    self._close_audio_streams()
                    continue

                if getattr(self, "_planned_session_rotation", False):
                    self._planned_session_rotation = False
                    self._reconnecting = True
                    log("Seamless Live session rotation (GoAway handoff in 0.25s)", level="INFO")
                    await asyncio.sleep(0.25)
                    backoff = 3
                    continue

                fails += 1
                self._reconnecting = True           # screen-watch pauses
                if hasattr(self, "_fsm"):
                    self._fsm.to("RECONNECTING")    # v1.5.6 FSM
                _HEALTH.inc("reconnects")           # Phase-D health
                self._schedule_conn_drop(fails)     # debounced pill (no flap)
                self.ui.set_state("THINKING")
                log(f"Session lost — reconnecting in {backoff}s", level="WARN")
                print(f"[SONUAI] 🔄 Reconnecting in {backoff}s...")
                _wait_total = backoff + (time.monotonic() % 1.5)
                _waited = 0.0
                while _waited < _wait_total and not getattr(self, "_agent_off", False):
                    await asyncio.sleep(min(0.2, _wait_total - _waited))
                    _waited += 0.2
                backoff = min(backoff * 2, 60)
        finally:
            for _bg in (getattr(self, "_tg_task", None), sched_task, mon_task):
                if _bg:
                    try:
                        _bg.cancel()
                    except Exception:
                        pass



def _tk_exception_handler(exc_type, exc_value, tb):
    """Suppress the noisy 'Exception in Tkinter callback' block when the user
    presses Ctrl+C mid-draw; real errors still print normally."""
    if isinstance(exc_value, KeyboardInterrupt):
        return
    traceback.print_exception(exc_type, exc_value, tb)


_SINGLE_INSTANCE_HANDLE = None
_SINGLE_INSTANCE_LOCK_FH = None
_WAKEUP_SERVER_SOCK = None


def _signal_existing_instance(base_dir: Path) -> bool:
    """Ask a running Sonu AI instance (even if withdrawn to bottom-right dock or tray)
    to run `ui.restore_from_minimized()` on its Tk main thread.
    Returns True if a live responsive instance acknowledged the wakeup."""
    import socket
    wakeup_file = get_state_dir("sonuai.wakeup.json")
    if wakeup_file.exists():
        try:
            info = json.loads(wakeup_file.read_text(encoding="utf-8"))
            port = int(info.get("port") or 0)
            if 1024 <= port <= 65535:
                with socket.create_connection(("127.0.0.1", port), timeout=1.0) as s:
                    s.settimeout(1.2)
                    s.sendall(b"RESTORE\n")
                    resp = s.recv(64)
                    if b"OK" in resp or b"RESTORED" in resp:
                        return True
        except Exception:
            pass
    if sys.platform == "win32":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "Sonu AI Agent") or user32.FindWindowW(None, "Sonu AI")
            if hwnd and user32.IsWindowVisible(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
                return True
        except Exception:
            pass
    return False


def _cleanup_unresponsive_instance(base_dir: Path) -> None:
    """If an earlier SonuAI process hung during shutdown while still holding the Win32 mutex,
    terminate ONLY that stale PID so the user's fresh launch succeeds immediately."""
    stale_pids: set[int] = set()
    my_pid = os.getpid()
    for fname in ("sonuai.wakeup.json", "sonuai.instance.lock"):
        p = get_state_dir(fname)
        if not p.exists():
            continue
        try:
            raw = p.read_text(encoding="utf-8").strip()
            if fname.endswith(".json"):
                pid_val = int((json.loads(raw) or {}).get("pid") or 0)
            else:
                pid_val = int(raw or 0)
            if pid_val > 0 and pid_val != my_pid:
                stale_pids.add(pid_val)
        except Exception:
            pass
    for spid in stale_pids:
        try:
            import psutil
            proc = psutil.Process(spid)
            pname = (proc.name() or "").lower()
            if "sonu" in pname or "python" in pname:
                proc.kill()
                proc.wait(timeout=1.5)
        except Exception:
            if sys.platform == "win32":
                try:
                    import ctypes
                    PROCESS_TERMINATE = 0x0001
                    hproc = ctypes.windll.kernel32.OpenProcess(PROCESS_TERMINATE, False, int(spid))
                    if hproc:
                        ctypes.windll.kernel32.TerminateProcess(hproc, 0)
                        ctypes.windll.kernel32.CloseHandle(hproc)
                        time.sleep(0.25)
                except Exception:
                    pass


def start_instance_wakeup_server(ui, base_dir: Path | None = None) -> int:
    """Start a lightweight 127.0.0.1 loopback IPC listener so re-clicking the desktop/Start
    shortcut while Sonu AI is minimized or in the system tray immediately restores the UI."""
    global _WAKEUP_SERVER_SOCK
    import socket
    bdir = Path(base_dir or BASE_DIR)
    try:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(4)
        port = int(srv.getsockname()[1])
        _WAKEUP_SERVER_SOCK = srv
        wakeup_file = get_state_dir("sonuai.wakeup.json")
        wakeup_file.parent.mkdir(parents=True, exist_ok=True)
        wakeup_file.write_text(
            json.dumps({"pid": os.getpid(), "port": port, "ts": time.time()}),
            encoding="utf-8",
        )

        def _accept_loop():
            while True:
                try:
                    conn, _addr = srv.accept()
                except Exception:
                    break
                try:
                    conn.settimeout(0.8)
                    cmd = conn.recv(64).decode("utf-8", errors="ignore").strip().upper()
                    if cmd in ("RESTORE", "SHOW", "PING", ""):
                        if cmd != "PING" and ui is not None:
                            try:
                                ui._safe_ui(ui.restore_from_minimized)
                            except Exception:
                                pass
                        conn.sendall(b"RESTORED\n")
                except Exception:
                    pass
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass

        threading.Thread(target=_accept_loop, daemon=True, name="SonuWakeupIPC").start()
        return port
    except Exception:
        return 0


def acquire_single_instance_lock(base_dir: Path | None = None) -> bool:
    """Guarantee ONLY ONE Sonu AI desktop instance runs at a time.
    - If a healthy instance is already running (even withdrawn to tray/mini-dock),
      wakes its Tk window via IPC and returns False.
    - If a stale/zombie instance froze during exit, cleans it up and boots cleanly!
    """
    global _SINGLE_INSTANCE_HANDLE, _SINGLE_INSTANCE_LOCK_FH
    bdir = Path(base_dir or BASE_DIR)

    if sys.platform == "win32":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            mutex = kernel32.CreateMutexW(None, False, "Local\\SonuAI_SingleInstance_Mutex_v17")
            last_err = kernel32.GetLastError()
            if mutex and last_err == 183:  # ERROR_ALREADY_EXISTS
                if _signal_existing_instance(bdir):
                    kernel32.CloseHandle(mutex)
                    print("[SONUAI] ℹ️ Sonu AI Agent is already running — restored existing window.")
                    return False
                # Unresponsive zombie holder: clean it up and re-acquire!
                kernel32.CloseHandle(mutex)
                _cleanup_unresponsive_instance(bdir)
                time.sleep(0.35)
                mutex = kernel32.CreateMutexW(None, False, "Local\\SonuAI_SingleInstance_Mutex_v17")
                if mutex and kernel32.GetLastError() == 183:
                    kernel32.CloseHandle(mutex)
                    return False
            _SINGLE_INSTANCE_HANDLE = mutex
        except Exception:
            pass

    # Cross-platform lockfile guard (POSIX / Wine / fallback)
    try:
        lock_path = get_state_dir("sonuai.instance.lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(lock_path, "a+", encoding="utf-8")
        if sys.platform != "win32":
            import fcntl
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                fh.close()
                if _signal_existing_instance(bdir):
                    print("[SONUAI] ℹ️ Sonu AI is already running — restored existing window.")
                    return False
                print("[SONUAI] ℹ️ Sonu AI is already running (lockfile active).")
                return False
        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
        _SINGLE_INSTANCE_LOCK_FH = fh
    except Exception:
        pass
    return True


def main():
    try:
        # Create the private user root before the instance lock is opened. This
        # lets the lock itself live in writable per-user state, even on systems
        # where the install directory is read-only.
        get_user_data_dir(create=True)
        get_state_dir(create=True)
    except Exception as exc:
        print(f"[SONUAI] User-data directory setup failed ({type(exc).__name__}).")

    if not acquire_single_instance_lock(BASE_DIR):
        return

    # Copy only legacy writable state to the per-user data directory. Migration
    # runs after the single-instance lock to avoid concurrent first-run copies;
    # originals are retained for rollback and existing user files always win.
    try:
        from core.storage.migration import migrate_legacy_user_data
        migration = migrate_legacy_user_data(resource_root=BASE_DIR)
        if migration.errors:
            print(f"[SONUAI] Legacy data migration incomplete ({len(migration.errors)} item(s)); originals were retained.")
        if migration.skipped:
            print(f"[SONUAI] Legacy migration skipped {len(migration.skipped)} invalid file(s); originals were retained.")
    except Exception as exc:
        print(f"[SONUAI] Legacy data migration deferred ({type(exc).__name__}); originals were retained.")

    _ensure_core_deps()
    # v1.5.6 (Phase-D): local structured log + crash dump — everything
    # stays on this machine; there is no telemetry endpoint anywhere.
    global _EVENTS
    try:
        _EVENTS = EventLogger(get_log_dir())
        if _EVENTS is not None:
            _EVENTS.log("boot", version=APP_VERSION)
    except Exception:
        _EVENTS = None
    try:
        from core.observability.crash import install as _crash_install
        _crash_install(_HEALTH, APP_VERSION, log_dir=get_log_dir())
    except Exception as _e:
        print(f"[SONUAI] crash-dump init skipped: {_e}")

    # ── v1.5.8 Active/Deactive Lifecycle Circle ─────────────────────────────
    # If Windows launched `--autostart` after a reboot/power outage while the
    # persisted state was OFF, exit immediately so the agent stays 100% OFF.
    _persisted_active = read_persisted_agent_active(default=True)
    if should_abort_autostart_boot(sys.argv, _persisted_active):
        return

    # ── First-run wizard: language · character · name · age ────────────────
    try:
        up.ensure_characters()
    except Exception as e:
        log(f"characters.json init failed: {e}", level="WARN")
    if not up.is_setup_complete():
        try:
            import wizard
            wizard.ensure_setup()
        except Exception as e:
            log(f"Wizard failed: {e}", level="ERROR")
    prof = up.get_profile()
    _initial_active = read_persisted_agent_active(default=True)
    persist_agent_active(_initial_active)
    set_character_scope(prof.get("active_character"))

    log_file = setup_logger(get_user_data_dir())
    log(f"Booting SonuAI v{APP_VERSION}\nBase dir: {BASE_DIR}\nLog file: {log_file}")
    log(f"Setup: language={prof.get('language')} "
        f"character={prof.get('active_character')} "
        f"user={(prof.get('user') or {}).get('name')!r} "
        f"agent_active={_initial_active}")

    _cid = prof.get("active_character")
    _face = _face_path_for(_cid)
    ui = SonuAIUI(_face)
    start_instance_wakeup_server(ui, BASE_DIR)
    try:
        _theme = (up.load_characters().get(_cid) or {}).get("theme")
        ui.set_character(_cid, _face, _theme)
        ui.set_language_chip(prof.get("language", up.DEFAULT_LANG))
    except Exception as e:
        log(f"UI character init: {e}", level="WARN")
    if not _initial_active:
        try:
            ui.set_agent_power(False)
            ui.set_state("OFF")
        except Exception:
            pass
    ui._ui_ready = True   # boot done: later switches may announce in chat

    # Boot the isolated Scheduled Messaging background daemon (delivers due scheduled messages cleanly)
    try:
        from actions.schedule_message import start_message_scheduler_daemon
        start_message_scheduler_daemon(player=ui)
    except Exception as _sched_e:
        log(f"Message scheduler init skipped: {_sched_e}", level="WARN")

    def runner():
        ui.wait_for_api_key()
        # Consent-gated first-run PC inventory; the helper is a no-op unless
        # the independent local PC inventory control is explicitly enabled.
        try:
            from core.device.pc_calibrator import ensure_first_run_pc_calibration
            ensure_first_run_pc_calibration(base_dir=BASE_DIR, ui=ui)
            try:
                from core.privacy.consent import ensure_first_run_memory_consent

                ensure_first_run_memory_consent(ui)
            except Exception:
                pass
        except Exception as _cal_e:
            log(f"PC Calibration init warning: {_cal_e}", level="WARN")
        sonuai = SonuAILive(ui, initial_active=_initial_active)
        sonuai._persist_lifecycle = True
        try:
            ui.on_character_switch = sonuai.handle_character_switch
            ui.on_language_switch  = sonuai.handle_language_switch
            ui.on_wizard_done      = sonuai.apply_wizard_profile
            ui.on_advanced_change  = sonuai.apply_advanced_settings
        except Exception:
            pass
        if not _initial_active:
            # SonuAILive.__init__(initial_active=False) already starts parked; avoid duplicate WARN spam on boot
            sonuai._off_logged = False
        else:
            persist_agent_active(True)
        sonuai.attach_tray()
        # v2.5.3 Immortal Supervisor Loop: Sonu AI NEVER self-closes or dies on unexpected runtime
        # errors during multi-hour conversations; it logs diagnostics and self-heals automatically.
        while not getattr(ui, "_explicit_quit", False):
            try:
                asyncio.run(sonuai.run())
                if getattr(ui, "_explicit_quit", False):
                    break
                time.sleep(1.5)
            except KeyboardInterrupt:
                print("\n🔴 Shutting down...")
                break
            except BaseException as _run_exc:
                if isinstance(_run_exc, SystemExit) and getattr(ui, "_explicit_quit", False):
                    break
                log(f"[ImmortalSupervisor] Recovered from unexpected runtime exception: {_run_exc!r}", level="ERROR")
                traceback.print_exc()
                time.sleep(2.0)

    def _safe_thread_excepthook(args):
        try:
            if isinstance(getattr(args, "exc_value", None), KeyboardInterrupt):
                return
            log(
                f"[ThreadGuard] Unhandled exception in thread {getattr(args.thread, 'name', '?')}: {args.exc_value!r}",
                level="ERROR",
            )
        except Exception:
            pass

    threading.excepthook = _safe_thread_excepthook
    threading.Thread(target=runner, daemon=True, name="SonuImmortalRunner").start()
    ui.root.report_callback_exception = _tk_exception_handler
    try:
        while not getattr(ui, "_explicit_quit", False):
            try:
                if not ui.root.winfo_exists():
                    break
                ui.root.mainloop()
                break
            except KeyboardInterrupt:
                raise
            except Exception as _ml_exc:
                log(f"[ImmortalUI] Recovered mainloop exception: {_ml_exc!r}", level="ERROR")
                time.sleep(0.25)
    except KeyboardInterrupt:
        print("\n🛑 Stopping SonuAI (Ctrl+C)...")
        ui._explicit_quit = True
        try:
            from actions.system_tray import stop as _tray_stop
            _tray_stop()
        except Exception:
            pass
        try:
            ui.root.destroy()
        except Exception:
            pass
        print("👋 Shut down cleanly. See you, sir!")


if __name__ == "__main__":
    main()
