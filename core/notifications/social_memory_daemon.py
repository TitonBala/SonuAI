"""core/notifications/social_memory_daemon.py — Sonu AI v2.3.0 Persistent Social & App Notification Memory.

Captures incoming notifications from:
  1. Windows 10/11 Action Center (`%LOCALAPPDATA%\\Microsoft\\Windows\\Notifications\\wpndatabase.db`
     via safe non-locking temp copy + XML `<toast><visual><binding><text>` parser)
  2. Active desktop window title unread badges (`(3) WhatsApp`, `(1) Messenger`, `Incoming call`, `Fiverr`)
  3. Paired Android phone notifications via `SonuLink` (`ingest_external_notification`)

Persists every message/call notification into SQLite (`memory/social_inbox.db`) with deduplication,
sender extraction, app classification (`WhatsApp`, `Messenger`, `Telegram`, `Phone/Call`, `Gmail`,
`Fiverr`, `Upwork`, `Discord`, `Instagram`), and `announced` tracking so Sonu:
  • Remembers across sessions who messaged or called and what they said.
  • Answers instantly when asked ("কে মেসেজ দিয়েছে?", "কোনো কল এসেছিল?", "WhatsApp এ কে কি বলেছে?").
  • Organically briefs the user when they next speak to Sonu or at natural calm intervals.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional


def _notification_consent_enabled() -> bool:
    try:
        from core.privacy import is_enabled
        return is_enabled("notifications")
    except Exception:
        return False


def _proactive_consent_enabled() -> bool:
    try:
        from core.privacy import is_capability_enabled
        return is_capability_enabled("proactive_briefing")
    except Exception:
        return False


def _get_db_path() -> Path:
    from core.storage.paths import get_memory_dir
    mem_dir = get_memory_dir(create=True)
    return mem_dir / "social_inbox.db"


_APP_ALIASES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("whatsapp", "5319275a.whatsappdesktop"), "WhatsApp"),
    (("messenger", "facebook.messenger", "m.me"), "Messenger"),
    (("telegram", "telegramdesktop"), "Telegram"),
    (("yourphone", "phonelink", "microsoft.yourphone", "phone link", "dialer", "telecom"), "Phone / Call"),
    (("fiverr",), "Fiverr"),
    (("upwork",), "Upwork"),
    (("gmail", "google mail", "outlook", "hxoutlook", "thunderbird"), "Email"),
    (("instagram",), "Instagram"),
    (("discord",), "Discord"),
    (("skype", "teams", "zoom", "meet"), "Video Call"),
    (("facebook",), "Facebook"),
)

_IGNORE_APPS = (
    "sonuai", "sonu ai", "windows security", "microsoft.windows.explorer",
    "snippingtool", "powershell", "cmd.exe", "settings",
)

_CALL_KEYWORDS = (
    "incoming call", "missed call", "audio call", "video call",
    "calling...", "is calling", "কল", "ফোন", "कॉल",
)


def classify_notification_app(raw_app_id: str, title: str = "", body: str = "") -> str:
    probe = f"{raw_app_id or ''} {title or ''} {body or ''}".lower()
    for needles, canonical in _APP_ALIASES:
        if any(n in probe for n in needles):
            return canonical
    # Clean raw AUMID if present
    cleaned = str(raw_app_id or "").strip()
    if "!" in cleaned:
        cleaned = cleaned.split("!")[0]
    if "." in cleaned:
        cleaned = cleaned.split(".")[-1]
    return cleaned[:32].title() if cleaned else "App"


def is_call_event(title: str, body: str) -> bool:
    low = f"{title or ''} {body or ''}".lower()
    return any(k in low for k in _CALL_KEYWORDS)


class SocialNotificationStore:
    """Thread-safe SQLite store for captured social/message/call notifications."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path) if db_path else _get_db_path()
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=8.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute("PRAGMA journal_mode=DELETE;")
                conn.execute("PRAGMA synchronous=NORMAL;")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS social_notifications (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        dedup_hash TEXT UNIQUE NOT NULL,
                        app_name TEXT NOT NULL,
                        kind TEXT NOT NULL DEFAULT 'message',
                        sender TEXT NOT NULL DEFAULT '',
                        message_text TEXT NOT NULL DEFAULT '',
                        source TEXT NOT NULL DEFAULT 'windows_toast',
                        created_ts REAL NOT NULL,
                        created_human TEXT NOT NULL,
                        announced INTEGER NOT NULL DEFAULT 0,
                        read_by_user INTEGER NOT NULL DEFAULT 0
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_social_ts ON social_notifications(created_ts DESC)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_social_ann ON social_notifications(announced, created_ts DESC)"
                )
                conn.commit()

    def record(
        self,
        app_name: str,
        sender: str,
        message_text: str,
        source: str = "windows_toast",
        kind: str = "",
        created_ts: Optional[float] = None,
    ) -> bool:
        if not _notification_consent_enabled():
            return False
        app_clean = (app_name or "App").strip()
        sender_clean = re.sub(r"\s+", " ", (sender or "").strip())[:120]
        msg_clean = re.sub(r"\s+", " ", (message_text or "").strip())[:500]
        if not sender_clean and not msg_clean:
            return False
        low_check = f"{app_clean} {sender_clean} {msg_clean}".lower()
        if any(ig in low_check for ig in ("sonu ai", "[guardian]", "project completed")):
            return False

        now_ts = float(created_ts if created_ts is not None else time.time())
        # Bucket deduplication in 10-minute windows so identical toast refreshes do not duplicate
        bucket = int(now_ts // 600)
        raw_sig = f"{app_clean.lower()}|{sender_clean.lower()}|{msg_clean.lower()}|{bucket}"
        d_hash = hashlib.sha256(raw_sig.encode("utf-8", errors="ignore")).hexdigest()[:32]
        ev_kind = kind or ("call" if is_call_event(sender_clean, msg_clean) else "message")
        dt_str = datetime.fromtimestamp(now_ts).strftime("%Y-%m-%d %I:%M %p")

        with self._lock:
            try:
                with self._connect() as conn:
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO social_notifications
                        (dedup_hash, app_name, kind, sender, message_text, source, created_ts, created_human, announced, read_by_user)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0)
                        """,
                        (d_hash, app_clean, ev_kind, sender_clean, msg_clean, source, now_ts, dt_str),
                    )
                    inserted = cur.rowcount > 0
                    # Keep table bounded to latest 500 notifications
                    conn.execute(
                        """
                        DELETE FROM social_notifications
                        WHERE id NOT IN (
                            SELECT id FROM social_notifications ORDER BY created_ts DESC LIMIT 500
                        )
                        """
                    )
                    conn.commit()
                    return inserted
            except Exception:
                return False

    def list_recent(
        self,
        app_filter: str = "",
        unannounced_only: bool = False,
        since_hours: float = 48.0,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        cutoff = time.time() - max(0.5, float(since_hours)) * 3600.0
        clauses = ["created_ts >= ?"]
        params: list[Any] = [cutoff]
        if app_filter.strip():
            clauses.append("LOWER(app_name) LIKE ?")
            params.append(f"%{app_filter.strip().lower()}%")
        if unannounced_only:
            clauses.append("announced = 0")
        params.append(max(1, min(50, int(limit))))

        sql = (
            "SELECT id, app_name, kind, sender, message_text, source, created_ts, created_human, announced "
            f"FROM social_notifications WHERE {' AND '.join(clauses)} "
            "ORDER BY created_ts DESC LIMIT ?"
        )
        with self._lock:
            try:
                with self._connect() as conn:
                    rows = conn.execute(sql, params).fetchall()
                    return [dict(r) for r in rows]
            except Exception:
                return []

    def mark_announced(self, ids: list[int]) -> None:
        if not ids:
            return
        placeholders = ",".join("?" for _ in ids)
        with self._lock:
            try:
                with self._connect() as conn:
                    conn.execute(
                        f"UPDATE social_notifications SET announced = 1 WHERE id IN ({placeholders})",
                        [int(i) for i in ids],
                    )
                    conn.commit()
            except Exception:
                pass


def _parse_wpn_toast_xml(xml_payload: bytes | str) -> tuple[str, str]:
    """Extract `(sender_or_title, message_body)` from Windows WPN `<toast>` XML."""
    if isinstance(xml_payload, bytes):
        text_xml = xml_payload.decode("utf-8", errors="ignore")
    else:
        text_xml = str(xml_payload or "")
    text_xml = text_xml.strip()
    if not text_xml or "<" not in text_xml:
        return "", ""
    try:
        root = ET.fromstring(text_xml)
        texts: list[str] = []
        for elem in root.iter("text"):
            val = (elem.text or "").strip()
            if val:
                texts.append(val)
        if not texts:
            return "", ""
        if len(texts) == 1:
            return texts[0], ""
        return texts[0], " — ".join(texts[1:3])
    except Exception:
        # Regex fallback if XML contains unescaped characters
        found = [m.strip() for m in re.findall(r"<text[^>]*>(.*?)</text>", text_xml, flags=re.S) if m.strip()]
        if not found:
            return "", ""
        return found[0], " — ".join(found[1:3])


class SocialNotificationDaemon:
    """Background observer that captures Windows Action Center toasts & unread app badges into memory."""

    def __init__(self, store: Optional[SocialNotificationStore] = None):
        self.store = store or SocialNotificationStore()
        self._stop_ev = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_wpn_order: int = 0
        self._last_badge_state: dict[str, int] = {}
        self._last_proactive_ts: float = 0.0
        self._boot_ts: float = time.time()
        self._on_urgent_call_cb: Optional[Callable[[dict[str, Any]], None]] = None
        self._enabled = _notification_consent_enabled()

    def set_urgent_callback(self, cb: Optional[Callable[[dict[str, Any]], None]]) -> None:
        self._on_urgent_call_cb = cb if cb is not None and _proactive_consent_enabled() else None

    def set_enabled(self, enabled: bool) -> None:
        """Start/stop this existing poller according to notification opt-in."""
        self._enabled = bool(enabled and _notification_consent_enabled())
        if not self._enabled:
            self.set_urgent_callback(None)
            self.stop()
            return
        self.start()

    def start(self) -> None:
        if not _notification_consent_enabled():
            self._enabled = False
            self._stop_ev.set()
            return
        self._enabled = True
        if self._thread is not None and self._thread.is_alive():
            self._stop_ev.clear()
            return
        self._stop_ev.clear()
        self._thread = threading.Thread(
            target=self._poll_loop, daemon=True, name="SonuSocialNotifDaemon"
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_ev.set()

    def _poll_windows_wpn_db(self, initial_seed: bool = False) -> int:
        """Safely copy Windows `wpndatabase.db` only after notification opt-in."""
        if not self._enabled or not _notification_consent_enabled():
            return 0
        if sys.platform != "win32":
            return 0
        local_app = os.environ.get("LOCALAPPDATA", "")
        if not local_app:
            return 0
        wpn_db = Path(local_app) / "Microsoft" / "Windows" / "Notifications" / "wpndatabase.db"
        if not wpn_db.is_file():
            return 0

        added = 0
        tmp_dir = Path(tempfile.mkdtemp(prefix="sonu_wpn_"))
        try:
            dst_db = tmp_dir / "wpndatabase.db"
            shutil.copy2(wpn_db, dst_db)
            for ext in ("-wal", "-shm"):
                aux = Path(str(wpn_db) + ext)
                if aux.is_file():
                    try:
                        shutil.copy2(aux, Path(str(dst_db) + ext))
                    except Exception:
                        pass

            conn = sqlite3.connect(str(dst_db), timeout=3.0)
            try:
                cur = conn.execute(
                    """
                    SELECT n.[Order], h.PrimaryId, n.Payload, n.ArrivalTime
                    FROM Notification n
                    LEFT JOIN NotificationHandler h ON n.HandlerId = h.RecordId
                    WHERE n.Type = 'toast' AND n.[Order] > ?
                    ORDER BY n.[Order] ASC
                    LIMIT 60
                    """,
                    (self._last_wpn_order,),
                )
                rows = cur.fetchall()
            finally:
                conn.close()

            for order_id, primary_id, payload, arrival_ft in rows:
                order_int = int(order_id or 0)
                if order_int > self._last_wpn_order:
                    self._last_wpn_order = order_int

                raw_app = str(primary_id or "")
                if any(ig in raw_app.lower() for ig in _IGNORE_APPS):
                    continue
                sender, body = _parse_wpn_toast_xml(payload or b"")
                if not sender and not body:
                    continue
                app_name = classify_notification_app(raw_app, sender, body)
                # Convert Windows FILETIME (100ns since 1601-01-01) if realistic, else current time
                ts = time.time()
                try:
                    ft = int(arrival_ft or 0)
                    if ft > 116444736000000000:
                        cand_ts = (ft - 116444736000000000) / 10_000_000.0
                        if abs(time.time() - cand_ts) < 86400 * 7:
                            ts = cand_ts
                except Exception:
                    pass

                ok = self.store.record(
                    app_name=app_name,
                    sender=sender,
                    message_text=body,
                    source="windows_action_center",
                    created_ts=ts,
                )
                if initial_seed and ok and ts < (self._boot_ts - 1800):
                    # Very old historical notifications before boot stay searchable in memory without spamming voice
                    recent = self.store.list_recent(unannounced_only=True, limit=1)
                    if recent:
                        self.store.mark_announced([recent[0]["id"]])
                elif ok:
                    added += 1
                    if is_call_event(sender, body) and self._on_urgent_call_cb is not None:
                        try:
                            self._on_urgent_call_cb(
                                {"app_name": app_name, "sender": sender, "message_text": body}
                            )
                        except Exception:
                            pass
        except Exception:
            pass
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        return added

    def _poll_window_title_badges(self) -> int:
        """Detect unread title badges only after notification opt-in."""
        if not self._enabled or not _notification_consent_enabled():
            return 0
        if sys.platform != "win32":
            return 0
        added = 0
        try:
            import ctypes
            user32 = ctypes.windll.user32
            titles: list[str] = []

            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

            WM_GETTEXT = 0x000D
            SMTO_ABORTIFHUNG = 0x0002

            def _cb(hwnd, _lp):
                if user32.IsWindowVisible(hwnd):
                    buf = ctypes.create_unicode_buffer(260)
                    res = ctypes.c_size_t(0)
                    ok_msg = user32.SendMessageTimeoutW(
                        hwnd, WM_GETTEXT, 256, buf, SMTO_ABORTIFHUNG, 30, ctypes.byref(res)
                    )
                    if ok_msg and buf.value:
                        titles.append(buf.value.strip())
                return True

            user32.EnumWindows(WNDENUMPROC(_cb), 0)
            for t in titles:
                # Match patterns like "(2) WhatsApp" or "Messenger (1) - Google Chrome"
                m = re.search(r"\((\d{1,3})\)\s*(WhatsApp|Messenger|Telegram|Discord|Fiverr|Gmail)", t, flags=re.I)
                if not m:
                    m2 = re.search(r"(WhatsApp|Messenger|Telegram|Discord|Fiverr|Gmail)\s*\((\d{1,3})\)", t, flags=re.I)
                    if m2:
                        app_hit, cnt_str = m2.group(1), m2.group(2)
                    else:
                        continue
                else:
                    cnt_str, app_hit = m.group(1), m.group(2)
                cnt = int(cnt_str)
                app_canon = classify_notification_app(app_hit, t, "")
                prev = self._last_badge_state.get(app_canon, 0)
                self._last_badge_state[app_canon] = cnt
                if cnt > prev and cnt > 0:
                    delta = cnt - prev
                    ok = self.store.record(
                        app_name=app_canon,
                        sender=f"{app_canon} Unread Alert",
                        message_text=f"{delta} new unread message(s) detected ({cnt} total unread in {app_canon}).",
                        source="window_badge",
                    )
                    if ok:
                        added += 1
        except Exception:
            pass
        return added

    def _poll_loop(self) -> None:
        if not _notification_consent_enabled():
            self._enabled = False
            self._stop_ev.set()
            return
        self._poll_windows_wpn_db(initial_seed=True)
        while not self._stop_ev.is_set():
            if not _notification_consent_enabled():
                self._enabled = False
                self._stop_ev.set()
                break
            try:
                self._poll_windows_wpn_db(initial_seed=False)
                self._poll_window_title_badges()
            except Exception:
                pass
            self._stop_ev.wait(8.0)


_DAEMON_SINGLETON: Optional[SocialNotificationDaemon] = None
_DAEMON_LOCK = threading.Lock()


def get_social_daemon() -> SocialNotificationDaemon:
    global _DAEMON_SINGLETON
    with _DAEMON_LOCK:
        if _DAEMON_SINGLETON is None:
            _DAEMON_SINGLETON = SocialNotificationDaemon()
        return _DAEMON_SINGLETON


def ingest_external_notification(
    app_name: str,
    sender: str,
    message_text: str,
    source: str = "sonulink_mobile",
    kind: str = "",
) -> bool:
    """Ingest a notification only after explicit local collection opt-in."""
    if not _notification_consent_enabled():
        return False
    canon = classify_notification_app(app_name, sender, message_text)
    return get_social_daemon().store.record(
        app_name=canon,
        sender=sender,
        message_text=message_text,
        source=source,
        kind=kind,
    )


def query_social_notifications(
    app_filter: str = "",
    unannounced_only: bool = False,
    since_hours: float = 48.0,
    limit: int = 12,
) -> str:
    """Human-readable summary only while notification collection is opted in."""
    if not _notification_consent_enabled():
        return "Notification memory is disabled in Settings → Privacy."
    rows = get_social_daemon().store.list_recent(
        app_filter=app_filter,
        unannounced_only=unannounced_only,
        since_hours=since_hours,
        limit=limit,
    )
    if not _notification_consent_enabled():
        return "Notification memory is disabled in Settings → Privacy."
    if not rows:
        scope = f" for {app_filter}" if app_filter else ""
        return f"No recent social/app notifications recorded{scope} in the last {int(since_hours)} hours."

    # Mark queried items as announced so Sonu knows the user has been briefed
    ids = [int(r["id"]) for r in rows if not r.get("announced")]
    if ids:
        get_social_daemon().store.mark_announced(ids)

    lines = [f"Recent Captured Notifications ({len(rows)}):"]
    for r in rows:
        tag = "📞 CALL" if r.get("kind") == "call" else "💬 MSG"
        snd = r.get("sender") or "Unknown"
        msg = r.get("message_text") or ""
        lines.append(
            f"- [{r['created_human']}] {r['app_name']} ({tag}) from '{snd}'"
            + (f": {msg}" if msg else "")
        )
    return "\n".join(lines)


def pop_due_proactive_social_briefing(
    min_interval_sec: float = 180.0,
    force_on_conversation_start: bool = False,
    active_recent: bool = False,
) -> Optional[str]:
    """Return a briefing only with consent and a recently active conversation."""
    if not active_recent or not _notification_consent_enabled() or not _proactive_consent_enabled():
        return None
    daemon = get_social_daemon()
    now = time.time()
    if not force_on_conversation_start and (now - daemon._last_proactive_ts) < min_interval_sec:
        return None

    unannounced = daemon.store.list_recent(unannounced_only=True, since_hours=24.0, limit=5)
    if (
        not active_recent
        or not _notification_consent_enabled()
        or not _proactive_consent_enabled()
        or not unannounced
    ):
        return None

    daemon._last_proactive_ts = now
    daemon.store.mark_announced([int(r["id"]) for r in unannounced])

    bullets = []
    for r in unannounced:
        kind_lbl = "called" if r.get("kind") == "call" else "messaged"
        snd = r.get("sender") or r.get("app_name")
        msg = r.get("message_text") or ""
        bullets.append(
            f"• {r['app_name']}: {snd} {kind_lbl} ({r['created_human']})"
            + (f" — \"{msg[:120]}\"" if msg else "")
        )
    joined = "\n".join(bullets)
    return (
        "[SOCIAL MEMORY UPDATE — BRIEF USER WARMLY]: While the user was busy/away, "
        "these app/call notifications arrived and were saved in your memory:\n"
        f"{joined}\n"
        "Naturally mention who messaged or called (and what they said) in 1-3 warm, conversational "
        "sentences in the user's active language!"
    )


def format_social_memory_for_prompt(limit: int = 6) -> str:
    """Inject notification text only when both collection and proactive consent are ON."""
    if not _notification_consent_enabled() or not _proactive_consent_enabled():
        return ""
    rows = get_social_daemon().store.list_recent(since_hours=24.0, limit=limit)
    if not _notification_consent_enabled() or not _proactive_consent_enabled() or not rows:
        return ""
    lines = ["[RECENT WHATSAPP / MESSENGER / CALL NOTIFICATIONS IN MEMORY]"]
    for r in rows:
        status = "NEW/UNANNOUNCED" if not r.get("announced") else "seen"
        k_icon = "CALL" if r.get("kind") == "call" else "MSG"
        lines.append(
            f"- [{status}] {r['app_name']} {k_icon} ({r['created_human']}) {r.get('sender', '')}: {r.get('message_text', '')[:110]}"
        )
    lines.append(
        "If any item is [NEW/UNANNOUNCED], organically let the user know during conversation, "
        "and ALWAYS answer accurately if the user asks who messaged or called!"
    )
    return "\n".join(lines)
