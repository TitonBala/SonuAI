from core.storage.paths import get_config_path, get_memory_dir
# actions/computer_control.py
# SonuAI — Computer Control
#
# Atomic computer control functions using PyAutoGUI + keyboard + clipboard.
# Used by the agent when no existing action file covers the task.
#
# Capabilities:
#   - Type text anywhere (active window, forms, fields)
#   - Mouse click, double-click, right-click, drag
#   - Keyboard shortcuts and key combinations
#   - Scroll (up/down/left/right)
#   - Window management (minimize, maximize, close, focus)
#   - Clipboard (copy, paste, get content)
#   - Screenshot + locate element on screen
#   - Wait / smart wait for element to appear
#   - Random data generation (name, email, username, password, phone, address)
#   - Hotkey sequences
#   - Find and click image/element on screen

import json
import os
import sys
import time
import random
import string
from winhidden import run_hidden
import platform
from pathlib import Path

_PG_MOD = None


def _pg():
    """Lazily import pyautogui; returns the module or None."""
    global _PG_MOD
    if _PG_MOD is None:
        try:
            import pyautogui
            pyautogui.FAILSAFE = True
            pyautogui.PAUSE    = 0.05
            _PG_MOD = pyautogui
        except ImportError:
            _PG_MOD = False
    return _PG_MOD or None

try:
    import pyperclip
    _PYPERCLIP = True
except ImportError:
    _PYPERCLIP = False


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR        = get_base_dir()
API_CONFIG_PATH = get_config_path('api_keys.json')


def _load_user_profile() -> dict:
    """Load user profile from long_term.json for form filling."""
    memory_path = get_memory_dir() / "long_term.json"
    try:
        if memory_path.exists():
            data = json.loads(memory_path.read_text(encoding="utf-8"))
            identity = data.get("identity", {})
            return {
                "name":  identity.get("name",  {}).get("value", ""),
                "age":   identity.get("age",   {}).get("value", ""),
                "city":  identity.get("city",  {}).get("value", ""),
                "email": identity.get("email", {}).get("value", ""),
            }
    except Exception:
        pass
    return {}


def _ensure_pyautogui():
    if _pg() is None:
        raise RuntimeError(
            "PyAutoGUI not installed. Run: pip install pyautogui"
        )


def _screen_capture_enabled() -> bool:
    try:
        from core.privacy import is_enabled
        return is_enabled("screen")
    except Exception:
        return False


def _screen_visual_analysis_enabled() -> bool:
    try:
        from core.privacy import is_capability_enabled
        return is_capability_enabled("screen_process")
    except Exception:
        return False


_FIRST_NAMES = [
    "Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Drew", "Quinn",
    "Avery", "Blake", "Cameron", "Dakota", "Emerson", "Finley", "Harper"
]
_LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Wilson", "Moore", "Taylor", "Anderson", "Thomas", "Jackson"
]
_DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "proton.me", "mail.com"]


def generate_random_data(data_type: str) -> str:
    """
    Generates random realistic data for form filling.

    Types: name | first_name | last_name | email | username |
           password | phone | birthday | address | zip_code
    """
    dt = data_type.lower().strip()

    if dt == "first_name":
        return random.choice(_FIRST_NAMES)

    elif dt == "last_name":
        return random.choice(_LAST_NAMES)

    elif dt == "name":
        return f"{random.choice(_FIRST_NAMES)} {random.choice(_LAST_NAMES)}"

    elif dt == "email":
        first = random.choice(_FIRST_NAMES).lower()
        last  = random.choice(_LAST_NAMES).lower()
        num   = random.randint(10, 999)
        return f"{first}.{last}{num}@{random.choice(_DOMAINS)}"

    elif dt == "username":
        first = random.choice(_FIRST_NAMES).lower()
        num   = random.randint(100, 9999)
        return f"{first}{num}"

    elif dt == "password":
        chars = string.ascii_letters + string.digits + "!@#$%"
        pwd   = (
            random.choice(string.ascii_uppercase) +
            random.choice(string.digits) +
            random.choice("!@#$%") +
            "".join(random.choices(chars, k=9))
        )
        return "".join(random.sample(pwd, len(pwd)))

    elif dt == "phone":
        return f"+1{random.randint(200,999)}{random.randint(1000000,9999999)}"

    elif dt == "birthday":
        year  = random.randint(1980, 2000)
        month = random.randint(1, 12)
        day   = random.randint(1, 28)
        return f"{month:02d}/{day:02d}/{year}"

    elif dt == "address":
        num    = random.randint(100, 9999)
        street = random.choice(["Main St", "Oak Ave", "Park Blvd", "Elm St", "Cedar Ln"])
        return f"{num} {street}"

    elif dt == "zip_code":
        return str(random.randint(10000, 99999))

    elif dt == "city":
        return random.choice(["New York", "Los Angeles", "Chicago", "Houston", "Phoenix"])

    return f"random_{data_type}_{random.randint(1000,9999)}"


def _type_text(text: str, interval: float = 0.03) -> str:
    """Types text at the current cursor position (full Unicode Bangla/Hindi/Emoji + ASCII)."""
    _ensure_pyautogui()
    text_s = str(text or "")
    if not text_s:
        return "Typed: (empty)"
    time.sleep(0.2)
    # PyAutoGUI's `typewrite` drops non-ASCII characters (Bangla, Hindi, Emoji).
    # Always use clipboard paste (`Ctrl+V`) whenever non-ASCII Unicode is present!
    if not text_s.isascii():
        if not _PYPERCLIP:
            return ("Could not type Unicode text: clipboard helper (pyperclip) "
                    "is unavailable, and keyboard typing drops non-ASCII "
                    "characters. Nothing was typed.")
        try:
            old_clip = None
            try:
                old_clip = pyperclip.paste()
            except Exception:
                old_clip = None
            pyperclip.copy(text_s)
            time.sleep(0.08)
            _pg().hotkey("ctrl", "v")
            time.sleep(0.15)
            if old_clip is not None:
                try:
                    pyperclip.copy(old_clip)
                except Exception:
                    pass
        except Exception as e:
            return f"Unicode typing via clipboard failed: {e}"
        return f"Typed: {text_s[:50]}{'...' if len(text_s) > 50 else ''}"
    _pg().typewrite(text_s, interval=interval)
    return f"Typed: {text_s[:50]}{'...' if len(text_s) > 50 else ''}"


def _click(x: int = None, y: int = None, button: str = "left",
           clicks: int = 1, image: str = None) -> str:
    """
    Clicks at coordinates or on a screen image.
    If image path given, locates it on screen and clicks.
    """
    if image and not _screen_capture_enabled():
        return "Image-based click blocked: enable PC screen capture in Settings → Privacy."
    _ensure_pyautogui()

    if image:
        try:
            loc = _pg().locateCenterOnScreen(image, confidence=0.8)
            if loc:
                _pg().click(loc.x, loc.y, button=button, clicks=clicks)
                return f"Clicked image: {image}"
            return f"Image not found on screen: {image}"
        except Exception as e:
            return f"Image click failed: {e}"

    if x is not None and y is not None:
        try:
            x, y = int(x), int(y)
        except (TypeError, ValueError):
            return f"Invalid click coordinates: ({x!r}, {y!r})"
        _pg().click(x, y, button=button, clicks=clicks)
        return f"Clicked ({x}, {y}) with {button} button"

    _pg().click(button=button, clicks=clicks)
    return "Clicked at current position"


_KEY_ALIASES = {
    "control": "ctrl", "ctl": "ctrl",
    "cmd": "winleft", "command": "winleft", "meta": "winleft",
    "super": "winleft", "windows": "winleft", "win": "winleft",
    "\u229e": "winleft", "option": "alt",
    "return": "enter", "escape": "esc", "spacebar": "space",
    "del": "delete", "pgup": "pageup", "pgdn": "pagedown",
    "caps": "capslock", "\\": "\\\\",
}


def _normalize_key(k) -> str:
    """Normalize an LLM-supplied key name to a pyautogui key name:
    lowercases and maps common aliases ("Ctrl", "Control", "Win", "⏎"...)."""
    s = str(k or "").strip().lower()
    return _KEY_ALIASES.get(s, s)


def _hotkey(*keys) -> str:
    """Presses a key combination. E.g. hotkey('ctrl', 'c')"""
    _ensure_pyautogui()
    norm = tuple(_normalize_key(k) for k in keys if str(k or "").strip())
    if not norm:
        return "Hotkey: (empty — nothing pressed)"
    _pg().hotkey(*norm)
    return f"Hotkey: {'+'.join(norm)}"


def _press(key: str) -> str:
    """Presses a single key (or a '+' combo, delegated to hotkey)."""
    _ensure_pyautogui()
    key_s = str(key or "").strip()
    if "+" in key_s:
        return _hotkey(*key_s.split("+"))
    norm = _normalize_key(key_s) or "enter"
    _pg().press(norm)
    return f"Pressed: {norm}"


def _scroll(direction: str = "down", amount: int = 3) -> str:
    """Scrolls in the specified direction with Windows WHEEL_DELTA (120/notch) + visual verification."""
    dir_norm = str(direction or "down").strip().lower()
    amt_raw = max(1, abs(int(amount or 3)))
    if dir_norm in ("up", "down"):
        try:
            from core.automation.browser_tab_manager import verified_scroll_viewport
            px_equiv = amt_raw * 180 if amt_raw <= 25 else amt_raw
            res_v = verified_scroll_viewport(direction=dir_norm, amount=px_equiv)
            if "Screen-Verified: Scrolled" in res_v:
                try:
                    from core.automation.task_supervisor import get_task_supervisor
                    get_task_supervisor().note_direct_scroll_executed()
                except Exception:
                    pass
            return res_v
        except Exception:
            pass
    _ensure_pyautogui()
    # On Windows, PyAutoGUI passes raw `dwData` to `mouse_event(MOUSEEVENTF_WHEEL)` where 1 notch = 120!
    win_scale = 120 if (os.name == "nt" and amt_raw <= 25) else 1
    clicks = (amt_raw * win_scale) if dir_norm in ("up", "right") else -(amt_raw * win_scale)
    if dir_norm in ("up", "down"):
        _pg().scroll(clicks)
    else:
        _pg().hscroll(clicks)
    return f"Scrolled {dir_norm} ({amt_raw} notches)"


def _move_mouse(x: int, y: int, duration: float = 0.3) -> str:
    """Moves mouse to coordinates."""
    _ensure_pyautogui()
    _pg().moveTo(x, y, duration=duration)
    return f"Mouse moved to ({x}, {y})"


def _drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.5) -> str:
    """Drags from (x1,y1) to (x2,y2)."""
    _ensure_pyautogui()
    _pg().drag(x1 - _pg().position()[0], y1 - _pg().position()[1])
    _pg().dragTo(x2, y2, duration=duration)
    return f"Dragged from ({x1},{y1}) to ({x2},{y2})"


def _clipboard_copy() -> str:
    """Gets current clipboard content."""
    if _PYPERCLIP:
        return pyperclip.paste()
    _hotkey("ctrl", "c")
    time.sleep(0.2)
    return "Copy keystroke sent (clipboard reading unavailable without pyperclip)"


def _clipboard_set(text: str) -> str:
    """Sets clipboard content and pastes it."""
    if _PYPERCLIP:
        pyperclip.copy(text)
        time.sleep(0.1)
        _hotkey("ctrl", "v")
        return f"Pasted: {text[:50]}"
    return "pyperclip not available"


def _screenshot(save_path: str = None) -> str:
    """Save a local screenshot only after explicit screen-capture opt-in."""
    if not _screen_capture_enabled():
        return "Screenshot blocked: enable PC screen capture in Settings → Privacy."
    _ensure_pyautogui()
    if not save_path:
        save_path = str(Path.home() / "Desktop" / "screenshot.png")
    img = _pg().screenshot()
    img.save(save_path)
    return f"Screenshot saved: {save_path}"


def _wait(seconds: float) -> str:
    """Waits for specified seconds."""
    time.sleep(seconds)
    return f"Waited {seconds}s"


def _wait_for_image(image_path: str, timeout: int = 10) -> str:
    """Wait for an image only after explicit screen-capture opt-in."""
    if not _screen_capture_enabled():
        return "Image search blocked: enable PC screen capture in Settings → Privacy."
    _ensure_pyautogui()
    start = time.time()
    while time.time() - start < timeout:
        try:
            loc = _pg().locateCenterOnScreen(image_path, confidence=0.8)
            if loc:
                return f"Image found at ({loc.x}, {loc.y})"
        except Exception:
            pass
        time.sleep(0.5)
    return f"Image not found within {timeout}s: {image_path}"


def _get_screen_size() -> str:
    """Returns current screen resolution."""
    _ensure_pyautogui()
    w, h = _pg().size()
    return f"{w}x{h}"


def _focus_window(title: str) -> str:
    """Brings a window to focus by title (Windows)."""
    if platform.system() == "Windows":
        try:
            # Single-quote the title and double any embedded quotes so a
            # malicious title can never break out of the PowerShell script.
            safe_title = title.replace("'", "''")
            script = f"(New-Object -ComObject WScript.Shell).AppActivate('{safe_title}')"
            run_hidden(
                ["powershell", "-NoProfile", "-Command", script],
                capture_output=True, timeout=5
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"Could not focus window: {e}"
    return "Window focus only supported on Windows"


def _list_windows() -> str:
    """Enumerates open top-level window titles (Windows)."""
    if platform.system() != "Windows":
        return "Window listing only supported on Windows"
    try:
        import ctypes
        user32 = ctypes.windll.user32
        titles = []
        skip = {"", "Program Manager", "Default IME"}

        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        @EnumWindowsProc
        def _enum(hwnd, _):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if title and title not in skip:
                titles.append(title)
            return True

        user32.EnumWindows(_enum, None)
        titles = list(dict.fromkeys(titles))
        return "Open windows: " + " | ".join(titles[:15]) if titles else "No windows detected."
    except Exception as e:
        return f"Could not list windows: {e}"


def _close_window(title: str = "") -> str:
    """Close a window by title, or the foreground window when no title is
    given (Windows WM_CLOSE; Linux wmctrl/xdotool best-effort). Never
    closes Sonu's own windows."""
    import os as _os

    want = str(title or "").strip()
    if platform.system() == "Windows":
        try:
            import ctypes

            user32 = ctypes.windll.user32
            my_pid = _os.getpid()
            WM_CLOSE = 0x0010
            found = []  # (hwnd, title)

            EnumWindowsProc = ctypes.WINFUNCTYPE(
                ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p
            )

            @EnumWindowsProc
            def _enum(hwnd, _):
                if not user32.IsWindowVisible(hwnd):
                    return True
                pid = ctypes.c_ulong(0)
                try:
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if pid.value == my_pid:
                        return True  # never close Sonu's own windows
                except Exception:
                    pass
                length = user32.GetWindowTextLengthW(hwnd)
                if length == 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                ttl = buf.value.strip()
                if ttl:
                    found.append((hwnd, ttl))
                return True

            user32.EnumWindows(_enum, None)
            target = None
            if want:
                wl = want.lower()
                for hwnd, ttl in found:
                    if ttl.lower() == wl:
                        target = (hwnd, ttl)
                        break
                if target is None:
                    for hwnd, ttl in found:
                        if wl in ttl.lower():
                            target = (hwnd, ttl)
                            break
                if target is None:
                    return f"No open window matches '{want}'. Open windows: " + (
                        " | ".join(ttl for _h, ttl in found[:10]) or "none"
                    )
            else:
                fg = user32.GetForegroundWindow()
                pid = ctypes.c_ulong(0)
                try:
                    user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
                except Exception:
                    pid.value = 0
                if not fg or pid.value == my_pid:
                    return ("No window title given and the foreground window is "
                            "Sonu itself — tell me which window to close.")
                length = user32.GetWindowTextLengthW(fg)
                buf = ctypes.create_unicode_buffer(length + 1) if length else None
                ttl = buf.value if buf and user32.GetWindowTextW(fg, buf, length + 1) else ""
                target = (fg, ttl.strip() or "foreground window")
            user32.PostMessageW(target[0], WM_CLOSE, 0, 0)
            return f"Close requested for window: {target[1]}"
        except Exception as e:
            return f"Could not close window: {e}"
    if platform.system() == "Linux":
        import shutil as _sh
        import subprocess as _sp

        try:
            if want and _sh.which("wmctrl"):
                r = _sp.run(["wmctrl", "-c", want], capture_output=True, timeout=5)
                if r.returncode == 0:
                    return f"Close requested for window: {want}"
            if want and _sh.which("xdotool"):
                r = _sp.run(
                    ["xdotool", "search", "--name", want, "windowclose"],
                    capture_output=True, timeout=5,
                )
                if r.returncode == 0:
                    return f"Close requested for window: {want}"
            return "window close by title needs wmctrl or xdotool on Linux."
        except Exception as e:
            return f"Could not close window: {e}"
    return "Closing a window by title is supported on Windows/Linux."


def _select_all() -> str:
    return _hotkey("ctrl", "a")


def _clear_field() -> str:
    """Selects all and deletes — clears an input field."""
    _hotkey("ctrl", "a")
    time.sleep(0.1)
    _press("delete")
    return "Field cleared"


def _smart_type(text: str, clear_first: bool = True) -> str:
    """
    Types text into the currently focused field.
    Optionally clears the field first.
    Uses clipboard for long text (faster, more reliable).
    """
    _ensure_pyautogui()

    if clear_first:
        _clear_field()
        time.sleep(0.1)

    # Clipboard for long text AND for any non-ASCII text (typewrite drops
    # Bangla/Hindi/emoji — a short "কেমন আছো?" must not go to typewrite).
    if (len(text) > 20 or not str(text).isascii()) and _PYPERCLIP:
        try:
            pyperclip.copy(text)
        except Exception as e:
            return f"Smart-type via clipboard failed: {e}"
        time.sleep(0.1)
        _pg().hotkey("ctrl", "v")
        return f"Smart-typed (clipboard): {text[:50]}"
    else:
        _pg().typewrite(text, interval=0.04)
        return f"Smart-typed: {text[:50]}"


def _analyze_screen_for_element(description: str) -> tuple[int, int] | None:
    """
    Takes a screenshot and asks Gemini to find the coordinates
    of a described element on screen. Returns (x, y) or None.
    """
    # Enforce both the local capture opt-in and the independent cloud-vision
    # permission before importing credentials, opening the screen, or calling Gemini.
    if not _screen_visual_analysis_enabled():
        return None
    try:
        from agent import _genai_compat as genai
        import io

        from api_keys import next_key
        api_key = next_key()

        genai.configure(api_key=api_key)
        model = genai.GenerativeModel("gemini-3.5-flash-lite")


        _ensure_pyautogui()
        w, h  = _pg().size()
        img   = _pg().screenshot()
        buf   = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)

        prompt = (
            f"This is a screenshot of a computer screen ({w}x{h} pixels). "
            f"Find the element: '{description}'. "
            f"Return ONLY: x,y (the center coordinates of the element). "
            f"If not found, return: NOT_FOUND"
        )

        response = model.generate_content([
            {"mime_type": "image/png", "data": buf.getvalue()},
            prompt
        ])

        text = response.text.strip()
        if "NOT_FOUND" in text:
            return None

        import re
        match = re.search(r"(\d+)\s*,\s*(\d+)", text)
        if match:
            return int(match.group(1)), int(match.group(2))

    except Exception as e:
        print(f"[ComputerControl] ⚠️ Screen analysis failed: {e}")

    return None

_SENSITIVE_PARAM_KEYS = {"text", "value", "password", "content", "message", "data"}


def _safe_params(parameters: dict) -> dict:
    """Return params with potentially sensitive values masked for console logs."""
    if not isinstance(parameters, dict):
        return {}
    out = {}
    for k, v in parameters.items():
        if isinstance(v, str) and k.lower() in _SENSITIVE_PARAM_KEYS and len(v) > 3:
            out[k] = v[:2] + "…"
        else:
            out[k] = v
    return out

def computer_control(
    parameters:     dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """
    Universal computer control action.

    Actions:
      type          : Type text at current cursor position
      smart_type    : Clear field + type (clipboard-based for long text)
      click         : Click at coordinates or on image
      double_click  : Double click
      right_click   : Right click
      hotkey / hotkeys : Key combination (e.g. ctrl+c)
      press         : Single key press
      scroll        : Scroll up/down/left/right
      move          : Move mouse to coordinates
      drag          : Drag from one point to another
      copy          : Get clipboard content
      paste         : Set and paste clipboard content
      screenshot    : Take a screenshot
      wait          : Wait N seconds
      wait_image    : Wait for image to appear on screen
      clear_field   : Select all + delete in current field
      focus_window  : Bring window to foreground
      screen_find   : AI-powered element finder — returns coordinates
      screen_click  : AI-powered element finder + click
      random_data   : Generate random data for forms
      user_data     : Get user's real data from memory
    """
    action = (parameters or {}).get("action", "").lower().strip()

    if not action:
        return "Please specify an action for computer_control, sir."

    if action in ("screen_find", "screen_click") and not _screen_visual_analysis_enabled():
        return "Screen analysis blocked: enable PC screen capture and Cloud vision in Settings → Privacy."

    if player:
        player.write_log(f"[Computer] {action}")

    print(f"[ComputerControl] ▶️ Action: {action}  Params: {_safe_params(parameters)}")

    try:
        if action == "type":
            text = parameters.get("text", "")
            return _type_text(text)

        elif action == "smart_type":
            text        = parameters.get("text", "")
            clear_first = parameters.get("clear_first", True)
            return _smart_type(text, clear_first=clear_first)

        elif action in ("click", "left_click"):
            return _click(
                x=parameters.get("x"),
                y=parameters.get("y"),
                button="left",
                clicks=1,
                image=parameters.get("image")
            )

        elif action == "double_click":
            return _click(
                x=parameters.get("x"),
                y=parameters.get("y"),
                button="left",
                clicks=2,
                image=parameters.get("image")
            )

        elif action == "right_click":
            return _click(
                x=parameters.get("x"),
                y=parameters.get("y"),
                button="right",
                clicks=1
            )

        elif action == "move":
            return _move_mouse(
                x=int(parameters.get("x", 0)),
                y=int(parameters.get("y", 0)),
                duration=float(parameters.get("duration", 0.3))
            )

        elif action == "drag":
            return _drag(
                x1=int(parameters.get("x1", 0)),
                y1=int(parameters.get("y1", 0)),
                x2=int(parameters.get("x2", 0)),
                y2=int(parameters.get("y2", 0))
            )

        elif action in ("hotkey", "hotkeys"):
            keys = (
                parameters.get("keys")
                or parameters.get("hotkey")
                or parameters.get("shortcut")
                or parameters.get("key")
                or parameters.get("value")
                or ""
            )
            if isinstance(keys, str):
                keys = [k.strip() for k in keys.replace(" ", "").split("+") if k.strip()]
            return _hotkey(*keys)

        elif action in ("press", "key"):
            return _press(parameters.get("key", "enter"))

        elif action == "scroll":
            return _scroll(
                direction=parameters.get("direction", "down"),
                amount=int(parameters.get("amount", 3))
            )

        elif action == "copy":
            return _clipboard_copy()

        elif action == "paste":
            return _clipboard_set(parameters.get("text", ""))

        elif action == "screenshot":
            return _screenshot(parameters.get("path"))

        elif action == "wait":
            return _wait(float(parameters.get("seconds", 1.0)))

        elif action == "wait_image":
            return _wait_for_image(
                parameters.get("image", ""),
                timeout=int(parameters.get("timeout", 10))
            )

        elif action == "clear_field":
            return _clear_field()

        elif action == "focus_window":
            return _focus_window(parameters.get("title", ""))

        elif action in ("list_windows", "windows", "what_is_open"):
            return _list_windows()

        elif action in ("close_window", "window_close", "close_app_window"):
            return _close_window(
                str(parameters.get("title", "") or parameters.get("text", "") or "")
            )

        elif action == "screen_size":
            return _get_screen_size()

        elif action == "screen_find":
            description = parameters.get("description", "")
            coords = _analyze_screen_for_element(description)
            if coords:
                return f"{coords[0]},{coords[1]}"
            return "NOT_FOUND"

        elif action == "screen_click":
            description = parameters.get("description", "")
            coords = _analyze_screen_for_element(description)
            if coords:
                time.sleep(0.2)
                _click(x=coords[0], y=coords[1])
                return f"Found and clicked: {description} at {coords}"
            return f"Could not find on screen: {description}"

        elif action == "random_data":
            data_type = parameters.get("type", "name")
            result    = generate_random_data(data_type)
            print(f"[ComputerControl] 🎲 Random {data_type} generated")
            return result

        elif action == "user_data":
            field   = parameters.get("field", "name")
            profile = _load_user_profile()
            value   = profile.get(field, "")
            if not value:
                value = generate_random_data(field)
                print(f"[ComputerControl] ⚠️ No user {field} in memory, generated random")
            return value

        else:
            return f"Unknown computer_control action: '{action}'"

    except Exception as e:
        print(f"[ComputerControl] ❌ Error: {e}")
        return f"computer_control failed: {e}"