from core.storage.paths import get_config_path
# actions/translate.py
# SonuAI — translate text between the THREE allowed languages (hi | en | bn)
# LANGUAGE POLICY: no other source/target language is ever accepted.

import sys
from pathlib import Path


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


CONFIG_PATH = get_config_path('api_keys.json')
MODEL = "gemini-3.8-flash"

# The ONLY languages this assistant may touch.
ALLOWED_ALIASES = {
    # Hindi
    "hi": "hi", "hindi": "hi", "हिन्दी": "hi", "हिंदी": "hi", "हिन्दी": "hi",
    "hindustani": "hi",
    # English
    "en": "en", "eng": "en", "english": "en",
    # Bengali
    "bn": "bn", "ben": "bn", "bengali": "bn", "bangla": "bn",
    "বাংলা": "bn", "beng": "bn",
}
CANON_NAMES = {"hi": "Hindi", "en": "English", "bn": "Bengali"}


def _normalize_lang(value: str) -> str:
    return ALLOWED_ALIASES.get(str(value or "").strip().lower(), "")


def _get_api_key() -> str:
    from api_keys import next_key
    return next_key()


def translate_action(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Translate text — only between Hindi, English and Bengali."""
    params = parameters or {}
    text   = str(params.get("text", "")).strip()
    target_raw = str(params.get("to", params.get("target", ""))).strip()
    source_raw = str(params.get("from", "")).strip()

    if not text:
        return "What text should I translate, sir?"

    target = _normalize_lang(target_raw) or _normalize_lang("en")
    # Empty target defaults to English (legacy behaviour) — but an explicit
    # unsupported language is refused outright.
    if target_raw and not _normalize_lang(target_raw):
        return ("I can only translate between Hindi, English and Bengali "
                "(हिन्दी · English · বাংলা). No other language, sir.")
    if source_raw and not _normalize_lang(source_raw):
        return ("I can only work with Hindi, English and Bengali "
                "(हिन्दी · English · বাংলা) — other languages are not supported.")

    target_name = CANON_NAMES[target]
    src_clause = ""
    if source_raw:
        src_clause = f" (it is originally in {CANON_NAMES[_normalize_lang(source_raw)]})"

    prompt = (
        f"Translate the following text into {target_name}"
        + (src_clause if src_clause else " (detect the source language yourself)")
        + ". Only Hindi, English or Bengali are involved. "
        "Output ONLY the translation, nothing else.\n\n"
        f"TEXT:\n{text}"
    )
    from google import genai
    client = genai.Client(api_key=_get_api_key())
    try:
        resp = client.models.generate_content(
            model=MODEL, contents=prompt)
        return (resp.text or "").strip() or "Translation failed, sir."
    except Exception as e:
        return f"Translation failed: {e}"
