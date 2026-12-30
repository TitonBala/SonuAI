"""Emotion → offline-TTS shaping profiles.

The app's mood/mode system (``main.py`` ``_MOOD_DELIVERY`` /
``_delivery_direction``) stays the source of truth for character and mood.
This module translates that (mode, mood) pair into concrete prosody
shaping for the offline engines: speaking rate (speed), pitch shift,
pause scale and volume.

Profiles:
- ``happy``    (mood=playful)
- ``romantic`` (mood=romantic)
- ``calm``     (mood=calm, default)
- ``angry``    (mood=strict/angry — রাগ)
- ``sulky``    (calm + girlfriend/sister — অভিমান)
- ``sad``      (mood=sad, extended)

Pitch shaping is ±12% max to avoid chipmunk artefacts; tiny-swara also
receives native ``pitch_shift``/``speed`` inputs, piper receives
``length_scale`` and the waveform is pitch-shifted afterwards.
"""

from __future__ import annotations

import numpy as np

PROFILES: dict[str, dict] = {
    "happy": {"speed": 1.12, "pitch_pct": 12.0, "pause_scale": 0.8, "volume": 1.05, "pitch_range": 1.15},
    "romantic": {"speed": 0.92, "pitch_pct": 5.0, "pause_scale": 1.3, "volume": 0.95, "pitch_range": 0.9},
    "calm": {"speed": 0.95, "pitch_pct": 2.0, "pause_scale": 1.1, "volume": 1.0, "pitch_range": 1.0},
    "angry": {"speed": 1.18, "pitch_pct": 8.0, "pause_scale": 0.7, "volume": 1.15, "pitch_range": 1.2},
    "sulky": {"speed": 0.88, "pitch_pct": -8.0, "pause_scale": 1.6, "volume": 0.9, "pitch_range": 0.8},
    "sad": {"speed": 0.85, "pitch_pct": -10.0, "pause_scale": 1.5, "volume": 0.9, "pitch_range": 0.85},
}

# Per-character offsets applied on top of the mood profile. Female base
# voices for everyone (the app's single-voice design); bestfriend is
# lowered for a distinct, gruffer feel. Bengali tiny-swara additionally
# has a native male voice (BM) used for bestfriend.
CHARACTER_PITCH_PCT: dict[str, float] = {
    "girlfriend": 4.0,
    "sister": 2.0,
    "daughter": 10.0,
    "bestfriend": -10.0,
}
CHARACTER_SPEED: dict[str, float] = {
    "daughter": 1.05,
    "bestfriend": 1.05,
}


def resolve_profile(mode: str, mood: str) -> str:
    """Map the app's (mode, mood) to an offline emotion profile name."""
    m = str(mood or "").strip().lower()
    md = str(mode or "").strip().lower()
    if m == "playful" or m == "happy":
        return "happy"
    if m == "romantic":
        return "romantic"
    if m in ("strict", "angry"):
        return "angry"
    if m == "sad":
        return "sad"
    if m == "sulky":
        return "sulky"
    if m == "calm" and md in ("girlfriend", "sister"):
        return "sulky"
    return "calm"


def profile_params(name: str) -> dict:
    return dict(PROFILES.get(str(name or "").strip().lower(), PROFILES["calm"]))


def semitones_for_pct(pct: float) -> float:
    """Convert a pitch percentage to semitones (tiny-swara pitch_shift unit)."""
    if not pct:
        return 0.0
    import math

    return 12.0 * math.log2(1.0 + float(pct) / 100.0)


def pitch_shift_samples(samples, pct: float):
    """Shift pitch by resampling. pct > 0 raises pitch (shorter output)."""
    if samples is None or not pct:
        return samples
    arr = np.asarray(samples, dtype=np.float32).ravel()
    if arr.size == 0:
        return arr
    ratio = 1.0 + float(pct) / 100.0
    if ratio <= 0:
        return arr
    n = int(arr.size / ratio)
    if n <= 0:
        return arr
    xp = np.linspace(0, arr.size - 1, n)
    return np.interp(xp, np.arange(arr.size), arr).astype(np.float32)


def shape_waveform(samples, params: dict, extra_pitch_pct: float = 0.0):
    """Apply pitch shift + volume + peak limiting to a mono float waveform."""
    if samples is None:
        return None
    out = pitch_shift_samples(samples, float(params.get("pitch_pct", 0.0)) + float(extra_pitch_pct or 0.0))
    if out is None:
        return None
    out = np.asarray(out, dtype=np.float32).ravel()
    vol = float(params.get("volume", 1.0) or 1.0)
    if vol != 1.0:
        out = out * vol
    if out.size:
        peak = float(np.max(np.abs(out)))
        if peak > 0.95:
            out = out * (0.95 / peak)
    return out


def sentence_silence_seconds(profile_name: str, base: float = 0.15) -> float:
    return base * float(profile_params(profile_name).get("pause_scale", 1.0))
