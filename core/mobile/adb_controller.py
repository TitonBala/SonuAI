"""Lightweight PC-side wireless and USB ADB controller for the SonuAI companion.

Zero APK Accessibility / Zero Play Protect EFP Flags / Zero Bundle Bloat:
- Uses system `adb` if installed, or provisions official `adb.exe` + WinUSB DLLs on-demand
  into `%LOCALAPPDATA%\\SonuAI\\adb\\` only when the user pairs Wireless Debugging.
- Executes OS-level Android `input swipe` (scroll/TikTok/Reels/Chrome), `input tap`,
  `input keyevent` (volume/back/home/recents), `monkey`/`am start` (100% BAL-exempt app launch
  on Realme/Xiaomi/Samsung/Vivo Android 11-15), and `uiautomator dump` screen reading!
"""
from __future__ import annotations
from core.storage.paths import get_config_path, get_state_dir
from core.version import __version__ as APP_VERSION
from core.mobile.payment_app_policy import PAYMENT_APP_BLOCK_MESSAGE, is_mobile_payment_app

import io
import json
import os
import platform
import re
import shutil
import subprocess
import threading
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Optional

try:
    from core.paths import get_base_dir
except Exception:
    def get_base_dir() -> Path:
        return Path(__file__).resolve().parents[2]

_GOOGLE_PLATFORM_TOOLS_WIN_URL = (
    "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
)
_ADB_KEEP_FILES = {"adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"}


def _adb_cache_dir() -> Path:
    d = get_state_dir("adb")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cfg_path() -> Path:
    p = get_config_path('adb_wireless.json')
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


class SonuAdbController:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._adb_bin: Optional[str] = None
        self._last_target: str = ""
        self._load_state()

    def _load_state(self) -> None:
        try:
            p = _cfg_path()
            if p.is_file():
                data = json.loads(p.read_text(encoding="utf-8"))
                self._last_target = str(data.get("last_target") or "").strip()
        except Exception:
            self._last_target = ""

    def _save_state(self) -> None:
        try:
            _cfg_path().write_text(
                json.dumps({"last_target": self._last_target}, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def find_adb(self, auto_download: bool = False) -> Optional[str]:
        with self._lock:
            if self._adb_bin and Path(self._adb_bin).exists():
                return self._adb_bin

            exe_name = "adb.exe" if platform.system() == "Windows" else "adb"
            cached = _adb_cache_dir() / exe_name
            if cached.is_file():
                self._adb_bin = str(cached)
                return self._adb_bin

            bundled = get_base_dir() / "tools" / "adb" / exe_name
            if bundled.is_file():
                self._adb_bin = str(bundled)
                return self._adb_bin

            sys_adb = shutil.which("adb")
            if sys_adb:
                self._adb_bin = sys_adb
                return self._adb_bin

            if auto_download and platform.system() == "Windows":
                return self._download_minimal_win_adb()
            return None

    def _download_minimal_win_adb(self) -> Optional[str]:
        """On-demand lightweight fetch of official `adb.exe` + 2 DLLs (keeps installer 0 MB heavier!)."""
        try:
            dest_dir = _adb_cache_dir()
            req = urllib.request.Request(
                _GOOGLE_PLATFORM_TOOLS_WIN_URL,
                headers={"User-Agent": f"SonuAI/{APP_VERSION}"},
            )
            with urllib.request.urlopen(req, timeout=28) as resp:
                raw_zip = resp.read()
            with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
                for member in zf.infolist():
                    base_nm = Path(member.filename).name
                    if base_nm in _ADB_KEEP_FILES:
                        (dest_dir / base_nm).write_bytes(zf.read(member))
            adb_exe = dest_dir / "adb.exe"
            if adb_exe.is_file():
                self._adb_bin = str(adb_exe)
                return self._adb_bin
        except Exception:
            pass
        return None

    def _run_adb(self, args: list[str], timeout: float = 7.0, auto_download: bool = False) -> tuple[bool, str]:
        adb = self.find_adb(auto_download=auto_download)
        if not adb:
            return False, "ADB binary not yet provisioned"
        cmd = [adb] + args
        kwargs: dict[str, Any] = {
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": timeout,
        }
        if platform.system() == "Windows":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            proc = subprocess.run(cmd, **kwargs)
            out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            return proc.returncode == 0, out
        except Exception as exc:
            return False, str(exc)

    def list_connected_serials(self) -> list[str]:
        ok, out = self._run_adb(["devices"], timeout=4.0, auto_download=False)
        if not ok:
            return []
        serials: list[str] = []
        for line in out.splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "device":
                serials.append(parts[0])
        return serials

    def ensure_connected(self, phone_ip: str = "") -> Optional[str]:
        serials = self.list_connected_serials()
        if serials:
            if phone_ip:
                for s in serials:
                    if s.startswith(phone_ip + ":"):
                        return s
            return serials[0]
        target = self._last_target
        if phone_ip and (not target or not target.startswith(phone_ip + ":")):
            if ":" in target:
                port_part = target.rsplit(":", 1)[1]
                target = f"{phone_ip}:{port_part}"
        if target:
            ok, out = self._run_adb(["connect", target], timeout=4.0, auto_download=False)
            if ok and ("connected to" in out.lower() or "already connected" in out.lower()):
                s2 = self.list_connected_serials()
                if s2:
                    return s2[0]
        return None

    def get_status(self, phone_ip: str = "") -> dict[str, Any]:
        serial = self.ensure_connected(phone_ip=phone_ip)
        return {
            "adb_ready": bool(serial),
            "serial": serial or "",
            "last_target": self._last_target,
            "binary_found": bool(self.find_adb(auto_download=False)),
        }

    def pair_and_connect_wireless(
        self,
        phone_ip: str,
        pair_port: int,
        pair_code: str,
        connect_port: int = 0,
    ) -> dict[str, Any]:
        ip = (phone_ip or "").strip()
        code = re.sub(r"\D+", "", str(pair_code or ""))
        if not ip:
            return {"ok": False, "error": "Missing phone Wi-Fi IP address."}
        adb = self.find_adb(auto_download=True)
        if not adb:
            return {"ok": False, "error": "Could not download/find ADB helper on PC. Check internet connection."}

        pair_msg = ""
        if pair_port > 0 and code:
            ok_p, out_p = self._run_adb(["pair", f"{ip}:{pair_port}", code], timeout=12.0, auto_download=True)
            pair_msg = out_p
            if not ok_p and "successfully paired" not in out_p.lower():
                return {"ok": False, "error": f"Wireless pairing failed: {out_p or 'Invalid port or 6-digit code'}"}

        # Connect using explicit connect_port or mDNS `adb devices` auto-discovery
        if connect_port > 0:
            target = f"{ip}:{connect_port}"
            ok_c, out_c = self._run_adb(["connect", target], timeout=8.0, auto_download=True)
            if ok_c and ("connected to" in out_c.lower() or "already connected" in out_c.lower()):
                self._last_target = target
                self._save_state()
                return {"ok": True, "serial": target, "detail": f"Connected Wireless ADB ({target})"}

        # Check if Android 11-15 mDNS TLS auto-connected after `adb pair`
        serials = self.list_connected_serials()
        if serials:
            self._last_target = serials[0]
            self._save_state()
            return {"ok": True, "serial": serials[0], "detail": f"Paired & connected ({serials[0]})"}

        return {
            "ok": bool("successfully paired" in pair_msg.lower()),
            "serial": "",
            "detail": (
                "Paired! Now enter the main Wireless Debugging IP Port (shown at top of Wireless Debugging screen) to finish connecting."
                if "successfully paired" in pair_msg.lower()
                else (pair_msg or "Enter valid Wireless Debugging port & code.")
            ),
        }

    def _shell(self, shell_cmd: str, phone_ip: str = "", timeout: float = 6.0) -> tuple[bool, str]:
        command = (shell_cmd or "").lstrip().lower()
        guarded_prefixes = (
            "input ", "monkey ", "am start", "uiautomator dump", "cat /sdcard/sonu_ui.xml"
        )
        if command.startswith(guarded_prefixes):
            target_package = ""
            if command.startswith("monkey "):
                match = re.search(r"(?:^|\s)-p\s+['\"]?([a-z_][\w]*(?:\.[a-z_][\w]*)*)", command)
                if match:
                    target_package = match.group(1)
            elif command.startswith("am start"):
                match = re.search(r"(?:^|\s)(?:-n|--component)\s+([a-z_][\w]*(?:\.[a-z_][\w]*)*)/", command)
                if match:
                    target_package = match.group(1)
                else:
                    match = re.search(r"(?:^|\s)-p\s+['\"]?([a-z_][\w]*(?:\.[a-z_][\w]*)*)", command)
                    if match:
                        target_package = match.group(1)
            safe, reason = self._payment_safety_check(
                target_package=target_package,
                phone_ip=phone_ip,
            )
            if not safe:
                return False, reason
        serial = self.ensure_connected(phone_ip=phone_ip)
        if not serial:
            return False, "Wireless ADB not connected"
        return self._run_adb(["-s", serial, "shell", shell_cmd], timeout=timeout)

    def get_foreground_package(self, phone_ip: str = "") -> Optional[str]:
        """Read the current Android foreground package through the paired ADB shell.

        Return ``None`` when the device or OS output cannot be verified; callers
        must fail closed rather than send an unguarded screen-control command.
        """
        patterns = (
            re.compile(
                r"(?:topResumedActivity|mResumedActivity|ResumedActivity)\s*[:=]\s*.*?"
                r"\b(?:u\d+\s+)?([A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)+)/",
                re.IGNORECASE,
            ),
            re.compile(
                r"mCurrentFocus=.*?\b(?:u\d+\s+)?([A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)+)/",
                re.IGNORECASE,
            ),
        )
        for shell_cmd in ("dumpsys activity activities", "dumpsys window windows"):
            ok, output = self._shell(shell_cmd, phone_ip=phone_ip, timeout=7.0)
            if not ok:
                continue
            for pattern in patterns:
                match = pattern.search(output or "")
                if match:
                    return match.group(1).casefold()
        return None

    def _payment_safety_check(
        self,
        *,
        target_package: str = "",
        target_name: str = "",
        phone_ip: str = "",
    ) -> tuple[bool, str]:
        if is_mobile_payment_app(target_package, target_name):
            return False, PAYMENT_APP_BLOCK_MESSAGE
        foreground = self.get_foreground_package(phone_ip=phone_ip)
        if not foreground:
            return False, (
                "Blocked because SonuAI could not verify the phone's foreground app for payment-app safety. "
                "Reconnect Wireless ADB and retry."
            )
        if is_mobile_payment_app(package=foreground, name=foreground):
            return False, PAYMENT_APP_BLOCK_MESSAGE
        return True, ""

    def scroll(self, direction: str = "down", phone_ip: str = "") -> tuple[bool, str]:
        d = (direction or "down").strip().lower()
        # Natural finger swipe coordinates on 1080x2400 modern Android screens (Realme/Samsung/Xiaomi)
        if d == "down":
            cmd = "input swipe 540 1680 540 420 260"
        elif d == "up":
            cmd = "input swipe 540 480 540 1720 260"
        elif d == "left":
            cmd = "input swipe 900 1100 180 1100 240"
        elif d == "right":
            cmd = "input swipe 180 1100 900 1100 240"
        else:
            cmd = "input swipe 540 1680 540 420 260"
        ok, err = self._shell(cmd, phone_ip=phone_ip)
        return ok, (f"Scrolled {d} on phone screen" if ok else err)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 280, phone_ip: str = "") -> tuple[bool, str]:
        ok, err = self._shell(f"input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {max(80, int(duration_ms))}", phone_ip=phone_ip)
        return ok, ("Swiped phone screen" if ok else err)

    def tap(self, x: int, y: int, phone_ip: str = "") -> tuple[bool, str]:
        ok, err = self._shell(f"input tap {int(x)} {int(y)}", phone_ip=phone_ip)
        return ok, (f"Tapped phone screen at ({int(x)}, {int(y)})" if ok else err)

    def long_press(self, x: int, y: int, duration_ms: int = 650, phone_ip: str = "") -> tuple[bool, str]:
        px, py = int(x), int(y)
        ok, err = self._shell(f"input swipe {px} {py} {px} {py} {max(300, int(duration_ms))}", phone_ip=phone_ip)
        return ok, (f"Long-pressed ({px}, {py}) on phone" if ok else err)

    def keyevent(self, keycode: int, label: str = "key", phone_ip: str = "") -> tuple[bool, str]:
        ok, err = self._shell(f"input keyevent {int(keycode)}", phone_ip=phone_ip)
        return ok, (f"Sent {label} to phone" if ok else err)

    def type_text(self, text: str, submit: bool = False, phone_ip: str = "") -> tuple[bool, str]:
        escaped = str(text or "").replace(" ", "%s").replace("'", "").replace('"', "")
        ok, err = self._shell(f"input text '{escaped}'", phone_ip=phone_ip)
        if ok and submit:
            self._shell("input keyevent 66", phone_ip=phone_ip)
        return ok, (f"Typed '{text}' on phone" if ok else err)

    def open_package(self, candidates: list[str], phone_ip: str = "") -> tuple[bool, str]:
        valid_candidates = []
        for pkg in candidates:
            p = (pkg or "").strip()
            if not p or "." not in p or p.startswith("android."):
                continue
            if is_mobile_payment_app(package=p, name=p):
                continue
            valid_candidates.append(p)
        if candidates and not valid_candidates:
            return False, PAYMENT_APP_BLOCK_MESSAGE
        for p in valid_candidates:
            ok, out = self._shell(f"monkey -p {p} -c android.intent.category.LAUNCHER 1", phone_ip=phone_ip)
            if not ok and "payment" in out.lower():
                return False, out
            if ok and "no activities found" not in out.lower() and "aborted" not in out.lower():
                return True, f"Opened {p} on phone"
        return False, "Package not launched via ADB"

    def dump_ui_elements(self, phone_ip: str = "") -> list[dict[str, Any]]:
        ok, _ = self._shell("uiautomator dump /sdcard/sonu_ui.xml", phone_ip=phone_ip, timeout=6.5)
        if not ok:
            return []
        ok2, xml_txt = self._shell("cat /sdcard/sonu_ui.xml", phone_ip=phone_ip, timeout=5.0)
        if not ok2 or "<hierarchy" not in xml_txt:
            return []
        idx = xml_txt.find("<hierarchy")
        xml_clean = xml_txt[idx:]
        items: list[dict[str, Any]] = []
        try:
            root = ET.fromstring(xml_clean)
            for node in root.iter("node"):
                txt = (node.attrib.get("text") or "").strip()
                desc = (node.attrib.get("content-desc") or "").strip()
                lbl = txt or desc
                bounds = node.attrib.get("bounds") or ""
                m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
                if lbl and m:
                    x1, y1, x2, y2 = map(int, m.groups())
                    items.append({
                        "label": lbl,
                        "cx": (x1 + x2) // 2,
                        "cy": (y1 + y2) // 2,
                    })
        except Exception:
            pass
        return items

    def read_screen_summary(self, phone_ip: str = "") -> str:
        els = self.dump_ui_elements(phone_ip=phone_ip)
        if not els:
            return ""
        lines = [f"- {e['label']} @ ({e['cx']}, {e['cy']})" for e in els[:45]]
        return "\n".join(lines)

    def click_by_text(self, target_text: str, phone_ip: str = "") -> tuple[bool, str]:
        needle = (target_text or "").strip().lower()
        if not needle:
            return False, "Empty text"
        els = self.dump_ui_elements(phone_ip=phone_ip)
        for e in els:
            if needle == e["label"].lower() or needle in e["label"].lower():
                return self.tap(e["cx"], e["cy"], phone_ip=phone_ip)
        return False, f"Could not find '{target_text}' on phone screen"


_ADB_SINGLETON: Optional[SonuAdbController] = None
_ADB_LOCK = threading.Lock()


def get_adb_controller() -> SonuAdbController:
    global _ADB_SINGLETON
    with _ADB_LOCK:
        if _ADB_SINGLETON is None:
            _ADB_SINGLETON = SonuAdbController()
        return _ADB_SINGLETON
