"""
loop_guard.py — Smart Anti-Loop Protection for Sonu AI Agent's Tool Calls (v1.9.4).
-----------------------------------------------------------------------------------
Guards against true runaway loops in a live voice session WITHOUT blocking
legitimate multi-step user workflows (`document_qa` ↔ `file_controller`, etc.):

  1. Identical tool + full SHA-256 argument hash called `max_identical` times
     consecutively within the same active turn.
  2. True runaway ping-pong loops (`A, B, A, B, A, B` — `2 * ping_pong` calls)
     with repeated identical argument pairs.
  3. Automatic turn-idle reset (`idle_reset_sec = 12.0`): when the user speaks
     a new command seconds/minutes later, stale history never blocks fresh calls!
"""

import hashlib
import json
import time


class LoopGuard:

    def __init__(self, max_identical: int = 3, ping_pong: int = 3, idle_reset_sec: float = 12.0):
        self.max_identical  = max(2, int(max_identical))
        self.ping_pong      = max(2, int(ping_pong))
        self.idle_reset_sec = float(idle_reset_sec)
        self._last_sig      = None
        self._same_count    = 0
        self._recent: list[tuple[str, str]] = []
        self._last_call_ts  = 0.0

    @staticmethod
    def _signature(name: str, args: dict) -> tuple[str, str]:
        try:
            compact = json.dumps(dict(args or {}), sort_keys=True, ensure_ascii=False, default=str)
        except Exception:
            compact = str(args)
        digest = hashlib.sha256(compact.encode("utf-8", errors="replace")).hexdigest()[:24]
        return (str(name or ""), digest)

    def check(self, name: str, args: dict, now: float | None = None) -> str | None:
        """Record a tool call; return a block instruction string if a runaway loop
        is detected, otherwise None."""
        ts = time.monotonic() if now is None else float(now)
        if self._last_call_ts > 0.0 and self.idle_reset_sec > 0.0:
            if (ts - self._last_call_ts) >= self.idle_reset_sec:
                self.reset()
        self._last_call_ts = ts

        sig = self._signature(name, args)

        if sig == self._last_sig:
            conc_count = self._same_count + 1
        else:
            conc_count = 1

        if conc_count >= self.max_identical:
            self._same_count = conc_count
            return (
                f"Loop guard: tool '{name}' was called {conc_count} times "
                f"in a row with identical arguments. This is a loop — do NOT call "
                f"'{name}' again with the same arguments. Stop and report the current state to the user."
            )

        # Check true ping-pong (`A, B, A, B, ...` repeated `ping_pong` full pairs = `2 * ping_pong` calls)
        # Do NOT append to `self._recent` if blocked, so the next legitimate tool is never poisoned!
        candidate_recent = self._recent + [sig]
        window_n = self.ping_pong * 2
        if len(candidate_recent) >= window_n:
            tail = candidate_recent[-window_n:]
            evens = tail[0::2]
            odds  = tail[1::2]
            a_name = evens[0][0]
            b_name = odds[0][0]
            # Block if (a) exact `(tool, args_hash)` pairs repeat, OR
            # (b) the same two tool names alternate >= `max(3, ping_pong)` full pairs in one burst
            exact_pair_loop = (len(set(evens)) == 1 and len(set(odds)) == 1 and a_name != b_name)
            name_window = max(6, window_n)
            name_pair_loop = False
            if len(candidate_recent) >= name_window:
                ntail = [x[0] for x in candidate_recent[-name_window:]]
                if len(set(ntail[0::2])) == 1 and len(set(ntail[1::2])) == 1 and ntail[0] != ntail[1]:
                    # Only block name alternation when at least one side repeated identical args!
                    if len(set(evens)) < len(evens) or len(set(odds)) < len(odds):
                        name_pair_loop = True

            if exact_pair_loop or name_pair_loop:
                return (
                    f"Loop guard: detected a ping-pong loop between '{a_name}' and "
                    f"'{b_name}'. Stop alternating these tools and report the last "
                    f"successful result to the user."
                )

        self._last_sig   = sig
        self._same_count = conc_count
        self._recent     = candidate_recent[-12:]
        return None

    def reset(self) -> None:
        self._last_sig     = None
        self._same_count   = 0
        self._recent       = []
        self._last_call_ts = 0.0
