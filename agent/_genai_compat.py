"""Minimal ``google.generativeai``-compatible facade over ``google.genai``.

agent/planner, agent/executor and agent/error_handler historically imported
the deprecated google-generativeai SDK.  That SDK (plus grpcio /
google-ai-generativelanguage) added tens of megabytes to the packaged EXE
for no functional gain.  This shim keeps the exact call shape those modules
use —

    import ... as genai
    genai.configure(api_key=...)
    model = genai.GenerativeModel(model_name=..., system_instruction=...)
    response = model.generate_content(prompt)
    text = response.text.strip()

— while routing every request through api_keys.generate_text(), which uses
the current google.genai SDK **and** multi-key quota rotation (the legacy
SDK path had none).
"""
from __future__ import annotations

from api_keys import generate_text

_DEFAULT_MODEL = "gemini-3.5-flash-lite"


def configure(api_key: str | None = None) -> None:
    """No-op: keys are resolved per-request by api_keys.next_key()."""
    return None


class GenerativeModel:
    """Drop-in for google.generativeai.GenerativeModel (used subset)."""

    def __init__(self, model_name: str | None = None,
                 system_instruction: str | None = None, **_kwargs) -> None:
        self.model_name = model_name or _DEFAULT_MODEL
        self.system_instruction = system_instruction

    def generate_content(self, contents):
        """Return a response object exposing `.text` like the legacy API."""
        return generate_text(
            self.model_name, contents,
            system_instruction=self.system_instruction,
        )
