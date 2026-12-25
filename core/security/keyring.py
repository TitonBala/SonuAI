"""DPAPI-backed key ring (v1.5.6 Phase-A — user: API section security).

All API keys / tokens / secrets / app passwords (Gemini, Groq, OpenRouter,
Telegram, OAuth, Gmail) are encrypted with Windows DPAPI (crypt32 via ctypes
with explicit Win64 pointer argtypes — no pywin32 dependency) and stored as
`dpapi:<base64>` inside the existing config JSON files. A legacy plaintext
file is migrated IN PLACE only after a verified decrypt roundtrip; if anything
fails the plaintext file is left untouched (user guarantee: no data loss).

Non-Windows (dev sandbox): passthrough mode — nothing is encrypted or
migrated, `status()` reports "dev". Values NEVER leave this machine: DPAPI
blobs are bound to the Windows user account and there is no telemetry.
"""
import base64
import json
import os
import re
import sys
import threading
from pathlib import Path

_PREFIX = "dpapi:"
_SECRET_NAME_RE = re.compile(r"(key|token|secret|password)", re.IGNORECASE)
_LOCK = threading.Lock()
_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_APP_ENTROPY = b"SonuAI::DPAPI::AppBoundEntropy::v1.9.2"

_MIGRATED = set()   # paths whose migration failed this run (no tight retry)


def is_windows() -> bool:
    return sys.platform.startswith("win")


# ── DPAPI via ctypes (crypt32, Win64-safe explicit argtypes) ──────────
def _dpapi_protect(data: bytes) -> bytes:
    import ctypes
    import ctypes.wintypes as _wt

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", _wt.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    fn = crypt32.CryptProtectData
    fn.argtypes = [
        ctypes.POINTER(_BLOB), _wt.LPCWSTR, ctypes.POINTER(_BLOB),
        ctypes.c_void_p, ctypes.c_void_p, _wt.DWORD, ctypes.POINTER(_BLOB),
    ]
    fn.restype = _wt.BOOL
    free_fn = kernel32.LocalFree
    free_fn.argtypes = [ctypes.c_void_p]
    free_fn.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.char if hasattr(ctypes, "char") else ctypes.c_char)))
    ent_buf = ctypes.create_string_buffer(_APP_ENTROPY, len(_APP_ENTROPY))
    ent_blob = _BLOB(len(_APP_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _BLOB()
    if not fn(ctypes.byref(blob_in), "SonuAI", ctypes.byref(ent_blob), None, None,
              _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out)):
        raise OSError("CryptProtectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        free_fn(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def _dpapi_unprotect(data: bytes) -> bytes:
    import ctypes
    import ctypes.wintypes as _wt

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", _wt.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    fn = crypt32.CryptUnprotectData
    fn.argtypes = [
        ctypes.POINTER(_BLOB), ctypes.c_void_p, ctypes.POINTER(_BLOB),
        ctypes.c_void_p, ctypes.c_void_p, _wt.DWORD, ctypes.POINTER(_BLOB),
    ]
    fn.restype = _wt.BOOL
    free_fn = kernel32.LocalFree
    free_fn.argtypes = [ctypes.c_void_p]
    free_fn.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    ent_buf = ctypes.create_string_buffer(_APP_ENTROPY, len(_APP_ENTROPY))
    ent_blob = _BLOB(len(_APP_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _BLOB()
    # 1. Unprotect with v1.9.2 app-bound entropy first
    ok = fn(ctypes.byref(blob_in), None, ctypes.byref(ent_blob), None, None,
            _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
    # 2. Backward-compatible read fallback for pre-v1.9.2 DPAPI blobs (re-encrypted with entropy on next save)
    if not ok:
        ok = fn(ctypes.byref(blob_in), None, None, None, None,
                _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
    if not ok:
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        free_fn(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


# ── value-level API (override point for tests) ────────────────────────
def protect_value(value: str) -> str:
    """Encrypt one secret with app-bound DPAPI entropy on Windows (fail-closed:
    never silently falls back to storing raw plaintext secrets on disk)."""
    if not value or value.startswith(_PREFIX) or not is_windows():
        return value
    blob = _dpapi_protect(value.encode("utf-8"))
    return _PREFIX + base64.b64encode(blob).decode("ascii")


def unprotect_value(value: str) -> str:
    if not (isinstance(value, str) and value.startswith(_PREFIX)):
        return value
    try:
        blob = base64.b64decode(value[len(_PREFIX):], validate=True)
        return _dpapi_unprotect(blob).decode("utf-8")
    except Exception as e:
        print(f"[Keyring] DPAPI unprotect failed ({e}) — key unusable on "
              "this Windows account")
        return ""


def protect_config(cfg: dict) -> dict:
    """Encrypt every string-or-list-of-strings field whose name looks
    secret (…key/…token/…secret/…password)."""
    out = dict(cfg or {})
    for k, v in list(out.items()):
        if not _SECRET_NAME_RE.search(str(k)):
            continue
        if isinstance(v, str) and v:
            out[k] = protect_value(v)
        elif isinstance(v, list):
            out[k] = [protect_value(i) if isinstance(i, str) and i else i
                      for i in v]
    return out


def unprotect_config(cfg: dict) -> dict:
    out = dict(cfg or {})
    for k, v in list(out.items()):
        if isinstance(v, str) and v.startswith(_PREFIX):
            out[k] = unprotect_value(v)
        elif isinstance(v, list) and any(
                isinstance(i, str) and i.startswith(_PREFIX) for i in v):
            out[k] = [unprotect_value(i) if isinstance(i, str) else i
                      for i in v]
    return out


def _has_unprotected_secret(cfg: dict) -> bool:
    if not isinstance(cfg, dict):
        return False
    for k, v in cfg.items():
        if not _SECRET_NAME_RE.search(str(k)):
            continue
        if isinstance(v, str) and v and not v.startswith(_PREFIX):
            return True
        if isinstance(v, list) and any(
                isinstance(i, str) and i and not i.startswith(_PREFIX)
                for i in v):
            return True
    return False


# ── file-level API ─────────────────────────────────────────────────────
def file_is_secured(path) -> bool:
    try:
        return _PREFIX in Path(path).read_text(encoding="utf-8")
    except Exception:
        return False


def migrate_plaintext_file(path) -> bool:
    """In-place encryption of any plaintext secret in a JSON config.

    Policy (user guarantee — no data loss): only on Windows, only when the
    DPAPI roundtrip verifies byte-perfect; on ANY failure the original
    plaintext file is left exactly as it was."""
    path = Path(path)
    key = str(path)
    if key in _MIGRATED or not is_windows() or not path.exists():
        return False
    with _LOCK:
        try:
            from core.storage.paths import ensure_private_dir
            ensure_private_dir(path.parent)
            original = json.loads(path.read_text(encoding="utf-8"))
            if not _has_unprotected_secret(original):
                return False                      # empty template or already secured
            expected = unprotect_config(original)
            protected = protect_config(original)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(protected, indent=2, ensure_ascii=False),
                           encoding="utf-8")
            if os.name != "nt":
                tmp.chmod(0o600)
            roundtrip = unprotect_config(
                json.loads(tmp.read_text(encoding="utf-8")))
            for k, v in expected.items():
                if _SECRET_NAME_RE.search(str(k)) and roundtrip.get(k) != v:
                    print(f"[Keyring] roundtrip mismatch on {k} — "
                          "plaintext kept")
                    tmp.unlink(missing_ok=True)
                    _MIGRATED.add(key)
                    return False
            os.replace(tmp, path)                 # verified → atomic swap
            print(f"[Keyring] 🔒 {path.name} encrypted with DPAPI")
            return True
        except Exception as e:
            _MIGRATED.add(key)
            print(f"[Keyring] migration skipped ({e}) — file untouched")
            return False


def load_json(path) -> dict:
    """Read a JSON config dict, migrate plaintext secrets on Windows, and
    return decrypted values in memory.

    If a field is marked DPAPI-protected but cannot be decrypted, fail closed
    instead of handing the ciphertext to callers as if it were a credential.
    """
    p = Path(path)
    if not p.exists():
        return {}
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(cfg, dict):
        return {}
    out = unprotect_config(cfg)
    for name, value in cfg.items():
        decoded = out.get(name)
        if isinstance(value, str) and value.startswith(_PREFIX) and decoded == "":
            raise ValueError(f"Unable to decrypt protected configuration field: {name}")
        if isinstance(value, list) and isinstance(decoded, list):
            if any(
                isinstance(item, str) and item.startswith(_PREFIX)
                and index < len(decoded) and decoded[index] == ""
                for index, item in enumerate(value)
            ):
                raise ValueError(f"Unable to decrypt protected configuration field: {name}")
    migrate_plaintext_file(p)
    return out


def save_json(path, cfg: dict) -> None:
    """Encrypt secret fields with DPAPI (on Windows) and atomically write."""
    p = Path(path)
    from core.storage.paths import ensure_private_dir
    ensure_private_dir(p.parent)
    secured = protect_config(cfg if isinstance(cfg, dict) else {})
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(secured, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    if os.name != "nt":
        tmp.chmod(0o600)
    os.replace(tmp, p)


def status() -> str:
    return "DPAPI (Windows)" if is_windows() else "dev (non-Windows)"
