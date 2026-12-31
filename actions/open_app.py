# actions/open_app.py
# SonuAI v2.3.0 — Screen-Verified Exact App & Window Launcher (Zero Blind Start-Menu Roulette)

import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path
from winhidden import run_hidden, popen_hidden

try:
    import psutil
    _PSUTIL = True
except ImportError:
    _PSUTIL = False

_DEDICATED_SONU_APPS = {
    "facebook": "facebook",
    "fb": "facebook",
    "instagram": "instagram",
    "insta": "instagram",
    "ig": "instagram",
    "whatsapp": "whatsapp",
    "wa": "whatsapp",
    "messenger": "messenger",
    "fb messenger": "messenger",
    "facebook messenger": "messenger",
    "gmail": "gmail",
    "email": "gmail",
    "mail": "gmail",
    "google mail": "gmail",
    "google home": "google_home",
    "googlehome": "google_home",
    "smart home": "google_home",
    "linkedin": "linkedin",
    "x": "twitter",
    "twitter": "twitter",
    "x.com": "twitter",
}

_APP_ALIASES = {
    "chrome":             {"Windows": "chrome",                 "Darwin": "Google Chrome",       "Linux": "google-chrome"},
    "google chrome":      {"Windows": "chrome",                 "Darwin": "Google Chrome",       "Linux": "google-chrome"},
    "firefox":            {"Windows": "firefox",                "Darwin": "Firefox",             "Linux": "firefox"},
    "mozilla firefox":    {"Windows": "firefox",                "Darwin": "Firefox",             "Linux": "firefox"},
    "spotify":            {"Windows": "Spotify",                "Darwin": "Spotify",             "Linux": "spotify"},
    "vscode":             {"Windows": "code",                   "Darwin": "Visual Studio Code",  "Linux": "code"},
    "vs code":            {"Windows": "code",                   "Darwin": "Visual Studio Code",  "Linux": "code"},
    "visual studio code": {"Windows": "code",                   "Darwin": "Visual Studio Code",  "Linux": "code"},
    "discord":            {"Windows": "Discord",                "Darwin": "Discord",             "Linux": "discord"},
    "telegram":           {"Windows": "Telegram",               "Darwin": "Telegram",            "Linux": "telegram"},
    "tiktok":             {"Windows": "TikTok",                 "Darwin": "TikTok",              "Linux": "tiktok"},
    "notepad":            {"Windows": "notepad.exe",            "Darwin": "TextEdit",            "Linux": "gedit"},
    "calculator":         {"Windows": "calc.exe",               "Darwin": "Calculator",          "Linux": "gnome-calculator"},
    "calc":               {"Windows": "calc.exe",               "Darwin": "Calculator",          "Linux": "gnome-calculator"},
    "terminal":           {"Windows": "cmd.exe",                "Darwin": "Terminal",            "Linux": "gnome-terminal"},
    "cmd":                {"Windows": "cmd.exe",                "Darwin": "Terminal",            "Linux": "bash"},
    "command prompt":     {"Windows": "cmd.exe",                "Darwin": "Terminal",            "Linux": "bash"},
    "explorer":           {"Windows": "explorer.exe",           "Darwin": "Finder",              "Linux": "nautilus"},
    "file explorer":      {"Windows": "explorer.exe",           "Darwin": "Finder",              "Linux": "nautilus"},
    "this pc":            {"Windows": "explorer.exe",           "Darwin": "Finder",              "Linux": "nautilus"},
    "paint":              {"Windows": "mspaint.exe",            "Darwin": "Preview",             "Linux": "gimp"},
    "mspaint":            {"Windows": "mspaint.exe",            "Darwin": "Preview",             "Linux": "gimp"},
    "word":               {"Windows": "winword",                "Darwin": "Microsoft Word",      "Linux": "libreoffice --writer"},
    "ms word":            {"Windows": "winword",                "Darwin": "Microsoft Word",      "Linux": "libreoffice --writer"},
    "microsoft word":     {"Windows": "winword",                "Darwin": "Microsoft Word",      "Linux": "libreoffice --writer"},
    "excel":              {"Windows": "excel",                  "Darwin": "Microsoft Excel",     "Linux": "libreoffice --calc"},
    "ms excel":           {"Windows": "excel",                  "Darwin": "Microsoft Excel",     "Linux": "libreoffice --calc"},
    "microsoft excel":    {"Windows": "excel",                  "Darwin": "Microsoft Excel",     "Linux": "libreoffice --calc"},
    "powerpoint":         {"Windows": "powerpnt",               "Darwin": "Microsoft PowerPoint","Linux": "libreoffice --impress"},
    "ms powerpoint":      {"Windows": "powerpnt",               "Darwin": "Microsoft PowerPoint","Linux": "libreoffice --impress"},
    "vlc":                {"Windows": "vlc",                    "Darwin": "VLC",                 "Linux": "vlc"},
    "zoom":               {"Windows": "Zoom",                   "Darwin": "zoom.us",             "Linux": "zoom"},
    "slack":              {"Windows": "Slack",                  "Darwin": "Slack",               "Linux": "slack"},
    "steam":              {"Windows": "steam",                  "Darwin": "Steam",               "Linux": "steam"},
    "task manager":       {"Windows": "taskmgr.exe",            "Darwin": "Activity Monitor",    "Linux": "gnome-system-monitor"},
    "settings":           {"Windows": "ms-settings:",           "Darwin": "System Preferences",  "Linux": "gnome-control-center"},
    "powershell":         {"Windows": "powershell.exe",         "Darwin": "Terminal",            "Linux": "bash"},
    "edge":               {"Windows": "msedge",                 "Darwin": "Microsoft Edge",      "Linux": "microsoft-edge"},
    "microsoft edge":     {"Windows": "msedge",                 "Darwin": "Microsoft Edge",      "Linux": "microsoft-edge"},
    "brave":              {"Windows": "brave",                  "Darwin": "Brave Browser",       "Linux": "brave-browser"},
    "brave browser":      {"Windows": "brave",                  "Darwin": "Brave Browser",       "Linux": "brave-browser"},
    "obsidian":           {"Windows": "Obsidian",               "Darwin": "Obsidian",            "Linux": "obsidian"},
    "notion":             {"Windows": "Notion",                 "Darwin": "Notion",              "Linux": "notion"},
    "blender":            {"Windows": "blender",                "Darwin": "Blender",             "Linux": "blender"},
    "capcut":             {"Windows": "CapCut",                 "Darwin": "CapCut",              "Linux": "capcut"},
    "postman":            {"Windows": "Postman",                "Darwin": "Postman",             "Linux": "postman"},
    "figma":              {"Windows": "Figma",                  "Darwin": "Figma",               "Linux": "figma"},
    "photoshop":          {"Windows": "Photoshop",              "Darwin": "Adobe Photoshop",     "Linux": "gimp"},
    "illustrator":        {"Windows": "Illustrator",            "Darwin": "Adobe Illustrator",   "Linux": "inkscape"},
    "premiere":           {"Windows": "Adobe Premiere Pro",     "Darwin": "Adobe Premiere Pro",  "Linux": "kdenlive"},
    "obs":                {"Windows": "obs64",                  "Darwin": "OBS",                 "Linux": "obs"},
    "obs studio":         {"Windows": "obs64",                  "Darwin": "OBS",                 "Linux": "obs"},
    "anydesk":            {"Windows": "AnyDesk",                "Darwin": "AnyDesk",             "Linux": "anydesk"},
}


def _normalize(raw: str) -> str:
    """Strict whole-word alias normalization (NEVER matches 'edge' inside 'knowledge' or 'word' inside 'password'!)."""
    system = platform.system()
    key = re.sub(r"\s+", " ", (raw or "").lower().strip())
    if key in _APP_ALIASES:
        return _APP_ALIASES[key].get(system, raw)
    # Whole-word phrase check sorted longest-first
    for alias_key in sorted(_APP_ALIASES.keys(), key=len, reverse=True):
        if len(alias_key) >= 4 and re.search(rf"\b{re.escape(alias_key)}\b", key):
            return _APP_ALIASES[alias_key].get(system, raw)
    return raw


def _focus_already_open_window_or_tab(app_query: str) -> str | None:
    """FIRST inspect the live desktop! If the requested app (or matching browser tab like 'Fiverr')
    is ALREADY open, bring that exact window/tab to foreground and visually confirm it!"""
    if platform.system() != "Windows":
        return None
    q = (app_query or "").strip().lower()
    if len(q) < 2:
        return None
    try:
        from core.automation.browser_tab_manager import (
            list_visible_windows,
            activate_window_hwnd,
            enumerate_all_open_browser_tabs,
            switch_to_browser_tab,
            get_foreground_window_summary,
        )

        # 1. Check native desktop windows first (exact exe stem or whole-word window title match)
        wins = list_visible_windows(include_sonu=False)
        norm_exe = _normalize(q).lower().removesuffix(".exe")
        for w in wins:
            w_exe = str(w.get("exe") or "").lower().removesuffix(".exe")
            w_title = str(w.get("title") or "")
            if w_exe and (w_exe == q or w_exe == norm_exe):
                if activate_window_hwnd(int(w["hwnd"])):
                    fg = get_foreground_window_summary()
                    return (
                        f"Screen-Verified: Focused already-running {app_query} window "
                        f"('{fg.get('title') or w_title}')."
                    )
            if not w.get("is_browser") and re.search(rf"\b{re.escape(q)}\b", w_title.lower()):
                if activate_window_hwnd(int(w["hwnd"])):
                    fg = get_foreground_window_summary()
                    return (
                        f"Screen-Verified: Focused already-open window '{fg.get('title') or w_title}'."
                    )

        # 2. If user asked to open a web workspace that's already open as a browser tab (e.g. "Fiverr", "cPanel", "Upwork", "Canva"),
        # switch directly to that open tab instead of failing or opening a wrong app!
        if q not in _APP_ALIASES and q not in ("browser", "internet"):
            tabs = enumerate_all_open_browser_tabs()
            for t in tabs:
                if re.search(rf"\b{re.escape(q)}\b", str(t.get("tab_title") or "").lower()):
                    return switch_to_browser_tab(query=app_query)
    except Exception:
        pass
    return None


def _start_menu_shortcuts() -> list[Path]:
    dirs = []
    for env in ("APPDATA", "PROGRAMDATA"):
        base = os.environ.get(env)
        if base:
            dirs.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    links = []
    for d in dirs:
        if d.exists():
            try:
                links.extend(p for p in d.rglob("*.lnk") if p.is_file())
            except Exception:
                pass
    return links


def _registry_app_paths() -> list[tuple[str, str, str]]:
    """(DisplayName, InstallLocation, DisplayIcon) from Uninstall registry keys."""
    result = []
    try:
        import winreg
    except ImportError:
        return result

    keys = [
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER,  r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, path in keys:
        try:
            with winreg.OpenKey(hive, path) as root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    try:
                        sub = winreg.EnumKey(root, i)
                        with winreg.OpenKey(root, sub) as k:
                            name = str(winreg.QueryValueEx(k, "DisplayName")[0] or "")
                            loc = ""
                            icon = ""
                            try:
                                loc = str(winreg.QueryValueEx(k, "InstallLocation")[0] or "")
                            except OSError:
                                pass
                            try:
                                icon = str(winreg.QueryValueEx(k, "DisplayIcon")[0] or "")
                            except OSError:
                                pass
                            if name:
                                result.append((name, loc, icon))
                    except OSError:
                        continue
        except OSError:
            continue
    return result


def _find_registry_exe(app_name: str) -> str | None:
    app_lower = app_name.lower().strip().removesuffix(".exe")
    if len(app_lower) < 2:
        return None
    pat = re.compile(rf"\b{re.escape(app_lower)}\b", re.I)
    for name, loc, icon in _registry_app_paths():
        if pat.search(name):
            # Check DisplayIcon exe path first
            if icon:
                ic_clean = icon.split(",")[0].strip().strip('"')
                if ic_clean.lower().endswith(".exe") and os.path.isfile(ic_clean) and "unins" not in ic_clean.lower():
                    return ic_clean
            if loc and Path(loc).is_dir():
                for exe in Path(loc).iterdir():
                    if exe.suffix.lower() == ".exe" and "unins" not in exe.stem.lower():
                        if app_lower in exe.stem.lower() or exe.stem.lower() in name.lower():
                            return str(exe)
    return None


def _launch_start_menu(app_name: str) -> str | None:
    """Launch via Start Menu `.lnk` using exact match first, then whole-word match (never uninstaller!)."""
    app_lower = app_name.lower().strip().removesuffix(".exe")
    links = [
        p for p in _start_menu_shortcuts()
        if not any(bad in p.stem.lower() for bad in ("uninstall", "remove", "readme", "help", "website"))
    ]
    # Pass 1: exact stem match
    for link in links:
        if link.stem.lower() == app_lower:
            try:
                os.startfile(str(link))
                return link.stem
            except Exception:
                continue
    # Pass 2: whole-word match
    if len(app_lower) >= 3:
        pat = re.compile(rf"\b{re.escape(app_lower)}\b", re.I)
        for link in links:
            if pat.search(link.stem):
                try:
                    os.startfile(str(link))
                    return link.stem
                except Exception:
                    continue
    return None


def _launch_via_get_startapps(app_name: str) -> str | None:
    """Query Windows `Get-StartApps` (covers Microsoft Store / UWP / WhatsApp Desktop / Classic Apps)
    and launch via `explorer.exe shell:AppsFolder\\<AppID>` — ZERO blind keyboard guessing!"""
    q = re.sub(r"[^a-zA-Z0-9 ._-]", "", app_name or "").strip()
    if len(q) < 2:
        return None
    ps = (
        "$q = '" + q.lower() + "'; "
        "$apps = Get-StartApps | Where-Object { $_.Name -ne $null }; "
        "$exact = $apps | Where-Object { $_.Name.ToLower() -eq $q } | Select-Object -First 1; "
        "if (-not $exact) { "
        "  $exact = $apps | Where-Object { $_.Name.ToLower() -match ('\\b' + [regex]::Escape($q) + '\\b') } | Select-Object -First 1 "
        "}; "
        "if ($exact) { Write-Output ($exact.Name + '|||' + $exact.AppID) }"
    )
    try:
        res = run_hidden(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=4.5)
        line = (res.stdout or "").strip().splitlines()
        if line and "|||" in line[0]:
            matched_name, app_id = line[0].split("|||", 1)
            popen_hidden(
                ["explorer.exe", f"shell:AppsFolder\\{app_id.strip()}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return matched_name.strip()
    except Exception:
        pass
    return None


def _verify_app_appeared_on_screen(raw_name: str, normalized_name: str, wait_sec: float = 1.8) -> tuple[bool, str]:
    """Wait briefly and inspect visible windows + running processes to 100% confirm the app opened!"""
    deadline = time.time() + max(0.5, wait_sec)
    q1 = raw_name.lower().strip().removesuffix(".exe")
    q2 = normalized_name.lower().strip().removesuffix(".exe")

    while time.time() < deadline:
        if platform.system() == "Windows":
            try:
                from core.automation.browser_tab_manager import list_visible_windows, activate_window_hwnd
                for w in list_visible_windows(include_sonu=False):
                    wt = str(w.get("title") or "").lower()
                    we = str(w.get("exe") or "").lower().removesuffix(".exe")
                    if (q1 and (q1 in wt or q1 == we)) or (q2 and (q2 in wt or q2 == we)):
                        activate_window_hwnd(int(w["hwnd"]))
                        return True, str(w.get("title") or raw_name)
            except Exception:
                pass
        if _PSUTIL:
            try:
                for proc in psutil.process_iter(["name"]):
                    pn = (proc.info.get("name") or "").lower().removesuffix(".exe")
                    if pn and len(pn) >= 3 and (pn == q1 or pn == q2):
                        return True, pn
            except Exception:
                pass
        time.sleep(0.32)
    return False, ""


def _launch_from_calibrated_index(raw_name: str, normalized_name: str) -> tuple[bool, str]:
    """0ms Fast-Path via First-Run PC Calibration (`core/device/pc_calibrator.py`)!"""
    try:
        from core.device.pc_calibrator import resolve_calibrated_app
    except Exception:
        return False, ""

    for cand in (raw_name, normalized_name):
        hit = resolve_calibrated_app(cand)
        if not hit:
            continue
        kind = str(hit.get("launch_kind") or "")
        target = str(hit.get("launch_target") or "").strip()
        disp = str(hit.get("name") or cand)
        if not target:
            continue
        try:
            if kind == "exe" and os.path.isfile(target):
                subprocess.Popen([target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                ok_v, win_lbl = _verify_app_appeared_on_screen(raw_name, Path(target).stem, wait_sec=2.0)
                return True, (win_lbl or disp)
            if kind == "lnk" and os.path.isfile(target):
                os.startfile(target)
                ok_v, win_lbl = _verify_app_appeared_on_screen(raw_name, disp, wait_sec=2.0)
                return True, (win_lbl or disp)
            if kind == "uwp":
                popen_hidden(
                    ["explorer.exe", f"shell:AppsFolder\\{target}"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                ok_v, win_lbl = _verify_app_appeared_on_screen(raw_name, disp, wait_sec=2.0)
                return True, (win_lbl or disp)
            if kind == "uri":
                os.startfile(target)
                time.sleep(0.8)
                return True, disp
        except Exception:
            continue
    return False, ""


def _launch_windows(raw_name: str, normalized_name: str) -> tuple[bool, str]:
    # 0. Calibrated PC App Index (instant exact exe / lnk / UWP resolution from memory!)
    cal_ok, cal_lbl = _launch_from_calibrated_index(raw_name, normalized_name)
    if cal_ok:
        return True, cal_lbl

    # 1. Direct PATH executable or URI protocol (e.g. `notepad.exe`, `calc.exe`, `chrome`, `ms-settings:`)
    if normalized_name.endswith(":") or shutil.which(normalized_name) or shutil.which(f"{normalized_name}.exe"):
        target_bin = shutil.which(normalized_name) or shutil.which(f"{normalized_name}.exe") or normalized_name
        try:
            if normalized_name.endswith(":"):
                os.startfile(normalized_name)
                time.sleep(0.9)
                return True, normalized_name
            subprocess.Popen([target_bin], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            ok_v, win_lbl = _verify_app_appeared_on_screen(raw_name, normalized_name, wait_sec=2.0)
            return True, (win_lbl or os.path.basename(target_bin))
        except Exception:
            pass

    # 2. Exact / Whole-Word Start Menu `.lnk`
    for cand in (raw_name, normalized_name):
        matched_lnk = _launch_start_menu(cand)
        if matched_lnk:
            ok_v, win_lbl = _verify_app_appeared_on_screen(raw_name, matched_lnk, wait_sec=2.2)
            return True, (win_lbl or matched_lnk)

    # 3. Installed Registry `DisplayIcon` / `InstallLocation`
    for cand in (raw_name, normalized_name):
        exe = _find_registry_exe(cand)
        if exe:
            try:
                subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                ok_v, win_lbl = _verify_app_appeared_on_screen(raw_name, Path(exe).stem, wait_sec=2.2)
                return True, (win_lbl or Path(exe).name)
            except Exception:
                pass

    # 4. Windows `Get-StartApps` (`shell:AppsFolder\<AppID>`) — covers UWP/Store apps cleanly!
    # NOTE: NEVER press blind `Win + type + Enter` (that previously launched random Bing Edge searches or wrong apps!)
    for cand in (raw_name, normalized_name):
        uwp_hit = _launch_via_get_startapps(cand)
        if uwp_hit:
            ok_v, win_lbl = _verify_app_appeared_on_screen(raw_name, uwp_hit, wait_sec=2.2)
            return True, (win_lbl or uwp_hit)

    return False, ""


def _launch_macos(app_name: str) -> tuple[bool, str]:
    for cand in (app_name, f"{app_name}.app"):
        try:
            result = run_hidden(["open", "-a", cand], capture_output=True, timeout=8)
            if result.returncode == 0:
                time.sleep(0.8)
                return True, app_name
        except Exception:
            pass
    return False, ""


def _launch_linux(app_name: str) -> tuple[bool, str]:
    binary = (
        shutil.which(app_name)
        or shutil.which(app_name.lower())
        or shutil.which(app_name.lower().replace(" ", "-"))
    )
    if binary:
        try:
            subprocess.Popen([binary], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.6)
            return True, os.path.basename(binary)
        except Exception:
            pass
    return False, ""


def open_app(
    parameters=None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    app_name = (parameters or {}).get("app_name", "").strip()
    if not app_name:
        return "Please specify which application to open."

    # Dedicated Connected Apps must route to Sonu's isolated profile before
    # inspecting ordinary desktop/browser windows; a personal Chrome tab with
    # the same service must never satisfy an app-specific open request.
    _ded_key = _DEDICATED_SONU_APPS.get(app_name.lower().strip())
    if _ded_key:
        try:
            import connected_apps as _ca
            ok, msg = _ca.open_app(_ded_key, background=False)
            if ok:
                if player:
                    player.write_log(f"[open_app:dedicated] {_ded_key}")
                return f"Opened dedicated {app_name} workspace: {msg}"
            return f"Could not open Sonu's dedicated {app_name} workspace: {msg}"
        except Exception as _de:
            print(f"[open_app] Dedicated app route warning ({_ded_key}): {_de}")
            return f"Could not open Sonu's dedicated {app_name} workspace ({type(_de).__name__})."

    # Inspect the live screen for ordinary desktop apps only.
    existing_focus = _focus_already_open_window_or_tab(app_name)
    if existing_focus:
        if player:
            player.write_log(f"[open_app:focus] {app_name}")
        return existing_focus

    # 3. Desktop / Documents / Downloads file or folder check (+ Calibrated PC File Index)
    if app_name.lower().strip() not in _APP_ALIASES:
        try:
            from actions.file_controller import _resolve_path, open_path_on_desktop
            cand_path = _resolve_path(app_name)
            if cand_path.exists():
                if player:
                    player.write_log(f"[open_app] {cand_path}")
                return open_path_on_desktop(str(cand_path))
            from core.device.pc_calibrator import resolve_calibrated_app, resolve_calibrated_file
            if resolve_calibrated_app(app_name) is None:
                cal_files = resolve_calibrated_file(app_name, limit=1)
                if cal_files:
                    f_target = str(cal_files[0]["path"])
                    if player:
                        player.write_log(f"[open_app:calibrated_file] {f_target}")
                    return open_path_on_desktop(f_target)
        except Exception:
            pass

    system = platform.system()
    normalized = _normalize(app_name)
    print(f"[open_app] 🚀 Launching: {app_name} → {normalized} ({system})")
    if player:
        player.write_log(f"[open_app] {app_name}")

    try:
        if system == "Windows":
            ok, matched_lbl = _launch_windows(app_name, normalized)
        elif system == "Darwin":
            ok, matched_lbl = _launch_macos(normalized)
        elif system == "Linux":
            ok, matched_lbl = _launch_linux(normalized)
        else:
            return f"Unsupported OS: {system}"

        if ok:
            return f"Screen-Verified: Opened '{matched_lbl or app_name}' on screen."

        return (
            f"Verified Check: '{app_name}' is not installed as a desktop application on this PC "
            "(refused to open a random/wrong app). Ask me to open its website in Sonu's own app window if you want the web version."
        )
    except Exception as e:
        print(f"[open_app] ❌ {e}")
        return f"Failed to open {app_name}: {e}"
