"""
SONU AI v2.5.4 — Ultra-Lightweight Hidden Intelligence Layer
============================================================
Pure-Python, zero-dependency, zero-Local-LLM, zero-Offline-TTS intelligence
that makes SONU AI feel smart, honest, and context-aware across PC + Mobile:

1. ConversationContextTracker — Remembers the active target device (PC vs Phone),
   last opened app, and last file/project so follow-up commands like
   "এখন স্ক্রল করো" / "ভলিউম বাড়াও" / "scroll down" automatically target the right device.
2. CrossDeviceRouter — Classifies Bangla / Banglish / English user turns into
   "phone", "pc", or "both" without any heavy model or extra API call.
3. HonestActionVerifier — Verifies tool return strings so SONU AI never claims
   an action succeeded when a tool returned an error or needs 1-time pairing.
"""
from __future__ import annotations

import time
from typing import Dict, Optional

_PHONE_KEYWORDS = (
    "phone", "mobile", "android", "tiktok", "whatsapp", "imo",
    "ফোন", "ফোনে", "ফোনের", "মোবাইল", "মোবাইলে", "মোবাইলের", "টিকটক",
    "phone e", "phone er", "mobile e", "mobile er", "amar phone",
)

_PC_KEYWORDS = (
    "pc", "computer", "desktop", "laptop", "windows", "notepad", "vs code", "explorer",
    "পিসি", "পিসিতে", "পিসির", "কম্পিউটার", "ল্যাপটপ", "ডেস্কটপ",
    "pc te", "pc er", "computer e",
)

_FOLLOWUP_ACTION_HINTS = (
    "scroll", "swipe", "volume", "vol", "mute", "unmute", "tap", "click", "back", "close",
    "স্ক্রল", "সোয়াইপ", "ভলিউম", "সাউন্ড", "আওয়াজ", "আওয়াজ", "মিউট", "ক্লিক", "ট্যাপ", "বন্ধ",
    "barao", "komao", "niche", "upore",
)


class ConversationContextTracker:
    """Lightweight in-memory state tracker (<1 KB RAM, zero disk/CPU overhead)."""

    def __init__(self) -> None:
        self.last_device: str = "pc"
        self.last_app: str = ""
        self.last_action: str = ""
        self.last_updated: float = 0.0

    def record_tool_call(self, tool_name: str, params: Optional[dict] = None) -> None:
        params = params or {}
        now = time.time()
        t = (tool_name or "").strip().lower()
        if t == "mobile_control":
            self.last_device = "phone"
            app = str(params.get("app_name") or params.get("package") or "").strip()
            if app:
                self.last_app = app
            self.last_action = str(params.get("action") or "")
            self.last_updated = now
        elif t in ("open_app", "computer_control", "computer_settings", "browser_control", "youtube_video"):
            self.last_device = "pc"
            app = str(params.get("app_name") or params.get("url") or params.get("query") or "").strip()
            if app:
                self.last_app = app[:60]
            self.last_action = str(params.get("action") or t)
            self.last_updated = now

    def infer_target_device(self, user_text: str) -> str:
        low = (user_text or "").strip().lower()
        if not low:
            return self.last_device
        has_phone = any(k in low for k in _PHONE_KEYWORDS)
        has_pc = any(k in low for k in _PC_KEYWORDS)
        if has_phone and has_pc:
            return "cross_device"
        if has_phone:
            self.last_device = "phone"
            self.last_updated = time.time()
            return "phone"
        if has_pc:
            self.last_device = "pc"
            self.last_updated = time.time()
            return "pc"
        # Pronoun / implicit follow-up within 3 minutes ("এখন স্ক্রল করো", "turn volume up")
        if (time.time() - self.last_updated) < 180.0 and any(h in low for h in _FOLLOWUP_ACTION_HINTS):
            return self.last_device
        return "auto"

    def build_routing_hint(self, user_text: str) -> str:
        target = self.infer_target_device(user_text)
        if target == "phone":
            app_note = f" (active phone app: {self.last_app})" if self.last_app else ""
            return f"[DEVICE ROUTE: PHONE{app_note} — use mobile_control]"
        if target == "cross_device":
            return "[DEVICE ROUTE: CROSS-DEVICE (Phone <-> PC) — coordinate mobile_control + desktop tools]"
        if target == "pc" and self.last_app:
            return f"[DEVICE ROUTE: PC (recent context: {self.last_app})]"
        return ""


def verify_tool_outcome(tool_name: str, raw_result: str) -> str:
    """
    Appends a concise truthfulness guard when a tool fails or requires user pairing,
    preventing the assistant from hallucinating a fake success.
    """
    txt = str(raw_result or "").strip()
    if not txt:
        return "[TOOL WARNING: Empty result — report honestly if nothing changed.]"
    low = txt.lower()
    failure_markers = (
        "[err]",
        "⚠️",
        "failed",
        "not connected",
        "wireless debugging",
        "could not",
        "unreachable",
        "blocked",
        "permission",
    )
    if any(m in low for m in failure_markers) and not low.startswith("✅"):
        return (
            f"{txt}\n"
            f"[VERIFIER NOTE: {tool_name} did NOT fully complete. Tell the user the exact reason above clearly and politely — do NOT claim it succeeded.]"
        )
    return txt


CONTEXT_TRACKER = ConversationContextTracker()
