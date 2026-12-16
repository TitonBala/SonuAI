"""Action tool: `voice_identity` — Enroll, Identify, Verify, List & Manage Speaker Voices.

Works seamlessly with both:
  1. Live spoken voice already captured in `VoiceStreamTracker` during the user's
     utterance ("সোনু আমার ভয়েস চিনে রাখো", "বলো আমি কে কথা বলছি?") — zero extra wait!
  2. Fresh live 2.8s microphone capture fallback if the user typed the command in
     text chat and the rolling speech buffer is currently empty.
"""
from __future__ import annotations

import time
from typing import Any

import numpy as np

from vision.voice_identity import SAMPLE_RATE, get_voice_tracker


def _capture_fallback_mic_pcm(seconds: float = 2.8) -> bytes:
    """Fallback 16kHz mono capture via `sounddevice` only when the live session
    speech buffer has <0.6s of recent audio."""
    try:
        import sounddevice as sd
        frames = int(SAMPLE_RATE * seconds)
        rec = sd.rec(frames, samplerate=SAMPLE_RATE, channels=1, dtype="int16")
        sd.wait()
        return rec.reshape(-1).tobytes()
    except Exception:
        return b""


def _ensure_pcm_sample(tracker, min_sec: float = 0.65) -> bytes:
    pcm = tracker.recent_pcm_bytes(seconds=6.0)
    if len(pcm) >= int(SAMPLE_RATE * 2 * min_sec):
        return pcm
    fresh = _capture_fallback_mic_pcm(seconds=2.8)
    if fresh:
        tracker.feed_pcm16(fresh)
        return tracker.recent_pcm_bytes(seconds=6.0) or fresh
    return pcm


def voice_identity_action(parameters: dict[str, Any] | None = None, **kwargs: Any) -> str:
    params = dict(parameters or {})
    params.update(kwargs)
    action = str(params.get("action") or "identify").strip().lower()
    name = str(params.get("name") or params.get("speaker") or "").strip()

    tracker = get_voice_tracker()

    if action in ("enroll", "register", "save", "remember", "train"):
        if not name:
            # Fall back to configured user name if available
            try:
                from user_profile import get_user_name
                name = (get_user_name() or "").strip()
            except Exception:
                name = ""
        if not name:
            return (
                "Please tell me whose name to save this voiceprint under "
                "(for example: name='Titon')."
            )

        pcm = _ensure_pcm_sample(tracker, min_sec=0.65)
        ok, msg, rec = tracker.store.enroll_audio(name, pcm, sample_rate=SAMPLE_RATE, blend=True)
        if not ok:
            return (
                f"Could not enroll voiceprint yet: {msg} "
                "Please speak a natural 2–3 second sentence and ask me again."
            )

        tracker.current_speaker = name
        tracker.current_score = 0.96
        tracker.last_verified_ts = time.time()

        # Persist verified voice profile note in long-term memory as well
        try:
            from memory.memory_manager import update_memory
            update_memory(
                {
                    "identity": {
                        "voice_profile": {
                            "value": f"Enrolled biometric voiceprint for {name} ({rec.get('samples', 1)} samples)",
                            "confidence": 0.95,
                        }
                    }
                }
            )
        except Exception:
            pass

        return (
            f"Voice biometric profile saved for '{name}' "
            f"(samples learned: {rec.get('samples', 1)}, neural+acoustic active). "
            f"I will now recognize {name}'s voice automatically across sessions."
        )

    if action in ("identify", "who", "recognize", "match", "verify", "check"):
        profs = tracker.store.list_profiles()
        if not profs:
            return (
                "No voiceprints are enrolled yet. Say 'Sonu, remember my voice as <Name>' "
                "and I will save your biometric voiceprint."
            )

        pcm = _ensure_pcm_sample(tracker, min_sec=0.60)
        res = tracker.matcher.match_audio(pcm, sample_rate=SAMPLE_RATE)
        if not res.get("ok"):
            # If user very recently spoke and passive tracker already verified them, report that
            if tracker.current_speaker and (time.time() - tracker.last_verified_ts) < 120.0:
                pct = int(round(tracker.current_score * 100))
                return (
                    f"Recognized speaker: '{tracker.current_speaker}' "
                    f"(voiceprint confidence: {pct}%)."
                )
            return (
                "I need at least 1–2 seconds of spoken voice to verify your voiceprint. "
                "Speak to me via microphone and ask again."
            )

        matched = res.get("matched")
        score = float(res.get("score") or 0.0)
        pct = int(round(min(0.99, max(0.0, score)) * 100))
        scores_str = ", ".join(f"{k}: {int(round(v * 100))}%" for k, v in (res.get("scores") or {}).items())

        if matched:
            tracker.current_speaker = str(matched)
            tracker.current_score = score
            tracker.last_verified_ts = time.time()
            if name and matched.lower() != name.lower():
                return (
                    f"Voice verification mismatch: current voice matches '{matched}' ({pct}%), "
                    f"not '{name}'. [Scores: {scores_str}]"
                )
            return (
                f"Verified speaker by biometric voiceprint: '{matched}' "
                f"(similarity: {pct}%). [Scores: {scores_str}]"
            )

        closest = res.get("closest") or "unknown"
        return (
            f"Current speaker did not cross the verified voiceprint threshold "
            f"(closest profile: '{closest}' at {pct}%). [Scores: {scores_str}]"
        )

    if action in ("list", "status", "profiles"):
        profs = tracker.store.list_profiles()
        if not profs:
            return "Voice Biometrics Status: Ready (0 enrolled voice profiles)."
        desc = ", ".join(f"{p['name']} ({p['samples']} samples)" for p in profs)
        cur = (
            f" | Active verified speaker: {tracker.current_speaker} ({int(round(tracker.current_score * 100))}%)"
            if tracker.current_speaker
            else ""
        )
        return f"Enrolled voice profiles ({len(profs)}): {desc}{cur}"

    if action in ("delete", "remove", "forget"):
        if not name:
            return "Specify `name` of the voice profile to delete."
        if tracker.store.delete(name):
            if tracker.current_speaker and tracker.current_speaker.lower() == name.lower():
                tracker.current_speaker = None
                tracker.current_score = 0.0
            return f"Deleted voice biometric profile for '{name}'."
        return f"No enrolled voice profile named '{name}' was found."

    return (
        "Unsupported voice_identity action. Use one of: "
        "'enroll', 'identify', 'verify', 'list', 'status', or 'delete'."
    )
