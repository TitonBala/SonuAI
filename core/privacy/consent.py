"""Privacy policy for device capture, cloud processing, and local collection.

Persisted choices remain in the existing ``user_profile`` file. On a fresh
profile, essential voice/visual permissions default ON; optional collection and
project-document cloud processing remain OFF. Explicit OFF values remain
authoritative. Screen and camera access still require an explicit request, and
the Android OS continues to enforce its own prompts.
"""
from __future__ import annotations

import threading
from typing import Iterable


# Public setting key -> user-facing label. Keep the historical screen key so
# an existing explicit ON/OFF choice survives the safer default migration.
PRIVACY_CONTROLS: dict[str, tuple[str, str]] = {
    "microphone": (
        "privacy_microphone_enabled",
        "Allow microphone input for voice chat, wake word, and local voice identity",
    ),
    "screen": (
        "privacy_screen_visible",
        "Allow live PC/mobile screen capture",
    ),
    "camera": (
        "privacy_camera_enabled",
        "Allow PC/mobile camera capture",
    ),
    "cloud_vision": (
        "privacy_cloud_vision_enabled",
        "Allow visual data to be sent to the configured AI provider",
    ),
    "cloud_project_documents": (
        "privacy_cloud_project_documents_enabled",
        "Allow attached project documents to be processed by the configured AI provider",
    ),
    "cloud_memory": (
        "privacy_cloud_memory_enabled",
        "Allow selected conversation and saved-memory text in provider prompts, automatic extraction, and semantic embeddings",
    ),
    "memory": (
        "privacy_memory_capture_enabled",
        "Automatically save conversation and mobile-screen facts to memory",
    ),
    "pc_inventory": (
        "privacy_pc_inventory_enabled",
        "Allow local PC inventory in assistant context",
    ),
    "notifications": (
        "privacy_notifications_enabled",
        "Collect Windows and paired-mobile notifications locally",
    ),
    "proactive": (
        "privacy_proactive_enabled",
        "Proactively brief me about collected notifications",
    ),
}

# Existing tool/action owners are listed here to make the consent boundary
# inspectable and testable without creating a parallel capability runtime.
CAPABILITY_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "screen_process": ("screen", "cloud_vision"),
    "camera_vision": ("camera", "cloud_vision"),
    "project_document_processing": ("cloud_project_documents",),
    "vision_gesture": ("camera",),
    "wake_word": ("microphone",),
    "voice_identity": ("microphone",),
    "app_qr_capture": ("screen",),
    "screen_watch": ("screen", "cloud_vision"),
    "notification_collector": ("notifications",),
    "proactive_briefing": ("notifications", "proactive"),
    "automatic_memory": ("memory",),
    "automatic_memory_cloud_extraction": ("memory", "cloud_memory"),
    "cloud_memory_embeddings": ("cloud_memory",),
    "pc_inventory": ("pc_inventory",),
}

# Mobile/app frame labels accepted by the existing owners. Unknown labels are
# rejected rather than guessed as screen or camera data.
_FRAME_SOURCE_CONTROLS: dict[str, str] = {
    "screen": "screen",
    "desktop": "screen",
    "pc_screen": "screen",
    "mobile_screen": "screen",
    "camera": "camera",
    "webcam": "camera",
    "mobile_camera": "camera",
    "mobile_photo": "camera",
    "photo": "camera",
}

# Essential permissions are available on a fresh install, without starting
# a screen/camera feed or enabling optional collection. Every value remains
# visible and revocable, and explicit stored choices take precedence.
_DEFAULT_CHOICES: dict[str, bool] = {
    "microphone": True,
    "screen": True,
    "camera": True,
    "cloud_vision": True,
    "cloud_project_documents": False,
    "cloud_memory": False,
    "memory": False,
    "pc_inventory": False,
    "notifications": False,
    "proactive": False,
}
_TRUE_VALUES = {"1", "true", "yes", "on", "enabled"}
_FALSE_VALUES = {"0", "false", "no", "off", "disabled", ""}
_CACHE_LOCK = threading.Lock()
_RUNTIME_POLICY_LOCK = threading.Lock()
_RUNTIME_DISABLED_CONTROLS: set[str] = set()
_CACHE_SIGNATURE: tuple[str, int, int] | None = None
_CACHE_PROFILE: dict | None = None


def _coerce_choice(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        clean = value.strip().lower()
        if clean in _TRUE_VALUES:
            return True
        if clean in _FALSE_VALUES:
            return False
    # Unknown or malformed values must never grant consent.
    return False


def _load_profile() -> dict:
    global _CACHE_SIGNATURE, _CACHE_PROFILE
    try:
        import user_profile as _up

        path = _up.PROFILE_PATH
        try:
            st = path.stat()
            signature = (str(path), int(st.st_mtime_ns), int(st.st_size))
        except OSError:
            signature = (str(path), -1, -1)
        with _CACHE_LOCK:
            if _CACHE_SIGNATURE == signature and _CACHE_PROFILE is not None:
                return dict(_CACHE_PROFILE)
        profile = _up.get_profile()
        profile = profile if isinstance(profile, dict) else {}
        with _CACHE_LOCK:
            _CACHE_SIGNATURE = signature
            _CACHE_PROFILE = dict(profile)
        return dict(profile)
    except Exception:
        return {}


def clear_privacy_cache() -> None:
    """Invalidate the small profile cache (primarily useful to isolated tests)."""
    global _CACHE_SIGNATURE, _CACHE_PROFILE
    with _CACHE_LOCK:
        _CACHE_SIGNATURE = None
        _CACHE_PROFILE = None


def set_runtime_disabled(control: str, disabled: bool = True) -> bool:
    """Apply an in-process fail-closed revocation when a durable migration fails."""
    name = str(control or "").strip().lower()
    if name not in PRIVACY_CONTROLS:
        return False
    with _RUNTIME_POLICY_LOCK:
        if disabled:
            _RUNTIME_DISABLED_CONTROLS.add(name)
        else:
            _RUNTIME_DISABLED_CONTROLS.discard(name)
    return True


def _runtime_disabled_snapshot() -> set[str]:
    with _RUNTIME_POLICY_LOCK:
        return set(_RUNTIME_DISABLED_CONTROLS)


def privacy_snapshot(profile: dict | None = None) -> dict[str, bool]:
    """Return visible control choices, using fresh-profile defaults for missing keys."""
    source = profile if isinstance(profile, dict) else _load_profile()
    snapshot = {
        name: _coerce_choice(source.get(key, _DEFAULT_CHOICES.get(name, False)))
        for name, (key, _label) in PRIVACY_CONTROLS.items()
    }
    for name in _runtime_disabled_snapshot():
        snapshot[name] = False
    return snapshot


def is_enabled(control: str, profile: dict | None = None) -> bool:
    """Return whether one opt-in is explicitly enabled."""
    name = str(control or "").strip().lower()
    entry = PRIVACY_CONTROLS.get(name)
    if entry is None or name in _runtime_disabled_snapshot():
        return False
    source = profile if isinstance(profile, dict) else _load_profile()
    return _coerce_choice(source.get(entry[0], _DEFAULT_CHOICES.get(name, False)))


def has_explicit_choice(control: str, profile: dict | None = None) -> bool:
    """True when the user has ever explicitly decided this control.

    Distinguishes "never asked" (key absent → default applies) from an
    explicit False the user chose. Used by first-run offers so settings
    the user already decided are never re-asked.
    """
    entry = PRIVACY_CONTROLS.get(str(control or "").strip().lower())
    if entry is None:
        return False
    source = profile if isinstance(profile, dict) else _load_profile()
    return entry[0] in source


def needs_memory_consent_prompt(profile: dict | None = None) -> bool:
    """True when memory was never offered/decided on this install."""
    source = profile if isinstance(profile, dict) else _load_profile()
    if source.get("memory_consent_prompt_seen"):
        return False
    return not (
        has_explicit_choice("memory", source)
        or has_explicit_choice("cloud_memory", source)
    )


def ensure_first_run_memory_consent(ui, profile: dict | None = None) -> bool:
    """Offer the memory-consent dialog once (mirrors PC calibration).

    ``ui`` is duck-typed: it must expose ``offer_first_run_memory_consent``.
    Returns True when the offer was shown. Never raises.
    """
    try:
        if ui is None or not needs_memory_consent_prompt(profile):
            return False
        ui.offer_first_run_memory_consent()
        return True
    except Exception:
        return False


def missing_consents(
    requirements: str | Iterable[str], profile: dict | None = None
) -> tuple[str, ...]:
    """Return the human-readable controls missing for a capability."""
    if isinstance(requirements, str):
        requested = requirements.strip().lower()
        if requested in CAPABILITY_REQUIREMENTS:
            names = CAPABILITY_REQUIREMENTS[requested]
        elif requested in PRIVACY_CONTROLS:
            names = (requested,)
        else:
            # A misspelled or unregistered capability must not become an
            # implicit grant just because it has no declared requirements.
            names = (requested or "unknown capability",)
    else:
        names = tuple(requirements)
    source = profile if isinstance(profile, dict) else _load_profile()
    runtime_disabled = _runtime_disabled_snapshot()
    missing = []
    for raw_name in names:
        name = str(raw_name)
        entry = PRIVACY_CONTROLS.get(name)
        choice = (
            _coerce_choice(source.get(entry[0], _DEFAULT_CHOICES.get(name, False)))
            if entry else False
        )
        if entry is None or name in runtime_disabled or not choice:
            missing.append(entry[1] if entry else name)
    return tuple(missing)


def is_capability_enabled(capability: str, profile: dict | None = None) -> bool:
    """True only when every declared consent for a capability is enabled."""
    return not missing_consents(capability, profile=profile)


def frame_source_control(source: str) -> str | None:
    """Map an explicitly named visual source to its independent capture control."""
    label = str(source or "").strip().lower().replace("-", "_").replace(" ", "_")
    if label in _FRAME_SOURCE_CONTROLS:
        return _FRAME_SOURCE_CONTROLS[label]
    if "camera" in label or "webcam" in label or "photo" in label:
        return "camera"
    if "screen" in label or label.startswith("desktop") or label.startswith("pc_"):
        return "screen"
    return None


def is_frame_source_enabled(source: str, profile: dict | None = None) -> bool:
    """Fail closed for unknown sources and check the source-specific opt-in."""
    control = frame_source_control(source)
    return bool(control and is_enabled(control, profile=profile))
