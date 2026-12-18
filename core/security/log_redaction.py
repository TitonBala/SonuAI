"""Central privacy filters for persistent diagnostic logs.

Console output can remain detailed for the active session. Persistent logs use
metadata-only entries by default; structured event fields are redacted here as
an additional defense against accidental secret or personal-data capture.
"""
from __future__ import annotations

import re
from typing import Any


_SENSITIVE_FIELD_RE = re.compile(
    r"(?:api.?key|access.?token|auth.?token|refresh.?token|password|passwd|"
    r"secret|pair.?token|pair.?id|nonce|authorization|cookie|prompt|query|"
    r"request|response|content|text|message|body|payload|result|args|url|uri|"
    r"transcript|email|address|memory|clipboard)",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
_CREDENTIAL_RE = re.compile(
    r"(?i)(\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|refresh[_-]?token|"
    r"pair[_-]?token|pair[_-]?id|secret(?:[_-]?key|[_-]?hex)?|password|passwd|"
    r"authorization|cookie|nonce)\b\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;&]+)"
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_GOOGLE_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")
_OPENAI_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")


def redact_text(value: Any) -> str:
    """Remove URLs, common credential forms and known API-key formats from text."""
    text = str(value or "")
    text = _URL_RE.sub("[URL REDACTED]", text)
    text = _CREDENTIAL_RE.sub(r"\1[REDACTED]", text)
    text = _BEARER_RE.sub("Bearer [REDACTED]", text)
    text = _GOOGLE_KEY_RE.sub("[API KEY REDACTED]", text)
    text = _OPENAI_KEY_RE.sub("[API KEY REDACTED]", text)
    return text


def redact_fields(value: Any, *, key: str = "", depth: int = 0) -> Any:
    """Recursively omit content-bearing fields and redact secret-like values."""
    if depth > 16:
        return "[nested data omitted]"
    if key and _SENSITIVE_FIELD_RE.search(str(key)):
        return "***"
    if isinstance(value, dict):
        return {
            str(k): redact_fields(v, key=str(k), depth=depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_fields(item, depth=depth + 1) for item in value[:256]]
    if isinstance(value, str):
        return redact_text(value[:4096])
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_text(value)
