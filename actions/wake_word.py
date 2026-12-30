# actions/wake_word.py
# SonuAI — Hands-free "Hey SonuAI" wake word activation
#
# Uses openwakeword (free, local, on-device) to detect the phrase "hey sonuai"
# from the microphone in the background. When detected, SonuAI un-mutes /
# signals that it's listening without needing keyboard or button presses.

import sys
import time
import threading
from pathlib import Path

import numpy as np
try:
    import sounddevice as sd
except Exception:
    # A PortAudio package may exist even when the active host API is unavailable.
    sd = None

_OWW = None  # None=not checked yet, False=unavailable, Model class=available


def _get_oww():
    """Lazily import openwakeword; returns the Model class or None."""
    global _OWW
    if _OWW is None:
        try:
            import oww_compat
            oww_compat.ensure()          # packaged build: no scipy/sklearn
            from openwakeword.model import Model
            _OWW = Model
        except ImportError:
            _OWW = False
    return _OWW or None


try:
    import pyaudio
    _PYAUDIO = True
except ImportError:
    _PYAUDIO = False


BASE_DIR = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent.parent
MODELS_DIR = BASE_DIR / "models"

RATE       = 16000
CHANNELS   = 1
CHUNK      = 1280    # openwakeword expects 80ms@16k per prediction step
DTYPE      = "int16"
SAMPLE_NUMS = 15     # ~1.2s window of audio fed to the model per decision
DETECT_THRESHOLD = 0.6


def _microphone_consent_enabled() -> bool:
    try:
        from core.privacy import is_enabled
        return is_enabled("microphone")
    except Exception:
        return False


class WakeWordService:

    def __init__(self, model_file: str = "hey_sonuai_v0.1.onnx", phrase: str = "Hey SonuAI"):
        self._running    = False
        self._thread     = None
        self._on_detect  = None      # callback invoked on wake word
        self._model      = None
        self._model_path = None
        self._model_file = model_file
        self._phrase     = phrase
        self._lock       = threading.Lock()
        self._audio_buffer = []      # rolling list of np arrays (per instance)
        self._listener_state = "inactive"
        self._last_error = ""

    @property
    def available(self) -> bool:
        return _get_oww() is not None and self._model is not None

    def status(self) -> str:
        """Report readiness only; this never opens or reads a microphone."""
        consent = _microphone_consent_enabled()
        model_path = MODELS_DIR / self._model_file
        model_file = model_path.is_file()
        engine_available = _get_oww() is not None
        if not consent:
            listener = "blocked (microphone consent is OFF)"
        elif not model_file:
            listener = "unavailable (wake-word model file is missing)"
        elif not engine_available:
            listener = "unavailable (openwakeword runtime is not installed)"
        elif self._running:
            listener = self._listener_state if self._listener_state != "inactive" else "starting"
        else:
            listener = self._listener_state if self._listener_state in {"error", "blocked"} else "inactive"
        backend = "PyAudio" if _PYAUDIO else "sounddevice" if sd is not None else "no audio backend"
        error = f"; last error={self._last_error}" if self._last_error else ""
        return (
            f"Wake word: phrase='{self._phrase}'; model={'present' if model_file else 'missing'}; "
            f"runtime={'available' if engine_available else 'unavailable'}; audio backend={backend}; "
            f"listener={listener}; microphone consent={'ON' if consent else 'OFF'}{error}."
        )

    def load(self) -> bool:
        """Load the model so predictions work WITHOUT opening a mic stream.
        Used when feeding PCM chunks manually."""
        if self._model is not None:
            return True
        Model = _get_oww()
        if Model is None:
            return False
        candidate = str(MODELS_DIR / self._model_file)
        if not Path(candidate).exists():
            return False
        try:
            self._model = Model(wakeword_model_paths=[candidate])
            self._model_path = candidate
            return True
        except Exception as e:
            print(f"[WakeWord] ⚠️ Load failed: {e}")
            return False

    def configure(self, on_detect=None):
        self._on_detect = on_detect

    def start(self) -> str:
        if not _microphone_consent_enabled():
            self._listener_state = "blocked"
            return "Microphone capture is disabled in Privacy settings. Enable it before starting wake word."
        if not _PYAUDIO and sd is None:
            self._listener_state = "error"
            self._last_error = "no microphone audio backend"
            return "Wake word could not start: no microphone audio backend is available."
        Model = _get_oww()
        if Model is None:
            self._listener_state = "error"
            self._last_error = "openwakeword runtime unavailable"
            return "openwakeword is not installed. Run: pip install openwakeword"
        if self._running:
            return "Wake word is already listening, sir."

        candidate = str(MODELS_DIR / self._model_file)
        if not Path(candidate).exists():
            self._listener_state = "error"
            self._last_error = "wake-word model file missing"
            return "Wake word model not found in models/. Run the train helper first, sir."

        try:
            self._model = Model(wakeword_model_paths=[candidate])
        except Exception as e:
            self._listener_state = "error"
            self._last_error = type(e).__name__
            return f"Could not load wake word model: {type(e).__name__}"

        self._model_path = candidate
        self._last_error = ""
        self._listener_state = "starting"
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="WakeWordThread")
        self._thread.start()
        return f"Wake word listener is starting for '{self._phrase}'; use voice_status to confirm the microphone stream opened."

    def stop(self) -> str:
        self._running = False
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None
        if self._listener_state != "error":
            self._listener_state = "inactive"
        return "Wake word stopped, sir."

    def _loop(self):
        try:
            if not _microphone_consent_enabled():
                self._listener_state = "blocked"
                self._running = False
                return
            if _PYAUDIO:
                self._loop_pyaudio()
            else:
                self._loop_sounddevice()
        except Exception as exc:
            self._listener_state = "error"
            self._last_error = type(exc).__name__
            self._running = False
            print(f"[WakeWord] listener failed ({type(exc).__name__})")
        finally:
            if self._listener_state == "listening":
                self._listener_state = "inactive"
            if not _microphone_consent_enabled() and self._listener_state != "error":
                self._listener_state = "blocked"
            self._running = False

    def _loop_sounddevice(self):
        if sd is None:
            raise RuntimeError("sounddevice is unavailable")
        with sd.InputStream(
            samplerate=RATE, channels=CHANNELS,
            dtype=DTYPE, blocksize=CHUNK,
            callback=self._audio_callback,
        ):
            self._listener_state = "listening"
            while self._running and _microphone_consent_enabled():
                time.sleep(0.1)

    def _loop_pyaudio(self):
        import pyaudio
        pa = pyaudio.PyAudio()
        stream = None
        try:
            stream = pa.open(
                format=pyaudio.paInt16, channels=CHANNELS, rate=RATE,
                input=True, frames_per_buffer=CHUNK, stream_callback=self._pa_callback,
            )
            stream.start_stream()
            self._listener_state = "listening"
            while self._running and _microphone_consent_enabled():
                time.sleep(0.1)
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            try:
                pa.terminate()
            except Exception:
                pass

    # stream buffer fed per block

    def _audio_callback(self, indata, frames, time_info, status):
        if not _microphone_consent_enabled():
            self._listener_state = "blocked"
            self._running = False
            return
        if self._running:
            self._feed(indata.copy())

    def _pa_callback(self, in_data, frame_count, time_info, status):
        if not _microphone_consent_enabled():
            self._listener_state = "blocked"
            self._running = False
            return (None, getattr(pyaudio, "paComplete", pyaudio.paContinue))
        self._feed(np.frombuffer(in_data, dtype=np.int16).copy())
        return (None, pyaudio.paContinue)

    def _feed(self, block: np.ndarray):
        if not _microphone_consent_enabled():
            self._listener_state = "blocked"
            self._running = False
            return
        if self._model is None:
            return
        # Echo gate: never test Sonu's OWN speaker output against the wake
        # model (set by main to a timestamp-based half-duplex check).
        try:
            gate = getattr(self, "echo_gate", None)
            if gate is not None and gate():
                block = np.zeros_like(block)
        except Exception:
            pass
        with self._lock:
            self._audio_buffer.append(block)
            if len(self._audio_buffer) > SAMPLE_NUMS:
                self._audio_buffer.pop(0)
            audio = np.concatenate(self._audio_buffer)
        pred = self._model.predict(audio)
        stem = Path(self._model_file).stem
        keys = {stem, "hey_sonuai"} if stem.startswith("hey_sonuai") else {stem}
        score = max(pred.get(k, 0) for k in keys)
        if score > DETECT_THRESHOLD:
            print(f"[WakeWord] ✓ {self._phrase} detected ({score:.2f})")
            self._trigger()

    def _trigger(self):
        with self._lock:
            self._audio_buffer.clear()
        if self._on_detect:
            try:
                self._on_detect()
            except Exception as e:
                print(f"[WakeWord] ⚠️ callback error: {e}")


_service = WakeWordService()


def _pick_engine():
    """Return the wake-word engine that should be active right now."""
    from actions.sonuai_wake import _matcher
    try:
        if _matcher.available:
            return "sonuai", _matcher
    except Exception:
        pass
    return "sonuai", _service


def wake_word(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Control the wake word listener.
    action: start | stop | status | record | reset"""
    params = parameters or {}
    action = str(params.get("action", "status")).lower().strip()

    from actions.sonuai_wake import _matcher

    if action in ("record", "record_wake_word") and not _microphone_consent_enabled():
        return "Microphone capture is disabled in Privacy settings. Enable it before recording wake-word samples."
    if action in ("record", "record_wake_word"):
        n = int(params.get("clips") or params.get("count") or 5)
        return _matcher.record(n_clips=n)
    if action in ("train", "train_wake_word", "train_model"):
        return _matcher.train(
            steps=int(params.get("steps") or params.get("epochs") or 900),
        )

    engine_name, engine = _pick_engine()

    if action == "start":
        if engine is _matcher and not engine._on_detect and _service._on_detect:
            # reuse the callback main.py already wired on the sonuai engine
            engine.configure(on_detect=_service._on_detect)
        return engine.start()
    if action == "stop":
        return engine.stop()
    if action in ("status", "info"):
        status = getattr(engine, "status", None)
        if callable(status):
            return status()
        state = "active" if engine._running else "inactive"
        avail = "available" if getattr(engine, "available", False) else "unavailable"
        consent = "ON" if _microphone_consent_enabled() else "OFF"
        return f"Wake word: model/runtime={avail}; listener={state}; microphone consent={consent}."
    return f"Unknown wake word action: {action}, sir. Use start | stop | status | record"