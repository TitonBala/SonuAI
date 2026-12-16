"""core/automation/task_supervisor.py — Human-Like Persistent Task & Commitment Supervisor (v2.5.1).

Fixes the core root causes discovered in `sonuai-2026-12-12_18-58-57.log`:
  1. Recurring / Periodic Task Execution (`"Every 30 to 40 seconds scroll down..."`):
     `Planner` + `AgentExecutor` previously ran once in 1s and exited (`Completed`), or tried
     to spawn a blocked PowerShell script via `cmd_control`. `TaskSupervisor` runs a dedicated
     1.0s background heartbeat independent of Gemini Live voice silence.
  2. Persistent Commitment Memory Across `GoAway` WebSocket Rotations & Restarts:
     Persists active commitments atomically to `active_tasks.json` in the `.Sonu_AI` vault
     and formats a live `[ACTIVE SUPERVISED TASKS & COMMITMENTS]` block injected into every
     Gemini Live session connect/rotation (`_build_config`).
  3. Ground-Truth Execution Verification & Human-Like Self-Correction:
     Every execution cycle checks whether the action genuinely succeeded (e.g. visual viewport
     delta on scroll, window availability, non-error tool output). On transient failure it
     refocuses/retries automatically; when a page genuinely hits its scroll limit twice in a
     row or an unrecoverable blocker appears, Sonu proactively speaks to the user naturally.
  4. Conflict Deduplication & Instant Voice Stop:
     Updating a recurring instruction (e.g. changing from `"scroll and refresh"` to
     `"scroll ONLY, do NOT refresh"`) automatically supersedes the old loop on the same domain.
"""
from __future__ import annotations

import json
import os
import random
import re
import tempfile
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

_DIGIT_TRANS = str.maketrans(
    "০১২৩৪৫৬৭৮৯०१२३४५६७८९",
    "01234567890123456789",
)

_WORD_NUMS: dict[str, float] = {
    "one": 1, "a": 1, "an": 1, "এক": 1, "একটা": 1, "একটি": 1, "एक": 1,
    "two": 2, "দুই": 2, "দু": 2, "दो": 2,
    "three": 3, "তিন": 3, "तीन": 3,
    "four": 4, "চার": 4, "चार": 4,
    "five": 5, "পাঁচ": 5, "पांच": 5, "पाँच": 5,
    "six": 6, "ছয়": 6, "ছয়": 6, "छह": 6,
    "seven": 7, "সাত": 7, "सात": 7,
    "eight": 8, "আট": 8, "आठ": 8,
    "nine": 9, "নয়": 9, "নয়": 9, "नौ": 9,
    "ten": 10, "দশ": 10, "दस": 10,
    "fifteen": 15, "পনেরো": 15, "পনের": 15, "पंद्रह": 15,
    "twenty": 20, "বিশ": 20, "কুড়ি": 20, "কুড়ি": 20, "बीस": 20,
    "twenty five": 25, "পঁচিশ": 25, "पच्चीस": 25,
    "thirty": 30, "তিরিশ": 30, "ত্রিশ": 30, "तीस": 30,
    "thirty five": 35, "পঁয়ত্রিশ": 35, "পঁয়ত্রিশ": 35, "पैंतीस": 35,
    "forty": 40, "চল্লিশ": 40, "चालीस": 40,
    "forty five": 45, "পঁয়তাল্লিশ": 45, "পঁয়তাল্লিশ": 45, "पैंतालीस": 45,
    "fifty": 50, "পঞ্চাশ": 50, "पचास": 50,
    "sixty": 60, "ষাট": 60, "साठ": 60,
    "half": 0.5, "আধা": 0.5, "आधा": 0.5,
}

# Soft-failure patterns returned as strings by tools when an action did NOT actually succeed
_SOFT_ERROR_PREFIXES: tuple[str, ...] = (
    "blocked for safety:",
    "error:",
    "unknown tool",
    "unknown action",
    "unknown vision action",
    "could not ",
    "refused to ",
    "no open browser",
    "no active sonu browser",
    "tool '",
    "failed:",
    "action blocked:",
)


def is_tool_output_failure(result_text: str) -> tuple[bool, str]:
    """Inspect a tool's return string and classify whether it silently failed."""
    txt = (result_text or "").strip()
    if not txt:
        return False, ""
    low = txt.lower()
    if low.startswith("blocked for safety:"):
        return True, "safety_blocked"
    if "timed out after" in low and "stopped to protect" in low:
        return True, "timeout"
    if "viewport pixels stayed unchanged" in low:
        return True, "scroll_unchanged"
    for pfx in _SOFT_ERROR_PREFIXES:
        if low.startswith(pfx):
            return True, "tool_error"
    return False, ""


def _normalize_numbers_in_text(text: str) -> str:
    s = (text or "").translate(_DIGIT_TRANS)
    # Replace standalone multi-word then single-word numbers
    for word, val in sorted(_WORD_NUMS.items(), key=lambda kv: -len(kv[0])):
        num_str = str(int(val)) if float(val).is_integer() else str(val)
        s = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", num_str, s, flags=re.IGNORECASE)
    return s


def _unit_multiplier(unit_raw: str) -> float:
    u = (unit_raw or "").strip().lower()
    if any(k in u for k in ("hour", "hr", "ঘণ্টা", "ঘন্টা", "घंटा", "घंटे", "ghonta")):
        return 3600.0
    if any(k in u for k in ("min", "মিনিট", "मिनट", "minit")):
        return 60.0
    return 1.0


def parse_recurring_spec(goal: str) -> Optional[dict[str, Any]]:
    """Detect whether `goal` describes a recurring / periodic / continuous task, and extract:
      - `domain`: 'scroll' | 'refresh' | 'check_screen' | 'general_loop'
      - `tool_name` & `tool_args` & optional `extra_steps`
      - `min_interval_s`, `max_interval_s`
      - `max_cycles` (optional int)
      - `duration_limit_s` (optional float)
      - `forbid_refresh` (bool)
    Returns `None` when `goal` is an ordinary one-shot task.
    """
    raw = (goal or "").strip()
    if not raw:
        return None
    norm = _normalize_numbers_in_text(raw)
    low = norm.lower()

    # Never treat software/studio project descriptions as desktop recurring loops
    if any(
        w in low
        for w in (
            "create a website", "build a website", "create an app", "build an app",
            "html", "react", "laravel", "apk", "portfolio", "dashboard project",
        )
    ):
        return None

    # 1. Check for explicit recurring / periodic cues (EN / BN / Banglish / HI)
    has_recurring_cue = bool(
        re.search(
            r"(\bevery\b|\bperiodically\b|\brepeatedly\b|\bkeep\s+\w+ing\b|\bcontinuous(?:ly)?\s+loop\b|"
            r"\bcontinue\s+this\s+loop\b|\buntil\s+(?:stopped|instructed|told|cancelled|i\s+say)\b|"
            r"\binterval\b|পরপর|পর\s*পর|প্রতি\s*\d+|বারবার|করতে\s+থাকো|করতে\s+থাকবে|চালিয়ে\s+যাও|"
            r"চলতে\s+থাকবে|যতক্ষণ\s+না|हर\s*\d+|बार-बार|लगातार|करते\s+रहो|जब\s+तक|"
            r"\bpor\s*por\b|\bkorte\s+thako\b)",
            low,
            re.IGNORECASE,
        )
    )
    if not has_recurring_cue:
        return None

    # 2. Extract interval range ("30 to 40 seconds", "30-40 sec", "30 থেকে 40 সেকেন্ড", "30 से 40 सेकंड")
    unit_pat = (
        r"(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|"
        r"সেকেন্ড|মিনিট|ঘণ্টা|ঘন্টা|सेकंड|सेकण्ड|मिनट|घंटा|घंटे|sec|min)"
    )
    min_s: Optional[float] = None
    max_s: Optional[float] = None

    m_range = re.search(
        rf"(\d+(?:\.\d+)?)\s*(?:to|[-–~]|থেকে|বা|থেকে\s*প্রায়|theke|se|से|या)\s*(\d+(?:\.\d+)?)\s*{unit_pat}",
        low,
        re.IGNORECASE,
    )
    if m_range:
        a = float(m_range.group(1))
        b = float(m_range.group(2))
        mult = _unit_multiplier(m_range.group(3))
        lo, hi = min(a, b) * mult, max(a, b) * mult
        min_s, max_s = max(5.0, lo), max(5.0, hi)
    else:
        # Single numeric interval: "every 35 seconds", "প্রতি 30 সেকেন্ড পরপর", "हर 40 सेकंड"
        m_single = re.search(
            rf"(?:every|প্রতি|প্রত্যেক|हर|প্রায়|roughly|around)?\s*(\d+(?:\.\d+)?)\s*{unit_pat}\s*(?:পরপর|পর\s*পর|অন্তর|later|interval|में|बाद)?",
            low,
            re.IGNORECASE,
        )
        if m_single:
            val = float(m_single.group(1)) * _unit_multiplier(m_single.group(2))
            min_s = max_s = max(5.0, val)
        elif re.search(r"\bevery\s+minute\b|প্রতি\s+মিনিটে|हर\s+मिनट", low):
            min_s = max_s = 60.0
        elif re.search(r"\bevery\s+hour\b|প্রতি\s+ঘণ্টায়|প্রতি\s+ঘন্টায়|हर\s+घंटे", low):
            min_s = max_s = 3600.0

    # Default sensible cadence if user said "keep scrolling periodically" without a number
    if min_s is None or max_s is None:
        min_s, max_s = 30.0, 35.0

    # 3. Extract optional cycle cap ("5 times", "৫ বার", "5 बार") or duration cap ("for 10 minutes")
    max_cycles: Optional[int] = None
    m_times = re.search(r"(\d+)\s*(?:times|বার|बार)\b", low)
    if m_times and not re.search(r"scrolled\s+(?:down|up)\s+\d+\s+times", low):
        c_val = int(m_times.group(1))
        if 1 <= c_val <= 500:
            max_cycles = c_val

    duration_limit_s: Optional[float] = None
    m_for = re.search(rf"\bfor\s+(\d+(?:\.\d+)?)\s*{unit_pat}", low)
    if m_for:
        d_val = float(m_for.group(1)) * _unit_multiplier(m_for.group(2))
        if d_val > max_s:
            duration_limit_s = d_val

    # 4. Negative-constraint guard (e.g. "Do NOT refresh the page", "রিফ্রেশ করো না")
    forbid_refresh = bool(
        re.search(
            r"(?:do\s+not|don'?t|never|without|no)\s+(?:refresh|reload)|"
            r"(?:রিফ্রেশ|রিলোড)\s*(?:করো\s*না|করবে\s*না|না|দরকার\s*নেই)|"
            r"(?:refresh|reload)\s*(?:koro\s*na|korbe\s*na|mat\s*karo|नहीं|मत)",
            low,
            re.IGNORECASE,
        )
    )
    wants_refresh = (not forbid_refresh) and bool(
        re.search(r"\b(?:refresh|reload|রিফ্রেশ|রিলোড|रिफ्रेश)\b", low, re.IGNORECASE)
    )

    # 4b. Conditional stop-when target ("until Submit appears", "stop when Done")
    stop_when_text = ""
    m_cond = re.search(
        r"(?:until\s+(?:you\s+(?:see|find)\s+)?|stop\s+when\s+|যতক্ষণ\s+না\s+|जब\s+तक\s+)"
        r"['\"“”]?([^.,;!\n'\"“”]{3,48})['\"“”]?",
        raw,
        re.IGNORECASE,
    )
    if m_cond:
        cand_cond = m_cond.group(1).strip()
        cand_cond = re.sub(
            r"\s*(?:appears?|shows?\s+up|is\s+visible|দেখা\s+যায়|দেখা\s+যায়|আসে|दिखे|आए)\s*$",
            "",
            cand_cond,
            flags=re.IGNORECASE,
        ).strip()
        if cand_cond and not re.search(
            r"\b(?:instructed|stopped|told|otherwise|say\s+stop|বলব|বলবো|থামতে)\b",
            cand_cond,
            re.IGNORECASE,
        ):
            stop_when_text = cand_cond[:48]

    # 5. Classify action domain & primary tool
    wants_scroll = bool(
        re.search(r"\b(?:scroll|scrolling|স্ক্রল|স্ক্রোল|स्क्रॉल)\b", low, re.IGNORECASE)
    )
    if wants_scroll:
        direction = "up" if re.search(
            r"\b(?:scroll(?:ing)?\s+(?:back\s+)?up|towards?\s+the\s+top|back\s+to\s+top|উপরে|উপরের\s+দিকে|ऊपर)\b",
            low,
            re.IGNORECASE,
        ) else "down"
        browser_hint = ""
        for b_cand in ("chrome", "edge", "brave", "firefox", "opera"):
            if b_cand in low:
                browser_hint = b_cand
                break
        target_tab = ""
        strict_tab = bool(re.search(r"\b(?:only|must\s+only|do\s+not\s+scroll\s+any\s+other)\b", low, re.IGNORECASE))
        m_qtab = re.search(r'["\'“”]([^"\'“”]{2,45})["\'“”]\s*(?:website|tab|page)?', raw, re.IGNORECASE)
        if m_qtab:
            cand_t = m_qtab.group(1).strip()
            if cand_t.lower() not in ("scroll", "down", "up", "active", "browser"):
                target_tab = cand_t
        elif strict_tab:
            m_only = re.search(r"\bonly\s+(?:be\s+)?(?:the\s+)?([A-Za-z0-9._\-]{3,36})\s+(?:website|tab|page)\b", raw, re.IGNORECASE)
            if m_only:
                target_tab = m_only.group(1).strip()
        explicit_pc = bool(browser_hint) or bool(
            re.search(r"\b(?:desktop|pc|laptop|windows|browser\s+tab|পিসি|ল্যাপটপ|पीसी)\b", low)
        )
        explicit_mobile = bool(
            re.search(
                r"\b(?:mobile|phone|android|tiktok|reels|shorts|মোবাইল|মোবাইলে|ফোন|ফোনে|টিকটক|রিলস|मोबाइल|फ़ोन|टिकटॉक)\b",
                low,
            )
        )
        mobile_screen_active = False
        if not explicit_pc and not explicit_mobile:
            try:
                from core.mobile.mobile_bridge import get_mobile_bridge
                snap_m = get_mobile_bridge().get_status_snapshot()
                prim_m = snap_m.get("primary_device") or {}
                if snap_m.get("connected") and bool(prim_m.get("screen_sharing")):
                    mobile_screen_active = True
            except Exception:
                mobile_screen_active = False

        if explicit_mobile or mobile_screen_active:
            mob_extra: list[dict[str, Any]] = []
            if re.search(r"\b(?:like|লাইক|लाइक)\b", low):
                mob_extra.append({"tool": "mobile_control", "args": {"action": "tap", "text": "like"}})
            # In TikTok/Reels/Shorts, advancing to the next video means scrolling down (finger swipes up)!
            mob_dir = "down" if re.search(r"\b(?:next\s+video|tiktok|reels|shorts|পরের\s+ভিডিও)\b", low) else direction
            return {
                "domain": "scroll",
                "tool_name": "mobile_control",
                "tool_args": {"action": "scroll", "direction": mob_dir},
                "extra_steps": mob_extra,
                "min_interval_s": float(min_s),
                "max_interval_s": float(max_s),
                "max_cycles": max_cycles,
                "duration_limit_s": duration_limit_s,
                "forbid_refresh": True,
                "stop_when_text": stop_when_text,
            }

        extra_steps: list[dict[str, Any]] = []
        if wants_refresh:
            extra_steps.append(
                {
                    "tool": "computer_control",
                    "args": {"action": "press", "key": "f5"},
                }
            )
        return {
            "domain": "scroll",
            "tool_name": "browser_control",
            "tool_args": {
                "action": "scroll",
                "direction": direction,
                "amount": 550,
                **({"browser_name": browser_hint} if browser_hint else {}),
                **({"tab": target_tab, "strict_tab_only": bool(strict_tab)} if target_tab else {}),
            },
            "extra_steps": extra_steps,
            "min_interval_s": float(min_s),
            "max_interval_s": float(max_s),
            "max_cycles": max_cycles,
            "duration_limit_s": duration_limit_s,
            "forbid_refresh": forbid_refresh,
            "stop_when_text": stop_when_text,
        }

    if wants_refresh:
        return {
            "domain": "refresh",
            "tool_name": "computer_control",
            "tool_args": {"action": "press", "key": "f5"},
            "extra_steps": [],
            "min_interval_s": float(min_s),
            "max_interval_s": float(max_s),
            "max_cycles": max_cycles,
            "duration_limit_s": duration_limit_s,
            "forbid_refresh": False,
            "stop_when_text": stop_when_text,
        }

    if re.search(r"\b(?:screen|watch|check|monitor|দেখো|চেক|স্ক্রিন|स्क्रीन|चेक)\b", low):
        return {
            "domain": "check_screen",
            "tool_name": "screen_process",
            "tool_args": {"angle": "screen", "text": raw[:240]},
            "extra_steps": [],
            "min_interval_s": float(min_s),
            "max_interval_s": float(max_s),
            "max_cycles": max_cycles,
            "duration_limit_s": duration_limit_s,
            "forbid_refresh": forbid_refresh,
            "stop_when_text": stop_when_text,
        }

    return {
        "domain": "general_loop",
        "tool_name": "agent_executor_once",
        "tool_args": {"goal": raw},
        "extra_steps": [],
        "min_interval_s": max(15.0, float(min_s)),
        "max_interval_s": max(15.0, float(max_s)),
        "max_cycles": max_cycles,
        "duration_limit_s": duration_limit_s,
        "forbid_refresh": forbid_refresh,
        "stop_when_text": stop_when_text,
    }


def detect_natural_stop_command(user_text: str, has_active_tasks: bool) -> Optional[str]:
    """Return a target domain (`'scroll'`, `'refresh'`, `'all'`) if the user verbally
    commanded Sonu to stop an active recurring task, else `None`."""
    if not has_active_tasks:
        return None
    raw = (user_text or "").strip()
    if len(raw) < 3:
        return None
    low = raw.lower()

    # Domain-specific stop ("স্ক্রল বন্ধ করো", "stop scrolling", "আর স্ক্রল করতে হবে না", "स्क्रॉल बंद करो")
    if re.search(
        r"(?:stop|cancel|pause|halt|end|quit|no\s+more)\s+(?:the\s+)?(?:auto\s*)?(?:scroll|scrolling)|"
        r"(?:স্ক্রল|স্ক্রোল)\s*(?:করা\s*)?(?:বন্ধ|থামাও|থামো|বাদ|লাগবে\s*না|করতে\s*হবে\s*না|স্টপ)|"
        r"(?:আর\s*)?(?:স্ক্রল|স্ক্রোল)\s*(?:করো\s*না|করবে\s*না|করতে\s*হবে\s*না)|"
        r"(?:स्क्रॉल|स्क्रॉलिंग)\s*(?:बंद|रोको|मत\s*करो|रुक)",
        low,
        re.IGNORECASE,
    ):
        return "scroll"

    if re.search(
        r"(?:stop|cancel)\s+(?:the\s+)?(?:auto\s*)?(?:refresh|refreshing|loop|task|repeating)|"
        r"(?:চলমান\s*কাজ|লুপ|অটো\s*টাস্ক|রিফ্রেশ)\s*(?:বন্ধ|থামাও|বাতিল)|"
        r"(?:কাজটি|টাস্কটি|টাস্কটা)\s*(?:বন্ধ\s*করো|থামাও|বাতিল\s*করো)",
        low,
        re.IGNORECASE,
    ):
        return "all"

    return None


@dataclass
class SupervisedCommitment:
    task_id: str
    goal: str
    domain: str
    kind: str  # "recurring" | "reminder_once"
    tool_name: str
    tool_args: dict[str, Any] = field(default_factory=dict)
    extra_steps: list[dict[str, Any]] = field(default_factory=list)
    min_interval_s: float = 30.0
    max_interval_s: float = 40.0
    created_at: float = field(default_factory=time.time)
    last_run_at: float = 0.0
    next_run_at: float = 0.0
    max_cycles: Optional[int] = None
    duration_limit_s: Optional[float] = None
    cycles_completed: int = 0
    consecutive_unchanged: int = 0
    consecutive_failures: int = 0
    status: str = "active"  # active | completed | cancelled | paused_attention
    last_verified_result: str = ""
    forbid_refresh: bool = True
    pinned_hwnd: int = 0
    pinned_title: str = ""
    stop_when_text: str = ""
    last_dhash: Optional[int] = None

    def sample_next_delay(self) -> float:
        lo = max(5.0, float(self.min_interval_s))
        hi = max(lo, float(self.max_interval_s))
        if abs(hi - lo) < 0.05:
            return lo
        return round(random.uniform(lo, hi), 2)


class TaskSupervisor:
    """Persistent, self-verifying background task & commitment supervisor."""

    def __init__(self, storage_path: Optional[Path] = None):
        self._lock = threading.RLock()
        self._storage_path = storage_path or self._default_storage_path()
        self._tasks: dict[str, SupervisedCommitment] = {}
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._speak_cb: Optional[Callable[[str], None]] = None
        self._ui_log_cb: Optional[Callable[[str], None]] = None
        self._is_agent_off_cb: Optional[Callable[[], bool]] = None
        self._on_state_change_cb: Optional[Callable[[], None]] = None
        self._last_manual_scroll_ts: float = 0.0
        self._executing_ids: set[str] = set()
        self._load_from_disk()

    @staticmethod
    def _default_storage_path() -> Path:
        try:
            from memory.lifelong_engine import resolve_c_drive_hidden_vault
            vault = resolve_c_drive_hidden_vault()
            return vault / "active_tasks.json"
        except Exception:
            p = Path(tempfile.gettempdir()) / "sonuai_active_tasks.json"
            return p

    def configure_callbacks(
        self,
        speak_cb: Optional[Callable[[str], None]] = None,
        ui_log_cb: Optional[Callable[[str], None]] = None,
        is_agent_off_cb: Optional[Callable[[], bool]] = None,
        on_state_change_cb: Optional[Callable[[], None]] = None,
    ) -> None:
        with self._lock:
            if speak_cb is not None:
                self._speak_cb = speak_cb
            if ui_log_cb is not None:
                self._ui_log_cb = ui_log_cb
            if is_agent_off_cb is not None:
                self._is_agent_off_cb = is_agent_off_cb
            if on_state_change_cb is not None:
                self._on_state_change_cb = on_state_change_cb

    def note_direct_scroll_executed(self) -> None:
        """Record when a direct `browser_control(scroll)` just ran so if Gemini immediately
        registers the recurring loop 1s later, Cycle #1 doesn't double-jump."""
        with self._lock:
            self._last_manual_scroll_ts = time.time()

    def _notify_state_changed(self) -> None:
        self._save_to_disk()
        cb = self._on_state_change_cb
        if cb is not None:
            try:
                cb()
            except Exception:
                pass

    def _load_from_disk(self) -> None:
        with self._lock:
            if not self._storage_path.exists():
                return
            try:
                raw = json.loads(self._storage_path.read_text(encoding="utf-8"))
                items = raw.get("tasks", []) if isinstance(raw, dict) else []
                now = time.time()
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    st = str(item.get("status", ""))
                    if st != "active":
                        continue
                    # Drop stale reminders/loops older than 12 hours from a previous day
                    if now - float(item.get("created_at", now)) > 43200.0:
                        continue
                    tc = SupervisedCommitment(
                        task_id=str(item["task_id"]),
                        goal=str(item["goal"]),
                        domain=str(item.get("domain", "general_loop")),
                        kind=str(item.get("kind", "recurring")),
                        tool_name=str(item.get("tool_name", "browser_control")),
                        tool_args=dict(item.get("tool_args") or {}),
                        extra_steps=list(item.get("extra_steps") or []),
                        min_interval_s=float(item.get("min_interval_s", 30.0)),
                        max_interval_s=float(item.get("max_interval_s", 40.0)),
                        created_at=float(item.get("created_at", now)),
                        last_run_at=float(item.get("last_run_at", 0.0)),
                        next_run_at=max(now + 4.0, float(item.get("next_run_at", now + 10.0))),
                        max_cycles=item.get("max_cycles"),
                        duration_limit_s=item.get("duration_limit_s"),
                        cycles_completed=int(item.get("cycles_completed", 0)),
                        consecutive_unchanged=0,
                        consecutive_failures=0,
                        status="active",
                        last_verified_result=str(item.get("last_verified_result", "")),
                        forbid_refresh=bool(item.get("forbid_refresh", True)),
                        pinned_hwnd=0,
                        pinned_title=str(item.get("pinned_title", "")),
                        stop_when_text=str(item.get("stop_when_text", "")),
                    )
                    self._tasks[tc.task_id] = tc
            except Exception as e:
                print(f"[TaskSupervisor] ⚠️ Load warning: {e}")

    def _save_to_disk(self) -> None:
        with self._lock:
            try:
                self._storage_path.parent.mkdir(parents=True, exist_ok=True)
                active_or_recent = [
                    asdict(t)
                    for t in sorted(self._tasks.values(), key=lambda x: x.created_at)[-20:]
                ]
                tmp = self._storage_path.with_suffix(".json.tmp")
                tmp.write_text(
                    json.dumps({"updated_at": time.time(), "tasks": active_or_recent}, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                os.replace(tmp, self._storage_path)
            except Exception as e:
                print(f"[TaskSupervisor] ⚠️ Save warning: {e}")

    def start(self) -> None:
        with self._lock:
            if self._running and self._thread and self._thread.is_alive():
                return
            self._running = True
            self._thread = threading.Thread(
                target=self._loop,
                daemon=True,
                name="SonuTaskSupervisor",
            )
            self._thread.start()
            print("[TaskSupervisor] ✅ Active Task & Commitment Supervisor started")

    def stop(self) -> None:
        with self._lock:
            self._running = False

    # ── Registration APIs ─────────────────────────────────────────────────────

    def register_recurring_from_goal(
        self,
        goal: str,
        spec: Optional[dict[str, Any]] = None,
        run_first_cycle_now: bool = True,
    ) -> Optional[SupervisedCommitment]:
        parsed = spec or parse_recurring_spec(goal)
        if parsed is None:
            return None
        self.start()

        now = time.time()
        domain = str(parsed["domain"])
        replaced_ids: list[str] = []

        # P1: Pin the active non-Sonu target window (HWND + Title) at task registration!
        pinned_hwnd = 0
        pinned_title = ""
        if domain in ("scroll", "refresh", "check_screen"):
            try:
                from core.automation.browser_tab_manager import list_visible_windows
                wins = list_visible_windows(include_sonu=False)
                fg_wins = [w for w in wins if w.get("is_foreground") and not w.get("is_minimized")]
                cand_w = fg_wins[0] if fg_wins else next((w for w in wins if w.get("is_browser") and not w.get("is_minimized")), None)
                if cand_w:
                    pinned_hwnd = int(cand_w.get("hwnd") or 0)
                    pinned_title = str(cand_w.get("title") or "")[:90]
            except Exception:
                pass

        with self._lock:
            # Supersede any existing active recurring loop on the SAME domain
            # (e.g. replacing "scroll + refresh" with "scroll ONLY, do NOT refresh"!)
            for tid, existing in list(self._tasks.items()):
                if existing.status == "active" and existing.kind == "recurring" and existing.domain == domain:
                    existing.status = "cancelled"
                    replaced_ids.append(tid)

            task_id = "sup_" + uuid.uuid4().hex[:6]
            just_scrolled = (domain == "scroll") and ((now - self._last_manual_scroll_ts) <= 5.0)
            t_args = dict(parsed.get("tool_args") or {})
            if domain == "scroll" and pinned_hwnd > 0:
                t_args["pinned_hwnd"] = pinned_hwnd
            tc = SupervisedCommitment(
                task_id=task_id,
                goal=goal.strip(),
                domain=domain,
                kind="recurring",
                tool_name=str(parsed["tool_name"]),
                tool_args=t_args,
                extra_steps=list(parsed.get("extra_steps") or []),
                min_interval_s=float(parsed["min_interval_s"]),
                max_interval_s=float(parsed["max_interval_s"]),
                created_at=now,
                next_run_at=(now + 0.25) if (run_first_cycle_now and not just_scrolled) else (now + random.uniform(float(parsed["min_interval_s"]), float(parsed["max_interval_s"]))),
                max_cycles=parsed.get("max_cycles"),
                duration_limit_s=parsed.get("duration_limit_s"),
                cycles_completed=(1 if just_scrolled else 0),
                last_verified_result=("Initial scroll already verified just now" if just_scrolled else "Scheduled & armed"),
                forbid_refresh=bool(parsed.get("forbid_refresh", True)),
                pinned_hwnd=pinned_hwnd,
                pinned_title=pinned_title,
                stop_when_text=str(parsed.get("stop_when_text") or ""),
            )
            self._tasks[task_id] = tc
            if replaced_ids:
                print(f"[TaskSupervisor] ♻️ Superseded prior {domain} loop(s) {replaced_ids} -> [{task_id}]")
            print(
                f"[TaskSupervisor] 📌 Registered recurring [{task_id}] domain={domain} "
                f"every {tc.min_interval_s:.0f}-{tc.max_interval_s:.0f}s (forbid_refresh={tc.forbid_refresh})"
            )
            self._notify_state_changed()
            return tc

    def register_timed_reminder(self, seconds: float, message: str) -> SupervisedCommitment:
        """Persistent in-app voice + toast reminder (survives reconnects & restarts)."""
        self.start()
        now = time.time()
        delay = max(5.0, float(seconds))
        with self._lock:
            task_id = "rem_" + uuid.uuid4().hex[:6]
            tc = SupervisedCommitment(
                task_id=task_id,
                goal=f"Reminder: {message}",
                domain="reminder",
                kind="reminder_once",
                tool_name="reminder_alert",
                tool_args={"message": message},
                min_interval_s=delay,
                max_interval_s=delay,
                created_at=now,
                next_run_at=now + delay,
                max_cycles=1,
            )
            self._tasks[task_id] = tc
            self._notify_state_changed()
            return tc

    def cancel(self, selector: str = "all") -> list[SupervisedCommitment]:
        """Cancel matching active supervised tasks (`'all'`, `'latest'`, domain `'scroll'`, or exact `task_id`)."""
        sel = (selector or "all").strip().lower()
        cancelled: list[SupervisedCommitment] = []
        with self._lock:
            active = [t for t in self._tasks.values() if t.status == "active"]
            if not active:
                return []
            if sel in ("all", "*", "everything"):
                targets = active
            elif sel in ("latest", "last", "current"):
                targets = [max(active, key=lambda x: x.created_at)]
            else:
                targets = [
                    t for t in active
                    if t.task_id.lower() == sel
                    or sel in t.task_id.lower()
                    or t.domain.lower() == sel
                    or sel in t.goal.lower()
                ]
            for t in targets:
                t.status = "cancelled"
                cancelled.append(t)
            if cancelled:
                print(f"[TaskSupervisor] 🛑 Cancelled: {[t.task_id for t in cancelled]}")
                self._notify_state_changed()
        return cancelled

    def has_active_tasks(self) -> bool:
        with self._lock:
            return any(t.status == "active" for t in self._tasks.values())

    def get_active_tasks(self) -> list[dict[str, Any]]:
        now = time.time()
        with self._lock:
            out = []
            for t in sorted(self._tasks.values(), key=lambda x: x.created_at):
                if t.status != "active":
                    continue
                out.append(
                    {
                        "task_id": t.task_id,
                        "goal": t.goal,
                        "domain": t.domain,
                        "kind": t.kind,
                        "interval_str": (
                            f"{t.min_interval_s:.0f}s"
                            if abs(t.max_interval_s - t.min_interval_s) < 0.5
                            else f"{t.min_interval_s:.0f}-{t.max_interval_s:.0f}s"
                        ),
                        "cycles_completed": t.cycles_completed,
                        "max_cycles": t.max_cycles,
                        "next_in_s": max(0, round(t.next_run_at - now)),
                        "last_verified_result": t.last_verified_result,
                        "status": t.status,
                        "pinned_title": t.pinned_title,
                        "stop_when_text": t.stop_when_text,
                    }
                )
            return out

    def get_live_badge_text(self) -> str:
        """Return a compact 1-line status badge for Desktop & Mobile HUD (or `""` if idle)."""
        active = self.get_active_tasks()
        if not active:
            return ""
        top = active[0]
        dom_icon = "🔄" if top["domain"] == "scroll" else ("⏰" if top["domain"] == "reminder" else "⚡")
        dom_lbl = top["domain"].replace("_", " ").title()
        extra_n = f" (+{len(active) - 1})" if len(active) > 1 else ""
        return (
            f"{dom_icon} {dom_lbl}{extra_n} · Next {top['next_in_s']}s · "
            f"{top['cycles_completed']}x Verified"
        )

    def get_all_summaries(self, limit: int = 8) -> list[dict[str, Any]]:
        now = time.time()
        with self._lock:
            items = sorted(self._tasks.values(), key=lambda x: x.created_at)[-limit:]
            return [
                {
                    "task_id": t.task_id,
                    "goal": t.goal[:90],
                    "status": t.status,
                    "cycles": t.cycles_completed,
                    "next_in_s": max(0, round(t.next_run_at - now)) if t.status == "active" else None,
                    "last_verified": t.last_verified_result[:90],
                }
                for t in items
            ]

    def format_active_commitments_for_prompt(self) -> str:
        active = self.get_active_tasks()
        if not active:
            return ""
        lines = [
            "[ACTIVE SUPERVISED TASKS & ONGOING COMMITMENTS — NEVER FORGET THESE]",
            "You are currently executing and supervising these active background tasks automatically:",
        ]
        for a in active:
            cyc_s = (
                f"{a['cycles_completed']}/{a['max_cycles']}"
                if a["max_cycles"]
                else f"{a['cycles_completed']} cycles done (continuous)"
            )
            lines.append(
                f"- ID `{a['task_id']}` [{a['domain']} · every {a['interval_str']} · {cyc_s} · next in {a['next_in_s']}s]: "
                f"{a['goal'][:140]} | Last verified: {a['last_verified_result'][:100]}"
            )
        lines.append(
            "RULE: Do NOT forget these ongoing tasks! They run automatically on exact timer ticks in the background. "
            "If the user asks to stop/cancel/change them, call `task_manager(action='cancel', task_id='all')` or update as requested.\n"
        )
        return "\n".join(lines)

    # ── Execution, Verification & Self-Correction Loop ────────────────────────

    def _loop(self) -> None:
        while self._running:
            try:
                if self._is_agent_off_cb and self._is_agent_off_cb():
                    time.sleep(1.5)
                    continue
                self._tick()
            except Exception as e:
                print(f"[TaskSupervisor] ⚠️ Loop error: {e}")
            time.sleep(1.0)

    def _tick(self) -> None:
        now = time.time()
        due: list[SupervisedCommitment] = []

        with self._lock:
            for t in list(self._tasks.values()):
                if t.status != "active":
                    continue
                if t.duration_limit_s and (now - t.created_at) >= t.duration_limit_s:
                    t.status = "completed"
                    t.last_verified_result = "Completed scheduled duration."
                    self._notify_state_changed()
                    self._announce(
                        f"[SYSTEM EVENT — SUPERVISED TASK COMPLETED]: Your scheduled task ({t.goal[:90]}) finished its requested duration after {t.cycles_completed} verified cycles. Tell the user warmly in 1 short sentence!"
                    )
                    continue
                if t.task_id not in self._executing_ids and now >= t.next_run_at:
                    self._executing_ids.add(t.task_id)
                    due.append(t)

        for t in due:
            threading.Thread(
                target=self._execute_and_verify_cycle,
                args=(t,),
                daemon=True,
                name=f"SupCycle-{t.task_id}",
            ).start()

    def _execute_single_tool(self, tool_name: str, tool_args: dict[str, Any]) -> str:
        if tool_name == "mobile_control":
            from actions.mobile_control import mobile_control
            return mobile_control(parameters=dict(tool_args), player=None) or "Done."
        if tool_name == "browser_control":
            from actions.browser_control import browser_control
            return browser_control(parameters=dict(tool_args), player=None) or "Done."
        if tool_name == "computer_control":
            from actions.computer_control import computer_control
            return computer_control(parameters=dict(tool_args), player=None) or "Done."
        if tool_name == "screen_process":
            from actions.screen_processor import screen_process
            return screen_process(parameters=dict(tool_args), player=None) or "Done."
        if tool_name == "agent_executor_once":
            from agent.executor import AgentExecutor
            return AgentExecutor().execute(goal=str(tool_args.get("goal", "")), speak=None)
        from agent.executor import _call_tool_with_timeout
        return _call_tool_with_timeout(tool_name, dict(tool_args), None)

    def _self_correct_and_retry(self, t: SupervisedCommitment, first_out: str, err_kind: str) -> tuple[bool, str]:
        """Human-like verification recovery when Attempt 1 did not cleanly succeed."""
        if t.status != "active":
            return False, first_out

        # Case A: Scroll viewport stayed unchanged — try re-activating topmost browser window + larger scroll step
        if err_kind == "scroll_unchanged" and t.domain == "scroll":
            try:
                from core.automation.browser_tab_manager import (
                    activate_window_hwnd,
                    list_visible_windows,
                    verified_scroll_viewport,
                )
                browsers = [w for w in list_visible_windows(include_sonu=False) if w.get("is_browser") and not w.get("is_minimized")]
                if browsers:
                    activate_window_hwnd(int(browsers[0]["hwnd"]))
                    time.sleep(0.18)
                retry_out = verified_scroll_viewport(
                    direction=str(t.tool_args.get("direction", "down")),
                    amount=int(t.tool_args.get("amount", 550)) + 220,
                    target_hint=str(t.tool_args.get("browser_name", "")),
                )
                bad2, _ = is_tool_output_failure(retry_out)
                if not bad2:
                    return True, retry_out
                return False, retry_out
            except Exception:
                return False, first_out

        # Case B: Transient tool/window error — wait briefly and retry once
        time.sleep(0.6)
        try:
            retry_out = self._execute_single_tool(t.tool_name, t.tool_args)
            bad2, _ = is_tool_output_failure(retry_out)
            return (not bad2), retry_out
        except Exception as e:
            return False, f"Error: {e}"

    def _check_conditional_stop_target(self, t: SupervisedCommitment, out_str: str) -> bool:
        """Check tool output first, then optional local screen OCR behind screen consent."""
        needle = (t.stop_when_text or "").strip().lower()
        if not needle:
            return False
        if needle in (out_str or "").lower():
            return True
        try:
            from core.privacy import is_enabled
            if not is_enabled("screen"):
                return False
        except Exception:
            return False
        try:
            from core.automation.uia_bridge import compute_screen_dhash, hamming_distance_64
            cur_hash = compute_screen_dhash()
            if cur_hash is not None and t.last_dhash is not None and hamming_distance_64(cur_hash, t.last_dhash) <= 2:
                return False
            t.last_dhash = cur_hash
        except Exception:
            pass
        try:
            from vision import ocr_engine
            if hasattr(ocr_engine, "read_screen_text"):
                txt = str(ocr_engine.read_screen_text() or "").lower()
                if needle in txt:
                    return True
        except Exception:
            pass
        return False

    def _execute_and_verify_cycle(self, t: SupervisedCommitment) -> None:
        try:
            if t.status != "active":
                return

            # 1. One-shot timed reminder
            if t.kind == "reminder_once":
                msg = str(t.tool_args.get("message", "Reminder"))
                with self._lock:
                    t.cycles_completed = 1
                    t.last_run_at = time.time()
                    t.status = "completed"
                    t.last_verified_result = f"Fired reminder: {msg}"
                    self._notify_state_changed()
                try:
                    from actions.notifications import notify
                    notify({"title": "Sonu AI Reminder", "message": msg}, None)
                except Exception:
                    pass
                self._log_ui(f"⏰ Reminder: {msg}")
                self._announce(
                    f"[SYSTEM EVENT — SCHEDULED REMINDER DUE NOW]: Remind the user warmly right now in their active language: '{msg}'"
                )
                return

            # P1 Human-Input Auto-Yield + Wrong-Window Guard (PC window tasks only; never block mobile_control!)
            if (
                t.tool_name != "mobile_control"
                and t.domain in ("scroll", "refresh")
                and t.cycles_completed >= 1
                and not os.environ.get("PYTEST_CURRENT_TEST")
            ):
                try:
                    from core.automation.uia_bridge import get_seconds_since_last_human_input
                    idle_s = get_seconds_since_last_human_input()
                    if idle_s < 5.5:
                        with self._lock:
                            t.next_run_at = time.time() + 6.0
                            t.last_verified_result = f"Polite yield: user active {idle_s:.1f}s ago"
                            self._notify_state_changed()
                        print(f"[TaskSupervisor] 🤝 [{t.task_id}] Yielding 6s while user uses mouse/keyboard")
                        return
                except Exception:
                    pass
                if t.pinned_hwnd > 0:
                    try:
                        from core.automation.browser_tab_manager import get_foreground_window_summary
                        fg_w = get_foreground_window_summary()
                        fg_hwnd = int(fg_w.get("hwnd") or 0)
                        # If user Alt-Tabbed to a completely different non-Sonu, non-browser work window, wait politely!
                        if fg_hwnd and fg_hwnd != t.pinned_hwnd and not fg_w.get("is_sonu") and not fg_w.get("is_browser"):
                            with self._lock:
                                t.next_run_at = time.time() + 12.0
                                t.last_verified_result = f"Waiting: user viewing '{str(fg_w.get('title') or '')[:36]}'"
                                self._notify_state_changed()
                            return
                    except Exception:
                        pass

            # 2. Recurring supervised action cycle
            out_str = ""
            try:
                out_str = self._execute_single_tool(t.tool_name, t.tool_args)
            except Exception as exc:
                out_str = f"Error: {exc}"

            if str(out_str or "").startswith("Yielded scroll:"):
                with self._lock:
                    t.next_run_at = time.time() + max(5.0, float(t.min_interval_s))
                    t.last_verified_result = out_str[:160]
                    self._notify_state_changed()
                print(f"[TaskSupervisor] 🤝 [{t.task_id}] {out_str}")
                return

            failed, err_kind = is_tool_output_failure(out_str)
            if failed:
                recovered, out2 = self._self_correct_and_retry(t, out_str, err_kind)
                out_str = out2
                if recovered:
                    failed, err_kind = False, ""
                else:
                    failed, err_kind = is_tool_output_failure(out_str)

            # Run optional extra steps ONLY when primary step succeeded AND refresh is NOT forbidden
            if not failed and t.extra_steps:
                for ex in t.extra_steps:
                    if t.forbid_refresh and ex.get("args", {}).get("key", "").lower() == "f5":
                        continue
                    try:
                        time.sleep(0.35)
                        self._execute_single_tool(ex["tool"], ex.get("args") or {})
                    except Exception:
                        pass

            now_done = time.time()
            with self._lock:
                if t.status != "active":
                    return
                t.last_run_at = now_done

                if not failed:
                    t.cycles_completed += 1
                    t.consecutive_unchanged = 0
                    t.consecutive_failures = 0
                    t.last_verified_result = out_str[:180]
                    print(
                        f"[TaskSupervisor] ✅ [{t.task_id}] Cycle #{t.cycles_completed} verified: {out_str[:110]}"
                    )
                    self._log_ui(f"[Supervisor #{t.cycles_completed}] {out_str[:95]}")

                    if t.stop_when_text and self._check_conditional_stop_target(t, out_str):
                        t.status = "completed"
                        t.last_verified_result = f"Found target '{t.stop_when_text}' after {t.cycles_completed} cycles"
                        self._notify_state_changed()
                        self._announce(
                            f"[SYSTEM EVENT — CONDITIONAL GOAL REACHED]: Found '{t.stop_when_text}' on screen after {t.cycles_completed} cycles! Tell the user warmly in 1 short sentence!"
                        )
                        return

                    if t.max_cycles and t.cycles_completed >= t.max_cycles:
                        t.status = "completed"
                        self._notify_state_changed()
                        self._announce(
                            f"[SYSTEM EVENT — SUPERVISED TASK COMPLETED]: Completed all {t.cycles_completed} requested cycles for '{t.goal[:80]}'. Let the user know briefly in their active language!"
                        )
                        return

                    delay = t.sample_next_delay()
                    t.next_run_at = now_done + delay
                    self._notify_state_changed()
                    return

                # Ground-truth verification detected an issue!
                t.last_verified_result = out_str[:180]
                if err_kind == "scroll_unchanged":
                    t.consecutive_unchanged += 1
                    print(
                        f"[TaskSupervisor] ⚠️ [{t.task_id}] Viewport unchanged (streak={t.consecutive_unchanged}): {out_str[:100]}"
                    )
                    if t.consecutive_unchanged >= 2:
                        # Page genuinely reached the end/bottom — stop gracefully & inform user like a human!
                        t.status = "completed"
                        self._notify_state_changed()
                        self._log_ui(f"[Supervisor] Reached end of page after {t.cycles_completed} scrolls — paused.")
                        self._announce(
                            f"[SYSTEM EVENT — SUPERVISED SCROLL REACHED PAGE END]: You have been scrolling every {t.min_interval_s:.0f}-{t.max_interval_s:.0f}s ({t.cycles_completed} verified scrolls completed), and screen verification confirmed the page is now at the very end/bottom (pixels no longer move). Speak to the user naturally in 1 short sentence in their active language to let them know you reached the bottom and ask if they want to stop or scroll back up!"
                        )
                        return
                    # Schedule one verification re-check after normal interval in case content was still loading
                    t.next_run_at = now_done + max(12.0, t.sample_next_delay() * 0.6)
                    self._notify_state_changed()
                    return

                # Other execution failure (e.g. no browser window open)
                t.consecutive_failures += 1
                print(
                    f"[TaskSupervisor] ❌ [{t.task_id}] Execution check failed (streak={t.consecutive_failures}): {out_str[:110]}"
                )
                if t.consecutive_failures >= 2:
                    t.status = "paused_attention"
                    self._notify_state_changed()
                    self._log_ui(f"[Supervisor] Task paused — needs attention: {out_str[:90]}")
                    self._announce(
                        f"[SYSTEM EVENT — SUPERVISED TASK NEEDS USER ATTENTION]: While supervising '{t.goal[:80]}', verification failed twice ({out_str[:120]}). Tell the user honestly and naturally in 1 short sentence in their active language what blocked the task!"
                    )
                    return

                t.next_run_at = now_done + min(15.0, t.sample_next_delay())
                self._notify_state_changed()
        finally:
            with self._lock:
                self._executing_ids.discard(t.task_id)

    def _log_ui(self, msg: str) -> None:
        cb = self._ui_log_cb
        if cb is not None:
            try:
                cb(msg)
            except Exception:
                pass

    def _announce(self, prompt_msg: str) -> None:
        cb = self._speak_cb
        if cb is not None:
            try:
                cb(prompt_msg)
            except Exception:
                pass


_SUPERVISOR_SINGLETON: Optional[TaskSupervisor] = None
_SUPERVISOR_LOCK = threading.Lock()


def get_task_supervisor() -> TaskSupervisor:
    global _SUPERVISOR_SINGLETON
    with _SUPERVISOR_LOCK:
        if _SUPERVISOR_SINGLETON is None:
            _SUPERVISOR_SINGLETON = TaskSupervisor()
        return _SUPERVISOR_SINGLETON
