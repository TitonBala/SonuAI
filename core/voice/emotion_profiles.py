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

# Pitch percentages stay SMALL on purpose (user directive: the offline
# voice must sound like a natural sweet female voice, never robotic).
# Waveform pitch shifting is an artefact-prone post-process, so profiles
# lean on the voice's own prosody (length_scale / native pitch controls)
# and only nudge pitch; shape_waveform skips shifting entirely below
# ±2% (see PITCH_DEAD_ZONE_PCT).
PROFILES: dict[str, dict] = {
    "happy": {"speed": 1.10, "pitch_pct": 6.0, "pause_scale": 0.85, "volume": 1.05, "pitch_range": 1.12},
    "romantic": {"speed": 0.94, "pitch_pct": 2.0, "pause_scale": 1.25, "volume": 1.0, "pitch_range": 0.95},
    "calm": {"speed": 0.98, "pitch_pct": 0.0, "pause_scale": 1.05, "volume": 1.0, "pitch_range": 1.0},
    "angry": {"speed": 1.14, "pitch_pct": 4.0, "pause_scale": 0.75, "volume": 1.12, "pitch_range": 1.15},
    "sulky": {"speed": 0.92, "pitch_pct": -4.0, "pause_scale": 1.5, "volume": 0.92, "pitch_range": 0.85},
    "sad": {"speed": 0.90, "pitch_pct": -5.0, "pause_scale": 1.4, "volume": 0.92, "pitch_range": 0.9},
}

# |pitch| below this (percent) returns the pristine voice untouched —
# resampling for a 1-2% nudge only adds robotic buzz (user report).
PITCH_DEAD_ZONE_PCT = 2.0

# Per-character offsets applied on top of the mood profile. Female base
# voices for everyone (the app's single-voice design); bestfriend is
# lowered for a distinct, gruffer feel. Bengali tiny-swara additionally
# has a native male voice (BM) used for bestfriend.
CHARACTER_PITCH_PCT: dict[str, float] = {
    "girlfriend": 2.0,
    "sister": 1.0,
    "daughter": 5.0,
    "bestfriend": -6.0,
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
    """Shift pitch by band-limited (FFT) resampling. pct > 0 raises pitch.

    The previous linear-interpolation resampler (np.interp) aliased badly
    and was the main reason offline speech sounded robotic/buzzy. FFT
    resampling truncates/zero-pads the spectrum instead — a clean sinc
    interpolation. Shifts inside the dead-zone return the input untouched
    so the natural bundled voice is never mangled for tiny nudges.
    """
    if samples is None or not pct:
        return samples
    pct = float(pct)
    if abs(pct) < PITCH_DEAD_ZONE_PCT:
        return samples
    arr = np.asarray(samples, dtype=np.float64).ravel()
    if arr.size == 0:
        return arr.astype(np.float32)
    ratio = 1.0 + pct / 100.0
    if ratio <= 0:
        return arr.astype(np.float32)
    n_out = int(round(arr.size / ratio))
    if n_out <= 0 or n_out == arr.size:
        return arr.astype(np.float32)
    try:
        # Short crossfade-free FFT resample; zero-pad ends to soften the
        # periodic-boundary click.
        spec = np.fft.rfft(arr)
        out_spec = np.zeros(n_out // 2 + 1, dtype=np.complex128)
        keep = min(spec.size, out_spec.size)
        out_spec[:keep] = spec[:keep]
        out = np.fft.irfft(out_spec, n=n_out)
        # Normalise away any FFT gain drift on partial-band copies.
        if arr.size:
            in_peak = float(np.max(np.abs(arr))) or 1.0
            out_peak = float(np.max(np.abs(out))) if out.size else 0.0
            if out_peak > 0:
                out = out * (in_peak / out_peak)
        return out.astype(np.float32)
    except Exception:
        return arr.astype(np.float32)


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
