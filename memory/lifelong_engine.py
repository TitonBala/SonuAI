"""memory/lifelong_engine.py — Zero-Bloat 4-Layer Lifelong Memory Engine for SonuAI.

Designed for 6-month to multi-year continuous companionship with ZERO local LLM weights
and ZERO heavy vector-DB dependencies (uses built-in Python `sqlite3` FTS5 + `gzip` + `array`):

  Layer 1 — Core Identity Soul Pin (`pinned = 1`, `importance = 10`):
      Permanent identity & close-relationship facts that never expire and load in 0ms.
  Layer 2 — Episodic Timeline & Temporal Fact Versioning (`SQLite WAL + FTS5`):
      Stores timestamps (`created_at`, `updated_at`), character scope, importance (1..10),
      and preserves up to 2 prior historical versions (`is_active = 0`) when preferences
      or habits evolve over months ("before vs now").
  Layer 3 — Hybrid Trilingual Semantic Recall (`Cloud Gemini Embedding + FTS5 + Concept Graph`):
      Combines optional 256-dim float32 Matryoshka vectors (`gemini-embedding-001`, 1 KB/fact)
      with SQLite BM25 and a built-in Bangla/Banglish/Hindi/English Concept Synonym Graph.
  Layer 4 — Self-Cleaning Garbage Collector, Monthly Chapter Compactor & Hidden `C:\\.Sonu_AI` Vault:
      • Strictly anchors vault & rolling backups on `C:` drive inside hidden `.Sonu_AI` folder
        (`C:\\Users\\<User>\\.Sonu_AI` on Windows — NEVER `D:` or any non-`C:` drive!).
      • Automatically prunes transient/ephemeral clutter, distills >90-day minor notes into
        compact `YYYY-MM` Monthly Chapters, compacts SQLite pages, and auto-deletes old backups
        beyond `MAX_ROLLING_BACKUPS = 3` so zero unnecessary database bloat ever accumulates.
"""
from __future__ import annotations

import array
import calendar
import ctypes
import gzip
import json
import logging
import math
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import urllib.request
from collections import OrderedDict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

# ── Tunable Zero-Bloat Lifelong Constants ─────────────────────────────────────
VAULT_FOLDER_NAME = ".Sonu_AI"
MAX_ROLLING_BACKUPS = 3
MAX_ARCHIVED_VERSIONS_PER_KEY = 2
MAX_ACTIVE_ROWS_PER_SCOPE = 600
EPHEMERAL_NOTE_TTL_DAYS = 21
CHAPTER_DISTILL_AFTER_DAYS = 90
EMBED_DIM = 256  # Compact 256-float32 Matryoshka slice = 1,024 bytes per memory!
BACKUP_MIN_INTERVAL_SEC = 600.0  # Auto-backup throttle (10 min) during normal chat


class MemoryDeletionPersistenceError(RuntimeError):
    """Explicit memory deletion could not safely invalidate old recovery snapshots."""


_DB_LOCK = threading.RLock()
_LAST_BACKUP_MONO: dict[str, float] = {}
_LAST_BACKUP_ERROR: dict[str, str] = {}
_LAST_GC_MONO: dict[str, float] = {}
_QUERY_EMBED_CACHE: OrderedDict[str, bytes] = OrderedDict()
_LOG = logging.getLogger(__name__)

# Ephemeral operational noise that should NEVER pollute long-term memory
_TRIVIAL_EPHEMERAL_RE = re.compile(
    r"(?i)^("
    r"opened\s+(chrome|youtube|calculator|calc|notepad|whatsapp|folder|drive)|"
    r"volume\s+(up|down|muted|set\s+to)|"
    r"paused\s+video|resumed\s+video|stopped\s+video|"
    r"took\s+a?\s*screenshot|current\s+time\s+is|weather\s+in\s+|"
    r"ok\s+sir|done\s+sir|nothing\s+worth\s+saving"
    r")$"
)

# Core keys that are permanently pinned (`pinned = 1`, `importance = 10`)
_PINNED_IDENTITY_KEYS = frozenset({
    "name", "user_name", "full_name", "nickname",
    "birthday", "birth_date", "dob", "age",
    "city", "hometown", "country", "nationality",
    "job", "occupation", "profession", "company", "school", "university",
    "language", "mother_tongue",
    "mother", "father", "sister", "brother", "wife", "husband", "partner", "best_friend",
})

# Built-in Trilingual Concept & Synonym Clusters (Bangla · Banglish · Hindi · English)
# Enables semantic recall ("সমুদ্রের ধারে ঘুরতে" ↔ "Cox's Bazar beach trip") in <1ms even offline!
_CONCEPT_CLUSTERS: tuple[tuple[str, ...], ...] = (
    ("name", "username", "identity", "নাম", "আমার নাম", "পরিচয়", "नाम", "मेरा नाम", "naam"),
    ("birthday", "birth", "dob", "born", "জন্মদিন", "জন্ম", "বার্ষিকী", "जन्मदिन", "janmadin"),
    ("age", "years old", "বয়স", "বয়স", "उम्र", "বৎসর"),
    ("city", "live", "home", "hometown", "location", "address", "শহর", "বাড়ি", "বাড়ি", "বাসা", "থাকি", "জেলা", "शहर", "घर"),
    ("job", "work", "career", "profession", "office", "freelance", "freelancer", "business", "কাজ", "পেশা", "চাকরি", "ফ্রিল্যান্সিং", "ব্যবসা", "অফিস", "काम", "नौकरी"),
    ("sea", "beach", "ocean", "coast", "cox's bazar", "coxs bazar", "coxsbazar", "saint martin", "kuakata", "goa", "সমুদ্র", "সৈকত", "বীচ", "সাগর", "কক্সবাজার", "সেন্টমার্টিন", "কুয়াকাটা", "সমুদ্রের ধারে"),
    ("trip", "tour", "travel", "vacation", "holiday", "journey", "visit", "ঘুরতে", "ভ্রমণ", "ট্যুর", "বেড়াতে", "বেড়াতে", "ছুটি", "সফর", "घूमने", "यात्रा"),
    ("mountain", "hill", "bandarban", "sajek", "sylhet", "darjeeling", "পাহাড়", "পাহাড়", "বান্দরবান", "সাজেক", "সিলেট", "দার্জিলিং"),
    ("food", "drink", "beverage", "eat", "meal", "dish", "cuisine", "biryani", "pizza", "burger", "rice", "fish", "coffee", "tea", "chai", "brew", "juice", "খাবার", "পানীয়", "খেতে", "পছন্দের খাবার", "বিরিয়ানি", "বিরিয়ানি", "পিৎজা", "চা", "কফি", "মাছ", "ভাত", "खाना", "चाय", "पसंदीदा खाना"),
    ("music", "song", "sing", "singer", "band", "guitar", "lofi", "melody", "গান", "সংগীত", "সঙ্গীত", "গায়ক", "গিটার", "সুর", "गाना", "संगीत"),
    ("movie", "film", "cinema", "series", "anime", "watch", "সিনেমা", "মুভি", "ফিল্ম", "নাটক", "সিরিজ", "फिल्म"),
    ("game", "gaming", "football", "cricket", "sport", "play", "খেলা", "গেম", "গেমিং", "ক্রিকেট", "ফুটবল", "खेल"),
    ("health", "sick", "ill", "fever", "cold", "headache", "doctor", "medicine", "hospital", "pain", "sleep", "শরীর", "শরীর খারাপ", "অসুস্থ", "জ্বর", "মাথাব্যথা", "ডাক্তার", "ওষুধ", "হাসপাতাল", "ঘুম", "तबीयत", "बीमार", "बुखार"),
    ("family", "mother", "mom", "father", "dad", "sister", "brother", "parents", "পরিবার", "মা", "আম্মু", "বাবা", "আব্বু", "বোন", "ভাই", "परिवार", "माँ", "पापा"),
    ("friend", "best friend", "buddy", "partner", "girlfriend", "boyfriend", "wife", "husband", "love", "বন্ধু", "বেস্ট ফ্রেন্ড", "প্রিয় মানুষ", "ভালোবাসা", "বউ", "স্বামী", "दोस्त", "प्यार"),
    ("project", "app", "website", "software", "apk", "android", "code", "coding", "python", "ai", "sonu", "প্রজেক্ট", "প্রোজেক্ট", "অ্যাপ", "ওয়েবসাইট", "ওয়েবসাইট", "সফটওয়্যার", "কোডিং", "মোবাইল অ্যাপ"),
    ("study", "exam", "college", "university", "school", "course", "learn", "পড়াশোনা", "পড়াশোনা", "পরীক্ষা", "কলেজ", "বিশ্ববিদ্যালয়", "কোর্স", "শেখা", "पढ़ाई", "परीक्षा"),
    ("buy", "purchase", "wish", "dream", "goal", "plan", "future", "phone", "laptop", "gpu", "কিনতে", "কেনার", "ইচ্ছা", "স্বপ্ন", "লক্ষ্য", "পরিকল্পনা", "ভবিষ্যৎ", "ল্যাপটপ", "ফোন", "সपना", "योजना"),
    ("schedule", "routine", "morning", "night", "late night", "wake up", "habit", "রুটিন", "অভ্যাস", "সকাল", "রাত", "রাত জাগা", "ঘুম থেকে ওঠা", "आदत"),
    ("color", "colour", "blue", "black", "pink", "rose", "green", "রঙ", "রং", "নীল", "কালো", "গোলাপি", "সবুজ", "रंग"),
)

_BANG_DIGIT_MAP = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_WORD_NUMBERS = {
    "one": 1, "a": 1, "an": 1, "এক": 1, "একটা": 1, "একটি": 1, "एक": 1,
    "two": 2, "দুই": 2, "দু": 2, "दो": 2,
    "three": 3, "তিন": 3, "तीन": 3,
    "four": 4, "চার": 4, "चार": 4,
    "five": 5, "পাঁচ": 5, "पांच": 5,
    "six": 6, "ছয়": 6, "ছয়": 6, "छह": 6,
    "seven": 7, "সাত": 7, "सात": 7,
    "eight": 8, "আট": 8, "आठ": 8,
    "nine": 9, "নয়": 9, "নয়": 9, "नौ": 9,
    "ten": 10, "দশ": 10, "दस": 10,
    "eleven": 11, "এগারো": 11,
    "twelve": 12, "বারো": 12,
}
_MONTH_NAMES = {
    "january": 1, "jan": 1, "জানুয়ারি": 1, "জানুয়ারি": 1, "जनवरी": 1,
    "february": 2, "feb": 2, "ফেব্রুয়ারি": 2, "ফেব্রুয়ারি": 2, "फरवरी": 2,
    "march": 3, "mar": 3, "মার্চ": 3, "मार्च": 3,
    "april": 4, "apr": 4, "এপ্রিল": 4, "अप्रैल": 4,
    "may": 5, "মে": 5, "मई": 5,
    "june": 6, "jun": 6, "জুন": 6, "जून": 6,
    "july": 7, "jul": 7, "জুলাই": 7, "जुलाई": 7,
    "august": 8, "aug": 8, "আগস্ট": 8, "अगस्त": 8,
    "september": 9, "sep": 9, "সেপ্টেম্বর": 9, "सितंबर": 9,
    "october": 10, "oct": 10, "অক্টোবর": 10, "अक्टूबर": 10,
    "november": 11, "nov": 11, "নভেম্বর": 11, "नवंबर": 11,
    "december": 12, "dec": 12, "ডিসেম্বর": 12, "दिसंबर": 12,
}


def _hide_windows_folder(folder: Path) -> None:
    """Mark `.Sonu_AI` with Windows `FILE_ATTRIBUTE_HIDDEN` (`0x02`) so it stays hidden."""
    if os.name != "nt":
        return
    try:
        FILE_ATTRIBUTE_HIDDEN = 0x02
        attrs = ctypes.windll.kernel32.GetFileAttributesW(str(folder))
        if attrs != -1 and not (attrs & FILE_ATTRIBUTE_HIDDEN):
            ctypes.windll.kernel32.SetFileAttributesW(str(folder), attrs | FILE_ATTRIBUTE_HIDDEN)
    except Exception:
        pass


def resolve_c_drive_hidden_vault(override_root: Path | str | None = None) -> Path:
    """Resolve the hidden `.Sonu_AI` vault directory strictly on `C:` drive on Windows.

    HARD USER RULE (v1.9.5):
      • NEVER place backups or vault files on `D:` drive (or any non-`C:` drive)!
      • On Windows, always anchor inside `C:\\Users\\<User>\\.Sonu_AI` (or `C:\\ProgramData\\.Sonu_AI`
        if `USERPROFILE` was moved off `C:`), and apply the Windows Hidden attribute.
    """
    raw_env = str(override_root or os.environ.get("SONUAI_VAULT_DIR") or "").strip()
    if raw_env:
        cand_str = raw_env.replace("/", "\\")
        # Hard guard: even if an env var points to D:\..., reject non-C: Windows drive letters!
        if re.match(r"^[A-Za-z]:", cand_str) and not cand_str.upper().startswith("C:"):
            tail = re.sub(r"^[A-Za-z]:[\\/]*", "", cand_str)
            cand = Path("C:\\") / (tail or VAULT_FOLDER_NAME)
        else:
            cand = Path(raw_env)
        if cand.name != VAULT_FOLDER_NAME:
            cand = cand / VAULT_FOLDER_NAME
        cand.mkdir(parents=True, exist_ok=True)
        _hide_windows_folder(cand)
        return cand

    if os.name == "nt":
        user_prof = os.environ.get("USERPROFILE", "").strip()
        username = os.environ.get("USERNAME", "").strip() or "Default"
        candidates = []
        if user_prof and user_prof.upper().startswith("C:"):
            candidates.append(Path(user_prof) / VAULT_FOLDER_NAME)
        candidates.append(Path(f"C:\\Users\\{username}") / VAULT_FOLDER_NAME)
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app and local_app.upper().startswith("C:"):
            candidates.append(Path(local_app) / VAULT_FOLDER_NAME)
        candidates.append(Path("C:\\ProgramData") / VAULT_FOLDER_NAME)
        candidates.append(Path("C:\\") / VAULT_FOLDER_NAME)

        for c in candidates:
            try:
                if str(c).upper().startswith("C:"):
                    c.mkdir(parents=True, exist_ok=True)
                    _hide_windows_folder(c)
                    return c
            except Exception:
                continue

    vault = Path.home() / VAULT_FOLDER_NAME
    vault.mkdir(parents=True, exist_ok=True)
    return vault


def import_legacy_sqlite_database(source: Path | str, destination: Path | str) -> bool:
    """Safely copy an older runtime DB into the persistent vault without deleting it."""
    source = Path(source)
    destination = Path(destination)
    if not source.is_file() or destination.exists():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".sonuai-db-migrate-", suffix=".tmp", dir=destination.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        tmp.unlink(missing_ok=True)
        src = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True, timeout=5.0)
        dst = sqlite3.connect(str(tmp), timeout=5.0)
        try:
            src.backup(dst)
            check = dst.execute("PRAGMA quick_check").fetchone()
            if not check or str(check[0]).lower() != "ok":
                raise sqlite3.DatabaseError("legacy database failed integrity check")
        finally:
            dst.close()
            src.close()
        if os.name != "nt":
            try:
                tmp.chmod(0o600)
            except OSError:
                pass
        if destination.exists():
            return False
        os.replace(tmp, destination)
        return True
    finally:
        tmp.unlink(missing_ok=True)


def resolve_active_db_and_vault(
    base_dir: Path,
    memory_path: Path,
    default_base_dir: Path,
) -> tuple[Path, Path | None]:
    """Return `(db_path, backup_dir_or_None)`.

    • Production runtime: uses hidden `C:\\Users\\<User>\\.Sonu_AI\\lifelong_memory.db`
      + rolling compressed backups in `C:\\Users\\<User>\\.Sonu_AI\\backups` so memory
      persists continuously across app updates/folder moves until Windows is reinstalled!
    • Isolated unit-test mode (when `base_dir` or `memory_path` is redirected to `/tmp` or a
      temp file): uses a local temp `.lifelong.db` beside `memory_path` so tests never touch
      the user's real `.Sonu_AI` vault.
    """
    env_vault = os.environ.get("SONUAI_VAULT_DIR", "").strip()
    if env_vault:
        v = resolve_c_drive_hidden_vault(env_vault)
        bdir = v / "backups"
        bdir.mkdir(parents=True, exist_ok=True)
        return v / "lifelong_memory.db", bdir

    try:
        b_res = Path(base_dir).resolve()
        m_res = Path(memory_path).resolve()
        def_res = Path(default_base_dir).resolve()
        tmp_root = Path(tempfile.gettempdir()).resolve()
        try:
            from core.storage.paths import get_user_data_dir
            user_root = get_user_data_dir().resolve()
            is_user_data = m_res.is_relative_to(user_root)
        except (OSError, ValueError, ImportError):
            is_user_data = False
        is_temp = (
            str(b_res).startswith(str(tmp_root))
            or str(m_res).startswith(str(tmp_root))
            or b_res != def_res
            or (not is_user_data and m_res.parent != (def_res / "memory")
                and m_res.parent.parent != (def_res / "memory" / "characters"))
        )
    except Exception:
        is_temp = True

    if is_temp:
        # Keep unit tests 100% isolated inside their own temporary directory
        if str(memory_path).endswith(".json"):
            # Share one DB across character scopes under the same patched `base_dir`
            if (Path(base_dir) / "memory").exists() or str(memory_path).startswith(str(base_dir)):
                db_p = Path(base_dir) / "memory" / "lifelong_memory.db"
            else:
                db_p = Path(str(memory_path) + ".lifelong.db")
        else:
            db_p = Path(base_dir) / "lifelong_memory.db"
        db_p.parent.mkdir(parents=True, exist_ok=True)
        return db_p, None

    vault = resolve_c_drive_hidden_vault()
    bdir = vault / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    return vault / "lifelong_memory.db", bdir


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS memories (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            scope            TEXT NOT NULL DEFAULT 'global',
            category         TEXT NOT NULL DEFAULT 'notes',
            fact_key         TEXT NOT NULL,
            fact_value       TEXT NOT NULL,
            context_snippet  TEXT NOT NULL DEFAULT '',
            importance       INTEGER NOT NULL DEFAULT 5,
            pinned           INTEGER NOT NULL DEFAULT 0,
            is_active        INTEGER NOT NULL DEFAULT 1,
            created_at       TEXT NOT NULL,
            updated_at       TEXT NOT NULL,
            expires_at       TEXT,
            access_count     INTEGER NOT NULL DEFAULT 0,
            last_accessed_at TEXT,
            embedding_blob   BLOB
        );

        CREATE INDEX IF NOT EXISTS idx_mem_scope_active
            ON memories(scope, is_active, category, fact_key);
        CREATE INDEX IF NOT EXISTS idx_mem_updated
            ON memories(scope, updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_mem_expires
            ON memories(expires_at) WHERE expires_at IS NOT NULL;

        CREATE TABLE IF NOT EXISTS monthly_chapters (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            scope       TEXT NOT NULL DEFAULT 'global',
            year_month  TEXT NOT NULL,
            summary     TEXT NOT NULL,
            fact_count  INTEGER NOT NULL DEFAULT 0,
            updated_at  TEXT NOT NULL,
            UNIQUE(scope, year_month)
        );

        CREATE TABLE IF NOT EXISTS meta_kv (
            k TEXT PRIMARY KEY,
            v TEXT NOT NULL
        );
        """
    )
    try:
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                fact_key,
                fact_value,
                context_snippet,
                category,
                scope UNINDEXED,
                mem_id UNINDEXED
            );
            """
        )
    except Exception:
        pass


def _restore_latest_backup_if_needed(db_path: Path, backup_dir: Path | None) -> bool:
    """If `db_path` does not exist or fails SQLite integrity check, self-heal automatically
    from the newest healthy `.db.gz` snapshot in `C:\\Users\\<User>\\.Sonu_AI\\backups`."""
    if backup_dir is None or not backup_dir.exists():
        return False

    needs_restore = not db_path.exists() or db_path.stat().st_size == 0
    if not needs_restore:
        try:
            chk_conn = sqlite3.connect(str(db_path), timeout=5.0)
            res = chk_conn.execute("PRAGMA quick_check;").fetchone()
            chk_conn.close()
            if not res or str(res[0]).lower() != "ok":
                needs_restore = True
        except Exception:
            needs_restore = True

    if not needs_restore:
        return False

    backups = sorted(backup_dir.glob("lifelong_backup_*.db.gz"), key=lambda p: p.name, reverse=True)
    for gz_path in backups:
        tmp_restore = db_path.with_suffix(".restore.tmp")
        try:
            with gzip.open(gz_path, "rb") as f_in, open(tmp_restore, "wb") as f_out:
                shutil.copyfileobj(f_in, f_out)
            chk = sqlite3.connect(str(tmp_restore), timeout=5.0)
            ok = chk.execute("PRAGMA quick_check;").fetchone()
            chk.close()
            if ok and str(ok[0]).lower() == "ok":
                for wal_ext in ("-wal", "-shm"):
                    Path(str(db_path) + wal_ext).unlink(missing_ok=True)
                os.replace(tmp_restore, db_path)
                return True
        except Exception:
            pass
        finally:
            tmp_restore.unlink(missing_ok=True)
    return False


def _open_conn(db_path: Path, backup_dir: Path | None = None) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    _restore_latest_backup_if_needed(db_path, backup_dir)
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    _init_schema(conn)
    return conn


def prune_old_backups(backup_dir: Path | None, max_backups: int = MAX_ROLLING_BACKUPS) -> int:
    """Strictly cap `.Sonu_AI/backups/` to `max_backups` newest `.db.gz` files and purge
    all older backups, `.tmp`, or stray `.db` files so disk space NEVER bloats."""
    if backup_dir is None or not backup_dir.exists():
        return 0
    removed = 0
    for junk in list(backup_dir.glob("*.tmp")) + list(backup_dir.glob("*.db")):
        try:
            junk.unlink()
            removed += 1
        except Exception:
            pass

    snaps = sorted(
        backup_dir.glob("lifelong_backup_*.db.gz"),
        key=lambda p: (p.stat().st_mtime if p.exists() else 0.0, p.name),
        reverse=True,
    )
    for stale in snaps[max(1, int(max_backups)):]:
        try:
            stale.unlink()
            removed += 1
        except Exception:
            pass
    return removed


def _has_lifelong_database_or_backup_artifacts(db_path: Path, backup_dir: Path | None) -> bool:
    """Avoid an empty DB while still treating recovery artifacts as a live data copy."""
    if Path(db_path).exists():
        return True
    if backup_dir is None:
        return False
    folder = Path(backup_dir)
    if not folder.exists():
        return False
    patterns = (
        "lifelong_backup_*.db.gz",
        ".snap_*.tmp",
        ".snap_*.db.gz.tmp",
        "*.db",
    )
    return any(next(folder.glob(pattern), None) is not None for pattern in patterns)


def _invalidate_rolling_snapshots_before_delete(backup_dir: Path | None, db_path: Path) -> None:
    """Remove pre-delete recovery copies before mutating a user's saved memory.

    Old snapshots and interrupted snapshot temporaries are private data too: if
    kept, they could restore or expose forgotten facts. Failure is raised before
    the requested DB delete.
    """
    if backup_dir is None:
        return
    folder = Path(backup_dir)
    if not folder.exists():
        return
    try:
        patterns = (
            "lifelong_backup_*.db.gz",
            ".snap_*.tmp",
            ".snap_*.db.gz.tmp",
            "*.db",
        )
        active_db = Path(db_path).resolve(strict=False)
        for pattern in patterns:
            for snapshot in list(folder.glob(pattern)):
                if snapshot.resolve(strict=False) == active_db:
                    continue
                snapshot.unlink(missing_ok=True)
        if any(
            candidate.resolve(strict=False) != active_db
            for pattern in patterns
            for candidate in folder.glob(pattern)
        ):
            raise OSError("pre-delete snapshots remain")
    except Exception as exc:
        _LOG.warning(
            "Could not invalidate old lifelong-memory snapshots before deletion (%s)",
            type(exc).__name__,
        )
        raise MemoryDeletionPersistenceError(
            "Could not safely invalidate old memory backups; the database deletion was not started."
        ) from exc
    _LAST_BACKUP_MONO.pop(str(Path(db_path)), None)


def _snapshot_after_explicit_delete(db_path: Path, backup_dir: Path | None) -> None:
    """Optionally preserve a fresh post-delete snapshot; never reintroduce stale data."""
    if backup_dir is None:
        return
    snapshot = create_rolling_backup(db_path, backup_dir, force=True)
    if snapshot is None:
        # All pre-delete snapshots have already been purged, so a failed new
        # snapshot affects recovery availability, not deletion correctness.
        _LOG.warning("Could not create a post-delete lifelong-memory snapshot")


def create_rolling_backup(
    db_path: Path,
    backup_dir: Path | None,
    *,
    force: bool = False,
    max_backups: int = MAX_ROLLING_BACKUPS,
) -> Path | None:
    """Create and verify an atomic SQLite online snapshot in the local backup directory.

    `None` means backup is disabled, the interval has not elapsed, or creation failed;
    failures are retained in `_LAST_BACKUP_ERROR` and logged rather than silently lost.
    """
    db_path = Path(db_path)
    if backup_dir is None or not db_path.is_file():
        return None

    key = str(db_path)
    with _DB_LOCK:
        now_m = time.monotonic()
        if not force and (now_m - _LAST_BACKUP_MONO.get(key, 0.0)) < BACKUP_MIN_INTERVAL_SEC:
            return None

        backup_dir = Path(backup_dir)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        raw_tmp = backup_dir / f".snap_{stamp}.tmp"
        gz_tmp = backup_dir / f".snap_{stamp}.db.gz.tmp"
        final_gz = backup_dir / f"lifelong_backup_{stamp}.db.gz"
        src_conn = None
        dst_conn = None
        try:
            backup_dir.mkdir(parents=True, exist_ok=True)
            src_conn = sqlite3.connect(str(db_path), timeout=10.0)
            dst_conn = sqlite3.connect(str(raw_tmp), timeout=10.0)
            src_conn.backup(dst_conn)
            check = dst_conn.execute("PRAGMA quick_check;").fetchone()
            if not check or str(check[0]).lower() != "ok":
                raise sqlite3.DatabaseError("the SQLite snapshot failed PRAGMA quick_check")
            dst_conn.close()
            dst_conn = None
            src_conn.close()
            src_conn = None

            with open(raw_tmp, "rb") as f_in, gzip.open(gz_tmp, "wb", compresslevel=6) as f_out:
                shutil.copyfileobj(f_in, f_out)
            # Read to EOF before publishing so a truncated gzip stream/CRC error
            # can never be mistaken for a healthy rolling backup.
            with gzip.open(gz_tmp, "rb") as f_check:
                while f_check.read(1024 * 1024):
                    pass
            if not gz_tmp.is_file() or gz_tmp.stat().st_size <= 0:
                raise OSError("the compressed snapshot is empty")

            os.replace(gz_tmp, final_gz)
            _LAST_BACKUP_MONO[key] = time.monotonic()
            _LAST_BACKUP_ERROR.pop(key, None)
            prune_old_backups(backup_dir, max_backups=max_backups)
            return final_gz
        except Exception as exc:
            _LAST_BACKUP_ERROR[key] = f"{type(exc).__name__}: {exc}"
            _LOG.warning("Could not create lifelong memory backup for %s: %s", db_path, exc)
            return None
        finally:
            if dst_conn is not None:
                try:
                    dst_conn.close()
                except Exception:
                    pass
            if src_conn is not None:
                try:
                    src_conn.close()
                except Exception:
                    pass
            raw_tmp.unlink(missing_ok=True)
            gz_tmp.unlink(missing_ok=True)


def _score_importance_and_pin(category: str, fact_key: str, fact_value: str) -> tuple[int, int, str | None]:
    """Compute `(importance 1..10, pinned 0|1, expires_at_or_None)`."""
    cat = (category or "notes").lower().strip()
    k_low = (fact_key or "").lower().strip()
    v_low = (fact_value or "").lower().strip()

    if cat == "identity" or k_low in _PINNED_IDENTITY_KEYS:
        return 10, 1, None
    if cat == "relationships":
        return 9, 1, None
    if cat == "projects":
        return 8, 0, None
    if cat == "preferences":
        return 7, 0, None
    if cat == "wishes":
        return 7, 0, None

    # `notes`: distinguish meaningful habits/life events from ephemeral session crumbs
    if k_low in ("latest_session_context", "temp_note", "last_action") or any(
        w in v_low for w in ("right now", "currently playing", "just opened", "এইমাত্র")
    ):
        exp = (datetime.now() + timedelta(days=EPHEMERAL_NOTE_TTL_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
        return 2, 0, exp
    return 5, 0, None


def is_noise_or_ephemeral_fact(fact_key: str, fact_value: str) -> bool:
    """Reject empty, meaningless, or purely operational one-off tool chatter before DB insert."""
    v = (fact_value or "").strip()
    if len(v) < 2:
        return True
    if _TRIVIAL_EPHEMERAL_RE.match(v):
        return True
    return False


def _sync_fts_row(
    conn: sqlite3.Connection,
    mem_id: int,
    scope: str,
    category: str,
    fact_key: str,
    fact_value: str,
    context_snippet: str,
) -> None:
    try:
        conn.execute("DELETE FROM memories_fts WHERE mem_id = ?;", (mem_id,))
        conn.execute(
            "INSERT INTO memories_fts(fact_key, fact_value, context_snippet, category, scope, mem_id) "
            "VALUES (?, ?, ?, ?, ?, ?);",
            (fact_key.replace("_", " "), fact_value, context_snippet, category, scope, mem_id),
        )
    except Exception:
        pass


def _delete_fts_rows(
    conn: sqlite3.Connection,
    *,
    scope: str,
    category: str | None = None,
    fact_key: str | None = None,
) -> None:
    """Remove indexed copies, including orphaned FTS entries left by older writes."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'memories_fts';"
    ).fetchone()
    if not exists:
        return
    clauses = ["scope = ?"]
    params: list[str] = [scope]
    if category is not None:
        clauses.append("lower(category) = ?")
        params.append(category.strip().lower())
    if fact_key is not None:
        key = str(fact_key or "").strip()
        key_forms = tuple(dict.fromkeys((key.casefold(), key.replace("_", " ").casefold())))
        if not key_forms:
            return
        placeholders = ", ".join("?" for _ in key_forms)
        clauses.append(f"lower(fact_key) IN ({placeholders})")
        params.extend(key_forms)
    conn.execute(
        f"DELETE FROM memories_fts WHERE {' AND '.join(clauses)};",
        tuple(params),
    )


def _pack_embedding(vec: list[float]) -> bytes:
    sliced = list(vec[:EMBED_DIM])
    norm = math.sqrt(sum(x * x for x in sliced)) or 1.0
    arr = array.array("f", [x / norm for x in sliced])
    return arr.tobytes()


def _cosine_blob(blob_a: bytes | None, blob_b: bytes | None) -> float:
    if not blob_a or not blob_b or len(blob_a) != len(blob_b):
        return 0.0
    a = array.array("f")
    b = array.array("f")
    a.frombytes(blob_a)
    b.frombytes(blob_b)
    return float(sum(x * y for x, y in zip(a, b)))


_CANONICAL_FACT_SLOTS: dict[str, tuple[str, ...]] = {
    "city": ("city", "current_city", "living_in", "location", "residence", "শহর", "বর্তমান_শহর", "शहर"),
    "job": ("job", "current_job", "occupation", "profession", "role", "পেশা", "চাকরি", "पेशा"),
    "age": ("age", "user_age", "বয়স", "বয়স", "उम्र"),
    "name": ("name", "user_name", "full_name", "নাম", "नाम"),
    "favorite_color": ("favorite_color", "favourite_color", "fav_color", "প্রিয়_রঙ", "पसंदीदा_रंग"),
    "favorite_food": ("favorite_food", "favourite_food", "fav_food", "প্রিয়_খাবার", "पसंदीदा_खाना"),
}


def canonicalize_fact_slot(category: str, fact_key: str) -> tuple[str, tuple[str, ...]]:
    """Map synonymous single-valued fact keys (e.g. `city` vs `current_city` vs `শহর`)
    to a shared canonical slot so conflicting updates archive older aliases automatically."""
    fk_norm = re.sub(r"[\s\-]+", "_", (fact_key or "").strip().lower())
    for canon, aliases in _CANONICAL_FACT_SLOTS.items():
        if fk_norm in aliases:
            return canon, aliases
    return fk_norm, (fk_norm,)


def compute_local_semantic_embedding_256(text: str) -> bytes:
    """v2.2.0 Zero-Bloat `256-dim` Trilingual Semantic Vector (`0` tokens, `<0.12ms`):
    Projects Bangla + Hindi + English text through the Concept Synonym Graph + signed
    character 3-gram & word-stem feature hashing into a normalized 256-dim float32 vector."""
    vec = [0.0] * EMBED_DIM
    expanded = _expand_semantic_terms(text or "")
    q_norm = re.sub(r"\s+", " ", (text or "").lower().translate(_BANG_DIGIT_MAP)).strip()
    if not q_norm and not expanded:
        return _pack_embedding(vec)

    import hashlib as _hl

    # Concept-cluster projection (high semantic weight across Bangla/Hindi/English paraphrases)
    for tok in expanded:
        if len(tok) < 2:
            continue
        h = int.from_bytes(_hl.blake2b(tok.encode("utf-8"), digest_size=8).digest(), "little")
        idx = h % EMBED_DIM
        sign = 1.0 if ((h >> 8) & 1) == 0 else -1.0
        vec[idx] += sign * 2.2

    # Character 3-gram subword projection (handles inflections, suffixes & typos)
    padded = f" {q_norm} "
    for i in range(max(0, len(padded) - 2)):
        tri = padded[i : i + 3]
        if tri.strip() == "":
            continue
        h = int.from_bytes(_hl.blake2b(tri.encode("utf-8"), digest_size=8).digest(), "little")
        idx = h % EMBED_DIM
        sign = 1.0 if ((h >> 9) & 1) == 0 else -1.0
        vec[idx] += sign * 0.65

    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    vec = [v / norm for v in vec]
    return _pack_embedding(vec)


def _cloud_memory_enabled() -> bool:
    """Fail closed unless the dedicated memory-to-provider control is enabled."""
    try:
        from core.privacy import is_enabled
        return is_enabled("cloud_memory")
    except Exception:
        return False


def _fetch_cloud_embedding(text: str, timeout_s: float = 3.5) -> bytes | None:
    """Fetch an optional Gemini embedding only after explicit cloud-memory opt-in.

    The text is sent only when `privacy_cloud_memory_enabled` is ON. The API key
    travels in the supported request header, never in the URL/query string.
    Returns 1 KB normalized float32 bytes, or None cleanly if consent/key/network
    is unavailable.
    """
    if not _cloud_memory_enabled():
        return None
    clean = (text or "").strip()[:1000]
    if not clean:
        return None
    if clean in _QUERY_EMBED_CACHE:
        _QUERY_EMBED_CACHE.move_to_end(clean)
        return _QUERY_EMBED_CACHE[clean]

    try:
        from api_keys import next_key
        key = (next_key() or "").strip()
    except Exception:
        key = ""
    if not key or key.startswith("AIzaSyINVALID") or not _cloud_memory_enabled():
        return None

    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:embedContent"
    body = json.dumps({
        "model": "models/gemini-embedding-001",
        "content": {"parts": [{"text": clean}]},
        "outputDimensionality": EMBED_DIM,
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": key,
        },
        method="POST",
    )
    try:
        # Close the consent/key lookup race as far as the synchronous HTTP
        # boundary allows. An already-started request cannot be recalled.
        if not _cloud_memory_enabled():
            return None
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        if not _cloud_memory_enabled():
            return None
        vals = ((payload.get("embedding") or {}).get("values")) or []
        if len(vals) >= 32:
            packed = _pack_embedding([float(v) for v in vals])
            _QUERY_EMBED_CACHE[clean] = packed
            while len(_QUERY_EMBED_CACHE) > 48:
                _QUERY_EMBED_CACHE.popitem(last=False)
            return packed
    except Exception:
        return None
    return None


def _embed_row_async(db_path: Path, mem_id: int, text_for_embed: str) -> None:
    """Populate `embedding_blob` in background so `remember`/`update_memory` stays 0ms instant."""
    def _worker():
        blob = _fetch_cloud_embedding(text_for_embed)
        if not blob or not db_path.exists():
            return
        with _DB_LOCK:
            try:
                conn = sqlite3.connect(str(db_path), timeout=5.0)
                with conn:
                    conn.execute("UPDATE memories SET embedding_blob = ? WHERE id = ?;", (blob, mem_id))
                conn.close()
            except Exception:
                pass

    threading.Thread(target=_worker, daemon=True).start()


def migrate_legacy_json_if_needed(
    db_path: Path,
    base_dir: Path,
    backup_dir: Path | None = None,
) -> int:
    """One-time seamless import of existing `memory/long_term.json` and
    `memory/characters/*/long_term.json` into the 4-Layer SQLite Lifelong Engine."""
    with _DB_LOCK:
        conn = _open_conn(db_path, backup_dir)
        try:
            mig_key = f"migrated::{Path(base_dir).resolve()}"
            already = conn.execute("SELECT v FROM meta_kv WHERE k = ?;", (mig_key,)).fetchone()
            if already:
                return 0

            imported = 0
            candidates: list[tuple[str, Path]] = [
                ("global", Path(base_dir) / "memory" / "long_term.json"),
            ]
            chars_dir = Path(base_dir) / "memory" / "characters"
            if chars_dir.is_dir():
                for ch_sub in sorted(chars_dir.iterdir()):
                    if ch_sub.is_dir() and (ch_sub / "long_term.json").exists():
                        candidates.append((ch_sub.name, ch_sub / "long_term.json"))

            now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with conn:
                for sc, jp in candidates:
                    if not jp.exists():
                        continue
                    try:
                        raw = json.loads(jp.read_text(encoding="utf-8"))
                    except Exception:
                        continue
                    if not isinstance(raw, dict):
                        continue
                    for cat, entries in raw.items():
                        if not isinstance(entries, dict):
                            continue
                        for fk, fv_obj in entries.items():
                            val = fv_obj.get("value") if isinstance(fv_obj, dict) else fv_obj
                            upd = (fv_obj.get("updated") if isinstance(fv_obj, dict) else "") or now_s[:10]
                            val_s = str(val or "").strip()
                            if not val_s or is_noise_or_ephemeral_fact(fk, val_s):
                                continue
                            ts = f"{upd} 00:00:00" if len(upd) == 10 else now_s
                            imp, pin, exp = _score_importance_and_pin(cat, fk, val_s)
                            cur = conn.execute(
                                "SELECT id FROM memories WHERE scope=? AND category=? AND fact_key=? AND is_active=1;",
                                (sc, cat, fk),
                            ).fetchone()
                            if cur:
                                continue
                            ins = conn.execute(
                                """
                                INSERT INTO memories(
                                    scope, category, fact_key, fact_value, context_snippet,
                                    importance, pinned, is_active, created_at, updated_at, expires_at
                                ) VALUES (?, ?, ?, ?, '', ?, ?, 1, ?, ?, ?);
                                """,
                                (sc, cat, fk, val_s, imp, pin, ts, ts, exp),
                            )
                            _sync_fts_row(conn, int(ins.lastrowid), sc, cat, fk, val_s, "")
                            imported += 1
                conn.execute("INSERT OR REPLACE INTO meta_kv(k, v) VALUES (?, ?);", (mig_key, now_s))
            return imported
        finally:
            conn.close()


def upsert_facts_batch(
    db_path: Path,
    scope: str,
    nested_updates: dict[str, dict[str, Any]],
    *,
    backup_dir: Path | None = None,
    context_snippet: str = "",
    now_override: datetime | None = None,
    enable_async_embed: bool = True,
) -> int:
    """Insert or version-update a batch of categorized facts into SQLite Lifelong Memory."""
    sc = (scope or "global").strip() or "global"
    now_dt = now_override or datetime.now()
    now_s = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    changed = 0
    to_embed: list[tuple[int, str]] = []

    with _DB_LOCK:
        conn = _open_conn(db_path, backup_dir)
        try:
            with conn:
                for cat, entries in (nested_updates or {}).items():
                    if not isinstance(entries, dict):
                        continue
                    for fk, fv_obj in entries.items():
                        val = fv_obj.get("value") if isinstance(fv_obj, dict) else fv_obj
                        val_s = str(val or "").strip()
                        if not val_s or is_noise_or_ephemeral_fact(fk, val_s):
                            continue
                        imp, pin, exp = _score_importance_and_pin(cat, fk, val_s)
                        if isinstance(fv_obj, dict) and "importance" in fv_obj:
                            imp = max(1, min(10, int(fv_obj["importance"])))

                        # v2.2.0 Contradiction Resolver across synonymous keys (e.g. `city` <-> `current_city`)
                        _canon_slot, _slot_aliases = canonicalize_fact_slot(cat, fk)
                        if len(_slot_aliases) > 1:
                            ph_al = ",".join("?" for _ in _slot_aliases)
                            conn.execute(
                                f"UPDATE memories SET is_active = 0 "
                                f"WHERE scope = ? AND category = ? AND LOWER(fact_key) IN ({ph_al}) "
                                f"AND fact_key != ? AND fact_value != ? AND is_active = 1;",
                                (sc, cat, *_slot_aliases, fk, val_s),
                            )

                        existing = conn.execute(
                            """
                            SELECT id, fact_value, importance, pinned
                            FROM memories
                            WHERE scope = ? AND category = ? AND fact_key = ? AND is_active = 1
                            ORDER BY id DESC LIMIT 1;
                            """,
                            (sc, cat, fk),
                        ).fetchone()

                        if existing is not None:
                            if str(existing["fact_value"]).strip() == val_s:
                                conn.execute(
                                    """
                                    UPDATE memories
                                    SET updated_at = ?, importance = MAX(importance, ?), pinned = MAX(pinned, ?)
                                    WHERE id = ?;
                                    """,
                                    (now_s, imp, pin, int(existing["id"])),
                                )
                                continue
                            # Temporal Fact Versioning: archive previous value (`is_active = 0`)
                            conn.execute(
                                "UPDATE memories SET is_active = 0 WHERE scope = ? AND category = ? AND fact_key = ? AND is_active = 1;",
                                (sc, cat, fk),
                            )
                            # Keep at most MAX_ARCHIVED_VERSIONS_PER_KEY historical entries per key
                            old_arch = conn.execute(
                                """
                                SELECT id FROM memories
                                WHERE scope = ? AND category = ? AND fact_key = ? AND is_active = 0
                                ORDER BY updated_at DESC, id DESC;
                                """,
                                (sc, cat, fk),
                            ).fetchall()
                            for stale_row in old_arch[MAX_ARCHIVED_VERSIONS_PER_KEY:]:
                                sid = int(stale_row["id"])
                                conn.execute("DELETE FROM memories WHERE id = ?;", (sid,))
                                try:
                                    conn.execute("DELETE FROM memories_fts WHERE mem_id = ?;", (sid,))
                                except Exception:
                                    pass

                        cur = conn.execute(
                            """
                            INSERT INTO memories(
                                scope, category, fact_key, fact_value, context_snippet,
                                importance, pinned, is_active, created_at, updated_at, expires_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?);
                            """,
                            (sc, cat, fk, val_s, (context_snippet or "")[:240], imp, pin, now_s, now_s, exp),
                        )
                        mid = int(cur.lastrowid)
                        _sync_fts_row(conn, mid, sc, cat, fk, val_s, context_snippet or "")
                        if (
                            imp >= 5
                            and backup_dir is not None
                            and enable_async_embed
                            and _cloud_memory_enabled()
                        ):
                            to_embed.append((mid, f"{cat}/{fk.replace('_', ' ')}: {val_s}"))
                        changed += 1
        finally:
            conn.close()

    if changed:
        maybe_run_auto_maintenance(db_path, backup_dir)
        create_rolling_backup(db_path, backup_dir, force=False)
        for mid, txt in to_embed[:6]:
            _embed_row_async(db_path, mid, txt)
    return changed


def has_category_in_db(
    db_path: Path,
    scope: str,
    category: str,
    backup_dir: Path | None = None,
) -> bool:
    """Return whether any active or archived row exists for one scope/category."""
    sc = (scope or "global").strip() or "global"
    cat = (category or "").strip().lower()
    if not cat:
        return False
    with _DB_LOCK:
        if not _has_lifelong_database_or_backup_artifacts(Path(db_path), backup_dir):
            return False
        conn = _open_conn(Path(db_path), backup_dir)
        try:
            row = conn.execute(
                "SELECT 1 FROM memories WHERE scope = ? AND lower(category) = ? LIMIT 1;",
                (sc, cat),
            ).fetchone()
            return row is not None
        finally:
            conn.close()


def delete_fact_from_db(db_path: Path, scope: str, category: str, fact_key: str, backup_dir: Path | None = None) -> int:
    """Delete a fact and any unclassified monthly chapter that could contain it.

    Old recovery snapshots are invalidated before the transaction; a fresh
    snapshot, when available, is made only after the deletion commits.
    """
    sc = (scope or "global").strip() or "global"
    key_forms = {str(fact_key or "").strip().casefold()}
    key_forms.add(str(fact_key or "").strip().replace("_", " ").casefold())
    key_forms.discard("")
    with _DB_LOCK:
        if not _has_lifelong_database_or_backup_artifacts(db_path, backup_dir):
            return 0
        conn = _open_conn(db_path, backup_dir)
        try:
            rows = conn.execute(
                "SELECT id FROM memories WHERE scope = ? AND lower(category) = ? AND fact_key = ?;",
                (sc, str(category or "").strip().lower(), fact_key),
            ).fetchall()
            chapters = conn.execute(
                "SELECT id, summary FROM monthly_chapters WHERE scope = ?;", (sc,)
            ).fetchall()
            chapter_ids = [
                int(row["id"])
                for row in chapters
                if any(form in str(row["summary"] or "").casefold() for form in key_forms)
            ]
            _invalidate_rolling_snapshots_before_delete(backup_dir, db_path)
            with conn:
                for r in rows:
                    rid = int(r["id"])
                    conn.execute("DELETE FROM memories WHERE id = ?;", (rid,))
                _delete_fts_rows(
                    conn, scope=sc, category=category, fact_key=fact_key
                )
                for chapter_id in chapter_ids:
                    conn.execute("DELETE FROM monthly_chapters WHERE id = ?;", (chapter_id,))
            removed = len(rows) + len(chapter_ids)
        finally:
            conn.close()
        _snapshot_after_explicit_delete(db_path, backup_dir)
        return removed


def clear_scope_in_db(db_path: Path, scope: str, category: str = "", backup_dir: Path | None = None) -> int:
    """Clear facts and stale recovery data for one scope/category.

    Monthly chapters have no category field, so a category clear removes that
    scope's chapter summaries rather than risk retaining the cleared category.
    """
    sc = (scope or "global").strip() or "global"
    cat = (category or "").strip().lower()
    with _DB_LOCK:
        if not _has_lifelong_database_or_backup_artifacts(db_path, backup_dir):
            return 0
        conn = _open_conn(db_path, backup_dir)
        try:
            if cat:
                rows = conn.execute(
                    "SELECT id FROM memories WHERE scope = ? AND lower(category) = ?;", (sc, cat)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id FROM memories WHERE scope = ?;", (sc,)
                ).fetchall()
            chapters = conn.execute(
                "SELECT COUNT(*) FROM monthly_chapters WHERE scope = ?;", (sc,)
            ).fetchone()
            chapter_count = int(chapters[0] or 0) if chapters else 0
            changed = len(rows) + chapter_count

            _invalidate_rolling_snapshots_before_delete(backup_dir, db_path)
            with conn:
                if cat:
                    conn.execute(
                        "DELETE FROM memories WHERE scope = ? AND lower(category) = ?;", (sc, cat)
                    )
                    _delete_fts_rows(conn, scope=sc, category=cat)
                else:
                    conn.execute("DELETE FROM memories WHERE scope = ?;", (sc,))
                    _delete_fts_rows(conn, scope=sc)
                # Monthly summaries contain mixed-category text and cannot be
                # safely filtered by category or fact after compaction.
                conn.execute("DELETE FROM monthly_chapters WHERE scope = ?;", (sc,))
        finally:
            conn.close()
        _snapshot_after_explicit_delete(db_path, backup_dir)
        return changed


def load_active_dict_from_db(db_path: Path, scope: str, backup_dir: Path | None = None) -> dict[str, dict[str, dict[str, str]]]:
    """Load active memories into the classic `{category: {key: {'value': ..., 'updated': ...}}}` dict."""
    base: dict[str, dict[str, dict[str, str]]] = {
        "identity": {},
        "preferences": {},
        "projects": {},
        "relationships": {},
        "wishes": {},
        "notes": {},
    }
    _restore_latest_backup_if_needed(db_path, backup_dir)
    if not db_path.exists():
        return base
    sc = (scope or "global").strip() or "global"
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _DB_LOCK:
        conn = _open_conn(db_path, backup_dir)
        try:
            rows = conn.execute(
                """
                SELECT category, fact_key, fact_value, updated_at
                FROM memories
                WHERE scope = ? AND is_active = 1
                  AND (expires_at IS NULL OR expires_at > ?)
                ORDER BY pinned DESC, importance DESC, updated_at DESC, id DESC;
                """,
                (sc, now_s),
            ).fetchall()
            for r in rows:
                cat = str(r["category"])
                if cat not in base:
                    base[cat] = {}
                fk = str(r["fact_key"])
                if fk not in base[cat]:
                    base[cat][fk] = {
                        "value": str(r["fact_value"]),
                        "updated": str(r["updated_at"])[:10],
                    }
            return base
        finally:
            conn.close()


def run_lifelong_gc(
    db_path: Path,
    backup_dir: Path | None = None,
    *,
    now_override: datetime | None = None,
) -> dict[str, int]:
    """Self-Cleaning Garbage Collector & Monthly Chapter Distiller (Layer 4).

    1. Deletes expired ephemeral memories (`expires_at <= now`).
    2. Deletes unaccessed low-importance (`importance <= 3`, `pinned = 0`) notes older than 21 days.
    3. Distills minor/medium memories (`importance <= 5`, `pinned = 0`) older than 90 days into
       compact `YYYY-MM` Monthly Chapters (`monthly_chapters`), then deletes those raw minor rows.
    4. Caps active non-pinned facts per scope at `MAX_ACTIVE_ROWS_PER_SCOPE`.
    5. Runs `PRAGMA optimize` + `VACUUM` if free pages accumulate, and prunes old `.Sonu_AI` backups!
    """
    stats = {"expired_deleted": 0, "stale_notes_deleted": 0, "distilled_into_chapters": 0, "backups_pruned": 0}
    if not db_path.exists():
        stats["backups_pruned"] = prune_old_backups(backup_dir)
        return stats

    now_dt = now_override or datetime.now()
    now_s = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    stale_note_cutoff = (now_dt - timedelta(days=EPHEMERAL_NOTE_TTL_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    chapter_cutoff = (now_dt - timedelta(days=CHAPTER_DISTILL_AFTER_DAYS)).strftime("%Y-%m-%d %H:%M:%S")

    with _DB_LOCK:
        conn = _open_conn(db_path, backup_dir)
        try:
            with conn:
                # 1. Expired ephemeral rows
                exp_rows = conn.execute(
                    "SELECT id FROM memories WHERE pinned = 0 AND expires_at IS NOT NULL AND expires_at <= ?;",
                    (now_s,),
                ).fetchall()
                for r in exp_rows:
                    rid = int(r["id"])
                    conn.execute("DELETE FROM memories WHERE id = ?;", (rid,))
                    try:
                        conn.execute("DELETE FROM memories_fts WHERE mem_id = ?;", (rid,))
                    except Exception:
                        pass
                stats["expired_deleted"] = len(exp_rows)

                # 2. Unaccessed low-priority transient notes older than 21 days
                low_rows = conn.execute(
                    """
                    SELECT id FROM memories
                    WHERE pinned = 0 AND importance <= 3 AND access_count = 0
                      AND updated_at <= ?;
                    """,
                    (stale_note_cutoff,),
                ).fetchall()
                for r in low_rows:
                    rid = int(r["id"])
                    conn.execute("DELETE FROM memories WHERE id = ?;", (rid,))
                    try:
                        conn.execute("DELETE FROM memories_fts WHERE mem_id = ?;", (rid,))
                    except Exception:
                        pass
                stats["stale_notes_deleted"] = len(low_rows)

                # 3. Distill >90-day minor/medium rows (`importance <= 5`, non-pinned) into Monthly Chapters
                old_minor = conn.execute(
                    """
                    SELECT id, scope, category, fact_key, fact_value, updated_at
                    FROM memories
                    WHERE pinned = 0 AND importance <= 5 AND updated_at <= ?
                    ORDER BY updated_at ASC;
                    """,
                    (chapter_cutoff,),
                ).fetchall()
                by_scope_ym: dict[tuple[str, str], list[sqlite3.Row]] = {}
                for r in old_minor:
                    ym = str(r["updated_at"])[:7]
                    if re.match(r"^\d{4}-\d{2}$", ym):
                        by_scope_ym.setdefault((str(r["scope"]), ym), []).append(r)

                for (sc, ym), grp in by_scope_ym.items():
                    bullets = [f"{r['fact_key'].replace('_', ' ')}: {r['fact_value']}" for r in grp[:18]]
                    new_digest = "; ".join(bullets)[:900]
                    prev = conn.execute(
                        "SELECT summary, fact_count FROM monthly_chapters WHERE scope = ? AND year_month = ?;",
                        (sc, ym),
                    ).fetchone()
                    if prev:
                        merged_sum = (str(prev["summary"]) + "; " + new_digest)[:1200]
                        cnt = int(prev["fact_count"]) + len(grp)
                    else:
                        merged_sum = new_digest
                        cnt = len(grp)
                    conn.execute(
                        """
                        INSERT INTO monthly_chapters(scope, year_month, summary, fact_count, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(scope, year_month) DO UPDATE SET
                            summary = excluded.summary,
                            fact_count = excluded.fact_count,
                            updated_at = excluded.updated_at;
                        """,
                        (sc, ym, merged_sum, cnt, now_s),
                    )
                    for r in grp:
                        rid = int(r["id"])
                        conn.execute("DELETE FROM memories WHERE id = ?;", (rid,))
                        try:
                            conn.execute("DELETE FROM memories_fts WHERE mem_id = ?;", (rid,))
                        except Exception:
                            pass
                    stats["distilled_into_chapters"] += len(grp)

                # 4. Enforce per-scope cap on non-pinned active rows
                scopes = [str(r[0]) for r in conn.execute("SELECT DISTINCT scope FROM memories;").fetchall()]
                for sc in scopes:
                    overflow = conn.execute(
                        """
                        SELECT id FROM memories
                        WHERE scope = ? AND pinned = 0 AND is_active = 1
                        ORDER BY importance DESC, access_count DESC, updated_at DESC, id DESC
                        LIMIT -1 OFFSET ?;
                        """,
                        (sc, MAX_ACTIVE_ROWS_PER_SCOPE),
                    ).fetchall()
                    for r in overflow:
                        rid = int(r["id"])
                        conn.execute("DELETE FROM memories WHERE id = ?;", (rid,))
                        try:
                            conn.execute("DELETE FROM memories_fts WHERE mem_id = ?;", (rid,))
                        except Exception:
                            pass

            total_deleted = stats["expired_deleted"] + stats["stale_notes_deleted"] + stats["distilled_into_chapters"]
            if total_deleted >= 10:
                try:
                    conn.execute("VACUUM;")
                except Exception:
                    pass
        finally:
            conn.close()

    stats["backups_pruned"] = prune_old_backups(backup_dir)
    return stats


def maybe_run_auto_maintenance(db_path: Path, backup_dir: Path | None = None) -> None:
    key = str(db_path)
    now_m = time.monotonic()
    if (now_m - _LAST_GC_MONO.get(key, 0.0)) < 1800.0:  # At most once every 30 min
        return
    _LAST_GC_MONO[key] = now_m
    run_lifelong_gc(db_path, backup_dir)


def _expand_semantic_terms(query: str) -> set[str]:
    """Expand `query` across Bangla, Banglish, Hindi & English concept clusters."""
    q_norm = (query or "").lower().translate(_BANG_DIGIT_MAP).strip()
    raw_tokens = [
        t for t in re.split(r"[\s,.;:!?/\\()\[\]\"'`-]+", q_norm)
        if len(t) >= 2
    ]
    terms: set[str] = set(raw_tokens)
    if q_norm:
        terms.add(q_norm)

    for cluster in _CONCEPT_CLUSTERS:
        if any(
            (phrase in q_norm) or any(tok == phrase for tok in raw_tokens)
            for phrase in cluster
        ):
            terms.update(cluster)
    return terms


def parse_temporal_window(query: str, now_dt: datetime | None = None) -> tuple[str | None, str | None, bool]:
    """Parse natural Bangla/Hindi/English timeline expressions into `(start_iso, end_iso, include_history)`.

    Examples:
      • '৬ মাস আগে' / '6 months ago' → ~4.5 to 7.5 months ago window + `include_history=True`
      • 'গত মাসে' / 'last month' → previous calendar month
      • 'গত বছর' / 'last year' / 'এক বছর আগে' → ~9 to 15 months ago window
      • 'ডিসেম্বর' / 'in December' → matching month window
      • 'আগে কী পছন্দ করতাম' / 'used to' / 'earlier' → `include_history=True`
    """
    now = now_dt or datetime.now()
    q = (query or "").lower().translate(_BANG_DIGIT_MAP).strip()
    include_history = any(
        kw in q
        for kw in (
            "আগে", "আগের", "পুরনো", "পরিবর্তন", "বদলে", "আগে কী",
            "before", "earlier", "previously", "used to", "old", "history", "changed",
            "पहले", "पुराना",
        )
    )

    # 1. Explicit `N months ago` / `N মাস আগে`
    m_months = re.search(r"(\d+)\s*(?:months?\s*ago|মাস\s*আগে|महीने\s*पहले)", q)
    n_months: int | None = int(m_months.group(1)) if m_months else None
    if n_months is None:
        for w, num in _WORD_NUMBERS.items():
            if re.search(rf"(?:^|\s){re.escape(w)}\s*(?:months?\s*ago|মাস\s*আগে|महीने\s*पहले)", q):
                n_months = num
                break
    if n_months is not None:
        center = now - timedelta(days=30 * n_months)
        start = (center - timedelta(days=45)).strftime("%Y-%m-%d 00:00:00")
        end = (center + timedelta(days=45)).strftime("%Y-%m-%d 23:59:59")
        return start, end, True

    # 2. `last month` / `গত মাসে`
    if any(p in q for p in ("last month", "গত মাস", "গত মাসে", "पिछले महीने")):
        first_this = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        last_prev = first_this - timedelta(seconds=1)
        first_prev = last_prev.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return first_prev.strftime("%Y-%m-%d %H:%M:%S"), last_prev.strftime("%Y-%m-%d %H:%M:%S"), True

    # 3. `last year` / `গত বছর` / `এক বছর আগে` / `1 year ago`
    if any(p in q for p in ("last year", "1 year ago", "a year ago", "গত বছর", "এক বছর আগে", "১ বছর আগে", "पिछले साल")):
        center = now - timedelta(days=365)
        start = (center - timedelta(days=95)).strftime("%Y-%m-%d 00:00:00")
        end = (center + timedelta(days=95)).strftime("%Y-%m-%d 23:59:59")
        return start, end, True

    # 4. Explicit month name (`ডিসেম্বর`, `december`, etc.)
    for m_word, m_num in _MONTH_NAMES.items():
        if re.search(rf"(?:^|[\s,]){re.escape(m_word)}(?:$|[\s,।?]|মাসে|তে|এ)", q):
            yr_m = re.search(r"\b(20\d{2})\b", q)
            yr = int(yr_m.group(1)) if yr_m else (now.year if m_num <= now.month else now.year - 1)
            last_day = calendar.monthrange(yr, m_num)[1]
            return f"{yr:04d}-{m_num:02d}-01 00:00:00", f"{yr:04d}-{m_num:02d}-{last_day:02d} 23:59:59", True

    return None, None, include_history


def search_lifelong_memory(
    db_path: Path,
    scopes: list[str],
    query: str,
    *,
    category: str = "",
    backup_dir: Path | None = None,
    top_k: int = 8,
    use_cloud_embedding: bool = False,
    now_override: datetime | None = None,
) -> list[str]:
    """Hybrid 4-Layer Search across active memories, historical versions, and Monthly Chapters."""
    _restore_latest_backup_if_needed(db_path, backup_dir)
    if not db_path.exists() or not (query or "").strip():
        return []

    now_dt = now_override or datetime.now()
    now_s = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    start_ts, end_ts, include_history = parse_temporal_window(query, now_dt=now_dt)
    expanded_terms = _expand_semantic_terms(query)
    q_low = query.lower().strip()
    cat_filter = (category or "").strip().lower()

    q_embed = _fetch_cloud_embedding(query, timeout_s=1.8) if use_cloud_embedding else None
    q_local_vec = compute_local_semantic_embedding_256(query)

    placeholders = ",".join("?" for _ in scopes)
    params: list[Any] = [*scopes, now_s]
    sql = f"""
        SELECT id, scope, category, fact_key, fact_value, context_snippet,
               importance, pinned, is_active, created_at, updated_at, embedding_blob
        FROM memories
        WHERE scope IN ({placeholders})
          AND (expires_at IS NULL OR expires_at > ?)
    """
    if not include_history:
        sql += " AND is_active = 1"
    if cat_filter:
        sql += " AND category = ?"
        params.append(cat_filter)

    scored: list[tuple[float, sqlite3.Row, bool]] = []
    chapter_hits: list[str] = []

    with _DB_LOCK:
        conn = _open_conn(db_path, backup_dir)
        try:
            rows = conn.execute(sql, params).fetchall()
            for r in rows:
                in_window = True
                upd = str(r["updated_at"])
                if start_ts and end_ts:
                    in_window = (start_ts <= upd <= end_ts)

                fk_clean = str(r["fact_key"]).replace("_", " ").lower()
                fv_clean = str(r["fact_value"]).lower()
                ctx_clean = str(r["context_snippet"]).lower()
                hay = f"{fk_clean} {fv_clean} {ctx_clean}"

                score = 0.0
                # Direct substring match
                if q_low in fk_clean or q_low in fv_clean:
                    score += 8.0
                # Concept & synonym graph hits
                matched_terms = sum(1 for t in expanded_terms if len(t) >= 2 and t in hay)
                score += min(7.5, matched_terms * 1.8)

                # Cloud semantic vector similarity (256-dim `gemini-embedding-001`)
                if q_embed and r["embedding_blob"]:
                    cos = _cosine_blob(q_embed, r["embedding_blob"])
                    if cos > 0.58:
                        score += cos * 6.5

                # v2.2.0 Always-On Local 256-dim Trilingual Semantic Vector Recall (works offline & 0ms!)
                r_local_vec = compute_local_semantic_embedding_256(hay)
                l_cos = _cosine_blob(q_local_vec, r_local_vec)
                if l_cos > 0.34:
                    score += l_cos * 5.2

                # Timeline window bonus (allows 'last month what did we talk about?' even with general phrasing)
                if start_ts and end_ts and in_window:
                    if score > 0 or len(expanded_terms) <= 4:
                        score += 4.5
                elif start_ts and end_ts and not in_window:
                    score *= 0.25

                if score <= 0.8:
                    continue

                # Priority + Active vs Archived weighting
                score += float(r["importance"]) * 0.18
                if int(r["is_active"]) == 1:
                    score += 0.6
                scored.append((score, r, int(r["is_active"]) == 0))

            # Also check Monthly Chapters (`monthly_chapters`) for multi-month recall
            if not cat_filter:
                ch_rows = conn.execute(
                    f"SELECT year_month, summary FROM monthly_chapters WHERE scope IN ({placeholders}) ORDER BY year_month DESC LIMIT 12;",
                    scopes,
                ).fetchall()
                for ch in ch_rows:
                    ym = str(ch["year_month"])
                    sm = str(ch["summary"])
                    sm_low = sm.lower()
                    ym_match = bool(start_ts and ym == start_ts[:7])
                    term_match = any(t in sm_low for t in expanded_terms if len(t) >= 3)
                    if ym_match or term_match:
                        chapter_hits.append(f"chapter/{ym}: {sm[:260]}")

            scored.sort(key=lambda item: item[0], reverse=True)
            picked = scored[:top_k]

            # Bump access counters on recalled rows so frequently recalled memories never age out
            if picked:
                with conn:
                    for _, r, _ in picked:
                        conn.execute(
                            "UPDATE memories SET access_count = access_count + 1, last_accessed_at = ? WHERE id = ?;",
                            (now_s, int(r["id"])),
                        )
        finally:
            conn.close()

    results: list[str] = []
    seen: set[str] = set()
    for _, r, is_archived in picked:
        cat = str(r["category"])
        fk = str(r["fact_key"])
        fv = str(r["fact_value"])
        dt_tag = str(r["updated_at"])[:10]
        dedup = f"{cat}/{fk.lower()}={fv.lower()}@{is_archived}"
        if dedup in seen:
            continue
        seen.add(dedup)
        if is_archived:
            results.append(f"{cat}/{fk} [Earlier on {dt_tag}]: {fv}")
        elif start_ts or include_history:
            results.append(f"{cat}/{fk} ({dt_tag}): {fv}")
        else:
            results.append(f"{cat}/{fk}: {fv}")

    for ch_hit in chapter_hits[:2]:
        if len(results) < top_k:
            results.append(ch_hit)

    return results


def get_recent_monthly_chapters(db_path: Path, scopes: list[str], limit: int = 3) -> list[str]:
    """Fetch recent Monthly Life Chapters to give Sonu multi-month continuity in system prompt."""
    if not db_path.exists() or not scopes:
        return []
    placeholders = ",".join("?" for _ in scopes)
    with _DB_LOCK:
        try:
            conn = sqlite3.connect(str(db_path), timeout=5.0)
            rows = conn.execute(
                f"SELECT year_month, summary FROM monthly_chapters WHERE scope IN ({placeholders}) ORDER BY year_month DESC LIMIT ?;",
                [*scopes, int(limit)],
            ).fetchall()
            conn.close()
            return [f"[{r[0]}] {str(r[1])[:220]}" for r in rows]
        except Exception:
            return []
