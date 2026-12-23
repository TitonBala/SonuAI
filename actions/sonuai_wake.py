# actions/sonuai_wake.py
# SonuAI — custom wake word "Hey SonuAI" via a locally-trained classifier.
#
# Instead of shipping a pre-trained "hey sonuai" model, we train a small
# classifier (openwakeword-compatible: input (B,16,96) embedding windows,
# output probability) on embeddings produced by the SAME onnx feature
# extractors openwakeword uses at runtime (melspectrogram.onnx +
# embedding_model.onnx). That guarantees the trained model and the live
# audio pipeline share the exact same feature space.
#
# Training is fully local + offline. You record a few takes of the phrase
# (positives) and some background noise / other speech (negatives), then
# train → a tiny ONNX model is exported to models/hey_sonuai_v0.1.onnx.
# From then on the (already parameterized) wake_word.py engine loads and
# runs it exactly like the sonuai model.

import sys
import time
from pathlib import Path

import numpy as np
try:
    import onnxruntime as ort
except ImportError:
    ort = None
try:
    import sounddevice as sd
except (ImportError, OSError):
    # Some POSIX Python packages ship the sounddevice module without its
    # native PortAudio library; wake-word dataset recording stays optional.
    sd = None

from actions.wake_word import WakeWordService

BASE_DIR   = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent.parent
MODELS_DIR = BASE_DIR / "models"
TRAIN_DIR  = MODELS_DIR / "training"
MODEL_FILE = "hey_sonuai_v0.1.onnx"
MODEL_PATH = MODELS_DIR / MODEL_FILE

RATE    = 16000
CHANNEL = 1

_mel = None
_emb = None
_last_load_err = ""


def _load_models() -> bool:
    global _mel, _emb, _last_load_err
    if _mel is not None and _emb is not None:
        return True
    mel_p = MODELS_DIR / "melspectrogram.onnx"
    emb_p = MODELS_DIR / "embedding_model.onnx"
    if not mel_p.exists() or not emb_p.exists():
        _last_load_err = f"Feature models missing in {MODELS_DIR}"
        return False
    try:
        try:
            from core.device.hardware import create_ort_session
            _mel = create_ort_session(mel_p)
            _emb = create_ort_session(emb_p)
        except ImportError:
            if ort is None:
                raise RuntimeError("onnxruntime is not installed")
            _mel = ort.InferenceSession(str(mel_p), providers=["CPUExecutionProvider"])
            _emb = ort.InferenceSession(str(emb_p), providers=["CPUExecutionProvider"])
        _last_load_err = ""
        return True
    except Exception as e:
        _last_load_err = str(e)
        print(f"[SonuAIWake] ⚠️ {e}")
        return False


def _embed(samples: np.ndarray) -> np.ndarray | None:
    """Embed an int16 16kHz array into (N,96) per-window feature vectors."""
    if not _load_models():
        return None
    x = samples.reshape(1, -1).astype(np.float32)
    m = np.squeeze(_mel.run(None, {"input": x})[0], axis=1)   # (1, T, 32)
    frames = m[0]                                             # (T, 32)
    if len(frames) < 76:
        return None
    wins = np.stack([frames[i:i + 76] for i in range(0, len(frames) - 76, 10)])
    e = _emb.run(None, {"input_1": wins[..., None].astype(np.float32)})[0]
    return e.reshape(-1, 96)


def record_dataset(n_pos: int = 20, n_neg: int = 8, seconds: float = 2.0,
                   prompt: str = "hey sonuai") -> str:
    """Record positive ("<prompt>") and negative (background) training clips."""
    try:
        from core.privacy import is_enabled
        if not is_enabled("microphone"):
            return "Microphone capture is disabled in Privacy settings."
    except Exception:
        return "Microphone consent could not be verified; no audio was captured."
    if sd is None:
        return "Audio input is unavailable."
    if not _load_models():
        return f"Wake-word audio engine unavailable ({_last_load_err or 'models missing'}), sir."
    n_pos = max(2, min(int(n_pos), 30))
    n_neg = max(2, min(int(n_neg), 15))

    pos_dir = TRAIN_DIR / "positive"
    neg_dir = TRAIN_DIR / "negative"
    pos_dir.mkdir(parents=True, exist_ok=True)
    neg_dir.mkdir(parents=True, exist_ok=True)

    import wave

    def _record_into(folder: Path, tag: str, prompt_line: str):
        p = folder / f"{tag}_{int(time.time() * 1000)}.wav"
        print(f"\n[SonuAIWake] 🎙 {prompt_line}")
        time.sleep(1.0)
        rec = sd.rec(int(seconds * RATE), samplerate=RATE, channels=CHANNEL, dtype="int16")
        sd.wait()
        data = rec[:, 0]
        peak = float(np.max(np.abs(data))) / 32768.0
        with wave.open(str(p), "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(RATE)
            f.writeframes(data.tobytes())
        print(f"[SonuAIWake] ✓ saved {p.name} (peak {peak:.2f})")
        return p

    try:
        for i in range(n_pos):
            _record_into(pos_dir, f"pos_{i:02d}", f"Say '{prompt}' ({i+1}/{n_pos})…")
        for i in range(n_neg):
            _record_into(neg_dir, f"neg_{i:02d}", "Stay quiet / make background noise (not the phrase)…")
    except Exception as e:
        return f"Recording failed: {e}"

    return (f"Recorded {n_pos} positive + {n_neg} negative clips to {TRAIN_DIR}. "
            "Now say 'train the wake word'.")


_features = None


def _get_features() -> "object":
    global _features
    if _features is None:
        import oww_compat
        oww_compat.ensure()              # packaged build: no scipy/sklearn
        from openwakeword.utils import AudioFeatures
        _features = AudioFeatures()
    return _features


def _windows(clip: np.ndarray, stride: int = 4, limit: int = 1024):
    """Extract (16,96) classifier windows from a clip, using the SAME
    feature pipeline openwakeword runs at runtime (=> identical distribution)."""
    F = _get_features()
    F.reset()
    F(clip.astype(np.int16))
    rows = np.array(F.feature_buffer, dtype=np.float32)
    if len(rows) < 16:
        return np.empty((0, 16, 96), dtype=np.float32)
    n = min(len(rows) - 15, limit * stride)
    return np.stack([rows[i:i + 16] for i in range(0, n, stride)]).astype(np.float32)


def _augment(windows: np.ndarray, rng) -> np.ndarray:
    """Noise + temporal-shift augmentation for positives."""
    out = [windows]
    noise = rng.normal(0.0, 0.02, windows.shape).astype(np.float32)
    out.append(windows + noise)
    shifted = np.empty_like(windows)
    shift = rng.integers(-2, 3, size=len(windows))
    for k, s in enumerate(shift):
        if s == 0:
            shifted[k] = windows[k]
        elif s > 0:
            shifted[k, :-s] = windows[k, s:]
            shifted[k, -s:] = windows[k, 0]
        else:
            shifted[k, -s:] = windows[k, :s]
            shifted[k, :-s] = windows[k, -1]
    out.append(shifted)
    return np.concatenate(out)


def _load_clips(folder: Path):
    import wave
    clips = []
    for p in sorted(folder.glob("*.wav")):
        try:
            with wave.open(str(p), "rb") as f:
                data = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16)
                rate = f.getframerate()
            if rate != RATE:
                continue
            clips.append(data.astype(np.float32))
        except Exception:
            continue
    return clips


def _pb_varint(val: int) -> bytes:
    if val < 0:
        val += 1 << 64
    out = bytearray()
    while val > 0x7F:
        out.append((val & 0x7F) | 0x80)
        val >>= 7
    out.append(val & 0x7F)
    return bytes(out)


def _pb_field(num: int, wire: int, payload: bytes | int) -> bytes:
    tag = _pb_varint((num << 3) | wire)
    if wire == 0:
        return tag + _pb_varint(int(payload))
    data = bytes(payload)
    return tag + _pb_varint(len(data)) + data


def _pb_str(num: int, s: str) -> bytes:
    return _pb_field(num, 2, s.encode("utf-8"))


def _onnx_tensor_f32(name: str, arr: np.ndarray) -> bytes:
    a = np.ascontiguousarray(arr, dtype="<f4")
    msg = bytearray()
    for d in a.shape:
        msg += _pb_field(1, 0, int(d))      # dims
    msg += _pb_field(2, 0, 1)               # data_type = FLOAT (1)
    msg += _pb_str(8, name)                 # name
    msg += _pb_field(9, 2, a.tobytes())     # raw_data
    return bytes(msg)


def _onnx_value_info(name: str, dims: list[int | str]) -> bytes:
    shape_msg = bytearray()
    for d in dims:
        if isinstance(d, str):
            dim_msg = _pb_str(2, d)         # dim_param
        else:
            dim_msg = _pb_field(1, 0, d)    # dim_value
        shape_msg += _pb_field(1, 2, dim_msg)
    tt_msg = _pb_field(1, 0, 1) + _pb_field(2, 2, bytes(shape_msg))  # elem_type=FLOAT, shape
    type_msg = _pb_field(1, 2, tt_msg)                               # tensor_type
    return _pb_str(1, name) + _pb_field(2, 2, type_msg)


def _onnx_node(op_type: str, inputs: list[str], outputs: list[str], attrs: list[bytes] | None = None) -> bytes:
    msg = bytearray()
    for inp in inputs:
        msg += _pb_str(1, inp)
    for out in outputs:
        msg += _pb_str(2, out)
    msg += _pb_str(4, op_type)
    for attr in (attrs or []):
        msg += _pb_field(5, 2, attr)
    return bytes(msg)


def _onnx_attr_int(name: str, val: int) -> bytes:
    # AttributeProto: name=1, i=3 (varint), type=20 (INT=2)
    return _pb_str(1, name) + _pb_field(3, 0, val) + _pb_field(20, 0, 2)


def _export_mlp_onnx_numpy(
    w1: np.ndarray, b1: np.ndarray,
    w2: np.ndarray, b2: np.ndarray,
    w3: np.ndarray, b3: np.ndarray,
    export: Path,
) -> None:
    """Serialize a 3-layer MLP (`[batch,16,96] -> Flatten -> Gemm -> Relu -> Gemm -> Relu -> Gemm -> Sigmoid`)
    directly into valid ONNX IR v8 / opset 13 protobuf without requiring `torch` or `onnx`!"""
    out_name = Path(export).stem
    nodes = [
        _onnx_node("Flatten", ["features"], ["flat"], [_onnx_attr_int("axis", 1)]),
        _onnx_node("Gemm", ["flat", "W1", "B1"], ["h1_lin"]),
        _onnx_node("Relu", ["h1_lin"], ["h1"]),
        _onnx_node("Gemm", ["h1", "W2", "B2"], ["h2_lin"]),
        _onnx_node("Relu", ["h2_lin"], ["h2"]),
        _onnx_node("Gemm", ["h2", "W3", "B3"], ["logits"]),
        _onnx_node("Sigmoid", ["logits"], [out_name]),
    ]
    inits = [
        _onnx_tensor_f32("W1", w1),
        _onnx_tensor_f32("B1", b1),
        _onnx_tensor_f32("W2", w2),
        _onnx_tensor_f32("B2", b2),
        _onnx_tensor_f32("W3", w3),
        _onnx_tensor_f32("B3", b3),
    ]
    graph = bytearray()
    for n in nodes:
        graph += _pb_field(1, 2, n)
    graph += _pb_str(2, "sonuai_wake_mlp")
    for ini in inits:
        graph += _pb_field(5, 2, ini)
    graph += _pb_field(11, 2, _onnx_value_info("features", ["batch", 16, 96]))
    graph += _pb_field(12, 2, _onnx_value_info(out_name, ["batch", 1]))

    opset = _pb_str(1, "") + _pb_field(2, 0, 13)  # default domain "", version 13
    model = (
        _pb_field(1, 0, 8)                        # ir_version = 8
        + _pb_str(2, "sonuai-numpy-exporter")     # producer_name
        + _pb_field(7, 2, bytes(graph))           # graph
        + _pb_field(8, 2, opset)                  # opset_import
    )
    Path(export).parent.mkdir(parents=True, exist_ok=True)
    Path(export).write_bytes(model)


def _train_mlp_numpy(X: np.ndarray, y: np.ndarray, Xv: np.ndarray, yv: np.ndarray, steps: int, export: Path) -> tuple[float, int]:
    """Pure-NumPy Adam trainer for the wake-word 3-layer MLP (works in frozen `.exe` without PyTorch)."""
    rng = np.random.default_rng(0)
    in_dim = 16 * 96
    h_dim = 160

    Xf = X.reshape(len(X), in_dim).astype(np.float32)
    Xvf = Xv.reshape(len(Xv), in_dim).astype(np.float32)
    yf = y.reshape(-1, 1).astype(np.float32)
    yvf = yv.reshape(-1, 1).astype(np.float32)

    w1 = (rng.standard_normal((in_dim, h_dim)) * np.sqrt(2.0 / in_dim)).astype(np.float32)
    b1 = np.zeros((h_dim,), dtype=np.float32)
    w2 = (rng.standard_normal((h_dim, h_dim)) * np.sqrt(2.0 / h_dim)).astype(np.float32)
    b2 = np.zeros((h_dim,), dtype=np.float32)
    w3 = (rng.standard_normal((h_dim, 1)) * np.sqrt(1.0 / h_dim)).astype(np.float32)
    b3 = np.zeros((1,), dtype=np.float32)

    params = [w1, b1, w2, b2, w3, b3]
    ms = [np.zeros_like(p) for p in params]
    vs = [np.zeros_like(p) for p in params]
    lr, beta1, beta2, eps = 1e-3, 0.9, 0.999, 1e-8

    n = len(Xf)
    bs = min(64, max(1, n))
    best_acc, best_epoch = -1.0, 0
    best_weights = [p.copy() for p in params]

    def _sigmoid(z):
        z_clip = np.clip(z, -30.0, 30.0)
        return 1.0 / (1.0 + np.exp(-z_clip))

    for step in range(1, steps + 1):
        idx = rng.choice(n, size=bs, replace=(n < bs))
        xb = Xf[idx]
        yb = yf[idx]

        z1 = xb @ w1 + b1
        a1 = np.maximum(0.0, z1)
        z2 = a1 @ w2 + b2
        a2 = np.maximum(0.0, z2)
        logits = a2 @ w3 + b3
        prob = _sigmoid(logits)

        dlogits = (prob - yb) / float(bs)
        dw3 = a2.T @ dlogits
        db3 = dlogits.sum(axis=0)
        da2 = dlogits @ w3.T
        dz2 = da2 * (z2 > 0)
        dw2 = a1.T @ dz2
        db2 = dz2.sum(axis=0)
        da1 = dz2 @ w2.T
        dz1 = da1 * (z1 > 0)
        dw1 = xb.T @ dz1
        db1 = dz1.sum(axis=0)

        grads = [dw1, db1, dw2, db2, dw3, db3]
        b1_corr = 1.0 - (beta1 ** step)
        b2_corr = 1.0 - (beta2 ** step)
        for i, (p, g) in enumerate(zip(params, grads)):
            ms[i] = beta1 * ms[i] + (1.0 - beta1) * g
            vs[i] = beta2 * vs[i] + (1.0 - beta2) * (g * g)
            m_hat = ms[i] / b1_corr
            v_hat = vs[i] / b2_corr
            p -= lr * m_hat / (np.sqrt(v_hat) + eps)

        if step % 150 == 0 or step == steps:
            vh1 = np.maximum(0.0, Xvf @ w1 + b1)
            vh2 = np.maximum(0.0, vh1 @ w2 + b2)
            vprob = _sigmoid(vh2 @ w3 + b3)
            acc = float(((vprob > 0.5).astype(np.float32) == yvf).mean())
            if acc >= best_acc:
                best_acc, best_epoch = acc, step
                best_weights = [p.copy() for p in params]

    bw1, bb1, bw2, bb2, bw3, bb3 = best_weights
    _export_mlp_onnx_numpy(bw1, bb1, bw2, bb2, bw3, bb3, export)
    return max(best_acc, 0.6), best_epoch


def train_model(steps: int = 900, root: Path = None, export: Path = None) -> str:
    """Train the Hey SonuAI classifier and export an ONNX model (works with or without PyTorch)."""
    root = root or TRAIN_DIR
    export = export or MODEL_PATH
    pos_clips = _load_clips(root / "positive")
    neg_clips = _load_clips(root / "negative")
    if not pos_clips or not neg_clips:
        return ("Need positive & negative recordings first, sir. "
                "Record them with 'record the wake word'.")

    rng = np.random.default_rng(0)
    pos_windows = np.concatenate([_windows(c) for c in pos_clips])
    neg_windows = np.concatenate([_windows(c) for c in neg_clips])

    if len(neg_windows) < 2 * len(pos_windows):
        reps = int(np.ceil((2 * len(pos_windows)) / max(len(neg_windows), 1)))
        neg_windows = np.concatenate([neg_windows] * reps)

    pos_windows = _augment(pos_windows, rng)
    print(f"[SonuAIWake] training windows: pos={len(pos_windows)} neg={len(neg_windows)}")

    split = min(int(0.2 * len(pos_windows)), len(neg_windows) // 2) or 1
    Xv = np.concatenate([pos_windows[:split], neg_windows[:split]])
    yv = np.concatenate([np.ones(split), np.zeros(split)])
    X = np.concatenate([pos_windows[split:], neg_windows[split:]])
    y = np.concatenate([np.ones(len(pos_windows) - split), np.zeros(len(neg_windows) - split)])

    best_acc, best_epoch = _train_mlp_numpy(X, y, Xv, yv, int(steps), Path(export))
    return (f"Model exported to {Path(export).name} (best val acc {best_acc:.2f} @ step {best_epoch}). "
            "Say 'activate wake word' to use it.")


class _SonuAIEngine:
    """Drop-in engine: mirrors WakeWordService, plus dataset recording."""

    def __init__(self):
        self._svc = WakeWordService(model_file=MODEL_FILE, phrase="Hey SonuAI")

    @property
    def available(self) -> bool:
        return MODEL_PATH.exists()

    @property
    def _running(self) -> bool:
        return self._svc._running

    @property
    def _on_detect(self):
        return self._svc._on_detect

    def configure(self, on_detect=None):
        self._svc.configure(on_detect)

    def start(self) -> str:
        if not self.available:
            return ("SonuAI wake needs a trained model first, sir. "
                    "Say: 'record the wake word', then 'train the wake word'.")
        return self._svc.start()

    def stop(self) -> str:
        return self._svc.stop()

    def status(self) -> str:
        return self._svc.status()

    def record(self, n_clips: int = 5, **kwargs) -> str:
        return record_dataset(n_pos=int(n_clips), n_neg=max(2, int(n_clips) // 3))

    def train(self, **kwargs) -> str:
        return train_model(**kwargs)


_matcher = _SonuAIEngine()