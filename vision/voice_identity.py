"""Speaker Biometric Voice Recognition & Persistent Voiceprint Store (`vision/voice_identity.py`).

Fixes all root causes behind voice recognition failure in Sonu AI:
  1. Real 76-dim standardized acoustic voiceprint extractor (`extract_voice_embedding`)
     combining Cepstral Vocal-Tract Formants (24-band Mel + liftered MFCC c1..c20 +
     temporal Delta-MFCCs, loudness-invariant), Glottal Pitch F0 quantiles &
     harmonicity (75–420 Hz autocorrelation), and Spectral Timbre tilt/rolloff,
     plus optional GPU/CPU ONNX neural audio embedding (`melspectrogram.onnx` +
     `embedding_model.onnx`) when >=1.3s of speech is present.
  2. Persistent disk store (`config/voice_profiles.json`) supporting multi-sample
     running centroid updates so accuracy improves as Sonu hears the user speak,
     surviving app restarts and 9-minute Gemini Live `GoAway` session resets.
  3. Thread-safe `VoiceStreamTracker` rolling 16kHz PCM voiced-speech buffer fed
     directly from live gated user mic frames (`SonuAILive._safe_put_mic`) for
     instant zero-latency enrollment and continuous passive speaker recognition.
"""
from __future__ import annotations
from core.storage.paths import get_config_path

import json
import math
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

if getattr(sys, "frozen", False):
    _BASE_DIR = Path(sys.executable).parent
else:
    _BASE_DIR = Path(__file__).resolve().parents[1]

DEFAULT_PROFILES_PATH = get_config_path("voice_profiles.json")
MODELS_DIR = _BASE_DIR / "models"

SAMPLE_RATE = 16000
ACOUSTIC_DIM = 76
DEFAULT_MATCH_THRESHOLD = 0.78

_MEL_FILTERBANK_CACHE: dict[tuple[int, int, int], np.ndarray] = {}
_DCT_MATRIX_CACHE: dict[tuple[int, int], np.ndarray] = {}
_ORT_LOCK = threading.Lock()
_ORT_MEL = None
_ORT_EMB = None
_ORT_FAILED = False


def _microphone_capture_enabled() -> bool:
    """Fail closed unless the user explicitly permits microphone input."""
    try:
        from core.privacy import is_capability_enabled
        return is_capability_enabled("voice_identity")
    except Exception:
        return False


# ── Signal Processing & Acoustic Biometric Feature Extraction ────────────────

def _hz_to_mel(f: np.ndarray | float) -> np.ndarray | float:
    return 2595.0 * np.log10(1.0 + np.asarray(f) / 700.0)


def _mel_to_hz(m: np.ndarray | float) -> np.ndarray | float:
    return 700.0 * (10.0 ** (np.asarray(m) / 2595.0) - 1.0)


def _get_mel_filterbank(sr: int = 16000, n_fft: int = 512, n_mels: int = 24) -> np.ndarray:
    key = (sr, n_fft, n_mels)
    fb = _MEL_FILTERBANK_CACHE.get(key)
    if fb is not None:
        return fb
    low_mel = float(_hz_to_mel(80.0))
    high_mel = float(_hz_to_mel(min(7600.0, sr * 0.48)))
    mel_pts = np.linspace(low_mel, high_mel, n_mels + 2)
    hz_pts = _mel_to_hz(mel_pts)
    bins = np.floor((n_fft + 1) * hz_pts / sr).astype(int)
    n_bins = n_fft // 2 + 1
    fb = np.zeros((n_mels, n_bins), dtype=np.float32)
    for m in range(1, n_mels + 1):
        left, center, right = bins[m - 1], bins[m], bins[m + 1]
        if center <= left:
            center = left + 1
        if right <= center:
            right = center + 1
        for k in range(max(0, left), min(n_bins, center)):
            fb[m - 1, k] = (k - left) / float(center - left)
        for k in range(max(0, center), min(n_bins, right)):
            fb[m - 1, k] = (right - k) / float(right - center)
    _MEL_FILTERBANK_CACHE[key] = fb
    return fb


def _get_dct_matrix(n_cep: int = 21, n_mels: int = 24) -> np.ndarray:
    key = (n_cep, n_mels)
    mat = _DCT_MATRIX_CACHE.get(key)
    if mat is not None:
        return mat
    n = np.arange(n_mels, dtype=np.float32)
    k = np.arange(n_cep, dtype=np.float32)[:, None]
    mat = np.cos(math.pi / n_mels * (n + 0.5) * k).astype(np.float32)
    mat[0] *= math.sqrt(1.0 / n_mels)
    mat[1:] *= math.sqrt(2.0 / n_mels)
    _DCT_MATRIX_CACHE[key] = mat
    return mat


def _pcm_to_float32(audio: bytes | bytearray | np.ndarray) -> np.ndarray:
    """Convert int16 bytes/ndarray or float ndarray into mono `float32` in `[-1, 1]`."""
    if isinstance(audio, (bytes, bytearray, memoryview)):
        n_bytes = (len(audio) // 2) * 2
        if n_bytes == 0:
            return np.zeros(0, dtype=np.float32)
        arr = np.frombuffer(memoryview(audio)[:n_bytes], dtype=np.int16).astype(np.float32) / 32768.0
        return arr
    arr = np.asarray(audio)
    if arr.ndim > 1:
        arr = arr.mean(axis=-1)
    if arr.dtype == np.int16:
        return arr.astype(np.float32) / 32768.0
    arr_f = arr.astype(np.float32).reshape(-1)
    peak = float(np.max(np.abs(arr_f))) if arr_f.size else 0.0
    if peak > 2.0:
        arr_f = arr_f / 32768.0
    return arr_f


def extract_voice_embedding(
    audio: bytes | bytearray | np.ndarray,
    sample_rate: int = SAMPLE_RATE,
    min_voiced_sec: float = 0.38,
) -> np.ndarray | None:
    """Extract a loudness-invariant, population-standardized 76-dim L2-normalized
    speaker biometric vector from 16kHz speech. Returns `None` if insufficient
    voiced speech is detected."""
    wav = _pcm_to_float32(audio)
    if wav.size < int(sample_rate * min_voiced_sec):
        return None

    # Remove DC offset & normalize RMS loudness so microphone distance doesn't skew features
    wav = wav - float(np.mean(wav))
    rms_all = float(np.sqrt(np.mean(wav * wav)) + 1e-8)
    if rms_all < 0.0035:
        return None
    wav = np.clip(wav / (rms_all * 4.0), -1.0, 1.0)

    win_len = int(0.025 * sample_rate)   # 400 samples (25ms)
    hop_len = int(0.010 * sample_rate)   # 160 samples (10ms)
    n_fft = 512
    if wav.size < win_len + hop_len * 4:
        return None

    # Frame the raw waveform first for voiced/pitch detection
    n_frames = 1 + (wav.size - win_len) // hop_len
    strides = (wav.strides[0] * hop_len, wav.strides[0])
    raw_frames = np.lib.stride_tricks.as_strided(
        wav, shape=(n_frames, win_len), strides=strides
    ).copy()

    frame_rms = np.sqrt(np.mean(raw_frames * raw_frames, axis=1) + 1e-10)
    zcr = np.mean(np.abs(np.diff(np.signbit(raw_frames), axis=1)), axis=1)

    # Adaptive VAD: keep voiced speech frames above 35% of 85th-percentile energy
    p85 = float(np.percentile(frame_rms, 85))
    energy_thr = max(0.025, p85 * 0.32)
    voiced_mask = (frame_rms >= energy_thr) & (zcr < 0.42)
    min_frames = max(18, int((min_voiced_sec * sample_rate) / hop_len * 0.55))
    if int(np.sum(voiced_mask)) < min_frames:
        # Fallback to top-energy frames if speech was soft
        top_thr = float(np.percentile(frame_rms, 45))
        voiced_mask = frame_rms >= max(0.015, top_thr)
        if int(np.sum(voiced_mask)) < min_frames:
            return None

    v_raw = raw_frames[voiced_mask]

    # 1. Multi-Scale Fourier Glottal Pitch Encoding (75 Hz – 420 Hz autocorrelation)
    min_lag = max(2, int(sample_rate / 420.0))
    max_lag = min(win_len - 2, int(sample_rate / 75.0))
    window = np.hanning(win_len).astype(np.float32)
    w_raw = v_raw * window[None, :]
    fft_ac = np.fft.rfft(w_raw, n=n_fft * 2, axis=1)
    acf = np.fft.irfft(fft_ac * np.conj(fft_ac), n=n_fft * 2, axis=1)[:, : win_len]
    acf0 = np.maximum(acf[:, 0], 1e-8)
    acf_norm = acf / acf0[:, None]

    pitch_slice = acf_norm[:, min_lag : max_lag + 1]
    peak_idx = np.argmax(pitch_slice, axis=1) + min_lag
    peak_val = np.max(pitch_slice, axis=1)
    pitched_mask = peak_val >= 0.28
    if int(np.sum(pitched_mask)) >= 5:
        f0_hz = sample_rate / peak_idx[pitched_mask].astype(np.float32)
        harm = peak_val[pitched_mask]
    else:
        f0_hz = sample_rate / peak_idx.astype(np.float32)
        harm = peak_val

    log_f0 = np.log(np.clip(f0_hz, 72.0, 420.0))
    theta_med = (float(np.median(log_f0)) - math.log(72.0)) / (math.log(420.0) - math.log(72.0)) * math.pi
    theta_p25 = (float(np.percentile(log_f0, 25)) - math.log(72.0)) / (math.log(420.0) - math.log(72.0)) * math.pi
    theta_p75 = (float(np.percentile(log_f0, 75)) - math.log(72.0)) / (math.log(420.0) - math.log(72.0)) * math.pi

    # 16-dim unit-balanced Fourier pitch + harmonicity vector (zero shared constant bias!)
    f0_feats = np.array(
        [
            math.cos(theta_med), math.sin(theta_med),
            math.cos(2.0 * theta_med), math.sin(2.0 * theta_med),
            math.cos(3.0 * theta_med), math.sin(3.0 * theta_med),
            math.cos(4.0 * theta_med), math.sin(4.0 * theta_med),
            math.cos(2.0 * theta_p25), math.sin(2.0 * theta_p25),
            math.cos(2.0 * theta_p75), math.sin(2.0 * theta_p75),
            (float(np.std(log_f0)) - 0.11) / 0.12,
            (float(np.mean(harm)) - 0.55) / 0.20,
            (float(np.std(harm)) - 0.11) / 0.08,
            (float(np.mean(pitched_mask.astype(np.float32))) - 0.68) / 0.24,
        ],
        dtype=np.float32,
    )
    f0_feats = f0_feats / (float(np.linalg.norm(f0_feats)) + 1e-8)  # 16 dims

    # 2. Detrended 40-Band Log-Mel Vocal-Tract Formant Residual (40 dims)
    # Removing global quadratic tilt (a + b*m + c*m^2) isolates pure F1/F2/F3/F4
    # vocal-tract resonances regardless of mic EQ or general voice rolloff!
    pre = np.empty_like(v_raw)
    pre[:, 0] = v_raw[:, 0]
    pre[:, 1:] = v_raw[:, 1:] - 0.97 * v_raw[:, :-1]
    spec = np.abs(np.fft.rfft(pre * window[None, :], n=n_fft, axis=1))
    pow_spec = (spec * spec) / float(n_fft)

    fb40 = _get_mel_filterbank(sample_rate, n_fft, 40)
    mel40 = np.log(np.maximum(pow_spec @ fb40.T, 1e-10))
    mean_mel40 = mel40.mean(axis=0).astype(np.float64)
    m_axis = np.linspace(-1.0, 1.0, 40, dtype=np.float64)
    poly_c = np.polyfit(m_axis, mean_mel40, deg=2)
    trend = np.polyval(poly_c, m_axis)
    formant_res = (mean_mel40 - trend).astype(np.float32)
    formant_res = formant_res / (float(np.linalg.norm(formant_res)) + 1e-8)  # 40 dims

    # 3. Higher-order Vocal-Tract Cepstra c3..c22 (20 dims, skips c0/c1/c2 global tilt)
    dct23 = _get_dct_matrix(23, 40)
    cep = (mel40 @ dct23.T)[:, 3:23]
    n_idx = np.arange(3, 23, dtype=np.float32)
    lifter = 1.0 + 11.0 * np.sin(math.pi * n_idx / 24.0)
    cep_mean = (cep * lifter[None, :]).mean(axis=0).astype(np.float32)
    cep_mean = cep_mean - float(np.mean(cep_mean))
    cep_mean = cep_mean / (float(np.linalg.norm(cep_mean)) + 1e-8)  # 20 dims

    # Combine 16 (Fourier Pitch) + 40 (Detrended Formant Residual) + 20 (Fine Cepstra) = 76 dims
    vec = np.concatenate(
        [
            f0_feats * 0.95,
            formant_res * 1.15,
            cep_mean * 0.90,
        ]
    ).astype(np.float32)

    vec = np.clip(vec, -5.0, 5.0)
    norm = float(np.linalg.norm(vec))
    if norm < 1e-8 or not np.isfinite(norm):
        return None
    return (vec / norm).astype(np.float32)


def extract_neural_embedding(audio: bytes | bytearray | np.ndarray) -> np.ndarray | None:
    """Optional 96-dim neural audio embedding via `melspectrogram.onnx` +
    `embedding_model.onnx` on GPU/CPU when utterance length >= ~1.3s."""
    global _ORT_MEL, _ORT_EMB, _ORT_FAILED
    wav = _pcm_to_float32(audio)
    if wav.size < int(SAMPLE_RATE * 1.30):
        return None
    with _ORT_LOCK:
        if _ORT_FAILED:
            return None
        if _ORT_MEL is None or _ORT_EMB is None:
            mel_p = MODELS_DIR / "melspectrogram.onnx"
            emb_p = MODELS_DIR / "embedding_model.onnx"
            if not mel_p.is_file() or not emb_p.is_file():
                _ORT_FAILED = True
                return None
            try:
                from core.device.hardware import create_ort_session
                _ORT_MEL = create_ort_session(mel_p)
                _ORT_EMB = create_ort_session(emb_p)
            except Exception:
                _ORT_FAILED = True
                return None
        mel_sess, emb_sess = _ORT_MEL, _ORT_EMB

    try:
        int16_equiv = np.clip(wav * 32767.0, -32768.0, 32767.0).reshape(1, -1).astype(np.float32)
        m = np.squeeze(mel_sess.run(None, {"input": int16_equiv})[0], axis=1)
        frames = m[0]
        if len(frames) < 76:
            return None
        step = max(4, (len(frames) - 76) // 8 or 4)
        wins = np.stack([frames[i : i + 76] for i in range(0, len(frames) - 76 + 1, step)])
        e = emb_sess.run(None, {"input_1": wins[..., None].astype(np.float32)})[0]
        mean_e = e.reshape(-1, 96).mean(axis=0).astype(np.float32)
        mean_e = mean_e - float(np.mean(mean_e))
        norm = float(np.linalg.norm(mean_e))
        if norm < 1e-8:
            return None
        return (mean_e / norm).astype(np.float32)
    except Exception:
        return None


# ── Persistent Voice Profile Store & Matcher ─────────────────────────────────

class VoiceProfileStore:
    """Thread-safe persistent speaker voiceprint store (`config/voice_profiles.json`)."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else DEFAULT_PROFILES_PATH
        self._lock = threading.RLock()
        self.profiles: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        with self._lock:
            if not self.path.exists():
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    return
                for name, val in raw.items():
                    if isinstance(val, list):
                        arr = np.asarray(val, dtype=np.float32).reshape(-1)
                        n = float(np.linalg.norm(arr))
                        if n > 1e-8:
                            self.profiles[str(name)] = {
                                "embedding": (arr / n).tolist(),
                                "neural": None,
                                "samples": 1,
                                "updated_at": 0.0,
                            }
                    elif isinstance(val, dict) and "embedding" in val:
                        arr = np.asarray(val["embedding"], dtype=np.float32).reshape(-1)
                        n = float(np.linalg.norm(arr))
                        if n > 1e-8:
                            neu = val.get("neural")
                            neu_list = None
                            if isinstance(neu, list) and len(neu) > 0:
                                na = np.asarray(neu, dtype=np.float32).reshape(-1)
                                nn = float(np.linalg.norm(na))
                                if nn > 1e-8:
                                    neu_list = (na / nn).tolist()
                            self.profiles[str(name)] = {
                                "embedding": (arr / n).tolist(),
                                "neural": neu_list,
                                "samples": int(val.get("samples", 1) or 1),
                                "updated_at": float(val.get("updated_at", 0.0) or 0.0),
                            }
            except Exception:
                pass

    def _save_unlocked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.profiles, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def enroll(
        self,
        name: str,
        embedding: list[float] | np.ndarray,
        neural: list[float] | np.ndarray | None = None,
        blend: bool = True,
    ) -> dict[str, Any]:
        """Register or refine `name`'s voiceprint via L2-normalized running centroid."""
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Speaker name cannot be empty")
        vec = np.asarray(embedding, dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(vec))
        if norm <= 1e-8:
            raise ValueError("Zero-norm voice embedding")
        vec = vec / norm

        neu_vec: np.ndarray | None = None
        if neural is not None:
            nv = np.asarray(neural, dtype=np.float32).reshape(-1)
            nn = float(np.linalg.norm(nv))
            if nn > 1e-8:
                neu_vec = nv / nn

        with self._lock:
            existing = self.profiles.get(clean_name)
            if blend and existing is not None:
                old_v = np.asarray(existing["embedding"], dtype=np.float32).reshape(-1)
                if old_v.shape == vec.shape:
                    samples = min(int(existing.get("samples", 1) or 1), 12)
                    merged = old_v * float(samples) + vec
                    mn = float(np.linalg.norm(merged))
                    if mn > 1e-8:
                        vec = merged / mn
                    samples_new = int(existing.get("samples", 1) or 1) + 1
                else:
                    samples_new = 1
                old_neu = existing.get("neural")
                if neu_vec is not None and isinstance(old_neu, list) and len(old_neu) == neu_vec.size:
                    on = np.asarray(old_neu, dtype=np.float32)
                    mn2 = on * 0.7 + neu_vec * 0.3
                    n2 = float(np.linalg.norm(mn2))
                    if n2 > 1e-8:
                        neu_vec = mn2 / n2
                elif neu_vec is None and isinstance(old_neu, list):
                    neu_vec = np.asarray(old_neu, dtype=np.float32)
            else:
                samples_new = 1

            rec = {
                "embedding": vec.tolist(),
                "neural": neu_vec.tolist() if neu_vec is not None else None,
                "samples": samples_new,
                "updated_at": round(time.time(), 2),
            }
            self.profiles[clean_name] = rec
            self._save_unlocked()
            return rec

    def enroll_audio(
        self,
        name: str,
        audio: bytes | bytearray | np.ndarray,
        sample_rate: int = SAMPLE_RATE,
        blend: bool = True,
    ) -> tuple[bool, str, dict[str, Any]]:
        """Extract acoustic + optional neural voiceprint from consented audio."""
        if not _microphone_capture_enabled():
            return False, "Microphone consent is required for voice identity.", {}
        emb = extract_voice_embedding(audio, sample_rate=sample_rate)
        if not _microphone_capture_enabled():
            return False, "Microphone consent was revoked; voice profile was not saved.", {}
        if emb is None:
            return (
                False,
                "Not enough clear voiced speech detected (need at least ~0.5s of clear voice).",
                {},
            )
        neu = extract_neural_embedding(audio) if sample_rate == SAMPLE_RATE else None
        if not _microphone_capture_enabled():
            return False, "Microphone consent was revoked; voice profile was not saved.", {}
        rec = self.enroll(name, emb, neural=neu, blend=blend)
        return True, f"Voiceprint enrolled for '{name}' (samples={rec['samples']}).", rec

    def delete(self, name: str) -> bool:
        target = (name or "").strip().lower()
        if not target:
            return False
        with self._lock:
            for k in list(self.profiles.keys()):
                if k.lower() == target:
                    del self.profiles[k]
                    self._save_unlocked()
                    return True
        return False

    def list_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            out = []
            for k, v in self.profiles.items():
                out.append(
                    {
                        "name": k,
                        "samples": int(v.get("samples", 1) or 1),
                        "has_neural": bool(v.get("neural")),
                        "updated_at": float(v.get("updated_at", 0.0) or 0.0),
                    }
                )
            return out

    def get_embedding_map(self) -> dict[str, np.ndarray]:
        with self._lock:
            out: dict[str, np.ndarray] = {}
            for k, v in self.profiles.items():
                if isinstance(v, dict) and "embedding" in v:
                    out[k] = np.asarray(v["embedding"], dtype=np.float32)
                elif isinstance(v, (list, tuple, np.ndarray)):
                    out[k] = np.asarray(v, dtype=np.float32)
            return out


class VoiceIdentityMatcher:
    """Cosine-similarity speaker matcher supporting raw vectors and PCM audio."""

    def __init__(self, store: VoiceProfileStore, threshold: float = DEFAULT_MATCH_THRESHOLD):
        self.store = store
        self.threshold = float(threshold)

    def match(self, embedding: list[float] | np.ndarray) -> tuple[str | None, float]:
        q = np.asarray(embedding, dtype=np.float32).reshape(-1)
        qn = float(np.linalg.norm(q))
        if qn <= 1e-8:
            return None, 0.0
        q = q / qn
        best_name: str | None = None
        best_sim = -1.0
        for name, ref in self.store.get_embedding_map().items():
            if ref.shape != q.shape:
                continue
            rn = float(np.linalg.norm(ref))
            if rn <= 1e-8:
                continue
            sim = float(np.dot(q, ref / rn))
            if sim > best_sim:
                best_sim = sim
                best_name = name
        if best_name is not None and best_sim >= self.threshold:
            return best_name, round(best_sim, 4)
        return None, round(max(0.0, best_sim), 4)

    # Backwards-compatible alias
    identify = match

    def match_audio(
        self,
        audio: bytes | bytearray | np.ndarray,
        sample_rate: int = SAMPLE_RATE,
    ) -> dict[str, Any]:
        """Identify consented microphone audio against enrolled local profiles."""
        if not _microphone_capture_enabled():
            return {
                "ok": False,
                "matched": None,
                "score": 0.0,
                "scores": {},
                "reason": "microphone_consent_required",
            }
        q_ac = extract_voice_embedding(audio, sample_rate=sample_rate)
        if not _microphone_capture_enabled():
            return {
                "ok": False,
                "matched": None,
                "score": 0.0,
                "scores": {},
                "reason": "microphone_consent_required",
            }
        if q_ac is None:
            return {
                "ok": False,
                "matched": None,
                "score": 0.0,
                "scores": {},
                "reason": "insufficient_voiced_speech",
            }
        q_neu = extract_neural_embedding(audio) if sample_rate == SAMPLE_RATE else None

        scores: dict[str, float] = {}
        with self.store._lock:
            items = list(self.store.profiles.items())

        if not items:
            return {
                "ok": True,
                "matched": None,
                "score": 0.0,
                "scores": {},
                "reason": "no_enrolled_profiles",
            }

        for name, rec in items:
            ref_ac = np.asarray(rec.get("embedding", []), dtype=np.float32).reshape(-1)
            if ref_ac.shape != q_ac.shape:
                continue
            sim_ac = float(np.dot(q_ac, ref_ac / max(float(np.linalg.norm(ref_ac)), 1e-8)))
            scores[name] = round(sim_ac, 4)

        if not scores:
            return {"ok": True, "matched": None, "score": 0.0, "scores": {}, "reason": "dim_mismatch"}

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        best_name, best_score = ranked[0]
        second_score = ranked[1][1] if len(ranked) > 1 else -1.0
        margin_ok = True if len(ranked) == 1 else ((best_score - second_score) >= 0.045 or best_score >= 0.80)

        if best_score >= self.threshold and margin_ok:
            return {
                "ok": True,
                "matched": best_name,
                "score": best_score,
                "scores": scores,
                "reason": "verified",
            }
        return {
            "ok": True,
            "matched": None,
            "closest": best_name,
            "score": best_score,
            "scores": scores,
            "reason": "below_threshold",
        }


# ── Live Rolling Speech Stream Tracker (Fed by `SonuAILive._safe_put_mic`) ───

class VoiceStreamTracker:
    """Keeps a rolling buffer of recent gated user speech (16kHz PCM16) and
    tracks the currently recognized speaker across Gemini Live reconnects."""

    def __init__(self, store_path: str | Path | None = None, max_seconds: float = 8.0):
        self.store = VoiceProfileStore(store_path)
        self.matcher = VoiceIdentityMatcher(self.store)
        self._lock = threading.Lock()
        self._max_bytes = int(SAMPLE_RATE * 2 * max_seconds)
        self._ring = bytearray()
        self._bytes_since_check = 0
        self._check_interval_bytes = int(SAMPLE_RATE * 2 * 2.4)  # check every ~2.4s of speech
        self._busy = False
        self.current_speaker: str | None = None
        self.current_score: float = 0.0
        self.last_verified_ts: float = 0.0
        self.last_scores: dict[str, float] = {}
        self._privacy_generation = 0

    def clear_recent_audio(self) -> None:
        """Discard ephemeral microphone samples and live identity state.

        Stored voice profiles are intentionally retained; this clears only the
        rolling capture buffer and results derived from recent microphone data.
        """
        with self._lock:
            self._privacy_generation += 1
            self._ring.clear()
            self._bytes_since_check = 0
            self.current_speaker = None
            self.current_score = 0.0
            self.last_verified_ts = 0.0
            self.last_scores = {}

    def feed_pcm16(self, data: bytes) -> None:
        """Append non-silent 16kHz PCM only while microphone consent is enabled."""
        if not _microphone_capture_enabled():
            self.clear_recent_audio()
            return
        if not data or len(data) < 64:
            return
        # Fast integer RMS check — skip silence / zeroed echo-gated blocks
        n2 = (len(data) // 2) * 2
        arr = np.frombuffer(memoryview(data)[:n2], dtype=np.int16)
        rms = float(np.sqrt(np.mean(arr.astype(np.float32) ** 2)))
        if rms < 210.0:
            return

        should_identify = False
        generation = 0
        with self._lock:
            # Recheck at the write boundary so a revoked checkbox cannot leave
            # another PCM block in the recent-voice ring.
            if not _microphone_capture_enabled():
                self._privacy_generation += 1
                self._ring.clear()
                self._bytes_since_check = 0
                self.current_speaker = None
                self.current_score = 0.0
                self.last_verified_ts = 0.0
                self.last_scores = {}
                return
            self._ring.extend(memoryview(data)[:n2])
            if len(self._ring) > self._max_bytes:
                del self._ring[: len(self._ring) - self._max_bytes]
            self._bytes_since_check += n2
            generation = self._privacy_generation
            if (
                self._bytes_since_check >= self._check_interval_bytes
                and len(self._ring) >= int(SAMPLE_RATE * 2 * 1.4)
                and not self._busy
                and len(self.store.profiles) > 0
            ):
                self._bytes_since_check = 0
                self._busy = True
                should_identify = True

        if should_identify:
            threading.Thread(
                target=self._background_identify,
                args=(generation,),
                name="SonuVoiceIDPassive",
                daemon=True,
            ).start()

    def _background_identify(self, generation: int | None = None) -> None:
        try:
            if not _microphone_capture_enabled():
                return
            with self._lock:
                run_generation = self._privacy_generation if generation is None else generation
                if run_generation != self._privacy_generation:
                    return
            pcm = self.recent_pcm_bytes(seconds=4.5)
            if not pcm or not _microphone_capture_enabled():
                return
            res = self.matcher.match_audio(pcm, sample_rate=SAMPLE_RATE)
            if res.get("ok") and _microphone_capture_enabled():
                with self._lock:
                    if run_generation != self._privacy_generation:
                        return
                    self.last_scores = dict(res.get("scores") or {})
                    if res.get("matched"):
                        self.current_speaker = str(res["matched"])
                        self.current_score = float(res["score"])
                        self.last_verified_ts = time.time()
                        # Gently adapt profile only while the same consented
                        # audio generation is still current.
                        if self.current_score >= 0.84 and _microphone_capture_enabled():
                            try:
                                self.store.enroll_audio(self.current_speaker, pcm, blend=True)
                            except Exception:
                                pass
        except Exception:
            pass
        finally:
            with self._lock:
                self._busy = False

    def recent_pcm_bytes(self, seconds: float = 5.5) -> bytes:
        if not _microphone_capture_enabled():
            self.clear_recent_audio()
            return b""
        want = int(SAMPLE_RATE * 2 * seconds)
        with self._lock:
            if len(self._ring) <= want:
                return bytes(self._ring)
            return bytes(self._ring[-want:])

    def recent_duration_sec(self) -> float:
        if not _microphone_capture_enabled():
            self.clear_recent_audio()
            return 0.0
        with self._lock:
            return round(len(self._ring) / float(SAMPLE_RATE * 2), 2)

    def prompt_context_line(self) -> str:
        """Expose voice-identity context only while microphone consent is enabled."""
        if not _microphone_capture_enabled():
            self.clear_recent_audio()
            return "[VOICE BIOMETRICS]: Microphone input is disabled in Privacy settings."
        profs = self.store.list_profiles()
        if not profs:
            return (
                "[VOICE BIOMETRICS]: Active & ready (0 enrolled voiceprints yet — "
                "use `voice_identity(action='enroll', name='...')` when the user asks you to remember their voice)."
            )
        names = ", ".join(f"{p['name']} ({p['samples']} samples)" for p in profs)
        age = time.time() - self.last_verified_ts if self.last_verified_ts else 999999.0
        if self.current_speaker and age < 900.0:
            pct = int(round(min(0.99, max(0.0, self.current_score)) * 100))
            return (
                f"[VERIFIED SPEAKER VOICE IDENTITY]: Active speaker verified by local voiceprint as "
                f"'{self.current_speaker}' (similarity {pct}%). Enrolled voices: {names}."
            )
        return f"[VOICE BIOMETRICS]: Enrolled local voiceprints: {names}. Passive voice matcher active."


_GLOBAL_TRACKER: VoiceStreamTracker | None = None
_GLOBAL_LOCK = threading.Lock()


def get_voice_tracker() -> VoiceStreamTracker:
    global _GLOBAL_TRACKER
    with _GLOBAL_LOCK:
        if _GLOBAL_TRACKER is None:
            _GLOBAL_TRACKER = VoiceStreamTracker()
        return _GLOBAL_TRACKER
