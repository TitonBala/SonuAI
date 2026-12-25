# actions/system_tray.py
# SonuAI — background system-tray icon + optional global hotkeys.
# Optional deps: pystray (tray) and keyboard (global hotkeys). Both are
# guarded — missing ones simply disable that feature instead of crashing.

import sys
import threading
from pathlib import Path

try:
    import pystray
    from PIL import Image, ImageDraw
    _PYSTRAY = True
except Exception:
    _PYSTRAY = False

try:
    import keyboard
    _KEYBOARD = True
except Exception:
    _KEYBOARD = False

_tray_icon          = None
_tray_thread        = None
_hotkeys_registered = False

DEFAULT_HOTKEYS = {
    "ctrl+alt+m": "toggle_mute",
    "ctrl+alt+w": "toggle_wake",
    "ctrl+alt+h": "hide_show",
    "ctrl+alt+b": "briefing",
    "ctrl+alt+q": "quit",
}


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _build_icon():
    for rel in (("assets", "brand-icon.png"), ("assets", "sonuai.ico")):
        p = _base_dir().joinpath(*rel)
        try:
            if p.exists():
                im = Image.open(p).convert("RGBA")
                return im.resize((64, 64), Image.LANCZOS)
        except Exception:
            pass
    img  = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((4, 4, 60, 60), radius=16, fill=(36, 23, 35, 255),
                           outline=(233, 160, 192, 255), width=3)
    draw.ellipse((20, 20, 44, 44), fill=(233, 160, 192, 255))
    return img


def configure_icon(menu_factory, title: str = "Sonu AI") -> bool:
    """Build a pystray icon with the given menu factory and show it in a thread."""
    global _tray_icon, _tray_thread
    if not _PYSTRAY:
        return False
    if _tray_icon is not None:
        return True
    try:
        menu = menu_factory() if callable(menu_factory) else menu_factory
        icon = pystray.Icon(
            name="SonuAI",
            icon=_build_icon(),
            title=title,
            menu=menu,
        )
        _tray_icon   = icon
        _tray_thread = threading.Thread(target=icon.run, daemon=True, name="TrayThread")
        _tray_thread.start()
        return True
    except Exception as e:
        print(f"[Tray] ⚠️ {e}")
        return False


def update_title(title: str) -> None:
    if _tray_icon is not None:
        try:
            _tray_icon.title = str(title)
            _tray_icon.update_menu()
        except Exception:
            pass


def register_hotkeys(callbacks: dict) -> int:
    """Register global hotkeys mapped to callback keys (toggle_mute, etc)."""
    global _hotkeys_registered
    if not _KEYBOARD:
        return 0
    try:
        count = 0
        for hotkey, cb_key in DEFAULT_HOTKEYS.items():
            cb = callbacks.get(cb_key)
            if not cb:
                continue
            keyboard.add_hotkey(hotkey, cb, suppress=False)
            count += 1
        _hotkeys_registered = True
        return count
    except Exception as e:
        print(f"[Tray] ⚠️ Hotkey registration failed: {e}")
        return 0


def stop():
    global _tray_icon, _tray_thread, _hotkeys_registered
    icon = _tray_icon
    _tray_icon   = None
    _tray_thread = None
    if _KEYBOARD and _hotkeys_registered:
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        _hotkeys_registered = False
    if icon is not None:
        def _stop_async():
            try:
                icon.visible = False
            except Exception:
                pass
            try:
                icon.stop()
            except Exception:
                pass
        t = threading.Thread(target=_stop_async, daemon=True, name="TrayStop")
        t.start()
        t.join(timeout=0.35)
    if _KEYBOARD and _hotkeys_registered:
        try:
            keyboard.unhook_all_hotkeys()
            _hotkeys_registered = False
        except Exception:
            pass


def available() -> str:
    parts = []
    parts.append("tray: on" if _PYSTRAY else "tray: off (pip install pystray)")
    parts.append("hotkeys: on" if _KEYBOARD else "hotkeys: off (pip install keyboard)")
    return ", ".join(parts)
