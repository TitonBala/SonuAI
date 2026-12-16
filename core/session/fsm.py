"""Session state machine (v1.5.6 Phase-B, first extraction step).

Until now the session state lived in scattered flags on the app class
(`_agent_off`, `_reconnecting`, `agent_state`). This FSM is the single
source of truth for the SESSION PHASE; the flags remain during v1.5.6
(the FSM mirrors them) so behaviour is provably unchanged — the invariant
test pack pins both. Later phases move the flags themselves.

  CONNECTING -> LIVE          normal connect
  LIVE       -> RECONNECTING  recv stream lost, silent reconnect loop
  RECONNECTING -> LIVE        reconnect success
  any        -> PARKED        agent power OFF (streams closed, session parked)
  PARKED     -> CONNECTING    agent power ON again
"""
import threading
import time
from enum import Enum


class SessionState(str, Enum):
    CONNECTING = "CONNECTING"
    LIVE = "LIVE"
    RECONNECTING = "RECONNECTING"
    PARKED = "PARKED"


_ALLOWED = {
    SessionState.CONNECTING: {SessionState.LIVE, SessionState.RECONNECTING,
                              SessionState.PARKED},
    SessionState.LIVE: {SessionState.RECONNECTING, SessionState.PARKED},
    SessionState.RECONNECTING: {SessionState.LIVE, SessionState.PARKED},
    SessionState.PARKED: {SessionState.CONNECTING},
}


class SessionFSM:
    """Thread-safe phase tracker. Invalid transitions are REJECTED (state
    stays) and logged — never raised, never crash the session."""

    def __init__(self):
        self._state = SessionState.PARKED   # before the first ON, we are parked
        self._lock = threading.Lock()
        self._history = [(time.time(), self._state.value)]

    @property
    def state(self) -> SessionState:
        with self._lock:
            return self._state

    def to(self, target) -> bool:
        t = SessionState(str(getattr(target, "value", target)).upper())
        with self._lock:
            if t not in _ALLOWED.get(self._state, set()):
                return False
            self._state = t
            self._history.append((time.time(), t.value))
            if len(self._history) > 64:
                del self._history[:len(self._history) - 64]
            return True

    def history(self) -> list:
        with self._lock:
            return list(self._history)

    def __repr__(self):
        return f"SessionFSM({self._state.value})"
