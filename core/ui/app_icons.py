"""core/ui/app_icons.py — Dedicated Taskbar Icons & Win32 AppUserModelID Engine (v1.8.1).

Generates crisp multi-resolution (16, 32, 48, 256 px) `.ico` brand icons for each of
Sonu AI's 8 Dedicated Connected Apps (`whatsapp`, `messenger`, `facebook`, `instagram`,
`gmail`, `google_home`, `linkedin`, `twitter`) and applies BOTH:
  1. Unique `PKEY_AppUserModel_ID` (`SonuAI.ConnectedApp.<app_id>`) + `RelaunchIconResource`
     via `SHGetPropertyStoreForWindow` so Windows 10/11 Taskbar ungroups each social app
     into its OWN dedicated taskbar icon (just like Sonu Video Player!).
  2. `WM_SETICON` (`ICON_BIG` + `ICON_SMALL`) via `LoadImageW` so the window titlebar and
     Alt+Tab switcher also display the exact app icon.
  3. Safe Win32 `SW_RESTORE` + `SetWindowPos(120, 70, 1220, 820)` when `background=False`
     so previously minimized/off-screen background app windows visibly open on screen!
"""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

APP_ICON_THEMES: dict[str, dict] = {
    "whatsapp": {
        "bg1": (37, 211, 102),
        "bg2": (18, 140, 126),
        "fg": (255, 255, 255),
        "glyph": "W",
        "title": "WhatsApp",
    },
    "telegram": {
        "bg1": (42, 171, 238),
        "bg2": (34, 130, 198),
        "fg": (255, 255, 255),
        "glyph": "TG",
        "title": "Telegram",
    },
    "discord": {
        "bg1": (88, 101, 242),
        "bg2": (64, 78, 237),
        "fg": (255, 255, 255),
        "glyph": "DC",
        "title": "Discord",
    },
    "messenger": {
        "bg1": (0, 153, 255),
        "bg2": (160, 51, 255),
        "fg": (255, 255, 255),
        "glyph": "M",
        "title": "Messenger",
    },
    "facebook": {
        "bg1": (24, 119, 242),
        "bg2": (13, 82, 184),
        "fg": (255, 255, 255),
        "glyph": "f",
        "title": "Facebook",
    },
    "instagram": {
        "bg1": (245, 96, 64),
        "bg2": (193, 53, 132),
        "fg": (255, 255, 255),
        "glyph": "IG",
        "title": "Instagram",
    },
    "gmail": {
        "bg1": (234, 67, 53),
        "bg2": (185, 39, 27),
        "fg": (255, 255, 255),
        "glyph": "@",
        "title": "Gmail",
    },
    "google_home": {
        "bg1": (66, 133, 244),
        "bg2": (15, 157, 88),
        "fg": (255, 255, 255),
        "glyph": "H",
        "title": "Google Home",
    },
    "linkedin": {
        "bg1": (10, 102, 194),
        "bg2": (0, 65, 130),
        "fg": (255, 255, 255),
        "glyph": "in",
        "title": "LinkedIn",
    },
    "twitter": {
        "bg1": (24, 28, 36),
        "bg2": (10, 12, 16),
        "fg": (255, 255, 255),
        "glyph": "X",
        "title": "X",
    },
    "youtube": {
        "bg1": (240, 40, 60),
        "bg2": (190, 15, 45),
        "fg": (255, 255, 255),
        "glyph": "",
        "title": "YouTube Player",
    },
}


def _base_dir() -> Path:
    # v3.0.0 ROOT-CAUSE FIX ("apps have no icons", reported ~5 times):
    # frozen PyInstaller onedir builds keep their data files under
    # ``sys._MEIPASS`` (the ``_internal/`` dir next to the exe), NOT
    # next to the exe itself. The old exe-parent answer meant the
    # shipped ``assets/app_icons/*.ico`` were NEVER found on device,
    # so every icon depended on a fragile runtime render+write.
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        internal = exe_dir / "_internal"
        return internal if internal.is_dir() else exe_dir
    return Path(__file__).resolve().parent.parent.parent


def app_icons_dir() -> Path:
    d = _base_dir() / "assets" / "app_icons"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return d


def _render_app_icon_rgba(app_id: str, size: int = 256):
    from PIL import Image, ImageDraw, ImageFont

    spec = APP_ICON_THEMES.get(app_id, APP_ICON_THEMES["whatsapp"])
    c1 = spec["bg1"]
    c2 = spec["bg2"]
    fg = spec["fg"]

    # 2x supersampled anti-aliased rendering
    ss = size * 2
    img = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Smooth rounded-squircle gradient background
    pad = int(ss * 0.06)
    rad = int(ss * 0.24)
    grad = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    gpx = grad.load()
    for y in range(ss):
        t = y / max(1, ss - 1)
        r = int(c1[0] * (1 - t) + c2[0] * t)
        g = int(c1[1] * (1 - t) + c2[1] * t)
        b = int(c1[2] * (1 - t) + c2[2] * t)
        for x in range(ss):
            gpx[x, y] = (r, g, b, 255)

    mask = Image.new("L", (ss, ss), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle((pad, pad, ss - pad - 1, ss - pad - 1), radius=rad, fill=255)
    img = Image.composite(grad, img, mask)
    draw = ImageDraw.Draw(img)

    # Subtle glossy inner rim
    draw.rounded_rectangle(
        (pad + 3, pad + 3, ss - pad - 4, ss - pad - 4),
        radius=max(4, rad - 3),
        outline=(255, 255, 255, 68),
        width=max(2, ss // 64),
    )

    cx, cy = ss // 2, ss // 2
    lw = max(6, ss // 16)

    if app_id == "youtube":
        # Rounded play button: white triangle on the red squircle.
        w_tri = int(ss * 0.20)
        h_tri = int(ss * 0.15)
        draw.polygon(
            [(cx - w_tri, cy - h_tri), (cx - w_tri, cy + h_tri),
             (cx + int(w_tri * 1.25), cy)],
            fill=fg,
        )
    elif app_id == "whatsapp":
        # Crisp chat bubble + handset curve
        r_b = int(ss * 0.27)
        draw.ellipse((cx - r_b, cy - r_b, cx + r_b, cy + r_b), outline=fg, width=lw)
        draw.polygon(
            [(cx - int(r_b * 0.85), cy + int(r_b * 0.45)),
             (cx - int(r_b * 1.12), cy + int(r_b * 1.08)),
             (cx - int(r_b * 0.30), cy + int(r_b * 0.85))],
            fill=fg,
        )
        r_in = int(ss * 0.11)
        draw.arc((cx - r_in, cy - r_in, cx + r_in, cy + r_in), start=25, end=235, fill=fg, width=lw)
    elif app_id == "messenger":
        # Chat bubble + lightning bolt
        r_b = int(ss * 0.28)
        draw.ellipse((cx - r_b, cy - r_b, cx + r_b, cy + int(r_b * 0.88)), fill=fg)
        draw.polygon(
            [(cx - int(r_b * 0.45), cy + int(r_b * 0.65)),
             (cx - int(r_b * 0.65), cy + int(r_b * 1.12)),
             (cx - int(r_b * 0.05), cy + int(r_b * 0.80))],
            fill=fg,
        )
        bolt = [
            (cx - int(r_b * 0.55), cy + int(r_b * 0.18)),
            (cx - int(r_b * 0.08), cy - int(r_b * 0.30)),
            (cx + int(r_b * 0.12), cy + int(r_b * 0.04)),
            (cx + int(r_b * 0.58), cy - int(r_b * 0.26)),
            (cx + int(r_b * 0.08), cy + int(r_b * 0.28)),
            (cx - int(r_b * 0.12), cy - int(r_b * 0.04)),
        ]
        draw.polygon(bolt, fill=c2)
    elif app_id == "instagram":
        # Camera rounded frame + lens + viewfinder dot
        r_c = int(ss * 0.26)
        draw.rounded_rectangle(
            (cx - r_c, cy - r_c, cx + r_c, cy + r_c),
            radius=int(r_c * 0.42),
            outline=fg,
            width=lw,
        )
        r_l = int(ss * 0.12)
        draw.ellipse((cx - r_l, cy - r_l, cx + r_l, cy + r_l), outline=fg, width=lw)
        d_r = max(4, ss // 34)
        dx, dy = cx + int(r_c * 0.54), cy - int(r_c * 0.54)
        draw.ellipse((dx - d_r, dy - d_r, dx + d_r, dy + d_r), fill=fg)
    elif app_id == "gmail":
        # Envelope with M fold
        ew, eh = int(ss * 0.29), int(ss * 0.21)
        draw.rounded_rectangle(
            (cx - ew, cy - eh, cx + ew, cy + eh),
            radius=max(6, ss // 30),
            fill=(255, 255, 255, 255),
        )
        draw.line(
            [(cx - ew + 4, cy - eh + 6), (cx, cy + int(eh * 0.25)), (cx + ew - 4, cy - eh + 6)],
            fill=c1,
            width=lw,
            joint="curve",
        )
    elif app_id == "google_home":
        # Smart house silhouette
        hw = int(ss * 0.25)
        roof = [(cx, cy - int(ss * 0.27)), (cx - hw, cy - int(ss * 0.03)), (cx + hw, cy - int(ss * 0.03))]
        draw.polygon(roof, fill=fg)
        bw = int(ss * 0.18)
        draw.rounded_rectangle(
            (cx - bw, cy - int(ss * 0.05), cx + bw, cy + int(ss * 0.25)),
            radius=max(4, ss // 40),
            fill=fg,
        )
        dw = int(ss * 0.06)
        draw.rounded_rectangle(
            (cx - dw, cy + int(ss * 0.07), cx + dw, cy + int(ss * 0.25)),
            radius=max(2, ss // 64),
            fill=c1,
        )
    else:
        # Bold typographic glyph ('f', 'in', 'X')
        glyph = spec["glyph"]
        font_sz = int(ss * (0.48 if len(glyph) == 1 else 0.36))
        font = None
        for fname in ("arialbd.ttf", "DejaVuSans-Bold.ttf", "SegoeUI-Bold.ttf", "LiberationSans-Bold.ttf"):
            try:
                font = ImageFont.truetype(fname, font_sz)
                break
            except Exception:
                continue
        if font is None:
            font = ImageFont.load_default()
        bbox = draw.textbbox((0, 0), glyph, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = cx - tw // 2 - bbox[0]
        ty = cy - th // 2 - bbox[1]
        draw.text((tx, ty), glyph, fill=fg, font=font)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def _icon_search_roots() -> list[Path]:
    """Dirs that may hold shipped/generated app .ico files (v3.0.0)."""
    roots: list[Path] = []
    try:
        roots.append(_base_dir() / "assets" / "app_icons")
    except Exception:
        pass
    try:
        from core.storage.paths import get_state_dir

        roots.append(get_state_dir("app_icons", create=False))
    except Exception:
        pass
    try:
        exe_extra = Path(sys.executable).resolve().parent / "assets" / "app_icons"
        if exe_extra not in roots:
            roots.append(exe_extra)
    except Exception:
        pass
    return roots


def _valid_ico(p: Path) -> bool:
    try:
        return p.is_file() and p.stat().st_size > 200
    except Exception:
        return False


def ensure_app_ico(app_id: str) -> Path | None:
    """Return the app's .ico path.

    v3.0.0: a SHIPPED pre-generated .ico (``assets/app_icons`` in the
    repo / ``_MEIPASS`` when frozen) always wins — the device must
    never depend on rendering at window-open time. Rendering is only
    a dev fallback, written to the first writable search root (then
    remembered in the state dir).
    """
    key = (app_id or "").strip().lower()
    if key not in APP_ICON_THEMES:
        return None
    for root in _icon_search_roots():
        cand = root / f"{key}.ico"
        if _valid_ico(cand):
            return cand
    try:
        base_img = _render_app_icon_rgba(key, 256)
    except Exception as e:
        print(f"[AppIcons] Could not render {key}.ico: {e}")
        return None
    last_err = None
    for root in _icon_search_roots():
        out_path = root / f"{key}.ico"
        try:
            root.mkdir(parents=True, exist_ok=True)
            base_img.save(
                out_path,
                format="ICO",
                sizes=[(16, 16), (32, 32), (48, 48), (256, 256)],
            )
            return out_path
        except Exception as e:  # read-only shipped tree etc. — try next root
            last_err = e
    print(f"[AppIcons] Could not save {key}.ico in any search root: {last_err}")
    return None


def ensure_all_app_icons() -> dict[str, Path]:
    """Generate all 8 Dedicated App `.ico` files if missing."""
    out: dict[str, Path] = {}
    for k in APP_ICON_THEMES:
        p = ensure_app_ico(k)
        if p is not None:
            out[k] = p
    return out


def _find_app_hwnds_win32(pid: int = 0, title_hint: str = "") -> list[int]:
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    matched: list[int] = []
    hint_low = (title_hint or "").strip().lower()

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd, _lp):
        try:
            win_pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
            length = user32.GetWindowTextLengthW(hwnd)
            title = ""
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value or ""
            cls_buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls_buf, 64)
            cls_name = cls_buf.value or ""
            if "Chrome_WidgetWin" not in cls_name:
                return True
            if pid > 0 and int(win_pid.value) == int(pid) and title:
                matched.append(int(hwnd))
            elif hint_low and title and hint_low in title.lower():
                matched.append(int(hwnd))
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass
    return matched


def _set_window_app_user_model_id_win32(hwnd: int, aumid: str, ico_path: Path | None = None) -> None:
    """Set `PKEY_AppUserModel_ID` on a specific HWND via `SHGetPropertyStoreForWindow`
    so Windows 10/11 Taskbar ungroups this app window from generic Chrome/Edge!"""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_ulong),
                ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class PROPERTYKEY(ctypes.Structure):
            _fields_ = [("fmtid", GUID), ("pid", ctypes.c_ulong)]

        class PROPVARIANT(ctypes.Structure):
            _fields_ = [
                ("vt", ctypes.c_ushort),
                ("wReserved1", ctypes.c_ushort),
                ("wReserved2", ctypes.c_ushort),
                ("wReserved3", ctypes.c_ushort),
                ("pwszVal", ctypes.c_wchar_p),
                ("pad", ctypes.c_void_p),
            ]

        # IID_IPropertyStore = {886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}
        iid_prop_store = GUID(
            0x886D8EEB, 0x8CF2, 0x4446,
            (ctypes.c_ubyte * 8)(0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99),
        )
        # PKEY_AppUserModel_ID = {9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}, 5
        fmt_aumid = GUID(
            0x9F4C2855, 0x9F79, 0x4B39,
            (ctypes.c_ubyte * 8)(0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3),
        )
        pkey_id = PROPERTYKEY(fmt_aumid, 5)
        pkey_icon = PROPERTYKEY(fmt_aumid, 3)  # PKEY_AppUserModel_RelaunchIconResource

        store_ptr = ctypes.c_void_p()
        hr = ctypes.windll.shell32.SHGetPropertyStoreForWindow(
            wintypes.HWND(hwnd),
            ctypes.byref(iid_prop_store),
            ctypes.byref(store_ptr),
        )
        if hr != 0 or not store_ptr.value:
            return

        # IPropertyStore vtable: 0=QueryInterface, 1=AddRef, 2=Release, 3=GetCount, 4=GetAt, 5=GetValue, 6=SetValue, 7=Commit
        vtable = ctypes.cast(store_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        SetValueProto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))
        CommitProto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
        ReleaseProto = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)

        set_val = SetValueProto(vtable[6])
        commit_fn = CommitProto(vtable[7])
        release_fn = ReleaseProto(vtable[2])

        pv_id = PROPVARIANT(vt=31, pwszVal=aumid)  # VT_LPWSTR = 31
        set_val(store_ptr, ctypes.byref(pkey_id), ctypes.byref(pv_id))
        if ico_path is not None and ico_path.exists():
            pv_ico = PROPVARIANT(vt=31, pwszVal=f"{ico_path},0")
            set_val(store_ptr, ctypes.byref(pkey_icon), ctypes.byref(pv_ico))
        commit_fn(store_ptr)
        release_fn(store_ptr)
    except Exception:
        pass


_LOADED_HICONS: dict[tuple[str, int], int] = {}


def apply_dedicated_app_taskbar_icon(
    app_id: str,
    pid: int = 0,
    title_hint: str = "",
    restore_visible: bool = False,
    agent_title_prefix: str = "Sonu AI Agent — ",
) -> bool:
    """Apply the Dedicated App's custom `.ico` + Taskbar `AppUserModelID` +
    `Sonu AI Agent — <Page Name>` Win32 caption to its window, and optionally restore it
    on-screen (`restore_visible=True`) if minimized/off-screen from an earlier background run!"""
    ico_path = ensure_app_ico(app_id)
    if sys.platform != "win32":
        return ico_path is not None

    import ctypes

    user32 = ctypes.windll.user32
    user32.LoadImageW.argtypes = [
        ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
        ctypes.c_int, ctypes.c_int, ctypes.c_uint,
    ]
    user32.LoadImageW.restype = ctypes.c_void_p
    hint = title_hint or APP_ICON_THEMES.get(app_id, {}).get("title", app_id)
    hwnds: list[int] = []
    for _ in range(8):
        hwnds = _find_app_hwnds_win32(pid=pid, title_hint=hint)
        if hwnds:
            break
        time.sleep(0.18)

    if not hwnds:
        return False

    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x0010
    WM_SETICON = 0x0080
    ICON_SMALL = 0
    ICON_BIG = 1
    SW_RESTORE = 9
    SWP_SHOWWINDOW = 0x0040

    hicon_big = 0
    hicon_small = 0
    if ico_path and ico_path.exists():
        k_big = (str(ico_path), 48)
        k_sm = (str(ico_path), 16)
        hicon_big = _LOADED_HICONS.get(k_big, 0) or int(
            user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 48, 48, LR_LOADFROMFILE) or 0
        )
        hicon_small = _LOADED_HICONS.get(k_sm, 0) or int(
            user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE) or 0
        )
        if hicon_big:
            _LOADED_HICONS[k_big] = hicon_big
        if hicon_small:
            _LOADED_HICONS[k_sm] = hicon_small

    aumid = f"SonuAI.ConnectedApp.{app_id}"
    pfx = (agent_title_prefix or "Sonu AI Agent — ").strip()
    for hwnd in hwnds:
        try:
            _set_window_app_user_model_id_win32(hwnd, aumid, ico_path)
            if pfx:
                tlen = int(user32.GetWindowTextLengthW(hwnd) or 0)
                cur_t = ""
                if tlen > 0:
                    tbuf = ctypes.create_unicode_buffer(tlen + 1)
                    user32.GetWindowTextW(hwnd, tbuf, tlen + 1)
                    cur_t = (tbuf.value or "").strip()
                if not cur_t.lower().startswith("sonu ai agent"):
                    page_part = cur_t or hint
                    if "." in page_part and " " not in page_part:
                        page_part = hint
                    user32.SetWindowTextW(hwnd, f"{pfx} {page_part}")
            # v3.2.6: timed SendMessageTimeoutW (SMTO_ABORTIFHUNG via
            # _send_seticon) — the plain SendMessageW used here before
            # could wedge this worker thread indefinitely while the
            # target window's GUI thread was busy loading a page.
            if hicon_big:
                _send_seticon(hwnd, ICON_BIG, hicon_big)
            if hicon_small:
                _send_seticon(hwnd, ICON_SMALL, hicon_small)
            if restore_visible:
                user32.ShowWindow(hwnd, SW_RESTORE)
                user32.SetWindowPos(hwnd, 0, 120, 70, 1220, 820, SWP_SHOWWINDOW)
                user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
    return True


def sonuai_ico_path() -> Path | None:
    """Sonu's own application icon (fallback for generic web windows)."""
    try:
        cands = [_base_dir() / "assets" / "sonuai.ico"]
        try:
            cands.append(
                Path(sys.executable).resolve().parent / "assets" / "sonuai.ico")
        except Exception:
            pass
        for cand in cands:
            if cand.is_file():
                return cand
    except Exception:
        pass
    return None


def _send_seticon(hwnd: int, which: int, hicon: int) -> bool:
    """WM_SETICON via SendMessageTimeoutW (v3.0.0).

    Plain ``SendMessageW`` from a worker/timer thread blocks until the
    window's GUI thread processes it — if that thread is busy (page
    loading), the caller wedges and the window can show "Not
    Responding". The timed variant (SMTO_ABORTIFHUNG, 1.5 s) fails
    cleanly instead; the retry ladder reapplies later.
    """
    if not hwnd or not hicon:
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.SendMessageTimeoutW.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p),
        ]
        user32.SendMessageTimeoutW.restype = ctypes.c_void_p
        result = ctypes.c_void_p(0)
        ctypes.set_last_error(0)
        user32.SendMessageTimeoutW(
            ctypes.c_void_p(int(hwnd)), 0x0080, ctypes.c_void_p(int(which)),
            ctypes.c_void_p(int(hicon)), 0x0002, 1500, ctypes.byref(result))
        return ctypes.get_last_error() == 0
    except Exception:
        return False


_ICON_WARNED: set[str] = set()


def _warn_missing_ico(key: str, ico_path) -> None:
    """One loud log line per app when its taskbar icon could not be
    applied (v3.0.0: silent failures made this undiagnosable)."""
    try:
        if key in _ICON_WARNED:
            return
        _ICON_WARNED.add(key)
        print(f"[AppIcons] taskbar icon NOT applied for '{key}': "
              f"ico={ico_path} (base={_base_dir()})")
    except Exception:
        pass


def _hicons_for(ico_path: Path | None):
    """Load (big, small) HICONs for an .ico via LoadImageW (cached)."""
    if ico_path is None or not Path(ico_path).exists() or sys.platform != "win32":
        return 0, 0
    try:
        import ctypes

        user32 = ctypes.windll.user32
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        k_big = (str(ico_path), 48)
        k_sm = (str(ico_path), 16)
        big = _LOADED_HICONS.get(k_big, 0) or int(
            user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 48, 48, LR_LOADFROMFILE) or 0)
        small = _LOADED_HICONS.get(k_sm, 0) or int(
            user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE) or 0)
        if big:
            _LOADED_HICONS[k_big] = big
        if small:
            _LOADED_HICONS[k_sm] = small
        return big, small
    except Exception:
        return 0, 0


def apply_dark_caption_hwnd(hwnd: int) -> bool:
    """Dark Rose caption for a raw Win32 HWND (pywebview windows).

    Tk windows get this via window_chrome; pywebview/WinForms windows
    need the same DWM treatment on their own handle or they keep the
    WHITE default title bar (v2.9.5 device report). Never raises."""
    try:
        if sys.platform != "win32" or not hwnd:
            return False
        import ctypes

        dwmapi = ctypes.windll.dwmapi
        val = ctypes.c_int(1)
        for attr in (20, 19):  # immersive dark mode
            try:
                dwmapi.DwmSetWindowAttribute(
                    int(hwnd), attr, ctypes.byref(val), ctypes.sizeof(val))
            except Exception:
                pass
        for attr, colref in ((35, 0x00130D12), (36, 0x00EEE6F2), (34, 0x00473246)):
            try:
                c = ctypes.c_int(colref)
                dwmapi.DwmSetWindowAttribute(
                    int(hwnd), attr, ctypes.byref(c), ctypes.sizeof(c))
            except Exception:
                pass
        try:
            ctypes.windll.user32.SetWindowPos(
                int(hwnd), None, 0, 0, 0, 0, 0x0037)  # SWP_FRAMECHANGED
        except Exception:
            pass
        return True
    except Exception:
        return False


def apply_icon_to_hwnd(hwnd: int, app_id: str) -> bool:
    """Give ONE window its own taskbar identity: app icon (WM_SETICON) +
    unique PKEY_AppUserModel_ID so Windows shows a SEPARATE taskbar
    button per Sonu window instead of grouping them under one icon
    (v2.9.5 — pywebview windows previously all shared the process icon).

    Known dedicated apps get their brand .ico; anything else (generic
    web windows) gets Sonu's icon and its own AUMID. Never raises.
    """
    try:
        if sys.platform != "win32" or not hwnd:
            return False
        import ctypes

        key = re.sub(r"[^a-z0-9_]+", "_", (app_id or "").strip().lower()).strip("_")
        # Window names/aliases must land on their brand theme (v2.9.5):
        # an unmapped alias silently fell back to the Sonu "S" icon.
        key = {"fb": "facebook", "wa": "whatsapp", "yt": "youtube",
               "video": "youtube", "player": "youtube"}.get(key, key)
        if key in APP_ICON_THEMES:
            ico_path = ensure_app_ico(key)
            aumid = f"SonuAI.ConnectedApp.{key}"
        else:
            ico_path = sonuai_ico_path()
            aumid = f"SonuAI.Window.{key or 'web'}"
        _set_window_app_user_model_id_win32(int(hwnd), aumid, ico_path)
        big, small = _hicons_for(ico_path)
        # v3.0.0: timed sends (never wedge a busy GUI thread) and a
        # TRUTHFUL result — the old code returned True even when no
        # .ico existed, so the log claimed "applied" for windows that
        # kept the generic process icon.
        icon_ok = False
        if small:
            icon_ok = _send_seticon(int(hwnd), 0, small) or icon_ok  # ICON_SMALL
        if big:
            icon_ok = _send_seticon(int(hwnd), 1, big) or icon_ok    # ICON_BIG
        if not icon_ok:
            _warn_missing_ico(key, ico_path)
        return bool(icon_ok)
    except Exception:
        return False
