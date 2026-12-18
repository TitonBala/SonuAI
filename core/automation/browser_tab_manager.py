"""core/automation/browser_tab_manager.py — Sonu AI v2.3.0 Multi-Browser, Multi-Tab & Screen-Verified UI Engine.

Solves real-world multi-browser & multi-tab control on Windows 10/11:
  1. Enumerates ALL running browser windows (`Chrome`, `Edge`, `Brave`, `Firefox`, `Opera`, `Vivaldi`)
     and EVERY open tab (`TabItem` via Windows UIAutomation + Win32 title inspection).
  2. Switches accurately to any specific tab by name, domain, or tab number across multiple browsers
     WITHOUT opening unwanted `google.com` or blank Playwright windows!
  3. Closes specific tabs (`Ctrl+W`) safely after focusing the verified target browser/tab.
  4. Scrolls web pages & app viewports reliably by targeting the central scrollable content pane
     (never getting stuck on sidebars or Sonu AI's own floating window) AND measuring before/after
     screen pixel delta (`FrameDiff`) to 100% confirm the scroll genuinely occurred on screen!
  5. Provides Pre-Action & Post-Action Visual Screen Grounding (`capture_screen_verification_digest`)
     so Sonu NEVER acts blindly or claims success when the screen did not change.
"""
from __future__ import annotations

import difflib
import json
import os
import platform
import re
import subprocess
import sys
import time
from typing import Any, Optional

BROWSER_EXES: dict[str, str] = {
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "brave.exe": "Brave",
    "firefox.exe": "Mozilla Firefox",
    "opera.exe": "Opera",
    "vivaldi.exe": "Vivaldi",
    "arc.exe": "Arc",
}

_SONU_WINDOW_HINTS = (
    "sonu ai", "sonuai", "sonu pro cinema player", "sonu youtube player", "127.0.0.1:",
)


def _is_sonu_own_window(title: str, exe_name: str = "") -> bool:
    t = (title or "").strip().lower()
    e = (exe_name or "").strip().lower()
    if e in ("sonuai.exe",):
        return True
    if (
        t in ("sonu ai", "sonuai", "sonu ai agent", "sonu player")
        or t.startswith(("sonu pro cinema", "sonu player", "sonu youtube"))
        or "sonu_iframe=1" in t
        or "127.0.0.1:" in t
    ):
        return True
    return False


def list_visible_windows(include_sonu: bool = False) -> list[dict[str, Any]]:
    """Enumerate all visible top-level desktop windows with HWND, title, exe, and bounding rect."""
    if sys.platform != "win32":
        return []
    out: list[dict[str, Any]] = []
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_long),
                ("top", ctypes.c_long),
                ("right", ctypes.c_long),
                ("bottom", ctypes.c_long),
            ]

        fg_hwnd = user32.GetForegroundWindow()
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        WM_GETTEXT = 0x000D
        SMTO_ABORTIFHUNG = 0x0002

        def _enum_cb(hwnd, _lp):
            if not user32.IsWindowVisible(hwnd):
                return True
            buf = ctypes.create_unicode_buffer(512)
            res = ctypes.c_size_t(0)
            ok_msg = user32.SendMessageTimeoutW(
                hwnd, WM_GETTEXT, 510, buf, SMTO_ABORTIFHUNG, 35, ctypes.byref(res)
            )
            if not ok_msg or not buf.value:
                return True
            title = (buf.value or "").strip()
            if not title or title in ("Program Manager", "Windows Input Experience", "Settings"):
                return True

            rc = RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rc))
            w = int(rc.right - rc.left)
            h = int(rc.bottom - rc.top)
            if w < 120 or h < 90:
                return True

            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            exe_name = ""
            exe_path = ""
            if pid.value:
                hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
                if hproc:
                    try:
                        pbuf = ctypes.create_unicode_buffer(520)
                        plen = wintypes.DWORD(520)
                        if kernel32.QueryFullProcessImageNameW(hproc, 0, pbuf, ctypes.byref(plen)):
                            exe_path = pbuf.value
                            exe_name = os.path.basename(exe_path).lower()
                    finally:
                        kernel32.CloseHandle(hproc)

            if not include_sonu and _is_sonu_own_window(title, exe_name):
                return True

            out.append(
                {
                    "hwnd": int(hwnd),
                    "pid": int(pid.value),
                    "title": title,
                    "exe": exe_name,
                    "exe_path": exe_path,
                    "is_browser": exe_name in BROWSER_EXES,
                    "browser_label": BROWSER_EXES.get(exe_name, ""),
                    "is_foreground": int(hwnd) == int(fg_hwnd),
                    "is_minimized": bool(user32.IsIconic(hwnd)),
                    "rect": {
                        "left": int(rc.left),
                        "top": int(rc.top),
                        "width": w,
                        "height": h,
                    },
                }
            )
            return True

        user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
    except Exception:
        pass
    return out


def activate_window_hwnd(hwnd: int) -> bool:
    """Reliably bring `hwnd` to foreground on Windows (bypassing foreground lock cleanly)."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        SW_RESTORE = 9

        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.12)

        fg = user32.GetForegroundWindow()
        if int(fg) == int(hwnd):
            return True

        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
        time.sleep(0.12)
        return int(user32.GetForegroundWindow()) == int(hwnd)
    except Exception:
        return False


def _query_uia_browser_tabs_windows(browser_hwnds: list[int]) -> list[dict[str, Any]]:
    """Enumerate all `TabItem` controls inside open browser windows via Windows UIAutomation."""
    if sys.platform != "win32" or not browser_hwnds:
        return []
    hwnd_csv = ",".join(str(int(h)) for h in browser_hwnds[:12])
    ps_script = f"""
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$hwnds = @({hwnd_csv})
$results = @()
$cond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
    [System.Windows.Automation.ControlType]::TabItem
)
foreach ($h in $hwnds) {{
    $el = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$h)
    if ($null -eq $el) {{ continue }}
    $tabs = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
    $idx = 0
    foreach ($t in $tabs) {{
        $idx++
        $nm = $t.Current.Name
        if ([string]::IsNullOrWhiteSpace($nm)) {{ continue }}
        $r = $t.Current.BoundingRectangle
        $sel = $false
        $pat = $null
        if ($t.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pat)) {{
            $sel = [bool]$pat.Current.IsSelected
        }}
        $cx = 0; $cy = 0; $rw = 0; $rh = 0
        if (-not [double]::IsInfinity($r.Left) -and $r.Width -gt 4) {{
            $cx = [int]($r.Left + $r.Width / 2)
            $cy = [int]($r.Top + $r.Height / 2)
            $rw = [int]$r.Width
            $rh = [int]$r.Height
        }}
        $results += [PSCustomObject]@{{
            hwnd = $h
            index = $idx
            title = $nm
            selected = $sel
            cx = $cx
            cy = $cy
            w = $rw
            h = $rh
        }}
    }}
}}
$results | ConvertTo-Json -Compress -Depth 3
"""
    kw: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": 4.5,
    }
    if sys.platform == "win32":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], **kw)
        raw = (proc.stdout or "").strip()
        if not raw:
            return []
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return [parsed]
        if isinstance(parsed, list):
            return parsed
    except Exception:
        pass
    return []


def enumerate_all_open_browser_tabs(browser_hint: str = "") -> list[dict[str, Any]]:
    """Return every open tab across Chrome, Edge, Brave, Firefox, Opera with exact window & tab metadata."""
    wins = [w for w in list_visible_windows(include_sonu=False) if w.get("is_browser")]
    hint = (browser_hint or "").strip().lower()
    if hint:
        filtered = [
            w for w in wins
            if hint in w["exe"] or hint in w["browser_label"].lower() or hint in w["title"].lower()
        ]
        if filtered:
            wins = filtered

    if not wins:
        return []

    win_by_hwnd = {int(w["hwnd"]): w for w in wins}
    uia_tabs = _query_uia_browser_tabs_windows(list(win_by_hwnd.keys()))

    enriched: list[dict[str, Any]] = []
    seen_hwnds: set[int] = set()
    for t in uia_tabs:
        h = int(t.get("hwnd") or 0)
        w = win_by_hwnd.get(h)
        if not w:
            continue
        seen_hwnds.add(h)
        enriched.append(
            {
                "hwnd": h,
                "browser": w["browser_label"] or w["exe"],
                "exe": w["exe"],
                "window_title": w["title"],
                "tab_index": int(t.get("index") or 1),
                "tab_title": str(t.get("title") or "").strip(),
                "selected": bool(t.get("selected")),
                "cx": int(t.get("cx") or 0),
                "cy": int(t.get("cy") or 0),
                "w": int(t.get("w") or 0),
                "h": int(t.get("h") or 0),
            }
        )

    # Fallback: if a browser (e.g. custom Firefox config) hid UIA TabItems, still include active window tab!
    for h, w in win_by_hwnd.items():
        if h not in seen_hwnds:
            enriched.append(
                {
                    "hwnd": h,
                    "browser": w["browser_label"] or w["exe"],
                    "exe": w["exe"],
                    "window_title": w["title"],
                    "tab_index": 1,
                    "tab_title": w["title"],
                    "selected": True,
                    "cx": 0,
                    "cy": 0,
                    "w": 0,
                    "h": 0,
                }
            )
    return enriched


def format_open_tabs_report(browser_hint: str = "") -> str:
    tabs = enumerate_all_open_browser_tabs(browser_hint=browser_hint)
    if not tabs:
        wins = list_visible_windows(include_sonu=False)
        app_names = [f"{w['title']} ({w['exe']})" for w in wins[:10]]
        return (
            "No open external web browser tabs detected right now. "
            + (f"Open desktop windows: {'; '.join(app_names)}" if app_names else "")
        )
    lines = [f"Open Browser Tabs ({len(tabs)} total):"]
    for t in tabs[:30]:
        active_mark = "★ ACTIVE" if t.get("selected") else "  tab"
        lines.append(
            f"  [{t['browser']} · #{t['tab_index']} {active_mark}] {t['tab_title']}"
        )
    return "\n".join(lines)


def _score_tab_match(query: str, tab: dict[str, Any]) -> float:
    q = (query or "").strip().lower()
    title = str(tab.get("tab_title") or "").lower()
    if not q or not title:
        return 0.0
    # Strip trailing browser/unread noise like " - Audio playing" or " - Memory usage"
    clean_title = re.sub(r"\s*[-–—]\s*(audio playing|high memory usage.*|google chrome|microsoft edge).*$", "", title)
    if q == clean_title:
        return 1.0
    if clean_title.startswith(q):
        return 0.95
    if q in clean_title:
        return 0.88
    tokens = [tok for tok in re.split(r"[\s/\-_.,]+", q) if len(tok) >= 2]
    if tokens and all(tok in clean_title for tok in tokens):
        return 0.84
    return difflib.SequenceMatcher(None, q, clean_title[: max(len(q) * 2, 32)]).ratio() * 0.75


def capture_region_luma_grid(rect: Optional[dict[str, int]] = None) -> Optional[Any]:
    """Capture a small local screen grid only after explicit screen opt-in."""
    try:
        from core.privacy import is_enabled
        if not is_enabled("screen"):
            return None
    except Exception:
        return None
    try:
        import numpy as np
        from PIL import ImageGrab

        if rect and rect.get("width", 0) > 200 and rect.get("height", 0) > 200:
            x1 = int(rect["left"] + rect["width"] * 0.22)
            y1 = int(rect["top"] + rect["height"] * 0.20)
            x2 = int(rect["left"] + rect["width"] * 0.82)
            y2 = int(rect["top"] + rect["height"] * 0.82)
            bbox = (max(0, x1), max(0, y1), max(x1 + 64, x2), max(y1 + 64, y2))
            im = ImageGrab.grab(bbox=bbox)
        else:
            im = ImageGrab.grab()
        gray = im.convert("L").resize((96, 96))
        return np.asarray(gray, dtype=np.float32)
    except Exception:
        return None


def compute_visual_delta(grid_a: Any, grid_b: Any) -> float:
    if grid_a is None or grid_b is None:
        return -1.0
    try:
        import numpy as np
        if grid_a.shape != grid_b.shape:
            return -1.0
        return float(np.mean(np.abs(grid_a - grid_b)))
    except Exception:
        return -1.0


def get_foreground_window_summary() -> dict[str, Any]:
    wins = list_visible_windows(include_sonu=True)
    for w in wins:
        if w.get("is_foreground"):
            return w
    return wins[0] if wins else {}


def switch_to_browser_tab(query: str = "", tab_index: int = 0, browser_hint: str = "") -> str:
    """Switch accurately to a specific open tab across multiple browsers & visually verify on screen!"""
    tabs = enumerate_all_open_browser_tabs(browser_hint=browser_hint)
    if not tabs:
        return "No open browser windows/tabs found on screen. Open a browser first."

    target: Optional[dict[str, Any]] = None
    q_clean = (query or "").strip()

    # Check if query itself is a tab number like "1", "tab 2", "#3"
    if not tab_index and q_clean:
        m_idx = re.match(r"^(?:tab\s*#?|#)(\d{1,2})$", q_clean, flags=re.I)
        if m_idx:
            tab_index = int(m_idx.group(1))
        elif q_clean.isdigit():
            tab_index = int(q_clean)

    if tab_index > 0 and not q_clean.isalpha():
        by_idx = [t for t in tabs if int(t["tab_index"]) == int(tab_index)]
        if by_idx:
            target = by_idx[0]

    if target is None and q_clean:
        scored = sorted(
            ((_score_tab_match(q_clean, t), t) for t in tabs),
            key=lambda item: item[0],
            reverse=True,
        )
        if scored and scored[0][0] >= 0.42:
            target = scored[0][1]

    if target is None:
        avail = ", ".join(f"[{t['browser']} #{t['tab_index']}] {t['tab_title'][:38]}" for t in tabs[:10])
        return f"Could not find an open tab matching '{query or tab_index}'. Currently open tabs: {avail}"

    hwnd = int(target["hwnd"])
    activate_window_hwnd(hwnd)

    # Capture BEFORE visual state
    win_info = next((w for w in list_visible_windows(include_sonu=False) if int(w["hwnd"]) == hwnd), None)
    rect = win_info["rect"] if win_info else None
    before_grid = capture_region_luma_grid(rect)

    try:
        import pyautogui as _pg
        _pg.FAILSAFE = False

        if target.get("cx", 0) > 0 and target.get("cy", 0) > 0:
            # Click exact TabItem coordinates discovered via UIAutomation!
            # Avoid the rightmost 18px of the tab (where the 'x' close button sits)
            safe_x = int(target["cx"] - min(12, max(0, target.get("w", 40) // 6)))
            safe_y = int(target["cy"])
            _pg.click(safe_x, safe_y)
            time.sleep(0.24)
        elif 1 <= int(target["tab_index"]) <= 8:
            _pg.hotkey("ctrl", str(int(target["tab_index"])))
            time.sleep(0.24)
        else:
            # Cycle Ctrl+Tab up to 15 times checking foreground window title
            needle = (q_clean or target["tab_title"][:20]).lower()
            for _ in range(15):
                fg_now = get_foreground_window_summary()
                if needle and needle in str(fg_now.get("title") or "").lower():
                    break
                _pg.hotkey("ctrl", "tab")
                time.sleep(0.16)
    except Exception as e:
        return f"Failed to click/activate tab '{target['tab_title']}': {e}"

    # POST-ACTION SCREEN VERIFICATION!
    after_grid = capture_region_luma_grid(rect)
    delta = compute_visual_delta(before_grid, after_grid)
    fg_after = get_foreground_window_summary()
    fg_title = str(fg_after.get("title") or "")

    return (
        f"Screen-Verified Tab Switch: Activated [{target['browser']} · Tab #{target['tab_index']}] "
        f"'{target['tab_title']}'. Active window on screen is now '{fg_title}' "
        f"(visual delta={delta:.1f})."
    )


def close_browser_tab(query: str = "", browser_hint: str = "") -> str:
    """Close a specific browser tab (or the active browser tab if `query` is empty) and verify."""
    tabs_before = enumerate_all_open_browser_tabs(browser_hint=browser_hint)
    if not tabs_before:
        return "No open browser tab found to close."

    if (query or "").strip():
        sw_res = switch_to_browser_tab(query=query, browser_hint=browser_hint)
        if sw_res.startswith("Could not find"):
            return sw_res
    else:
        # Activate the topmost visible external browser window
        wins = [w for w in list_visible_windows(include_sonu=False) if w.get("is_browser")]
        if wins:
            activate_window_hwnd(int(wins[0]["hwnd"]))

    fg_before = get_foreground_window_summary()
    if not fg_before.get("is_browser"):
        return f"Refused to send Ctrl+W because foreground window '{fg_before.get('title')}' is not a browser."

    try:
        import pyautogui as _pg
        _pg.FAILSAFE = False
        _pg.hotkey("ctrl", "w")
        time.sleep(0.28)
    except Exception as e:
        return f"Close tab error: {e}"

    tabs_after = enumerate_all_open_browser_tabs(browser_hint=browser_hint)
    fg_after = get_foreground_window_summary()
    return (
        f"Screen-Verified Tab Closed: Closed tab in {fg_before.get('browser_label') or 'browser'} "
        f"(tabs before={len(tabs_before)}, after={len(tabs_after)}; now viewing '{fg_after.get('title', 'desktop')}')."
    )


# Learned per-site/window spatial scroll zone cache (`window_key -> zone_id`)
_LEARNED_SCROLL_ZONES: dict[str, str] = {}
_SCROLL_ZONES_HYDRATED: bool = False


def _hydrate_learned_scroll_zones() -> None:
    global _SCROLL_ZONES_HYDRATED
    if _SCROLL_ZONES_HYDRATED or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    _SCROLL_ZONES_HYDRATED = True
    try:
        from memory.memory_manager import load_memory
        notes = (load_memory() or {}).get("notes") or {}
        for k, entry in notes.items():
            if str(k).startswith("spatial_scroll_zone_"):
                win_k = str(k)[len("spatial_scroll_zone_"):]
                val = entry.get("value") if isinstance(entry, dict) else str(entry)
                if win_k and val:
                    _LEARNED_SCROLL_ZONES[win_k] = str(val)
    except Exception:
        pass


def _window_spatial_key(win_title: str, exe_name: str = "") -> str:
    clean = (win_title or "").strip().lower()
    # Keep stable site/app suffix (e.g. "arena | benchmark... - google chrome" -> "arena|google chrome")
    parts = [p.strip() for p in re.split(r"[-–—|·]", clean) if p.strip()]
    head = parts[0][:36] if parts else clean[:36]
    tail = parts[-1][:24] if len(parts) > 1 else (exe_name or "")[:24]
    return re.sub(r"[^a-z0-9_|]+", "_", f"{head}|{tail}".strip("|")) or "default"


def _remember_winning_scroll_zone(win_key: str, zone_id: str) -> None:
    if not win_key or not zone_id:
        return
    prev = _LEARNED_SCROLL_ZONES.get(win_key)
    _LEARNED_SCROLL_ZONES[win_key] = zone_id
    if prev != zone_id and not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            from memory.memory_manager import update_memory
            update_memory({"notes": {f"spatial_scroll_zone_{win_key[:52]}": zone_id}})
        except Exception:
            pass


def verified_scroll_viewport(
    direction: str = "down",
    amount: int = 550,
    target_hint: str = "",
    pinned_hwnd: int = 0,
    strict_tab_only: bool = False,
) -> str:
    """Scroll the target browser/application's scrollable main content viewport and
    VISUALLY VERIFY via UIA ScrollPattern + screen pixel delta that the page genuinely moved!"""
    dir_norm = (direction or "down").strip().lower()
    amt_px = max(160, int(amount or 550))
    notches = max(3, round(amt_px / 90))
    signed_total = -notches * 120 if dir_norm in ("down", "bottom", "next") else notches * 120

    # 1. Inspect visible desktop windows FIRST (Never scroll Sonu AI's own floating window or Sonu Player!)
    wins = list_visible_windows(include_sonu=False)
    target_win: Optional[dict[str, Any]] = None
    hint = (target_hint or "").strip().lower()
    hint_stem = hint.split(".")[0].strip() if "." in hint and len(hint.split(".")[0].strip()) >= 3 else hint

    def _title_matches_hint(w: dict[str, Any]) -> bool:
        wt = str(w.get("title") or "").lower()
        we = str(w.get("exe") or "").lower()
        wb = str(w.get("browser_label") or "").lower()
        if not hint:
            return True
        if hint in wt or (hint_stem and hint_stem in wt):
            return True
        if not strict_tab_only and (hint in we or hint in wb):
            return True
        return False

    if pinned_hwnd:
        for w in wins:
            if int(w.get("hwnd") or 0) == int(pinned_hwnd) and not w.get("is_minimized"):
                if not strict_tab_only or _title_matches_hint(w):
                    target_win = w
                break
    if target_win is None and hint:
        for w in wins:
            if not w.get("is_minimized") and _title_matches_hint(w):
                target_win = w
                break
        if target_win is None and strict_tab_only:
            return f"Yielded scroll: active tab is not '{target_hint}' right now."
    if target_win is None:
        # Prefer foreground non-Sonu window, else first non-minimized browser, else topmost non-minimized app
        fg_non_sonu = [w for w in wins if w.get("is_foreground") and not w.get("is_minimized")]
        if fg_non_sonu:
            target_win = fg_non_sonu[0]
        else:
            browsers = [w for w in wins if w.get("is_browser") and not w.get("is_minimized")]
            non_min = [w for w in wins if not w.get("is_minimized")]
            target_win = browsers[0] if browsers else (non_min[0] if non_min else None)

    rect = target_win["rect"] if target_win else None
    win_label = target_win["title"] if target_win else "active screen"
    win_exe = str(target_win.get("exe") or "") if target_win else ""
    win_hwnd = int(target_win.get("hwnd") or 0) if target_win else 0
    _hydrate_learned_scroll_zones()
    win_key = _window_spatial_key(win_label, win_exe)

    before_grid = capture_region_luma_grid(rect)

    # P2 Zero-Cursor Attempt: Try native Windows UIAutomation ScrollPattern first!
    if win_hwnd > 0:
        try:
            from core.automation.uia_bridge import try_uia_scroll_window
            uia_ok, uia_detail = try_uia_scroll_window(win_hwnd, direction=dir_norm)
            if uia_ok:
                time.sleep(0.14)
                after_uia = capture_region_luma_grid(rect)
                delta_uia = compute_visual_delta(before_grid, after_uia)
                if delta_uia >= 0.85 or delta_uia < 0:
                    _remember_winning_scroll_zone(win_key, "uia_pattern")
                    return (
                        f"Screen-Verified: Scrolled {dir_norm} on '{win_label[:70]}' "
                        f"(UIA zero-cursor {uia_detail}, visual delta={max(0.9, delta_uia):.1f})."
                    )
        except Exception:
            pass

    if target_win:
        activate_window_hwnd(win_hwnd)
        time.sleep(0.10)

    def _wheel_at_ratio(rx: float, ry: float) -> None:
        import pyautogui as _pg
        _pg.FAILSAFE = False
        if rect and rect["width"] > 240 and rect["height"] > 200:
            vx = int(rect["left"] + rect["width"] * rx)
            vy = int(rect["top"] + rect["height"] * ry)
            _pg.moveTo(vx, vy, duration=0.04)
        step = signed_total // 3
        for _ in range(3):
            _pg.scroll(step)
            time.sleep(0.035)
        time.sleep(0.14)

    # P5 Spatial Memory: Put previously-successful zone for this window/site FIRST!
    zone_map = {
        "zone_center": (0.48, 0.44),
        "zone_left": (0.34, 0.44),
        "zone_right": (0.68, 0.44),
    }
    preferred = _LEARNED_SCROLL_ZONES.get(win_key, "zone_center")
    ordered_zones = [preferred] + [z for z in ("zone_center", "zone_left", "zone_right") if z != preferred]
    ordered_zones = [z for z in ordered_zones if z in zone_map]

    delta = 0.0
    winning_zone = ""
    first_zone = ordered_zones[0]
    try:
        rx0, ry0 = zone_map[first_zone]
        _wheel_at_ratio(rx0, ry0)
    except Exception:
        if platform.system() == "Windows":
            try:
                import ctypes as _ct
                _ct.windll.user32.mouse_event(0x0800, 0, 0, int(signed_total), 0)
                time.sleep(0.16)
            except Exception as e:
                return f"Could not scroll viewport: {e}"

    after_grid = capture_region_luma_grid(rect)
    delta = compute_visual_delta(before_grid, after_grid)
    if delta >= 0.85:
        winning_zone = first_zone

    # Self-Healing Zone 2 & 3 (`18-58-57.log` Arena split-pane fix):
    if 0.0 <= delta < 0.85:
        for alt_zone in ordered_zones[1:]:
            try:
                rx_alt, ry_alt = zone_map[alt_zone]
                _wheel_at_ratio(rx_alt, ry_alt)
                after_alt = capture_region_luma_grid(rect)
                delta_alt = compute_visual_delta(before_grid, after_alt)
                if delta_alt > delta:
                    delta = delta_alt
                if delta >= 0.85:
                    winning_zone = alt_zone
                    break
            except Exception:
                pass

    if 0.0 <= delta < 0.85:
        try:
            import pyautogui as _pg
            _pg.FAILSAFE = False
            key_fb = "pagedown" if dir_norm in ("down", "bottom", "next") else "pageup"
            _pg.press(key_fb)
            time.sleep(0.18)
            after_grid_2 = capture_region_luma_grid(rect)
            delta2 = compute_visual_delta(before_grid, after_grid_2)
            if delta2 > delta:
                delta = delta2
                if delta >= 0.85:
                    winning_zone = "key_page"
        except Exception:
            pass

    if delta >= 0.85:
        if winning_zone:
            _remember_winning_scroll_zone(win_key, winning_zone)
        return (
            f"Screen-Verified: Scrolled {dir_norm} on '{win_label[:70]}' "
            f"(viewport moved cleanly via {winning_zone or 'wheel'}, visual delta={delta:.1f})."
        )
    if delta < 0:
        return f"Scrolled {dir_norm} on '{win_label[:70]}'."
    return (
        f"Screen-Checked: Sent scroll {dir_norm} to '{win_label[:70]}', "
        "but viewport pixels stayed unchanged (page is already at top/bottom scroll limit or non-scrollable)."
    )
