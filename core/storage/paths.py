"""Canonical locations for SonuAI's read-only resources and writable state.

Resources (Python modules, models, bundled assets) live beside the application.
Mutable state belongs in the current user's application-data directory so a
standard Windows account can use an installation under ``Program Files``.
Portable mode and an explicit data-dir override are opt-in only.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_APP_NAME = "SonuAI"
_TRUTHY = {"1", "true", "yes", "on"}


def _enabled(value: str | None) -> bool:
    return str(value or "").strip().lower() in _TRUTHY


def get_resource_dir() -> Path:
    """Return the installed resource root without creating or writing to it."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def get_user_data_dir(*parts: str, create: bool = False) -> Path:
    """Resolve the per-user data root.

    ``SONUAI_DATA_DIR`` is an explicit override for tests/administrators.
    ``SONUAI_PORTABLE=1`` opts into a folder beside the application. Neither
    is enabled by default. The normal Windows location is
    ``%LOCALAPPDATA%\\SonuAI``; macOS and Linux follow their user data
    directory conventions.
    """
    override = os.environ.get("SONUAI_DATA_DIR", "").strip()
    if override:
        root = Path(override).expanduser()
    elif _enabled(os.environ.get("SONUAI_PORTABLE")):
        root = get_resource_dir() / "user_data"
    elif sys.platform.startswith("win"):
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app).expanduser() if local_app else Path.home() / "AppData" / "Local"
        root = base / _APP_NAME
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / _APP_NAME
    else:
        base = os.environ.get("XDG_DATA_HOME", "").strip()
        root = (Path(base).expanduser() if base else Path.home() / ".local" / "share") / _APP_NAME

    root = root.resolve(strict=False)
    safe_parts: list[str] = []
    for part in parts:
        candidate = Path(str(part))
        if candidate.is_absolute() or any(piece in {"..", ""} for piece in candidate.parts):
            raise ValueError("storage path components must be relative and cannot traverse parents")
        safe_parts.extend(candidate.parts)
    if create:
        # Protect the application root before any nested folder is created.
        ensure_private_dir(root)
    if safe_parts:
        root = root.joinpath(*safe_parts)
    if create:
        ensure_private_dir(root)
    return root


def ensure_private_dir(path: str | Path) -> Path:
    """Create a user-only directory where the platform supports POSIX modes."""
    target = Path(path)
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        try:
            target.chmod(0o700)
        except OSError:
            pass
    return target


def get_data_dir(*parts: str, create: bool = False) -> Path:
    """Compatibility alias for the per-user runtime-data root."""
    return get_user_data_dir("data", *parts, create=create)


def get_config_dir(create: bool = False) -> Path:
    return get_user_data_dir("config", create=create)


def get_config_path(name: str) -> Path:
    """Return a path to one config file, rejecting nested or absolute names."""
    filename = Path(str(name))
    if filename.is_absolute() or len(filename.parts) != 1 or filename.name in {".", ".."}:
        raise ValueError("config name must be a single file name")
    return get_config_dir() / filename.name


def get_state_dir(*parts: str, create: bool = False) -> Path:
    """Return the state root or a validated path below it."""
    return get_user_data_dir("state", *parts, create=create)


def get_cache_dir(*parts: str, create: bool = False) -> Path:
    return get_user_data_dir("cache", *parts, create=create)


def get_log_dir(create: bool = False) -> Path:
    return get_user_data_dir("logs", create=create)


def get_memory_dir(create: bool = False) -> Path:
    return get_user_data_dir("memory", create=create)


def get_vision_data_dir(create: bool = False) -> Path:
    return get_data_dir("vision", create=create)


def get_vision_capture_dir(create: bool = False) -> Path:
    """Directory for explicit, user-requested mobile photo/screen captures."""
    return get_user_data_dir("vision", "captures", create=create)
