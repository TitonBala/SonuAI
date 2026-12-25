"""Dual-provider router — Google (default) + optional Groq agent-brain.

Architecture (v2 demo, user-approved):
    Senses  → Google Gemini  : voice, vision, inline turn text  (always)
    Brain   → Groq (opt-in)  : plan, agent_text heavy workloads (toggle)
    Body    → local          : all 55 tools, memory, UI — never via API

Zero-harm guarantee: default config routes EVERYTHING to Google, exactly
as before this module existed.  Groq only activates when the user saves
a Groq API key (gsk_…) AND flips Settings → "Agent brain" to Groq.

config/providers.json:
    {
      "agent_brain": "google",          # "google" | "groq"
      "gemini_text_model": "gemini-3.8-flash",
      "groq_api_key": "",
      "groq_model": "openai/gpt-oss-120b",
      "groq_base_url": "https://api.groq.com/openai/v1/chat/completions"
    }
"""
from __future__ import annotations
from core.storage.paths import get_config_path

import copy
import json
import threading
import urllib.error
import urllib.request
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

# ── paths ──────────────────────────────────────────────────────────────
def get_base_dir() -> Path:
    import sys
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


CONFIG_PATH = get_config_path('providers.json')

DEFAULTS = {
    "agent_brain": "google",       # google | groq
    "gemini_text_model": "gemini-3.8-flash",
    "groq_api_key": "",
    # NOTE: llama-3.3-70b-versatile was RETIRED by Groq on 2026-08-16
    # (enterprise-only).  The current free catalog (2026-12) is the
    # gpt-oss family + qwen3.8 — see GROQ_MODELS below.
    "groq_model": "openai/gpt-oss-120b",
    "groq_base_url": "https://api.groq.com/openai/v1/chat/completions",
    # Scoped build-team settings + live audio preferences persisted here
    "project_provider": "",
    "project_api_key": "",
    "project_base_url": "",
    "project_model": "",
    "barge_sensitivity": "standard",
    "voice_fast_handoff": True,
}

# ── free-model catalogs (Settings dropdowns) ───────────────────────────
# Groq free catalog as of 2026-12 (console.groq.com/models).
# Groq retires models with little notice — entries removed there stop
# working, so keep this list short and current.
GROQ_MODELS = (
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-safeguard-20b",
)
# Gemini text models that are FREE on the Gemini API (2026-12).
# Voice/vision stay on the live-preview model — this list is only for
# agent/Telegram text work (never the Live session).
GEMINI_TEXT_MODELS = (
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
)
# Groq shutdowns announced through 2026-12 → current free replacements.
_RETIRED_GROQ_MODELS = {
    "llama-3.3-70b-versatile":       "openai/gpt-oss-120b",   # 2026-08-16
    "llama-3.1-8b-instant":          "openai/gpt-oss-20b",    # 2026-08-16
    "qwen/qwen3-32b":                "openai/gpt-oss-120b",   # 2026-07-17
    "qwen/qwen3.6-27b":              "qwen/qwen3.8-27b",      # 2026-09-14
    "meta-llama/llama-4-scout-17b-16e-instruct": "openai/gpt-oss-120b",
    "meta-llama/llama-4-maverick-17b-128e-instruct": "openai/gpt-oss-120b",
    "moonshotai/kimi-k2-instruct-0905": "openai/gpt-oss-120b",
    "groq/compound":                 "openai/gpt-oss-120b",
    "groq/compound-mini":            "openai/gpt-oss-120b",
    "gemma2-9b-it":                  "openai/gpt-oss-20b",
}


def migrate_groq_model(model: str) -> str:
    """Map a retired Groq model id to its current free replacement."""
    m = (model or "").strip()
    return _RETIRED_GROQ_MODELS.get(m, m)

# Workload kinds — voice/vision NEVER leave Google (latency + Live session).
GOOGLE_ONLY_KINDS = ("voice", "vision", "inline")
BRAIN_KINDS = ("plan", "agent_text")
ALL_KINDS = GOOGLE_ONLY_KINDS + BRAIN_KINDS

_VALID_BRAINS = ("google", "groq")


# ── config ─────────────────────────────────────────────────────────────
def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        if CONFIG_PATH.exists():
            from core.security import keyring as _kr
            raw = _kr.load_json(CONFIG_PATH)
            if isinstance(raw, dict):
                # migrate legacy xAI-grok keys if present
                if "grok_api_key" in raw and "groq_api_key" not in raw:
                    raw["groq_api_key"] = raw.pop("grok_api_key")
                if "grok_model" in raw and "groq_model" not in raw:
                    raw["groq_model"] = raw.pop("grok_model")
                if "grok_base_url" in raw and "groq_base_url" not in raw:
                    raw["groq_base_url"] = raw.pop("grok_base_url")
                cfg.update({k: v for k, v in raw.items() if k in DEFAULTS})
    except Exception as e:
        print(f"[Providers] ⚠️ config read failed ({e}) — using defaults")
    if cfg.get("agent_brain") not in _VALID_BRAINS:
        cfg["agent_brain"] = "google"
    # migrate retired Groq models to their current free replacements
    cfg["groq_model"] = migrate_groq_model(cfg.get("groq_model"))
    if not cfg.get("gemini_text_model"):
        cfg["gemini_text_model"] = DEFAULTS["gemini_text_model"]
    return cfg


def save_config(cfg: dict) -> dict:
    """Merge-write known keys; returns the stored config."""
    from core.security import keyring as _kr
    # Detect an undecryptable protected file before load_config's safe-default
    # fallback, so saving unrelated preferences cannot overwrite those secrets.
    if CONFIG_PATH.exists():
        _kr.load_json(CONFIG_PATH)
    merged = load_config()
    for k in DEFAULTS:
        if k in cfg and cfg[k] is not None:
            merged[k] = cfg[k]
    if merged.get("agent_brain") not in _VALID_BRAINS:
        merged["agent_brain"] = "google"
    # Fail closed: if DPAPI or private file storage fails, do not write the
    # provider keys as plaintext. Let the Settings caller report the failure.
    _kr.save_json(CONFIG_PATH, merged)
    return merged


def set_brain(brain: str) -> dict:
    return save_config({"agent_brain": brain if brain in _VALID_BRAINS else "google"})


def set_grok_key(key: str, model: str | None = None) -> dict:
    """Save Groq API key + model (legacy name kept for call sites)."""
    patch = {"groq_api_key": (key or "").strip()}
    if model:
        patch["groq_model"] = model.strip()
    return save_config(patch)


set_groq_key = set_grok_key


def get_gemini_text_model() -> str:
    """Configured free Gemini text model (agent/Telegram text work).

    NEVER used for the Live voice session — that stays on the
    live-preview model so voice can never break.
    """
    return load_config().get("gemini_text_model") or DEFAULTS["gemini_text_model"]


def groq_configured(cfg: Optional[dict] = None) -> bool:
    cfg = cfg or load_config()
    return bool(cfg.get("groq_api_key"))


# backward-compatible alias
grok_configured = groq_configured


# ── router ─────────────────────────────────────────────────────────────
def route(kind: str) -> str:
    """Return the provider for a workload kind.

    - voice / vision / inline  → always "google" (never Grok)
    - plan / agent_text        → "groq" only when toggle ON + key saved
    - unknown kind             → "google" (safe default)
    """
    if kind in GOOGLE_ONLY_KINDS:
        return "google"
    if kind in BRAIN_KINDS:
        cfg = load_config()
        if cfg.get("agent_brain") == "groq" and cfg.get("groq_api_key"):
            return "groq"
    return "google"


# ── Grok client (OpenAI-compatible chat completions) ──────────────────
class _TextResp:
    """Response shim exposing `.text` like google.genai responses."""
    def __init__(self, text: str, raw: Optional[dict] = None):
        self.text = text
        self.raw = raw or {}


class _GrokError(RuntimeError):
    pass


# ── provider usage metrics (content-free; used by footer/diagnostics) ──
_USAGE_KIND: ContextVar[str] = ContextVar("sonuai_provider_usage_kind", default="other")
_STATS_LOCK = threading.Lock()


def _utc_day() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _empty_stats() -> dict:
    return {
        "calls": 0,
        "tokens": 0,
        "estimated_tokens": 0,
        "by_provider": {},
        "by_kind": {},
        "by_model": {},
        "daily": {"day": _utc_day(), "calls": 0, "tokens": 0, "estimated_tokens": 0},
    }


STATS = _empty_stats()


def current_usage_kind() -> str:
    """Internal context label propagated into provider SDK retry/fallback calls."""
    return _USAGE_KIND.get()


def get_stats() -> dict:
    """Return a content-free snapshot; prompt text and credentials are never recorded."""
    with _STATS_LOCK:
        return copy.deepcopy(STATS)


def reset_stats() -> None:
    """Reset in-memory counters (tests/support diagnostics only)."""
    with _STATS_LOCK:
        STATS.clear()
        STATS.update(_empty_stats())


def _usage_tokens(response) -> int | None:
    """Read common Google/Groq usage shapes without retaining response content."""
    usage = None
    if isinstance(response, dict):
        usage = response.get("usage") or response.get("usageMetadata") or response.get("usage_metadata")
        if not isinstance(usage, dict):
            usage = None
    else:
        usage = getattr(response, "usage_metadata", None) or getattr(response, "usage", None)
    if isinstance(usage, dict):
        for key in ("total_tokens", "totalTokenCount", "total_token_count"):
            try:
                value = int(usage.get(key) or 0)
                if value > 0:
                    return value
            except (TypeError, ValueError):
                pass
    else:
        for key in ("total_token_count", "total_tokens", "totalTokenCount"):
            try:
                value = int(getattr(usage, key, 0) or 0)
                if value > 0:
                    return value
            except (TypeError, ValueError):
                pass
    return None


def _record_stats(resp=None, chars: int = 0, *, provider: str = "google",
                  kind: str | None = None, model: str | None = None) -> None:
    """Record provider/task counters, separating reported usage from estimates.

    Only aggregate metadata is retained: prompt, response content, keys, URLs,
    and image/frame data are never copied into the stats store.
    """
    reported = _usage_tokens(resp)
    estimated = reported is None
    try:
        output_chars = max(0, int(chars))
    except (TypeError, ValueError, OverflowError):
        output_chars = 0
    tokens = max(1, output_chars // 4) if estimated else reported
    provider_name = str(provider or "unknown").strip().lower()[:32] or "unknown"
    kind_name = str(kind or current_usage_kind() or "other").strip().lower()[:48] or "other"
    model_name = str(model or "unknown").strip().lower()[:96] or "unknown"
    day = _utc_day()
    with _STATS_LOCK:
        # Preserve compatibility with integrations that may have replaced the
        # old two-key STATS mapping during runtime or in a test fixture.
        for key, value in _empty_stats().items():
            STATS.setdefault(key, value)
        STATS["calls"] += 1
        STATS["tokens"] += tokens
        if estimated:
            STATS["estimated_tokens"] += tokens
        daily = STATS["daily"]
        if daily.get("day") != day:
            daily = {"day": day, "calls": 0, "tokens": 0, "estimated_tokens": 0}
            STATS["daily"] = daily
        daily["calls"] += 1
        daily["tokens"] += tokens
        if estimated:
            daily["estimated_tokens"] += tokens
        for group_name, bucket_name in (
            ("by_provider", provider_name),
            ("by_kind", kind_name),
            ("by_model", model_name),
        ):
            group = STATS[group_name]
            bucket = group.setdefault(bucket_name, {"calls": 0, "tokens": 0, "estimated_tokens": 0})
            bucket["calls"] += 1
            bucket["tokens"] += tokens
            if estimated:
                bucket["estimated_tokens"] += tokens


def grok_chat(contents, system_instruction: Optional[str] = None,
              model: Optional[str] = None, timeout: float = 60.0,
              workload_kind: str | None = None) -> _TextResp:
    """Single-turn text generation via Groq chat-completions API.

    Groq is OpenAI-compatible: POST {base}/chat/completions with
    Authorization: Bearer gsk_…  (`contents` may be a string or a list
    of message dicts).  Raises on failure — callers decide fallback.
    """
    cfg = load_config()
    key = (cfg.get("groq_api_key") or "").strip()
    if not key:
        raise _GrokError("No Groq API key configured")
    url = (cfg.get("groq_base_url") or DEFAULTS["groq_base_url"]).strip()
    mdl = (model or cfg.get("groq_model") or DEFAULTS["groq_model"]).strip()

    messages = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})
    if isinstance(contents, str):
        messages.append({"role": "user", "content": contents})
    elif isinstance(contents, (list, tuple)):
        for c in contents:
            if isinstance(c, dict) and "role" in c:
                messages.append(c)
            else:
                messages.append({"role": "user", "content": str(c)})
    else:
        messages.append({"role": "user", "content": str(contents)})

    payload = json.dumps({
        "model": mdl,
        "messages": messages,
        "temperature": 0.2,
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        raise _GrokError(f"Groq HTTP {e.code}: {body}") from e
    except Exception as e:
        raise _GrokError(f"Groq request failed: {e}") from e

    try:
        text = data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as e:
        raise _GrokError(f"Unexpected Groq response shape: {e}") from e
    _record_stats(data, chars=len(text), provider="groq",
                  kind=workload_kind or current_usage_kind(), model=mdl)
    return _TextResp(text, raw=data)


# ── unified brain entry-point ──────────────────────────────────────────
def brain_generate(kind: str, model: str, contents,
                   system_instruction: Optional[str] = None):
    """Generate text for a brain workload, honouring the router.

    - route == "google" → api_keys.generate_text (unchanged legacy path)
    - route == "groq"   → Groq; on ANY failure fall back to Google so the
                          agent never stalls (zero-harm fallback).
    Returns an object with `.text`.
    """
    token = _USAGE_KIND.set(str(kind or "other"))
    try:
        if route(kind) == "groq":
            try:
                return grok_chat(
                    contents,
                    system_instruction=system_instruction,
                    workload_kind=kind,
                )
            except Exception as e:
                print(f"[Providers] ⚠️ Groq {kind} failed → Google fallback: {e}")
        from api_keys import generate_text
        return generate_text(model, contents, system_instruction=system_instruction)
    finally:
        _USAGE_KIND.reset(token)


def status_summary() -> dict:
    """Compact status for Settings / diagnostics."""
    cfg = load_config()
    return {
        "agent_brain": cfg.get("agent_brain", "google"),
        "groq_configured": groq_configured(cfg),
        "groq_model": cfg.get("groq_model", ""),
        "voice_vision": "google (always)",
        "plan_route": route("plan"),
        "agent_text_route": route("agent_text"),
    }
