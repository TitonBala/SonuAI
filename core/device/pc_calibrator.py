"""Consent-gated SONU AI PC inventory and calibration engine.

It runs on first launch or refresh only when the user enables the independent
PC-inventory privacy control. It records app names, selected file/workspace
metadata, and basic system/display details; it never reads file contents.

The indexed inventory can help resolve local apps/files and may be included
in assistant context while the same opt-in remains enabled.
"""
from __future__ import annotations

from core.storage.paths import get_memory_dir

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

CALIBRATION_SCHEMA_VERSION = 1
_CALIBRATION_LOCK = threading.RLock()
_MEM_CACHE: Optional[dict[str, Any]] = None
_CALIBRATION_IN_PROGRESS = False
_CALIBRATION_CANCEL = threading.Event()


def _pc_inventory_enabled() -> bool:
    try:
        from core.privacy import is_enabled
        return is_enabled("pc_inventory")
    except Exception:
        return False


def _memory_capture_enabled() -> bool:
    try:
        from core.privacy import is_enabled
        return is_enabled("memory")
    except Exception:
        return False


def _is_remote_path(p) -> bool:
    """True for UNC/network-share paths (v3.2.8).

    A single ``os.path.isfile``/``iterdir`` against a dead or slow
    network share can block for 30s+; calibration probes skip remote
    paths entirely so one bad InstallLocation cannot stall the scan.
    """
    return str(p or "").startswith("\\\\")


def cancel_pc_calibration() -> None:
    """Request cancellation of an in-progress inventory scan after consent revocation."""
    _CALIBRATION_CANCEL.set()


def _consent_required_snapshot() -> dict[str, Any]:
    return {
        "consent_required": True,
        "apps_count": 0,
        "files_count": 0,
        "workspaces_count": 0,
    }


_SKIP_APP_WORDS = (
    "uninstall",
    "unins000",
    "remove",
    "updater",
    "update helper",
    "crash reporter",
    "crashhandler",
    "vc_redist",
    "redistributable",
    " setup",
    "installer",
    "readme",
    "manual",
    "documentation",
    "help ",
    "website",
    "license",
)

_SKIP_DIR_NAMES = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "env",
    ".idea",
    ".vscode",
    ".gradle",
    ".cache",
    ".npm",
    ".cargo",
    ".rustup",
    "appdata",
    "$recycle.bin",
    "system volume information",
    "sonu_mobile_drops",
}

_IMPORTANT_FILE_EXTS: dict[str, set[str]] = {
    "document": {".pdf", ".docx", ".doc", ".txt", ".rtf", ".odt", ".md"},
    "spreadsheet": {".xlsx", ".xls", ".csv", ".ods"},
    "presentation": {".pptx", ".ppt", ".odp", ".key"},
    "code": {".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".java", ".cpp", ".c", ".cs", ".go", ".rs", ".sql", ".ipynb", ".json"},
    "design": {".psd", ".ai", ".fig", ".blend", ".svg", ".cdr", ".prproj", ".aep"},
    "media": {".mp4", ".mkv", ".mov", ".mp3", ".wav", ".png", ".jpg", ".jpeg", ".webp"},
    "archive": {".zip", ".rar", ".7z"},
}

_ALL_IMPORTANT_EXTS: set[str] = set().union(*_IMPORTANT_FILE_EXTS.values())


def _default_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parents[2]


def _calibration_paths(base_dir: Optional[Path] = None) -> tuple[Path, Path]:
    default_dir = _default_base_dir()
    if base_dir is None or Path(base_dir).resolve(strict=False) == default_dir.resolve(strict=False):
        local_json = get_memory_dir() / "pc_calibration.json"
        try:
            from memory.lifelong_engine import resolve_c_drive_hidden_vault
            vault_dir = resolve_c_drive_hidden_vault()
        except Exception:
            vault_dir = Path.home() / ".Sonu_AI"
    else:
        # An explicit root is an isolated data boundary (not merely a local-file
        # override): tests and portable callers must never read or write the real vault.
        isolated_root = Path(base_dir)
        local_json = isolated_root / "memory" / "pc_calibration.json"
        vault_dir = isolated_root / ".Sonu_AI"
    return local_json, vault_dir / "pc_calibration.json"


def _clean_key(text: str) -> str:
    return re.sub(r"[^a-z0-9\u0980-\u09ff\u0900-\u097f]+", " ", (text or "").lower()).strip()


def _compact_token(text: str) -> str:
    return re.sub(r"[^a-z0-9\u0980-\u09ff\u0900-\u097f]+", "", (text or "").lower())


def _is_noise_app_name(name: str, target_path: str = "") -> bool:
    low = (name or "").strip().lower()
    if len(low) < 2:
        return True
    for bad in _SKIP_APP_WORDS:
        if bad in low:
            return True
    tlow = (target_path or "").strip().lower()
    if any(x in tlow for x in ("unins000", "uninstall", "crashhandler", "vc_redist")):
        return True
    return False


def _file_category(ext: str) -> str:
    el = (ext or "").lower()
    for cat, exts in _IMPORTANT_FILE_EXTS.items():
        if el in exts:
            return cat
    return "other"


def _detect_screen_geometry() -> dict[str, Any]:
    width, height = 0, 0
    if sys.platform == "win32":
        try:
            import ctypes
            width = int(ctypes.windll.user32.GetSystemMetrics(0))
            height = int(ctypes.windll.user32.GetSystemMetrics(1))
        except Exception:
            pass
    if width <= 0 or height <= 0:
        try:
            import mss
            with (getattr(mss, "MSS", None) or mss.mss)() as sct:
                mon = sct.monitors[1 if len(sct.monitors) > 1 else 0]
                width = int(mon.get("width") or 0)
                height = int(mon.get("height") or 0)
        except Exception:
            pass
    ram_gb = 0.0
    cpu_cores = os.cpu_count() or 1
    try:
        import psutil
        ram_gb = round(psutil.virtual_memory().total / float(1024 ** 3), 1)
    except Exception:
        pass
    return {
        "os": platform.system(),
        "os_release": platform.release(),
        "machine": platform.machine(),
        "hostname": platform.node(),
        "cpu_cores": cpu_cores,
        "ram_gb": ram_gb,
        "screen_width": width or 1920,
        "screen_height": height or 1080,
    }


def _scan_windows_installed_apps(deadline=None) -> list[dict[str, Any]]:
    # Hard overall deadline (v3.2.8): every loop below now checks it,
    # so the scan returns partial results instead of hanging a large
    # or network-heavy PC for minutes (the "calibration never
    # completes" device report).
    _dl_all = deadline if deadline is not None else time.monotonic() + 20.0
    apps_by_id: dict[str, dict[str, Any]] = {}

    def _add_app(name: str, launch_target: str, launch_kind: str, exe_hint: str = "", source: str = "") -> None:
        clean_nm = (name or "").strip()
        target = (launch_target or "").strip()
        if not clean_nm or not target:
            return
        if _is_noise_app_name(clean_nm, target):
            return
        cid = _compact_token(clean_nm)
        if not cid:
            return
        # Priority: exe > lnk > uwp > cmd
        rank_map = {"exe": 4, "lnk": 3, "uwp": 2, "uri": 1, "cmd": 1}
        existing = apps_by_id.get(cid)
        if existing and rank_map.get(existing.get("launch_kind", ""), 0) > rank_map.get(launch_kind, 0):
            if exe_hint and not existing.get("exe_name"):
                existing["exe_name"] = exe_hint
            return
        aliases = sorted({
            _clean_key(clean_nm),
            _clean_key(Path(exe_hint).stem) if exe_hint else "",
            _clean_key(Path(target).stem) if launch_kind in ("exe", "lnk") else "",
        } - {""})
        apps_by_id[cid] = {
            "name": clean_nm[:80],
            "key": _clean_key(clean_nm),
            "compact": cid,
            "launch_target": target,
            "launch_kind": launch_kind,  # exe | lnk | uwp | uri | cmd
            "exe_name": (exe_hint or (Path(target).name if launch_kind == "exe" else ""))[:64],
            "aliases": aliases[:6],
            "source": source,
        }

    # 1. Start Menu & Desktop `.lnk` shortcuts
    shortcut_roots: list[Path] = []
    for env_k in ("APPDATA", "PROGRAMDATA"):
        val = os.environ.get(env_k)
        if val:
            shortcut_roots.append(Path(val) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    for desk in (Path.home() / "Desktop", Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"):
        if desk.is_dir():
            shortcut_roots.append(desk)
    if os.environ.get("USERPROFILE"):
        od_desk = Path(os.environ["USERPROFILE"]) / "OneDrive" / "Desktop"
        if od_desk.is_dir():
            shortcut_roots.append(od_desk)

    for sroot in shortcut_roots:
        if not sroot.is_dir():
            continue
        # Bounded walk (v2.9.5): an unbounded rglob over Start Menu /
        # OneDrive folders could stall for minutes on cloud placeholder
        # files — the app then showed "(Not Responding)" at launch and
        # calibration never finished. Deadline + entry budget instead.
        _dl = min(time.monotonic() + 8.0, _dl_all)
        _stack = [sroot]
        _seen = 0
        while _stack and _seen < 800 and time.monotonic() < _dl:
            _cur = _stack.pop()
            try:
                _entries = list(os.scandir(_cur))
            except Exception:
                continue
            for _e in _entries:
                _seen += 1
                if _seen >= 800:
                    break
                try:
                    if _e.is_dir(follow_symlinks=False):
                        if _e.name.lower() not in _SKIP_DIR_NAMES:
                            _stack.append(Path(_e.path))
                    elif (_e.name.lower().endswith(".lnk")
                          and _e.is_file(follow_symlinks=False)):
                        _add_app(Path(_e.path).stem, _e.path, "lnk",
                                 source="start_menu")
                except Exception:
                    continue

    # 2. Windows Registry `App Paths` + `Uninstall` entries
    try:
        import winreg

        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as ap_root:
                    sub_count = winreg.QueryInfoKey(ap_root)[0]
                    for i in range(sub_count):
                        if time.monotonic() > _dl_all:
                            break
                        try:
                            sub_exe = winreg.EnumKey(ap_root, i)
                            with winreg.OpenKey(ap_root, sub_exe) as sk:
                                exe_val = str(winreg.QueryValueEx(sk, "")[0] or "").strip().strip('"')
                                if (exe_val and not _is_remote_path(exe_val)
                                        and time.monotonic() <= _dl_all
                                        and os.path.isfile(exe_val)):
                                    stem_title = Path(sub_exe).stem
                                    _add_app(stem_title, exe_val, "exe", exe_hint=Path(exe_val).name, source="app_paths")
                        except OSError:
                            continue
            except OSError:
                pass

        uninstall_keys = [
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for hive, reg_path in uninstall_keys:
            try:
                with winreg.OpenKey(hive, reg_path) as uroot:
                    sub_count = winreg.QueryInfoKey(uroot)[0]
                    for i in range(sub_count):
                        if time.monotonic() > _dl_all:
                            break
                        try:
                            sub = winreg.EnumKey(uroot, i)
                            with winreg.OpenKey(uroot, sub) as uk:
                                disp_name = str(winreg.QueryValueEx(uk, "DisplayName")[0] or "").strip()
                                if not disp_name:
                                    continue
                                icon_val = ""
                                loc_val = ""
                                try:
                                    icon_val = str(winreg.QueryValueEx(uk, "DisplayIcon")[0] or "")
                                except OSError:
                                    pass
                                try:
                                    loc_val = str(winreg.QueryValueEx(uk, "InstallLocation")[0] or "")
                                except OSError:
                                    pass
                                exe_candidate = ""
                                if icon_val and time.monotonic() <= _dl_all:
                                    ic_clean = icon_val.split(",")[0].strip().strip('"')
                                    if (ic_clean.lower().endswith(".exe")
                                            and not _is_remote_path(ic_clean)
                                            and os.path.isfile(ic_clean)):
                                        exe_candidate = ic_clean
                                if (not exe_candidate and loc_val
                                        and not _is_remote_path(loc_val)
                                        and time.monotonic() <= _dl_all
                                        and os.path.isdir(loc_val)):
                                    try:
                                        for f in Path(loc_val).iterdir():
                                            if f.suffix.lower() == ".exe" and not _is_noise_app_name(f.stem, str(f)):
                                                exe_candidate = str(f)
                                                break
                                    except Exception:
                                        pass
                                if exe_candidate:
                                    _add_app(
                                        disp_name,
                                        exe_candidate,
                                        "exe",
                                        exe_hint=Path(exe_candidate).name,
                                        source="registry",
                                    )
                        except OSError:
                            continue
            except OSError:
                pass
    except ImportError:
        pass

    # 3. `%LOCALAPPDATA%\Programs` user-installed modern apps (VS Code, Cursor, CapCut, Telegram, Obsidian, Postman, Notion...)
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        prog_u = Path(local_app) / "Programs"
        if prog_u.is_dir():
            try:
                for sub_d in prog_u.iterdir():
                    if time.monotonic() > _dl_all:
                        break
                    if not sub_d.is_dir():
                        continue
                    for exe_f in sub_d.glob("*.exe"):
                        if not _is_noise_app_name(exe_f.stem, str(exe_f)):
                            _add_app(sub_d.name, str(exe_f), "exe", exe_hint=exe_f.name, source="local_programs")
            except Exception:
                pass

    # 4. Windows `Get-StartApps` (UWP / Microsoft Store apps: WhatsApp, TikTok, Calculator, Store, Photos, etc.)
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            from winhidden import run_hidden
            ps_cmd = (
                "Get-StartApps | Where-Object { $_.Name -and $_.AppID } | "
                "ForEach-Object { Write-Output ($_.Name + '|||' + $_.AppID) }"
            )
            res = run_hidden(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=6.0,
            )
            for raw_ln in (res.stdout or "").splitlines():
                if "|||" not in raw_ln:
                    continue
                nm, app_id = raw_ln.split("|||", 1)
                nm_s, aid_s = nm.strip(), app_id.strip()
                if not nm_s or not aid_s:
                    continue
                if aid_s.lower().endswith(".exe") and os.path.isfile(aid_s):
                    _add_app(nm_s, aid_s, "exe", exe_hint=Path(aid_s).name, source="startapps")
                else:
                    _add_app(nm_s, aid_s, "uwp", source="startapps")
        except Exception:
            pass

    # 5. Built-in essential Windows utilities guaranteed available
    sys_root = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    builtins = [
        ("Notepad", sys_root / "notepad.exe", "exe"),
        ("Calculator", sys_root / "calc.exe", "exe"),
        ("Paint", sys_root / "mspaint.exe", "exe"),
        ("Task Manager", sys_root / "taskmgr.exe", "exe"),
        ("Command Prompt", sys_root / "cmd.exe", "exe"),
        ("File Explorer", Path(os.environ.get("SystemRoot", r"C:\Windows")) / "explorer.exe", "exe"),
        ("Windows Settings", "ms-settings:", "uri"),
    ]
    for b_name, b_target, b_kind in builtins:
        if b_kind == "uri" or Path(str(b_target)).is_file():
            _add_app(b_name, str(b_target), b_kind, source="windows_builtin")

    return sorted(apps_by_id.values(), key=lambda x: x["name"].lower())


def _scan_posix_installed_apps(deadline=None) -> list[dict[str, Any]]:
    _dl_all = deadline if deadline is not None else time.monotonic() + 20.0
    apps_by_id: dict[str, dict[str, Any]] = {}

    # macOS `/Applications`
    for app_root in (Path("/Applications"), Path.home() / "Applications"):
        if app_root.is_dir():
            try:
                for bnd in app_root.glob("*.app"):
                    if time.monotonic() > _dl_all:
                        break
                    nm = bnd.stem
                    cid = _compact_token(nm)
                    if cid:
                        apps_by_id[cid] = {
                            "name": nm,
                            "key": _clean_key(nm),
                            "compact": cid,
                            "launch_target": nm,
                            "launch_kind": "mac_app",
                            "exe_name": nm,
                            "aliases": [_clean_key(nm)],
                            "source": "mac_applications",
                        }
            except Exception:
                pass

    # Linux `.desktop` entries
    desktop_dirs = [
        Path("/usr/share/applications"),
        Path("/usr/local/share/applications"),
        Path.home() / ".local" / "share" / "applications",
    ]
    for ddir in desktop_dirs:
        if not ddir.is_dir():
            continue
        try:
            for df in ddir.glob("*.desktop"):
                if time.monotonic() > _dl_all:
                    break
                try:
                    txt = df.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    continue
                if "NoDisplay=true" in txt:
                    continue
                m_name = re.search(r"^Name=(.+)$", txt, re.M)
                m_exec = re.search(r"^Exec=(.+)$", txt, re.M)
                if not m_name or not m_exec:
                    continue
                nm = m_name.group(1).strip()
                cmd = re.sub(r"\s+%[fFuUdDnNickvm]", "", m_exec.group(1).strip()).strip()
                if _is_noise_app_name(nm, cmd):
                    continue
                cid = _compact_token(nm)
                if cid and cid not in apps_by_id:
                    exe_tok = cmd.split()[0].strip('"') if cmd else ""
                    apps_by_id[cid] = {
                        "name": nm[:80],
                        "key": _clean_key(nm),
                        "compact": cid,
                        "launch_target": cmd,
                        "launch_kind": "cmd",
                        "exe_name": Path(exe_tok).name[:64],
                        "aliases": sorted({_clean_key(nm), _clean_key(Path(exe_tok).stem)} - {""}),
                        "source": "desktop_entry",
                    }
        except Exception:
            pass

    # Common CLI/GUI tools on PATH
    for common_bin in ("google-chrome", "firefox", "code", "vlc", "gimp", "libreoffice", "gedit", "nautilus"):
        found = shutil.which(common_bin)
        if found:
            cid = _compact_token(common_bin)
            if cid not in apps_by_id:
                apps_by_id[cid] = {
                    "name": common_bin,
                    "key": _clean_key(common_bin),
                    "compact": cid,
                    "launch_target": found,
                    "launch_kind": "exe",
                    "exe_name": Path(found).name,
                    "aliases": [_clean_key(common_bin)],
                    "source": "path",
                }

    return sorted(apps_by_id.values(), key=lambda x: x["name"].lower())


def _discover_user_folders(custom_roots: Optional[list[Path]] = None) -> list[tuple[str, Path]]:
    if custom_roots is not None:
        return [(p.name or "Folder", Path(p)) for p in custom_roots if Path(p).is_dir()]

    home = Path.home()
    candidates: list[tuple[str, Path]] = []
    seen_real: set[str] = set()

    def _try_push(label: str, p: Path) -> None:
        try:
            if p.is_dir():
                rp = str(p.resolve()).lower()
                if rp not in seen_real:
                    seen_real.add(rp)
                    candidates.append((label, p))
        except Exception:
            pass

    # v2.9.9 (user directive): calibration is FAST and shallow — it
    # indexes ONLY the files on the Desktop plus the installed-apps
    # registry scan. The old whole-profile walk (Documents, Downloads,
    # Pictures, Videos, Music...) burned the full scan budget on real
    # PCs (slow OneDrive trees, huge Downloads) while finding little
    # the user actually asked Sonu to open. OneDrive-redirected
    # Desktops still win over the local one (deduped by real path).
    od_env = os.environ.get("OneDrive") or os.environ.get("OneDriveConsumer")
    if od_env:
        _try_push("Desktop", Path(od_env) / "Desktop")
    _try_push("Desktop", home / "Desktop")
    return candidates


def _scan_essential_files_and_workspaces(
    custom_roots: Optional[list[Path]] = None,
    max_depth: int = 2,
    max_files: int = 550,
    deadline=None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, str]]:
    roots = _discover_user_folders(custom_roots=custom_roots)
    folder_map: dict[str, str] = {lbl: str(p) for lbl, p in roots}
    # Hard bounds (v2.9.5, tightened v2.9.9): the Desktop is a shallow
    # tree, so a few seconds is generous — calibration must feel
    # instant, never a 20s hang at first launch.
    _scan_deadline = deadline if deadline is not None else time.monotonic() + 8.0
    _scan_budget = {"n": 0}
    raw_files: list[dict[str, Any]] = []
    workspaces: list[dict[str, Any]] = []

    def _walk_bounded(folder_label: str, base_p: Path, cur_p: Path, depth: int) -> None:
        if (
            depth > max_depth
            or len(raw_files) >= max_files * 3
            or _CALIBRATION_CANCEL.is_set()
            or not _pc_inventory_enabled()
            or time.monotonic() > _scan_deadline
            or _scan_budget["n"] > 3000
        ):
            return
        try:
            entries = list(os.scandir(cur_p))
        except Exception:
            return

        # Detect code/creative workspace directories (`package.json`, `pyproject.toml`, `.git`, `.sln`, `build.gradle`)
        marker_names = {e.name.lower() for e in entries if e.is_file(follow_symlinks=False) or e.is_dir(follow_symlinks=False)}
        if depth >= 1 and (
            marker_names & {"package.json", "pyproject.toml", "requirements.txt", "cargo.toml", "pom.xml", "build.gradle", ".git"}
        ):
            if len(workspaces) < 80:
                workspaces.append({
                    "name": cur_p.name[:80],
                    "key": _clean_key(cur_p.name),
                    "path": str(cur_p),
                    "parent": folder_label,
                })

        for entry in entries:
            _scan_budget["n"] += 1
            if (
                _CALIBRATION_CANCEL.is_set()
                or not _pc_inventory_enabled()
                or time.monotonic() > _scan_deadline
                or _scan_budget["n"] > 3000
            ):
                return
            nm = entry.name
            if not nm or nm.startswith(".") or nm.startswith("~$"):
                continue
            low_nm = nm.lower()
            try:
                if entry.is_dir(follow_symlinks=False):
                    if low_nm in _SKIP_DIR_NAMES:
                        continue
                    if depth == 0 and len(workspaces) < 80:
                        workspaces.append({
                            "name": nm[:80],
                            "key": _clean_key(nm),
                            "path": entry.path,
                            "parent": folder_label,
                        })
                    _walk_bounded(folder_label, base_p, Path(entry.path), depth + 1)
                elif entry.is_file(follow_symlinks=False):
                    ext = os.path.splitext(low_nm)[1]
                    if ext not in _ALL_IMPORTANT_EXTS:
                        continue
                    st = entry.stat(follow_symlinks=False)
                    raw_files.append({
                        "name": nm[:120],
                        "stem_key": _clean_key(os.path.splitext(nm)[0]),
                        "path": entry.path,
                        "ext": ext,
                        "category": _file_category(ext),
                        "folder": folder_label,
                        "size_kb": max(1, int(round(st.st_size / 1024.0))),
                        "mtime": float(st.st_mtime),
                    })
            except Exception:
                continue

    for lbl, rpath in roots:
        _walk_bounded(lbl, rpath, rpath, 0)

    # Keep the freshest, most relevant user files first
    raw_files.sort(key=lambda f: f.get("mtime", 0.0), reverse=True)
    trimmed_files = raw_files[:max_files]
    for f in trimmed_files:
        f.pop("mtime", None)

    # Deduplicate workspaces by path
    dedup_ws: list[dict[str, Any]] = []
    seen_ws: set[str] = set()
    for w in workspaces:
        wp = w["path"].lower()
        if wp not in seen_ws:
            seen_ws.add(wp)
            dedup_ws.append(w)

    return trimmed_files, dedup_ws[:80], folder_map


def run_full_pc_calibration(
    base_dir: Optional[Path] = None,
    custom_roots: Optional[list[Path]] = None,
    persist_to_memory: bool = True,
    progress_cb=None,
    budget_s: float = 30.0,
) -> dict[str, Any]:
    """Index PC app/file metadata only while its independent privacy opt-in is enabled.

    `progress_cb(stage, fraction)` (optional) fires at honest stage
    boundaries for the animated first-run calibration window:
    "system" (0.15) → "apps" (0.55) → "files" (0.85) → "saving" (1.0).
    """
    global _MEM_CACHE, _CALIBRATION_IN_PROGRESS

    def _progress(stage: str, fraction: float) -> None:
        if progress_cb is None:
            return
        try:
            progress_cb(stage, fraction)
        except Exception:
            pass

    if not _pc_inventory_enabled():
        cancel_pc_calibration()
        return _consent_required_snapshot()
    t0 = time.monotonic()
    with _CALIBRATION_LOCK:
        _CALIBRATION_CANCEL.clear()
        _CALIBRATION_IN_PROGRESS = True
    # v2.9.8 robustness: each scanner is guarded — on the device one
    # throwing scanner (registry oddity, permission-denied folder)
    # previously killed the ENTIRE first-run calibration ("stopped"
    # with no animation story). A failed stage now scans as empty and
    # the run still completes honestly (its count simply reads 0).
    # v3.2.8 hard budget: scanners receive deadlines and return
    # partial results, so a scan ALWAYS finishes (and saves) well
    # inside the 60s tool timeout instead of hanging the animated
    # window / voice tool forever on network-heavy PCs.
    _apps_dl = t0 + max(3.0, float(budget_s) * 0.6)
    _files_dl = t0 + max(4.0, float(budget_s) - 3.0)
    try:
        try:
            sys_info = _detect_screen_geometry()
        except Exception:
            sys_info = {}
        _progress("system", 0.15)
        try:
            apps = (
                _scan_windows_installed_apps(deadline=_apps_dl)
                if platform.system() == "Windows"
                else _scan_posix_installed_apps(deadline=_apps_dl)
            )
        except TypeError:
            apps = (
                _scan_windows_installed_apps()
                if platform.system() == "Windows"
                else _scan_posix_installed_apps()
            )
        except Exception:
            apps = []
        print(f"[Calibration] apps stage done: {len(apps)} apps in "
              f"{int((time.monotonic() - t0) * 1000)}ms")
        _progress("apps", 0.55)
        if not _pc_inventory_enabled() or _CALIBRATION_CANCEL.is_set():
            return _consent_required_snapshot()
        try:
            files, workspaces, key_folders = _scan_essential_files_and_workspaces(
                custom_roots=custom_roots, deadline=_files_dl)
        except TypeError:
            try:
                files, workspaces, key_folders = _scan_essential_files_and_workspaces(custom_roots=custom_roots)
            except Exception:
                files, workspaces, key_folders = [], [], {}
        except Exception:
            files, workspaces, key_folders = [], [], {}
        print(f"[Calibration] files stage done: {len(files)} files, "
              f"{len(workspaces)} folders in "
              f"{int((time.monotonic() - t0) * 1000)}ms")
        _progress("files", 0.85)
        if not _pc_inventory_enabled() or _CALIBRATION_CANCEL.is_set():
            return _consent_required_snapshot()
        elapsed_ms = int(round((time.monotonic() - t0) * 1000.0))

        snapshot: dict[str, Any] = {
            "schema_version": CALIBRATION_SCHEMA_VERSION,
            "calibrated_at": datetime.now().isoformat(timespec="seconds"),
            "calibrated_ts": time.time(),
            "duration_ms": elapsed_ms,
            "system": sys_info,
            "key_folders": key_folders,
            "apps_count": len(apps),
            "files_count": len(files),
            "workspaces_count": len(workspaces),
            "apps": apps,
            "workspaces": workspaces,
            "files": files,
        }

        snap_apps = len(apps)
        snap_files = len(files)
        snap_ws = len(workspaces)
        _progress("saving", 1.0)
        if not _pc_inventory_enabled() or _CALIBRATION_CANCEL.is_set():
            return _consent_required_snapshot()
        local_json, vault_json = _calibration_paths(base_dir)
        payload_txt = json.dumps(snapshot, indent=2, ensure_ascii=False)
        for target_p in (local_json, vault_json):
            if not _pc_inventory_enabled() or _CALIBRATION_CANCEL.is_set():
                return _consent_required_snapshot()
            try:
                target_p.parent.mkdir(parents=True, exist_ok=True)
                target_p.write_text(payload_txt, encoding="utf-8")
            except Exception:
                pass

        with _CALIBRATION_LOCK:
            if not _pc_inventory_enabled() or _CALIBRATION_CANCEL.is_set():
                return _consent_required_snapshot()
            _MEM_CACHE = snapshot

        print(f"[Calibration] complete in {elapsed_ms}ms: "
              f"{snap_apps} apps, {snap_files} files, {snap_ws} folders")
        if persist_to_memory and _memory_capture_enabled() and _pc_inventory_enabled():
            _sync_summary_into_sonu_memory(snapshot)

        return snapshot
    finally:
        with _CALIBRATION_LOCK:
            _CALIBRATION_IN_PROGRESS = False


def _sync_summary_into_sonu_memory(snapshot: dict[str, Any]) -> None:
    """Persist a PC inventory summary only under its own opt-in and memory consent."""
    if not _pc_inventory_enabled():
        return
    if _memory_capture_enabled():
        try:
            app_names = [a["name"] for a in (snapshot.get("apps") or [])[:45]]
            ws_names = [f"{w['name']} ({w['parent']})" for w in (snapshot.get("workspaces") or [])[:18]]
            top_files = [f"{f['name']} [{f['folder']}]" for f in (snapshot.get("files") or [])[:20]]
            sys_info = snapshot.get("system") or {}

            from memory.memory_manager import update_memory
            update_memory({
                "notes": {
                    "pc_calibration_status": (
                        f"Calibrated {snapshot.get('apps_count', 0)} apps, "
                        f"{snapshot.get('files_count', 0)} files, "
                        f"{snapshot.get('workspaces_count', 0)} folders "
                        f"({sys_info.get('screen_width', 1920)}x{sys_info.get('screen_height', 1080)})"
                    )[:380],
                    "pc_installed_apps": (", ".join(app_names))[:390],
                    "pc_key_workspaces": (", ".join(ws_names or top_files))[:390],
                }
            })
        except Exception:
            pass

    try:
        import user_profile as up
        prof = up.get_profile()
        if isinstance(prof, dict):
            prof["pc_calibrated"] = True
            prof["pc_calibrated_at"] = snapshot.get("calibrated_at", "")
            prof["pc_calibrated_apps"] = int(snapshot.get("apps_count", 0))
            prof["pc_calibrated_files"] = int(snapshot.get("files_count", 0))
            up.save_profile(prof)
    except Exception:
        pass


def load_pc_calibration(base_dir: Optional[Path] = None) -> Optional[dict[str, Any]]:
    """Load the opted-in PC inventory from an isolated data root or the user vault."""
    global _MEM_CACHE
    if not _pc_inventory_enabled():
        return None
    with _CALIBRATION_LOCK:
        if _MEM_CACHE is not None and base_dir is None:
            return _MEM_CACHE

    local_json, vault_json = _calibration_paths(base_dir)
    for cand in (local_json, vault_json):
        if cand.is_file():
            try:
                data = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("schema_version") == CALIBRATION_SCHEMA_VERSION:
                    if cand == vault_json and not local_json.is_file():
                        try:
                            local_json.parent.mkdir(parents=True, exist_ok=True)
                            local_json.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
                        except Exception:
                            pass
                    if not _pc_inventory_enabled():
                        return None
                    with _CALIBRATION_LOCK:
                        if base_dir is None:
                            _MEM_CACHE = data
                    return data
            except Exception:
                continue
    return None


def mark_pc_calibration_flow_done() -> None:
    """Latch the once-only PC calibration flow (v2.9.8).

    Called on EVERY terminal outcome of the calibration window —
    completed, declined, errored, or closed mid-scan — so the window
    (animation + voice offer) can never auto-appear again on later
    launches. Manual recalibration via the pc_calibration tool
    (force=True) remains available on explicit user request."""
    try:
        import user_profile as _up_done

        _up_done.save_profile({"pc_calibration_flow_done": True})
    except Exception:
        pass


def _calibration_flow_done() -> bool:
    try:
        import user_profile as _up_gate

        return bool(_up_gate.get_profile().get("pc_calibration_flow_done"))
    except Exception:
        return False


def ensure_first_run_pc_calibration(
    base_dir: Optional[Path] = None,
    ui: Any = None,
    force: bool = False,
    max_age_hours: float = 24.0,
) -> dict[str, Any]:
    """Load/refresh the PC inventory only when its explicit privacy opt-in is enabled.

    Missing consent is a no-op. With consent, the first run scans local app/file metadata,
    and later launches may refresh a stale snapshot in the background.

    v2.9.8 once-only rule: after the calibration flow reaches any
    terminal outcome (``pc_calibration_flow_done`` latched), this
    NEVER shows the calibration window again — later launches only
    load (and silently refresh) the saved snapshot. ``force=True``
    (explicit manual recalibration) bypasses the latch.
    """
    if _calibration_flow_done() and not force:
        if not _pc_inventory_enabled():
            return _consent_required_snapshot()
        existing = load_pc_calibration(base_dir)
        if existing is not None:
            age_hr = (time.time() - float(existing.get("calibrated_ts") or 0.0)) / 3600.0
            if age_hr > max_age_hours and not _CALIBRATION_IN_PROGRESS and not os.environ.get("PYTEST_CURRENT_TEST"):
                threading.Thread(
                    target=lambda: run_full_pc_calibration(base_dir=base_dir, persist_to_memory=True),
                    daemon=True,
                    name="SonuPcRecalibrateBg",
                ).start()
            return existing
        # Flow already ran (e.g. it errored once) — stay silent forever
        # after; the user asked for calibration exactly once.
        return _consent_required_snapshot()
    if not _pc_inventory_enabled():
        cancel_pc_calibration()
        # First-run offer (2026-12-30 rebuild): after the setup quiz the user
        # must actually be ASKED about the PC scan — previously consent was
        # never requested anywhere, so calibration silently never ran. The UI
        # shows the animated calibration window only after explicit opt-in;
        # declining is remembered so launches stay silent afterwards.
        if ui is not None and not force:
            try:
                import user_profile as _up_offer
                _prof = _up_offer.get_profile()
                if not _prof.get("pc_inventory_declined"):
                    _offer = getattr(ui, "offer_first_run_calibration", None)
                    if callable(_offer):
                        _offer()
                        return {"schema_version": CALIBRATION_SCHEMA_VERSION,
                                "calibration_offered": True, "apps": [], "files": [], "workspaces": []}
            except Exception:
                pass
        return _consent_required_snapshot()

    existing = None if force else load_pc_calibration(base_dir)
    if existing is not None:
        age_hr = (time.time() - float(existing.get("calibrated_ts") or 0.0)) / 3600.0
        if age_hr > max_age_hours and not _CALIBRATION_IN_PROGRESS and not os.environ.get("PYTEST_CURRENT_TEST"):
            threading.Thread(
                target=lambda: run_full_pc_calibration(base_dir=base_dir, persist_to_memory=True),
                daemon=True,
                name="SonuPcRecalibrateBg",
            ).start()
        return existing

    # Animated first-run calibration (2026-12-30): the UI window runs the
    # scan on a worker thread while stage animations play on the Tk thread.
    if ui is not None:
        _animate = getattr(ui, "animate_pc_calibration", None)
        if callable(_animate):
            try:
                _animate(lambda cb: run_full_pc_calibration(
                    base_dir=base_dir, persist_to_memory=True, progress_cb=cb))
                return {"schema_version": CALIBRATION_SCHEMA_VERSION,
                        "calibration_started": True, "apps": [], "files": [], "workspaces": []}
            except Exception:
                pass
        try:
            ui.write_log("SYS: 🔍 Running First-Time Complete PC Calibration (scanning installed apps & essential files)...")
        except Exception:
            pass
    snap = run_full_pc_calibration(base_dir=base_dir, persist_to_memory=True)
    if not force:
        mark_pc_calibration_flow_done()
    if ui is not None:
        try:
            ui.write_log(
                f"SYS: ✅ PC Calibration Complete — indexed {snap.get('apps_count', 0)} apps, "
                f"{snap.get('files_count', 0)} files & {snap.get('workspaces_count', 0)} folders into memory."
            )
        except Exception:
            pass
    return snap


def resolve_calibrated_app(query: str, base_dir: Optional[Path] = None) -> Optional[dict[str, Any]]:
    """Find the best calibrated PC application matching `query` (exact, alias, whole-word, or compact stem)."""
    q_clean = _clean_key(query)
    q_comp = _compact_token(query).removesuffix("exe")
    if len(q_comp) < 2:
        return None
    snap = load_pc_calibration(base_dir)
    if not snap:
        return None
    apps = snap.get("apps") or []

    # Pass 1: Exact name / compact / alias match
    for a in apps:
        if a.get("compact") == q_comp or a.get("key") == q_clean:
            return dict(a)
        exe_stem = _compact_token(Path(a.get("exe_name") or "").stem)
        if exe_stem and exe_stem == q_comp:
            return dict(a)
        for al in (a.get("aliases") or []):
            if al == q_clean or _compact_token(al) == q_comp:
                return dict(a)

    # Pass 2: Whole-word token match (longest/cleanest app name preferred)
    if len(q_clean) >= 3:
        pat = re.compile(rf"\b{re.escape(q_clean)}\b", re.I)
        candidates = [a for a in apps if pat.search(a.get("key") or "") or any(pat.search(al) for al in (a.get("aliases") or []))]
        if candidates:
            candidates.sort(key=lambda x: len(x.get("name") or ""))
            return dict(candidates[0])

    # Pass 3: Substring compact match for multi-letter distinct queries (`>= 4` chars, e.g. "photoshop", "capcut", "androidstudio")
    if len(q_comp) >= 4:
        for a in apps:
            ac = a.get("compact") or ""
            if q_comp in ac or (len(ac) >= 4 and ac in q_comp):
                return dict(a)
    return None


def resolve_calibrated_file(
    query: str,
    category: str = "",
    limit: int = 8,
    base_dir: Optional[Path] = None,
) -> list[dict[str, Any]]:
    """Search calibrated essential files & workspaces on the user's PC by name, stem, extension, or folder."""
    snap = load_pc_calibration(base_dir)
    if not snap:
        return []
    q_raw = (query or "").strip().lower()
    q_clean = _clean_key(os.path.splitext(q_raw)[0] if "." in q_raw else q_raw)
    q_comp = _compact_token(q_clean)
    want_cat = (category or "").strip().lower()

    scored: list[tuple[int, dict[str, Any]]] = []

    # Check workspaces/folders too
    for ws in (snap.get("workspaces") or []):
        if want_cat and want_cat not in ("folder", "workspace", "project"):
            continue
        wk = ws.get("key") or ""
        wc = _compact_token(wk)
        score = 0
        if q_clean and wk == q_clean:
            score = 100
        elif q_comp and wc == q_comp:
            score = 95
        elif q_clean and len(q_clean) >= 3 and q_clean in wk:
            score = 75
        if score > 0 and Path(ws["path"]).exists():
            scored.append((score, {"kind": "folder", **ws}))

    for f in (snap.get("files") or []):
        if want_cat and f.get("category") != want_cat:
            continue
        fn_low = (f.get("name") or "").lower()
        sk = f.get("stem_key") or ""
        sc = _compact_token(sk)
        score = 0
        if q_raw and fn_low == q_raw:
            score = 110
        elif q_clean and sk == q_clean:
            score = 102
        elif q_comp and sc == q_comp:
            score = 96
        elif q_clean and len(q_clean) >= 3 and re.search(rf"\b{re.escape(q_clean)}\b", sk):
            score = 84
        elif q_comp and len(q_comp) >= 3 and q_comp in sc:
            score = 70
        elif not q_clean and want_cat:
            score = 50
        if score > 0 and Path(f["path"]).exists():
            scored.append((score, {"kind": "file", **f}))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[: max(1, limit)]]


def format_pc_calibration_for_prompt(max_chars: int = 1500, base_dir: Optional[Path] = None) -> str:
    """Build a compact, token-efficient system-prompt summary of calibrated PC apps, folders & files."""
    snap = load_pc_calibration(base_dir)
    if not snap:
        return ""
    sys_i = snap.get("system") or {}
    apps = [a["name"] for a in (snap.get("apps") or [])[:55]]
    workspaces = [f"{w['name']} ({w['parent']})" for w in (snap.get("workspaces") or [])[:16]]
    files = [f"{f['name']} [{f['folder']}]" for f in (snap.get("files") or [])[:18]]
    folders = snap.get("key_folders") or {}
    folder_str = ", ".join(f"{k}: {v}" for k, v in list(folders.items())[:5])

    lines = [
        "[CALIBRATED PC ENVIRONMENT — INSTALLED APPS & ESSENTIAL USER FILES]",
        (
            f"Display: {sys_i.get('screen_width', 1920)}x{sys_i.get('screen_height', 1080)} | "
            f"OS: {sys_i.get('os', '')} {sys_i.get('os_release', '')} | "
            f"Indexed: {snap.get('apps_count', 0)} apps, {snap.get('files_count', 0)} files, "
            f"{snap.get('workspaces_count', 0)} project/user folders."
        ),
    ]
    if folder_str:
        lines.append(f"Key Folders: {folder_str}")
    if apps:
        lines.append("Installed PC Apps: " + ", ".join(apps))
    if workspaces:
        lines.append("User Workspaces/Folders: " + ", ".join(workspaces))
    if files:
        lines.append("Recent Essential Files: " + ", ".join(files))
    lines.append(
        "Use `open_app`, `file_controller`, `pc_calibration`, or `computer_control` to open and work inside any calibrated app or file directly."
    )
    out = "\n".join(lines)
    return out[:max_chars]
