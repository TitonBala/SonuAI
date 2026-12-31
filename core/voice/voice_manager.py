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
            import sounddevice as sd

            with self._play_lock:  # serialize overlapping announcements
                sd.play(samples, int(sr))
                sd.wait()
            return True
        except Exception:
            return False

    # -- ear -------------------------------------------------------------
    def ear_available(self, lang: str = "bn") -> bool:
        try:
            from . import tinyasr_bridge

            return tinyasr_bridge.available(normalize_lang(lang))
        except Exception:
            return False

    def hear(self, samples, lang: str = "bn") -> str | None:
        """Transcribe mono 16 kHz samples (float32/int16) offline."""
        try:
            from . import tinyasr_bridge

            return tinyasr_bridge.transcribe(samples, normalize_lang(lang))
        except Exception:
            return None


def get_offline_voice_manager() -> OfflineVoiceManager:
    global _MANAGER
    if _MANAGER is None:
        with _LOCK:
            if _MANAGER is None:
                _MANAGER = OfflineVoiceManager()
    return _MANAGER
