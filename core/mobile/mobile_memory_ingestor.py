"""Local mobile-app calibration and timestamped mobile-observation memory.

Paired-phone app names and screen summaries are stored in local application
memory only after memory opt-in; screen/camera summaries also require their
source-specific capture consent. Screen summaries may be mirrored as ordinary
lifelong-memory notes. Search and prompt injection are consent-gated; provider
prompts, embeddings, and conversation extraction require the separate cloud-
memory opt-in. Recent observations are historical context, not a live view.
"""
from __future__ import annotations

from core.storage.paths import get_memory_dir
from core.mobile.payment_app_policy import is_mobile_payment_app

import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

_LOCK = threading.RLock()
_MEM_SNAPSHOT: Optional[dict[str, Any]] = None
_RECENT_HASHES: dict[str, float] = {}


class MobileMemoryPersistenceError(RuntimeError):
    """A local observation deletion could not be durably confirmed."""


def _memory_consent_enabled() -> bool:
    try:
        from core.privacy import is_enabled
        return is_enabled("memory")
    except Exception:
        return False


def _mobile_memory_source_label(kind: str) -> str | None:
    """Map a supported mobile observation kind to its explicit capture source."""
    label = str(kind or "").strip().lower().replace("-", "_").replace(" ", "_")
    if label in {"screen", "mobile_screen"}:
        return "mobile_screen"
    if label in {"camera", "photo", "mobile_camera", "mobile_photo"}:
        return "mobile_camera"
    return None


def _mobile_observation_write_allowed(source_label: str) -> bool:
    """Require memory opt-in plus the source-specific screen/camera permission."""
    if not _memory_consent_enabled():
        return False
    try:
        from core.privacy import is_frame_source_enabled
        return is_frame_source_enabled(source_label)
    except Exception:
        return False


def _cloud_memory_consent_enabled() -> bool:
    try:
        from core.privacy import is_enabled
        return is_enabled("cloud_memory")
    except Exception:
        return False


_MASKED_PASSWORD_RE = re.compile(r"[•●\*]{4,}")
_BOILERPLATE_UI_NOISE = frozenset({
    "android system", "system ui", "status bar", "navigation bar",
    "sonu ai", "sonu ai agent", "battery", "wifi",
})


def _default_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def _calibration_paths(base_dir: Optional[Path] = None) -> tuple[Path, Path]:
    default_dir = _default_base_dir()
    if base_dir is None or Path(base_dir).resolve(strict=False) == default_dir.resolve(strict=False):
        local_p = get_memory_dir() / "mobile_calibration.json"
    else:
        # Explicit temp roots are used by isolated tests and portable callers.
        local_p = Path(base_dir) / "memory" / "mobile_calibration.json"
    try:
        from memory.lifelong_engine import resolve_c_drive_hidden_vault
        vault_dir = resolve_c_drive_hidden_vault()
    except Exception:
        vault_dir = Path.home() / ".Sonu_AI"
    return local_p, vault_dir / "mobile_calibration.json"


def _clean_token(text: str) -> str:
    return re.sub(r"[^\w\u0980-\u09FF\u0900-\u097F]+", "", (text or "").strip().lower())


def _load_state_unlocked(base_dir: Optional[Path] = None) -> dict[str, Any]:
    global _MEM_SNAPSHOT
    if base_dir is None and _MEM_SNAPSHOT is not None:
        return _MEM_SNAPSHOT
    local_p, vault_p = _calibration_paths(base_dir)
    for p in (local_p, vault_p):
        try:
            if p.exists():
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    saved_apps = data.get("installed_apps", [])
                    if not isinstance(saved_apps, list):
                        saved_apps = []
                    data["installed_apps"] = [
                        app for app in saved_apps
                        if isinstance(app, dict)
                        and not is_mobile_payment_app(
                            app.get("package", ""),
                            app.get("name") or app.get("label", ""),
                            app.get("category") or app.get("app_category", ""),
                        )
                    ]
                    data.setdefault("recent_observations", [])
                    if base_dir is None:
                        _MEM_SNAPSHOT = data
                    return data
        except Exception:
            pass
    fresh: dict[str, Any] = {
        "schema_version": 1,
        "device_name": "",
        "updated_at": "",
        "installed_apps": [],
        "recent_observations": [],
    }
    if base_dir is None:
        _MEM_SNAPSHOT = fresh
    return fresh


def _atomic_write_state_file(path: Path, raw: str) -> bool:
    """Atomically write one state copy without exposing content/path in errors."""
    tmp_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            tmp_path = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, path)
        return True
    except Exception as exc:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
        print(f"[MobileMemory] ⚠️ state write failed ({type(exc).__name__})")
        return False


def _save_state_unlocked(state: dict[str, Any], base_dir: Optional[Path] = None) -> bool:
    """Write the primary local copy before updating cache; mirror vault best-effort."""
    global _MEM_SNAPSHOT
    state["updated_at"] = datetime.now().isoformat(timespec="seconds")
    try:
        raw = json.dumps(state, indent=2, ensure_ascii=False)
    except Exception as exc:
        print(f"[MobileMemory] ⚠️ state serialization failed ({type(exc).__name__})")
        return False

    local_p, vault_p = _calibration_paths(base_dir)
    if not _atomic_write_state_file(local_p, raw):
        return False
    if base_dir is None and local_p.resolve(strict=False) != vault_p.resolve(strict=False):
        # The per-user application-data file is canonical; the legacy hidden
        # vault copy remains a local recovery source. A mirror failure is not
        # reported as a durable delete/save because it could restore stale data.
        if not _atomic_write_state_file(vault_p, raw):
            _MEM_SNAPSHOT = state
            return False
    if base_dir is None:
        _MEM_SNAPSHOT = state
    return True


def _mobile_state_mirror_needs_reconciliation(base_dir: Optional[Path] = None) -> bool:
    """Detect a stale/missing legacy copy so explicit deletion can retry its repair."""
    if base_dir is not None:
        return False
    local_p, vault_p = _calibration_paths()
    if local_p.resolve(strict=False) == vault_p.resolve(strict=False):
        return False
    if not local_p.exists() and not vault_p.exists():
        return False
    try:
        local_state = json.loads(local_p.read_text(encoding="utf-8")) if local_p.exists() else None
        vault_state = json.loads(vault_p.read_text(encoding="utf-8")) if vault_p.exists() else None
        return local_state != vault_state
    except Exception:
        return True


def _memory_key_for_observation(item: dict[str, Any]) -> str:
    """Read the stored memory key or reconstruct the legacy v2.6 key shape."""
    saved = str(item.get("memory_key") or "").strip()
    if saved:
        return saved
    try:
        ts = int(float(item.get("ts") or 0))
    except (TypeError, ValueError, OverflowError):
        return ""
    if ts <= 0:
        return ""
    app = _clean_token(str(item.get("app") or ""))[:18] or "view"
    kind = str(item.get("kind") or "screen").strip().lower() or "screen"
    return f"mobile_{kind}_{app}_{ts}"


def forget_mobile_memory(memory_key: str, base_dir: Optional[Path] = None) -> int:
    """Forget a mobile observation from the local roll-up, even when reads are disabled."""
    key = str(memory_key or "").strip()
    if not key:
        return 0
    with _LOCK:
        state = dict(_load_state_unlocked(base_dir))
        observations = list(state.get("recent_observations") or [])
        kept = [
            item for item in observations
            if not isinstance(item, dict) or _memory_key_for_observation(item) != key
        ]
        removed = len(observations) - len(kept)
        if removed:
            state["recent_observations"] = kept
        # A retry that finds no canonical row may still need to repair a stale
        # legacy mirror left behind by an earlier partial write.
        if removed or _mobile_state_mirror_needs_reconciliation(base_dir):
            if not _save_state_unlocked(state, base_dir):
                raise MobileMemoryPersistenceError(
                    "The local mobile-memory deletion could not be persisted."
                )
            _RECENT_HASHES.clear()
        return removed


def clear_mobile_memory(
    base_dir: Optional[Path] = None,
    *,
    include_installed_apps: bool = False,
) -> dict[str, Any]:
    """Clear local observations; optionally clear the paired-phone app calibration too."""
    with _LOCK:
        state = dict(_load_state_unlocked(base_dir))
        observations = list(state.get("recent_observations") or [])
        apps = list(state.get("installed_apps") or [])
        removed_observations = len(observations)
        removed_apps = len(apps) if include_installed_apps else 0
        changed = bool(removed_observations or removed_apps)
        state["recent_observations"] = []
        if include_installed_apps:
            state["installed_apps"] = []
            state["device_name"] = ""
        # A no-op clear can still need to reconcile a stale legacy mirror from
        # an earlier failed operation, including after an application restart.
        if changed or _mobile_state_mirror_needs_reconciliation(base_dir):
            if not _save_state_unlocked(state, base_dir):
                return {"observations": 0, "apps": 0, "persisted": False}
            _RECENT_HASHES.clear()
        return {
            "observations": removed_observations,
            "apps": removed_apps,
            "persisted": True,
        }


def sync_mobile_installed_apps(
    apps: list[dict[str, Any]],
    device_name: str = "",
    base_dir: Optional[Path] = None,
) -> int:
    """Persist the phone's installed-app list only after memory-collection opt-in."""
    if not _memory_consent_enabled():
        return 0
    if not isinstance(apps, list):
        return 0
    cleaned: list[dict[str, str]] = []
    seen_pkgs: set[str] = set()
    for item in apps:
        if not isinstance(item, dict):
            continue
        pkg = str(item.get("package") or "").strip()
        name = str(item.get("name") or item.get("label") or "").strip()
        category = item.get("category") or item.get("app_category", "")
        if not pkg or is_mobile_payment_app(pkg, name, category) or pkg.casefold() in seen_pkgs:
            continue
        seen_pkgs.add(pkg.casefold())
        cleaned.append({
            "name": name or pkg.split(".")[-1].title(),
            "package": pkg,
            "compact": _clean_token(name or pkg),
        })
    cleaned.sort(key=lambda x: x["name"].lower())
    with _LOCK:
        if not _memory_consent_enabled():
            return 0
        st = dict(_load_state_unlocked(base_dir))
        if device_name:
            st["device_name"] = device_name
        st["installed_apps"] = cleaned[:600]
        if not _save_state_unlocked(st, base_dir):
            return 0
    return len(cleaned)


def resolve_calibrated_mobile_app(
    query: str,
    base_dir: Optional[Path] = None,
) -> Optional[dict[str, str]]:
    """Resolve a synced phone app only while mobile-memory access is opted in."""
    if not _memory_consent_enabled():
        return None
    q_comp = _clean_token(query)
    if len(q_comp) < 2:
        return None
    with _LOCK:
        if not _memory_consent_enabled():
            return None
        st = _load_state_unlocked(base_dir)
        apps = [
            app for app in list(st.get("installed_apps") or [])
            if isinstance(app, dict)
            and not is_mobile_payment_app(
                app.get("package", ""),
                app.get("name") or app.get("label", ""),
                app.get("category") or app.get("app_category", ""),
            )
        ]
    if not _memory_consent_enabled() or not apps:
        return None

    # Pass 1: exact compact name or exact package match
    for a in apps:
        if a.get("compact") == q_comp or (a.get("package") or "").lower() == query.strip().lower():
            return dict(a)

    # Pass 2: substring match on app label or final package segment
    for a in apps:
        ac = a.get("compact") or ""
        pkg_tail = _clean_token((a.get("package") or "").split(".")[-1])
        if (len(q_comp) >= 3 and (q_comp in ac or (len(ac) >= 3 and ac in q_comp))) or (
            pkg_tail and len(q_comp) >= 4 and q_comp in pkg_tail
        ):
            return dict(a)
    return None


def _sanitize_screen_text(raw_text: str) -> str:
    """Clean UI tree dump into a crisp, privacy-safe human-readable memory note."""
    if not raw_text:
        return ""
    cleaned = _MASKED_PASSWORD_RE.sub("[REDACTED]", raw_text)
    lines: list[str] = []
    seen_line: set[str] = set()
    for ln in cleaned.splitlines():
        s = re.sub(r"\s+", " ", ln).strip(" •-\t\r")
        if len(s) < 2:
            continue
        low = s.lower()
        if low in _BOILERPLATE_UI_NOISE or low in seen_line:
            continue
        seen_line.add(low)
        lines.append(s)
        if len(lines) >= 22:
            break
    joined = " | ".join(lines)
    return joined[:700].strip()


def ingest_mobile_screen_or_vision_memory(
    summary_text: str,
    app_name: str = "",
    kind: str = "screen",
    image_path: str = "",
    persist_lifelong: bool = True,
    base_dir: Optional[Path] = None,
) -> bool:
    """Save a mobile observation only after memory and source-capture opt-ins."""
    source_label = _mobile_memory_source_label(kind)
    if source_label is None or not _mobile_observation_write_allowed(source_label):
        return False
    observation_kind = "camera" if source_label == "mobile_camera" else "screen"
    clean = _sanitize_screen_text(summary_text)
    if len(clean) < 8:
        return False
    low_c = clean.lower()
    if "not enabled" in low_c or "enable accessibility" in low_c or "pair wireless debugging" in low_c:
        return False

    app_lbl = (app_name or "").strip() or "Phone Screen"
    sig_basis = re.sub(r"\b\d{1,2}:\d{2}\b", "", f"{app_lbl.lower()}::{clean.lower()}")
    digest = hashlib.sha1(sig_basis.encode("utf-8", errors="ignore")).hexdigest()[:16]

    now = time.time()
    with _LOCK:
        # Consent may have changed while the source summary was sanitized.
        if not _mobile_observation_write_allowed(source_label):
            return False
        prev_ts = _RECENT_HASHES.get(digest, 0.0)
        if (now - prev_ts) < 45.0:
            return False
        _RECENT_HASHES[digest] = now
        if len(_RECENT_HASHES) > 256:
            cutoff = now - 600.0
            for k in [k for k, ts_v in _RECENT_HASHES.items() if ts_v < cutoff]:
                _RECENT_HASHES.pop(k, None)

        ts_human = datetime.now().strftime("%Y-%m-%d %H:%M")
        mem_key = f"mobile_{observation_kind}_{_clean_token(app_lbl)[:18] or 'view'}_{int(now)}"
        entry = {
            "ts": now,
            "datetime": ts_human,
            "kind": observation_kind,
            "app": app_lbl,
            "summary": clean,
            "image_path": image_path or "",
            "memory_key": mem_key,
        }
        st = dict(_load_state_unlocked(base_dir))
        obs = list(st.get("recent_observations") or [])
        obs.append(entry)
        st["recent_observations"] = obs[-80:]
        # Recheck immediately at the local persistence boundary.
        if not _mobile_observation_write_allowed(source_label):
            _RECENT_HASHES.pop(digest, None)
            return False
        if not _save_state_unlocked(st, base_dir):
            _RECENT_HASHES.pop(digest, None)
            return False

    if (
        persist_lifelong
        and not os.environ.get("SONU_SKIP_LIFELONG_SYNC")
        and _mobile_observation_write_allowed(source_label)
    ):
        try:
            from memory.memory_manager import remember

            mem_val = f"[Mobile {observation_kind.title()} · {app_lbl} · {ts_human}] {clean}"
            remember(mem_key, mem_val[:480], category="notes")
        except Exception:
            pass
    return True


def search_mobile_memories(
    query: str = "",
    limit: int = 8,
    base_dir: Optional[Path] = None,
) -> list[dict[str, Any]]:
    """Search stored mobile observations only while memory access is opted in."""
    if not _memory_consent_enabled():
        return []
    with _LOCK:
        if not _memory_consent_enabled():
            return []
        st = _load_state_unlocked(base_dir)
        obs = list(reversed(st.get("recent_observations") or []))
    if not _memory_consent_enabled() or not obs:
        return []
    q = (query or "").strip().lower()
    if not q:
        return obs[: max(1, limit)]
    tokens = [t for t in re.split(r"\s+", q) if len(t) >= 2]
    scored: list[tuple[int, dict[str, Any]]] = []
    for item in obs:
        hay = f"{item.get('app', '')} {item.get('summary', '')} {item.get('datetime', '')}".lower()
        score = 0
        if q in hay:
            score += 50
        for tk in tokens:
            if tk in hay:
                score += 15
        if score > 0:
            scored.append((score, item))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [it for _, it in scored[: max(1, limit)]]


def format_mobile_memory_for_prompt(
    max_chars: int = 1100,
    base_dir: Optional[Path] = None,
    *,
    limit: int = 6,
    for_provider: bool = False,
) -> str:
    """Format timestamped context; cloud-bound prompts need cloud-memory opt-in."""
    if not _memory_consent_enabled() or (for_provider and not _cloud_memory_consent_enabled()):
        return ""
    with _LOCK:
        if not _memory_consent_enabled() or (for_provider and not _cloud_memory_consent_enabled()):
            return ""
        st = _load_state_unlocked(base_dir)
        apps = [
            app for app in list(st.get("installed_apps") or [])
            if isinstance(app, dict)
            and not is_mobile_payment_app(
                app.get("package", ""),
                app.get("name") or app.get("label", ""),
                app.get("category") or app.get("app_category", ""),
            )
        ]
        try:
            observation_limit = max(0, min(80, int(limit)))
        except (TypeError, ValueError, OverflowError):
            observation_limit = 0
        all_obs = list(st.get("recent_observations") or [])
        obs = all_obs[-observation_limit:] if observation_limit else []
        dev_name = st.get("device_name") or "Paired Android Phone"

    if (
        not _memory_consent_enabled()
        or (for_provider and not _cloud_memory_consent_enabled())
        or (not apps and not obs)
    ):
        return ""
    lines = [f"[PAIRED MOBILE ASSISTANT MEMORY — {dev_name}]"]
    if apps:
        sample_names = ", ".join(a["name"] for a in apps[:40])
        lines.append(f"Phone Apps (last sync; may be stale, {len(apps)} total): {sample_names}")
    if obs:
        lines.append("Stored mobile observations (timestamped historical context, not a live screen view):")
        for item in reversed(obs):
            lines.append(
                f"  • [{item.get('datetime', '')} · {item.get('app', 'Phone')}] {item.get('summary', '')[:160]}"
            )
    if for_provider and not _cloud_memory_consent_enabled():
        return ""
    return "\n".join(lines)[:max_chars]
