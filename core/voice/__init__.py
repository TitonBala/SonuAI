"""Offline voice engine: ear (tinyasr ASR) + mouth (piper / tiny-swara TTS).

Everything here is optional at runtime: when model assets or native
libraries are absent (dev checkouts), every entry point degrades to
``None``/``False`` instead of raising, so the online Gemini Live path is
never affected.
"""

from .emotion_profiles import (
    CHARACTER_PITCH_PCT,
    CHARACTER_SPEED,
    PROFILES,
    pitch_shift_samples,
    profile_params,
    resolve_profile,
    shape_waveform,
)

__all__ = [
    "CHARACTER_PITCH_PCT",
    "CHARACTER_SPEED",
    "PROFILES",
    "pitch_shift_samples",
    "profile_params",
    "resolve_profile",
    "shape_waveform",
]
