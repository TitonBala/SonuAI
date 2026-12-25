"""actions/schedule_message.py — Dedicated Scheduled Messaging Engine (v2.0.1).

Strict Architectural Separation Mandate:
  - Direct Messages (`actions/send_message.py` / `connected_app(action='send')`) execute
    100% IMMEDIATELY and NEVER touch this scheduler.
  - Scheduled Messages (`schedule_message`) live EXCLUSIVELY in this isolated queue
    (`config/scheduled_messages.json`) and ONLY run when the user explicitly requests
    a future delivery time (`scheduled_time` / `delay_minutes` / `date`+`time`).
"""
from __future__ import annotations
from core.storage.paths import get_config_path

import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


SCHEDULE_STORE_PATH = get_config_path('scheduled_messages.json')
_SCHED_LOCK = threading.RLock()
_DAEMON_STARTED = False
_DAEMON_STOP = threading.Event()


def _load_jobs(path: Path | None = None) -> list[dict[str, Any]]:
    p = Path(path or SCHEDULE_STORE_PATH)
    with _SCHED_LOCK:
        try:
            if p.exists():
                raw = json.loads(p.read_text(encoding="utf-8"))
                items = raw.get("jobs") if isinstance(raw, dict) else raw
                if isinstance(items, list):
                    return [dict(x) for x in items if isinstance(x, dict)]
        except Exception:
            pass
    return []


def _save_jobs(jobs: list[dict[str, Any]], path: Path | None = None) -> None:
    p = Path(path or SCHEDULE_STORE_PATH)
    with _SCHED_LOCK:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"jobs": jobs}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, p)


def parse_future_schedule_time(params: dict[str, Any], now_dt: datetime | None = None) -> tuple[datetime | None, str]:
    """Parse explicit future schedule time from `scheduled_time`, `date`+`time`, or `delay_minutes`.
    Returns `(target_datetime, error_if_invalid)`."""
    now = now_dt or datetime.now()

    delay_raw = params.get("delay_minutes")
    if delay_raw is not None and str(delay_raw).strip() != "":
        try:
            mins = float(str(delay_raw).strip())
            if mins <= 0:
                return None, "delay_minutes must be greater than 0 for a scheduled message."
            return now + timedelta(minutes=mins), ""
        except Exception:
            return None, f"Invalid delay_minutes: {delay_raw!r}"

    raw_st = str(
        params.get("scheduled_time")
        or params.get("schedule_at")
        or params.get("send_at")
        or ""
    ).strip()
    date_s = str(params.get("date") or "").strip()
    time_s = str(params.get("time") or "").strip()
    if not raw_st and (date_s or time_s):
        raw_st = f"{date_s} {time_s}".strip()

    if not raw_st:
        return (
            None,
            "Scheduled Message requires an explicit future time (`scheduled_time='YYYY-MM-DD HH:MM'`, "
            "`time='HH:MM'`, or `delay_minutes=N`). For immediate sending, use `send_message` instead.",
        )

    low = raw_st.lower()
    rel_m = re.search(r"(\d+(?:\.\d+)?)\s*(minute|minutes|min|mins|hour|hours|hr|hrs|মিনিট|ঘণ্টা|ঘন্টা)", low)
    if rel_m:
        val = float(rel_m.group(1))
        unit = rel_m.group(2)
        if val <= 0:
            return None, "Relative schedule delay must be positive."
        if unit in ("hour", "hours", "hr", "hrs", "ঘণ্টা", "ঘন্টা"):
            return now + timedelta(hours=val), ""
        return now + timedelta(minutes=val), ""

    cleaned = raw_st.replace("T", " ").strip()
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %I:%M %p",
        "%d-%m-%Y %H:%M",
        "%Y/%m/%d %H:%M",
    ):
        try:
            dt = datetime.strptime(cleaned, fmt)
            if dt <= now:
                return None, f"Scheduled time '{dt.strftime('%Y-%m-%d %H:%M')}' is already in the past."
            return dt, ""
        except ValueError:
            continue

    # Time-only today/tomorrow (`HH:MM` or `I:MM PM`)
    for tfmt in ("%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M%p", "%I %p"):
        try:
            t_parsed = datetime.strptime(cleaned.upper(), tfmt)
            cand = now.replace(
                hour=t_parsed.hour,
                minute=t_parsed.minute,
                second=t_parsed.second if "%S" in tfmt else 0,
                microsecond=0,
            )
            if cand <= now:
                cand = cand + timedelta(days=1)
            return cand, ""
        except ValueError:
            continue

    return None, f"Could not parse scheduled_time '{raw_st}'. Use 'YYYY-MM-DD HH:MM', 'HH:MM', or `delay_minutes`."


def run_due_scheduled_messages(path: Path | None = None, now_ts: float | None = None) -> list[dict[str, Any]]:
    """Execute all scheduled message jobs whose `due_epoch <= now_ts`."""
    cur_ts = float(time.time() if now_ts is None else now_ts)
    executed: list[dict[str, Any]] = []

    with _SCHED_LOCK:
        jobs = _load_jobs(path)
        due_ids: list[str] = []
        for j in jobs:
            if j.get("status") == "scheduled" and float(j.get("due_epoch") or 0) <= cur_ts:
                j["status"] = "dispatching"
                due_ids.append(str(j.get("id")))
        if due_ids:
            _save_jobs(jobs, path)

    if not due_ids:
        return executed

    for job_id in due_ids:
        jobs_now = _load_jobs(path)
        job = next((x for x in jobs_now if str(x.get("id")) == job_id), None)
        if not job:
            continue
        plat = str(job.get("platform") or "whatsapp").strip().lower()
        receiver = str(job.get("receiver") or "").strip()
        msg_text = str(job.get("message_text") or "").strip()
        subject = str(job.get("subject") or "").strip()
        res_txt = ""
        ok_flag = False
        try:
            if plat in ("gmail", "email", "mail"):
                from actions.gmail import gmail as _gmail_fn
                res_txt = _gmail_fn({"action": "send", "to": receiver, "subject": subject or "Scheduled Message", "body": msg_text})
                ok_flag = "sent" in res_txt.lower()
            else:
                from actions.send_message import send_message as _send_fn
                res_txt = _send_fn(
                    {
                        "action": "send",
                        "platform": plat,
                        "receiver": receiver,
                        "message_text": msg_text,
                        "_from_scheduler": True,
                    }
                )
                ok_flag = any(w in res_txt.lower() for w in ("sent", "পাঠানো"))
        except Exception as exc:
            res_txt = f"Dispatch error: {exc}"
            ok_flag = False

        with _SCHED_LOCK:
            latest = _load_jobs(path)
            for item in latest:
                if str(item.get("id")) == job_id:
                    item["status"] = "sent" if ok_flag else "failed"
                    item["dispatched_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    item["result"] = res_txt[:300]
                    executed.append(dict(item))
                    break
            _save_jobs(latest, path)

    return executed


def start_message_scheduler_daemon(poll_seconds: float = 12.0, player: Any = None) -> None:
    """Start the lightweight background watcher for scheduled messages (idempotent)."""
    global _DAEMON_STARTED
    with _SCHED_LOCK:
        if _DAEMON_STARTED:
            return
        _DAEMON_STARTED = True
        _DAEMON_STOP.clear()

    def _loop():
        while not _DAEMON_STOP.wait(timeout=max(3.0, poll_seconds)):
            try:
                fired = run_due_scheduled_messages()
                if fired and player and hasattr(player, "write_log"):
                    for jf in fired:
                        player.write_log(f"[Scheduled Msg] {jf.get('platform')}: {jf.get('receiver')} -> {jf.get('status')}")
            except Exception:
                pass

    t = threading.Thread(target=_loop, daemon=True, name="SonuScheduledMsgDaemon")
    t.start()


def schedule_message(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
    store_path: Path | None = None,
) -> str:
    """Isolated Scheduled Message Tool (`schedule` | `list` | `cancel` | `clear_completed` | `run_due`)."""
    params = dict(parameters or {})
    act = str(params.get("action") or "schedule").strip().lower()
    p = Path(store_path) if store_path else SCHEDULE_STORE_PATH

    if store_path is None:
        start_message_scheduler_daemon()

    if act in ("list", "status", "pending", "show"):
        jobs = _load_jobs(p)
        if not jobs:
            return "No scheduled messages in the queue."
        lines = ["Scheduled Messages Queue:"]
        for j in jobs[-20:]:
            lines.append(
                f"• [{j.get('id')}] ({j.get('status', 'scheduled').upper()}) "
                f"{j.get('platform', 'whatsapp').title()} → {j.get('receiver')} "
                f"at {j.get('scheduled_for')}: \"{str(j.get('message_text') or '')[:80]}\""
            )
        return "\n".join(lines)

    if act in ("cancel", "delete", "remove"):
        target_id = str(params.get("job_id") or params.get("id") or "").strip().lower()
        target_rec = str(params.get("receiver") or params.get("to") or "").strip().lower()
        with _SCHED_LOCK:
            jobs = _load_jobs(p)
            removed: list[dict[str, Any]] = []
            kept: list[dict[str, Any]] = []
            for j in jobs:
                jid = str(j.get("id") or "").lower()
                jrec = str(j.get("receiver") or "").lower()
                match = False
                if target_id and (jid == target_id or target_id in jid):
                    match = True
                elif not target_id and target_rec and target_rec in jrec and j.get("status") == "scheduled":
                    match = True
                if match and j.get("status") == "scheduled":
                    j["status"] = "cancelled"
                    removed.append(j)
                else:
                    kept.append(j)
            _save_jobs(kept, p)
        if not removed:
            return "No matching pending scheduled message found to cancel."
        return f"Cancelled {len(removed)} scheduled message(s) ({', '.join(str(x.get('id')) for x in removed)})."

    if act == "clear_completed":
        with _SCHED_LOCK:
            jobs = [j for j in _load_jobs(p) if j.get("status") == "scheduled"]
            _save_jobs(jobs, p)
        return f"Cleared completed/cancelled entries ({len(jobs)} pending remain)."

    if act == "run_due":
        ran = run_due_scheduled_messages(path=p)
        return f"Processed {len(ran)} due scheduled message(s)."

    # Default: `action == "schedule"`
    platform = str(params.get("platform") or "whatsapp").strip().lower()
    receiver = str(params.get("receiver") or params.get("to") or params.get("recipient") or "").strip()
    message_text = str(params.get("message_text") or params.get("message") or params.get("text") or "").strip()
    topic = str(params.get("topic") or "").strip()

    if not receiver:
        return "Please specify who (`receiver`) should receive the scheduled message."

    if not message_text and topic:
        from actions.send_message import _draft_social_message_with_ai
        message_text = _draft_social_message_with_ai(topic, receiver, platform)
    elif message_text:
        try:
            from core.studio.social_agent import optimize_social_message_text
            message_text = optimize_social_message_text(
                message_text, platform=platform, recipient=receiver, topic=topic
            )
        except Exception:
            pass

    if not message_text:
        return "Please specify `message_text` (or `topic`) for the scheduled message."

    target_dt, err = parse_future_schedule_time(params)
    if target_dt is None:
        return err

    job_id = f"sched-{uuid.uuid4().hex[:8]}"
    job_rec = {
        "id": job_id,
        "platform": platform,
        "receiver": receiver,
        "message_text": message_text,
        "subject": str(params.get("subject") or "").strip(),
        "scheduled_for": target_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "due_epoch": round(target_dt.timestamp(), 2),
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "scheduled",
    }
    with _SCHED_LOCK:
        jobs = _load_jobs(p)
        jobs.append(job_rec)
        _save_jobs(jobs, p)

    if player and hasattr(player, "write_log"):
        player.write_log(
            f"[Scheduled Msg] ⏰ Queued {platform} → {receiver} for {job_rec['scheduled_for']}"
        )
    return (
        f"Scheduled {platform.title()} message [{job_id}] to {receiver} for "
        f"{target_dt.strftime('%Y-%m-%d %H:%M')}: \"{message_text}\""
    )
