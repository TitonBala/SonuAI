"""Offline text-to-speech engines that run fully inside the shipped exe.

- Hindi/English: Piper VITS int8 voices (``piper_tts`` + onnxruntime,
  which the exe already bundles for vision).
- Bengali: tiny-swara INT8 ONNX (4.5M params, Apache-2.0, BF/BM voices)
  fed by espeak-ng Bengali phonemes from piper-tts' bundled phonemizer.

Every failure degrades to ``None`` — callers fall back to the online
path. Nothing here may raise into the UI/Live loops.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

import numpy as np

from . import emotion_profiles as _ep

_VOICE_DIR_ENV = "SONUAI_VOICE_DIR"
_SENT_SPLIT = re.compile(r"[^.!?।…\n]+[.!?।…]*[\"'”’)\]]*")
_STRESS_MARKS = ("ˈ", "ˌ")


def _candidate_dirs() -> list[Path]:
    dirs: list[Path] = []
    env = os.environ.get(_VOICE_DIR_ENV)
    if env:
        dirs.append(Path(env))
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent / "assets" / "voice")
    dirs.append(Path.cwd() / "assets" / "voice")
    dirs.append(Path.cwd() / "models" / "voice")
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass) / "assets" / "voice")
    try:
        dirs.append(Path(__file__).resolve().parents[2] / "assets" / "voice")
        dirs.append(Path(__file__).resolve().parents[2] / "models" / "voice")
    except Exception:
        pass
    out: list[Path] = []
    for d in dirs:
        if d not in out:
            out.append(d)
    return out


def find_voice_asset(*patterns: str) -> Path | None:
    for d in _candidate_dirs():
        for pat in patterns:
            try:
                hits = sorted(p for p in d.glob(pat) if p.is_file())
            except Exception:
                hits = []
            for h in hits:
                return h
    return None


def normalize_lang(lang: str) -> str:
    s = str(lang or "").strip().lower()
    if s.startswith(("bn", "ben")):
        return "bn"
    if s.startswith(("hi", "hin")):
        return "hi"
    if s.startswith("en"):
        return "en"
    return s[:2]


class _PiperEngine:
    """One piper voice (hi_IN-priyamvada / en_US-amy, int8 ONNX)."""

    def __init__(self, lang: str, *patterns: str):
        self.lang = lang
        self.patterns = patterns
        self._voice = None
        self._tried = False
        self._lock = threading.Lock()

    def _load(self):
        if self._tried:
            return self._voice
        with self._lock:
            if self._tried:
                return self._voice
            self._tried = True
            try:
                model = find_voice_asset(*self.patterns)
                if model is None:
                    return None
                cfg = Path(str(model) + ".json")
                if not cfg.exists():
                    cfg = model.with_suffix(model.suffix + ".json")
                from piper_tts import PiperVoice

                self._voice = PiperVoice.load(
                    str(model), str(cfg) if cfg.exists() else None
                )
            except Exception:
                self._voice = None
            return self._voice

    def available(self) -> bool:
        # Asset-existence check ONLY. (Loading the ONNX voice here made every
        # status check pay full engine init for every language.)
        try:
            return find_voice_asset(*self.patterns) is not None
        except Exception:
            return False

    def synthesize(self, text, params: dict, extra_pitch_pct: float):
        voice = self._load()
        if voice is None:
            return None
        try:
            from piper_tts import SynthesisConfig

            speed = float(params.get("speed", 1.0) or 1.0)
            cfg = SynthesisConfig(
                length_scale=1.0 / max(speed, 0.4),
                sentence_silence=0.15 * float(params.get("pause_scale", 1.0) or 1.0),
            )
            chunks = list(voice.synthesize(text, syn_config=cfg))
            if not chunks:
                return None
            sr = int(chunks[0].sample_rate)
            audio = np.concatenate(
                [np.asarray(c.audio_float_array, dtype=np.float32).ravel() for c in chunks]
            )
            shaped = _ep.shape_waveform(audio, params, extra_pitch_pct)
            if shaped is None or shaped.size == 0:
                return None
            return shaped, sr
        except Exception:
            return None


class _TinySwaraEngine:
    """Bengali tiny-swara INT8 (BF female / BM male, 24 kHz, Apache-2.0)."""

    SR = 24000

    def __init__(self):
        self._session = None
        self._vocab: dict[str, int] | None = None
        self._vocab_keys: list[str] = []
        self._phonemizer = None
        self._tried = False
        self._lock = threading.Lock()

    # -- lazy pieces ----------------------------------------------------
    def _load(self) -> bool:
        if self._tried:
            return self._session is not None
        with self._lock:
            if self._tried:
                return self._session is not None
            self._tried = True
            try:
                model = find_voice_asset(
                    "tiny-swara-int8.onnx", "*tiny-swara*int8*.onnx", "*tiny-swara*.onnx"
                )
                if model is None:
                    return False
                import onnxruntime as ort

                opts = ort.SessionOptions()
                opts.intra_op_num_threads = 2
                self._session = ort.InferenceSession(
                    str(model), sess_options=opts, providers=["CPUExecutionProvider"]
                )
                vpath = Path(__file__).resolve().parent / "tiny_swara_vocab.json"
                self._vocab = json.loads(vpath.read_text(encoding="utf-8"))
                self._vocab_keys = sorted(
                    (k for k in self._vocab if k and not k.startswith("<")),
                    key=len,
                    reverse=True,
                )
                from piper_tts.phonemize_espeak import EspeakPhonemizer

                self._phonemizer = EspeakPhonemizer()
            except Exception:
                self._session = None
            return self._session is not None

    def available(self) -> bool:
        # Asset-existence check ONLY (no ONNX session / phonemizer load).
        if self._session is not None:
            return True
        try:
            if find_voice_asset(
                "tiny-swara-int8.onnx", "*tiny-swara*int8*.onnx", "*tiny-swara*.onnx"
            ) is None:
                return False
            vpath = Path(__file__).resolve().parent / "tiny_swara_vocab.json"
            return vpath.is_file()
        except Exception:
            return False

    # -- phonemization ---------------------------------------------------
    def _tokenize(self, sentence: str) -> list[int]:
        """espeak bn phonemes → tiny-swara token ids (BOS + tokens + EOS)."""
        vocab = self._vocab or {}
        try:
            groups = self._phonemizer.phonemize("bn", sentence)
        except Exception:
            return []
        phonemes: list[str] = []
        for group in groups or []:
            phonemes.extend(group)
        cleaned = [p for p in phonemes if p not in _STRESS_MARKS]
        joined = "".join(cleaned)
        # Longest-match segmentation against the model vocab (multi-char
        # tokens such as "kʰ"/"tʃʰ" merge naturally from split phonemes).
        keys = self._vocab_keys or sorted(
            (k for k in vocab if k and not k.startswith("<")), key=len, reverse=True
        )
        ids: list[int] = [1]  # <bos>
        i = 0
        while i < len(joined):
            ch = joined[i]
            if ch == " ":
                ids.append(3)  # <sp>
                i += 1
                continue
            matched = None
            for k in keys:
                if joined.startswith(k, i):
                    matched = k
                    break
            if matched is not None:
                ids.append(int(vocab[matched]))
                i += len(matched)
            else:
                ids.append(4)  # <unk>
                i += 1
        ids.append(2)  # <eos>
        if len(ids) > 512:
            ids = ids[:511] + [2]  # keep EOS last even when truncated
        return ids

    # -- synthesis --------------------------------------------------------
    def synthesize(self, text, params: dict, character_id: str = ""):
        if not self._load():
            return None
        try:
            import onnxruntime as ort

            sentences = [s for s in _SENT_SPLIT.findall(text) if s.strip()] or [text]
            voice_id = 1 if str(character_id).lower() == "bestfriend" else 0  # BM / BF
            speed = float(params.get("speed", 1.0) or 1.0) * float(
                _ep.CHARACTER_SPEED.get(str(character_id).lower(), 1.0)
            )
            pitch_pct = float(params.get("pitch_pct", 0.0) or 0.0) + float(
                _ep.CHARACTER_PITCH_PCT.get(str(character_id).lower(), 0.0)
            )
            if voice_id == 1:
                pitch_pct = float(params.get("pitch_pct", 0.0) or 0.0)
            pitch_shift = _ep.semitones_for_pct(pitch_pct)
            pause_s = 0.25 * float(params.get("pause_scale", 1.0) or 1.0)
            silence = np.zeros(int(self.SR * pause_s), dtype=np.float32)
            pieces: list[np.ndarray] = []
            for sent in sentences:
                ids = self._tokenize(sent)
                if len(ids) <= 2:
                    continue
                feeds = {
                    "tokens": ort.OrtValue.ortvalue_from_numpy(
                        np.asarray([ids], dtype=np.int64)
                    ),
                    "stress": ort.OrtValue.ortvalue_from_numpy(
                        np.zeros((1, len(ids)), dtype=np.int64)
                    ),
                    "voice": ort.OrtValue.ortvalue_from_numpy(
                        np.asarray([voice_id], dtype=np.int64)
                    ),
                    "speed": ort.OrtValue.ortvalue_from_numpy(
                        np.asarray([speed], dtype=np.float32)
                    ),
                    "pitch_shift": ort.OrtValue.ortvalue_from_numpy(
                        np.asarray([pitch_shift], dtype=np.float32)
                    ),
                    "pitch_range": ort.OrtValue.ortvalue_from_numpy(
                        np.asarray([float(params.get("pitch_range", 1.0) or 1.0)], dtype=np.float32)
                    ),
                }
                out = self._session.run(None, feeds)
                audio = np.asarray(out[0], dtype=np.float32).ravel()
                if audio.size == 0:
                    continue
                peak = float(np.max(np.abs(audio))) if audio.size else 0.0
                if peak > 0:
                    audio = audio * (0.9 / peak)
                pieces.append(audio)
                pieces.append(silence)
            if not pieces:
                return None
            full = np.concatenate(pieces) if len(pieces) > 1 else pieces[0]
            vol = float(params.get("volume", 1.0) or 1.0)
            if vol != 1.0 and full.size:
                full = np.clip(full * vol, -0.95, 0.95).astype(np.float32)
            return full, self.SR
        except Exception:
            return None


class OfflineTTS:
    """Language router over the bundled offline engines. Never raises."""

    def __init__(self):
        self._piper = {
            "hi": _PiperEngine(
                "hi", "hi_IN-priyamvada-medium.onnx", "*priyamvada*.onnx"
            ),
            "en": _PiperEngine("en", "en_US-amy-medium.onnx", "*amy*.onnx"),
        }
        self._swara = _TinySwaraEngine()

    def available_languages(self) -> dict[str, bool]:
        # 60s memo: status UI calls this on refresh; asset globs are cheap
        # but not free, and availability cannot change minute-to-minute.
        try:
            now = time.monotonic()
        except Exception:
            now = 0.0
        cache = getattr(self, "_avail_cache", None)
        if cache is not None and now - float(getattr(self, "_avail_ts", 0.0) or 0.0) < 60.0:
            return dict(cache)
        out: dict[str, bool] = {}
        try:
            out["bn"] = self._swara.available()
        except Exception:
            out["bn"] = False
        for lang, eng in self._piper.items():
            try:
                out[lang] = eng.available()
            except Exception:
                out[lang] = False
        self._avail_cache = dict(out)
        self._avail_ts = now
        return out

    def synthesize(
        self,
        text: str,
        lang: str,
        character_id: str = "",
        mode: str = "",
        mood: str = "",
        profile: str | None = None,
    ):
        """Return (samples float32 mono, sample_rate) or None when unavailable."""
        try:
            clean = str(text or "").strip()
            if not clean:
                return None
            code = normalize_lang(lang)
            cid = str(character_id or "").strip().lower()
            prof_name = profile or _ep.resolve_profile(mode, mood)
            if prof_name == "calm" and cid in ("girlfriend", "sister"):
                prof_name = "sulky"  # অভিমান: soft-sulk for girlfriend/sister
            params = _ep.profile_params(prof_name)
            if code == "bn":
                return self._swara.synthesize(clean, params, cid)
            eng = self._piper.get(code)
            if eng is None:
                # Header-style languages (hi/en variants) fall back to hi voice.
                eng = self._piper.get("hi") if code.startswith("hi") else None
            if eng is None:
                return None
            adj = dict(params)
            adj["speed"] = float(adj.get("speed", 1.0)) * float(
                _ep.CHARACTER_SPEED.get(cid, 1.0)
            )
            extra_pitch = float(_ep.CHARACTER_PITCH_PCT.get(cid, 0.0))
            return eng.synthesize(clean, adj, extra_pitch)
        except Exception:
            return None
