"""
safety.py — centralized risk classification + confirmation gate.

Single source of truth for:
  * which tools are risky (LOW / MEDIUM / HIGH)
  * whether a specific call (tool + args) requires explicit user confirmation
  * a short human-readable description of what an action will do
  * sanitizing sensitive args before they reach logs / UI / remote bridge

The confirmation gate itself lives in main.py (_execute_tool / _dispatch_tool),
but every decision about risk lives HERE, so a tool can never be gated by
ad-hoc per-tool logic. Extend TOOL_RISK / _ACTION_RISK instead of scattering
checks across the codebase.
"""

import hashlib
import hmac
import json
import secrets
import threading
import time
from enum import IntEnum
from typing import Any


class Risk(IntEnum):
    LOW = 0      # read-only / harmless — never requires confirmation
    MEDIUM = 1   # can change state, but reversible / low impact
    HIGH = 2     # destructive, irreversible, or arbitrary code — MUST confirm


# ── Per-tool base risk ────────────────────────────────────────────────────────
# Default risk for each tool when it has no action-specific override below.
TOOL_RISK = {
    # Read-only / informational
    "web_search":        Risk.LOW,
    "weather_report":    Risk.LOW,
    "system_status":     Risk.LOW,
    "recall_memory":     Risk.LOW,
    "read_pdf":          Risk.LOW,
    "pdf_qa":            Risk.LOW,
    "read_document":     Risk.LOW,
    "document_qa":       Risk.LOW,
    "monitor_alerts":    Risk.LOW,
    "pc_health":         Risk.LOW,
    "translate":         Risk.LOW,
    "flight_finder":     Risk.LOW,
    "youtube_video":     Risk.LOW,
    "daily_briefing":    Risk.LOW,
    "create_presentation": Risk.LOW,
    "create_spreadsheet": Risk.LOW,
    "google_auth_status": Risk.LOW,
    "self_check":         Risk.LOW,

    # Style / memory / personality — local, reversible
    "set_mode":          Risk.LOW,
    "set_voice":         Risk.LOW,
    "set_mood":          Risk.LOW,
    "save_memory":       Risk.LOW,

    # Informational system access
    "screen_process":    Risk.LOW,
    "camera_vision":     Risk.LOW,
    "notify":            Risk.LOW,
    "media_control":     Risk.MEDIUM,

    # State-changing but user-friendly
    "open_app":          Risk.MEDIUM,
    "reminder":          Risk.MEDIUM,
    "schedule":          Risk.MEDIUM,
    "wake_word":         Risk.MEDIUM,
    "clipboard":         Risk.MEDIUM,
    "browser_control":   Risk.MEDIUM,
    "computer_settings": Risk.MEDIUM,
    "computer_control":  Risk.MEDIUM,
    "mobile_control":    Risk.MEDIUM,
    "vision_gesture":    Risk.MEDIUM,
    "vision_click":      Risk.MEDIUM,
    "screen_process":    Risk.LOW,
    "smart_home_control": Risk.MEDIUM,
    "api_add_key":       Risk.HIGH,
    "google_auth":       Risk.HIGH,

    # Communicate externally
    "send_message":      Risk.MEDIUM,
    "schedule_message":  Risk.MEDIUM,
    "gmail":             Risk.MEDIUM,
    "connected_app":     Risk.MEDIUM,
    "social_post_agent": Risk.MEDIUM,

    # Arbitrary / destructive / code-generating
    "cmd_control":       Risk.HIGH,
    "desktop_control":   Risk.HIGH,
    "code_helper":       Risk.MEDIUM,
    "dev_agent":         Risk.HIGH,
    "agent_task":        Risk.HIGH,
    "file_controller":   Risk.MEDIUM,
    "task_manager":      Risk.MEDIUM,
    "game_updater":      Risk.HIGH,
    "autostart":         Risk.HIGH,
    "calendar":          Risk.MEDIUM,
    "drive":             Risk.MEDIUM,
}


# ── Action-specific risk overrides ────────────────────────────────────────────
# (tool_name, action) -> Risk. High-impact / irreversible actions are HIGH.
# `None` as the action key means "any other action" for that tool.
_ACTION_RISK = {
    "file_controller": {
        "delete": Risk.HIGH,
        "move": Risk.HIGH,
        "rename": Risk.MEDIUM,
        "organize": Risk.HIGH,
        "organize_desktop": Risk.HIGH,
        "undo_organize": Risk.MEDIUM,
        "write": Risk.MEDIUM,
        "create_file": Risk.MEDIUM,
        "unzip": Risk.HIGH,
        "zip": Risk.MEDIUM,
        None: Risk.MEDIUM,
    },
    "send_message": {
        "send": Risk.HIGH,
        "": Risk.HIGH,
        "reply": Risk.HIGH,
        "smart_reply": Risk.HIGH,
        "dm": Risk.HIGH,
        "delete": Risk.HIGH,
        "delete_message": Risk.HIGH,
        "unsend": Risk.HIGH,
        "remove_message": Risk.HIGH,
        "edit": Risk.HIGH,
        "edit_message": Risk.HIGH,
        "read": Risk.LOW,
        "unread": Risk.LOW,
        "search_user": Risk.LOW,
        "clear_draft": Risk.LOW,
        "edit_draft": Risk.MEDIUM,
        None: Risk.HIGH,
    },
    "schedule_message": {
        "schedule": Risk.HIGH,
        "": Risk.HIGH,
        "list": Risk.LOW,
        "status": Risk.LOW,
        "pending": Risk.LOW,
        "show": Risk.LOW,
        "cancel": Risk.LOW,
        "delete": Risk.LOW,
        "remove": Risk.LOW,
        "clear_completed": Risk.LOW,
        "run_due": Risk.LOW,
        None: Risk.HIGH,
    },
    "cmd_control": {
        None: Risk.HIGH,
    },
    "desktop_control": {
        None: Risk.HIGH,
    },
    "gmail": {
        "send": Risk.HIGH,
        "compose": Risk.HIGH,
        "reply": Risk.HIGH,
        "delete": Risk.HIGH,
        None: Risk.LOW,
    },
    "connected_app": {
        "publish": Risk.HIGH,
        "publish_post": Risk.HIGH,
        "post": Risk.HIGH,
        "create_post": Risk.HIGH,
        "share": Risk.HIGH,
        "tweet": Risk.HIGH,
        "upload": Risk.HIGH,
        "story": Risk.HIGH,
        "reel": Risk.HIGH,
        "status_post": Risk.HIGH,
        "comment": Risk.HIGH,
        "reply_post": Risk.HIGH,
        "broadcast": Risk.HIGH,
        "send": Risk.HIGH,
        "message": Risk.HIGH,
        "dm": Risk.HIGH,
        "chat": Risk.HIGH,
        "reply": Risk.HIGH,
        "smart_reply": Risk.HIGH,
        "compose": Risk.HIGH,
        "delete": Risk.HIGH,
        "delete_message": Risk.HIGH,
        "unsend": Risk.HIGH,
        "remove_message": Risk.HIGH,
        "edit": Risk.HIGH,
        "edit_message": Risk.HIGH,
        "status": Risk.LOW,
        "list": Risk.LOW,
        "verify": Risk.LOW,
        "read": Risk.LOW,
        "unread": Risk.LOW,
        "check": Risk.LOW,
        "inbox": Risk.LOW,
        "search": Risk.LOW,
        "search_user": Risk.LOW,
        "find_user": Risk.LOW,
        None: Risk.MEDIUM,
    },
    "social_post_agent": {
        "publish": Risk.HIGH,
        "post": Risk.HIGH,
        "share": Risk.HIGH,
        "draft": Risk.LOW,
        "prepare": Risk.LOW,
        "preview": Risk.LOW,
        None: Risk.LOW,
    },
    "task_manager": {
        "kill": Risk.HIGH,
        "end": Risk.HIGH,
        "kill_process": Risk.HIGH,
        None: Risk.MEDIUM,
    },
    "autostart": {
        "enable": Risk.HIGH,
        "disable": Risk.HIGH,
        "add": Risk.HIGH,
        "remove": Risk.HIGH,
        "delete": Risk.HIGH,
        "status": Risk.LOW,
        "check": Risk.LOW,
        None: Risk.HIGH,
    },
    "code_helper": {
        "run": Risk.HIGH,
        "build": Risk.HIGH,
        "screen_debug": Risk.MEDIUM,
        None: Risk.MEDIUM,
    },
    "computer_settings": {
        "wifi_off": Risk.MEDIUM,
        "wifi_on": Risk.MEDIUM,
        "shutdown": Risk.HIGH,
        "shut_down": Risk.HIGH,
        "power_off": Risk.HIGH,
        "turn_off_computer": Risk.HIGH,
        "restart": Risk.HIGH,
        "restart_computer": Risk.HIGH,
        "reboot": Risk.HIGH,
        "sleep": Risk.HIGH,
        "sleep_computer": Risk.HIGH,
        "hibernate": Risk.HIGH,
        "empty_recycle_bin": Risk.HIGH,
        "clear_recycle_bin": Risk.HIGH,
        "recycle_bin": Risk.HIGH,
        "lock": Risk.MEDIUM,
        None: Risk.MEDIUM,
    },
    "calendar": {
        "delete": Risk.MEDIUM,
        "remove": Risk.MEDIUM,
        "cancel": Risk.MEDIUM,
        None: Risk.MEDIUM,
    },
    "drive": {
        "delete": Risk.HIGH,
        "remove": Risk.HIGH,
        None: Risk.MEDIUM,
    },
    "game_updater": {
        "update": Risk.HIGH,
        "close_game": Risk.MEDIUM,
        "quit_game": Risk.MEDIUM,
        None: Risk.HIGH,
    },
}

# Params that may carry the user's explicit "yes" — the model must set this to
# True after the user verbally approves a high-risk action.
CONFIRM_PARAM = "confirm"

# One-time token issued when a HIGH-risk call is blocked. The model must echo
# it back on the re-invocation; it is single-use and bound to the exact call.
CONFIRM_TOKEN_PARAM = "confirm_token"

# Message returned to the model when a high-risk tool is called WITHOUT the
# user's consent. The model must relay it, wait for an explicit yes, then
# re-invoke the tool with confirm=true.
CONFIRM_MESSAGE = (
    "⛔ This action requires your permission: {desc}. "
    "I must not run it without the user's explicit approval. "
    "Ask the user: 'May I {desc}?' and WAIT for an explicit yes or no. "
    "Only call this tool again with {param}=true after the user says yes."
)

# ── One-time confirmation tokens (technical enforcement) ─────────────────────
# confirm=true is NOT enough on its own: a HIGH-risk call must present a token
# that was issued by this module when the call was first blocked. The model
# cannot fabricate tokens (they are secrets), and each token is single-use and
# bound to the exact (tool, sanitized args) fingerprint of the blocked call.

_pending_tokens: dict[str, tuple[str, float, str]] = {}
_token_lock = threading.Lock()
_TOKEN_TTL_SECONDS = 90
MAX_PENDING_TOKENS = 128
_HMAC_SECRET = secrets.token_bytes(32)


def _fingerprint(name: str, args: dict | None) -> str:
    """Cryptographic HMAC-SHA256 fingerprint over the FULL unmasked canonical arguments.

    IMPORTANT (v1.9.2 Security Fix): Never pass `sanitize()` output here — masking
    fields like `code` or `key` caused distinct payloads (`code='safe'` vs `code='evil'`)
    to collide on the same token fingerprint!"""
    clean_args = {
        str(k): v
        for k, v in (args or {}).items()
        if str(k) not in (CONFIRM_PARAM, CONFIRM_TOKEN_PARAM)
    }
    raw_json = json.dumps({"name": name, "args": clean_args}, sort_keys=True, default=str)
    return hmac.new(_HMAC_SECRET, raw_json.encode("utf-8"), hashlib.sha256).hexdigest()


def _send_target_fingerprint(name: str, args: dict | None) -> str:
    """Secondary target-bound HMAC for messaging, email, and social actions when the
    model refines `topic` -> `message_text` or normalizes target phrasing on retry
    for the same `(tool, action_group, platform, receiver)`.
    Never applies to `cmd_control`, `desktop_control`, or arbitrary code execution."""
    if not isinstance(args, dict):
        return ""
    if name == "send_message":
        act = str(args.get("action") or "send").strip().lower()
        if act in ("", "send"):
            act_group = "send"
        elif act in ("delete", "delete_message", "unsend", "remove_message", "clear_draft"):
            act_group = "delete"
        elif act in ("edit", "edit_message", "edit_draft"):
            act_group = "edit"
        else:
            return ""
        plat = str(args.get("platform") or args.get("app") or "whatsapp").strip().lower()
        recv = str(
            args.get("receiver") or args.get("to") or args.get("recipient") or args.get("contact") or "any"
        ).strip().lower()
        raw_json = json.dumps({"name": "send_message", "group": act_group, "platform": plat, "receiver": recv}, sort_keys=True)
        return hmac.new(_HMAC_SECRET, raw_json.encode("utf-8"), hashlib.sha256).hexdigest()

    if name == "schedule_message":
        plat = str(args.get("platform") or "whatsapp").strip().lower()
        recv = str(args.get("receiver") or args.get("to") or "any").strip().lower()
        raw_json = json.dumps({"name": "schedule_message", "platform": plat, "receiver": recv}, sort_keys=True)
        return hmac.new(_HMAC_SECRET, raw_json.encode("utf-8"), hashlib.sha256).hexdigest()

    if name == "gmail":
        act = str(args.get("action") or "send").strip().lower()
        if act not in ("send", "compose", "delete"):
            return ""
        recv = str(args.get("to") or args.get("recipient") or "any").strip().lower()
        raw_json = json.dumps({"name": "gmail", "action": act, "to": recv}, sort_keys=True)
        return hmac.new(_HMAC_SECRET, raw_json.encode("utf-8"), hashlib.sha256).hexdigest()

    if name in ("connected_app", "social_post_agent"):
        plat = str(args.get("app") or args.get("platform") or "social").strip().lower()
        raw_json = json.dumps({"name": name, "platform": plat}, sort_keys=True)
        return hmac.new(_HMAC_SECRET, raw_json.encode("utf-8"), hashlib.sha256).hexdigest()

    return ""


# ── v1.9.8 User-Friendly Single-Ask Task Permission Engine ───────────────────
# Allows ONE single user approval (by voice or UI click) to configure and unlock
# the entire workflow/session cleanly without nagging the user 2-5 times!

PERMISSION_MODES = ("once_per_task", "once_per_session", "strict_every_action")
DEFAULT_PERMISSION_MODE = "once_per_task"

_task_leases: dict[str, float] = {}   # scope -> expiry epoch (time.time())
_lease_lock = threading.Lock()


def permission_scope_for(name: str, args: dict | None = None) -> str:
    """Group HIGH-risk actions into intuitive human-friendly workflow scopes.
    Public social media posting (`social_publish`) is strictly isolated so approving
    a private message or file action NEVER auto-authorizes public posting!"""
    args = args or {}
    act = str(args.get("action") or "").strip().lower()
    if name == "social_post_agent" and act in ("publish", "post", "share"):
        return "social_publish"
    if name == "connected_app" and act in (
        "publish", "publish_post", "post", "create_post", "share",
        "tweet", "upload", "story", "reel", "status_post", "comment",
        "reply_post", "broadcast",
    ):
        return "social_publish"
    if name in ("send_message", "schedule_message", "gmail", "connected_app", "social_post_agent"):
        return "messaging"
    if name in ("file_controller", "drive", "code_helper", "dev_agent"):
        return "files"
    if name == "computer_settings":
        if act in ("shutdown", "shut_down", "power_off", "turn_off_computer", "restart", "restart_computer", "reboot"):
            return "power"
        return "system"
    if name in ("api_add_key", "google_auth"):
        return "auth"
    return "system"


def get_permission_mode() -> str:
    """Return user's configured permission mode ('once_per_session' by default so
    ONE approval configures everything effortlessly for all users)."""
    try:
        import user_profile as _up
        prof = _up.get_profile() or {}
        mode = str(prof.get("permission_mode") or DEFAULT_PERMISSION_MODE).strip().lower()
        if mode in PERMISSION_MODES:
            return mode
    except Exception:
        pass
    return DEFAULT_PERMISSION_MODE


def set_permission_mode(mode: str) -> str:
    """Persist user's preferred permission mode in profile.json."""
    clean = str(mode or DEFAULT_PERMISSION_MODE).strip().lower()
    if clean not in PERMISSION_MODES:
        clean = DEFAULT_PERMISSION_MODE
    try:
        import user_profile as _up
        prof = dict(_up.get_profile() or {})
        prof["permission_mode"] = clean
        _up.save_profile(prof)
    except Exception:
        pass
    return clean


def grant_task_permission_lease(
    scope: str = "all",
    ttl_sec: float = 86400.0,
    include_session_wide: bool | None = None,
) -> list[str]:
    """Activate a Task/Session Permission Lease after the user approves ONCE.
    - In `once_per_session` mode (default), approving once grants `'messaging'`,
      `'files'`, and `'system'` for the whole running session (`ttl_sec`), plus
      the exact `scope` (e.g. `'power'` or `'auth'` if that was what was approved).
    - In `once_per_task` mode, grants only `scope` (e.g. `'messaging'` covers send +
      edit + delete messages across WhatsApp/Gmail/social without asking twice).
    """
    mode = get_permission_mode()
    if mode == "strict_every_action" and scope != "all":
        return []
    exp = time.time() + max(60.0, float(ttl_sec))
    granted: list[str] = []
    session_wide = (mode == "once_per_session") if include_session_wide is None else bool(include_session_wide)
    with _lease_lock:
        if scope == "all" or session_wide:
            for sc in ("messaging", "files", "system", scope):
                if sc and sc != "all":
                    _task_leases[sc] = exp
                    if sc not in granted:
                        granted.append(sc)
            if scope == "all":
                _task_leases["all"] = exp
                granted.append("all")
        else:
            _task_leases[scope] = exp
            granted.append(scope)
    return granted


def has_task_permission_lease(name: str, args: dict | None = None, refresh_sec: float = 1800.0) -> bool:
    """Return True if an active user-granted Permission Lease already authorizes `(name, args)`.
    Slides the lease window forward on active use so ongoing tasks never get interrupted."""
    if classify(name, args) != Risk.HIGH:
        return True
    if get_permission_mode() == "strict_every_action":
        return False
    scope = permission_scope_for(name, args)
    now = time.time()
    with _lease_lock:
        expired = [k for k, exp in _task_leases.items() if exp <= now]
        for k in expired:
            _task_leases.pop(k, None)
        # Destructive OS power-off (`power`) requires explicit `'power'` or `'all'` lease
        if scope == "power":
            ok = ("power" in _task_leases) or ("all" in _task_leases)
        elif scope == "auth":
            ok = ("auth" in _task_leases) or ("all" in _task_leases)
        elif scope == "social_publish":
            # Public posting is NEVER auto-unlocked by messaging or session 'all' leases!
            ok = ("social_publish" in _task_leases)
        else:
            ok = (scope in _task_leases) or ("all" in _task_leases)
        if ok and refresh_sec > 0:
            target_k = scope if scope in _task_leases else "all"
            if target_k in _task_leases:
                _task_leases[target_k] = max(_task_leases[target_k], now + refresh_sec)
        return ok


def revoke_task_permission_leases(scope: str | None = None) -> None:
    """Clear active permission leases (on Cancel, explicit 'stop/no', or Agent OFF)."""
    with _lease_lock:
        if scope is None:
            _task_leases.clear()
        else:
            _task_leases.pop(scope, None)


def peek_confirmation_token(name: str, args: dict | None, token: str) -> tuple[bool, float]:
    """Non-destructively verify whether `token` is valid for `(name, args)`.
    Returns `(is_valid, issued_at_epoch)` WITHOUT consuming the token so callers
    can verify live human consent before popping it."""
    if not token:
        return False, 0.0
    now = time.time()
    with _token_lock:
        _prune_expired_tokens_locked(now)
        entry = _pending_tokens.get(token)
    if entry is None:
        return False, 0.0
    expected_fp, issued_at = entry[0], entry[1]
    expected_target_fp = entry[2] if len(entry) > 2 else ""
    if (now - issued_at) > _TOKEN_TTL_SECONDS:
        return False, 0.0
    if hmac.compare_digest(expected_fp, _fingerprint(name, args)):
        return True, float(issued_at)
    cur_target_fp = _send_target_fingerprint(name, args)
    if expected_target_fp and cur_target_fp and hmac.compare_digest(expected_target_fp, cur_target_fp):
        return True, float(issued_at)
    return False, 0.0


def _prune_expired_tokens_locked(now: float) -> None:
    """Prune expired tokens and prevent memory exhaustion under rapid-fire bursts."""
    expired = [t for t, item in _pending_tokens.items() if (now - item[1]) > _TOKEN_TTL_SECONDS]
    for t in expired:
        _pending_tokens.pop(t, None)
    if len(_pending_tokens) > MAX_PENDING_TOKENS:
        # Drop oldest tokens first if cap is exceeded
        sorted_tokens = sorted(_pending_tokens.items(), key=lambda item: item[1][1])
        excess = len(_pending_tokens) - MAX_PENDING_TOKENS
        for t, _ in sorted_tokens[:excess]:
            _pending_tokens.pop(t, None)


def has_active_pending_token(max_age_s: float = 45.0) -> bool:
    """Return True ONLY when at least one unexpired confirmation token is currently
    waiting for user approval within a tight 45s consent window."""
    now = time.time()
    with _token_lock:
        _prune_expired_tokens_locked(now)
        for _tok, item in _pending_tokens.items():
            issued_at = item[1]
            if (now - issued_at) <= min(max_age_s, _TOKEN_TTL_SECONDS):
                return True
    return False


def clear_pending_tokens() -> None:
    """Revoke all pending confirmation tokens (e.g. when user says 'no' or clicks Cancel)."""
    with _token_lock:
        _pending_tokens.clear()


def issue_confirmation_token(name: str, args: dict | None) -> str:
    """Issue a single-use token authorizing THIS exact call after the user
    approves. Called only when the gate blocks a HIGH-risk tool."""
    now = time.time()
    token = secrets.token_urlsafe(24)
    fp = _fingerprint(name, args)
    target_fp = _send_target_fingerprint(name, args)
    with _token_lock:
        _pending_tokens[token] = (fp, now, target_fp)
        _prune_expired_tokens_locked(now)
    return token


def redeem_confirmation_token(name: str, args: dict | None, token: str) -> bool:
    """Validate a token issued for this call and consume it (single use).
    Returns False if the token is missing, invalid, expired, or bound to a
    different tool/args — the call stays blocked."""
    if not token:
        return False
    now = time.time()
    with _token_lock:
        entry = _pending_tokens.pop(token, None)
    if entry is None:
        return False
    expected_fp, issued_at = entry[0], entry[1]
    expected_target_fp = entry[2] if len(entry) > 2 else ""
    if (now - issued_at) > _TOKEN_TTL_SECONDS:
        return False
    if hmac.compare_digest(expected_fp, _fingerprint(name, args)):
        return True
    cur_target_fp = _send_target_fingerprint(name, args)
    if expected_target_fp and cur_target_fp and hmac.compare_digest(expected_target_fp, cur_target_fp):
        return True
    return False


def classify(name: str, args: dict | None) -> Risk:
    """Return the risk level for a concrete tool call (name + args)."""
    args = args or {}
    action = str(args.get("action", "")).lower().strip()

    # SEC-1a: Executable/script or Startup/system writes via file_controller -> HIGH
    if name == "file_controller" and action in ("write", "create_file", "copy", "rename"):
        try:
            from core.security.prompt_guard import is_high_risk_file_write
            keys = ("path", "name", "destination", "new_name") if action == "rename" else ("path", "name", "destination")
            cand = " ".join(str(args.get(k) or "") for k in keys)
            if is_high_risk_file_write(cand):
                return Risk.HIGH
        except Exception:
            pass

    # SEC-1a-open: Opening an executable/script/shortcut is code execution,
    # even though opening an ordinary document/folder is only MEDIUM.
    if name == "file_controller" and action in ("open", "open_file", "open_folder", "explore", "show"):
        try:
            from core.security.prompt_guard import DANGEROUS_WRITE_EXTENSIONS
            import re as _re
            for key in ("path", "name"):
                leaf = _re.split(r"[\\/]+", str(args.get(key) or ""))[-1].lower()
                if "." in leaf[1:] and leaf[leaf.rfind("."):] in DANGEROUS_WRITE_EXTENSIONS:
                    return Risk.HIGH
        except Exception:
            pass

    # SEC-1b: Dangerous GUI shell-launch or destructive keyboard combos via computer_control -> HIGH
    if name == "computer_control":
        raw_keys = args.get("keys") or args.get("key") or ""
        if isinstance(raw_keys, (list, tuple, set)):
            raw_parts = [str(k) for k in raw_keys]
        else:
            raw_parts = str(raw_keys).replace(",", "+").split("+")
        parts = {part.strip().lower().replace(" ", "") for part in raw_parts if str(part).strip()}
        aliases = {"windows": "win", "command": "win", "control": "ctrl", "escape": "esc", "delete": "del"}
        key_tokens = {aliases.get(part, part) for part in parts}
        keys_s = "+".join(sorted(key_tokens))
        txt_s = str(args.get("text") or "").lower()
        dangerous_hotkeys = (
            {"win", "r"}, {"win", "x"}, {"ctrl", "shift", "esc"},
            {"alt", "f4"}, {"ctrl", "alt", "del"},
        )
        if action in ("hotkey", "hotkeys", "press") and any(
            combo.issubset(key_tokens) for combo in dangerous_hotkeys
        ):
            return Risk.HIGH
        if action in ("type", "write") and any(
            sh in txt_s for sh in ("powershell", "cmd.exe", "reg delete", "del /", "rm -rf", "format ", "invoke-webrequest")
        ):
            return Risk.HIGH

    # SMART-04: Smart Browser Sensitive-Click Guard — ordinary browsing/scrolling/clicks stay fast
    # (`Risk.MEDIUM`), while destructive, financial, or public-publishing clicks elevate to `Risk.HIGH`.
    if name == "browser_control" and action in ("click", "submit"):
        target_lbl = " ".join(
            str(args.get(k) or "") for k in ("text", "selector", "url", "description")
        ).lower()
        _sensitive_browser_phrases = (
            "publish", "tweet", "share now", "post now", "পোস্ট", "পাবলিশ",
            "delete account", "remove account", "close account", "permanently delete",
            "pay now", "place order", "confirm payment", "complete purchase", "checkout now",
            "send money", "transfer funds", "wire transfer", "পেমেন্ট", "ডিলিট অ্যাকাউন্ট",
        )
        if any(p in target_lbl for p in _sensitive_browser_phrases) or (
            target_lbl.strip() in ("post", "share", "tweet", "publish", "pay", "delete")
        ):
            return Risk.HIGH
    # SMART-05 (`18-58-57.log` BUG-03 fix): Safe recurring scroll / viewport / screen-check loops
    # run via `TaskSupervisor` using `browser_control` / `screen_process` (`Risk.MEDIUM`), while any
    # arbitrary, ambiguous, destructive, outbound, or code-running `agent_task` stays `Risk.HIGH`.
    if name == "agent_task":
        goal_s = str(args.get("goal") or "").strip()
        goal_low = goal_s.lower()
        _risky_goal_words = (
            "delete", "remove", "erase", "format", "shutdown", "restart", "reboot",
            "powershell", "cmd", "script", "registry", "uninstall", "kill",
            "send", "whatsapp", "telegram", "messenger", "email", "gmail",
            "publish", "post", "tweet", "pay", "purchase", "transfer",
            "ডিলিট", "মুছে", "শাটডাউন", "পাঠাও", "মেসেজ", "পোস্ট",
        )
        if len(goal_s) >= 12 and not any(rw in goal_low for rw in _risky_goal_words):
            try:
                from core.automation.task_supervisor import parse_recurring_spec
                rec_sp = parse_recurring_spec(goal_s)
                if rec_sp is not None and rec_sp.get("domain") in ("scroll", "refresh", "check_screen"):
                    return Risk.MEDIUM
            except Exception:
                pass

    overrides = _ACTION_RISK.get(name)
    if overrides is not None:
        risk = overrides.get(action, overrides.get(None))
        if risk is not None:
            return risk
    return TOOL_RISK.get(name, Risk.MEDIUM)


def needs_confirmation(name: str, args: dict | None, confirm: bool = False,
                       confirm_token: str = "") -> bool:
    """True if this call must not run until the user confirms.

    confirm=true alone does NOT bypass the gate: a valid one-time token issued
    for THIS exact call must be presented too (technical enforcement). This
    stops the model from fabricating a "user said yes" on its own.
    """
    if classify(name, args) != Risk.HIGH:
        return False
    if confirm and redeem_confirmation_token(name, args, confirm_token):
        return False
    return True


def describe(name: str, args: dict | None) -> str:
    """Short human-readable description of what an action will do."""
    args = args or {}
    action = str(args.get("action", "")).lower().strip()

    if name == "file_controller":
        target = args.get("name") or args.get("path") or "item"
        verbs = {
            "delete": f"delete {target}",
            "move": f"move {target}",
            "rename": f"rename {target}",
            "write": f"write to {target}",
            "unzip": f"extract archive to {args.get('destination', 'target folder')}",
            "organize": f"organize files in {args.get('scope', 'desktop')}",
            "organize_desktop": "organize desktop files",
        }
        return verbs.get(action, f"{action} {target}")

    if name == "cmd_control":
        cmd = args.get("command") or args.get("cmd") or args.get("text") or ""
        return f"run the command: {cmd[:80]}"

    if name == "desktop_control":
        script = args.get("script") or args.get("code") or args.get("text") or ""
        return f"run this code on the desktop: {script[:80]}"

    if name == "gmail" and action in ("send", "compose"):
        return f"send an email to {args.get('to', args.get('recipient', 'recipient'))}"

    if name == "connected_app" and classify(name, args) == Risk.HIGH:
        app_lbl = args.get("app") or "social platform"
        txt_prev = str(args.get("message") or args.get("query") or args.get("topic") or "").strip()
        media_prev = str(args.get("media_path") or args.get("file") or "").strip()
        extra = f" — \"{txt_prev[:80]}\"" if txt_prev else ""
        if media_prev:
            extra += f" [media: {media_prev}]"
        return f"{action or 'publish'} post on {app_lbl}{extra}"

    if name == "task_manager" and action in ("kill", "end", "kill_process"):
        return f"kill the process {args.get('process', args.get('name', 'unknown'))}"

    if name == "code_helper" and action in ("run", "build"):
        return f"{action} code for {args.get('file_path', args.get('description', 'the task'))}"

    if name in ("game_updater",):
        return f"update the game {args.get('game', '')}"

    if name == "computer_settings":
        if action in ("empty_recycle_bin", "clear_recycle_bin", "recycle_bin"):
            return "empty the Recycle Bin"
        if action in ("shutdown", "shut_down", "power_off", "turn_off_computer", "restart", "restart_computer", "reboot", "sleep", "sleep_computer", "hibernate"):
            return f"{action.replace('_', ' ')} the computer"

    if name == "drive" and action in ("delete", "remove"):
        return f"delete {args.get('file_id', args.get('name', 'a file'))} from Drive"

    if name == "smart_home_control":
        return f"{action} the {args.get('device', 'smart home device')}"

    if name == "send_message" and classify(name, args) == Risk.HIGH:
        plat = args.get("platform") or "WhatsApp"
        recv = args.get("receiver") or "contact"
        msg_p = str(args.get("message_text") or args.get("topic") or "").strip()
        extra = f" — \"{msg_p[:70]}\"" if msg_p else ""
        return f"{action or 'send'} message on {plat} to {recv}{extra}"

    if name == "schedule_message" and classify(name, args) == Risk.HIGH:
        plat = args.get("platform") or "WhatsApp"
        recv = args.get("receiver") or "contact"
        when_s = args.get("scheduled_time") or args.get("time") or args.get("delay_minutes") or "scheduled time"
        msg_p = str(args.get("message_text") or args.get("topic") or "").strip()
        extra = f" — \"{msg_p[:70]}\"" if msg_p else ""
        return f"schedule {plat} message to {recv} at {when_s}{extra}"

    if name == "social_post_agent" and action in ("publish", "post", "share"):
        plat = args.get("platform") or args.get("app") or "social media"
        return f"publish social post on {plat}"

    # Fallback: tool name + first couple of args
    brief = " ".join(str(v) for v in args.values())[:60]
    return f"{name} ({brief})" if brief else name


# ── Secret redaction for logs / UI / remote ──────────────────────────────────
_SECRET_KEYS = {
    "api_key", "api_key_id", "apikey", "token", "access_token", "auth_token",
    "password", "passwd", "secret", "client_secret", "oauth_code", "key",
}


def sanitize(name: str, args: dict | None) -> dict:
    """Return args with sensitive values masked, safe for logging/UI/remote."""
    if not args:
        return {}
    safe = {}
    for k, v in args.items():
        lk = str(k).lower()
        is_secret_field = (
            (lk in _SECRET_KEYS and not (lk == "key" and name in ("browser_control", "computer_control", "computer_settings", "media_control")))
            or lk.endswith("_key")
            or lk.endswith("_keys")
            or "api_key" in lk
            or "token" in lk
            or "secret" in lk
            or "password" in lk
            or "passwd" in lk
            or (lk == "code" and name in ("google_auth", "connected_app"))
        )
        if is_secret_field:
            safe[k] = "***"
        elif isinstance(v, dict):
            safe[k] = sanitize(name, v)
        elif isinstance(v, list):
            safe[k] = [sanitize(name, {"i": x})["i"] if isinstance(x, dict) else x for x in v]
        else:
            safe[k] = v
    return safe