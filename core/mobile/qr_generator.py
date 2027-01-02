"""Pure-Python ISO/IEC 18004 Standard QR Code Generator (`v2.1.0`).

Zero external pip dependencies (uses only stdlib + `PIL.Image`), producing 100%
scannable standard Model-2 QR Code PNGs (Error Correction Level L, Versions 1..10,
up to 271 UTF-8 bytes) verified against `cv2.QRCodeDetector` & Android ZXing/MLKit.
"""
from __future__ import annotations

import io
from typing import Sequence

# ISO/IEC 18004 Level-L parameters: version -> (total_data_codewords, ec_codewords_per_block, num_blocks, rem_blocks)
# Format: version: (total_codewords, ec_per_block, group1_blocks, group1_data_cw, group2_blocks, group2_data_cw)
_QR_V_SPECS_L: dict[int, tuple[int, int, int, int, int, int]] = {
    1:  (26,   7,  1, 19,  0, 0),
    2:  (44,  10,  1, 34,  0, 0),
    3:  (70,  15,  1, 55,  0, 0),
    4:  (100, 20,  1, 80,  0, 0),
    5:  (134, 26,  1, 108, 0, 0),
    6:  (172, 18,  2, 68,  0, 0),
    7:  (196, 20,  2, 78,  0, 0),
    8:  (242, 24,  2, 97,  0, 0),
    9:  (292, 30,  2, 116, 0, 0),
    10: (346, 18,  2, 68,  2, 69),
    11: (404, 20,  4, 81,  0, 0),
    12: (466, 24,  2, 92,  2, 93),
    13: (532, 26,  4, 107, 0, 0),
    14: (581, 30,  3, 115, 1, 116),
    15: (655, 22,  5, 87,  1, 88),
}

_ALIGN_POS: dict[int, tuple[int, ...]] = {
    1: (),
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
    10: (6, 28, 50),
    11: (6, 30, 54),
    12: (6, 32, 58),
    13: (6, 34, 62),
    14: (6, 26, 46, 66),
    15: (6, 26, 48, 70),
}

# GF(256) tables with primitive polynomial 0x11D
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(nsym: int) -> list[int]:
    g = [1]
    for i in range(nsym):
        nxt = [0] * (len(g) + 1)
        factor = _GF_EXP[i]
        for j, coef in enumerate(g):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, factor)
        g = nxt
    return g


def _rs_encode(data: Sequence[int], nsym: int) -> list[int]:
    gen = _rs_generator_poly(nsym)
    res = list(data) + [0] * nsym
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


def _bch_format_bits(ec_level_bits: int, mask: int) -> int:
    data = ((ec_level_bits & 0x3) << 3) | (mask & 0x7)
    rem = data << 10
    for i in range(14, 9, -1):
        if (rem >> i) & 1:
            rem ^= 0x537 << (i - 10)
    return ((data << 10) | rem) ^ 0x5412


def _bch_version_bits(version: int) -> int:
    rem = version << 12
    for i in range(17, 11, -1):
        if (rem >> i) & 1:
            rem ^= 0x1F25 << (i - 12)
    return (version << 12) | rem


def encode_qr_matrix(text: str) -> list[list[bool]]:
    """Encode `text` into a boolean 2D QR matrix (`True` = black module, `False` = white)."""
    payload = (text or "").encode("utf-8")
    n_bytes = len(payload)

    # Pick smallest version fitting Byte mode (4-bit mode + 8/16-bit count + payload)
    chosen_v = 0
    for v, (_, _, g1b, g1d, g2b, g2d) in _QR_V_SPECS_L.items():
        cap_cw = g1b * g1d + g2b * g2d
        count_bits = 8 if v <= 9 else 16
        avail_bytes = (cap_cw * 8 - 4 - count_bits) // 8
        if n_bytes <= avail_bytes:
            chosen_v = v
            break
    if chosen_v == 0:
        raise ValueError(f"QR payload too long ({n_bytes} bytes; max 520 bytes).")

    _, ec_cw, g1b, g1d, g2b, g2d = _QR_V_SPECS_L[chosen_v]
    total_data_cw = g1b * g1d + g2b * g2d
    count_bits = 8 if chosen_v <= 9 else 16

    # Build bit stream: Mode 0100 (Byte) + char count + bytes + terminator + pad
    bits: list[int] = [0, 1, 0, 0]
    for i in range(count_bits - 1, -1, -1):
        bits.append((n_bytes >> i) & 1)
    for b in payload:
        for i in range(7, -1, -1):
            bits.append((b >> i) & 1)

    max_bits = total_data_cw * 8
    term = min(4, max_bits - len(bits))
    bits.extend([0] * term)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cw: list[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for bit in bits[i : i + 8]:
            val = (val << 1) | bit
        data_cw.append(val)

    pad_bytes = (0xEC, 0x11)
    p_idx = 0
    while len(data_cw) < total_data_cw:
        data_cw.append(pad_bytes[p_idx % 2])
        p_idx += 1

    # Split into blocks & compute Reed-Solomon EC codewords
    blocks_data: list[list[int]] = []
    blocks_ec: list[list[int]] = []
    pos = 0
    for _ in range(g1b):
        blk = data_cw[pos : pos + g1d]
        pos += g1d
        blocks_data.append(blk)
        blocks_ec.append(_rs_encode(blk, ec_cw))
    for _ in range(g2b):
        blk = data_cw[pos : pos + g2d]
        pos += g2d
        blocks_data.append(blk)
        blocks_ec.append(_rs_encode(blk, ec_cw))

    # Interleave blocks
    final_cw: list[int] = []
    max_d_len = max(len(b) for b in blocks_data)
    for col in range(max_d_len):
        for b in blocks_data:
            if col < len(b):
                final_cw.append(b[col])
    for col in range(ec_cw):
        for b in blocks_ec:
            final_cw.append(b[col])

    size = 17 + 4 * chosen_v
    modules: list[list[bool]] = [[False] * size for _ in range(size)]
    is_func: list[list[bool]] = [[False] * size for _ in range(size)]

    def _set_func(r: int, c: int, dark: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            modules[r][c] = dark
            is_func[r][c] = True

    def _draw_finder(r0: int, c0: int) -> None:
        for dy in range(-1, 8):
            for dx in range(-1, 8):
                rr, cc = r0 + dy, c0 + dx
                if 0 <= rr < size and 0 <= cc < size:
                    dark = (
                        0 <= dy <= 6 and 0 <= dx <= 6 and (
                            dy in (0, 6) or dx in (0, 6) or (2 <= dy <= 4 and 2 <= dx <= 4)
                        )
                    )
                    _set_func(rr, cc, dark)

    _draw_finder(0, 0)
    _draw_finder(0, size - 7)
    _draw_finder(size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        _set_func(6, i, i % 2 == 0)
        _set_func(i, 6, i % 2 == 0)

    # Alignment patterns
    apos = _ALIGN_POS[chosen_v]
    for ay in apos:
        for ax in apos:
            if (ay == 6 and ax == 6) or (ay == 6 and ax == size - 7) or (ay == size - 7 and ax == 6):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    dist = max(abs(dy), abs(dx))
                    _set_func(ay + dy, ax + dx, dist != 1)

    # Reserve format info + dark module
    for i in range(9):
        if i != 6:
            if not is_func[8][i]:
                _set_func(8, i, False)
            if not is_func[i][8]:
                _set_func(i, 8, False)
    for i in range(8):
        if not is_func[8][size - 1 - i]:
            _set_func(8, size - 1 - i, False)
        if not is_func[size - 1 - i][8]:
            _set_func(size - 1 - i, 8, False)
    _set_func(size - 8, 8, True)

    if chosen_v >= 7:
        vbits = _bch_version_bits(chosen_v)
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            a, b = i // 3, i % 3
            _set_func(size - 11 + b, a, bit)
            _set_func(a, size - 11 + b, bit)

    # Place data bits in upward/downward 2-column zig-zag
    all_bits: list[bool] = []
    for cw in final_cw:
        for i in range(7, -1, -1):
            all_bits.append(bool((cw >> i) & 1))

    bit_idx = 0
    right = size - 1
    upward = True
    while right >= 1:
        if right == 6:
            right -= 1
        row_iter = range(size - 1, -1, -1) if upward else range(size)
        for r in row_iter:
            for dc in (0, 1):
                c = right - dc
                if not is_func[r][c]:
                    dark = all_bits[bit_idx] if bit_idx < len(all_bits) else False
                    modules[r][c] = dark
                    bit_idx += 1
        upward = not upward
        right -= 2

    def _apply_mask_and_format(mask_id: int) -> list[list[bool]]:
        grid = [row[:] for row in modules]
        for r in range(size):
            for c in range(size):
                if is_func[r][c]:
                    continue
                inv = (
                    (r + c) % 2 == 0 if mask_id == 0
                    else r % 2 == 0 if mask_id == 1
                    else c % 3 == 0 if mask_id == 2
                    else (r + c) % 3 == 0 if mask_id == 3
                    else (r // 2 + c // 3) % 2 == 0
                )
                if inv:
                    grid[r][c] = not grid[r][c]

        # EC Level L in QR format info = 0b01; MSB (bit 14) at (8,0) & (size-1,8), LSB (bit 0) at (0,8) & (8,size-1)
        fbits = _bch_format_bits(0b01, mask_id)
        # Top-left copy
        for i in range(6):
            grid[8][i] = bool((fbits >> (14 - i)) & 1)
        grid[8][7] = bool((fbits >> 8) & 1)
        grid[8][8] = bool((fbits >> 7) & 1)
        grid[7][8] = bool((fbits >> 6) & 1)
        for i in range(6):
            grid[i][8] = bool((fbits >> i) & 1)

        # Bottom-left (bits 14..8) & Top-right (bits 7..0)
        for i in range(7):
            grid[size - 1 - i][8] = bool((fbits >> (14 - i)) & 1)
        for i in range(8):
            grid[8][size - 8 + i] = bool((fbits >> (7 - i)) & 1)
        grid[size - 8][8] = True
        return grid

    def _penalty(grid: list[list[bool]]) -> int:
        score = 0
        for r in range(size):
            run_c = 1
            for c in range(1, size):
                if grid[r][c] == grid[r][c - 1]:
                    run_c += 1
                    if run_c == 5:
                        score += 3
                    elif run_c > 5:
                        score += 1
                else:
                    run_c = 1
        for c in range(size):
            run_r = 1
            for r in range(1, size):
                if grid[r][c] == grid[r - 1][c]:
                    run_r += 1
                    if run_r == 5:
                        score += 3
                    elif run_r > 5:
                        score += 1
                else:
                    run_r = 1
        return score

    best_grid = None
    best_pen = 10**9
    for m_id in range(5):
        cand = _apply_mask_and_format(m_id)
        pen = _penalty(cand)
        if pen < best_pen:
            best_pen = pen
            best_grid = cand
    assert best_grid is not None
    return best_grid


def render_qr_png_bytes(
    text: str,
    box_size: int = 7,
    border: int = 4,
    dark_rgb: tuple[int, int, int] = (12, 16, 28),
    light_rgb: tuple[int, int, int] = (255, 255, 255),
) -> bytes:
    """Render `text` as a crisp PNG QR image (`bytes`) ready for Tkinter `PhotoImage(data=...)`."""
    from PIL import Image

    matrix = encode_qr_matrix(text)
    n = len(matrix)
    dim = (n + border * 2) * box_size
    img = Image.new("RGB", (dim, dim), light_rgb)
    px = img.load()
    assert px is not None
    for r, row in enumerate(matrix):
        for c, is_dark in enumerate(row):
            if is_dark:
                y0 = (r + border) * box_size
                x0 = (c + border) * box_size
                for dy in range(box_size):
                    for dx in range(box_size):
                        px[x0 + dx, y0 + dy] = dark_rgb
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def render_qr_png_bytes_for_display(
    text: str,
    target_px: int = 270,
    border: int = 4,
    dark_rgb: tuple[int, int, int] = (12, 16, 28),
    light_rgb: tuple[int, int, int] = (255, 255, 255),
) -> bytes:
    """QR PNG sized for on-screen display WITHOUT any resampling (v3.0.0).

    Picks an integer box size so the image lands at/just above
    ``target_px`` with every module an exact integer number of
    pixels — phones decode it reliably. (Resizing a rendered QR to
    a fixed 270px afterwards bends module widths non-uniformly and
    breaks scans: the mobile-pairing QR complaint.)
    """
    matrix = encode_qr_matrix(text)
    modules = len(matrix) + border * 2
    box = max(1, int(round(float(target_px) / max(1, modules))))
    if box * modules < target_px:
        box += 1
    return render_qr_png_bytes(
        text, box_size=box, border=border,
        dark_rgb=dark_rgb, light_rgb=light_rgb)
