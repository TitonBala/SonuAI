from core.storage.paths import get_config_path
# actions/computer_settings.py
# SonuAI — Computer Settings & UI Controls
#
# Kullanıcı "sesi aç", "uygulamayı kapat", "tam ekran yap", "şunu yaz" gibi
# bilgisayar kontrol komutları verdiğinde bu dosya devreye girer.
#
# - Intent detection: Gemini ile (multi-language, hardcoded keyword yok)
# - Cross-platform: Windows / macOS / Linux
# - pyautogui + platform-specific API'ler

import os
import time
import subprocess
from winhidden import run_hidden
import sys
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


def _screen_capture_enabled() -> bool:
    try:
        from core.privacy import is_enabled
        return is_enabled("screen")
    except Exception:
        return False


try:
    import pyperclip
    _PYPERCLIP = True
except ImportError:
    _PYPERCLIP = False

_OS = platform.system()

def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR        = get_base_dir()
API_CONFIG_PATH = get_config_path('api_keys.json')

import json
def _get_api_key() -> str:
    from api_keys import next_key
    return next_key()


def volume_up():
    if _OS == "Windows":
        for _ in range(5): _pg().press("volumeup")
    elif _OS == "Darwin":
        run_hidden(["osascript", "-e", "set volume output volume (output volume of (get volume settings) + 10)"])
    else:
        run_hidden(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+10%"])

def volume_down():
    if _OS == "Windows":
        for _ in range(5): _pg().press("volumedown")
    elif _OS == "Darwin":
        run_hidden(["osascript", "-e", "set volume output volume (output volume of (get volume settings) - 10)"])
    else:
        run_hidden(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-10%"])

def _get_win_endpoint_volume():
    """Return `IAudioEndpointVolume` COM pointer compatible with BOTH modern `pycaw`
    (`AudioDevice.EndpointVolume` / `AudioDevice._dev.Activate`) AND classic `pycaw` (`IMMDevice.Activate`)."""
    try:
        import comtypes
        comtypes.CoInitialize()
    except Exception:
        pass
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    devices = AudioUtilities.GetSpeakers()
    if devices is None:
        raise RuntimeError("No active Windows speaker endpoint found")
    ep = getattr(devices, "EndpointVolume", None)
    if ep is not None:
        return ep
    raw_dev = getattr(devices, "_dev", None) or devices
    interface = raw_dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(interface, POINTER(IAudioEndpointVolume))


def _set_master_mute_win(mute_state: bool | None) -> bool:
    """Deterministic Windows master mute: True=mute, False=unmute, None=toggle."""
    if _OS != "Windows":
        return False
    vol = None
    try:
        vol = _get_win_endpoint_volume()
        if mute_state is None:
            cur = bool(vol.GetMute())
            vol.SetMute(0 if cur else 1, None)
        else:
            vol.SetMute(1 if mute_state else 0, None)
        return True
    except Exception as e:
        print(f"[Settings] ⚠️ pycaw mute failed: {e}")
        return False
    finally:
        vol = None


def volume_mute():
    if _OS == "Windows":
        if _set_master_mute_win(True):
            return
        _pg().press("volumemute")
    elif _OS == "Darwin":
        run_hidden(["osascript", "-e", "set volume with output muted"])
    else:
        run_hidden(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1"])


def volume_unmute():
    if _OS == "Windows":
        if _set_master_mute_win(False):
            return
        _pg().press("volumemute")
    elif _OS == "Darwin":
        run_hidden(["osascript", "-e", "set volume without output muted"])
    else:
        run_hidden(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"])


def volume_toggle_mute():
    if _OS == "Windows":
        if _set_master_mute_win(None):
            return
        _pg().press("volumemute")
    elif _OS == "Darwin":
        run_hidden(["osascript", "-e", "set volume with output muted"])
    else:
        run_hidden(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"])

def volume_set(value: int):
    value = max(0, min(100, int(value)))
    if _OS == "Windows":
        vol = None
        try:
            vol = _get_win_endpoint_volume()
            vol.SetMasterVolumeLevelScalar(value / 100.0, None)
            vol.SetMute(1 if value == 0 else 0, None)
            print(f"[Settings] 🔊 Volume → {value}%")
            return
        except Exception as e:
            print(f"[Settings] ⚠️ pycaw failed ({e}); applying hardware volume step fallback")
            try:
                pg = _pg()
                for _ in range(50):
                    pg.press("volumedown")
                for _ in range(round(value / 2)):
                    pg.press("volumeup")
            except Exception:
                pass
            return
        finally:
            vol = None
    elif _OS == "Darwin":
        run_hidden(["osascript", "-e", f"set volume output volume {value}"])
        return
    else:
        run_hidden(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{value}%"])
        return

def _win_brightness_get() -> int:
    try:
        out = run_hidden(
            ["powershell", "-NoProfile", "-Command",
             "(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightness).CurrentBrightness"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10
        )
        val = out.stdout.strip()
        return int(val) if val.isdigit() else -1
    except Exception as e:
        print(f"[Settings] ⚠️ Brightness get failed: {e}")
        return -1

def _win_brightness_set(percent: int) -> bool:
    percent = max(0, min(100, int(percent)))
    try:
        run_hidden(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1,{percent})"],
            capture_output=True, timeout=10
        )
        return True
    except Exception as e:
        print(f"[Settings] ⚠️ Brightness set failed: {e}")
        return False

_YT_PLAYER_ALIASES = {
    "sonu player", "sonu players", "sonuai player", "video player",
    "music player", "youtube", "youtube player", "yt", "yt player",
    "player", "song", "music",
}


def app_volume(app_name: str, level: int | None = None, unmute: bool = False) -> str:
    """Per-app volume control on Windows (+ direct YouTube Pure iFrame Player bridge).
    level=None & unmute=False → mute. level=0-100 → set %."""
    if not app_name:
        return "No app name provided, sir."
    want = app_name.lower().replace(".exe", "").strip()

    # 1. Direct bridge to Sonu's Pure iFrame YouTube Player!
    if want in _YT_PLAYER_ALIASES or any(k in want for k in ("sonu player", "youtube", "video player")):
        try:
            from actions import youtube_video as _yt
            if _yt.is_player_active() or want in ("sonu player", "sonu players", "youtube player", "video player"):
                if unmute and level is None:
                    ok, msg = _yt.set_player_volume(mute=False)
                elif level is None:
                    ok, msg = _yt.set_player_volume(mute=True)
                else:
                    ok, msg = _yt.set_player_volume(level=int(level))
                if ok:
                    return msg
        except Exception as e:
            print(f"[Settings] ⚠️ YouTube player volume bridge error: {e}")

    if _OS != "Windows":
        return "Per-app volume is only supported on Windows."
    sessions = None
    targets = None
    try:
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass
        from pycaw.pycaw import AudioUtilities
        sessions = AudioUtilities.GetAllSessions()
        aliases = {want}
        if want in _YT_PLAYER_ALIASES or want in ("browser",):
            aliases.update({"chrome", "msedge", "brave", "firefox", "opera"})
        targets = []
        for sess in sessions:
            try:
                name = (sess.Process and sess.Process.name().lower()) or ""
            except Exception:
                name = ""
            if name and any(a in name for a in aliases):
                targets.append(sess)
        if not targets:
            return f"Could not find app '{app_name}' playing audio, sir."
        if unmute and level is None:
            for t in targets:
                t.SimpleAudioVolume.SetMute(0, None)
            return f"Unmuted {app_name}, sir."
        if level is None:
            for t in targets:
                t.SimpleAudioVolume.SetMute(1, None)
            return f"Muted {app_name}, sir."
        clamped = max(0, min(100, int(level)))
        for t in targets:
            t.SimpleAudioVolume.SetMasterVolume(clamped / 100.0, None)
            t.SimpleAudioVolume.SetMute(1 if clamped == 0 else 0, None)
        return f"{app_name} volume set to {clamped}%."
    except Exception as e:
        return f"App volume control failed: {e}"
    finally:
        targets = None
        sessions = None

def media_play_pause():     _pg().press("playpause")
def media_next():           _pg().press("nexttrack")
def media_prev():           _pg().press("prevtrack")
def media_stop():           _pg().press("stop")

def brightness_up():
    if _OS == "Windows":
        current = _win_brightness_get()
        if current >= 0:
            _win_brightness_set(current + 10)
            return
    elif _OS == "Darwin":
        run_hidden(["osascript", "-e", "tell application \"System Events\" to key code 144"])
        return
    else:
        run_hidden(["brightnessctl", "set", "+10%"])
        return
    _pg().hotkey("win", "a")
    time.sleep(0.3)

def brightness_down():
    if _OS == "Windows":
        current = _win_brightness_get()
        if current >= 0:
            _win_brightness_set(current - 10)
            return
    elif _OS == "Darwin":
        run_hidden(["osascript", "-e", "tell application \"System Events\" to key code 145"])
        return
    else:
        run_hidden(["brightnessctl", "set", "10%-"])
        return
    _pg().hotkey("win", "a")
    time.sleep(0.3)

def brightness_set(percent: int):
    if _OS == "Windows":
        if _win_brightness_set(percent):
            return
    elif _OS == "Darwin":
        run_hidden(["osascript", "-e", f"set brightness {percent}"])
        return
    else:
        run_hidden(["brightnessctl", "set", f"{percent}%"])
        return
    raise RuntimeError("Could not set brightness via native API")


def close_app():
    if _OS == "Darwin":
        _pg().hotkey("command", "q")
    else:
        _pg().hotkey("alt", "f4")

def close_window():
    if _OS == "Darwin":
        _pg().hotkey("command", "w")
    else:
        _pg().hotkey("ctrl", "w")

def full_screen():
    if _OS == "Darwin":
        _pg().hotkey("ctrl", "command", "f")
    else:
        _pg().press("f11")

def minimize_window():
    if _OS == "Darwin":
        _pg().hotkey("command", "m")
    else:
        _pg().hotkey("win", "down")

def maximize_window():
    if _OS == "Darwin":
        run_hidden(["osascript", "-e",
            'tell application "System Events" to keystroke "f" using {control down, command down}'])
    else:
        _pg().hotkey("win", "up")

def snap_left():
    if _OS == "Windows": _pg().hotkey("win", "left")

def snap_right():
    if _OS == "Windows": _pg().hotkey("win", "right")

def switch_window():
    if _OS == "Darwin":
        _pg().hotkey("command", "tab")
    else:
        _pg().hotkey("alt", "tab")

def show_desktop():
    if _OS == "Darwin":
        _pg().hotkey("fn", "f11")
    elif _OS == "Windows":
        _pg().hotkey("win", "d")
    else:
        _pg().hotkey("super", "d")

def open_task_manager():
    if _OS == "Windows":
        _pg().hotkey("ctrl", "shift", "esc")
    elif _OS == "Darwin":
        subprocess.Popen(["open", "-a", "Activity Monitor"])
    else:
        subprocess.Popen(["gnome-system-monitor"])

def open_task_view():
    if _OS == "Windows":
        _pg().hotkey("win", "tab")


def focus_search():
    if _OS == "Darwin": _pg().hotkey("command", "l")
    else:               _pg().hotkey("ctrl", "l")

def pause_video():      _pg().press("space")
def refresh_page():
    if _OS == "Darwin": _pg().hotkey("command", "r")
    else:               _pg().press("f5")

def close_tab():
    if _OS == "Darwin": _pg().hotkey("command", "w")
    else:               _pg().hotkey("ctrl", "w")

def new_tab():
    if _OS == "Darwin": _pg().hotkey("command", "t")
    else:               _pg().hotkey("ctrl", "t")

def next_tab():
    if _OS == "Darwin": _pg().hotkey("command", "shift", "bracketright")
    else:               _pg().hotkey("ctrl", "tab")

def prev_tab():
    if _OS == "Darwin": _pg().hotkey("command", "shift", "bracketleft")
    else:               _pg().hotkey("ctrl", "shift", "tab")

def go_back():
    if _OS == "Darwin": _pg().hotkey("command", "left")
    else:               _pg().hotkey("alt", "left")

def go_forward():
    if _OS == "Darwin": _pg().hotkey("command", "right")
    else:               _pg().hotkey("alt", "right")

def zoom_in():
    if _OS == "Darwin": _pg().hotkey("command", "equal")
    else:               _pg().hotkey("ctrl", "equal")

def zoom_out():
    if _OS == "Darwin": _pg().hotkey("command", "minus")
    else:               _pg().hotkey("ctrl", "minus")

def zoom_reset():
    if _OS == "Darwin": _pg().hotkey("command", "0")
    else:               _pg().hotkey("ctrl", "0")

def find_on_page():
    if _OS == "Darwin": _pg().hotkey("command", "f")
    else:               _pg().hotkey("ctrl", "f")

def reload_page_n(n: int):
    for _ in range(n):
        refresh_page()
        time.sleep(0.8)


def scroll_up(amount: int = 500):   _pg().scroll(amount)
def scroll_down(amount: int = 500): _pg().scroll(-amount)
def scroll_top():    _pg().hotkey("ctrl", "home") if _OS != "Darwin" else _pg().hotkey("command", "up")
def scroll_bottom(): _pg().hotkey("ctrl", "end")  if _OS != "Darwin" else _pg().hotkey("command", "down")
def page_up():       _pg().press("pageup")
def page_down():     _pg().press("pagedown")


def copy():
    if _OS == "Darwin": _pg().hotkey("command", "c")
    else:               _pg().hotkey("ctrl", "c")

def paste():
    if _OS == "Darwin": _pg().hotkey("command", "v")
    else:               _pg().hotkey("ctrl", "v")

def cut():
    if _OS == "Darwin": _pg().hotkey("command", "x")
    else:               _pg().hotkey("ctrl", "x")

def undo():
    if _OS == "Darwin": _pg().hotkey("command", "z")
    else:               _pg().hotkey("ctrl", "z")

def redo():
    if _OS == "Darwin": _pg().hotkey("command", "shift", "z")
    else:               _pg().hotkey("ctrl", "y")

def select_all():
    if _OS == "Darwin": _pg().hotkey("command", "a")
    else:               _pg().hotkey("ctrl", "a")

def save_file():
    if _OS == "Darwin": _pg().hotkey("command", "s")
    else:               _pg().hotkey("ctrl", "s")

def press_enter():  _pg().press("enter")
def press_escape(): _pg().press("escape")
def press_key(key: str): _pg().press(key)

def type_text(text: str, press_enter_after: bool = False):
    if not text:
        return
    if _PYPERCLIP:
        pyperclip.copy(text)
        time.sleep(0.1)
        paste()
    else:
        _pg().write(str(text), interval=0.03)
    if press_enter_after:
        time.sleep(0.1)
        _pg().press("enter")

def write_on_screen(text: str):
    type_text(text)

def take_screenshot():
    if not _screen_capture_enabled():
        return "Screen capture is disabled in Settings → Privacy."
    if _OS == "Windows":
        _pg().hotkey("win", "shift", "s")
    elif _OS == "Darwin":
        _pg().hotkey("command", "shift", "3")
    else:
        _pg().hotkey("ctrl", "print_screen")

def lock_screen():
    if _OS == "Windows":
        _pg().hotkey("win", "l")
    elif _OS == "Darwin":
        run_hidden(["pmset", "displaysleepnow"])
    else:
        run_hidden(["gnome-screensaver-command", "-l"])

def open_system_settings():
    if _OS == "Windows":
        _pg().hotkey("win", "i")
    elif _OS == "Darwin":
        subprocess.Popen(["open", "-a", "System Preferences"])
    else:
        subprocess.Popen(["gnome-control-center"])

def open_file_explorer():
    if _OS == "Windows":
        _pg().hotkey("win", "e")
    elif _OS == "Darwin":
        subprocess.Popen(["open", Path.home()])
    else:
        subprocess.Popen(["xdg-open", Path.home()])

def open_run():
    if _OS == "Windows":
        _pg().hotkey("win", "r")

def sleep_display():
    if _OS == "Windows":
        try:
            import ctypes
            ctypes.windll.user32.SendMessageW(0xFFFF, 0x0112, 0xF170, 2)
        except Exception:
            pass
    elif _OS == "Darwin":
        run_hidden(["pmset", "displaysleepnow"])
    else:
        run_hidden(["xset", "dpms", "force", "off"])

_NO_PG_REQUIRED_ACTIONS = frozenset({
    "mute", "unmute", "toggle_mute",
    "sleep", "sleep_computer", "pc_sleep", "suspend",
    "hibernate", "hibernate_computer",
    "restart", "restart_computer", "reboot",
    "shutdown", "shut_down", "power_off", "turn_off_computer",
    "cancel_shutdown", "abort_shutdown",
    "lock", "lock_screen", "screen_off", "turn_off_screen", "display_off",
    "dark_mode", "toggle_dark_mode", "night_mode",
    "wifi", "toggle_wifi", "wifi_on", "wifi_off", "wifi_status",
    "bluetooth", "toggle_bluetooth", "bluetooth_on", "bluetooth_off",
    "empty_recycle_bin", "clear_recycle_bin", "recycle_bin", "open_recycle_bin",
    "clean_temp", "clean_junk", "clean_cache", "disk_cleanup",
    "clean_pc", "full_cleanup", "optimize_pc", "boost_pc",
    "flush_dns", "reset_network", "fix_network",
    "close_frozen_apps", "kill_unresponsive",
    "diagnose_pc", "check_pc_problems", "pc_health_check",
    "repair_pc", "fix_pc", "troubleshoot_pc", "auto_fix_pc",
    "brightness_up", "brightness_down",
})


def sleep_computer():
    if _OS == "Windows":
        try:
            res = run_hidden(
                ["powershell", "-NoProfile", "-Command",
                 "Add-Type -AssemblyName System.Windows.Forms; "
                 "[System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)"],
                capture_output=True, timeout=10
            )
            if res.returncode == 0:
                return
        except Exception:
            pass
        run_hidden(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
    elif _OS == "Darwin":
        run_hidden(["pmset", "sleepnow"])
    else:
        run_hidden(["systemctl", "suspend"])


def hibernate_computer():
    if _OS == "Windows":
        run_hidden(["shutdown", "/h"])
    elif _OS == "Darwin":
        run_hidden(["pmset", "sleepnow"])
    else:
        run_hidden(["systemctl", "hibernate"])


def cancel_shutdown():
    if _OS == "Windows":
        run_hidden(["shutdown", "/a"])
    elif _OS == "Linux":
        run_hidden(["shutdown", "-c"])


def _query_recycle_bin_stats() -> tuple[int, int]:
    """Return `(item_count, total_bytes)` currently in the Windows Recycle Bin."""
    if _OS != "Windows":
        return 0, 0
    try:
        import ctypes

        class _SHQUERYRBINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.c_uint32),
                ("i64Size", ctypes.c_int64),
                ("i64NumItems", ctypes.c_int64),
            ]

        info = _SHQUERYRBINFO()
        info.cbSize = ctypes.sizeof(_SHQUERYRBINFO)
        hr = ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
        if hr == 0:
            return max(0, int(info.i64NumItems)), max(0, int(info.i64Size))
    except Exception:
        pass
    return 0, 0


def open_recycle_bin() -> str:
    if _OS == "Windows":
        items, sz = _query_recycle_bin_stats()
        run_hidden(["explorer.exe", "shell:RecycleBinFolder"])
        mb = sz / (1024 * 1024)
        return f"Opened Recycle Bin ({items} items, {mb:.1f} MB)."
    return "Opening Recycle Bin is supported on Windows."


def empty_recycle_bin() -> str:
    if _OS == "Windows":
        items_before, bytes_before = _query_recycle_bin_stats()
        mb_before = bytes_before / (1024 * 1024)
        try:
            import ctypes
            # SHERB_NOCONFIRMATION (0x1) | SHERB_NOPROGRESSUI (0x2) | SHERB_NOSOUND (0x4) = 0x7
            hr = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x0007)
            # S_OK (0) or E_UNEXPECTED (-2147418113 when Recycle Bin is already empty)
            if hr in (0, -2147418113, 0x8000FFFF):
                if items_before > 0:
                    return f"Recycle Bin emptied, sir — removed {items_before} items ({mb_before:.1f} MB freed)."
                return "Recycle Bin emptied, sir (it was already clean)."
        except Exception as e:
            print(f"[Settings] ⚠️ SHEmptyRecycleBinW failed: {e}")
        try:
            run_hidden(
                ["powershell", "-NoProfile", "-Command",
                 "Clear-RecycleBin -Force -ErrorAction SilentlyContinue"],
                capture_output=True, timeout=15,
            )
            return f"Recycle Bin emptied, sir ({mb_before:.1f} MB freed)."
        except Exception as e:
            return f"Could not empty Recycle Bin: {e}"
    return "Empty Recycle Bin is only supported on Windows."


def clean_temp_and_junk() -> str:
    """Safely purge temporary, crash-dump, and stale cache files across user/OS temp folders."""
    import shutil
    import tempfile

    candidate_dirs = set()
    try:
        candidate_dirs.add(os.path.abspath(tempfile.gettempdir()))
    except Exception:
        pass
    for env_k, sub in (
        ("TEMP", ""),
        ("TMP", ""),
        ("LOCALAPPDATA", "Temp"),
        ("LOCALAPPDATA", "CrashDumps"),
        ("LOCALAPPDATA", os.path.join("Microsoft", "Windows", "WER", "ReportArchive")),
        ("LOCALAPPDATA", os.path.join("Microsoft", "Windows", "WER", "ReportQueue")),
        ("WINDIR", "Temp"),
    ):
        base = os.environ.get(env_k)
        if base:
            p = os.path.abspath(os.path.join(base, sub) if sub else base)
            if os.path.isdir(p):
                candidate_dirs.add(p)

    now = time.time()
    removed_files = 0
    freed_bytes = 0
    # Never delete active PyInstaller `_MEI*` runtime extraction folders!
    active_mei = os.path.abspath(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False) else ""

    for d in candidate_dirs:
        try:
            entries = list(os.scandir(d))
        except Exception:
            continue
        for entry in entries:
            try:
                ep = os.path.abspath(entry.path)
                if active_mei and (ep == active_mei or active_mei.startswith(ep + os.sep)):
                    continue
                if entry.name.startswith("_MEI") or "sonu" in entry.name.lower():
                    continue
                st = entry.stat(follow_symlinks=False)
                # Skip very recently created files (< 120s old) so active apps aren't disturbed
                if (now - st.st_mtime) < 120:
                    continue
                if entry.is_file(follow_symlinks=False):
                    sz = st.st_size
                    os.unlink(ep)
                    removed_files += 1
                    freed_bytes += sz
                elif entry.is_dir(follow_symlinks=False):
                    # NEVER recursively delete other apps' temp directories:
                    # shared temp roots (%TEMP%, /tmp) hold active app data,
                    # editor state, and test basetemps. Only prune EMPTY
                    # stale dirs (v2.8.0 CI fix: rmtree here deleted pytest's
                    # basetemp mid-suite → 126 setup errors).
                    try:
                        os.rmdir(ep)  # fails harmlessly when non-empty
                        removed_files += 1
                    except OSError:
                        pass
            except Exception:
                continue

    mb = freed_bytes / (1024 * 1024)
    return f"Cleaned {removed_files} temporary/junk items ({mb:.1f} MB freed)."


def flush_dns_and_network() -> str:
    """Flush DNS resolver cache and verify live internet connectivity."""
    import socket

    flushed = False
    if _OS == "Windows":
        try:
            r = run_hidden(["ipconfig", "/flushdns"], capture_output=True, text=True, timeout=10)
            flushed = (r.returncode == 0)
        except Exception:
            pass
    net_ok = False
    latency_ms = 0
    t0 = time.perf_counter()
    for host_p in (("dns.google", 53), ("one.one.one.one", 53)):
        try:
            with socket.create_connection(host_p, timeout=2.0):
                net_ok = True
                latency_ms = int((time.perf_counter() - t0) * 1000)
                break
        except Exception:
            continue
    status_s = f"Internet reachable ({latency_ms} ms)" if net_ok else "Internet currently unreachable — check Wi-Fi/router"
    return f"{'Flushed Windows DNS cache. ' if flushed else ''}{status_s}."


def close_frozen_apps() -> str:
    """Detect and safely close hung ('Not Responding') user applications."""
    closed = []
    if _OS == "Windows":
        try:
            r = run_hidden(
                ["tasklist", "/FI", "STATUS eq NOT RESPONDING", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8,
            )
            protected = {"explorer.exe", "dwm.exe", "csrss.exe", "svchost.exe", "lsass.exe", "sonuai.exe", "python.exe"}
            for line in (r.stdout or "").splitlines():
                line = line.strip()
                if not line.startswith('"'):
                    continue
                parts = [p.strip('"') for p in line.split('","')]
                if len(parts) >= 2:
                    pname, pid_s = parts[0], parts[1]
                    if pname.lower() in protected or not pid_s.isdigit():
                        continue
                    run_hidden(["taskkill", "/PID", pid_s, "/F"], capture_output=True, timeout=5)
                    closed.append(f"{pname} (PID {pid_s})")
        except Exception:
            pass
    if closed:
        return f"Closed {len(closed)} frozen ('Not Responding') app(s): {', '.join(closed)}."
    return "No frozen or unresponsive applications detected."


def _trim_idle_working_sets() -> int:
    """Safely ask Windows kernel (`EmptyWorkingSet` / `SetProcessWorkingSetSize`) to reclaim paged idle RAM."""
    if _OS != "Windows":
        return 0
    trimmed = 0
    try:
        import ctypes
        import psutil
        k32 = ctypes.windll.kernel32
        PROCESS_QUERY_INFORMATION = 0x0400
        PROCESS_SET_QUOTA = 0x0100
        my_pid = os.getpid()
        for proc in psutil.process_iter(["pid", "name", "memory_info"]):
            try:
                pid = int(proc.info["pid"] or 0)
                if pid in (0, 4, my_pid):
                    continue
                rss = getattr(proc.info.get("memory_info"), "rss", 0) or 0
                if rss < 120 * 1024 * 1024:
                    continue
                h = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_SET_QUOTA, False, pid)
                if h:
                    if k32.SetProcessWorkingSetSize(h, ctypes.c_size_t(-1), ctypes.c_size_t(-1)):
                        trimmed += 1
                    k32.CloseHandle(h)
            except Exception:
                continue
    except Exception:
        pass
    return trimmed


def diagnose_pc() -> str:
    """Deep multi-subsystem PC diagnostics: CPU, RAM, Disk, Temp bloat, Recycle Bin, Frozen Apps, and Network."""
    import socket
    import tempfile

    findings = []
    issues = []
    try:
        import psutil
        cpu_p = psutil.cpu_percent(interval=0.35)
        mem = psutil.virtual_memory()
        findings.append(f"CPU: {cpu_p:.1f}% | RAM: {mem.percent:.1f}% ({mem.used / 1024**3:.1f}/{mem.total / 1024**3:.1f} GB)")
        if cpu_p >= 85.0:
            issues.append(f"High CPU load ({cpu_p:.1f}%)")
        if mem.percent >= 85.0:
            issues.append(f"High RAM pressure ({mem.percent:.1f}%)")

        for part in psutil.disk_partitions(all=False):
            if not part.fstype or part.fstype in ("cdrom",):
                continue
            try:
                u = psutil.disk_usage(part.mountpoint)
                free_gb = u.free / (1024**3)
                findings.append(f"Drive {part.mountpoint}: {free_gb:.1f} GB free ({100 - u.percent:.0f}% free)")
                if u.percent >= 90.0 or free_gb < 8.0:
                    issues.append(f"Low disk space on {part.mountpoint} ({free_gb:.1f} GB left)")
            except Exception:
                continue
    except Exception:
        pass

    # Temp bloat & Recycle Bin stats
    temp_bytes = 0
    try:
        tdir = tempfile.gettempdir()
        for entry in os.scandir(tdir):
            try:
                if entry.is_file(follow_symlinks=False):
                    temp_bytes += entry.stat(follow_symlinks=False).st_size
            except Exception:
                pass
    except Exception:
        pass
    rb_items, rb_bytes = _query_recycle_bin_stats()
    findings.append(f"Temp files: {temp_bytes / (1024*1024):.1f} MB | Recycle Bin: {rb_items} items ({rb_bytes / (1024*1024):.1f} MB)")
    if temp_bytes > 250 * 1024 * 1024:
        issues.append(f"Large Temp cache ({temp_bytes / (1024*1024):.0f} MB)")

    # Network check
    net_ok = False
    for hp in (("dns.google", 53), ("one.one.one.one", 53)):
        try:
            with socket.create_connection(hp, timeout=1.8):
                net_ok = True
                break
        except Exception:
            continue
    if not net_ok:
        issues.append("Internet/DNS connectivity unreachable")
    else:
        findings.append("Network: Online")

    verdict = "No critical issues found — PC is healthy!" if not issues else ("Issues detected: " + "; ".join(issues))
    return "PC Diagnostic Report: " + " | ".join(findings) + f". Verdict: {verdict}"


def clean_and_repair_pc(include_repair: bool = True) -> str:
    """Full PC cleanup + autonomous self-healing repair (Temp/Junk purge, frozen-app recovery,
    RAM working-set optimization, and DNS/network repair)."""
    steps = []
    steps.append(clean_temp_and_junk())
    if include_repair:
        steps.append(close_frozen_apps())
        trimmed = _trim_idle_working_sets()
        if trimmed > 0:
            steps.append(f"Optimized RAM working sets across {trimmed} background processes.")
        steps.append(flush_dns_and_network())
    rb_items, rb_bytes = _query_recycle_bin_stats()
    if rb_items > 0:
        steps.append(f"Note: Recycle Bin currently holds {rb_items} items ({rb_bytes / (1024*1024):.1f} MB) — ask 'empty Recycle Bin' if you want those permanently deleted too.")
    return " ".join(steps)


def _win_bluetooth_set(enable: bool | None = None) -> str:
    """Turn Windows Bluetooth radio On, Off, or Toggle via WinRT Radio API."""
    if _OS != "Windows":
        return "Bluetooth control is only supported on Windows."
    desired = "On" if enable is True else ("Off" if enable is False else "Toggle")
    ps_script = (
        "[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null; "
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
        "$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { "
        "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
        "$_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
        "Function Await($WinRtTask, $ResultType) { "
        "$asTask = $asTaskGeneric.MakeGenericMethod($ResultType); "
        "$netTask = $asTask.Invoke($null, @($WinRtTask)); "
        "$netTask.Wait(-1) | Out-Null; $netTask.Result }; "
        "Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null; "
        "$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]); "
        "$bt = $radios | Where-Object { $_.Kind -eq 'Bluetooth' }; "
        "if (-not $bt) { Write-Output 'NO_BT'; exit 0 }; "
        f"$mode = '{desired}'; "
        "foreach ($r in $bt) { "
        "$target = if ($mode -eq 'Toggle') { if ($r.State -eq 'On') { 'Off' } else { 'On' } } else { $mode }; "
        "Await ($r.SetStateAsync([Windows.Devices.Radios.RadioState]::$target)) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null; "
        "Write-Output $target }"
    )
    try:
        out = run_hidden(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
        )
        txt = (out.stdout or "").strip()
        if "NO_BT" in txt:
            return "No Bluetooth adapter found on this computer, sir."
        if "On" in txt:
            return "Bluetooth turned on."
        if "Off" in txt:
            return "Bluetooth turned off."
    except Exception as e:
        print(f"[Settings] ⚠️ Bluetooth WinRT failed: {e}")
    try:
        os.startfile("ms-settings:bluetooth")
        return "Opened Bluetooth settings."
    except Exception as e:
        return f"Could not toggle Bluetooth: {e}"


def _open_ms_setting(uri: str, label: str) -> str:
    if _OS == "Windows":
        try:
            os.startfile(uri)
            return f"Opened {label}."
        except Exception:
            run_hidden(["cmd", "/c", "start", "", uri])
            return f"Opened {label}."
    open_system_settings()
    return f"Opened {label}."


def _set_mic_mute_win(mute_state: bool | None, player=None) -> str:
    """Mute/unmute Sonu's mic AND Windows default microphone endpoint."""
    target_mute = True if mute_state is None else bool(mute_state)
    if player is not None:
        try:
            cur_ui_muted = bool(getattr(player, "muted", False))
            if mute_state is None or cur_ui_muted != target_mute:
                if hasattr(player, "_toggle_mute"):
                    if hasattr(player, "_safe_ui"):
                        player._safe_ui(player._toggle_mute)
                    else:
                        player._toggle_mute()
                else:
                    player.muted = target_mute
        except Exception:
            pass
    if _OS == "Windows":
        try:
            try:
                import comtypes
                comtypes.CoInitialize()
            except Exception:
                pass
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            mic = AudioUtilities.GetMicrophone()
            if mic is not None:
                iface = mic.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                ep = cast(iface, POINTER(IAudioEndpointVolume))
                if mute_state is None:
                    target_mute = not bool(ep.GetMute())
                ep.SetMute(1 if target_mute else 0, None)
        except Exception:
            pass
    return "Microphone muted." if target_mute else "Microphone unmuted."


def restart_computer():
    if _OS == "Windows":
        run_hidden(["shutdown", "/r", "/t", "5"])
    elif _OS == "Darwin":
        run_hidden(["osascript", "-e", 'tell application "System Events" to restart'])
    else:
        run_hidden(["sudo", "reboot"])

def shutdown_computer():
    if _OS == "Windows":
        run_hidden(["shutdown", "/s", "/t", "5"])
    elif _OS == "Darwin":
        run_hidden(["osascript", "-e", 'tell application "System Events" to shut down'])
    else:
        run_hidden(["sudo", "shutdown", "-h", "now"])

def _win_dark_mode(set_dark: bool) -> bool:
    value = "0" if set_dark else "1"
    cmd = (
        f"Set-ItemProperty -Path 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize' "
        f"-Name AppsUseLightTheme -Value {value}; "
        f"Set-ItemProperty -Path 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize' "
        f"-Name SystemUsesLightTheme -Value {value}"
    )
    try:
        run_hidden(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True, timeout=15
        )
        return True
    except Exception as e:
        print(f"[Settings] ⚠️ Dark mode failed: {e}")
        return False

def _win_dark_mode_current() -> bool | None:
    try:
        out = run_hidden(
            ["powershell", "-NoProfile", "-Command",
             "Get-ItemProperty -Path 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize' -Name AppsUseLightTheme | Select-Object -ExpandProperty AppsUseLightTheme"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10
        )
        val = out.stdout.strip()
        if val in ("0", "1"):
            return val == "0"
    except Exception as e:
        print(f"[Settings] ⚠️ Dark mode read failed: {e}")
    return None

def dark_mode():
    if _OS == "Windows":
        current = _win_dark_mode_current()
        if current is not None:
            _win_dark_mode(not current)
            return
    elif _OS == "Darwin":
        run_hidden(["osascript", "-e",
            'tell app "System Events" to tell appearance preferences to set dark mode to not dark mode'])
        return
    else:
        run_hidden(["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", "prefer-dark"])
        return
    _pg().hotkey("win", "a")
    time.sleep(0.3)

def _win_wifi_interface() -> str:
    try:
        out = run_hidden(
            ["powershell", "-NoProfile", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
             "(Get-NetAdapter | Where-Object { $_.InterfaceDescription -match 'Wireless|Wi-Fi|WiFi|WLAN|802.11' }).Name"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10
        )
        names = [n.strip() for n in out.stdout.splitlines() if n.strip()]
        if names:
            return names[0]
    except Exception as e:
        print(f"[Settings] ⚠️ WiFi iface detect failed: {e}")
    return ""

def _win_wifi_state(iface: str) -> str:
    try:
        safe = iface.replace("'", "''")
        out = run_hidden(
            ["powershell", "-NoProfile", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
             f"(Get-NetAdapter -Name '{safe}').Status"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10
        )
        status = out.stdout.strip().lower()
        if "disabled" in status:
            return "disabled"
        if status in ("up", "connected", "enabled"):
            return "enabled"
    except Exception as e:
        print(f"[Settings] ⚠️ WiFi state failed: {e}")
    return ""

def toggle_wifi():
    if _OS == "Windows":
        iface = _win_wifi_interface()
        if iface:
            state = _win_wifi_state(iface)
            if state:
                _win_wifi_set(state == "disabled")
            return
    elif _OS == "Darwin":
        run_hidden(["networksetup", "-setairportpower", "en0", "toggle"])
        return
    else:
        run_hidden(["nmcli", "radio", "wifi", "toggle"])
        return
    _pg().hotkey("win", "a")
    time.sleep(0.3)

def _win_wifi_set(enable: bool) -> str:
    iface = _win_wifi_interface()
    if not iface:
        return "No Wi-Fi adapter found, sir."
    state = _win_wifi_state(iface)
    if (enable and state == "enabled") or (not enable and state == "disabled"):
        return f"Wi-Fi is already {'enabled' if enable else 'disabled'}."
    try:
        safe = iface.replace("'", "''")
        run_hidden(
            ["powershell", "-NoProfile", "-Command",
             f"[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
             f"Disable-NetAdapter -Name '{safe}' -Confirm:$false"
             if not enable else
             f"[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
             f"Enable-NetAdapter -Name '{safe}' -Confirm:$false"],
            capture_output=True, timeout=20
        )
        return f"Wi-Fi turned {'on' if enable else 'off'}."
    except Exception as e:
        return f"Could not toggle Wi-Fi: {e}"

def wifi_status() -> str:
    if _OS != "Windows":
        return "WiFi status query is only supported on Windows."
    iface = _win_wifi_interface()
    if not iface:
        return "No Wi-Fi adapter found."
    state = _win_wifi_state(iface)
    return f"Wi-Fi is {state} on interface '{iface}'."

ACTION_MAP = {
    "volume_up":               volume_up,
    "volume_down":             volume_down,
    "mute":                    volume_mute,
    "unmute":                  volume_unmute,
    "volume_increase":         volume_up,
    "volume_decrease":         volume_down,
    "increase_volume":         volume_up,
    "decrease_volume":         volume_down,
    "turn_up_volume":          volume_up,
    "turn_down_volume":        volume_down,
    "louder":                  volume_up,
    "quieter":                 volume_down,
    "silence":                 volume_mute,
    "system_silent":           volume_mute,
    "toggle_mute":             volume_toggle_mute,
    "brightness_up":           brightness_up,
    "brightness_down":         brightness_down,
    "increase_brightness":     brightness_up,
    "decrease_brightness":     brightness_down,
    "brighter":                brightness_up,
    "dimmer":                  brightness_down,
    "dim_screen":              brightness_down,
    "brighten_screen":         brightness_up,
    "brightness_set":          brightness_set,
    "set_brightness":          brightness_set,
    "sleep_display":           sleep_display,
    "turn_off_screen":         sleep_display,
    "screen_off":              sleep_display,
    "display_off":             sleep_display,
    "change_screen":           sleep_display,
    "screen_sleep":            sleep_display,
    "monitor_off":             sleep_display,
    "turn_off_monitor":        sleep_display,
    "sleep":                   sleep_computer,
    "sleep_computer":          sleep_computer,
    "pc_sleep":                sleep_computer,
    "suspend":                 sleep_computer,
    "hibernate":               hibernate_computer,
    "hibernate_computer":      hibernate_computer,
    "cancel_shutdown":         cancel_shutdown,
    "abort_shutdown":          cancel_shutdown,
    "pause_video":             pause_video,
    "play_video":              pause_video,
    "pause":                   pause_video,
    "play":                    pause_video,
    "toggle_play":             pause_video,
    "stop_video":              pause_video,
    "resume_video":            pause_video,
    "close_app":               close_app,
    "close_window":            close_window,
    "quit_app":                close_app,
    "exit_app":                close_app,
    "kill_app":                close_app,
    "full_screen":             full_screen,
    "fullscreen":              full_screen,
    "toggle_fullscreen":       full_screen,
    "minimize":                minimize_window,
    "minimize_window":         minimize_window,
    "maximize":                maximize_window,
    "maximize_window":         maximize_window,
    "restore_window":          maximize_window,
    "snap_left":               snap_left,
    "snap_right":              snap_right,
    "window_left":             snap_left,
    "window_right":            snap_right,
    "switch_window":           switch_window,
    "alt_tab":                 switch_window,
    "next_window":             switch_window,
    "show_desktop":            show_desktop,
    "desktop":                 show_desktop,
    "hide_windows":            show_desktop,
    "task_manager":            open_task_manager,
    "open_task_manager":       open_task_manager,
    "task_view":               open_task_view,
    "screenshot":              take_screenshot,
    "take_screenshot":         take_screenshot,
    "capture_screen":          take_screenshot,
    "lock_screen":             lock_screen,
    "lock":                    lock_screen,
    "open_settings":           open_system_settings,
    "system_settings":         open_system_settings,
    "settings":                open_system_settings,
    "preferences":             open_system_settings,
    "file_explorer":           open_file_explorer,
    "open_explorer":           open_file_explorer,
    "explorer":                open_file_explorer,
    "open_files":              open_file_explorer,
    "run":                     open_run,
    "open_run":                open_run,
    "restart":                 restart_computer,
    "restart_computer":        restart_computer,
    "reboot":                  restart_computer,
    "reboot_computer":         restart_computer,
    "shutdown":                shutdown_computer,
    "shut_down":               shutdown_computer,
    "power_off":               shutdown_computer,
    "turn_off_computer":       shutdown_computer,
    "dark_mode":               dark_mode,
    "toggle_dark_mode":        dark_mode,
    "night_mode":              dark_mode,
    "dark_mode_on":            lambda: _win_dark_mode(True) if _OS == "Windows" else dark_mode(),
    "dark_mode_off":           lambda: _win_dark_mode(False) if _OS == "Windows" else dark_mode(),
    "light_mode":              lambda: _win_dark_mode(False) if _OS == "Windows" else dark_mode(),
    "toggle_wifi":             toggle_wifi,
    "wifi":                    toggle_wifi,
    "wifi_toggle":             toggle_wifi,
    "wifi_status":             wifi_status,
    "wifi_on":                 lambda: _win_wifi_set(True) if _OS == "Windows" else toggle_wifi(),
    "wifi_off":                lambda: _win_wifi_set(False) if _OS == "Windows" else toggle_wifi(),
    "bluetooth":               lambda: _win_bluetooth_set(None),
    "toggle_bluetooth":        lambda: _win_bluetooth_set(None),
    "bluetooth_on":            lambda: _win_bluetooth_set(True),
    "bluetooth_off":           lambda: _win_bluetooth_set(False),
    "empty_recycle_bin":       empty_recycle_bin,
    "clear_recycle_bin":       empty_recycle_bin,
    "recycle_bin":             empty_recycle_bin,
    "open_recycle_bin":        open_recycle_bin,
    "clean_temp":              clean_temp_and_junk,
    "clean_junk":              clean_temp_and_junk,
    "clean_cache":             clean_temp_and_junk,
    "disk_cleanup":            clean_temp_and_junk,
    "clean_pc":                lambda: clean_and_repair_pc(include_repair=False),
    "full_cleanup":            lambda: clean_and_repair_pc(include_repair=True),
    "optimize_pc":             lambda: clean_and_repair_pc(include_repair=True),
    "boost_pc":                lambda: clean_and_repair_pc(include_repair=True),
    "flush_dns":               flush_dns_and_network,
    "reset_network":           flush_dns_and_network,
    "fix_network":             flush_dns_and_network,
    "close_frozen_apps":       close_frozen_apps,
    "kill_unresponsive":       close_frozen_apps,
    "diagnose_pc":             diagnose_pc,
    "check_pc_problems":       diagnose_pc,
    "pc_health_check":         diagnose_pc,
    "repair_pc":               lambda: clean_and_repair_pc(include_repair=True),
    "fix_pc":                  lambda: clean_and_repair_pc(include_repair=True),
    "troubleshoot_pc":         lambda: clean_and_repair_pc(include_repair=True),
    "auto_fix_pc":             lambda: clean_and_repair_pc(include_repair=True),
    "night_light":             lambda: _open_ms_setting("ms-settings:nightlight", "Night Light settings"),
    "airplane_mode":           lambda: _open_ms_setting("ms-settings:network-airplanemode", "Airplane Mode settings"),
    "hotspot":                 lambda: _open_ms_setting("ms-settings:network-mobilehotspot", "Mobile Hotspot settings"),
    "battery_saver":           lambda: _open_ms_setting("ms-settings:batterysaver", "Battery Saver settings"),
    "sound_settings":          lambda: _open_ms_setting("ms-settings:sound", "Sound settings"),
    "display_settings":        lambda: _open_ms_setting("ms-settings:display", "Display settings"),
    "bluetooth_settings":      lambda: _open_ms_setting("ms-settings:bluetooth", "Bluetooth settings"),
    "wifi_settings":           lambda: _open_ms_setting("ms-settings:network-wifi", "Wi-Fi settings"),
    "action_center":           lambda: _pg().hotkey("win", "a") if _OS == "Windows" else None,
    "notification_center":     lambda: _pg().hotkey("win", "n") if _OS == "Windows" else None,
    "focus_search":            focus_search,
    "address_bar":             focus_search,
    "url_bar":                 focus_search,
    "refresh_page":            refresh_page,
    "reload_page":             refresh_page,
    "reload":                  refresh_page,
    "refresh":                 refresh_page,
    "close_tab":               close_tab,
    "new_tab":                 new_tab,
    "open_tab":                new_tab,
    "next_tab":                next_tab,
    "prev_tab":                prev_tab,
    "previous_tab":            prev_tab,
    "go_back":                 go_back,
    "back":                    go_back,
    "go_forward":              go_forward,
    "forward":                 go_forward,
    "zoom_in":                 zoom_in,
    "zoom_out":                zoom_out,
    "zoom_reset":              zoom_reset,
    "reset_zoom":              zoom_reset,
    "find_on_page":            find_on_page,
    "search_page":             find_on_page,
    "scroll_up":               scroll_up,
    "scroll_down":             scroll_down,
    "scroll_top":              scroll_top,
    "scroll_bottom":           scroll_bottom,
    "top_of_page":             scroll_top,
    "bottom_of_page":          scroll_bottom,
    "page_up":                 page_up,
    "page_down":               page_down,
    "copy":                    copy,
    "paste":                   paste,
    "cut":                     cut,
    "undo":                    undo,
    "redo":                    redo,
    "select_all":              select_all,
    "save":                    save_file,
    "save_file":               save_file,
    "enter":                   press_enter,
    "press_enter":             press_enter,
    "escape":                  press_escape,
    "press_escape":            press_escape,
    "cancel":                  press_escape,
    "play_pause":              media_play_pause,
    "playpause":               media_play_pause,
    "toggle_media":            media_play_pause,
    "next_track":              media_next,
    "next_song":               media_next,
    "skip":                    media_next,
    "previous_track":          media_prev,
    "previous_song":           media_prev,
    "back_track":              media_prev,
    "stop_music":              media_stop,
    "media_stop":              media_stop,
}

def _detect_action(description: str) -> dict:
    """
    Gemini ile kullanıcının ne yapmak istediğini anlar.
    Herhangi bir dilde çalışır.
    Döner: {"action": str, "value": optional}
    """
    from agent import _genai_compat as genai
    genai.configure(api_key=_get_api_key())
    model = genai.GenerativeModel("gemini-3.5-flash-lite")

    available = ", ".join(sorted(ACTION_MAP.keys())) + ", volume_set, brightness_set, app_volume, mute_app, type_text, write_on_screen, reload_n, press_key"

    prompt = f"""The user wants to control their computer. Detect their intent.

User said (in any language): "{description}"

Available actions: {available}

Return ONLY valid JSON:
{{"action": "action_name", "value": null_or_value, "app_name": null_or_app_name}}

Examples:
- "turn up the volume" → {{"action": "volume_up", "value": null, "app_name": null}}
- "set volume to 60" → {{"action": "volume_set", "value": 60, "app_name": null}}
- "sesi 80 yap" → {{"action": "volume_set", "value": 80, "app_name": null}}
- "mute spotify" → {{"action": "app_volume", "value": null, "app_name": "Spotify"}}
- "lower discord volume to 20" → {{"action": "app_volume", "value": 20, "app_name": "Discord"}}
- "discord'u sustur" → {{"action": "mute_app", "value": null, "app_name": "Discord"}}
- "mute the game" → {{"action": "mute_app", "value": null, "app_name": "game"}}
- "play the music" → {{"action": "play_pause", "value": null, "app_name": null}}
- "skip to next song" → {{"action": "next_track", "value": null, "app_name": null}}
- "pause the video" → {{"action": "play_pause", "value": null, "app_name": null}}

IMPORTANT:
- Always return one of the available actions listed above.
- If the user's intent is clear but uses different wording, map it to the closest action.
- Never invent new action names not in the available list.
- Return ONLY the JSON object, no explanation, no markdown."""

    try:
        response = model.generate_content(prompt)
        text = response.text.strip()
        text = __import__("re").sub(r"```(?:json)?", "", text).strip().rstrip("`").strip()
        return json.loads(text)
    except Exception as e:
        print(f"[Settings] ⚠️ Intent detection failed: {e}")
        return {"action": description.lower().replace(" ", "_"), "value": None}

def computer_settings(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """
    Bilgisayar ayarları ve UI kontrolleri.

    parameters:
        action      : İşlem adı (verilmezse description'dan Gemini ile tespit edilir)
        description : Kullanıcının doğal dil komutu (herhangi bir dilde)
        value       : İşleme özgü değer (ses seviyesi, yazılacak metin, tekrar sayısı vb.)
    """
    params      = parameters or {}
    raw_action  = params.get("action", "").strip()
    description = params.get("description", "").strip()
    value       = params.get("value", None)
    if value is None:
        for _vk in ("volume_level", "level", "percent", "volume", "brightness"):
            if params.get(_vk) is not None:
                value = params.get(_vk)
                break

    if raw_action.lower() in ("close_app", "quit_app", "exit_app", "kill_app"):
        target_early = str(params.get("app_name") or value or "").strip()
        if target_early and target_early.lower().replace(".exe", "").strip() in (
            "sonuai", "sonu", "sonu ai", "sonu ai agent", "python", "pythonw"
        ):
            return "Refused to close Sonu AI's own process."

    if not raw_action and description:
        detected   = _detect_action(description)
        raw_action = detected.get("action", "")
        if value is None:
            value = detected.get("value")
        if not params.get("app_name"):
            params["app_name"] = detected.get("app_name")

    action = raw_action.lower().strip().replace(" ", "_").replace("-", "_")

    if not action:
        return "No action could be determined, sir."

    print(f"[Settings] ⚙️ Action: {action}  Value: {value}")

    if action in {"screenshot", "take_screenshot", "capture_screen"} and not _screen_capture_enabled():
        return "Screen capture is disabled in Settings → Privacy."

    if action in ("volume_set", "set_volume", "volume"):
        if action == "volume" and value is None:
            volume_up()
            return "Volume increased."
        try:
            lvl = max(0, min(100, int(float(value if value is not None else 50))))
            volume_set(lvl)
            return f"Volume set to {lvl}%."
        except Exception as e:
            return f"Could not set volume: {e}"

    if action in ("brightness_set", "set_brightness", "brightness"):
        if action == "brightness" and value is None:
            return "Brightness up or down? Say 'brightness up' or 'brightness down', sir."
        try:
            brightness_set(int(value or 50))
            return f"Brightness set to {value}%."
        except Exception as e:
            return f"Could not set brightness: {e}"

    if action == "wifi_status":
        return wifi_status()

    if action in ("app_volume", "mute_app", "unmute_app", "set_app_volume"):
        app_name = str(params.get("app_name") or params.get("value") or value or "").strip()
        if not app_name:
            return "Which app's volume, sir?"
        if action == "mute_app":
            return app_volume(app_name, None)
        if action == "unmute_app":
            return app_volume(app_name, None, unmute=True)
        try:
            return app_volume(app_name, int(value) if value is not None else None)
        except Exception as e:
            return f"App volume failed: {e}"

    if action in ("silent_mode", "silent_on", "silent_mode_on", "sonu_silent", "voice_off"):
        if player is not None:
            if not getattr(player, "silent_mode", False) and hasattr(player, "_toggle_silent_mode"):
                if hasattr(player, "_safe_ui"):
                    player._safe_ui(player._toggle_silent_mode)
                else:
                    player._toggle_silent_mode()
            else:
                player.silent_mode = True
            return "Silent mode enabled — voice output muted."
        volume_mute()
        return "System audio muted."

    if action in ("silent_off", "silent_mode_off", "sonu_unmute", "voice_on"):
        if player is not None:
            if getattr(player, "silent_mode", False) and hasattr(player, "_toggle_silent_mode"):
                if hasattr(player, "_safe_ui"):
                    player._safe_ui(player._toggle_silent_mode)
                else:
                    player._toggle_silent_mode()
            else:
                player.silent_mode = False
            return "Silent mode disabled — voice output active."
        volume_unmute()
        return "System audio unmuted."

    if action in ("mic_mute", "mute_mic", "mic_off", "microphone_off"):
        return _set_mic_mute_win(True, player=player)

    if action in ("mic_unmute", "unmute_mic", "mic_on", "microphone_on"):
        return _set_mic_mute_win(False, player=player)

    if action in ("toggle_mic", "mic_toggle"):
        return _set_mic_mute_win(None, player=player)

    if action in ("camera_on", "open_camera", "start_camera"):
        try:
            from actions.vision_gesture import _service as _vs
            _vs.configure(player=player)
            if player is not None and hasattr(player, "open_vision_preview"):
                if hasattr(player, "_safe_ui"):
                    player._safe_ui(player.open_vision_preview)
                else:
                    player.open_vision_preview()
            return _vs.start("preview")
        except Exception as e:
            return f"Could not start camera: {e}"

    if action in ("camera_off", "close_camera", "stop_camera"):
        try:
            from actions.vision_gesture import _service as _vs
            _vs.stop()
            if player is not None and getattr(player, "_preview_window", None) is not None:
                def _close_prev():
                    try:
                        player.vision_preview_open = False
                        if player._preview_window:
                            player._preview_window.destroy()
                        player._preview_window = None
                    except Exception:
                        pass
                if hasattr(player, "_safe_ui"):
                    player._safe_ui(_close_prev)
                else:
                    _close_prev()
            if _OS == "Windows":
                run_hidden(["taskkill", "/IM", "WindowsCamera.exe", "/F"], capture_output=True, timeout=4)
            return "Camera turned off."
        except Exception as e:
            return f"Could not stop camera: {e}"

    if action in ("bluetooth_on", "bluetooth_off", "bluetooth", "toggle_bluetooth"):
        enable = True if action == "bluetooth_on" else (False if action == "bluetooth_off" else None)
        return _win_bluetooth_set(enable)

    if action in ("empty_recycle_bin", "clear_recycle_bin", "recycle_bin"):
        return empty_recycle_bin()

    if action in ("minimize", "minimize_window", "maximize", "maximize_window", "restore_window", "focus_window"):
        target_win = str(params.get("app_name") or value or "").strip()
        if target_win:
            low_w = target_win.lower()
            if low_w in ("sonu ai", "sonu ai agent", "sonu", "sonuai") and player is not None and getattr(player, "root", None) is not None:
                def _do_sonu_win():
                    try:
                        if "minimize" in action:
                            player.root.iconify()
                        else:
                            player.root.deiconify()
                            player.root.lift()
                    except Exception:
                        pass
                if hasattr(player, "_safe_ui"):
                    player._safe_ui(_do_sonu_win)
                else:
                    _do_sonu_win()
                return f"Done: {action} ({target_win})."
            try:
                import pygetwindow as gw
                wins = [w for w in gw.getWindowsWithTitle(target_win) if getattr(w, "title", "").strip()]
                wins.sort(key=lambda w: 0 if str(getattr(w, "title", "")).lower().startswith("sonu ai agent") else 1)
                if wins:
                    w0 = wins[0]
                    if "minimize" in action:
                        w0.minimize()
                    elif "maximize" in action:
                        w0.maximize()
                    else:
                        if getattr(w0, "isMinimized", False):
                            w0.restore()
                        w0.activate()
                    return f"Done: {action} ({w0.title})."
            except Exception:
                pass

    if action in ("wifi_on", "wifi_off"):
        return _win_wifi_set(action == "wifi_on") if _OS == "Windows" else toggle_wifi() or f"{action} toggled."

    if action in ("type_text", "write_on_screen", "type", "write"):
        text = str(value or params.get("text", ""))
        if not text:
            return "No text provided to type, sir."
        enter_after = bool(params.get("press_enter", False))
        type_text(text, press_enter_after=enter_after)
        return f"Typed: {text[:60]}"

    if action == "press_key":
        key = str(value or params.get("key", ""))
        if not key:
            return "No key specified, sir."
        press_key(key)
        return f"Pressed: {key}"

    if action in ("reload_n", "refresh_n", "reload_page_n"):
        try:
            n = int(value or 1)
            reload_page_n(n)
            return f"Reloaded page {n} time{'s' if n > 1 else ''}."
        except Exception as e:
            return f"Could not reload: {e}"

    if action in ("scroll_up", "scroll_down"):
        try:
            amount = int(value or 500)
            scroll_up(amount) if action == "scroll_up" else scroll_down(amount)
            return f"Scrolled {'up' if action == 'scroll_up' else 'down'}."
        except Exception as e:
            return f"Scroll failed: {e}"

    if action in ("close_app", "quit_app", "exit_app", "kill_app"):
        target_app = str(params.get("app_name") or value or "").strip()
        if target_app:
            low_app = target_app.lower().replace(".exe", "").strip()
            if low_app in ("sonuai", "sonu", "sonu ai", "sonu ai agent", "python", "pythonw"):
                return "Refused to close Sonu AI's own process."
            # 0) Sonu Projects Studio Window (close ONLY the Projects Toplevel modal, never SonuAI.exe!)
            if any(pk in low_app for pk in ("projects studio", "project studio", "sonu projects", "sonuai projects")) or low_app == "projects":
                if player is not None and hasattr(player, "close_projects_window"):
                    try:
                        closed = player.close_projects_window()
                        return "Closed Projects Studio window, sir." if closed else "Projects Studio window is already closed, sir."
                    except Exception as _pe:
                        return f"Could not close Projects window: {_pe}"
                return "Closed Projects Studio window, sir."
            # 1) Sonu Dedicated YouTube Player vs OS Video/Media Players (`00-38-42.log` Honest Close Fix!)
            if low_app in ("sonu player", "sonu players", "youtube player", "youtube"):
                try:
                    from actions import youtube_video as _ytv
                    _ytv._stop_player()
                    return "Closed Sonu Player."
                except Exception as _ye:
                    return f"Could not close Sonu Player: {_ye}"

            if low_app in ("video player", "media player", "music player", "player", "movies", "movies & tv", "films & tv", "vlc"):
                vid_closed = 0
                try:
                    from actions import youtube_video as _ytv
                    had_yt = bool((_ytv._PLAYER_STATE or {}).get("video_id"))
                    _ytv._stop_player()
                    if had_yt:
                        vid_closed += 1
                except Exception:
                    pass
                # Also close real Windows 11/10 Media Player, Movies & TV, WMP, VLC, MPV windows!
                _media_exes = {
                    "microsoft.media.player.exe", "video.ui.exe", "wmplayer.exe",
                    "vlc.exe", "mpv.exe", "mpc-hc64.exe", "mpc-hc.exe", "potplayermini64.exe",
                }
                _media_titles = ("media player", "movies & tv", "films & tv", "vlc media player", ".mp4", "cinema_master")
                try:
                    import pygetwindow as _gw_v
                    for w_v in _gw_v.getAllWindows():
                        wt_v = (getattr(w_v, "title", "") or "").strip().lower()
                        if wt_v and "sonu ai" not in wt_v and any(mt in wt_v for mt in _media_titles):
                            try:
                                w_v.close()
                                vid_closed += 1
                            except Exception:
                                pass
                except Exception:
                    pass
                try:
                    import psutil as _ps_v
                    for pr_v in _ps_v.process_iter(["pid", "name"]):
                        pn_v = (pr_v.info.get("name") or "").lower()
                        if pn_v in _media_exes:
                            try:
                                pr_v.terminate()
                                vid_closed += 1
                            except Exception:
                                pass
                except Exception:
                    pass
                if vid_closed > 0:
                    return f"Closed Video Player ({vid_closed} active player window/process(es))."
                return "No active Video Player or Media Player window is currently open."

            # 1.5) PERSONAL BROWSER SHIELD (`00-38-42.log` 43-Chrome-Window Kill Prevention!):
            # NEVER mass-kill all `chrome.exe` / `msedge.exe` / `brave.exe` / `firefox.exe` processes
            # unless the user explicitly passed `close_all=True` ("close all chrome windows")!
            _browser_names = {
                "chrome", "google chrome", "chrome.exe",
                "edge", "microsoft edge", "msedge", "msedge.exe",
                "brave", "brave browser", "brave.exe",
                "firefox", "mozilla firefox", "firefox.exe",
                "opera", "opera.exe", "vivaldi", "browser", "web browser", "about:blank",
            }
            wants_close_all_browsers = bool(parameters.get("close_all", False)) or any(
                kw in low_app for kw in ("all chrome", "all browser", "all windows", "every chrome", "সব ক্রোম", "সব ব্রাউজার")
            )
            if (low_app in _browser_names or "about:blank" in low_app) and not wants_close_all_browsers:
                # Step A: Close Sonu's Playwright automation browser if open
                try:
                    from actions.browser_control import close_sonu_automation_browser_only
                    if close_sonu_automation_browser_only():
                        return f"Closed Sonu automation {target_app} window (kept all your personal browser tabs open and safe)."
                except Exception:
                    pass
                # Step B: Close any stray `about:blank` window first
                blank_closed = 0
                try:
                    import pygetwindow as _gw_b
                    for wb in _gw_b.getAllWindows():
                        wt_b = (getattr(wb, "title", "") or "").strip().lower()
                        if "about:blank" in wt_b:
                            try:
                                wb.close()
                                blank_closed += 1
                            except Exception:
                                pass
                except Exception:
                    pass
                if blank_closed > 0:
                    return f"Closed {blank_closed} blank browser window(s) while keeping your personal browser tabs open."
                # Step C: Close ONLY the single active/topmost matching browser window via graceful WM_CLOSE (NEVER kill all processes!)
                if _OS == "Windows":
                    try:
                        import pygetwindow as _gw_one
                        for w_one in _gw_one.getAllWindows():
                            wt_one = (getattr(w_one, "title", "") or "").strip().lower()
                            if not wt_one or "sonu ai" in wt_one:
                                continue
                            if any(b_tok in wt_one for b_tok in ("chrome", "edge", "brave", "firefox", "opera")):
                                w_one.close()
                                return f"Closed the active {target_app} window safely (other open browser windows were preserved)."
                    except Exception:
                        pass
                return f"No automation or target {target_app} window was closed (your personal browser sessions are protected; pass close_all=True to close all browser windows)."
            # 2) Dedicated Sonu Connected Apps (close ONLY that app's isolated window/tab, NEVER personal Chrome!)
            try:
                import connected_apps as _ca
                if hasattr(_ca, "resolve_dedicated_app_id"):
                    _ded_id = _ca.resolve_dedicated_app_id(low_app)
                    if _ded_id:
                        ok_c, msg_c = _ca.close_dedicated_app(_ded_id)
                        if ok_c:
                            return msg_c
            except Exception:
                pass
            # 2.5) Safe File Explorer window closer (closes open `CabinetWClass` folder windows WITHOUT killing Windows shell `explorer.exe`!)
            if low_app in ("file explorer", "windows explorer", "explorer", "folder", "folders"):
                fe_closed = 0
                if _OS == "Windows":
                    try:
                        import ctypes as _ct
                        u32 = _ct.windll.user32
                        WM_CLOSE = 0x0010
                        hwnd = u32.FindWindowExW(0, 0, "CabinetWClass", None)
                        while hwnd:
                            nxt = u32.FindWindowExW(0, hwnd, "CabinetWClass", None)
                            u32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                            fe_closed += 1
                            hwnd = nxt
                    except Exception:
                        pass
                    if fe_closed == 0:
                        try:
                            r_sh = run_hidden(
                                [
                                    "powershell", "-NoProfile", "-Command",
                                    "$w=(New-Object -ComObject Shell.Application).Windows(); $n=$w.Count; $w | ForEach-Object { try { $_.Quit() } catch {} }; Write-Output $n",
                                ],
                                capture_output=True, text=True, timeout=5,
                            )
                            fe_closed = int((r_sh.stdout or "0").strip() or "0")
                        except Exception:
                            pass
                if fe_closed > 0:
                    return f"Closed {fe_closed} File Explorer window(s)."
                return "No open File Explorer windows found."

            # 3) Normalize Windows 11 UWP & vendor-prefixed app names ('Microsoft Photos' -> 'photos.exe', etc.)
            _uwp_map = {
                "task manager": ("taskmgr.exe",),
                "windows task manager": ("taskmgr.exe",),
                "calculator": ("calculatorapp.exe", "calc.exe"),
                "windows calculator": ("calculatorapp.exe", "calc.exe"),
                "settings": ("systemsettings.exe",),
                "windows settings": ("systemsettings.exe",),
                "store": ("winstore.app.exe",),
                "microsoft store": ("winstore.app.exe",),
                "paint": ("mspaint.exe", "paintstudio.view.exe"),
                "microsoft paint": ("mspaint.exe", "paintstudio.view.exe"),
                "snipping tool": ("snippingtool.exe", "screenclippinghost.exe"),
                "notepad": ("notepad.exe",),
                "edge": ("msedge.exe",),
                "microsoft edge": ("msedge.exe",),
                "word": ("winword.exe",),
                "microsoft word": ("winword.exe",),
                "excel": ("excel.exe",),
                "microsoft excel": ("excel.exe",),
                "powerpoint": ("powerpnt.exe",),
                "microsoft powerpoint": ("powerpnt.exe",),
                "media player": ("microsoft.media.player.exe", "wmplayer.exe", "video.ui.exe"),
                "photos": ("photosapp.exe", "photos.exe", "microsoft.photos.exe", "photosservice.exe"),
                "microsoft photos": ("photosapp.exe", "photos.exe", "microsoft.photos.exe", "photosservice.exe"),
                "windows photos": ("photosapp.exe", "photos.exe", "microsoft.photos.exe", "photosservice.exe"),
                "photo viewer": ("photosapp.exe", "photos.exe", "microsoft.photos.exe", "dllhost.exe"),
                "image viewer": ("photosapp.exe", "photos.exe", "microsoft.photos.exe"),
                "clock": ("time.exe",),
                "camera": ("windowscamera.exe",),
            }
            import re as _re
            stripped_vendor = _re.sub(r"^(?:microsoft|windows)\s+", "", low_app).strip()
            match_tokens = {low_app}
            if stripped_vendor:
                match_tokens.add(stripped_vendor)
            for k_uwp in (low_app, stripped_vendor):
                for alias_exe in _uwp_map.get(k_uwp, ()):
                    match_tokens.add(alias_exe)
                    match_tokens.add(alias_exe.removesuffix(".exe"))

            closed_count = 0
            # Win32 class-based close for elevated Task Manager (`TaskManagerWindow`)
            if _OS == "Windows" and "taskmgr" in match_tokens:
                try:
                    import ctypes as _ct_tm
                    tm_hwnd = _ct_tm.windll.user32.FindWindowW("TaskManagerWindow", None)
                    if tm_hwnd:
                        _ct_tm.windll.user32.PostMessageW(tm_hwnd, 0x0010, 0, 0)
                        closed_count += 1
                    r_tk = run_hidden(["taskkill", "/IM", "Taskmgr.exe", "/F"], capture_output=True, text=True, timeout=4)
                    if r_tk.returncode == 0:
                        closed_count += 1
                except Exception:
                    pass
            # Try closing matching top-level UWP/Win32 windows gracefully first (handles ApplicationFrameHost UWP apps!)
            try:
                import pygetwindow as _gw
                for win_obj in _gw.getAllWindows():
                    wtitle = (getattr(win_obj, "title", "") or "").strip().lower()
                    if not wtitle or "sonu ai" in wtitle:
                        continue
                    if any(tok and len(tok) >= 3 and tok in wtitle for tok in (low_app, stripped_vendor)):
                        try:
                            win_obj.close()
                            closed_count += 1
                        except Exception:
                            pass
            except Exception:
                pass

            try:
                import psutil
                my_pid = os.getpid()
                for proc in psutil.process_iter(["pid", "name", "cmdline"]):
                    try:
                        pname = (proc.info.get("name") or "").lower()
                        pname_stem = pname.removesuffix(".exe")
                        if proc.info.get("pid") == my_pid or not pname:
                            continue
                        # Never kill Sonu's isolated connected-apps worker or YouTube player when closing user Chrome
                        cmdline_s = " ".join(proc.info.get("cmdline") or []).lower()
                        if "sonu_connected_apps" in cmdline_s or "yt_browser_profile" in cmdline_s:
                            continue
                        if any(tok and (tok == pname or tok == pname_stem or (len(tok) >= 4 and tok in pname)) for tok in match_tokens):
                            proc.terminate()
                            closed_count += 1
                    except Exception:
                        continue
            except Exception:
                if _OS == "Windows":
                    for tok in match_tokens:
                        exe_nm = tok if tok.endswith(".exe") else f"{tok}.exe"
                        res = run_hidden(["taskkill", "/IM", exe_nm, "/F"],
                                         capture_output=True, text=True, timeout=5)
                        if res.returncode == 0:
                            closed_count += 1
            if closed_count > 0:
                return f"Closed {target_app} ({closed_count} window/process(es))."
            return f"{target_app} is not currently running."

    if action in ("get_open_tabs", "list_tabs", "open_tabs", "browser_tabs"):
        from core.automation.browser_tab_manager import format_open_tabs_report
        return format_open_tabs_report(browser_hint=str(parameters.get("value") or ""))

    if action in ("list_windows", "get_open_windows", "open_windows"):
        from core.automation.browser_tab_manager import list_visible_windows
        wins = list_visible_windows(include_sonu=False)
        if not wins:
            return "No external application windows currently visible."
        return "Open Windows:\n" + "\n".join(
            f"- {w['title']} ({w['exe']})" + (" [FOREGROUND]" if w.get("is_foreground") else "")
            for w in wins[:20]
        )

    if action in ("switch_tab", "focus_tab"):
        from core.automation.browser_tab_manager import switch_to_browser_tab
        return switch_to_browser_tab(query=str(parameters.get("value") or parameters.get("description") or ""))

    if action in ("hotkey", "shortcut", "key_combo"):
        combo = str(
            parameters.get("keys")
            or parameters.get("hotkey")
            or parameters.get("shortcut")
            or parameters.get("value")
            or parameters.get("description")
            or ""
        ).strip()
        if not combo:
            return "Please specify keyboard shortcut keys (e.g. 'ctrl+c' or 'alt+tab')."
        pg = _pg()
        if pg is None:
            return "pyautogui is not installed."
        key_parts = [k.strip().lower() for k in combo.replace("-", "+").split("+") if k.strip()]
        pg.hotkey(*key_parts)
        return f"Pressed shortcut: {'+'.join(key_parts)}."

    func = ACTION_MAP.get(action)
    if not func:
        return f"Unknown action: '{raw_action}', sir."

    if action not in _NO_PG_REQUIRED_ACTIONS and _pg() is None:
        return "pyautogui is not installed. Run: pip install pyautogui"

    try:
        res = func()
        if isinstance(res, str) and res.strip():
            return res
        return f"Done: {action}."
    except Exception as e:
        return f"Action failed ({action}): {e}"