from core.storage.paths import get_data_dir
# actions/file_controller.py
# File management — create, delete, move, rename, list, find, organize

import os
import shutil
import zipfile
import json
import sys
import time
from pathlib import Path
from datetime import datetime
import send2trash


def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


ORGANIZE_LOG_PATH = get_data_dir() / "organize_log.json"

_CATEGORY_EXT = {
    "Images":      [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico", ".heic", ".tiff", ".avif"],
    "Videos":      [".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".mpeg"],
    "Music":       [".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a", ".opus"],
    "Documents":   [".pdf", ".doc", ".docx", ".rtf", ".odt", ".txt", ".md", ".epub"],
    "Spreadsheets": [".xls", ".xlsx", ".ods", ".csv", ".tsv"],
    "Presentations": [".ppt", ".pptx", ".odp", ".key"],
    "Archives":    [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz"],
    "Installers":  [".exe", ".msi", ".apk", ".dmg", ".deb", ".rpm", ".appx", ".iso"],
    "Code":        [".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".json", ".xml", ".yaml", ".yml",
                    ".cpp", ".c", ".h", ".hpp", ".java", ".go", ".rs", ".sh", ".bat", ".ps1", ".sql", ".ipynb"],
    "Fonts":       [".ttf", ".otf", ".woff", ".woff2", ".eot"],
    "Design":      [".psd", ".ai", ".sketch", ".fig", ".blend", ".fbx", ".obj", ".stl"],
}

_AI_CATEGORIES = [
    "Work", "School", "Personal", "Finance", "Projects",
    "Design", "Media", "Backups", "Software", "Other",
]


def _api_key() -> str:
    from api_keys import next_key
    return next_key()


def _category_for_ext(ext: str) -> str:
    ext = ext.lower()
    for cat, exts in _CATEGORY_EXT.items():
        if ext in exts:
            return cat
    return "Other"


# Recursive searches/organizers must never turn a casual instruction into an
# unbounded whole-disk walk. These bounds keep a mistaken `home` or drive-root
# scan finite while remaining far above ordinary folder operations.
_MAX_SCAN_ENTRIES = 20000
_MAX_SCAN_SECONDS = 20.0
_MAX_UNZIP_ENTRIES = 10000
_MAX_UNZIP_BYTES = 5 * 1024 * 1024 * 1024
_PRUNED_SCAN_DIRS = frozenset({
    ".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", "venv",
    ".tox", ".pytest_cache", ".mypy_cache", ".cache",
})
_SENSITIVE_SCAN_DIRS = frozenset({
    ".ssh", ".gnupg", ".aws", ".azure", ".password-store", ".sonu_ai",
    "keyrings", "keychains",
})


def _file_access_reason(path: Path | str, mode: str = "read") -> str:
    """Return '' when the sensitive-path firewall allows `path`, else its reason."""
    from core.security.prompt_guard import check_sensitive_file_access

    allowed, reason = check_sensitive_file_access(path, mode=mode)
    return "" if allowed else reason


def _resolved_path(path: Path | str) -> Path:
    try:
        return Path(path).expanduser().resolve()
    except Exception:
        return Path(path).expanduser()


def _is_within_path(path: Path | str, root: Path | str) -> bool:
    candidate = _resolved_path(path)
    parent = _resolved_path(root)
    try:
        return candidate == parent or candidate.is_relative_to(parent)
    except Exception:
        return str(candidate).lower().startswith(str(parent).lower().rstrip("\\/") + "\\")


def _critical_root_reason(path: Path | str, *, include_home: bool = False) -> str:
    """Refuse operations whose target is a filesystem/app root (or home)."""
    resolved = _resolved_path(path)
    critical = {_resolved_path(resolved.anchor), _resolved_path(_get_base_dir())}
    if include_home:
        try:
            critical.add(_resolved_path(Path.home()))
        except Exception:
            pass
    if any(os.path.normcase(str(resolved)) == os.path.normcase(str(item)) for item in critical):
        return "Security Firewall: refusing to operate on a filesystem, home, or application root."
    return ""


def _iter_regular_files(
    root: Path,
    *,
    recursive: bool = True,
    max_entries: int = _MAX_SCAN_ENTRIES,
    max_seconds: float = _MAX_SCAN_SECONDS,
) -> tuple[list[Path], bool]:
    """Collect regular files below `root` without following symlink dirs.

    Symlinked files and any path rejected by the sensitive-path firewall are
    skipped. Returns `(files, truncated)`; `truncated` is True when a safety
    bound stopped the walk before the whole tree was examined.
    """
    root = Path(root)
    deadline = time.monotonic() + max(0.1, float(max_seconds))
    max_entries = max(1, int(max_entries))

    if root.is_file() and not root.is_symlink():
        return ([root] if not _file_access_reason(root, "read") else []), False
    if not root.is_dir():
        return [], False

    files: list[Path] = []
    seen = 0
    truncated = False

    def _expired() -> bool:
        return seen % 100 == 0 and time.monotonic() > deadline

    if not recursive:
        try:
            entries = list(root.iterdir())
        except Exception:
            return [], False
        for entry in entries:
            seen += 1
            if seen > max_entries or _expired():
                truncated = True
                break
            try:
                if entry.is_symlink() or not entry.is_file():
                    continue
            except Exception:
                continue
            if _file_access_reason(entry, "read"):
                continue
            files.append(entry)
        return files, truncated

    for current, dirs, filenames in os.walk(root, topdown=True, followlinks=False):
        kept_dirs: list[str] = []
        for dirname in dirs:
            if dirname.casefold() in _PRUNED_SCAN_DIRS or dirname.casefold() in _SENSITIVE_SCAN_DIRS:
                continue
            dir_path = Path(current) / dirname
            try:
                if dir_path.is_symlink():
                    continue
            except Exception:
                continue
            if _file_access_reason(dir_path, "read"):
                continue
            kept_dirs.append(dirname)
        dirs[:] = sorted(kept_dirs)

        for filename in filenames:
            seen += 1
            if seen > max_entries or _expired():
                truncated = True
                break
            file_path = Path(current) / filename
            try:
                if file_path.is_symlink() or not file_path.is_file():
                    continue
            except Exception:
                continue
            if _file_access_reason(file_path, "read"):
                continue
            files.append(file_path)
        if truncated:
            break
    return files, truncated


def _copy_tree_safely(source: Path, destination: Path) -> tuple[int, int]:
    """Copy a directory tree while skipping symlinks and firewall-blocked files."""
    copied = 0
    skipped = 0
    for current, dirs, filenames in os.walk(source, topdown=True, followlinks=False):
        current_path = Path(current)
        kept_dirs: list[str] = []
        for dirname in dirs:
            dir_path = current_path / dirname
            try:
                is_link = dir_path.is_symlink()
            except Exception:
                is_link = True
            if is_link or _file_access_reason(dir_path, "read"):
                skipped += 1
                continue
            kept_dirs.append(dirname)
        dirs[:] = kept_dirs

        rel_dir = current_path.relative_to(source)
        out_dir = destination / rel_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        for filename in filenames:
            file_path = current_path / filename
            try:
                if file_path.is_symlink() or not file_path.is_file():
                    skipped += 1
                    continue
            except Exception:
                skipped += 1
                continue
            if _file_access_reason(file_path, "read"):
                skipped += 1
                continue
            shutil.copy2(str(file_path), str(out_dir / filename))
            copied += 1
    return copied, skipped


def _write_organize_log(entry: dict):
    try:
        ORGANIZE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        entries = []
        if ORGANIZE_LOG_PATH.exists():
            try:
                entries = json.loads(ORGANIZE_LOG_PATH.read_text("utf-8"))
            except Exception:
                entries = []
        entries.append(entry)
        ORGANIZE_LOG_PATH.write_text(json.dumps(entries, indent=2, ensure_ascii=False), "utf-8")
    except Exception as e:
        print(f"[Organize] ⚠️ Could not write log: {e}")


def _ai_categorize(names, scope_name: str) -> dict:
    """Ask Sonu's brain provider to map file names to fixed categories."""
    from providers import brain_generate
    batch = list(names)
    prompt = (
        "You are a file-organization assistant. Categorize each file name into EXACTLY one "
        f"of these categories: {', '.join(_AI_CATEGORIES)}. "
        "Reply with ONLY a JSON object mapping file name -> category, no explanation.\n\n"
        f"Files:\n" + "\n".join(batch)
    )
    resp = brain_generate("chat", "gemini-2.5-flash-lite", prompt)
    text = (resp.text or "").strip()
    text = text.replace("```json", "").replace("```", "").strip()
    mapping = json.loads(text)
    out = {}
    for name in names:
        cat = str(mapping.get(name, "Other")).strip()
        if cat not in _AI_CATEGORIES:
            cat = "Other"
        out[name] = cat
    return out


def organize_folder(
    scope: str = "desktop",
    mode: str = "by_type",
    dry_run: bool = False,
    include_subfolders: bool = False,
) -> str:
    """Group files in a folder into category (or date) subfolders.

    scope: desktop | downloads | documents | pictures | music | videos | home | <path>
    mode:  by_type | by_date | ai
    """
    target = _resolve_path(scope)
    if not target.exists() or not target.is_dir():
        return f"Folder not found: {target}"
    reason = _file_access_reason(target, "read") or _file_access_reason(target, "write")
    if reason:
        return reason
    reason = _critical_root_reason(target)
    if reason:
        return reason
    mode = (mode or "by_type").lower()
    if mode not in ("by_type", "by_date", "ai"):
        mode = "by_type"

    files, scan_truncated = _iter_regular_files(
        target, recursive=bool(include_subfolders)
    )
    files = [f for f in files if not f.name.startswith(".")]

    if not files:
        return f"No files to organize in {target.name}/"

    # decide destination folder per file
    dest = {}
    if mode == "ai":
        try:
            cats = _ai_categorize([f.name for f in files], target.name)
        except Exception as e:
            return f"AI categorization failed (check API key): {e}"
        for f in files:
            dest[f] = cats.get(f.name, "Other")
    elif mode == "by_date":
        for f in files:
            ts = f.stat().st_mtime
            dest[f] = datetime.fromtimestamp(ts).strftime("%Y-%m")
    else:
        for f in files:
            dest[f] = _category_for_ext(f.suffix)

    planned_moves = []
    skipped = 0
    seen_destinations: set[str] = set()
    for f, cat in dest.items():
        cat = str(cat or "Other").strip()
        if cat in ("", ".", "..") or "/" in cat or "\\" in cat or "\x00" in cat:
            cat = "Other"
        new_dir = target / cat
        new_path = new_dir / f.name
        if _resolved_path(new_path) == _resolved_path(f):
            continue
        dest_key = os.path.normcase(str(_resolved_path(new_path)))
        if (
            dest_key in seen_destinations
            or new_path.exists()
            or _file_access_reason(f, "move")
            or _file_access_reason(new_path, "move")
        ):
            skipped += 1
            continue
        seen_destinations.add(dest_key)
        planned_moves.append((f, new_path))

    completed_moves: list[tuple[Path, Path]] = []
    if not dry_run:
        for f, new_path in planned_moves:
            try:
                new_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(f), str(new_path))
                completed_moves.append((f, new_path))
            except Exception as e:
                if completed_moves:
                    _write_organize_log({
                        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "scope": str(target),
                        "mode": mode,
                        "moves": [{"from": str(src), "to": str(dst)} for src, dst in completed_moves],
                    })
                    return (
                        f"Organize stopped after moving {len(completed_moves)} file(s): "
                        f"could not move {f.name}: {e}. Completed moves were logged for undo_organize."
                    )
                return f"Could not move {f.name}: {e}"

    moves = planned_moves if dry_run else completed_moves
    verb = "Would move" if dry_run else "Moved"
    result = f"{verb} {len(moves)} file(s) into categories under {target.name}/ ({'preview, nothing changed' if dry_run else mode + ' mode'})."
    shown = 0
    for f, new_path in moves[:12]:
        result += f"\n  {f.name} → {new_path.parent.name}/"
        shown += 1
    if len(moves) > shown:
        result += f"\n  ... and {len(moves) - shown} more."
    if skipped:
        result += f"\n{skipped} file(s) skipped (already exist or protected)."
    if scan_truncated:
        result += "\nScan stopped at the safety entry/time limit; not every file was examined."

    if moves and not dry_run:
        _write_organize_log({
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "scope": str(target),
            "mode": mode,
            "moves": [{"from": str(f), "to": str(np)} for f, np in moves],
        })
    return result


def undo_organize() -> str:
    """Revert the last organize operation using the manifest log."""
    if not ORGANIZE_LOG_PATH.exists():
        return "No organize history found."
    try:
        entries = json.loads(ORGANIZE_LOG_PATH.read_text("utf-8"))
    except Exception as e:
        return f"Could not read organize history: {e}"
    if not entries:
        return "No organize history found."

    entry = entries[-1]
    if not isinstance(entry, dict):
        return "Organize history is invalid; nothing was restored."
    scope_raw = str(entry.get("scope") or "").strip()
    raw_moves = entry.get("moves")
    if not scope_raw or not isinstance(raw_moves, list):
        return "Organize history is invalid; nothing was restored."

    scope = Path(scope_raw)
    restore_plan: list[tuple[Path, Path]] = []
    for m in reversed(raw_moves):
        if not isinstance(m, dict):
            return "Organize history contains an invalid move; nothing was restored."
        src = Path(str(m.get("to", "") or ""))
        dst = Path(str(m.get("from", "") or ""))
        if not str(src) or not str(dst) or src.is_symlink() or dst.is_symlink():
            return "Organize history contains an unsafe move; nothing was restored."
        if not _is_within_path(src, scope) or not _is_within_path(dst, scope):
            return "Organize history points outside its recorded folder; nothing was restored."
        reason = _file_access_reason(src, "move") or _file_access_reason(dst, "move")
        if reason:
            return reason
        if not src.exists():
            return f"Could not restore {src.name}: recorded file is missing. Nothing was restored."
        if dst.exists():
            return f"Could not restore {src.name}: destination already exists. Nothing was restored."
        restore_plan.append((src, dst))

    for src, dst in restore_plan:
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
        except Exception as e:
            return f"Could not restore {src.name}: {e}"

    entries.pop(-1)
    try:
        ORGANIZE_LOG_PATH.write_text(json.dumps(entries, indent=2, ensure_ascii=False), "utf-8")
    except Exception:
        pass
    return f"Restored {len(restore_plan)} file(s) from '{entry.get('scope')}' (mode: {entry.get('mode')})."


def _get_shell_folder(reg_name: str, fallback: Path) -> Path:
    """Resolve real Windows Known Folder (handles OneDrive Desktop/Documents
    redirection via User Shell Folders registry key)."""
    if sys.platform == "win32":
        try:
            import os
            import winreg
            key_path = (
                r"Software\Microsoft\Windows\CurrentVersion"
                r"\Explorer\User Shell Folders"
            )
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as k:
                val, _ = winreg.QueryValueEx(k, reg_name)
                if val:
                    expanded = Path(os.path.expandvars(str(val)))
                    if expanded.exists():
                        return expanded
        except Exception:
            pass
    return fallback


def _get_desktop() -> Path:
    """Desktop path incl. Windows Shell redirection & OneDrive Desktop."""
    home = Path.home()
    reg_desk = _get_shell_folder("Desktop", Path(""))
    if str(reg_desk) and reg_desk.is_dir():
        return reg_desk
    for cand in (home / "Desktop",
                 home / "OneDrive" / "Desktop",
                 home / "OneDrive" / "ডেস্কটপ",
                 home / "Бүулуул" / "Desktop"):
        try:
            if cand.is_dir():
                return cand
        except Exception:
            continue
    return home / "Desktop"


def _get_downloads() -> Path:
    reg_dl = _get_shell_folder(
        "{374DE290-123F-4565-9164-39C4925E467B}", Path("")
    )
    if str(reg_dl) and reg_dl.is_dir():
        return reg_dl
    return Path.home() / "Downloads"


def _get_documents() -> Path:
    reg_doc = _get_shell_folder("Personal", Path(""))
    if str(reg_doc) and reg_doc.is_dir():
        return reg_doc
    for cand in (Path.home() / "Documents",
                 Path.home() / "OneDrive" / "Documents"):
        if cand.is_dir():
            return cand
    return Path.home() / "Documents"


def _case_insensitive_child(parent: Path, child_name: str, allow_shortcut_prefix: bool = False) -> Path | None:
    """Find a file or folder inside `parent` matching `child_name`
    case-insensitively (or by stem / `.lnk` / `.url` prefix when opening Desktop shortcuts)."""
    if not parent.exists() or not parent.is_dir() or not child_name:
        return None
    exact = parent / child_name
    if exact.exists():
        return exact
    low = child_name.lower().strip()
    stem_match = None
    shortcut_prefix_match = None
    try:
        for item in parent.iterdir():
            nm = item.name.lower()
            st = item.stem.lower()
            if nm == low:
                return item
            if stem_match is None and st == low:
                stem_match = item
            # Match Windows Desktop shortcuts like 'Titon Bala - Chrome.lnk' for 'Titon Bala'
            if allow_shortcut_prefix and shortcut_prefix_match is None and len(low) >= 3:
                if (
                    st.startswith(low + " ")
                    or st.startswith(low + " -")
                    or st.startswith(low + "-")
                    or (item.suffix.lower() in (".lnk", ".url") and low in st)
                ):
                    shortcut_prefix_match = item
    except Exception:
        pass
    return stem_match or shortcut_prefix_match


def _search_all_desktop_roots(rel_parts: list[str]) -> Path | None:
    """Search User Desktop, OneDrive Desktop, and Public Desktop for folders or `.lnk`/`.url` shortcuts."""
    if not rel_parts:
        return None
    home = Path.home()
    candidates = [
        _get_desktop(),
        home / "Desktop",
        home / "OneDrive" / "Desktop",
        Path(r"C:\Users\Public\Desktop"),
    ]
    seen: set[str] = set()
    for root in candidates:
        key = str(root).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            if not root.is_dir():
                continue
            cur = root
            ok = True
            for i, seg in enumerate(rel_parts):
                is_last = (i == len(rel_parts) - 1)
                m = _case_insensitive_child(cur, seg, allow_shortcut_prefix=is_last)
                if m is None:
                    ok = False
                    break
                cur = m
            if ok and cur.exists():
                return cur
        except Exception:
            continue
    return None


_VOLUME_LABEL_OVERRIDES: dict[str, str] = {}


def _get_drive_volume_label(drive_letter: str) -> str:
    """Return Windows volume label for a drive letter (e.g. 'D' -> 'Others'), or ''."""
    dl = (drive_letter or "").strip().rstrip(":\\/").upper()
    if not dl or len(dl) != 1 or not dl.isalpha():
        return ""
    if dl in _VOLUME_LABEL_OVERRIDES:
        return _VOLUME_LABEL_OVERRIDES[dl]
    if sys.platform == "win32":
        try:
            import ctypes
            vol_buf = ctypes.create_unicode_buffer(261)
            fs_buf = ctypes.create_unicode_buffer(261)
            ok = ctypes.windll.kernel32.GetVolumeInformationW(
                f"{dl}:\\",
                vol_buf,
                ctypes.sizeof(vol_buf),
                None,
                None,
                None,
                fs_buf,
                ctypes.sizeof(fs_buf),
            )
            if ok:
                return (vol_buf.value or "").strip()
        except Exception:
            pass
    return ""


def _resolve_drive_phrase_or_volume_prefix(raw_s: str, fuzzy: bool = False) -> Path | None:
    """Handle natural Windows drive phrases ('D drive', 'Local Disk (D:)', 'Others (D:)')
    and strip redundant volume-label prefixes ('D:\\Others\\Parsonal' -> 'D:\\Parsonal'
    when 'Others' is the volume label of D:\\ and D:\\Others is not a real folder)."""
    import difflib
    import re as _re

    s = (raw_s or "").strip()
    if not s:
        return None

    # 1. Natural drive phrase: "d drive", "open d drive", "local disk (d:)", "others (d:)", "d:"
    m_phrase = _re.match(
        r"^(?:open\s+)?(?:local\s+disk\s*|drive\s*|[\w\s-]{1,24}\s*\(\s*)?([a-zA-Z])(?:\s*:\s*\)?|\s+drive)$",
        s,
        flags=_re.IGNORECASE,
    )
    if m_phrase:
        dl = m_phrase.group(1).upper()
        return Path(f"{dl}:\\")

    if len(s) == 2 and s[0].isalpha() and s[1] == ":":
        return Path(f"{s[0].upper()}:\\")

    # 2. Drive path with segments: X:\seg1\seg2... (supports both Windows and unit-test root simulation)
    m_drv = _re.match(r"^([a-zA-Z]):[\\/](.*)$", s)
    if not m_drv:
        return None

    dl = m_drv.group(1).upper()
    rest = m_drv.group(2).strip("\\/")
    drv_root = Path(_VOLUME_LABEL_OVERRIDES.get(f"{dl}_ROOT", f"{dl}:\\"))
    if not rest:
        return drv_root

    segs = [p for p in _re.split(r"[\\/]+", rest) if p]
    if not segs or not drv_root.exists():
        return None

    # Check if segs[0] is actually the drive's Volume Label (e.g., D:\ is named "Others")
    first_cand = _case_insensitive_child(drv_root, segs[0])
    if first_cand is None:
        vol_lbl = _get_drive_volume_label(dl).strip().lower()
        seg0_low = segs[0].strip().lower()
        if (vol_lbl and seg0_low == vol_lbl) or seg0_low in ("local disk", "new volume", f"local disk ({dl.lower()}:)"):
            segs = segs[1:]
            if not segs:
                return drv_root

    cur = drv_root
    for seg in segs:
        m_child = _case_insensitive_child(cur, seg)
        if m_child is None and fuzzy and cur.exists() and cur.is_dir():
            try:
                children = {it.name.lower(): it for it in cur.iterdir()}
                close = difflib.get_close_matches(seg.lower(), list(children.keys()), n=1, cutoff=0.80)
                if close:
                    m_child = children[close[0]]
            except Exception:
                pass
        cur = m_child if m_child is not None else (cur / seg)
    return cur


def _resolve_path(raw: str, fuzzy_existing: bool = False) -> Path:
    """Resolves a path from user/model input.
    Supports shortcuts ('desktop', 'downloads', 'documents', 'home'),
    Windows drive phrases & volume-label stripping ('Others (D:)', 'D:\\Others\\Parsonal'),
    Windows OneDrive redirection, and case-insensitive Desktop matching.
    """
    raw_s = str(raw or "").strip().strip('"').strip("'")
    if not raw_s:
        return _get_desktop()

    drv_resolved = _resolve_drive_phrase_or_volume_prefix(raw_s, fuzzy=fuzzy_existing)
    if drv_resolved is not None and (drv_resolved.exists() or len(str(raw_s)) <= 18 or "\\" in raw_s or "/" in raw_s):
        if drv_resolved.exists():
            return drv_resolved
        # If caller gave e.g. C:\Users\titon\Desktop\Titon Bala and fuzzy_existing=True,
        # check OneDrive Desktop, Public Desktop, and `.lnk`/`.url` shortcuts before giving up!
        if fuzzy_existing:
            import re as _re_d
            m_desk = _re_d.search(r"[\\/]desktop[\\/](.+)$", raw_s, flags=_re_d.IGNORECASE)
            if m_desk:
                d_parts = [p for p in _re_d.split(r"[\\/]+", m_desk.group(1)) if p]
                alt_hit = _search_all_desktop_roots(d_parts)
                if alt_hit is not None:
                    return alt_hit
        # Even on Windows when target doesn't exist yet (e.g. create_file), return volume-stripped path
        if sys.platform == "win32":
            return drv_resolved

    direct = Path(raw_s).expanduser()
    if direct.is_absolute() and direct.exists():
        return direct

    shortcuts = {
        "desktop":   _get_desktop(),
        "downloads": _get_downloads(),
        "documents": _get_documents(),
        "pictures":  _get_shell_folder("My Pictures", Path.home() / "Pictures"),
        "music":     _get_shell_folder("My Music", Path.home() / "Music"),
        "videos":    _get_shell_folder("My Video", Path.home() / "Videos"),
        "home":      Path.home(),
    }
    import re as _re
    parts = [p for p in _re.split(r"[\\/]+", raw_s) if p]
    if parts and parts[0].lower() in shortcuts:
        if parts[0].lower() == "desktop" and len(parts) > 1 and fuzzy_existing:
            alt_hit = _search_all_desktop_roots(parts[1:])
            if alt_hit is not None:
                return alt_hit
        cur = shortcuts[parts[0].lower()]
        for seg in parts[1:]:
            matched = _case_insensitive_child(cur, seg, allow_shortcut_prefix=fuzzy_existing)
            cur = matched if matched is not None else (cur / seg)
        # Also check secondary Desktop roots if primary Desktop didn't have it
        if not cur.exists() and parts[0].lower() == "desktop" and len(parts) > 1:
            alt_hit = _search_all_desktop_roots(parts[1:])
            if alt_hit is not None:
                return alt_hit
        return cur

    # If a bare relative name like "Titon" or "report.pdf" was given and
    # doesn't exist in CWD, check Desktop -> Documents -> Downloads!
    if not direct.is_absolute() and not direct.exists():
        for base in (_get_desktop(), Path.home() / "Desktop",
                     Path.home() / "OneDrive" / "Desktop",
                     _get_documents(), _get_downloads()):
            try:
                if not base.is_dir():
                    continue
                cur = base
                ok = True
                for seg in parts:
                    m = _case_insensitive_child(cur, seg)
                    if m is None:
                        ok = False
                        break
                    cur = m
                if ok and cur.exists():
                    return cur
            except Exception:
                continue

    return direct


def _format_size(bytes_size: int) -> str:
    """Converts bytes to human readable format."""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if bytes_size < 1024:
            return f"{bytes_size:.1f} {unit}"
        bytes_size /= 1024
    return f"{bytes_size:.1f} TB"


def list_files(path: str = "desktop", show_hidden: bool = False) -> str:
    """Lists files and folders in a directory."""
    try:
        target = _resolve_path(path, fuzzy_existing=True)
        reason = _file_access_reason(target, "read")
        if reason:
            return reason
        if not target.exists():
            return f"Path not found: {target}"
        if not target.is_dir():
            return f"Not a directory: {target}"

        items = []
        for item in sorted(target.iterdir()):
            if not show_hidden and item.name.startswith("."):
                continue
            try:
                if item.is_dir():
                    items.append(f"📁 {item.name}/")
                else:
                    size = _format_size(item.stat().st_size)
                    items.append(f"📄 {item.name} ({size})")
            except Exception:
                items.append(f"📄 {item.name}")

        if not items:
            return f"Directory is empty: {target}"

        return f"Contents of {target.name}/ ({len(items)} items):\n" + "\n".join(items)

    except PermissionError:
        return f"Permission denied: {path}"
    except Exception as e:
        return f"Error listing files: {e}"


def create_file(path: str, content: str = "") -> str:
    """Creates a new file with optional content."""
    try:
        target = _resolve_path(path)
        reason = _file_access_reason(target, "write")
        if reason:
            return reason
        if target.exists() or target.is_symlink():
            return f"File already exists: {target}. Use write to replace or append to it."
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"File created: {target}"
    except Exception as e:
        return f"Could not create file: {e}"


def create_folder(path: str) -> str:
    """Creates a new folder (and parent folders if needed)."""
    try:
        target = _resolve_path(path)
        reason = _file_access_reason(target, "write") or _critical_root_reason(target)
        if reason:
            return reason
        target.mkdir(parents=True, exist_ok=True)
        return f"Folder created: {target}"
    except Exception as e:
        return f"Could not create folder: {e}"


def delete_file(path: str, confirm: bool = True) -> str:
    """
    Deletes a file or folder.
    Moves to Recycle Bin on Windows if possible, otherwise permanent delete.
    """
    try:
        target = _resolve_path(path)
        reason = _file_access_reason(target, "delete") or _critical_root_reason(
            target, include_home=True
        )
        if reason:
            return reason
        if not target.exists() and not target.is_symlink():
            return f"Not found: {path}"

        # Sync with Projects Studio (`13-35-59.log` fix): if deleting a Project workspace folder,
        # also remove its ghost card from `projects.json` so it doesn't stay stuck as STOPPED in UI!
        # The folder itself is still trashed below; project deletion alone only removes registry data.
        synced_projects: list[str] = []
        try:
            import projects as _pmod
            all_p = _pmod.load_projects()
            t_res = str(target.resolve()).lower()
            for it in list(all_p):
                ws_it = str(it.get("workspace") or "").strip()
                if ws_it and os.path.exists(ws_it) and str(Path(ws_it).resolve()).lower() == t_res:
                    _pmod.project_manager_tool({"action": "delete", "project": it["id"]})
                    synced_projects.append(str(it.get("title") or it.get("id") or "project"))
        except Exception:
            pass
        sync_note = ""
        if synced_projects:
            names = ", ".join(f"'{name}'" for name in synced_projects)
            sync_note = f" (and removed project {names} from Studio sidebar)"

        try:
            send2trash.send2trash(str(target))
            return f"Moved to Recycle Bin: {target.name}{sync_note}"
        except Exception:
            pass

        # Fallback: permanent delete (the caller-facing delete action is the
        # HIGH-risk, explicitly confirmed path for this tool).
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
            return f"Folder deleted permanently: {target.name}{sync_note}"
        else:
            target.unlink()
            return f"File deleted permanently: {target.name}{sync_note}"

    except PermissionError:
        return f"Permission denied: {path}"
    except Exception as e:
        return f"Could not delete: {e}"


def move_file(source: str, destination: str) -> str:
    """Moves a file or folder to a new location."""
    try:
        src  = _resolve_path(source)
        dst  = _resolve_path(destination)

        if not src.exists() and not src.is_symlink():
            return f"Source not found: {source}"

        final_dst = dst / src.name if dst.is_dir() else dst
        reason = (
            _critical_root_reason(src, include_home=True)
            or _file_access_reason(src, "move")
            or _file_access_reason(final_dst, "move")
        )
        if reason:
            return reason
        if _resolved_path(final_dst) == _resolved_path(src):
            return "Source and destination are the same; nothing was moved."
        if src.is_dir() and not src.is_symlink() and _is_within_path(final_dst, src):
            return "Cannot move a folder into itself."
        if final_dst.exists() or final_dst.is_symlink():
            return f"Destination already exists: {final_dst}. Nothing was moved."

        final_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(final_dst))
        _sync_projects_on_folder_change(src, final_dst)
        return f"Moved: {src.name} → {final_dst.parent.name}/"

    except Exception as e:
        return f"Could not move: {e}"


def copy_file(source: str, destination: str) -> str:
    """Copies a file or folder."""
    try:
        src = _resolve_path(source)
        dst = _resolve_path(destination)

        if not src.exists() and not src.is_symlink():
            return f"Source not found: {source}"

        final_dst = dst / src.name if dst.is_dir() else dst
        reason = (
            _critical_root_reason(src, include_home=True)
            or _file_access_reason(src, "read")
            or _file_access_reason(final_dst, "write")
        )
        if reason:
            return reason
        if _resolved_path(final_dst) == _resolved_path(src):
            return "Source and destination are the same; nothing was copied."
        if src.is_dir() and not src.is_symlink() and _is_within_path(final_dst, src):
            return "Cannot copy a folder into itself."
        if final_dst.exists() or final_dst.is_symlink():
            return f"Destination already exists: {final_dst}. Nothing was copied."

        final_dst.parent.mkdir(parents=True, exist_ok=True)

        if src.is_dir() and not src.is_symlink():
            copied, skipped = _copy_tree_safely(src, final_dst)
            result = f"Copied: {src.name} → {final_dst.parent.name}/ ({copied} file(s))"
            if skipped:
                result += f"; {skipped} protected/symlink item(s) were skipped"
            return result
        shutil.copy2(str(src), str(final_dst))

        return f"Copied: {src.name} → {final_dst.parent.name}/"

    except Exception as e:
        return f"Could not copy: {e}"


def _sync_projects_on_folder_change(old_path: Path, new_path: Path) -> None:
    """Keep `projects.json` workspace paths synchronized when a project folder on Desktop/disk is renamed or moved."""
    try:
        import projects as _pmod
        if hasattr(_pmod, "sync_workspace_path_change"):
            _pmod.sync_workspace_path_change(old_path, new_path)
    except Exception:
        pass


def rename_file(path: str, new_name: str) -> str:
    """Renames a file or folder safely, stripping duplicate parent prefixes
    like `new_name='desktop/Sonu AI Mobile'` so `Desktop\\desktop\\...` never happens!"""
    try:
        target = _resolve_path(path)
        raw_new = str(new_name or "").strip().strip('"').strip("'")
        if not raw_new:
            return "Please provide a valid `new_name`."

        reason = _critical_root_reason(target, include_home=True) or _file_access_reason(target, "move")
        if reason:
            return reason

        # Normalize `new_name` when LLM passes `'desktop/Sonu AI Mobile'` or full path
        if "/" in raw_new or "\\" in raw_new:
            resolved_cand = _resolve_path(raw_new)
            if resolved_cand.parent == target.parent:
                new_path = resolved_cand
            else:
                clean_leaf = Path(raw_new.replace("\\", "/")).name
                new_path = target.parent / (clean_leaf or raw_new)
        else:
            new_path = target.parent / raw_new

        reason = _file_access_reason(new_path, "move")
        if reason:
            return reason

        if not target.exists() and not target.is_symlink():
            return f"Not found: {path}"
        if _resolved_path(new_path) == _resolved_path(target):
            return f"A file named '{new_path.name}' already exists."
        if new_path.exists() or new_path.is_symlink():
            return f"A file named '{new_path.name}' already exists."

        new_path.parent.mkdir(parents=True, exist_ok=True)
        target.rename(new_path)
        _sync_projects_on_folder_change(target, new_path)
        return f"Renamed: {target.name} → {new_path.name}"

    except Exception as e:
        return f"Could not rename: {e}"


def _inspect_directory(target: Path, max_items: int = 80) -> str:
    """Rich inspection when `read` or `list` is called on a folder
    (fixes `Not a file: C:\\Users\\...\\Desktop\\Titon` from user logs!)."""
    reason = _file_access_reason(target, "read")
    if reason:
        return reason
    try:
        entries = [x for x in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
                   if not x.name.startswith(".")]
    except PermissionError:
        return f"Permission denied reading folder: {target}"
    except Exception as e:
        return f"Could not read folder {target}: {e}"

    if not entries:
        return f"Folder '{target}' exists and is currently empty (0 items)."

    dirs = [x for x in entries if x.is_dir()]
    files = [x for x in entries if x.is_file()]
    ext_counts: dict[str, int] = {}
    total_bytes = 0
    for f in files:
        ext = (f.suffix or "(no ext)").lower()
        ext_counts[ext] = ext_counts.get(ext, 0) + 1
        try:
            total_bytes += f.stat().st_size
        except Exception:
            pass

    ext_summary = ", ".join(
        f"{k}: {v}" for k, v in sorted(ext_counts.items(), key=lambda kv: -kv[1])[:8]
    )
    lines = [
        f"Folder: {target}",
        f"Summary: {len(entries)} item(s) — {len(dirs)} subfolder(s), "
        f"{len(files)} file(s) ({_format_size(total_bytes)} total)"
        + (f" | Types: {ext_summary}" if ext_summary else ""),
        "",
    ]
    for d in dirs[:max_items // 2]:
        try:
            sub_n = sum(1 for _ in d.iterdir())
            lines.append(f"📁 {d.name}/ ({sub_n} items)")
        except Exception:
            lines.append(f"📁 {d.name}/")
    rem_slots = max(10, max_items - len(dirs[:max_items // 2]))
    for f in files[:rem_slots]:
        try:
            st = f.stat()
            mtime = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
            lines.append(f"📄 {f.name} ({_format_size(st.st_size)}, modified {mtime})")
        except Exception:
            lines.append(f"📄 {f.name}")
    if len(entries) > len(dirs[:max_items // 2]) + len(files[:rem_slots]):
        lines.append(f"... and {len(entries) - (len(dirs[:max_items // 2]) + len(files[:rem_slots]))} more item(s).")
    return "\n".join(lines)


def open_path_on_desktop(path: str) -> str:
    """Open a folder in Windows Explorer, a video/audio file in Sonu Pro Cinema Player, or other files in default app."""
    import os
    import platform
    import subprocess

    target = _resolve_path(path, fuzzy_existing=True)
    reason = _file_access_reason(target, "read")
    if reason:
        return reason
    if not target.exists():
        return f"Path not found: {target} (input: {path})"
    kind = "folder" if target.is_dir() else "file"

    # MANDATORY RULE (`v2.3.0`): ALL video & audio media files ALWAYS play inside our dedicated
    # Sonu Pro Cinema Player (Single-Play Mode: stops & closes cleanly when finished — never random OS players!).
    if target.is_file():
        from actions.sonu_video_player import ALL_SONU_PLAYER_EXTS, play_media_file
        if target.suffix.lower() in ALL_SONU_PLAYER_EXTS:
            return play_media_file(target)

    try:
        sys_name = platform.system()
        if sys_name == "Windows":
            if target.is_dir():
                subprocess.Popen(["explorer.exe", str(target)])
            else:
                os.startfile(str(target))
        elif sys_name == "Darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
    except Exception as e:
        return f"Could not open {kind} '{target}': {e}"

    if target.is_dir():
        summary = _inspect_directory(target, max_items=40)
        return f"Opened folder on screen: {target}\n\n{summary}"
    return f"Opened file on screen: {target}"


def read_file(path: str, max_chars: int = 6000) -> str:
    """Reads and returns the content of a file OR inspects a folder!
    Supports text/code, PDF, Word (.docx), Excel (.xlsx), PowerPoint (.pptx),
    ZIP archives, images, and directories."""
    try:
        try:
            max_chars = max(0, min(int(max_chars), 200_000))
        except Exception:
            max_chars = 6000
        target = _resolve_path(path, fuzzy_existing=True)
        reason = _file_access_reason(target, "read")
        if reason:
            return reason
        if not target.exists():
            return f"File or folder not found: {target} (input: {path})"
        if target.is_dir():
            return _inspect_directory(target)

        ext = target.suffix.lower()

        if ext == ".pdf":
            try:
                from pypdf import PdfReader
                reader = PdfReader(str(target))
                pages = []
                for idx, pg in enumerate(reader.pages[:30], 1):
                    txt = (pg.extract_text() or "").strip()
                    if txt:
                        pages.append(f"[Page {idx}]\n{txt}")
                out = f"PDF: {target.name} ({len(reader.pages)} pages)\n\n" + "\n\n".join(pages)
                return out[:max_chars] + ("\n... (truncated)" if len(out) > max_chars else "")
            except Exception as pe:
                return f"Could not parse PDF '{target.name}': {pe}"

        if ext == ".docx":
            try:
                import docx
                doc = docx.Document(str(target))
                paras = [p.text for p in doc.paragraphs if p.text.strip()]
                for tbl in doc.tables[:10]:
                    for row in tbl.rows[:30]:
                        paras.append(" | ".join(c.text.strip() for c in row.cells))
                out = f"Word Document: {target.name}\n\n" + "\n".join(paras)
                return out[:max_chars] + ("\n... (truncated)" if len(out) > max_chars else "")
            except Exception as de:
                return f"Could not parse DOCX '{target.name}': {de}"

        if ext in (".xlsx", ".xlsm"):
            try:
                import openpyxl
                wb = openpyxl.load_workbook(str(target), read_only=True, data_only=True)
                chunks = [f"Excel Workbook: {target.name} (Sheets: {', '.join(wb.sheetnames)})"]
                for sname in wb.sheetnames[:5]:
                    ws = wb[sname]
                    chunks.append(f"\n--- Sheet: {sname} ---")
                    for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                        if r_idx >= 40:
                            chunks.append("... (more rows)")
                            break
                        if any(v is not None for v in row):
                            chunks.append(" | ".join("" if v is None else str(v) for v in row[:15]))
                wb.close()
                out = "\n".join(chunks)
                return out[:max_chars] + ("\n... (truncated)" if len(out) > max_chars else "")
            except Exception as xe:
                return f"Could not parse XLSX '{target.name}': {xe}"

        if ext == ".pptx":
            try:
                from pptx import Presentation
                prs = Presentation(str(target))
                slides = [f"PowerPoint: {target.name} ({len(prs.slides)} slides)"]
                for idx, slide in enumerate(prs.slides[:30], 1):
                    stxt = [sh.text.strip() for sh in slide.shapes if getattr(sh, "has_text_frame", False) and sh.text.strip()]
                    if stxt:
                        slides.append(f"[Slide {idx}] " + " / ".join(stxt))
                out = "\n".join(slides)
                return out[:max_chars] + ("\n... (truncated)" if len(out) > max_chars else "")
            except Exception as ppe:
                return f"Could not parse PPTX '{target.name}': {ppe}"

        if ext == ".zip":
            try:
                with zipfile.ZipFile(target, "r") as zf:
                    infos = zf.infolist()
                    total_u = sum(i.file_size for i in infos)
                    names = [f"  {i.filename} ({_format_size(i.file_size)})" for i in infos[:60]]
                    more = f"\n  ... and {len(infos) - 60} more." if len(infos) > 60 else ""
                    return (
                        f"ZIP Archive: {target.name} ({len(infos)} entries, "
                        f"{_format_size(total_u)} uncompressed)\n"
                        + "\n".join(names) + more
                    )
            except Exception as ze:
                return f"Could not inspect ZIP '{target.name}': {ze}"

        if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".ico"):
            try:
                from PIL import Image
                with Image.open(target) as im:
                    return (
                        f"Image File: {target.name} — {im.format} {im.size[0]}x{im.size[1]} "
                        f"mode={im.mode}, size={_format_size(target.stat().st_size)} at {target}"
                    )
            except Exception:
                pass

        with target.open("r", encoding="utf-8", errors="ignore") as fh:
            content = fh.read(max_chars + 1)
        if len(content) > max_chars:
            try:
                total_size = _format_size(target.stat().st_size)
            except Exception:
                total_size = "unknown size"
            content = content[:max_chars] + f"\n\n... (truncated, {total_size} on disk)"
        return content if content.strip() else f"File '{target.name}' is empty (0 chars)."

    except Exception as e:
        return f"Could not read '{path}': {e}"


def write_file(path: str, content: str, append: bool = False) -> str:
    """Writes or appends content to a file."""
    try:
        target = _resolve_path(path)
        reason = _file_access_reason(target, "write")
        if reason:
            return reason
        if target.is_dir():
            return f"Cannot write to a folder: {target}"
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with open(target, mode, encoding="utf-8") as f:
            f.write(content)
        action = "Appended to" if append else "Written to"
        return f"{action}: {target.name}"
    except Exception as e:
        return f"Could not write file: {e}"


def find_files(name: str = "", extension: str = "", path: str = "home",
               max_results: int = 20) -> str:
    """
    Searches for files by name or extension.
    Example: find_files(extension=".pdf", path="documents")
    """
    try:
        search_path = _resolve_path(path)
        reason = _file_access_reason(search_path, "read")
        if reason:
            return reason
        if not search_path.exists():
            return f"Search path not found: {path}"

        ext = str(extension or "").strip().lower()
        if ext and ("/" in ext or "\\" in ext or "*" in ext or "?" in ext or "[" in ext):
            return "Invalid file extension filter."
        if ext and not ext.startswith("."):
            ext = "." + ext
        try:
            limit = max(1, min(int(max_results), 100))
        except Exception:
            limit = 20

        candidates, scan_truncated = _iter_regular_files(search_path, recursive=True)
        results = []
        for item in candidates:
            if name and name.lower() not in item.name.lower():
                continue
            if ext and not item.name.lower().endswith(ext):
                continue
            try:
                size = _format_size(item.stat().st_size)
            except Exception:
                continue
            results.append(f"📄 {item.name} ({size}) — {item.parent}")
            if len(results) >= limit:
                break

        if not results:
            query = name or extension or "files"
            return f"No {query} found in {search_path.name}/"

        output = f"Found {len(results)} file(s):\n" + "\n".join(results)
        if scan_truncated:
            output += "\nSearch stopped at the safety entry/time limit; results may be incomplete."
        return output

    except Exception as e:
        return f"Search error: {e}"


def get_largest_files(path: str = "home", count: int = 10) -> str:
    """Returns the largest files in a directory."""
    try:
        search_path = _resolve_path(path)
        reason = _file_access_reason(search_path, "read")
        if reason:
            return reason
        if not search_path.exists():
            return f"Path not found: {path}"
        try:
            limit = max(1, min(int(count), 100))
        except Exception:
            limit = 10

        candidates, scan_truncated = _iter_regular_files(search_path, recursive=True)
        files = []
        for item in candidates:
            try:
                files.append((item.stat().st_size, item))
            except Exception:
                continue

        files.sort(key=lambda pair: pair[0], reverse=True)
        top = files[:limit]

        if not top:
            return "No files found."

        lines = [f"Top {len(top)} largest files in {search_path.name}/:\n"]
        for size, f in top:
            lines.append(f"  {_format_size(size):>10}  {f.name}  ({f.parent})")
        if scan_truncated:
            lines.append("Scan stopped at the safety entry/time limit; results may be incomplete.")

        return "\n".join(lines)

    except Exception as e:
        return f"Error: {e}"


def get_disk_usage(path: str = "home") -> str:
    """Returns disk usage information."""
    try:
        target = _resolve_path(path)
        reason = _file_access_reason(target, "read")
        if reason:
            return reason
        if not target.exists():
            return f"Path not found: {path}"
        usage_path = target if target.is_dir() else target.parent
        usage  = shutil.disk_usage(usage_path)
        total  = _format_size(usage.total)
        used   = _format_size(usage.used)
        free   = _format_size(usage.free)
        pct    = usage.used / usage.total * 100

        return (
            f"Disk usage for {target}:\n"
            f"  Total : {total}\n"
            f"  Used  : {used} ({pct:.1f}%)\n"
            f"  Free  : {free}"
        )
    except Exception as e:
        return f"Could not get disk usage: {e}"


def organize_desktop() -> str:
    """
    Organizes the desktop by grouping files into folders by type.
    Creates folders: Images, Documents, Videos, Music, Archives, Others
    """
    try:
        desktop = _get_desktop()
        reason = _file_access_reason(desktop, "write") or _critical_root_reason(desktop)
        if reason:
            return reason
        type_map = {
            "Images":    [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico"],
            "Documents": [".pdf", ".doc", ".docx", ".txt", ".xls", ".xlsx", ".ppt", ".pptx", ".csv"],
            "Videos":    [".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm"],
            "Music":     [".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma"],
            "Archives":  [".zip", ".rar", ".7z", ".tar", ".gz"],
            "Code":      [".py", ".js", ".html", ".css", ".json", ".xml", ".ts", ".cpp", ".java"],
        }

        moved    = []
        skipped  = []

        for item in list(desktop.iterdir()):
            try:
                if item.is_dir() or item.is_symlink() or item.name.startswith("."):
                    continue
                if item.suffix.lower() in (".lnk", ".url"):
                    continue
            except Exception:
                continue

            ext        = item.suffix.lower()
            target_dir = None

            for folder, extensions in type_map.items():
                if ext in extensions:
                    target_dir = desktop / folder
                    break

            if target_dir is None:
                target_dir = desktop / "Others"

            new_path = target_dir / item.name
            if (
                new_path.exists()
                or new_path.is_symlink()
                or _file_access_reason(item, "move")
                or _file_access_reason(new_path, "move")
            ):
                skipped.append(item.name)
                continue

            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(item), str(new_path))
            moved.append(f"{item.name} → {target_dir.name}/")

        result = f"Desktop organized. {len(moved)} files moved."
        if moved:
            result += "\n" + "\n".join(moved[:10])
            if len(moved) > 10:
                result += f"\n... and {len(moved)-10} more."
        if skipped:
            result += f"\n{len(skipped)} files skipped (already exist or protected)."

        return result

    except Exception as e:
        return f"Could not organize desktop: {e}"


def get_file_info(path: str) -> str:
    """Returns detailed information about a file or folder."""
    try:
        target = _resolve_path(path)
        reason = _file_access_reason(target, "read")
        if reason:
            return reason
        if not target.exists():
            return f"Not found: {path}"

        stat = target.stat()
        info = {
            "Name":     target.name,
            "Type":     "Folder" if target.is_dir() else "File",
            "Size":     _format_size(stat.st_size),
            "Location": str(target.parent),
            "Created":  datetime.fromtimestamp(stat.st_ctime).strftime("%Y-%m-%d %H:%M"),
            "Modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "Extension": target.suffix or "None",
        }

        return "\n".join(f"  {k}: {v}" for k, v in info.items())

    except Exception as e:
        return f"Could not get file info: {e}"

def _zip_path(source: Path, target: str) -> str:
    try:
        source = Path(source)
        target_path = Path(target)
        if source.is_dir():
            if str(target).endswith(".zip"):
                target_path = Path(target)
            else:
                target_path = Path(target) / (source.name + ".zip")
        elif target_path.is_dir():
            target_path = target_path / (source.name + ".zip")

        reason = _file_access_reason(source, "read") or _file_access_reason(target_path, "write")
        if reason:
            return reason
        if not source.exists():
            return f"Zip failed: source not found: {source}"
        if _resolved_path(target_path) == _resolved_path(source):
            return "Zip failed: archive destination is the source file."
        if target_path.exists() or target_path.is_symlink():
            return f"Zip failed: archive already exists: {target_path}. Nothing was overwritten."

        if source.is_dir() and not source.is_symlink():
            files, _truncated = _iter_regular_files(source, recursive=True)
        else:
            files = [source]

        target_path.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with zipfile.ZipFile(target_path, "w", zipfile.ZIP_DEFLATED) as zf:
            if source.is_dir():
                for file in files:
                    if _resolved_path(file) == _resolved_path(target_path):
                        continue
                    arcname = file.relative_to(source.parent) if _is_within_path(file, source) else Path(source.name) / file.name
                    zf.write(file, arcname)
                    count += 1
            else:
                zf.write(source, source.name)
                count = 1
        return f"Zipped {count} file(s) → {target_path}"
    except Exception as e:
        return f"Zip failed: {e}"


def _unzip_path(archive: str, target: str) -> str:
    try:
        archive_path = Path(archive)
        target_path = Path(target).resolve()
        reason = (
            _file_access_reason(archive_path, "read")
            or _file_access_reason(target_path, "write")
            or _critical_root_reason(target_path, include_home=True)
        )
        if reason:
            return reason
        if not archive_path.is_file():
            return f"Unzip failed: archive not found: {archive_path}"

        with zipfile.ZipFile(archive_path) as zf:
            members = zf.infolist()
            if len(members) > _MAX_UNZIP_ENTRIES:
                return (
                    f"Unzip blocked: archive has {len(members)} entries, exceeding "
                    f"the safety limit of {_MAX_UNZIP_ENTRIES}."
                )
            total_uncompressed = sum(int(member.file_size or 0) for member in members)
            if total_uncompressed > _MAX_UNZIP_BYTES:
                return (
                    "Unzip blocked: archive would expand beyond the safety limit "
                    f"of {_format_size(_MAX_UNZIP_BYTES)}."
                )

            # Preflight every member before creating or overwriting anything.
            # This closes the old partial-extraction hole where safe files were
            # written before a later zip-slip member was discovered.
            for member in members:
                unix_mode = (int(member.external_attr or 0) >> 16) & 0xFFFF
                if unix_mode and (unix_mode & 0o170000) == 0o120000:
                    return (
                        f"Unzip blocked: archive member '{member.filename}' "
                        "is a symlink."
                    )
                normalized_name = str(member.filename or "").replace("\\", "/")
                if "\x00" in normalized_name or normalized_name.startswith("/") or (
                    len(normalized_name) >= 2
                    and normalized_name[0].isalpha()
                    and normalized_name[1] == ":"
                ):
                    return (
                        f"Unzip blocked: archive member '{member.filename}' "
                        "has an unsafe absolute path."
                    )
                dest = (target_path / normalized_name).resolve()
                if not (dest == target_path or target_path in dest.parents):
                    return (
                        f"Unzip blocked: archive member '{member.filename}' "
                        "would escape the target folder."
                    )
                dest_reason = _file_access_reason(dest, "write")
                if dest_reason:
                    return dest_reason

            target_path.mkdir(parents=True, exist_ok=True)
            count = 0
            for member in members:
                zf.extract(member, target_path)
                count += 1
        return f"Extracted {count} item(s) → {target_path}"
    except Exception as e:
        return f"Unzip failed: {e}"


def file_controller(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None
) -> str:
    action  = (parameters or {}).get("action", "").lower().strip()
    path    = (parameters or {}).get("path", "desktop")
    name    = (parameters or {}).get("name", "")
    content = (parameters or {}).get("content", "")

    def _full_path(p: str, n: str) -> str:
        base = _resolve_path(p)
        if n:
            return str(base / n)
        return str(base)

    result = "Unknown action."

    try:
        if action in ("list", "ls", "dir"):
            full = _full_path(path, name)
            target = _resolve_path(full)
            if target.exists() and target.is_file():
                result = read_file(full)
            else:
                result = _inspect_directory(target) if target.exists() else list_files(full)

        elif action in ("open", "open_folder", "open_file", "explore", "show"):
            full = _full_path(path, name)
            if not _resolve_path(full).exists():
                try:
                    from core.device.pc_calibrator import resolve_calibrated_file
                    cal_hits = resolve_calibrated_file(name or path, limit=1)
                    if cal_hits:
                        full = str(cal_hits[0]["path"])
                except Exception:
                    pass
            result = open_path_on_desktop(full)

        elif action == "create_file":
            full = _full_path(path, name)
            result = create_file(full, content=content)

        elif action == "create_folder":
            full = _full_path(path, name)
            result = create_folder(full)

        elif action == "delete":
            full = _full_path(path, name)
            result = delete_file(full)

        elif action == "move":
            full = _full_path(path, name)
            result = move_file(full, parameters.get("destination", ""))

        elif action == "copy":
            full = _full_path(path, name)
            result = copy_file(full, parameters.get("destination", ""))

        elif action == "rename":
            full = _full_path(path, name)
            result = rename_file(full, parameters.get("new_name", ""))

        elif action == "read":
            full = _full_path(path, name)
            result = read_file(full)

        elif action == "write":
            full = _full_path(path, name)
            result = write_file(
                full,
                content=content,
                append=parameters.get("append", False)
            )

        elif action == "find":
            result = find_files(
                name=name or parameters.get("name", ""),
                extension=parameters.get("extension", ""),
                path=path,
                max_results=parameters.get("max_results", 20)
            )

        elif action == "largest":
            result = get_largest_files(
                path=path,
                count=parameters.get("count", 10)
            )

        elif action == "disk_usage":
            result = get_disk_usage(path)

        elif action == "organize_desktop":
            result = organize_desktop()

        elif action in ("organize", "organize_folder"):
            result = organize_folder(
                scope=parameters.get("scope", "desktop"),
                mode=parameters.get("mode", "by_type"),
                dry_run=bool(parameters.get("dry_run", False)),
                include_subfolders=bool(parameters.get("include_subfolders", False)),
            )

        elif action in ("undo_organize", "organize_undo"):
            result = undo_organize()

        elif action == "info":
            full = _full_path(path, name)
            result = get_file_info(full)

        elif action in ("zip", "compress"):
            source = _resolve_path(path)
            target = parameters.get("destination", "") or str(source) + ".zip"
            if not source.exists():
                result = f"Path not found: {source}"
            else:
                if parameters.get("destination"):
                    target = _resolve_path(parameters.get("destination", "")) if source.is_dir() else source.parent / parameters.get("destination")
                result = _zip_path(source, str(target))

        elif action in ("unzip", "extract"):
            archive = _resolve_path(path)
            if parameters.get("destination"):
                target = _resolve_path(parameters.get("destination"))
            else:
                target = archive.parent / archive.stem
            result = _unzip_path(str(archive), str(target))

        else:
            result = f"Unknown action: '{action}'"

    except Exception as e:
        result = f"File controller error: {e}"

    if player:
        player.write_log(f"[file] {result[:60]}")

    return result