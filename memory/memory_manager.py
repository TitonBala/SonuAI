"""
memory_manager.py — SonuAI Hafıza Sistemi
============================================
Düzeltmeler:
  - _MEMORY_EVERY_N_TURNS: 3 → 1 (her turda kontrol)
  - Stage 1 YES/NO check daha geniş kriterlere sahip
  - Extraction prompt daha kapsamlı ve agresif
  - Projeleri, favori şeyleri, arkadaşları daha iyi yakalar
"""
from core.storage.paths import get_memory_dir, get_user_data_dir

import json
import os
import re
from datetime import datetime
from threading import Lock
from pathlib import Path
import sys


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


DEFAULT_BASE_DIR = get_base_dir()
BASE_DIR         = DEFAULT_BASE_DIR
MEMORY_PATH      = get_memory_dir() / "long_term.json"
_lock            = Lock()
MAX_VALUE_LENGTH = 400
_PC_INVENTORY_MEMORY_KEYS = frozenset({
    "pc_calibration_status",
    "pc_installed_apps",
    "pc_key_workspaces",
})


def _pc_inventory_memory_enabled() -> bool:
    try:
        from core.privacy import is_enabled
        return is_enabled("pc_inventory")
    except Exception:
        return False


def _cloud_memory_enabled() -> bool:
    """Require a separate explicit opt-in for memory text sent to providers."""
    try:
        from core.privacy import is_enabled
        return is_enabled("cloud_memory")
    except Exception:
        return False


def _active_scope_name() -> str:
    return str(_SCOPE).strip() if _SCOPE else "global"


def _lifelong_paths() -> tuple[Path, Path | None]:
    from memory.lifelong_engine import (
        import_legacy_sqlite_database,
        migrate_legacy_json_if_needed,
        resolve_active_db_and_vault,
    )
    db_path, backup_dir = resolve_active_db_and_vault(BASE_DIR, MEMORY_PATH, DEFAULT_BASE_DIR)
    import_legacy_sqlite_database(get_memory_dir() / "lifelong_memory.db", db_path)
    try:
        memory_root = get_memory_dir().resolve(strict=False)
        current_path = MEMORY_PATH.resolve(strict=False)
        current_path.relative_to(memory_root)
        legacy_root = get_user_data_dir()
    except (OSError, ValueError):
        # Tests and callers that deliberately redirect MEMORY_PATH stay isolated
        # in their own base directory instead of touching the real user vault.
        legacy_root = BASE_DIR
    migrate_legacy_json_if_needed(db_path, legacy_root, backup_dir)
    return db_path, backup_dir


def backup_lifelong_memory() -> dict:
    """Create a forced, verified local memory snapshot without changing or deleting memory.

    Production backups stay in the existing `.Sonu_AI/backups` vault. Test/temporary
    storage deliberately returns `backup unavailable` rather than escaping its isolation.
    """
    from memory.lifelong_engine import (
        MAX_ROLLING_BACKUPS,
        _LAST_BACKUP_ERROR,
        create_rolling_backup,
    )
    db_path, backup_dir = _lifelong_paths()
    if backup_dir is None:
        return {"ok": False, "error": "Local backup storage is disabled for this temporary/test data root."}
    if not db_path.is_file():
        return {"ok": False, "error": "No saved lifelong-memory database exists yet."}

    snapshot = create_rolling_backup(db_path, backup_dir, force=True)
    if snapshot is None:
        return {
            "ok": False,
            "error": _LAST_BACKUP_ERROR.get(str(db_path), "Snapshot could not be created."),
        }
    try:
        snapshots = sorted(
            Path(backup_dir).glob("lifelong_backup_*.db.gz"),
            key=lambda p: (p.stat().st_mtime, p.name),
            reverse=True,
        )
        return {
            "ok": True,
            "path": str(snapshot),
            "name": snapshot.name,
            "bytes": snapshot.stat().st_size,
            "count": len(snapshots),
            "max_backups": MAX_ROLLING_BACKUPS,
            "verified": True,
        }
    except OSError as exc:
        return {"ok": False, "error": f"Snapshot was written but status could not be read: {exc}"}


def lifelong_memory_backup_status() -> dict:
    """Return metadata for the current rolling-backup set; never restore or delete files."""
    from memory.lifelong_engine import MAX_ROLLING_BACKUPS
    db_path, backup_dir = _lifelong_paths()
    if backup_dir is None:
        return {"ok": False, "error": "Local backup storage is disabled for this temporary/test data root."}
    snapshots = sorted(
        Path(backup_dir).glob("lifelong_backup_*.db.gz"),
        key=lambda p: (p.stat().st_mtime, p.name),
        reverse=True,
    )
    if not snapshots:
        return {"ok": True, "count": 0, "max_backups": MAX_ROLLING_BACKUPS, "latest": ""}
    latest = snapshots[0]
    return {
        "ok": True,
        "count": len(snapshots),
        "max_backups": MAX_ROLLING_BACKUPS,
        "latest": latest.name,
        "bytes": latest.stat().st_size,
        "db_exists": db_path.is_file(),
    }


def force_lifelong_backup_and_gc() -> dict:
    """Snapshot the current vault, run maintenance, and snapshot again if GC changes rows."""
    from memory.lifelong_engine import create_rolling_backup, run_lifelong_gc
    db_path, backup_dir = _lifelong_paths()
    snap = create_rolling_backup(db_path, backup_dir, force=True)
    stats = run_lifelong_gc(db_path, backup_dir)
    if any(int(stats.get(k, 0) or 0) for k in (
        "expired_deleted", "stale_notes_deleted", "distilled_into_chapters"
    )):
        post_gc_snap = create_rolling_backup(db_path, backup_dir, force=True)
        if post_gc_snap is not None:
            snap = post_gc_snap
    stats["backup_path"] = str(snap) if snap else ""
    stats["backup_ok"] = bool(snap)
    return stats

# ── Per-character memory scope ───────────────────────────────────────────────
# Each companion character gets its OWN long_term.json so memories never leak
# between characters.  scope None (default) keeps the legacy single file.
_SCOPE: str | None = None


def set_character_scope(character) -> None:
    """Point load/save at memory/characters/<id>/long_term.json.
    None / "" → back to the legacy memory/long_term.json."""
    global MEMORY_PATH, _SCOPE
    scope = str(character or "").strip()
    if scope and not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", scope):
        raise ValueError("character scope must be a simple identifier")
    _SCOPE = scope or None
    if _SCOPE:
        MEMORY_PATH = get_memory_dir() / "characters" / _SCOPE / "long_term.json"
    else:
        MEMORY_PATH = get_memory_dir() / "long_term.json"


def get_character_scope():
    return _SCOPE


def ensure_character_memory(character, seed: dict | None = None) -> None:
    """Create (if needed) the memory file for `character`, optionally seeding
    identity/preferences into it.  Restores nothing — caller manages scope."""
    if not character:
        return
    set_character_scope(character)
    if seed:
        update_memory(seed)
    else:
        save_memory(load_memory())          # creates the file via save

# Values that look like secrets are never stored — passwords, API keys,
# bearer tokens, credit-card-ish numbers, etc.
# Keys are matched broadly (token/auth/session/cookie/credential as a word);
# values are matched only on high-signal secret shapes to avoid false
# positives like "I booked a session with the dentist".
_SECRET_KEY_RE = re.compile(
    r"(?i)(api[_-]?key|secret|password|passwd|bearer|authorization|"
    r"client[_-]?secret|access[_-]?token|refresh[_-]?token|"
    r"(^|[^a-z])(token|auth|session|cookie|credential|id[_-]?token|"
    r"app[_-]?password|client[_-]?id)([^a-z]|$))"
)
_SECRET_VAL_RE = re.compile(
    r"(?i)(AIza[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z]{16,}|"
    r"AKIA[0-9A-Z]{16}|ghp_[0-9A-Za-z]{20,}|xox[baprs]-[0-9A-Za-z-]{10,}|"
    r"(api[_-]?key|secret|password|bearer|authorization|access[_-]?token)"
    r"[=: ]+[^\s]{6,})"
)


def _empty_memory() -> dict:
    return {
        "identity":      {},
        "preferences":   {},
        "projects":      {},
        "relationships": {},
        "wishes":        {},
        "notes":         {}
    }


def _restore_memory_from_lifelong() -> dict:
    """Rehydrate memory from the lifelong SQLite mirror.

    Used when the JSON mirror is missing OR corrupt — a corrupt file must
    not silently wipe a lifetime of facts that still exist in the DB.
    """
    try:
        from memory.lifelong_engine import load_active_dict_from_db

        db_path, backup_dir = _lifelong_paths()
        restored = load_active_dict_from_db(db_path, _active_scope_name(), backup_dir)
        if isinstance(restored, dict) and any(restored.values()):
            return restored
    except Exception:
        pass
    return {}


def load_memory() -> dict:
    if not MEMORY_PATH.exists():
        # Seamless Lifelong Restore: if the app folder was updated/re-extracted
        # without reinstalling, rehydrate active facts from the lifelong DB.
        restored = _restore_memory_from_lifelong()
        if restored:
            save_memory(restored)
            return restored
        return _empty_memory()

    corrupt = False
    with _lock:
        try:
            data = json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                base = _empty_memory()
                for key in base:
                    if key not in data:
                        data[key] = {}
                return data
            return _empty_memory()
        except Exception as e:
            print(f"[Memory] ⚠️ Load error: {e}")
            corrupt = True
    # Corrupt JSON: try the lifelong DB mirror before giving up (outside
    # _lock — save_memory re-acquires it, and _lock is a plain Lock).
    if corrupt:
        restored = _restore_memory_from_lifelong()
        if restored:
            save_memory(restored)
            return restored
    return _empty_memory()


def _save_memory_file(memory: dict, path: Path) -> bool:
    """Atomically persist one local JSON memory file and report write failure."""
    if not isinstance(memory, dict):
        return False
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _lock:
            tmp.write_text(
                json.dumps(memory, indent=2, ensure_ascii=False),
                encoding="utf-8"
            )
            os.replace(tmp, path)
        return True
    except Exception as exc:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        print(f"[Memory] ⚠️ local persistence failed ({type(exc).__name__})")
        return False


def save_memory(memory: dict) -> bool:
    """Atomically persist the active local JSON mirror and report write failure."""
    return _save_memory_file(memory, MEMORY_PATH)


def _active_and_shared_memory_scopes() -> list[str]:
    """Scopes searched for the active character, including its shared global facts."""
    scopes = [_active_scope_name()]
    if _SCOPE:
        scopes.append("global")
    return list(dict.fromkeys(scopes))


def _active_and_shared_memory_paths() -> list[Path]:
    """JSON mirrors that participate in the active character's memory searches."""
    paths = [Path(MEMORY_PATH)]
    if _SCOPE:
        try:
            memory_root = get_memory_dir()
            expected_active = memory_root / "characters" / str(_SCOPE) / "long_term.json"
            if Path(MEMORY_PATH).resolve(strict=False) == expected_active.resolve(strict=False):
                paths.append(memory_root / "long_term.json")
        except Exception:
            pass
    unique: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        try:
            key = str(Path(path).resolve(strict=False))
        except Exception:
            key = str(path)
        if key not in seen:
            seen.add(key)
            unique.append(Path(path))
    return unique


def _save_memory_path(memory: dict, path: Path) -> bool:
    """Use the public active-file writer when targeting MEMORY_PATH."""
    try:
        if Path(path).resolve(strict=False) == Path(MEMORY_PATH).resolve(strict=False):
            return save_memory(memory)
    except Exception:
        pass
    return _save_memory_file(memory, path)


def _read_memory_file(path: Path) -> tuple[dict, bool]:
    """Read an existing JSON mirror without falling back to SQLite; report corruption."""
    path = Path(path)
    if not path.exists():
        return _empty_memory(), True
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _empty_memory(), False
        for category in _empty_memory():
            data.setdefault(category, {})
        return data, True
    except Exception:
        return _empty_memory(), False


def _truncate_value(val: str, key: str = "") -> str:
    limit = 1600 if key in ("latest_session_context", "active_commitments_summary") else MAX_VALUE_LENGTH
    if isinstance(val, str) and len(val) > limit:
        return val[:limit].rstrip() + "…"
    return val


def _recursive_update(target: dict, updates: dict) -> bool:
    changed = False
    for key, value in updates.items():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue

        if isinstance(value, dict) and "value" not in value:
            if key not in target or not isinstance(target[key], dict):
                target[key] = {}
                changed = True
            if _recursive_update(target[key], value):
                changed = True
        else:
            if isinstance(value, dict) and "value" in value:
                new_val = _truncate_value(str(value["value"]), str(key))
            else:
                new_val = _truncate_value(str(value), str(key))

            if _SECRET_KEY_RE.search(str(key)) or _SECRET_VAL_RE.search(str(value)):
                continue

            entry    = {"value": new_val, "updated": datetime.now().strftime("%Y-%m-%d")}
            existing = target.get(key, {})
            if not isinstance(existing, dict) or existing.get("value") != new_val:
                target[key] = entry
                changed = True

    return changed


def _extract_sanitized_nested(updates: dict) -> dict[str, dict[str, dict]]:
    """Normalize `memory_update` into `{cat: {key: {'value': ...}}}` while stripping secrets."""
    out: dict[str, dict[str, dict]] = {}
    for cat_key, cat_val in (updates or {}).items():
        if not isinstance(cat_val, dict):
            continue
        for k, v in cat_val.items():
            if v is None:
                continue
            raw_v = v.get("value") if isinstance(v, dict) and "value" in v else v
            if isinstance(raw_v, dict):
                continue
            val_s = _truncate_value(str(raw_v).strip())
            if not val_s:
                continue
            if _SECRET_KEY_RE.search(str(k)) or _SECRET_VAL_RE.search(val_s):
                continue
            out.setdefault(str(cat_key), {})[str(k)] = {"value": val_s}
    return out


def update_memory(
    memory_update: dict,
    context_snippet: str = "",
    *,
    persist_status: dict | None = None,
) -> dict:
    """Update memory mirrors and optionally report whether durable storage succeeded.

    Existing callers keep receiving the active memory dict. A caller that must
    report a save result (notably the user-facing `save_memory` tool) can pass a
    mutable `persist_status` mapping; success means a valid fact reached either
    the local JSON mirror or the lifelong SQLite store.
    """
    if persist_status is not None:
        persist_status.clear()
        persist_status.update({
            "local_json": False,
            "lifelong_database": False,
            "persisted": False,
        })
    if not isinstance(memory_update, dict) or not memory_update:
        return load_memory()

    memory = load_memory()
    clean_nested = _extract_sanitized_nested(memory_update)
    # v2.2.0 Contradiction Resolver on JSON layer: remove conflicting synonymous slot keys.
    # Only clean/accepted incoming facts may evict an older alias; otherwise a
    # secret or malformed update could erase a valid fact before being rejected.
    alias_cleanup_changed = False
    try:
        from memory.lifelong_engine import canonicalize_fact_slot
        for cat_k, cat_v in (memory_update or {}).items():
            safe_keys = set(clean_nested.get(str(cat_k), {}))
            if isinstance(cat_v, dict) and isinstance(memory.get(cat_k), dict):
                for new_k in list(cat_v.keys()):
                    if str(new_k) not in safe_keys:
                        continue
                    _, aliases = canonicalize_fact_slot(str(cat_k), str(new_k))
                    if len(aliases) > 1:
                        for old_k in list(memory[cat_k].keys()):
                            old_norm = re.sub(r"[\s\-]+", "_", str(old_k).strip().lower())
                            if old_k != new_k and old_norm in aliases:
                                memory[cat_k].pop(old_k, None)
                                alias_cleanup_changed = True
    except Exception:
        pass
    changed = _recursive_update(memory, memory_update) or alias_cleanup_changed
    json_persisted = bool(MEMORY_PATH.is_file())
    if changed:
        prune_memory(memory)
        json_persisted = save_memory(memory)
        if json_persisted:
            print(f"[Memory] 💾 Saved: {list(memory_update.keys())}")

    # Persist into the lifelong SQLite engine as a second durable local store.
    database_persisted = False
    try:
        if clean_nested:
            from memory.lifelong_engine import upsert_facts_batch
            db_path, backup_dir = _lifelong_paths()
            upsert_facts_batch(
                db_path,
                _active_scope_name(),
                clean_nested,
                backup_dir=backup_dir,
                context_snippet=context_snippet,
            )
            database_persisted = True
    except Exception as e:
        print(f"[Memory] ⚠️ Lifelong DB sync warning: {e}")

    # A filtered secret/malformed update is not a successful save even if an
    # older JSON file already exists. For a valid duplicate, either existing
    # JSON or a successful SQLite upsert is enough to confirm persistence.
    accepted_update = bool(changed or clean_nested)
    if persist_status is not None:
        persist_status.update({
            "local_json": bool(json_persisted),
            "lifelong_database": bool(database_persisted),
            "persisted": bool(accepted_update and (json_persisted or database_persisted)),
        })

    return memory


def prune_memory(memory: dict, cap: int = 40) -> None:
    """Keep long_term.json from growing unboundedly — cap entries per category,
    keeping the most recently updated ones."""
    if not isinstance(memory, dict):
        return
    for cat_name, cat in memory.items():
        if not isinstance(cat, dict):
            continue
        if len(cat) <= cap:
            continue
        newest = sorted(
            cat.items(),
            key=lambda kv: str(kv[1].get("updated", "")) if isinstance(kv[1], dict) else "",
            reverse=True,
        )[:cap]
        memory[cat_name] = dict(newest)
        print(f"[Memory] ✂️ Pruned {cat_name}: kept {cap} most recent entries")


_PERSONAL_FACT_RE = None


def _looks_like_pure_command(user_text: str) -> bool:
    """Fast 0ms local pre-filter so pure operational commands ('হ্যাঁ', 'ভলিউম বাড়াও',
    'open whatsapp', 'pause video') don't burn LLM quota on every turn."""
    global _PERSONAL_FACT_RE
    import re
    u = (user_text or "").strip().lower()
    if len(u) < 7:
        return True
    if _PERSONAL_FACT_RE is None:
        _PERSONAL_FACT_RE = re.compile(
            r"(\bmy\b|\bi am\b|\bi'm\b|\bi like\b|\bi love\b|\bi hate\b|\bi want\b|\bi live\b|"
            r"\bi work\b|\bname is\b|\bbirthday\b|\bfavorite\b|\bfriend\b|\bwife\b|\bhusband\b|"
            r"\bproject\b|\bremember\b|আমার|আমি|ভালোবাসি|পছন্দ|নাম|বাড়ি|থাকি|কাজ করি|বন্ধু|জন্মদিন|মনে রেখো|"
            r"मेरा|मेरी|मेरे|मैं|मुझे|पसंद|प्यार|नाम|घर|रहता|रहती|काम|दोस्त|जन्मदिन|याद)",
            re.IGNORECASE,
        )
    if _PERSONAL_FACT_RE.search(u):
        return False
    if len(u.split()) <= 6:
        return True
    return False


def should_extract_memory(user_text: str, assistant_text: str, api_key: str) -> bool:
    """
    Stage 1: Hızlı YES/NO kontrolü.
    Öncekinden daha geniş kriterler — favori şeyler, projeler, arkadaşlar da dahil.
    """
    if not _cloud_memory_enabled():
        return False
    try:
        if _looks_like_pure_command(user_text):
            return False
        # Dual-provider: when agent-brain = Grok, use it for this check;
        # on any failure fall through to the Google path below (zero-harm).
        try:
            from providers import route
            if route("agent_text") == "groq":
                from providers import grok_chat  # Groq-backed
                _combined0 = f"User: {user_text[:300]}\nSonuAI: {assistant_text[:200]}"
                _prompt0 = (
                    "Does this conversation contain ANY of the following?\n"
                    "- Personal facts (name, age, city, job, birthday, nationality)\n"
                    "- Preferences or favorites\n"
                    "- Active projects or goals\n"
                    "- People in the user's life\n"
                    "- Future plans\n"
                    "- Any other fact worth remembering long-term\n\n"
                    "Reply only YES or NO.\n\nConversation:\n" + _combined0
                )
                if not _cloud_memory_enabled():
                    return False
                _r = grok_chat(_prompt0, timeout=30.0)
                return "YES" in (_r.text or "").upper()
        except Exception:
            pass

        from api_keys import generate_with_retry

        # Her iki tarafı da gönder — SonuAI'nin söyledikleri de bilgi içerebilir
        combined = f"User: {user_text[:300]}\nSonuAI: {assistant_text[:200]}"

        prompt = (
            "Does this conversation contain ANY of the following?\n"
            "- Personal facts (name, age, city, job, birthday, nationality)\n"
            "- Preferences or favorites (food, color, music, sport, game, film, book, etc.)\n"
            "- Active projects or goals the user is working on\n"
            "- People in the user's life (friends, family, partner, colleagues)\n"
            "- Things the user wants to do or buy in the future\n"
            "- Any other fact worth remembering long-term\n\n"
            "Reply only YES or NO.\n\nConversation:\n"
            f"{combined}"
        )
        if not _cloud_memory_enabled():
            return False
        check = generate_with_retry("gemini-2.5-flash-lite", prompt)
        return "YES" in (check.text or "").upper()
    except Exception:
        return False


def extract_memory(user_text: str, assistant_text: str, api_key: str) -> dict:
    """
    Stage 2: Detaylı çıkarım. Her iki tarafı da analiz eder.
    """
    if not _cloud_memory_enabled():
        return {}
    try:
        # Dual-provider: Grok first when routed; any failure → Google path.
        try:
            from providers import route
            if route("agent_text") == "groq":
                from providers import grok_chat  # Groq-backed
                _combined1 = f"User: {user_text[:500]}\nSonuAI: {assistant_text[:300]}"
                _prompt1 = (
                    "Extract ALL memorable personal facts from this conversation. "
                    "Any language. Return ONLY valid JSON. Use {} if nothing.\n\n"
                    "Categories: identity, preferences, projects, relationships, "
                    "wishes, notes. Use concise English values.\n\nConversation:\n"
                    + _combined1
                )
                if not _cloud_memory_enabled():
                    return {}
                _r1 = grok_chat(_prompt1, timeout=45.0)
                import json as _json
                try:
                    _txt = (_r1.text or "").strip()
                    _txt = _txt[_txt.find("{"): _txt.rfind("}") + 1] if "{" in _txt else "{}"
                    _parsed = _json.loads(_txt)
                    if isinstance(_parsed, dict):
                        return _parsed
                except Exception:
                    pass  # fall through to Google
        except Exception:
            pass

        from api_keys import generate_with_retry

        combined = f"User: {user_text[:500]}\nSonuAI: {assistant_text[:300]}"

        prompt = (
            "Extract ALL memorable personal facts from this conversation. Any language.\n"
            "Return ONLY valid JSON. Use {} if truly nothing is worth saving.\n\n"
            "Category guide:\n"
            "  identity      → name, age, birthday, city, country, job, school, nationality, language\n"
            "  preferences   → ANY favorite or preferred thing:\n"
            "                  favorite_food, favorite_color, favorite_music, favorite_film,\n"
            "                  favorite_game, favorite_sport, favorite_book, favorite_artist,\n"
            "                  favorite_country, hobbies, interests, dislikes, etc.\n"
            "  projects      → projects being built, ongoing work, goals, ideas in progress\n"
            "                  (e.g. sonuai: 'Building a personal AI assistant')\n"
            "  relationships → people mentioned: friends, family, partner, colleagues\n"
            "                  (e.g. best_friend_ali: 'Best friend, met in university')\n"
            "  wishes        → future plans, things to buy, travel plans, dreams\n"
            "  notes         → anything else worth remembering (habits, schedule, etc.)\n\n"
            "IMPORTANT:\n"
            "- Be LIBERAL: if something MIGHT be worth remembering, include it.\n"
            "- Extract from BOTH user and SonuAI turns.\n"
            "- Skip: weather, reminders, search results, one-time commands.\n"
            "- Use concise English values regardless of conversation language.\n\n"
            "Format:\n"
            '{"identity":{"name":{"value":"Ali"}},\n'
            ' "preferences":{"favorite_color":{"value":"blue"}, "hobby":{"value":"gaming"}},\n'
            ' "projects":{"sonuai":{"value":"Personal AI assistant on Windows"}},\n'
            ' "relationships":{"friend_yusuf":{"value":"close friend"}},\n'
            ' "wishes":{"buy_guitar":{"value":"wants an acoustic guitar"}},\n'
            ' "notes":{"works_at_night":{"value":"usually active late at night"}}}\n\n'
            f"Conversation:\n{combined}\n\nJSON:"
        )

        if not _cloud_memory_enabled():
            return {}
        resp = generate_with_retry("gemini-2.5-flash-lite", prompt)
        raw = (resp.text or "").strip()

        import re
        raw = re.sub(r"```(?:json)?", "", raw).strip().rstrip("`").strip()
        if not raw or raw == "{}":
            return {}

        return json.loads(raw)

    except json.JSONDecodeError:
        return {}
    except Exception as e:
        if "429" not in str(e):
            print(f"[Memory] ⚠️ Extract failed: {e}")
        return {}


# ── Local (rule-based, zero-network) fact extraction — v3.2.4 ───────────
# Offline turns cannot use the provider extractor above (it needs the
# network + cloud consent). These conservative bn/hi/en patterns pull
# only clearly-stated personal facts out of the USER's own words and
# return the exact {category: {key: {"value": ...}}} shape the online
# path persists via update_memory (which also strips secrets). Anything
# ambiguous is skipped — the rolling log plus the reconnect backfill
# (provider extraction, main._drain_offline_fact_backfill) remain the
# safety net for everything else. Values stay verbatim in the user's
# own script, exactly like the explicit "মনে রাখো" store.

_LOCAL_DIGIT_TRANS = str.maketrans(
    "০১২৩৪৫৬৭৮৯०१२३४५६७८९", "01234567890123456789")
_LOCAL_Q_TOKENS = {
    "কী", "কি", "কে", "কেন", "কখন", "কোথায়", "কোন", "কীভাবে",
    "क्या", "कौन", "कहाँ", "कब", "कैसे", "क्यों", "कौनसा", "कौनसी",
    "who", "what", "where", "when", "why", "which", "how",
}
_LOCAL_TAIL_TOKENS = {
    "মনে", "রাখো", "রেখো", "রাখিস", "হলো", "হয়", "হবে",
    "याद", "रखो", "रखना", "रखिए", "है", "हूँ", "हों", "होगा",
    "remember", "it", "this", "that", "please", "now", "currently",
    "today", "just", "also",
}
# v3.2.5 re-verification fix: a captured value ENDS at the first
# conjunction/pronoun boundary. Spoken multi-fact utterances ("I live
# in Dhaka and I work as a teacher", "আমার প্রিয় রঙ নীল আমার পছন্দ")
# otherwise swallowed the rest of the sentence into the fact value.
_LOCAL_CUT_TOKENS = {
    "and", "ও", "और", "এবং",
    "আমার", "मेरा", "मेरी", "my", "আমি", "मैं", "i",
}
_LOCAL_FAV_BN = {"রঙ": "favorite_color", "খাবার": "favorite_food",
                 "গান": "favorite_music", "সিনেমা": "favorite_film",
                 "খেলা": "favorite_game", "বই": "favorite_book",
                 "দেশ": "favorite_country"}
_LOCAL_FAV_EN = {"color": "favorite_color", "colour": "favorite_color",
                 "food": "favorite_food", "music": "favorite_music",
                 "song": "favorite_music", "movie": "favorite_film",
                 "film": "favorite_film", "game": "favorite_game",
                 "sport": "favorite_sport", "book": "favorite_book",
                 "country": "favorite_country"}
_LOCAL_FAV_HI = {"रंग": "favorite_color", "खाना": "favorite_food",
                 "गाना": "favorite_music", "फिल्म": "favorite_film",
                 "खेल": "favorite_game", "किताब": "favorite_book",
                 "देश": "favorite_country"}


def _local_clean_capture(raw: str) -> str:
    """Trim punctuation; cut at the first conjunction/pronoun boundary;
    then drop trailing store-command tail tokens."""
    s = " ".join(str(raw or "").split()).strip(" :—-।.!?,;")
    toks = s.split()
    for _i, _tok in enumerate(toks):
        if _i > 0 and _tok.strip(" :—-।.!?,;").lower() in _LOCAL_CUT_TOKENS:
            toks = toks[:_i]
            break
    while len(toks) > 1 and toks[-1].strip(" :—-।.!?,;").lower() in _LOCAL_TAIL_TOKENS:
        toks.pop()
    s = " ".join(toks).strip(" :—-।.!?,;")
    return s[:80].strip()


def _local_put(out: dict, category: str, key: str, raw: str) -> None:
    val = _local_clean_capture(raw)
    if not val or len(val) < 2:
        return
    first = val.split()[0].strip(" :—-।.!?,;").lower()
    if first in _LOCAL_Q_TOKENS:
        return  # it was a question ("আমার নাম কী?"), not a statement
    if _SECRET_KEY_RE.search(str(key)) or _SECRET_VAL_RE.search(val):
        return
    out.setdefault(category, {})[key] = {"value": val}


def _local_age(out: dict, raw_digits: str) -> None:
    try:
        digits = re.sub(r"\D", "", str(raw_digits or "").translate(_LOCAL_DIGIT_TRANS))
        n = int(digits) if digits else 0
    except Exception:
        return
    if 1 <= n <= 120:
        out.setdefault("identity", {})["age"] = {"value": str(n)}


def extract_facts_locally(user_text: str) -> dict:
    """Rule-based offline fact extraction from ONE user utterance.

    Returns the same `{category: {key: {"value": ...}}}` shape as
    `extract_memory`, or {} when nothing clear was stated. Pure regex —
    never raises, never touches the network or disk; the caller
    persists via `update_memory` (secret-stripping). Only the USER's
    words are scanned: Sonu's own sentences ("আমার নাম Sonu AI") must
    never become user facts.
    """
    out: dict = {}
    try:
        t = str(user_text or "")
        if len(t.strip()) < 4:
            return out
        low = t.lower()
        m = None
        # identity/name — bn / hi / en (1-2 tokens, question-guarded)
        m = re.search(r"আমার\s+নাম\s+(?:হলো\s+)?([^\s।.!?,;]{2,40}(?:\s+[^\s।.!?,;]{2,40})?)", t)
        if m:
            _local_put(out, "identity", "name", m.group(1))
        m = re.search(r"मेरा\s+नाम\s+([^\s।.!?,;]{2,40}(?:\s+[^\s।.!?,;]{2,40})?)", t)
        if m:
            _local_put(out, "identity", "name", m.group(1))
        m = re.search(r"\bmy\s+name\s+is\s+([A-Za-z][A-Za-z'\-]*(?:\s+[A-Za-z][A-Za-z'\-]*)?)", t, re.I)
        if m:
            _local_put(out, "identity", "name", m.group(1))
        # identity/age — bn (বাংলা digits) / hi (देवनागरी) / en
        m = re.search(r"আমার\s+বয়স\s+([০-৯0-9]+)", t) or re.search(r"(?:मेरी|मेरा)\s+उम्र\s+([०-९0-9]+)", t)
        if m:
            _local_age(out, m.group(1))
        m = re.search(r"\b(?:i\s+am|i'm)\s+([0-9]{1,3})\s+years?\s+old\b", low) or re.search(r"\bmy\s+age\s+is\s+([0-9]{1,3})\b", low)
        if m:
            _local_age(out, m.group(1))
        # identity/city — only unambiguous home statements
        m = re.search(r"আমার\s+(?:বাড়ি|বাসা|বাসস্থান)\s+([^\s।.!?,;]{2,40})", t)
        if m:
            _local_put(out, "identity", "city", m.group(1))
        m = re.search(r"मैं\s+([^\s।.!?,;]{2,40})\s+में\s+(?:रहता|रहती|रहते)", t)
        if m:
            _local_put(out, "identity", "city", m.group(1))
        m = re.search(r"\bi\s+live\s+in\s+([A-Za-z][A-Za-z ]{1,40}?)(?:\s*(?:[.,;]|$))", t, re.I)
        if m:
            _local_put(out, "identity", "city", m.group(1))
        # identity/birthday
        m = re.search(r"আমার\s+জন্মদিন\s+([^\s।.!?,;]{1,40}(?:\s+[^\s।.!?,;]{1,40})?)", t)
        if m:
            _local_put(out, "identity", "birthday", m.group(1))
        m = re.search(r"(?:मेरा|मेरी)\s+जन्मदिन\s+([^\s।.!?,;]{1,40}(?:\s+[^\s।.!?,;]{1,40})?)", t)
        if m:
            _local_put(out, "identity", "birthday", m.group(1))
        m = re.search(r"\bmy\s+birthday\s+is\s+([^.,;]{2,40})", t, re.I)
        if m:
            _local_put(out, "identity", "birthday", m.group(1))
        # identity/job — narrow forms only
        m = re.search(r"আমার\s+পেশা\s+([^\s।.!?,;]{2,40}(?:\s+[^\s।.!?,;]{2,40})?)", t)
        if m:
            _local_put(out, "identity", "job", m.group(1))
        m = re.search(r"\bi\s+work\s+as\s+(?:an?\s+)?([^.,;]{2,40})", t, re.I)
        if m:
            _local_put(out, "identity", "job", m.group(1))
        # preferences/favorite_* — bn / hi / en noun maps
        m = re.search(r"আমার\s+(?:প্রিয়|পছন্দের)\s+(রঙ|খাবার|গান|সিনেমা|খেলা|বই|দেশ)\s+([^\s।.!?,;]{1,40}(?:\s+[^\s।.!?,;]{1,40})?)", t)
        if m and m.group(1) in _LOCAL_FAV_BN:
            _local_put(out, "preferences", _LOCAL_FAV_BN[m.group(1)], m.group(2))
        m = re.search(r"(?:मेरा|मेरी)\s+पसंदीदा\s+(रंग|खाना|गाना|फिल्म|खेल|किताब|देश)\s+([^\s।.!?,;]{1,40}(?:\s+[^\s।.!?,;]{1,40})?)", t)
        if m and m.group(1) in _LOCAL_FAV_HI:
            _local_put(out, "preferences", _LOCAL_FAV_HI[m.group(1)], m.group(2))
        m = re.search(r"\bmy\s+favou?rite\s+(color|colour|food|music|song|movie|film|game|sport|book|country)\s+is\s+([^.,;]{1,40})", t, re.I)
        if m:
            _key = _LOCAL_FAV_EN.get(m.group(1).lower())
            if _key:
                _local_put(out, "preferences", _key, m.group(2))
    except Exception:
        return out
    return out


def format_memory_for_prompt(
    memory: dict | None,
    *,
    for_provider: bool = False,
) -> str:
    """Format local facts; require the separate cloud opt-in for provider prompts."""
    if for_provider and not _cloud_memory_enabled():
        return ""
    if not memory:
        return ""

    lines = []

    identity  = memory.get("identity", {})
    id_fields = ["name", "age", "birthday", "city", "job", "language", "school", "nationality"]
    for field in id_fields:
        entry = identity.get(field)
        if entry:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                lines.append(f"{field.title()}: {val}")
    for key, entry in identity.items():
        if key in id_fields:
            continue
        val = entry.get("value") if isinstance(entry, dict) else entry
        if val:
            lines.append(f"{key.replace('_', ' ').title()}: {val}")

    prefs = memory.get("preferences", {})
    if prefs:
        lines.append("")
        lines.append("Preferences:")
        for key, entry in list(prefs.items())[:15]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                lines.append(f"  - {key.replace('_', ' ').title()}: {val}")

    projects = memory.get("projects", {})
    if projects:
        lines.append("")
        lines.append("Active Projects / Goals:")
        for key, entry in list(projects.items())[:8]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                lines.append(f"  - {key.replace('_', ' ').title()}: {val}")

    rels = memory.get("relationships", {})
    if rels:
        lines.append("")
        lines.append("People in their life:")
        for key, entry in list(rels.items())[:10]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                lines.append(f"  - {key.replace('_', ' ').title()}: {val}")

    wishes = memory.get("wishes", {})
    if wishes:
        lines.append("")
        lines.append("Wishes / Plans / Wants:")
        for key, entry in list(wishes.items())[:8]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                lines.append(f"  - {key.replace('_', ' ').title()}: {val}")

    notes = memory.get("notes", {})
    if notes and not _pc_inventory_memory_enabled():
        notes = {
            key: entry for key, entry in notes.items()
            if str(key) not in _PC_INVENTORY_MEMORY_KEYS
        }
    if notes:
        lines.append("")
        lines.append("Other notes:")
        for key, entry in list(notes.items())[:8]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                lines.append(f"  - {key}: {val}")

    # Layer 4 Continuity: Inject recent Monthly Life Chapters (`YYYY-MM`) from Lifelong Engine
    try:
        from memory.lifelong_engine import get_recent_monthly_chapters
        db_path, _ = _lifelong_paths()
        scopes = [_active_scope_name(), "global"] if _SCOPE else ["global"]
        chapters = get_recent_monthly_chapters(db_path, scopes, limit=3)
        if chapters:
            lines.append("")
            lines.append("Past Monthly Life Chapters (6-12 Month Continuity):")
            for ch_line in chapters:
                lines.append(f"  - {ch_line}")
    except Exception:
        pass

    if not lines:
        return ""

    header = "[WHAT YOU KNOW ABOUT THIS PERSON — use naturally, never recite like a list]\n"
    result = header + "\n".join(lines)
    if len(result) > 2400:
        result = result[:2397] + "…"

    if for_provider and not _cloud_memory_enabled():
        return ""
    return result + "\n"


def remember(key: str, value: str, category: str = "notes") -> str:
    valid = {"identity", "preferences", "projects", "relationships", "wishes", "notes"}
    category = str(category or "notes").strip().lower()
    if category not in valid:
        category = "notes"
    key = str(key or "").strip()
    value = str(value or "").strip()
    if not key or not value:
        return "Please provide both a memory key and value."
    if _SECRET_KEY_RE.search(key) or _SECRET_VAL_RE.search(value):
        return "I can't store that — it looks like a secret (password or key)."
    persistence: dict[str, bool] = {}
    update_memory({category: {key: {"value": value}}}, persist_status=persistence)
    if not persistence.get("persisted"):
        return "I couldn't confirm that memory was saved locally; please check storage and retry."
    return f"Remembered: {category}/{key} = {value}"


def forget(key: str, category: str = "notes") -> str:
    """Forget a fact from the active character and shared global memory stores."""
    key = str(key or "").strip()
    category = str(category or "notes").strip().lower() or "notes"
    if not key:
        return "Please specify the memory key to forget."

    removed_db = 0
    removed_mobile = 0
    json_changed = False
    mobile_delete_failed = False
    database_delete_failed = False
    json_delete_failed = False
    if category == "notes":
        try:
            from core.mobile.mobile_memory_ingestor import forget_mobile_memory
            removed_mobile = forget_mobile_memory(key)
        except Exception:
            mobile_delete_failed = True

    try:
        from memory.lifelong_engine import delete_fact_from_db
        db_path, backup_dir = _lifelong_paths()
        for scope in _active_and_shared_memory_scopes():
            try:
                removed_db += delete_fact_from_db(db_path, scope, category, key, backup_dir)
            except Exception:
                database_delete_failed = True
    except Exception:
        database_delete_failed = True

    for path in _active_and_shared_memory_paths():
        if not path.exists():
            continue
        file_memory, readable = _read_memory_file(path)
        if not readable:
            json_delete_failed = True
            continue
        json_category_key = next(
            (name for name in file_memory if str(name).strip().lower() == category), None
        )
        cat = file_memory.get(json_category_key, {}) if json_category_key is not None else {}
        if isinstance(cat, dict) and key in cat:
            cat.pop(key, None)
            file_memory[json_category_key] = cat
            json_changed = True
            if not _save_memory_path(file_memory, path):
                json_delete_failed = True

    failures = []
    if mobile_delete_failed:
        failures.append("the local mobile-observation store")
    if database_delete_failed:
        failures.append("the lifelong-memory database or its recovery snapshots")
    if json_delete_failed:
        failures.append("a local memory file")
    if failures:
        stores = ", ".join(failures)
        return (
            f"Could not confirm deletion of {category}/{key} from {stores}; "
            "some local copies may remain. Please retry."
        )

    if json_changed or removed_db > 0 or removed_mobile > 0:
        return f"Forgotten: {category}/{key}"
    return f"Not found: {category}/{key}"


_MEMORY_QUERY_ALIASES = {
    "name": ("name", "user_name", "username", "নাম", "नाम"),
    "নাম": ("name", "user_name", "নাম"),
    "नाम": ("name", "user_name", "नाम"),
    "birthday": ("birthday", "birth_date", "dob", "জন্মদিন", "जन्मदिन"),
    "জন্মদিন": ("birthday", "birth_date", "dob", "জন্মদিন"),
    "जन्मदिन": ("birthday", "birth_date", "dob", "जन्मदिन"),
    "age": ("age", "বয়স", "বয়স", "उम्र"),
    "বয়স": ("age", "বয়স", "বয়স"),
    "उम्र": ("age", "उम्र"),
    "city": ("city", "location", "hometown", "শহর", "शहर"),
    "শহর": ("city", "location", "শহর"),
    "शहर": ("city", "location", "शहर"),
    "language": ("language", "ভাষা", "भाषा"),
    "job": ("job", "occupation", "work", "পেশা", "কাজ"),
}



def merged_memory_for_prompt() -> dict:
    """Prompt-ready memory (v3.2.4, master-plan P3.2): the ACTIVE
    character's facts always win, the shared global scope's JSON
    mirror fills the gaps, and `user_profile` identity fills the rest.

    Tool search already merged active + global + profile
    (`_collect_memory_sources` / `search_memory`), but the system
    prompt was built from the active file alone — facts saved under
    another character (or the legacy global file) were invisible to
    the model until searched for. This is that same union, for the
    prompt. Never raises; returns the active memory on any failure.
    """
    try:
        merged = load_memory() or {}
    except Exception:
        return {}
    if not isinstance(merged, dict):
        return {}
    try:
        if _SCOPE:
            try:
                gdata, ok = _read_memory_file(get_memory_dir() / "long_term.json")
                if ok and isinstance(gdata, dict):
                    for cat, entries in gdata.items():
                        if not isinstance(entries, dict):
                            continue
                        target = merged.setdefault(str(cat), {})
                        if not isinstance(target, dict):
                            continue
                        for k, v in entries.items():
                            target.setdefault(k, v)
            except Exception:
                pass
        try:
            import user_profile as _up

            prof = _up.load_profile() or {}
            u_obj = prof.get("user") if isinstance(prof.get("user"), dict) else {}
            ident = merged.setdefault("identity", {})
            if isinstance(ident, dict):
                for fld in ("name", "age", "birthday", "city", "job", "email", "language"):
                    if fld in ident:
                        continue
                    v = str(u_obj.get(fld) or prof.get(fld) or "").strip()
                    if v:
                        ident[fld] = {"value": v}
        except Exception:
            pass
    except Exception:
        pass
    return merged


def _collect_memory_sources() -> list[dict]:
    """Gather active character memory, global `memory/long_term.json`, and `config/profile.json`
    so `recall_memory('name')` ALWAYS remembers user='Titon' and profile details across characters!"""
    sources: list[dict] = [load_memory()]

    # 2. Global `memory/long_term.json` when character scope is active
    global_path = get_memory_dir() / "long_term.json"
    if _SCOPE and global_path.exists():
        try:
            g_data = json.loads(global_path.read_text(encoding="utf-8"))
            if isinstance(g_data, dict):
                sources.append(g_data)
        except Exception:
            pass

    # 3. User profile (`config/profile.json` via `user_profile`)
    try:
        import user_profile as _up
        prof = _up.load_profile() or {}
        u_obj = prof.get("user") if isinstance(prof.get("user"), dict) else {}
        prof_id: dict[str, str] = {}
        for fld in ("name", "age", "birthday", "city", "job", "email"):
            v = str(u_obj.get(fld) or prof.get(fld) or "").strip()
            if v:
                prof_id[fld] = v
        if prof.get("language"):
            prof_id.setdefault("language", str(prof["language"]))
        if prof_id:
            sources.append({"identity": prof_id})
    except Exception:
        pass

    return sources


def search_memory(query: str, category: str = "") -> str:
    """4-Layer Hybrid Lifelong Memory Search (`v1.9.5`):
    Combines SQLite FTS5 + Cloud Semantic Embedding + Trilingual Concept Synonym Graph
    + Natural Timeline Window (`৬ মাস আগে` / `last month` / `গত বছর`) + Historical Fact Versioning
    + `user_profile` Core Soul Identity."""
    if not query or not query.strip():
        return ""
    q = query.lower().strip()
    search_terms = list(dict.fromkeys([q, *_MEMORY_QUERY_ALIASES.get(q, ())]))
    pc_inventory_enabled = _pc_inventory_memory_enabled()

    findings: list[str] = []
    seen_pairs: set[str] = set()

    # 1. Search 4-Layer Lifelong SQLite Engine (Active + Timeline + Historical Versions + Monthly Chapters)
    try:
        from memory.lifelong_engine import search_lifelong_memory
        db_path, backup_dir = _lifelong_paths()
        scopes = list(dict.fromkeys([_active_scope_name(), "global"])) if _SCOPE else ["global"]
        db_hits = search_lifelong_memory(
            db_path,
            scopes,
            query,
            category=category,
            backup_dir=backup_dir,
            top_k=8,
            use_cloud_embedding=_cloud_memory_enabled(),
        )
        if not pc_inventory_enabled:
            db_hits = [
                hit for hit in db_hits
                if not any(f"notes/{key}" in str(hit) for key in _PC_INVENTORY_MEMORY_KEYS)
            ]
        for hit in db_hits:
            norm_h = re.sub(r"\s*\[Earlier on [^\]]+\]|\s*\(\d{4}-\d{2}-\d{2}\)", "", hit).lower().strip()
            if norm_h not in seen_pairs:
                seen_pairs.add(norm_h)
                findings.append(hit)
    except Exception:
        pass

    # 2. Also check in-memory / JSON / `user_profile` sources (ensures 0ms Core Identity & test compatibility)
    try:
        from memory.lifelong_engine import _expand_semantic_terms
        expanded = _expand_semantic_terms(query)
        for term in expanded:
            if len(term) >= 2 and term not in search_terms:
                search_terms.append(term)
    except Exception:
        pass

    for mem_src in _collect_memory_sources():
        if not isinstance(mem_src, dict):
            continue
        for cat_name, cat in mem_src.items():
            if category and cat_name != category:
                continue
            if not isinstance(cat, dict):
                continue
            for key, entry in cat.items():
                if (
                    not pc_inventory_enabled
                    and cat_name == "notes"
                    and str(key) in _PC_INVENTORY_MEMORY_KEYS
                ):
                    continue
                val = entry.get("value") if isinstance(entry, dict) else entry
                if val is None or str(val).strip() == "":
                    continue
                val_s = str(val).strip()
                key_s = str(key).replace("_", " ").lower()
                if any(term in key_s or term in val_s.lower() for term in search_terms):
                    dedup_k = f"{cat_name}/{str(key).lower()}: {val_s.lower()}"
                    if dedup_k not in seen_pairs:
                        seen_pairs.add(dedup_k)
                        findings.append(f"{cat_name}/{key}: {val_s}")

    if not findings:
        return f"I don't have anything saved matching '{query}', sir."
    if len(findings) > 8:
        findings = findings[:8]
    return "I remember: " + "; ".join(findings)


# Alias — eski import'larla uyumluluk için
forget_memory = forget


def clear_memory(category: str = "") -> str:
    """Clear the active character's and shared global memory across local stores."""
    memory = load_memory()
    cat = str(category or "").strip().lower()
    json_paths = _active_and_shared_memory_paths()
    file_memories: dict[Path, dict] = {}
    json_read_failed = False
    for path in json_paths:
        if not path.exists():
            continue
        data, readable = _read_memory_file(path)
        if not readable:
            json_read_failed = True
        else:
            file_memories[path] = data

    mobile_counts = {"observations": 0, "apps": 0, "persisted": True}
    if not cat or cat == "notes":
        try:
            from core.mobile.mobile_memory_ingestor import clear_mobile_memory
            mobile_counts = clear_mobile_memory(include_installed_apps=not cat)
        except Exception:
            mobile_counts = {"observations": 0, "apps": 0, "persisted": False}
    mobile_clear_failed = not bool(mobile_counts.get("persisted", True))

    scopes = _active_and_shared_memory_scopes()
    database_clear_failed = False
    removed_db = 0
    should_clear_category = not cat or bool(mobile_counts.get("observations", 0)) or any(
        any(str(name).strip().lower() == cat for name in data)
        for data in file_memories.values()
    )
    try:
        from memory.lifelong_engine import clear_scope_in_db, has_category_in_db
        db_path, backup_dir = _lifelong_paths()
        for scope in scopes:
            if cat and not should_clear_category:
                try:
                    should_clear_category = has_category_in_db(
                        db_path, scope, cat, backup_dir
                    )
                except Exception:
                    database_clear_failed = True
            if should_clear_category:
                try:
                    removed_db += clear_scope_in_db(
                        db_path, scope, category=cat, backup_dir=backup_dir
                    )
                except Exception:
                    database_clear_failed = True
    except Exception:
        database_clear_failed = True

    if cat:
        if not should_clear_category:
            if database_clear_failed or json_read_failed:
                stores = []
                if database_clear_failed:
                    stores.append("the lifelong-memory database")
                if json_read_failed:
                    stores.append("a local memory file")
                return (
                    f"Could not verify whether category '{cat}' exists in {', '.join(stores)}; "
                    "no complete deletion was confirmed. Please retry."
                )
            categories = set(memory)
            for data in file_memories.values():
                categories.update(data)
            return f"Category '{cat}' not found. Categories: " + ", ".join(sorted(categories))

        json_changed = False
        json_clear_failed = json_read_failed
        for path, data in file_memories.items():
            json_category_key = next(
                (name for name in data if str(name).strip().lower() == cat), None
            )
            if json_category_key is None:
                continue
            data[json_category_key] = {}
            json_changed = True
            if not _save_memory_path(data, path):
                json_clear_failed = True
        failures = []
        if mobile_clear_failed:
            failures.append("the local mobile-observation store")
        if database_clear_failed:
            failures.append("the lifelong-memory database or its recovery snapshots")
        if json_clear_failed:
            failures.append("a local memory file")
        if failures:
            return (
                f"Could not confirm clearing '{cat}' from {', '.join(failures)}; "
                "some local copies may remain. Please retry."
            )
        if mobile_counts["observations"]:
            return f"Cleared '{cat}' memory and {mobile_counts['observations']} mobile observation(s)."
        if removed_db and not json_changed:
            return f"Cleared '{cat}' memory from the lifelong-memory database."
        return f"Cleared '{cat}' memory."

    json_clear_failed = False
    for path in json_paths:
        # Preserve the existing behavior of creating the active memory file,
        # but don't create an unused shared file that never existed.
        if not path.exists() and path != Path(MEMORY_PATH):
            continue
        if not _save_memory_path(_empty_memory(), path):
            json_clear_failed = True
    details = []
    if mobile_counts["observations"]:
        details.append(f"{mobile_counts['observations']} mobile observation(s)")
    if mobile_counts["apps"]:
        details.append(f"{mobile_counts['apps']} cached phone app(s)")
    suffix = f" Removed {', '.join(details)}." if details else ""
    failures = []
    if mobile_clear_failed:
        failures.append("the local mobile-observation/app store")
    if database_clear_failed:
        failures.append("the lifelong-memory database or its recovery snapshots")
    if json_clear_failed:
        failures.append("a local memory file")
    if failures:
        return (
            f"Could not confirm complete memory deletion from {', '.join(failures)}; "
            "some local copies may remain. Please retry."
        )
    return "All memory cleared." + suffix