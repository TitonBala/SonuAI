"""core/studio/talking_avatar.py — Sonu AI v2.2.0 `0`-Token Talking Portrait Lip-Sync,
Natural Eye-Blink & 3D Head-Motion Engine.

Zero-Bloat Architecture (`0` API tokens, `0 MB` extra model weights):
  1. Anatomical Rig Extraction:
       Uses bundled MediaPipe 468-pt `HolisticLandmarker` (`models/holistic_landmarker.task`)
       or OpenCV YuNet 5-pt (`models/face_detection_yunet_2023mar.onnx`) or skin-oval geometry
       to locate `(mouth_cx, mouth_cy, mouth_rx, mouth_ry)`, `(left_eye, right_eye)`, and
       `(head_cx, head_cy, head_r)` once per portrait plate!
  2. Audio-Envelope & Formant Viseme Solver:
       Extracts per-frame `mouth_open (0..1)` + `mouth_wide (-0.3..+0.4)` from a WAV/PCM audio
       track (RMS amplitude + Zero-Crossing Rate formant proxy for `AH/OO/EE` vowel shapes)
       OR from rhythmic speech/singing cadence when no vocal WAV is passed.
  3. Smooth Displacement-Field Warp + Inner Oral Cavity Shading (`cv2.remap` / `cv2.UMat`):
       Parts upper & lower lips smoothly around the commissures, shades the opened inner mouth
       cavity naturally, adds realistic cosine eye blinks every ~3.4s, and applies gentle
       expressive head nod/sway without distorting the background!
"""
from __future__ import annotations

import math
import re
import wave
from pathlib import Path
from typing import Any, Optional

_TALKING_KEYWORDS_RE = re.compile(
    r"(\btalking\b|\bspeaking\b|\blip[\s\-]?sync\b|\bsinging\s+portrait\b|\btalking\s+photo\b|"
    r"\btalking\s+avatar\b|\bpresenter\s+video\b|\bvoiceover\s+avatar\b|"
    r"কথা\s*বলা|ঠোঁট\s*নড়ানো|লিপ\s*সিঙ্ক|গান\s*গাওয়া\s*ছবি|"
    r"बोलने\s*वाला|लिप\s*सिंक|बोलती\s*तस्वीर)",
    re.IGNORECASE,
)

_RIG_CACHE: dict[tuple[int, int, int], dict[str, Any]] = {}


def wants_talking_portrait_mode(prompt: str) -> bool:
    """Return True when the user prompt requests a talking / lip-synced / speaking portrait video."""
    return bool(_TALKING_KEYWORDS_RE.search(prompt or ""))


def extract_portrait_talking_rig(rgb: Any) -> dict[str, Any]:
    """Locate mouth, left/right eyes, and head rig once per plate (`0` tokens)."""
    import cv2
    import numpy as np

    arr = np.asarray(rgb, dtype=np.uint8)
    h, w = arr.shape[:2]
    ckey = (id(rgb), w, h)
    if ckey in _RIG_CACHE:
        return _RIG_CACHE[ckey]

    rig: Optional[dict[str, Any]] = None

    # Tier 1: Bundled MediaPipe 468-pt FaceMesh (`HolisticLandmarker`)
    try:
        from core.studio.beauty_engine import _get_mediapipe_holistic_image

        mp_pair = _get_mediapipe_holistic_image()
        if mp_pair is not None:
            mp, hl = mp_pair
            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(arr))
            res = hl.detect(mp_img)
            lms = getattr(res, "face_landmarks", None)
            if lms and len(lms) >= 468:
                # Landmarks: 13=upper inner lip, 14=lower inner lip, 61=left mouth corner, 291=right mouth corner
                # 159/145=left eye upper/lower, 386/374=right eye upper/lower, 1=nose tip
                mcx = float((lms[13].x + lms[14].x) * 0.5 * w)
                mcy = float((lms[13].y + lms[14].y) * 0.5 * h)
                mrx = max(8.0, abs(float(lms[291].x - lms[61].x) * w) * 0.52)
                mry = max(5.0, mrx * 0.42)
                lex, ley = float(lms[159].x * w), float((lms[159].y + lms[145].y) * 0.5 * h)
                rex, rey = float(lms[386].x * w), float((lms[386].y + lms[374].y) * 0.5 * h)
                erx = max(6.0, abs(rex - lex) * 0.18)
                ery = max(3.5, erx * 0.48)
                hcx = float(lms[1].x * w)
                hcy = float((ley + mcy) * 0.5)
                hr = max(24.0, abs(rex - lex) * 1.35)
                rig = {
                    "found": True,
                    "backend": "mediapipe_468",
                    "mouth": (mcx, mcy, mrx, mry),
                    "left_eye": (lex, ley, erx, ery),
                    "right_eye": (rex, rey, erx, ery),
                    "head": (hcx, hcy, hr),
                }
    except Exception:
        rig = None

    # Tier 2: Bundled OpenCV YuNet 5-point detector (`face_detection_yunet_2023mar.onnx`)
    if rig is None:
        try:
            from core.studio.beauty_engine import _get_yunet_detector

            yunet = _get_yunet_detector()
            if yunet is not None:
                scale = min(1.0, 640.0 / float(max(h, w)))
                sw, sh = max(32, int(round(w * scale))), max(32, int(round(h * scale)))
                bgr_s = cv2.cvtColor(
                    cv2.resize(arr, (sw, sh), interpolation=cv2.INTER_AREA) if scale < 1.0 else arr,
                    cv2.COLOR_RGB2BGR,
                )
                yunet.setInputSize((sw, sh))
                _, faces = yunet.detect(bgr_s)
                if faces is not None and len(faces) > 0:
                    # Pick largest face
                    row = max(faces, key=lambda r: float(r[2] * r[3]))
                    inv = 1.0 / scale
                    fx, fy, fw, fh = float(row[0] * inv), float(row[1] * inv), float(row[2] * inv), float(row[3] * inv)
                    rex, rey = float(row[4] * inv), float(row[5] * inv)
                    lex, ley = float(row[6] * inv), float(row[7] * inv)
                    mlx, mly = float(row[10] * inv), float(row[11] * inv)
                    mrx_p, mry_p = float(row[12] * inv), float(row[13] * inv)
                    mcx = (mlx + mrx_p) * 0.5
                    mcy = (mly + mry_p) * 0.5
                    mrx = max(8.0, abs(mrx_p - mlx) * 0.55)
                    mry = max(5.0, mrx * 0.44)
                    erx = max(6.0, fw * 0.11)
                    ery = max(3.5, erx * 0.48)
                    rig = {
                        "found": True,
                        "backend": "yunet_5pt",
                        "mouth": (mcx, mcy, mrx, mry),
                        "left_eye": (lex, ley, erx, ery),
                        "right_eye": (rex, rey, erx, ery),
                        "head": (fx + fw * 0.5, fy + fh * 0.48, max(24.0, max(fw, fh) * 0.62)),
                    }
        except Exception:
            rig = None

    # Tier 3: Skin-chrominance centroid fallback (for stylized 2D / illustrated avatars)
    if rig is None:
        try:
            from core.studio.beauty_engine import _compute_skin_probability_mask

            sp = _compute_skin_probability_mask(arr)
            ys, xs = np.where(sp > 0.48)
            if len(xs) >= max(40, int(h * w * 0.015)):
                x0, x1 = float(np.percentile(xs, 12)), float(np.percentile(xs, 88))
                y0, y1 = float(np.percentile(ys, 10)), float(np.percentile(ys, 90))
                fw, fh = max(24.0, x1 - x0), max(28.0, y1 - y0)
                cx = (x0 + x1) * 0.5
                rig = {
                    "found": True,
                    "backend": "skin_oval",
                    "mouth": (cx, y0 + fh * 0.72, max(8.0, fw * 0.22), max(5.0, fh * 0.08)),
                    "left_eye": (cx - fw * 0.20, y0 + fh * 0.38, max(6.0, fw * 0.10), max(3.5, fh * 0.045)),
                    "right_eye": (cx + fw * 0.20, y0 + fh * 0.38, max(6.0, fw * 0.10), max(3.5, fh * 0.045)),
                    "head": (cx, y0 + fh * 0.50, max(24.0, max(fw, fh) * 0.60)),
                }
        except Exception:
            pass

    if rig is None:
        rig = {
            "found": False,
            "backend": "default_center",
            "mouth": (w * 0.5, h * 0.56, max(10.0, w * 0.07), max(5.0, h * 0.03)),
            "left_eye": (w * 0.43, h * 0.40, max(6.0, w * 0.035), max(3.5, h * 0.018)),
            "right_eye": (w * 0.57, h * 0.40, max(6.0, w * 0.035), max(3.5, h * 0.018)),
            "head": (w * 0.5, h * 0.48, max(28.0, min(w, h) * 0.26)),
        }

    if len(_RIG_CACHE) >= 24:
        _RIG_CACHE.clear()
    _RIG_CACHE[ckey] = rig
    return rig


def extract_audio_viseme_envelope(
    wav_path: Optional[Path],
    fps: int = 24,
    total_frames: int = 120,
    bpm: float = 108.0,
) -> list[tuple[float, float]]:
    """Return `[(mouth_open 0..1, mouth_wide -0.25..+0.35), ...]` for every video frame."""
    import numpy as np

    n_frames = max(1, int(total_frames))
    if wav_path is not None and Path(wav_path).is_file():
        try:
            with wave.open(str(wav_path), "rb") as wf:
                sr = wf.getframerate()
                n_ch = wf.getnchannels()
                sw = wf.getsampwidth()
                raw = wf.readframes(wf.getnframes())
            if sw == 2 and len(raw) >= 64:
                pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
                if n_ch > 1:
                    pcm = pcm.reshape(-1, n_ch).mean(axis=1)
                hop = max(64, int(round(sr / float(max(1, fps)))))
                opens: list[float] = []
                wides: list[float] = []
                peak_rms = max(250.0, float(np.percentile(np.abs(pcm), 96)))
                for fi in range(n_frames):
                    s0 = fi * hop
                    seg = pcm[s0 : s0 + hop]
                    if len(seg) < 16:
                        opens.append(0.0)
                        wides.append(0.0)
                        continue
                    rms = float(np.sqrt(np.mean(seg * seg)))
                    op = min(1.0, max(0.0, (rms / peak_rms - 0.08) * 1.28))
                    # ZCR proxy: higher frequency sibilants/front vowels ('EE') widen corners; low vowels ('OO/OH') narrow slightly
                    zc = float(np.mean(np.abs(np.diff(np.signbit(seg)))))
                    wd = max(-0.22, min(0.32, (zc - 0.11) * 1.8)) * op
                    opens.append(op)
                    wides.append(wd)
                # Temporal smoothing (2-tap exponential attack/release so lips move organically!)
                sm_env: list[tuple[float, float]] = []
                cur_o, cur_w = 0.0, 0.0
                for o_raw, w_raw in zip(opens, wides):
                    alpha = 0.62 if o_raw > cur_o else 0.38
                    cur_o = cur_o * (1.0 - alpha) + o_raw * alpha
                    cur_w = cur_w * 0.55 + w_raw * 0.45
                    sm_env.append((round(cur_o, 4), round(cur_w, 4)))
                return sm_env
        except Exception:
            pass

    # Fallback syllabic cadence synced to BPM when synthesized without an external vocal WAV
    beat_hz = max(1.0, float(bpm) / 60.0)
    out_env: list[tuple[float, float]] = []
    for fi in range(n_frames):
        t = fi / float(max(1, fps))
        # Natural conversational syllable bursts + short breathing pauses every ~2.8s
        phrase_gate = 0.0 if (t % 2.9) > 2.45 else 1.0
        syll = abs(math.sin(t * math.pi * beat_hz * 1.85)) * (0.55 + 0.45 * math.sin(t * 7.3))
        op = max(0.0, min(0.92, syll * phrase_gate))
        wd = 0.22 * math.sin(t * 5.1) * op
        out_env.append((round(op, 4), round(wd, 4)))
    return out_env


def render_talking_portrait_frame(
    base_rgb: Any,
    t_sec: float,
    mouth_open: float,
    mouth_wide: float = 0.0,
    rig: Optional[dict[str, Any]] = None,
) -> Any:
    """Animate lip viseme opening, oral cavity shading, periodic natural eye blink,
    and gentle expressive head motion at `0` API tokens."""
    import cv2
    import numpy as np

    arr = np.asarray(base_rgb, dtype=np.uint8)
    h, w = arr.shape[:2]
    rig_d = rig if isinstance(rig, dict) else extract_portrait_talking_rig(arr)

    mcx, mcy, mrx, mry = rig_d["mouth"]
    lex, ley, erx, ery = rig_d["left_eye"]
    rex, rey, _, _ = rig_d["right_eye"]
    hcx, hcy, hr = rig_d["head"]

    gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    dx_total = np.zeros((h, w), dtype=np.float32)
    dy_total = np.zeros((h, w), dtype=np.float32)

    # 1. Subtle expressive head nod & sway confined smoothly inside head + neck radius
    h_dist2 = ((gx - hcx) ** 2 + (gy - hcy) ** 2) / max(64.0, (hr * 1.25) ** 2)
    h_wt = np.exp(-h_dist2 * 1.65).astype(np.float32)
    nod_y = math.sin(t_sec * 2.1) * (hr * 0.016) * (0.4 + 0.6 * mouth_open)
    sway_x = math.sin(t_sec * 1.35) * (hr * 0.014)
    dx_total += sway_x * h_wt
    dy_total += nod_y * h_wt

    # 2. Lip Viseme Displacement (upper lip lifts slightly, lower lip & chin drop smoothly, corners widen/round)
    m_open = max(0.0, min(1.0, float(mouth_open)))
    if m_open > 0.02:
        mx_n = (gx - mcx) / max(4.0, mrx * 1.45)
        my_n = (gy - mcy) / max(4.0, mry * 2.35)
        m_wt = np.exp(-(mx_n * mx_n + my_n * my_n) * 1.45).astype(np.float32)
        open_px = m_open * max(3.5, mry * 1.15)
        # Pixels below mouth midline (`gy > mcy`) move DOWN (inverse remap samples from UP `-open_px`),
        # pixels above midline move slightly UP!
        sign_y = np.tanh((gy - mcy) / max(1.8, mry * 0.42))
        dy_total -= sign_y * open_px * m_wt
        # Jaw/chin follow-through below lower lip
        jaw_y = (gy - (mcy + mry * 1.2)) / max(6.0, hr * 0.42)
        jaw_x = (gx - mcx) / max(6.0, mrx * 1.8)
        jaw_wt = np.exp(-(jaw_x * jaw_x + jaw_y * jaw_y) * 1.8) * (gy > mcy).astype(np.float32)
        dy_total -= (open_px * 0.48) * jaw_wt
        # Mouth corner width (`EE` wide vs `OO` rounded)
        dx_total -= np.tanh(mx_n * 1.8) * (float(mouth_wide) * mrx * 0.42) * m_wt

    # 3. Natural periodic eye blink (~every 3.4s, smooth 150ms cosine closure)
    blink_phase = (t_sec + 0.9) % 3.4
    blink = 0.0
    if blink_phase < 0.16:
        blink = math.sin((blink_phase / 0.16) * math.pi) ** 2
    if blink > 0.03:
        for ecx, ecy in ((lex, ley), (rex, rey)):
            ex_n = (gx - ecx) / max(4.0, erx * 1.35)
            ey_n = (gy - ecy) / max(2.5, ery * 1.85)
            e_wt = np.exp(-(ex_n * ex_n + ey_n * ey_n) * 1.75).astype(np.float32)
            # Upper eyelid descends toward eye midline during blink
            lid_pull = (gy - (ecy + ery * 0.35)) * 0.72 * blink * e_wt
            dy_total += lid_pull

    map_x = np.clip(gx + dx_total, 0, w - 1).astype(np.float32)
    map_y = np.clip(gy + dy_total, 0, h - 1).astype(np.float32)

    if cv2.ocl.haveOpenCL() and cv2.ocl.useOpenCL() and (w * h) >= 200_000:
        try:
            out = cv2.remap(cv2.UMat(arr), cv2.UMat(map_x), cv2.UMat(map_y), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101).get()
        except Exception:
            out = cv2.remap(arr, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
    else:
        out = cv2.remap(arr, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)

    # 4. Natural soft inner-mouth cavity shading when mouth opens appreciably (`m_open > 0.18`)
    if m_open > 0.16 and rig_d.get("found", False):
        cav_mask = np.zeros((h, w), dtype=np.float32)
        rx_c = max(3, int(round(mrx * (0.68 + 0.18 * float(mouth_wide)))))
        ry_c = max(2, int(round(mry * m_open * 0.72)))
        cv2.ellipse(cav_mask, (int(round(mcx - sway_x)), int(round(mcy - nod_y))), (rx_c, ry_c), 0, 0, 360, 1.0, -1)
        cav_mask = cv2.GaussianBlur(cav_mask, (0, 0), sigmaX=max(1.4, ry_c * 0.38))
        alpha_c = (cav_mask * min(0.76, m_open * 0.82))[:, :, None]
        # Sample dark warm inner-lip shadow color rather than harsh pure black
        cavity_rgb = np.array([38.0, 18.0, 22.0], dtype=np.float32)[None, None, :]
        out = np.clip(out.astype(np.float32) * (1.0 - alpha_c) + cavity_rgb * alpha_c, 0, 255).astype(np.uint8)

    return out
