"""Crisp supersampled PIL icon & glyph renderer for Tkinter widgets.

Tkinter's native font & canvas primitives have rough aliasing on dark
surfaces, and Windows symbol fonts render Unicode UI glyphs (◉, ▱, ⌘, ✦, ⚙)
with thin uneven stems. This module draws geometric vector paths and glyphs
at 8x resolution on an RGBA canvas with Pillow and downsamples with LANCZOS
filtering onto the exact surface background color for razor-sharp edges.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, Tuple

try:
    from PIL import Image, ImageDraw, ImageFont
    _PIL_OK = True
except Exception:
    Image = ImageDraw = ImageFont = None
    _PIL_OK = False

# Pillow's pure-PIL drawing works in headless Python builds without Tk. Keep the
# optional Tk adapter separate so a missing tkinter module does not disable all
# raster/vector generation helpers.
try:
    from PIL import ImageTk
except Exception:
    ImageTk = None

# Cache keyed by (id(tk_root), kind, glyph, size, fg, bg) so PhotoImages
# stay alive across widget redraws AND never leak across separate Tk instances.
_CACHE: Dict[Tuple, object] = {}


def _hex_rgba(hex_color: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    c = (hex_color or "#ffffff").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return (255, 255, 255, alpha)
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), alpha)


def _pick_font(px: int):
    for name in (
        "seguisym.ttf",
        "segoeui.ttf",
        "seguiemj.ttf",
        "arial.ttf",
        "DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(name, px)
        except Exception:
            continue
    return ImageFont.load_default()


def _draw_vector_glyph(draw: "ImageDraw.ImageDraw", glyph: str, W: int, color: Tuple[int, int, int, int]) -> bool:
    """Draw custom high-precision geometric vector icons at supersampled WxW.
    Returns True if `glyph` was drawn as a vector icon, False to fall back to font."""
    sw = max(8, int(round(W * 0.095)))  # crisp ~2px stroke after 8x downsample
    pad = int(round(W * 0.14))
    cx = cy = W / 2.0

    # 1. Conversation ("\u25c9"): Modern speech bubble + live vocal core dot
    if glyph == "\u25c9":
        # Rounded chat bubble body with subtle tail + glowing center node
        bx0, by0 = pad, pad
        bx1, by1 = W - pad, int(round(W - pad * 1.28))
        rad = int(round((bx1 - bx0) * 0.34))
        draw.rounded_rectangle([bx0, by0, bx1, by1], radius=rad, outline=color, width=sw)
        # Clean tail at bottom-left
        tx = bx0 + int(round((bx1 - bx0) * 0.24))
        tail = [
            (tx, by1 - sw // 2),
            (tx - int(round(W * 0.08)), W - pad + int(round(W * 0.02))),
            (tx + int(round(W * 0.14)), by1 - sw // 2),
        ]
        draw.polygon(tail, fill=color)
        # Inner live voice dot + soft halo
        dot_r = int(round(W * 0.105))
        bcy = (by0 + by1) / 2.0
        halo = (color[0], color[1], color[2], max(45, color[3] // 4))
        draw.ellipse([cx - dot_r * 1.75, bcy - dot_r * 1.75, cx + dot_r * 1.75, bcy + dot_r * 1.75], fill=halo)
        draw.ellipse([cx - dot_r, bcy - dot_r, cx + dot_r, bcy + dot_r], fill=color)
        return True

    # 2. Projects ("\u25b1"): Sleek rounded folder / workspace board with tab
    if glyph == "\u25b1":
        x0, x1 = pad, W - pad
        y_top = pad + int(round(W * 0.06))
        y_body = y_top + int(round(W * 0.14))
        y1 = W - pad - int(round(W * 0.04))
        tab_w = int(round((x1 - x0) * 0.42))
        rad = int(round(W * 0.11))
        # Folder tab
        draw.rounded_rectangle(
            [x0, y_top, x0 + tab_w, y_body + rad],
            radius=max(4, rad // 2),
            outline=color,
            width=sw,
        )
        # Folder main card
        soft_fill = (color[0], color[1], color[2], 32)
        draw.rounded_rectangle(
            [x0, y_body, x1, y1],
            radius=rad,
            fill=soft_fill,
            outline=color,
            width=sw,
        )
        # Clean workspace accent bar inside folder
        lx0 = x0 + int(round((x1 - x0) * 0.22))
        lx1 = x1 - int(round((x1 - x0) * 0.22))
        ly = int(round((y_body + y1) * 0.54))
        draw.line([(lx0, ly), (lx1, ly)], fill=color, width=max(6, int(sw * 0.85)))
        return True

    # 3. Desktop tools ("\u2318"): Precision 4-loop Command (⌘) geometric icon
    if glyph == "\u2318":
        s = int(round(W * 0.14))       # half-size of center square
        r = int(round(W * 0.115))      # radius of each corner loop
        sw_cmd = max(7, int(round(W * 0.085)))
        # Center square lines extended to loop tangents
        draw.rectangle([cx - s, cy - s, cx + s, cy + s], outline=color, width=sw_cmd)
        # Four corner loops centered at (cx ± (s + r), cy ± (s + r))
        for dx in (-1, 1):
            for dy in (-1, 1):
                lcx = cx + dx * (s + r - sw_cmd * 0.5)
                lcy = cy + dy * (s + r - sw_cmd * 0.5)
                draw.ellipse(
                    [lcx - r, lcy - r, lcx + r, lcy + r],
                    outline=color,
                    width=sw_cmd,
                )
        return True

    # 4. Appearance ("\u2726" / "\u25c8" / "\u2728"): Smooth 4-point sparkle star + mini star
    if glyph in ("\u2726", "\u25c8", "\u2728"):
        def _star4(scx: float, scy: float, outer: float, inner: float):
            pts = []
            for i in range(8):
                ang = i * (math.pi / 4.0) - math.pi / 2.0
                rr = outer if i % 2 == 0 else inner
                pts.append((scx + math.cos(ang) * rr, scy + math.sin(ang) * rr))
            return pts

        main_r = W * 0.34
        draw.polygon(_star4(cx - W * 0.05, cy + W * 0.04, main_r, main_r * 0.30), fill=color)
        mini_r = W * 0.145
        draw.polygon(_star4(cx + W * 0.25, cy - W * 0.24, mini_r, mini_r * 0.32), fill=color)
        return True

    # 5. Settings ("\u2699"): Precision 8-tooth gear wheel with smooth inner hub
    if glyph == "\u2699":
        outer_r = W * 0.37
        body_r = W * 0.275
        hole_r = W * 0.125
        tooth_w = max(8, int(round(W * 0.115)))
        for i in range(8):
            ang = i * (math.pi / 4.0)
            x_in = cx + math.cos(ang) * (body_r * 0.72)
            y_in = cy + math.sin(ang) * (body_r * 0.72)
            x_out = cx + math.cos(ang) * outer_r
            y_out = cy + math.sin(ang) * outer_r
            draw.line([(x_in, y_in), (x_out, y_out)], fill=color, width=tooth_w)
            # Round cap on tooth tip
            cr = tooth_w * 0.46
            draw.ellipse([x_out - cr, y_out - cr, x_out + cr, y_out + cr], fill=color)
        draw.ellipse([cx - body_r, cy - body_r, cx + body_r, cy + body_r], fill=color)
        # Punch clean center hole
        draw.ellipse([cx - hole_r, cy - hole_r, cx + hole_r, cy + hole_r], fill=(0, 0, 0, 0))
        return True

    # 6. Plus ("plus" / "+" / "\uff0b"): Crisp rounded-cap cross
    if glyph in ("plus", "+", "\uff0b"):
        arm = W * 0.28
        sw_p = max(10, int(round(W * 0.105)))
        draw.line([(cx - arm, cy), (cx + arm, cy)], fill=color, width=sw_p)
        draw.line([(cx, cy - arm), (cx, cy + arm)], fill=color, width=sw_p)
        r_cap = sw_p * 0.48
        for px, py in ((cx - arm, cy), (cx + arm, cy), (cx, cy - arm), (cx, cy + arm)):
            draw.ellipse([px - r_cap, py - r_cap, px + r_cap, py + r_cap], fill=color)
        return True

    # 7. North-East Arrow ("arrow_ne" / "\u2197"): Smooth diagonal launch arrow
    if glyph in ("arrow_ne", "\u2197"):
        sw_a = max(9, int(round(W * 0.095)))
        x0, y0 = W * 0.26, W * 0.74
        x1, y1 = W * 0.74, W * 0.26
        draw.line([(x0, y0), (x1, y1)], fill=color, width=sw_a)
        wing = W * 0.30
        draw.line([(x1 - wing, y1), (x1, y1)], fill=color, width=sw_a)
        draw.line([(x1, y1), (x1, y1 + wing)], fill=color, width=sw_a)
        r_cap = sw_a * 0.48
        for px, py in ((x0, y0), (x1, y1), (x1 - wing, y1), (x1, y1 + wing)):
            draw.ellipse([px - r_cap, py - r_cap, px + r_cap, py + r_cap], fill=color)
        return True

    # 8. Upward Send Arrow ("send"): Sleek upward composer send arrow
    if glyph == "send":
        sw_s = max(10, int(round(W * 0.105)))
        yt, yb = W * 0.22, W * 0.78
        draw.line([(cx, yb), (cx, yt)], fill=color, width=sw_s)
        wing = W * 0.24
        draw.line([(cx - wing, yt + wing), (cx, yt)], fill=color, width=sw_s)
        draw.line([(cx + wing, yt + wing), (cx, yt)], fill=color, width=sw_s)
        r_cap = sw_s * 0.48
        for px, py in ((cx, yb), (cx, yt), (cx - wing, yt + wing), (cx + wing, yt + wing)):
            draw.ellipse([px - r_cap, py - r_cap, px + r_cap, py + r_cap], fill=color)
        return True

    # 9. Glowing Status Dot ("dot_on" / "dot_off")
    if glyph == "dot_on":
        r_glow = W * 0.38
        draw.ellipse([cx - r_glow, cy - r_glow, cx + r_glow, cy + r_glow],
                     fill=(color[0], color[1], color[2], 70))
        r_core = W * 0.23
        draw.ellipse([cx - r_core, cy - r_core, cx + r_core, cy + r_core], fill=color)
        return True

    if glyph == "dot_off":
        r_ring = W * 0.25
        draw.ellipse([cx - r_ring, cy - r_ring, cx + r_ring, cy + r_ring],
                     outline=color, width=max(8, int(round(W * 0.095))))
        return True

    # 10. Mini Microphone ("mic")
    if glyph == "mic":
        cap_w = W * 0.14
        draw.rounded_rectangle(
            [cx - cap_w, W * 0.16, cx + cap_w, W * 0.52],
            radius=int(round(cap_w)), fill=color,
        )
        cr = W * 0.25
        draw.arc([cx - cr, W * 0.27, cx + cr, W * 0.73], start=0, end=180, fill=color, width=sw)
        draw.line([(cx, W * 0.73), (cx, W * 0.86)], fill=color, width=sw)
        draw.line([(cx - W * 0.16, W * 0.86), (cx + W * 0.16, W * 0.86)], fill=color, width=sw)
        return True

    # 11. Smooth Role Badges for Conversation ("ai_badge", "user_badge", "sys_badge")
    if glyph == "ai_badge":
        r_bg = W * 0.44
        draw.ellipse([cx - r_bg, cy - r_bg, cx + r_bg, cy + r_bg], fill=(236, 72, 153, 55))
        draw.ellipse([cx - r_bg, cy - r_bg, cx + r_bg, cy + r_bg], outline=color, width=max(6, sw // 2))
        def _st4(sx: float, sy: float, ro: float, ri: float):
            pts = []
            for k in range(8):
                a = k * (math.pi / 4.0) - (math.pi / 2.0)
                rr = ro if k % 2 == 0 else ri
                pts.append((sx + math.cos(a) * rr, sy + math.sin(a) * rr))
            return pts
        draw.polygon(_st4(cx, cy, W * 0.27, W * 0.085), fill=color)
        return True

    if glyph == "user_badge":
        r_bg = W * 0.44
        draw.ellipse([cx - r_bg, cy - r_bg, cx + r_bg, cy + r_bg], fill=(56, 189, 248, 45))
        draw.ellipse([cx - r_bg, cy - r_bg, cx + r_bg, cy + r_bg], outline=color, width=max(6, sw // 2))
        hr = W * 0.125
        draw.ellipse([cx - hr, cy - W * 0.21, cx + hr, cy + W * 0.04], fill=color)
        draw.pieslice([cx - W * 0.24, cy + W * 0.07, cx + W * 0.24, cy + W * 0.45],
                      start=180, end=360, fill=color)
        return True

    if glyph == "sys_badge":
        r_bg = W * 0.42
        draw.rounded_rectangle([cx - r_bg, cy - r_bg, cx + r_bg, cy + r_bg],
                               radius=int(round(W * 0.14)),
                               fill=(216, 180, 254, 38), outline=color, width=max(6, sw // 2))
        draw.ellipse([cx - W * 0.06, cy - W * 0.24, cx + W * 0.06, cy - W * 0.12], fill=color)
        draw.rounded_rectangle([cx - W * 0.055, cy - W * 0.04, cx + W * 0.055, cy + W * 0.24],
                               radius=int(round(W * 0.04)), fill=color)
        return True

    return False


def glyph_image(glyph: str, size: int = 18, fg: str = "#9aa4b4",
                bg: str | None = "#141820") -> "Image.Image":
    """Render `glyph` into an anti-aliased `size x size` PIL Image via 8x
    supersampling + LANCZOS downsampling."""
    scale = 8
    W = max(8, int(size)) * scale
    canvas = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    fg_rgba = _hex_rgba(fg, 255)

    if not _draw_vector_glyph(draw, glyph, W, fg_rgba):
        font = _pick_font(int(W * 0.74))
        bbox = draw.textbbox((0, 0), glyph, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        x = (W - tw) / 2 - bbox[0]
        y = (W - th) / 2 - bbox[1]
        draw.text((x, y), glyph, font=font, fill=fg_rgba)

    resample = getattr(Image, "Resampling", Image).LANCZOS
    smooth = canvas.resize((max(8, int(size)), max(8, int(size))), resample)
    if bg:
        out = Image.new("RGBA", smooth.size, _hex_rgba(bg, 255))
        out.alpha_composite(smooth)
        return out.convert("RGB")
    return smooth


def glyph_photo(glyph: str, size: int = 18, fg: str = "#9aa4b4",
                bg: str | None = "#141820", master=None):
    """Return a cached `ImageTk.PhotoImage` for Tkinter buttons/labels, or None
    if Pillow/ImageTk is unavailable."""
    if not _PIL_OK:
        return None
    root_id = 0
    if master is not None:
        try:
            root_id = id(master.winfo_toplevel())
        except Exception:
            root_id = id(master)
    key = (root_id, "glyph", glyph, int(size), (fg or "").lower(), (bg or "").lower())
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    try:
        img = glyph_image(glyph, size=size, fg=fg, bg=bg)
        photo = ImageTk.PhotoImage(img, master=master) if master is not None else ImageTk.PhotoImage(img)
        _CACHE[key] = photo
        return photo
    except Exception:
        return None


def brand_badge_photo(label: str, size: int = 28, badge_bg: str = "#4285F4",
                      fg: str = "#ffffff", surface_bg: str = "#141923",
                      master=None):
    """Render a smooth rounded-square brand icon badge (e.g. Google 'G',
    WhatsApp 'W', Facebook 'f', Messenger 'M') via 6x supersampling + LANCZOS."""
    if not _PIL_OK:
        return None
    root_id = 0
    if master is not None:
        try:
            root_id = id(master.winfo_toplevel())
        except Exception:
            root_id = id(master)
    key = (root_id, "badge", label, int(size), badge_bg.lower(), fg.lower(), surface_bg.lower())
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    try:
        scale = 6
        W = max(14, int(size)) * scale
        canvas = Image.new("RGBA", (W, W), _hex_rgba(surface_bg, 255))
        draw = ImageDraw.Draw(canvas)
        pad = int(round(W * 0.04))
        rad = int(round(W * 0.26))
        draw.rounded_rectangle(
            [pad, pad, W - pad, W - pad],
            radius=rad,
            fill=_hex_rgba(badge_bg, 255),
        )
        font = _pick_font(int(W * (0.44 if len(label) > 1 else 0.54)))
        bbox = draw.textbbox((0, 0), label, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        x = (W - tw) / 2 - bbox[0]
        y = (W - th) / 2 - bbox[1]
        draw.text((x, y), label, font=font, fill=_hex_rgba(fg, 255))
        resample = getattr(Image, "Resampling", Image).LANCZOS
        smooth = canvas.resize((max(14, int(size)), max(14, int(size))), resample).convert("RGB")
        photo = ImageTk.PhotoImage(smooth, master=master) if master is not None else ImageTk.PhotoImage(smooth)
        _CACHE[key] = photo
        return photo
    except Exception:
        return None


def circle_control_photo(
    kind: str,
    size: int = 42,
    fill_hex: str = "#1f1422",
    ring_hex: str = "#ff6b9a",
    icon_hex: str = "#faf2f6",
    slash_hex: str = "",
    glow_hex: str = "",
    surface_bg: str = "#171019",
    hovered: bool = False,
    master=None,
):
    """Render an ultra-smooth 8x-supersampled circular control button (`mic`,
    `chime`, `stop`) blended directly onto `surface_bg` so there is ZERO
    rectangular canvas halo and ZERO pixel staircase on curved strokes."""
    if not _PIL_OK:
        return None
    root_id = 0
    if master is not None:
        try:
            root_id = id(master.winfo_toplevel())
        except Exception:
            root_id = id(master)
    key = (
        root_id, "circle_ctrl", kind, int(size),
        fill_hex.lower(), ring_hex.lower(), icon_hex.lower(),
        (slash_hex or "").lower(), (glow_hex or "").lower(),
        surface_bg.lower(), bool(hovered),
    )
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    try:
        scale = 8
        W = max(24, int(size)) * scale
        base = Image.new("RGBA", (W, W), _hex_rgba(surface_bg, 255))
        cx = cy = W / 2.0

        # Soft outer aura when hovered or active glow requested
        eff_glow = glow_hex or (ring_hex if hovered else "")
        if eff_glow:
            glow_layer = Image.new("RGBA", (W, W), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow_layer)
            gr, gg, gb, _ = _hex_rgba(eff_glow, 255)
            for step in range(4, 0, -1):
                rad = W * (0.43 + step * 0.015)
                alpha = int((26 if hovered else 15) * (5 - step) / 4)
                gd.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(gr, gg, gb, alpha))
            base = Image.alpha_composite(base, glow_layer)

        overlay = Image.new("RGBA", (W, W), (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)

        r_circle = W * 0.425
        ring_w = max(8, int(round(W * (0.042 if size >= 50 else 0.046))))
        d.ellipse(
            [cx - r_circle, cy - r_circle, cx + r_circle, cy + r_circle],
            fill=_hex_rgba(fill_hex, 255),
            outline=_hex_rgba(ring_hex, 255),
            width=ring_w,
        )

        # Subtle top specular arc inside button for sleek tactile glass feel
        spec_r = r_circle - ring_w * 1.15
        if spec_r > 12:
            d.arc(
                [cx - spec_r, cy - spec_r, cx + spec_r, cy + spec_r],
                start=205, end=335,
                fill=(255, 255, 255, 42 if hovered else 24),
                width=max(4, ring_w // 2),
            )

        ic = _hex_rgba(icon_hex, 255)
        sw = max(8, int(round(W * 0.048)))

        if kind == "mic":
            # Smooth pill microphone capsule + U-cradle + stem + base
            cap_w = W * 0.095
            cap_top = cy - W * 0.195
            cap_bot = cy + W * 0.035
            d.rounded_rectangle(
                [cx - cap_w, cap_top, cx + cap_w, cap_bot],
                radius=int(round(cap_w)),
                fill=ic,
            )
            cradle_r = W * 0.168
            cradle_cy = cy - W * 0.035
            d.arc(
                [cx - cradle_r, cradle_cy - cradle_r, cx + cradle_r, cradle_cy + cradle_r],
                start=0, end=180,
                fill=ic,
                width=sw,
            )
            stem_top = cradle_cy + cradle_r - sw * 0.25
            stem_bot = cy + W * 0.205
            d.line([(cx, stem_top), (cx, stem_bot)], fill=ic, width=sw)
            base_w = W * 0.105
            d.line([(cx - base_w, stem_bot), (cx + base_w, stem_bot)], fill=ic, width=sw)
            for bx in (cx - base_w, cx + base_w):
                d.ellipse([bx - sw / 2, stem_bot - sw / 2, bx + sw / 2, stem_bot + sw / 2], fill=ic)

        elif kind == "chime":
            # Smooth beamed musical eighth-note
            head_rx, head_ry = W * 0.078, W * 0.062
            hx, hy = cx - W * 0.045, cy + W * 0.115
            d.ellipse([hx - head_rx, hy - head_ry, hx + head_rx, hy + head_ry], fill=ic)
            sx = hx + head_rx - sw * 0.35
            sy_top = cy - W * 0.165
            d.line([(sx, hy), (sx, sy_top)], fill=ic, width=sw)
            fx1, fy1 = sx + W * 0.135, sy_top + W * 0.075
            d.line([(sx, sy_top), (fx1, fy1)], fill=ic, width=sw)
            for px, py in ((sx, sy_top), (fx1, fy1)):
                d.ellipse([px - sw / 2, py - sw / 2, px + sw / 2, py + sw / 2], fill=ic)

        elif kind == "stop":
            # Smooth rounded stop square
            sq = W * 0.135
            d.rounded_rectangle(
                [cx - sq, cy - sq, cx + sq, cy + sq],
                radius=int(round(W * 0.042)),
                fill=ic,
            )

        if slash_hex:
            sc = _hex_rgba(slash_hex, 255)
            bg_halo = _hex_rgba(fill_hex, 255)
            d_off = W * 0.215
            slash_w = max(10, int(round(W * 0.052)))
            # Thin backing gap so the slash reads cleanly over the icon
            d.line([(cx - d_off, cy - d_off), (cx + d_off, cy + d_off)],
                   fill=bg_halo, width=slash_w + max(6, slash_w // 2))
            d.line([(cx - d_off, cy - d_off), (cx + d_off, cy + d_off)],
                   fill=sc, width=slash_w)
            for px, py in ((cx - d_off, cy - d_off), (cx + d_off, cy + d_off)):
                d.ellipse([px - slash_w / 2, py - slash_w / 2, px + slash_w / 2, py + slash_w / 2], fill=sc)

        comp = Image.alpha_composite(base, overlay)
        resample = getattr(Image, "Resampling", Image).LANCZOS
        smooth = comp.resize((max(24, int(size)), max(24, int(size))), resample).convert("RGB")
        photo = ImageTk.PhotoImage(smooth, master=master) if master is not None else ImageTk.PhotoImage(smooth)
        _CACHE[key] = photo
        return photo
    except Exception:
        return None


def photo(glyph: str, size: int = 18, fg: str = "#9aa4b4",
          bg: str | None = "#141820", master=None):
    """Convenience alias for `glyph_photo`."""
    return glyph_photo(glyph, size=size, fg=fg, bg=bg, master=master)


def _classify_emoji_vector(token: str) -> str:
    if not token:
        return "sparkle"
    cp = ord(token[0])
    if token in ("\u2705", "\u2611") or cp in (0x2705, 0x2714):
        return "check"
    if token in ("\u26a0", "\u274c", "\u26d4") or cp in (0x26A0, 0x274C, 0x1F6AB):
        return "warn"
    if token in ("\u2764", "\U0001f90d", "\U0001f496", "\U0001f495", "\U0001f497", "\U0001f49c") or cp in (
        0x2764, 0x1F90D, 0x1F496, 0x1F495, 0x1F497, 0x1F49C, 0x1F49B, 0x1F499, 0x1F9E1,
    ):
        return "heart"
    if cp in (0x1F44D, 0x1F64F, 0x1F44F, 0x1F64C, 0x1F4AA, 0x1F91D):
        return "celebrate"
    if cp in (0x1F4F1, 0x1F4F2):
        return "phone"
    if cp in (0x1F525, 0x26A1):
        return "flame"
    if 0x1F600 <= cp <= 0x1F64F or 0x1F910 <= cp <= 0x1F92F or 0x1F970 <= cp <= 0x1F97A:
        return "smile"
    return "sparkle"


def _draw_smooth_emoji_vector(canvas: "Image.Image", kind: str) -> None:
    W = canvas.size[0]
    d = ImageDraw.Draw(canvas)
    cx = cy = W / 2.0

    if kind == "smile":
        r = W * 0.42
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(251, 191, 36, 255), outline=(245, 158, 11, 255), width=max(4, W // 18))
        # Warm rosy cheeks
        cr = W * 0.075
        d.ellipse([cx - W * 0.22 - cr, cy + W * 0.04 - cr, cx - W * 0.22 + cr, cy + W * 0.04 + cr], fill=(244, 114, 182, 130))
        d.ellipse([cx + W * 0.22 - cr, cy + W * 0.04 - cr, cx + W * 0.22 + cr, cy + W * 0.04 + cr], fill=(244, 114, 182, 130))
        # Crisp eyes
        erx, ery = W * 0.052, W * 0.068
        for ex in (cx - W * 0.145, cx + W * 0.145):
            ey = cy - W * 0.10
            d.ellipse([ex - erx, ey - ery, ex + erx, ey + ery], fill=(55, 30, 18, 255))
        # Smooth happy smile arc
        sr = W * 0.20
        d.arc([cx - sr, cy - sr * 0.65, cx + sr, cy + sr * 1.15], start=18, end=162, fill=(55, 30, 18, 255), width=max(6, W // 13))
        return

    if kind == "heart":
        col_h = (244, 63, 94, 255)
        r_lobe = W * 0.205
        lx, rx, ly = cx - W * 0.165, cx + W * 0.165, cy - W * 0.08
        d.ellipse([lx - r_lobe, ly - r_lobe, lx + r_lobe, ly + r_lobe], fill=col_h)
        d.ellipse([rx - r_lobe, ly - r_lobe, rx + r_lobe, ly + r_lobe], fill=col_h)
        d.polygon([(cx - W * 0.355, ly + W * 0.05), (cx + W * 0.355, ly + W * 0.05), (cx, cy + W * 0.38)], fill=col_h)
        return

    if kind == "check":
        r = W * 0.41
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(16, 185, 129, 255))
        sw = max(8, W // 10)
        p1 = (cx - W * 0.18, cy + W * 0.02)
        p2 = (cx - W * 0.04, cy + W * 0.17)
        p3 = (cx + W * 0.21, cy - W * 0.14)
        d.line([p1, p2, p3], fill=(255, 255, 255, 255), width=sw)
        return

    if kind == "warn":
        d.polygon([(cx, W * 0.12), (W * 0.88, W * 0.84), (W * 0.12, W * 0.84)], fill=(245, 158, 11, 255))
        d.line([(cx, W * 0.36), (cx, W * 0.60)], fill=(24, 16, 12, 255), width=max(7, W // 11))
        er = W * 0.045
        d.ellipse([cx - er, W * 0.71 - er, cx + er, W * 0.71 + er], fill=(24, 16, 12, 255))
        return

    if kind == "phone":
        d.rounded_rectangle([W * 0.27, W * 0.10, W * 0.73, W * 0.90], radius=int(W * 0.10), fill=(56, 189, 248, 255))
        d.rounded_rectangle([W * 0.33, W * 0.19, W * 0.67, W * 0.76], radius=int(W * 0.04), fill=(15, 23, 42, 255))
        hr = W * 0.038
        d.ellipse([cx - hr, W * 0.83 - hr, cx + hr, W * 0.83 + hr], fill=(15, 23, 42, 255))
        return

    if kind == "flame":
        d.ellipse([cx - W * 0.28, cy - W * 0.12, cx + W * 0.28, cy + W * 0.42], fill=(249, 115, 22, 255))
        d.polygon([(cx, W * 0.10), (cx + W * 0.26, cy + W * 0.10), (cx - W * 0.26, cy + W * 0.10)], fill=(249, 115, 22, 255))
        d.ellipse([cx - W * 0.14, cy + W * 0.04, cx + W * 0.14, cy + W * 0.36], fill=(253, 224, 71, 255))
        return

    # "sparkle" / "celebrate": Smooth twin golden-rose 4-point stars
    col_main = (251, 191, 36, 255) if kind == "celebrate" else (244, 114, 182, 255)
    col_sub = (244, 114, 182, 255) if kind == "celebrate" else (253, 224, 71, 255)
    def _st(sx: float, sy: float, ro: float, ri: float):
        pts = []
        for k in range(8):
            a = k * (math.pi / 4.0) - (math.pi / 2.0)
            rr = ro if k % 2 == 0 else ri
            pts.append((sx + math.cos(a) * rr, sy + math.sin(a) * rr))
        return pts
    d.polygon(_st(cx - W * 0.06, cy + W * 0.05, W * 0.34, W * 0.105), fill=col_main)
    d.polygon(_st(cx + W * 0.25, cy - W * 0.24, W * 0.16, W * 0.055), fill=col_sub)


def inline_emoji_photo(token: str, size: int = 16, bg: str = "#161015", master=None):
    """Render an inline emoji as a crisp anti-aliased `PhotoImage` blended onto `bg`.
    Eliminates Windows Tcl/Tk 8.6 UCS-2 broken 'Y' surrogate glyphs on astral emojis!"""
    if not _PIL_OK or not token:
        return None
    root_id = 0
    if master is not None:
        try:
            root_id = id(master.winfo_toplevel())
        except Exception:
            root_id = id(master)
    kind = _classify_emoji_vector(token)
    key = (root_id, "inline_emoji", token, kind, int(size), (bg or "").lower())
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    try:
        # Try Windows Segoe UI Color Emoji first when running natively on Win32
        win_emj = Path("C:/Windows/Fonts/seguiemj.ttf")
        resample = getattr(Image, "Resampling", Image).LANCZOS
        if win_emj.is_file():
            try:
                W2 = max(16, int(size)) * 2
                emj_canvas = Image.new("RGBA", (W2, W2), _hex_rgba(bg, 255))
                ed = ImageDraw.Draw(emj_canvas)
                fnt = ImageFont.truetype(str(win_emj), int(W2 * 0.78))
                bb = ed.textbbox((0, 0), token, font=fnt)
                if (bb[2] - bb[0]) > 4 and (bb[3] - bb[1]) > 4:
                    tx = (W2 - (bb[2] - bb[0])) / 2 - bb[0]
                    ty = (W2 - (bb[3] - bb[1])) / 2 - bb[1]
                    ed.text((tx, ty), token, font=fnt, embedded_color=True)
                    sm = emj_canvas.resize((max(12, int(size)), max(12, int(size))), resample).convert("RGB")
                    photo_obj = ImageTk.PhotoImage(sm, master=master) if master is not None else ImageTk.PhotoImage(sm)
                    _CACHE[key] = photo_obj
                    return photo_obj
            except Exception:
                pass

        # Universal 8x supersampled smooth vector fallback (works identically on Windows & Linux)
        scale = 8
        W = max(12, int(size)) * scale
        base = Image.new("RGBA", (W, W), _hex_rgba(bg, 255))
        overlay = Image.new("RGBA", (W, W), (0, 0, 0, 0))
        _draw_smooth_emoji_vector(overlay, kind)
        comp = Image.alpha_composite(base, overlay)
        smooth = comp.resize((max(12, int(size)), max(12, int(size))), resample).convert("RGB")
        photo_obj = ImageTk.PhotoImage(smooth, master=master) if master is not None else ImageTk.PhotoImage(smooth)
        _CACHE[key] = photo_obj
        return photo_obj
    except Exception:
        return None


def split_tk_safe_segments(text: str) -> list[tuple[str, str]]:
    """Split `text` into `[('text', bmp_safe_str), ('emoji', emoji_token), ...]`.
    Guarantees ZERO astral codepoints (`ord(c) > 0xFFFF`) or Variation Selector-16 (`U+FE0F`)
    reach Tcl/Tk `tk.Text.insert`, completely curing the trailing 'Y' glyph bug on Windows!"""
    if not text:
        return []
    out: list[tuple[str, str]] = []
    buf: list[str] = []
    i = 0
    n = len(text)
    bmp_emoji_set = {"\u2728", "\u2705", "\u26a0", "\u274c", "\u2764"}
    while i < n:
        ch = text[i]
        cp = ord(ch)
        # Skip orphaned variation selectors / zero-width joiners after emojis
        if cp in (0xFE0E, 0xFE0F, 0x200D) or (0x1F3FB <= cp <= 0x1F3FF):
            i += 1
            continue
        if cp > 0xFFFF or ch in bmp_emoji_set:
            if buf:
                out.append(("text", "".join(buf)))
                buf.clear()
            tok = ch
            # Consume trailing variation selector / skin-tone modifier so cluster stays atomic
            j = i + 1
            while j < n and (ord(text[j]) in (0xFE0E, 0xFE0F) or (0x1F3FB <= ord(text[j]) <= 0x1F3FF)):
                j += 1
            # Coalesce up to 3 consecutive emojis cleanly, skipping redundant floods
            out.append(("emoji", tok))
            i = j
            continue
        # Strip raw UTF-16 surrogates if any slipped in
        if 0xD800 <= cp <= 0xDFFF:
            i += 1
            continue
        buf.append(ch)
        i += 1
    if buf:
        out.append(("text", "".join(buf)))
    return out
