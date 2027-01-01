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
        # FFT resample with reflect-padding on both ends: without it the
        # periodic boundary clicks at every sentence edge (a real
        # contributor to the "robotic/buzzy" complaint). The pad is
        # trimmed back off after resampling so length semantics hold.
        _pad = min(512, arr.size // 2)
        arr_p = np.pad(arr, _pad, mode="reflect") if _pad > 0 else arr
        spec = np.fft.rfft(arr_p)
        n_out_p = int(round(arr_p.size / ratio))
        out_spec = np.zeros(n_out_p // 2 + 1, dtype=np.complex128)
        keep = min(spec.size, out_spec.size)
        out_spec[:keep] = spec[:keep]
        out = np.fft.irfft(out_spec, n=n_out_p)
        if _pad > 0:
            _trim = int(round(_pad / ratio))
            out = out[_trim:len(out) - _trim] if len(out) > 2 * _trim else out
        # Exact-length contract (tests + downstream stitching rely on
        # it): double rounding can drift ±1 sample — fix by edge-pad
        # or truncate.
        if len(out) > n_out:
            out = out[:n_out]
        elif len(out) < n_out:
            out = np.pad(out, (0, n_out - len(out)), mode="edge")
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


# ── v2.9.7: content-driven emotion (was: static per-character mood only) ──
# The (mode, mood) pair is a session-level default, so every offline reply
# used to be synthesized with the SAME prosody regardless of what it said
# — good news and bad news sounded identical. These helpers let the reply
# TEXT itself tilt the delivery (blended with the character base, never
# replacing it), clean the text so TTS never reads markdown/emoji junk,
# vary prosody per sentence (!/?/…), and normalize loudness so the piper
# voices are not noticeably quieter than tiny-swara / the Live voice.

_EMOTION_LEXICON: dict[str, tuple[str, ...]] = {
    "happy": (
        "খুশি", "খুব খুশি", "দারুণ", "দারুন", "চমৎকার", "অসাধারণ", "সুখবর",
        "অভিনন্দন", "শুভেচ্ছা", "খুব ভালো", "খুবই ভালো", "অবিশ্বাস্য",
        "congratulations", "wonderful", "fantastic", "great news", "yay",
        "excited", "amazing", "incredible", "খুব মজা", "দারুণ খবর",
        "बहुत अच्छा", "बधाई", "शानदार",
    ),
    "sad": (
        "দুঃখিত", "মন খারাপ", "খুব কষ্ট", "কষ্ট লাগছে", "কাঁদ", "মিস করছি",
        "তোমাকে মিস", "হারিয়েছি", "একা লাগছে", "মন ভাঙা",
        "sorry", "i'm sad", "miss you", "upset", "lonely", "heartbroken",
        "मुझे दुख", "उदास",
    ),
    "angry": (
        "রাগ", "বিরক্ত", "বিরক্তিকর", "থামো", "থামো তো", "বাজে কথা",
        "angry", "stop it", "annoying", "shut up", "गुस्सा", "परेशान",
    ),
    "romantic": (
        "ভালোবাসি", "ভালবাসি", "তোমাকে ভালো", "প্রিয়", "আমার প্রিয়",
        "মিষ্টি", "আদর", "মায়া", "আহ্লাদ",
        "i love you", "love you", "sweetheart", "my dear", "प्यार",
    ),
    "playful": (
        "হাহা", "হাস", "মজা কর", "দুষ্টু", "খেলো", "মজার",
        "haha", "lol", "funny", "teasing", "हँसी",
    ),
    "surprised": (
        "অবাক", "আশ্চর্য", "সত্যি নাকি", "ওয়াও", "wow", "really?",
        "surprising", "अरे वाह",
    ),
}

# Detected profile -> offline profile name (playful/surprised ride happy).
_EMOTION_TO_PROFILE = {
    "happy": "happy",
    "sad": "sad",
    "angry": "angry",
    "romantic": "romantic",
    "playful": "happy",
    "surprised": "happy",
}


def detect_text_emotion(text: str) -> str | None:
    """Best-effort emotion of a reply text (bn/hi/en lexicons + the
    punctuation energy of multiple exclamation marks). Returns an
    offline profile name or None when the text is emotionally neutral.
    Deterministic and cheap — runs on every offline synth."""
    raw = str(text or "")
    if not raw.strip():
        return None
    low = raw.lower()
    scores: dict[str, int] = {}
    for name, words in _EMOTION_LEXICON.items():
        hits = 0
        for w in words:
            c = low.count(w)
            if c:
                hits += min(3, c)
        if hits:
            scores[name] = hits
    # Punctuation energy: repeated exclamations read as excitement even
    # without lexicon words ("সত্যি!!", "Yes!!").
    exclaims = low.count("!")
    if exclaims >= 2:
        scores["happy"] = scores.get("happy", 0) + 1
    if exclaims >= 4:
        scores["happy"] = scores.get("happy", 0) + 1
    if not scores:
        return None
    best = max(scores.items(), key=lambda kv: kv[1])[0]
    return _EMOTION_TO_PROFILE.get(best, "happy")


def blend_profile_params(base_name: str, detected_name: str | None):
    """(params, effective_name): character base profile tilted toward the
    detected reply emotion (45% detected / 55% base). Character identity
    (voice/pitch base) survives; the delivery gains the reply's feeling.
    Bounds are clamped so a shouting lexicon hit can never produce a
    chipmunk or a whisper."""
    base = profile_params(base_name)
    if not detected_name or detected_name == base_name:
        return base, base_name
    det = profile_params(detected_name)
    out: dict[str, float] = {}
    for key in ("speed", "pitch_pct", "pause_scale", "volume", "pitch_range"):
        b = float(base.get(key, 1.0) if key != "pitch_pct" else base.get("pitch_pct", 0.0))
        d = float(det.get(key, 1.0) if key != "pitch_pct" else det.get("pitch_pct", 0.0))
        if key == "pitch_pct":
            out[key] = 0.55 * b + 0.45 * d
        else:
            out[key] = 0.55 * b + 0.45 * d
    out["speed"] = min(1.28, max(0.78, out["speed"]))
    out["pitch_pct"] = min(10.0, max(-9.0, out["pitch_pct"]))
    out["pause_scale"] = min(1.9, max(0.6, out["pause_scale"]))
    out["volume"] = min(1.18, max(0.82, out["volume"]))
    out["pitch_range"] = min(1.25, max(0.8, out["pitch_range"]))
    return out, detected_name


_URL_RE = __import__("re").compile(r"https?://\S+|www\.\S+")
_MD_LINK_RE = __import__("re").compile(r"!?\[([^\]]*)\]\([^)]*\)")
_EMOJI_RE = __import__("re").compile(
    "[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\u2190-\u21FF\u2B00-\u2BFF]"
)


def clean_text_for_speech(text: str) -> str:
    """Strip everything a voice engine must never try to SAY: markdown
    markers, URLs, table pipes, emoji. Keeps the sentence punctuation
    (! ? । …) that drives prosody; caps runs at two marks."""
    s = str(text or "")
    if not s:
        return ""
    s = _MD_LINK_RE.sub(lambda m: m.group(1) or "", s)
    s = _URL_RE.sub(" ", s)
    s = _EMOJI_RE.sub("", s)
    kept: list[str] = []
    for line in s.splitlines():
        t = line.strip()
        if set(t) <= set("|-: "):
            continue  # markdown table separators / rules
        t = t.lstrip("#> ").strip()
        kept.append(t)
    s = "\n".join(kept)
    for ch in "*_`~":
        s = s.replace(ch, "")
    s = s.replace("|", " ")
    # Cap repeated terminal punctuation ("!!!" reads as shouting; two
    # marks already carry the energy for the prosody shaping below).
    import re as _re

    s = _re.sub(r"([.!?\u0964])\1{2,}", r"\1\1", s)
    s = _re.sub(r"[ \t]+", " ", s)
    s = _re.sub(r"\n{2,}", "\n", s)
    return s.strip()


def normalize_loudness(samples, target: float = 0.90, max_gain: float = 3.5):
    """Bring a synthesized utterance to a consistent loudness.

    Piper float output typically peaks around 0.4-0.7 (audibly softer
    than tiny-swara, which peak-normalizes per sentence, and softer
    than the Live voice) — the old shape_waveform only ever turned
    things DOWN. Gain is computed from the 99th-percentile peak so one
    stray transient doesn't pin the whole utterance quiet; the result
    is hard-limited below 0.95. Silence passes through untouched."""
    if samples is None:
        return None
    arr = np.asarray(samples, dtype=np.float32).ravel()
    if arr.size == 0:
        return arr
    try:
        ref = float(np.percentile(np.abs(arr), 99))
    except Exception:
        ref = float(np.max(np.abs(arr))) if arr.size else 0.0
    if ref <= 1e-6:
        return arr
    gain = min(float(target) / ref, float(max_gain))
    if gain <= 1.02 and ref > float(target):
        gain = float(target) / ref  # too hot: pull down to target
    if abs(gain - 1.0) < 0.02:
        return arr
    return np.clip(arr * gain, -0.95, 0.95).astype(np.float32)


def sentence_prosody(sentence: str) -> dict:
    """Per-sentence delivery adjustments from terminal punctuation:
    exclamations brighten and push, questions lift and linger, an
    ellipsis trails off slowly. Multipliers are deliberately gentle."""
    s = str(sentence or "").strip()
    if s.endswith("!!"):
        return {"speed_mult": 1.08, "pitch_add": 3.5, "volume_mult": 1.09, "pause_mult": 1.25}
    if s.endswith("!"):
        return {"speed_mult": 1.06, "pitch_add": 3.0, "volume_mult": 1.07, "pause_mult": 1.2}
    if s.endswith("?"):
        return {"speed_mult": 0.96, "pitch_add": 2.0, "volume_mult": 1.0, "pause_mult": 1.45}
    if s.endswith("...") or s.endswith("…"):
        return {"speed_mult": 0.9, "pitch_add": -1.0, "volume_mult": 0.96, "pause_mult": 2.1}
    return {"speed_mult": 1.0, "pitch_add": 0.0, "volume_mult": 1.0, "pause_mult": 1.0}

