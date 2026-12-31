import asyncio
import threading
import concurrent.futures
import platform
import shutil
from winhidden import run_hidden
from pathlib import Path
try:
    from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
    _PLAYWRIGHT_OK = True
except ImportError:
    async_playwright = None  # type: ignore[assignment]
    PlaywrightTimeout = TimeoutError  # type: ignore[assignment,misc]
    _PLAYWRIGHT_OK = False

def _get_default_browser_id() -> str:
    """Returns raw default browser identifier string for current OS."""
    system = platform.system()
    try:
        if system == "Windows":
            import winreg
            try:
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice"
                ) as key:
                    prog_id = winreg.QueryValueEx(key, "ProgId")[0].lower()
                return prog_id
            except Exception:
                pass

        elif system == "Darwin":
            result = run_hidden(
                ["defaults", "read",
                 "com.apple.LaunchServices/com.apple.launchservices.secure",
                 "LSHandlers"],
                capture_output=True, text=True, timeout=5
            )
            return result.stdout.lower()

        elif system == "Linux":
            result = run_hidden(
                ["xdg-settings", "get", "default-web-browser"],
                capture_output=True, text=True, timeout=5
            )
            return result.stdout.lower()

    except Exception:
        pass

    return ""

_BROWSER_BINARIES = {
    "Windows": {
        "opera":   ["opera.exe"],
        "brave":   ["brave.exe"],
        "vivaldi": ["vivaldi.exe"],
        "chrome":  ["chrome.exe"],
        "firefox": ["firefox.exe"],
    },
    "Darwin": {
        "opera":   ["opera"],
        "brave":   ["brave browser", "brave"],
        "vivaldi": ["vivaldi"],
        "chrome":  ["google chrome", "google-chrome"],
        "firefox": ["firefox"],
    },
    "Linux": {
        "opera":   ["opera", "opera-stable"],
        "brave":   ["brave-browser", "brave"],
        "vivaldi": ["vivaldi-stable", "vivaldi"],
        "chrome":  ["google-chrome", "google-chrome-stable", "chromium-browser", "chromium"],
        "firefox": ["firefox"],
    },
}


def _get_opera_executable() -> str | None:
    if platform.system() != "Windows":
        return None
    try:
        import winreg
        candidate_keys = [
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\opera.exe",
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\launcher.exe",
            r"SOFTWARE\Clients\StartMenuInternet\OperaStable\shell\open\command",
            r"SOFTWARE\Clients\StartMenuInternet\OperaGXStable\shell\open\command",
        ]
        for key_path in candidate_keys:
            for hive in [winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER]:
                try:
                    key  = winreg.OpenKey(hive, key_path)
                    val  = winreg.QueryValue(key, None)
                    winreg.CloseKey(key)
                    exe  = val.strip().strip('"').split('"')[0].split(" --")[0].strip()
                    if exe and Path(exe).exists():
                        print(f"[Browser] 🔍 Opera found via registry: {exe}")
                        return exe
                except Exception:
                    continue
    except Exception:
        pass
    return None


def _find_browser_executable(prog_id: str) -> tuple:
    system  = platform.system()
    os_bins = _BROWSER_BINARIES.get(system, {})

    if any(x in prog_id for x in ["firefox", "mozilla"]):
        return "firefox", None, None

    if "safari" in prog_id:
        return "webkit", None, None

    if "edge" in prog_id:
        return "chromium", None, "msedge"

    if "opera" in prog_id:
        exe = _get_opera_executable()
        if exe:
            return "chromium", exe, None
        for binary in os_bins.get("opera", []):
            path = shutil.which(binary)
            if path:
                return "chromium", path, None

    browser_patterns = {
        "brave":   ["brave"],
        "vivaldi": ["vivaldi"],
        "chrome":  ["chrome"],
    }
    for browser_name, patterns in browser_patterns.items():
        if not any(p in prog_id for p in patterns):
            continue
        binaries = os_bins.get(browser_name, [])
        for binary in binaries:
            path = shutil.which(binary)
            if path:
                print(f"[Browser] 🔍 Found {browser_name} at: {path}")
                return "chromium", path, None

    if "chrome" in prog_id or not prog_id:
        return "chromium", None, "chrome"

    return "chromium", None, None


class _BrowserThread:

    def __init__(self):
        self._loop          = None
        self._thread        = None
        self._ready         = threading.Event()
        self._playwright    = None
        self._browser       = None
        self._context       = None       # Normal context
        self._incog_context = None       # Incognito/private context
        self._page          = None       # Normal page
        self._incog_page    = None       # Incognito page
        self._incog_browser = None       # Separate incognito browser instance
        self._engine_name   = "chromium" # Bilgi için sakla
        self._exe_path      = None
        self._channel       = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run_loop, daemon=True, name="BrowserThread"
        )
        self._thread.start()
        self._ready.wait(timeout=15)

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._init())
        self._ready.set()
        self._loop.run_forever()

    async def _init(self):
        self._playwright = await async_playwright().start()

    def run(self, coro, timeout: int = 30):
        if not self._loop:
            raise RuntimeError("BrowserThread not started.")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    # ── Tarayıcı başlatma ────────────────────────────────────────────────────

    def set_browser_preference(self, name: str):
        """Switch to the browser the USER named (edge | chrome | firefox)."""
        name = str(name or "").strip().lower()
        if name not in ("edge", "chrome", "firefox"):
            return
        if getattr(self, "_want_name", "") == name:
            return
        self._want_name = name
        if self._browser is not None:
            try:
                self.run(self._close_browser(), timeout=15)
            except Exception as e:
                print(f"[Browser] switch-close: {e}")
            self._browser = None
            self._context = None
            self._page = None
            print(f"[Browser] 🔀 Preference set → {name} (relaunching)")

    async def _launch_browser_if_needed(self):
        """Ana tarayıcıyı başlat (henüz başlatılmadıysa)."""
        if self._browser and self._browser.is_connected():
            return
        if self._playwright is None:
            self._playwright = await async_playwright().start()

        want = getattr(self, "_want_name", "") or ""
        if want == "firefox":
            self._engine_name, self._exe_path, self._channel = (
                "firefox", None, None)
        elif want == "chrome":
            self._engine_name, self._exe_path, self._channel = (
                "chromium", None, "chrome")
        elif want == "edge":
            self._engine_name, self._exe_path, self._channel = (
                "chromium", None, "msedge")
        else:
            # Prefer Google Chrome first if installed, else default browser
            chrome_exe = None
            try:
                import connected_apps as _ca
                chrome_exe = _ca.find_chrome_exe()
            except Exception:
                chrome_exe = None
            if chrome_exe:
                self._engine_name, self._exe_path, self._channel = (
                    "chromium", chrome_exe, None)
            else:
                prog_id = _get_default_browser_id()
                self._engine_name, self._exe_path, self._channel = (
                    _find_browser_executable(prog_id))
        engine = getattr(self._playwright, self._engine_name)

        launch_kwargs = {"headless": False}
        _chromium_stealth_args = [
            "--start-maximized",
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if self._engine_name == "chromium":
            launch_kwargs["args"] = list(_chromium_stealth_args)
        if self._exe_path:
            launch_kwargs["executable_path"] = self._exe_path
        elif self._channel:
            launch_kwargs["channel"] = self._channel

        try:
            self._browser = await engine.launch(**launch_kwargs)
            print(
                f"[Browser] ✅ Launched ({self._engine_name}"
                f"{' / ' + self._channel if self._channel else ''}"
                f"{' / ' + self._exe_path if self._exe_path else ''})"
            )
        except Exception as e:
            print(f"[Browser] ⚠️ Launch failed ({e}); trying Chrome → Edge → bundled")
            last = e
            for kw in ({"channel": "chrome"}, {"channel": "msedge"}, {}):
                try:
                    self._browser = await self._playwright.chromium.launch(
                        headless=False,
                        args=list(_chromium_stealth_args),
                        **kw,
                    )
                    print(f"[Browser] ✅ Launched via {kw or 'bundled chromium'}")
                    last = None
                    break
                except Exception as e2:
                    last = e2
            if last is not None:
                raise RuntimeError(
                    "No browser found. Install Google Chrome or Microsoft "
                    "Edge (or run: playwright install chromium). "
                    f"Detail: {last}"
                ) from last

    async def _get_page(self, incognito: bool = False):
        """
        Sayfa döndürür.
        incognito=True → özel/gizli sekme
        incognito=False → normal sekme
        """
        await self._launch_browser_if_needed()

        if incognito:
            return await self._get_incognito_page()
        else:
            return await self._get_normal_page()

    async def _get_normal_page(self):
        if self._page is None or self._page.is_closed():
            try:
                if self._context is None:
                    self._context = await self._browser.new_context(
                        viewport=None,
                        user_agent=(
                            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                            "AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/131.0.0.0 Safari/537.36"
                        )
                    )
                self._page = await self._context.new_page()
            except Exception:
                # Context/browser was closed manually — recreate cleanly
                self._browser = None
                self._context = None
                await self._launch_browser_if_needed()
                self._context = await self._browser.new_context(viewport=None)
                self._page = await self._context.new_page()
        return self._page

    async def _get_incognito_page(self):
        """
        Gizli/özel sekme açar.
        Chromium → new_context(no_viewport, storage_state temiz)
        Firefox  → new_context(incognito)  [Playwright'ta firefox private]
        """
        # Mevcut gizli sayfa varsa kapat, yenisini aç
        if self._incog_page and not self._incog_page.is_closed():
            return self._incog_page

        # Önceki gizli context'i kapat
        if self._incog_context:
            try:
                await self._incog_context.close()
            except Exception:
                pass

        print("[Browser] 🕵️  Opening private/incognito context...")

        if self._engine_name == "firefox":
            # Firefox: firefox_user_prefs ile private browsing
            self._incog_context = await self._browser.new_context(
                viewport=None,
                firefox_user_prefs={
                    "browser.privatebrowsing.autostart": True
                }
            )
        else:
            # Chromium tabanlı: --incognito argümanı ile ayrı tarayıcı aç
            # (Playwright'ta context-level incognito için browser.new_context yeterli
            #  çünkü her context zaten izole storage'a sahip.
            #  Gerçek incognito görünümü için ayrı browser instance gerekir.)
            engine = getattr(self._playwright, self._engine_name)
            launch_kwargs = {
                "headless": False,
                "args": ["--incognito", "--start-maximized"],
            }
            if self._exe_path:
                launch_kwargs["executable_path"] = self._exe_path
            elif self._channel:
                launch_kwargs["channel"] = self._channel

            try:
                incog_browser = await engine.launch(**launch_kwargs)
            except Exception:
                incog_browser = await self._playwright.chromium.launch(
                    headless=False,
                    args=["--incognito", "--start-maximized"]
                )

            self._incog_browser = incog_browser
            self._incog_context = await incog_browser.new_context(
                viewport=None,
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                )
            )

        self._incog_page = await self._incog_context.new_page()
        print("[Browser] ✅ Private/incognito page ready.")
        return self._incog_page

    # ── Eylemler ─────────────────────────────────────────────────────────────

    async def _go_to(self, url: str, incognito: bool = False) -> str:
        url = (url or "").strip()
        if not url:
            return "No URL provided."
        low = url.lower()
        # Preserve file://, about:, data:, and convert Windows/local paths (e.g. C:\...\index.html)
        if not low.startswith(("http://", "https://", "file://", "about:", "data:")):
            if (len(url) >= 2 and url[1] == ":" and url[0].isalpha()) or url.startswith(("/", "\\")):
                try:
                    url = Path(url).resolve().as_uri()
                except Exception:
                    url = "file:///" + url.replace("\\", "/").lstrip("/")
            else:
                url = "https://" + url
        page = await self._get_page(incognito=incognito)
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=15000)
            mode = " [private]" if incognito else ""
            return f"Opened{mode}: {page.url}"
        except PlaywrightTimeout:
            return f"Timeout loading: {url}"
        except Exception as e:
            return f"Navigation error: {e}"

    async def _search(self, query: str, engine: str = "google", incognito: bool = False) -> str:
        from urllib.parse import quote_plus
        q = quote_plus(query)
        engines = {
            "google":     f"https://www.google.com/search?q={q}",
            "bing":       f"https://www.bing.com/search?q={q}",
            "duckduckgo": f"https://duckduckgo.com/?q={q}",
        }
        eng_key = (engine or "google").lower().strip()
        url = engines.get(eng_key, engines["google"])
        res = await self._go_to(url, incognito=incognito)
        # Anti-CAPTCHA Auto-Heal: if Google redirects to `/sorry/` CAPTCHA, switch seamlessly to DuckDuckGo!
        if eng_key == "google" and ("/sorry/" in res.lower() or "google.com/sorry" in res.lower()):
            print("[Browser] 🛡️ Google CAPTCHA (`/sorry/`) detected — switching seamlessly to DuckDuckGo!")
            return await self._go_to(engines["duckduckgo"], incognito=incognito)
        return res

    async def _click(self, selector=None, text=None, incognito: bool = False) -> str:
        page = await self._get_page(incognito=incognito)
        try:
            if text:
                await page.get_by_text(text, exact=False).first.click(timeout=8000)
                return f"Clicked: '{text}'"
            elif selector:
                await page.click(selector, timeout=8000)
                return f"Clicked: {selector}"
            return "No selector or text provided."
        except PlaywrightTimeout:
            return "Element not found or not clickable."
        except Exception as e:
            return f"Click error: {e}"

    async def _type(self, selector=None, text: str = "", clear_first: bool = True, incognito: bool = False) -> str:
        page = await self._get_page(incognito=incognito)
        try:
            element = page.locator(selector).first if selector else page.locator(":focus")
            if clear_first:
                await element.clear()
            await element.type(text, delay=50)
            return "Text typed."
        except Exception as e:
            return f"Type error: {e}"

    async def _scroll(self, direction: str = "down", amount: int = 500, incognito: bool = False) -> str:
        page = await self._get_page(incognito=incognito)
        try:
            y = amount if direction == "down" else -amount
            await page.mouse.wheel(0, y)
            return f"Scrolled {direction}."
        except Exception as e:
            return f"Scroll error: {e}"

    async def _press(self, key: str, incognito: bool = False) -> str:
        _KEY_NORM = {
            "enter": "Enter", "return": "Enter", "esc": "Escape", "escape": "Escape",
            "tab": "Tab", "backspace": "Backspace", "delete": "Delete", "del": "Delete",
            "space": "Space", "up": "ArrowUp", "down": "ArrowDown",
            "left": "ArrowLeft", "right": "ArrowRight",
            "pageup": "PageUp", "pagedown": "PageDown", "home": "Home", "end": "End",
        }
        k_raw = str(key or "Enter").strip()
        norm_k = _KEY_NORM.get(k_raw.lower(), k_raw)
        page = await self._get_page(incognito=incognito)
        try:
            await page.keyboard.press(norm_k)
            return f"Pressed: {norm_k}"
        except Exception as e:
            return f"Key error: {e}"

    async def _get_text(self, incognito: bool = False) -> str:
        page = await self._get_page(incognito=incognito)
        try:
            text = await page.inner_text("body")
            return text[:4000] if len(text) > 4000 else text
        except Exception as e:
            return f"Could not get page text: {e}"

    async def _fill_form(self, fields: dict, incognito: bool = False) -> str:
        page    = await self._get_page(incognito=incognito)
        results = []
        for selector, value in fields.items():
            try:
                el = page.locator(selector).first
                await el.clear(timeout=3500)
                await el.type(str(value), delay=40)
                results.append(f"✓ {selector}")
            except Exception as e:
                # v2.2.0 Self-Healing DOM fallback when CSS selector changed
                healed_ok = False
                try:
                    from core.automation.self_healing_dom import heal_element_in_playwright_page
                    hit = await heal_element_in_playwright_page(page, str(selector), want_editable=True)
                    if hit and "x" in hit and "y" in hit:
                        await page.mouse.click(float(hit["x"]), float(hit["y"]))
                        await page.keyboard.press("Control+A")
                        await page.keyboard.type(str(value), delay=35)
                        results.append(f"✓ {selector} (self-healed)")
                        healed_ok = True
                except Exception:
                    pass
                if not healed_ok:
                    results.append(f"✗ {selector}: {e}")
        return "Form filled: " + ", ".join(results)

    async def _smart_click(self, description: str, incognito: bool = False) -> str:
        page       = await self._get_page(incognito=incognito)
        desc_lower = description.lower()

        role_hints = {
            "button":    ["button", "buton", "btn"],
            "link":      ["link", "bağlantı"],
            "searchbox": ["search", "arama"],
            "textbox":   ["input", "field", "alan"],
        }
        for role, keywords in role_hints.items():
            if any(k in desc_lower for k in keywords):
                try:
                    await page.get_by_role(role).first.click(timeout=5000)
                    return f"Clicked ({role}): '{description}'"
                except Exception:
                    pass

        try:
            await page.get_by_text(description, exact=False).first.click(timeout=5000)
            return f"Clicked (text): '{description}'"
        except Exception:
            pass

        try:
            await page.get_by_placeholder(description, exact=False).first.click(timeout=5000)
            return f"Clicked (placeholder): '{description}'"
        except Exception:
            pass

        # v2.2.0 Self-Healing DOM Engine (English + বাংলা + हिन्दी ARIA/id/testid + learned domain cache)
        try:
            from core.automation.self_healing_dom import heal_element_in_playwright_page
            hit = await heal_element_in_playwright_page(page, description, want_editable=False)
            if hit and "x" in hit and "y" in hit:
                await page.mouse.click(float(hit["x"]), float(hit["y"]))
                return f"Clicked ({hit.get('method', 'self_healed')}): '{description}'"
        except Exception:
            pass

        return f"Could not find: '{description}'"

    async def _smart_type(self, description: str, text: str, incognito: bool = False) -> str:
        page = await self._get_page(incognito=incognito)

        for method, locator in [
            ("placeholder", page.get_by_placeholder(description, exact=False)),
            ("label",       page.get_by_label(description, exact=False)),
            ("role",        page.get_by_role("textbox")),
        ]:
            try:
                el = locator.first
                await el.clear()
                await el.type(text, delay=50)
                return f"Typed into ({method}): '{description}'"
            except Exception:
                continue

        # v2.2.0 Self-Healing DOM Input Fallback
        try:
            from core.automation.self_healing_dom import heal_element_in_playwright_page
            hit = await heal_element_in_playwright_page(page, description, want_editable=True)
            if hit and "x" in hit and "y" in hit:
                await page.mouse.click(float(hit["x"]), float(hit["y"]))
                await page.keyboard.press("Control+A")
                await page.keyboard.type(text, delay=40)
                return f"Typed into ({hit.get('method', 'self_healed')}): '{description}'"
        except Exception:
            pass

        return f"Could not find input: '{description}'"

    def has_active_navigated_page(self, incognito: bool = False) -> bool:
        """Return True ONLY if Playwright already has a connected browser and a real navigated
        page (NOT None, NOT closed, and NOT `about:blank`). Prevents spawning blank Chrome windows!"""
        try:
            if not self._browser or not self._browser.is_connected():
                return False
            pg = self._incog_page if incognito else self._page
            if pg is None or pg.is_closed():
                return False
            u = (pg.url or "").strip().lower()
            return bool(u and not u.startswith("about:blank"))
        except Exception:
            return False

    async def _close_browser(self) -> str:
        if self._incog_context:
            try:
                await self._incog_context.close()
            except Exception:
                pass
            self._incog_context = None
            self._incog_page    = None

        if self._incog_browser:
            try:
                await self._incog_browser.close()
            except Exception:
                pass
            self._incog_browser = None

        if self._browser:
            await self._browser.close()
            self._browser = None
            self._context = None
            self._page    = None

        if self._playwright:
            await self._playwright.stop()
            self._playwright = None

        return "Browser closed."


# ── Singleton browser thread ─────────────────────────────────────────────────

_bt         = _BrowserThread()
_bt_started = False
_bt_lock    = threading.Lock()


def _ensure_started():
    global _bt_started
    with _bt_lock:
        if not _bt_started:
            _bt.start()
            _bt_started = True


def close_sonu_automation_browser_only() -> bool:
    """Close ONLY Sonu's Playwright automation browser instance if open.
    NEVER starts Playwright and NEVER touches the user's personal Chrome/Edge windows."""
    if not _bt_started:
        return False
    had_open = bool(
        (_bt._browser and _bt._browser.is_connected())
        or _bt._incog_browser is not None
    )
    if not had_open:
        return False
    try:
        _bt.run(_bt._close_browser(), timeout=8)
        return True
    except Exception:
        return False


def _scroll_active_os_window(
    direction: str = "down",
    amount: int = 500,
    target_hint: str = "",
    pinned_hwnd: int = 0,
    strict_tab_only: bool = False,
) -> str:
    """Scroll the target browser/app window's central scrollable content pane and VISUALLY VERIFY
    on screen that the viewport moved (never getting stuck on sidebars or Sonu AI's own window!)."""
    try:
        from core.automation.browser_tab_manager import verified_scroll_viewport
        return verified_scroll_viewport(
            direction=direction,
            amount=amount,
            target_hint=target_hint,
            pinned_hwnd=int(pinned_hwnd or 0),
            strict_tab_only=bool(strict_tab_only),
        )
    except Exception:
        pass

    dir_norm = (direction or "down").strip().lower()
    amt_px = max(120, int(amount or 500))
    notches = max(2, round(amt_px / 95))
    signed_clicks = -notches * 120 if dir_norm in ("down", "bottom") else notches * 120
    try:
        import pyautogui as _pg
        _pg.FAILSAFE = False
        _pg.scroll(signed_clicks)
        return f"Scrolled {dir_norm} on active window."
    except Exception:
        pass
    return f"Could not scroll active window ({dir_norm})."


# ── Public API ───────────────────────────────────────────────────────────────

def _is_dedicated_app_url(url: str) -> bool:
    """True when `url` belongs to one of Sonu's dedicated native apps."""
    try:
        import connected_apps as _ca

        low = (url or "").strip().lower()
        return any(spec.get("host") and spec["host"] in low
                   for spec in _ca.DEDICATED_APPS.values())
    except Exception:
        return False


def browser_control(
    parameters:     dict,
    response=None,
    player=None,
    session_memory=None
) -> str:
    """
    Browser controller — auto-detects and uses system default browser.

    parameters:
        action      : go_to | search | click | type | scroll | fill_form |
                      smart_click | smart_type | get_text | press | close
        url         : URL for go_to
        query       : search query
        engine      : google | bing | duckduckgo (default: google)
        selector    : CSS selector for click/type
        text        : text to click or type
        description : element description for smart_click/smart_type
        direction   : up | down for scroll
        amount      : scroll amount in pixels (default: 500)
        key         : key name for press (e.g. Enter, Escape, Tab)
        fields      : {selector: value} dict for fill_form
        clear_first : bool, clear input before typing (default: True)
        incognito   : bool, open in private/incognito mode (default: False)
    """
    action_early = (parameters or {}).get("action", "").lower().strip()
    incognito_early = bool((parameters or {}).get("incognito", False))
    bname_early = str((parameters or {}).get("browser_name") or "").strip()

    # ── Multi-Browser & Multi-Tab Native Control (`v2.3.0`) ──────────────────
    if action_early in ("list_tabs", "get_open_tabs", "tabs", "get_tabs"):
        from core.automation.browser_tab_manager import format_open_tabs_report
        res_tabs = format_open_tabs_report(browser_hint=bname_early)
        if player:
            player.write_log(f"[browser:tabs] {res_tabs.splitlines()[0][:60]}")
        return res_tabs

    if action_early in ("switch_tab", "focus_tab", "select_tab", "activate_tab", "open_tab"):
        from core.automation.browser_tab_manager import switch_to_browser_tab
        tab_q = str(
            (parameters or {}).get("tab")
            or (parameters or {}).get("query")
            or (parameters or {}).get("text")
            or (parameters or {}).get("description")
            or (parameters or {}).get("url")
            or ""
        ).strip()
        tab_idx = int((parameters or {}).get("tab_index") or (parameters or {}).get("index") or 0)
        res_sw = switch_to_browser_tab(query=tab_q, tab_index=tab_idx, browser_hint=bname_early)
        if player:
            player.write_log(f"[browser:switch_tab] {res_sw[:60]}")
        return res_sw

    if action_early in ("close_tab", "kill_tab"):
        from core.automation.browser_tab_manager import close_browser_tab
        tab_q = str(
            (parameters or {}).get("tab")
            or (parameters or {}).get("query")
            or (parameters or {}).get("text")
            or (parameters or {}).get("description")
            or ""
        ).strip()
        res_cl = close_browser_tab(query=tab_q, browser_hint=bname_early)
        if player:
            player.write_log(f"[browser:close_tab] {res_cl[:60]}")
        return res_cl

    # Intercept LLM attempts to click `#tab-0` or `"Fiverr tab"` via `click`/`smart_click` (`13-35-59.log` fix!)
    if action_early in ("click", "smart_click"):
        sel_early = str((parameters or {}).get("selector") or "").strip().lower()
        desc_early = str((parameters or {}).get("description") or (parameters or {}).get("text") or "").strip()
        if sel_early.startswith("#tab") or "tab" in desc_early.lower():
            from core.automation.browser_tab_manager import switch_to_browser_tab
            cleaned_q = desc_early.replace(" tab", "").replace("Tab ", "").strip()
            t_idx = 0
            if sel_early.startswith("#tab-"):
                tail_d = sel_early.split("#tab-", 1)[1]
                if tail_d.isdigit():
                    t_idx = int(tail_d) + 1
            return switch_to_browser_tab(query=cleaned_q, tab_index=t_idx, browser_hint=bname_early)

    # CRITICAL FIX (`00-38-42.log` + `13-35-59.log`):
    # Always scroll the user's visible desktop browser/window viewport with visual verification
    # unless Playwright explicitly has the foreground navigated page!
    if action_early == "scroll":
        def _note_verified_scroll(res_txt: str) -> str:
            if "Screen-Verified: Scrolled" in str(res_txt):
                try:
                    from core.automation.task_supervisor import get_task_supervisor
                    get_task_supervisor().note_direct_scroll_executed()
                except Exception:
                    pass
            return res_txt

        _pinned_hwnd = int((parameters or {}).get("pinned_hwnd", 0) or 0)
        _tab_hint = str((parameters or {}).get("tab") or "").strip()
        _strict_tab = bool((parameters or {}).get("strict_tab_only", False))
        _eff_hint = _tab_hint or bname_early
        if not _bt_started or not _bt.has_active_navigated_page(incognito_early):
            res_sc = _scroll_active_os_window(
                direction=(parameters or {}).get("direction", "down"),
                amount=int((parameters or {}).get("amount", 550) or 550),
                target_hint=_eff_hint,
                pinned_hwnd=_pinned_hwnd,
                strict_tab_only=_strict_tab,
            )
            if player:
                player.write_log(f"[browser] {res_sc[:60]}")
            return _note_verified_scroll(res_sc)
        # Even if Playwright has an open page, if the user is looking at their own Chrome/Edge/App window, scroll that!
        if platform.system() == "Windows":
            try:
                from core.automation.browser_tab_manager import list_visible_windows
                vis = list_visible_windows(include_sonu=False)
                if vis:
                    return _note_verified_scroll(
                        _scroll_active_os_window(
                            direction=(parameters or {}).get("direction", "down"),
                            amount=int((parameters or {}).get("amount", 550) or 550),
                            target_hint=_eff_hint,
                            pinned_hwnd=_pinned_hwnd,
                            strict_tab_only=_strict_tab,
                        )
                    )
            except Exception:
                pass

    if action_early == "close":
        if close_sonu_automation_browser_only():
            return "Closed Sonu automation browser window (personal browser tabs kept untouched)."
        return "No Sonu automation browser window was open."

    if action_early in ("click", "type", "smart_click", "smart_type", "fill_form", "get_text", "press"):
        if not _bt_started or not _bt.has_active_navigated_page(incognito_early):
            if action_early == "press":
                try:
                    import pyautogui as _pg_k
                    _pg_k.FAILSAFE = False
                    k_send = str((parameters or {}).get("key", "enter") or "enter").lower()
                    _pg_k.press(k_send)
                    return f"Pressed '{k_send}' on active window."
                except Exception:
                    pass
            return (
                "No active Sonu browser page is open (refused to launch a blank about:blank browser). "
                "Use `computer_control` or `screen_process` to interact with the window already on screen, "
                "or call `browser_control(action='go_to', url=...)` to open a webpage first."
            )

    if not _PLAYWRIGHT_OK:
        from urllib.parse import quote as _quote
        action_fb = (parameters or {}).get("action", "").lower().strip()
        if action_fb == "go_to":
            u = str((parameters or {}).get("url") or "").strip()
            if "youtube.com/watch" in u.lower() or "youtu.be/" in u.lower():
                return "Songs and videos play only in the dedicated YouTube browser. Call youtube_video (action=play, query=...) instead of browser_control."
            import connected_apps as _ca
            res = _ca.open_in_chrome_or_default(u if u.startswith(("http://", "https://")) else f"https://{u}")
            return f"Opened {u} in {res.get('browser', 'browser')}." if res.get("ok") else f"Browser error: {res.get('error')}"
        if action_fb == "search":
            q = str((parameters or {}).get("query") or "").strip()
            eng = str((parameters or {}).get("engine") or "google").lower()
            s_url = (
                f"https://www.bing.com/search?q={_quote(q)}" if eng == "bing"
                else f"https://duckduckgo.com/?q={_quote(q)}" if eng == "duckduckgo"
                else f"https://www.google.com/search?q={_quote(q)}"
            )
            import connected_apps as _ca
            res = _ca.open_in_chrome_or_default(s_url)
            return f"Searched '{q}' in {res.get('browser', 'browser')}." if res.get("ok") else f"Browser error: {res.get('error')}"
        return "Browser DOM automation requires Playwright or Connected Apps."

    _ensure_started()

    action   = (parameters or {}).get("action", "").lower().strip()
    incognito = bool(parameters.get("incognito", False))
    bname    = str(parameters.get("browser_name", "") or "").strip()
    if bname:
        try:
            _bt.set_browser_preference(bname)
        except Exception as e:
            print(f"[Browser] browser_name: {e}")
    result   = "Unknown action."

    try:
        if action == "go_to":
            _url = str(parameters.get("url", "") or "")
            _u = _url.lower()
            if ("youtube.com/watch" in _u or "youtu.be/" in _u
                    or "music.youtube.com" in _u):
                # Routing rule: songs/videos NEVER play here — only in the
                # dedicated YouTube browser opened by youtube_video.
                result = ("Songs and videos play only in the dedicated "
                          "YouTube browser. Call youtube_video "
                          "(action=play, query=...) instead of "
                          "browser_control.")
            elif _is_dedicated_app_url(_url):
                # Routing rule (user directive): Sonu's apps (WhatsApp,
                # Telegram, Facebook, Messenger, Instagram, Gmail, Google
                # Home, LinkedIn, X, Discord) ALWAYS open in Sonu's own
                # native app windows — never in Chrome/Playwright.
                import connected_apps as _ca

                _full = _url if _u.startswith(("http://", "https://")) else f"https://{_url}"
                _res = _ca.open_in_chrome_or_default(_full)
                result = (
                    f"Opened in Sonu app window: {_full}"
                    if _res.get("ok")
                    else f"App window error: {_res.get('error')}"
                )
            else:
                result = _bt.run(_bt._go_to(_url, incognito=incognito))

        elif action == "search":
            result = _bt.run(_bt._search(
                parameters.get("query", ""),
                parameters.get("engine", "google"),
                incognito=incognito
            ))

        elif action in ("click", "click_text", "tap_text"):
            result = _bt.run(_bt._click(
                selector=parameters.get("selector"),
                text=parameters.get("text") or parameters.get("description"),
                incognito=incognito
            ))

        elif action == "type":
            result = _bt.run(_bt._type(
                selector=parameters.get("selector"),
                text=parameters.get("text", ""),
                clear_first=parameters.get("clear_first", True),
                incognito=incognito
            ))

        elif action == "scroll":
            result = _bt.run(_bt._scroll(
                direction=parameters.get("direction", "down"),
                amount=parameters.get("amount", 500),
                incognito=incognito
            ))

        elif action == "fill_form":
            result = _bt.run(_bt._fill_form(
                parameters.get("fields", {}),
                incognito=incognito
            ))

        elif action == "smart_click":
            result = _bt.run(_bt._smart_click(
                parameters.get("description", ""),
                incognito=incognito
            ))

        elif action == "smart_type":
            result = _bt.run(_bt._smart_type(
                parameters.get("description", ""),
                parameters.get("text", ""),
                incognito=incognito
            ))

        elif action == "get_text":
            result = _bt.run(_bt._get_text(incognito=incognito))

        elif action == "press":
            result = _bt.run(_bt._press(
                parameters.get("key", "Enter"),
                incognito=incognito
            ))

        elif action == "close":
            result = _bt.run(_bt._close_browser())

        else:
            result = f"Unknown action: {action}"

    except concurrent.futures.TimeoutError:
        result = "Browser action timed out."
    except Exception as e:
        result = f"Browser error: {e}"

    print(f"[Browser] {result[:80]}")
    if player:
        player.write_log(f"[browser] {result[:60]}")

    return result