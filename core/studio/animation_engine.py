"""True 2D / 2.5D Procedural Motion Animation & Exact Video Size Engine (`v2.1.1`).

Solves three major video studio requirements:
  1. Exact Aspect Ratio & Platform Sizing (`16:9` YouTube `1920x1080` / `1280x720`,
     `9:16` Reels/TikTok/Shorts `1080x1920` / `720x1280`, `1:1` Square `1080x1080`,
     `4:5` Feed `1080x1350`, or any custom `WIDTHxHEIGHT`) + pre-build detection of
     whether the user specified a size/platform!
  2. Real Frame-by-Frame 2D Character / Motion Graphics Animation (articulated swaying,
     breathing, beat-synced dance bounce, parallax sky/trees/city, stage equalizer bars,
     mood-locked particles) — NOT just zooming a static picture!
  3. 2.5D Reference Photo Living Parallax Rig so reference images come alive faithfully
     without substituting unrelated random visuals or effects.
"""
from __future__ import annotations

import math
import re
from typing import Any, Optional, Tuple


_EXPLICIT_DIM_RE = re.compile(r"\b(\d{3,4})\s*[x×*]\s*(\d{3,4})\b", re.IGNORECASE)


def parse_video_size_and_platform(text: str) -> dict[str, Any]:
    """Inspect user prompt/brief to determine exact video resolution, aspect ratio,
    and whether size/platform was explicitly specified."""
    raw = text or ""
    low = raw.lower()

    # 1. Explicit pixel dimensions like `1920x1080`, `1080x1920`, `1080x1080`, `720x1280`
    m = _EXPLICIT_DIM_RE.search(raw)
    if m:
        w = max(240, min(3840, int(m.group(1))))
        h = max(240, min(3840, int(m.group(2))))
        # Even dimensions required by H.264 / YUV420p encoders
        w = w - (w % 2)
        h = h - (h % 2)
        ratio = "9:16" if h > w * 1.3 else ("1:1" if abs(w - h) <= 40 else "16:9")
        return {
            "specified": True,
            "width": w,
            "height": h,
            "ratio": ratio,
            "platform": "custom_dimensions",
        }

    # 2. Vertical 9:16 Platforms (Reels / Shorts / TikTok / IG-FB Stories)
    if any(k in low for k in (
        "9:16", "reel", "reels", "youtube short", "shorts", "tiktok", "tik tok",
        "instagram story", "ig story", "fb story", "facebook story", "vertical", "whatsapp status",
        "রিলস", "রিল", "শর্টস", "টিকটক", "ইনস্টাগ্রাম স্টোরি", "ফেসবুক স্টোরি", "ভার্টিকাল", "লম্বালম্বি",
    )):
        return {
            "specified": True,
            "width": 1080,
            "height": 1920,
            "ratio": "9:16",
            "platform": "reels_shorts_tiktok",
        }

    # 3. Square 1:1 Platforms (Instagram / Facebook Square Post)
    if any(k in low for k in (
        "1:1", "square", "instagram square", "fb square",
        "স্কয়ার", "বর্গাকার", "১:১",
    )):
        return {
            "specified": True,
            "width": 1080,
            "height": 1080,
            "ratio": "1:1",
            "platform": "instagram_facebook_square",
        }

    # 4. Portrait Feed 4:5 (Facebook / Instagram Feed)
    if any(k in low for k in ("4:5", "portrait feed", "instagram portrait", "facebook feed", "৪:৫")):
        return {
            "specified": True,
            "width": 1080,
            "height": 1350,
            "ratio": "4:5",
            "platform": "social_portrait_feed",
        }

    # 5. Landscape 16:9 Platforms (YouTube / Desktop / TV / Presentation / Widescreen)
    if any(k in low for k in (
        "16:9", "youtube", "landscape", "horizontal", "widescreen", "desktop", "full hd", "1080p", "720p",
        "ইউটিউব", "ল্যান্ডস্কেপ", "১৬:৯", "ফুল এইচডি", "ফেসবুক ভিডিও", "linkedin",
    )):
        is_720 = "720p" in low
        return {
            "specified": True,
            "width": 1280 if is_720 else 1920,
            "height": 720 if is_720 else 1080,
            "ratio": "16:9",
            "platform": "youtube_landscape",
        }

    return {
        "specified": False,
        "width": 1280,
        "height": 720,
        "ratio": "16:9",
        "platform": "unspecified",
    }


def first_explicit_video_size(*texts: str) -> dict[str, Any]:
    """Return the first explicit target found in priority-ordered text fields.

    Project update tasks are passed before older intro/title text so a new
    requested ratio overrides a saved format instead of being shadowed by it.
    """
    for text in texts:
        if not str(text or "").strip():
            continue
        result = parse_video_size_and_platform(str(text))
        if result["specified"]:
            return result
    return parse_video_size_and_platform("")


def is_animation_video_requested(text: str) -> bool:
    """Return True when the user asks for an animated / cartoon / motion-graphics video."""
    low = (text or "").lower()
    return any(k in low for k in (
        "animat", "cartoon", "2d", "3d", "motion graphic", "kinetic", "character",
        "illustrated", "anime", "story animation", "dance video",
        "অ্যানিমেশন", "এনিমেশন", "অ্যানিমেটেড", "কার্টুন", "মোশন",
        "एनिमेशन", "कार्टून",
    ))


def render_2d_animated_scene_frame(
    width: int,
    height: int,
    t_sec: float,
    scene_idx: int = 0,
    music_profile: str = "romantic_tender",
    bpm: float = 74.0,
    backdrop_rgb: Optional[Any] = None,
) -> Any:
    """Render a genuine frame-by-frame 2D articulated animation frame (`RGB uint8`)
    with parallax environment, articulated animated characters/elements, and beat-locked motion."""
    import cv2
    import numpy as np

    w, h = int(width), int(height)
    beat_phase = (t_sec * (bpm / 60.0)) % 1.0
    beat_pulse = math.exp(-5.0 * beat_phase)  # Crisp 1.0 -> 0.0 pulse on every musical beat!

    # 1. Sky / Stage Gradient Layer (or blended AI cel backdrop)
    y_norm = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    if music_profile == "upbeat_dance":
        top_c = np.array([28, 12, 58], dtype=np.float32)
        bot_c = np.array([98, 24, 92], dtype=np.float32)
    elif music_profile == "romantic_tender":
        top_c = np.array([26, 16, 48], dtype=np.float32)
        bot_c = np.array([132, 48, 86], dtype=np.float32)
    elif music_profile == "emotional_poetic":
        top_c = np.array([14, 24, 46], dtype=np.float32)
        bot_c = np.array([44, 68, 98], dtype=np.float32)
    elif music_profile == "corporate_tech":
        top_c = np.array([10, 20, 40], dtype=np.float32)
        bot_c = np.array([18, 56, 88], dtype=np.float32)
    else:
        top_c = np.array([18, 22, 42], dtype=np.float32)
        bot_c = np.array([76, 48, 36], dtype=np.float32)

    sky = (top_c * (1.0 - y_norm) + bot_c * y_norm)
    frame = np.broadcast_to(sky[:, None, :], (h, w, 3)).astype(np.uint8).copy()

    if backdrop_rgb is not None:
        try:
            bg_res = cv2.resize(backdrop_rgb, (w, h), interpolation=cv2.INTER_LINEAR)
            frame = cv2.addWeighted(bg_res, 0.48, frame, 0.52, 0)
        except Exception:
            pass

    # Work in BGR for OpenCV anti-aliased vector primitives, convert back at end
    canvas = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
    min_dim = min(w, h)

    # 2. Animated Celestial / Stage Lighting Layer
    if music_profile == "upbeat_dance":
        # Sweeping concert spotlights synced to BPM!
        for s_i in range(3):
            ang = math.sin(t_sec * 1.8 + s_i * 2.1) * 0.42
            sx = int(w * (0.22 + 0.28 * s_i))
            ex = int(sx + math.tan(ang) * h * 0.85)
            beam_pts = np.array([[sx - 18, 0], [sx + 18, 0], [ex + int(w * 0.12), h], [ex - int(w * 0.12), h]], dtype=np.int32)
            ov = canvas.copy()
            cols_bgr = [(210, 80, 255), (255, 200, 50), (120, 240, 100)]
            cv2.fillPoly(ov, [beam_pts], cols_bgr[s_i % 3], lineType=cv2.LINE_AA)
            cv2.addWeighted(ov, 0.16 + 0.10 * beat_pulse, canvas, 0.84 - 0.10 * beat_pulse, 0, dst=canvas)
    elif music_profile in ("romantic_tender", "emotional_poetic", "calm_devotional"):
        # Glowing moon + twinkling stars + drifting soft clouds
        moon_x = int(w * (0.76 - 0.015 * math.sin(t_sec * 0.25)) + (scene_idx % 2) * (-int(w * 0.50)))
        moon_x = max(int(w * 0.18), min(int(w * 0.82), moon_x))
        moon_y = int(h * 0.22)
        moon_r = max(22, int(min_dim * 0.065))
        glow_ov = canvas.copy()
        cv2.circle(glow_ov, (moon_x, moon_y), int(moon_r * (1.85 + 0.12 * math.sin(t_sec * 2.0))), (195, 225, 255), -1, lineType=cv2.LINE_AA)
        cv2.addWeighted(glow_ov, 0.20, canvas, 0.80, 0, dst=canvas)
        cv2.circle(canvas, (moon_x, moon_y), moon_r, (230, 245, 255), -1, lineType=cv2.LINE_AA)

        for st_i in range(28):
            st_x = int(((st_i * 137 + int(t_sec * 4)) % max(1, w)))
            st_y = int(((st_i * 89) % max(1, int(h * 0.52))))
            twinkle = 0.45 + 0.55 * math.sin(t_sec * 3.1 + st_i * 1.7)
            r_s = 2 if twinkle > 0.78 else 1
            c_val = int(170 + 85 * twinkle)
            cv2.circle(canvas, (st_x, st_y), r_s, (c_val, c_val, 255), -1, lineType=cv2.LINE_AA)

    # 3. Parallax Horizon Hills & Swaying Trees
    ground_y = int(h * 0.74)
    hill_pts = []
    parallax_shift = t_sec * 28.0 * (1.0 + 0.2 * scene_idx)
    for x in range(0, w + 16, 16):
        hy = ground_y - int(min_dim * 0.06 * (0.6 + 0.4 * math.sin((x + parallax_shift) * 0.008)))
        hill_pts.append([x, hy])
    hill_pts.extend([[w, h], [0, h]])
    cv2.fillPoly(canvas, [np.array(hill_pts, dtype=np.int32)], (34, 22, 38), lineType=cv2.LINE_AA)

    # Swaying stylized trees on sides
    for tx_frac in (0.12, 0.88):
        tx_base = int(w * tx_frac)
        sway = int(math.sin(t_sec * 1.9 + tx_frac * 5.0) * (min_dim * 0.018))
        trunk_top = (tx_base + sway, ground_y - int(min_dim * 0.19))
        cv2.line(canvas, (tx_base, ground_y + 10), trunk_top, (28, 18, 28), max(5, int(min_dim * 0.014)), lineType=cv2.LINE_AA)
        cv2.circle(canvas, trunk_top, max(24, int(min_dim * 0.075)), (48, 32, 58), -1, lineType=cv2.LINE_AA)

    # 4. Foreground Articulated Subject Animation (Strictly Mood-Matched!)
    cx = w // 2
    cy_foot = ground_y + int(min_dim * 0.02)
    scale = min_dim / 720.0

    if music_profile == "upbeat_dance":
        # Rhythmic Equalizer Bars + Two Joyful Articulated Dancing Figures synced to 124 BPM!
        bar_count = 24
        bar_area_w = int(w * 0.70)
        bx_start = (w - bar_area_w) // 2
        bw = max(6, (bar_area_w // bar_count) - 6)
        for bi in range(bar_count):
            bh = int(min_dim * (0.04 + 0.12 * abs(math.sin(t_sec * 5.5 + bi * 0.55)) * (0.55 + 0.45 * beat_pulse)))
            bx = bx_start + bi * (bar_area_w // bar_count)
            cv2.rectangle(canvas, (bx, cy_foot + 18 - bh), (bx + bw, cy_foot + 18), (180, 90, 255), -1)

        for d_idx, dx_off in enumerate((-int(75 * scale), int(75 * scale))):
            phase = t_sec * (bpm / 60.0) * math.pi + d_idx * 0.8
            bounce = int(abs(math.sin(phase)) * 18 * scale)
            hip_x = cx + dx_off + int(math.sin(phase * 0.5) * 10 * scale)
            hip_y = cy_foot - int(68 * scale) - bounce
            sh_x = hip_x + int(math.sin(phase) * 8 * scale)
            sh_y = hip_y - int(62 * scale)
            head_y = sh_y - int(26 * scale)
            col_fig = (235, 220, 255) if d_idx == 0 else (210, 240, 255)
            # Head & Torso
            cv2.circle(canvas, (sh_x, head_y), max(10, int(18 * scale)), col_fig, -1, lineType=cv2.LINE_AA)
            cv2.line(canvas, (sh_x, sh_y), (hip_x, hip_y), col_fig, max(5, int(10 * scale)), lineType=cv2.LINE_AA)
            # Animated Dancing Arms
            arm_ang_l = -0.9 + 0.75 * math.sin(phase)
            arm_ang_r = -0.9 - 0.75 * math.sin(phase)
            arm_len = int(52 * scale)
            cv2.line(canvas, (sh_x, sh_y + 6), (sh_x - int(math.cos(arm_ang_l) * arm_len), sh_y + int(math.sin(arm_ang_l) * arm_len)), col_fig, max(4, int(7 * scale)), lineType=cv2.LINE_AA)
            cv2.line(canvas, (sh_x, sh_y + 6), (sh_x + int(math.cos(arm_ang_r) * arm_len), sh_y + int(math.sin(arm_ang_r) * arm_len)), col_fig, max(4, int(7 * scale)), lineType=cv2.LINE_AA)
            # Animated Legs
            step = int(math.sin(phase) * 18 * scale)
            cv2.line(canvas, (hip_x, hip_y), (hip_x - 14 - step, cy_foot), col_fig, max(4, int(8 * scale)), lineType=cv2.LINE_AA)
            cv2.line(canvas, (hip_x, hip_y), (hip_x + 14 + step, cy_foot), col_fig, max(4, int(8 * scale)), lineType=cv2.LINE_AA)

    elif music_profile == "corporate_tech":
        # Animated Kinetic Orbiting Nodes & Live Progress Cards
        orb_cx, orb_cy = cx, int(h * 0.44)
        base_r = int(min_dim * 0.16)
        cv2.circle(canvas, (orb_cx, orb_cy), max(18, int(base_r * 0.34)), (255, 210, 80), -1, lineType=cv2.LINE_AA)
        for ni in range(6):
            ang = t_sec * 1.1 + ni * (math.pi / 3.0)
            nx = orb_cx + int(math.cos(ang) * base_r * 1.35)
            ny = orb_cy + int(math.sin(ang) * base_r * 0.75)
            cv2.line(canvas, (orb_cx, orb_cy), (nx, ny), (220, 175, 70), 2, lineType=cv2.LINE_AA)
            cv2.circle(canvas, (nx, ny), max(8, int(13 * scale)), (255, 240, 180), -1, lineType=cv2.LINE_AA)
    else:
        # Romantic / Poetic / Cinematic: Articulated Couple Silhouette Walking/Standing Closer with Gentle Breathing & Flowing Scarf
        walk_close = min(1.0, (t_sec % 8.0) / 6.0)
        gap = int((42 - 14 * walk_close) * scale)
        breathe = int(math.sin(t_sec * 2.2) * 3.5 * scale)

        # Left figure (Partner 1) & Right figure (Partner 2)
        p1_x, p2_x = cx - gap, cx + gap
        sh_y = cy_foot - int(128 * scale) + breathe
        hip_y = cy_foot - int(66 * scale)
        # Soft warm aura behind couple
        aura = canvas.copy()
        cv2.circle(aura, (cx, sh_y + int(20 * scale)), int(105 * scale * (1.0 + 0.06 * beat_pulse)), (140, 150, 255), -1, lineType=cv2.LINE_AA)
        cv2.addWeighted(aura, 0.22, canvas, 0.78, 0, dst=canvas)

        # Partner 1
        cv2.circle(canvas, (p1_x, sh_y - int(24 * scale)), max(10, int(17 * scale)), (25, 16, 30), -1, lineType=cv2.LINE_AA)
        body1 = np.array([[p1_x - int(16 * scale), sh_y], [p1_x + int(16 * scale), sh_y], [p1_x + int(13 * scale), cy_foot], [p1_x - int(13 * scale), cy_foot]], dtype=np.int32)
        cv2.fillPoly(canvas, [body1], (25, 16, 30), lineType=cv2.LINE_AA)
        # Partner 2 (with flowing dress & animated wind-swept scarf/dupatta!)
        cv2.circle(canvas, (p2_x, sh_y - int(18 * scale)), max(9, int(16 * scale)), (30, 18, 36), -1, lineType=cv2.LINE_AA)
        dress = np.array([[p2_x - int(13 * scale), sh_y + 4], [p2_x + int(13 * scale), sh_y + 4], [p2_x + int(26 * scale), cy_foot], [p2_x - int(22 * scale), cy_foot]], dtype=np.int32)
        cv2.fillPoly(canvas, [dress], (30, 18, 36), lineType=cv2.LINE_AA)
        # Joined hands reaching toward center
        hand_y = sh_y + int(42 * scale) + int(math.sin(t_sec * 1.8) * 3 * scale)
        cv2.line(canvas, (p1_x + int(8 * scale), sh_y + int(12 * scale)), (cx, hand_y), (28, 18, 34), max(4, int(6 * scale)), lineType=cv2.LINE_AA)
        cv2.line(canvas, (p2_x - int(8 * scale), sh_y + int(14 * scale)), (cx, hand_y), (28, 18, 34), max(4, int(6 * scale)), lineType=cv2.LINE_AA)
        # Flowing animated scarf wave
        scarf_pts = []
        for si in range(8):
            sx = p2_x + int(si * 9 * scale)
            sy = sh_y + int(10 * scale + math.sin(t_sec * 3.4 - si * 0.6) * (6 + si * 1.5) * scale)
            scarf_pts.append([sx, sy])
        cv2.polylines(canvas, [np.array(scarf_pts, dtype=np.int32)], False, (120, 95, 215), max(3, int(4 * scale)), lineType=cv2.LINE_AA)

    # 5. Mood-Matched Atmospheric Particles (Fireflies / Warm Petals / Rain — NEVER random!)
    if music_profile == "emotional_poetic":
        # Gentle slanting rain streaks
        for ri in range(36):
            rx = int((ri * 97 + t_sec * 140) % max(1, w))
            ry = int((ri * 131 + t_sec * 420) % max(1, h))
            cv2.line(canvas, (rx, ry), (rx - 5, ry + 18), (210, 195, 180), 1, lineType=cv2.LINE_AA)
    else:
        # Warm rising golden/rose fireflies
        p_col = (160, 220, 255) if music_profile != "upbeat_dance" else (255, 220, 110)
        for pi in range(22):
            px = int((pi * 151 + math.sin(t_sec * 1.4 + pi) * 28) % max(1, w))
            py = int((h - ((pi * 83 + int(t_sec * 38)) % max(1, h))))
            pr = max(2, int((2 + (pi % 3)) * scale))
            cv2.circle(canvas, (px, py), pr, p_col, -1, lineType=cv2.LINE_AA)

    return cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)


def render_25d_reference_parallax_frame(
    ref_rgb: Any,
    width: int,
    height: int,
    t_sec: float,
    u_scene: float,
    music_profile: str = "romantic_tender",
    bpm: float = 74.0,
) -> Any:
    """2.5D Living Reference Photo Engine: keeps the user's EXACT reference photo central
    with a blurred parallax atmospheric background + floating depth-framed subject card +
    subtle beat-locked warm lighting (100% faithful to reference, zero unrelated images!)."""
    import cv2
    import numpy as np

    w, h = int(width), int(height)
    beat_phase = (t_sec * (bpm / 60.0)) % 1.0
    beat_glow = math.exp(-5.0 * beat_phase)

    # Plane 1 (Deep Background): Softly blurred cover-scaled version of the SAME reference photo (100% color harmony!)
    sh_src, sw_src = ref_rgb.shape[:2]
    bg_scale = max((w * 1.16) / max(1, sw_src), (h * 1.16) / max(1, sh_src))
    bw, bh = max(w + 8, int(sw_src * bg_scale)), max(h + 8, int(sh_src * bg_scale))
    bg_big = cv2.resize(ref_rgb, (bw, bh), interpolation=cv2.INTER_LINEAR)
    bg_blur = cv2.GaussianBlur(bg_big, (31, 31), 0)
    # Slow counter-pan on background
    ox = int((bw - w) * (0.5 + 0.35 * math.sin(t_sec * 0.35)))
    oy = int((bh - h) * (0.5 + 0.25 * math.cos(t_sec * 0.28)))
    ox = max(0, min(bw - w, ox))
    oy = max(0, min(bh - h, oy))
    canvas_rgb = (bg_blur[oy : oy + h, ox : ox + w].astype(np.float32) * 0.52).astype(np.uint8)

    # Plane 2 (Foreground Hero Subject): Crisp aspect-preserved reference image with gentle 2.5D breathing zoom!
    zoom = 1.0 + 0.045 * u_scene + 0.008 * beat_glow
    fit_scale = min((w * 0.88) / max(1, sw_src), (h * 0.80) / max(1, sh_src)) * zoom
    fw = max(64, min(w - 12, int(sw_src * fit_scale)))
    fh = max(64, min(h - 12, int(sh_src * fit_scale)))
    fg_sharp = cv2.resize(ref_rgb, (fw, fh), interpolation=cv2.INTER_LANCZOS4)

    fx0 = (w - fw) // 2
    fy0 = max(8, int((h - fh) * 0.42))

    # Subtle glowing border around hero reference frame
    bgr = cv2.cvtColor(canvas_rgb, cv2.COLOR_RGB2BGR)
    cv2.rectangle(bgr, (fx0 - 3, fy0 - 3), (fx0 + fw + 3, fy0 + fh + 3), (225, 215, 255), 2, lineType=cv2.LINE_AA)
    canvas_rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    canvas_rgb[fy0 : fy0 + fh, fx0 : fx0 + fw] = fg_sharp

    return canvas_rgb
