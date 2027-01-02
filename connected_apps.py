"""connected_apps.py — Sonu AI Connected Apps & Native Messaging Engine.

Every connected app (WhatsApp, Telegram, Facebook, Messenger, Instagram,
Gmail, Google Home, LinkedIn, X, Discord + Google services) runs inside
Sonu's OWN native pywebview/WebView2 window (`core/media/native_window.py`)
--- never Chrome/Edge. Logins persist in Sonu's WebView2 profile.

Agent control (contact search, send/read/edit/delete messages, email via
Gmail web, Google Home toggling, publishing) drives those windows through
`_NativeAppClient` (`evaluate_js`), which mirrors the retired CDP client's
interface so every per-app DOM flow below keeps working unchanged:
Unicode-safe (বাংলা / हिन्दी / English / emoji) text injection, mouse/key
dispatch, live login verification, and window-crop QR capture for pairing
(`WhatsAppQRSession` / `TelegramQRSession`, zero Playwright binaries).
"""
from __future__ import annotations
from core.storage.paths import get_config_path, get_state_dir, get_user_data_dir

import base64
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlparse


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


CONFIG_PATH = get_config_path('connected_apps.json')

GOOGLE_SERVICES = (
    ("gmail",       "Gmail",           "https://mail.google.com/"),
    ("youtube",     "YouTube",         "https://www.youtube.com/"),
    ("drive",       "Google Drive",    "https://drive.google.com/"),
    ("calendar",    "Google Calendar", "https://calendar.google.com/"),
    ("google_home", "Google Home",     "https://home.google.com/"),
    ("maps",        "Google Maps",     "https://maps.google.com/"),
)

APP_CATALOG = {
    "google": {
        "label": "Google Account (All Services)",
        "login_url": "https://accounts.google.com/",
        "services": [s[0] for s in GOOGLE_SERVICES],
    },
    "whatsapp": {
        "label": "WhatsApp",
        "login_url": "https://web.whatsapp.com/",
    },
    "telegram": {
        "label": "Telegram",
        "login_url": "https://web.telegram.org/a/",
    },
    "facebook": {
        "label": "Facebook",
        "login_url": "https://www.facebook.com/",
    },
    "messenger": {
        "label": "Messenger",
        "login_url": "https://www.messenger.com/",
    },
    "instagram": {
        "label": "Instagram",
        "login_url": "https://www.instagram.com/",
    },
    "github": {
        "label": "GitHub",
        "login_url": "https://github.com/login",
    },
    "linkedin": {
        "label": "LinkedIn",
        "login_url": "https://www.linkedin.com/login",
    },
    "x": {
        "label": "X (Twitter)",
        "login_url": "https://x.com/login",
    },
    "discord": {
        "label": "Discord",
        "login_url": "https://discord.com/login",
    },
}

DEFAULT_STATE = {
    "google": {
        "connected": False,
        "email": "",
        "method": "",
        "updated_at": "",
        "services": ["gmail", "youtube", "drive", "calendar", "google_home", "maps"],
    },
    "whatsapp": {
        "connected": False,
        "phone": "",
        "method": "",
        "updated_at": "",
    },
    "telegram": {
        "connected": False,
        "phone": "",
        "username": "",
        "method": "",
        "updated_at": "",
    },
    "facebook": {"connected": False, "method": "", "updated_at": ""},
    "messenger": {"connected": False, "method": "", "updated_at": ""},
    "instagram": {"connected": False, "method": "", "updated_at": ""},
    "github": {"connected": False, "method": "", "updated_at": ""},
    "linkedin": {"connected": False, "method": "", "updated_at": ""},
    "x": {"connected": False, "method": "", "updated_at": ""},
    "discord": {"connected": False, "method": "", "updated_at": ""},
}

_NATIVE_APPS_LOCK = threading.Lock()  # serializes native app-window opens


def load_apps_state(path: Path | None = None) -> dict:
    p = Path(path or CONFIG_PATH)
    out = json.loads(json.dumps(DEFAULT_STATE))
    try:
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if k in out and isinstance(v, dict):
                        out[k].update(v)
    except Exception:
        pass
    try:
        import google_oauth
        if google_oauth.has_token():
            out["google"]["connected"] = True
            if not out["google"].get("method"):
                out["google"]["method"] = "oauth"
    except Exception:
        pass
    return out


def save_apps_state(state: dict, path: Path | None = None) -> dict:
    p = Path(path or CONFIG_PATH)
    merged = load_apps_state(p)
    if isinstance(state, dict):
        for k, v in state.items():
            if k in merged and isinstance(v, dict):
                merged[k].update(v)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print(f"[ConnectedApps] ⚠️ Save failed: {e}")
    return merged


def mark_app_connected(app_key: str, connected: bool = True,
                       method: str = "browser", **extra) -> dict:
    key = (app_key or "").strip().lower()
    if key not in DEFAULT_STATE:
        return load_apps_state()
    st = load_apps_state()
    patch = {
        "connected": bool(connected),
        "method": method if connected else "",
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S") if connected else "",
    }
    patch.update({k: v for k, v in extra.items() if v is not None})
    st[key].update(patch)
    return save_apps_state(st)


# ── Browser Discovery: Google Chrome FIRST -> Edge -> Default Fallback ───────

def find_chrome_exe() -> str | None:
    """Locate Google Chrome executable on Windows / macOS / Linux."""
    sys_name = platform.system()
    if sys_name == "Windows":
        try:
            import winreg
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for sub in (
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
                    r"SOFTWARE\Clients\StartMenuInternet\Google Chrome\shell\open\command",
                ):
                    try:
                        with winreg.OpenKey(hive, sub) as k:
                            val = str(winreg.QueryValue(k, None) or "").strip()
                            exe = val.strip('"').split('"')[0].split(" --")[0].strip()
                            if exe and Path(exe).exists():
                                return exe
                    except Exception:
                        continue
        except Exception:
            pass
        candidates = []
        for env_name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(env_name)
            if base:
                candidates.append(
                    os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
                )
        candidates.extend([
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ])
        for c in candidates:
            if c and Path(c).exists():
                return c
        w = shutil.which("chrome") or shutil.which("chrome.exe")
        if w and Path(w).exists():
            return w
        return None

    if sys_name == "Darwin":
        mac_chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        if Path(mac_chrome).exists():
            return mac_chrome
        return shutil.which("google-chrome")

    for name in ("google-chrome", "google-chrome-stable", "chromium-browser", "chromium"):
        w = shutil.which(name)
        if w:
            return w
    return None


class _NativeAppClient:
    """Drive one Sonu native app window via pywebview ``evaluate_js``.

    Drop-in replacement for the retired Chrome-DevTools ``_CDPClient``:
    same ``eval_js`` / ``call`` surface the per-app flows use, transported
    over the shared native-window manager instead of a websocket.
    """

    def __init__(self, token: str = "", timeout: float = 9.0):
        self.token = str(token or "")
        self.name = self.token.split(":", 1)[1] if ":" in self.token else self.token
        self.timeout = timeout

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def _mgr(self):
        from core.media.native_window import get_window_manager

        return get_window_manager()

    def eval_js(self, expression: str, await_promise: bool = True):
        try:
            ok, val = self._mgr().evaluate(self.name, expression)
            return val if ok else None
        except Exception:
            return None

    def call(self, method: str, params: dict | None = None) -> dict:
        params = params or {}
        try:
            if method == "Page.navigate":
                win = self._mgr().get_window(self.name)
                if win is not None:
                    win.load_url(str(params.get("url") or ""))
                return {}
            if method == "Page.bringToFront":
                self._mgr().focus(self.name)
                return {}
            if method == "Runtime.evaluate":
                return {"result": {"value": self.eval_js(str(params.get("expression") or ""))}}
            if method == "Input.insertText":
                txt = str(params.get("text") or "")
                self.eval_js(
                    "(() => { const el = document.activeElement; if (!el) return false;"
                    " try { return document.execCommand('insertText', false, "
                    + json.dumps(txt) + "); } catch (_) { return false; } })()"
                )
                return {}
            if method == "Input.dispatchKeyEvent":
                self._dispatch_key_js(params)
                return {}
            if method == "Input.dispatchMouseEvent":
                self._dispatch_mouse_js(params)
                return {}
            if method == "Page.captureScreenshot":
                return {"data": _capture_window_png_b64(self.name, params.get("clip"))}
            if method in ("Page.enable", "Runtime.enable", "DOM.enable"):
                return {}
        except Exception:
            return {}
        return {}

    def _dispatch_key_js(self, params: dict) -> None:
        ev_type = str(params.get("type") or "keyDown")
        js_type = {"rawKeyDown": "keydown", "keyDown": "keydown",
                   "keyUp": "keyup", "char": "keypress"}.get(ev_type, "keydown")
        mods = int(params.get("modifiers") or 0)
        key = str(params.get("key") or "")
        opts = (
            "{key: %s, code: %s, bubbles: true, cancelable: true,"
            " ctrlKey: %s, altKey: %s, shiftKey: %s, metaKey: %s}"
            % (
                json.dumps(key), json.dumps(str(params.get("code") or key)),
                "true" if mods & 2 else "false",
                "true" if mods & 1 else "false",
                "true" if mods & 8 else "false",
                "true" if mods & 4 else "false",
            )
        )
        self.eval_js(
            "(() => { const el = document.activeElement || document.body;"
            f" el.dispatchEvent(new KeyboardEvent({json.dumps(js_type)}, {opts}));"
            " return true; })()"
        )

    def _dispatch_mouse_js(self, params: dict) -> None:
        ev_type = str(params.get("type") or "mousePressed")
        x = float(params.get("x") or 0.0)
        y = float(params.get("y") or 0.0)
        type_map = {
            "mouseMoved": ["mousemove"], "mousePressed": ["mousedown"],
            "mouseReleased": ["mouseup", "click"], "mouseClicked": ["click"],
        }
        events = type_map.get(ev_type, ["click"])
        ev_js = ", ".join(json.dumps(e) for e in events)
        self.eval_js(
            "(() => { const el = document.elementFromPoint(%r, %r) || document.body;"
            " const o = {bubbles: true, cancelable: true, clientX: %r, clientY: %r, button: 0};"
            " for (const t of [%s]) el.dispatchEvent(new MouseEvent(t, o));"
            " return true; })()" % (x, y, x, y, ev_js)
        )


def _open_app_client(token: str, timeout: float = 9.0) -> _NativeAppClient:
    """Open the native client for a ``native:<window-name>`` token."""
    return _NativeAppClient(token, timeout=timeout)


def _window_client_origin(win) -> tuple[int, int]:
    """Screen coordinates of a pywebview window's web-content origin."""
    if sys.platform == "win32":
        try:
            import ctypes

            handle = getattr(getattr(win, "native", None), "Handle", None)
            if handle:

                class _RECT(ctypes.Structure):
                    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

                class _POINT(ctypes.Structure):
                    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

                rect = _RECT()
                if ctypes.windll.user32.GetClientRect(int(handle), ctypes.byref(rect)):

                    class _POINT(ctypes.Structure):
                        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

                    pt = _POINT(0, 0)
                    if ctypes.windll.user32.ClientToScreen(int(handle), ctypes.byref(pt)):
                        return int(pt.x), int(pt.y)
        except Exception:
            pass
    try:
        return int(getattr(win, "x", 0) or 0), int(getattr(win, "y", 0) or 0)
    except Exception:
        return 0, 0


def _capture_window_png_b64(name: str, clip: dict | None = None) -> str:
    """Screenshot a Sonu native window region (base64 PNG) — used for the
    WhatsApp/Telegram pairing QR preview. Best-effort; "" on failure."""
    try:
        from core.media.native_window import get_window_manager

        win = get_window_manager().get_window(name)
        if win is None:
            return ""
        ox, oy = _window_client_origin(win)
        # v3.0.0 DPI fix: clip coordinates are CSS pixels, but
        # mss/pyautogui grab PHYSICAL pixels. At 125%/150% display
        # scaling the unscaled crop landed offset + undersized — the
        # "broken QR" (cut-off modules). Scale CSS->physical by
        # (physical client width / CSS client width).
        _scale = 1.0
        try:
            if sys.platform == "win32":
                import ctypes

                _handle = getattr(getattr(win, "native", None), "Handle", None)
                _css_w = int(getattr(win, "width", 0) or 0)
                if _handle and _css_w > 0:
                    class _R(ctypes.Structure):
                        _fields_ = [("left", ctypes.c_long),
                                    ("top", ctypes.c_long),
                                    ("right", ctypes.c_long),
                                    ("bottom", ctypes.c_long)]

                    _rect = _R()
                    if ctypes.windll.user32.GetClientRect(
                            int(_handle), ctypes.byref(_rect)):
                        _phys_w = int(_rect.right - _rect.left)
                        if _phys_w > 0:
                            _scale = min(3.0, max(0.5, _phys_w / float(_css_w)))
        except Exception:
            _scale = 1.0
        if isinstance(clip, dict) and clip:
            cx = ox + int(float(clip.get("x") or 0) * _scale)
            cy = oy + int(float(clip.get("y") or 0) * _scale)
            cw = int(float(clip.get("width") or 0) * _scale)
            ch = int(float(clip.get("height") or 0) * _scale)
        else:
            cw = int(int(getattr(win, "width", 0) or 0) * _scale)
            ch = int(int(getattr(win, "height", 0) or 0) * _scale)
            cx, cy = ox, oy
        if cw <= 0 or ch <= 0:
            return ""
        png = None
        try:
            import mss

            with mss.mss() as sct:
                png = sct.grab({"left": cx, "top": cy, "width": cw, "height": ch}).png
        except Exception:
            png = None
        if not png:
            import io

            import pyautogui

            img = pyautogui.screenshot(region=(cx, cy, cw, ch))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            png = buf.getvalue()
        return base64.b64encode(png).decode("ascii") if png else ""
    except Exception:
        return ""


def _attach_media_via_file_dialog(cdp, file_path: str) -> bool:
    """Best-effort media attach for publish flows: real-click the composer's
    upload control (opens the OS file dialog), then type the file path.
    WebView2 cannot inject files into <input type=file> from JS, unlike CDP."""
    try:
        import pyautogui
    except Exception:
        return False
    try:
        pt = cdp.eval_js(
            '(() => {'
            ' const inp = document.querySelector(\'input[type="file"]\');'
            ' if (!inp) return null;'
            ' const host = inp.closest(\'label, button, [role="button"], div\') || inp;'
            " try { host.scrollIntoView({block: 'center'}); } catch (_) {}"
            ' const r = host.getBoundingClientRect();'
            ' if (r.width <= 0 || r.height <= 0) return null;'
            ' return {x: r.left + r.width / 2, y: r.top + r.height / 2};'
            '})()'
        )
        if not isinstance(pt, dict):
            return False
        from core.media.native_window import get_window_manager

        win = get_window_manager().get_window(getattr(cdp, "name", ""))
        ox, oy = _window_client_origin(win) if win is not None else (0, 0)
        pyautogui.click(ox + float(pt["x"]), oy + float(pt["y"]))
        time.sleep(0.7)
        pyautogui.write(str(file_path), interval=0.01)
        time.sleep(0.2)
        pyautogui.press("enter")
        time.sleep(0.8)
        return True
    except Exception:
        return False



# ── Universal Connected-Apps Title Branding (`Sonu AI Agent — <Page Name>`) ──
AGENT_BROWSER_TITLE_PREFIX = "Sonu AI Agent — "

_HOST_PAGE_LABELS = (
    ("web.whatsapp.com", "WhatsApp"),
    ("wa.me",            "WhatsApp"),
    ("web.telegram.org", "Telegram"),
    ("t.me",             "Telegram"),
    ("messenger.com",    "Messenger"),
    ("facebook.com",     "Facebook"),
    ("instagram.com",    "Instagram"),
    ("mail.google.com",  "Gmail"),
    ("drive.google.com", "Google Drive"),
    ("calendar.google.com", "Google Calendar"),
    ("home.google.com",  "Google Home"),
    ("maps.google.com",  "Google Maps"),
    ("google.com/maps",  "Google Maps"),
    ("accounts.google.com", "Google Account"),
    ("youtube.com",      "YouTube"),
    ("youtu.be",         "YouTube"),
    ("github.com",       "GitHub"),
    ("linkedin.com",     "LinkedIn"),
    ("x.com",            "X (Twitter)"),
    ("twitter.com",      "X (Twitter)"),
    ("discord.com",      "Discord"),
)
def resolve_connected_app_page_label(url: str) -> str:
    """Resolve a human-friendly Connected App page name from `url`."""
    low = (url or "").strip().lower()
    hostname = (urlparse(url or "").hostname or "").lower()
    for pat, lbl in _HOST_PAGE_LABELS:
        if "/" in pat:
            # Path-bearing pattern (e.g. "google.com/maps") — substring ok.
            if pat in low:
                return lbl
        elif _host_matches(hostname, pat):
            return lbl
    host = hostname.lstrip("www.")
    return host.split(".")[0].title() if host else "Connected App"


def is_sonu_agent_browser_window(title: str) -> bool:
    """Return True if a desktop/browser window title belongs to Sonu AI Agent's Connected Apps."""
    t = (title or "").strip().lower()
    return t.startswith("sonu ai agent —") or t.startswith("sonu ai agent -")


def _build_title_branding_js(fallback_label: str) -> str:
    fb = str(fallback_label or "Connected App").replace("\\", "\\\\").replace("'", "\\'")
    pfx = AGENT_BROWSER_TITLE_PREFIX.replace("\\", "\\\\").replace("'", "\\'")
    return (
        "(() => {"
        f" const PFX = '{pfx}';"
        f" const FB = '{fb}';"
        " const fixTitle = () => {"
        "   try {"
        "     let raw = String(document.title || '').trim();"
        "     if (raw.startsWith(PFX)) return;"
        "     raw = raw.replace(/^Sonu AI(?: Agent)?\\s*[—\\-]\\s*/i, '').trim();"
        "     if (!raw || /^https?:\\/\\//i.test(raw) || /^[a-z0-9.-]+\\.(com|org|net|io|me)(\\/.*)?$/i.test(raw)) {"
        "       raw = FB;"
        "     }"
        "     document.title = PFX + raw;"
        "   } catch (_e) {}"
        " };"
        " fixTitle();"
        " if (!window.__sonuTitleBranded) {"
        "   window.__sonuTitleBranded = true;"
        "   const attachObs = () => {"
        "     const target = document.querySelector('head') || document.documentElement;"
        "     if (!target) return;"
        "     const obs = new MutationObserver(() => fixTitle());"
        "     obs.observe(target, { subtree: true, childList: true, characterData: true });"
        "   };"
        "   if (document.readyState === 'loading') {"
        "     document.addEventListener('DOMContentLoaded', () => { fixTitle(); attachObs(); }, { once: true });"
        "   } else {"
        "     attachObs();"
        "   }"
        "   setInterval(fixTitle, 1800);"
        " }"
        "})()"
    )


def stamp_agent_browser_title(ws_or_cdp, url: str = "", fallback_label: str = "") -> bool:
    """Stamp the `Sonu AI Agent — <Page>` title (page document.title + label).

    Accepts a native client, a ``native:<name>`` token, or a window name.
    Never raises; returns True when the stamp was applied."""
    label = resolve_connected_app_page_label(url) if url else (fallback_label or "")
    title = f"{AGENT_BROWSER_TITLE_PREFIX}{label}" if label else ""
    try:
        if hasattr(ws_or_cdp, "eval_js"):
            if title:
                ws_or_cdp.eval_js("try { document.title = " + json.dumps(title) + "; } catch (_) {}")
            return True
        token = str(ws_or_cdp or "")
        if token.startswith("native:"):
            name = token.split(":", 1)[1]
        elif url:
            name = _native_window_name_for_url(url)
        else:
            name = token
        from core.media.native_window import get_window_manager

        mgr = get_window_manager()
        if not name or not mgr.is_open(name):
            return False
        if title:
            mgr.evaluate(name, "try { document.title = " + json.dumps(title) + "; } catch (_) {}")
        return True
    except Exception:
        return False



def _host_matches(hostname: str, host: str) -> bool:
    """Domain-boundary host match: ``x.com`` matches ``x.com`` and
    ``www.x.com`` but NOT ``phoenix.com`` / ``notx.com`` (raw substring
    matching misrouted those into the X app window)."""
    hostname = (hostname or "").strip().lower().rstrip(".")
    host = (host or "").strip().lower().rstrip(".")
    if not hostname or not host:
        return False
    return hostname == host or hostname.endswith("." + host)


def _native_window_name_for_url(url: str) -> str:
    """Window-registry name for a URL: the dedicated app id when the host
    matches, else a sanitized ``web_<host>`` name (reused per host)."""
    hostname = (urlparse(url or "").hostname or "").lower()
    best = None
    for aid, spec in DEDICATED_APPS.items():
        if spec.get("host") and _host_matches(hostname, spec["host"]):
            if best is None or len(spec["host"]) > len(DEDICATED_APPS[best]["host"]):
                best = aid
    if best:
        return best
    host = hostname or "web"
    return "web_" + re.sub(r"[^a-z0-9]+", "_", host).strip("_")


def _ensure_connected_browser(
    url: str,
    app_window: bool = False,
    background: bool = False,
) -> dict:
    """Open or reuse Sonu's OWN native app window for `url` --- never a
    system browser (user directive: every agent app is its own app).

    - `background=True` (messaging/reading/searching/publishing): the window
      is created hidden (or left unfocused) so nothing jumps in front of the
      user while the agent works.
    - `background=False` (explicit `open_app` / login / QR pairing): the
      window is shown and focused.
    """
    target = (url or "").strip()
    if not target.startswith(("http://", "https://")):
        return {"ok": False, "browser": "none", "cdp_port": 0,
                "error": f"Invalid URL: {target}"}
    name = _native_window_name_for_url(target)
    spec = DEDICATED_APPS.get(name) or {}
    label = spec.get("label") or resolve_connected_app_page_label(target)
    title = f"{label} • Sonu AI"
    try:
        from core.media.native_window import get_window_manager

        mgr = get_window_manager()
    except Exception as e:
        return {"ok": False, "browser": "none", "cdp_port": 0, "error": str(e)}
    with _NATIVE_APPS_LOCK:
        ok, err = mgr.open_window(
            name, target, title=title, width=1220, height=820,
            hidden=background, timeout=25.0,
        )
    if not ok:
        return {"ok": False, "browser": "none", "cdp_port": 0, "error": err}
    if not background:
        try:
            mgr.focus(name)
        except Exception:
            pass
    return {
        "ok": True,
        "browser": "Sonu Native App",
        "url": target,
        "app": name,
        "ws": f"native:{name}",
        "background": background,
    }



def open_in_chrome_or_default(url: str, app_window: bool = True, background: bool = False) -> dict:
    """Open `url` in Sonu's OWN native app window (never Chrome/Edge or the
    system default browser). The historical name is kept for callers/tests."""
    target = (url or "").strip()
    if not target.startswith(("http://", "https://")):
        return {"ok": False, "browser": "none", "error": f"Invalid URL: {target}"}
    res = _ensure_connected_browser(target, app_window=app_window, background=background)
    if res.get("ok"):
        return res
    return {"ok": False, "browser": "none",
            "error": res.get("error") or "Sonu app window could not start"}



def _find_or_open_app_ws(
    target_url: str,
    host_match: str,
    background: bool = True,
) -> tuple[str | None, str]:
    """Ensure Sonu's native app window for `target_url` is open (hidden in
    background by default!) and return its `native:<name>` token + label."""
    res = _ensure_connected_browser(target_url, app_window=not background, background=background)
    if not res.get("ok"):
        return None, "none"
    return str(res.get("ws") or ""), str(res.get("browser") or "Sonu Native App")



# ── Dedicated Isolated 8-App Registry (`Facebook`, `Instagram`, `WhatsApp`, `Messenger`, `Email`, `Google Home`, `LinkedIn`, `X`) ──

DEDICATED_APPS = {
    "facebook":    {"label": "Facebook",    "url": "https://www.facebook.com/",  "host": "facebook.com",    "state_key": "facebook"},
    "instagram":   {"label": "Instagram",   "url": "https://www.instagram.com/", "host": "instagram.com",   "state_key": "instagram"},
    "whatsapp":    {"label": "WhatsApp",    "url": "https://web.whatsapp.com/",  "host": "web.whatsapp.com","state_key": "whatsapp"},
    "telegram":    {"label": "Telegram",    "url": "https://web.telegram.org/a/","host": "web.telegram.org","state_key": "telegram"},
    "messenger":   {"label": "Messenger",   "url": "https://www.messenger.com/", "host": "messenger.com",   "state_key": "messenger"},
    "gmail":       {"label": "Email (Gmail)","url": "https://mail.google.com/",  "host": "mail.google.com", "state_key": "google"},
    "google_home": {"label": "Google Home", "url": "https://home.google.com/",   "host": "home.google.com", "state_key": "google"},
    "linkedin":    {"label": "LinkedIn",    "url": "https://www.linkedin.com/",  "host": "linkedin.com",    "state_key": "linkedin"},
    "twitter":     {"label": "X (Twitter)", "url": "https://x.com/",             "host": "x.com",           "state_key": "x"},
    "discord":     {"label": "Discord",     "url": "https://discord.com/channels/@me", "host": "discord.com", "state_key": "discord"},
}

_DEDICATED_APP_ALIASES = {
    "facebook": "facebook", "fb": "facebook",
    "instagram": "instagram", "insta": "instagram", "ig": "instagram",
    "whatsapp": "whatsapp", "wa": "whatsapp", "wp": "whatsapp", "wapp": "whatsapp",
    "telegram": "telegram", "tg": "telegram", "tele": "telegram", "টেলিগ্রাম": "telegram",
    "messenger": "messenger", "fb messenger": "messenger", "facebook messenger": "messenger", "fb_messenger": "messenger",
    "gmail": "gmail", "email": "gmail", "mail": "gmail", "google mail": "gmail",
    "google_home": "google_home", "google home": "google_home", "googlehome": "google_home", "smart home": "google_home",
    "linkedin": "linkedin",
    "x": "twitter", "twitter": "twitter", "x.com": "twitter",
    "discord": "discord", "ডিসকর্ড": "discord",
}
def resolve_dedicated_app_id(raw: str) -> str | None:
    return _DEDICATED_APP_ALIASES.get((raw or "").strip().lower())


def _apply_app_icon_safe(
    app_id: str | None,
    pid: int = 0,
    restore: bool = False,
    page_label: str = "",
) -> None:
    """Focus/stamp Sonu's native app window AND give it the app's own
    taskbar icon + separate taskbar button. Per-window AUMID +
    WM_SETICON work inside one process (v2.9.5) — every connected app
    (Facebook, WhatsApp, ...) must look like its own app, not Sonu."""
    if not app_id:
        return
    try:
        from core.media.native_window import get_window_manager

        mgr = get_window_manager()
        if not mgr.is_open(app_id):
            return
        if restore:
            mgr.focus(app_id)
        try:
            from core.ui.app_icons import apply_icon_to_hwnd
            _hw = mgr.window_hwnd(app_id)
            if _hw:
                apply_icon_to_hwnd(_hw, app_id)
        except Exception:
            pass
        spec = DEDICATED_APPS.get(app_id, {})
        lbl = page_label or spec.get("label", app_id)
        if lbl:
            stamp_agent_browser_title(f"native:{app_id}", "", lbl)
    except Exception:
        pass



def open_app(app_name: str, background: bool = False) -> tuple[bool, str]:
    """Open one of Sonu's Dedicated Connected Apps in its own native Sonu window."""
    app_id = resolve_dedicated_app_id(app_name)
    if not app_id:
        return False, f"Unknown dedicated app: {app_name}"
    spec = DEDICATED_APPS[app_id]
    res = _ensure_connected_browser(spec["url"], app_window=True, background=background)
    if res.get("ok"):
        mark_app_connected(spec["state_key"], True, method=res.get("browser", "Sonu Native App"))
        mode_s = "silently in background" if background else f"in dedicated {res.get('browser', 'Sonu Native App')} app window"
        return True, f"{spec['label']} ready ({mode_s})."
    return False, f"Could not launch dedicated {spec['label']} app."


def close_dedicated_app(app_name: str) -> tuple[bool, str]:
    """Close ONLY the specified Dedicated Connected App's own Sonu window
    (never touches any real browser)."""
    app_id = resolve_dedicated_app_id(app_name)
    if not app_id:
        return False, f"Unknown dedicated app: {app_name}"
    spec = DEDICATED_APPS[app_id]
    try:
        from core.media.native_window import get_window_manager

        mgr = get_window_manager()
    except Exception:
        return False, f"{spec['label']} is not currently open."
    if mgr.is_open(app_id) and mgr.close_window(app_id):
        return True, f"Closed dedicated {spec['label']} app."
    return False, f"{spec['label']} has no open window right now."



def _cdp_press_key(cdp, key: str = "Enter", vk: int = 13, modifiers: int = 0) -> None:
    """Dispatch a key press into the page via JS (works over the native
    evaluate_js transport). Editing keys get native in-page semantics:
    Ctrl+A selects all, Backspace deletes the selection."""
    ctrl = "true" if modifiers & 2 else "false"
    alt = "true" if modifiers & 1 else "false"
    shift = "true" if modifiers & 8 else "false"
    meta = "true" if modifiers & 4 else "false"
    cdp.eval_js(
        "(() => {"
        " const el = document.activeElement || document.body;"
        f" const k = {json.dumps(key)};"
        " const o = {key: k, code: k, bubbles: true, cancelable: true,"
        f" ctrlKey: {ctrl}, altKey: {alt}, shiftKey: {shift}, metaKey: {meta}}};"
        " try {"
        "  if ((o.ctrlKey || o.metaKey) && (k === 'a' || k === 'A')) { document.execCommand('selectAll', false, null); }"
        "  else if (k === 'Backspace') { document.execCommand('delete', false, null); }"
        " } catch (_) {}"
        " el.dispatchEvent(new KeyboardEvent('keydown', o));"
        " if (k === 'Enter') el.dispatchEvent(new KeyboardEvent('keypress', o));"
        " el.dispatchEvent(new KeyboardEvent('keyup', o));"
        " return true;"
        "})()"
    )



def _cdp_press_enter(cdp: _NativeAppClient) -> None:
    _cdp_press_key(cdp, "Enter", 13, 0)


def _cdp_click_xy(cdp, x: float, y: float) -> None:
    """Click at page coordinates via JS mouse events (native transport).

    Events are dispatched on the topmost element (which may be an icon
    inside the real button) with bubbles:true, so React/Lexical root
    delegation triggers exactly like a physical click."""
    cdp.eval_js(
        "(() => {"
        f" const x = {float(x)!r}, y = {float(y)!r};"
        " const el = document.elementFromPoint(x, y) || document.body;"
        " const o = {bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0};"
        " try { el.focus && el.focus(); } catch (_) {}"
        " el.dispatchEvent(new MouseEvent('mousedown', o));"
        " el.dispatchEvent(new MouseEvent('mouseup', o));"
        " el.dispatchEvent(new MouseEvent('click', o));"
        " return true;"
        "})()"
    )



# ── Cross-Script Bangla <-> English Phonetic Contact Matcher ─────────────────

_BN_PHONETIC_MAP = {
    "অ": "o", "আ": "a", "ই": "i", "ঈ": "i", "উ": "u", "ঊ": "u", "ঋ": "ri",
    "এ": "e", "ঐ": "oi", "ও": "o", "ঔ": "ou",
    "া": "a", "ি": "i", "ী": "i", "ু": "u", "ূ": "u", "ৃ": "ri",
    "ে": "e", "ৈ": "oi", "ো": "o", "ৌ": "ou", "্": "",
    "ক": "k", "খ": "kh", "গ": "g", "ঘ": "gh", "ঙ": "ng",
    "চ": "ch", "ছ": "ch", "জ": "j", "ঝ": "jh", "ঞ": "n",
    "ট": "t", "ঠ": "th", "ড": "d", "ঢ": "dh", "ণ": "n",
    "ত": "t", "থ": "th", "দ": "d", "ধ": "dh", "ন": "n",
    "প": "p", "ফ": "f", "ব": "b", "ভ": "bh", "ম": "m",
    "য": "j", "র": "r", "ল": "l", "শ": "sh", "ষ": "sh", "স": "s", "হ": "h",
    "ড়": "r", "ঢ়": "rh", "য়": "y", "ৎ": "t", "ং": "ng", "ঃ": "h", "ঁ": "",
}
def _phonetic_key(name: str) -> str:
    """Normalize Bangla or English contact names into a shared phonetic Latin key
    so 'মিলন মামা' <-> 'Milan Mama' and 'সুব্রত মামা' <-> 'Subroto momol' match!"""
    s = (name or "").strip().lower()
    if not s:
        return ""
    out: list[str] = []
    for ch in s:
        if ch in _BN_PHONETIC_MAP:
            out.append(_BN_PHONETIC_MAP[ch])
        elif ch.isalnum() or ch.isspace():
            out.append(ch)
        else:
            out.append(" ")
    latin = re.sub(r"\s+", " ", "".join(out)).strip()
    # Normalize common Bangla/South-Asian vowel & consonant equivalences
    latin = (
        latin.replace("bh", "b")
        .replace("v", "b")
        .replace("ph", "f")
        .replace("sh", "s")
        .replace("ee", "i")
        .replace("oo", "u")
        .replace("ou", "o")
    )
    return latin


def _fuzzy_contact_score(query: str, candidate: str) -> float:
    """Return similarity score in [0.0, 1.0] between a user's spoken/typed contact query
    and a real contact/thread title (supports Bangla, English, Banglish, fuzzy voice ASR)."""
    import difflib

    q_raw = (query or "").strip().lower()
    c_raw = (candidate or "").strip().lower()
    if not q_raw or not c_raw:
        return 0.0
    if q_raw == c_raw:
        return 1.0
    if q_raw in c_raw or c_raw in q_raw:
        return 0.93

    q_ph = _phonetic_key(q_raw)
    c_ph = _phonetic_key(c_raw)
    if q_ph and c_ph:
        if q_ph == c_ph:
            return 0.96
        q_ns = q_ph.replace(" ", "")
        c_ns = c_ph.replace(" ", "")
        if q_ns and c_ns and q_ns == c_ns:
            return 0.95
        if q_ph in c_ph or c_ph in q_ph or (len(q_ns) >= 4 and (q_ns in c_ns or c_ns in q_ns)):
            return 0.90
            return 0.90

    seq_raw = difflib.SequenceMatcher(None, q_raw, c_raw).ratio()
    seq_ph = difflib.SequenceMatcher(None, q_ph, c_ph).ratio() if (q_ph and c_ph) else 0.0

    # Token-wise bonus (e.g. "Subroto momol" vs "Subroto mama" -> first token exact match!)
    q_toks = (q_ph or q_raw).split()
    c_toks = (c_ph or c_raw).split()
    tok_score = 0.0
    if q_toks and c_toks:
        per_tok = []
        for qt in q_toks:
            best_t = max(difflib.SequenceMatcher(None, qt, ct).ratio() for ct in c_toks)
            per_tok.append(best_t)
        tok_score = sum(per_tok) / len(per_tok)
        if q_toks[0] == c_toks[0] and len(q_toks[0]) >= 3:
            tok_score = max(tok_score, 0.78)

    return round(max(seq_raw, seq_ph, tok_score), 4)


def _best_contact_match(query: str, candidates: list[dict], min_score: float = 0.62) -> dict | None:
    best_item = None
    best_sc = 0.0
    for item in candidates or []:
        title = str(item.get("title") or item.get("label") or "").strip()
        sc = _fuzzy_contact_score(query, title)
        if sc > best_sc:
            best_sc = sc
            best_item = item
    if best_item is not None and best_sc >= min_score:
        out = dict(best_item)
        out["match_score"] = best_sc
        return out
    return None


def _js_sq(s: str) -> str:
    """Encode string as a single-quoted JS string literal, preserving unescaped double quotes."""
    return "'" + str(s).replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n").replace("\r", "\\r") + "'"


def _cdp_insert_rich_text(
    cdp: _NativeAppClient,
    selector_css: str,
    text: str,
    clear_first: bool = False,
) -> dict:
    """Bulletproof 3-tier Unicode (বাংলা + English + Emoji) text injector for
    Meta Lexical (`WhatsApp Web`, `Messenger`, `Facebook`, `Instagram`) AND `Gmail`
    rich-text `contenteditable` / `<input>` / `<textarea>` editors!"""
    sel_js = _js_sq(selector_css)
    loc = cdp.eval_js(f"""
    (() => {{
      const els = Array.from(document.querySelectorAll({sel_js}));
      const el = els.find(e => {{
        const r = e.getBoundingClientRect();
        return r.width > 16 && r.height > 10;
      }});
      if (!el) return null;
      el.scrollIntoView({{block: 'center', inline: 'nearest'}});
      const r = el.getBoundingClientRect();
      el.focus();
      return {{
        x: r.left + Math.min(90, Math.max(18, r.width * 0.35)),
        y: r.top + r.height * 0.5,
        tag: (el.tagName || '').toLowerCase(),
        isCE: Boolean(el.isContentEditable)
      }};
    }})()
    """)
    if not isinstance(loc, dict):
        # Self-Healing DOM + Cloud Vision fallback when primary CSS selector changed
        try:
            from core.automation.self_healing_dom import heal_element_in_cdp
            cur_host = str(cdp.eval_js("location.hostname || ''") or "")
            intent_guess = "search" if "search" in selector_css.lower() else "composer"
            healed = heal_element_in_cdp(cdp, intent=intent_guess, domain=cur_host)
            if isinstance(healed, dict) and "x" in healed and "y" in healed:
                loc = healed
                if healed.get("selector"):
                    sel_js = _js_sq(str(healed["selector"]))
        except Exception:
            pass
    if not isinstance(loc, dict):
        return {"ok": False, "reason": "editor_not_found"}

    _cdp_click_xy(cdp, loc["x"], loc["y"])
    time.sleep(0.14)

    if clear_first:
        cdp.eval_js(f"""
        (() => {{
          const els = Array.from(document.querySelectorAll({sel_js}));
          const el = els.find(e => e.getBoundingClientRect().width > 16);
          if (!el) return;
          el.focus();
          if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') {{
            const setter = Object.getOwnPropertyDescriptor(
              el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype,
              'value'
            )?.set;
            if (setter) setter.call(el, ''); else el.value = '';
            el.dispatchEvent(new Event('input', {{bubbles: true}}));
          }} else {{
            const sel = window.getSelection();
            const range = document.createRange();
            range.selectNodeContents(el);
            sel.removeAllRanges();
            sel.addRange(range);
            document.execCommand('delete', false, null);
            el.dispatchEvent(new InputEvent('input', {{bubbles: true, inputType: 'deleteContentBackward'}}));
          }}
        }})()
        """)
        # Also send Ctrl+A + Backspace via CDP so Lexical clears internal state
        _cdp_press_key(cdp, "KeyA", 65, modifiers=2)
        _cdp_press_key(cdp, "Backspace", 8, modifiers=0)
        time.sleep(0.12)

    if not text:
        return {"ok": True, "actual": "", "x": loc["x"], "y": loc["y"]}

    # Tier 1: Synthetic ClipboardEvent('paste') + execCommand('insertText') (native Lexical & React support!)
    tier1 = cdp.eval_js(f"""
    (() => {{
      const txt = {json.dumps(text)};
      const els = Array.from(document.querySelectorAll({sel_js}));
      const el = els.find(e => e.getBoundingClientRect().width > 16);
      if (!el) return {{ok: false, val: ''}};
      el.focus();

      if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') {{
        const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
        const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
        if (setter) setter.call(el, txt); else el.value = txt;
        el.dispatchEvent(new InputEvent('input', {{bubbles: true, data: txt, inputType: 'insertText'}}));
        el.dispatchEvent(new Event('change', {{bubbles: true}}));
        return {{ok: (el.value || '').trim().length > 0, val: (el.value || '').trim()}};
      }}

      // Place caret inside active paragraph if Lexical rendered <p><br></p>
      const p = el.querySelector('p') || el;
      try {{
        const sel = window.getSelection();
        const range = document.createRange();
        range.selectNodeContents(p);
        range.collapse(false);
        sel.removeAllRanges();
        sel.addRange(range);
      }} catch (_) {{}}

      // Try Synthetic Paste first (Meta Lexical's primary Unicode & multiline handler)
      try {{
        const dt = new DataTransfer();
        dt.setData('text/plain', txt);
        const pev = new ClipboardEvent('paste', {{
          bubbles: true,
          cancelable: true,
          clipboardData: dt
        }});
        el.dispatchEvent(pev);
      }} catch (_) {{}}

      let cur = (el.innerText || el.textContent || '').replace(/\\u200b/g, '').trim();
      if (cur && cur.includes(txt.trim().slice(0, Math.min(8, txt.trim().length)))) {{
        return {{ok: true, val: cur, method: 'paste'}};
      }}

      // Fallback inside DOM: beforeinput + execCommand('insertText')
      try {{
        el.dispatchEvent(new InputEvent('beforeinput', {{
          bubbles: true, cancelable: true, inputType: 'insertText', data: txt
        }}));
        document.execCommand('insertText', false, txt);
      }} catch (_) {{}}

      cur = (el.innerText || el.textContent || '').replace(/\\u200b/g, '').trim();
      return {{
        ok: Boolean(cur && cur.includes(txt.trim().slice(0, Math.min(6, txt.trim().length)))),
        val: cur,
        method: 'execCommand'
      }};
    }})()
    """)
    if isinstance(tier1, dict) and tier1.get("ok"):
        return {"ok": True, "actual": tier1.get("val", ""), "x": loc["x"], "y": loc["y"], "method": tier1.get("method")}

    # Tier 2: Direct CDP Input.insertText after clicking exact center
    # Clear any partial residue from Tier 1 first so text is NEVER pasted twice!
    _cdp_click_xy(cdp, loc["x"], loc["y"])
    time.sleep(0.08)
    _cdp_press_key(cdp, "KeyA", 65, modifiers=2)
    _cdp_press_key(cdp, "Backspace", 8, modifiers=0)
    time.sleep(0.08)
    cdp.call("Input.insertText", {"text": text})
    time.sleep(0.22)
    actual_after = str(cdp.eval_js(f"""
    (() => {{
      const els = Array.from(document.querySelectorAll({sel_js}));
      const el = els.find(e => e.getBoundingClientRect().width > 16);
      if (!el) return '';
      if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') return (el.value || '').trim();
      return (el.innerText || el.textContent || '').replace(/\\u200b/g, '').trim();
    }})()
    """) or "")
    return {
        "ok": bool(actual_after),
        "actual": actual_after,
        "x": loc["x"],
        "y": loc["y"],
        "method": "cdp_insertText",
    }


def _cdp_send_and_verify(
    cdp: _NativeAppClient,
    composer_css: str,
    send_btn_css: str,
) -> bool:
    """Click the platform's Send button (or press Enter) and verify the composer clears."""
    time.sleep(0.22)
    btn_pt = cdp.eval_js(f"""
    (() => {{
      const cands = Array.from(document.querySelectorAll({json.dumps(send_btn_css)}));
      for (const node of cands) {{
        const btn = node.closest('button, [role="button"]') || node;
        const r = btn.getBoundingClientRect();
        if (r.width > 8 && r.height > 8) {{
          return {{x: r.left + r.width * 0.5, y: r.top + r.height * 0.5}};
        }}
      }}
      return null;
    }})()
    """)
    if not isinstance(btn_pt, dict):
        try:
            from core.automation.self_healing_dom import heal_element_in_cdp
            cur_host = str(cdp.eval_js("location.hostname || ''") or "")
            intent_guess = "post" if "post" in send_btn_css.lower() or "share" in send_btn_css.lower() else "send"
            healed_btn = heal_element_in_cdp(cdp, intent=intent_guess, domain=cur_host)
            if isinstance(healed_btn, dict) and "x" in healed_btn and "y" in healed_btn:
                btn_pt = {"x": healed_btn["x"], "y": healed_btn["y"]}
        except Exception:
            pass
    if isinstance(btn_pt, dict):
        _cdp_click_xy(cdp, btn_pt["x"], btn_pt["y"])
        time.sleep(0.25)
    else:
        _cdp_press_enter(cdp)
        time.sleep(0.25)

    for attempt in range(8):
        rem_raw = cdp.eval_js(f"""
        (() => {{
          const els = Array.from(document.querySelectorAll({json.dumps(composer_css)}));
          const el = els.find(e => e.getBoundingClientRect().width > 16);
          if (!el) return '';
          return (el.innerText || el.value || '').replace(/\\u200b/g, '').trim();
        }})()
        """)
        rem = rem_raw if isinstance(rem_raw, str) else ""
        if not rem:
            return True
        if attempt == 2:
            # Retry with JS .click() + Enter keystroke
            cdp.eval_js(f"""
            (() => {{
              const n = document.querySelector({json.dumps(send_btn_css)});
              if (n) (n.closest('button, [role="button"]') || n).click();
            }})()
            """)
            _cdp_press_enter(cdp)
        time.sleep(0.25)
    return False


def compose_topic_message(
    topic: str,
    recipient: str = "",
    platform_name: str = "whatsapp",
    language: str = "",
) -> tuple[str, str]:
    """Draft a natural Bangla (`bn`), Hindi (`hi`), or English (`en`) `(subject, message_body)`
    for a given `topic` and `recipient` via Social Agent's Google Gemini (Primary) <-> Groq API
    Dual Engine (`v1.9.3`), with instant deterministic fallback so messaging NEVER fails."""
    t_clean = (topic or "").strip()
    rec_clean = (recipient or "").strip()
    combined = f"{t_clean} {rec_clean}"
    has_bn = bool(re.search(r"[\u0980-\u09FF]", combined))
    has_hi = (not has_bn) and bool(re.search(r"[\u0900-\u097F]", combined))
    raw_lang = (language or "").strip().lower()
    if raw_lang in ("bn", "bangla", "bengali", "বাংলা") or raw_lang.startswith("bn"):
        lang = "bn"
    elif raw_lang in ("hi", "hindi", "হিন্দি", "हिन्दी", "हिंदी") or raw_lang.startswith("hi"):
        lang = "hi"
    elif raw_lang in ("en", "eng", "english") or raw_lang.startswith("en"):
        lang = "en"
    else:
        lang = "bn" if has_bn else ("hi" if has_hi else "en")
    is_email = (platform_name or "").strip().lower() in ("gmail", "email", "mail")

    if lang == "bn":
        lang_rule = (
            "Write STRICTLY in fluent natural Bengali script (বাংলা — e.g. প্রিয়, ভালোবাসা, কেমন আছো). "
            "CRITICAL: NEVER translate into Hindi Devanagari script (हिन्दी), even if the topic contains words like 'hi'! "
            "Include 1-2 natural, context-appropriate emojis by default."
        )
    elif lang == "hi":
        lang_rule = (
            "Write strictly in fluent natural Hindi (हिन्दी Devanagari script). "
            "Include 1-2 natural, context-appropriate emojis by default."
        )
    else:
        lang_rule = (
            "Write in clear, natural English. "
            "Include 1-2 natural, context-appropriate emojis by default."
        )

    sys_inst = (
        "You are Sonu AI's Intelligent Social Messaging Composer. "
        "Write ONLY as much as needed (proportional conciseness: 1 short sentence for quick updates, "
        "1-2 crisp sentences for normal chat, 2-4 sentences for emails). "
        "NEVER repeat the same sentence or idea twice, and NEVER pad unnecessary robotic greetings. "
        + lang_rule
        + (
            " Return JSON ONLY: {\"subject\": \"...\", \"body\": \"...\"}"
            if is_email
            else " Return ONLY the ready-to-send chat message text (no quotes, no markdown)."
        )
    )
    prompt = (
        f"Platform: {platform_name}\n"
        f"Recipient: {rec_clean or 'Friend'}\n"
        f"Target Language Code: {lang}\n"
        f"Topic / Instruction: {t_clean}\n"
    )
    from core.studio.social_agent import call_social_google_groq_llm, optimize_social_message_text

    try:
        raw = call_social_google_groq_llm(system=sys_inst, user=prompt).strip()
        if raw:
            if is_email:
                m = re.search(r"\{[\s\S]*\}", raw)
                if m:
                    obj = json.loads(m.group(0))
                    subj = str(obj.get("subject") or t_clean[:60]).strip()
                    body = str(obj.get("body") or "").strip()
                    has_deva_letters = bool(re.search(r"[\u0904-\u0939\u0958-\u0961]", body))
                    if body and not (lang == "bn" and has_deva_letters):
                        body = optimize_social_message_text(body, platform=platform_name, recipient=rec_clean, topic=t_clean)
                        return subj, body
            else:
                cleaned = raw.strip().strip('"').strip("'")
                has_deva_letters = bool(re.search(r"[\u0904-\u0939\u0958-\u0961]", cleaned))
                bn_valid = not (
                    lang == "bn" and (has_deva_letters or not re.search(r"[\u0980-\u09FF]", cleaned))
                )
                if cleaned and bn_valid:
                    cleaned = optimize_social_message_text(cleaned, platform=platform_name, recipient=rec_clean, topic=t_clean)
                    return (t_clean[:60] or "Message"), cleaned
    except Exception:
        pass

    # Deterministic smart fallback (zero network / zero quota needed — concise & emoji-enriched!)
    short_ping = len(t_clean.split()) <= 5
    if lang == "bn":
        topic_has_bn = bool(re.search(r"[\u0980-\u09FF]", t_clean))
        is_rom = any(w in t_clean.lower() for w in ("romantic", "love", "ভালোবাসা", "রোমান্টিক", "sweet", "gentle"))
        if topic_has_bn:
            if short_ping:
                prefix = f"{rec_clean}, " if rec_clean and not rec_clean.startswith("+") else ""
                body = f"{prefix}{t_clean}"
            else:
                greet = f"প্রিয় {rec_clean}," if rec_clean and not rec_clean.startswith("+") else "আসসালামু আলাইকুম / নমস্কার,"
                body = f"{greet} আশা করি ভালো আছেন। {t_clean}"
        elif is_rom:
            nm = f"প্রিয় {rec_clean}" if rec_clean and not rec_clean.startswith("+") else "প্রিয়"
            body = f"{nm}, তোমাকে অনেক ভালোবাসি! তোমার প্রতিটি মুহূর্ত সুন্দর ও আনন্দে কাটুক 💖✨"
        else:
            greet = f"প্রিয় {rec_clean}," if rec_clean and not rec_clean.startswith("+") else "হ্যালো,"
            body = f"{greet} আশা করি অনেক ভালো আছো 😊✨"
        subj = f"বার্তা: {t_clean[:48]}"
    elif lang.startswith("hi"):
        prefix = f"{rec_clean}, " if (short_ping and rec_clean and not rec_clean.startswith("+")) else (
            f"प्रिय {rec_clean}, आशा है आप कुशल हैं। " if rec_clean and not rec_clean.startswith("+") else "नमस्ते, "
        )
        body = f"{prefix}{t_clean}"
        subj = f"संदेश: {t_clean[:48]}"
    else:
        if short_ping and t_clean:
            prefix = f"Hi {rec_clean}, " if rec_clean and not rec_clean.startswith("+") else ""
            body = f"{prefix}{t_clean}"
        else:
            greet = f"Hi {rec_clean}," if rec_clean and not rec_clean.startswith("+") else "Hello,"
            body = f"{greet} hope you are doing well. {t_clean}"
        subj = t_clean[:55] or "Quick Update"
    body = optimize_social_message_text(body, platform=platform_name, recipient=rec_clean, topic=t_clean)
    return subj, body


# ── Real Automated Messaging & Reading Engine (WhatsApp · Messenger · FB · IG · Gmail) ───

def _wait_whatsapp_ready(cdp: _NativeAppClient, is_phone: bool = False) -> str:
    for _ in range(36):
        st_check = cdp.eval_js("""
        (() => {
          if (document.querySelector('canvas[aria-label*="Scan" i], div[data-ref] canvas')) return 'qr_needed';
          const popup = document.querySelector('[data-animate-modal-popup="true"], [role="dialog"]');
          if (popup && /invalid|not on whatsapp/i.test(popup.innerText || '')) return 'invalid_phone';
          if (document.querySelector('#main footer div[contenteditable="true"]')) return 'chat_ready';
          if (document.querySelector('#pane-side, [aria-label="Chat list"]')) return 'list_ready';
          return 'loading';
        })()
        """)
        if st_check in ("qr_needed", "invalid_phone", "chat_ready") or (not is_phone and st_check == "list_ready"):
            return str(st_check)
        time.sleep(0.5)
    return "loading"


def _open_whatsapp_contact_in_dom(cdp: _NativeAppClient, receiver: str) -> tuple[bool, str]:
    """Locate & open `receiver` in WhatsApp Web using visible chat list + search box
    with Bangla <-> English phonetic fuzzy matching."""
    def _collect_rows() -> list[dict]:
        rows = cdp.eval_js("""
        (() => {
          const out = [];
          const seen = new Set();
          const rowNodes = Array.from(document.querySelectorAll(
            '#pane-side [data-testid="cell-frame-container"], #pane-side [role="listitem"], #pane-side [role="row"], #pane-side [role="gridcell"], ' +
            '[data-testid*="search-result"], [role="listbox"] [role="option"], [role="listbox"] [role="row"]'
          ));
          const add = (node) => {
            if (!node) return;
            const r = node.getBoundingClientRect();
            if (r.width < 40 || r.height < 20) return;
            const titleNode = node.querySelector(
              '[data-testid="cell-frame-title"], span[title], [title], [dir="auto"]'
            );
            const lines = (node.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
            const title = (
              (titleNode && (titleNode.getAttribute('title') || titleNode.getAttribute('aria-label') || titleNode.innerText)) ||
              (node.getAttribute('aria-label') || '') || lines[0] || ''
            ).trim();
            if (!title || title.length > 90 || seen.has(title)) return;
            if (/^\\d{1,2}:\\d{2}\\s*(am|pm)?$/i.test(title) || /^(yesterday|today)$/i.test(title)) return;
            seen.add(title);
            out.push({title, label: title, x: r.left + r.width * 0.45, y: r.top + r.height * 0.5});
          };
          for (const node of rowNodes) add(node);
          // Older WhatsApp layouts expose only a title span rather than a row role.
          for (const span of document.querySelectorAll(
            '#pane-side span[title], #pane-side span[dir="auto"], #pane-side [role="row"] span[title]'
          )) add(span.closest('[data-testid="cell-frame-container"], [role="listitem"], [role="row"], div[tabindex="-1"]') || span);
          return out;
        })()
        """)
        if isinstance(rows, dict):
            return [rows]
        return rows if isinstance(rows, list) else []

    # Step A: Search box first (searches all 500+ contacts & exercises CDP Input.insertText),
    # with phonetic Bangla<->English fallback + visible sidebar fallback!
    hit = None
    search_sel = (
        '#side [contenteditable="true"][role="textbox"], #side div[contenteditable="true"], '
        '#pane-side [contenteditable="true"], input[aria-label*="Search" i], '
        '[aria-label*="Search input" i], div[contenteditable="true"][data-tab="3"]'
    )
    queries_to_try = [receiver.strip()]
    parts = receiver.strip().split()
    if len(parts) >= 2:
        for candidate in (parts[0], parts[-1]):
            if len(candidate) >= 3 and candidate not in queries_to_try:
                queries_to_try.append(candidate)
    if re.search(r"[\u0980-\u09FF]", receiver):
        ph_q = _phonetic_key(receiver)
        if ph_q and ph_q not in queries_to_try:
            queries_to_try.append(ph_q)

    for q_try in queries_to_try:
        ins = _cdp_insert_rich_text(cdp, search_sel, q_try, clear_first=True)
        if ins.get("ok"):
            for _ in range(8):
                time.sleep(0.25)
                hit = _best_contact_match(receiver, _collect_rows(), min_score=0.60)
                if hit is not None:
                    break
            if hit is not None:
                break
            # Clear prior text/results before trying another token or phonetic form.
            _cdp_press_key(cdp, "Escape", 27, modifiers=0)
            time.sleep(0.12)

    # Step B: If search returned no candidate, match only currently visible sidebar chats.
    if hit is None:
        _cdp_press_key(cdp, "Escape", 27, modifiers=0)
        time.sleep(0.25)
        hit = _best_contact_match(receiver, _collect_rows(), min_score=0.62)

    if hit is None:
        return False, (
            f"WhatsApp is connected, but no chat/contact matching '{receiver}' was found. "
            "Please check the contact's name or provide their mobile number."
        )

    _cdp_click_xy(cdp, hit["x"], hit["y"])
    matched_name = str(hit.get("title") or receiver)

    # Wait up to 5s for `#main footer` Lexical composer to mount
    for _ in range(16):
        time.sleep(0.3)
        ready = bool(cdp.eval_js("""
        (() => {
          const b = document.querySelector('#main footer div[contenteditable="true"]');
          return Boolean(b && b.getBoundingClientRect().width > 20);
        })()
        """))
        if ready:
            return True, matched_name
    return False, f"Clicked '{matched_name}', but WhatsApp chat composer did not open."


def _cdp_send_whatsapp_direct(cdp: _NativeAppClient, composer_sel: str, sent_text: str) -> bool:
    """Strictly send a DIRECT WhatsApp message — NEVER clicking Schedule, Attach (+),
    Event, Poll, Emoji, or Voice buttons!

    1. Dismisses any stray open menu/dialog outside `#main footer` composer.
    2. Focuses `#main footer div[contenteditable="true"][role="textbox"]` directly.
    3. Dispatches BOTH Lexical DOM `KeyboardEvent('keydown', key='Enter', keyCode=13)`
       and CDP `Input.dispatchKeyEvent` (`Enter`, `modifiers=0`) so WhatsApp Web sends
       immediately without touching any footer icon button.
    4. Only if text remains in the composer, clicks the verified right-hand Send icon
       inside `#main footer` while explicitly excluding `schedule`, `attach`, `plus`,
       `voice`, `ptt`, `mic`, `event`, `clock`, `calendar`, `emoji`, and `sticker`.
    """
    snippet = (sent_text or "").strip()[:28].lower()

    # Step 1: Close any stray schedule/attach popup menu if accidentally open, then focus composer
    cdp.eval_js(f"""
    (() => {{
      const stray = document.querySelector('[role="dialog"], [data-animate-modal-popup="true"], [role="application"] ul[role="menu"]');
      if (stray && /schedule|শিডিউল|event|poll|document|camera/i.test(stray.innerText || '')) {{
        const closeBtn = stray.querySelector('button[aria-label*="Close" i], span[data-icon*="x"]');
        if (closeBtn) (closeBtn.closest('button') || closeBtn).click();
      }}
      const comp = Array.from(document.querySelectorAll({json.dumps(composer_sel)})).find(
        e => e.getBoundingClientRect().width > 20
      );
      if (comp) {{
        comp.focus();
        const ev = new KeyboardEvent('keydown', {{
          key: 'Enter', code: 'Enter', keyCode: 13, which: 13,
          bubbles: true, cancelable: true
        }});
        comp.dispatchEvent(ev);
      }}
    }})()
    """)
    time.sleep(0.14)
    _cdp_press_enter(cdp)
    time.sleep(0.28)

    def _is_sent() -> bool:
        chk = cdp.eval_js(f"""
        (() => {{
          const comp = Array.from(document.querySelectorAll({json.dumps(composer_sel)})).find(
            e => e.getBoundingClientRect().width > 16
          );
          const rem = comp ? (comp.innerText || comp.textContent || '').replace(/\\u200b/g, '').trim() : '';
          if (!rem) return true;
          const sn = {json.dumps(snippet)};
          if (sn) {{
            const outs = Array.from(document.querySelectorAll('#main div.message-out'));
            const last = outs[outs.length - 1];
            if (last && (last.innerText || '').toLowerCase().includes(sn) && !rem.toLowerCase().includes(sn)) {{
              return true;
            }}
          }}
          return false;
        }})()
        """)
        return bool(chk)

    if _is_sent():
        return True

    # Step 2: Scoped right-hand Send button inside `#main footer` (strictly anti-schedule / anti-attach)
    btn_pt = cdp.eval_js(f"""
    (() => {{
      const footer = document.querySelector('#main footer');
      if (!footer) return null;
      const comp = Array.from(footer.querySelectorAll('div[contenteditable="true"]')).find(
        e => e.getBoundingClientRect().width > 20
      );
      const compRight = comp ? comp.getBoundingClientRect().right : 0;
      const forbidden = /schedule|শিডিউল|clock|calendar|time|timer|event|poll|attach|plus|voice|ptt|mic|audio|emoji|sticker|gif/i;
      const icons = Array.from(footer.querySelectorAll(
        'span[data-icon="send"], span[data-icon="wds-ic-send-filled"], span[data-icon="send-filled"], button[aria-label="Send"], button[aria-label="পাঠান"], button[aria-label="भेजें"]'
      ));
      for (const node of icons) {{
        const btn = node.closest('button, [role="button"]') || node;
        const meta = [
          btn.getAttribute('aria-label') || '',
          btn.getAttribute('title') || '',
          node.getAttribute('data-icon') || '',
          btn.innerText || ''
        ].join(' ');
        if (forbidden.test(meta)) continue;
        const r = btn.getBoundingClientRect();
        if (r.width > 8 && r.height > 8 && (compRight === 0 || r.left >= compRight - 28)) {{
          return {{x: r.left + r.width * 0.5, y: r.top + r.height * 0.5}};
        }}
      }}
      return null;
    }})()
    """)
    if isinstance(btn_pt, dict):
        _cdp_click_xy(cdp, btn_pt["x"], btn_pt["y"])
        time.sleep(0.30)

    for attempt in range(6):
        if _is_sent():
            return True
        if attempt == 2:
            cdp.eval_js(f"""
            (() => {{
              const comp = Array.from(document.querySelectorAll({json.dumps(composer_sel)})).find(
                e => e.getBoundingClientRect().width > 20
              );
              if (comp) comp.focus();
            }})()
            """)
            _cdp_press_enter(cdp)
        time.sleep(0.25)
    return _is_sent()


def _send_whatsapp_cdp(receiver: str, message: str) -> str:
    digits = normalize_phone(receiver)
    is_phone = len(digits) >= 8 and digits == re.sub(r"[\s+\-()]", "", receiver)
    nav_url = (
        f"https://web.whatsapp.com/send?phone={digits}&text={quote(message)}"
        if is_phone
        else "https://web.whatsapp.com/"
    )
    ws, b_lbl = _find_or_open_app_ws(nav_url, "web.whatsapp.com")
    if not ws:
        return "Could not connect to Sonu's WhatsApp app window."

    composer_sel = '#main footer div[contenteditable="true"][role="textbox"], #main footer div[contenteditable="true"]'

    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cur_url = str(cdp.eval_js("location.href") or "")
        if is_phone or "web.whatsapp.com" not in cur_url:
            cdp.call("Page.navigate", {"url": nav_url})

        state = _wait_whatsapp_ready(cdp, is_phone=is_phone)
        if state == "qr_needed":
            mark_app_connected("whatsapp", False)
            return (
                f"WhatsApp Web is open in {b_lbl}, but you need to scan the QR code once "
                "with your phone (WhatsApp → Linked Devices → Link a Device). After scanning once, "
                "Sonu will send messages automatically!"
            )
        if state == "invalid_phone":
            return f"Phone number +{digits} is not registered on WhatsApp."
        if state == "loading":
            return f"WhatsApp Web is still syncing in {b_lbl} — please wait a few seconds and try again."

        if is_phone and state == "chat_ready":
            time.sleep(0.45)
            has_txt = bool(cdp.eval_js(f"""
            (() => {{
              const b = document.querySelector({json.dumps(composer_sel)});
              return Boolean(b && (b.innerText || '').replace(/\\u200b/g, '').trim().length > 0);
            }})()
            """))
            if not has_txt:
                _cdp_insert_rich_text(cdp, composer_sel, message, clear_first=True)
            sent_ok = _cdp_send_whatsapp_direct(cdp, composer_sel, message)
            mark_app_connected("whatsapp", True, method=f"cdp:{b_lbl}", phone=digits)
            if sent_ok:
                return f"Message sent to +{digits} via WhatsApp."
            return f"Typed direct message to +{digits} in WhatsApp — press Enter to confirm if still unsent."

        ok_open, matched_or_err = _open_whatsapp_contact_in_dom(cdp, receiver)
        if not ok_open:
            return matched_or_err

        ins = _cdp_insert_rich_text(cdp, composer_sel, message, clear_first=True)
        if not ins.get("ok"):
            return f"Opened WhatsApp chat with '{matched_or_err}', but could not insert text into composer."

        sent_ok = _cdp_send_whatsapp_direct(cdp, composer_sel, message)
        mark_app_connected("whatsapp", True, method=f"cdp:{b_lbl}")
        if sent_ok:
            return f"Message sent to {matched_or_err} via WhatsApp: \"{message[:80]}\""
        return f"Typed message in WhatsApp chat with {matched_or_err} — press Enter to confirm if still unsent."


def _read_whatsapp_cdp(contact: str = "", limit: int = 10) -> str:
    ws, b_lbl = _find_or_open_app_ws("https://web.whatsapp.com/", "web.whatsapp.com")
    if not ws:
        return "Could not connect to Sonu's WhatsApp app window."

    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cur_url = str(cdp.eval_js("location.href") or "")
        if "web.whatsapp.com" not in cur_url:
            cdp.call("Page.navigate", {"url": "https://web.whatsapp.com/"})

        state = _wait_whatsapp_ready(cdp, is_phone=False)
        if state == "qr_needed":
            return f"WhatsApp Web in {b_lbl} needs a one-time QR scan before reading messages."
        if state == "loading":
            return f"WhatsApp Web is still loading in {b_lbl} — try again in a few seconds."

        mark_app_connected("whatsapp", True, method=f"cdp:{b_lbl}")

        if not (contact or "").strip():
            # Summarize unread & recent chats from sidebar
            chats = cdp.eval_js(f"""
            (() => {{
              const rows = Array.from(document.querySelectorAll('#pane-side [role="listitem"], #pane-side [role="row"]'));
              const out = [];
              for (const r of rows.slice(0, {int(max(5, min(limit, 20)))})) {{
                const tEl = r.querySelector('span[title]');
                const name = tEl ? (tEl.getAttribute('title') || tEl.innerText || '').trim() : '';
                if (!name) continue;
                const unreadEl = r.querySelector('[aria-label*="unread message" i]');
                const unread = unreadEl ? (unreadEl.getAttribute('aria-label') || unreadEl.innerText || 'unread') : '';
                const lines = (r.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
                const preview = lines.filter(l => l !== name && !/^\\d{{1,2}}:\\d{{2}}/.test(l)).slice(-1)[0] || '';
                out.push({{name, unread, preview: preview.slice(0, 120)}});
              }}
              return out;
            }})()
            """) or []
            if not chats:
                return "WhatsApp is connected, no chat rows visible right now."
            lines = ["WhatsApp Recent & Unread Chats:"]
            for idx, ch in enumerate(chats, 1):
                ub = f" [🔔 {ch['unread']}]" if ch.get("unread") else ""
                lines.append(f"  {idx}. {ch['name']}{ub} — {ch.get('preview') or '(media/call)'}")
            return "\n".join(lines)

        ok_open, matched_or_err = _open_whatsapp_contact_in_dom(cdp, contact)
        if not ok_open:
            return matched_or_err
        time.sleep(0.55)
        msgs = cdp.eval_js(f"""
        (() => {{
          const nodes = Array.from(document.querySelectorAll('#main div.message-in, #main div.message-out, #main [role="row"]'));
          const items = [];
          for (const n of nodes) {{
            const isOut = n.classList.contains('message-out') || Boolean(n.querySelector('.message-out'));
            const isIn = n.classList.contains('message-in') || Boolean(n.querySelector('.message-in'));
            const pre = n.querySelector('[data-pre-plain-text]')?.getAttribute('data-pre-plain-text') || '';
            const txtEls = Array.from(n.querySelectorAll('span.selectable-text'));
            let txt = txtEls.map(e => (e.innerText || '').trim()).filter(Boolean).join(' ');
            if (!txt) {{
              const raw = (n.innerText || '').replace(/\\s+/g, ' ').trim();
              if (/missed.*call|voice call|video call/i.test(raw)) txt = '[Call Notice] ' + raw.slice(0, 90);
            }}
            if (!txt) continue;
            const sender = isOut ? 'You' : (isIn ? 'Contact' : (pre || 'Chat'));
            items.push({{sender, pre: pre.trim(), text: txt.slice(0, 320)}});
          }}
          return items.slice(-{int(max(3, min(limit, 25)))});
        }})()
        """) or []
        if not msgs:
            return f"Opened WhatsApp chat with '{matched_or_err}', no text messages found in view."
        lines = [f"WhatsApp Conversation with {matched_or_err} (last {len(msgs)} messages):"]
        for m in msgs:
            who = "You" if m.get("sender") == "You" else matched_or_err
            meta = f" {m['pre']}" if m.get("pre") else ""
            lines.append(f"  • [{who}]{meta}: {m['text']}")
        return "\n".join(lines)


def _send_messenger_or_fb_cdp(receiver: str, message: str, via_label: str = "Messenger") -> str:
    target_home = "https://www.facebook.com/messages/" if "facebook" in via_label.lower() else "https://www.messenger.com/"
    host_key = "facebook.com" if "facebook" in via_label.lower() else "messenger.com"
    ws, b_lbl = _find_or_open_app_ws(target_home, host_key)
    if not ws:
        # Fallback to messenger.com if facebook tab wasn't open
        ws, b_lbl = _find_or_open_app_ws("https://www.messenger.com/", "messenger.com")
    if not ws:
        return f"Could not open {via_label} in Sonu's app window."

    composer_sel = 'div[role="textbox"][contenteditable="true"], [aria-label*="Message" i][contenteditable="true"]'
    send_btn_sel = '[aria-label*="Press enter to send" i], [aria-label="Send" i]'

    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cur_url = str(cdp.eval_js("location.href") or "")
        if "messenger.com" not in cur_url and "facebook.com/messages" not in cur_url:
            cdp.call("Page.navigate", {"url": target_home})

        state = "loading"
        for _ in range(28):
            st_check = cdp.eval_js("""
            (() => {
              if (document.querySelector('input[name="email"], input[name="pass"], button[name="login"]')) return 'login_needed';
              if (document.querySelector('input[type="search"], input[placeholder*="Search" i], input[aria-label*="Search" i], [aria-label*="Chats" i], a[href*="/t/"]')) return 'ready';
              return 'loading';
            })()
            """)
            if st_check in ("login_needed", "ready"):
                state = st_check
                break
            time.sleep(0.45)

        if state == "login_needed":
            mark_app_connected("messenger", False)
            return (
                f"{via_label} login page is open in {b_lbl} — please sign into your Facebook/Messenger "
                "account once in that window. Sonu will remember your login permanently and send messages automatically!"
            )
        if state != "ready":
            return f"{via_label} is still loading in {b_lbl} — please try again in a moment."

        # Check visible sidebar threads first via phonetic fuzzy matcher, then search input
        def _collect_fb_threads() -> list[dict]:
            rows = cdp.eval_js("""
            (() => {
              const cands = Array.from(document.querySelectorAll('[role="listbox"] a[href*="/t/"], [role="listbox"] [role="option"], a[href*="/t/"]'));
              const out = [];
              for (const el of cands) {
                const r = el.getBoundingClientRect();
                if (r.width < 30 || r.height < 18) continue;
                const label = ((el.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean)[0] || '').slice(0, 90);
                if (!label) continue;
                const href = el.getAttribute('href') || (el.querySelector('a') && el.querySelector('a').getAttribute('href')) || '';
                out.push({title: label, label, href, x: r.left + r.width * 0.5, y: r.top + r.height * 0.5});
              }
              return out;
            })()
            """)
            if isinstance(rows, dict):
                return [rows]
            return rows if isinstance(rows, list) else []

        pick = None
        search_sel = 'input[type="search"], input[placeholder*="Search" i], input[aria-label*="Search" i]'
        ins_s = _cdp_insert_rich_text(cdp, search_sel, receiver, clear_first=True)
        if ins_s.get("ok"):
            time.sleep(1.45)
            pick = _best_contact_match(receiver, _collect_fb_threads(), min_score=0.58)
        if pick is None:
            _cdp_press_key(cdp, "Escape", 27, modifiers=0)
            time.sleep(0.2)
            pick = _best_contact_match(receiver, _collect_fb_threads(), min_score=0.62)

        if not isinstance(pick, dict):
            return f"Connected to {via_label}, but couldn't find a contact matching '{receiver}'."

        if pick.get("href") and "/t/" in str(pick["href"]):
            href = str(pick["href"])
            base_host = "https://www.facebook.com" if "facebook.com" in str(cdp.eval_js("location.href") or "") else "https://www.messenger.com"
            full = href if href.startswith("http") else f"{base_host}{href}"
            cdp.call("Page.navigate", {"url": full})
        else:
            _cdp_click_xy(cdp, pick["x"], pick["y"])

        for _ in range(18):
            time.sleep(0.35)
            ready = bool(cdp.eval_js(f"""
            (() => {{
              const b = document.querySelector({_js_sq(composer_sel)});
              return Boolean(b && b.getBoundingClientRect().width > 20);
            }})()
            """))
            if ready:
                break

        ins = _cdp_insert_rich_text(cdp, composer_sel, message, clear_first=True)
        if not ins.get("ok"):
            return f"Opened {via_label} conversation with '{pick.get('label') or receiver}', but composer was not ready."

        _cdp_send_and_verify(cdp, composer_sel, send_btn_sel)
        mark_app_connected("messenger", True, method=f"cdp:{b_lbl}")
        mark_app_connected("facebook", True, method=f"cdp:{b_lbl}")
        return f"Message sent to {pick.get('label') or receiver} via {via_label}: \"{message[:80]}\""


def _read_messenger_or_fb_cdp(contact: str = "", limit: int = 10, via_label: str = "Messenger") -> str:
    target_home = "https://www.facebook.com/messages/" if "facebook" in via_label.lower() else "https://www.messenger.com/"
    host_key = "facebook.com" if "facebook" in via_label.lower() else "messenger.com"
    ws, b_lbl = _find_or_open_app_ws(target_home, host_key)
    if not ws:
        return f"Could not open {via_label} in Sonu's app window."

    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cur_url = str(cdp.eval_js("location.href") or "")
        if "messenger.com" not in cur_url and "facebook.com/messages" not in cur_url:
            cdp.call("Page.navigate", {"url": target_home})
            time.sleep(2.2)

        if bool(cdp.eval_js("Boolean(document.querySelector('input[name=\"email\"], input[name=\"pass\"]'))")):
            return f"{via_label} requires login in {b_lbl} once before reading messages."

        if not (contact or "").strip():
            threads = cdp.eval_js(f"""
            (() => {{
              const links = Array.from(document.querySelectorAll('a[href*="/t/"]'));
              const out = [];
              const seen = new Set();
              for (const a of links) {{
                const lines = (a.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
                if (!lines.length) continue;
                const name = lines[0];
                if (seen.has(name)) continue;
                seen.add(name);
                out.push({{name, snippet: lines.slice(1).join(' · ').slice(0, 120)}});
                if (out.length >= {int(max(5, min(limit, 15)))}) break;
              }}
              return out;
            }})()
            """) or []
            if not threads:
                return f"{via_label} is open, no recent conversation threads visible yet."
            lines = [f"{via_label} Recent Conversations:"]
            for idx, t in enumerate(threads, 1):
                lines.append(f"  {idx}. {t['name']} — {t.get('snippet') or '(open to view)'}")
            return "\n".join(lines)

        # Search & open contact thread, then extract messages from [role="main"]
        search_sel = 'input[type="search"], input[placeholder*="Search" i], input[aria-label*="Search" i]'
        _cdp_insert_rich_text(cdp, search_sel, contact, clear_first=True)
        time.sleep(1.5)
        cands = cdp.eval_js("""
        (() => Array.from(document.querySelectorAll('[role="listbox"] a[href*="/t/"], a[href*="/t/"]')).map(el => ({
          title: ((el.innerText || '').split('\\n').filter(Boolean)[0] || '').trim(),
          href: el.getAttribute('href') || ''
        })).filter(x => x.title))()
        """) or []
        hit = _best_contact_match(contact, cands, min_score=0.58)
        if not hit:
            return f"Could not find {via_label} contact matching '{contact}'."
        if hit.get("href"):
            base_host = "https://www.facebook.com" if "facebook.com" in str(cdp.eval_js("location.href") or "") else "https://www.messenger.com"
            full = hit["href"] if str(hit["href"]).startswith("http") else f"{base_host}{hit['href']}"
            cdp.call("Page.navigate", {"url": full})
            time.sleep(1.8)

        msgs = cdp.eval_js(f"""
        (() => {{
          const main = document.querySelector('[role="main"]') || document.body;
          const bubbles = Array.from(main.querySelectorAll('div[dir="auto"]'));
          const texts = [];
          for (const b of bubbles) {{
            if (b.closest('[role="textbox"]')) continue;
            const t = (b.innerText || '').trim();
            if (t && t.length <= 400 && texts[texts.length - 1] !== t) texts.push(t);
          }}
          return texts.slice(-{int(max(4, min(limit, 20)))});
        }})()
        """) or []
        if not msgs:
            return f"Opened {via_label} chat with '{hit['title']}', no readable messages visible yet."
        return f"{via_label} Messages with {hit['title']}:\n" + "\n".join(f"  • {m}" for m in msgs)


def _send_instagram_cdp(receiver: str, message: str) -> str:
    ws, b_lbl = _find_or_open_app_ws("https://www.instagram.com/direct/new/", "instagram.com")
    if not ws:
        return "Could not open Instagram in Sonu's app window."

    composer_sel = 'div[role="textbox"][contenteditable="true"], textarea[placeholder*="Message" i]'
    send_btn_sel = 'div[role="button"], button'

    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cdp.call("Page.navigate", {"url": "https://www.instagram.com/direct/new/"})

        state = "loading"
        for _ in range(24):
            st_check = cdp.eval_js("""
            (() => {
              if (document.querySelector('input[name="username"], input[name="password"]')) return 'login_needed';
              if (document.querySelector('input[name="queryBox"], input[placeholder*="Search" i]')) return 'ready';
              return 'loading';
            })()
            """)
            if st_check in ("login_needed", "ready"):
                state = st_check
                break
            time.sleep(0.45)

        if state == "login_needed":
            mark_app_connected("instagram", False)
            return f"Instagram login page is open in {b_lbl} — please sign in once so Sonu can send DMs."
        if state != "ready":
            return f"Instagram Direct is still loading in {b_lbl} — please try again shortly."

        _cdp_insert_rich_text(cdp, 'input[name="queryBox"], input[placeholder*="Search" i]', receiver, clear_first=True)
        time.sleep(1.6)

        picked = cdp.eval_js(f"""
        (() => {{
          const want = {json.dumps(receiver.lower().strip())};
          const rows = Array.from(document.querySelectorAll('[role="dialog"] [role="button"], [role="button"]'));
          const hit = rows.find(r => (r.innerText || '').toLowerCase().includes(want));
          if (!hit) return false;
          hit.click();
          const nextBtn = Array.from(document.querySelectorAll('[role="dialog"] div[role="button"], button'))
            .find(b => /^(chat|next)$/i.test((b.innerText || '').trim()));
          if (nextBtn) setTimeout(() => nextBtn.click(), 350);
          return true;
        }})()
        """)
        if not picked:
            return f"Instagram Direct is open, but user '{receiver}' was not found."

        time.sleep(1.6)
        ins = _cdp_insert_rich_text(cdp, composer_sel, message, clear_first=True)
        if ins.get("ok"):
            _cdp_press_enter(cdp)
            mark_app_connected("instagram", True, method=f"cdp:{b_lbl}")
            return f"Message sent to {receiver} via Instagram: \"{message[:80]}\""
        return f"Opened Instagram Direct chat for {receiver}."


def _read_instagram_cdp(contact: str = "", limit: int = 10) -> str:
    ws, b_lbl = _find_or_open_app_ws("https://www.instagram.com/direct/inbox/", "instagram.com")
    if not ws:
        return "Could not open Instagram Direct in Sonu's app window."
    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        if "instagram.com/direct" not in str(cdp.eval_js("location.href") or ""):
            cdp.call("Page.navigate", {"url": "https://www.instagram.com/direct/inbox/"})
            time.sleep(2.2)
        if bool(cdp.eval_js("Boolean(document.querySelector('input[name=\"username\"], input[name=\"password\"]'))")):
            mark_app_connected("instagram", False)
            return f"Instagram requires login in {b_lbl} once before reading DMs."
        mark_app_connected("instagram", True, method=f"cdp:{b_lbl}")
        if (contact or "").strip():
            rows = cdp.eval_js("""
            (() => Array.from(document.querySelectorAll('[role="listitem"], [role="button"]')).map(el => {
              const r = el.getBoundingClientRect();
              const title = ((el.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean)[0] || '');
              return {title, x: r.left + r.width * 0.5, y: r.top + r.height * 0.5, w: r.width};
            }).filter(x => x.title && x.w > 80))()
            """) or []
            hit = _best_contact_match(contact, rows if isinstance(rows, list) else [], min_score=0.58)
            if isinstance(hit, dict):
                _cdp_click_xy(cdp, hit["x"], hit["y"])
                time.sleep(1.5)
                msgs = cdp.eval_js(f"""
                (() => {{
                  const main = document.querySelector('[role="main"]') || document.body;
                  const texts = [];
                  for (const d of main.querySelectorAll('div[dir="auto"]')) {{
                    if (d.closest('[role="textbox"]')) continue;
                    const t = (d.innerText || '').trim();
                    if (t && t.length <= 360 && texts[texts.length - 1] !== t) texts.push(t);
                  }}
                  return texts.slice(-{int(max(4, min(limit, 20)))});
                }})()
                """) or []
                if msgs:
                    return f"Instagram Direct with {hit['title']}:\n" + "\n".join(f"  • {m}" for m in msgs)
        threads = cdp.eval_js(f"""
        (() => {{
          const items = [];
          const seen = new Set();
          for (const el of document.querySelectorAll('[role="listitem"], a[href*="/direct/t/"]')) {{
            const lines = (el.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
            if (!lines.length || seen.has(lines[0])) continue;
            seen.add(lines[0]);
            items.push({{name: lines[0], snippet: lines.slice(1).join(' · ').slice(0, 110)}});
            if (items.length >= {int(max(4, min(limit, 15)))}) break;
          }}
          return items;
        }})()
        """) or []
        if not threads:
            return "Instagram Direct is open, no conversation rows visible right now."
        return "Instagram Direct Recent DMs:\n" + "\n".join(
            f"  {i}. {t['name']} — {t.get('snippet') or '(open to view)'}" for i, t in enumerate(threads, 1)
        )


# ── Telegram Web (`web.telegram.org/a/`) Full CDP Engine ─────────────────────

def _wait_telegram_ready(cdp: _NativeAppClient) -> str:
    for _ in range(34):
        st = cdp.eval_js("""
        (() => {
          if (document.querySelector('#LeftColumn, .chat-list, .ChatFolders, #telegram-search-input, .Composer div[contenteditable="true"], #editable-message-text')) {
            return 'ready';
          }
          if (document.querySelector('.auth-form, .qr-container, canvas, input[id*="sign-in-phone" i], button.Button')) {
            const bodyTxt = (document.body?.innerText || '');
            if (/log in to telegram|qr code|phone number|টেলিগ্রামে লগ ইন/i.test(bodyTxt)) return 'qr_needed';
          }
          return 'loading';
        })()
        """)
        if st in ("ready", "qr_needed"):
            return str(st)
        time.sleep(0.45)
    return "loading"


def _open_telegram_contact_in_dom(cdp: _NativeAppClient, receiver: str) -> tuple[bool, str]:
    rec_clean = (receiver or "").strip()
    if not rec_clean:
        return False, "Please specify a Telegram contact name, @username, or phone number."

    # Direct @username fast-navigation if prefixed with @
    if rec_clean.startswith("@") and len(rec_clean) >= 3:
        uname = re.sub(r"[^a-zA-Z0-9_]", "", rec_clean.lstrip("@"))
        if uname:
            cdp.eval_js(f"location.hash = '#@{uname}'")
            for _ in range(14):
                time.sleep(0.35)
                if bool(cdp.eval_js("Boolean(document.querySelector('#editable-message-text, .Composer div[contenteditable=\"true\"], .input-message-input'))")):
                    return True, f"@{uname}"

    def _collect_tg_rows() -> list[dict]:
        rows = cdp.eval_js("""
        (() => {
          const out = [];
          const seen = new Set();
          const cands = Array.from(document.querySelectorAll(
            '.chat-list .ListItem, #LeftColumn .ListItem, .search-section .ListItem, a.chatlist-chat, .ListItem-button'
          ));
          for (const el of cands) {
            const r = el.getBoundingClientRect();
            if (r.width < 40 || r.height < 24) continue;
            const titleEl = el.querySelector('.fullName, .title h3, h3, .peer-title, .info .title');
            const title = (titleEl ? titleEl.innerText : (el.innerText || '').split('\\n')[0] || '').trim();
            if (!title || title.length > 95 || seen.has(title)) continue;
            seen.add(title);
            out.push({title, x: r.left + r.width * 0.45, y: r.top + r.height * 0.5});
          }
          return out;
        })()
        """)
        if isinstance(rows, dict):
            return [rows]
        return rows if isinstance(rows, list) else []

    search_sel = '#telegram-search-input, .SearchInput input, input[placeholder*="Search" i], input.input-search-input'
    queries = [rec_clean]
    if re.search(r"[\u0980-\u09FF]", rec_clean):
        ph = _phonetic_key(rec_clean)
        if ph and ph not in queries:
            queries.append(ph.split()[0])

    hit = None
    for q_try in queries:
        ins = _cdp_insert_rich_text(cdp, search_sel, q_try, clear_first=True)
        if ins.get("ok"):
            time.sleep(1.15)
            hit = _best_contact_match(rec_clean, _collect_tg_rows(), min_score=0.58)
            if hit is not None:
                break

    if hit is None:
        _cdp_press_key(cdp, "Escape", 27, modifiers=0)
        time.sleep(0.25)
        hit = _best_contact_match(rec_clean, _collect_tg_rows(), min_score=0.60)

    if hit is None:
        return False, (
            f"Telegram is connected, but no chat/contact matching '{rec_clean}' was found. "
            "Check the contact's name or @username."
        )

    _cdp_click_xy(cdp, hit["x"], hit["y"])
    matched_name = str(hit.get("title") or rec_clean)
    for _ in range(16):
        time.sleep(0.3)
        ready = bool(cdp.eval_js("""
        (() => {
          const b = document.querySelector('#editable-message-text, .Composer div[contenteditable="true"], .input-message-input[contenteditable="true"]');
          return Boolean(b && b.getBoundingClientRect().width > 20);
        })()
        """))
        if ready:
            return True, matched_name
    return False, f"Clicked '{matched_name}' in Telegram, but message composer did not open."


def _send_telegram_cdp(receiver: str, message: str) -> str:
    ws, b_lbl = _find_or_open_app_ws("https://web.telegram.org/a/", "web.telegram.org")
    if not ws:
        return "Could not connect to Sonu's Telegram app window."

    composer_sel = '#editable-message-text, .Composer div[contenteditable="true"], .input-message-input[contenteditable="true"]'
    send_btn_sel = (
        'button.Button.send:not([aria-label*="Schedule" i]), '
        'button.btn-send:not([aria-label*="Schedule" i]), '
        '.Composer button[aria-label="Send Message" i]'
    )

    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cur_url = str(cdp.eval_js("location.href") or "")
        if "web.telegram.org" not in cur_url:
            cdp.call("Page.navigate", {"url": "https://web.telegram.org/a/"})

        state = _wait_telegram_ready(cdp)
        if state == "qr_needed":
            mark_app_connected("telegram", False)
            return (
                f"Telegram Web is open in {b_lbl}, but you need to scan the QR code once "
                "(Settings → Connected Apps → Telegram → Scan QR Code, or Telegram on phone → "
                "Settings → Devices → Link Desktop Device)."
            )
        if state != "ready":
            return f"Telegram Web is still syncing in {b_lbl} — please wait a moment and try again."

        ok_open, matched_or_err = _open_telegram_contact_in_dom(cdp, receiver)
        if not ok_open:
            return matched_or_err

        ins = _cdp_insert_rich_text(cdp, composer_sel, message, clear_first=True)
        if not ins.get("ok"):
            return f"Opened Telegram chat with '{matched_or_err}', but could not insert message into composer."

        # Direct send via Enter / non-schedule Send button
        sent_ok = _cdp_send_and_verify(cdp, composer_sel, send_btn_sel)
        mark_app_connected("telegram", True, method=f"cdp:{b_lbl}")
        if sent_ok:
            return f"Message sent to {matched_or_err} via Telegram: \"{message[:80]}\""
        return f"Typed message in Telegram chat with {matched_or_err} — press Enter to confirm if still unsent."


def _read_telegram_cdp(contact: str = "", limit: int = 10) -> str:
    ws, b_lbl = _find_or_open_app_ws("https://web.telegram.org/a/", "web.telegram.org")
    if not ws:
        return "Could not connect to Sonu's Telegram app window."

    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        if "web.telegram.org" not in str(cdp.eval_js("location.href") or ""):
            cdp.call("Page.navigate", {"url": "https://web.telegram.org/a/"})
        state = _wait_telegram_ready(cdp)
        if state == "qr_needed":
            mark_app_connected("telegram", False)
            return f"Telegram Web in {b_lbl} needs a one-time QR scan before reading messages."
        if state != "ready":
            return f"Telegram Web is still loading in {b_lbl} — try again in a few seconds."

        mark_app_connected("telegram", True, method=f"cdp:{b_lbl}")

        if not (contact or "").strip():
            chats = cdp.eval_js(f"""
            (() => {{
              const rows = Array.from(document.querySelectorAll('.chat-list .ListItem, #LeftColumn .ListItem, a.chatlist-chat'));
              const out = [];
              const seen = new Set();
              for (const r of rows) {{
                const tEl = r.querySelector('.fullName, .title h3, h3, .peer-title');
                const name = (tEl ? tEl.innerText : '').trim();
                if (!name || seen.has(name)) continue;
                seen.add(name);
                const badge = (r.querySelector('.ChatBadge.unread, .badge')?.innerText || '').trim();
                const prev = (r.querySelector('.last-message, .subtitle')?.innerText || '').replace(/\\s+/g, ' ').trim();
                out.push({{name, unread: badge, preview: prev.slice(0, 120)}});
                if (out.length >= {int(max(5, min(limit, 20)))}) break;
              }}
              return out;
            }})()
            """) or []
            if not chats:
                return "Telegram is connected, no chat rows visible right now."
            lines = ["Telegram Recent & Unread Chats:"]
            for idx, ch in enumerate(chats, 1):
                ub = f" [🔔 {ch['unread']} unread]" if ch.get("unread") else ""
                lines.append(f"  {idx}. {ch['name']}{ub} — {ch.get('preview') or '(media/sticker)'}")
            return "\n".join(lines)

        ok_open, matched_or_err = _open_telegram_contact_in_dom(cdp, contact)
        if not ok_open:
            return matched_or_err
        time.sleep(0.55)
        msgs = cdp.eval_js(f"""
        (() => {{
          const nodes = Array.from(document.querySelectorAll('.Message, .bubble'));
          const items = [];
          for (const n of nodes) {{
            const isOut = n.classList.contains('own') || n.classList.contains('is-out');
            const txtEl = n.querySelector('.text-content, .message');
            let txt = (txtEl ? txtEl.innerText : n.innerText || '').replace(/\\s+/g, ' ').trim();
            if (!txt) continue;
            items.push({{sender: isOut ? 'You' : 'Contact', text: txt.slice(0, 320)}});
          }}
          return items.slice(-{int(max(3, min(limit, 25)))});
        }})()
        """) or []
        if not msgs:
            return f"Opened Telegram chat with '{matched_or_err}', no text messages visible right now."
        lines = [f"Telegram Conversation with {matched_or_err} (last {len(msgs)} messages):"]
        for m in msgs:
            who = "You" if m.get("sender") == "You" else matched_or_err
            lines.append(f"  • [{who}]: {m['text']}")
        return "\n".join(lines)


# ── X (Twitter), LinkedIn & Discord Direct Messaging / Reading via CDP ───────

def _send_x_dm_cdp(receiver: str, message: str) -> str:
    ws, b_lbl = _find_or_open_app_ws("https://x.com/messages", "x.com")
    if not ws:
        return "Could not connect to Sonu's X (Twitter) app window."
    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        if "x.com/messages" not in str(cdp.eval_js("location.href") or ""):
            cdp.call("Page.navigate", {"url": "https://x.com/messages"})
            time.sleep(2.0)
        if bool(cdp.eval_js("location.pathname.includes('/login') || Boolean(document.querySelector('input[autocomplete=\"username\"]'))")):
            mark_app_connected("x", False)
            return f"X (Twitter) login is open in {b_lbl} — please sign in once so Sonu can send DMs."
        cdp.eval_js("""
        (() => {
          const nw = document.querySelector('a[href="/messages/compose"], [data-testid="NewDM_Button"]');
          if (nw) nw.click();
        })()
        """)
        time.sleep(0.8)
        _cdp_insert_rich_text(cdp, '[data-testid="searchPeople"], input[placeholder*="Search" i]', receiver.lstrip("@"), clear_first=True)
        time.sleep(1.3)
        picked = bool(cdp.eval_js(f"""
        (() => {{
          const want = {json.dumps(receiver.lstrip('@').lower().strip())};
          const cells = Array.from(document.querySelectorAll('[data-testid="TypeaheadUser"], [role="option"], [data-testid="conversation"]'));
          const hit = cells.find(c => (c.innerText || '').toLowerCase().includes(want));
          if (!hit) return false;
          hit.click();
          const nxt = document.querySelector('[data-testid="nextButton"]');
          if (nxt) setTimeout(() => nxt.click(), 280);
          return true;
        }})()
        """))
        if not picked:
            return f"X Messages is open, but user '{receiver}' was not found."
        time.sleep(1.1)
        comp_sel = '[data-testid="dmComposerTextInput"], div[role="textbox"][contenteditable="true"]'
        ins = _cdp_insert_rich_text(cdp, comp_sel, message, clear_first=True)
        if ins.get("ok"):
            _cdp_send_and_verify(cdp, comp_sel, '[data-testid="dmComposerSendButton"]')
            mark_app_connected("x", True, method=f"cdp:{b_lbl}")
            return f"Message sent to {receiver} via X (Twitter): \"{message[:80]}\""
        return f"Opened X DM conversation for {receiver}."


def _read_x_dm_cdp(contact: str = "", limit: int = 10) -> str:
    ws, b_lbl = _find_or_open_app_ws("https://x.com/messages", "x.com")
    if not ws:
        return "Could not connect to Sonu's X (Twitter) app window."
    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        if "x.com/messages" not in str(cdp.eval_js("location.href") or ""):
            cdp.call("Page.navigate", {"url": "https://x.com/messages"})
            time.sleep(2.0)
        if bool(cdp.eval_js("location.pathname.includes('/login')")):
            return f"X (Twitter) requires login once in {b_lbl}."
        mark_app_connected("x", True, method=f"cdp:{b_lbl}")
        convs = cdp.eval_js(f"""
        (() => Array.from(document.querySelectorAll('[data-testid="conversation"]')).slice(0, {int(max(4, min(limit, 15)))}).map(
          c => (c.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 140)
        ).filter(Boolean))()
        """) or []
        if not convs:
            return "X (Twitter) Messages is open, no recent DM threads visible right now."
        return "X (Twitter) Recent DMs:\n" + "\n".join(f"  {i}. {c}" for i, c in enumerate(convs, 1))


def _send_linkedin_msg_cdp(receiver: str, message: str) -> str:
    ws, b_lbl = _find_or_open_app_ws("https://www.linkedin.com/messaging/", "linkedin.com")
    if not ws:
        return "Could not connect to Sonu's LinkedIn app window."
    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        if "linkedin.com/messaging" not in str(cdp.eval_js("location.href") or ""):
            cdp.call("Page.navigate", {"url": "https://www.linkedin.com/messaging/"})
            time.sleep(2.2)
        if bool(cdp.eval_js("location.pathname.includes('/login') || Boolean(document.querySelector('#username, input[name=\"session_key\"]'))")):
            mark_app_connected("linkedin", False)
            return f"LinkedIn login is open in {b_lbl} — please sign in once so Sonu can manage LinkedIn messages."
        search_sel = 'input[name="searchTerm"], input[placeholder*="Search messages" i]'
        _cdp_insert_rich_text(cdp, search_sel, receiver, clear_first=True)
        _cdp_press_enter(cdp)
        time.sleep(1.3)
        rows = cdp.eval_js("""
        (() => Array.from(document.querySelectorAll('.msg-conversation-listitem, li.msg-conversation-listitem__link')).map(el => {
          const r = el.getBoundingClientRect();
          const title = (el.querySelector('.msg-conversation-listitem__participant-names')?.innerText || (el.innerText || '').split('\\n')[0] || '').trim();
          return {title, x: r.left + r.width * 0.5, y: r.top + r.height * 0.5};
        }).filter(x => x.title))()
        """) or []
        hit = _best_contact_match(receiver, rows if isinstance(rows, list) else [], min_score=0.56)
        if not isinstance(hit, dict):
            return f"LinkedIn Messaging is connected, but no conversation matching '{receiver}' was found."
        _cdp_click_xy(cdp, hit["x"], hit["y"])
        time.sleep(0.9)
        comp_sel = '.msg-form__contenteditable[contenteditable="true"], div[role="textbox"][contenteditable="true"]'
        ins = _cdp_insert_rich_text(cdp, comp_sel, message, clear_first=True)
        if ins.get("ok"):
            _cdp_send_and_verify(cdp, comp_sel, 'button.msg-form__send-button')
            mark_app_connected("linkedin", True, method=f"cdp:{b_lbl}")
            return f"Message sent to {hit['title']} via LinkedIn: \"{message[:80]}\""
        return f"Opened LinkedIn conversation with {hit['title']}."


def _read_linkedin_msg_cdp(contact: str = "", limit: int = 10) -> str:
    ws, b_lbl = _find_or_open_app_ws("https://www.linkedin.com/messaging/", "linkedin.com")
    if not ws:
        return "Could not connect to Sonu's LinkedIn app window."
    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        if "linkedin.com/messaging" not in str(cdp.eval_js("location.href") or ""):
            cdp.call("Page.navigate", {"url": "https://www.linkedin.com/messaging/"})
            time.sleep(2.0)
        if bool(cdp.eval_js("location.pathname.includes('/login')")):
            return f"LinkedIn requires login once in {b_lbl}."
        mark_app_connected("linkedin", True, method=f"cdp:{b_lbl}")
        rows = cdp.eval_js(f"""
        (() => Array.from(document.querySelectorAll('.msg-conversation-listitem')).slice(0, {int(max(4, min(limit, 15)))}).map(
          el => (el.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 140)
        ).filter(Boolean))()
        """) or []
        if not rows:
            return "LinkedIn Messaging is open, no conversation rows visible right now."
        return "LinkedIn Recent Messages:\n" + "\n".join(f"  {i}. {r}" for i, r in enumerate(rows, 1))


def _send_discord_cdp(receiver: str, message: str) -> str:
    ws, b_lbl = _find_or_open_app_ws("https://discord.com/channels/@me", "discord.com")
    if not ws:
        return "Could not connect to Sonu's Discord app window."
    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        if "discord.com/channels" not in str(cdp.eval_js("location.href") or ""):
            cdp.call("Page.navigate", {"url": "https://discord.com/channels/@me"})
            time.sleep(2.2)
        if bool(cdp.eval_js("location.pathname.includes('/login')")):
            mark_app_connected("discord", False)
            return f"Discord login is open in {b_lbl} — please sign in once so Sonu can send Discord DMs."
        rows = cdp.eval_js("""
        (() => Array.from(document.querySelectorAll('a[href^="/channels/@me/"]')).map(a => {
          const r = a.getBoundingClientRect();
          const title = ((a.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean)[0] || '');
          return {title, x: r.left + r.width * 0.5, y: r.top + r.height * 0.5};
        }).filter(x => x.title))()
        """) or []
        hit = _best_contact_match(receiver, rows if isinstance(rows, list) else [], min_score=0.56)
        if not isinstance(hit, dict):
            return f"Discord is connected, but no DM channel matching '{receiver}' was found."
        _cdp_click_xy(cdp, hit["x"], hit["y"])
        time.sleep(0.8)
        comp_sel = 'div[role="textbox"][data-slate-editor="true"], div[role="textbox"][contenteditable="true"]'
        ins = _cdp_insert_rich_text(cdp, comp_sel, message, clear_first=True)
        if ins.get("ok"):
            _cdp_press_enter(cdp)
            mark_app_connected("discord", True, method=f"cdp:{b_lbl}")
            return f"Message sent to {hit['title']} via Discord: \"{message[:80]}\""
        return f"Opened Discord DM with {hit['title']}."


def _read_discord_cdp(contact: str = "", limit: int = 10) -> str:
    ws, b_lbl = _find_or_open_app_ws("https://discord.com/channels/@me", "discord.com")
    if not ws:
        return "Could not connect to Sonu's Discord app window."
    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        if "discord.com/channels" not in str(cdp.eval_js("location.href") or ""):
            cdp.call("Page.navigate", {"url": "https://discord.com/channels/@me"})
            time.sleep(2.0)
        if bool(cdp.eval_js("location.pathname.includes('/login')")):
            return f"Discord requires login once in {b_lbl}."
        mark_app_connected("discord", True, method=f"cdp:{b_lbl}")
        msgs = cdp.eval_js(f"""
        (() => Array.from(document.querySelectorAll('[id^="message-content-"]')).slice(-{int(max(4, min(limit, 20)))}).map(
          el => (el.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 220)
        ).filter(Boolean))()
        """) or []
        if msgs:
            return "Discord Recent Messages:\n" + "\n".join(f"  • {m}" for m in msgs)
        dms = cdp.eval_js(f"""
        (() => Array.from(document.querySelectorAll('a[href^="/channels/@me/"]')).slice(0, {int(max(4, min(limit, 15)))}).map(
          a => (a.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 100)
        ).filter(Boolean))()
        """) or []
        return "Discord Direct Message Channels:\n" + "\n".join(f"  {i}. {d}" for i, d in enumerate(dms, 1)) if dms else "Discord is open, no recent messages visible."


def gmail_native_action(
    action: str = "read",
    to: str = "",
    subject: str = "",
    body: str = "",
    query: str = "",
    limit: int = 8,
) -> str:
    """Zero-config Gmail automation via Sonu's native Gmail app window (`mail.google.com`)!
    Works even without OAuth `google_credentials.json` or `gmail_app_password`:
      - `read` / `unread` / `inbox`: Reads inbox/unread emails (sender, subject, snippet, time)
      - `search`: Searches emails by sender/topic (`query`) and reads matching rows/body
      - `send` / `compose`: Opens Compose box, fills To, Subject, Bangla/English Body, and clicks Send!
    """
    act = (action or "read").strip().lower()
    target_url = (
        f"https://mail.google.com/mail/u/0/#search/{quote(query.strip())}"
        if (act == "search" and query.strip())
        else "https://mail.google.com/mail/u/0/#inbox"
    )
    ws, b_lbl = _find_or_open_app_ws(target_url, "mail.google.com")
    if not ws:
        return "Could not connect to the Sonu Gmail app."

    with _open_app_client(ws, timeout=9.0) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cur_url = str(cdp.eval_js("location.href") or "")
        if "mail.google.com" not in cur_url or (act == "search" and query.strip()):
            cdp.call("Page.navigate", {"url": target_url})

        state = "loading"
        for _ in range(28):
            st = cdp.eval_js("""
            (() => {
              if (location.hostname.includes('accounts.google.com') || document.querySelector('input[type="email"]')) return 'login_needed';
              if (document.querySelector('div[gh="cm"], tr.zA, [role="main"]')) return 'ready';
              return 'loading';
            })()
            """)
            if st in ("login_needed", "ready"):
                state = st
                break
            time.sleep(0.45)

        if state == "login_needed":
            mark_app_connected("google", False)
            return f"Gmail sign-in page is open in {b_lbl} — please sign in once so Sonu can read and send emails automatically!"
        if state != "ready":
            return f"Gmail is still loading in {b_lbl} — please try again in a few seconds."

        mark_app_connected("google", True, method=f"native:{b_lbl}")

        if act in ("send", "compose", "reply"):
            if not (to or "").strip():
                return "Please provide the recipient's email address (`to`) to send an email."
            # Click Gmail Compose button (`div[gh="cm"]`)
            cdp.eval_js("""
            (() => {
              const cm = document.querySelector('div[gh="cm"], [role="button"][gh="cm"]');
              if (cm) cm.click();
            })()
            """)
            for _ in range(16):
                time.sleep(0.3)
                if bool(cdp.eval_js("Boolean(document.querySelector('input[name=\"subjectbox\"], div[aria-label*=\"Message Body\" i]'))")):
                    break

            to_sel = 'input[aria-label*="To recipients" i], input[aria-label*="Recipients" i], textarea[name="to"], div[name="to"] input'
            _cdp_insert_rich_text(cdp, to_sel, to.strip(), clear_first=False)
            time.sleep(0.2)
            _cdp_press_enter(cdp)
            time.sleep(0.2)

            subj_text = (subject or "").strip() or "Message from Sonu AI"
            _cdp_insert_rich_text(cdp, 'input[name="subjectbox"]', subj_text, clear_first=True)
            time.sleep(0.15)

            body_sel = 'div[aria-label*="Message Body" i][contenteditable="true"], div[role="textbox"][aria-label*="Body" i]'
            ins_b = _cdp_insert_rich_text(cdp, body_sel, body or "", clear_first=False)
            if not ins_b.get("ok"):
                return "Gmail compose window opened, but could not populate the message body."

            time.sleep(0.25)
            # Click Send button or press Ctrl+Enter
            clicked_send = bool(cdp.eval_js("""
            (() => {
              const sb = document.querySelector('div[role="button"][aria-label*="Send" i], div[data-tooltip*="Send" i]');
              if (sb) { sb.click(); return true; }
              return false;
            })()
            """))
            if not clicked_send:
                _cdp_press_key(cdp, "Enter", 13, modifiers=2)
            time.sleep(0.9)
            return f"Email sent to {to.strip()} via Gmail (Subject: '{subj_text}')."

        # Read inbox / unread / search results (strictly VISIBLE rows — never stale hidden SPA #inbox DOM!)
        q_clean = (query or "").strip()
        if act == "search" and q_clean:
            # Ensure Gmail SPA activates search view and finishes rendering visible search rows
            cdp.eval_js(f"""
            (() => {{
              const wantHash = '#search/' + encodeURIComponent({json.dumps(q_clean)});
              if (!decodeURIComponent(location.hash || '').toLowerCase().includes({json.dumps(q_clean.lower())})) {{
                location.hash = wantHash;
              }}
            }})()
            """)
            for _ in range(14):
                time.sleep(0.32)
                ready_s = cdp.eval_js(f"""
                (() => {{
                  const h = decodeURIComponent(location.hash || '').toLowerCase();
                  if (!h.includes('#search')) return false;
                  const loading = document.querySelector('.vY:not([style*="display: none"])');
                  const visRows = Array.from(document.querySelectorAll('[role="main"] tr.zA')).filter(
                    tr => tr.offsetParent !== null && tr.getBoundingClientRect().height > 0
                  );
                  const noRes = document.querySelector('[role="main"] td.TC');
                  return !loading && (visRows.length > 0 || Boolean(noRes));
                }})()
                """)
                if ready_s:
                    break
        else:
            time.sleep(0.6)

        only_unread = (act == "unread")
        rows = cdp.eval_js(f"""
        (() => {{
          const trs = Array.from(document.querySelectorAll('[role="main"] tr.zA, tr.zA')).filter(
            tr => tr.offsetParent !== null && tr.getBoundingClientRect().height > 0
          );
          const qLow = {json.dumps(q_clean.lower() if act == "search" else "")};
          const matched = [];
          const others = [];
          for (const tr of trs) {{
            const isUnread = tr.classList.contains('zE');
            if ({'true' if only_unread else 'false'} && !isUnread) continue;
            const sender = (tr.querySelector('.yX .yP, .yX .zF')?.getAttribute('email') || tr.querySelector('.yX')?.innerText || '').trim();
            const subject = (tr.querySelector('.bog')?.innerText || '').trim();
            const snippet = (tr.querySelector('.y2')?.innerText || '').replace(/^\\s*-\\s*/, '').trim();
            const date = (tr.querySelector('.xW')?.innerText || '').trim();
            if (!sender && !subject) continue;
            const rowObj = {{unread: isUnread, sender, subject, snippet: snippet.slice(0, 140), date}};
            const blob = (sender + ' ' + subject + ' ' + snippet).toLowerCase();
            if (qLow && blob.includes(qLow)) {{
              matched.push(rowObj);
            }} else {{
              others.push(rowObj);
            }}
          }}
          const finalRows = (qLow && matched.length > 0) ? matched.concat(others) : (qLow ? others : others);
          return finalRows.slice(0, {int(max(3, min(limit, 20)))});
        }})()
        """) or []
        if not rows:
            return "No matching emails found in Gmail right now."
        hdr = f"Gmail {'Unread' if only_unread else ('Search: ' + query if query else 'Inbox')} ({len(rows)} emails):"
        lines = [hdr]
        for idx, r in enumerate(rows, 1):
            badge = "🔵 [UNREAD] " if r.get("unread") else ""
            lines.append(
                f"  {idx}. {badge}{r.get('sender', '?')} — {r.get('subject', '(no subject)')} ({r.get('date', '')})\n"
                f"     {r.get('snippet', '')}"
            )
        return "\n".join(lines)



gmail_cdp_action = gmail_native_action  # legacy alias
def _clear_composer_draft_cdp(cdp: _NativeAppClient, selector_css: str) -> bool:
    """Clear any unsent/mistyped text sitting inside the active chat composer box."""
    has_draft = bool(cdp.eval_js(f"""
    (() => {{
      const el = document.querySelector({_js_sq(selector_css)});
      if (!el) return false;
      const txt = (el.innerText || el.textContent || '').replace(/\\u200b/g, '').trim();
      if (!txt) return false;
      el.focus();
      try {{
        const sel = window.getSelection();
        const range = document.createRange();
        range.selectNodeContents(el);
        sel.removeAllRanges();
        sel.addRange(range);
        document.execCommand('delete', false, null);
      }} catch (_) {{}}
      return true;
    }})()
    """))
    if has_draft:
        _cdp_press_key(cdp, "KeyA", 65, modifiers=2)
        _cdp_press_key(cdp, "Backspace", 8, modifiers=0)
        time.sleep(0.15)
    return has_draft


def delete_social_message(
    platform_name: str,
    contact: str = "",
    target_text: str = "",
    clear_draft_only: bool = False,
) -> str:
    """Delete / Unsend the last outgoing message (or a message matching `target_text`),
    OR clear an unsent mistyped composer draft across WhatsApp, Messenger, Facebook,
    Instagram, and Gmail — silently in the background!"""
    plat = (platform_name or "whatsapp").strip().lower()
    contact = (contact or "").strip()
    target_text = (target_text or "").strip()

    # ── WhatsApp Web: Clear Draft OR Delete for Everyone / Delete for Me ──
    if plat in ("whatsapp", "wa", "wp", "wapp"):
        ws, b_lbl = _find_or_open_app_ws("https://web.whatsapp.com/", "web.whatsapp.com")
        if not ws:
            return "Could not connect to WhatsApp engine."
        composer_sel = '#main footer div[contenteditable="true"][role="textbox"], #main footer div[contenteditable="true"]'
        with _open_app_client(ws, timeout=9.0) as cdp:
            cdp.call("Page.enable")
            cdp.call("Runtime.enable")
            if "web.whatsapp.com" not in str(cdp.eval_js("location.href") or ""):
                cdp.call("Page.navigate", {"url": "https://web.whatsapp.com/"})
            state = _wait_whatsapp_ready(cdp, is_phone=False)
            if state not in ("ready", "chat_ready", "list_ready"):
                return f"WhatsApp is {state} in {b_lbl}."
            matched_name = contact or "active chat"
            if contact:
                ok_open, matched_or_err = _open_whatsapp_contact_in_dom(cdp, contact)
                if not ok_open:
                    return matched_or_err
                matched_name = matched_or_err

            if clear_draft_only:
                if _clear_composer_draft_cdp(cdp, composer_sel):
                    return f"Cleared unsent draft message in WhatsApp chat with {matched_name}."
                return f"No unsent draft text found in WhatsApp composer for {matched_name}."

            # If user has unsent text in composer matching target_text (or mistyped draft) and no target_text specified, check outgoing bubbles first
            bubble = cdp.eval_js(f"""
            (() => {{
              const needle = {json.dumps(target_text.lower())};
              const outs = Array.from(document.querySelectorAll('#main div.message-out'));
              for (let i = outs.length - 1; i >= 0; i--) {{
                const b = outs[i];
                const txt = (b.innerText || '').replace(/\\s+/g, ' ').trim();
                if (/this message was deleted|এই মেসেজটি মুছে ফেলা/i.test(txt)) continue;
                if (needle && !txt.toLowerCase().includes(needle)) continue;
                b.scrollIntoView({{block: 'center'}});
                const r = b.getBoundingClientRect();
                if (r.width > 10 && r.height > 10) {{
                  return {{found: true, x: r.right - 18, y: r.top + 14, cx: r.left + r.width * 0.5, cy: r.top + r.height * 0.5, preview: txt.slice(0, 90)}};
                }}
              }}
              return {{found: false}};
            }})()
            """) or {}
            if not bubble.get("found"):
                if _clear_composer_draft_cdp(cdp, composer_sel):
                    return f"Cleared unsent typed message in WhatsApp chat with {matched_name}."
                return f"Could not find a deletable outgoing message in WhatsApp chat with {matched_name}."

            # Hover top-right of outgoing bubble to reveal WhatsApp chevron menu
            cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": float(bubble["x"]), "y": float(bubble["y"])})
            time.sleep(0.28)
            opened_menu = bool(cdp.eval_js("""
            (() => {
              const btn = document.querySelector('#main div.message-out:hover [data-testid="msg-menu"], [data-testid="msg-menu"], span[data-icon="down-context"], span[data-icon="ic-chevron-down-menu"], div[aria-label="Context menu" i], button[aria-label="Context menu" i]');
              if (btn) { btn.click(); return true; }
              return false;
            })()
            """))
            if not opened_menu:
                # Fallback: right-click context menu directly on the message bubble
                for ev in ("mouseMoved", "mousePressed", "mouseReleased"):
                    cdp.call("Input.dispatchMouseEvent", {
                        "type": ev, "x": float(bubble["cx"]), "y": float(bubble["cy"]),
                        "button": "right" if ev != "mouseMoved" else "none", "clickCount": 1,
                    })
            time.sleep(0.38)

            clicked_del_item = bool(cdp.eval_js("""
            (() => {
              const items = Array.from(document.querySelectorAll('[role="application"] li, [role="menu"] [role="menuitem"], [role="button"], li[data-animate-dropdown-item="true"], div[aria-label="Delete" i]'));
              for (const el of items) {
                const t = (el.innerText || el.getAttribute('aria-label') || '').trim().toLowerCase();
                if (t === 'delete' || t === 'delete message' || t.includes('delete') || t.includes('মুছুন') || t.includes('ডিলিট')) {
                  el.click();
                  return true;
                }
              }
              return false;
            })()
            """))
            if not clicked_del_item:
                return f"Opened WhatsApp chat with {matched_name}, but could not trigger the message Delete menu."

            time.sleep(0.45)
            del_mode = cdp.eval_js("""
            (() => {
              const btns = Array.from(document.querySelectorAll('[role="dialog"] button, [data-testid*="popup-controls"] button, button'));
              for (const b of btns) {
                const t = (b.innerText || b.getAttribute('aria-label') || '').trim().toLowerCase();
                if (t.includes('delete for everyone') || t.includes('সবার জন্য মুছুন')) {
                  b.click();
                  return 'everyone';
                }
              }
              for (const b of btns) {
                const t = (b.innerText || b.getAttribute('aria-label') || '').trim().toLowerCase();
                if (t.includes('delete for me') || t === 'delete' || t.includes('আমার জন্য মুছুন')) {
                  b.click();
                  return 'me';
                }
              }
              return '';
            })()
            """) or ""
            if del_mode:
                scope_lbl = "for everyone" if del_mode == "everyone" else "for you"
                return f"Deleted WhatsApp message {scope_lbl} in chat with {matched_name}: \"{bubble.get('preview', '')[:65]}\""
            return f"Clicked Delete on WhatsApp message with {matched_name}, awaiting confirmation dialog."

    # ── Messenger & Facebook Messages: Clear Draft OR Unsend for Everyone ──
    if plat in ("messenger", "fb_messenger", "facebook", "fb"):
        via_label = "Facebook Messenger" if plat in ("facebook", "fb") else "Messenger"
        target_home = "https://www.facebook.com/messages/" if "facebook" in via_label.lower() else "https://www.messenger.com/"
        host_key = "facebook.com" if "facebook" in via_label.lower() else "messenger.com"
        ws, b_lbl = _find_or_open_app_ws(target_home, host_key)
        if not ws:
            return f"Could not connect to {via_label}."
        composer_sel = 'div[role="textbox"][contenteditable="true"], [aria-label*="Message" i][contenteditable="true"]'
        with _open_app_client(ws, timeout=9.0) as cdp:
            cdp.call("Page.enable")
            cdp.call("Runtime.enable")
            if contact:
                search_sel = 'input[type="search"], input[placeholder*="Search" i], input[aria-label*="Search" i]'
                if _cdp_insert_rich_text(cdp, search_sel, contact, clear_first=True).get("ok"):
                    time.sleep(1.3)
                    rows = cdp.eval_js("""
                    (() => Array.from(document.querySelectorAll('[role="listbox"] a[href*="/t/"], a[href*="/t/"]')).map(el => {
                      const r = el.getBoundingClientRect();
                      return {title: (el.innerText || '').split('\\n')[0] || '', href: el.getAttribute('href') || '', x: r.left + r.width/2, y: r.top + r.height/2};
                    }).filter(x => x.title))()
                    """) or []
                    pick = _best_contact_match(contact, rows if isinstance(rows, list) else [], min_score=0.58)
                    if isinstance(pick, dict):
                        if pick.get("href") and "/t/" in str(pick["href"]):
                            base_h = "https://www.facebook.com" if "facebook.com" in str(cdp.eval_js("location.href") or "") else "https://www.messenger.com"
                            h = str(pick["href"])
                            cdp.call("Page.navigate", {"url": h if h.startswith("http") else f"{base_h}{h}"})
                        else:
                            _cdp_click_xy(cdp, pick["x"], pick["y"])
                        time.sleep(1.6)

            if clear_draft_only:
                if _clear_composer_draft_cdp(cdp, composer_sel):
                    return f"Cleared unsent draft text in {via_label}."
                return f"No unsent draft found in {via_label} composer."

            msg_hit = cdp.eval_js(f"""
            (() => {{
              const needle = {json.dumps(target_text.lower())};
              const mainEl = document.querySelector('[role="main"]') || document.body;
              const mr = mainEl.getBoundingClientRect();
              const midX = mr.left + mr.width * 0.50;
              const bubbles = Array.from(mainEl.querySelectorAll('div[dir="auto"], span[dir="auto"]'));
              for (let i = bubbles.length - 1; i >= 0; i--) {{
                const b = bubbles[i];
                const txt = (b.innerText || '').trim();
                if (!txt || /you unsent a message|আনসেন্ড/i.test(txt)) continue;
                if (needle && !txt.toLowerCase().includes(needle)) continue;
                const r = b.getBoundingClientRect();
                if (r.width > 12 && r.height > 12 && (r.left + r.width * 0.5) >= midX) {{
                  b.scrollIntoView({{block: 'center'}});
                  const r2 = b.getBoundingClientRect();
                  return {{found: true, x: r2.left + r2.width * 0.5, y: r2.top + r2.height * 0.5, preview: txt.slice(0, 85)}};
                }}
              }}
              return {{found: false}};
            }})()
            """) or {}
            if not msg_hit.get("found"):
                if _clear_composer_draft_cdp(cdp, composer_sel):
                    return f"Cleared unsent draft message in {via_label}."
                return f"Could not locate a recent outgoing message to unsend in {via_label}."

            cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": float(msg_hit["x"]), "y": float(msg_hit["y"])})
            time.sleep(0.32)
            clicked_more = bool(cdp.eval_js("""
            (() => {
              const btns = Array.from(document.querySelectorAll('[role="main"] [aria-label="More" i], [role="main"] [aria-label*="More actions" i], [role="main"] [aria-label*="আরও" i]'));
              const b = btns[btns.length - 1];
              if (b) { b.click(); return true; }
              return false;
            })()
            """))
            if not clicked_more:
                return f"Hovered {via_label} message \"{msg_hit.get('preview', '')[:50]}\", but More (...) action button was not visible."
            time.sleep(0.35)
            clicked_rem = bool(cdp.eval_js("""
            (() => {
              const items = Array.from(document.querySelectorAll('[role="menuitem"], [role="button"], span'));
              for (const el of items) {
                const t = (el.innerText || el.getAttribute('aria-label') || '').trim().toLowerCase();
                if (t === 'remove' || t === 'unsend' || t.includes('remove') || t.includes('unsend') || t.includes('সরান')) {
                  el.click();
                  return true;
                }
              }
              return false;
            })()
            """))
            if not clicked_rem:
                return f"Opened {via_label} message menu, but Remove/Unsend option was not available."
            time.sleep(0.4)
            cdp.eval_js("""
            (() => {
              const radios = Array.from(document.querySelectorAll('[role="dialog"] [role="radio"], [role="dialog"] label, [role="dialog"] span'));
              for (const r of radios) {
                if (/unsend for everyone|সবার জন্য/i.test(r.innerText || '')) { r.click(); break; }
              }
              const btns = Array.from(document.querySelectorAll('[role="dialog"] [role="button"], [role="dialog"] button'));
              for (const b of btns) {
                const t = (b.innerText || b.getAttribute('aria-label') || '').trim().toLowerCase();
                if (t === 'remove' || t === 'unsend' || t.includes('remove') || t.includes('unsend')) {
                  b.click();
                  return true;
                }
              }
              return false;
            })()
            """)
            return f"Unsent message in {via_label}{' with ' + contact if contact else ''}: \"{msg_hit.get('preview', '')[:65]}\""

    # ── Instagram Direct Unsend ──
    if plat in ("instagram", "insta", "ig"):
        ws, _ = _find_or_open_app_ws("https://www.instagram.com/direct/inbox/", "instagram.com")
        if not ws:
            return "Could not connect to Instagram Direct."
        composer_sel = 'div[role="textbox"][contenteditable="true"], textarea[placeholder*="Message" i]'
        with _open_app_client(ws, timeout=8.0) as cdp:
            cdp.call("Page.enable")
            cdp.call("Runtime.enable")
            if clear_draft_only and _clear_composer_draft_cdp(cdp, composer_sel):
                return "Cleared unsent draft in Instagram Direct."
            ok_unsend = bool(cdp.eval_js("""
            (() => {
              const moreBtns = Array.from(document.querySelectorAll('[aria-label*="More" i], svg[aria-label*="More" i]'));
              const last = moreBtns[moreBtns.length - 1];
              if (last) { (last.closest('button, [role="button"]') || last).click(); return true; }
              return false;
            })()
            """))
            if ok_unsend:
                time.sleep(0.35)
                cdp.eval_js("""
                (() => {
                  for (const b of document.querySelectorAll('button, [role="button"], [role="menuitem"]')) {
                    if (/unsend/i.test((b.innerText || '').trim())) { b.click(); break; }
                  }
                })()
                """)
                time.sleep(0.35)
                cdp.eval_js("""
                (() => {
                  for (const b of document.querySelectorAll('[role="dialog"] button')) {
                    if (/unsend/i.test((b.innerText || '').trim())) { b.click(); break; }
                  }
                })()
                """)
                return f"Unsent last Instagram Direct message{' with ' + contact if contact else ''}."
            if _clear_composer_draft_cdp(cdp, composer_sel):
                return "Cleared unsent draft in Instagram Direct."
            return "Could not find a message to unsend in Instagram Direct."

    # ── Gmail Discard Draft ──
    if plat in ("telegram", "tg", "tele"):
        ws, b_lbl = _find_or_open_app_ws("https://web.telegram.org/a/", "web.telegram.org")
        if not ws:
            return "Could not connect to Telegram engine."
        composer_sel = '#editable-message-text, .Composer div[contenteditable="true"], .input-message-input[contenteditable="true"]'
        with _open_app_client(ws, timeout=9.0) as cdp:
            cdp.call("Page.enable")
            cdp.call("Runtime.enable")
            if "web.telegram.org" not in str(cdp.eval_js("location.href") or ""):
                cdp.call("Page.navigate", {"url": "https://web.telegram.org/a/"})
            if _wait_telegram_ready(cdp) != "ready":
                return f"Telegram is not ready in {b_lbl}."
            matched_name = contact or "active chat"
            if contact:
                ok_open, matched_or_err = _open_telegram_contact_in_dom(cdp, contact)
                if not ok_open:
                    return matched_or_err
                matched_name = matched_or_err
            if clear_draft_only:
                if _clear_composer_draft_cdp(cdp, composer_sel):
                    return f"Cleared unsent draft message in Telegram chat with {matched_name}."
                return f"No unsent draft found in Telegram composer for {matched_name}."
            bubble = cdp.eval_js(f"""
            (() => {{
              const needle = {json.dumps(target_text.lower())};
              const outs = Array.from(document.querySelectorAll('.Message.own, .bubble.is-out'));
              for (let i = outs.length - 1; i >= 0; i--) {{
                const b = outs[i];
                const txt = (b.innerText || '').replace(/\\s+/g, ' ').trim();
                if (needle && !txt.toLowerCase().includes(needle)) continue;
                b.scrollIntoView({{block: 'center'}});
                const r = b.getBoundingClientRect();
                if (r.width > 10 && r.height > 10) {{
                  return {{found: true, cx: r.left + r.width * 0.5, cy: r.top + r.height * 0.5, preview: txt.slice(0, 80)}};
                }}
              }}
              return {{found: false}};
            }})()
            """) or {}
            if not bubble.get("found"):
                if _clear_composer_draft_cdp(cdp, composer_sel):
                    return f"Cleared unsent typed message in Telegram chat with {matched_name}."
                return f"Could not find a deletable outgoing message in Telegram chat with {matched_name}."
            for ev in ("mouseMoved", "mousePressed", "mouseReleased"):
                cdp.call("Input.dispatchMouseEvent", {
                    "type": ev, "x": float(bubble["cx"]), "y": float(bubble["cy"]),
                    "button": "right" if ev != "mouseMoved" else "none", "clickCount": 1,
                })
            time.sleep(0.35)
            clicked_del = bool(cdp.eval_js("""
            (() => {
              for (const el of document.querySelectorAll('.MenuItem, [role="menuitem"], .btn-menu-item')) {
                const t = (el.innerText || '').trim().toLowerCase();
                if (t === 'delete' || t.includes('delete') || t.includes('মুছুন')) { el.click(); return true; }
              }
              return false;
            })()
            """))
            if clicked_del:
                time.sleep(0.35)
                cdp.eval_js("""
                (() => {
                  const chk = document.querySelector('.Modal input[type="checkbox"], .popup input[type="checkbox"]');
                  if (chk && !chk.checked) chk.click();
                  for (const b of document.querySelectorAll('.Modal button.danger, .popup button.danger, .Modal button')) {
                    if (/delete/i.test((b.innerText || '').trim())) { b.click(); break; }
                  }
                })()
                """)
                return f"Deleted Telegram message in chat with {matched_name}: \"{bubble.get('preview', '')[:65]}\""
            return f"Opened Telegram chat with {matched_name}, could not trigger Delete context option."

    if plat in ("gmail", "email", "mail"):
        ws, _ = _find_or_open_app_ws("https://mail.google.com/mail/u/0/#inbox", "mail.google.com")
        if not ws:
            return "Could not connect to Gmail."
        with _open_app_client(ws, timeout=8.0) as cdp:
            discarded = bool(cdp.eval_js("""
            (() => {
              const d = document.querySelector('div[aria-label*="Discard draft" i], [data-tooltip*="Discard draft" i]');
              if (d) { d.click(); return true; }
              return false;
            })()
            """))
            if discarded:
                return "Discarded open email draft in Gmail."
            return "No open Gmail compose draft found to discard."

    return f"Message deletion is supported on WhatsApp, Telegram, Messenger, Facebook, Instagram, and Gmail (got '{platform_name}')."


def edit_social_message(
    platform_name: str,
    contact: str,
    new_text: str,
    target_text: str = "",
) -> str:
    """Edit an already-sent message (WhatsApp / Messenger) OR rewrite an unsent composer
    draft before sending — silently in the background!"""
    plat = (platform_name or "whatsapp").strip().lower()
    contact = (contact or "").strip()
    new_text = (new_text or "").strip()
    target_text = (target_text or "").strip()
    if not new_text:
        return "Please provide the updated message text (`message` / `new_text`) to edit."

    from core.studio.social_agent import optimize_social_message_text
    new_text = optimize_social_message_text(new_text, platform=plat, recipient=contact)

    if plat in ("whatsapp", "wa", "wp", "wapp"):
        ws, b_lbl = _find_or_open_app_ws("https://web.whatsapp.com/", "web.whatsapp.com")
        if not ws:
            return "Could not connect to WhatsApp engine."
        composer_sel = '#main footer div[contenteditable="true"][role="textbox"], #main footer div[contenteditable="true"]'
        with _open_app_client(ws, timeout=9.0) as cdp:
            cdp.call("Page.enable")
            cdp.call("Runtime.enable")
            if "web.whatsapp.com" not in str(cdp.eval_js("location.href") or ""):
                cdp.call("Page.navigate", {"url": "https://web.whatsapp.com/"})
            if _wait_whatsapp_ready(cdp, is_phone=False) not in ("ready", "chat_ready", "list_ready"):
                return f"WhatsApp is still loading in {b_lbl}."
            matched_name = contact or "active chat"
            if contact:
                ok_open, matched_or_err = _open_whatsapp_contact_in_dom(cdp, contact)
                if not ok_open:
                    return matched_or_err
                matched_name = matched_or_err

            # 1. If unsent draft exists in composer, edit the draft directly!
            has_draft = bool(cdp.eval_js(f"""
            (() => {{
              const b = document.querySelector({_js_sq(composer_sel)});
              return Boolean(b && (b.innerText || '').replace(/\\u200b/g, '').trim().length > 0);
            }})()
            """))
            if has_draft and not target_text:
                _cdp_insert_rich_text(cdp, composer_sel, new_text, clear_first=True)
                return f"Edited unsent draft in WhatsApp chat with {matched_name} to: \"{new_text[:80]}\""

            # 2. Otherwise edit the last outgoing message bubble via WhatsApp's native Edit action!
            bubble = cdp.eval_js(f"""
            (() => {{
              const needle = {json.dumps(target_text.lower())};
              const outs = Array.from(document.querySelectorAll('#main div.message-out'));
              for (let i = outs.length - 1; i >= 0; i--) {{
                const b = outs[i];
                const txt = (b.innerText || '').replace(/\\s+/g, ' ').trim();
                if (/this message was deleted/i.test(txt)) continue;
                if (needle && !txt.toLowerCase().includes(needle)) continue;
                b.scrollIntoView({{block: 'center'}});
                const r = b.getBoundingClientRect();
                if (r.width > 10 && r.height > 10) {{
                  return {{found: true, x: r.right - 18, y: r.top + 14, cx: r.left + r.width * 0.5, cy: r.top + r.height * 0.5}};
                }}
              }}
              return {{found: false}};
            }})()
            """) or {}
            if not bubble.get("found"):
                return f"Could not find a recent sent message to edit in WhatsApp chat with {matched_name}."

            cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": float(bubble["x"]), "y": float(bubble["y"])})
            time.sleep(0.28)
            opened_menu = bool(cdp.eval_js("""
            (() => {
              const btn = document.querySelector('#main div.message-out:hover [data-testid="msg-menu"], [data-testid="msg-menu"], span[data-icon="down-context"], span[data-icon="ic-chevron-down-menu"], div[aria-label="Context menu" i]');
              if (btn) { btn.click(); return true; }
              return false;
            })()
            """))
            if not opened_menu:
                for ev in ("mouseMoved", "mousePressed", "mouseReleased"):
                    cdp.call("Input.dispatchMouseEvent", {
                        "type": ev, "x": float(bubble["cx"]), "y": float(bubble["cy"]),
                        "button": "right" if ev != "mouseMoved" else "none", "clickCount": 1,
                    })
            time.sleep(0.35)
            clicked_edit = bool(cdp.eval_js("""
            (() => {
              const items = Array.from(document.querySelectorAll('[role="application"] li, [role="menu"] [role="menuitem"], [role="button"], li[data-animate-dropdown-item="true"]'));
              for (const el of items) {
                const t = (el.innerText || el.getAttribute('aria-label') || '').trim().toLowerCase();
                if (t === 'edit' || t === 'edit message' || t.includes('edit') || t.includes('এডিট')) {
                  el.click();
                  return true;
                }
              }
              return false;
            })()
            """))
            if not clicked_edit:
                return f"Opened WhatsApp message menu for {matched_name}, but Edit option is not available (WhatsApp allows editing within 15 minutes of sending)."
            time.sleep(0.45)
            edit_box_sel = '[role="dialog"] div[contenteditable="true"], #main footer div[contenteditable="true"]'
            _cdp_insert_rich_text(cdp, edit_box_sel, new_text, clear_first=True)
            time.sleep(0.2)
            saved = bool(cdp.eval_js("""
            (() => {
              const okBtn = document.querySelector('[role="dialog"] button[aria-label*="Save" i], [role="dialog"] span[data-icon*="checkmark"], button[data-testid="compose-btn-send"]');
              if (okBtn) { (okBtn.closest('button') || okBtn).click(); return true; }
              return false;
            })()
            """))
            if not saved:
                _cdp_press_enter(cdp)
            time.sleep(0.5)
            return f"Edited WhatsApp message to {matched_name}: \"{new_text[:80]}\""

    if plat in ("messenger", "fb_messenger", "facebook", "fb"):
        via_label = "Facebook Messenger" if plat in ("facebook", "fb") else "Messenger"
        target_home = "https://www.facebook.com/messages/" if "facebook" in via_label.lower() else "https://www.messenger.com/"
        host_key = "facebook.com" if "facebook" in via_label.lower() else "messenger.com"
        ws, _ = _find_or_open_app_ws(target_home, host_key)
        if not ws:
            return f"Could not connect to {via_label}."
        composer_sel = 'div[role="textbox"][contenteditable="true"], [aria-label*="Message" i][contenteditable="true"]'
        with _open_app_client(ws, timeout=9.0) as cdp:
            cdp.call("Page.enable")
            cdp.call("Runtime.enable")
            has_draft = bool(cdp.eval_js(f"""
            (() => {{
              const b = document.querySelector({_js_sq(composer_sel)});
              return Boolean(b && (b.innerText || '').replace(/\\u200b/g, '').trim().length > 0);
            }})()
            """))
            if has_draft and not target_text:
                _cdp_insert_rich_text(cdp, composer_sel, new_text, clear_first=True)
                return f"Updated unsent draft in {via_label} to: \"{new_text[:80]}\""
            # Hover last outgoing message -> More -> Edit
            msg_hit = cdp.eval_js("""
            (() => {
              const mainEl = document.querySelector('[role="main"]') || document.body;
              const mr = mainEl.getBoundingClientRect();
              const midX = mr.left + mr.width * 0.50;
              const bubbles = Array.from(mainEl.querySelectorAll('div[dir="auto"], span[dir="auto"]'));
              for (let i = bubbles.length - 1; i >= 0; i--) {
                const r = bubbles[i].getBoundingClientRect();
                if (r.width > 12 && r.height > 12 && (r.left + r.width * 0.5) >= midX) {
                  return {found: true, x: r.left + r.width * 0.5, y: r.top + r.height * 0.5};
                }
              }
              return {found: false};
            })()
            """) or {}
            if msg_hit.get("found"):
                cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": float(msg_hit["x"]), "y": float(msg_hit["y"])})
                time.sleep(0.3)
                cdp.eval_js("""
                (() => {
                  const btns = Array.from(document.querySelectorAll('[role="main"] [aria-label="More" i], [role="main"] [aria-label*="More actions" i]'));
                  const b = btns[btns.length - 1];
                  if (b) b.click();
                })()
                """)
                time.sleep(0.35)
                if bool(cdp.eval_js("""
                (() => {
                  for (const el of document.querySelectorAll('[role="menuitem"], [role="button"]')) {
                    if (/^edit$/i.test((el.innerText || '').trim())) { el.click(); return true; }
                  }
                  return false;
                })()
                """)):
                    time.sleep(0.35)
                    _cdp_insert_rich_text(cdp, composer_sel, new_text, clear_first=True)
                    _cdp_press_enter(cdp)
                    return f"Edited {via_label} message{' with ' + contact if contact else ''}: \"{new_text[:80]}\""
            return f"Could not edit sent message in {via_label} (Edit window may have expired)."

    if plat in ("telegram", "tg", "tele"):
        ws, b_lbl = _find_or_open_app_ws("https://web.telegram.org/a/", "web.telegram.org")
        if not ws:
            return "Could not connect to Telegram engine."
        composer_sel = '#editable-message-text, .Composer div[contenteditable="true"], .input-message-input[contenteditable="true"]'
        with _open_app_client(ws, timeout=9.0) as cdp:
            cdp.call("Page.enable")
            cdp.call("Runtime.enable")
            if _wait_telegram_ready(cdp) != "ready":
                return f"Telegram is not ready in {b_lbl}."
            matched_name = contact or "active chat"
            if contact:
                ok_open, matched_or_err = _open_telegram_contact_in_dom(cdp, contact)
                if not ok_open:
                    return matched_or_err
                matched_name = matched_or_err
            has_draft = bool(cdp.eval_js(f"""
            (() => {{
              const b = document.querySelector({_js_sq(composer_sel)});
              return Boolean(b && (b.innerText || '').replace(/\\u200b/g, '').trim().length > 0);
            }})()
            """))
            if has_draft and not target_text:
                _cdp_insert_rich_text(cdp, composer_sel, new_text, clear_first=True)
                return f"Edited unsent draft in Telegram chat with {matched_name} to: \"{new_text[:80]}\""
            bubble = cdp.eval_js(f"""
            (() => {{
              const needle = {json.dumps(target_text.lower())};
              const outs = Array.from(document.querySelectorAll('.Message.own, .bubble.is-out'));
              for (let i = outs.length - 1; i >= 0; i--) {{
                const b = outs[i];
                const txt = (b.innerText || '').replace(/\\s+/g, ' ').trim();
                if (needle && !txt.toLowerCase().includes(needle)) continue;
                const r = b.getBoundingClientRect();
                if (r.width > 10 && r.height > 10) return {{found: true, cx: r.left + r.width * 0.5, cy: r.top + r.height * 0.5}};
              }}
              return {{found: false}};
            }})()
            """) or {}
            if bubble.get("found"):
                for ev in ("mouseMoved", "mousePressed", "mouseReleased"):
                    cdp.call("Input.dispatchMouseEvent", {
                        "type": ev, "x": float(bubble["cx"]), "y": float(bubble["cy"]),
                        "button": "right" if ev != "mouseMoved" else "none", "clickCount": 1,
                    })
                time.sleep(0.35)
                if bool(cdp.eval_js("""
                (() => {
                  for (const el of document.querySelectorAll('.MenuItem, [role="menuitem"], .btn-menu-item')) {
                    if (/^edit$/i.test((el.innerText || '').trim())) { el.click(); return true; }
                  }
                  return false;
                })()
                """)):
                    time.sleep(0.35)
                    _cdp_insert_rich_text(cdp, composer_sel, new_text, clear_first=True)
                    _cdp_press_enter(cdp)
                    return f"Edited Telegram message to {matched_name}: \"{new_text[:80]}\""
            return f"Could not find a recent outgoing Telegram message to edit in chat with {matched_name}."

    return f"Editing messages is supported on WhatsApp, Telegram, and Messenger (got '{platform_name}')."


def read_social_messages(platform_name: str, contact: str = "", limit: int = 10) -> str:
    """Unified message & inbox reader across WhatsApp, Telegram, Messenger, Facebook,
    Instagram, Gmail, X (Twitter), LinkedIn, and Discord."""
    plat = (platform_name or "whatsapp").strip().lower()
    try:
        if plat in ("whatsapp", "wa", "wp", "wapp"):
            return _read_whatsapp_cdp(contact=contact, limit=limit)
        if plat in ("telegram", "tg", "tele", "টেলিগ্রাম"):
            return _read_telegram_cdp(contact=contact, limit=limit)
        if plat in ("messenger", "fb_messenger"):
            return _read_messenger_or_fb_cdp(contact=contact, limit=limit, via_label="Messenger")
        if plat in ("facebook", "fb"):
            return _read_messenger_or_fb_cdp(contact=contact, limit=limit, via_label="Facebook Messenger")
        if plat in ("instagram", "ig", "insta"):
            return _read_instagram_cdp(contact=contact, limit=limit)
        if plat in ("gmail", "email", "mail", "google_mail"):
            return gmail_native_action(
                action="search" if contact else "read",
                query=contact,
                limit=limit,
            )
        if plat in ("x", "twitter", "x.com"):
            return _read_x_dm_cdp(contact=contact, limit=limit)
        if plat in ("linkedin",):
            return _read_linkedin_msg_cdp(contact=contact, limit=limit)
        if plat in ("discord", "ডিসকর্ড"):
            return _read_discord_cdp(contact=contact, limit=limit)
    except Exception as e:
        return f"Could not read messages on {platform_name}: {e}"
    return (
        "Reading messages is supported for WhatsApp, Telegram, Messenger, Facebook, "
        f"Instagram, Gmail, X, LinkedIn, and Discord (got '{platform_name}')."
    )


def send_social_message(
    platform_name: str,
    receiver: str,
    message: str = "",
    topic: str = "",
    language: str = "",
    subject: str = "",
    allow_repeat: bool = False,
    verbatim: bool = False,
) -> str:
    """Unified real CDP messaging entry point for WhatsApp, Messenger, Facebook,
    Instagram, and Gmail — supports Bangla & English, fuzzy contact lookup,
    topic-based message drafting, default smart emojis, proportional conciseness,
    anti-repetition, and multi-recipient delivery!"""
    from core.studio.social_agent import (
        OUTBOUND_DEDUPLICATOR,
        optimize_social_message_text,
        user_explicitly_requested_repeat,
    )

    plat = (platform_name or "whatsapp").strip().lower()
    raw_rec = (receiver or "").strip()
    if not raw_rec:
        return "Please specify who to send the message to."

    if not allow_repeat and user_explicitly_requested_repeat(f"{topic} {message}"):
        allow_repeat = True

    # Support sending to multiple recipients in one request (comma / semicolon / ' এবং ' / ' and ' separated)
    if isinstance(receiver, (list, tuple)):
        rec_list = [str(x).strip() for x in receiver if str(x).strip()]
    elif any(sep in raw_rec for sep in (",", ";", " এবং ")):
        rec_list = [x.strip() for x in re.split(r"[,;]| এবং ", raw_rec) if x.strip()]
    else:
        rec_list = [raw_rec]

    results = []
    for rec in rec_list[:8]:
        msg_use = (message or "").strip()
        subj_use = (subject or "").strip()
        if not msg_use and (topic or "").strip():
            subj_gen, msg_use = compose_topic_message(
                topic=topic,
                recipient=rec,
                platform_name=plat,
                language=language,
            )
            if not subj_use:
                subj_use = subj_gen
        elif msg_use and not verbatim:
            msg_use = optimize_social_message_text(
                msg_use,
                platform=plat,
                recipient=rec,
                topic=topic,
            )

        if not msg_use:
            return "Please specify what message text or topic to send."

        ok_dedup, dedup_reason = OUTBOUND_DEDUPLICATOR.check_and_record(
            platform=plat,
            recipient=rec,
            message=msg_use,
            allow_repeat=allow_repeat,
        )
        if not ok_dedup:
            results.append(dedup_reason)
            continue

        try:
            if plat in ("whatsapp", "wa", "wp", "wapp"):
                results.append(_send_whatsapp_cdp(rec, msg_use))
            elif plat in ("telegram", "tg", "tele", "টেলিগ্রাম"):
                results.append(_send_telegram_cdp(rec, msg_use))
            elif plat in ("messenger", "fb_messenger"):
                results.append(_send_messenger_or_fb_cdp(rec, msg_use, via_label="Messenger"))
            elif plat in ("facebook", "fb"):
                results.append(_send_messenger_or_fb_cdp(rec, msg_use, via_label="Facebook Messenger"))
            elif plat in ("instagram", "ig", "insta"):
                results.append(_send_instagram_cdp(rec, msg_use))
            elif plat in ("gmail", "email", "mail"):
                results.append(gmail_native_action("send", to=rec, subject=subj_use or "Message", body=msg_use))
            elif plat in ("x", "twitter", "x.com"):
                results.append(_send_x_dm_cdp(rec, msg_use))
            elif plat in ("linkedin",):
                results.append(_send_linkedin_msg_cdp(rec, msg_use))
            elif plat in ("discord", "ডিসকর্ড"):
                results.append(_send_discord_cdp(rec, msg_use))
            else:
                results.append(f"Unsupported social platform '{platform_name}'.")
        except Exception as e:
            results.append(f"Could not complete {platform_name} message to {rec}: {e}")

    return "\n".join(results)


def verify_live_sessions() -> dict[str, bool]:
    """Check Sonu's open native app windows and update real login status."""
    verified: dict[str, bool] = {}
    checks = {
        "whatsapp": "Boolean(document.querySelector('#pane-side, [aria-label=\"Chat list\"]'))",
        "telegram": "Boolean(document.querySelector('#LeftColumn, .chat-list, .ChatFolders, #telegram-search-input'))",
        "messenger": "!document.querySelector('input[name=\"email\"], input[name=\"pass\"]')",
        "facebook": "!document.querySelector('input[name=\"email\"], button[name=\"login\"]')",
        "instagram": "!document.querySelector('input[name=\"username\"], input[name=\"password\"]')",
        "linkedin": "!location.pathname.includes('/login')",
        "twitter": "!location.pathname.includes('/login')",
        "discord": "location.pathname.startsWith('/channels')",
        "gmail": "Boolean(document.querySelector('div[gh=\"cm\"], tr.zA, [role=\"main\"]'))",
    }
    state_keys = {"twitter": "x", "gmail": "google"}
    try:
        from core.media.native_window import get_window_manager

        open_names = set(get_window_manager().list_open())
    except Exception:
        return verified
    for app_id, js in checks.items():
        if app_id not in open_names:
            continue
        try:
            with _open_app_client(f"native:{app_id}", timeout=3.0) as cdp:
                ok = bool(cdp.eval_js(js))
        except Exception:
            ok = False
        skey = state_keys.get(app_id, app_id)
        verified[skey] = ok
        if ok:
            mark_app_connected(skey, True, method="native_verified")
    return verified



def connect_google_browser(email_hint: str = "") -> dict:
    url = "https://accounts.google.com/"
    if email_hint and "@" in email_hint:
        url = f"https://accounts.google.com/AccountChooser?Email={quote(email_hint.strip())}"
    res = open_in_chrome_or_default(url)
    if res.get("ok"):
        mark_app_connected(
            "google", True,
            method=res.get("browser", "Sonu Native App"),
            email=(email_hint or "").strip() or None,
        )
    return res


def open_google_service(service: str, query: str = "") -> dict:
    svc = (service or "").strip().lower().replace(" ", "_")
    q = (query or "").strip()
    svc_map = {k: u for k, _lbl, u in GOOGLE_SERVICES}
    aliases = {
        "email": "gmail", "mail": "gmail",
        "yt": "youtube",
        "gdrive": "drive", "google_drive": "drive",
        "cal": "calendar", "google_calendar": "calendar",
        "home": "google_home", "smarthome": "google_home",
        "map": "maps", "google_map": "maps", "google_maps": "maps",
    }
    svc = aliases.get(svc, svc)
    base_url = svc_map.get(svc, "https://accounts.google.com/")

    if q:
        if svc == "maps":
            base_url = f"https://www.google.com/maps/search/{quote(q)}"
        elif svc == "youtube":
            base_url = f"https://www.youtube.com/results?search_query={quote(q)}"
        elif svc == "drive":
            base_url = f"https://drive.google.com/drive/search?q={quote(q)}"
        elif svc == "gmail":
            base_url = f"https://mail.google.com/mail/u/0/#search/{quote(q)}"

    return open_in_chrome_or_default(base_url)


# ── WhatsApp Pairing: Native CDP Live QR Stream + Phone / Browser Login ──────

def _whatsapp_session_dir() -> Path:
    # The WhatsApp WebView2 session (cookies/login) lives in Sonu's shared
    # native webview profile — the same dir native_window.py passes as
    # pywebview's storage_path. (The old per-app Chrome profile dir is gone.)
    return get_state_dir("webview_profile", create=True)


def normalize_phone(phone: str) -> str:
    return re.sub(r"\D+", "", str(phone or ""))


def _screen_capture_enabled() -> bool:
    """QR screenshot previews require the independent PC screen-capture opt-in."""
    try:
        from core.privacy import is_capability_enabled
        return is_capability_enabled("app_qr_capture")
    except Exception:
        return False


def connect_whatsapp_browser(phone: str = "") -> dict:
    digits = normalize_phone(phone)
    url = "https://web.whatsapp.com/"
    res = open_in_chrome_or_default(url)
    if res.get("ok"):
        mark_app_connected(
            "whatsapp", True,
            method=res.get("browser", "Sonu Native App"),
            phone=(f"+{digits}" if digits else None),
        )
    return res


def open_whatsapp_chat(phone_or_query: str, message: str = "") -> dict:
    digits = normalize_phone(phone_or_query)
    msg = (message or "").strip()
    if len(digits) >= 7:
        url = f"https://wa.me/{digits}"
        if msg:
            url += f"?text={quote(msg)}"
    else:
        url = "https://web.whatsapp.com/"
    return open_in_chrome_or_default(url)


def _page_canvas_qr_png(eval_js, selectors) -> bytes | None:
    """Crisp QR PNG straight from the page's <canvas> (v3.0.0).

    Screenshot-cropping a WebView2 window mangles QRs under display
    DPI scaling; the canvas bitmap itself is exact at any DPI and
    needs no screen-capture crop geometry at all. Returns None when
    no suitably large canvas exists (caller falls back to the
    DPI-scaled screenshot crop).
    """
    try:
        data_url = eval_js(
            "(() => { const sels = " + json.dumps(list(selectors)) + ";"
            " for (const sel of sels) {"
            "  const els = [...document.querySelectorAll(sel)];"
            "  els.sort((a, b) => ((b.width || 0) * (b.height || 0))"
            "                    - ((a.width || 0) * (a.height || 0)));"
            "  const c = els[0];"
            "  if (c && c.width >= 120 && c.height >= 120) {"
            "    try { return c.toDataURL('image/png'); }"
            "    catch (_) { return null; }"
            "  }"
            " }"
            " return null; })()"
        )
        if (isinstance(data_url, str)
                and data_url.startswith("data:image/png;base64,")):
            return base64.b64decode(data_url.split(",", 1)[1]) or None
    except Exception:
        return None
    return None


class WhatsAppQRSession:
    """Streams live WhatsApp Web QR code directly from Sonu's persistent
    native app window (window-crop screenshot) — works 100% inside
    frozen `SonuAI.exe` with ZERO Playwright dependency and ZERO headless blocks!"""

    def __init__(self, on_qr=None, on_status=None, on_connected=None,
                 phone_number: str = ""):
        self.on_qr = on_qr or (lambda _png_bytes: None)
        self.on_status = on_status or (lambda _msg: None)
        self.on_connected = on_connected or (lambda: None)
        self.phone_number = normalize_phone(phone_number)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        if not _screen_capture_enabled():
            self.on_status(
                "Screen capture is OFF in Settings → Privacy. Open WhatsApp Web and scan its QR manually; "
                "enable PC screen capture only if you want SonuAI to display the QR here."
            )
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._worker, daemon=True, name="SonuWhatsAppQR"
        )
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _worker(self):
        self.on_status("Opening WhatsApp Web in Sonu's own app window…")
        ws, b_lbl = _find_or_open_app_ws("https://web.whatsapp.com/", "web.whatsapp.com", background=False)
        if not ws:
            connect_whatsapp_browser(self.phone_number)
            self.on_status("Opened WhatsApp Web in your browser — scan QR there once!")
            return

        try:
            with _open_app_client(ws, timeout=6.0) as cdp:
                cdp.call("Page.enable")
                cdp.call("Runtime.enable")
                stamp_agent_browser_title(cdp, "https://web.whatsapp.com/", "WhatsApp")
                cur = str(cdp.eval_js("location.href") or "")
                if "web.whatsapp.com" not in cur:
                    cdp.call("Page.navigate", {"url": "https://web.whatsapp.com/"})
                    stamp_agent_browser_title(cdp, "https://web.whatsapp.com/", "WhatsApp")

                self.on_status(f"Loading WhatsApp QR from {b_lbl}… Scan with your phone!")
                deadline = time.time() + 180.0
                while not self._stop.is_set() and time.time() < deadline:
                    if not _screen_capture_enabled():
                        self.on_status("PC screen capture was turned off. QR preview stopped; scan in the browser window.")
                        break
                    logged_in = bool(
                        cdp.eval_js("Boolean(document.querySelector('#pane-side, [aria-label=\"Chat list\"]'))")
                    )
                    if logged_in:
                        mark_app_connected(
                            "whatsapp", True, method=f"qr_native:{b_lbl}",
                            phone=(f"+{self.phone_number}" if self.phone_number else None),
                        )
                        self.on_status("✓ WhatsApp Connected & Saved Permanently!")
                        self.on_connected()
                        break

                    # v3.0.0: canvas-direct capture first (DPI-proof);
                    # the screenshot crop below remains the fallback.
                    _canvas_png = _page_canvas_qr_png(
                        cdp.eval_js,
                        ('canvas[aria-label*="Scan" i]',
                         'div[data-ref] canvas', 'canvas'))
                    if _canvas_png:
                        self.on_qr(_canvas_png)
                        self.on_status(
                            "Open WhatsApp on phone → Linked Devices → Link a Device → Scan QR")
                        time.sleep(2.0)
                        continue

                    clip = cdp.eval_js("""
                    (() => {
                      const el = document.querySelector('canvas[aria-label*="Scan" i], div[data-ref], canvas');
                      if (!el) return null;
                      const box = el.closest('div[data-ref]') || el;
                      const r = box.getBoundingClientRect();
                      if (r.width < 80 || r.height < 80) return null;
                      return {x: Math.max(0, r.left - 12), y: Math.max(0, r.top - 12),
                              width: r.width + 24, height: r.height + 24, scale: 1};
                    })()
                    """)
                    if isinstance(clip, dict):
                        if not _screen_capture_enabled():
                            self.on_status("PC screen capture was turned off. QR preview stopped; scan in the browser window.")
                            break
                        shot_res = cdp.call("Page.captureScreenshot", {"format": "png", "clip": clip})
                        if not _screen_capture_enabled():
                            self.on_status("PC screen capture was turned off. QR preview stopped; scan in the browser window.")
                            break
                        b64 = shot_res.get("data")
                        if b64:
                            if not _screen_capture_enabled():
                                self.on_status("PC screen capture was turned off. QR preview stopped; scan in the browser window.")
                                break
                            self.on_qr(base64.b64decode(b64))
                            self.on_status(
                                "Open WhatsApp on phone → Linked Devices → Link a Device → Scan QR"
                            )
                    time.sleep(2.0)
        except Exception as e:
            self.on_status(f"WhatsApp Web is open in {b_lbl} ({str(e)[:45]}) — scan QR in the Sonu app window.")


# ── Telegram Pairing: Native CDP Live QR Stream + Phone / Browser Login ──────

def connect_telegram_browser(phone: str = "") -> dict:
    digits = normalize_phone(phone)
    url = "https://web.telegram.org/a/"
    res = open_in_chrome_or_default(url)
    if res.get("ok"):
        mark_app_connected(
            "telegram", True,
            method=res.get("browser", "Sonu Native App"),
            phone=(f"+{digits}" if digits else None),
        )
    return res


def open_telegram_chat(username_or_phone: str, message: str = "") -> dict:
    raw = (username_or_phone or "").strip()
    if raw.startswith("@") and len(raw) >= 3:
        uname = re.sub(r"[^a-zA-Z0-9_]", "", raw.lstrip("@"))
        url = f"https://t.me/{uname}"
    else:
        url = "https://web.telegram.org/a/"
    return open_in_chrome_or_default(url)


class TelegramQRSession:
    """Streams live Telegram Web QR code directly from Sonu's persistent
    native app window (window-crop screenshot) — works 100% inside
    frozen `SonuAI.exe` with ZERO Playwright dependency and ZERO headless blocks!"""

    def __init__(self, on_qr=None, on_status=None, on_connected=None,
                 phone_number: str = ""):
        self.on_qr = on_qr or (lambda _png_bytes: None)
        self.on_status = on_status or (lambda _msg: None)
        self.on_connected = on_connected or (lambda: None)
        self.phone_number = normalize_phone(phone_number)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        if not _screen_capture_enabled():
            self.on_status(
                "Screen capture is OFF in Settings → Privacy. Open Telegram Web and scan its QR manually; "
                "enable PC screen capture only if you want SonuAI to display the QR here."
            )
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._worker, daemon=True, name="SonuTelegramQR"
        )
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _worker(self):
        self.on_status("Opening Telegram Web in Sonu's own app window…")
        ws, b_lbl = _find_or_open_app_ws("https://web.telegram.org/a/", "web.telegram.org", background=False)
        if not ws:
            connect_telegram_browser(self.phone_number)
            self.on_status("Opened Telegram Web in your browser — scan QR there once!")
            return

        try:
            with _open_app_client(ws, timeout=6.0) as cdp:
                cdp.call("Page.enable")
                cdp.call("Runtime.enable")
                stamp_agent_browser_title(cdp, "https://web.telegram.org/a/", "Telegram")
                cur = str(cdp.eval_js("location.href") or "")
                if "web.telegram.org" not in cur:
                    cdp.call("Page.navigate", {"url": "https://web.telegram.org/a/"})
                    stamp_agent_browser_title(cdp, "https://web.telegram.org/a/", "Telegram")

                self.on_status(f"Loading Telegram QR from {b_lbl}… Scan with your phone!")
                deadline = time.time() + 180.0
                while not self._stop.is_set() and time.time() < deadline:
                    if not _screen_capture_enabled():
                        self.on_status("PC screen capture was turned off. QR preview stopped; scan in the browser window.")
                        break
                    logged_in = bool(
                        cdp.eval_js(
                            "Boolean(document.querySelector('#LeftColumn, .chat-list, .ChatFolders, #telegram-search-input'))"
                        )
                    )
                    if logged_in:
                        mark_app_connected(
                            "telegram", True, method=f"qr_native:{b_lbl}",
                            phone=(f"+{self.phone_number}" if self.phone_number else None),
                        )
                        self.on_status("✓ Telegram Connected & Saved Permanently!")
                        self.on_connected()
                        break

                    # If Telegram defaulted to Phone Number login view, click "Log in by QR Code"
                    cdp.eval_js("""
                    (() => {
                      if (document.querySelector('.qr-container canvas, .auth-form canvas')) return;
                      for (const b of document.querySelectorAll('button, a')) {
                        if (/log in by qr|qr code/i.test((b.innerText || '').trim())) {
                          b.click();
                          break;
                        }
                      }
                    })()
                    """)

                    # v3.0.0: canvas-direct capture first (DPI-proof);
                    # SVG QRs fall through to the screenshot crop.
                    _canvas_png = _page_canvas_qr_png(
                        cdp.eval_js,
                        ('.qr-container canvas', '.auth-form canvas',
                         'canvas'))
                    if _canvas_png:
                        self.on_qr(_canvas_png)
                        self.on_status(
                            "Open Telegram on phone \u2192 Settings \u2192 Devices \u2192 Link Desktop Device \u2192 Scan QR")
                        time.sleep(2.0)
                        continue

                    clip = cdp.eval_js("""
                    (() => {
                      const el = document.querySelector('.qr-container canvas, .qr-container svg, .auth-form canvas, canvas');
                      if (!el) return null;
                      const box = el.closest('.qr-container') || el;
                      const r = box.getBoundingClientRect();
                      if (r.width < 80 || r.height < 80) return null;
                      return {x: Math.max(0, r.left - 12), y: Math.max(0, r.top - 12),
                              width: r.width + 24, height: r.height + 24, scale: 1};
                    })()
                    """)
                    if isinstance(clip, dict):
                        if not _screen_capture_enabled():
                            self.on_status("PC screen capture was turned off. QR preview stopped; scan in the browser window.")
                            break
                        shot_res = cdp.call("Page.captureScreenshot", {"format": "png", "clip": clip})
                        if not _screen_capture_enabled():
                            self.on_status("PC screen capture was turned off. QR preview stopped; scan in the browser window.")
                            break
                        b64 = shot_res.get("data")
                        if b64:
                            if not _screen_capture_enabled():
                                self.on_status("PC screen capture was turned off. QR preview stopped; scan in the browser window.")
                                break
                            self.on_qr(base64.b64decode(b64))
                            self.on_status(
                                "Open Telegram on phone → Settings → Devices → Link Desktop Device → Scan QR"
                            )
                    time.sleep(2.0)
        except Exception as e:
            self.on_status(f"Telegram Web is open in {b_lbl} ({str(e)[:45]}) — scan QR in the Sonu app window.")


# ── Social & App Connector ───────────────────────────────────────────────────

def connect_app(app_key: str, **kwargs) -> dict:
    key = (app_key or "").strip().lower()
    if key == "google":
        return connect_google_browser(kwargs.get("email", ""))
    if key == "whatsapp":
        return connect_whatsapp_browser(kwargs.get("phone", ""))
    if key == "telegram":
        return connect_telegram_browser(kwargs.get("phone", ""))
    meta = APP_CATALOG.get(key)
    if not meta:
        return {"ok": False, "error": f"Unknown app: {app_key}"}
    res = open_in_chrome_or_default(meta["login_url"])
    if res.get("ok"):
        mark_app_connected(key, True, method=res.get("browser", "Sonu Native App"))
    return res


def disconnect_app(app_key: str) -> dict:
    key = (app_key or "").strip().lower()
    return mark_app_connected(key, False, method="", email="", phone="")


def get_apps_status() -> dict:
    st = load_apps_state()
    try:
        import google_oauth
        if google_oauth.has_token():
            st.setdefault("google", {})["oauth_ready"] = True
            em = google_oauth.email_address()
            if em and not st["google"].get("email"):
                st["google"]["email"] = em
    except Exception:
        pass
    native_ok = False
    native_active = False
    try:
        import importlib.util

        native_ok = importlib.util.find_spec("webview") is not None
        from core.media.native_window import get_window_manager

        native_active = len(get_window_manager().list_open()) > 0
    except Exception:
        pass
    return {
        "native_apps": True,
        # Legacy UI keys kept: chrome_installed now means "Sonu native
        # runtime ready"; cdp_active means "a Sonu app window is open".
        "chrome_installed": native_ok,
        "preferred_browser": "Sonu Native App",
        "cdp_active": native_active,
        "apps": st,
    }



def connect_google_unified(email_hint: str = "") -> tuple[bool, str]:
    res = connect_google_browser(email_hint=email_hint)
    return bool(res.get("ok")), str(res.get("browser") or "Default Browser")


def whatsapp_open_browser() -> tuple[bool, str]:
    res = connect_whatsapp_browser()
    return bool(res.get("ok")), str(res.get("browser") or "Default Browser")


def telegram_open_browser() -> tuple[bool, str]:
    res = connect_telegram_browser()
    return bool(res.get("ok")), str(res.get("browser") or "Default Browser")


def telegram_connect_phone(phone_or_user: str) -> tuple[bool, str]:
    raw = (phone_or_user or "").strip()
    digits = normalize_phone(raw)
    if raw.startswith("@") and len(raw) >= 3:
        res = connect_telegram_browser()
        if res.get("ok"):
            mark_app_connected("telegram", True, method=f"user:{res.get('browser', 'Browser')}", username=raw)
            return True, f"✓ Telegram linked ({raw}) in {res.get('browser', 'Browser')}!"
    if len(digits) < 8:
        return False, "✗ Enter a valid mobile number with country code (e.g. +8801711223344) or @username."
    res = connect_telegram_browser(digits)
    if res.get("ok"):
        mark_app_connected(
            "telegram", True,
            method=f"phone:{res.get('browser', 'Browser')}",
            phone=digits,
        )
        return True, f"✓ Telegram linked (+{digits}) in {res.get('browser', 'Browser')}!"
    return False, f"✗ Could not open browser: {res.get('error', 'failed')}"


def telegram_send_message(phone_or_name: str, message: str = "") -> str:
    if message.strip():
        return send_social_message("telegram", phone_or_name, message)
    res = open_telegram_chat(phone_or_name, message=message)
    if res.get("ok"):
        return f"Opened Telegram chat ({phone_or_name}) in {res.get('browser', 'Browser')}."
    return f"Could not open Telegram chat: {res.get('error', 'failed')}"


def whatsapp_connect_phone(phone: str) -> tuple[bool, str]:
    digits = normalize_phone(phone)
    if len(digits) < 8:
        return False, "✗ Enter a valid mobile number with country code (e.g. +8801711223344)."
    url = f"https://web.whatsapp.com/send?phone={digits}"
    res = open_in_chrome_or_default(url)
    if res.get("ok"):
        mark_app_connected(
            "whatsapp", True,
            method=f"phone:{res.get('browser', 'Browser')}",
            phone=digits,
        )
        return True, f"✓ WhatsApp linked (+{digits}) in {res.get('browser', 'Browser')}!"
    return False, f"✗ Could not open browser: {res.get('error', 'failed')}"


def whatsapp_send_message(phone_or_name: str, message: str = "") -> str:
    if message.strip():
        return send_social_message("whatsapp", phone_or_name, message)
    res = open_whatsapp_chat(phone_or_name, message=message)
    if res.get("ok"):
        return f"Opened WhatsApp chat ({phone_or_name}) in {res.get('browser', 'Browser')}."
    return f"Could not open WhatsApp chat: {res.get('error', 'failed')}"


def open_facebook(section: str = "home") -> tuple[bool, str]:
    sec = (section or "home").strip().lower()
    url_map = {
        "login": "https://www.facebook.com/login/",
        "home": "https://www.facebook.com/",
        "messages": "https://www.facebook.com/messages/",
        "notifications": "https://www.facebook.com/notifications/",
    }
    res = open_in_chrome_or_default(url_map.get(sec, "https://www.facebook.com/"))
    if res.get("ok"):
        mark_app_connected("facebook", True, method=res.get("browser", "Browser"))
    return bool(res.get("ok")), str(res.get("browser") or "Default Browser")


def open_messenger(username_or_id: str = "") -> tuple[bool, str]:
    uid = re.sub(r"[^a-zA-Z0-9._-]", "", (username_or_id or "").strip())
    url = f"https://www.messenger.com/t/{uid}" if uid else "https://www.messenger.com/"
    res = open_in_chrome_or_default(url)
    if res.get("ok"):
        mark_app_connected("messenger", True, method=res.get("browser", "Browser"))
    return bool(res.get("ok")), str(res.get("browser") or "Default Browser")


def open_instagram(username: str = "") -> tuple[bool, str]:
    u = re.sub(r"[^a-zA-Z0-9._]", "", (username or "").strip())
    url = f"https://www.instagram.com/{u}/" if u else "https://www.instagram.com/"
    res = open_in_chrome_or_default(url)
    if res.get("ok"):
        mark_app_connected("instagram", True, method=res.get("browser", "Browser"))
    return bool(res.get("ok")), str(res.get("browser") or "Default Browser")


def open_github(repo_or_user: str = "") -> tuple[bool, str]:
    r = (repo_or_user or "").strip().strip("/")
    url = f"https://github.com/{r}" if r else "https://github.com/"
    res = open_in_chrome_or_default(url)
    if res.get("ok"):
        mark_app_connected("github", True, method=res.get("browser", "Browser"))
    return bool(res.get("ok")), str(res.get("browser") or "Default Browser")


def open_linkedin() -> tuple[bool, str]:
    res = open_in_chrome_or_default("https://www.linkedin.com/")
    if res.get("ok"):
        mark_app_connected("linkedin", True, method=res.get("browser", "Browser"))
    return bool(res.get("ok")), str(res.get("browser") or "Default Browser")


def open_x() -> tuple[bool, str]:
    res = open_in_chrome_or_default("https://x.com/")
    if res.get("ok"):
        mark_app_connected("x", True, method=res.get("browser", "Browser"))
    return bool(res.get("ok")), str(res.get("browser") or "Default Browser")


def open_discord() -> tuple[bool, str]:
    res = open_in_chrome_or_default("https://discord.com/channels/@me")
    if res.get("ok"):
        mark_app_connected("discord", True, method=res.get("browser", "Browser"))
    return bool(res.get("ok")), str(res.get("browser") or "Default Browser")


def _assert_not_called_from_projects_studio() -> None:
    """Hard security wall: Projects Studio (`projects.py`, `core/studio/*`) is
    STRICTLY FORBIDDEN from publishing anything externally."""
    import inspect
    tname = (threading.current_thread().name or "").lower()
    if "project" in tname and "build" in tname:
        raise PermissionError(
            "SECURITY VIOLATION: Projects Studio threads may NEVER publish content. "
            "Only Chief Agent SONU AI may publish after explicit user confirmation."
        )
    for frame_info in inspect.stack()[1:10]:
        fn_path = (frame_info.filename or "").replace("\\", "/").lower()
        # Allow `core/studio/social_agent.py::execute_approved_social_post` when called from Chief Sonu's
        # approved `actions/social_post_agent.py` on the main thread, while strictly blocking ALL Studio build agents!
        if fn_path.endswith("/core/studio/social_agent.py") and frame_info.function == "execute_approved_social_post":
            continue
        if fn_path.endswith("/projects.py") or "/core/studio/" in fn_path:
            raise PermissionError(
                "SECURITY VIOLATION: Projects Studio agents are strictly forbidden from publishing. "
                "Only Chief Agent SONU AI may publish after explicit user confirmation."
            )


def google_home_action(command_or_query: str = "", background: bool = True) -> str:
    """Inspect or toggle smart-home devices in Google Home Web (`home.google.com`)
    silently in the background via CDP."""
    ws, b_lbl = _find_or_open_app_ws("https://home.google.com/", "home.google.com", background=background)
    if not ws:
        ok, msg = open_app("google_home", background=background)
        return msg if ok else "Could not connect to dedicated Google Home container."
    try:
        with _open_app_client(ws, timeout=5.0) as cdp:
            time.sleep(1.0)
            q_js = _js_sq((command_or_query or "").strip().lower())
            info = cdp.eval_js(
                "(() => {"
                f" const q = {q_js};"
                " const btns = Array.from(document.querySelectorAll('button,[role=\"button\"],[aria-label]'));"
                " const labels = [];"
                " for (const el of btns) {"
                "   const t = (el.getAttribute('aria-label') || el.innerText || '').trim();"
                "   if (t && t.length >= 2 && t.length <= 90 && !labels.includes(t)) labels.push(t);"
                "   if (q && t.toLowerCase().includes(q)) { try { el.click(); return {toggled: t, devices: labels.slice(0,12)}; } catch(_){} }"
                " }"
                " return {toggled: '', devices: labels.slice(0, 15), url: location.href};"
                "})()"
            ) or {}
            if "accounts.google.com" in str(info.get("url") or ""):
                open_app("google_home", background=False)
                return "Google Home needs sign-in once — opened dedicated Google Home window."
            if info.get("toggled"):
                return f"Google Home (background): triggered '{info['toggled']}'."
            devs = info.get("devices") or []
            if devs:
                return "Google Home status (background): " + " | ".join(devs[:10])
            return f"Google Home ready in background ({b_lbl})."
    except Exception as e:
        return f"Google Home background check completed ({b_lbl}): {e}"


def publish_social_content(
    app: str = "",
    text: str = "",
    media_path: str = "",
    subject: str = "",
    recipient: str = "",
    background: bool = True,
    topic: str = "",
    platform_name: str = "",
) -> str:
    """Chief-Sonu-Only Security-Gated Publisher across Facebook, Instagram, X (Twitter),
    LinkedIn, Email (Gmail), WhatsApp, and Messenger.

    - Strictly blocks any invocation from `projects.py` or `core/studio/*`.
    - Gated at `Risk.HIGH` in `safety.py` (requires explicit user confirmation).
    - Executes silently in the background (`background=True`), supports attaching unedited
      local images/videos/files from ANY folder via `DOM.setFileInputFiles`, and uses
      Social Agent (`Google Gemini Vision + Groq`) to craft captions when `topic` or
      a folder `media_path` is provided without pre-written `text`.
    """
    _assert_not_called_from_projects_studio()

    raw_app = (app or platform_name or "facebook").strip()
    app_id = resolve_dedicated_app_id(raw_app) or raw_app.lower()
    body = (text or "").strip()
    topic_clean = (topic or "").strip()

    if not body and (topic_clean or (media_path and Path(media_path).exists())):
        if app_id in ("whatsapp", "messenger", "gmail"):
            gen_subj, gen_body = compose_topic_message(
                topic_clean or f"Sharing {Path(media_path).name}",
                recipient=recipient,
                platform_name=app_id,
            )
            body = gen_body
            if not subject:
                subject = gen_subj
        else:
            try:
                from core.studio.social_agent import _generate_social_copy
                seed_title = topic_clean or (Path(media_path).stem.replace("_", " ") if media_path else "Moment")
                copy_pkg = _generate_social_copy(app_id, seed_title, topic_clean, media_path=media_path)
                body = f"{copy_pkg['caption']}\n\n{copy_pkg['hashtags']}".strip()
            except Exception:
                body = topic_clean

    if not body and not media_path:
        return "Nothing to publish — provide post text, topic, or a media_path."

    if body and app_id not in ("whatsapp", "messenger", "gmail"):
        from core.studio.social_agent import OUTBOUND_DEDUPLICATOR, optimize_social_message_text
        body = optimize_social_message_text(body, platform=app_id, topic=topic_clean, is_post=True)
        ok_pub_dedup, pub_dedup_msg = OUTBOUND_DEDUPLICATOR.check_and_record(
            platform=f"post:{app_id}",
            recipient="public_feed",
            message=body,
        )
        if not ok_pub_dedup:
            return pub_dedup_msg

    if app_id in ("whatsapp", "messenger"):
        if not recipient:
            return f"Specify `to` (recipient contact) to share on {app_id}."
        return send_social_message(app_id, recipient, message=body)

    if app_id == "gmail":
        if not recipient:
            return "Specify recipient email (`to`) to send via dedicated Gmail."
        return send_social_message("gmail", recipient, message=body, subject=subject or "Shared from Sonu AI Agent")

    compose_targets = {
        "twitter":   ("https://x.com/compose/post", "x.com", '[data-testid="tweetTextarea_0"], div[role="textbox"]'),
        "linkedin":  ("https://www.linkedin.com/feed/?shareActive=true", "linkedin.com", '.ql-editor, div[role="textbox"]'),
        "facebook":  ("https://www.facebook.com/", "facebook.com", 'div[role="textbox"][contenteditable="true"]'),
        "instagram": ("https://www.instagram.com/", "instagram.com", 'div[role="textbox"], textarea'),
    }
    if app_id not in compose_targets:
        return f"Unsupported publishing platform: {app}"

    url, host, box_sel = compose_targets[app_id]
    ws, b_lbl = _find_or_open_app_ws(url, host, background=background)
    if not ws:
        return f"Could not connect to dedicated {app_id} container."

    try:
        with _open_app_client(ws, timeout=7.0) as cdp:
            cdp.call("DOM.enable", {})
            time.sleep(1.4)
            cur_u = str(cdp.eval_js("location.href") or "")
            if any(lk in cur_u.lower() for lk in ("/login", "accounts.google", "/i/flow/login")):
                open_app(app_id, background=False)
                return f"{DEDICATED_APPS[app_id]['label']} requires login — opened dedicated login window."

            # Attach media via the OS file dialog (WebView2 has no DOM file
            # injection like CDP had); best-effort with a manual fallback note.
            attached_note = ""
            if media_path and Path(media_path).exists():
                if _attach_media_via_file_dialog(cdp, str(Path(media_path).resolve())):
                    attached_note = f" + attached `{Path(media_path).name}`"
                else:
                    attached_note = (
                        f" (media `{Path(media_path).name}` ready to attach "
                        "manually in the app window)"
                    )

            if body:
                _cdp_insert_rich_text(cdp, box_sel, body, clear_first=False)
                time.sleep(0.5)

            # Click the primary Post / Tweet / Share submit button
            clicked = cdp.eval_js(
                "(() => {"
                " const sels = ['[data-testid=\"tweetButton\"]', '[data-testid=\"tweetButtonInline\"]',"
                "  'button.share-actions__primary-action', 'div[aria-label=\"Post\"][role=\"button\"]',"
                "  'div[aria-label=\"Share\"][role=\"button\"]'];"
                " for (const s of sels) {"
                "   const b = document.querySelector(s);"
                "   if (b && !b.disabled) { b.click(); return true; }"
                " }"
                " return false;"
                "})()"
            )
            label = DEDICATED_APPS[app_id]["label"]
            if clicked:
                return f"Published on {label} ({b_lbl}, background){attached_note}."
            return f"Prepared post draft in dedicated {label} container{attached_note} (ready for final submit)."
    except Exception as e:
        return f"Publish error on {app_id}: {e}"


# ── Agent Tool Entry Point (`connected_app`) ─────────────────────────────────

def connected_app_tool(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Agent tool allowing Sonu (via Voice, Text, or Telegram) to open, verify,
    READ MESSAGES / INBOX, SEARCH USERS, or SEND REAL BANGLA/ENGLISH MESSAGES
    on WhatsApp, Messenger, Facebook, Instagram, Gmail, and Google."""
    params = parameters or {}
    action = str(params.get("action") or "open").strip().lower()
    app = str(params.get("app") or params.get("service") or params.get("platform") or "").strip().lower()
    message = str(
        params.get("message")
        or params.get("message_text")
        or params.get("text")
        or params.get("body")
        or ""
    ).strip()
    topic = str(params.get("topic") or "").strip()
    subject = str(params.get("subject") or "").strip()
    language = str(params.get("language") or "").strip()
    limit = int(params.get("limit") or 10)
    query = str(params.get("query") or "").strip()
    raw_receivers = params.get("receivers")
    if isinstance(raw_receivers, (list, tuple)) and raw_receivers:
        recipient = ", ".join(str(x).strip() for x in raw_receivers if str(x).strip())
    else:
        recipient = str(
            params.get("to")
            or params.get("receiver")
            or params.get("recipient")
            or params.get("contact")
            or params.get("phone")
            or params.get("username")
            or ""
        ).strip()

    if action in ("status", "list", "verify"):
        verify_live_sessions()
        st = load_apps_state()
        b_lbl = "Sonu Native App"
        lines = [f"Connected Apps Hub (Browser: {b_lbl}):"]
        for k, meta in APP_CATALOG.items():
            info = st.get(k, {})
            flag = "CONNECTED" if info.get("connected") else "not connected yet"
            extra = ""
            if k == "google" and info.get("email"):
                extra = f" ({info['email']})"
            elif k == "whatsapp" and info.get("phone"):
                extra = f" ({info['phone']})"
            elif k == "telegram" and (info.get("phone") or info.get("username")):
                extra = f" ({info.get('username') or info.get('phone')})"
            lines.append(f"  - {meta['label']}: {flag}{extra}")
        return "\n".join(lines)

    # Strict Direct-vs-Scheduled Firewall inside `connected_app` tool as well!
    if action in ("schedule", "schedule_message", "delayed_send") or any(
        bool(str(params.get(k) or "").strip())
        for k in ("scheduled_time", "schedule_at", "send_at", "delay_minutes")
    ):
        return (
            "Direct messaging (`connected_app` / `send_message`) and Scheduled messaging (`schedule_message`) "
            "are strictly separate. Use `schedule_message` to schedule future messages, or call `send_message` "
            "without schedule parameters for instant direct delivery."
        )

    media_path = str(params.get("media_path") or params.get("file") or "").strip()
    bg_param = params.get("background")

    if action in ("close", "quit", "exit"):
        ok_c, msg_c = close_dedicated_app(app)
        return msg_c

    if action in ("delete", "delete_message", "unsend", "remove_message", "clear_draft"):
        return delete_social_message(
            platform_name=app or "whatsapp",
            contact=recipient,
            target_text=query or message,
            clear_draft_only=(action == "clear_draft"),
        )

    if action in ("edit", "edit_message", "edit_draft"):
        return edit_social_message(
            platform_name=app or "whatsapp",
            contact=recipient,
            new_text=message or topic,
            target_text=query,
        )

    if action in ("publish", "publish_post", "post", "create_post", "share", "tweet", "upload", "story", "reel", "status_post", "comment", "reply_post", "broadcast"):
        return publish_social_content(
            app=app or "facebook",
            text=message or query,
            media_path=media_path,
            subject=subject,
            recipient=recipient,
            background=True if bg_param is None else bool(bg_param),
            topic=topic,
        )

    if app in ("google_home", "google home", "smart home") and action in ("control_home", "read", "status", "search", "toggle") and (query or message or action != "open"):
        return google_home_action(query or message, background=True if bg_param is None else bool(bg_param))

    social_apps = {
        "whatsapp", "wa", "wp", "wapp",
        "telegram", "tg", "tele", "টেলিগ্রাম",
        "messenger", "fb_messenger",
        "facebook", "fb",
        "instagram", "ig", "insta",
        "gmail", "email", "mail",
        "linkedin", "x", "twitter", "discord", "ডিসকর্ড",
    }

    # 1. Read unread/recent messages or search specific contact conversation SILENTLY IN BACKGROUND!
    if app in social_apps and action in (
        "read", "unread", "check", "inbox", "read_messages", "history",
        "search", "search_user", "find_user",
    ):
        if app in ("gmail", "email", "mail"):
            return gmail_native_action(
                action="unread" if action == "unread" else ("search" if (recipient or query) else "read"),
                query=recipient or query,
                limit=limit,
            )
        return read_social_messages(app, contact=recipient or query, limit=limit)

    if app in social_apps and action == "smart_reply":
        if not recipient:
            return f"Please specify who to reply to on {app}."
        from core.studio.social_agent import draft_contextual_reply
        recent_ctx = read_social_messages(app, contact=recipient, limit=5)
        reply_txt = draft_contextual_reply(
            incoming_context=recent_ctx,
            recipient=recipient,
            platform=app,
            instruction=message or topic or query,
            language=language,
        )
        return send_social_message(app, recipient, message=reply_txt, language=language, subject=subject)

    # 2. Real automated messaging (Bangla + English + Topic drafting + Multi-recipient)!
    # Strictly requires an explicit messaging `action` — NEVER sends when `action == 'open'`!
    if app in social_apps and action in ("send", "message", "dm", "chat", "reply", "compose"):
        if not recipient:
            return f"Please tell me the contact name, email, or phone number to message on {app}."
        if not message and not topic:
            return f"What message or topic should I send to {recipient} on {app}?"
        return send_social_message(
            app,
            recipient,
            message=message,
            topic=topic,
            language=language,
            subject=subject,
        )

    google_keys = {
        "google", "gmail", "email", "mail", "youtube", "drive", "google_drive",
        "calendar", "google_calendar", "google_home", "home", "maps",
        "google_map", "google_maps",
    }
    if app in google_keys:
        if app == "google" and not (query or message):
            res = connect_google_browser()
            return f"Opened Google Account in {res.get('browser', 'browser')}."
        res = open_google_service(app, query=query or message)
        if res.get("ok"):
            return f"Opened {app} in {res.get('browser', 'browser')}: {res.get('url')}"
        return f"Could not open {app}: {res.get('error')}"

    if app in ("whatsapp", "wa", "wp", "wapp"):
        if recipient:
            res = open_whatsapp_chat(recipient, message=message)
        else:
            res = connect_whatsapp_browser()
        if res.get("ok"):
            return f"Opened WhatsApp in {res.get('browser', 'browser')}."
        return f"Could not open WhatsApp: {res.get('error')}"

    if app in ("telegram", "tg", "tele", "টেলিগ্রাম"):
        if recipient:
            res = open_telegram_chat(recipient, message=message)
        else:
            res = connect_telegram_browser()
        if res.get("ok"):
            return f"Opened Telegram in {res.get('browser', 'browser')}."
        return f"Could not open Telegram: {res.get('error')}"

    if app in ("discord", "ডিসকর্ড"):
        ok, b_lbl = open_discord()
        return f"Opened Discord in {b_lbl}." if ok else "Could not open Discord."

    if app in ("messenger", "fb_messenger"):
        ok, b_lbl = open_messenger(recipient)
        return f"Opened Messenger in {b_lbl}." if ok else "Could not open Messenger."

    if app in ("facebook", "fb"):
        ok, b_lbl = open_facebook("messages" if action in ("messages", "chat") else "home")
        return f"Opened Facebook in {b_lbl}." if ok else "Could not open Facebook."

    if app in APP_CATALOG:
        res = connect_app(app)
        if res.get("ok"):
            return f"Opened {APP_CATALOG[app]['label']} in {res.get('browser', 'browser')}."
        return f"Could not open {app}: {res.get('error')}"

    return (
        "Specify app='google' | 'gmail' | 'youtube' | 'drive' | 'calendar' | "
        "'google_home' | 'maps' | 'whatsapp' | 'facebook' | 'messenger' | "
        "'instagram' | 'github' | 'linkedin'."
    )
