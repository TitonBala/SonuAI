"""Sonu's OWN native windows (pywebview + WebView2) — no system browser.

One shared pywebview GUI loop (``webview.start()`` may run only once per
process) hosts every Sonu-owned window:

* the media players (legacy ``NativeMediaWindow`` API, window "__player__"), and
* one named window per agent app (WhatsApp, Telegram, Facebook, Messenger,
  Instagram, Gmail, Google Home, LinkedIn, X, Discord, generic web pages)
  used by ``connected_apps.py``.

A hidden 1x1 "master" window keeps the loop alive while app windows come
and go. Windows may be created after the loop started (pywebview marshals
creation to the UI thread when called from a non-main thread); calls made
from the Tk main thread are transparently re-dispatched to a worker thread.

Every failure is returned as ``(False, message)`` / ``False`` — nothing here
raises into agent/tool callers.
"""

from __future__ import annotations

import os
import sys
import threading
import time

PLAYER_WINDOW = "__player__"
_MASTER_WINDOW = "__master__"


def _preload_netfx_clr() -> None:
    """Pin pythonnet to the .NET Framework runtime on Windows.

    pywebview's Windows backends force ``PYTHONNET_RUNTIME=coreclr``, but a
    stock Windows 11 box only guarantees .NET Framework 4.8 (the CoreCLR
    desktop runtime is often missing). Loading ``clr`` ourselves first with
    netfx selected means pywebview's later ``import clr`` reuses the
    already-loaded runtime; WebView2's WinForms assemblies support netfx.
    """
    if sys.platform != "win32":
        return
    os.environ.setdefault("PYTHONNET_RUNTIME", "netfx")
    try:
        import clr  # noqa: F401
    except Exception:
        pass


def _storage_path() -> str:
    """Persistent WebView2 profile dir (logins/cookies survive restarts)."""
    try:
        from core.storage.paths import get_state_dir

        return str(get_state_dir("webview_profile", create=True))
    except Exception:
        return ""


class _WindowEntry:
    __slots__ = ("name", "win", "ready", "closed", "hidden")

    def __init__(self, name: str):
        self.name = name
        self.win = None
        self.ready = threading.Event()
        self.closed = threading.Event()
        self.closed.set()
        self.hidden = False


class NativeWindowManager:
    """Thread-safe manager for all Sonu-owned pywebview windows."""

    def __init__(self):
        self._cond = threading.Condition()
        self._entries: dict[str, _WindowEntry] = {}
        self._pending: dict[str, dict] = {}
        self._state = "idle"  # idle | starting | running
        self._webview = None
        self._loop_thread: threading.Thread | None = None
        self.last_error = ""

    # -- internal helpers ---------------------------------------------
    def _entry(self, name: str) -> _WindowEntry:
        with self._cond:
            entry = self._entries.get(name)
            if entry is None:
                entry = _WindowEntry(name)
                self._entries[name] = entry
            return entry

    def _on_closed(self, entry: _WindowEntry) -> None:
        entry.win = None
        entry.closed.set()
        entry.ready.set()

    def _create_window_on_gui(self, entry: _WindowEntry, req: dict) -> bool:
        """Create the pywebview window (must not run on the MainThread once
        the loop is running — upstream only auto-creates off-main-thread)."""
        webview = self._webview
        if webview is None:
            return False
        try:
            win = webview.create_window(
                str(req.get("title") or "Sonu AI"),
                url=str(req.get("url") or ""),
                width=int(req.get("width") or 1220),
                height=int(req.get("height") or 820),
                resizable=True,
                confirm_close=False,
                # v2.9.6 ROOT-CAUSE FIX: create with the REQUESTED
                # visibility. v2.9.5 forced hidden=True and called
                # win.show() after stamping — but for windows created
                # BEFORE webview.start() (the loop thread drains the
                # pending queue pre-start), that show() runs before the
                # native form exists and is silently lost: start() then
                # honoured the original hidden=True and the window
                # (YouTube player included) NEVER appeared on the device
                # even though the manager reported it open. Visibility
                # now comes from the creation flag (the pre-v2.9.5
                # behaviour that worked), and _started() re-shows any
                # visible-intent window as a belt-and-braces pass.
                # Icon/AUMID/dark-caption stamping still happens via the
                # shown hook + retries below.
                hidden=bool(req.get("hidden")),
            )
        except Exception as e:
            self.last_error = f"Native window could not be created: {e}"
            entry.ready.set()
            return False
        entry.win = win
        entry.closed.clear()
        entry.hidden = bool(req.get("hidden"))
        def _on_loaded():
            entry.ready.set()
            # v2.9.9: WebView2 navigation can reset the caption/taskbar
            # icon — re-apply shortly after each load (cheap, idempotent).
            try:
                threading.Timer(0.4, _apply_window_icon).start()
            except Exception:
                pass

        try:
            win.events.loaded += _on_loaded
        except Exception:
            entry.ready.set()
        try:
            win.events.closed += lambda: self._on_closed(entry)
        except Exception:
            pass
        # Dedicated taskbar icon + identity (v2.9.5): each Sonu window
        # gets its OWN icon and ungrouped taskbar button. Applied now
        # and again on first show (the native handle may only exist
        # once a hidden window is actually shown).
        icon_app = str(req.get("icon_app") or entry.name or "")

        def _apply_window_icon(_ev=None):
            try:
                if entry.closed.is_set() or entry.name == _MASTER_WINDOW or not icon_app:
                    return
                native = getattr(win, "native", None)
                handle = getattr(native, "Handle", None)
                if not handle:
                    return
                from core.ui.app_icons import (
                    apply_icon_to_hwnd, ensure_app_ico, sonuai_ico_path)

                app_key = "youtube" if entry.name == PLAYER_WINDOW else icon_app
                _icon_ok = apply_icon_to_hwnd(int(handle), app_key)
                # v2.9.9: icon failures were silent (bare excepts) — the
                # "my apps have no icons" report was undiagnosable.
                # Log once per window name so the log panel shows it.
                try:
                    _logged = getattr(self, "_icon_logged", None)
                    if _logged is None:
                        _logged = self._icon_logged = set()
                    if entry.name not in _logged:
                        _logged.add(entry.name)
                        print(f"[NativeWindow] icon for {entry.name} -> {app_key}: "
                              f"{'applied' if _icon_ok else 'FAILED'} (hwnd={int(handle)})")
                except Exception:
                    pass
                try:
                    from core.ui.app_icons import apply_dark_caption_hwnd
                    apply_dark_caption_hwnd(int(handle))
                except Exception:
                    pass
                # Belt-and-braces for WinForms: also set Form.Icon so the
                # title-bar icon survives even if WM_SETICON is reset.
                # v3.0.0: this runs on Timer/worker threads — setting a
                # WinForms property cross-thread throws
                # InvalidOperationException (silently swallowed for five
                # releases, which is why the icon never stuck). Marshal
                # onto the GUI thread via Control.Invoke instead.
                try:
                    _ico_p = ensure_app_ico(app_key) or sonuai_ico_path()
                    if native is not None and _ico_p is not None:
                        from System import Action as _ClrAction
                        from System.Drawing import Icon as _WinIcon

                        def _set_form_icon(_p=str(_ico_p)):
                            native.Icon = _WinIcon(_p)

                        _act = _ClrAction(_set_form_icon)
                        try:
                            native.Invoke(_act)
                        except Exception:
                            native.BeginInvoke(_act)
                except Exception:
                    pass
            except Exception:
                pass

        try:
            win.events.shown += _apply_window_icon
        except Exception:
            pass
        _apply_window_icon()
        # Race-proof retries (v2.9.5): `shown` can fire before this hook
        # is attached, the native handle can appear a beat later, and
        # WinForms can re-assert its own icon after first show. Re-apply
        # a few times — cheap and idempotent.
        for _delay in (0.3, 0.9, 1.8, 3.5, 6.0):
            try:
                threading.Timer(_delay, _apply_window_icon).start()
            except Exception:
                pass
        # NOTE: no win.show() here — visibility is decided by the
        # creation flag above (see the v2.9.6 note). A pre-start
        # show() is lost (native form does not exist yet), which is
        # exactly what made v2.9.5 player windows invisible.
        return True

    def _create_window(self, entry: _WindowEntry, req: dict, timeout: float = 15.0) -> bool:
        if threading.current_thread() is threading.main_thread() or \
                threading.current_thread() is self._loop_thread:
            done = threading.Event()
            result: dict = {}

            def _target():
                try:
                    result["ok"] = self._create_window_on_gui(entry, req)
                except Exception:
                    result["ok"] = False
                finally:
                    done.set()

            threading.Thread(target=_target, name="SonuWinCreate", daemon=True).start()
            done.wait(timeout)
            return bool(result.get("ok"))
        return self._create_window_on_gui(entry, req)

    def _run_loop(self) -> None:
        _preload_netfx_clr()
        try:
            import webview

            self._webview = webview
        except Exception as e:
            self.last_error = f"pywebview is not available: {e}"
            with self._cond:
                self._state = "idle"
                pending = list(self._pending.values())
                self._pending.clear()
                self._cond.notify_all()
            for entry in self._entries.values():
                entry.ready.set()
            return

        # Create the hidden master + all pending windows BEFORE start()
        # (pre-start creation simply registers them with pywebview).
        with self._cond:
            master = self._entry(_MASTER_WINDOW)
            if master.win is None:
                self._create_window_on_gui(
                    master,
                    {"title": "Sonu AI", "url": "about:blank",
                     "width": 1, "height": 1, "hidden": True},
                )
            for name, req in list(self._pending.items()):
                entry = self._entry(name)
                if entry.win is None:
                    self._create_window_on_gui(entry, req)
            self._pending.clear()

        def _started():
            with self._cond:
                self._state = "running"
                entries = list(self._entries.values())
                self._cond.notify_all()
            # Belt-and-braces (v2.9.6): the GUI is up now — explicitly
            # show every window that was REQUESTED visible (pre-start
            # creations included) so none can stay hidden by accident.
            # Already-visible windows tolerate a redundant show().
            for _e in entries:
                try:
                    if _e.name == _MASTER_WINDOW or _e.hidden or _e.win is None:
                        continue
                    if _e.closed.is_set():
                        continue
                    _e.win.show()
                except Exception:
                    pass

        # pywebview's WinForms backend calls signal.signal(SIGINT, ...)
        # which raises ValueError off the real main thread. Our loop thread
        # is only *named* MainThread, so guard signal.signal during start.
        import signal as _signal

        _real_signal_fn = _signal.signal

        def _guarded_signal(sig, handler):
            if threading.current_thread() is not threading.main_thread():
                return handler
            return _real_signal_fn(sig, handler)

        _signal.signal = _guarded_signal
        try:
            if sys.platform == "win32":
                webview.start(
                    func=_started,
                    gui="edgechromium",
                    debug=False,
                    private_mode=False,
                    storage_path=_storage_path() or None,
                )
            else:
                webview.start(
                    func=_started,
                    debug=False,
                    private_mode=False,
                    storage_path=_storage_path() or None,
                )
        except Exception as e:
            self.last_error = f"Native window loop could not start: {e}"
        finally:
            _signal.signal = _real_signal_fn
        # Loop exited (every window incl. master destroyed) — reset so the
        # next request can start a fresh loop.
        with self._cond:
            self._state = "idle"
            self._webview = None
            self._loop_thread = None
            self._cond.notify_all()
        for entry in list(self._entries.values()):
            entry.win = None
            entry.closed.set()
            entry.ready.set()

    def _ensure_loop_thread_locked(self) -> None:
        if self._state == "idle":
            self._state = "starting"
            # NAME MATTERS: pywebview.start() raises unless the calling
            # thread is named 'MainThread' (its WinForms backend then runs
            # its own STA GUI thread; our Tk main thread stays untouched).
            self._loop_thread = threading.Thread(
                target=self._run_loop, name="MainThread", daemon=True
            )
            self._loop_thread.start()

    # -- public API -----------------------------------------------------
    def open_window(
        self,
        name: str,
        url: str,
        title: str = "Sonu AI",
        width: int = 1220,
        height: int = 820,
        hidden: bool = False,
        timeout: float = 25.0,
        icon_app: str = "",
    ) -> tuple[bool, str]:
        """Open (or reuse/focus) the named native window on ``url``.

        ``icon_app`` selects the dedicated taskbar icon/AUMID identity
        (defaults to the window ``name`` — connected-app names match
        their brand icons automatically)."""
        entry = self._entry(name)
        req = {
            "url": url, "title": title, "width": width,
            "height": height, "hidden": hidden,
            "icon_app": icon_app or name,
        }
        deadline = time.monotonic() + timeout
        loop_failures = 0
        while True:
            with self._cond:
                if entry.win is not None and not entry.closed.is_set():
                    mode = "reuse"
                elif self._state == "running":
                    mode = "create_now"
                else:
                    # idle → start the loop; starting → loop thread drains
                    # _pending, so make sure our request is queued there.
                    if entry.win is None:
                        self._pending[name] = req
                        entry.ready.clear()
                    if self._state == "idle":
                        self._ensure_loop_thread_locked()
                    mode = "wait_ready"
            if mode == "reuse":
                try:
                    if str(url or "") and self.current_url(name) != url:
                        entry.win.load_url(url)
                except Exception as e:
                    return False, f"Native window could not load the page: {e}"
                if not hidden:
                    self.focus(name)
                return True, ""
            if mode == "create_now":
                entry.ready.clear()
                if not self._create_window(entry, req):
                    return False, self.last_error or "Native window could not be created"
                break
            # wait_ready: loop thread is creating our window (or failed).
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            entry.ready.wait(min(remaining, 2.0))
            if entry.win is not None and not entry.closed.is_set():
                break
            if entry.win is None and self._state == "idle":
                # The loop thread died before creating our window (e.g.
                # pywebview missing). Don't spin restarting it until the
                # deadline — two quick attempts, then report the error.
                loop_failures += 1
                if loop_failures >= 2:
                    return False, self.last_error or (
                        "Native window could not be created "
                        "(pywebview/WebView2 unavailable)."
                    )
            if entry.win is None and self._state == "running":
                continue  # loop is up; create directly next iteration
            if time.monotonic() >= deadline:
                break
            # Loop failed/was reset (or window closed mid-open): re-evaluate.
        # Final wait for page load (advisory — a live window counts as open).
        remaining = max(0.1, deadline - time.monotonic())
        if not entry.ready.wait(remaining):
            if entry.win is not None and not entry.closed.is_set():
                return True, ""
            return False, self.last_error or (
                "Native window timed out while starting "
                "(Microsoft Edge WebView2 runtime may be missing)."
            )
        if entry.win is None or entry.closed.is_set():
            return False, self.last_error or "Native window could not be opened"
        return True, ""

    def get_window(self, name: str):
        entry = self._entries.get(name)
        if entry is None or entry.win is None or entry.closed.is_set():
            return None
        return entry.win

    def window_hwnd(self, name: str) -> int:
        """Native HWND of a named window (0 when not created yet)."""
        try:
            entry = self._entries.get(name)
            win = getattr(entry, "win", None) if entry is not None else None
            native = getattr(win, "native", None) if win is not None else None
            handle = getattr(native, "Handle", None)
            return int(handle) if handle else 0
        except Exception:
            return 0

    def is_open(self, name: str) -> bool:
        entry = self._entries.get(name)
        return bool(
            entry is not None and entry.win is not None and not entry.closed.is_set()
        )

    def list_open(self) -> list[str]:
        return [
            name
            for name, entry in list(self._entries.items())
            if name != _MASTER_WINDOW and self.is_open(name)
        ]

    def current_url(self, name: str) -> str:
        win = self.get_window(name)
        if win is None:
            return ""
        try:
            return str(win.get_current_url() or "")
        except Exception:
            return ""

    def focus(self, name: str) -> bool:
        win = self.get_window(name)
        if win is None:
            return False
        try:
            win.show()
        except Exception:
            pass
        try:
            win.restore()
        except Exception:
            pass
        _bring_to_front(win)
        return True

    def evaluate(self, name: str, script: str) -> tuple[bool, object]:
        win = self.get_window(name)
        if win is None:
            return False, None
        try:
            return True, win.evaluate_js(script)
        except Exception:
            return False, None

    def close_window(self, name: str) -> bool:
        win = self.get_window(name)
        if win is None:
            return False
        try:
            win.destroy()
            return True
        except Exception:
            return False


def _bring_to_front(win) -> None:
    """Best-effort Win32 foreground raise (pywebview has no activate())."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        native = getattr(win, "native", None)
        handle = getattr(native, "Handle", None)
        if handle:
            ctypes.windll.user32.SetForegroundWindow(int(handle))
    except Exception:
        pass


_MANAGER: NativeWindowManager | None = None
# RLock, NOT Lock: get_native_window() holds this lock while constructing
# NativeMediaWindow, whose __init__ calls get_window_manager() and takes
# the same lock again — a plain Lock self-deadlocks there.
_MANAGER_LOCK = threading.RLock()


def get_window_manager() -> NativeWindowManager:
    global _MANAGER
    if _MANAGER is None:
        with _MANAGER_LOCK:
            if _MANAGER is None:
                _MANAGER = NativeWindowManager()
    return _MANAGER


class NativeMediaWindow:
    """Legacy single-window API used by the Sonu media players."""

    def __init__(self):
        self._mgr = get_window_manager()
        self.last_error = ""

    def show(
        self,
        url: str,
        title: str = "Sonu AI Player",
        width: int = 900,
        height: int = 560,
        timeout: float = 20.0,
    ) -> tuple[bool, str]:
        ok, err = self._mgr.open_window(
            PLAYER_WINDOW, url, title=title, width=width, height=height,
            hidden=False, timeout=timeout, icon_app="youtube",
        )
        self.last_error = err
        return ok, err

    def evaluate(self, script: str) -> bool:
        ok, _res = self._mgr.evaluate(PLAYER_WINDOW, script)
        return bool(ok)

    def close(self) -> bool:
        return self._mgr.close_window(PLAYER_WINDOW)

    def is_open(self) -> bool:
        return self._mgr.is_open(PLAYER_WINDOW)


_INSTANCE: NativeMediaWindow | None = None


def get_native_window() -> NativeMediaWindow:
    global _INSTANCE
    if _INSTANCE is None:
        with _MANAGER_LOCK:
            if _INSTANCE is None:
                _INSTANCE = NativeMediaWindow()
    return _INSTANCE
