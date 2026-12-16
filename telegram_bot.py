# telegram_bot.py
# SonuAI v1.6.0 — Multilingual Telegram Companion & Remote-Control Bot
# Supports text + voice understanding AND spoken voice replies (sendVoice).

from __future__ import annotations
from core.storage.paths import get_config_path

import asyncio
import base64
import io
import json
import re
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

try:
    import requests
    _REQUESTS = True
except ImportError:
    _REQUESTS = False

TELEGRAM_API = "https://api.telegram.org/bot{token}/{method}"
# 500 RPD free quota (vs 20 RPD on gemini-3.8-flash), with multi-model failover in api_keys
TRANSCRIBE_MODEL = "gemini-3.5-flash-lite"

_last_update = 0


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


def load_config() -> dict:
    path = get_config_path('api_keys.json')
    try:
        from core.security import keyring as _kr
        return _kr.load_json(path)
    except Exception:
        # Never bypass the keyring by handing callers encrypted credentials
        # (or potentially protected data) from the raw JSON file.
        return {}


def api_call(token: str, method: str, json_data: dict | None = None,
             params: dict | None = None, timeout: int = 40) -> dict | None:
    if not _REQUESTS or not token:
        return None
    url = TELEGRAM_API.format(token=token, method=method)
    try:
        if json_data is not None:
            resp = requests.post(url, json=json_data, timeout=timeout)
        else:
            resp = requests.get(url, params=params, timeout=timeout)
        data = resp.json()
        return data if data.get("ok") else None
    except Exception:
        return None


def get_updates(token: str, offset: int, timeout: int = 30) -> list[dict]:
    """Long-poll for new updates. Returns a list of update dicts."""
    data = api_call(token, "getUpdates",
                    params={"offset": offset, "timeout": timeout,
                            "allowed_updates": ["message", "callback_query"]},
                    timeout=timeout + 10)
    return (data or {}).get("result") or []


def send_message(token: str, chat_id, text: str, parse_mode: str = "HTML",
                 reply_markup: dict | None = None) -> dict | None:
    """Send a message (HTML by default). Returns the sent message dict (to
    grab message_id for later edits) or None on failure."""
    if not text:
        return None
    last = None
    chunks = _split_text(text)
    for i, chunk in enumerate(chunks):
        payload: dict = {"chat_id": chat_id, "text": chunk}
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup and i == len(chunks) - 1:
            payload["reply_markup"] = reply_markup
        res = api_call(token, "sendMessage", payload)
        if res is None and parse_mode:
            # Retry plain text if unescaped angle brackets broke HTML parsing
            payload.pop("parse_mode", None)
            res = api_call(token, "sendMessage", payload)
        last = res
    return last


send_text = send_message


def send_typing(token: str, chat_id) -> None:
    """Tell Telegram we're thinking (typing action bubble)."""
    api_call(token, "sendChatAction", {"chat_id": chat_id, "action": "typing"})


def send_voice_action(token: str, chat_id) -> None:
    """Tell Telegram Sonu is recording a voice message."""
    api_call(token, "sendChatAction", {"chat_id": chat_id, "action": "record_voice"})


def send_photo(token: str, chat_id, image_bytes: bytes,
               caption: str = "", parse_mode: str = "HTML") -> None:
    """Send a photograph (bytes) with an optional HTML caption."""
    if not _REQUESTS or not image_bytes:
        return
    try:
        requests.post(
            TELEGRAM_API.format(token=token, method="sendPhoto"),
            data={"chat_id": chat_id, "caption": caption[:950],
                  "parse_mode": parse_mode},
            files={"photo": ("shot.png", image_bytes, "image/png")},
            timeout=40,
        )
    except Exception:
        pass


def send_voice(token: str, chat_id, audio_bytes: bytes,
               mime: str = "audio/mpeg", filename: str = "sonu_reply.mp3",
               caption: str = "") -> bool:
    """Send a playable Telegram voice bubble (`sendVoice`), automatically
    falling back to `sendAudio` if the container requires audio player mode."""
    if not _REQUESTS or not token or not audio_bytes:
        return False
    data: dict = {"chat_id": chat_id}
    if caption:
        data["caption"] = caption[:900]
    try:
        r = requests.post(
            TELEGRAM_API.format(token=token, method="sendVoice"),
            data=data,
            files={"voice": (filename, audio_bytes, mime)},
            timeout=45,
        )
        j = r.json()
        if j.get("ok"):
            return True
    except Exception:
        pass
    try:
        data["title"] = "Sonu AI"
        r2 = requests.post(
            TELEGRAM_API.format(token=token, method="sendAudio"),
            data=data,
            files={"audio": (filename, audio_bytes, mime)},
            timeout=45,
        )
        return bool(r2.json().get("ok"))
    except Exception:
        return False


def edit_message(token: str, chat_id, message_id, text: str,
                 parse_mode: str = "HTML",
                 reply_markup: dict | None = None) -> bool:
    """Edit an already-sent message in place (the '⏳…' → final answer flow)."""
    if not text or not message_id:
        return False
    payload: dict = {"chat_id": chat_id, "message_id": message_id, "text": text[:4000]}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    ok = bool(api_call(token, "editMessageText", payload))
    if not ok and parse_mode:
        payload.pop("parse_mode", None)
        ok = bool(api_call(token, "editMessageText", payload))
    return ok


def answer_callback(token: str, callback_id: str, text: str | None = None) -> None:
    """Acknowledge an inline-button press so Telegram stops spinners."""
    payload: dict = {"callback_query_id": callback_id}
    if text:
        payload["text"] = text
    api_call(token, "answerCallbackQuery", payload)


def html_escape(text: str) -> str:
    """Escape text safely for Telegram HTML parse mode."""
    return (str(text)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;"))


def _split_text(text: str, limit: int = 3800) -> list[str]:
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    parts = []
    while text:
        cut = text[:limit]
        if len(text) > limit:
            idx = max(cut.rfind("\n"), cut.rfind(". "), cut.rfind("; "))
            if idx > limit // 2:
                cut, text = cut[:idx + 1], text[idx + 1:].lstrip()
            else:
                text = text[limit:]
        else:
            text = ""
        parts.append(cut)
    return parts


def download_file(token: str, file_id: str) -> bytes | None:
    """Download a Telegram file (e.g. a voice message) as bytes."""
    data = api_call(token, "getFile", {"file_id": file_id})
    if not data:
        return None
    path = data.get("result", {}).get("file_path")
    if not path:
        return None
    try:
        resp = requests.get(
            f"https://api.telegram.org/file/bot{token}/{path}", timeout=40)
        if resp.status_code == 200:
            return resp.content
    except Exception:
        pass
    return None


def transcribe_voice(api_key: str, audio_bytes: bytes,
                     mime_type: str = "audio/ogg") -> str:
    """Transcribe a Telegram voice note (ogg/opus/mp3/m4a) with multi-model
    failover so single-model 429 limits never break voice messages."""
    import api_keys
    from google.genai import types
    prompt = (
        "Listen carefully and transcribe this voice message accurately in "
        "its spoken language (Bangla, Hindi, English, Hinglish, or Banglish). "
        "Output ONLY the transcribed spoken words, with no extra commentary."
    )
    part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type or "audio/ogg")
    resp = api_keys.generate_with_retry(
        model=TRANSCRIBE_MODEL,
        contents=[part, prompt],
    )
    return (resp.text or "").strip()


# ── Natural Neural Voice Synthesis for Telegram Voice Replies ────────────────

_MD_STRIP_RE = re.compile(r"[`*_~#>\[\]]+")
_URL_STRIP_RE = re.compile(r"https?://\S+")


def clean_speech_text(text: str, max_chars: int = 750) -> str:
    """Clean markdown, raw URLs, and bullet noise so TTS sounds natural."""
    s = _URL_STRIP_RE.sub("", str(text or ""))
    s = re.sub(r"<[^>]+>", " ", s)
    s = _MD_STRIP_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > max_chars:
        cut = s[:max_chars]
        dot = max(cut.rfind("।"), cut.rfind("."), cut.rfind("!"), cut.rfind("?"))
        s = cut[:dot + 1] if dot > 120 else cut
    return s


def _pick_edge_neural_voice(text: str, lang_hint: str = "hi") -> str:
    """Pick the most natural neural female voice matching the reply script."""
    if re.search(r"[\u0980-\u09FF]", text):
        return "bn-BD-NabanitaNeural"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi-IN-SwaraNeural"
    lh = (lang_hint or "").lower()
    if lh.startswith("bn"):
        return "bn-BD-NabanitaNeural"
    if lh.startswith("hi"):
        return "hi-IN-SwaraNeural"
    return "en-US-AvaMultilingualNeural"


def _pcm_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


async def synthesize_voice_reply_async(
    text: str, lang_hint: str = "hi", voice_name: str = "Zephyr"
) -> tuple[bytes | None, str, str]:
    """Synthesize spoken audio for Telegram reply.
    Returns (audio_bytes, mime_type, filename) or (None, '', '').

    Tier 1: Microsoft Edge Neural TTS (`edge_tts`) — fast, free, zero API quota,
            native Bangla (`bn-BD-NabanitaNeural`), Hindi (`hi-IN-SwaraNeural`),
            and Multilingual English (`en-US-AvaMultilingualNeural`).
    Tier 2: Google Gemini Native TTS (`gemini-2.5-flash-preview-tts`, `Zephyr`).
    Strictly Cloud Neural ONLY (Zero Offline TTS, Zero Bloat).
    """
    spoken = clean_speech_text(text)
    if len(spoken) < 2:
        return None, "", ""

    # Tier 1: edge_tts Neural Voice
    try:
        import edge_tts
        nvoice = _pick_edge_neural_voice(spoken, lang_hint=lang_hint)
        comm = edge_tts.Communicate(spoken, voice=nvoice)
        mp3_chunks = bytearray()
        async for chunk in comm.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                mp3_chunks.extend(chunk["data"])
        if len(mp3_chunks) > 256:
            return bytes(mp3_chunks), "audio/mpeg", "sonu_voice.mp3"
    except Exception as e:
        print(f"[TelegramTTS] edge_tts unavailable ({e}) — trying Gemini TTS")

    # Tier 2: Gemini Native TTS
    def _gemini_tts() -> tuple[bytes | None, str, str]:
        try:
            import api_keys
            from google import genai
            from google.genai import types as gtypes
            for k in api_keys.get_all_keys():
                try:
                    client = genai.Client(api_key=k, http_options={"api_version": "v1beta"})
                    resp = client.models.generate_content(
                        model="gemini-2.5-flash-preview-tts",
                        contents=spoken,
                        config=gtypes.GenerateContentConfig(
                            response_modalities=["AUDIO"],
                            speech_config=gtypes.SpeechConfig(
                                voice_config=gtypes.VoiceConfig(
                                    prebuilt_voice_config=gtypes.PrebuiltVoiceConfig(
                                        voice_name=voice_name or "Zephyr"
                                    )
                                )
                            ),
                        ),
                    )
                    part = resp.candidates[0].content.parts[0]
                    inline = getattr(part, "inline_data", None)
                    raw = getattr(inline, "data", None)
                    if isinstance(raw, str):
                        raw = base64.b64decode(raw)
                    if raw and len(raw) > 256:
                        wav_bytes = _pcm_to_wav_bytes(raw, 24000)
                        return wav_bytes, "audio/wav", "sonu_voice.wav"
                except Exception:
                    continue
        except Exception:
            pass
        return None, "", ""

    audio_b, mime, fname = await asyncio.to_thread(_gemini_tts)
    if audio_b:
        return audio_b, mime, fname

    return None, "", ""


_ACTIVE_PAIRING_PIN: tuple[str, float] | None = None


def generate_pairing_pin(ttl_sec: float = 180.0) -> str:
    """SEC-9: Issue a 6-digit one-time pairing PIN so first-time Telegram `chat_id`
    binding cannot be hijacked by an unauthenticated stranger messaging the bot."""
    import secrets as _sec
    import time as _time
    global _ACTIVE_PAIRING_PIN
    pin = f"{_sec.randbelow(900000) + 100000:06d}"
    _ACTIVE_PAIRING_PIN = (pin, _time.monotonic() + float(ttl_sec))
    return pin


def verify_pairing_pin(candidate_text: str) -> bool:
    """Validate and consume a 6-digit pairing PIN sent from Telegram."""
    import hmac as _hmac
    import time as _time
    global _ACTIVE_PAIRING_PIN
    if _ACTIVE_PAIRING_PIN is None:
        return False
    expected_pin, exp_ts = _ACTIVE_PAIRING_PIN
    if _time.monotonic() > exp_ts:
        _ACTIVE_PAIRING_PIN = None
        return False
    m = re.search(r"\b(\d{6})\b", str(candidate_text or ""))
    if not m:
        return False
    if _hmac.compare_digest(m.group(1), expected_pin):
        _ACTIVE_PAIRING_PIN = None
        return True
    return False


def ping_bot(token: str) -> bool:
    """Verify the token works."""
    data = api_call(token, "getMe")
    return bool(data and data.get("result"))


def get_bot_info(token: str) -> dict | None:
    """Return Telegram getMe bot dict ({'username': ..., 'first_name': ..., 'id': ...}) or None."""
    tok = (token or "").strip()
    if not tok:
        return None
    data = api_call(tok, "getMe")
    if data and data.get("ok") and isinstance(data.get("result"), dict):
        return data["result"]
    return None


def detect_latest_chat_id(token: str, required_pin: str = "") -> tuple[str | None, str | None]:
    """Inspect recent updates for `token` and return (chat_id_str, sender_label)
    from the newest message. If `required_pin` is set (SEC-9), only accepts a message
    containing that exact 6-digit pairing PIN."""
    tok = (token or "").strip()
    if not tok:
        return None, None
    data = api_call(tok, "getUpdates", params={"timeout": 1})
    if not data or not isinstance(data.get("result"), list):
        return None, None
    for upd in reversed(data["result"]):
        msg = upd.get("message") or upd.get("edited_message") or {}
        if required_pin:
            txt_m = str(msg.get("text") or "").strip()
            if required_pin not in txt_m:
                continue
        chat = msg.get("chat") or {}
        cid = chat.get("id")
        if cid is not None:
            who = (
                chat.get("username")
                or chat.get("first_name")
                or chat.get("title")
                or str(cid)
            )
            return str(cid), str(who)
    return None, None


BOT_COMMANDS = [
    {"command": "start",       "description": "Start Sonu AI & show quick menu"},
    {"command": "help",        "description": "Help & command examples"},
    {"command": "status",      "description": "Check Sonu AI live status"},
    {"command": "voicereply",  "description": "Toggle voice replies ON or OFF"},
    {"command": "mode",        "description": "Switch companion mode"},
    {"command": "mute",        "description": "Mute PC microphone"},
    {"command": "unmute",      "description": "Unmute PC microphone"},
    {"command": "screenshot",  "description": "Capture & send PC screenshot"},
]


def set_bot_commands(token: str) -> bool:
    """Register the /-command list in Telegram's bot menu (setMyCommands)."""
    data = api_call(token, "setMyCommands",
                    {"commands": BOT_COMMANDS})
    return bool(data and data.get("ok"))


def mark_read(token: str, offset: int):
    """Confirm an update offset so Telegram stops re-delivering it."""
    api_call(token, "getUpdates", params={"offset": offset, "timeout": 1})
