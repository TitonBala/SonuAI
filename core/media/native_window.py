"""Sonu's OWN native media windows (pywebview + WebView2) — no system browser.

Hosts the local 127.0.0.1 player pages from ``actions/youtube_video.py`` and
``actions/sonu_video_player.py`` inside a dedicated SonuAI-owned OS window
with our own look and controls. One reusable window (the players are
single-track by design). Every failure is returned as ``(False, message)``
— nothing here raises into agent/tool callers.
"""

from __future__ import annotations

import os
import sys
import threading

_LOCK = threading.Lock()
_INSTANCE: "NativeMediaWindow | None" = None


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


class NativeMediaWindow:
    """Thread-safe singleton wrapper around a single pywebview window."""

    def __init__(self):
        self._win = None
        self._thread: threading.Thread | None = None
        self._want_open = threading.Event()
        self._ready = threading.Event()
        self._closed = threading.Event()
        self._closed.set()
        self._request: dict = {}
        self.last_error = ""

    # -- worker --------------------------------------------------------
    def _run(self):
        _preload_netfx_clr()
        try:
            import webview
        except Exception as e:  # pragma: no cover - exercised on real devices
            self.last_error = f"pywebview is not available: {e}"
            self._ready.set()
            return
        while True:
            self._want_open.wait()
            req = dict(self._request)
            url = str(req.get("url") or "")
            if not url:
                self._want_open.clear()
                continue
            self._closed.clear()
            self._ready.clear()
            try:
                win = webview.create_window(
                    str(req.get("title") or "Sonu AI Player"),
                    url=url,
                    width=int(req.get("width") or 900),
                    height=int(req.get("height") or 560),
                    resizable=True,
                    confirm_close=False,
                )
                self._win = win
                try:
                    win.events.loaded += lambda: self._ready.set()
                except Exception:
                    self._ready.set()
                if sys.platform == "win32":
                    webview.start(gui="edgechromium", debug=False)
                else:
                    webview.start(debug=False)
            except Exception as e:
                self.last_error = f"Native player window could not start: {e}"
            finally:
                self._win = None
                self._closed.set()
                self._ready.set()
                self._request = {}
                self._want_open.clear()

    def _ensure_thread(self):
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(
                target=self._run, name="SonuNativeWindow", daemon=True
            )
            self._thread.start()

    # -- public API ----------------------------------------------------
    def show(
        self,
        url: str,
        title: str = "Sonu AI Player",
        width: int = 900,
        height: int = 560,
        timeout: float = 20.0,
    ) -> tuple[bool, str]:
        """Open (or reuse) the native window on ``url``. Returns (ok, error)."""
        with _LOCK:
            if self._win is not None and not self._closed.is_set():
                try:
                    self._win.load_url(url)
                    return True, ""
                except Exception as e:
                    return False, f"Native player window could not load the page: {e}"
            self.last_error = ""
            self._request = {
                "url": url,
                "title": title,
                "width": width,
                "height": height,
            }
            self._ready.clear()
            self._ensure_thread()
            self._want_open.set()
        # Wait (outside the lock) for the window to come up or fail.
        self._ready.wait(timeout)
        if self._win is not None:
            return True, ""
        if self.last_error:
            return False, self.last_error
        return False, (
            "Native player window timed out while starting "
            "(Microsoft Edge WebView2 runtime may be missing)."
        )

    def evaluate(self, script: str) -> bool:
        """Run JavaScript in the native window. False when unavailable."""
        win = self._win
        if win is None or self._closed.is_set():
            return False
        try:
            win.evaluate_js(script)
            return True
        except Exception:
            return False

    def close(self) -> bool:
        win = self._win
        if win is None:
            return False
        try:
            win.destroy()
            return True
        except Exception:
            return False

    def is_open(self) -> bool:
        return self._win is not None and not self._closed.is_set()


def get_native_window() -> NativeMediaWindow:
    global _INSTANCE
    if _INSTANCE is None:
        with _LOCK:
            if _INSTANCE is None:
                _INSTANCE = NativeMediaWindow()
    return _INSTANCE
