"""Offline voice manager: speak (mouth) + hear (ear), fully local.

Used as fallback when Gemini Live is unavailable. Everything degrades
to ``False``/``None`` so online behaviour is never disturbed.
"""

from __future__ import annotations

import threading

from .offline_tts import OfflineTTS, normalize_lang

_LOCK = threading.Lock()
_MANAGER: "OfflineVoiceManager | None" = None


class OfflineVoiceManager:
    def __init__(self):
        self._tts = OfflineTTS()
        self._ear_tried = False
        self._ear_available = False
        self._play_lock = threading.Lock()

    # -- mouth -----------------------------------------------------------
    def available_speak_languages(self) -> dict[str, bool]:
        try:
            return self._tts.available_languages()
        except Exception:
            return {}

    def speak(
        self,
        text: str,
        lang: str,
        character_id: str = "",
        mood: str = "",
        mode: str = "",
        profile: str | None = None,
    ) -> bool:
        """Synthesize + play offline. Blocking — call from a worker thread."""
        try:
            res = self._tts.synthesize(
                text, lang, character_id=character_id, mode=mode, mood=mood, profile=profile
            )
            if res is None:
                return False
            samples, sr = res
            if samples is None or len(samples) == 0:
                return False
            # v2.9.7: final loudness safety net at the playback choke
            # point — every engine (piper/swara/fallbacks) lands at a
            # consistent, clearly-audible level instead of piper's
            # soft native gain.
            from . import emotion_profiles as _ep

            samples = _ep.normalize_loudness(samples)
            if samples is None or len(samples) == 0:
                return False
            import sounddevice as sd

            with self._play_lock:  # serialize overlapping announcements
                sd.play(samples, int(sr))
                sd.wait()
            return True
        except Exception:
            return False

    # -- ear -------------------------------------------------------------
    def ear_available(self, lang: str = "hi") -> bool:  # v3.2.3 default
        code = normalize_lang(lang)
        cache = getattr(self, "_ear_cache", None)
        if cache is None:
            cache = self._ear_cache = {}
        if code in cache:
            return cache[code]
        try:
            from . import tinyasr_bridge

            cache[code] = bool(tinyasr_bridge.available(code))
        except Exception:
            cache[code] = False
        return cache[code]

    def status(self) -> dict:
        """Offline voice capability snapshot (cheap asset checks only).

        ``ears_wired`` is True: while Live is down, ``_offline_mic_loop``
        in main.py owns the microphone and feeds the tinyasr ear (plus
        the ``_safe_put_mic`` tap whenever mic frames flow during a
        session outage). Hearing genuinely works offline when the ear
        assets (dll + model + VAD) are bundled.
        """
        try:
            mouth = self.available_speak_languages()
        except Exception:
            mouth = {}
        ears_ready = False
        try:
            # v3.2.6: check all three trilingual ears (hi included —
            # the agent default language was missing from this probe).
            ears_ready = any(
                bool(self.ear_available(_l)) for _l in ("bn", "hi", "en"))
        except Exception:
            ears_ready = False
        return {
            "mouth": mouth,
            "ears_model_ready": ears_ready,
            "ears_wired": True,
        }

    def hear(self, samples, lang: str = "hi") -> str | None:
        """Transcribe mono 16 kHz samples (float32/int16) offline."""
        try:
            from . import tinyasr_bridge

            return tinyasr_bridge.transcribe(samples, normalize_lang(lang))
        except Exception:
            return None


def offline_voice_summary() -> str:
    """One-line offline-voice capability summary for logs/status surfaces."""
    try:
        mouth = get_offline_voice_manager().available_speak_languages()
    except Exception:
        return "Offline voice unavailable"
    langs = [str(k).upper() for k, v in (mouth or {}).items() if v]
    if langs:
        return "Offline voice ready (" + "/".join(langs) + " mouth)"
    return "Offline voice not ready"


def get_offline_voice_manager() -> OfflineVoiceManager:
    global _MANAGER
    if _MANAGER is None:
        with _LOCK:
            if _MANAGER is None:
                _MANAGER = OfflineVoiceManager()
    return _MANAGER
