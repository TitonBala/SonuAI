from core.storage.paths import get_data_dir
# actions/file_controller.py
# File management — create, delete, move, rename, list, find, organize

import shutil
import zipfile
import json
import sys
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
    mode = (mode or "by_type").lower()

    files = []
    if include_subfolders:
        for f in target.rglob("*"):
            if f.is_file():
                files.append(f)
    else:
        for f in target.iterdir():
            if f.is_file():
                files.append(f)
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

    moves = []
    skipped = 0
    for f, cat in dest.items():
        new_dir = target / cat
        new_path = new_dir / f.name
        if new_path == f:
            continue
        if new_path.exists():
            skipped += 1
            continue
        moves.append((f, new_path))
        if not dry_run:
            try:
                new_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(f), str(new_path))
            except Exception as e:
                return f"Could not move {f.name}: {e}"

    verb = "Would move" if dry_run else "Moved"
    result = f"{verb} {len(moves)} file(s) into categories under {target.name}/ ({'preview, nothing changed' if dry_run else mode + ' mode'})."
    shown = 0
    for f, new_path in moves[:12]:
        result += f"\n  {f.name} → {new_path.parent.name}/"
        shown += 1
    if len(moves) > shown:
        result += f"\n  ... and {len(moves) - shown} more."
    if skipped:
        result += f"\n{skipped} file(s) skipped (already exist)."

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

    entry = entries.pop(-1)
    moved_back = 0
    for m in reversed(entry.get("moves", [])):
        src = Path(m.get("to", ""))
        dst = Path(m.get("from", ""))
        if src.exists():
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
                moved_back += 1
            except Exception as e:
                return f"Could not restore {src.name}: {e}"

    try:
        ORGANIZE_LOG_PATH.write_text(json.dumps(entries, indent=2, ensure_ascii=False), "utf-8")
    except Exception:
        pass
    return f"Restored {moved_back} file(s) from '{entry.get('scope')}' (mode: {entry.get('mode')})."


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
        if not target.exists():
            return f"Path not found: {target}"
        if not target.is_dir():
            return f"Not a directory: {target}"

        items = []
        for item in sorted(target.iterdir()):
            if not show_hidden and item.name.startswith("."):
                continue
            if item.is_dir():
                items.append(f"📁 {item.name}/")
            else:
                size = _format_size(item.stat().st_size)
                items.append(f"📄 {item.name} ({size})")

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
        from core.security.prompt_guard import check_sensitive_file_access
        allowed, reason = check_sensitive_file_access(target, mode="write")
        if not allowed:
            return reason
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"File created: {target}"
    except Exception as e:
        return f"Could not create file: {e}"


def create_folder(path: str) -> str:
    """Creates a new folder (and parent folders if needed)."""
    try:
        target = _resolve_path(path)
        from core.security.prompt_guard import check_sensitive_file_access
        allowed, reason = check_sensitive_file_access(target, mode="write")
        if not allowed:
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
        from core.security.prompt_guard import check_sensitive_file_access
        allowed, reason = check_sensitive_file_access(target, mode="delete")
        if not allowed:
            return reason
        if not target.exists():
            return f"Not found: {path}"

        # Sync with Projects Studio (`13-35-59.log` fix): if deleting a Project workspace folder,
        # also remove its ghost card from `projects.json` so it doesn't stay stuck as STOPPED in UI!
        _synced_proj = ""
        try:
            import projects as _pmod
            all_p = _pmod.load_projects()
            t_res = str(target.resolve()).lower()
            for it in list(all_p):
                ws_it = str(it.get("workspace") or "").strip()
                if ws_it and os.path.exists(ws_it) and str(Path(ws_it).resolve()).lower() == t_res:
                    _pmod.project_manager_tool({"action": "delete", "project": it["id"]})
                    _synced_proj = f" (and removed project '{it.get('title')}' from Studio sidebar)"
                    return f"Moved to Recycle Bin: {target.name}{_synced_proj}"
        except Exception:
            pass

        try:
            send2trash.send2trash(str(target))
            return f"Moved to Recycle Bin: {target.name}"
        except Exception:
            pass

        # Fallback: permanent delete
        if target.is_dir():
            shutil.rmtree(target)
            return f"Folder deleted permanently: {target.name}"
        else:
            target.unlink()
            return f"File deleted permanently: {target.name}"

    except PermissionError:
        return f"Permission denied: {path}"
    except Exception as e:
        return f"Could not delete: {e}"


def move_file(source: str, destination: str) -> str:
    """Moves a file or folder to a new location."""
    try:
        src  = _resolve_path(source)
        dst  = _resolve_path(destination)
        from core.security.prompt_guard import check_sensitive_file_access
        for p_chk in (src, dst):
            allowed, reason = check_sensitive_file_access(p_chk, mode="move")
            if not allowed:
                return reason

        if not src.exists():
            return f"Source not found: {source}"

        if dst.is_dir():
            dst = dst / src.name

        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        _sync_projects_on_folder_change(src, dst)
        return f"Moved: {src.name} → {dst.parent.name}/"

    except Exception as e:
        return f"Could not move: {e}"


def copy_file(source: str, destination: str) -> str:
    """Copies a file or folder."""
    try:
        src = _resolve_path(source)
        dst = _resolve_path(destination)
        from core.security.prompt_guard import check_sensitive_file_access
        ok_r, rsn_r = check_sensitive_file_access(src, mode="read")
        if not ok_r:
            return rsn_r
        ok_w, rsn_w = check_sensitive_file_access(dst, mode="write")
        if not ok_w:
            return rsn_w

        if not src.exists():
            return f"Source not found: {source}"

        if dst.is_dir():
            dst = dst / src.name

        dst.parent.mkdir(parents=True, exist_ok=True)

        if src.is_dir():
            shutil.copytree(str(src), str(dst))
        else:
            shutil.copy2(str(src), str(dst))

        return f"Copied: {src.name} → {dst.parent.name}/"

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

        from core.security.prompt_guard import check_sensitive_file_access
        ok_src, rsn_src = check_sensitive_file_access(target, mode="move")
        if not ok_src:
            return rsn_src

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

        ok_dst, rsn_dst = check_sensitive_file_access(new_path, mode="move")
        if not ok_dst:
            return rsn_dst

        if not target.exists():
            return f"Not found: {path}"
        if new_path.exists():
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
        target = _resolve_path(path, fuzzy_existing=True)
        from core.security.prompt_guard import check_sensitive_file_access
        allowed, reason = check_sensitive_file_access(target, mode="read")
        if not allowed:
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

        content = target.read_text(encoding="utf-8", errors="ignore")
        if len(content) > max_chars:
            content = content[:max_chars] + f"\n\n... (truncated, {len(content)} total chars)"
        return content if content.strip() else f"File '{target.name}' is empty (0 chars)."

    except Exception as e:
        return f"Could not read '{path}': {e}"


def write_file(path: str, content: str, append: bool = False) -> str:
    """Writes or appends content to a file."""
    try:
        target = _resolve_path(path)
        from core.security.prompt_guard import check_sensitive_file_access
        allowed, reason = check_sensitive_file_access(target, mode="write")
        if not allowed:
            return reason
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
        if not search_path.exists():
            return f"Search path not found: {path}"

        results = []
        pattern = f"*{extension}" if extension else "*"

        for item in search_path.rglob(pattern):
            if item.is_file():
                if name and name.lower() not in item.name.lower():
                    continue
                size = _format_size(item.stat().st_size)
                results.append(f"📄 {item.name} ({size}) — {item.parent}")
                if len(results) >= max_results:
                    break

        if not results:
            query = name or extension or "files"
            return f"No {query} found in {search_path.name}/"

        return f"Found {len(results)} file(s):\n" + "\n".join(results)

    except Exception as e:
        return f"Search error: {e}"


def get_largest_files(path: str = "home", count: int = 10) -> str:
    """Returns the largest files in a directory."""
    try:
        search_path = _resolve_path(path)
        if not search_path.exists():
            return f"Path not found: {path}"

        files = []
        for item in search_path.rglob("*"):
            if item.is_file():
                try:
                    files.append((item.stat().st_size, item))
                except Exception:
                    continue

        files.sort(reverse=True)
        top = files[:count]

        if not top:
            return "No files found."

        lines = [f"Top {len(top)} largest files in {search_path.name}/:\n"]
        for size, f in top:
            lines.append(f"  {_format_size(size):>10}  {f.name}  ({f.parent})")

        return "\n".join(lines)

    except Exception as e:
        return f"Error: {e}"


def get_disk_usage(path: str = "home") -> str:
    """Returns disk usage information."""
    try:
        target = _resolve_path(path)
        usage  = shutil.disk_usage(target)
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

        for item in desktop.iterdir():

            if item.is_dir() or item.name.startswith("."):
                continue

            ext        = item.suffix.lower()
            target_dir = None

            for folder, extensions in type_map.items():
                if ext in extensions:
                    target_dir = desktop / folder
                    break

            if target_dir is None:
                target_dir = desktop / "Others"

            target_dir.mkdir(exist_ok=True)
            new_path = target_dir / item.name

            if new_path.exists():
                skipped.append(item.name)
                continue

            shutil.move(str(item), str(new_path))
            moved.append(f"{item.name} → {target_dir.name}/")

        result = f"Desktop organized. {len(moved)} files moved."
        if moved:
            result += "\n" + "\n".join(moved[:10])
            if len(moved) > 10:
                result += f"\n... and {len(moved)-10} more."
        if skipped:
            result += f"\n{len(skipped)} files skipped (already exist)."

        return result

    except Exception as e:
        return f"Could not organize desktop: {e}"


def get_file_info(path: str) -> str:
    """Returns detailed information about a file or folder."""
    try:
        target = _resolve_path(path)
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
        target_path = Path(target)
        if source.is_dir():
            if str(target).endswith(".zip"):
                target_path = Path(target)
            else:
                target_path = Path(target) / (source.name + ".zip")
        target_path.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with zipfile.ZipFile(target_path, "w", zipfile.ZIP_DEFLATED) as zf:
            if source.is_dir():
                for file in source.rglob("*"):
                    if file.is_file():
                        zf.write(file, file.relative_to(source.parent))
                        count += 1
            else:
                zf.write(source, source.name)
                count = 1
        return f"Zipped {count} file(s) → {target_path}"
    except Exception as e:
        return f"Zip failed: {e}"


def _unzip_path(archive: str, target: str) -> str:
    try:
        target_path = Path(target)
        target_path = target_path.resolve()
        target_path.mkdir(parents=True, exist_ok=True)
        count = 0
        with zipfile.ZipFile(archive) as zf:
            for member in zf.infolist():
                # Zip-slip guard: reject members that would escape the target.
                dest = (target_path / member.filename).resolve()
                if not (dest == target_path or target_path in dest.parents):
                    return (f"Unzip blocked: archive member '{member.filename}' "
                            f"would escape the target folder.")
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