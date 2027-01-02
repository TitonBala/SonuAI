"""ctypes bridge to the tinyasr (Rust) C API — offline ear (ASR).

Uses the batch *file* API: ``tinyasr_load_file`` + ``tinyasr_file_*``
(16 kHz mono float32 in, JSON text pieces out). Any missing library,
model or failure degrades to ``None`` — the online Gemini Live audio
path is never affected. Bundled assets (Windows exe):
``assets/voice/tinyasr.dll``, ``assets/voice/bn.tzf``,
``assets/voice/silero_vad.onnx``.
"""

from __future__ import annotations

import ctypes
import json
import os
import threading
from pathlib import Path

import numpy as np

from .offline_tts import find_voice_asset

_LOCK = threading.Lock()
_LIB = None
_LIB_TRIED = False
_LIB_ERROR = ""
_MODELS_CACHE: dict[tuple[str, str], object] = {}
_LANGS_CACHE: dict[tuple[str, str], list[str]] = {}
_VAD_PATH = None
_VAD_TRIED = False

_LANG_MODELS = {
    "bn": ("bn.tzf",),
    "hi": ("hi-mr-ur.tzf", "hi.tzf"),
    "en": ("en-es-it-pt.tzf", "en.tzf"),
}


def _load_lib():
    global _LIB, _LIB_TRIED, _LIB_ERROR
    if _LIB_TRIED:
        return _LIB
    with _LOCK:
        if _LIB_TRIED:
            return _LIB
        _LIB_TRIED = True
        try:
            path = find_voice_asset("tinyasr.dll", "libtinyasr.so", "libtinyasr.dylib")
            if path is None:
                _LIB_ERROR = "tinyasr library asset not found"
                return None
            # v3.0.0: the VC-runtime DLLs (VCRUNTIME140 etc.) are now
            # bundled NEXT TO tinyasr.dll; without this the loader only
            # searches system dirs and fails on PCs that lack the VC++
            # redistributable — the silent "mic hears nothing offline".
            try:
                if hasattr(os, "add_dll_directory"):
                    os.add_dll_directory(str(Path(path).resolve().parent))
            except Exception:
                pass
            lib = ctypes.CDLL(str(path))
            lib.tinyasr_load_file.restype = ctypes.c_void_p
            lib.tinyasr_load_file.argtypes = [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_size_t,
            ]
            lib.tinyasr_free.restype = None
            lib.tinyasr_free.argtypes = [ctypes.c_void_p]
            lib.tinyasr_file_new.restype = ctypes.c_void_p
            lib.tinyasr_file_new.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_uint32,
                ctypes.c_char_p,
                ctypes.c_size_t,
            ]
            lib.tinyasr_file_push.restype = None
            lib.tinyasr_file_push.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_float),
                ctypes.c_size_t,
            ]
            lib.tinyasr_file_finish.restype = None
            lib.tinyasr_file_finish.argtypes = [ctypes.c_void_p]
            lib.tinyasr_file_next.restype = ctypes.c_char_p
            lib.tinyasr_file_next.argtypes = [ctypes.c_void_p]
            lib.tinyasr_file_free.restype = None
            lib.tinyasr_file_free.argtypes = [ctypes.c_void_p]
            lib.tinyasr_lang_count.restype = ctypes.c_uint32
            lib.tinyasr_lang_count.argtypes = [ctypes.c_void_p]
            lib.tinyasr_lang.restype = ctypes.c_char_p
            lib.tinyasr_lang.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            _LIB = lib
        except Exception as _e:
            _LIB_ERROR = f"{type(_e).__name__}: {_e}"
            _LIB = None
        return _LIB


def _model_path(lang: str):
    pats = _LANG_MODELS.get(str(lang or "").strip().lower(), ())
    if not pats:
        return None
    return find_voice_asset(*pats)


def available(lang: str = "hi") -> bool:  # v3.2.3: agent default is Hindi
    """True when the native lib + this language's model + VAD are bundled."""
    try:
        if _load_lib() is None:
            return False
        if _model_path(lang) is None:
            return False
        return _vad_path() is not None
    except Exception:
        return False


def diagnose(lang: str = "hi") -> str:
    """Human-readable reason the offline ear is/isn't usable (v3.0.0).

    The device report "microphone hears nothing offline" was
    undiagnosable because every failure path returned silently.
    """
    try:
        if _load_lib() is None:
            return f"native library unavailable ({_LIB_ERROR or 'not found'})"
        if _model_path(lang) is None:
            return f"ASR model for '{lang}' is not bundled"
        if _vad_path() is None:
            return "silero_vad.onnx (VAD) is not bundled"
        return "ready"
    except Exception as e:  # never raise into callers
        return f"check failed: {type(e).__name__}: {e}"


def _vad_path():
    """Memoised VAD asset lookup (v3.2.6): globbing candidate dirs on
    every utterance was pure overhead in the offline-ear hot path."""
    global _VAD_PATH, _VAD_TRIED
    if not _VAD_TRIED:
        _VAD_TRIED = True
        try:
            _VAD_PATH = find_voice_asset("silero_vad.onnx")
        except Exception:
            _VAD_PATH = None
    return _VAD_PATH


def _models_for(asr_path, vad_path):
    """Per-language model cache (v3.2.6, P3 latency): the single-slot
    cache freed + reloaded the native models on EVERY language switch
    (bn<->hi<->en conversations paid a full model load per switch).
    Handles now live for the process lifetime (bounded: 3 languages),
    keyed by (asr_path, vad_path) exactly like before."""
    key = (str(asr_path), str(vad_path))
    cached = _MODELS_CACHE.get(key)
    if cached is not None:
        return cached
    lib = _LIB
    err = ctypes.create_string_buffer(512)
    m = lib.tinyasr_load_file(
        str(asr_path).encode("utf-8"), str(vad_path).encode("utf-8"), err, 512
    )
    if not m:
        raise RuntimeError(err.value.decode("utf-8", "ignore") or "tinyasr_load_file failed")
    _MODELS_CACHE[key] = m
    return m


def _model_languages(lib, models, cache_key=None) -> list[str]:
    if cache_key is not None and cache_key in _LANGS_CACHE:
        return list(_LANGS_CACHE[cache_key])
    out: list[str] = []
    try:
        for i in range(int(lib.tinyasr_lang_count(models))):
            raw = lib.tinyasr_lang(models, i)
            if raw:
                out.append(raw.decode("utf-8", "ignore"))
    except Exception:
        pass
    if cache_key is not None and out:
        _LANGS_CACHE[cache_key] = list(out)
    return out


def transcribe(samples, lang: str = "hi", beam: int = 4) -> str | None:
    """Transcribe mono 16 kHz samples (float32 or int16) offline.

    Returns joined plain text, or None when unavailable/empty.
    """
    try:
        lib = _load_lib()
        if lib is None:
            return None
        asr_path = _model_path(lang)
        vad_path = _vad_path()
        if asr_path is None or vad_path is None:
            return None
        arr = np.asarray(samples).ravel()
        if arr.size == 0:
            return None
        if arr.dtype == np.int16:
            arr = arr.astype(np.float32) / 32768.0
        else:
            arr = arr.astype(np.float32, copy=False)
        with _LOCK:
            models = _models_for(asr_path, vad_path)
            langs = _model_languages(
                lib, models, cache_key=(str(asr_path), str(vad_path)))
            use_lang = str(lang)
            if langs and use_lang.lower() not in [x.lower() for x in langs]:
                match = [x for x in langs if x.lower().startswith(use_lang.lower())]
                if not match:
                    return None
                use_lang = match[0]
            err = ctypes.create_string_buffer(512)
            f = lib.tinyasr_file_new(models, use_lang.encode("utf-8"), int(beam), err, 512)
            if not f:
                return None
            try:
                pieces: list[str] = []

                def _drain() -> None:
                    # Documented file-API pattern: drain ready pieces as they
                    # become available (bounded sliding window), not only at end.
                    while True:
                        raw = lib.tinyasr_file_next(f)
                        if not raw:
                            break
                        try:
                            data = json.loads(raw.decode("utf-8", "ignore"))
                        except Exception:
                            continue
                        if isinstance(data, list):
                            for item in data:
                                if isinstance(item, dict) and item.get("text"):
                                    pieces.append(str(item["text"]).strip())
                        elif isinstance(data, dict) and data.get("text"):
                            pieces.append(str(data["text"]).strip())

                step = 16000
                for start in range(0, arr.size, step):
                    chunk = np.ascontiguousarray(arr[start:start + step], dtype=np.float32)
                    lib.tinyasr_file_push(
                        f, chunk.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), len(chunk)
                    )
                    _drain()
                lib.tinyasr_file_finish(f)
                _drain()
                text = " ".join(p for p in pieces if p).strip()
                return text or None
            finally:
                try:
                    lib.tinyasr_file_free(f)
                except Exception:
                    pass
    except Exception:
        return None
