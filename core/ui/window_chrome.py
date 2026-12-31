"""Win32 dark/Rose title bar + Sonu AI window icon helper (v1.5.9).

Guarantees a NEVER-WHITE, theme-matched title bar + crisp Sonu AI icon across
ALL Windows 10 (1809–22H2, even when Windows system Light Mode is active!)
and Windows 11 builds on both Tk() roots and Toplevel() dialogs:

1. Enables process-wide dark frame support via `uxtheme.dll` ordinals:
   - #135 `SetPreferredAppMode(2)` (ForceDark — required on Windows 10 when
     `AppsUseLightTheme == 1` so Windows does not force a white title bar!)
   - #104 `RefreshImmersiveColorPolicyState()` + #136 `FlushMenuThemes()`
2. For every outer `TkTopLevel` HWND (`wm_frame()`, `GetParent`, `GA_ROOT`):
   - `uxtheme` #133 `AllowDarkModeForWindow(hwnd, 1)` + `SetWindowTheme`
   - `user32.SetWindowCompositionAttribute(hwnd, WCA_USEDARKMODECOLORS=26)`
   - `dwmapi.DwmSetWindowAttribute` (20, 19) immersive dark mode
   - `dwmapi.DwmSetWindowAttribute` 35/36/34 exact theme colors (`cap_col`
     dynamically synced to the window's own theme color, e.g. Rose `#120d13`)
   - `WM_SETICON` (0x0080) small (16px) + big (32px) from `assets/sonuai.ico`
   - Immediate Windows 10 non-client caption repaint via `SetWindowPos`
     (`0x0037` = `SWP_FRAMECHANGED`) + `WM_NCACTIVATE` (`0x0086` 0 -> 1) +
     `RedrawWindow` (`RDW_FRAME | RDW_INVALIDATE | RDW_UPDATENOW`), re-run
     on `<Map>` + post-map timers (`60ms`, `240ms`) so `resizable()` /
     `deiconify()` wrapper HWND swaps can NEVER revert to white.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HICON_CACHE: dict[tuple[str, int], int] = {}
_PROCESS_DARK_DONE = False

# Default Rose palette (used when a window's bg is pure black or unset)
DEFAULT_CAPTION_HEX = "#120d13"
DEFAULT_TEXT_HEX    = "#f2e6ee"
DEFAULT_BORDER_HEX  = "#463247"


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent.parent


def icon_paths() -> tuple[Path, Path]:
    base = _base_dir()
    return base / "assets" / "sonuai.ico", base / "assets" / "brand-icon.png"


def load_brand_photo(master, size: int = 32):
    """Return a crisp LANCZOS ImageTk.PhotoImage of the Sonu emblem (or None)."""
    ico, png = icon_paths()
    src = png if png.exists() else (ico if ico.exists() else None)
    if src is None:
        return None
    try:
        from PIL import Image, ImageTk
        im = Image.open(src).convert("RGBA")
        resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
        im = im.resize((size, size), resample)
        return ImageTk.PhotoImage(im, master=master)
    except Exception:
        return None


def _hex_to_colorref(hex_color: str, fallback: int = 0x00130D12) -> int:
    """Convert '#RRGGBB' -> Win32 COLORREF 0x00BBGGRR (never white!)."""
    try:
        s = (hex_color or "").strip().lstrip("#")
        if len(s) == 6:
            r = int(s[0:2], 16)
            g = int(s[2:4], 16)
            b = int(s[4:6], 16)
            # Never allow a bright/white color on the titlebar
            if (r + g + b) > 540:
                return fallback
            return (b << 16) | (g << 8) | r
    except Exception:
        pass
    return fallback


def _resolve_window_caption_colorref(win) -> int:
    """Pick the window's own theme color (Rose #120d13 by default)."""
    custom = getattr(win, "_sonu_caption_hex", None)
    if custom:
        return _hex_to_colorref(custom)
    try:
        bg = str(win.cget("bg") or "").strip()
        if bg.startswith("#") and len(bg) == 7 and bg.lower() != "#000000":
            return _hex_to_colorref(bg)
    except Exception:
        pass
    return _hex_to_colorref(DEFAULT_CAPTION_HEX)


def _enable_win32_process_dark_mode() -> None:
    """Enable ForceDark (mode=2) in uxtheme.dll so Windows 10 honors dark
    title bars even when Windows 'Choose your default app mode' is Light."""
    global _PROCESS_DARK_DONE
    if _PROCESS_DARK_DONE or sys.platform != "win32":
        return
    _PROCESS_DARK_DONE = True
    try:
        import ctypes
        uxtheme = ctypes.WinDLL("uxtheme", use_last_error=True)
        # Build >= 18362 (1903+): ordinal 135 is SetPreferredAppMode(int)
        #   0=Default, 1=AllowDark, 2=ForceDark, 3=ForceLight
        # Build 17763 (1809): ordinal 135 is AllowDarkModeForApp(bool)
        build = getattr(sys.getwindowsversion(), "build", 19045)
        try:
            fn135 = uxtheme[135]
            fn135.argtypes = [ctypes.c_int]
            fn135.restype = ctypes.c_int
            fn135(2 if build >= 18362 else 1)
        except Exception:
            pass
        for ord_id in (104, 136):  # RefreshImmersiveColorPolicyState, FlushMenuThemes
            try:
                fn = uxtheme[ord_id]
                fn.argtypes = []
                fn.restype = None
                fn()
            except Exception:
                pass
    except Exception:
        pass


def _win32_outer_hwnds(child_hwnd: int, win=None) -> list[int]:
    if not child_hwnd or sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    get_parent = user32.GetParent
    get_parent.argtypes = [wintypes.HWND]
    get_parent.restype = wintypes.HWND

    get_ancestor = user32.GetAncestor
    get_ancestor.argtypes = [wintypes.HWND, wintypes.UINT]
    get_ancestor.restype = wintypes.HWND

    out: list[int] = []
    # 1. Tk's own wm_frame() is the exact outer TkTopLevel wrapper HWND
    if win is not None:
        try:
            wf = win.wm_frame()
            if wf:
                wf_int = int(str(wf), 16)
                if wf_int and wf_int != child_hwnd:
                    out.append(wf_int)
        except Exception:
            pass
    # 2. Win32 GetParent + GetAncestor(GA_ROOT=2)
    for h in (get_parent(child_hwnd), get_ancestor(child_hwnd, 2)):
        if h and int(h) not in out:
            out.append(int(h))
    if not out:
        out.append(int(child_hwnd))
    return out


def _apply_win32_dwm_and_hicon(win, force: bool = False) -> None:
    if sys.platform != "win32":
        return
    if getattr(win, "_sonu_in_dwm", False):
        return
    try:
        win._sonu_in_dwm = True
        _enable_win32_process_dark_mode()

        import ctypes
        from ctypes import wintypes

        child = int(win.winfo_id())
        hwnds = _win32_outer_hwnds(child, win=win)
        if not hwnds:
            return

        styled: set[int] = getattr(win, "_sonu_styled_hwnds", None)
        if styled is None:
            styled = set()
            win._sonu_styled_hwnds = styled

        pending = hwnds if force else [h for h in hwnds if h not in styled]
        if not pending:
            return

        dwmapi = ctypes.windll.dwmapi
        set_attr = dwmapi.DwmSetWindowAttribute
        set_attr.argtypes = [
            wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
        ]
        set_attr.restype = ctypes.c_long

        user32 = ctypes.windll.user32
        set_pos = user32.SetWindowPos
        set_pos.argtypes = [
            wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, wintypes.UINT, wintypes.UINT,
        ]
        # Exact signature: HWND, HWND, int, int, int, int, UINT
        set_pos.argtypes = [
            wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        set_pos.restype = wintypes.BOOL

        is_visible = user32.IsWindowVisible
        is_visible.argtypes = [wintypes.HWND]
        is_visible.restype = wintypes.BOOL

        get_fg = user32.GetForegroundWindow
        get_fg.argtypes = []
        get_fg.restype = wintypes.HWND

        redraw_win = user32.RedrawWindow
        redraw_win.argtypes = [
            wintypes.HWND, ctypes.c_void_p, wintypes.HANDLE, wintypes.UINT
        ]
        redraw_win.restype = wintypes.BOOL

        load_img = user32.LoadImageW
        load_img.argtypes = [
            wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        load_img.restype = wintypes.HANDLE

        send_msg = user32.SendMessageW
        send_msg.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        ]
        send_msg.restype = wintypes.LPARAM

        # Optional Windows 10 uxtheme + SetWindowCompositionAttribute
        allow_dark_win = None
        set_win_theme = None
        try:
            uxtheme = ctypes.WinDLL("uxtheme", use_last_error=True)
            allow_dark_win = uxtheme[133]  # AllowDarkModeForWindow
            allow_dark_win.argtypes = [wintypes.HWND, wintypes.BOOL]
            allow_dark_win.restype = wintypes.BOOL
            set_win_theme = uxtheme.SetWindowTheme
            set_win_theme.argtypes = [
                wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR
            ]
            set_win_theme.restype = ctypes.c_long
        except Exception:
            pass

        class _WINCOMPATTRDATA(ctypes.Structure):
            _fields_ = [
                ("Attrib", wintypes.DWORD),
                ("pvData", ctypes.c_void_p),
                ("cbData", ctypes.c_size_t),
            ]

        set_wca = getattr(user32, "SetWindowCompositionAttribute", None)
        if set_wca is not None:
            try:
                set_wca.argtypes = [wintypes.HWND, ctypes.POINTER(_WINCOMPATTRDATA)]
                set_wca.restype = wintypes.BOOL
            except Exception:
                set_wca = None

        dark_on = ctypes.c_int(1)
        cap_col = ctypes.c_uint32(_resolve_window_caption_colorref(win))
        txt_col = ctypes.c_uint32(_hex_to_colorref(
            getattr(win, "_sonu_title_fg_hex", DEFAULT_TEXT_HEX), 0x00EEE6F2))
        brd_col = ctypes.c_uint32(_hex_to_colorref(
            getattr(win, "_sonu_border_hex", DEFAULT_BORDER_HEX), 0x00473246))

        ico_path, _ = icon_paths()
        ico_str = str(ico_path) if ico_path.exists() else ""

        for hwnd in pending:
            styled.add(hwnd)

            # 1. uxtheme per-window dark opt-in (Windows 10 Light-Mode fix!)
            if allow_dark_win is not None:
                try:
                    allow_dark_win(hwnd, 1)
                except Exception:
                    pass
            if set_win_theme is not None:
                try:
                    set_win_theme(hwnd, "DarkMode_Explorer", None)
                except Exception:
                    pass

            # 2. Windows 10 SetWindowCompositionAttribute(WCA_USEDARKMODECOLORS=26)
            if set_wca is not None:
                try:
                    wca_val = wintypes.BOOL(1)
                    wca = _WINCOMPATTRDATA(
                        26, ctypes.cast(ctypes.byref(wca_val), ctypes.c_void_p),
                        ctypes.sizeof(wca_val),
                    )
                    set_wca(hwnd, ctypes.byref(wca))
                except Exception:
                    pass

            # 3. Immersive dark mode: 20 (Win10 2004+ / Win11), 19 (Win10 1809-1909)
            for attr in (20, 19):
                try:
                    set_attr(hwnd, attr, ctypes.byref(dark_on),
                             ctypes.sizeof(dark_on))
                except Exception:
                    pass

            # 4. Windows 11 exact Rose/theme caption / title / border colors
            for attr, col in ((35, cap_col), (36, txt_col), (34, brd_col)):
                try:
                    set_attr(hwnd, attr, ctypes.byref(col), ctypes.sizeof(col))
                except Exception:
                    pass

            # 5. Win32 WM_SETICON (0x0080): ICON_SMALL=0 (16px), ICON_BIG=1 (32px)
            if ico_str:
                for flag, px in ((0, 16), (1, 32)):
                    key = (ico_str, px)
                    hicon = _HICON_CACHE.get(key)
                    if not hicon:
                        hicon = int(load_img(0, ico_str, 1, px, px, 0x0010) or 0)
                        if hicon:
                            _HICON_CACHE[key] = hicon
                    if hicon:
                        try:
                            send_msg(hwnd, 0x0080, flag, hicon)
                        except Exception:
                            pass

            # 6. Force immediate non-client frame repaint on Windows 10 & 11
            try:
                # SWP_NOSIZE|SWP_NOMOVE|SWP_NOZORDER|SWP_NOACTIVATE|SWP_FRAMECHANGED
                set_pos(hwnd, 0, 0, 0, 0, 0, 0x0037)
            except Exception:
                pass
            try:
                if is_visible(hwnd):
                    is_active = (int(get_fg() or 0) == int(hwnd))
                    # WM_NCACTIVATE (0x0086) forces Windows 10 DWM to repaint
                    # the caption bar immediately without waiting for unfocus!
                    send_msg(hwnd, 0x0086, 0 if is_active else 1, 0)
                    send_msg(hwnd, 0x0086, 1 if is_active else 0, 0)
                    # RDW_INVALIDATE(0x1)|RDW_UPDATENOW(0x100)|RDW_FRAME(0x400)|RDW_ALLCHILDREN(0x80)
                    redraw_win(hwnd, None, 0, 0x0581)
            except Exception:
                pass
    except Exception:
        pass
    finally:
        try:
            win._sonu_in_dwm = False
        except Exception:
            pass


def _apply_tk_icons_once(win) -> None:
    if getattr(win, "_sonu_tk_icons_done", False):
        return
    try:
        win._sonu_tk_icons_done = True
    except Exception:
        pass
    ico, _ = icon_paths()
    if ico.exists():
        try:
            if win.winfo_class() == "Tk":
                win.iconbitmap(default=str(ico))
            else:
                win.iconbitmap(str(ico))
        except Exception:
            try:
                win.iconbitmap(str(ico))
            except Exception:
                pass
    if not getattr(win, "_sonu_icon_refs", None):
        p32 = load_brand_photo(win, 32)
        p16 = load_brand_photo(win, 16)
        refs = [p for p in (p32, p16) if p is not None]
        if refs:
            try:
                win._sonu_icon_refs = refs
                win.iconphoto(win.winfo_class() == "Tk", *refs)
            except Exception:
                pass


def apply_window_chrome(
    win,
    title: str | None = None,
    caption_hex: str | None = None,
    title_fg_hex: str | None = None,
    border_hex: str | None = None,
) -> None:
    """Apply title, Sonu brand icon, and dark/theme Win32 title bar — and keep
    them alive across Tk wrapper recreations (`resizable`, `deiconify`, etc.)."""
    _enable_win32_process_dark_mode()
    if caption_hex:
        try:
            win._sonu_caption_hex = caption_hex
        except Exception:
            pass
    if title_fg_hex:
        try:
            win._sonu_title_fg_hex = title_fg_hex
        except Exception:
            pass
    if border_hex:
        try:
            win._sonu_border_hex = border_hex
        except Exception:
            pass
    if title is not None:
        try:
            win.title(title)
        except Exception:
            pass

    # Set Tk-level icons ONCE first (before DWM, since iconbitmap on Windows
    # calls UpdateWrapper which recreates the outer TkTopLevel HWND).
    try:
        _apply_tk_icons_once(win)
    except Exception:
        pass

    try:
        win.update_idletasks()
    except Exception:
        pass
    _apply_win32_dwm_and_hicon(win, force=True)

    def _delayed_force():
        try:
            if not win.winfo_exists():
                return
        except Exception:
            return
        _apply_win32_dwm_and_hicon(win, force=True)

    def _on_map(event=None):
        if event is not None and getattr(event, "widget", None) is not win:
            return
        try:
            if not win.winfo_exists():
                return
        except Exception:
            return
        # Always force-apply on <Map> AND 60ms/240ms AFTER map so Windows 10
        # repaints the visible caption bar immediately (never stays white!).
        _apply_win32_dwm_and_hicon(win, force=True)
        try:
            win.after(60, _delayed_force)
            win.after(240, _delayed_force)
        except Exception:
            pass

    def _on_focus_in(event=None):
        if event is not None and getattr(event, "widget", None) is not win:
            return
        _apply_win32_dwm_and_hicon(win, force=False)

    if not getattr(win, "_sonu_chrome_bound", False):
        try:
            win._sonu_chrome_bound = True
            win.bind("<Map>", _on_map, add="+")
            win.bind("<FocusIn>", _on_focus_in, add="+")
            win.after(60, _delayed_force)
        except Exception:
            pass


# Alias used by dialog callers
def apply_dark_chrome(win, title: str | None = None, icon_dir=None, **kw) -> None:
    apply_window_chrome(win, title=title, **kw)
