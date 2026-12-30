from core.storage.paths import get_config_path
# actions/desktop.py
# AI-powered desktop & wallpaper management
#
# Flow for unknown tasks:
#   User request → Gemini generates Python/pyautogui code → Safety check → Execute
#
# Built-in: wallpaper change, icon arrangement, desktop cleanup, organize by type

import os
import re
import sys
import shutil
import subprocess
import ctypes
import tempfile
from pathlib import Path
from datetime import datetime


def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR        = get_base_dir()
API_CONFIG_PATH = get_config_path('api_keys.json')


def _get_api_key() -> str:
    from api_keys import next_key
    return next_key()


def _get_desktop() -> Path:
    return Path.home() / "Desktop"


def _file_access_reason(path: Path | str, mode: str = "move") -> str:
    """Return '' if the sensitive-path firewall allows this desktop operation."""
    from core.security.prompt_guard import check_sensitive_file_access

    allowed, reason = check_sensitive_file_access(path, mode=mode)
    return "" if allowed else reason


BLOCKED_KEYWORDS = [
    "os.remove", "shutil.rmtree", "shutil.rm",
    "subprocess.run", "subprocess.Popen", "subprocess.call",
    "os.system", "exec(", "eval(",
    "import os", "import subprocess",
    "__import__", "open(",
    "sys.exit", "quit()",
    ".unlink(", "write_text", "write_bytes",
    "ctypes", "windll", "winreg", "os.startfile",
    "__class__", "__subclasses__", "__globals__", "__builtins__",
    "__base__", "__bases__", "__mro__", "globals()", "locals()",
]


def _is_safe_code(code: str) -> tuple[bool, str]:
    # Normalize so spaced/obfuscated forms can't dodge the keyword filter.
    code_lower = re.sub(r"\s+", "", code).lower()
    for keyword in BLOCKED_KEYWORDS:
        if keyword.lower() in code_lower:
            return False, f"Blocked operation: '{keyword}'"
    return True, "OK"


def _execute_generated_code(code: str) -> str:
    """Generated-code execution is disabled.

    Retained as a fail-closed compatibility shim: desktop tasks must use the
    declarative built-in handlers below rather than executing model-written
    Python with filesystem/automation capabilities.
    """
    _ = code
    return "⛔ Blocked for safety: generated desktop code execution is disabled."


def _handle_desktop_task(task: str) -> str:
    """Safely dispatches high-level desktop instructions to safe built-in handlers without exec()."""
    t = task.lower().strip()
    if any(k in t for k in ("wallpaper", "background")):
        m = re.search(r'(https?://\S+)', task)
        if m:
            return set_wallpaper_from_web(m.group(1))
        m_path = re.search(r'["\']([^"\']+\.(?:jpg|jpeg|png|bmp))["\']', task, re.I)
        if m_path:
            return set_wallpaper(m_path.group(1))
        if "what" in t or "current" in t or "get" in t:
            return get_current_wallpaper()
        return "Please specify the image path or URL for the wallpaper."

    if any(k in t for k in ("organize", "sort", "group")):
        mode = "by_date" if "date" in t or "time" in t else "by_type"
        return organize_desktop(mode=mode)

    if any(k in t for k in ("clean", "clear", "tidy")):
        return clean_desktop()

    if any(k in t for k in ("list", "files", "show", "what's on")):
        return list_desktop()

    if any(k in t for k in ("stat", "space", "size", "count")):
        return get_desktop_stats()

    return (
        "Desktop control supports: wallpaper, current_wallpaper, organize, clean, list, and stats. "
        "For direct mouse or keyboard automation, use computer_control."
    )

def set_wallpaper(image_path: str) -> str:
    """Sets desktop wallpaper from a local image path."""
    path = Path(image_path).expanduser().resolve()
    if not path.exists():
        return f"Image not found: {image_path}"
    if path.suffix.lower() not in [".jpg", ".jpeg", ".png", ".bmp"]:
        return f"Unsupported format: {path.suffix}. Use jpg, png or bmp."

    try:
        if sys.platform == "win32":

            abs_path = str(path.resolve())
            ctypes.windll.user32.SystemParametersInfoW(20, 0, abs_path, 3)
            return f"Wallpaper set: {path.name}"

        elif sys.platform == "darwin":
            script = f'tell application "Finder" to set desktop picture to POSIX file "{path}"'
            subprocess.run(["osascript", "-e", script])
            return f"Wallpaper set: {path.name}"

        else:
            subprocess.run(["gsettings", "set", "org.gnome.desktop.background",
                          "picture-uri", f"file://{path}"])
            return f"Wallpaper set: {path.name}"

    except Exception as e:
        return f"Could not set wallpaper: {e}"


def set_wallpaper_from_web(url: str) -> str:
    """Downloads an image from URL and sets it as wallpaper."""
    try:
        import urllib.request
        suffix = Path(url.split("?")[0]).suffix or ".jpg"
        tmp    = Path(tempfile.mktemp(suffix=suffix))
        urllib.request.urlretrieve(url, str(tmp))
        result = set_wallpaper(str(tmp))
        return result
    except Exception as e:
        return f"Could not download wallpaper: {e}"


def get_current_wallpaper() -> str:
    """Returns the current wallpaper path."""
    try:
        if sys.platform == "win32":
            import winreg
            key  = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                  r"Control Panel\Desktop")
            val, _ = winreg.QueryValueEx(key, "Wallpaper")
            return f"Current wallpaper: {val}"
        else:
            return "Wallpaper path retrieval not supported on this OS."
    except Exception as e:
        return f"Could not get wallpaper: {e}"


FILE_TYPE_MAP = {
    "Images":    [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico", ".heic"],
    "Documents": [".pdf", ".doc", ".docx", ".txt", ".xls", ".xlsx", ".ppt", ".pptx", ".csv", ".odt"],
    "Videos":    [".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm", ".m4v"],
    "Music":     [".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a"],
    "Archives":  [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"],
    "Code":      [".py", ".js", ".html", ".css", ".json", ".xml", ".ts", ".cpp", ".java", ".cs", ".php"],
    "Executables": [".exe", ".msi", ".bat", ".cmd", ".sh"],
}


def organize_desktop(mode: str = "by_type") -> str:
    """
    Organizes desktop files.
    mode: 'by_type' — groups by file type (Images, Documents, etc.)
          'by_date'  — groups by month (2024-01, 2024-02, etc.)
    """
    desktop = _get_desktop()
    reason = _file_access_reason(desktop, "move")
    if reason:
        return reason
    moved   = []
    skipped = []

    for item in list(desktop.iterdir()):
        try:
            if item.is_dir() or item.is_symlink() or item.name.startswith("."):
                continue
        except Exception:
            continue

        if item.suffix.lower() in (".lnk", ".url"):
            continue

        if mode == "by_date":
            try:
                mtime      = datetime.fromtimestamp(item.stat().st_mtime)
            except Exception:
                continue
            folder_name = mtime.strftime("%Y-%m")
        else:
            ext        = item.suffix.lower()
            folder_name = "Others"
            for folder, exts in FILE_TYPE_MAP.items():
                if ext in exts:
                    folder_name = folder
                    break

        target_dir = desktop / folder_name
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
        moved.append(f"{item.name} → {folder_name}/")

    result = f"Desktop organized ({mode}). {len(moved)} files moved."
    if moved:
        preview = moved[:8]
        result += "\n" + "\n".join(preview)
        if len(moved) > 8:
            result += f"\n... and {len(moved)-8} more."
    if skipped:
        result += f"\n{len(skipped)} files skipped (name conflict or protected)."
    return result


def list_desktop() -> str:
    """Lists everything on the desktop."""
    desktop = _get_desktop()
    items   = []

    for item in sorted(desktop.iterdir()):
        if item.name.startswith("."):
            continue
        if item.is_dir():
            count = len(list(item.iterdir()))
            items.append(f"📁 {item.name}/ ({count} items)")
        else:
            size = item.stat().st_size
            size_str = f"{size/1024:.1f} KB" if size < 1024*1024 else f"{size/1024/1024:.1f} MB"
            items.append(f"📄 {item.name} ({size_str})")

    if not items:
        return "Desktop is empty."
    return f"Desktop ({len(items)} items):\n" + "\n".join(items)


def clean_desktop() -> str:
    """
    Moves all files on desktop into a 'Desktop Archive' folder
    with today's date — fast cleanup without deleting anything.
    """
    desktop     = _get_desktop()
    reason = _file_access_reason(desktop, "move")
    if reason:
        return reason
    today       = datetime.now().strftime("%Y-%m-%d")
    archive_dir = desktop / f"Desktop Archive {today}"
    archive_dir.mkdir(parents=True, exist_ok=True)

    moved = 0
    skipped = 0
    for item in list(desktop.iterdir()):
        try:
            if item.is_dir() or item.is_symlink() or item.name.startswith("."):
                continue
        except Exception:
            continue
        if item.suffix.lower() in (".lnk", ".url"):
            continue
        new_path = archive_dir / item.name
        if (
            new_path.exists()
            or new_path.is_symlink()
            or _file_access_reason(item, "move")
            or _file_access_reason(new_path, "move")
        ):
            skipped += 1
            continue
        shutil.move(str(item), str(new_path))
        moved += 1

    result = f"Desktop cleaned. {moved} files moved to '{archive_dir.name}'."
    if skipped:
        result += f" {skipped} protected/conflicting file(s) were skipped."
    return result


def get_desktop_stats() -> str:
    """Returns stats about the desktop (safe when the folder is missing)."""
    desktop     = _get_desktop()
    if not desktop.exists():
        try:
            desktop.mkdir(parents=True, exist_ok=True)
        except Exception:
            return "Desktop stats:\n  Desktop folder not found on this system."
    files       = [i for i in desktop.iterdir() if i.is_file()]
    folders     = [i for i in desktop.iterdir() if i.is_dir()]
    total_size  = sum(f.stat().st_size for f in files)
    size_str    = f"{total_size/1024:.1f} KB" if total_size < 1024*1024 else f"{total_size/1024/1024:.1f} MB"

    return (
        f"Desktop stats:\n"
        f"  Files   : {len(files)}\n"
        f"  Folders : {len(folders)}\n"
        f"  Total size: {size_str}"
    )


def desktop_control(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None
) -> str:
    """
    Called from main.py.

    parameters:
        action      : wallpaper | wallpaper_url | current_wallpaper |
                      organize | clean | list | stats |
                      task (AI-powered — anything else)

        path        : image path for 'wallpaper'
        url         : image URL for 'wallpaper_url'
        mode        : 'by_type' or 'by_date' for 'organize'
        task        : Natural language description for AI-powered actions.
                      Example: "arrange icons by size"
                               "show me what's on my desktop"
                               "move all screenshots to a folder"
    """
    action = (parameters or {}).get("action", "").lower().strip()
    task   = (parameters or {}).get("task", "").strip()

    result = "Unknown action."

    try:
        if action == "wallpaper":
            path   = parameters.get("path", "")
            result = set_wallpaper(path) if path else "No image path provided."

        elif action == "wallpaper_url":
            url    = parameters.get("url", "")
            result = set_wallpaper_from_web(url) if url else "No URL provided."

        elif action == "current_wallpaper":
            result = get_current_wallpaper()

        elif action == "organize":
            mode   = parameters.get("mode", "by_type")
            result = organize_desktop(mode)

        elif action == "clean":
            result = clean_desktop()

        elif action == "list":
            result = list_desktop()

        elif action == "stats":
            result = get_desktop_stats()

        elif action == "task" or task:
            actual_task = task or parameters.get("description", "")
            if not actual_task:
                return "Please describe what you want to do on the desktop, sir."
            result = _handle_desktop_task(actual_task)

        else:
            full_task = task or action
            if full_task:
                result = _handle_desktop_task(full_task)
            else:
                result = "No action or task specified."

    except Exception as e:
        result = f"Desktop control error: {e}"

    print(f"[Desktop] {result[:100]}")
    if player:
        player.write_log(f"[desktop] {result[:60]}")

    return result