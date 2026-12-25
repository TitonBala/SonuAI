"""Mood-Locked Multi-Instrument Procedural Music Composer (`v2.1.1`).

Eliminates generic/random sine drones! Analyzes the exact project brief & mood and
synthesizes a musically coherent, multi-instrument soundtrack (acoustic piano arpeggios,
expressive bansuri/flute vibrato, bowed strings, or 124-BPM dance kick/clap/bass/pluck)
whose exact `bpm` & beat grid drive the Video Animation Engine in frame-accurate sync.
"""
from __future__ import annotations

import math
from typing import Any, Tuple


MUSIC_PROFILES: dict[str, dict[str, Any]] = {
    "upbeat_dance": {
        "bpm": 124.0,
        "style": "upbeat_dance",
        "chords": [
            (220.00, 261.63, 329.63, 440.00),  # Am
            (174.61, 220.00, 261.63, 349.23),  # F
            (130.81, 196.00, 261.63, 329.63),  # C
            (196.00, 246.94, 293.66, 392.00),  # G
        ],
        "melody": [440.0, 523.25, 659.25, 587.33, 523.25, 659.25, 783.99, 659.25],
    },
    "romantic_tender": {
        "bpm": 74.0,
        "style": "romantic_tender",
        "chords": [
            (174.61, 220.00, 261.63, 329.63),  # Fmaj7
            (220.00, 261.63, 329.63, 392.00),  # Am7
            (146.83, 220.00, 261.63, 349.23),  # Dm7
            (130.81, 196.00, 246.94, 329.63),  # Cmaj7
        ],
        "melody": [523.25, 587.33, 659.25, 698.46, 659.25, 587.33, 523.25, 440.00],
    },
    "emotional_poetic": {
        "bpm": 64.0,
        "style": "emotional_poetic",
        "chords": [
            (146.83, 220.00, 261.63, 349.23),  # Dm7
            (116.54, 174.61, 233.08, 293.66),  # Bbmaj7
            (174.61, 220.00, 261.63, 349.23),  # F
            (164.81, 207.65, 246.94, 329.63),  # E7sus/A
        ],
        "melody": [587.33, 523.25, 466.16, 440.00, 392.00, 440.00, 523.25, 440.00],
    },
    "cinematic_epic": {
        "bpm": 92.0,
        "style": "cinematic_epic",
        "chords": [
            (130.81, 196.00, 261.63, 311.13),  # Cm
            (103.83, 155.56, 207.65, 261.63),  # Ab
            (155.56, 233.08, 311.13, 392.00),  # Eb
            (196.00, 246.94, 293.66, 392.00),  # G
        ],
        "melody": [261.63, 311.13, 392.00, 523.25, 466.16, 392.00, 349.23, 392.00],
    },
    "corporate_tech": {
        "bpm": 106.0,
        "style": "corporate_tech",
        "chords": [
            (164.81, 246.94, 329.63, 415.30),  # E
            (246.94, 311.13, 369.99, 493.88),  # B
            (277.18, 329.63, 415.30, 493.88),  # C#m7
            (220.00, 277.18, 329.63, 440.00),  # Aadd9
        ],
        "melody": [659.25, 739.99, 830.61, 659.25, 987.77, 830.61, 739.99, 659.25],
    },
    "calm_devotional": {
        "bpm": 68.0,
        "style": "calm_devotional",
        "chords": [
            (130.81, 196.00, 261.63, 329.63),
            (146.83, 220.00, 293.66, 392.00),
            (174.61, 261.63, 329.63, 440.00),
            (130.81, 196.00, 261.63, 392.00),
        ],
        "melody": [261.63, 293.66, 329.63, 392.00, 440.00, 392.00, 329.63, 261.63],
    },
}


def classify_video_music_profile(brief_text: str, mood_hint: str = "") -> str:
    """Strictly match the musical score to the video's subject & emotional tone (NEVER random!)."""
    low = f"{brief_text or ''} {mood_hint or ''}".lower()

    if any(k in low for k in (
        "dance", "party", "upbeat", "energetic", "celebration", "festival", "club", "beat",
        "fun", "happy", "joyful", "নাচ", "ড্যান্স", "উৎসব", "আনন্দ", "পার্টি",
    )):
        return "upbeat_dance"

    if any(k in low for k in (
        "sad", "emotional", "tear", "rain", "memory", "nostalgic", "heartbreak", "missing",
        "বিরহ", "কষ্ট", "বৃষ্টি", "স্মৃতি", "আবেগ", "দুঃখ",
    )):
        return "emotional_poetic"

    if any(k in low for k in (
        "epic", "action", "trailer", "adventure", "hero", "gaming", "war", "cinematic",
        "অ্যাকশন", "ট্রেলার", "সিনেমাটিক",
    )):
        return "cinematic_epic"

    if any(k in low for k in (
        "tech", "portfolio", "startup", "business", "corporate", "product", "app", "modern",
        "website", "প্রযুক্তি", "বিজনেস", "পোর্টফোলিও",
    )):
        return "corporate_tech"

    if any(k in low for k in (
        "calm", "peace", "meditation", "nature", "prayer", "morning", "sunrise",
        "শান্ত", "প্রকৃতি", "সকাল", "ধ্যান",
    )):
        return "calm_devotional"

    if any(k in low for k in (
        "romantic", "love", "affection", "couple", "wedding", "heart", "tender", "valentine",
        "ভালোবাসা", "প্রেম", "রোমান্টিক", "প্রিয়",
    )) or "romantic" in (mood_hint or "").lower():
        return "romantic_tender"

    return "cinematic_epic"


def compose_mood_matched_music(
    duration_sec: float,
    sample_rate: int = 24000,
    brief_text: str = "",
    mood_hint: str = "",
) -> Tuple[Any, dict[str, Any]]:
    """Synthesize a rich, mood-locked multi-instrument float32 soundtrack `[-1.0, 1.0]`
    plus beat metadata (`profile`, `bpm`, `beat_sec`)."""
    import numpy as np

    prof_key = classify_video_music_profile(brief_text, mood_hint)
    prof = MUSIC_PROFILES[prof_key]
    bpm = float(prof["bpm"])
    beat_sec = 60.0 / bpm
    n = max(1, int(round(duration_sec * sample_rate)))
    t = np.arange(n, dtype=np.float32) / float(sample_rate)

    chords = prof["chords"]
    melody = prof["melody"]
    bar_sec = beat_sec * 4.0

    # 1. Warm Harmonic Pad / Strings Layer (4-bar chord progression repeating cleanly)
    pad = np.zeros(n, dtype=np.float32)
    bar_indices = (t / bar_sec).astype(np.int32)
    bar_phase = (t % bar_sec) / bar_sec
    swell = np.sin(np.pi * np.clip(bar_phase, 0.0, 1.0)) ** 0.55

    for c_idx, (f1, f2, f3, f4) in enumerate(chords):
        mask = (bar_indices % len(chords)) == c_idx
        if not np.any(mask):
            continue
        tm = t[mask]
        # Rich warm string harmonics (fundamental + soft octave + fifth)
        wave_c = (
            0.30 * np.sin(2.0 * math.pi * f1 * tm)
            + 0.22 * np.sin(2.0 * math.pi * f2 * tm)
            + 0.19 * np.sin(2.0 * math.pi * f3 * tm)
            + 0.15 * np.sin(2.0 * math.pi * f4 * tm)
            + 0.07 * np.sin(4.0 * math.pi * f2 * tm)
        )
        pad[mask] = wave_c * swell[mask]

    # 2. Lead Instrument / Arpeggio Layer (matched to exact style!)
    lead = np.zeros(n, dtype=np.float32)
    note_dur = beat_sec * (0.5 if prof_key in ("upbeat_dance", "corporate_tech") else 1.0)
    note_idx_arr = (t / note_dur).astype(np.int32)
    note_local_t = t % note_dur

    for m_i, freq in enumerate(melody):
        mask_m = (note_idx_arr % len(melody)) == m_i
        if not np.any(mask_m):
            continue
        tl = note_local_t[mask_m]
        ta = t[mask_m]
        if prof_key == "emotional_poetic" or prof_key == "calm_devotional":
            # Expressive Bansuri / Flute with natural 5.2 Hz breath vibrato & smooth attack
            vib = 1.0 + 0.0055 * np.sin(2.0 * math.pi * 5.2 * tl)
            env_f = np.minimum(1.0, tl / 0.08) * np.exp(-1.4 * tl / max(0.2, note_dur))
            lead[mask_m] = env_f * (
                0.72 * np.sin(2.0 * math.pi * freq * vib * ta)
                + 0.20 * np.sin(4.0 * math.pi * freq * vib * ta)
            )
        else:
            # Acoustic Piano / Pluck hammer envelope (fast crisp attack + natural exponential decay)
            env_p = np.minimum(1.0, tl / 0.008) * np.exp(-4.2 * tl / max(0.15, note_dur))
            lead[mask_m] = env_p * (
                0.68 * np.sin(2.0 * math.pi * freq * ta)
                + 0.22 * np.sin(4.0 * math.pi * freq * ta)
                + 0.10 * np.sin(6.0 * math.pi * freq * ta)
            )

    # 3. Rhythm & Percussion Section (Strictly matched to profile!)
    drums = np.zeros(n, dtype=np.float32)
    beat_idx_arr = (t / beat_sec).astype(np.int32)
    beat_local_t = t % beat_sec

    if prof_key == "upbeat_dance":
        # Punchy Dance Kick on every beat (frequency sweep 145Hz -> 46Hz)
        kick_phase = 2.0 * math.pi * (46.0 * beat_local_t + 14.0 * (1.0 - np.exp(-28.0 * beat_local_t)))
        kick = np.sin(kick_phase) * np.exp(-11.0 * beat_local_t)
        # Crisp Clap/Snare on beats 2 & 4
        rng = np.random.default_rng(42)
        noise = rng.standard_normal(n).astype(np.float32)
        is_snare = ((beat_idx_arr % 4) == 1) | ((beat_idx_arr % 4) == 3)
        snare = np.where(is_snare, noise * np.exp(-24.0 * beat_local_t) * 0.42, 0.0)
        # Off-beat 8th-note hi-hat
        half_local = t % (beat_sec * 0.5)
        hat = noise * np.exp(-55.0 * half_local) * 0.12
        # Sub-bass groove
        bass = 0.28 * np.sin(2.0 * math.pi * 55.0 * t) * (0.4 + 0.6 * np.exp(-4.0 * beat_local_t))
        drums = 0.55 * kick + snare + hat + bass
        mix = 0.34 * pad + 0.32 * lead + 0.52 * drums
    elif prof_key == "cinematic_epic":
        # Deep Taiko / Timpani hit on beat 1 & beat 3
        is_taiko = (beat_idx_arr % 2) == 0
        taiko_phase = 2.0 * math.pi * (52.0 * beat_local_t + 8.0 * (1.0 - np.exp(-16.0 * beat_local_t)))
        taiko = np.where(is_taiko, np.sin(taiko_phase) * np.exp(-5.5 * beat_local_t), 0.0)
        mix = 0.52 * pad + 0.28 * lead + 0.38 * taiko
    elif prof_key == "corporate_tech":
        # Subtle modern pulse kick
        soft_kick = np.sin(2.0 * math.pi * 62.0 * beat_local_t) * np.exp(-16.0 * beat_local_t)
        mix = 0.42 * pad + 0.40 * lead + 0.22 * soft_kick
    elif prof_key == "romantic_tender":
        # Gentle warm heartbeat pulse on beat 1 of each bar
        is_b1 = (beat_idx_arr % 4) == 0
        hb = np.where(is_b1, np.sin(2.0 * math.pi * 58.0 * beat_local_t) * np.exp(-9.0 * beat_local_t), 0.0)
        mix = 0.52 * pad + 0.40 * lead + 0.16 * hb
    else:
        mix = 0.56 * pad + 0.38 * lead

    # Normalize & apply studio master fade-in / fade-out
    peak = float(np.max(np.abs(mix))) if n > 0 else 1.0
    if peak > 1e-4:
        mix = (mix / peak) * 0.85
    fade_in = np.minimum(1.0, t / 0.65)
    fade_out = np.minimum(1.0, np.maximum(0.0, (duration_sec - t) / 1.0))
    mix = (mix * np.minimum(fade_in, fade_out)).astype(np.float32)

    return mix, {
        "profile": prof_key,
        "bpm": bpm,
        "beat_sec": beat_sec,
    }
