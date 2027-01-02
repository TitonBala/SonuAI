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


def _swara_json_path(name: str):
    """tiny-swara vocab/lexicon JSONs live next to this module in dev
    and in the frozen ``core/voice`` datas dir (v3.0.0 spec fix) —
    search both so a packaging slip degrades loudly, not silently."""
    try:
        here = Path(__file__).resolve().parent / name
        if here.is_file():
            return here
    except Exception:
        pass
    return find_voice_asset(name)


def _swara_model_speed(pipeline_speed: float) -> float:
    """Map the shared pipeline speed (1.0 = natural) onto tiny-swara's
    own ``speed`` input. Measured on the real bundled model (v2.9.9):
    the model saturates at 1.5 (≈2.0 Bengali words/s — its natural
    ceiling) and our old 1.0 mapping dragged at ~1.5 words/s, which
    reads as slow/robotic. Neutral delivery must land at the ceiling;
    gentle emotions scale down from there, never below the drag zone.
    """
    try:
        v = float(pipeline_speed or 1.0)
    except Exception:
        v = 1.0
    return min(1.5, max(0.75, v * 1.5))


def _swara_safe_semitones(pitch_pct: float) -> float:
    """Clamp tiny-swara pitch_shift to the measured safe band.

    Real-model sweep (v2.9.9): |shift| > ~0.5 semitone collapses the
    F0 contour (matched-power std fell 341c → 29c at +1 st = monotone
    robot voice; −1 st turned chaotic). Emotion must ride speed /
    volume / pauses on this engine — pitch stays in ±0.45 st.
    """
    try:
        st = _ep.semitones_for_pct(float(pitch_pct or 0.0))
    except Exception:
        st = 0.0
    return min(0.45, max(-0.45, st))


def normalize_lang(lang: str) -> str:
    s = str(lang or "").strip().lower()
    if s.startswith(("bn", "ben")):
        return "bn"
    if s.startswith(("hi", "hin")):
        return "hi"
    if s.startswith("en"):
        return "en"
    # v3.2.3: unknown/empty falls back to the agent default (Hindi),
    # never to a garbage two-letter code that matches no engine.
    return s[:2] if s[:2] in ("bn", "hi", "en") else "hi"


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
            except Exception as _e:
                # v3.0.0: never fail silently again — a dead piper load
                # used to fall through to tiny-swara/Hindi with no trace.
                print(f"[OfflineTTS] piper voice '{self.lang}' load FAILED: "
                      f"{type(_e).__name__}: {_e}")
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

            # v2.9.7: synthesize SENTENCE BY SENTENCE with per-sentence
            # prosody (! brightens/pushes, ? lifts/lingers, … trails off)
            # instead of one flat speed/volume for the whole reply, and
            # normalize loudness at the end (piper float output peaks
            # well below 1.0 and sounded noticeably soft vs Live).
            base_speed = float(params.get("speed", 1.0) or 1.0)
            pause_scale = float(params.get("pause_scale", 1.0) or 1.0)
            base_volume = float(params.get("volume", 1.0) or 1.0)
            sentences = [s for s in _SENT_SPLIT.findall(str(text or "")) if s.strip()] or [str(text or "")]
            pieces: list[np.ndarray] = []
            sr = 22050
            for sent in sentences:
                pros = _ep.sentence_prosody(sent)
                cfg = SynthesisConfig(
                    length_scale=1.0 / max(base_speed * float(pros["speed_mult"]), 0.4),
                    sentence_silence=0.0,
                )
                chunks = list(voice.synthesize(sent, syn_config=cfg))
                if not chunks:
                    continue
                sr = int(chunks[0].sample_rate)
                audio = np.concatenate(
                    [np.asarray(c.audio_float_array, dtype=np.float32).ravel() for c in chunks]
                )
                adj = dict(params)
                adj["volume"] = base_volume * float(pros["volume_mult"])
                shaped = _ep.shape_waveform(
                    audio, adj, float(extra_pitch_pct or 0.0) + float(pros["pitch_add"])
                )
                if shaped is None or shaped.size == 0:
                    continue
                pieces.append(np.asarray(shaped, dtype=np.float32).ravel())
                pause_n = int(sr * 0.15 * pause_scale * float(pros["pause_mult"]))
                if pause_n > 0:
                    pieces.append(np.zeros(pause_n, dtype=np.float32))
            if not pieces:
                return None
            full = np.concatenate(pieces) if len(pieces) > 1 else pieces[0]
            full = _ep.normalize_loudness(full)
            if full is None or full.size == 0:
                return None
            return full, sr
        except Exception:
            return None


class _TinySwaraEngine:
    """Bengali tiny-swara INT8 (BF female / BM male, 24 kHz, Apache-2.0)."""

    SR = 24000

    def __init__(self):
        self._session = None
        self._vocab: dict[str, int] | None = None
        self._vocab_keys: list[str] = []
        self._lexicon: dict[str, str] = {}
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
                vpath = _swara_json_path("tiny_swara_vocab.json")
                if vpath is None:
                    raise FileNotFoundError(
                        "tiny_swara_vocab.json not bundled (core/voice)")
                self._vocab = json.loads(Path(vpath).read_text(encoding="utf-8"))
                try:
                    lpath = _swara_json_path("tiny_swara_lexicon.json")
                    if lpath is not None:
                        self._lexicon = json.loads(
                            Path(lpath).read_text(encoding="utf-8"))
                except Exception:
                    self._lexicon = {}
                self._vocab_keys = sorted(
                    (k for k in self._vocab if k and not k.startswith("<")),
                    key=len,
                    reverse=True,
                )
                from piper_tts.phonemize_espeak import EspeakPhonemizer

                self._phonemizer = EspeakPhonemizer()
            except Exception as _e:
                print(f"[OfflineTTS] tiny-swara load FAILED: "
                      f"{type(_e).__name__}: {_e}")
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
            return _swara_json_path("tiny_swara_vocab.json") is not None
        except Exception:
            return False

    # -- phonemization ---------------------------------------------------
    def _phoneme_chars(self, sentence: str):
        """Flatten phonemizer output to [(char, stress)] with REAL lexical
        stress. espeak emits \u02c8 (primary) / \u02cc (secondary) as
        standalone entries right before the stressed phoneme; feeding the
        model all-zero stress (the old behaviour) made Bengali speech flat
        and robotic. Latin runs route through the bundled lexicon (known
        English words get their Bengali spelling) or en-us phonemes,
        mirroring the upstream reference frontend."""
        phonemizer = self._phonemizer
        lexicon = getattr(self, "_lexicon", {}) or {}
        chars: list[tuple[str, int]] = []

        def _emit(groups, lead_space=False):
            pending = 0
            flat = []
            for group in groups or []:
                for entry in group or []:
                    flat.append(str(entry))
            if lead_space and flat and flat[0] != " ":
                chars.append((" ", 0))
            for entry in flat:
                if entry == "\u02c8":
                    pending = 1
                    continue
                if entry == "\u02cc":
                    pending = 2
                    continue
                # Marks may also be prefixed inside a multi-char entry.
                buf = entry
                lvl = pending
                if "\u02c8" in buf:
                    lvl = 1
                    buf = buf.replace("\u02c8", "")
                if "\u02cc" in buf:
                    lvl = max(lvl, 2) if lvl else 2
                    buf = buf.replace("\u02cc", "")
                for ch in buf:
                    chars.append((ch, lvl))
                    lvl = 0  # stress belongs to the phoneme's first char
                pending = 0

        def _groups_for(text, voice):
            try:
                return phonemizer.phonemize(voice, text)
            except Exception:
                return []

        latin_re = re.compile(r"[A-Za-z][A-Za-z']*")
        pos = 0
        for m in latin_re.finditer(sentence):
            if m.start() > pos:
                _emit(_groups_for(sentence[pos:m.start()], "bn"))
            word = m.group(0)
            bn_spelling = lexicon.get(word.casefold())
            if bn_spelling:
                _emit(_groups_for(bn_spelling, "bn"), lead_space=True)
            else:
                _emit(_groups_for(word, "en-us"), lead_space=True)
            pos = m.end()
        if pos < len(sentence):
            _emit(_groups_for(sentence[pos:], "bn"))
        # Collapse duplicate spaces.
        out: list[tuple[str, int]] = []
        for ch, st in chars:
            if ch == " " and out and out[-1][0] == " ":
                continue
            out.append((ch, st))
        return out

    def _tokenize(self, sentence: str):
        """espeak bn phonemes → (tiny-swara token ids, parallel stress ids)."""
        vocab = self._vocab or {}
        chars = self._phoneme_chars(sentence)
        keys = self._vocab_keys or sorted(
            (k for k in vocab if k and not k.startswith("<")), key=len, reverse=True
        )
        max_key = max((len(k) for k in keys), default=1)
        ids: list[int] = [1]  # <bos>
        stress: list[int] = [0]
        i = 0
        while i < len(chars):
            ch, st = chars[i]
            if ch == " ":
                ids.append(3)  # <sp>
                stress.append(0)
                i += 1
                continue
            window = "".join(c for c, _s in chars[i:i + max_key])
            matched = None
            for k in keys:
                if window.startswith(k):
                    matched = k
                    break
            if matched is not None:
                ids.append(int(vocab[matched]))
                stress.append(max(s for _c, s in chars[i:i + len(matched)]))
                i += len(matched)
            else:
                ids.append(4)  # <unk>
                stress.append(st)
                i += 1
        ids.append(2)  # <eos>
        stress.append(0)
        if len(ids) > 512:
            ids = ids[:511] + [2]
            stress = stress[:511] + [0]
        return ids, stress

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
            pause_s = 0.25 * float(params.get("pause_scale", 1.0) or 1.0)
            pieces: list[np.ndarray] = []
            for sent in sentences:
                # v2.9.7: per-sentence prosody, same shaping as piper.
                # v2.9.9: speed remapped to the model's measured sweet
                # spot and pitch clamped to its safe band (see helpers).
                _pros = _ep.sentence_prosody(sent)
                sent_speed = _swara_model_speed(
                    speed * float(_pros["speed_mult"]))
                sent_pitch_shift = _swara_safe_semitones(
                    pitch_pct + float(_pros.get("pitch_add", 0.0)))
                silence = np.zeros(
                    int(self.SR * pause_s * float(_pros.get("pause_mult", 1.0))),
                    dtype=np.float32,
                )
                ids, stress_ids = self._tokenize(sent)
                if len(ids) <= 2:
                    continue
                feeds = {
                    "tokens": ort.OrtValue.ortvalue_from_numpy(
                        np.asarray([ids], dtype=np.int64)
                    ),
                    "stress": ort.OrtValue.ortvalue_from_numpy(
                        np.asarray([stress_ids], dtype=np.int64)
                    ),
                    "voice": ort.OrtValue.ortvalue_from_numpy(
                        np.asarray([voice_id], dtype=np.int64)
                    ),
                    "speed": ort.OrtValue.ortvalue_from_numpy(
                        np.asarray([sent_speed], dtype=np.float32)
                    ),
                    "pitch_shift": ort.OrtValue.ortvalue_from_numpy(
                        np.asarray([sent_pitch_shift], dtype=np.float32)
                    ),
                    "pitch_range": ort.OrtValue.ortvalue_from_numpy(
                        np.asarray([0.95], dtype=np.float32)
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
            # Never trail off into a long tail of silence: the per-
            # sentence pause after the FINAL sentence is dropped.
            while len(pieces) > 1 and not np.any(pieces[-1]):
                pieces.pop()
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

    def _note_engine(self, lang: str, engine: str) -> None:
        """Log (once per lang+engine) which bundled voice actually
        spoke — silent fallbacks made "robotic voice" reports
        undiagnosable. Cheap, never raises."""
        try:
            # Remember the most recently USED engine so callers (main's
            # offline-speak path) can surface it in the UI log (v3.0.0).
            self._last_engine = (str(lang), str(engine))
            seen = getattr(self, "_engine_seen", None)
            if seen is None:
                seen = self._engine_seen = set()
            key = (str(lang), str(engine))
            if key not in seen:
                seen.add(key)
                print(f"[OfflineTTS] {lang} voice via {engine}")
        except Exception:
            pass

    def __init__(self):
        self._piper = {
            "hi": _PiperEngine(
                "hi", "hi_IN-priyamvada-medium.onnx", "*priyamvada*.onnx"
            ),
            "bn": _PiperEngine(
                "bn",
                # v3.2.5: FP32 first — the master-plan decision keeps the
                # natural FP32 rasa voice (int8 sounds harsh/buzzy);
                # int8 stays only as a last-resort fallback. CI stages
                # FP32 only, so packaged behaviour is unchanged.
                "bn_IN-rasa_female-medium.onnx",
                "*rasa_female-medium.onnx",
                "bn_IN-rasa_female-medium-int8.onnx",
                "*rasa_female*.onnx",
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
            # Bengali mouth: natural piper (rasa_female) preferred; the
            # tiny-swara engine is the fallback voice.
            out["bn"] = bool(self._piper["bn"].available() or self._swara.available())
        except Exception:
            out["bn"] = False
        for lang, eng in self._piper.items():
            if lang == "bn":
                continue  # already resolved above (piper OR tiny-swara)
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
            # v2.9.7: never hand markdown/URLs/emoji to a phonemizer.
            clean = _ep.clean_text_for_speech(clean)
            if not clean:
                return None
            code = normalize_lang(lang)
            cid = str(character_id or "").strip().lower()
            prof_name = profile or _ep.resolve_profile(mode, mood)
            if prof_name == "calm" and cid in ("girlfriend", "sister"):
                prof_name = "sulky"  # অভিমান: soft-sulk for girlfriend/sister
            # v2.9.7: tilt delivery toward the REPLY's emotion (happy
            # news brighter, sad news softer/slower) instead of one
            # static character mood for every reply. Romantic detection
            # only rides the girlfriend mode (age-gated upstream in
            # main._character_runtime_style); anything else downgrades
            # to happy warmth.
            _detected = _ep.detect_text_emotion(clean)
            if _detected == "romantic" and str(mode or "").strip().lower() != "girlfriend":
                _detected = "happy"
            params, _eff_profile = _ep.blend_profile_params(prof_name, _detected)
            if code == "bn":
                # Natural piper female voice first (user directive: the
                # offline voice must sound human, sweet and female);
                # tiny-swara only when the piper voice is not bundled.
                bn_eng = self._piper.get("bn")
                if bn_eng is not None and bn_eng.available():
                    bn_adj = dict(params)
                    bn_adj["speed"] = float(bn_adj.get("speed", 1.0)) * float(
                        _ep.CHARACTER_SPEED.get(cid, 1.0)
                    )
                    bn_pitch = float(_ep.CHARACTER_PITCH_PCT.get(cid, 0.0))
                    res = bn_eng.synthesize(clean, bn_adj, bn_pitch)
                    if res is not None:
                        self._note_engine("bn", "piper-rasa")
                        return res
                _sw = self._swara.synthesize(clean, params, cid)
                if _sw is not None:
                    self._note_engine("bn", "tiny-swara")
                    return _sw
                # Last resort (v2.9.5): never silent while ANY mouth is
                # bundled — fall back hi → en so EN/HI/BN offline speech
                # always produces sound even if one voice fails to load.
                for _fb in ("hi", "en"):
                    _eng = self._piper.get(_fb)
                    if _eng is not None and _eng.available():
                        _adj = dict(params)
                        _adj["speed"] = float(_adj.get("speed", 1.0)) * float(
                            _ep.CHARACTER_SPEED.get(cid, 1.0))
                        _res = _eng.synthesize(
                            clean, _adj,
                            float(_ep.CHARACTER_PITCH_PCT.get(cid, 0.0)))
                        if _res is not None:
                            return _res
                return None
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
            _res = eng.synthesize(clean, adj, extra_pitch)
            if _res is not None:
                return _res
            # Sibling-voice fallback (v2.9.5): hi↔en never goes silent.
            for _fb in ("hi", "en"):
                if _fb == code:
                    continue
                _eng = self._piper.get(_fb)
                if _eng is not None and _eng.available():
                    _r = _eng.synthesize(clean, adj, extra_pitch)
                    if _r is not None:
                        return _r
            return None
        except Exception:
            return None
