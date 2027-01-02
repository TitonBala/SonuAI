from __future__ import annotations

from core.storage.paths import get_config_dir, get_log_dir, get_state_dir
from core.version import __version__ as APP_VERSION
import os, json, time, math, random, threading
try:
    import tkinter as tk
except ImportError:
    # Keep non-UI modules/tests importable on headless Python builds. The desktop
    # window still fails explicitly at construction when Tcl/Tk is unavailable.
    tk = None
import icons as _icons
from collections import deque
from PIL import Image, ImageDraw, ImageFont, ImageOps
try:
    from PIL import ImageTk
except Exception:
    ImageTk = None
import sys
from pathlib import Path
from vision.arcade import VisionArcade
from core.ui.chat_style import (
    CHAT_STYLE_DEFAULTS,
    chat_density_metrics,
    normalize_chat_style,
    resolve_chat_palette,
)


def get_base_dir():
    # v3.0.0: frozen data lives under _MEIPASS (_internal/), not next
    # to the exe — exe-parent made brand-icon.png / sonuai.ico
    # invisible on device (missing main-window icons).
    _mp = getattr(sys, "_MEIPASS", None)
    if _mp:
        return Path(_mp)
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        internal = exe_dir / "_internal"
        return internal if internal.is_dir() else exe_dir
    return Path(__file__).resolve().parent

BASE_DIR   = get_base_dir()
CONFIG_DIR = get_config_dir()
API_FILE   = CONFIG_DIR / "api_keys.json"
THEME_FILE = CONFIG_DIR / "ui_theme.json"

SYSTEM_NAME = "SONUAI"
MODEL_BADGE = "SONUAI"

# ── High-DPI awareness: crisp text on 125% / 150% laptop scaling ───────────
if sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _dark_titlebar(win):
    """Windows 10/11: dark caption bar via DwmSetWindowAttribute (20 / 19)."""
    try:
        from core.ui.window_chrome import apply_window_chrome
        apply_window_chrome(win)
        return
    except Exception:
        pass
    try:
        if sys.platform != "win32":
            return
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        val = ctypes.c_int(1)
        for attr in (20, 19):
            try:
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
            except Exception:
                continue
        # Exact Rose caption colors (35 caption / 36 text / 34 border) so
        # the bar stays dark even where immersive mode alone is ignored.
        for attr, colref in ((35, 0x00130D12), (36, 0x00EEE6F2), (34, 0x00473246)):
            try:
                _c = ctypes.c_int(colref)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(_c), ctypes.sizeof(_c))
            except Exception:
                continue
        try:
            ctypes.windll.user32.SetWindowPos(
                hwnd, None, 0, 0, 0, 0, 0x0037)  # SWP_FRAMECHANGED repaint
        except Exception:
            pass
    except Exception:
        pass


def _apply_window_identity(win, title: str):
    """Every SonuAI page: proper title + dark titlebar + Sonu brand icon."""
    try:
        from core.ui.window_chrome import apply_window_chrome
        apply_window_chrome(win, title)
        return
    except Exception:
        pass
    try:
        win.title(title)
    except Exception:
        pass
    _dark_titlebar(win)
    try:
        ico = None
        try:
            from core.ui.app_icons import sonuai_ico_path

            ico = sonuai_ico_path()
        except Exception:
            ico = None
        if ico is None:
            cand = Path(get_base_dir()) / "assets" / "sonuai.ico"
            ico = cand if cand.is_file() else None
        if ico is not None:
            win.iconbitmap(str(ico))
    except Exception:
        pass


# ── Themes ──────────────────────────────────────────────────────────────────
# Each theme: UI colors + RGB tuples for the orb / halos.
THEMES = {
    "cyber": {
        "name": "CYBER",
        "bg": "#000000", "pri": "#00d4ff", "mid": "#007a99",
        "dim": "#4d94ab", "dimmer": "#001520",
        "acc": "#ff6600", "acc2": "#ffcc00",
        "text": "#8ffcff", "panel": "#010c10",
        "green": "#00ff88", "red": "#ff3333", "mutcol": "#ff3366",
        "hdr": "#00080d", "input": "#000d12", "inp_border": "#003344",
        "halo": (0, 212, 255), "halo_mut": (255, 30, 80),
        "orb": (0, 65, 120), "scan2": (255, 100, 0),
    },
    "ocean": {
        "name": "OCEAN",
        "bg": "#01060f", "pri": "#38bdf8", "mid": "#0e7490",
        "dim": "#3f7fa0", "dimmer": "#031a2e",
        "acc": "#f97316", "acc2": "#fde047",
        "text": "#bae6fd", "panel": "#02101c",
        "green": "#4ade80", "red": "#f87171", "mutcol": "#fb7185",
        "hdr": "#020b16", "input": "#02111f", "inp_border": "#0a3a55",
        "halo": (56, 189, 248), "halo_mut": (251, 113, 133),
        "orb": (7, 89, 133), "scan2": (251, 146, 60),
    },
    "aurora": {
        "name": "AURORA",
        "bg": "#010b07", "pri": "#4ade80", "mid": "#16a34a",
        "dim": "#3f9a63", "dimmer": "#032316",
        "acc": "#facc15", "acc2": "#fde047",
        "text": "#bbf7d0", "panel": "#02150c",
        "green": "#4ade80", "red": "#f87171", "mutcol": "#fb7185",
        "hdr": "#02130a", "input": "#02170d", "inp_border": "#0b4f2c",
        "halo": (74, 222, 128), "halo_mut": (244, 63, 94),
        "orb": (5, 80, 45), "scan2": (250, 204, 21),
    },
    "sunset": {
        "name": "SUNSET",
        "bg": "#0d0306", "pri": "#fb923c", "mid": "#9a3412",
        "dim": "#bb7040", "dimmer": "#2a0d06",
        "acc": "#f472b6", "acc2": "#fde047",
        "text": "#fed7aa", "panel": "#17070a",
        "green": "#4ade80", "red": "#f87171", "mutcol": "#fb7185",
        "hdr": "#15080a", "input": "#1c0a0c", "inp_border": "#5b1e0b",
        "halo": (251, 146, 60), "halo_mut": (251, 113, 133),
        "orb": (120, 45, 20), "scan2": (253, 224, 71),
    },
    "neonrose": {
        "name": "NEONROSE",
        "bg": "#0a060f", "pri": "#ff6ec7", "mid": "#a21caf",
        "dim": "#a45c92", "dimmer": "#2a0a26",
        "acc": "#22d3ee", "acc2": "#fbbf24",
        "text": "#fbcfe8", "panel": "#140a18",
        "green": "#4ade80", "red": "#f87171", "mutcol": "#fb7185",
        "hdr": "#120715", "input": "#180a1c", "inp_border": "#4a1540",
        "halo": (255, 110, 199), "halo_mut": (255, 30, 80),
        "orb": (120, 20, 90), "scan2": (34, 211, 238),
    },
    "rose": {
        "name": "ROSE",
        "bg": "#0d0a10", "pri": "#e9a0c0", "mid": "#302331",
        "dim": "#b08aa0", "dimmer": "#1c121b",
        "acc": "#db7aa8", "acc2": "#ba477f",
        "text": "#f2e6ee", "panel": "#171019",
        "green": "#7fd6a8", "red": "#f4787a", "mutcol": "#c98aa8",
        "hdr": "#120d13", "input": "#1e1520", "inp_border": "#463247",
        "halo": (233, 160, 192), "halo_mut": (186, 71, 127),
        "orb": (90, 40, 80), "scan2": (219, 122, 168),
    },
}


def _load_theme_name() -> str:
    # Single-color build: one palette (Rose), no theme system.
    return "rose"

def _save_theme_name(name: str) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        THEME_FILE.write_text(json.dumps({"theme": name}, indent=2),
                              encoding="utf-8")
    except Exception:
        pass


class SonuAIUI:
    def __init__(self, face_path, size=None):
        if tk is None or ImageTk is None:
            raise RuntimeError(
                "SonuAI desktop UI requires Python with Tcl/Tk support; "
                "install the OS Tk package and rerun the app."
            )
        self._face_path = str(face_path or "")
        self.face_path = self._face_path
        self._proj_pulse_phase = 0
        self._proj_pulse_canvases = []
        self._proj_logs_by_id = {}
        self.root = tk.Tk()
        _apply_window_identity(self.root, "Sonu AI Agent")
        # Re-assert the dark caption whenever the window regains focus —
        # a one-shot apply can be undone by wrapper-HWND swaps, which
        # left the title bar WHITE (v2.9.5 user report). Throttled.
        _chrome_last = {"ts": 0.0}
        def _chrome_refocus(_ev=None):
            import time as _t
            if _t.monotonic() - _chrome_last["ts"] < 2.0:
                return
            _chrome_last["ts"] = _t.monotonic()
            _dark_titlebar(self.root)
        try:
            self.root.bind("<FocusIn>", _chrome_refocus, add="+")
            self.root.after(600, _chrome_refocus)
            self.root.after(1800, _chrome_refocus)
        except Exception:
            pass
        self.root.resizable(True, True)

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        W  = min(sw, 1280)
        H  = min(sh, 860)
        self.root.geometry(f"{W}x{H}+{(sw-W)//2}+{(sh-H)//2}")
        self.root.configure(bg="#000000")
        self.root.minsize(1000, 700)     # Rose 3-column layout minimum
        try:
            self.root.bind("<Configure>", self._on_window_move, add="+")
        except Exception:
            pass

        self.W = W
        self.H = H
        self.SBW = 230                   # sidebar width (Rose structure; v2.9.6: user minimum 230px — 208 clipped project names/statuses)
        self.CHW = 420  # v3.0.0: user-requested smaller right-side live chat pane (was 488; v2.9.5 widening reverted)
        self._session_t0 = time.time()   # SESSION timer on the companion card
        self._last_job_dur_str = "\u2014"
        self._last_job_label   = "MEASURED DURATION"
        self._active_job_t0    = None
        self._gpu_aura_cache   = {}
        self._gpu_conic_cache  = {}
        self._stage_bg_cache   = {}
        self._particle_sprite_cache = {}
        _rng_p = random.Random(551)
        self._gpu_particles = [
            (
                _rng_p.uniform(0.0, math.tau),                     # base angle (rad)
                _rng_p.choice((1.16, 1.38, 1.62, 1.80))
                + _rng_p.uniform(-0.11, 0.14),                     # orbit radius mult
                _rng_p.uniform(1.5, 4.4),                          # particle radius (px)
                _rng_p.choice(("#e899b8", "#d687b5", "#c882c4", "#f2a7c3", "#a78bfa", "#fbcfe8")),
                _rng_p.uniform(0.0025, 0.0085) * _rng_p.choice((-1.0, 1.0)),  # angular speed
                _rng_p.uniform(0.0, math.tau),                     # twinkle phase
            )
            for _ in range(46)
        ]

        # DPI-scaled fonts: crisp on high-DPI laptop displays
        try:
            dpi = self.root.winfo_fpixels("1i")
            self.root.tk.call("tk", "scaling", dpi / 72.0)
        except Exception:
            pass

        self._update_geo()               # Rose zones: face centered in workspace

        # ── State ────────────────────────────────────────────────────────────
        self._explicit_quit = False
        self._inline_chat_imgs = deque(maxlen=240)
        self.speaking     = False
        self.muted        = False          # Mute flag — main.py reads it
        self.silent_mode  = False          # Voice output OFF (manual only) — mic stays live
        self.scale        = 1.0
        self.target_scale = 1.0
        self.halo_a       = 60.0
        self.target_halo  = 60.0
        self.last_t       = time.time()
        self.tick         = 0
        self.scan_angle   = 0.0
        self.scan2_angle  = 180.0
        self.rings_spin   = [0.0, 120.0, 240.0]
        self.pulse_r      = [0.0, self.FACE_SZ * 0.26, self.FACE_SZ * 0.52]
        self.status_text  = "INITIALISING"
        self.status_blink = True

        self._state = "INITIALISING"

        # Agent power (PC AGENT chip) — ON/OFF live-agent master switch
        self._agent_power = True
        self._off_shade   = 0.0        # avatar dark-overlay strength (eased)
        self._window_moving = 0.0      # drag-throttle timestamp
        self._proj_provider_changed = lambda: None   # real impl set in Settings
        self._proj_free_models   = []
        self._proj_settings_loaded = {"base": "", "model": ""}
        # Live API metrics (footer: API CALLS / TOKENS)
        self._api_calls  = 0
        self._api_tokens = 0
        # Real-time audio levels for the companion voice wave (0..1)
        self._lvl_mic = 0.0
        self._lvl_out = 0.0
        self._wave_amp = 4.0

        self.typing_queue = deque()
        self.is_typing    = False
        self._stream_active = False   # live-typing line (write_log_stream)
        self._type_after    = None    # typewriter after-id (cancellable)
        self._type_state    = None    # (text, i, tag) in-flight typing
        self._ui_deferred = deque()
        self._main_thread = threading.current_thread()

        # Character / language (wired up by main.py)
        self.on_character_switch = None
        self.on_language_switch  = None
        self.on_wizard_done      = None
        self.on_privacy_change   = None
        self.character_id        = ""
        self._lang               = "hi"
        self._lang_btn           = None
        self._char_btns          = {}

        # Persona / connection info (updated by main.py)
        self.persona_mode  = "normal"
        self.persona_mood  = "calm"
        self.persona_voice = "Aoede"
        self.connected     = False
        self.connecting    = False
        self._mobile_connected = False
        self.last_event    = ""
        self._batt_cache   = None
        self._batt_ts      = 0.0

        self.on_text_command = None
        self.on_stop = None
        self.on_agent_control = None
        self.vision_mode = "STANDBY"
        self.vision_signal = "Awaiting camera input"
        self.vision_preview_open = False
        self._preview_window = None
        self._preview_label = None
        self._preview_image = None
        self.arcade_open = False
        self._arcade_window = None
        self._arcade_label = None
        self._arcade_image = None
        self._arcade = VisionArcade()
        self._deck_buttons = []

        self._theme = _load_theme_name()
        self.col    = dict(THEMES[self._theme])
        self.root.configure(bg=self.col["bg"])

        self._face_pil         = None
        self._has_face         = False
        self._face_scale_cache = None
        self._load_face(face_path)
        self._orb_mode   = False           # Template A CHARACTER | ORB chips
        self.motion_on   = True            # quiet motion toggle (card foot)
        self._hit        = {}              # canvas hit-zones for chip/foot clicks

        # ── Canvas (Rose chrome + animation) ─────────────────────────────────
        self.bg = tk.Canvas(self.root, width=W, height=H,
                            bg=self.col["bg"], highlightthickness=0)
        self.bg.place(x=0, y=0)
        self.bg.bind("<Button-1>", self._on_bg_click)

        # ── Sidebar: brand · nav · companion controls (Rose structure) ──────
        self._build_command_deck()

        # ── Chat column: Conversation header + transcript ───────────────────
        self._build_chat_column()

        # ── Composer (input lives inside the chat column) ───────────────────
        self._build_input_bar(0, 0)

        # ── Stage voice row (Template A: ♬ voice · mic · stop) ────────────
        self._build_mute_button()

        # ── Topbar controls: language select + Settings ⚙ ──────────────────
        self._build_topbar_controls()

        # ── Hotkeys ───────────────────────────────────────────────────────────
        self.root.bind("<F4>", lambda e: self._toggle_mute())
        self.root.bind("<F6>", lambda e: self._toggle_silent_mode())

        # Re-layout widgets when the window is resized
        self.root.bind("<Configure>", self._on_configure)
        self._relayout()

        # ── API key ───────────────────────────────────────────────────────────
        self._api_key_ready = self._api_keys_exist()
        if not self._api_key_ready:
            self._show_setup_ui()

        self.root.deiconify()
        self.root.lift()

        try:
            import projects as _proj_sec
            _proj_sec.register_sonu_permission_broker(self._prompt_sonu_project_permission)
        except Exception:
            pass

        self._animate()
        self.root.protocol("WM_DELETE_WINDOW", self._on_window_close)

    def _prompt_sonu_project_permission(self, req: dict) -> str:
        """Chief Agent Sonu's interactive user permission dialog whenever a
        Project Agent requests security-sensitive computer/shell access.
        Returns 'allow_once', 'allow_build', or 'deny' (fail-closed)."""
        decision_box = {"val": "deny"}
        done_ev = threading.Event()
        agent_nm = str(req.get("agent") or "Project Agent")
        act_type = str(req.get("action_type") or "Computer Access")
        cmd_txt = str(req.get("command") or "")
        reason_txt = str(req.get("reason") or "")
        ws_txt = str(req.get("workspace") or "")

        def _show_modal():
            try:
                if not self.root.winfo_exists():
                    done_ev.set()
                    return
                col = self.col
                self.write_log(
                    f"SONU SECURITY: {agent_nm} requests permission for '{cmd_txt}' — awaiting your approval."
                )
                dlg = tk.Toplevel(self.root)
                dlg.title("Sonu AI · Security Permission Required")
                _apply_window_identity(dlg, dlg.title())
                dlg.configure(bg=col["bg"])
                dlg.geometry("560x320")
                dlg.resizable(False, False)
                dlg.transient(self.root)
                try:
                    dlg.grab_set()
                    dlg.lift()
                    dlg.focus_force()
                except Exception:
                    pass

                card = tk.Frame(dlg, bg=col["panel"], highlightbackground=col["pri"], highlightthickness=1)
                card.pack(fill="both", expand=True, padx=14, pady=14)

                tk.Label(
                    card,
                    text="\U0001f6e1  SONU AI SECURITY GATE \u2014 USER PERMISSION REQUIRED",
                    bg=col["panel"], fg=col["pri"], font=("Consolas", 10, "bold"),
                ).pack(anchor="w", padx=16, pady=(12, 4))

                tk.Label(
                    card,
                    text=(
                        f"Chief Agent Sonu intercepted a computer-access request from {agent_nm}.\n"
                        f"Reason: {reason_txt}"
                    ),
                    bg=col["panel"], fg=col["text"], wraplength=500, justify="left",
                    font=("Segoe UI", 9),
                ).pack(anchor="w", padx=16, pady=(0, 8))

                cmd_frame = tk.Frame(card, bg=col["input"], highlightbackground=col["mid"], highlightthickness=1)
                cmd_frame.pack(fill="x", padx=16, pady=(0, 6))
                tk.Label(
                    cmd_frame,
                    text=f"Action: {act_type}\nCommand: {cmd_txt}\nWorkspace: {ws_txt}",
                    bg=col["input"], fg=col["acc2"], wraplength=488, justify="left",
                    font=("Consolas", 8), padx=10, pady=8,
                ).pack(anchor="w")

                def _decide(val: str):
                    decision_box["val"] = val
                    try:
                        dlg.grab_release()
                    except Exception:
                        pass
                    try:
                        dlg.destroy()
                    except Exception:
                        pass
                    done_ev.set()

                dlg.protocol("WM_DELETE_WINDOW", lambda: _decide("deny"))

                brow = tk.Frame(card, bg=col["panel"])
                brow.pack(fill="x", padx=16, pady=(12, 10))
                tk.Button(
                    brow, text="\u2713 Allow This Action",
                    command=lambda: _decide("allow_once"),
                    bg=col["pri"], fg=col["bg"], relief="flat", borderwidth=0,
                    cursor="hand2", font=("Segoe UI", 9, "bold"), padx=12, pady=5,
                ).pack(side="left")
                tk.Button(
                    brow, text="\u2713\u2713 Allow for This Build",
                    command=lambda: _decide("allow_build"),
                    bg=col["input"], fg=col["green"], relief="flat", borderwidth=0,
                    highlightthickness=1, highlightbackground=col["mid"],
                    cursor="hand2", font=("Segoe UI", 9, "bold"), padx=12, pady=5,
                ).pack(side="left", padx=(8, 0))
                tk.Button(
                    brow, text="\u2715 Deny (Block)",
                    command=lambda: _decide("deny"),
                    bg="#3a1425", fg=col["mutcol"], relief="flat", borderwidth=0,
                    cursor="hand2", font=("Segoe UI", 9, "bold"), padx=12, pady=5,
                ).pack(side="right")
            except Exception:
                done_ev.set()

        self._safe_ui(_show_modal)
        done_ev.wait(timeout=60.0)
        return decision_box["val"]

    # ── Developer credit link & Window Close / Bottom-Right Dock (v1.5.8) ──

    DEVELOPER_URL = "https://freelancertiton.me/"

    def _open_developer_link(self, _event=None):
        """Open developer portfolio in system browser when clicking TITON."""
        url = self.DEVELOPER_URL
        try:
            if hasattr(os, "startfile"):
                os.startfile(url)
                return
        except Exception:
            pass
        try:
            import webbrowser
            webbrowser.open(url, new=2)
        except Exception:
            pass

    def _on_window_close(self):
        """Title-bar Close (X) obeys the Active/Deactive Lifecycle Circle:
        - Agent ACTIVE (ON)  -> do NOT quit; minimize to bottom-right dock + tray.
        - Agent DEACTIVE (OFF) -> shut down completely & persist OFF for next boot.
        """
        from core.session.lifecycle import close_action_for_power
        action = close_action_for_power(bool(getattr(self, "_agent_power", True)))
        if action == "minimize_bottom_right":
            self.minimize_to_bottom_right()
        else:
            self.force_quit_all()

    def minimize_to_bottom_right(self):
        """Hide main window and dock a sleek compact pill at bottom-right."""
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self.minimize_to_bottom_right)
            return
        try:
            if getattr(self, "_tools_win", None) is not None:
                self._tools_win.withdraw()
        except Exception:
            pass
        try:
            self.root.withdraw()
        except Exception:
            pass
        self._show_mini_dock()

    def _show_mini_dock(self):
        """Create or reveal the compact bottom-right minimized agent dock."""
        col = self.col
        dock = getattr(self, "_mini_dock", None)
        if dock is not None:
            try:
                if dock.winfo_exists():
                    self._refresh_mini_dock()
                    self._place_mini_dock_bottom_right(dock)
                    dock.deiconify()
                    dock.lift()
                    return
            except Exception:
                self._mini_dock = None

        dock = tk.Toplevel(self.root)
        self._mini_dock = dock
        dock.withdraw()
        dock.overrideredirect(True)
        try:
            dock.attributes("-topmost", True)
        except Exception:
            pass
        dock.configure(bg=col["pri"])
        inner = tk.Frame(dock, bg=col["panel"], padx=10, pady=7)
        inner.pack(fill="both", expand=True, padx=1, pady=1)

        # Sonu icon mark
        try:
            _bi = Image.open(BASE_DIR / "assets" / "brand-icon.png").convert("RGBA")
            _bi = _bi.resize((26, 26), Image.LANCZOS)
            _dimg = ImageTk.PhotoImage(_bi, master=dock)
            _ico_lbl = tk.Label(inner, image=_dimg, bg=col["panel"], cursor="hand2")
            _ico_lbl.image = _dimg
        except Exception:
            _ico_lbl = tk.Label(inner, text="\u2726", bg=col["panel"], fg=col["pri"],
                                font=("Segoe UI", 12, "bold"), cursor="hand2")
        _ico_lbl.pack(side="left", padx=(0, 8))
        _ico_lbl.bind("<Double-Button-1>", lambda _e: self.restore_from_minimized())

        self._mini_status_lbl = tk.Label(
            inner, text="\u25cf SONU AI \u00b7 ACTIVE",
            bg=col["panel"], fg=col["green"],
            font=("Consolas", 8, "bold"), cursor="fleur",
        )
        self._mini_status_lbl.pack(side="left", padx=(0, 10))

        # Allow gentle dragging of the mini-dock if desired
        _drag = {"x": 0, "y": 0}
        def _start_drag(ev):
            _drag["x"], _drag["y"] = ev.x_root - dock.winfo_x(), ev.y_root - dock.winfo_y()
        def _do_drag(ev):
            dock.geometry(f"+{ev.x_root - _drag['x']}+{ev.y_root - _drag['y']}")
        for _w in (inner, self._mini_status_lbl):
            _w.bind("<ButtonPress-1>", _start_drag)
            _w.bind("<B1-Motion>", _do_drag)
            _w.bind("<Double-Button-1>", lambda _e: self.restore_from_minimized())

        self._mini_open_btn = tk.Button(
            inner, text="\u2197 Open", command=self.restore_from_minimized,
            bg="#9a3d6b", fg="#ffe9f6", activebackground=col["pri"],
            activeforeground=col["bg"], relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), padx=9, pady=3, cursor="hand2",
        )
        self._mini_open_btn.pack(side="right")

        self._refresh_mini_dock()
        self._place_mini_dock_bottom_right(dock)
        dock.deiconify()
        dock.lift()

    def _place_mini_dock_bottom_right(self, dock):
        try:
            dock.update_idletasks()
            dw, dh = 264, 44
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            x = max(12, sw - dw - 18)
            y = max(12, sh - dh - 58)   # sits cleanly above Windows taskbar on bottom-right
            dock.geometry(f"{dw}x{dh}+{x}+{y}")
        except Exception:
            pass

    def _refresh_mini_dock(self):
        lbl = getattr(self, "_mini_status_lbl", None)
        if lbl is None:
            return
        try:
            if not lbl.winfo_exists():
                return
            if getattr(self, "_agent_power", True):
                txt = "\u25cf SONU AI \u00b7 MUTED" if self.muted else "\u25cf SONU AI \u00b7 ACTIVE"
                fg  = self.col["acc2"] if self.muted else self.col["green"]
            else:
                txt = "\u25c7 SONU AI \u00b7 OFF"
                fg  = self.col["mutcol"]
            lbl.configure(text=txt, fg=fg)
        except Exception:
            pass

    def restore_from_minimized(self):
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self.restore_from_minimized)
            return
        """Hide bottom-right mini-dock and bring main window back to front."""
        dock = getattr(self, "_mini_dock", None)
        if dock is not None:
            try:
                if dock.winfo_exists():
                    dock.withdraw()
            except Exception:
                pass
        try:
            self.root.deiconify()
            self.root.state("normal")
            self.root.lift()
            self.root.focus_force()
            from core.ui.window_chrome import apply_dark_chrome
            apply_dark_chrome(self.root, icon_dir=BASE_DIR / "assets")
        except Exception:
            pass

    def force_quit_all(self):
        """Complete deadlock-free shutdown (used when closing while Agent is OFF or via Tray Quit).
        Arms a 1.5s hard OS exit watchdog FIRST so Win32/Tk/COM/camera teardown can never leave a zombie process."""
        self._explicit_quit = True
        def _hard_exit_watchdog():
            try:
                os._exit(0)
            except Exception:
                pass

        wd = threading.Timer(1.5, _hard_exit_watchdog)
        wd.daemon = True
        wd.start()

        try:
            callback = getattr(self, "on_agent_control", None)
            if callable(callback):
                callback("off")
        except Exception:
            pass

        try:
            if not getattr(self, "_agent_power", True):
                from core.session.lifecycle import persist_agent_active
                persist_agent_active(False)
        except Exception:
            pass
        try:
            wakeup_f = get_state_dir("sonuai.wakeup.json")
            if wakeup_f.exists():
                wakeup_f.unlink(missing_ok=True)
        except Exception:
            pass
        try:
            if "vision.camera_manager" in sys.modules:
                sys.modules["vision.camera_manager"].get_camera().stop()
        except Exception:
            pass
        try:
            from actions.system_tray import stop as _tray_stop
            _tray_stop()
        except Exception:
            pass
        try:
            if getattr(self, "_mini_dock", None) is not None:
                self._mini_dock.destroy()
        except Exception:
            pass
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass
        os._exit(0)

    # ── Theme ────────────────────────────────────────────────────────────────

    def set_theme(self, name: str):
        if name and name != "rose":
            return  # single-color build
        if name not in THEMES:
            return
        self._theme = name
        self.col    = dict(THEMES[name])
        _save_theme_name(name)
        self._safe_ui(self._apply_theme_ui)

    def cycle_theme(self):
        """Single-color build (Rose only) — the theme picker is gone."""
        try:
            self.write_log("SYS: Single-color build — Rose palette only.")
        except Exception:
            pass

    def _apply_theme_ui(self):
        self.root.configure(bg=self.col["bg"])
        self.bg.configure(bg=self.col["bg"])
        self.log_frame.configure(bg=self.col["panel"],
                                 highlightbackground=self.col["mid"])
        if hasattr(self, "_chat_restyle_all"):
            self._chat_restyle_all()
        self._draw_mute_button()
        self._refresh_input_style()
        self._apply_deck_theme()
        # Rose widgets (topbar, composer hint, chat head, tools window)
        for w, mode in ((getattr(self, "_lang_menu", None), "ctl"),
                        (getattr(self, "_settings_btn", None), "ctl"),
                        (getattr(self, "_send_hint", None), "lbl"),
                        (getattr(self, "_tools_win", None), "win")):
            if w is None:
                continue
            try:
                if mode == "ctl":
                    w.configure(bg=self.col["input"], fg=self.col["text"],
                                activebackground=self.col["pri"],
                                activeforeground=self.col["bg"],
                                highlightbackground=self.col["mid"])
                elif mode == "lbl":
                    w.configure(bg=self.col["panel"], fg=self.col["dim"])
                else:
                    w.configure(bg=self.col["bg"])
            except Exception:
                pass
        try:
            for ch in self.log_frame.winfo_children():
                ch.configure(bg=self.col["panel"])
                for gch in ch.winfo_children():
                    gch.configure(bg=self.col["panel"])
        except Exception:
            pass
        self._apply_chat_appearance()
        self._refresh_chat_status()

    def _refresh_input_style(self):
        try:
            self._input_text.configure(fg=self.col["text"],
                                       bg=self.col["input"],
                                       insertbackground=self.col["text"],
                                       highlightbackground=self.col["inp_border"],
                                       highlightcolor=self.col["pri"])
            if getattr(self, "_attach_btn", None) is not None:
                self._attach_btn.configure(fg=self.col["text"],
                                           highlightbackground=self.col["mid"])
            self._send_btn.configure(fg=self.col["pri"],
                                     highlightbackground=self.col["mid"])
        except Exception:
            pass

    def _build_command_deck(self):
        """Rose sidebar (brand · nav · companion) + Desktop-tools window.

        Follows the Rose reference layout: the left column is the app sidebar,
        while quick actions and vision controls live in a separate
        'Desktop tools' window opened from Settings.
        """
        col = self.col
        self._left_deck = tk.Frame(self.root, bg=col["panel"],
                                   highlightbackground=col["mid"],
                                   highlightthickness=1)

        # ── brand ─────────────────────────────────────────────────────────
        brand = tk.Frame(self._left_deck, bg=col["panel"])
        brand.pack(fill="x", padx=14, pady=(14, 4))
        # Template .mark: brand-icon.png (S logo) in a rounded tile
        try:
            _bi = Image.open(BASE_DIR / "assets" / "brand-icon.png")
            _bi = _bi.convert("RGBA").resize((40, 44), Image.LANCZOS)
            _mask = Image.new("L", (40, 44), 0)
            ImageDraw.Draw(_mask).rounded_rectangle(
                (0, 0, 39, 43), radius=12, fill=255)
            _bi.putalpha(_mask)
            _mark_img = ImageTk.PhotoImage(_bi)
            _sq = tk.Label(brand, image=_mark_img,
                           bg=col["panel"], cursor="hand2")
            _sq.image = _mark_img
        except Exception:
            _sq = tk.Frame(brand, width=40, height=44, bg="#241723",
                           highlightbackground=col["mid"],
                           highlightthickness=1, cursor="hand2")
            tk.Label(_sq, text="\u2726", bg="#241723", fg="#f4eaf0",
                     font=("Segoe UI", 20)).place(relx=0.5, rely=0.5,
                                                  anchor="center")
        _sq.pack(side="left")
        if isinstance(_sq, tk.Frame):
            _sq.pack_propagate(False)
        _sq.bind("<Button-1>", lambda e: self._nav_home())
        btxt = tk.Frame(brand, bg=col["panel"])
        btxt.pack(side="left", padx=8)
        tk.Label(btxt, text="SONU AI", bg=col["panel"], fg=col["pri"],
                 font=("Segoe UI", 14, "bold")).pack(anchor="w")
        _sub_row = tk.Frame(btxt, bg=col["panel"])
        _sub_row.pack(anchor="w")
        tk.Label(_sub_row, text="AI AGENT / ", bg=col["panel"], fg=col["dim"],
                 font=("Consolas", 7)).pack(side="left")
        _brand_titon = tk.Label(_sub_row, text="TITON", bg=col["panel"],
                                fg=col["acc2"], font=("Consolas", 7, "bold"),
                                cursor="hand2")
        _brand_titon.pack(side="left")
        _brand_titon.bind("<Button-1>", self._open_developer_link)
        _brand_titon.bind("<Enter>", lambda _e: _brand_titon.configure(
            fg=self.col["pri"], font=("Consolas", 7, "bold", "underline")))
        _brand_titon.bind("<Leave>", lambda _e: _brand_titon.configure(
            fg=self.col["acc2"], font=("Consolas", 7, "bold")))

        # ── nav (v1.6.0: smooth 36px rounded pill cards + 20px 8x-LANCZOS vector icons) ──
        tk.Label(self._left_deck, text="YOUR WORKSPACE", bg=col["panel"],
                 fg=col["dim"], font=("Consolas", 8, "bold")).pack(
            anchor="w", padx=16, pady=(12, 5))
        self._nav_btns = {}
        self._nav_icons = {}          # keep PhotoImage refs alive
        self._nav_draw_fns = {}
        self._nav_hover = {}
        self._nav_active_name = "Conversation"
        self._nav_proj_count = 0
        self._nav_proj_pulse = False

        def _nav_click(item_name: str, target_cmd):
            # Conversation stays primary workspace; flash/highlight clicked item cleanly
            self._nav_active_name = "Conversation" if item_name == "Conversation" else item_name
            for nm, fn in list(self._nav_draw_fns.items()):
                try:
                    fn()
                except Exception:
                    pass
            try:
                target_cmd()
            finally:
                if item_name != "Conversation":
                    self.root.after(420, lambda: self._set_active_nav("Conversation"))

        # Settings & Appearance removed from left sidebar per user request (already in top bar)
        for icon_name, name, cmd, active in [
            ("\u25c9", "Conversation",  self._nav_home,                    True),
            ("\u25b1", "Projects",      self._nav_projects,                False),
            ("\u2318", "Desktop tools", self._open_tools,                  False),
        ]:
            _wrap = tk.Frame(self._left_deck, bg=col["panel"])
            _wrap.pack(fill="x", padx=10, pady=2)
            _nav_c = tk.Canvas(_wrap, bg=col["panel"],
                               highlightthickness=0, height=36, cursor="hand2")
            _nav_c.pack(fill="x")
            self._nav_hover[name] = False

            def _make_drawer(cv=_nav_c, glyph=icon_name, lb=name):
                def _draw_row(_ev=None):
                    try:
                        if not cv.winfo_exists():
                            return
                        cc = self.col
                        cv.configure(bg=cc["panel"])
                        w = cv.winfo_width()
                        if w < 24:
                            return
                        cv.delete("all")
                        is_act = (getattr(self, "_nav_active_name", "Conversation") == lb)
                        is_hov = bool(self._nav_hover.get(lb, False))
                        is_pulse = (lb == "Projects" and getattr(self, "_nav_proj_pulse", False))

                        if is_pulse:
                            pill_bg = "#321a2f"
                            pill_bd = cc["pri"]
                            fg_txt = cc["pri"]
                            fg_ic = cc["pri"]
                        elif is_act:
                            pill_bg = cc["input"]
                            pill_bd = cc["mid"]
                            fg_txt = "#f8e3ed"
                            fg_ic = cc["pri"]
                        elif is_hov:
                            pill_bg = "#1f1522"
                            pill_bd = "#3b263c"
                            fg_txt = "#ffffff"
                            fg_ic = cc["acc2"]
                        else:
                            pill_bg = cc["panel"]
                            pill_bd = cc["panel"]
                            fg_txt = cc["text"]
                            fg_ic = "#c9b3c3"

                        if is_act or is_hov or is_pulse:
                            self._rrect(cv, 1, 1, w - 2, 35, 11, pill_bg, pill_bd, 1)
                        if is_act:
                            # Sleek vertical accent indicator on left edge of active pill
                            self._rrect(cv, 4, 9, 7, 27, 2, cc["pri"], cc["pri"], 0)

                        try:
                            ic = _icons.glyph_photo(
                                glyph, 20, fg_ic, bg=pill_bg, master=self.root
                            )
                        except Exception:
                            ic = None
                        self._nav_icons[(lb, pill_bg, fg_ic)] = ic
                        x = 15
                        if ic is not None:
                            cv.create_image(x, 18, anchor="w", image=ic)
                            x += 28
                        else:
                            x += 4

                        fnt = ("Segoe UI", 10, "bold") if (is_act or is_pulse) else ("Segoe UI", 10)
                        cv.create_text(x, 18, anchor="w", text=lb, fill=fg_txt, font=fnt)

                        # Live project count pill badge on the right of "Projects"
                        if lb == "Projects":
                            cnt = int(getattr(self, "_nav_proj_count", 0))
                            btxt = str(cnt)
                            bw = max(22, 12 + len(btxt) * 7)
                            bx2 = w - 10
                            bx1 = bx2 - bw
                            bbg = "#381e36" if (cnt > 0 or is_act or is_pulse) else "#1b141e"
                            bbd = cc["pri"] if is_pulse else ("#52304d" if cnt > 0 else cc["mid"])
                            bfg = cc["acc2"] if cnt > 0 else cc["dim"]
                            self._rrect(cv, bx1, 8, bx2, 28, 9, bbg, bbd, 1)
                            cv.create_text((bx1 + bx2) / 2, 18, text=btxt,
                                           fill=bfg, font=("Consolas", 8, "bold"))
                    except Exception:
                        pass
                return _draw_row

            _drawer = _make_drawer()
            self._nav_draw_fns[name] = _drawer
            _nav_c.bind("<Configure>", _drawer)
            _nav_c.bind("<Enter>", lambda _e, nm=name, dr=_drawer: (self._nav_hover.__setitem__(nm, True), dr()))
            _nav_c.bind("<Leave>", lambda _e, nm=name, dr=_drawer: (self._nav_hover.__setitem__(nm, False), dr()))
            _nav_c.bind("<Button-1>", lambda _e, nm=name, c=cmd: _nav_click(nm, c))
            self._nav_btns[name] = _nav_c

        # ── Left-Sidebar Live PROJECTS Section + Agent Visual Pointer (v1.6.0) ──
        self._highlighted_project_id = None
        self._proj_pulse_after = None
        _psec = tk.Frame(self._left_deck, bg=col["panel"])
        _psec.pack(fill="x", padx=12, pady=(10, 2))
        _phdr = tk.Frame(_psec, bg=col["panel"])
        _phdr.pack(fill="x")
        self._sidebar_proj_hdr_lbl = tk.Label(
            _phdr, text="PROJECTS", bg=col["panel"], fg=col["dim"],
            font=("Consolas", 7, "bold"), anchor="w")
        self._sidebar_proj_hdr_lbl.pack(side="left")
        _padd = tk.Label(
            _phdr, text="+", bg=col["panel"], fg=col["acc2"],
            font=("Consolas", 10, "bold"), cursor="hand2", padx=4)
        _padd.pack(side="right")
        _padd.bind("<Button-1>", lambda _e: self._nav_projects())
        self._sidebar_projects_box = tk.Frame(_psec, bg=col["panel"])
        self._sidebar_projects_box.pack(fill="x", pady=(4, 0))
        self.refresh_sidebar_projects()

        # ── sidefoot (index.html visual: rose → safe → build) ──
        # pack side=bottom: FIRST packed = BOTTOM-most → build, safe, rose
        tk.Label(self._left_deck,
                 text=f"SONU AI \u00b7 {APP_VERSION}\n"
                      "WINDOWS 10 / 11 \u00b7 x64\n"
                      "GPU + Visual-Verify Ready",
                 bg=col["panel"], fg=col["dim"], font=("Consolas", 6),
                 justify="left").pack(side="bottom", anchor="w",
                                      padx=14, pady=(2, 6))
        # Template .safe: radius 12 card + border + soft shadow
        _safe_c = tk.Canvas(self._left_deck, bg=col["panel"],
                            highlightthickness=0, height=74)
        _safe_c.pack(side="bottom", anchor="w", padx=12, pady=4, fill="x")

        def _draw_safe(ev=None, cv=_safe_c):
            try:
                w = cv.winfo_width()
                if w < 20:
                    return
                cv.delete("all")
                self._rrect(cv, 1, 5, w - 2, 72, 12, "#1e1520",
                            "#493044", 1, shadow=6, shadow_on=(23, 16, 25))
                cv.create_text(12, 12, anchor="nw",
                               text="\u25c1  Your access policy.",
                               fill="#e6b1ca", font=("Segoe UI", 8, "bold"))
                cv.create_text(12, 30, anchor="nw",
                               text="You decide what Sonu can access. "
                                    "Sensitive actions always ask.",
                               fill="#c3acbd", font=("Segoe UI", 7),
                               width=w - 24)
            except Exception:
                pass
        _safe_c.bind("<Configure>", _draw_safe)
        tk.Label(self._left_deck, text="● SONU AI\nDark. Warm. Unhurried.",
                 bg=col["panel"], fg=col["acc2"], font=("Segoe UI", 8),
                 wraplength=202, justify="left").pack(
            side="bottom", anchor="w", padx=14, pady=(8, 4))

        # ── Desktop tools window — 900×600, three function columns, ──────
        #    EVERY function gets its own card, NO scrollbar (v1.5.1).
        self._tools_win = tk.Toplevel(self.root)
        self._tools_win.withdraw()
        _apply_window_identity(self._tools_win, "Sonu AI Agent \u2014 Desktop tools")
        self._tools_win.configure(bg=col["bg"])
        self._tools_win.resizable(False, False)
        self._tools_win.protocol("WM_DELETE_WINDOW", self._tools_win.withdraw)

        def _tcard(parent, title, color):
            card = tk.Frame(parent, bg=col["panel"],
                            highlightbackground=col["mid"],
                            highlightthickness=1)
            tk.Label(card, text=title, bg=col["panel"], fg=color,
                     font=("Consolas", 8, "bold")).pack(
                anchor="w", padx=12, pady=(10, 4))
            return card

        def _tbtn(card, label, command, mode=None):
            self._deck_button(card, label, command, mode)

        head = tk.Frame(self._tools_win, bg=col["bg"])
        head.pack(fill="x", padx=16, pady=(12, 6))
        tk.Label(head, text="DESKTOP TOOLS", bg=col["bg"], fg=col["pri"],
                 font=("Consolas", 13, "bold")).pack(side="left")
        tk.Label(head, text="Every function, one card \u00b7 900\u00d7600",
                 bg=col["bg"], fg=col["dim"],
                 font=("Segoe UI", 9)).pack(side="right")

        cols = tk.Frame(self._tools_win, bg=col["bg"])
        cols.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        c1 = tk.Frame(cols, bg=col["bg"]); c1.pack(side="left", fill="both", expand=True, padx=(0, 8))
        c2 = tk.Frame(cols, bg=col["bg"]); c2.pack(side="left", fill="both", expand=True, padx=8)
        c3 = tk.Frame(cols, bg=col["bg"]); c3.pack(side="left", fill="both", expand=True, padx=(8, 0))

        # Column 1 — quick actions + recording
        qc = _tcard(c1, "QUICK ACTIONS", col["pri"])
        qc.pack(fill="both", expand=True)
        self._deck_button(qc, "VISION ARCADE", "__open_arcade__")
        for label, command in [("DAILY BRIEFING", "give me my daily briefing"),
                               ("SYSTEM STATUS", "show system status"),
                               ("READ SCREEN", "read my screen"),
                               ("FOCUS MODE", "start focus mode")]:
            self._deck_button(qc, label, command)
        rc = _tcard(c1, "SCREEN RECORDING", col["acc2"])
        rc.pack(fill="both", expand=True, pady=(10, 0))
        self._deck_button(rc, "START RECORDING", "__record_start__")
        self._deck_button(rc, "STOP RECORDING", "__record_stop__")

        # Column 2 — camera control + live vision modes
        cc = _tcard(c2, "CAMERA \u00b7 LIVE VISION", col["acc2"])
        cc.pack(fill="both", expand=True)
        self._deck_button(cc, "OPEN CAMERA PREVIEW", "__open_preview__")
        for label, mode in [("GESTURE CONTROL", "gesture"), ("OBJECT DETECTION", "objects"),
                            ("AIR MOUSE", "air_mouse"), ("VOLUME HAND", "volume"),
                            ("POSTURE", "posture"), ("MOTION WATCH", "motion")]:
            self._deck_button(cc, label, f"start vision {mode}", mode)
        self._deck_button(cc, "STOP VISION", "stop vision", "STANDBY")

        # Column 3 — one-shot scans + module status
        sc = _tcard(c3, "ONE-SHOT SCANS", col["acc2"])
        sc.pack(fill="both", expand=True)
        for label, command in [("SNAPSHOT", "take a camera snapshot"),
                               ("FACE COUNT", "count faces in front of the camera"),
                               ("READ QR", "read a QR code with the camera"),
                               ("READ TEXT", "read text with the camera"),
                               ("REMOVE BACKGROUND", "remove the background from the camera subject"),
                               ("DESCRIBE SCENE", "describe everything visible to the camera")]:
            self._deck_button(sc, label, command)
        ms = _tcard(c3, "LOCAL CV MODULES", col["dim"])
        ms.pack(fill="both", expand=True, pady=(10, 0))
        for text in ("HAND LANDMARKS   READY", "POSE ESTIMATION   READY",
                     "QR / FACE SCAN   READY"):
            self._deck_label(ms, text, compact=True)
        self._vision_status = tk.Label(ms, text="\u25cf STANDBY", anchor="w",
                                       bg=col["panel"], fg=col["green"],
                                       font=("Consolas", 9, "bold"))
        self._vision_status.pack(fill="x", padx=12, pady=(8, 2))
        self._vision_signal_label = tk.Label(ms, text=self.vision_signal,
                                             anchor="w", justify="left",
                                             wraplength=250,
                                             bg=col["panel"], fg=col["text"],
                                             font=("Consolas", 8))
        self._vision_signal_label.pack(fill="x", padx=12, pady=(4, 10))

    def _open_tools(self):
        """Nav: Desktop tools window (same deck as the vision console)."""
        try:
            self._tools_win.deiconify()
            self._tools_win.lift()
            self._tools_win.focus_force()
        except Exception:
            pass

    def _nav_home(self):
        """Template: Conversation (data-action=home) — raise the workspace."""
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass

    def _nav_conversation(self):
        try:
            self._input_text.focus_set()
        except Exception:
            pass

    def _nav_projects(self):
        """Projects — 900×600 manager. Build real software with a
        five-agent team: OpenRouter (primary) + FreeLLMAPI (optional
        local proxy) — used ONLY for project work, never for chat."""
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self._nav_projects)
            return
        import os as _os
        from pathlib import Path as _Path
        import projects as _projects

        try:
            if getattr(self, "_proj_win", None) is not None and \
                    self._proj_win.winfo_exists():
                self._proj_win.deiconify()
                self._proj_win.lift()
                return
        except Exception:
            pass
        col = self.col
        win = tk.Toplevel(self.root)
        win.title("Projects")
        _apply_window_identity(win, win.title())
        win.configure(bg=col["bg"])
        win.geometry("900x600")
        win.minsize(860, 560)
        self._proj_win = win
        self._proj_items = _projects.load_projects()
        self._proj_sel = 0

        head = tk.Frame(win, bg=col["bg"])
        head.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(head, text="PROJECTS", bg=col["bg"], fg=col["pri"],
                 font=("Segoe UI", 14, "bold")).pack(side="left")
        tk.Label(head, text="   Domain-Isolated Specialist Studio  \u00b7  Software \u00b7 Image \u00b7 GPU Video \u00b7 Office \u00b7 Social",
                 bg=col["bg"], fg=col["dim"],
                 font=("Segoe UI", 9)).pack(side="left", pady=(6, 0))
        tk.Button(head, text="\uff0b NEW PROJECT",
                  command=lambda: self._project_form(),
                  bg=col["pri"], fg=col["bg"], relief="flat",
                  borderwidth=0, activebackground=col["acc2"],
                  activeforeground=col["bg"], cursor="hand2",
                  font=("Segoe UI", 9, "bold")).pack(side="right")
        tk.Button(head, text="MCP SERVERS",
                  command=self._open_mcp_panel,
                  bg=col["input"], fg=col["pri"], relief="flat",
                  borderwidth=0, activebackground=col["mid"],
                  activeforeground=col["pri"], cursor="hand2",
                  font=("Segoe UI", 9, "bold")).pack(side="right", padx=(0, 8))

        body = tk.Frame(win, bg=col["bg"])
        body.pack(fill="both", expand=True, padx=18, pady=(0, 14))
        self._proj_body = body
        self._proj_os = _os
        self._proj_pathmod = _Path
        self._proj_mod = _projects

        # ── left rail: project list (Live Green Pulse / Red Dot cards + synced Listbox) ──
        left = tk.Frame(body, bg=col["panel"],
                        highlightbackground=col["mid"], highlightthickness=1, width=228)
        left.pack(side="left", fill="y", padx=(0, 12))
        left.pack_propagate(False)
        self._proj_left_hdr = tk.Label(
            left, text="YOUR PROJECTS", bg=col["panel"],
            fg=col["dim"], font=("Consolas", 8, "bold"), anchor="w"
        )
        self._proj_left_hdr.pack(fill="x", padx=10, pady=(10, 4))

        cards_cv = tk.Canvas(left, bg=col["input"], highlightthickness=1,
                             highlightbackground=col["mid"], borderwidth=0)
        cards_cv.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        cards_inner = tk.Frame(cards_cv, bg=col["input"])
        cards_win = cards_cv.create_window((0, 0), window=cards_inner, anchor="nw")
        cards_cv.bind(
            "<Configure>",
            lambda ev: (
                cards_cv.itemconfigure(cards_win, width=max(160, ev.width - 2)),
                cards_cv.configure(scrollregion=cards_cv.bbox("all")),
            ),
        )
        cards_inner.bind(
            "<Configure>",
            lambda _ev: cards_cv.configure(scrollregion=cards_cv.bbox("all")),
        )
        self._proj_cards_canvas = cards_cv
        self._proj_cards_box = cards_inner

        # Keep synced tk.Listbox instance attached for programmatic/test compatibility
        lst = tk.Listbox(left, bg=col["input"], fg=col["text"],
                         selectbackground=col["pri"],
                         selectforeground=col["bg"], relief="flat",
                         borderwidth=0, highlightthickness=0,
                         font=("Segoe UI", 9), exportselection=False,
                         width=26, height=1)
        self._proj_list = lst

        def _pick(event=None):
            sel = lst.curselection()
            if sel:
                self._proj_sel = sel[0]
                self._project_detail()
        lst.bind("<<ListboxSelect>>", _pick)
        lst.bind("<Double-Button-1>", _pick)

        # right pane container
        right = tk.Frame(body, bg=col["panel"],
                         highlightbackground=col["mid"], highlightthickness=1)
        right.pack(side="left", fill="both", expand=True)
        self._proj_right = right

        self._project_refresh()
        self._project_detail()

    # ── Projects helpers ─────────────────────────────────────────────────
    @staticmethod
    def _project_icon(it: dict) -> str:
        """Smooth per-project glyph (v1.5.0): deterministic hash → one of
        six rounded shapes; runs>0 projects get the done-mark."""
        glyphs = ("\u25c9", "\u25c8", "\u25cb", "\u25ce", "\u273f", "\u2742")
        title = (it.get("title") or "").strip()
        h = 0
        for ch in title:
            h = (h * 31 + ord(ch)) & 0xFFFF
        g = glyphs[h % len(glyphs)]
        if it.get("runs", 0):
            g = "\u2713"          # built at least once — soft checkmark
        return g

    def _set_active_nav(self, name: str):
        self._nav_active_name = name
        for fn in list(getattr(self, "_nav_draw_fns", {}).values()):
            try:
                fn()
            except Exception:
                pass

    def _redraw_nav_item(self, name: str):
        fn = getattr(self, "_nav_draw_fns", {}).get(name)
        if callable(fn):
            try:
                fn()
            except Exception:
                pass

    def _open_mcp_panel(self):
        """Free MCP servers for the Project Studio — auto-start on demand,
        auto-stop after work. Shows per-domain servers, which agents use
        them, and Start/Stop controls."""
        col = self.col
        parent = getattr(self, "_proj_win", None) or self.root
        try:
            from core.studio.mcp_manager import get_mcp_manager
            mgr = get_mcp_manager()
        except Exception as exc:
            try:
                from tkinter import messagebox
                messagebox.showerror("MCP unavailable", f"{type(exc).__name__}: {exc}", parent=parent)
            except Exception:
                pass
            return
        win = tk.Toplevel(parent)
        win.title("MCP Servers — Project Studio")
        _apply_window_identity(win, win.title())
        win.configure(bg=col["panel"])
        win.geometry("860x620")
        win.minsize(720, 480)
        try:
            win.transient(parent)
        except Exception:
            pass
        started_here: list[str] = []

        body = tk.Frame(win, bg=col["panel"])
        body.pack(fill="both", expand=True, padx=16, pady=12)
        tk.Label(body, text="FREE MCP SERVERS  ·  AUTO-START ON DEMAND  ·  AUTO-STOP AFTER WORK",
                 bg=col["panel"], fg=col["pri"], font=("Consolas", 10, "bold")).pack(anchor="w")
        tk.Label(body, text="Coding, image, video, office and general servers are bound to the "
                             "Project Studio agents as skills. They launch only when a project run needs "
                             "them and stop automatically when the work finishes (or after 180s idle).",
                 bg=col["panel"], fg=col["dim"], wraplength=820, justify="left",
                 font=("Segoe UI", 8)).pack(anchor="w", pady=(3, 10))

        list_frame = tk.Frame(body, bg=col["panel"])
        list_frame.pack(fill="both", expand=True)

        def _selected_workspace() -> str:
            try:
                items = getattr(self, "_proj_items", []) or []
                idx = int(getattr(self, "_proj_sel", 0) or 0)
                if 0 <= idx < len(items):
                    return str(items[idx].get("workspace") or ".")
            except Exception:
                pass
            return "."

        def _refresh():
            for child in list_frame.winfo_children():
                child.destroy()
            state_colors = {"running": "#22c55e", "stopped": col["dim"],
                            "disabled": col["dim"], "unavailable": "#ef4444",
                            "unknown": col["dim"]}
            for st in mgr.all_status():
                row = tk.Frame(list_frame, bg=col["input"], highlightbackground=col["mid"],
                               highlightthickness=1)
                row.pack(fill="x", pady=(0, 6))
                left_txt = tk.Frame(row, bg=col["input"])
                left_txt.pack(side="left", fill="x", expand=True, padx=10, pady=6)
                domains = "/".join(st.get("domains") or [])
                agents = ", ".join(st.get("agents") or [])
                tk.Label(left_txt,
                         text=f"● {st['display']}  [{domains}]  —  {st['state']}"
                              + (f"  ·  tools: {', '.join(st.get('tools') or [])}" if st.get("tools") else ""),
                         bg=col["input"], fg=state_colors.get(st["state"], col["text"]),
                         anchor="w", justify="left", font=("Segoe UI", 9, "bold")).pack(fill="x")
                sub = st.get("description") or ""
                if agents:
                    sub += f"  ·  Agents: {agents}"
                if st["state"] == "unavailable":
                    sub += "  ·  Needs the runtime on PATH (or enable it in Settings)."
                tk.Label(left_txt, text=sub, bg=col["input"], fg=col["dim"],
                         anchor="w", justify="left", wraplength=600,
                         font=("Segoe UI", 8)).pack(fill="x")
                btns = tk.Frame(row, bg=col["input"])
                btns.pack(side="right", padx=10)
                sid = st["id"]
                if st["state"] == "running":
                    tk.Button(btns, text="STOP", cursor="hand2", relief="flat", borderwidth=0,
                              bg=col["mid"], fg=col["text"], font=("Segoe UI", 8, "bold"),
                              command=lambda s=sid: (mgr.stop(s),
                                                     started_here.remove(s) if s in started_here else None,
                                                     self._safe_ui(_refresh))).pack(side="left", padx=(0, 6))
                elif st.get("enabled") and st["state"] in ("stopped", "unavailable"):
                    def _start(s=sid):
                        def _job():
                            if mgr.ensure_started(s, _selected_workspace()) and s not in started_here:
                                started_here.append(s)
                            self._safe_ui(_refresh)
                        threading.Thread(target=_job, daemon=True).start()
                    tk.Button(btns, text="START", cursor="hand2", relief="flat", borderwidth=0,
                              bg=col["pri"], fg=col["bg"], font=("Segoe UI", 8, "bold"),
                              command=_start).pack(side="left", padx=(0, 6))

        _refresh()
        foot = tk.Frame(body, bg=col["panel"])
        foot.pack(fill="x", pady=(8, 0))
        tk.Button(foot, text="REFRESH", cursor="hand2", relief="flat", borderwidth=0,
                  bg=col["mid"], fg=col["text"], font=("Segoe UI", 8, "bold"),
                  command=lambda: self._safe_ui(_refresh)).pack(side="left")
        tk.Button(foot, text="CLOSE", cursor="hand2", relief="flat", borderwidth=0,
                  bg=col["pri"], fg=col["bg"], font=("Segoe UI", 8, "bold"),
                  command=lambda: win.destroy()).pack(side="right")

        def _on_close():
            # Auto-stop anything this panel started — work window closed.
            try:
                if started_here:
                    mgr.stop_all(list(started_here))
            except Exception:
                pass
            try:
                win.destroy()
            except Exception:
                pass

        win.protocol("WM_DELETE_WINDOW", _on_close)

    def close_projects_window(self) -> bool:
        """Close ONLY the Projects Studio Toplevel modal (never terminates SonuAI.exe)."""
        win = getattr(self, "_proj_win", None)
        if win is None:
            return False
        closed_holder = [False]
        try:
            if win.winfo_exists():
                closed_holder[0] = True
                self._safe_ui(lambda: win.destroy() if win.winfo_exists() else None)
        except Exception:
            pass
        self._proj_win = None
        return closed_holder[0]

    def _draw_project_status_dot(self, cv: tk.Canvas, is_running: bool, phase: int = 0, is_completed: bool = False):
        """Render animated GREEN PULSE (running), solid TEAL DOT (completed/ready), or RED DOT (stopped)."""
        try:
            if not cv.winfo_exists():
                return
            cv.delete("all")
            w = max(14, int(cv.cget("width") or 16))
            h = max(14, int(cv.cget("height") or 16))
            cx, cy = w / 2.0, h / 2.0
            if is_running:
                # 4-frame smooth breathing + expanding emerald halo pulse
                p = phase % 6
                outer_r = 4.2 + p * 0.65
                halo_cols = ("#166534", "#15803d", "#22c55e", "#4ade80", "#22c55e", "#15803d")
                cv.create_oval(
                    cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r,
                    outline=halo_cols[p], fill="#0f2e1d" if p < 3 else "", width=1.5
                )
                core_r = 3.6 if (p % 2 == 0) else 4.1
                cv.create_oval(
                    cx - core_r, cy - core_r, cx + core_r, cy + core_r,
                    fill="#22c55e", outline="#86efac", width=1
                )
            elif is_completed:
                # Crisp Emerald-Teal dot when deliverables are built & ready on disk
                cv.create_oval(
                    cx - 4.5, cy - 4.5, cx + 4.5, cy + 4.5,
                    fill="#0d2e28", outline="#0f766e", width=1
                )
                cv.create_oval(
                    cx - 3.3, cy - 3.3, cx + 3.3, cy + 3.3,
                    fill="#10b981", outline="#6ee7b7", width=1
                )
            else:
                # Solid crisp RED DOT when project is stopped
                cv.create_oval(
                    cx - 4.5, cy - 4.5, cx + 4.5, cy + 4.5,
                    fill="#45121b", outline="#7f1d1d", width=1
                )
                cv.create_oval(
                    cx - 3.3, cy - 3.3, cx + 3.3, cy + 3.3,
                    fill="#ef4444", outline="#f87171", width=1
                )
        except Exception:
            pass

    def _ensure_proj_pulse_timer(self):
        if getattr(self, "_proj_pulse_loop_id", None) is not None:
            return

        def _step():
            self._proj_pulse_loop_id = None
            try:
                if not self.root.winfo_exists():
                    return
            except Exception:
                return
            self._proj_pulse_phase = (getattr(self, "_proj_pulse_phase", 0) + 1) % 60
            try:
                import projects as _pmod
                st_map = {s["id"]: s for s in _pmod.get_all_project_statuses()}
            except Exception:
                st_map = {}

            alive_entries = []
            any_running = False
            for entry in list(getattr(self, "_proj_pulse_canvases", [])):
                cv = entry.get("cv")
                pid = entry.get("pid")
                if cv is None:
                    continue
                try:
                    if not cv.winfo_exists():
                        continue
                except Exception:
                    continue
                st = st_map.get(pid)
                running = bool(st.get("is_running")) if st else False
                done_ready = bool(st.get("is_completed")) if st else False
                if running:
                    any_running = True
                self._draw_project_status_dot(cv, running, self._proj_pulse_phase, is_completed=done_ready)
                lbl_tag = entry.get("tag_lbl")
                if lbl_tag is not None:
                    try:
                        if lbl_tag.winfo_exists() and st is not None:
                            badge_s = st["active_agent"] if running else (st.get("ui_badge") or "STOPPED")
                            fg_s = "#4ade80" if running else ("#34d399" if done_ready else "#f87171")
                            lbl_tag.configure(text=badge_s, fg=fg_s)
                    except Exception:
                        pass
                rt_lbl = entry.get("rt_lbl")
                if rt_lbl is not None and st is not None:
                    try:
                        if rt_lbl.winfo_exists():
                            st_head = "RUNNING (Green Pulse)" if running else (st.get("ui_status_line") or "STOPPED")
                            rt_lbl.configure(
                                text=(
                                    f"STATUS: {st_head}\n"
                                    f"WHEN  : {st['when_ran']}\n"
                                    f"HOW   : {st['how_working']}\n"
                                    f"WHERE : {st['where_located']}"
                                ),
                                fg="#bbf7d0" if running else ("#d1fae5" if done_ready else self.col["text"]),
                            )
                    except Exception:
                        pass
                alive_entries.append(entry)
            self._proj_pulse_canvases = alive_entries
            # Keep animating smoothly at 320ms while any canvas exists
            if alive_entries:
                try:
                    self._proj_pulse_loop_id = self.root.after(320 if any_running else 950, _step)
                except Exception:
                    self._proj_pulse_loop_id = None

        try:
            self._proj_pulse_loop_id = self.root.after(320, _step)
        except Exception:
            self._proj_pulse_loop_id = None

    def refresh_sidebar_projects(self, highlight_id: str | None = None):
        """Render the live project list on the left sidebar with animated
        Green Pulse (running) & Red Dot (stopped) indicators."""
        if highlight_id is not None:
            self._highlighted_project_id = highlight_id
        try:
            import projects as _pmod
            items = _pmod.load_projects()
            statuses = {s["id"]: s for s in _pmod.get_all_project_statuses()}
        except Exception:
            items = []
            statuses = {}
        self._nav_proj_count = len(items)
        self._redraw_nav_item("Projects")

        box = getattr(self, "_sidebar_projects_box", None)
        if box is None:
            return
        try:
            if not box.winfo_exists():
                return
            for ch in box.winfo_children():
                ch.destroy()
        except Exception:
            return

        col = self.col
        hid = getattr(self, "_highlighted_project_id", None)
        running_n = sum(1 for s in statuses.values() if s.get("is_running"))
        hdr = getattr(self, "_sidebar_proj_hdr_lbl", None)
        if hdr is not None and hdr.winfo_exists():
            hdr_txt = (
                f"PROJECTS ({len(items)} \u00b7 {running_n} LIVE)"
                if running_n > 0
                else (f"PROJECTS ({len(items)})" if items else "PROJECTS")
            )
            hdr.configure(
                text=hdr_txt,
                fg="#4ade80" if running_n > 0 else (col["pri"] if hid else col["dim"]),
            )

        if not items:
            lbl = tk.Label(
                box, text="No projects added yet",
                bg=col["panel"], fg=col["dim"], font=("Segoe UI", 8),
                anchor="w", cursor="hand2")
            lbl.pack(fill="x", padx=4, pady=2)
            lbl.bind("<Button-1>", lambda _e: self._nav_projects())
            return

        for idx, it in enumerate(items[:6]):
            pid = it.get("id", "")
            st = statuses.get(pid) or {"is_running": False, "active_agent": "STOPPED"}
            is_run = bool(st.get("is_running"))
            is_hi = bool(hid and pid == hid)
            row_bg = "#13291e" if is_run else ("#2d182b" if is_hi else col["panel"])
            row_bd = "#22c55e" if is_run else (col["pri"] if is_hi else col["panel"])
            row = tk.Frame(
                box, bg=row_bg,
                highlightbackground=row_bd,
                highlightthickness=1 if (is_hi or is_run) else 0,
                cursor="hand2",
            )
            row.pack(fill="x", pady=1)

            dot_cv = tk.Canvas(row, width=16, height=16, bg=row_bg, highlightthickness=0, bd=0, cursor="hand2")
            dot_cv.pack(side="left", padx=(4, 2), pady=2)
            done_side = bool(st.get("is_completed"))
            self._draw_project_status_dot(dot_cv, is_run, getattr(self, "_proj_pulse_phase", 0), is_completed=done_side)

            title = (it.get("title") or "(untitled)").strip()
            if len(title) > 26:  # v2.9.6: 230px sidebar fits ~26 chars (was 15 -> clipped names)
                title = title[:25] + "\u2026"
            lbl = tk.Label(
                row, text=title,
                bg=row_bg,
                fg="#bbf7d0" if is_run else (col["pri"] if is_hi else col["text"]),
                font=("Segoe UI", 8, "bold" if (is_hi or is_run) else "normal"),
                anchor="w", padx=2, pady=3, cursor="hand2",
            )
            lbl.pack(side="left", fill="x", expand=True)

            tag_txt = (st.get("active_agent") or "LIVE") if is_run else (st.get("ui_badge") or "STOPPED")
            tag = tk.Label(
                row, text=tag_txt[:10], bg=row_bg,
                fg="#4ade80" if is_run else ("#34d399" if done_side else "#f87171"),
                font=("Consolas", 6, "bold"), padx=3, cursor="hand2",
            )
            tag.pack(side="right")

            self._proj_pulse_canvases.append({"cv": dot_cv, "pid": pid, "tag_lbl": tag})

            def _open_this(_ev=None, _i=idx, _pid=pid):
                self._proj_sel = _i
                self._highlighted_project_id = _pid
                self._nav_projects()
                if getattr(self, "_proj_items", None):
                    self._project_refresh()
                    self._project_detail()

            for wdg in (row, dot_cv, lbl, tag):
                wdg.bind("<Button-1>", _open_this)

        # Also refresh open Projects Manager cards if visible
        self._render_proj_window_cards(statuses)
        self._ensure_proj_pulse_timer()

    def _render_proj_window_cards(self, statuses: dict | None = None):
        cards_box = getattr(self, "_proj_cards_box", None)
        if cards_box is None:
            return
        try:
            if not cards_box.winfo_exists():
                return
            for ch in cards_box.winfo_children():
                ch.destroy()
        except Exception:
            return
        if statuses is None:
            try:
                import projects as _pmod
                statuses = {s["id"]: s for s in _pmod.get_all_project_statuses()}
            except Exception:
                statuses = {}
        col = self.col
        items = getattr(self, "_proj_items", []) or []
        running_n = sum(1 for it in items if (statuses.get(it.get("id", "")) or {}).get("is_running"))
        lhdr = getattr(self, "_proj_left_hdr", None)
        if lhdr is not None and lhdr.winfo_exists():
            lhdr.configure(
                text=f"YOUR PROJECTS ({len(items)} \u00b7 {running_n} LIVE)" if running_n else f"YOUR PROJECTS ({len(items)})",
                fg="#4ade80" if running_n else col["dim"],
            )

        for idx, it in enumerate(items):
            pid = it.get("id", "")
            st = statuses.get(pid) or {"is_running": False, "active_agent": "STOPPED", "when_ran": ""}
            is_run = bool(st.get("is_running"))
            is_sel = (idx == getattr(self, "_proj_sel", 0))
            c_bg = "#2b1628" if is_sel else ("#12271c" if is_run else col["input"])
            c_bd = col["pri"] if is_sel else ("#22c55e" if is_run else col["mid"])
            card = tk.Frame(
                cards_box, bg=c_bg, highlightbackground=c_bd,
                highlightthickness=1, padx=6, pady=5, cursor="hand2"
            )
            card.pack(fill="x", padx=4, pady=3)

            top_r = tk.Frame(card, bg=c_bg, cursor="hand2")
            top_r.pack(fill="x")
            dcv = tk.Canvas(top_r, width=16, height=16, bg=c_bg, highlightthickness=0, bd=0, cursor="hand2")
            dcv.pack(side="left", padx=(0, 5))
            done_card = bool(st.get("is_completed"))
            self._draw_project_status_dot(dcv, is_run, getattr(self, "_proj_pulse_phase", 0), is_completed=done_card)

            t_str = (it.get("title") or "(untitled)").strip()
            if len(t_str) > 20:
                t_str = t_str[:19] + "\u2026"
            tlbl = tk.Label(
                top_r, text=t_str, bg=c_bg,
                fg=col["pri"] if is_sel else ("#bbf7d0" if is_run else col["text"]),
                font=("Segoe UI", 9, "bold"), anchor="w", cursor="hand2"
            )
            tlbl.pack(side="left", fill="x", expand=True)

            sub_txt = st.get("active_agent") if is_run else (st.get("ui_badge") or "STOPPED")
            slbl = tk.Label(
                card, text=f"{sub_txt}  \u00b7  runs: {it.get('runs', 0)}",
                bg=c_bg, fg="#4ade80" if is_run else ("#34d399" if done_card else "#f87171"),
                font=("Consolas", 7, "bold"), anchor="w", cursor="hand2"
            )
            slbl.pack(fill="x", padx=(21, 0), pady=(1, 0))
            self._proj_pulse_canvases.append({"cv": dcv, "pid": pid, "tag_lbl": None})

            def _sel_card(_e=None, _idx=idx):
                self._proj_sel = _idx
                try:
                    self._proj_list.selection_clear(0, "end")
                    self._proj_list.selection_set(_idx)
                except Exception:
                    pass
                self._render_proj_window_cards()
                self._project_detail()

            for w in (card, top_r, dcv, tlbl, slbl):
                w.bind("<Button-1>", _sel_card)

    def highlight_project(self, project_id: str | None = None, open_panel: bool = False):
        """Thread-safe visual pointer in the left PROJECTS section when the
        user discusses a project with Sonu."""
        def _do():
            self._nav_proj_pulse = True
            self._redraw_nav_item("Projects")
            self.refresh_sidebar_projects(highlight_id=project_id)
            if open_panel:
                self._nav_projects()
            if project_id and getattr(self, "_proj_items", None):
                for idx, it in enumerate(self._proj_items):
                    if it.get("id") == project_id:
                        self._proj_sel = idx
                        self._project_refresh()
                        self._project_detail()
                        break
            old_after = getattr(self, "_proj_pulse_after", None)
            if old_after:
                try:
                    self.root.after_cancel(old_after)
                except Exception:
                    pass

            def _relax():
                self._nav_proj_pulse = False
                self._redraw_nav_item("Projects")
            self._proj_pulse_after = self.root.after(9000, _relax)
        self._safe_ui(_do)

    def _project_refresh(self):
        mod = getattr(self, "_proj_mod", None)
        if mod is not None:
            try:
                self._proj_items = mod.load_projects()
            except Exception:
                pass
        try:
            self.refresh_sidebar_projects()
        except Exception:
            pass
        lst = getattr(self, "_proj_list", None)
        if lst is None:
            return
        lst.delete(0, "end")
        for it in self._proj_items:
            lst.insert("end",
                       f"{self._project_icon(it)}  {it.get('title') or '(untitled)'}")
        if self._proj_items:
            idx = min(max(0, self._proj_sel), len(self._proj_items) - 1)
            lst.selection_clear(0, "end")
            lst.selection_set(idx)
            self._proj_sel = idx
        else:
            self._proj_sel = 0
        self._render_proj_window_cards()

    def _project_clear_right(self):
        right = getattr(self, "_proj_right", None)
        if right is not None:
            for w in right.winfo_children():
                try:
                    w.destroy()
                except Exception:
                    pass

    def _project_empty_state(self):
        col = self.col
        self._project_clear_right()
        f = tk.Frame(self._proj_right, bg=col["panel"])
        f.pack(fill="both", expand=True, padx=24, pady=24)
        tk.Label(f, text="No projects yet.", bg=col["panel"],
                 fg=col["text"], font=("Segoe UI", 12, "bold")).pack(pady=(60, 6))
        tk.Label(f, text="Add a project: title, introduction, reference "
                         "files and a workspace folder. The five-agent "
                         "team (Planner → Coder → Reviewer → Fixer → "
                         "Reporter) builds it there.",
                 bg=col["panel"], fg=col["dim"], wraplength=520,
                 justify="left", font=("Segoe UI", 9)).pack()
        tk.Button(f, text="\uff0b ADD YOUR FIRST PROJECT",
                  command=self._project_form, bg=col["pri"], fg=col["bg"],
                  relief="flat", borderwidth=0, cursor="hand2",
                  activebackground=col["acc2"],
                  activeforeground=col["bg"],
                  font=("Segoe UI", 10, "bold")).pack(pady=18)

    def _project_detail(self):
        col = self.col
        mod = getattr(self, "_proj_mod", None)
        if mod is None:
            return
        if not self._proj_items:
            self._project_empty_state()
            return
        it = self._proj_items[min(self._proj_sel, len(self._proj_items) - 1)]
        self._project_clear_right()
        f = tk.Frame(self._proj_right, bg=col["panel"])
        f.pack(fill="both", expand=True, padx=18, pady=12)

        # ── 1. Top Pinned Header (Strict Per-Domain Engine + Active Specialist Agents ONLY!) ──
        # Legacy compatibility marker: 9-AGENT STUDIO: superseded in v1.9.2 by strict domain-isolated agent UI
        hdr_box = tk.Frame(f, bg=col["panel"])
        hdr_box.pack(side="top", fill="x")

        try:
            _runner_ref = mod.ProjectRunner
            dom_spec = mod.get_project_domain_ui_spec(it)
        except Exception:
            dom_spec = {
                "domain": "code",
                "team_name": "6-Agent Software Team",
                "engine_label": "",
                "pipeline_title": "6-AGENT SOFTWARE TEAM:  Planner \u2192 Coder \u2192 Builder \u2192 Reviewer \u2192 Fixer \u2192 Reporter",
                "pills": ["1\u00b7Planner", "2\u00b7Coder", "3\u00b7Builder", "4\u00b7Reviewer", "5\u00b7Fixer", "6\u00b7Reporter"],
                "run_btn": "\u25b6 RUN TEAM",
                "open_btn": "\U0001f680 LAUNCH APP",
                "uses_code_provider": True,
            }

        tk.Label(hdr_box, text=it["title"] or "(untitled)", bg=col["panel"],
                 fg=col["text"], wraplength=530, justify="left",
                 font=("Segoe UI", 13, "bold")).pack(anchor="w")

        if dom_spec.get("uses_code_provider", True):
            try:
                dcfg = mod.load_dual_provider_config()
                eff_prov, eff_key, _eff_base, eff_model = mod._effective_provider(it)
                or_ready = bool(dcfg.get("openrouter_enabled", True) and dcfg.get("openrouter_api_key"))
                fl_ready = bool(dcfg.get("freellmapi_enabled", True) and (dcfg.get("freellmapi_api_key") or dcfg.get("freellmapi_base_url")))
                if or_ready and fl_ready:
                    if dcfg.get("priority") == "freellmapi_first":
                        prov_lbl = f"FreeLLMAPI ({dcfg.get('freellmapi_model','auto')}) \u2192 OpenRouter Failover"
                    else:
                        prov_lbl = f"OpenRouter ({dcfg.get('openrouter_model','')[:26]}) \u2192 FreeLLMAPI Failover"
                else:
                    prov_lbl = mod.PROJECT_PROVIDERS.get(eff_prov, {}).get("label", eff_prov)
            except Exception:
                eff_prov = it.get("provider") or "openrouter"
                eff_key = it.get("api_key") or ""
                prov_lbl = mod.PROJECT_PROVIDERS.get(eff_prov, {}).get("label", eff_prov)
            try:
                import api_keys as _ak
                has_gem_pool = bool(_ak.get_all_keys())
            except Exception:
                has_gem_pool = False
            if not eff_key and eff_prov != "freellmapi" and has_gem_pool and "Failover" not in prov_lbl:
                prov_lbl = f"{prov_lbl} (+ FreeLLMAPI)"
            if dom_spec.get("domain") in ("image", "video"):
                prov_lbl = f"{prov_lbl} \u00b7 GPU Hardware"
        else:
            prov_lbl = dom_spec.get("engine_label") or dom_spec.get("team_name") or "Specialist Engine"

        tk.Label(hdr_box, text=f"ENGINE  {prov_lbl}   \u00b7   RUNS  {it.get('runs', 0)}",
                 bg=col["panel"], fg=col["acc2"], wraplength=540, justify="left",
                 font=("Consolas", 8)).pack(anchor="w", pady=(2, 2))
        tk.Label(
            hdr_box,
            text=dom_spec["pipeline_title"],
            bg=col["panel"], fg=col["pri"], wraplength=540, justify="left",
            font=("Consolas", 7, "bold"),
        ).pack(anchor="w", pady=(0, 6))
        tk.Frame(hdr_box, bg=col["mid"], height=1).pack(fill="x", pady=(0, 6))

        # ── 2. Bottom Pinned Controls & Live Build Log (packed BEFORE scroll area so NEVER clipped!) ──
        bot_box = tk.Frame(f, bg=col["panel"])
        bot_box.pack(side="bottom", fill="x", pady=(6, 0))

        tk.Frame(bot_box, bg=col["mid"], height=1).pack(fill="x", pady=(0, 8))
        btns = tk.Frame(bot_box, bg=col["panel"])
        btns.pack(fill="x", pady=(0, 8))

        log_wrap = tk.Frame(bot_box, bg=col["panel"])
        log_wrap.pack(fill="x")
        log_sb = tk.Scrollbar(log_wrap, orient="vertical", bg=col["panel"],
                              troughcolor=col["input"], relief="flat", borderwidth=0)
        log_sb.pack(side="right", fill="y")
        log = tk.Text(log_wrap, height=6, bg=col["input"], fg=col["text"],
                      relief="flat", borderwidth=0, highlightthickness=1,
                      highlightbackground=col["mid"], yscrollcommand=log_sb.set,
                      font=("Consolas", 9), state="disabled", wrap="word")
        log.pack(side="left", fill="both", expand=True)
        log_sb.configure(command=log.yview)
        self._proj_log = log

        # ── 3. Middle Smooth-Scrollable Viewport (handles arbitrarily long INTRODUCTION/specs!) ──
        mid_wrap = tk.Frame(f, bg=col["panel"])
        mid_wrap.pack(side="top", fill="both", expand=True)

        detail_sb = tk.Scrollbar(mid_wrap, orient="vertical", bg=col["panel"],
                                 troughcolor=col["bg"], activebackground=col["pri"],
                                 relief="flat", borderwidth=0, width=10)
        detail_sb.pack(side="right", fill="y", padx=(4, 0))

        detail_cv = tk.Canvas(mid_wrap, bg=col["panel"], highlightthickness=0,
                              borderwidth=0, yscrollcommand=detail_sb.set)
        detail_cv.pack(side="left", fill="both", expand=True)
        detail_sb.configure(command=detail_cv.yview)
        self._proj_detail_canvas = detail_cv

        inner = tk.Frame(detail_cv, bg=col["panel"])
        inner_win = detail_cv.create_window((0, 0), window=inner, anchor="nw")

        # ── Live Runtime Status Card (Animated Green Pulse when running / Emerald Ready / Red Stopped) ──
        pid = it.get("id", "")
        try:
            st_live = mod.get_project_status(it)
        except Exception:
            st_live = {
                "is_running": False,
                "is_completed": False,
                "active_agent": "STOPPED",
                "ui_badge": "STOPPED",
                "ui_status_line": "STOPPED",
                "when_ran": f"Created: {it.get('created', '—')}",
                "how_working": f"{dom_spec.get('team_name', 'Specialist Agent')} Ready",
                "where_located": str(it.get("workspace") or "—"),
            }
        is_run_now = bool(st_live.get("is_running"))
        paused_now = bool(st_live.get("is_paused"))
        resume_available = bool(st_live.get("resume_available"))
        done_now = bool(st_live.get("is_completed"))
        if is_run_now:
            rt_bg, rt_bd = "#10261b", "#22c55e"
            badge_txt = st_live.get("active_agent") or "RUNNING"
            badge_fg = "#4ade80"
            info_fg = "#bbf7d0"
            status_head = st_live.get("status_text") or "RUNNING (Green Pulse)"
        elif paused_now:
            rt_bg, rt_bd = "#29220f", "#f59e0b"
            badge_txt = st_live.get("ui_badge") or "Ⅱ PAUSED"
            badge_fg = "#fbbf24"
            info_fg = "#fef3c7"
            status_head = st_live.get("ui_status_line") or "PAUSED · CHECKPOINT SAVED"
        elif resume_available:
            rt_bg, rt_bd = "#2b1c12", "#f97316"
            badge_txt = st_live.get("ui_badge") or "↻ RESUME AVAILABLE"
            badge_fg = "#fb923c"
            info_fg = "#ffedd5"
            status_head = st_live.get("ui_status_line") or "INTERRUPTED · RESUME CHECKPOINT AVAILABLE"
        elif done_now:
            rt_bg, rt_bd = "#0f241f", "#10b981"
            badge_txt = st_live.get("ui_badge") or "\u2713 READY"
            badge_fg = "#34d399"
            info_fg = "#d1fae5"
            status_head = st_live.get("ui_status_line") or "COMPLETED \u00b7 DELIVERABLE READY"
        else:
            rt_bg, rt_bd = "#1c121b", "#ef4444"
            badge_txt = st_live.get("ui_badge") or "STOPPED"
            badge_fg = "#f87171"
            info_fg = col["text"]
            status_head = st_live.get("ui_status_line") or "STOPPED"

        rt_card = tk.Frame(
            inner, bg=rt_bg, highlightbackground=rt_bd, highlightthickness=1, padx=10, pady=8
        )
        rt_card.pack(fill="x", pady=(0, 10))
        rt_top = tk.Frame(rt_card, bg=rt_bg)
        rt_top.pack(fill="x")
        rt_dot_cv = tk.Canvas(rt_top, width=18, height=18, bg=rt_bg, highlightthickness=0, bd=0)
        rt_dot_cv.pack(side="left", padx=(0, 6))
        self._draw_project_status_dot(
            rt_dot_cv, is_run_now, getattr(self, "_proj_pulse_phase", 0), is_completed=done_now
        )
        rt_badge_lbl = tk.Label(
            rt_top,
            text=badge_txt,
            bg=rt_bg,
            fg=badge_fg,
            font=("Consolas", 9, "bold"),
            anchor="w",
        )
        rt_badge_lbl.pack(side="left")

        rt_info_lbl = tk.Label(
            rt_card,
            text=(
                f"STATUS: {status_head}\n"
                f"WHEN  : {st_live.get('when_ran', '—')}\n"
                f"HOW   : {st_live.get('how_working', '—')}\n"
                f"WHERE : {st_live.get('where_located', '—')}"
            ),
            bg=rt_bg,
            fg=info_fg,
            font=("Consolas", 8),
            justify="left",
            anchor="w",
            wraplength=490,
        )
        rt_info_lbl.pack(fill="x", pady=(4, 0))
        self._proj_pulse_canvases.append(
            {"cv": rt_dot_cv, "pid": pid, "tag_lbl": rt_badge_lbl, "rt_lbl": rt_info_lbl}
        )
        self._ensure_proj_pulse_timer()

        # ── Strict Domain-Isolated Specialist Agent Stepper (shows ONLY this project's active agents!) ──
        domain_pills = list(dom_spec.get("pills") or ["1\u00b7Planner", "2\u00b7Coder", "3\u00b7Builder"])
        stage_hdr = tk.Label(
            inner,
            text=f"ACTIVE SPECIALIST AGENTS ({len(domain_pills)}) \u2014 {dom_spec.get('team_name', '').upper()}",
            bg=col["panel"], fg=col["dim"], font=("Consolas", 7, "bold"), anchor="w",
        )
        stage_hdr.pack(anchor="w", pady=(0, 3))
        stage_bar = tk.Frame(inner, bg=col["panel"])
        stage_bar.pack(fill="x", pady=(0, 8))
        active_ag = str(st_live.get("active_agent") or "")
        cur_step_num = 0
        if is_run_now and "/" in active_ag:
            try:
                cur_step_num = int(active_ag.split("/")[0].strip())
            except Exception:
                cur_step_num = 1
        elif done_now:
            cur_step_num = len(domain_pills) + 1  # all domain agents completed

        self._proj_stage_pills = {}
        for idx_s, s_short in enumerate(domain_pills, 1):
            if cur_step_num > idx_s:
                s_bg, s_fg = "#133223", "#4ade80"
            elif cur_step_num == idx_s:
                s_bg, s_fg = col["pri"], col["bg"]
            else:
                s_bg, s_fg = col["input"], col["dim"]
            pill = tk.Label(
                stage_bar, text=s_short, bg=s_bg, fg=s_fg,
                font=("Consolas", 8, "bold"), padx=8, pady=4,
            )
            pill.pack(side="left", padx=(0, 5), pady=1)
            self._proj_stage_pills[idx_s] = pill
        self._proj_active_detail_id = pid

        # Show Deliverable Kind + Linked Parent Project if set
        p_kind_disp = str(it.get("project_kind") or "auto")
        linked_pid = str(it.get("linked_project_id") or "")
        if (p_kind_disp and p_kind_disp != "auto") or linked_pid:
            parent_title = ""
            if linked_pid:
                for p_cand in (self._proj_items or []):
                    if p_cand.get("id") == linked_pid:
                        parent_title = p_cand.get("title", "")
                        break
            meta_txt = f"TYPE: {p_kind_disp.upper().replace('_', ' ')}"
            if parent_title:
                meta_txt += f"   ·   MATCHED TO PROJECT: {parent_title}"
            tk.Label(
                inner, text=meta_txt, bg=col["panel"], fg="#c084fc",
                font=("Consolas", 8, "bold"), anchor="w",
            ).pack(anchor="w", pady=(0, 6))

        intro_lbl = tk.Label(inner, text="INTRODUCTION", bg=col["panel"], fg=col["dim"],
                             font=("Consolas", 8, "bold"))
        intro_lbl.pack(anchor="w")
        intro_val = tk.Label(inner, text=it["intro"] or "—", bg=col["panel"],
                             fg=col["text"], wraplength=510, justify="left",
                             font=("Segoe UI", 9))
        intro_val.pack(anchor="w", pady=(2, 10))

        tk.Label(inner, text="REFERENCE FILES", bg=col["panel"],
                 fg=col["dim"], font=("Consolas", 8, "bold")).pack(anchor="w")
        ref_val = tk.Label(inner, text=", ".join(self._proj_pathmod(x).name
                                                 for x in it["files"]) or "—",
                           bg=col["panel"], fg=col["text"], wraplength=510,
                           justify="left", font=("Segoe UI", 9))
        ref_val.pack(anchor="w", pady=(2, 10))

        tk.Label(inner, text="WORKSPACE", bg=col["panel"], fg=col["dim"],
                 font=("Consolas", 8, "bold")).pack(anchor="w")
        try:
            resolved_ws = str(mod.resolve_workspace_path(it.get("workspace") or "", it.get("title", "")))
        except Exception:
            resolved_ws = it.get("workspace") or "—"
        ws_val = tk.Label(inner, text=resolved_ws, bg=col["panel"],
                          fg=col["acc2"], wraplength=510, justify="left",
                          font=("Consolas", 9))
        ws_val.pack(anchor="w", pady=(2, 8))

        # v2.7.7 Project Charter: visible draft/status, registered attachments,
        # revision-pinned approval, edit, reject, and local blueprint access.
        charter_status = str(it.get("charter_status") or "not_started").lower()
        charter_box = tk.Frame(inner, bg="#121f2d", highlightthickness=1,
                               highlightbackground=col["mid"], padx=10, pady=8)
        charter_box.pack(fill="x", pady=(0, 10))
        tk.Label(charter_box, text="PROJECT CHARTER · USER APPROVAL GATE",
                 bg="#121f2d", fg=col["pri"], font=("Consolas", 8, "bold"),
                 anchor="w").pack(fill="x")
        charter_revision = int(it.get("charter_revision") or 0)
        charter_state_color = "#34d399" if charter_status == "approved" else "#fbbf24" if charter_status == "draft" else "#f87171" if charter_status in {"stale", "failed", "rejected"} else col["dim"]
        tk.Label(charter_box,
                 text=f"Status: {charter_status.upper()}  ·  Revision: {charter_revision or '—'}" + ("  ·  APPROVED REVISION MATCHES" if charter_status == "approved" and int(it.get("charter_approved_revision") or 0) == charter_revision else ""),
                 bg="#121f2d", fg=charter_state_color,
                 font=("Consolas", 8, "bold"), anchor="w").pack(fill="x", pady=(3, 4))
        if it.get("charter_error"):
            tk.Label(charter_box, text=str(it.get("charter_error"))[:420],
                     bg="#121f2d", fg="#fbbf24", wraplength=500,
                     justify="left", font=("Segoe UI", 8)).pack(anchor="w", pady=(0, 4))

        def _current_charter():
            try:
                charter_ws = mod.resolve_workspace_path(it.get("workspace") or "", it.get("title", ""))
                from core.studio.project_charter import load_project_charter
                return charter_ws, load_project_charter(charter_ws, str(it.get("charter_path") or ""))
            except Exception:
                return None, None

        charter_ws, charter_doc = _current_charter()
        if isinstance(charter_doc, dict):
            summary_lines = [
                f"Title: {charter_doc.get('refined_title') or charter_doc.get('original_title') or it.get('title', '')}",
                f"Goal: {charter_doc.get('project_goal') or 'Not specified'}",
                "Deliverables: " + "; ".join(str(x) for x in charter_doc.get("required_deliverables", [])[:6]),
                "Acceptance: " + "; ".join(str(x) for x in charter_doc.get("acceptance_criteria", [])[:5]),
                "Citations: " + (", ".join(
                    f"{x.get('filename', 'reference')} p.{x.get('page_number')}"
                    for x in charter_doc.get("source_citations", [])
                    if isinstance(x, dict) and x.get("page_number") is not None
                ) or "none recorded"),
            ]
            tk.Label(charter_box, text="\n".join(summary_lines), bg="#121f2d",
                     fg=col["text"], wraplength=500, justify="left",
                     font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 6))
        attachment_rows = it.get("project_attachments") or []
        if isinstance(attachment_rows, list) and attachment_rows:
            shown_rows = [x for x in attachment_rows if isinstance(x, dict)][-6:]
            tk.Label(charter_box,
                     text="Attachments: " + " · ".join(
                         f"{str(x.get('display_name') or x.get('kind') or 'file')} [{str(x.get('status') or 'unknown')}]"
                         for x in shown_rows
                     ), bg="#121f2d", fg=col["dim"], wraplength=500,
                     justify="left", font=("Segoe UI", 7)).pack(anchor="w", pady=(0, 6))

        charter_btns = tk.Frame(charter_box, bg="#121f2d")
        charter_btns.pack(anchor="w", fill="x")

        def _open_charter_pdf():
            ws_now, doc_now = _current_charter()
            if not ws_now or not isinstance(doc_now, dict):
                _plog("ℹ️ No current Charter PDF is available.")
                return
            raw_rel = str(doc_now.get("blueprint_pdf_path") or "")
            try:
                pdf_path = (ws_now / raw_rel).resolve()
                pdf_path.relative_to(ws_now.resolve())
                if not pdf_path.is_file():
                    raise FileNotFoundError(pdf_path)
                if hasattr(self._proj_os, "startfile"):
                    self._proj_os.startfile(str(pdf_path))
                else:
                    import webbrowser
                    webbrowser.open(pdf_path.as_uri())
                _plog(f"📄 Opened Charter Blueprint PDF v{charter_revision}: {pdf_path.name}")
            except Exception as exc:
                _plog(f"❌ Could not open Charter PDF: {type(exc).__name__}: {exc}")

        def _refresh_charter():
            it["charter_required"] = True
            it["schema_version"] = max(2, int(it.get("schema_version") or 1))
            try:
                result = mod.prepare_project_charter(it["id"], ui=self, wait=False)
                if result.get("clarification_required"):
                    _plog("❓ " + str(result.get("error") or "Clarification required."))
                elif result.get("charter_approval_required"):
                    _plog("🛑 Review the current Charter draft; product agents remain inactive.")
                else:
                    _plog("🧭 Charter draft preparation started; no product build was launched.")
            except Exception as exc:
                _plog(f"❌ Charter preparation failed: {type(exc).__name__}: {exc}")
            self._safe_ui(lambda: (self._project_refresh(), self._project_detail()))

        def _decide_charter(decision: str):
            from tkinter import messagebox
            verb = "approve" if decision == "approved" else "reject"
            if not messagebox.askyesno(
                "Confirm Project Charter decision",
                f"{verb.title()} exactly Charter revision {charter_revision} for '{it.get('title', 'Project')}'?\n\n"
                "Approval allows product agents to start only within this approved scope.",
                parent=self._proj_win,
            ):
                return
            try:
                mod.decide_project_charter(it["id"], charter_revision, decision, actor="user_ui")
                _plog(f"✅ Charter revision {charter_revision} {decision}." if decision == "approved" else f"⛔ Charter revision {charter_revision} rejected.")
                self._safe_ui(lambda: (self._project_refresh(), self._project_detail()))
            except Exception as exc:
                messagebox.showerror("Charter decision failed", str(exc), parent=self._proj_win)

        def _edit_charter():
            ws_now, doc_now = _current_charter()
            if not isinstance(doc_now, dict):
                _plog("❌ Current Charter draft could not be loaded.")
                return
            win = tk.Toplevel(self._proj_win)
            win.title(f"Edit Project Charter v{charter_revision}")
            win.configure(bg=col["panel"])
            win.geometry("720x760")
            win.transient(self._proj_win)
            win.grab_set()
            body = tk.Frame(win, bg=col["panel"])
            body.pack(fill="both", expand=True, padx=16, pady=12)
            tk.Label(body, text=f"EDIT DRAFT CHARTER · REVISION {charter_revision}",
                     bg=col["panel"], fg=col["pri"], font=("Consolas", 10, "bold")).pack(anchor="w")
            tk.Label(body, text="Saving creates a new draft revision; citations and original inputs remain unchanged.",
                     bg=col["panel"], fg=col["dim"], wraplength=670, justify="left",
                     font=("Segoe UI", 8)).pack(anchor="w", pady=(3, 8))
            editors = {}
            fields = (
                ("refined_title", "Refined title", "single"),
                ("refined_introduction", "Refined introduction", "multi"),
                ("project_goal", "Project goal", "multi"),
                ("target_audience", "Target audience", "single"),
                ("in_scope", "In scope (one item per line)", "list"),
                ("out_of_scope", "Out of scope (one item per line)", "list"),
                ("required_deliverables", "Required deliverables (one item per line)", "list"),
                ("acceptance_criteria", "Acceptance criteria (one item per line)", "list"),
                ("performance_baseline", "Optional optimizer baseline (metric, baseline value/unit, reproducible method, evidence path)", "multi"),
                ("open_questions", "Open questions (one item per line)", "list"),
            )
            for key, label_text, kind in fields:
                tk.Label(body, text=label_text, bg=col["panel"], fg=col["dim"],
                         font=("Consolas", 8, "bold")).pack(anchor="w", pady=(4, 1))
                if kind == "single":
                    widget = tk.Entry(body, bg=col["input"], fg=col["text"], relief="flat",
                                      insertbackground=col["text"], font=("Segoe UI", 9))
                    widget.insert(0, str(doc_now.get(key) or ""))
                    widget.pack(fill="x", ipady=4)
                else:
                    widget = tk.Text(body, height=3 if kind == "multi" else 2,
                                     bg=col["input"], fg=col["text"], relief="flat",
                                     insertbackground=col["text"], wrap="word", font=("Segoe UI", 8))
                    value = doc_now.get(key) or []
                    widget.insert("1.0", "\n".join(str(x) for x in value) if isinstance(value, list) else str(value))
                    widget.pack(fill="x")
                editors[key] = (widget, kind)

            def _save_charter_edits():
                updates = {}
                for key, (widget, kind) in editors.items():
                    if kind == "single":
                        updates[key] = widget.get()
                    elif kind == "multi":
                        updates[key] = widget.get("1.0", "end-1c")
                    else:
                        updates[key] = widget.get("1.0", "end-1c").splitlines()
                try:
                    mod.edit_project_charter(it["id"], charter_revision, updates)
                    win.destroy()
                    _plog(f"✎ Charter edits saved as a new draft revision after v{charter_revision}.")
                    self._safe_ui(lambda: (self._project_refresh(), self._project_detail()))
                except Exception as exc:
                    from tkinter import messagebox
                    messagebox.showerror("Could not save Charter draft", str(exc), parent=win)

            tk.Button(body, text="SAVE AS NEW DRAFT REVISION", command=_save_charter_edits,
                      bg=col["pri"], fg=col["bg"], relief="flat", padx=10, pady=6,
                      font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(10, 0))

        def _charter_button(label, command, bg=None, fg=None):
            tk.Button(charter_btns, text=label, command=command,
                      bg=bg or col["input"], fg=fg or col["text"], relief="flat",
                      borderwidth=0, cursor="hand2", padx=7, pady=4,
                      activebackground=col["pri"], activeforeground=col["bg"],
                      font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 5), pady=2)

        if isinstance(charter_doc, dict):
            _charter_button("OPEN BLUEPRINT PDF", _open_charter_pdf)
        if charter_status == "draft" and charter_doc:
            _charter_button("EDIT DRAFT", _edit_charter)
            _charter_button("APPROVE THIS REVISION", lambda: _decide_charter("approved"), "#14532d", "#86efac")
            _charter_button("REJECT", lambda: _decide_charter("rejected"), "#3b1620", "#fca5a5")
        elif charter_status in {"not_started", "stale", "rejected", "failed"} or not charter_doc:
            _charter_button("PREPARE / REFRESH CHARTER DRAFT", _refresh_charter, col["pri"], col["bg"])
        elif charter_status == "approved":
            tk.Label(charter_btns, text="Production agents may start only for this approved revision.",
                     bg="#121f2d", fg="#86efac", font=("Segoe UI", 8)).pack(side="left", padx=(4, 0))

        # Goal profiles are planned config; ledger status is runtime state. Keep
        # those concepts visibly distinct and project-scoped across reopen.
        roster_rows = it.get("agent_goal_roster") or (charter_doc.get("agent_goal_roster") if isinstance(charter_doc, dict) else []) or []
        ledger_data = None
        if it.get("charter_status") == "approved" and it.get("workspace"):
            try:
                from core.studio.project_agent_store import load_project_ledger
                ledger_data = load_project_ledger(it["id"], mod.resolve_workspace_path(it.get("workspace") or "", it.get("title", "")))
            except Exception:
                ledger_data = None
        if isinstance(roster_rows, list) and roster_rows:
            roster_box = tk.Frame(inner, bg="#121f2d", highlightthickness=1,
                                  highlightbackground=col["mid"], padx=10, pady=8)
            roster_box.pack(fill="x", pady=(0, 10))
            tk.Label(roster_box, text="PROJECT AGENT GOALS · PLANNED ≠ RUNNING",
                     bg="#121f2d", fg="#c084fc", font=("Consolas", 8, "bold"),
                     anchor="w").pack(fill="x")
            ledger_agents = ledger_data.get("agents", {}) if isinstance(ledger_data, dict) else {}
            for profile in roster_rows[:16]:
                if not isinstance(profile, dict):
                    continue
                aid = str(profile.get("agent_id") or "")
                runtime = ledger_agents.get(aid, {}) if isinstance(ledger_agents, dict) else {}
                runtime_status = str(runtime.get("status") or "planned / not activated")
                goal_version = runtime.get("goal_version") or profile.get("goal_version") or 1
                card = tk.Frame(roster_box, bg=col["panel"], padx=7, pady=5)
                card.pack(fill="x", pady=(5, 0))
                tk.Label(card,
                         text=f"{str(profile.get('display_name') or aid)} · {runtime_status.upper()} · GOAL v{goal_version}",
                         bg=col["panel"], fg=("#34d399" if runtime_status == "done" else col["acc2"]),
                         font=("Consolas", 7, "bold"), anchor="w").pack(fill="x")
                mission = str(runtime.get("long_goal") or profile.get("mission") or "")
                tk.Label(card, text=mission[:600], bg=col["panel"], fg=col["text"],
                         wraplength=490, justify="left", font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 0))
                owned = runtime.get("write_scopes") or profile.get("write_scopes") or []
                tk.Label(card,
                         text="Owned write scope: " + (", ".join(str(x) for x in owned) if owned else "read-only / evidence-only"),
                         bg=col["panel"], fg=col["dim"], wraplength=490,
                         justify="left", font=("Segoe UI", 7)).pack(anchor="w", pady=(2, 0))
                if ledger_data and charter_status == "approved" and aid:
                    def _edit_goal(agent_id=aid, current_goal=mission, current_version=int(goal_version)):
                        from tkinter import messagebox, simpledialog
                        new_goal = simpledialog.askstring(
                            "Edit project agent goal",
                            f"New long-term goal for {agent_id} (current v{current_version}):",
                            initialvalue=current_goal,
                            parent=self._proj_win,
                        )
                        if not new_goal or new_goal.strip() == current_goal.strip():
                            return
                        if not messagebox.askyesno(
                            "Approve goal change",
                            "This creates a new goal version for this project only. Continue?",
                            parent=self._proj_win,
                        ):
                            return
                        try:
                            from core.studio.project_agent_store import load_project_ledger, request_goal_change
                            project_ws = mod.resolve_workspace_path(it.get("workspace") or "", it.get("title", ""))
                            request_goal_change(it["id"], project_ws, agent_id, new_goal, approved_by_user=True)
                            latest = load_project_ledger(it["id"], project_ws)
                            it["agent_goal_roster"] = [
                                {key: value for key, value in row.items() if key in {"agent_id", "display_name", "domain", "mission", "long_goal", "goal_version", "profile_version", "read_scopes", "write_scopes", "allowed_tools", "prohibited_actions", "owned_artifact_types", "handoff_contract", "memory_scope", "approval_rules"}}
                                for row in latest.get("agents", {}).values()
                                if isinstance(row, dict) and row.get("planned", True)
                            ]
                            mod.upsert_project(it)
                            _plog(f"✅ {agent_id} goal updated to v{current_version + 1}; project ledger event saved.")
                            self._safe_ui(lambda: (self._project_refresh(), self._project_detail()))
                        except Exception as exc:
                            messagebox.showerror("Goal change failed", str(exc), parent=self._proj_win)
                    tk.Button(card, text="EDIT GOAL VERSION", command=_edit_goal,
                              bg=col["input"], fg=col["pri"], relief="flat",
                              font=("Segoe UI", 7, "bold"), padx=6, pady=3).pack(anchor="w", pady=(4, 0))

        def _sync_scroll_region(_ev=None):
            try:
                if detail_cv.winfo_exists():
                    detail_cv.configure(scrollregion=detail_cv.bbox("all"))
            except Exception:
                pass

        def _sync_canvas_width(ev):
            try:
                w = max(260, int(ev.width) - 8)
                detail_cv.itemconfigure(inner_win, width=w)
                intro_val.configure(wraplength=w - 12)
                ref_val.configure(wraplength=w - 12)
                ws_val.configure(wraplength=w - 12)
                detail_cv.configure(scrollregion=detail_cv.bbox("all"))
            except Exception:
                pass

        inner.bind("<Configure>", _sync_scroll_region)
        detail_cv.bind("<Configure>", _sync_canvas_width)

        def _on_wheel(ev):
            try:
                if not detail_cv.winfo_exists():
                    return
                if getattr(ev, "num", None) == 4:
                    detail_cv.yview_scroll(-3, "units")
                elif getattr(ev, "num", None) == 5:
                    detail_cv.yview_scroll(3, "units")
                elif getattr(ev, "delta", 0):
                    step = -int(ev.delta / 120) if abs(ev.delta) >= 120 else (-1 if ev.delta > 0 else 1)
                    detail_cv.yview_scroll(step * 3, "units")
            except Exception:
                pass

        for wdg in (detail_cv, inner, intro_lbl, intro_val, ref_val, ws_val):
            wdg.bind("<MouseWheel>", _on_wheel)
            wdg.bind("<Button-4>", _on_wheel)
            wdg.bind("<Button-5>", _on_wheel)

        # Seed existing per-project log buffer (including Voice-triggered builds from projects.py!)
        existing_lines = list(self._proj_logs_by_id.get(pid, []))
        try:
            if hasattr(mod, "get_project_build_logs"):
                mod_lines = mod.get_project_build_logs(pid, tail=120)
                if mod_lines:
                    existing_lines = mod_lines
        except Exception:
            pass
        if existing_lines:
            try:
                log.configure(state="normal")
                log.insert("end", "\n".join(existing_lines[-120:]) + "\n")
                log.see("end")
                log.configure(state="disabled")
            except Exception:
                pass

        def _plog(msg):
            buf = self._proj_logs_by_id.setdefault(pid, [])
            buf.append(str(msg))
            if len(buf) > 250:
                del buf[:-200]
            try:
                def _do():
                    if not log.winfo_exists():
                        return
                    log.configure(state="normal")
                    log.insert("end", msg + "\n")
                    log.see("end")
                    log.configure(state="disabled")
                self._safe_ui(_do)
            except Exception:
                pass

        def _run():
            if not it.get("workspace"):
                it["workspace"] = str(mod.resolve_workspace_path("", it.get("title", "")))
            it["charter_required"] = True
            it["schema_version"] = max(2, int(it.get("schema_version") or 1))
            mod.upsert_project(it)
            try:
                rp, rk, _rb, rm = mod._effective_provider(it)
            except Exception:
                rp, rk, rm = "openrouter", "", "openrouter/free"
            try:
                import api_keys as _ak2
                gem_ready = bool(_ak2.get_all_keys())
            except Exception:
                gem_ready = False
            if (
                it.get("charter_status") == "approved"
                and dom_spec.get("domain") in ("code", "android_apk")
                and rp != "freellmapi" and not rk and not gem_ready
            ):
                _plog("❌ No API key saved — open Settings → 5 · Project AI provider "
                      "(or add a free Gemini API key) first.")
                return
            build_result = mod.start_project_build(
                dict(it),
                ui=self,
                done_cb=lambda _res: self._safe_ui(lambda: (self._project_refresh(), self._project_detail())),
                wait=False,
            )
            if build_result.get("clarification_required"):
                _plog("❓ Charter/domain clarification required: " + str(build_result.get("error") or build_result.get("clarification") or "confirm the primary deliverable type."))
                return
            if build_result.get("charter_approval_required"):
                _plog(
                    f"🛑 Build blocked: review Charter draft v{build_result.get('charter_revision')} "
                    "and explicitly approve that exact revision."
                )
                self._safe_ui(lambda: (self._project_refresh(), self._project_detail()))
                return
            if build_result.get("started"):
                _plog("🧭 Chief Researcher is preparing a Charter draft only; product agents will remain inactive until approval.")
                return
            _plog(f"▶ {dom_spec['team_name']} started — approved Charter gate passed")

        def _open_deliverable():
            ok_l, msg_l = mod.launch_project_app(dict(it), ui=self)
            _plog(f"✨ {msg_l}" if ok_l else f"ℹ️ {msg_l}")
            self._safe_ui(lambda: (self._project_refresh(), self._project_detail()))

        def _pause_proj():
            ok_p, msg_p = mod.pause_project(dict(it), ui=self)
            _plog(f"⏸ {msg_p}" if ok_p else f"ℹ️ {msg_p}")
            self._safe_ui(lambda: (self._project_refresh(), self._project_detail()))

        def _resume_proj():
            ok_r, msg_r = mod.resume_project(dict(it), ui=self, wait=False)
            _plog(f"↻ {msg_r}" if ok_r else f"ℹ️ {msg_r}")
            self._safe_ui(lambda: (self._project_refresh(), self._project_detail()))

        def _stop_proj():
            ok_s, msg_s = mod.stop_project(dict(it), ui=self)
            _plog(f"⏹ {msg_s}" if ok_s else f"ℹ️ {msg_s}")
            self._safe_ui(lambda: (self._project_refresh(), self._project_detail()))

        def _open_ws():
            try:
                ws_path = mod.resolve_workspace_path(it.get("workspace") or "", it.get("title", ""))
                ws_path.mkdir(parents=True, exist_ok=True)
                self._proj_os.startfile(str(ws_path))
            except Exception as e:
                _plog(f"❌ Could not open workspace: {e}")

        def _edit():
            self._project_form(it)

        def _del():
            try:
                mod.stop_project(dict(it), ui=self)
            except Exception:
                pass
            self._proj_items = mod.delete_project(it["id"])
            self._proj_sel = 0
            self._project_refresh()
            self._project_detail()

        tk.Button(btns, text=dom_spec["run_btn"], command=_run, bg=col["pri"],
                  fg=col["bg"], relief="flat", borderwidth=0,
                  cursor="hand2", activebackground=col["acc2"],
                  activeforeground=col["bg"], padx=9, pady=4,
                  font=("Segoe UI", 8, "bold")).pack(side="left")
        if is_run_now:
            pause_requested = bool(st_live.get("pause_requested"))
            tk.Button(btns,
                      text="Ⅱ PAUSING…" if pause_requested else "Ⅱ PAUSE",
                      command=_pause_proj,
                      state=("disabled" if pause_requested else "normal"),
                      bg="#43350e", fg="#fbbf24", relief="flat", borderwidth=0,
                      cursor="hand2", padx=8, pady=4,
                      font=("Segoe UI", 8, "bold")).pack(side="left", padx=(5, 0))
        elif resume_available:
            tk.Button(btns, text="↻ RESUME CHECKPOINT", command=_resume_proj,
                      bg="#123528", fg="#6ee7b7", relief="flat", borderwidth=0,
                      cursor="hand2", padx=8, pady=4,
                      font=("Segoe UI", 8, "bold")).pack(side="left", padx=(5, 0))
        if done_now or dom_spec.get("domain") != "code":
            tk.Button(btns, text=dom_spec["open_btn"], command=_open_deliverable,
                      bg="#123528", fg="#6ee7b7", relief="flat", borderwidth=0,
                      cursor="hand2", activebackground="#166534",
                      activeforeground="#ffffff", padx=8, pady=4,
                      font=("Segoe UI", 8, "bold")).pack(side="left", padx=(5, 0))
        tk.Button(btns, text="■ STOP", command=_stop_proj, bg="#3b1620",
                  fg="#f87171", relief="flat", borderwidth=0,
                  cursor="hand2", activebackground="#7f1d1d",
                  activeforeground="#ffffff", padx=7, pady=4,
                  font=("Segoe UI", 8, "bold")).pack(side="left", padx=(5, 0))
        tk.Button(btns, text="OPEN WORKSPACE", command=_open_ws,
                  bg=col["input"], fg=col["text"], relief="flat",
                  borderwidth=0, cursor="hand2", padx=8, pady=4,
                  activebackground=col["pri"],
                  activeforeground=col["bg"],
                  font=("Segoe UI", 8)).pack(side="left", padx=(6, 0))
        tk.Button(btns, text="EDIT", command=_edit, bg=col["input"],
                  fg=col["text"], relief="flat", borderwidth=0,
                  cursor="hand2", padx=8, pady=4,
                  activebackground=col["pri"],
                  activeforeground=col["bg"],
                  font=("Segoe UI", 8)).pack(side="left", padx=(6, 0))
        tk.Button(btns, text="DELETE", command=_del, bg="#3a1425",
                  fg=col["mutcol"], relief="flat", borderwidth=0,
                  cursor="hand2", padx=8, pady=4,
                  activebackground="#5a1c33",
                  font=("Segoe UI", 8)).pack(side="left", padx=(6, 0))

    def push_project_build_log(self, pid: str, msg: str):
        """Stream live 6-Agent build logs into the active Projects modal (including Voice builds!)."""
        buf = self._proj_logs_by_id.setdefault(str(pid), [])
        buf.append(str(msg))
        if len(buf) > 250:
            del buf[:-200]
        if getattr(self, "_proj_active_detail_id", None) == str(pid):
            def _append():
                lg = getattr(self, "_proj_log", None)
                if lg is not None and lg.winfo_exists():
                    lg.configure(state="normal")
                    lg.insert("end", f"[{time.strftime('%H:%M:%S')}] {msg}\n")
                    lg.see("end")
                    lg.configure(state="disabled")
            self._safe_ui(_append)

    def push_project_stage(self, pid: str, stage_badge: str, detail: str = ""):
        """Highlight the active 1..6 agent pill live inside Projects detail view."""
        if getattr(self, "_proj_active_detail_id", None) != str(pid):
            return
        step_n = 1
        if "/" in str(stage_badge):
            try:
                step_n = int(str(stage_badge).split("/")[0].strip())
            except Exception:
                step_n = 1

        def _upd():
            pills = getattr(self, "_proj_stage_pills", None) or {}
            for idx_s, pill in pills.items():
                if not pill.winfo_exists():
                    continue
                if step_n > idx_s:
                    pill.configure(bg="#133223", fg="#4ade80")
                elif step_n == idx_s:
                    pill.configure(bg=self.col["pri"], fg=self.col["bg"])
                else:
                    pill.configure(bg=self.col["input"], fg=self.col["dim"])
        self._safe_ui(_upd)

    def _project_form(self, rec=None):
        """Add / edit a project — fields + provider config (900×600)."""
        col = self.col
        mod = getattr(self, "_proj_mod", None)
        if mod is None or not getattr(self, "_proj_win", None):
            return
        if not getattr(self._proj_win, "winfo_exists", lambda: False)():
            return
        rec = dict(rec or {})
        self._project_clear_right()
        f = tk.Frame(self._proj_right, bg=col["panel"])
        f.pack(fill="both", expand=True, padx=20, pady=14)

        tk.Label(f, text="START WITH A CLEAR BRIEF." if not rec
                 else "EDIT PROJECT.", bg=col["panel"], fg=col["pri"],
                 font=("Segoe UI", 12, "bold")).pack(anchor="w")
        tk.Label(f, text="Reference copies stay on this PC. The AI provider "
                         "for builds is configured in Settings \u2192 Project "
                         "AI provider (project work only).",
                 bg=col["panel"], fg=col["dim"], wraplength=520,
                 justify="left", font=("Segoe UI", 8)).pack(anchor="w",
                                                            pady=(2, 8))

        def _ph(entry, text_):
            """Placeholder hint (grey) — vanishes on first keystroke.
            v1.5.0 fix: never fired for entries that already hold the
            record's real value (edit-project used to corrupt the title
            and workspace with the hint text)."""
            if entry.get():
                entry._ph_text = text_      # real value present — skip
                return
            entry.insert(0, text_)
            entry.configure(fg=col["dim"])
            def _clr(_e):
                if entry.get() == text_:
                    entry.delete(0, "end")
                    entry.configure(fg=col["text"])
            def _refill(_e):
                if not entry.get():
                    entry.insert(0, text_)
                    entry.configure(fg=col["dim"])
            entry.bind("<FocusIn>", _clr)
            entry.bind("<FocusOut>", _refill)
            entry._ph_text = text_
        def _ph_title(entry, text_):
            _ph(entry, text_)
        def _ph_ws(entry, text_):
            _ph(entry, text_)
        grid = tk.Frame(f, bg=col["panel"])
        grid.pack(fill="x")

        def _lab(r, text_):
            tk.Label(grid, text=text_, bg=col["panel"], fg=col["dim"],
                     font=("Consolas", 8, "bold")).grid(
                row=r, column=0, sticky="w", pady=(7, 1))

        _lab(0, "1. PROJECT TITLE  *")
        e_title = tk.Entry(grid, bg=col["input"], fg=col["text"],
                           relief="flat", highlightthickness=1,
                           highlightbackground=col["mid"],
                           insertbackground=col["text"],
                           font=("Segoe UI", 10))
        e_title.insert(0, rec.get("title", ""))
        _ph_title(e_title, "e.g. Sonu Portfolio Website")
        e_title.grid(row=1, column=0, sticky="ew", ipady=5)

        _lab(2, "2. PROJECT INTRODUCTION  (goals · requirements · reference URLs)")
        intro_row = tk.Frame(grid, bg=col["panel"])
        intro_row.grid(row=3, column=0, sticky="ew")
        intro_sb = tk.Scrollbar(intro_row, orient="vertical", bg=col["panel"],
                                troughcolor=col["input"], relief="flat", borderwidth=0)
        intro_sb.pack(side="right", fill="y")
        t_intro = tk.Text(intro_row, height=5, bg=col["input"], fg=col["text"],
                          relief="flat", highlightthickness=1,
                          highlightbackground=col["mid"], yscrollcommand=intro_sb.set,
                          insertbackground=col["text"],
                          font=("Segoe UI", 9), wrap="word")
        t_intro.insert("1.0", rec.get("intro", ""))
        t_intro.pack(side="left", fill="both", expand=True)
        intro_sb.configure(command=t_intro.yview)

        _lab(4, "3. PROJECT REFERENCE FILES  (optional — PDF · image · "
                "text)")
        fl_row = tk.Frame(grid, bg=col["panel"])
        fl_row.grid(row=5, column=0, sticky="ew")
        lst_f = tk.Listbox(fl_row, height=3, bg=col["input"],
                           fg=col["text"], relief="flat", borderwidth=0,
                           highlightthickness=1,
                           highlightbackground=col["mid"],
                           font=("Segoe UI", 9), exportselection=False)
        lst_f.pack(side="left", fill="both", expand=True)
        for x in rec.get("files", []):
            lst_f.insert("end", x)
        fb = tk.Frame(fl_row, bg=col["panel"])
        fb.pack(side="left", padx=(8, 0))
        from tkinter import filedialog as _fd
        def _addfiles():
            paths = _fd.askopenfilenames(parent=self._proj_win)
            for p in paths:
                lst_f.insert("end", p)
        tk.Button(fb, text="Add files…", command=_addfiles, bg=col["input"],
                  fg=col["text"], relief="flat", borderwidth=0,
                  cursor="hand2", font=("Segoe UI", 9),
                  activebackground=col["pri"],
                  activeforeground=col["bg"]).pack(fill="x")
        def _rmfile():
            for i in reversed(lst_f.curselection()):
                lst_f.delete(i)
        tk.Button(fb, text="Remove", command=_rmfile, bg=col["input"],
                  fg=col["text"], relief="flat", borderwidth=0,
                  cursor="hand2", font=("Segoe UI", 9),
                  activebackground=col["pri"],
                  activeforeground=col["bg"]).pack(fill="x", pady=(6, 0))

        _lab(6, "4. PROJECT WORKSPACE  *  (choose an existing folder)")
        ws_row = tk.Frame(grid, bg=col["panel"])
        ws_row.grid(row=7, column=0, sticky="ew")
        e_ws = tk.Entry(ws_row, bg=col["input"], fg=col["text"],
                        relief="flat", highlightthickness=1,
                        highlightbackground=col["mid"],
                        insertbackground=col["text"], font=("Segoe UI", 10))
        e_ws.insert(0, rec.get("workspace", ""))
        _ph_ws(e_ws, "D:\\Sonu Projects\\Portfolio")
        e_ws.pack(side="left", fill="x", expand=True, ipady=5)
        def _browse():
            d = _fd.askdirectory(parent=self._proj_win)
            if d:
                e_ws.delete(0, "end")
                e_ws.insert(0, d.replace("/", "\\"))
        tk.Button(ws_row, text="Browse…", command=_browse,
                  bg=col["input"], fg=col["text"], relief="flat",
                  borderwidth=0, cursor="hand2", font=("Segoe UI", 9),
                  activebackground=col["pri"],
                  activeforeground=col["bg"]).pack(side="left",
                                                   padx=(8, 0))

        _lab(8, "5. DEDICATED PROJECT TYPE  (Strict Separation: HTML · PHP · PHP CMS · Desktop · APK · Media)")
        kind_wrap = tk.Frame(grid, bg=col["panel"])
        kind_wrap.grid(row=9, column=0, sticky="ew", pady=(2, 0))
        kind_row1 = tk.Frame(kind_wrap, bg=col["panel"])
        kind_row1.pack(fill="x")
        kind_row2 = tk.Frame(kind_wrap, bg=col["panel"])
        kind_row2.pack(fill="x", pady=(2, 0))
        kind_row3 = tk.Frame(kind_wrap, bg=col["panel"])
        kind_row3.pack(fill="x", pady=(2, 0))
        p_kind_var = tk.StringVar(value=str(rec.get("project_kind") or "auto"))
        for k_val, k_lbl in (
            ("auto", "Auto"),
            ("html_web", "HTML Website"),
            ("modern_js_web", "React/Node"),
            ("php_web", "PHP Site"),
            ("php_cms", "PHP CMS"),
            ("laravel_web", "Laravel"),
        ):
            tk.Radiobutton(
                kind_row1, text=k_lbl, variable=p_kind_var, value=k_val,
                bg=col["panel"], fg=col["text"], selectcolor=col["input"],
                activebackground=col["panel"], activeforeground=col["pri"],
                font=("Segoe UI", 8),
            ).pack(side="left", padx=(0, 6))
        for k_val, k_lbl in (
            ("android_apk", "Android APK"),
            ("mobile_cross", "Flutter/RN"),
            ("desktop_app", "Desktop App"),
            ("enterprise_app", "Enterprise"),
            ("ai_data_science", "AI & Data"),
            ("systems_prog", "C++/Rust/Go"),
        ):
            tk.Radiobutton(
                kind_row2, text=k_lbl, variable=p_kind_var, value=k_val,
                bg=col["panel"], fg=col["text"], selectcolor=col["input"],
                activebackground=col["panel"], activeforeground=col["pri"],
                font=("Segoe UI", 8),
            ).pack(side="left", padx=(0, 6))
        for k_val, k_lbl in (
            ("game_dev", "2D/3D Game"),
            ("image_studio", "AI Image"),
            ("video_studio", "AI Video"),
            ("office_docs", "Office/Docs"),
            ("social_draft", "Social Draft"),
        ):
            tk.Radiobutton(
                kind_row3, text=k_lbl, variable=p_kind_var, value=k_val,
                bg=col["panel"], fg=col["text"], selectcolor=col["input"],
                activebackground=col["panel"], activeforeground=col["pri"],
                font=("Segoe UI", 8),
            ).pack(side="left", padx=(0, 6))

        btns = tk.Frame(f, bg=col["panel"])
        btns.pack(anchor="w", pady=(10, 0))
        def _save_core(run_immediately: bool = False):
            def _val(entry):
                v = entry.get().strip()
                return "" if v == getattr(entry, "_ph_text", None) else v
            title = _val(e_title)
            ws = _val(e_ws)
            intro_txt = t_intro.get("1.0", "end").strip()
            if not title and intro_txt:
                title = mod._derive_project_title(intro_txt)
            if not title:
                self.write_log("SYS: Project needs a title or brief.")
                return
            ws = str(mod.resolve_workspace_path(ws, title))
            new = {
                "id": rec.get("id") or "",
                "title": title,
                "intro": intro_txt,
                "files": [lst_f.get(i) for i in range(lst_f.size())],
                "workspace": ws,
                "created": rec.get("created", ""),
                "runs": rec.get("runs", 0),
                "last_run_at": rec.get("last_run_at", ""),
                "last_status": rec.get("last_status", "stopped"),
                "last_mode": rec.get("last_mode", ""),
                "entry_point": rec.get("entry_point", ""),
                "app_type": rec.get("app_type", ""),
                "project_kind": p_kind_var.get(),
                "linked_project_id": rec.get("linked_project_id", ""),
                "charter_required": True,
                "schema_version": 2,
            }
            self._proj_items = mod.upsert_project(new)
            titles = [x["id"] for x in self._proj_items]
            if rec.get("id") and rec["id"] in titles:
                self._proj_sel = titles.index(rec["id"])
            else:
                self._proj_sel = len(self._proj_items) - 1
            created_rec = self._proj_items[self._proj_sel]
            self._project_refresh()
            self._project_detail()
            if run_immediately and created_rec:
                mod.start_project_build(
                    dict(created_rec),
                    ui=self,
                    done_cb=lambda _r: self._safe_ui(lambda: (self._project_refresh(), self._project_detail())),
                    wait=False,
                )

        tk.Button(btns, text="✦ SAVE & BUILD (6 AGENTS)",
                  command=lambda: _save_core(True), bg=col["pri"],
                  fg=col["bg"], relief="flat", borderwidth=0,
                  cursor="hand2", activebackground=col["acc2"],
                  activeforeground=col["bg"], padx=10, pady=4,
                  font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Button(btns, text="SAVE PROJECT", command=lambda: _save_core(False),
                  bg=col["input"], fg=col["text"], relief="flat", borderwidth=0,
                  cursor="hand2", activebackground=col["pri"],
                  activeforeground=col["bg"], padx=10, pady=4,
                  font=("Segoe UI", 9, "bold")).pack(side="left", padx=(8, 0))
        tk.Button(btns, text="CANCEL",
                  command=self._project_detail, bg=col["input"],
                  fg=col["text"], relief="flat", borderwidth=0,
                  cursor="hand2", padx=10, pady=4, font=("Segoe UI", 9),
                  activebackground=col["pri"],
                  activeforeground=col["bg"]).pack(side="left", padx=(8, 0))

    def _project_prov_ui(self, key, keyrow, base_e, model_e):
        """Show/hide key row for the local FreeLLMAPI proxy vs OpenRouter."""
        try:
            meta = self._proj_mod.PROJECT_PROVIDERS.get(key, {})
            for w in keyrow.winfo_children():
                pass  # keep fields — only the base URL hint changes
            if meta.get("base_url", "").startswith("http://127.0.0.1"):
                base_e.configure(fg="#7fd6a8")
            else:
                base_e.configure(fg=self.col["text"])
        except Exception:
            pass

    def _deck_title(self, parent, text, color):
        tk.Label(parent, text=text, anchor="w", bg=self.col["panel"], fg=color,
                 font=("Consolas", 10, "bold")).pack(fill="x", padx=12, pady=(12, 8))

    def _deck_label(self, parent, text, compact=False):
        tk.Label(parent, text=text, anchor="w", bg=self.col["panel"], fg=self.col["dim"],
                 font=("Consolas", 8 if compact else 8, "bold")).pack(fill="x", padx=12,
                 pady=(5 if compact else 10, 3))

    def _deck_button(self, parent, text, command, mode=None):
        btn = tk.Button(parent, text="▸  " + text, anchor="w", command=lambda: self._deck_command(command, mode),
                        bg=self.col["input"], fg=self.col["text"], activebackground=self.col["pri"],
                        activeforeground=self.col["bg"], relief="flat", borderwidth=0,
                        highlightthickness=1, highlightbackground=self.col["dim"],
                        font=("Consolas", 8, "bold"), cursor="hand2")
        btn.pack(fill="x", padx=10, pady=3, ipady=5)
        self._deck_buttons.append(btn)
        return btn

    def _deck_command(self, command, mode=None):
        # ── Character switcher chips ────────────────────────────────────────
        if isinstance(command, str) and command.startswith("__char_") and command.endswith("__"):
            cid = command[len("__char_"):-2]
            self.write_log(f"SYS: Switching character → {cid}…")
            if self.on_character_switch:
                threading.Thread(target=self.on_character_switch,
                                 args=(cid,), daemon=True).start()
            return
        # ── Re-run the first-setup wizard (settings → re-setup) ────────────
        if command == "__rerun_wizard__":
            def _run_wizard():
                try:
                    import wizard
                    prof = wizard.run_wizard()      # nested Tk mainloop — OK
                    if self.on_wizard_done:
                        self.on_wizard_done(prof)
                    else:
                        self.write_log("SYS: Setup saved (restart to apply).")
                except Exception as e:
                    self.write_log(f"SYS: Wizard error — {e}")
            self._safe_ui(_run_wizard)
            return
        # ── Language cycle chip (hi → en → bn → hi) ─────────────────────────
        if command == "__lang_cycle__":
            order = ["hi", "en", "bn"]
            try:
                idx = (order.index(getattr(self, "_lang", "hi")) + 1) % 3
            except ValueError:
                idx = 0
            lang = order[idx]
            self.write_log(f"SYS: Switching language → {lang}…")
            if self.on_language_switch:
                threading.Thread(target=self.on_language_switch,
                                 args=(lang,), daemon=True).start()
            return
        if command == "__open_preview__":
            self.open_vision_preview()
            return
        if command == "__open_arcade__":
            self.open_vision_arcade()
            return
        if command in ("__record_start__", "__record_stop__"):
            self.write_log("SYS: " + ("Recording requested." if command == "__record_start__" else "Recording stop requested."))
            if self.on_text_command:
                text = "start recording" if command == "__record_start__" else "stop recording"
                threading.Thread(target=self.on_text_command, args=(text, "deck"), daemon=True).start()
            return
        self.vision_mode = (mode or self.vision_mode).upper()
        self._safe_ui(self._refresh_deck_status)
        self.write_log("SYS: Command deck → " + command)
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(command, "deck"), daemon=True).start()

    def _refresh_deck_status(self):
        if hasattr(self, "_vision_status"):
            color = self.col["green"] if self.vision_mode != "STANDBY" else self.col["dim"]
            self._vision_status.configure(text="● " + self.vision_mode, fg=color,
                                          bg=self.col["panel"])
        if hasattr(self, "_vision_signal_label"):
            self._vision_signal_label.configure(text=self.vision_signal,
                                                bg=self.col["panel"], fg=self.col["text"])

    def set_vision_signal(self, text: str):
        """Publish the latest local CV observation to the command deck."""
        self.vision_signal = str(text or "Awaiting camera input")[:120]
        self._safe_ui(self._refresh_deck_status)

    def set_vision_detections(self, events):
        """Show a compact object summary from the active detector."""
        counts = {}
        for event in events or []:
            label = getattr(event, "label", "object")
            counts[label] = counts.get(label, 0) + 1
        if counts:
            summary = "OBJECTS: " + ", ".join(
                f"{count}× {label}" for label, count in counts.items()
            )
            self.set_vision_signal(summary)

    def open_vision_preview(self):
        """Open a live preview fed by the vision camera thread (auto-starts camera if idle)."""
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self.open_vision_preview)
            return
        if self._preview_window is not None and self._preview_window.winfo_exists():
            self._preview_window.lift()
            return
        win = tk.Toplevel(self.root)
        win.title("SonuAI Vision Preview · Privacy Blur")
        _apply_window_identity(win, win.title())
        win.configure(bg=self.col["bg"])
        win.geometry("700x560")
        win.resizable(True, True)
        label = tk.Label(win, text="Opening camera…", bg=self.col["bg"],
                         fg=self.col["text"], font=("Consolas", 11))
        label.pack(fill="both", expand=True, padx=12, pady=12)
        self._preview_window = win
        self._preview_label = label
        self.vision_preview_open = True
        started_by_preview = [False]

        def _ensure_cam():
            try:
                from actions.vision_gesture import _service as _vs
                _vs.configure(player=self)
                if not _vs.is_running:
                    started_by_preview[0] = True
                    msg = _vs.start("preview")
                    if not _vs.is_running and self._preview_label is not None:
                        self._safe_ui(lambda: self._preview_label and self._preview_label.configure(text=msg))
            except Exception as exc:
                _cam_err = f"Camera error: {exc}"
                self._safe_ui(lambda: self._preview_label and self._preview_label.configure(
                    text=_cam_err))

        threading.Thread(target=_ensure_cam, daemon=True, name="SonuPreviewCamInit").start()

        def close():
            self.vision_preview_open = False
            self._preview_window = None
            self._preview_label = None
            if started_by_preview[0] and not getattr(self, "arcade_open", False):
                try:
                    from actions.vision_gesture import _service as _vs
                    with _vs._lock:
                        cur_m = _vs._mode
                    if cur_m == "preview":
                        _vs.stop()
                except Exception:
                    pass
            win.destroy()
        win.protocol("WM_DELETE_WINDOW", close)

    def set_vision_frame(self, frame):
        """Receive one privacy-filtered BGR frame from the camera thread."""
        if not self.vision_preview_open or frame is None:
            return
        self._safe_ui(self._render_vision_frame, frame)

    def open_vision_arcade(self):
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self.open_vision_arcade)
            return
        if self._arcade_window is not None and self._arcade_window.winfo_exists():
            self._arcade_window.lift()
            return
        win = tk.Toplevel(self.root)
        win.title("SonuAI Vision Arcade · Local CV")
        _apply_window_identity(win, win.title())
        win.configure(bg=self.col["bg"])
        win.geometry("1100x760")
        win.minsize(900, 620)
        try:
            win.state("zoomed")
        except tk.TclError:
            pass
        toolbar = tk.Frame(win, bg=self.col["panel"])
        toolbar.pack(fill="x", padx=10, pady=10)
        for label, game in [("FACE FILTER", "face_filter"),
                            ("GESTURE PONG", "gesture_pong"),
                            ("ORB HUNT", "orb_hunt"),
                            ("ROCK PAPER SCISSORS", "rps"),
                            ("SHAPE CREATOR", "shape_creator"),
                            ("FLOOR IS LAVA", "floor_lava"),
                            ("PLANET EXPLORER", "planet_explorer"),
                            ("WHIRLPOOL", "whirlpool"),
                            ("LASER DEFENSE", "laser_defense"),
                            ("ARPEGGIATOR", "arpeggiator")]:
            tk.Button(toolbar, text=label, command=lambda g=game: self._start_arcade_game(g),
                      bg=self.col["input"], fg=self.col["text"], activebackground=self.col["pri"],
                      activeforeground=self.col["bg"], relief="flat", font=("Consolas", 9, "bold"),
                      cursor="hand2").pack(side="left", padx=3, ipady=7)
        label = tk.Label(win, text="Waiting for camera frames…", bg=self.col["bg"],
                         fg=self.col["text"], font=("Consolas", 11))
        label.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._arcade_window, self._arcade_label = win, label
        self.arcade_open = True
        self._start_arcade_game("face_filter")
        if self.on_text_command:
            threading.Thread(target=self.on_text_command,
                             args=("start vision gesture", "deck"), daemon=True).start()

        def close():
            self.arcade_open = False
            self._arcade_window = None
            self._arcade_label = None
            self._arcade.stop()
            win.destroy()
        win.protocol("WM_DELETE_WINDOW", close)

    def _start_arcade_game(self, game):
        self._arcade.start(game)
        self.write_log("SYS: Vision Arcade → " + game)

    def set_arcade_signal(self, gesture: str, x: float = 0.5):
        if not self.arcade_open:
            return
        self._safe_ui(self._apply_arcade_signal, gesture, x)

    def set_arcade_pose(self, arms_raised: bool, lean: float = 0.0):
        if not self.arcade_open:
            return
        self._safe_ui(self._arcade.on_pose, arms_raised, lean)

    def _apply_arcade_signal(self, gesture, x):
        self._arcade.on_gesture(gesture, x)

    def set_arcade_frame(self, frame):
        if not self.arcade_open or frame is None:
            return
        self._safe_ui(self._render_arcade_frame, frame)

    def _render_arcade_frame(self, frame):
        if self._arcade_label is None:
            return
        try:
            import cv2
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            image = Image.fromarray(rgb)
            target_w = max(420, self._arcade_label.winfo_width() - 24)
            target_h = max(300, self._arcade_label.winfo_height() - 24)
            image = ImageOps.fit(image, (target_w, target_h), method=Image.Resampling.LANCZOS,
                                 centering=(0.5, 0.5))
            draw = ImageDraw.Draw(image)
            state = self._arcade.state
            hud_h = max(88, image.height // 8)
            title_font = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", max(18, image.width // 55))
            msg_font = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", max(15, image.width // 72))
            draw.rectangle((0, 0, image.width, hud_h), fill="#001520", outline="#00d4ff", width=3)
            draw.text((24, 14), f"{state.game.upper()}   SCORE {state.score}   LIVES {state.lives}",
                      fill="#8ffcff", font=title_font, stroke_width=2, stroke_fill="#001520")
            extra = f"  ROUND {state.rounds}  STREAK {state.streak}" if state.rounds else ""
            draw.text((24, 14 + title_font.size + 8), state.message + extra,
                      fill="#ffcc00", font=msg_font, stroke_width=1, stroke_fill="#001520")
            if state.game == "floor_lava":
                draw.rectangle((0, int(image.height * 0.82), image.width, image.height), fill="#8b1900")
                draw.text((24, int(image.height * 0.86)), "LAVA", fill="#ffcc00", font=title_font)
            elif state.game == "planet_explorer":
                cx, cy = int(image.width * 0.72), int(image.height * 0.55)
                draw.ellipse((cx - 100, cy - 100, cx + 100, cy + 100), outline="#38bdf8", width=5)
                px = cx - 100 + int(state.planet_x * 200)
                draw.line((cx, cy, px, cy - 130), fill="#ffcc00", width=3)
            elif state.game == "laser_defense":
                x = int(state.hand_x * image.width)
                draw.line((x, image.height - 30, x, 80), fill="#ff3366", width=4)
            elif state.game == "arpeggiator":
                for i, note in enumerate(("C", "D", "E", "G", "A")):
                    x = 30 + i * 70
                    bar = 35 if note == state.note else 15
                    draw.rectangle((x, image.height - 50 - bar, x + 42, image.height - 50), fill="#00d4ff")
                    draw.text((x + 12, image.height - 42), note, fill="#001520", font=msg_font)
            elif state.game == "shape_creator":
                cx, cy = int(state.hand_x * image.width), int(image.height * 0.55)
                if state.shape == "circle":
                    draw.ellipse((cx - 45, cy - 45, cx + 45, cy + 45), outline="#00d4ff", width=5)
                elif state.shape == "square":
                    draw.rectangle((cx - 45, cy - 45, cx + 45, cy + 45), outline="#00d4ff", width=5)
                else:
                    draw.polygon((cx, cy - 55, cx - 55, cy + 45, cx + 55, cy + 45), outline="#00d4ff")
            elif state.game == "orb_hunt":
                cx, cy = int(state.target_x * image.width), int(image.height * 0.55)
                radius = max(24, 48 - state.level * 2)
                draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius),
                             fill="#ff4fd8", outline="#fff3ff", width=4)
                draw.ellipse((cx - radius // 3, cy - radius // 3,
                              cx + radius // 3, cy + radius // 3), fill="#ffe66d")
            self._arcade_image = ImageTk.PhotoImage(image)
            self._arcade_label.configure(image=self._arcade_image, text="")
        except Exception:
            pass

    def _render_vision_frame(self, frame):
        if self._preview_label is None:
            return
        try:
            import cv2
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            image = Image.fromarray(rgb)
            target_w = max(320, self._preview_label.winfo_width() - 24)
            target_h = max(240, self._preview_label.winfo_height() - 24)
            image = ImageOps.contain(image, (target_w, target_h), method=Image.Resampling.LANCZOS)
            self._preview_image = ImageTk.PhotoImage(image)
            self._preview_label.configure(image=self._preview_image, text="")
        except Exception:
            pass

    def _apply_deck_theme(self):
        for deck in (getattr(self, "_left_deck", None), getattr(self, "_right_deck", None)):
            if deck is not None:
                deck.configure(bg=self.col["panel"], highlightbackground=self.col["mid"])
                for widget in deck.winfo_children():
                    try:
                        widget.configure(bg=self.col["panel"])
                    except tk.TclError:
                        pass
        for btn in getattr(self, "_deck_buttons", []):
            btn.configure(bg=self.col["input"], fg=self.col["text"],
                          activebackground=self.col["pri"], activeforeground=self.col["bg"],
                          highlightbackground=self.col["dim"])
        self._refresh_deck_status()

    # ── Persona / connection (called from main.py) ───────────────────────────

    def set_persona(self, mode: str, mood: str, voice: str):
        self.persona_mode  = mode or "normal"
        self.persona_mood  = mood or "calm"
        self.persona_voice = voice or "Aoede"

    # ── Character / language chips ──────────────────────────────────────────
    def set_character(self, cid: str, face_path: str = "", theme: str = ""):
        """Swap face art + theme when the companion character changes."""
        self.character_id = cid or ""
        if face_path:
            self._face_path = str(face_path)
            self.face_path = self._face_path
            self._load_face(face_path)
        if theme and theme in THEMES and theme != self._theme:
            self.set_theme(theme)
        # highlight the active character chip
        for k, b in getattr(self, "_char_btns", {}).items():
            try:
                if k == cid:
                    b.configure(bg=self.col["pri"], fg=self.col["bg"])
                else:
                    b.configure(bg=self.col["input"], fg=self.col["text"])
            except Exception:
                pass
        try:
            if getattr(self, "_ui_ready", False):
                self.write_log(f"CHARACTER: {str(cid).upper()} face/theme applied.")
        except Exception:
            pass

    def set_language_chip(self, lang: str):
        """Update the 🌐 language chip text (hi | en | bn)."""
        lang = str(lang or "hi").lower()
        if lang not in ("hi", "en", "bn"):
            lang = "hi"
        self._lang = lang
        names = {"hi": "हिन्दी", "en": "English", "bn": "বাংলা"}
        mv = getattr(self, "_lang_var", None)
        if mv is not None:
            try:
                mv.set(names[lang] + " \u25be")
            except Exception:
                pass
        btn = getattr(self, "_lang_btn", None)
        if btn is not None:
            try:
                btn.configure(text=f"🌐 LANGUAGE: {names[lang]}")
            except Exception:
                pass
        # Refresh composer placeholder to match newly chosen language
        try:
            self._ph_text = self._composer_active_placeholder()
            if getattr(self, "_ph_active", False) and getattr(self, "_agent_power", True):
                box = getattr(self, "_input_text", None)
                if box is not None and box.winfo_exists():
                    box.configure(state="normal")
                    box.delete("1.0", "end")
                    box.insert("1.0", self._ph_text, ("ph",))
        except Exception:
            pass

    def set_connection(self, ok: bool):
        self.connected  = bool(ok)
        self.connecting = False
        self._safe_ui(self._refresh_chat_status)

    def set_connecting(self, on: bool = True):
        self.connecting = bool(on)
        self._safe_ui(self._refresh_chat_status)

    # ── Smooth 8x-LANCZOS Circular Stage Controls (v1.6.1) ──────────────────

    def _build_mute_button(self):
        # Stage voice row: ♬ voice (40x40) · big mic (58x58) · ■ stop (40x40)
        # Uses `self.col["panel"]` background so ZERO dark rectangular box appears
        # on top of the companion stage card!
        self._btn_hover = {"mute": False, "silent": False, "stop": False}
        panel_bg = self.col["panel"]
        self._mute_canvas = tk.Canvas(
            self.root, width=58, height=58,
            bg=panel_bg, highlightthickness=0, borderwidth=0, cursor="hand2")
        self._mute_canvas.bind("<Button-1>", lambda e: self._toggle_mute())
        self._mute_canvas.bind("<Enter>", lambda e: self._set_stage_btn_hover("mute", True))
        self._mute_canvas.bind("<Leave>", lambda e: self._set_stage_btn_hover("mute", False))

        self._silent_canvas = tk.Canvas(
            self.root, width=40, height=40,
            bg=panel_bg, highlightthickness=0, borderwidth=0, cursor="hand2")
        self._silent_canvas.bind("<Button-1>", lambda e: self._toggle_silent_mode())
        self._silent_canvas.bind("<Enter>", lambda e: self._set_stage_btn_hover("silent", True))
        self._silent_canvas.bind("<Leave>", lambda e: self._set_stage_btn_hover("silent", False))

        self._stop_canvas = tk.Canvas(
            self.root, width=40, height=40,
            bg=panel_bg, highlightthickness=0, borderwidth=0, cursor="hand2")
        self._stop_canvas.bind("<Button-1>", lambda e: self._toggle_stop())
        self._stop_canvas.bind("<Enter>", lambda e: self._set_stage_btn_hover("stop", True))
        self._stop_canvas.bind("<Leave>", lambda e: self._set_stage_btn_hover("stop", False))

        for _w in (self._mute_canvas, self._silent_canvas, self._stop_canvas):
            _w.place(x=-300, y=-300)
        self._draw_mute_button()
        self._draw_silent_button()
        self._draw_stop_button()

    def _set_stage_btn_hover(self, which: str, val: bool):
        hb = getattr(self, "_btn_hover", None)
        if hb is None:
            self._btn_hover = hb = {"mute": False, "silent": False, "stop": False}
        if hb.get(which) == val:
            return
        hb[which] = val
        if which == "mute":
            self._draw_mute_button()
        elif which == "silent":
            self._draw_silent_button()
        elif which == "stop":
            self._draw_stop_button()

    def _draw_silent_button(self):
        c = getattr(self, "_silent_canvas", None)
        if c is None:
            return
        c.delete("all")
        col = self.col
        p_on = getattr(self, "_agent_power", True)
        hov = bool(getattr(self, "_btn_hover", {}).get("silent", False)) and p_on
        c.configure(bg=col["panel"], cursor="hand2" if p_on else "arrow")
        on = p_on and (not self.silent_mode)
        ring = col["pri"] if on else (col["mutcol"] if p_on else col["mid"])
        fill = "#281729" if (hov and on) else ("#211322" if on else col["input"])
        fg = col["pri"] if on else col["dim"]
        slash = "" if on else (col["mutcol"] if p_on else col["dim"])
        photo = _icons.circle_control_photo(
            "chime", size=40, fill_hex=fill, ring_hex=ring, icon_hex=fg,
            slash_hex=slash, glow_hex=col["pri"] if (hov or on) else "",
            surface_bg=col["panel"], hovered=hov, master=self.root,
        )
        if photo is not None:
            self._silent_btn_img = photo
            c.create_image(20, 20, image=photo)
            return
        c.create_oval(3, 3, 37, 37, outline=ring, fill=fill, width=2)
        c.create_oval(14, 24, 20, 30, fill=fg, outline="")
        c.create_line(20, 27, 20, 12, fill=fg, width=2)
        c.create_line(20, 12, 26, 15, fill=fg, width=2, capstyle="round")
        if slash:
            c.create_line(11, 11, 29, 29, fill=slash, width=2, capstyle="round")

    def _toggle_silent_mode(self):
        if not getattr(self, "_agent_power", True):
            return
        # Voice output mute only — NEVER text-only; mic stays live.
        self.silent_mode = not self.silent_mode
        self._draw_silent_button()
        if not self.muted and not self.speaking:
            self.set_state("LISTENING")
        self.write_log("SYS: Voice output muted." if self.silent_mode
                       else "SYS: Voice output restored.")

    def _draw_mute_button(self):
        """Smooth 8x-LANCZOS circular mic control — zero jagged edges or dark box."""
        c = self._mute_canvas
        c.delete("all")
        col = self.col
        p_on = getattr(self, "_agent_power", True)
        hov = bool(getattr(self, "_btn_hover", {}).get("mute", False)) and p_on
        c.configure(bg=col["panel"], cursor="hand2" if p_on else "arrow")
        if not p_on:
            ring, body, slash_col, glow_col = col["mid"], "#1d1220", col["mutcol"], ""
            mic_fg = col["dim"]
        elif self.muted:
            ring, body, slash_col, glow_col = col["mutcol"], "#2a101b", col["mutcol"], col["mutcol"]
            mic_fg = col["mutcol"]
        else:
            ring = "#ff85b3" if hov else col["pri"]
            body = "#ff7aa8" if hov else col["pri"]
            slash_col = ""
            glow_col = col["pri"]
            mic_fg = col["bg"]
        photo = _icons.circle_control_photo(
            "mic", size=58, fill_hex=body, ring_hex=ring, icon_hex=mic_fg,
            slash_hex=slash_col, glow_hex=glow_col,
            surface_bg=col["panel"], hovered=hov, master=self.root,
        )
        if photo is not None:
            self._mute_btn_img = photo
            c.create_image(29, 29, image=photo)
            return
        c.create_oval(3, 3, 55, 55, outline=ring, fill=body, width=2)
        cx = 29
        c.create_oval(cx - 6, 15, cx + 6, 27, fill=mic_fg, outline="")
        c.create_rectangle(cx - 6, 21, cx + 6, 27, fill=mic_fg, outline="")
        c.create_arc(cx - 11, 18, cx + 11, 36, start=0, extent=-180,
                     style="arc", outline=mic_fg, width=2)
        c.create_line(cx, 36, cx, 41, fill=mic_fg, width=2)
        c.create_line(cx - 8, 41, cx + 8, 41, fill=mic_fg, width=2)
        if slash_col:
            c.create_line(15, 15, 43, 43, fill=slash_col, width=3, capstyle="round")

    def _toggle_mute(self):
        if not getattr(self, "_agent_power", True):
            self.write_log("SYS: Agent is OFF — press PC AGENT ON first.")
            return
        self.muted = not self.muted
        self._draw_mute_button()
        self._refresh_mini_dock()
        if self.muted:
            self.set_state("MUTED")
            self.write_log("SYS: Microphone muted.")
        else:
            self.set_state("LISTENING")
            self.write_log("SYS: Microphone active.")

    # ── Keyboard input ────────────────────────────────────────────────────────


    def _draw_stop_button(self):
        c = getattr(self, "_stop_canvas", None)
        if c is None:
            return
        c.delete("all")
        col = self.col
        p_on = getattr(self, "_agent_power", True)
        hov = bool(getattr(self, "_btn_hover", {}).get("stop", False)) and p_on
        c.configure(bg=col["panel"], cursor="hand2" if p_on else "arrow")
        ring = col["acc2"] if hov else (col["pri"] if (p_on and self.speaking) else col["mid"])
        fill = "#291828" if hov else ("#221423" if p_on else col["input"])
        fg = col["pri"] if (p_on and (hov or self.speaking)) else (col["text"] if p_on else col["dim"])
        photo = _icons.circle_control_photo(
            "stop", size=40, fill_hex=fill, ring_hex=ring, icon_hex=fg,
            slash_hex="", glow_hex=col["acc2"] if (hov or self.speaking) else "",
            surface_bg=col["panel"], hovered=hov, master=self.root,
        )
        if photo is not None:
            self._stop_btn_img = photo
            c.create_image(20, 20, image=photo)
            return
        c.create_oval(3, 3, 37, 37, outline=ring, fill=fill, width=2)
        c.create_rectangle(14, 14, 26, 26, fill=fg, outline="")

    def _toggle_stop(self):
        if not getattr(self, "_agent_power", True):
            return
        try:
            if callable(getattr(self, "on_stop", None)):
                self.on_stop()
        except Exception:
            pass
        self.write_log("SYS: Stopped.")
        if not self.muted:
            self.set_state("LISTENING")
    def _on_bg_click(self, event):
        """Hit-test template controls drawn on the background canvas."""
        hit = getattr(self, "_hit", None) or {}
        x, y = event.x, event.y

        def inside(r):
            return bool(r) and r[0] <= x <= r[2] and r[1] <= y <= r[3]

        if inside(hit.get("char")):
            self._orb_mode = False
        elif inside(hit.get("orb")):
            self._orb_mode = True
        elif inside(hit.get("titon")):
            self._open_developer_link()
        elif inside(hit.get("stop_active_tasks")):
            try:
                from core.automation.task_supervisor import get_task_supervisor
                stopped = get_task_supervisor().stop_by_domain("all")
                if stopped:
                    self.write_log(f"SYS: \U0001f6d1 Stopped {stopped} active background task(s).")
            except Exception:
                pass

    def _update_geo(self):
        """Recompute Rose zone geometry (GPU Studio stage avatar + lowered controls)."""
        W, H = self.W, self.H
        wx0, wx1 = self.SBW, W - self.CHW
        self._wx0, self._wx1 = wx0, wx1
        ct, cb = 96, H - 64
        self._card = (wx0 + 14, ct, wx1 - 14, cb)
        stage_w = max(200, wx1 - wx0)
        card_h = max(320, cb - ct)

        # Anchor greeting + wave + mic controls cleanly in the lower section of the card
        # (with #speechReadiness box removed, controls sit comfortably lower with zero crowding!)
        self._hint_y = cb - 50
        self._btn_y  = self._hint_y - 54
        self._wy     = self._btn_y - 26
        self._iy     = self._wy - 56
        self._fy     = self._iy - 12

        # Center GPU Studio Avatar + 3 Concentric Orbital Rings (1.62x radius) in upper stage
        avail_stage_h = max(180, (self._iy - 16) - (ct + 32))
        max_face_by_orbit = int((avail_stage_h / 1.72))
        self.FACE_SZ = max(132, min(int(stage_w * 0.28), int(card_h * 0.30), max_face_by_orbit, 224))
        self.FCX = (wx0 + wx1) // 2
        self.FCY = ct + 32 + avail_stage_h // 2
        if hasattr(self, "pulse_r"):
            self.pulse_r = [0.0, self.FACE_SZ * 0.26, self.FACE_SZ * 0.52]

    # ── i18n table (hi / bn / en) — SONU AI live greetings ──
    _I18N = {
        "hi": ("नमस्ते, मैं SONU AI हूँ।",
               "सोचने से करने तक, आपके साथ।"),
        "bn": ("নমস্কার, আমি SONU AI।",
               "ভাবনা থেকে কাজে, আপনার পাশে।"),
        "en": ("Hello, I\u2019m SONU AI.",
               "From a little thought to a little more done."),
    }
    _I18N_WELCOME = {
        "hi": "नमस्ते! मैं SONU AI हूँ — आवाज़, पीसी और मोबाइल कंट्रोल के लिए हमेशा तैयार।",
        "bn": "নমস্কার! আমি SONU AI — ভয়েস, পিসি এবং মোবাইল কন্ট্রোলের জন্য সবসময় প্রস্তুত।",
        "en": "Hello! I am SONU AI — always running and ready for voice, PC, and mobile control.",
    }

    def _greeting_pair(self):
        lang = getattr(self, "_lang", "hi")
        g, s = self._I18N.get(lang, self._I18N["hi"])
        return g, s

    def _welcome_line(self):
        lang = getattr(self, "_lang", "hi")
        return self._I18N_WELCOME.get(lang, self._I18N_WELCOME["hi"])

    def _voice_status_text(self):
        """Template #speechReadiness — live speaker status."""
        try:
            if getattr(self, "_state", "") == "OFF":
                return "Agent off \u2014 press ON to wake Sonu."
            if getattr(self, "silent_mode", False):
                return "Voice output muted \u2014 text replies stay on."
            if getattr(self, "muted", False):
                return "Microphone off \u2014 spoken replies still work."
            return "Speaker ready \u2014 default output @ 24000 Hz."
        except Exception:
            return "Voice configuration not yet received."

    # ── Animated PC calibration (2026-12-30 rebuild) ───────────────────────
    # First-run flow rebuilt per user directive: an animated calibration
    # window (radar sweep + live stage ticks + progress) shown right after
    # setup. The scan itself runs on a worker thread; Tk `after` drives the
    # animation on the UI thread. Consent is asked explicitly in the window.
    _CALIB_STAGES = (
        ("system", "Detecting display & hardware"),
        ("apps", "Scanning installed applications"),
        ("files", "Indexing your Desktop files"),
        ("saving", "Saving calibration to Sonu's memory"),
    )

    # v2.9.8: spoken stage narration for the calibration window (offline
    # bundled voice; gated by setup_voice_guidance, default ON). {apps} /
    # {files} / {folders} placeholders fill the completion line.
    _CALIB_VOICE_LINES = {
        "bn": {
            "intro": "আপনার PC calibration শুরু করছি। এটি শুধু একবারই হবে, প্রথম setup-এর সময়।",
            "system": "আপনার screen আর hardware দেখছি।",
            "apps": "এবার installed apps গুলো খুঁজছি।",
            "files": "এবার আপনার ডেস্কটপের ফাইলগুলো দেখছি।",
            "saving": "সব গোছানো হচ্ছে, Sonu-র memory-তে save করছি।",
            "done": "হয়ে গেছে! calibration সম্পূর্ণ — {apps}টি অ্যাপ, {files}টি ফাইল আর {folders}টি folder চিনে রাখলাম।",
            "error": "দুঃখিত, calibration থেমে গেছে। পরে Sonu-কে recalibrate বললে আবার চালানো যাবে।",
        },
        "hi": {
            "intro": "आपका PC calibration शुरू कर रहा हूँ। यह सिर्फ़ एक बार होगा, पहले setup के समय।",
            "system": "आपकी screen और hardware देख रहा हूँ।",
            "apps": "अब installed apps खोज रहा हूँ।",
            "files": "अब आपके Desktop की files देख रहा हूँ।",
            "saving": "सब सहेजा जा रहा है, Sonu की memory में।",
            "done": "हो गया! calibration पूरा — {apps} apps, {files} files और {folders} folders पहचान लिए।",
            "error": "माफ़ कीजिए, calibration रुक गया। बाद में Sonu से recalibrate कहने पर फिर चल जाएगा।",
        },
        "en": {
            "intro": "Starting your one-time PC calibration. This happens only once, during first setup.",
            "system": "Checking your screen and hardware.",
            "apps": "Now finding your installed apps.",
            "files": "Now indexing the files on your Desktop.",
            "saving": "Saving everything into Sonu's memory.",
            "done": "Done! Calibration complete — {apps} apps, {files} files and {folders} folders learned.",
            "error": "Sorry, calibration stopped. Ask Sonu to recalibrate anytime and it will run again.",
        },
    }

    @staticmethod
    def _calib_project(x, y, z, ay, ax, cx, cy, scale=38.0):
        """Rotate (x,y,z) by yaw ay then pitch ax; perspective-project to
        canvas (cx, cy). Pure math — unit-tested without a display."""
        import math as _m

        ca, sa = _m.cos(ay), _m.sin(ay)
        x1 = x * ca - z * sa
        z1 = x * sa + z * ca
        cb, sb = _m.cos(ax), _m.sin(ax)
        y1 = y * cb - z1 * sb
        z2 = y * sb + z1 * cb
        persp = 4.2 / max(1.2, 4.2 - z2)
        return cx + x1 * scale * persp, cy + y1 * scale * persp

    def offer_first_run_calibration(self):
        """First-run consent + animated scan (called on any thread)."""
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self.offer_first_run_calibration)
            return
        if getattr(self, "_calib_win", None) is not None:
            try:
                if self._calib_win.winfo_exists():
                    return
            except Exception:
                pass
        self._show_calibration_window(offer_consent=True)

    def offer_first_run_memory_consent(self):
        """First-run memory-consent offer (called on any thread).

        Mirrors the calibration consent pattern: shown once until the
        user decides; "yes" enables local capture + cloud memory,
        "no"/close records the prompt as seen and changes nothing.
        """
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self.offer_first_run_memory_consent)
            return
        if getattr(self, "_mem_consent_win", None) is not None:
            try:
                if self._mem_consent_win.winfo_exists():
                    return
            except Exception:
                pass
        try:
            import user_profile as _up

            _lang = str(_up.get_profile().get("language") or "hi").strip().lower()
        except Exception:
            _lang = "hi"
        _S = {
            "bn": (
                "Sonu-কে মনে রাখতে দেবেন?",
                "আপনি যা বলবেন — নাম, পছন্দ, গুরুত্বপূর্ণ তথ্য — Sonu মনে রাখতে পারবে এবং পরের কথাবার্তায় ব্যবহার করতে পারবে। এর জন্য নির্বাচিত memory text Gemini provider-এর কাছে পাঠানো হবে। এটি Settings → Privacy থেকে যেকোনো সময় বন্ধ করা যাবে।",
                "হ্যাঁ, মনে রাখো",
                "এখন না",
            ),
            "hi": (
                "क्या Sonu को याद रखने दें?",
                "आप जो कहेंगे — नाम, पसंद, ज़रूरी बातें — Sonu याद रख सकता है और आगे की बातचीत में इस्तेमाल कर सकता है। इसके लिए चुना गया memory text Gemini provider को भेजा जाएगा। यह Settings → Privacy से कभी भी बंद किया जा सकता है।",
                "हाँ, याद रखो",
                "अभी नहीं",
            ),
        }
        _title, _body, _yes, _no = _S.get(
            _lang,
            (
                "Let Sonu remember?",
                "Sonu can remember things you tell it — your name, preferences, important facts — and use them in future conversations. To do that, selected memory text is sent to the Gemini provider. You can turn this off anytime in Settings → Privacy.",
                "Yes, remember",
                "Not now",
            ),
        )
        col = self.col
        win = tk.Toplevel(self.root)
        win.title(_title)
        try:
            _apply_window_identity(win, win.title())
        except Exception:
            pass
        win.configure(bg=col["panel"])
        win.geometry("540x300")
        win.resizable(False, False)
        try:
            win.transient(self.root)
        except Exception:
            pass
        self._mem_consent_win = win

        def _done(enable: bool):
            try:
                import user_profile as _up2

                patch = {"memory_consent_prompt_seen": True}
                if enable:
                    patch["privacy_memory_capture_enabled"] = True
                    patch["privacy_cloud_memory_enabled"] = True
                _up2.save_profile(patch)
            except Exception:
                pass
            try:
                from core.privacy.consent import clear_privacy_cache

                clear_privacy_cache()
            except Exception:
                pass
            try:
                win.destroy()
            except Exception:
                pass
            self._mem_consent_win = None

        body = tk.Frame(win, bg=col["panel"])
        body.pack(fill="both", expand=True, padx=20, pady=(16, 14))
        tk.Label(
            body, text=_title, bg=col["panel"], fg=col["pri"], font=("Segoe UI", 15, "bold")
        ).pack(anchor="w")
        tk.Label(
            body,
            text=_body,
            bg=col["panel"],
            fg=col["dim"],
            justify="left",
            wraplength=500,
            font=("Segoe UI", 10),
        ).pack(anchor="w", pady=(10, 18))
        row = tk.Frame(body, bg=col["panel"])
        row.pack(fill="x")
        tk.Button(
            row,
            text=_yes,
            command=lambda: _done(True),
            bg=col["pri"],
            fg="white",
            activebackground=col["pri"],
            relief="flat",
            padx=16,
            pady=6,
            font=("Segoe UI", 10, "bold"),
        ).pack(side="left")
        tk.Button(
            row,
            text=_no,
            command=lambda: _done(False),
            bg=col.get("input", col["panel"]),
            fg=col["dim"],
            activebackground=col.get("input", col["panel"]),
            relief="flat",
            padx=16,
            pady=6,
            font=("Segoe UI", 10),
        ).pack(side="left", padx=(10, 0))
        win.protocol("WM_DELETE_WINDOW", lambda: _done(False))

    def animate_pc_calibration(self, work_fn):
        """Run work_fn(progress_cb) on a worker thread with full animation."""
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(lambda: self.animate_pc_calibration(work_fn))
            return
        if getattr(self, "_calib_win", None) is not None:
            try:
                if self._calib_win.winfo_exists():
                    return
            except Exception:
                pass
        self._show_calibration_window(offer_consent=False, work_fn=work_fn)

    def _show_calibration_window(self, offer_consent: bool, work_fn=None):
        col = self.col
        win = tk.Toplevel(self.root)
        win.title("PC Calibration")
        _apply_window_identity(win, win.title())
        win.configure(bg=col["panel"])
        win.geometry("560x440")
        win.resizable(False, False)
        try:
            win.transient(self.root)
        except Exception:
            pass
        # Center over the main window instead of floating at the
        # top-left corner covering the conversation panel (v2.9.5).
        try:
            win.update_idletasks()
            _rx, _ry = self.root.winfo_rootx(), self.root.winfo_rooty()
            _rw, _rh = self.root.winfo_width(), self.root.winfo_height()
            if _rw > 10 and _rh > 10:
                _x = _rx + max(0, (_rw - 560) // 2)
                _y = _ry + max(0, (_rh - 440) // 2)
                win.geometry(f"560x440+{_x}+{_y}")
            win.lift()
            win.focus_set()
        except Exception:
            pass
        self._calib_win = win
        state = {"angle": 0.0, "frac": 0.0, "target_frac": 0.0,
                 "stage_idx": 0, "done": False, "frame": 0,
                 "finished": False, "anim_started": False, "spoken_stage": -1}
        self._calib_state = state

        body = tk.Frame(win, bg=col["panel"])
        body.pack(fill="both", expand=True, padx=18, pady=(14, 12))
        tk.Label(body, text="PC CALIBRATION", bg=col["panel"], fg=col["pri"],
                 font=("Segoe UI", 15, "bold")).pack(anchor="w")
        intro = tk.Label(
            body,
            text=("Sonu learns your computer once — screen, installed apps and the files "
                  "on your Desktop — so it can find and open everything instantly later. "
                  "The scan runs locally; only names/paths are indexed on this PC."),
            bg=col["panel"], fg=col["dim"], justify="left", wraplength=520,
            font=("Segoe UI", 9)).pack(anchor="w", pady=(4, 8))

        # ── Spoken narration (v2.9.8): offline bundled voice, gated by
        # the wizard's setup_voice_guidance (default ON). Every line is
        # spoken on its OWN daemon thread — it can never block the Tk
        # loop, and any failure degrades to silent animation.
        def _calib_lang():
            try:
                import user_profile as _up_l

                return (_up_l.get_profile().get("language") or "en")
            except Exception:
                return "en"

        def _calib_guidance_on() -> bool:
            try:
                import user_profile as _up_g

                return _up_g.get_profile().get("setup_voice_guidance") is not False
            except Exception:
                return True

        def _calib_speak(key: str, mood: str = "", **kw) -> None:
            try:
                if not _calib_guidance_on():
                    return
                _lines = self._CALIB_VOICE_LINES.get(
                    str(_calib_lang() or "en").lower(),
                    self._CALIB_VOICE_LINES.get("en", {}))
                _text = _lines.get(key, "")
                if kw:
                    _text = _text.format(**kw)
                if not _text:
                    return
                import threading as _th

                def _run():
                    try:
                        from core.voice.voice_manager import (
                            get_offline_voice_manager as _govm)

                        _vm = _govm()
                        _cid = ""
                        try:
                            import user_profile as _up_c

                            _cid = str(_up_c.get_profile().get(
                                "active_character") or "")
                        except Exception:
                            pass
                        if _vm is not None:
                            # Warm greeting/completion, calm narration
                            # for the working stages (v2.9.9).
                            _mood = mood or ("happy" if key in ("intro", "done")
                                             else "calm")
                            _vm.speak(_text, _calib_lang(),
                                      character_id=_cid, mood=_mood)
                    except Exception:
                        pass

                _th.Thread(target=_run, daemon=True,
                           name="calib-voice").start()
            except Exception:
                pass

        # ── 3D visualizer canvas (v2.9.8 senior rebuild) ──────────────
        # Layered real-time 3D scene on a Tk canvas:
        #   • a rounded PC-monitor mesh (6 faces, painter-sorted
        #     back→front, accent gradient fill, perspective projection)
        #     yawing gently with a pitch bob
        #   • a glowing screen quad on the front face whose scanline
        #     sweeps top→bottom, filling with stage progress
        #   • 3 tilted orbit rings carrying app dots — a dot turns
        #     green once its stage completes
        #   • a perspective floor grid + drifting dust particles and a
        #     breathing outer glow
        # Stage progress drives ring colors, bar width and the spoken
        # narration together. The tick redraws the whole "scene" tag
        # every frame (cheap at this vertex count, zero leaks).
        radar = tk.Canvas(body, width=524, height=196, bg=col["input"],
                          highlightthickness=1, highlightbackground=col["mid"])
        radar.pack(fill="x", pady=(0, 10))
        cx, cy = 262, 92
        import math as _math
        _MW, _MH, _MD = 1.9, 1.3, 0.85
        _cube_verts = [(x, y, z) for x in (-_MW, _MW) for y in (-_MH, _MH)
                       for z in (-_MD, _MD)]
        # (face name, corner indices CCW seen from outside, fill, outline)
        _mesh_faces = (
            ("back",   (0, 2, 6, 4), col["input"], col["mid"]),
            ("left",   (0, 1, 3, 2), col["input"], col["mid"]),
            ("right",  (4, 6, 7, 5), col["mid"],   col["pri"]),
            ("top",    (2, 3, 7, 6), col["mid"],   col["pri"]),
            ("bottom", (0, 4, 5, 1), col["panel"], col["mid"]),
            ("front",  (1, 5, 7, 3), col["pri"],   col["pri"]),
        )
        # Orbit rings: (radius in world units, dots, phase offset)
        _orbit_rings = ((2.7, 8, 0.0), (3.25, 8, 0.7), (3.8, 8, 1.4))
        orbit_dots = [(ri, k * (6.28318 / cfg[1]) + cfg[2])
                      for ri, cfg in enumerate(_orbit_rings)
                      for k in range(cfg[1])]
        _particles = [(-2.8 + ((_pi * 37) % 100) / 100.0 * 5.6,
                       -1.9 + ((_pi * 53) % 100) / 100.0 * 3.4,
                       -1.4 + ((_pi * 29) % 100) / 100.0 * 2.8,
                       _pi * 0.83)
                      for _pi in range(26)]

        def _project_cube(x, y, z, ay, ax):
            ca, sa = _math.cos(ay), _math.sin(ay)
            x1 = x * ca - z * sa
            z1 = x * sa + z * ca
            cb, sb = _math.cos(ax), _math.sin(ax)
            y1 = y * cb - z1 * sb
            z2 = y * sb + z1 * cb
            persp = 4.2 / max(1.2, 4.2 - z2)
            return cx + x1 * 38 * persp, cy + y1 * 38 * persp

        # Stage rows.
        stage_labels = {}
        stages_frame = tk.Frame(body, bg=col["panel"])
        stages_frame.pack(fill="x", pady=(0, 8))
        for key, label in self._CALIB_STAGES:
            row = tk.Frame(stages_frame, bg=col["panel"])
            row.pack(fill="x", pady=2)
            glyph = tk.Label(row, text="\u25cb", bg=col["panel"], fg=col["dim"],
                             font=("Segoe UI", 12, "bold"), width=3)
            glyph.pack(side="left")
            tk.Label(row, text=label, bg=col["panel"], fg=col["text"],
                     font=("Segoe UI", 10)).pack(side="left")
            stage_labels[key] = glyph

        # Progress bar.
        bar = tk.Canvas(body, width=524, height=14, bg=col["input"],
                        highlightthickness=1, highlightbackground=col["mid"])
        bar.pack(fill="x", pady=(2, 6))
        bar_fill = bar.create_rectangle(1, 1, 2, 13, fill=col["pri"], outline="")
        detail = tk.Label(body, text="", bg=col["panel"], fg=col["pri"],
                          font=("Segoe UI", 9, "bold"))
        detail.pack(anchor="w", pady=(0, 8))

        # Consent + buttons (offer mode only).
        consent_var = tk.BooleanVar(value=True)
        consent_box = tk.Checkbutton(
            body, text="Yes — scan my PC and remember the inventory on this computer",
            variable=consent_var, bg=col["panel"], fg=col["text"],
            activebackground=col["panel"], activeforeground=col["text"],
            selectcolor=col["input"], font=("Segoe UI", 9))
        sound_var = tk.BooleanVar(value=False)
        sound_box = tk.Checkbutton(
            body, text="\U0001f50a Soft progress sounds during calibration (offline, optional)",
            variable=sound_var, bg=col["panel"], fg=col["text"],
            activebackground=col["panel"], activeforeground=col["text"],
            selectcolor=col["input"], font=("Segoe UI", 9))

        def _calib_tone(freqs):
            """Optional offline progress chime (system tones, no network)."""
            try:
                if not sound_var.get():
                    return
            except Exception:
                return
            def _play():
                try:
                    import winsound
                    for _f in freqs:
                        winsound.Beep(int(_f), 130)
                except Exception:
                    pass
            threading.Thread(target=_play, daemon=True,
                             name="calib-tone").start()

        btn_row = tk.Frame(body, bg=col["panel"])
        btn_row.pack(fill="x", pady=(4, 0))
        later_btn = tk.Button(btn_row, text="Later", cursor="hand2", relief="flat",
                              borderwidth=0, bg=col["mid"], fg=col["text"],
                              font=("Segoe UI", 9, "bold"), padx=14, pady=5)
        start_btn = tk.Button(btn_row, text="START CALIBRATION", cursor="hand2",
                              relief="flat", borderwidth=0, bg=col["pri"], fg=col["bg"],
                              font=("Segoe UI", 9, "bold"), padx=14, pady=5)
        done_btn = tk.Button(btn_row, text="DONE", cursor="hand2", relief="flat",
                             borderwidth=0, bg=col["pri"], fg=col["bg"],
                             font=("Segoe UI", 9, "bold"), padx=18, pady=5)

        def _close():
            state["done"] = True
            # v2.9.8 once-only latch: ANY window close (Done button,
            # auto-close, X, or "Later") ends the calibration flow
            # forever — it never auto-appears on later launches.
            try:
                from core.device.pc_calibrator import (
                    mark_pc_calibration_flow_done as _mark_done)

                _mark_done()
            except Exception:
                pass
            try:
                win.destroy()
            except Exception:
                pass
            self._calib_win = None

        def _set_stage(key, frac):
            keys = [k for k, _ in self._CALIB_STAGES]
            try:
                idx = keys.index(key)
            except ValueError:
                return
            if idx + 1 > int(state.get("stage_idx") or 0):
                _calib_tone([(523, 587, 659, 784)[min(idx, 3)]])
                if int(state.get("spoken_stage", -1)) < idx:
                    state["spoken_stage"] = idx
                    _calib_speak(key)
            state["stage_idx"] = idx + 1
            state["target_frac"] = max(state["target_frac"], float(frac))
            for j, (k2, _l) in enumerate(self._CALIB_STAGES):
                g = stage_labels.get(k2)
                if g is None:
                    continue
                if j < idx:
                    g.configure(text="\u2713", fg=col["green"])
                elif j == idx:
                    g.configure(text="\u25d0", fg=col["pri"])
            detail.configure(text=f"{dict(self._CALIB_STAGES)[key]}…")

        def _finish(snap, err):
            state["finished"] = True
            try:
                if not win.winfo_exists():
                    return
            except Exception:
                return
            state["target_frac"] = 1.0
            for _k, _l in self._CALIB_STAGES:
                g = stage_labels.get(_k)
                if g is not None:
                    g.configure(text="\u2713", fg=col["green"])
            if err is not None:
                _calib_tone([220, 196])
                _calib_speak("error")
                detail.configure(text=f"Calibration stopped ({type(err).__name__}). This one-time setup won't repeat — ask Sonu to recalibrate anytime.")
                try:
                    self.write_log(f"SYS: PC calibration stopped: {type(err).__name__}")
                except Exception:
                    pass
            elif isinstance(snap, dict) and snap.get("consent_required"):
                _calib_tone([330, 262])
                detail.configure(text="Calibration needs your permission first — tick the box and press START CALIBRATION. Nothing was scanned.")
                try:
                    self.write_log("SYS: PC calibration stopped — permission required")
                except Exception:
                    pass
            else:
                _calib_tone([523, 659, 784, 1047])
                apps_n = int((snap or {}).get("apps_count", 0) or 0)
                files_n = int((snap or {}).get("files_count", 0) or 0)
                ws_n = int((snap or {}).get("workspaces_count", 0) or 0)
                _calib_speak("done", apps=apps_n, files=files_n, folders=ws_n)
                detail.configure(text=f"Complete — {apps_n} apps · {files_n} files · {ws_n} folders indexed.")
                try:
                    self.write_action(f"✓ PC calibration complete: {apps_n} apps, {files_n} files, {ws_n} folders")
                except Exception:
                    pass
            later_btn.pack_forget()
            start_btn.pack_forget()
            done_btn.pack(side="right")
            win.after(3500, _close)

        def _animate_tick():
            if state.get("done"):
                return
            try:
                if not win.winfo_exists():
                    return
            except Exception:
                return
            state["frame"] += 1
            fr = state["frame"]
            state["angle"] = (state["angle"] + 4.0) % 360.0
            ay = _math.radians(state["angle"])
            ax = _math.radians(26.0 + 9.0 * _math.sin(fr * 0.03))
            _ca, _sa = _math.cos(ay), _math.sin(ay)
            _cb, _sb = _math.cos(ax), _math.sin(ax)

            def _proj(x, y, z):
                x1 = x * _ca - z * _sa
                z1 = x * _sa + z * _ca
                y1 = y * _cb - z1 * _sb
                z2 = y * _sb + z1 * _cb
                persp = 4.2 / max(1.2, 4.2 - z2)
                return (cx + x1 * 40.0 * persp, cy + y1 * 40.0 * persp, z2)

            radar.delete("scene")
            # Breathing outer glow ring.
            _gr = 128 + int(12 * _math.sin(fr * 0.045))
            radar.create_oval(cx - _gr, cy - int(_gr * 0.60),
                              cx + _gr, cy + int(_gr * 0.60),
                              outline=col["mid"], width=1, tags="scene")
            # Perspective floor grid on the y=+1.55 plane.
            for _gx in (-2.4, -1.6, -0.8, 0.0, 0.8, 1.6, 2.4):
                _p1 = _proj(_gx, 1.55, -1.8)
                _p2 = _proj(_gx, 1.55, 1.8)
                radar.create_line(_p1[0], _p1[1], _p2[0], _p2[1],
                                  fill=col["mid"], width=1, tags="scene")
            for _gz in (-1.8, -0.9, 0.0, 0.9, 1.8):
                _p1 = _proj(-2.4, 1.55, _gz)
                _p2 = _proj(2.4, 1.55, _gz)
                radar.create_line(_p1[0], _p1[1], _p2[0], _p2[1],
                                  fill=col["mid"], width=1, tags="scene")
            # Drifting dust particles.
            for (_px, _py, _pz, _ph) in _particles:
                _dx = _px + 0.18 * _math.sin(fr * 0.02 + _ph)
                _dy = _py + 0.12 * _math.cos(fr * 0.017 + _ph * 1.3)
                _pp = _proj(_dx, _dy, _pz)
                _rr2 = 2.3 if _math.sin(_ph) > 0 else 1.4
                radar.create_oval(_pp[0] - _rr2, _pp[1] - _rr2,
                                  _pp[0] + _rr2, _pp[1] + _rr2,
                                  fill=col["pri"] if (_ph % 2.0) < 1.0 else col["dim"],
                                  outline="", tags="scene")
            # Monitor mesh, painter-sorted far → near.
            _pts = [_proj(vx, vy, vz) for (vx, vy, vz) in _cube_verts]

            def _face_depth(_idxs):
                return sum(_pts[i][2] for i in _idxs) / float(len(_idxs))

            for (_fname, _fidx, _ffill, _fout) in sorted(
                    _mesh_faces, key=lambda f: _face_depth(f[1])):
                _coords = []
                for _fi in _fidx:
                    _coords.append(_pts[_fi][0])
                    _coords.append(_pts[_fi][1])
                radar.create_polygon(_coords, fill=_ffill, outline=_fout,
                                     width=1, tags="scene")
            # Glowing screen quad (front face inset) + progress fill +
            # a scanline sweeping bottom → top.
            _fp = [_pts[1], _pts[5], _pts[7], _pts[3]]

            def _lerp2(p, q, t):
                return (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)

            def _bq(u, v):
                _ab = _lerp2(_fp[0], _fp[1], u)
                _dc = _lerp2(_fp[3], _fp[2], u)
                return _lerp2(_ab, _dc, v)

            _sq = [_bq(0.16, 0.14), _bq(0.84, 0.14),
                   _bq(0.84, 0.86), _bq(0.16, 0.86)]
            _flat = []
            for _sp in _sq:
                _flat.append(_sp[0])
                _flat.append(_sp[1])
            radar.create_polygon(_flat, fill=col["input"], outline=col["pri"],
                                 width=2, tags="scene")
            _fv = 0.14 + 0.72 * float(state.get("frac") or 0.0)
            _fill_quad = [_bq(0.18, 0.15), _bq(0.82, 0.15),
                          _bq(0.82, _fv), _bq(0.18, _fv)]
            _fflat = []
            for _sp in _fill_quad:
                _fflat.append(_sp[0])
                _fflat.append(_sp[1])
            radar.create_polygon(_fflat, fill=col["pri"], outline="",
                                 tags="scene")
            _sv = 0.14 + 0.72 * ((fr % 42) / 42.0)
            _sl = _bq(0.17, _sv)
            _sr = _bq(0.83, _sv)
            radar.create_line(_sl[0], _sl[1], _sr[0], _sr[1],
                              fill=col["pri"], width=2, tags="scene")
            # Orbit rings: a dot turns green once its stage completes.
            _stage_now = int(state.get("stage_idx") or 0)
            for (_ri, _base) in orbit_dots:
                _R = _orbit_rings[_ri][0]
                _a = _base + ay * 0.85 + _ri * 0.4
                _rx = _R * _math.cos(_a)
                _rz = _R * _math.sin(_a) * 0.42
                _ry = _R * _math.sin(_a) * 0.30
                _rp = _proj(_rx, _ry, _rz)
                _dcol = (col["green"] if _ri < _stage_now
                         else col["pri"] if _ri == _stage_now
                         else col["dim"])
                _dr = 3.2 if _math.sin(_a) >= 0 else 2.0
                radar.create_oval(_rp[0] - _dr, _rp[1] - _dr,
                                  _rp[0] + _dr, _rp[1] + _dr,
                                  fill=_dcol, outline="", tags="scene")
            # Running-stage spinner glyph cycles.
            spin = ("\u25d0", "\u25d3", "\u25d1", "\u25d2")[fr // 6 % 4]
            for j, (k2, _l) in enumerate(self._CALIB_STAGES):
                if j == state["stage_idx"] and not state["done"]:
                    g = stage_labels.get(k2)
                    if g is not None and g.cget("text") not in ("\u2713",):
                        g.configure(text=spin)
            # Smooth progress → persistent bar fill item.
            state["frac"] += (state["target_frac"] - state["frac"]) * 0.12
            if state["target_frac"] > state["frac"] and state["target_frac"] - state["frac"] < 0.002:
                state["frac"] = state["target_frac"]
            try:
                bar.coords(bar_fill, 1, 1, max(2, int(522 * state["frac"])), 13)
            except Exception:
                pass
            try:
                win.after(50, _animate_tick)
            except Exception:
                pass

        def _begin_animation():
            # v2.9.8: the 3D scene + narration start the MOMENT the
            # window opens (offer mode included). Previously the tick
            # only began after START was pressed, so the offer window
            # looked completely frozen — the #1 "calibration doesn't
            # work / no animation" report. Guarded to run exactly once.
            if state.get("anim_started"):
                return
            state["anim_started"] = True
            _calib_tone([523, 659])
            _calib_speak("intro")
            try:
                win.after(60, _animate_tick)
            except Exception:
                pass

        def _launch():
            consent_box.pack_forget()
            try:
                sound_box.pack_forget()
            except Exception:
                pass
            later_btn.pack_forget()
            start_btn.pack_forget()
            intro.configure(text="Scanning your computer now — this usually takes a few seconds. "
                                 "Sonu will remember your apps and folders from this calibration.")
            detail.configure(text="Starting…")
            _begin_animation()

            def _cb(stage, frac):
                self._safe_ui(lambda: _set_stage(stage, frac))

            def _job():
                snap, err = None, None
                try:
                    if work_fn is not None:
                        snap = work_fn(_cb)
                    else:
                        from core.device.pc_calibrator import run_full_pc_calibration
                        snap = run_full_pc_calibration(progress_cb=_cb)
                except Exception as _e:
                    err = _e
                self._safe_ui(lambda: _finish(snap, err))

            threading.Thread(target=_job, daemon=True, name="pc-calibration-anim").start()

            # v3.2.8 watchdog: if a single blocking probe ever stalls
            # the worker past 45s, free the user with DONE — the scan
            # keeps running in background and still saves its
            # snapshot; the window must never trap anyone forever.
            def _calib_watchdog():
                if state.get("finished"):
                    return
                try:
                    if not win.winfo_exists():
                        return
                except Exception:
                    return
                try:
                    detail.configure(
                        text="Still scanning (large library) — Sonu keeps "
                             "scanning safely in the background and saves "
                             "everything automatically. Press DONE to close.")
                    done_btn.pack(side="right")
                except Exception:
                    pass

            try:
                win.after(45000, _calib_watchdog)
            except Exception:
                pass

        def _on_start():
            if not consent_var.get():
                _on_later()
                return
            try:
                import user_profile as _upc
                _upc.save_profile({"privacy_pc_inventory_enabled": True, "pc_inventory_declined": False})
                try:
                    from core.privacy import clear_privacy_cache
                    clear_privacy_cache()
                except Exception:
                    pass
            except Exception:
                pass
            _launch()

        def _on_later():
            try:
                import user_profile as _upc
                _upc.save_profile({"pc_inventory_declined": True})
            except Exception:
                pass
            _close()

        if offer_consent:
            consent_box.pack(anchor="w", pady=(2, 6))
            sound_box.pack(anchor="w", pady=(0, 6))
            later_btn.configure(command=_on_later)
            later_btn.pack(side="left")
            start_btn.configure(command=_on_start)
            start_btn.pack(side="right")
            detail.configure(text="Your permission is asked first — nothing is scanned until you press START.")
        else:
            _begin_animation()
            _launch()
        _begin_animation()
        done_btn.configure(command=_close)
        win.protocol("WM_DELETE_WINDOW", _close)
        win.lift()
        try:
            win.focus_force()
        except Exception:
            pass

    def _load_chat_style_cfg(self) -> dict:
        """Load allow-listed chat preferences without allowing user colors to override Rose."""
        raw = {}
        try:
            import user_profile as _up
            raw = _up._read_json(_up.PROFILE_PATH).get("chat_style", {})
        except Exception:
            pass
        cfg = normalize_chat_style(raw)
        # v2.9.5 smaller-text directive: profiles saved at the old
        # default size (10) migrate to 9 once; the in-app chat settings
        # can raise it again anytime.
        try:
            if int(cfg.get("font_size", 9)) == 10 and not (
                    raw.get("_small_text_v293")
                    if isinstance(raw, dict) else False):
                cfg["font_size"] = 9
        except Exception:
            pass
        return cfg

    def _save_chat_style_cfg(self) -> None:
        """Persist only the supported conversation-style controls in the user profile."""
        self._chat_style_cfg = normalize_chat_style(
            getattr(self, "_chat_style_cfg", CHAT_STYLE_DEFAULTS)
        )
        try:
            import user_profile as _up
            _up.save_profile({"chat_style": dict(self._chat_style_cfg)})
        except Exception:
            pass

    def _chat_palette(self) -> dict:
        """Resolve all chat surfaces from the fixed Rose theme palette."""
        return resolve_chat_palette(
            self.col, getattr(self, "_chat_style_cfg", CHAT_STYLE_DEFAULTS)
        )

    def _chat_timestamp(self) -> str:
        """Return the optional per-message timestamp suffix."""
        if not getattr(self, "_chat_style_cfg", {}).get("show_timestamps", True):
            return ""
        return f"  ·  {time.strftime('%I:%M %p').lstrip('0')}"

    def _chat_icon(self, name: str):
        """Return a speaker badge only when the user has left badges enabled."""
        if not getattr(self, "_chat_style_cfg", {}).get("show_icons", True):
            return None
        return getattr(self, "_chat_ui_icons", {}).get(name)

    def _build_chat_column(self):
        """Rose right column: customizable conversation header and transcript."""
        self._chat_style_cfg = self._load_chat_style_cfg()
        col = self.col
        chat_panel = col["panel"]
        chat_border = col["mid"]
        self.log_frame = tk.Frame(self.root, bg=chat_panel,
                                  highlightbackground=chat_border,
                                  highlightthickness=1)
        self._chat_head = tk.Frame(self.log_frame, bg=chat_panel)
        self._chat_head.pack(fill="x", padx=14, pady=(12, 7))
        title_row = tk.Frame(self._chat_head, bg=chat_panel)
        title_row.pack(fill="x")
        self._chat_title_row = title_row
        self._chat_title = tk.Label(
            title_row, text="Conversation", bg=chat_panel, fg=col["text"],
            font=("Segoe UI", 12, "bold"),
        )
        self._chat_title.pack(side="left")
        self._chat_status_label = tk.Label(
            title_row, text="● Offline", bg=chat_panel, fg=col["dim"],
            font=("Segoe UI", 8, "bold"), anchor="e",
        )
        self._chat_status_label.pack(side="right", padx=(8, 0))
        # Conversation Customization ("Aa") button removed 2026-12-30 by
        # user directive — the transcript uses fixed messenger-style bubbles.
        self._chat_style_button = None
        # Keep connection state compact on the title row and put readiness detail
        # on its own line. This avoids a long status string colliding with the title.
        self._chat_subtitle = tk.Label(
            self._chat_head, text="Microphone off · Mobile not linked",
            bg=chat_panel, fg=col["dim"], font=("Segoe UI", 8), anchor="w",
        )
        self._chat_subtitle.pack(fill="x", pady=(2, 0))
        self._chat_header_sep = tk.Frame(self.log_frame, bg=chat_border, height=1)
        self._chat_header_sep.pack(fill="x", padx=14, pady=(0, 1))

        self._chat_ui_icons = {}
        try:
            self._chat_ui_icons["plus"] = _icons.glyph_photo("plus", 15, col["text"], col["input"], master=self.root)
            self._chat_ui_icons["status"] = _icons.glyph_photo("\u2699", 13, col["pri"], col["input"], master=self.root)
            self._chat_ui_icons["dot_on"] = _icons.glyph_photo("dot_on", 13, col["green"], col["input"], master=self.root)
            self._chat_ui_icons["dot_off"] = _icons.glyph_photo("dot_off", 13, col["mutcol"], col["input"], master=self.root)
            self._chat_ui_icons["ai_badge"] = _icons.glyph_photo("ai_badge", 15, col["pri"], chat_panel, master=self.root)
            self._chat_ui_icons["user_badge"] = _icons.glyph_photo("user_badge", 15, col["acc"], chat_panel, master=self.root)
            self._chat_ui_icons["sys_badge"] = _icons.glyph_photo("sys_badge", 13, col["acc2"], chat_panel, master=self.root)
        except Exception:
            self._chat_ui_icons = {}

        chips = tk.Frame(self.log_frame, bg=chat_panel)
        chips.pack(fill="x", padx=14, pady=(7, 6))
        self._chat_chips = chips
        self._status_chip = tk.Button(
            chips, text=" System Status", image=self._chat_ui_icons.get("status"), compound="left",
            command=self._open_settings,
            bg=col["input"], fg=col["pri"], relief="flat", borderwidth=0,
            cursor="hand2", font=("Segoe UI", 8, "bold"), padx=9, pady=4,
            activebackground=col["mid"], activeforeground=col["text"],
            highlightthickness=1, highlightbackground=chat_border,
        )
        self._status_chip.pack(side="left", padx=(0, 6))
        self._agent_chip = tk.Button(
            chips, text=" PC AGENT ON", image=self._chat_ui_icons.get("dot_on"), compound="left",
            command=self._toggle_agent_chip,
            bg=col["input"], fg=col["green"], relief="flat", borderwidth=0,
            cursor="hand2", font=("Segoe UI", 8, "bold"), padx=9, pady=4,
            activebackground=col["mid"], activeforeground=col["text"],
            highlightthickness=1, highlightbackground=chat_border,
        )
        self._agent_chip.pack(side="left", padx=(0, 6))
        # v2.9.6 (user directive): NO Vision button/chip beside the
        # on/off controls. Vision is always ON (screen live feed by
        # default; see user_profile vision_live_source) and is governed
        # by the existing Settings -> Privacy consent + voice commands —
        # never by an extra top-bar pill.
        self._vision_chip = None
        self._new_chat_button = tk.Button(
            chips, text=" New Chat", image=self._chat_ui_icons.get("plus"), compound="left",
            command=self._on_new_chat,
            bg=col["input"], fg=col["text"], relief="flat", borderwidth=0,
            cursor="hand2", font=("Segoe UI", 8, "bold"), padx=9, pady=4,
            activebackground=col["mid"], activeforeground=col["text"],
            highlightthickness=1, highlightbackground=chat_border,
        )
        self._new_chat_button.pack(side="right")
        # ── Separate PC-actions feed (2026-12-30): computer actions are
        # shown here, ABOVE the conversation, and never mixed into chat. ──
        self._action_frame = tk.Frame(self.log_frame, bg=chat_panel)
        self._action_frame.pack(fill="x", padx=14, pady=(0, 6))
        tk.Label(self._action_frame, text="\u26a1 PC ACTIONS", bg=chat_panel,
                 fg=col["acc2"], font=("Segoe UI", 7, "bold")).pack(anchor="w")
        self._action_text = tk.Text(
            self._action_frame, fg=col["text"], bg=col["input"],
            insertbackground=col["text"], borderwidth=0, wrap="word",
            font=("Segoe UI", 8), height=3, padx=8, pady=4,
            highlightthickness=1, highlightbackground=chat_border,
        )
        self._action_text.pack(fill="x", pady=(3, 0))
        self._action_text.tag_config("act", foreground=col["acc2"],
                                     font=("Segoe UI", 8), spacing3=2)
        self._action_text.tag_config("act_dim", foreground=col["dim"],
                                     font=("Segoe UI", 8, "italic"))
        self._action_text.insert(tk.END, "No PC actions yet — actions Sonu takes on this computer will appear here.", "act_dim")
        self._action_text.configure(state="disabled")
        # ── Conversation: frame-based message bubbles (advanced layout) ──
        # Each message is a real widget column (header row + a bubble whose
        # Text is measured and sized to hug its text) inside a scrolling
        # canvas. The old single tk.Text could only paint tag backgrounds
        # across the full margin band — bubbles spanned the pane and left
        # huge empty colour blocks despite repeated fix attempts.
        self._chat_canvas = tk.Canvas(self.log_frame, bg=chat_panel,
                                      highlightthickness=0, borderwidth=0)
        self._chat_scroll = tk.Scrollbar(self.log_frame, orient="vertical",
                                         command=self._chat_canvas.yview)
        self._chat_canvas.configure(yscrollcommand=self._chat_scroll.set)
        self._chat_body = tk.Frame(self._chat_canvas, bg=chat_panel)
        self._chat_win = self._chat_canvas.create_window(
            (0, 0), window=self._chat_body, anchor="nw"
        )
        # No visible scrollbar beside the conversation (user directive
        # v2.9.5): mouse-wheel scrolling + auto-scroll on new messages
        # are all the navigation it needs. The Scrollbar widget remains
        # the canvas yscrollcommand sink but is deliberately never packed.
        self._chat_canvas.pack(side="left", fill="both", expand=True,
                               padx=(8, 8), pady=(0, 8))
        self._chat_body.bind("<Configure>", self._chat_on_body_configure)
        self._chat_canvas.bind("<Configure>", self._chat_on_canvas_configure)
        self._chat_canvas.bind_all("<MouseWheel>", self._chat_on_wheel)
        self._chat_canvas.bind_all("<Button-4>", self._chat_on_wheel)
        self._chat_canvas.bind_all("<Button-5>", self._chat_on_wheel)
        self._chat_records = []
        self._chat_stream_rec = None
        self._apply_chat_appearance()
        self._refresh_chat_status()
        self._seed_conversation()

    def _apply_chat_appearance(self):
        """Apply saved transcript styling while retaining the fixed Rose brand palette."""
        self._chat_style_cfg = normalize_chat_style(
            getattr(self, "_chat_style_cfg", CHAT_STYLE_DEFAULTS)
        )
        palette = self._chat_palette()
        cfg = self._chat_style_cfg
        metrics = chat_density_metrics(cfg)
        family = cfg["font_family"]
        size = cfg["font_size"]
        body_font = (family, size)
        header_font = (family, max(7, size - 2), "bold")
        panel = palette["panel"]
        try:
            self.log_frame.configure(
                bg=panel, highlightbackground=palette["border"], highlightthickness=1
            )
            for widget in (
                getattr(self, "_chat_head", None),
                getattr(self, "_chat_title_row", None),
                getattr(self, "_chat_chips", None),
            ):
                if widget is not None:
                    widget.configure(bg=panel)
            for widget in (
                getattr(self, "_chat_title", None),
                getattr(self, "_chat_subtitle", None),
                getattr(self, "_chat_status_label", None),
            ):
                if widget is not None:
                    widget.configure(bg=panel)
            if getattr(self, "_chat_subtitle", None) is not None:
                self._chat_subtitle.configure(fg=self.col["dim"])
            if getattr(self, "_chat_header_sep", None) is not None:
                self._chat_header_sep.configure(bg=palette["border"])
            for widget in (
                getattr(self, "_status_chip", None),
                getattr(self, "_agent_chip", None),
                getattr(self, "_new_chat_button", None),
                getattr(self, "_chat_style_button", None),
            ):
                if widget is not None:
                    widget.configure(
                        bg=palette["chip_bg"],
                        activebackground=palette["border"],
                        highlightbackground=palette["border"],
                    )
            style_button = getattr(self, "_chat_style_button", None)
            if style_button is not None:
                style_button.configure(fg=self.col["pri"], activeforeground=self.col["text"])
            # Frame-based bubbles: tint the canvas/body, drop cached
            # fonts, then rebuild every message with current styling.
            for _w in (getattr(self, "_chat_canvas", None),
                       getattr(self, "_chat_body", None)):
                if _w is not None:
                    _w.configure(bg=panel)
            self._chat_font_cache = {}
            self._chat_restyle_all()
        except Exception:
            pass

    def _open_chat_customizer(self):
        # Removed 2026-12-30 (user directive): the Conversation
        # Customization panel is retired — fixed messenger-style bubbles
        # are built in. No-op kept for stale references.
        return None

    def _refresh_chat_status(self):
        """Show concise connection state separately from mic/mobile readiness details."""
        label = getattr(self, "_chat_status_label", None)
        subtitle = getattr(self, "_chat_subtitle", None)
        if label is None and subtitle is None:
            return

        agent_on = bool(getattr(self, "_agent_power", True))
        connected = bool(getattr(self, "connected", False))
        if not agent_on:
            text, color = "● Agent Off", self.col["mutcol"]
            detail = "Voice session paused while PC Agent is off"
        elif getattr(self, "connecting", False):
            text, color = "● Connecting…", self.col["acc2"]
            detail = "Connecting to live voice session…"
        else:
            mic_ready = False
            try:
                from core.privacy import is_enabled
                mic_ready = bool(is_enabled("microphone")) and not bool(getattr(self, "muted", False))
            except Exception:
                mic_ready = False
            mobile_ready = bool(getattr(self, "_mobile_connected", False))
            text = "● Connected" if connected else "● Offline"
            color = self.col["green"] if connected else self.col["dim"]
            mic_state = "Microphone ready" if mic_ready else "Microphone off"
            mobile_state = "Mobile linked" if mobile_ready else "Mobile not linked"
            detail = f"{mic_state} · {mobile_state}"

        # 👁 Vision chip state + consent hint in the status detail line.
        _vsrc = "off"
        try:
            import user_profile as _up_v

            _vsrc = str(_up_v.get_profile().get("vision_live_source") or "screen").strip().lower()
        except Exception:
            _vsrc = "off"
        if _vsrc not in ("screen", "camera"):
            _vsrc = "off"
        # v2.9.6: no Vision chip to refresh (removed per user directive);
        # _vsrc still drives the privacy-blocked notice below.
        if agent_on and _vsrc != "off":
            try:
                from core.privacy import is_enabled as _pen

                _need = "screen" if _vsrc == "screen" else "camera"
                if not (_pen(_need) and _pen("cloud_vision")):
                    detail = (
                        f"{detail} · 👁 {_vsrc} blocked — enable {_need} + cloud vision in Settings"
                    )
            except Exception:
                pass

        # 🔊 Voice engine tag: Live while connected; otherwise the bundled
        # offline mouth languages that are ready (so the user can always
        # tell which voice engine is in use).
        try:
            from core.voice.voice_manager import get_offline_voice_manager

            _mouth = get_offline_voice_manager().available_speak_languages()
            _vready = [str(k).upper() for k, v in _mouth.items() if v]
        except Exception:
            _vready = []
        if connected:
            _vtag = "🔊 Voice: Live"
        elif _vready:
            _vtag = "🔊 Voice: Offline " + "/".join(_vready)
        else:
            _vtag = "🔊 Voice: text only"
        detail = f"{detail} · {_vtag}"

        try:
            if label is not None:
                label.configure(text=text, fg=color)
        except Exception:
            pass
        try:
            if subtitle is not None:
                subtitle.configure(text=detail)
        except Exception:
            pass

    # ── chat seeding / new chat / clean transcript (v2.5.4) ──

    def _seed_conversation(self):
        try:
            self._chat_clear_all()
            self._chat_add_record("ai", "SONU AI", self._welcome_line())
            self._seed_btn_icons = []
        except Exception:
            pass

    def _on_new_chat(self):
        try:
            self._seed_conversation()
        except Exception:
            pass

    def _use_suggestion(self, text):
        try:
            if text == "__voice__":
                self._toggle_mute()
                return
            if text == "__tools__":
                self._open_tools()
                return
            if text == "__provider__":
                self._open_settings()
                return
            self._ph_active = False
            self._input_text.delete("1.0", "end")
            self._input_text.insert("1.0", text)
            self._on_input_submit()
        except Exception:
            pass

    def _toggle_agent_chip(self):
        """PC AGENT chip = the live-agent master switch (ON ↔ OFF)."""
        if not callable(getattr(self, "on_agent_control", None)):
            # No live engine attached (preview) — mirror locally.
            self.set_agent_power(not self._agent_power)
            return
        if self._agent_power:
            self.on_agent_control("off")
        else:
            self.on_agent_control("on")

    def _build_topbar_controls(self):
        """Rose top-right controls: language <select> + Settings gear."""
        col = self.col
        self._lang_var = tk.StringVar(master=self.root, value="\u0939\u093f\u0928\u094d\u0926\u0940 \u25be")
        self._lang_menu = tk.OptionMenu(
            self.root, self._lang_var,
            "\u0939\u093f\u0928\u094d\u0926\u0940 \u25be",
            "English \u25be", "\u09ac\u09be\u0982\u09b2\u09be \u25be",
            command=self._on_lang_pick)
        self._lang_menu.configure(bg=col["input"], fg=col["text"],
                                  activebackground=col["pri"],
                                  activeforeground=col["bg"],
                                  relief="flat", borderwidth=0,
                                  indicatoron=False,
                                  highlightthickness=1,
                                  highlightbackground=col["mid"],
                                  font=("Segoe UI", 9), cursor="hand2",
                                  width=10, anchor="w", padx=10)
        # v1.5.2: original glyphs restored (\u2699 / \u26f6) — smooth.
        self._topbar_icons = {}
        try:
            self._topbar_icons["gear"] = _icons.glyph_photo(
                "\u2699", 16, col["text"], master=self.root)
            self._topbar_icons["expand"] = _icons.glyph_photo(
                "\u26f6", 16, col["text"], master=self.root)
        except Exception:
            self._topbar_icons = {}
        _gear_kw = dict(command=self._open_settings, bg=col["input"],
                        fg=col["text"], activebackground=col["pri"],
                        activeforeground=col["bg"], relief="flat",
                        borderwidth=0, highlightthickness=1,
                        highlightbackground=col["mid"], cursor="hand2")
        _fs_kw = dict(command=self._toggle_fullscreen, bg=col["input"],
                      fg=col["text"], activebackground=col["pri"],
                      activeforeground=col["bg"], relief="flat",
                      borderwidth=0, highlightthickness=1,
                      highlightbackground=col["mid"], cursor="hand2")
        if self._topbar_icons:
            self._settings_btn = tk.Button(self.root,
                                           image=self._topbar_icons["gear"],
                                           **_gear_kw)
            self._fs_btn = tk.Button(self.root,
                                     image=self._topbar_icons["expand"],
                                     **_fs_kw)
        else:
            self._settings_btn = tk.Button(self.root, text="\u2699",
                                           font=("Segoe UI", 13, "bold"),
                                           width=3, **_gear_kw)
            self._fs_btn = tk.Button(self.root, text="\u26f6",
                                     font=("Segoe UI", 13, "bold"),
                                     width=3, **_fs_kw)
        self._gpu_engine = None
        self._gpu_btn = tk.Button(
            self.root,
            text="\u2726 GPU 60FPS",
            command=self.launch_gpu_studio,
            bg=col["input"],
            fg=col["pri"],
            activebackground=col["pri"],
            activeforeground=col["bg"],
            relief="flat",
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=col["mid"],
            font=("Consolas", 8, "bold"),
            cursor="hand2",
        )

    def launch_gpu_studio(self):
        """Launch or focus the hardware-accelerated 60-120 FPS WebGL/Canvas2D
        GPU Studio companion window (Roadmap #2)."""
        try:
            from core.ui.gpu_engine import GPUStudioEngine
            if getattr(self, "_gpu_engine", None) is None:
                self._gpu_engine = GPUStudioEngine(self)
            res = self._gpu_engine.launch()
            if res.get("ok"):
                self.write_log(
                    f"SYS: GPU-Accelerated 60FPS Studio active ({res.get('engine', 'gpu')})."
                )
        except Exception as e:
            self.write_log(f"SYS: GPU Studio launch failed — {e}")

    def _on_lang_pick(self, label=None):
        label = (label or self._lang_var.get()).replace(" \u25be", "").strip()
        names = {"\u0939\u093f\u0928\u094d\u0926\u0940": "hi", "English": "en",
                 "\u09ac\u09be\u0982\u09b2\u09be": "bn"}
        lang = names.get(label, "hi")
        if lang == getattr(self, "_lang", "hi"):
            return
        self.write_log(f"SYS: Switching language \u2192 {lang}\u2026")
        if self.on_language_switch:
            threading.Thread(target=self.on_language_switch, args=(lang,),
                             daemon=True).start()

    def _open_settings(self, initial_tab: str = "general"):
        """Open a resizable, scrollable Settings workspace with maximize/full-screen controls."""
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self._open_settings, initial_tab)
            return
        col = self.col
        win = getattr(self, "_settings_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.deiconify()
                    win.lift()
                    if initial_tab in ("general", "telegram", "apps", "privacy") and hasattr(self, "_settings_switch_tab"):
                        self._settings_switch_tab(initial_tab)
                    return
            except Exception:
                pass
        win = tk.Toplevel(self.root)
        self._settings_win = win
        win.title("Sonu AI Agent \u2014 Settings")
        _apply_window_identity(win, win.title())
        win.configure(bg=col["bg"])
        win.resizable(True, True)
        screen_w = max(640, int(win.winfo_screenwidth()))
        screen_h = max(480, int(win.winfo_screenheight()))
        w = min(1400, max(1024, int(screen_w * 0.88)), screen_w - 32)
        h = min(900, max(720, int(screen_h * 0.88)), screen_h - 48)
        win.minsize(min(760, w), min(520, h))
        win.geometry(f"{w}x{h}+{max(12, (screen_w - w) // 2)}+{max(12, (screen_h - h) // 2)}")
        try:
            win.transient(self.root)
        except Exception:
            pass

        # Responsive Settings page; content tabs can scroll and the window can maximize/full-screen.
        head = tk.Frame(win, bg=col["bg"])
        head.pack(fill="x", padx=16, pady=(6, 1))
        tk.Label(head, text="SETTINGS", bg=col["bg"], fg=col["pri"],
                 font=("Consolas", 13, "bold")).pack(side="left")
        tk.Label(head, text="Your companion. Your rules.",
                 bg=col["bg"], fg=col["text"],
                 font=("Segoe UI", 11)).pack(side="left", padx=(12, 0))

        # Section tab switcher (General & AI | Apps | Telegram Bot) — zero height increase!
        tab_bar = tk.Frame(head, bg=col["bg"])
        tab_bar.pack(side="right")
        self._set_tab_general_btn = tk.Button(
            tab_bar, text="\u2699 General & AI",
            command=lambda: _switch_tab("general"),
            bg=col["pri"], fg="#120b14",
            activebackground=col["acc2"], activeforeground="#120b14",
            relief="flat", borderwidth=0, highlightthickness=1,
            highlightbackground=col["mid"], font=("Segoe UI", 8, "bold"),
            cursor="hand2", padx=10, pady=1)
        self._set_tab_general_btn.pack(side="left", padx=(0, 6))
        self._set_tab_apps_btn = tk.Button(
            tab_bar, text="\U0001f310 Apps",
            command=lambda: _switch_tab("apps"),
            bg=col["input"], fg=col["text"],
            activebackground=col["pri"], activeforeground="#120b14",
            relief="flat", borderwidth=0, highlightthickness=1,
            highlightbackground=col["mid"], font=("Segoe UI", 8, "bold"),
            cursor="hand2", padx=10, pady=1)
        self._set_tab_apps_btn.pack(side="left", padx=(0, 6))
        self._set_tab_tg_btn = tk.Button(
            tab_bar, text="\u2708 Telegram Bot",
            command=lambda: _switch_tab("telegram"),
            bg=col["input"], fg=col["text"],
            activebackground=col["pri"], activeforeground="#120b14",
            relief="flat", borderwidth=0, highlightthickness=1,
            highlightbackground=col["mid"], font=("Segoe UI", 8, "bold"),
            cursor="hand2", padx=10, pady=1)
        self._set_tab_tg_btn.pack(side="left", padx=(0, 6))
        self._set_tab_privacy_btn = tk.Button(
            tab_bar, text="\U0001f512 Privacy",
            command=lambda: _switch_tab("privacy"),
            bg=col["input"], fg=col["text"],
            activebackground=col["pri"], activeforeground="#120b14",
            relief="flat", borderwidth=0, highlightthickness=1,
            highlightbackground=col["mid"], font=("Segoe UI", 8, "bold"),
            cursor="hand2", padx=10, pady=1)
        self._set_tab_privacy_btn.pack(side="left")

        # Pack Close/Done footer FIRST (side="bottom") so buttons never clip
        drow = tk.Frame(win, bg=col["bg"])
        drow.pack(side="bottom", fill="x", padx=16, pady=(1, 4))
        tk.Button(drow, text="Close", command=win.destroy, bg=col["input"],
                  fg=col["text"], activebackground=col["pri"],
                  activeforeground=col["bg"], relief="flat", borderwidth=0,
                  highlightthickness=1, highlightbackground=col["mid"],
                  font=("Segoe UI", 9), cursor="hand2",
                  padx=16, pady=2).pack(side="left")
        tk.Button(drow, text="\U0001f310 Connected Apps",
                  command=lambda: _switch_tab("apps"),
                  bg=col["input"], fg=col["acc2"],
                  activebackground=col["pri"], activeforeground="#120b14",
                  relief="flat", borderwidth=0, highlightthickness=1,
                  highlightbackground=col["mid"], font=("Segoe UI", 8, "bold"),
                  cursor="hand2", padx=12, pady=2).pack(side="left", padx=(10, 0))
        tk.Button(drow, text="\u2708 Telegram Bot Setup",
                  command=lambda: _switch_tab("telegram"),
                  bg=col["input"], fg=col["acc2"],
                  activebackground=col["pri"], activeforeground="#120b14",
                  relief="flat", borderwidth=0, highlightthickness=1,
                  highlightbackground=col["mid"], font=("Segoe UI", 8, "bold"),
                  cursor="hand2", padx=12, pady=2).pack(side="left", padx=(8, 0))
        tk.Button(drow, text="\U0001f512 Privacy",
                  command=lambda: _switch_tab("privacy"),
                  bg=col["input"], fg=col["acc2"],
                  activebackground=col["pri"], activeforeground="#120b14",
                  relief="flat", borderwidth=0, highlightthickness=1,
                  highlightbackground=col["mid"], font=("Segoe UI", 8, "bold"),
                  cursor="hand2", padx=10, pady=2).pack(side="left", padx=(8, 0))
        tk.Button(drow, text="Done", command=win.destroy, bg=col["pri"],
                  fg="#120b14", activebackground=col["acc2"],
                  activeforeground="#120b14", relief="flat", borderwidth=0,
                  highlightthickness=1, highlightbackground=col["mid"],
                  font=("Segoe UI", 9, "bold"), cursor="hand2",
                  padx=18, pady=2).pack(side="right")

        view_controls = tk.Frame(drow, bg=col["bg"])
        view_controls.pack(side="right", padx=(0, 8))
        fullscreen_state = {"on": False, "geometry": "", "was_zoomed": False}

        def _toggle_settings_maximize():
            try:
                win.state("normal" if str(win.state()) == "zoomed" else "zoomed")
            except Exception:
                try:
                    win.attributes("-zoomed", not bool(win.attributes("-zoomed")))
                except Exception:
                    pass

        def _toggle_settings_fullscreen():
            try:
                if fullscreen_state["on"]:
                    win.attributes("-fullscreen", False)
                    if fullscreen_state["was_zoomed"]:
                        win.state("zoomed")
                    elif fullscreen_state["geometry"]:
                        win.geometry(fullscreen_state["geometry"])
                    fullscreen_state["on"] = False
                    fullscreen_btn.configure(text="⛶ Full screen")
                else:
                    fullscreen_state["geometry"] = win.geometry()
                    fullscreen_state["was_zoomed"] = str(win.state()) == "zoomed"
                    win.attributes("-fullscreen", True)
                    fullscreen_state["on"] = True
                    fullscreen_btn.configure(text="↙ Exit full screen")
            except Exception:
                pass

        def _settings_escape(_event=None):
            if fullscreen_state["on"]:
                _toggle_settings_fullscreen()
                return "break"
            return None

        tk.Button(view_controls, text="□ Maximize / restore",
                  command=_toggle_settings_maximize, bg=col["input"],
                  fg=col["text"], activebackground=col["pri"],
                  activeforeground=col["bg"], relief="flat", borderwidth=0,
                  highlightthickness=1, highlightbackground=col["mid"],
                  font=("Segoe UI", 8, "bold"), cursor="hand2",
                  padx=9, pady=2).pack(side="left", padx=(0, 5))
        fullscreen_btn = tk.Button(view_controls, text="⛶ Full screen",
                  command=_toggle_settings_fullscreen, bg=col["input"],
                  fg=col["text"], activebackground=col["pri"],
                  activeforeground=col["bg"], relief="flat", borderwidth=0,
                  highlightthickness=1, highlightbackground=col["mid"],
                  font=("Segoe UI", 8, "bold"), cursor="hand2",
                  padx=9, pady=2)
        fullscreen_btn.pack(side="left")
        win.bind("<Escape>", _settings_escape, add="+")

        body = tk.Frame(win, bg=col["bg"])
        body.pack(fill="both", expand=True)

        def _scrollable_tab_content():
            shell = tk.Frame(body, bg=col["bg"])
            shell.pack(fill="both", expand=True)
            canvas = tk.Canvas(shell, bg=col["bg"], highlightthickness=0, borderwidth=0)
            vbar = tk.Scrollbar(shell, orient="vertical", command=canvas.yview)
            content = tk.Frame(canvas, bg=col["bg"])
            window_id = canvas.create_window((0, 0), window=content, anchor="nw")
            canvas.configure(yscrollcommand=vbar.set)
            canvas.pack(side="left", fill="both", expand=True)
            vbar.pack(side="right", fill="y")

            def _sync_scroll(_event=None):
                try:
                    canvas.configure(scrollregion=canvas.bbox("all"))
                except Exception:
                    pass

            def _sync_width(event):
                try:
                    canvas.itemconfigure(window_id, width=event.width)
                except Exception:
                    pass

            def _wheel(event):
                try:
                    if getattr(event, "num", None) == 4:
                        delta = -1
                    elif getattr(event, "num", None) == 5:
                        delta = 1
                    else:
                        delta = -int(float(getattr(event, "delta", 0)) / 120)
                        if delta == 0 and getattr(event, "delta", 0):
                            delta = -1 if event.delta > 0 else 1
                    canvas.yview_scroll(delta, "units")
                    return "break"
                except Exception:
                    return None

            scroll_tag = f"SonuSettingsScroll{id(canvas)}"
            for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                canvas.bind_class(scroll_tag, sequence, _wheel)

            def _tag_descendants(widget):
                try:
                    tags = widget.bindtags()
                    if scroll_tag not in tags:
                        widget.bindtags((scroll_tag, *tags))
                    for child in widget.winfo_children():
                        _tag_descendants(child)
                except Exception:
                    pass

            def _cleanup(event):
                if event.widget is canvas:
                    for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                        try:
                            canvas.unbind_class(scroll_tag, sequence)
                        except Exception:
                            pass

            content.bind("<Configure>", _sync_scroll)
            canvas.bind("<Configure>", _sync_width)
            canvas.bind("<Destroy>", _cleanup, add="+")
            return content, _tag_descendants

        def _switch_tab(tab_name: str):
            for ch in body.winfo_children():
                ch.destroy()
            tname = tab_name if tab_name in ("general", "telegram", "apps", "privacy") else "general"
            self._settings_active_tab = tname
            for btn, bkey in (
                (self._set_tab_general_btn, "general"),
                (self._set_tab_apps_btn, "apps"),
                (self._set_tab_tg_btn, "telegram"),
                (self._set_tab_privacy_btn, "privacy"),
            ):
                on = (tname == bkey)
                btn.configure(
                    bg=col["pri"] if on else col["input"],
                    fg="#120b14" if on else col["text"],
                )
            if tname == "apps":
                self._build_settings_apps_tab(body)
            else:
                tab_content, tag_scroll_widgets = _scrollable_tab_content()
                if tname == "telegram":
                    self._build_settings_telegram_tab(tab_content)
                elif tname == "privacy":
                    self._build_settings_privacy_tab(tab_content)
                else:
                    _build_general_tab(tab_content)
                tag_scroll_widgets(tab_content)

        self._settings_switch_tab = _switch_tab

        def _build_general_tab(tab_body):
            tab_body.columnconfigure(0, weight=1, uniform="scol")
            tab_body.columnconfigure(1, weight=1, uniform="scol")
            tab_body.rowconfigure(0, weight=1)
            left_col = tk.Frame(tab_body, bg=col["bg"])
            left_col.grid(row=0, column=0, sticky="nsew", padx=(16, 7))
            right_col = tk.Frame(tab_body, bg=col["bg"])
            right_col.grid(row=0, column=1, sticky="nsew", padx=(7, 16))
            self._populate_general_settings(left_col, right_col)

        _switch_tab(initial_tab if initial_tab in ("general", "telegram", "apps", "privacy") else "general")

    def _open_application_logs(self):
        """Open the per-user log directory and print its path into the transcript."""
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self._open_application_logs)
            return
        log_dir = get_log_dir(create=True)
        try:
            if sys.platform == "win32" and callable(getattr(os, "startfile", None)):
                os.startfile(str(log_dir))
            else:
                import subprocess
                opener = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen(
                    [opener, str(log_dir)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            self.write_log(f"SYS: Opened application logs: {log_dir}")
        except Exception as exc:
            # The printed path remains actionable even on minimal desktop images
            # that do not ship a file manager command.
            self.write_log(f"SYS: Application log folder: {log_dir} (auto-open failed: {exc})")

    def _populate_general_settings(self, left_col, right_col):
        col = self.col
        inner = left_col            # sections 1-4 build into the left column

        # ── Intelligence: Gemini API key ──────────────────────────────────
        sec = tk.Frame(inner, bg=col["panel"], highlightbackground=col["mid"],
                       highlightthickness=1)
        sec.pack(fill="x", pady=(2, 2))
        tk.Label(sec, text="1 \u00b7 Gemini API key",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(
            anchor="w", padx=14, pady=(4, 1))
        tk.Label(sec,
                 text="Free key: aistudio.google.com/apikey",
                 bg=col["panel"], fg=col["dim"], font=("Segoe UI", 9),
                 wraplength=400, justify="left").pack(anchor="w", padx=14)
        self._set_api_entry = tk.Entry(
            sec, show="*", font=("Consolas", 10), bg=col["input"],
            fg=col["text"], insertbackground=col["text"], borderwidth=0,
            highlightthickness=1, highlightbackground=col["inp_border"],
            highlightcolor=col["pri"])
        self._set_api_entry.pack(fill="x", padx=14, pady=(3, 2), ipady=3)
        # ── Gemini text model: dropdown of FREE Gemini models ────────────
        # Text/agent work only — the voice session model stays fixed so
        # picking a different model can never break sound/voice.
        try:
            from providers import (GEMINI_TEXT_MODELS as _GT_MODELS,
                                   load_config as _gcfg)
        except Exception:
            _GT_MODELS = ("gemini-3.8-flash", "gemini-3.6-flash",
                          "gemini-3.5-flash-lite", "gemini-3.1-flash-lite")
            _gcfg = None
        mrowA = tk.Frame(sec, bg=col["panel"])
        mrowA.pack(fill="x", padx=14, pady=(0, 2))
        tk.Label(mrowA, text="Model", bg=col["panel"], fg=col["dim"],
                 font=("Segoe UI", 9)).pack(side="left")
        _gmodels = list(_GT_MODELS)
        _gcur = _GT_MODELS[0]
        try:
            if _gcfg is not None:
                _gcur = _gcfg().get("gemini_text_model") or _GT_MODELS[0]
                if _gcur and _gcur not in _gmodels:
                    _gmodels.insert(0, _gcur)
        except Exception:
            pass
        self._gemini_model_var = tk.StringVar(master=self.root, value=_gcur)
        self._gemini_model_menu = tk.OptionMenu(
            mrowA, self._gemini_model_var, *_gmodels,
            command=self._settings_pick_gemini_model)
        self._gemini_model_menu.configure(
            bg=col["input"], fg=col["text"], activebackground=col["pri"],
            activeforeground=col["bg"], relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["inp_border"],
            font=("Consolas", 9), cursor="hand2")
        self._gemini_model_menu.pack(side="left", padx=(6, 0), fill="x",
                                     expand=True, ipady=1)
        try:
            self._gemini_model_menu["menu"].configure(
                bg=col["input"], fg=col["text"],
                activebackground=col["pri"], activeforeground=col["bg"],
                font=("Consolas", 9))
        except Exception:
            pass
        row = tk.Frame(sec, bg=col["panel"])
        row.pack(fill="x", padx=14, pady=(1, 4))
        tk.Button(row, text="SAVE KEY", command=self._settings_save_api,
                  bg=col["bg"], fg=col["pri"], activebackground=col["pri"],
                  activeforeground=col["bg"], relief="flat", borderwidth=0,
                  font=("Segoe UI", 9, "bold"), cursor="hand2",
                  padx=10, pady=3).pack(side="left")
        tk.Button(row, text="Gemini \u2197",
                  command=lambda: self._open_url(
                      "https://aistudio.google.com/apikey"),
                  bg=col["input"], fg=col["text"],
                  activebackground=col["pri"], activeforeground=col["bg"],
                  relief="flat", borderwidth=0, highlightthickness=1,
                  highlightbackground=col["mid"],
                  font=("Segoe UI", 9), cursor="hand2",
                  padx=10, pady=3).pack(side="left", padx=(8, 0))
        self._api_status = tk.Label(row, text="", bg=col["panel"],
                                    fg=col["green"], font=("Segoe UI", 9))
        self._api_status.pack(side="left", padx=10)
        try:
            if self._api_keys_exist():
                _lock_note = ""
                try:
                    # v1.5.6 (Phase-A): show that keys are DPAPI-encrypted.
                    from core.security import keyring as _kr
                    if _kr.file_is_secured(API_FILE):
                        _lock_note = " \U0001F512 DPAPI"
                except Exception:
                    pass
                self._api_status.configure(
                    text="\u2713 key saved \u2014 type to replace"
                         + _lock_note,
                    fg=col["green"])
        except Exception:
            pass

        # ── Agent brain: Google (default) / Groq ─────────────────────────
        # Dual-provider router: voice+vision always Google; Groq only
        # handles plan + heavy agent text when enabled. Default OFF.
        secB = tk.Frame(inner, bg=col["panel"], highlightbackground=col["mid"],
                        highlightthickness=1)
        secB.pack(fill="x", pady=2)
        tk.Label(secB, text="2 \u00b7 Agent brain (dual API)",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(
            anchor="w", padx=14, pady=(4, 1))
        tk.Label(secB,
                 text="Voice/vision: Google \u00b7 Heavy text: Groq",
                 bg=col["panel"], fg=col["dim"], font=("Segoe UI", 9),
                 wraplength=400, justify="left").pack(anchor="w", padx=14)
        brow = tk.Frame(secB, bg=col["panel"])
        brow.pack(fill="x", padx=14, pady=(3, 2))
        self._brain_var = tk.StringVar(master=self.root, value="google")
        try:
            from providers import load_config as _pcfg
            _pc = _pcfg()
            self._brain_var = tk.StringVar(
                master=self.root, value=_pc.get("agent_brain", "google"))
        except Exception:
            pass
        tk.Radiobutton(brow, text="Google (default)", borderwidth=0, highlightthickness=0,
                       variable=self._brain_var, value="google",
                       bg=col["panel"], fg=col["text"], selectcolor=col["input"],
                       activebackground=col["panel"], activeforeground=col["text"],
                       font=("Segoe UI", 9), cursor="hand2",
                       command=self._settings_pick_brain).pack(side="left")
        tk.Radiobutton(brow, text="Groq", borderwidth=0, highlightthickness=0,
                       variable=self._brain_var, value="groq",
                       bg=col["panel"], fg=col["text"], selectcolor=col["input"],
                       activebackground=col["panel"], activeforeground=col["text"],
                       font=("Segoe UI", 9), cursor="hand2",
                       command=self._settings_pick_brain).pack(side="left", padx=(12, 0))
        self._brain_status = tk.Label(brow, text="", bg=col["panel"],
                                      fg=col["green"], font=("Segoe UI", 9))
        self._brain_status.pack(side="right")
        # Groq key + model row
        # v1.5.1: key + model share one row — keeps the 900×600 page
        # free of any scroll/clipping.
        grow = tk.Frame(secB, bg=col["panel"])
        grow.pack(fill="x", padx=14, pady=(3, 2))
        self._grok_key_entry = tk.Entry(
            grow, show="*", font=("Consolas", 10), bg=col["input"],
            fg=col["text"], insertbackground=col["text"], borderwidth=0,
            highlightthickness=1, highlightbackground=col["inp_border"],
            highlightcolor=col["pri"])
        self._grok_key_entry.pack(side="left", fill="x", expand=True,
                                  ipady=2)
        mrow = grow
        tk.Label(mrow, text="Model", bg=col["panel"], fg=col["dim"],
                 font=("Segoe UI", 9)).pack(side="left", padx=(10, 0))
        # Free-model dropdown (Groq catalog 2026-12).  Retired ids such as
        # llama-3.3-70b-versatile are migrated to current free replacements
        # by providers.load_config() before they reach this list.
        try:
            from providers import GROQ_MODELS as _GQ_MODELS, migrate_groq_model
        except Exception:
            _GQ_MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b",
                          "qwen/qwen3.8-27b")
            def migrate_groq_model(m): return m
        self._grok_model_var = tk.StringVar(master=self.root, value=_GQ_MODELS[0])
        _gqcur = _GQ_MODELS[0]
        try:
            _pc2 = _pcfg()
            if _pc2.get("groq_api_key"):
                self._grok_key_entry.insert(0, _pc2["groq_api_key"])
            _gqcur = migrate_groq_model(
                _pc2.get("groq_model") or _GQ_MODELS[0])
            if _gqcur and _gqcur not in _GQ_MODELS:
                self._grok_model_custom = _gqcur
        except Exception:
            pass
        _gqlist = list(_GQ_MODELS)
        _gqcur = migrate_groq_model(_gqcur)
        if _gqcur and _gqcur not in _gqlist:
            _gqlist.insert(0, _gqcur)   # custom saved model stays pickable
        self._grok_model_var.set(_gqcur or _GQ_MODELS[0])
        self._grok_model_menu = tk.OptionMenu(
            mrow, self._grok_model_var, *_gqlist)
        self._grok_model_menu.configure(
            bg=col["input"], fg=col["text"], activebackground=col["pri"],
            activeforeground=col["bg"], relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["inp_border"],
            font=("Consolas", 9), cursor="hand2")
        self._grok_model_menu.pack(side="left", padx=(6, 0), ipady=1)
        try:
            self._grok_model_menu["menu"].configure(
                bg=col["input"], fg=col["text"],
                activebackground=col["pri"], activeforeground=col["bg"],
                font=("Consolas", 9))
        except Exception:
            pass
        try:
            if _pc2.get("groq_api_key"):
                self._brain_status.configure(
                    text="\u2713 Groq key saved", fg=col["green"])
            else:
                self._brain_status.configure(
                    text="key required for Groq", fg=col["dim"])
        except Exception:
            pass
        brow2 = tk.Frame(secB, bg=col["panel"])
        brow2.pack(fill="x", padx=14, pady=(1, 3))
        tk.Button(brow2, text="SAVE GROQ", command=self._settings_save_grok,
                  bg=col["bg"], fg=col["pri"], activebackground=col["pri"],
                  activeforeground=col["bg"], relief="flat", borderwidth=0,
                  font=("Segoe UI", 9, "bold"), cursor="hand2",
                  padx=10, pady=1).pack(side="left")
        tk.Button(brow2, text="Groq \u2197",
                  command=lambda: self._open_url("https://console.groq.com/keys"),
                  bg=col["input"], fg=col["text"], activebackground=col["pri"],
                  activeforeground=col["bg"], relief="flat", borderwidth=0,
                  highlightthickness=1, highlightbackground=col["mid"],
                  font=("Segoe UI", 9), cursor="hand2",
                  padx=10, pady=1).pack(side="left", padx=(8, 0))

        # ── Language ──────────────────────────────────────────────────────
        sec2 = tk.Frame(inner, bg=col["panel"], highlightbackground=col["mid"],
                        highlightthickness=1)
        sec2.pack(fill="x", pady=1)
        tk.Label(sec2, text="3 \u00b7 Conversation language", bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(
            anchor="w", padx=14, pady=(2, 1))
        lrow = tk.Frame(sec2, bg=col["panel"])
        lrow.pack(fill="x", padx=14, pady=(0, 4))
        disp = {"hi": "\u0939\u093f\u0928\u094d\u0926\u0940",
                "en": "English", "bn": "\u09ac\u09be\u0982\u09b2\u09be"}
        try:
          for code in ("hi", "en", "bn"):
            b = tk.Button(
                lrow, text=disp[code], relief="flat", borderwidth=0,
                cursor="hand2", font=("Segoe UI", 9, "bold"),
                bg=col["pri"] if code == self._lang else col["input"],
                fg=col["bg"] if code == self._lang else col["text"],
                activebackground=col["pri"], activeforeground=col["bg"],
                highlightthickness=1, highlightbackground=col["mid"],
                padx=10, pady=2,
                command=lambda c=code, d=disp[code]: self._settings_pick_lang(c, d))
            b.pack(side="left", padx=(0, 6))
        except Exception as _e:
            print(f"[SONUAI] ⚠️ settings language row: {_e}")


        # ── Companion ─────────────────────────────────────────────────────
        sec3 = tk.Frame(right_col, bg=col["panel"],
                        highlightbackground=col["mid"],
                        highlightthickness=1)
        sec3.pack(fill="x", pady=2)
        s3h = tk.Frame(sec3, bg=col["panel"])
        s3h.pack(fill="x", padx=14, pady=(5, 3))
        tk.Label(s3h, text="4 \u00b7 Companion", bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(side="left")
        tk.Label(s3h, text="Separate memory per companion", bg=col["panel"],
                 fg=col["dim"], font=("Segoe UI", 9)).pack(side="right")
        crow = tk.Frame(sec3, bg=col["panel"])
        crow.pack(fill="x", padx=14, pady=(0, 2))
        crow2 = tk.Frame(sec3, bg=col["panel"])
        crow2.pack(fill="x", padx=14, pady=(0, 2))
        try:
          emojis = {"bestfriend": ("\U0001f49b", "Best Friend"),
                  "girlfriend": ("\U0001f497", "Girlfriend"),
                  "daughter": ("\U0001f33f", "Daughter"),
                  "sister": ("\U0001f30a", "Sister")}
          subs = {"bestfriend": "Zephyr \u00b7 crazy_friend",
                "girlfriend": "Zephyr \u00b7 romantic",
                "daughter": "Zephyr \u00b7 gentle \u00b7 age guard <13",
                "sister": "Zephyr \u00b7 friendly"}
          for _i, cid in enumerate(("bestfriend", "girlfriend",
                                    "daughter", "sister")):
              sel = (cid == getattr(self, "character_id", ""))
              _emo, _nm = emojis[cid]
              _row = crow if _i < 2 else crow2
              _b = tk.Frame(_row, bg=col["pri"] if sel else col["input"],
                            highlightbackground=col["mid"], highlightthickness=1,
                            cursor="hand2")
              tk.Label(_b, text=f"{_emo} {_nm}",
                       bg=col["pri"] if sel else col["input"],
                       fg=col["bg"] if sel else col["text"],
                       font=("Segoe UI", 9, "bold")).pack(
                  anchor="w", padx=7, pady=(5, 0))
              tk.Label(_b, text=subs[cid],
                       bg=col["pri"] if sel else col["input"],
                       fg=col["dim"] if not sel else col["bg"],
                       font=("Segoe UI", 9)).pack(
                  anchor="w", padx=7, pady=(0, 5))
              _b.bind("<Button-1>",
                      lambda e, c=cid: self._deck_command(f"__char_{c}__"))
              for _ch in _b.winfo_children():
                  _ch.bind("<Button-1>",
                           lambda e, c=cid: self._deck_command(f"__char_{c}__"))
              _b.pack(side="left", padx=(0, 5))
        except Exception as _e:
            print(f"[SONUAI] ⚠️ settings companion row: {_e}")

        # ── Project AI provider (project work ONLY) ──────────────────────
        # Dual simultaneous configuration: OpenRouter + FreeLLMAPI both stay
        # configured & active simultaneously with automatic failover!
        secP = tk.Frame(right_col, bg=col["panel"],
                        highlightbackground=col["mid"],
                        highlightthickness=1)
        secP.pack(fill="x", pady=1)
        phead = tk.Frame(secP, bg=col["panel"])
        phead.pack(fill="x", padx=12, pady=(3, 1))
        tk.Label(phead, text="5 \u00b7 Project AI provider",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(side="left")
        tk.Label(phead, text="Dual Active Failover",
                 bg=col["panel"], fg=col["dim"],
                 font=("Segoe UI", 9)).pack(side="right")

        try:
            import projects as _pmods
            _dcfg = _pmods.load_dual_provider_config()
            _or_free = list(_pmods.OPENROUTER_FREE_MODELS)
            _or_default = _pmods.OPENROUTER_DEFAULT_FREE
            _fl_models = list(getattr(_pmods, "FREELLMAPI_MODELS", ["auto", "auto:fast"]))
        except Exception:
            _pmods = None
            _dcfg = {}
            _or_free = ["nvidia/nemotron-3-ultra-253b-v1:free", "qwen/qwen3-coder-480b-a35b:free"]
            _or_default = _or_free[0]
            _fl_models = ["auto", "auto:fast"]
        self._proj_free_models = _or_free

        try:
            import tkinter.ttk as _ttk
        except Exception:
            _ttk = None
        if _ttk is not None:
            style = _ttk.Style()
            try:
                style.configure("Rose.TCombobox", fieldbackground=col["input"],
                                background=col["panel"], foreground=col["text"],
                                arrowcolor=col["pri"], bordercolor=col["inp_border"])
                style.map("Rose.TCombobox",
                          fieldbackground=[("readonly", col["input"])],
                          selectbackground=[("readonly", col["input"])],
                          foreground=[("readonly", col["text"])],
                          selectforeground=[("readonly", col["text"])])
            except Exception:
                pass

        # Row 1: OpenRouter (primary) — Key + Model + Test (pack right button BEFORE expand=True!)
        or_r = tk.Frame(secP, bg=col["panel"])
        or_r.pack(fill="x", padx=10, pady=1)
        self._or_enabled_var = tk.BooleanVar(
            master=self.root, value=bool(_dcfg.get("openrouter_enabled", True))
        )
        tk.Checkbutton(
            or_r, text="OpenRouter (primary)", variable=self._or_enabled_var,
            borderwidth=0, highlightthickness=0, bg=col["panel"], fg=col["pri"],
            selectcolor=col["input"], activebackground=col["panel"],
            activeforeground=col["pri"], font=("Segoe UI", 9),
        ).pack(side="left")
        _or_test_btn = tk.Button(
            or_r, text="\u26a1",
            bg=col["input"], fg=col["acc2"], relief="flat", borderwidth=0,
            cursor="hand2", highlightthickness=1, highlightbackground=col["mid"],
            font=("Consolas", 8, "bold"), padx=5, pady=0,
        )
        _or_test_btn.pack(side="right")
        self._set_or_key = tk.Entry(
            or_r, show="\u2022", font=("Consolas", 8), bg=col["input"],
            fg=col["text"], insertbackground=col["text"], borderwidth=0,
            width=9, highlightthickness=1,
            highlightbackground=col["inp_border"], highlightcolor=col["pri"])
        self._set_or_key.insert(0, str(_dcfg.get("openrouter_api_key") or ""))
        self._set_or_key.pack(side="left", padx=(4, 4), ipady=0)
        self._set_proj_key = self._set_or_key
        if _ttk is not None:
            self._set_or_model = _ttk.Combobox(
                or_r, values=_or_free, width=10,
                style="Rose.TCombobox", font=("Consolas", 8))
            self._set_or_model.set(str(_dcfg.get("openrouter_model") or _or_default))
        else:
            self._set_or_model = tk.Entry(
                or_r, font=("Consolas", 8), bg=col["input"], fg=col["text"],
                insertbackground=col["text"], borderwidth=0, width=10,
                highlightthickness=1, highlightbackground=col["inp_border"])
            self._set_or_model.insert(0, str(_dcfg.get("openrouter_model") or _or_default))
        self._set_or_model.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._set_proj_model = self._set_or_model

        # Row 2: FreeLLMAPI (auto-failover) — Key + Model + URL + Test
        fl_r = tk.Frame(secP, bg=col["panel"])
        fl_r.pack(fill="x", padx=10, pady=1)
        self._fl_enabled_var = tk.BooleanVar(
            master=self.root, value=bool(_dcfg.get("freellmapi_enabled", True))
        )
        tk.Checkbutton(
            fl_r, text="FreeLLMAPI", variable=self._fl_enabled_var,
            borderwidth=0, highlightthickness=0, bg=col["panel"], fg=col["acc2"],
            selectcolor=col["input"], activebackground=col["panel"],
            activeforeground=col["acc2"], font=("Segoe UI", 9),
        ).pack(side="left")
        _fl_test_btn = tk.Button(
            fl_r, text="\u26a1",
            bg=col["input"], fg=col["acc2"], relief="flat", borderwidth=0,
            cursor="hand2", highlightthickness=1, highlightbackground=col["mid"],
            font=("Consolas", 8, "bold"), padx=5, pady=0,
        )
        _fl_test_btn.pack(side="right")
        self._set_fl_key = tk.Entry(
            fl_r, show="\u2022", font=("Consolas", 8), bg=col["input"],
            fg=col["text"], insertbackground=col["text"], borderwidth=0,
            width=7, highlightthickness=1,
            highlightbackground=col["inp_border"], highlightcolor=col["pri"])
        self._set_fl_key.insert(0, str(_dcfg.get("freellmapi_api_key") or ""))
        self._set_fl_key.pack(side="left", padx=(4, 4), ipady=0)
        if _ttk is not None:
            self._set_fl_model = _ttk.Combobox(
                fl_r, values=_fl_models, width=6,
                style="Rose.TCombobox", font=("Consolas", 8))
            self._set_fl_model.set(str(_dcfg.get("freellmapi_model") or "auto"))
        else:
            self._set_fl_model = tk.Entry(
                fl_r, font=("Consolas", 8), bg=col["input"], fg=col["text"],
                insertbackground=col["text"], borderwidth=0, width=6,
                highlightthickness=1, highlightbackground=col["inp_border"])
            self._set_fl_model.insert(0, str(_dcfg.get("freellmapi_model") or "auto"))
        self._set_fl_model.pack(side="left", padx=(0, 4))
        self._set_fl_base = tk.Entry(
            fl_r, font=("Consolas", 8), bg=col["input"],
            fg=col["text"], insertbackground=col["text"], borderwidth=0,
            width=12, highlightthickness=1,
            highlightbackground=col["inp_border"], highlightcolor=col["pri"])
        self._set_fl_base.insert(
            0, str(_dcfg.get("freellmapi_base_url") or "http://127.0.0.1:31415/v1"))
        self._set_fl_base.pack(side="left", fill="x", expand=True, padx=(0, 4), ipady=0)
        self._set_proj_base = self._set_fl_base

        _prio_init = str(_dcfg.get("priority") or "openrouter_first")
        self._proj_prio_var = tk.StringVar(
            master=self.root,
            value="FreeLLM\u2192OR" if _prio_init == "freellmapi_first" else "OR\u2192FreeLLM",
        )

        def _collect_dual_payload() -> dict:
            try:
                or_m = self._set_or_model.get().strip()
            except Exception:
                or_m = _or_default
            try:
                fl_m = self._set_fl_model.get().strip()
            except Exception:
                fl_m = "auto"
            prio_raw = self._proj_prio_var.get()
            prio_key = "freellmapi_first" if prio_raw.startswith("FreeLLM") else "openrouter_first"
            return {
                "priority": prio_key,
                "openrouter_enabled": bool(self._or_enabled_var.get()),
                "openrouter_api_key": self._set_or_key.get().strip(),
                "openrouter_base_url": str(_dcfg.get("openrouter_base_url") or "https://openrouter.ai/api/v1"),
                "openrouter_model": or_m or _or_default,
                "freellmapi_enabled": bool(self._fl_enabled_var.get()),
                "freellmapi_api_key": self._set_fl_key.get().strip(),
                "freellmapi_base_url": self._set_fl_base.get().strip() or "http://127.0.0.1:31415/v1",
                "freellmapi_model": fl_m or "auto",
            }

        def _save_proj_provider():
            payload = _collect_dual_payload()
            try:
                import projects as _pm_save
                _pm_save.save_dual_provider_config(payload)
                if _pstat_lbl.winfo_exists():
                    _pstat_lbl.configure(text="\u2713 Both active", fg=col["green"])
                self.write_log(
                    "SYS: Dual Project AI providers saved (OpenRouter + FreeLLMAPI simultaneous failover active)."
                )
            except Exception as exc:
                if _pstat_lbl.winfo_exists():
                    _pstat_lbl.configure(text=f"Err: {str(exc)[:18]}", fg=col["red"])

        def _test_proj_provider(which_prov: str = "openrouter"):
            payload = _collect_dual_payload()
            if which_prov == "openrouter":
                key_v = payload["openrouter_api_key"]
                base_v = payload["openrouter_base_url"]
                mod_v = payload["openrouter_model"]
            else:
                key_v = payload["freellmapi_api_key"]
                base_v = payload["freellmapi_base_url"]
                mod_v = payload["freellmapi_model"]
            if _pstat_lbl.winfo_exists():
                _pstat_lbl.configure(text=f"\u23f3 {which_prov}\u2026", fg=col["acc2"])

            def _twork():
                resolved_b = ""
                try:
                    import projects as _pm_test
                    res = _pm_test.test_project_provider_connection(
                        provider=which_prov, api_key=key_v, base_url=base_v, model=mod_v
                    )
                    ok, msg = bool(res[0]), str(res[1])
                    resolved_b = str(res[2]) if len(res) > 2 else ""
                except Exception as exc:
                    ok, msg = False, str(exc)

                def _show():
                    if ok and which_prov == "freellmapi" and resolved_b and self._set_fl_base.winfo_exists():
                        cur_b = self._set_fl_base.get().strip().rstrip("/")
                        if resolved_b.rstrip("/") != cur_b:
                            self._set_fl_base.delete(0, "end")
                            self._set_fl_base.insert(0, resolved_b)
                    if _pstat_lbl.winfo_exists():
                        short = msg if len(msg) <= 24 else (msg[:23] + "\u2026")
                        _pstat_lbl.configure(
                            text=short,
                            fg=col["green"] if ok else col["red"],
                        )
                    self.write_log(f"SYS: Project provider test ({which_prov}): {msg}")
                self._safe_ui(_show)

            threading.Thread(target=_twork, daemon=True).start()

        _or_test_btn.configure(command=lambda: _test_proj_provider("openrouter"))
        _fl_test_btn.configure(command=lambda: _test_proj_provider("freellmapi"))

        psave_row = tk.Frame(secP, bg=col["panel"])
        psave_row.pack(fill="x", padx=10, pady=(1, 3))
        tk.Button(psave_row, text="\u2713 Save project provider",
                  command=_save_proj_provider, bg=col["pri"], fg=col["bg"],
                  relief="flat", borderwidth=0, cursor="hand2",
                  activebackground=col["acc2"],
                  activeforeground=col["bg"],
                  font=("Segoe UI", 9, "bold"), padx=8, pady=0).pack(side="left")
        _prio_menu = tk.OptionMenu(
            psave_row, self._proj_prio_var,
            "OR\u2192FreeLLM", "FreeLLM\u2192OR",
        )
        _prio_menu.configure(
            bg=col["input"], fg=col["text"], activebackground=col["pri"],
            activeforeground=col["bg"], relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["inp_border"],
            font=("Consolas", 8), cursor="hand2", pady=0,
        )
        _prio_menu.pack(side="left", padx=(6, 0))
        _pstat_lbl = tk.Label(psave_row, text="", bg=col["panel"], fg=col["dim"],
                              font=("Consolas", 8))
        _pstat_lbl.pack(side="left", padx=(6, 0))

        # ── Tools + wizard (settings-only controls) ──────────────────────
        sec4 = tk.Frame(right_col, bg=col["panel"],
                        highlightbackground=col["mid"],
                        highlightthickness=1)
        sec4.pack(fill="x", pady=2)
        tk.Label(sec4, text="6 \u00b7 Setup & Voice", bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(
            anchor="w", padx=14, pady=(5, 2))
        arow = tk.Frame(sec4, bg=col["panel"])
        arow.pack(fill="x", padx=14, pady=(0, 3))
        tk.Button(
            arow, text="\u21ba Re-run setup wizard",
            command=self._settings_rerun_wizard, relief="flat", borderwidth=0,
            cursor="hand2", font=("Segoe UI", 9, "bold"), bg=col["input"],
            fg=col["text"], activebackground=col["pri"],
            activeforeground=col["bg"], highlightthickness=1,
            highlightbackground=col["mid"]).pack(side="left", ipadx=8, ipady=1)
        tk.Button(
            arow, text="\U0001f4c2 Open logs",
            command=self._open_application_logs, relief="flat", borderwidth=0,
            cursor="hand2", font=("Segoe UI", 8, "bold"), bg=col["input"],
            fg=col["acc2"], activebackground=col["pri"],
            activeforeground=col["bg"], highlightthickness=1,
            highlightbackground=col["mid"]).pack(side="left", padx=(6, 0), ipadx=4, ipady=1)
        # ── 7 · Advanced (v1.5.1) — live audio tuning, saved to config ────
        # Advanced · voice timing (v1.5.1) — applied LIVE to the session
        arow2 = tk.Frame(sec4, bg=col["panel"])
        arow2.pack(fill="x", padx=14, pady=(1, 5))
        tk.Label(arow2, text="Barge-in", bg=col["panel"], fg=col["dim"],
                 font=("Segoe UI", 9)).pack(side="left")
        self._adv_sens_var = tk.StringVar(master=self.root, value="Standard")
        try:
            import providers as _adv_pv
            _adv_saved = str(_adv_pv.load_config().get("barge_sensitivity")
                             or "standard").lower()
        except Exception:
            _adv_saved = "standard"
        _sens_map = {"low": "Relaxed", "standard": "Standard",
                     "high": "Keen"}
        self._adv_sens_var.set(_sens_map.get(_adv_saved, "Standard"))
        self._adv_sens_menu = tk.OptionMenu(
            arow2, self._adv_sens_var, "Relaxed", "Standard", "Keen",
            command=lambda _v: None)
        self._adv_sens_menu.configure(
            bg=col["input"], fg=col["text"], activebackground=col["pri"],
            activeforeground=col["bg"], relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["inp_border"],
            font=("Consolas", 9), cursor="hand2")
        self._adv_sens_menu.pack(side="left", padx=(6, 0), ipady=0)
        self._adv_fast_var = tk.BooleanVar(master=self.root, value=True)
        try:
            import providers as _adv_pv2
            self._adv_fast_var.set(bool(
                _adv_pv2.load_config().get("voice_fast_handoff", True)))
        except Exception:
            pass
        tk.Checkbutton(arow2, text="Fast mic handoff", borderwidth=0, highlightthickness=0, variable=self._adv_fast_var,
                       bg=col["panel"], fg=col["text"], selectcolor=col["input"],
                       activebackground=col["panel"], activeforeground=col["text"],
                       font=("Segoe UI", 9), cursor="hand2").pack(
            side="left", padx=(16, 0))

        def _save_advanced():
            """Persist + apply live (main.SonuAILive.apply_advanced_settings)."""
            try:
                import providers as _advp
                inv = {v: k for k, v in _sens_map.items()}
                cfg = _advp.load_config()
                cfg["barge_sensitivity"] = inv.get(
                    self._adv_sens_var.get(), "standard")
                cfg["voice_fast_handoff"] = bool(self._adv_fast_var.get())
                _advp.save_config(cfg)
                cb = getattr(self, "on_advanced_change", None)
                if cb is not None:
                    cb({"barge_sensitivity": cfg["barge_sensitivity"],
                        "voice_fast_handoff": cfg["voice_fast_handoff"]})
                self.write_log("SYS: Advanced voice settings applied.")
            except Exception as _e:
                print(f"[SONUAI] \u26a0\ufe0f advanced save: {_e}")
        tk.Button(arow, text="\u2713 Apply advanced",
                  command=_save_advanced, bg=col["pri"], fg=col["bg"],
                  relief="flat", borderwidth=0, cursor="hand2",
                  activebackground=col["acc2"], activeforeground=col["bg"],
                  font=("Segoe UI", 9, "bold"), padx=10, pady=4).pack(
            side="right")

    def _build_settings_privacy_tab(self, body):
        """Visible, revocable permissions with explicit-request capture and live status."""
        col = self.col
        body.columnconfigure(0, weight=1, uniform="privacy-col")
        body.columnconfigure(1, weight=1, uniform="privacy-col")
        body.rowconfigure(1, weight=1)
        tk.Label(
            body,
            text="Privacy controls · essential permissions ready, always visible and revocable",
            bg=col["bg"], fg=col["acc2"], font=("Consolas", 10, "bold"),
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(6, 5))

        left = tk.Frame(body, bg=col["bg"])
        left.grid(row=1, column=0, sticky="nsew", padx=(16, 7), pady=(0, 4))
        right = tk.Frame(body, bg=col["bg"])
        right.grid(row=1, column=1, sticky="nsew", padx=(7, 16), pady=(0, 4))
        self._privacy_vars = {}

        def _section(parent, title):
            box = tk.Frame(parent, bg=col["panel"], highlightbackground=col["mid"],
                           highlightthickness=1)
            box.pack(fill="x", pady=(0, 7))
            tk.Label(box, text=title, bg=col["panel"], fg=col["acc2"],
                     font=("Consolas", 9, "bold")).pack(anchor="w", padx=12, pady=(5, 2))
            return box

        def _toggle(box, name, description):
            from core.privacy import PRIVACY_CONTROLS, is_enabled
            key, label = PRIVACY_CONTROLS[name]
            var = tk.BooleanVar(master=self.root, value=is_enabled(name))
            self._privacy_vars[name] = var
            row = tk.Frame(box, bg=col["panel"])
            row.pack(fill="x", padx=10, pady=(1, 5))
            tk.Checkbutton(
                row, text=label, variable=var, command=self._settings_save_privacy,
                borderwidth=0, highlightthickness=0, bg=col["panel"], fg=col["text"],
                selectcolor=col["input"], activebackground=col["panel"],
                activeforeground=col["text"], font=("Segoe UI", 9, "bold"),
                cursor="hand2", wraplength=365, justify="left", anchor="w",
            ).pack(fill="x", anchor="w")
            tk.Label(
                row, text=description, bg=col["panel"], fg=col["dim"],
                font=("Segoe UI", 9), wraplength=355, justify="left", anchor="w",
            ).pack(fill="x", padx=(22, 0), pady=(0, 1))

        capture = _section(left, "Device permissions")
        _toggle(capture, "microphone",
                "Enables live voice input while Agent is ON. Turn it off to stop listening; Android and Windows system permissions still apply.")
        _toggle(capture, "screen",
                "Allows screen capture only after you explicitly request an inspection or turn on Live Screen.")
        _toggle(capture, "camera",
                "Allows camera capture only after you explicitly request an inspection. No background camera feed is started by this permission.")
        tk.Label(
            capture,
            text="A permission does not start screen/camera capture by itself. Paired-phone capture also needs Android's own Screen Share or camera prompt. Cloud vision is a separate permission for sending an image to the AI provider.",
            bg=col["panel"], fg=col["dim"], font=("Segoe UI", 9),
            wraplength=360, justify="left",
        ).pack(anchor="w", padx=12, pady=(2, 6))

        collection = _section(left, "Local memory and local data collection")
        _toggle(collection, "memory",
                "Local mobile-screen observations and automatic memory capture. Conversation fact extraction also requires the separate Cloud memory opt-in; explicit save/forget requests remain available.")
        _toggle(collection, "pc_inventory",
                "Scans installed app names and selected file/workspace metadata locally (never file contents); a compact index may be included in routine AI prompts.")
        _toggle(collection, "notifications",
                "Stores Windows and paired-phone notification text locally; disabling stops new collection.")

        transmission = _section(right, "Cloud processing and proactive behavior")
        _toggle(transmission, "cloud_vision",
                "Allows an image from a user-requested inspection or Live Screen to be sent for AI analysis.")
        _toggle(transmission, "cloud_project_documents",
                "OFF by default. Allows attached project documents to enter provider prompts while enabled; turn it off when finished. No background document scanning.")
        _toggle(transmission, "cloud_memory",
                "Allows saved facts, mobile observations, and selected conversation text to enter provider prompts or be sent for automatic extraction/semantic embeddings. OFF keeps persistent memory local and blocks cloud-assisted recall; separate from image consent.")
        _toggle(transmission, "proactive",
                "Allows Sonu to surface collected notifications during an active, recent conversation. Requires notification collection.")
        tk.Label(
            transmission,
            text="Project attachment text is sent only if Project documents consent is ON and you run the project. It stays OFF by default. Image analysis and saved-memory processing have separate controls.",
            bg=col["panel"], fg=col["dim"], font=("Segoe UI", 9),
            wraplength=375, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 7))

        status_box = _section(right, "Live brain and data-flow status")
        self._privacy_live_status = tk.Label(
            status_box, text="", bg=col["panel"], fg=col["text"],
            font=("Segoe UI", 9), wraplength=375, justify="left", anchor="w",
        )
        self._privacy_live_status.pack(fill="x", padx=12, pady=(1, 5))
        status_row = tk.Frame(status_box, bg=col["panel"])
        status_row.pack(fill="x", padx=12, pady=(0, 6))
        tk.Button(
            status_row, text="Refresh status", command=self._refresh_privacy_status,
            bg=col["input"], fg=col["acc2"], activebackground=col["pri"],
            activeforeground=col["bg"], relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=10, pady=2,
        ).pack(side="left")
        self._privacy_save_status = tk.Label(
            status_row, text="", bg=col["panel"], fg=col["green"],
            font=("Segoe UI", 9),
        )
        self._privacy_save_status.pack(side="right")
        self._refresh_privacy_status()

    def _refresh_privacy_status(self):
        """Refresh the visible consent/session summary without exposing notification contents."""
        label = getattr(self, "_privacy_live_status", None)
        if label is None:
            return
        try:
            from core.privacy import privacy_snapshot
            prefs = privacy_snapshot()
            agent = "ON" if bool(getattr(self, "_agent_power", False)) else "OFF"
            session = "connected" if bool(getattr(self, "connected", False)) else "not connected"
            mobile = "not connected"
            try:
                from core.mobile.mobile_bridge import get_mobile_bridge
                snap = get_mobile_bridge().get_status_snapshot()
                if snap.get("connected") or snap.get("devices"):
                    mobile = "connected"
            except Exception:
                pass
            if mobile == "not connected":
                try:
                    snap = get_mobile_bridge().get_status_snapshot()
                    if int(snap.get("paired_count") or 0) > 0:
                        mobile = "paired · waiting for activity"
                    else:
                        mobile = "not paired"
                except Exception:
                    pass
            onoff = lambda key: "ON" if prefs.get(key, False) else "OFF"
            vision_line = "Vision readiness unavailable; this status check did not capture."
            try:
                from core.vision.diagnostics import format_vision_status, vision_status_snapshot
                vision_line = format_vision_status(vision_status_snapshot())
            except Exception:
                pass
            text = (
                f"Agent {agent} · session {session} · mobile bridge {mobile}\n"
                f"Mic {onoff('microphone')} · screen {onoff('screen')} (request only) · camera {onoff('camera')} (request only)\n"
                f"Cloud vision {onoff('cloud_vision')} · project docs {onoff('cloud_project_documents')} · cloud memory {onoff('cloud_memory')} · auto-memory {onoff('memory')}\n"
                f"PC inventory {onoff('pc_inventory')} · notifications {onoff('notifications')} · proactive {onoff('proactive')}\n"
                f"{vision_line}"
            )
            label.configure(text=text)
        except Exception:
            try:
                label.configure(text="Status unavailable; privacy controls remain enforced by the capture owners.")
            except Exception:
                pass

    def _settings_save_privacy(self):
        """Persist all independent opt-ins and notify the existing runtime owners."""
        try:
            import user_profile as _up
            from core.privacy import PRIVACY_CONTROLS, clear_privacy_cache, privacy_snapshot
            updates = {
                PRIVACY_CONTROLS[name][0]: bool(var.get())
                for name, var in getattr(self, "_privacy_vars", {}).items()
            }
            _up.save_profile(updates)
            clear_privacy_cache()
            prefs = privacy_snapshot()
            callback = getattr(self, "on_privacy_change", None)
            if callable(callback):
                callback(prefs)
            status = getattr(self, "_privacy_save_status", None)
            if status is not None:
                status.configure(text="Saved", fg=self.col.get("green", "#7fd6a8"))
            try:
                self.write_log("SYS: Privacy choices saved; capture/collection follows the selected controls.")
            except Exception:
                pass
            self._refresh_privacy_status()
            self._refresh_chat_status()
        except Exception as exc:
            print(f"[UI] privacy settings save failed: {type(exc).__name__}")
            status = getattr(self, "_privacy_save_status", None)
            if status is not None:
                try:
                    status.configure(text="Save failed", fg=self.col.get("red", "#ff7272"))
                except Exception:
                    pass

    def _settings_toggle_screen(self):
        """Backward-compatible handler name for older UI wiring."""
        self._settings_save_privacy()

    def _build_settings_telegram_tab(self, body):
        """Full Telegram Bot Token & Remote Access configuration tab (900x600,
        DPAPI-encrypted, zero scrollbars, zero clipping up to 150% DPI)."""
        col = self.col
        body.columnconfigure(0, weight=1, uniform="tgcol")
        body.columnconfigure(1, weight=1, uniform="tgcol")
        body.rowconfigure(0, weight=1)
        left_col = tk.Frame(body, bg=col["bg"])
        left_col.grid(row=0, column=0, sticky="nsew", padx=(16, 7))
        right_col = tk.Frame(body, bg=col["bg"])
        right_col.grid(row=0, column=1, sticky="nsew", padx=(7, 16))

        try:
            from core.security import keyring as _kr
            saved_cfg = _kr.load_json(API_FILE)
        except Exception:
            saved_cfg = {}
        cur_tok = str(saved_cfg.get("telegram_bot_token") or "").strip()
        cur_cid = str(
            saved_cfg.get("telegram_chat_id")
            or saved_cfg.get("telegram_allowed_id")
            or ""
        ).strip()

        # ── Left Card 1: Telegram Bot Token ──────────────────────────────
        c_tok = tk.Frame(left_col, bg=col["panel"],
                         highlightbackground=col["mid"], highlightthickness=1)
        c_tok.pack(fill="x", pady=(4, 6))
        tk.Label(c_tok, text="1 \u00b7 Telegram Bot Token (@BotFather)",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(
            anchor="w", padx=14, pady=(8, 2))
        tk.Label(c_tok,
                 text="Create a bot in Telegram via @BotFather (/newbot) and paste the HTTP API token below. Stored encrypted via Windows DPAPI.",
                 bg=col["panel"], fg=col["dim"], font=("Segoe UI", 9),
                 wraplength=400, justify="left").pack(anchor="w", padx=14)

        tok_row = tk.Frame(c_tok, bg=col["panel"])
        tok_row.pack(fill="x", padx=14, pady=(6, 4))
        self._set_tg_token_entry = tk.Entry(
            tok_row, show="\u2022", font=("Consolas", 10), bg=col["input"],
            fg=col["text"], insertbackground=col["text"], borderwidth=0,
            highlightthickness=1, highlightbackground=col["inp_border"],
            highlightcolor=col["pri"])
        self._set_tg_token_entry.pack(side="left", fill="x", expand=True, ipady=4)
        if cur_tok:
            self._set_tg_token_entry.insert(0, cur_tok)

        _show_state = {"vis": False}

        def _toggle_tok_vis():
            _show_state["vis"] = not _show_state["vis"]
            self._set_tg_token_entry.configure(
                show="" if _show_state["vis"] else "\u2022")
            show_btn.configure(text="Hide" if _show_state["vis"] else "Show")

        show_btn = tk.Button(
            tok_row, text="Show", command=_toggle_tok_vis,
            bg=col["input"], fg=col["text"], activebackground=col["pri"],
            activeforeground=col["bg"], relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 9), cursor="hand2", padx=8, pady=2)
        show_btn.pack(side="left", padx=(6, 0))

        def _paste_tok():
            try:
                clip = self.root.clipboard_get().strip()
                if clip:
                    self._set_tg_token_entry.delete(0, "end")
                    self._set_tg_token_entry.insert(0, clip)
            except Exception:
                pass

        tk.Button(
            tok_row, text="Paste", command=_paste_tok,
            bg=col["input"], fg=col["acc2"], activebackground=col["pri"],
            activeforeground=col["bg"], relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 9, "bold"), cursor="hand2", padx=8, pady=2
        ).pack(side="left", padx=(6, 0))

        bf_row = tk.Frame(c_tok, bg=col["panel"])
        bf_row.pack(fill="x", padx=14, pady=(2, 8))

        def _copy_botfather():
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append("@BotFather")
                _set_tg_status("\u2713 Copied @BotFather \u2014 search it in Telegram and send /newbot.", col["acc2"])
            except Exception:
                pass

        tk.Button(
            bf_row, text="Copy @BotFather",
            command=_copy_botfather,
            bg=col["input"], fg=col["text"], activebackground=col["pri"],
            activeforeground=col["bg"], relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 9), cursor="hand2", padx=10, pady=2
        ).pack(side="left")
        tk.Label(bf_row, text="\U0001f512 DPAPI Vault",
                 bg=col["panel"], fg=col["green"],
                 font=("Consolas", 8)).pack(side="right")

        # ── Left Card 2: Allowed Chat / User ID ──────────────────────────
        c_cid = tk.Frame(left_col, bg=col["panel"],
                         highlightbackground=col["mid"], highlightthickness=1)
        c_cid.pack(fill="x", pady=(0, 6))
        tk.Label(c_cid, text="2 \u00b7 Allowed Telegram Chat / User ID",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(
            anchor="w", padx=14, pady=(8, 2))
        tk.Label(c_cid,
                 text="Restricts bot access to YOUR Telegram account only. Send '/start' to your bot on Telegram, then click Auto-Detect.",
                 bg=col["panel"], fg=col["dim"], font=("Segoe UI", 9),
                 wraplength=400, justify="left").pack(anchor="w", padx=14)

        cid_row = tk.Frame(c_cid, bg=col["panel"])
        cid_row.pack(fill="x", padx=14, pady=(6, 8))
        self._set_tg_chat_entry = tk.Entry(
            cid_row, font=("Consolas", 10), bg=col["input"],
            fg=col["text"], insertbackground=col["text"], borderwidth=0,
            highlightthickness=1, highlightbackground=col["inp_border"],
            highlightcolor=col["pri"])
        self._set_tg_chat_entry.pack(side="left", fill="x", expand=True, ipady=4)
        if cur_cid:
            self._set_tg_chat_entry.insert(0, cur_cid)

        # ── Right Card 1: Connection Status & Live Controls ──────────────
        c_act = tk.Frame(right_col, bg=col["panel"],
                         highlightbackground=col["mid"], highlightthickness=1)
        c_act.pack(fill="x", pady=(4, 6))
        tk.Label(c_act, text="3 \u00b7 Connection & Live Activation",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(
            anchor="w", padx=14, pady=(8, 2))

        self._tg_status_lbl = tk.Label(
            c_act,
            text=("\u25cf Token saved \u2014 click Save & Connect to verify"
                  if cur_tok else "\u25cb Telegram Bot not configured yet"),
            bg=col["panel"],
            fg=col["green"] if cur_tok else col["dim"],
            font=("Segoe UI", 9, "bold"), wraplength=400, justify="left")
        self._tg_status_lbl.pack(anchor="w", padx=14, pady=(4, 6))

        def _set_tg_status(txt: str, color: str):
            def _u():
                lbl = getattr(self, "_tg_status_lbl", None)
                if lbl is not None and lbl.winfo_exists():
                    lbl.configure(text=txt, fg=color)
            self._safe_ui(_u)

        def _auto_detect_id():
            tok = self._set_tg_token_entry.get().strip()
            if not tok or ":" not in tok:
                _set_tg_status("\u2717 Paste a valid BotFather token first (e.g. 123456:ABC...)", col["red"])
                return
            _set_tg_status("\u23f3 Checking recent messages sent to your bot\u2026", col["acc2"])

            def _work():
                try:
                    import telegram_bot as _tgb
                    info = _tgb.get_bot_info(tok)
                    if not info:
                        _set_tg_status("\u2717 Invalid Bot Token — check @BotFather.", col["red"])
                        return
                    cid, who = _tgb.detect_latest_chat_id(tok)
                    if cid:
                        def _fill():
                            if self._set_tg_chat_entry.winfo_exists():
                                self._set_tg_chat_entry.delete(0, "end")
                                self._set_tg_chat_entry.insert(0, cid)
                        self._safe_ui(_fill)
                        _set_tg_status(
                            f"\u2713 Detected Chat ID {cid} ({who}) on @{info.get('username', 'bot')}!",
                            col["green"],
                        )
                    else:
                        _set_tg_status(
                            f"\u2139 Bot @{info.get('username', 'bot')} is valid! Send '/start' to it on Telegram, then click Auto-Detect again.",
                            col["acc2"],
                        )
                except Exception as exc:
                    _set_tg_status(f"\u2717 Auto-detect error: {exc}", col["red"])

            threading.Thread(target=_work, daemon=True).start()

        tk.Button(
            cid_row, text="Auto-Detect ID", command=_auto_detect_id,
            bg=col["pri"], fg="#120b14", activebackground=col["acc2"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=10, pady=4
        ).pack(side="left", padx=(8, 0))

        def _save_and_connect():
            tok = self._set_tg_token_entry.get().strip()
            cid = self._set_tg_chat_entry.get().strip()
            if not tok or ":" not in tok:
                _set_tg_status("\u2717 Enter a valid Telegram Bot Token (contains ':').", col["red"])
                return
            if cid and not cid.lstrip("-").isdigit():
                _set_tg_status("\u2717 Chat ID must be numeric (or leave empty to auto-detect).", col["red"])
                return
            _set_tg_status("\u23f3 Saving & connecting to Telegram\u2026", col["acc2"])

            def _work():
                try:
                    import telegram_bot as _tgb
                    from core.security import keyring as _kr
                    info = _tgb.get_bot_info(tok)
                    if not info:
                        _set_tg_status("\u2717 Telegram rejected token (getMe failed).", col["red"])
                        return
                    det_cid = cid
                    if not det_cid:
                        found_id, _ = _tgb.detect_latest_chat_id(tok)
                        if found_id:
                            det_cid = found_id
                            self._safe_ui(lambda: (
                                self._set_tg_chat_entry.winfo_exists()
                                and (self._set_tg_chat_entry.delete(0, "end"),
                                     self._set_tg_chat_entry.insert(0, det_cid))
                            ))
                    cfg = _kr.load_json(API_FILE)
                    cfg["telegram_bot_token"] = tok
                    cfg["telegram_chat_id"] = det_cid
                    if det_cid:
                        cfg["telegram_allowed_id"] = det_cid
                    _kr.save_json(API_FILE, cfg)
                    _tgb.set_bot_commands(tok)
                    cb = getattr(self, "on_telegram_config_change", None)
                    if callable(cb):
                        cb()
                    uname = info.get("username") or info.get("first_name") or "bot"
                    _set_tg_status(
                        f"\u2713 Connected live to @{uname}"
                        + (f" (Chat ID: {det_cid}) \U0001f512 DPAPI" if det_cid
                           else " \u2014 send /start in Telegram to pair Chat ID"),
                        col["green"],
                    )
                    self.write_log(f"SYS: Telegram Bot @{uname} saved & connected.")
                except Exception as exc:
                    _set_tg_status(f"\u2717 Save failed: {exc}", col["red"])

            threading.Thread(target=_work, daemon=True).start()

        def _send_test():
            tok = self._set_tg_token_entry.get().strip()
            cid = self._set_tg_chat_entry.get().strip()
            if not tok or not cid:
                _set_tg_status("\u2717 Enter Bot Token + Chat ID (or click Auto-Detect) first.", col["red"])
                return
            _set_tg_status("\u23f3 Sending test message\u2026", col["acc2"])

            def _work():
                try:
                    import telegram_bot as _tgb
                    ok = _tgb.send_message(
                        tok, cid,
                        f"\u2705 <b>Sonu AI Agent v{APP_VERSION}</b> is connected to your Telegram!\n"
                        "Send text or voice notes in Bangla, Hindi, or English — Sonu replies in both text and voice! \U0001f399\ufe0f",
                        parse_mode="HTML",
                    )
                    if ok:
                        _set_tg_status("\u2713 Test message delivered to your Telegram!", col["green"])
                    else:
                        _set_tg_status("\u2717 Could not send — open your bot in Telegram and press Start first.", col["red"])
                except Exception as exc:
                    _set_tg_status(f"\u2717 Test error: {exc}", col["red"])

            threading.Thread(target=_work, daemon=True).start()

        def _disconnect_bot():
            try:
                from core.security import keyring as _kr
                cfg = _kr.load_json(API_FILE)
                cfg.pop("telegram_bot_token", None)
                cfg.pop("telegram_chat_id", None)
                cfg.pop("telegram_allowed_id", None)
                _kr.save_json(API_FILE, cfg)
                self._set_tg_token_entry.delete(0, "end")
                self._set_tg_chat_entry.delete(0, "end")
                cb = getattr(self, "on_telegram_config_change", None)
                if callable(cb):
                    cb()
                _set_tg_status("\u25cb Telegram Bot disconnected & cleared.", col["dim"])
                self.write_log("SYS: Telegram Bot disconnected.")
            except Exception as exc:
                _set_tg_status(f"\u2717 Clear error: {exc}", col["red"])

        _vrep_state = {"on": bool(saved_cfg.get("telegram_voice_reply", True))}

        def _toggle_tg_voice_reply():
            _vrep_state["on"] = not _vrep_state["on"]
            try:
                from core.security import keyring as _kr
                cfg = _kr.load_json(API_FILE)
                cfg["telegram_voice_reply"] = _vrep_state["on"]
                _kr.save_json(API_FILE, cfg)
            except Exception:
                pass
            vrep_btn.configure(
                text=("\U0001f399 Voice: ON" if _vrep_state["on"] else "\U0001f507 Voice: OFF"),
                fg=col["green"] if _vrep_state["on"] else col["dim"],
            )
            _set_tg_status(
                "\u2713 Voice Replies enabled (text + audio)." if _vrep_state["on"]
                else "\u25cb Voice Replies muted (text only).",
                col["green"] if _vrep_state["on"] else col["dim"],
            )

        act_row = tk.Frame(c_act, bg=col["panel"])
        act_row.pack(fill="x", padx=14, pady=(2, 8))
        tk.Button(
            act_row, text="\u2713 Save & Connect", command=_save_and_connect,
            bg=col["pri"], fg="#120b14", activebackground=col["acc2"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            font=("Segoe UI", 9, "bold"), cursor="hand2", padx=10, pady=4
        ).pack(side="left")
        tk.Button(
            act_row, text="Send Test", command=_send_test,
            bg=col["input"], fg=col["text"], activebackground=col["pri"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 9), cursor="hand2", padx=8, pady=4
        ).pack(side="left", padx=(6, 0))
        vrep_btn = tk.Button(
            act_row,
            text=("\U0001f399 Voice: ON" if _vrep_state["on"] else "\U0001f507 Voice: OFF"),
            command=_toggle_tg_voice_reply,
            bg=col["input"],
            fg=col["green"] if _vrep_state["on"] else col["dim"],
            activebackground=col["pri"], activeforeground="#120b14",
            relief="flat", borderwidth=0, highlightthickness=1,
            highlightbackground=col["mid"],
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=8, pady=4,
        )
        vrep_btn.pack(side="left", padx=(6, 0))
        tk.Button(
            act_row, text="Disconnect", command=_disconnect_bot,
            bg="#351624", fg=col["mutcol"], activebackground="#521d33",
            activeforeground="#ffffff", relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=8, pady=4
        ).pack(side="right")

        # ── Right Card 2: Capabilities & Remote Commands ─────────────────
        c_help = tk.Frame(right_col, bg=col["panel"],
                          highlightbackground=col["mid"], highlightthickness=1)
        c_help.pack(fill="x", pady=(0, 6))
        tk.Label(c_help, text="4 \u00b7 Remote Bot Capabilities",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(
            anchor="w", padx=14, pady=(8, 4))
        tk.Label(
            c_help,
            text=(
                "\u2022 Chat in Bangla, Hindi, English, Banglish & Hinglish (text + voice)\n"
                "\u2022 Automatic neural Voice Replies (sendVoice) + /voicereply toggle\n"
                "\u2022 /status \u00b7 /screenshot \u00b7 /mute \u00b7 /unmute \u00b7 /mode\n"
                "\u2022 Full PC tool control & Connected Apps (YouTube, Gmail, WhatsApp)"
            ),
            bg=col["panel"], fg=col["text"], font=("Segoe UI", 9),
            justify="left", wraplength=400,
        ).pack(anchor="w", padx=14, pady=(0, 8))

    def _open_url(self, url: str):
        try:
            import webbrowser
            webbrowser.open(url)
        except Exception:
            pass

    def _settings_pick_lang(self, code, display):
        try:
            self._lang_var.set(display)
        except Exception:
            pass
        if code == getattr(self, "_lang", "hi"):
            return
        self.write_log(f"SYS: Switching language \u2192 {code}\u2026")
        if self.on_language_switch:
            threading.Thread(target=self.on_language_switch, args=(code,),
                             daemon=True).start()

    def _build_settings_apps_tab(self, body):
        """Settings -> Apps Hub (900x600, DPI-safe scrollable): Connect Google (Gmail,
        YouTube, Drive, Calendar, Home, Maps), WhatsApp (QR / Browser), Telegram
        (QR / Browser — directly below WhatsApp), Facebook, Messenger, and companion apps."""
        col = self.col
        apps_canvas = tk.Canvas(body, bg=col["bg"], highlightthickness=0, borderwidth=0)
        apps_vbar = tk.Scrollbar(body, orient="vertical", command=apps_canvas.yview)
        apps_inner = tk.Frame(apps_canvas, bg=col["bg"])
        apps_win_id = apps_canvas.create_window((0, 0), window=apps_inner, anchor="nw")
        apps_canvas.configure(yscrollcommand=apps_vbar.set)
        apps_canvas.pack(side="left", fill="both", expand=True)
        apps_vbar.pack(side="right", fill="y")

        def _sync_apps_scroll(_ev=None):
            try:
                apps_canvas.configure(scrollregion=apps_canvas.bbox("all"))
            except Exception:
                pass

        def _sync_apps_width(ev):
            try:
                apps_canvas.itemconfigure(apps_win_id, width=ev.width)
            except Exception:
                pass

        apps_inner.bind("<Configure>", _sync_apps_scroll)
        apps_canvas.bind("<Configure>", _sync_apps_width)

        apps_inner.columnconfigure(0, weight=1, uniform="appcol")
        apps_inner.columnconfigure(1, weight=1, uniform="appcol")
        apps_inner.rowconfigure(0, weight=1)
        left_col = tk.Frame(apps_inner, bg=col["bg"])
        left_col.grid(row=0, column=0, sticky="nsew", padx=(16, 7))
        right_col = tk.Frame(apps_inner, bg=col["bg"])
        right_col.grid(row=0, column=1, sticky="nsew", padx=(7, 16))

        try:
            import connected_apps as _ca
            st = _ca.get_apps_status()
        except Exception:
            _ca = None
            st = {"chrome_installed": False, "preferred_browser": "Sonu Native App", "apps": {}}

        apps_map = st.get("apps", {})
        browser_name = st.get("preferred_browser") or "Default Browser"
        chrome_ok = bool(st.get("chrome_installed"))

        self._apps_badge_refs = []

        def _badge(parent, text, bcol):
            try:
                ph = _icons.brand_badge_photo(
                    text, size=24, badge_bg=bcol, fg="#ffffff",
                    surface_bg=col["panel"], master=self.root,
                )
            except Exception:
                ph = None
            if ph is not None:
                self._apps_badge_refs.append(ph)
                lbl = tk.Label(parent, image=ph, bg=col["panel"], borderwidth=0)
            else:
                lbl = tk.Label(parent, text=text, bg=bcol, fg="#ffffff",
                               font=("Consolas", 9, "bold"), padx=5, pady=1)
            return lbl

        def _set_app_feedback(msg: str, color: str | None = None):
            def _u():
                lbl = getattr(self, "_apps_feedback_lbl", None)
                if lbl is not None and lbl.winfo_exists():
                    lbl.configure(text=msg, fg=color or col["acc2"])
            self._safe_ui(_u)

        def _refresh_apps_tab():
            if getattr(self, "_settings_active_tab", "") == "apps":
                sw = getattr(self, "_settings_switch_tab", None)
                if callable(sw):
                    self._safe_ui(lambda: sw("apps"))

        # ── LEFT CARD 1: Google Unified Suite (6 Services) ────────────────
        # v3.0.0: completion targets for the async app-open path
        self._apps_set_feedback = _set_app_feedback
        self._refresh_apps_tab_fn = _refresh_apps_tab

        g_info = apps_map.get("google", {})
        g_conn = bool(g_info.get("connected") or g_info.get("oauth_ready"))
        g_email = g_info.get("email") or ""

        c_goog = tk.Frame(left_col, bg=col["panel"],
                          highlightbackground=col["mid"], highlightthickness=1)
        c_goog.pack(fill="x", pady=(4, 6))
        ghdr = tk.Frame(c_goog, bg=col["panel"])
        ghdr.pack(fill="x", padx=12, pady=(7, 2))
        _badge(ghdr, "G", "#4285F4").pack(side="left", padx=(0, 8))
        tk.Label(ghdr, text="1 \u00b7 Google Unified Suite",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(side="left")
        tk.Label(
            ghdr,
            text=("\u25cf Connected" + (f" ({g_email[:18]})" if g_email else "")
                  if g_conn else "\u25cb Not signed in"),
            bg=col["panel"],
            fg=col["green"] if g_conn else col["dim"],
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        tk.Label(
            c_goog,
            text="One Google login connects Gmail, YouTube, Drive, Calendar, Home & Maps in Sonu's own app windows.",
            bg=col["panel"], fg=col["dim"], font=("Segoe UI", 9),
            wraplength=400, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 4))

        def _google_browser_login():
            if _ca is None:
                return
            ok, b_used = _ca.connect_google_unified()
            _set_app_feedback(
                f"\u2713 Opened Google Unified Login in {b_used}!" if ok
                else "\u2717 Could not launch browser.",
                col["green"] if ok else col["red"],
            )
            _refresh_apps_tab()

        def _google_oauth_sync():
            _set_app_feedback("\u23f3 Launching Google OAuth consent in browser\u2026", col["acc2"])

            def _owork():
                try:
                    import google_oauth
                    if not google_oauth.is_configured():
                        if _ca is not None:
                            _ca.connect_google_unified()
                        _set_app_feedback(
                            "\u2713 Opened Google Sign-In in browser (add google_client_id/secret in api_keys.json for background OAuth).",
                            col["green"],
                        )
                        _refresh_apps_tab()
                        return
                    res = google_oauth.auth_browser()
                    if res and res.get("ok"):
                        _set_app_feedback(f"\u2713 Google OAuth API connected ({res.get('email') or 'all scopes'})!", col["green"])
                    else:
                        _set_app_feedback(f"\u2717 Google OAuth not completed: {(res or {}).get('error', 'cancelled')}", col["red"])
                    _refresh_apps_tab()
                except Exception as exc:
                    _set_app_feedback(f"\u2717 Google login error: {exc}", col["red"])

            threading.Thread(target=_owork, daemon=True).start()

        def _open_g_svc(svc_key: str, label_txt: str):
            if _ca is None:
                return
            res = _ca.open_google_service(svc_key)
            ok = bool(res.get("ok")) if isinstance(res, dict) else bool(res[0])
            b_used = (res.get("browser") if isinstance(res, dict) else res[1]) or browser_name
            _set_app_feedback(
                f"\u2713 Opened {label_txt} in {b_used}." if ok else f"\u2717 Failed to open {label_txt}.",
                col["green"] if ok else col["red"],
            )
            _refresh_apps_tab()

        g_act = tk.Frame(c_goog, bg=col["panel"])
        g_act.pack(fill="x", padx=12, pady=(2, 5))
        tk.Button(
            g_act, text="\U0001f510 Google Login", command=_google_browser_login,
            bg=col["pri"], fg="#120b14", activebackground=col["acc2"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=10, pady=3,
        ).pack(side="left")
        tk.Button(
            g_act, text="\U0001f511 OAuth API Sync", command=_google_oauth_sync,
            bg=col["input"], fg=col["acc2"], activebackground=col["pri"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=9, pady=3,
        ).pack(side="left", padx=(6, 0))
        if g_conn and _ca is not None:
            tk.Button(
                g_act, text="Disconnect",
                command=lambda: (_ca.disconnect_app("google"), _refresh_apps_tab()),
                bg="#351624", fg=col["mutcol"], relief="flat", borderwidth=0,
                font=("Segoe UI", 8, "bold"), cursor="hand2", padx=8, pady=3,
            ).pack(side="right")

        g_grid = tk.Frame(c_goog, bg=col["panel"])
        g_grid.pack(fill="x", padx=12, pady=(2, 8))
        for ci in range(3):
            g_grid.columnconfigure(ci, weight=1, uniform="gsvc")
        g_services = [
            ("gmail",       "\u2709 Gmail"),
            ("youtube",     "\u25b6 YouTube"),
            ("drive",       "\U0001f4c1 Drive"),
            ("calendar",    "\U0001f4c5 Calendar"),
            ("google_home", "\U0001f3e0 Home"),
            ("maps",        "\U0001f4cd Maps"),
        ]
        for idx, (skey, slbl) in enumerate(g_services):
            r, c = divmod(idx, 3)
            tk.Button(
                g_grid, text=slbl,
                command=lambda k=skey, l=slbl: _open_g_svc(k, l),
                bg=col["input"], fg=col["text"],
                activebackground=col["pri"], activeforeground="#120b14",
                relief="flat", borderwidth=0, highlightthickness=1,
                highlightbackground=col["mid"],
                font=("Segoe UI", 8, "bold"), cursor="hand2", pady=3,
            ).grid(row=r, column=c, sticky="ew",
                   padx=(0 if c == 0 else 4, 0), pady=(0 if r == 0 else 4, 0))

        # ── LEFT CARD 2: Facebook & Messenger ─────────────────────────────
        fb_conn = bool(apps_map.get("facebook", {}).get("connected"))
        ms_conn = bool(apps_map.get("messenger", {}).get("connected"))

        c_meta = tk.Frame(left_col, bg=col["panel"],
                          highlightbackground=col["mid"], highlightthickness=1)
        c_meta.pack(fill="x", pady=(0, 6))
        mhdr = tk.Frame(c_meta, bg=col["panel"])
        mhdr.pack(fill="x", padx=12, pady=(7, 2))
        _badge(mhdr, "f", "#1877F2").pack(side="left", padx=(0, 4))
        _badge(mhdr, "M", "#0099FF").pack(side="left", padx=(0, 8))
        tk.Label(mhdr, text="4 \u00b7 Facebook & Messenger",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(side="left")
        tk.Label(
            mhdr,
            text=("\u25cf Active" if (fb_conn or ms_conn) else "\u25cb Ready"),
            bg=col["panel"],
            fg=col["green"] if (fb_conn or ms_conn) else col["dim"],
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        tk.Label(
            c_meta,
            text="Sign in once in Sonu's own app window so Sonu can open feeds, notifications & Messenger chats.",
            bg=col["panel"], fg=col["dim"], font=("Segoe UI", 9),
            wraplength=400, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 5))

        fb_row = tk.Frame(c_meta, bg=col["panel"])
        fb_row.pack(fill="x", padx=12, pady=(0, 4))
        tk.Button(
            fb_row, text="Connect Facebook",
            command=lambda: _ca and (_ca.open_facebook("login"), _set_app_feedback("\u2713 Facebook opened in browser!", col["green"]), _refresh_apps_tab()),
            bg="#1877F2", fg="#ffffff", activebackground="#3b8eff",
            activeforeground="#ffffff", relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=10, pady=3,
        ).pack(side="left")
        tk.Button(
            fb_row, text="Open Feed",
            command=lambda: _ca and (_ca.open_facebook("home"), _set_app_feedback("\u2713 Opened Facebook Feed.", col["green"])),
            bg=col["input"], fg=col["text"], activebackground=col["pri"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=9, pady=3,
        ).pack(side="left", padx=(6, 0))
        tk.Button(
            fb_row, text="FB Messages",
            command=lambda: _ca and (_ca.open_facebook("messages"), _set_app_feedback("\u2713 Opened Facebook Messages.", col["green"])),
            bg=col["input"], fg=col["text"], activebackground=col["pri"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=9, pady=3,
        ).pack(side="left", padx=(6, 0))

        ms_row = tk.Frame(c_meta, bg=col["panel"])
        ms_row.pack(fill="x", padx=12, pady=(2, 8))
        tk.Button(
            ms_row, text="Connect Messenger",
            command=lambda: _ca and (_ca.open_messenger(), _set_app_feedback("\u2713 Messenger opened in browser!", col["green"]), _refresh_apps_tab()),
            bg="#0084FF", fg="#ffffff", activebackground="#339dff",
            activeforeground="#ffffff", relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=10, pady=3,
        ).pack(side="left")
        tk.Button(
            ms_row, text="Open Chats",
            command=lambda: _ca and (_ca.open_messenger(), _set_app_feedback("\u2713 Opened Messenger Chats.", col["green"])),
            bg=col["input"], fg=col["text"], activebackground=col["pri"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=10, pady=3,
        ).pack(side="left", padx=(6, 0))

        # ── RIGHT CARD 1: WhatsApp Connect (QR Code · Sonu App Login Only) ──
        wa_info = apps_map.get("whatsapp", {})
        wa_conn = bool(wa_info.get("connected"))
        wa_phone = str(wa_info.get("phone") or "").strip().lstrip("+")

        c_wa = tk.Frame(right_col, bg=col["panel"],
                        highlightbackground=col["mid"], highlightthickness=1)
        c_wa.pack(fill="x", pady=(4, 6))
        whdr = tk.Frame(c_wa, bg=col["panel"])
        whdr.pack(fill="x", padx=12, pady=(7, 2))
        _badge(whdr, "W", "#25D366").pack(side="left", padx=(0, 8))
        tk.Label(whdr, text="2 \u00b7 WhatsApp Connect",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(side="left")
        tk.Label(
            whdr,
            text=("\u25cf Linked" if wa_conn else "\u25cb Not linked"),
            bg=col["panel"],
            fg=col["green"] if wa_conn else col["dim"],
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        tk.Label(
            c_wa,
            text="Connect WhatsApp via Live QR Code scan or direct Sonu App Login:",
            bg=col["panel"], fg=col["dim"], font=("Segoe UI", 9),
            wraplength=400, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 6))

        wa_btn_row = tk.Frame(c_wa, bg=col["panel"])
        wa_btn_row.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(
            wa_btn_row, text="\U0001f4f1 Scan QR Code",
            command=self._open_whatsapp_qr_modal,
            bg="#25D366", fg="#0b1a10", activebackground="#4be383",
            activeforeground="#0b1a10", relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=10, pady=4,
        ).pack(side="left")
        tk.Button(
            wa_btn_row, text="\U0001f310 Sonu App Login",
            command=lambda: self._open_app_async("whatsapp"),
            bg=col["pri"], fg="#120b14", activebackground=col["acc2"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=10, pady=4,
        ).pack(side="left", padx=(6, 0))
        if wa_conn and _ca is not None:
            tk.Button(
                wa_btn_row, text="Unlink",
                command=lambda: (_ca.disconnect_app("whatsapp"), _refresh_apps_tab()),
                bg="#351624", fg=col["mutcol"], relief="flat", borderwidth=0,
                font=("Segoe UI", 8, "bold"), cursor="hand2", padx=8, pady=4,
            ).pack(side="right")

        # ── RIGHT CARD 2: Telegram Connect (Directly Below WhatsApp — QR Code · Sonu App Login) ──
        tg_info = apps_map.get("telegram", {})
        tg_conn = bool(tg_info.get("connected"))

        c_tg = tk.Frame(right_col, bg=col["panel"],
                        highlightbackground=col["mid"], highlightthickness=1)
        c_tg.pack(fill="x", pady=(0, 6))
        thdr = tk.Frame(c_tg, bg=col["panel"])
        thdr.pack(fill="x", padx=12, pady=(7, 2))
        _badge(thdr, "TG", "#2AABEE").pack(side="left", padx=(0, 8))
        tk.Label(thdr, text="3 \u00b7 Telegram Connect",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(side="left")
        tk.Label(
            thdr,
            text=("\u25cf Linked" if tg_conn else "\u25cb Not linked"),
            bg=col["panel"],
            fg=col["green"] if tg_conn else col["dim"],
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        tk.Label(
            c_tg,
            text="Connect Telegram via Live QR Code scan or direct Sonu App Login:",
            bg=col["panel"], fg=col["dim"], font=("Segoe UI", 9),
            wraplength=400, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 6))

        tg_btn_row = tk.Frame(c_tg, bg=col["panel"])
        tg_btn_row.pack(fill="x", padx=12, pady=(0, 8))
        tk.Button(
            tg_btn_row, text="\U0001f4f1 Scan QR Code",
            command=self._open_telegram_qr_modal,
            bg="#2AABEE", fg="#071620", activebackground="#54c1f7",
            activeforeground="#071620", relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=10, pady=4,
        ).pack(side="left")
        tk.Button(
            tg_btn_row, text="\U0001f310 Sonu App Login",
            command=lambda: self._open_app_async("telegram"),
            bg=col["pri"], fg="#120b14", activebackground=col["acc2"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=10, pady=4,
        ).pack(side="left", padx=(6, 0))
        if tg_conn and _ca is not None:
            tk.Button(
                tg_btn_row, text="Unlink",
                command=lambda: (_ca.disconnect_app("telegram"), _refresh_apps_tab()),
                bg="#351624", fg=col["mutcol"], relief="flat", borderwidth=0,
                font=("Segoe UI", 8, "bold"), cursor="hand2", padx=8, pady=4,
            ).pack(side="right")

        # ── RIGHT CARD 4: Sonu Mobile Connect (QR Code Phone Pairing + Headphones) ──
        mob_snap = {"connected": False, "paired_count": 0, "primary_device": None}
        try:
            from core.mobile.mobile_bridge import get_mobile_bridge
            mob_snap = get_mobile_bridge().get_status_snapshot()
        except Exception:
            pass
        mob_live = bool(mob_snap.get("connected"))
        mob_paired_n = int(mob_snap.get("paired_count") or 0)
        mob_dev = mob_snap.get("primary_device") or {}
        mob_tun_on = bool(mob_snap.get("tunnel_active"))
        if mob_live:
            _m_route = str(mob_dev.get("audio_route") or "")
            _m_net = str(mob_dev.get("network_type") or "").upper()
            _m_icon = "\U0001f3a7" if "headset" in _m_route else "\U0001f4f1"
            _net_tag = f" \u00b7 {_m_net}" if _m_net else (" \u00b7 EDGE WSS" if mob_tun_on else " \u00b7 LAN")
            mob_badge_txt = f"\u25cf {_m_icon} {str(mob_dev.get('device_name') or 'Connected')[:15]} ({mob_dev.get('battery_pct', 100)}%){_net_tag}"
            mob_badge_fg = col["green"]
        elif mob_paired_n > 0:
            mob_badge_txt = f"\u25cf Paired ({mob_paired_n}) \u00b7 {'Anywhere WSS Ready' if mob_tun_on else 'Auto-Reconnect'}"
            mob_badge_fg = col["acc2"]
        else:
            mob_badge_txt = "\u25cb Ready (Wi-Fi + 4G/5G Edge)" if mob_tun_on else "\u25cb Ready to Pair"
            mob_badge_fg = col["green"] if mob_tun_on else col["dim"]

        c_mob = tk.Frame(right_col, bg=col["panel"],
                         highlightbackground=col["mid"], highlightthickness=1)
        c_mob.pack(fill="x", pady=(0, 6))
        mhdr = tk.Frame(c_mob, bg=col["panel"])
        mhdr.pack(fill="x", padx=12, pady=(7, 2))
        _badge(mhdr, "MOB", "#10B981").pack(side="left", padx=(0, 8))
        tk.Label(mhdr, text="4 \u00b7 Sonu Mobile Connect (Hybrid Edge)",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(side="left")
        tk.Label(
            mhdr,
            text=mob_badge_txt,
            bg=col["panel"],
            fg=mob_badge_fg,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        tk.Label(
            c_mob,
            text="One-time pairing with one QR. A secure HTTPS route for mobile data or a different Wi-Fi can be started in the QR pairing flow after explicit confirmation; otherwise pairing stays LAN-only. Screen, camera, and microphone access remain separate.",
            bg=col["panel"], fg=col["dim"], font=("Segoe UI", 8),
            wraplength=400, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 4))

        mob_remote_mode = bool(mob_snap.get("anywhere_internet_mode", False))
        mob_tunnel_provider = str(mob_snap.get("tunnel_provider") or "standby")
        if mob_remote_mode and mob_tun_on:
            mob_remote_status = "HTTPS remote route READY · phone may use mobile data or another internet connection."
            mob_remote_status_fg = col["green"]
        elif mob_remote_mode and mob_tunnel_provider == "lan_and_stun":
            mob_remote_status = "Internet Mode is ON, but no HTTPS tunnel is available; currently LAN-only. Check PC internet / tunnel setup."
            mob_remote_status_fg = col["red"]
        elif mob_remote_mode:
            mob_remote_status = "Internet Mode is ON · establishing the HTTPS tunnel. Wait for READY before scanning remotely."
            mob_remote_status_fg = col["acc2"]
        else:
            mob_remote_status = "Anywhere Internet Mode is OFF · pairing and reconnect are LAN-only."
            mob_remote_status_fg = col["dim"]
        tk.Label(
            c_mob, text=mob_remote_status,
            bg=col["panel"], fg=mob_remote_status_fg,
            font=("Segoe UI", 8, "bold"), wraplength=400, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 5))

        mob_btn_row = tk.Frame(c_mob, bg=col["panel"])
        mob_btn_row.pack(fill="x", padx=12, pady=(0, 8))
        tk.Button(
            mob_btn_row, text="\U0001f4f1 Scan QR Code",
            command=self.open_mobile_connect_modal,
            bg="#10B981", fg="#051b14", activebackground="#34D399",
            activeforeground="#051b14", relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=10, pady=4,
        ).pack(side="left")

        def _export_companion_apk():
            try:
                import shutil as _sh
                from core.mobile.mobile_bridge import find_bundled_companion_apk, get_mobile_bridge
                apk_src = find_bundled_companion_apk()
                bridge = get_mobile_bridge()
                if apk_src is not None and apk_src.is_file():
                    dl_dir = Path.home() / "Downloads"
                    dl_dir.mkdir(parents=True, exist_ok=True)
                    dst = dl_dir / "SonuMobile-Companion.apk"
                    _sh.copy2(apk_src, dst)
                    _set_app_feedback(f"\u2713 Saved {dst.name} to Downloads (& Wi-Fi download active)!", col["green"])
                else:
                    url_dl = bridge.get_pairing_url().replace("/pair?", "/download/SonuMobile-Companion.apk?")
                    self.root.clipboard_clear()
                    self.root.clipboard_append(url_dl)
                    _set_app_feedback("\u2713 Copied Mobile Companion download URL to clipboard!", col["green"])
            except Exception as _ae:
                _set_app_feedback(f"APK export note: {_ae}", col["red"])

        tk.Button(
            mob_btn_row, text="\U0001f4f2 Get Android APK",
            command=_export_companion_apk,
            bg=col["pri"], fg="#120b14", activebackground=col["acc2"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=10, pady=4,
        ).pack(side="left", padx=(6, 0))
        if mob_paired_n > 0:
            tk.Button(
                mob_btn_row, text="Unpair",
                command=lambda: (__import__("core.mobile.mobile_bridge", fromlist=["get_mobile_bridge"]).get_mobile_bridge().unpair_device(), _refresh_apps_tab()),
                bg="#351624", fg=col["mutcol"], relief="flat", borderwidth=0,
                font=("Segoe UI", 8, "bold"), cursor="hand2", padx=8, pady=4,
            ).pack(side="right")

        # ── RIGHT CARD 5: Companion Apps & Browser Engine Status ──────────
        c_comp = tk.Frame(right_col, bg=col["panel"],
                          highlightbackground=col["mid"], highlightthickness=1)
        c_comp.pack(fill="x", pady=(0, 6))
        chdr = tk.Frame(c_comp, bg=col["panel"])
        chdr.pack(fill="x", padx=12, pady=(7, 2))
        tk.Label(chdr, text="5 \u00b7 More Apps & Browser Engine",
                 bg=col["panel"], fg=col["acc2"],
                 font=("Consolas", 10, "bold")).pack(side="left")
        tk.Label(
            chdr,
            text=("\u25cf Sonu Native Apps" if chrome_ok else "\u25cf Sonu Apps unavailable"),
            bg=col["panel"],
            fg=col["green"] if chrome_ok else col["acc2"],
            font=("Consolas", 8, "bold"),
        ).pack(side="right")

        tk.Label(
            c_comp,
            text=("Sonu native app runtime ready — every login opens in Sonu's own app window (never Chrome)."
                  if chrome_ok else
                  "Native app runtime not found — reinstall SonuAI to enable Sonu app windows."),
            bg=col["panel"], fg=col["dim"], font=("Segoe UI", 9),
            wraplength=400, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 5))

        comp_grid = tk.Frame(c_comp, bg=col["panel"])
        comp_grid.pack(fill="x", padx=12, pady=(0, 6))
        for ci in range(5):
            comp_grid.columnconfigure(ci, weight=1, uniform="comp")
        extra_apps = [
            ("Instagram", lambda: _ca and _ca.open_instagram()),
            ("GitHub",    lambda: _ca and _ca.open_github()),
            ("LinkedIn",  lambda: _ca and _ca.open_linkedin()),
            ("X / Post",  lambda: _ca and _ca.open_x()),
            ("Discord",   lambda: _ca and _ca.open_discord()),
        ]
        for ci, (albl, afn) in enumerate(extra_apps):
            def _run_extra(fn=afn, lb=albl):
                res = fn()
                b_used = res[1] if isinstance(res, tuple) and len(res) > 1 else browser_name
                _set_app_feedback(f"\u2713 Opened {lb} in {b_used}.", col["green"])
            tk.Button(
                comp_grid, text=albl, command=_run_extra,
                bg=col["input"], fg=col["text"],
                activebackground=col["pri"], activeforeground="#120b14",
                relief="flat", borderwidth=0, highlightthickness=1,
                highlightbackground=col["mid"],
                font=("Segoe UI", 8, "bold"), cursor="hand2", pady=3,
            ).grid(row=0, column=ci, sticky="ew", padx=(0 if ci == 0 else 4, 0))

        # ── Quick Test Message & Live Session Verification ──
        q_row = tk.Frame(c_comp, bg=col["panel"])
        q_row.pack(fill="x", padx=12, pady=(2, 4))
        q_plat_var = tk.StringVar(master=self.root, value="whatsapp")

        def _verify_sessions_now():
            if _ca is None:
                return
            _set_app_feedback("\u23f3 Checking Sonu app windows\u2026", col["acc2"])
            def _vw():
                found = _ca.verify_live_sessions()
                ok_names = [k for k, v in found.items() if v]
                if ok_names:
                    _set_app_feedback(f"\u2713 Verified live sessions: {', '.join(ok_names)}", col["green"])
                    _refresh_apps_tab()
                else:
                    _set_app_feedback("Open WhatsApp / Messenger above and sign in once in Sonu's app window.", col["acc2"])
            threading.Thread(target=_vw, daemon=True).start()

        tk.Button(
            q_row, text="Verify", command=_verify_sessions_now,
            bg=col["input"], fg=col["acc2"], activebackground=col["pri"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 9, "bold"), cursor="hand2", padx=7, pady=2,
        ).pack(side="right", padx=(4, 0))

        def _send_quick_test():
            if _ca is None:
                return
            rec = q_to_entry.get().strip()
            msg = q_msg_entry.get().strip() or "Hello from Sonu AI!"
            plat = q_plat_var.get()
            if not rec:
                _set_app_feedback("\u2717 Enter a contact name or phone number first.", col["red"])
                return
            _set_app_feedback(f"\u23f3 Sending {plat} message to {rec}\u2026", col["acc2"])
            def _sw():
                out_msg = _ca.send_social_message(plat, rec, msg)
                ok_s = out_msg.lower().startswith("message sent")
                _set_app_feedback(out_msg[:95], col["green"] if ok_s else col["acc2"])
                if ok_s:
                    _refresh_apps_tab()
            threading.Thread(target=_sw, daemon=True).start()

        tk.Button(
            q_row, text="Send", command=_send_quick_test,
            bg=col["pri"], fg="#120b14", activebackground=col["acc2"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            font=("Segoe UI", 9, "bold"), cursor="hand2", padx=8, pady=2,
        ).pack(side="right", padx=(4, 0))

        q_menu = tk.OptionMenu(q_row, q_plat_var, "whatsapp", "telegram", "messenger", "facebook", "instagram", "discord")
        q_menu.configure(
            bg=col["input"], fg=col["text"], activebackground=col["pri"],
            activeforeground="#120b14", relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Consolas", 8), cursor="hand2", pady=0,
        )
        q_menu.pack(side="left", padx=(0, 4))

        q_to_entry = tk.Entry(
            q_row, width=11, font=("Consolas", 9), bg=col["input"],
            fg=col["text"], insertbackground=col["text"], borderwidth=0,
            highlightthickness=1, highlightbackground=col["inp_border"],
        )
        q_to_entry.pack(side="left", ipady=2, padx=(0, 4))
        q_to_entry.insert(0, f"+{wa_phone}" if wa_phone else "")

        q_msg_entry = tk.Entry(
            q_row, font=("Segoe UI", 9), bg=col["input"],
            fg=col["text"], insertbackground=col["text"], borderwidth=0,
            highlightthickness=1, highlightbackground=col["inp_border"],
        )
        q_msg_entry.pack(side="left", fill="x", expand=True, ipady=2)
        q_msg_entry.insert(0, "Hi from Sonu AI!")

        self._apps_feedback_lbl = tk.Label(
            c_comp,
            text=f"\u2713 Ready \u00b7 Persistent Engine: {browser_name}",
            bg=col["panel"], fg=col["acc2"],
            font=("Segoe UI", 9, "bold"), wraplength=400, justify="left",
        )
        self._apps_feedback_lbl.pack(anchor="w", padx=12, pady=(2, 6))

    def _open_whatsapp_qr_modal(self):
        """Live WhatsApp QR pairing modal: renders the QR code streamed from
        Sonu's own WhatsApp app window, with one-click Sonu App Login fallback."""
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self._open_whatsapp_qr_modal)
            return
        col = self.col
        old = getattr(self, "_wa_qr_win", None)
        if old is not None:
            try:
                if old.winfo_exists():
                    old.lift()
                    return
            except Exception:
                pass

        qwin = tk.Toplevel(self.root)
        self._wa_qr_win = qwin
        qwin.title("Sonu AI Agent \u2014 WhatsApp QR Login")
        _apply_window_identity(qwin, qwin.title())
        qwin.configure(bg=col["bg"])
        qwin.resizable(False, False)
        qw, qh = 430, 470
        qwin.geometry(f"{qw}x{qh}+{max(40, self.W // 2 - qw // 2)}+{max(30, self.H // 2 - qh // 2)}")

        tk.Label(qwin, text="WHATSAPP QR PAIRING", bg=col["bg"], fg="#25D366",
                 font=("Consolas", 12, "bold")).pack(pady=(12, 2))
        tk.Label(
            qwin,
            text="Open WhatsApp on your phone \u2192 Linked Devices \u2192 Link a Device",
            bg=col["bg"], fg=col["text"], font=("Segoe UI", 9),
            wraplength=395, justify="center",
        ).pack(pady=(0, 8))

        qr_box = tk.Label(
            qwin, text="Loading live WhatsApp QR\u2026",
            bg=col["panel"], fg=col["dim"], font=("Segoe UI", 10),
            width=36, height=15, relief="flat",
            highlightthickness=1, highlightbackground=col["mid"],
        )
        qr_box.pack(padx=24, pady=4)

        st_lbl = tk.Label(
            qwin, text="\u23f3 Starting secure WhatsApp Web session\u2026",
            bg=col["bg"], fg=col["acc2"], font=("Segoe UI", 9, "bold"),
            wraplength=395,
        )
        st_lbl.pack(pady=(6, 6))

        def _on_qr_img(png_bytes: bytes):
            def _u():
                if not qwin.winfo_exists():
                    return
                try:
                    import io as _io
                    im = Image.open(_io.BytesIO(png_bytes))
                    im.load()
                    # v3.0.0: QR modules must stay pixel-crisp — the old
                    # default-resample resize smeared them into an
                    # unscannable "broken" QR. Native size when small;
                    # NEAREST-only when it must shrink.
                    if im.width > 300 or im.height > 300:
                        _nearest = getattr(
                            getattr(Image, "Resampling", Image), "NEAREST", 0)
                        im = im.resize((270, 270), _nearest)
                    ph = ImageTk.PhotoImage(im, master=qwin)
                    self._wa_qr_photo = ph
                    qr_box.configure(image=ph, text="", width=im.width, height=im.height)
                except Exception:
                    pass
            self._safe_ui(_u)

        def _on_qr_status(state_or_msg: str, maybe_msg: str | None = None):
            state = state_or_msg if maybe_msg is not None else "info"
            message = maybe_msg if maybe_msg is not None else state_or_msg
            def _u():
                if not qwin.winfo_exists():
                    return
                fg = col["green"] if state == "connected" else (col["red"] if state == "error" else col["acc2"])
                st_lbl.configure(text=message, fg=fg)
                if state == "connected":
                    sw = getattr(self, "_settings_switch_tab", None)
                    if callable(sw) and getattr(self, "_settings_active_tab", "") == "apps":
                        sw("apps")
            self._safe_ui(_u)

        session_ref = {"s": None}
        try:
            import connected_apps as _ca
            sess = _ca.WhatsAppQRSession(
                on_qr=_on_qr_img,
                on_status=_on_qr_status,
                on_connected=lambda: _on_qr_status("connected", "\u2713 WhatsApp Linked & Active!"),
            )
            session_ref["s"] = sess
            sess.start()
        except Exception as exc:
            st_lbl.configure(text=f"Browser QR fallback ready: {exc}", fg=col["acc2"])

        def _close_qr():
            if session_ref["s"] is not None:
                try:
                    session_ref["s"].stop()
                except Exception:
                    pass
            try:
                qwin.destroy()
            except Exception:
                pass

        def _open_in_app():
            # v3.0.0: never block the Tk mainloop here (the old lambda
            # ran whatsapp_open_browser() synchronously on the UI
            # thread -> "Not Responding" ghost window for up to 25 s).
            st_lbl.configure(text="\u23f3 Opening WhatsApp in its Sonu app window\u2026")

            def _w():
                ok = False
                try:
                    _res = __import__("connected_apps").whatsapp_open_browser()
                    ok = bool(_res.get("ok")) if isinstance(_res, dict) else bool(_res)
                except Exception:
                    ok = False

                def _d():
                    if ok:
                        _close_qr()
                    else:
                        try:
                            if qwin.winfo_exists():
                                st_lbl.configure(
                                    text="Could not open the app window (see log). Scan the QR above or try again.",
                                    fg=col["red"])
                        except Exception:
                            pass

                self._safe_ui(_d)

            threading.Thread(target=_w, daemon=True, name="SonuOpenAppQR").start()


        qwin.protocol("WM_DELETE_WINDOW", _close_qr)

        brow = tk.Frame(qwin, bg=col["bg"])
        brow.pack(fill="x", padx=24, pady=(6, 10))
        tk.Button(
            brow, text="\U0001f310 Open QR in Sonu App Window",
            command=_open_in_app,
            bg="#25D366", fg="#0b1a10", relief="flat", borderwidth=0,
            font=("Segoe UI", 9, "bold"), cursor="hand2", padx=12, pady=5,
        ).pack(side="left")
        tk.Button(
            brow, text="Close", command=_close_qr,
            bg=col["input"], fg=col["text"], relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 9), cursor="hand2", padx=14, pady=5,
        ).pack(side="right")

    def _open_app_async(self, app_key: str) -> None:
        """Open WhatsApp/Telegram in its Sonu window OFF the Tk thread.

        v3.0.0 ROOT-CAUSE FIX for the 'SonuAI (Not Responding)' white
        ghost title bar: the old button commands called
        whatsapp_open_browser() synchronously on the Tk mainloop,
        blocking it for up to 25 s while the native window + page
        loaded — Windows ghosts any window whose UI thread stalls
        longer than ~5 s. The open now runs on a worker thread and
        reports back through _safe_ui.
        """
        def _worker():
            ok = False
            try:
                import connected_apps as _ca

                _fn = (_ca.whatsapp_open_browser if app_key == "whatsapp"
                       else _ca.telegram_open_browser)
                _res = _fn()
                ok = bool(_res.get("ok")) if isinstance(_res, dict) else bool(_res)
            except Exception:
                ok = False

            def _done():
                _fb = getattr(self, "_apps_set_feedback", None)
                _rf = getattr(self, "_refresh_apps_tab_fn", None)
                _label = "WhatsApp Web" if app_key == "whatsapp" else "Telegram Web"
                if callable(_fb):
                    if ok:
                        _fb(f"✓ Opened {_label} in its Sonu app window!",
                            self.col["green"])
                    else:
                        _fb(f"⚠️ {_label} window could not open — see log.",
                            self.col["red"])
                if callable(_rf):
                    try:
                        _rf()
                    except Exception:
                        pass

            self._safe_ui(_done)

        threading.Thread(target=_worker, daemon=True,
                         name="SonuOpenApp").start()

    def _open_telegram_qr_modal(self):
        """Live Telegram QR pairing modal: streams the QR code from Sonu's own
        Telegram app window, with one-click Sonu App Login fallback."""
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self._open_telegram_qr_modal)
            return
        col = self.col
        old = getattr(self, "_tg_qr_win", None)
        if old is not None:
            try:
                if old.winfo_exists():
                    old.lift()
                    return
            except Exception:
                pass

        qwin = tk.Toplevel(self.root)
        self._tg_qr_win = qwin
        qwin.title("Sonu AI Agent \u2014 Telegram QR Login")
        _apply_window_identity(qwin, qwin.title())
        qwin.configure(bg=col["bg"])
        qwin.resizable(False, False)
        qw, qh = 430, 470
        qwin.geometry(f"{qw}x{qh}+{max(40, self.W // 2 - qw // 2)}+{max(30, self.H // 2 - qh // 2)}")

        tk.Label(qwin, text="TELEGRAM QR PAIRING", bg=col["bg"], fg="#2AABEE",
                 font=("Consolas", 12, "bold")).pack(pady=(12, 2))
        tk.Label(
            qwin,
            text="Open Telegram on your phone \u2192 Settings \u2192 Devices \u2192 Link Desktop Device",
            bg=col["bg"], fg=col["text"], font=("Segoe UI", 9),
            wraplength=395, justify="center",
        ).pack(pady=(0, 8))

        qr_box = tk.Label(
            qwin, text="Loading live Telegram QR\u2026",
            bg=col["panel"], fg=col["dim"], font=("Segoe UI", 10),
            width=36, height=15, relief="flat",
            highlightthickness=1, highlightbackground=col["mid"],
        )
        qr_box.pack(padx=24, pady=4)

        st_lbl = tk.Label(
            qwin, text="\u23f3 Starting secure Telegram Web session\u2026",
            bg=col["bg"], fg=col["acc2"], font=("Segoe UI", 9, "bold"),
            wraplength=395,
        )
        st_lbl.pack(pady=(6, 6))

        def _on_qr_img(png_bytes: bytes):
            def _u():
                if not qwin.winfo_exists():
                    return
                try:
                    import io as _io
                    im = Image.open(_io.BytesIO(png_bytes))
                    im.load()
                    # v3.0.0: pixel-crisp QR only (see WhatsApp modal):
                    # native size, or NEAREST shrink — never the old
                    # default-resample smear.
                    if im.width > 300 or im.height > 300:
                        _nearest = getattr(
                            getattr(Image, "Resampling", Image), "NEAREST", 0)
                        im = im.resize((270, 270), _nearest)
                    ph = ImageTk.PhotoImage(im, master=qwin)
                    self._tg_qr_photo = ph
                    qr_box.configure(image=ph, text="", width=im.width, height=im.height)
                except Exception:
                    pass
            self._safe_ui(_u)

        def _on_qr_status(state_or_msg: str, maybe_msg: str | None = None):
            state = state_or_msg if maybe_msg is not None else "info"
            message = maybe_msg if maybe_msg is not None else state_or_msg
            def _u():
                if not qwin.winfo_exists():
                    return
                fg = col["green"] if state == "connected" else (col["red"] if state == "error" else col["acc2"])
                st_lbl.configure(text=message, fg=fg)
                if state == "connected":
                    sw = getattr(self, "_settings_switch_tab", None)
                    if callable(sw) and getattr(self, "_settings_active_tab", "") == "apps":
                        sw("apps")
            self._safe_ui(_u)

        session_ref = {"s": None}
        try:
            import connected_apps as _ca
            sess = _ca.TelegramQRSession(
                on_qr=_on_qr_img,
                on_status=_on_qr_status,
                on_connected=lambda: _on_qr_status("connected", "\u2713 Telegram Linked & Active!"),
            )
            session_ref["s"] = sess
            sess.start()
        except Exception as exc:
            st_lbl.configure(text=f"Browser QR fallback ready: {exc}", fg=col["acc2"])

        def _close_qr():
            if session_ref["s"] is not None:
                try:
                    session_ref["s"].stop()
                except Exception:
                    pass
            try:
                qwin.destroy()
            except Exception:
                pass

        def _open_in_app():
            # v3.0.0: never block the Tk mainloop here (the old lambda
            # ran telegram_open_browser() synchronously on the UI
            # thread -> "Not Responding" ghost window for up to 25 s).
            st_lbl.configure(text="\u23f3 Opening Telegram in its Sonu app window\u2026")

            def _w():
                ok = False
                try:
                    _res = __import__("connected_apps").telegram_open_browser()
                    ok = bool(_res.get("ok")) if isinstance(_res, dict) else bool(_res)
                except Exception:
                    ok = False

                def _d():
                    if ok:
                        _close_qr()
                    else:
                        try:
                            if qwin.winfo_exists():
                                st_lbl.configure(
                                    text="Could not open the app window (see log). Scan the QR above or try again.",
                                    fg=col["red"])
                        except Exception:
                            pass

                self._safe_ui(_d)

            threading.Thread(target=_w, daemon=True, name="SonuOpenAppQR").start()


        qwin.protocol("WM_DELETE_WINDOW", _close_qr)

        brow = tk.Frame(qwin, bg=col["bg"])
        brow.pack(fill="x", padx=24, pady=(6, 10))
        tk.Button(
            brow, text="\U0001f310 Open QR in Sonu App Window",
            command=_open_in_app,
            bg="#2AABEE", fg="#071620", relief="flat", borderwidth=0,
            font=("Segoe UI", 9, "bold"), cursor="hand2", padx=12, pady=5,
        ).pack(side="left")
        tk.Button(
            brow, text="Close", command=_close_qr,
            bg=col["input"], fg=col["text"], relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 9), cursor="hand2", padx=14, pady=5,
        ).pack(side="right")

    def on_mobile_bridge_status(self, snap: dict):
        """Live UI callback invoked when a phone pairs, disconnects, or switches headphone route."""
        self._mobile_connected = bool((snap or {}).get("connected", False))
        self._safe_ui(self._refresh_chat_status)
        def _u():
            sw = getattr(self, "_settings_switch_tab", None)
            if callable(sw) and getattr(self, "_settings_active_tab", "") == "apps":
                try:
                    sw("apps")
                except Exception:
                    pass
        self._safe_ui(_u)

    def open_mobile_connect_modal(self):
        """Show one QR for the authenticated phone bridge, with optional cross-network HTTPS routing."""
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self.open_mobile_connect_modal)
            return
        col = self.col
        old = getattr(self, "_mob_qr_win", None)
        if old is not None:
            try:
                if old.winfo_exists():
                    old.lift()
                    return
            except Exception:
                pass

        from core.mobile.mobile_bridge import get_mobile_bridge
        bridge = get_mobile_bridge()
        try:
            bridge.start()
            initial_mobile_snapshot = bridge.get_status_snapshot()
        except Exception:
            initial_mobile_snapshot = {}
        initial_remote_mode = bool(initial_mobile_snapshot.get("anywhere_internet_mode"))
        remote_pending = {"value": False}
        if (
            not initial_remote_mode
            and not bool(initial_mobile_snapshot.get("anywhere_internet_mode_user_opt_in"))
        ):
            try:
                from tkinter import messagebox
                remote_pending["value"] = bool(messagebox.askyesno(
                    "One QR · any network",
                    "To let this one QR connect when your phone is on mobile data or a different Wi-Fi, SonuAI can open an authenticated HTTPS tunnel to this PC. This exposes the paired bridge to the internet; screen, camera, and microphone capture still require separate consent. Enable cross-network pairing?",
                    parent=self.root,
                ))
            except Exception:
                remote_pending["value"] = False

        qwin = tk.Toplevel(self.root)
        self._mob_qr_win = qwin
        qwin.title("SONU AI \u2014 Mobile Connect (One QR · Any Network)")
        _apply_window_identity(qwin, qwin.title())
        qwin.configure(bg=col["bg"])
        qwin.resizable(False, False)
        qw, qh = 470, 560
        qwin.geometry(f"{qw}x{qh}+{max(40, self.W // 2 - qw // 2)}+{max(30, self.H // 2 - qh // 2)}")

        tk.Label(
            qwin, text="SONU AI MOBILE \u00b7 1-TO-1 PERMANENT BOND",
            bg=col["bg"], fg="#10B981", font=("Consolas", 12, "bold"),
        ).pack(pady=(12, 2))
        tk.Label(
            qwin,
            text=(
                "One QR pairs the phone. When the secure HTTPS route is READY, it works over mobile data or any Wi-Fi; without that route, only the same local network can connect.\n"
                "Reconnect needs the PC and internet to stay available. Screen, camera, and microphone capture still require separate consent."
            ),
            bg=col["bg"], fg=col["text"], font=("Segoe UI", 9),
            wraplength=435, justify="center",
        ).pack(pady=(0, 8))

        qr_box = tk.Label(
            qwin, text="Generating secure QR Code\u2026",
            bg=col["panel"], fg=col["dim"], font=("Segoe UI", 10),
            width=36, height=14, relief="flat",
            highlightthickness=1, highlightbackground=col["mid"],
        )
        qr_box.pack(padx=24, pady=4)

        url_lbl = tk.Label(
            qwin, text="", bg=col["bg"], fg=col["dim"],
            font=("Consolas", 8), wraplength=420, justify="center",
        )
        url_lbl.pack(pady=(2, 2))

        st_lbl = tk.Label(
            qwin, text="\u23f3 Waiting for phone to scan QR Code\u2026",
            bg=col["bg"], fg=col["acc2"], font=("Segoe UI", 9, "bold"),
            wraplength=420, justify="center",
        )
        st_lbl.pack(pady=(4, 6))

        last_qr_wan = {"wan": "", "internet_mode": False}

        def _render_current_qr():
            try:
                import io as _io
                mb = get_mobile_bridge()
                mb.start()
                snap_now = mb.get_status_snapshot()
                wan_now = str(snap_now.get("wan_url") or "")
                internet_mode_now = bool(snap_now.get("anywhere_internet_mode", False)) or bool(remote_pending["value"])
                last_qr_wan["wan"] = wan_now
                last_qr_wan["internet_mode"] = internet_mode_now
                if internet_mode_now and not wan_now:
                    self._mob_qr_photo = None
                    qr_box.configure(
                        image="", text="Waiting for HTTPS tunnel…", width=36, height=14,
                        fg=col["acc2"],
                    )
                    url_lbl.configure(text="")
                    st_lbl.configure(
                        text="Waiting for the secure HTTPS route. The single QR will appear only when the cross-network address is ready.",
                        fg=col["acc2"],
                    )
                    return
                pair_url = mb.get_pairing_url()
                # v3.0.0: integer-module rendering at display size —
                # NO resampling afterwards (non-integer scaling bent
                # module widths and broke phone scans).
                from core.mobile.qr_generator import (
                    render_qr_png_bytes_for_display)
                png_b = render_qr_png_bytes_for_display(pair_url, target_px=270)
                im = Image.open(_io.BytesIO(png_b))
                im.load()
                ph = ImageTk.PhotoImage(im, master=qwin)
                self._mob_qr_photo = ph
                qr_box.configure(image=ph, text="", width=im.width, height=im.height)
                url_lbl.configure(text=pair_url)
                if wan_now:
                    st_lbl.configure(
                        text="HTTPS remote route READY · scan from Wi-Fi or mobile data.",
                        fg=col["green"],
                    )
                else:
                    st_lbl.configure(
                        text="LAN-only QR · the phone must be on the same local network. Enable Any Network for the HTTPS route.",
                        fg=col["acc2"],
                    )
            except Exception as _qe:
                st_lbl.configure(text=f"QR is not ready: {_qe}", fg=col["red"])

        _render_current_qr()

        poll_alive = {"run": True}

        def _poll_device_status():
            if not poll_alive["run"] or not qwin.winfo_exists():
                return
            try:
                from core.mobile.mobile_bridge import get_mobile_bridge
                snap = get_mobile_bridge().get_status_snapshot()
                cur_wan = str(snap.get("wan_url") or "")
                if snap.get("anywhere_internet_mode"):
                    remote_pending["value"] = False
                cur_remote_mode = bool(snap.get("anywhere_internet_mode", False)) or bool(remote_pending["value"])
                remote_button = remote_btn_ref.get("button")
                if remote_button is not None:
                    if snap.get("tunnel_active"):
                        remote_button.configure(text="HTTPS ready", state="disabled")
                    elif snap.get("anywhere_internet_mode") and str(snap.get("tunnel_provider") or "") == "lan_and_stun":
                        remote_button.configure(text="Retry HTTPS", state="normal")
                    elif cur_remote_mode:
                        remote_button.configure(text="Waiting for HTTPS…", state="disabled")
                    else:
                        remote_button.configure(text="Enable Any Network", state="normal")
                if (cur_wan != last_qr_wan["wan"]
                        or cur_remote_mode != last_qr_wan["internet_mode"]):
                    _render_current_qr()
                if snap.get("connected") and snap.get("primary_device"):
                    d = snap["primary_device"]
                    route = {
                        "bluetooth_headset": "Bluetooth Earbuds",
                        "wired_headset": "Wired Headphones",
                        "phone_earpiece": "Earpiece",
                        "phone_speaker": "Phone Speaker",
                    }.get(str(d.get("audio_route") or ""), "Auto Audio")
                    st_lbl.configure(
                        text=(
                            f"LOCKED 1-TO-1 & ONLINE: {d.get('device_name')} ({d.get('model')}) \u00b7 "
                            f"{d.get('battery_pct', 100)}% \u00b7 {route} \u00b7 "
                            f"{str(d.get('network_type') or 'Online').upper()}"
                        ),
                        fg=col["green"],
                    )
                elif snap.get("device_locked"):
                    st_lbl.configure(
                        text=(
                            f"Permanently Bound to: {snap.get('bound_device_name') or 'Bound Phone'} "
                            "\u2014 Auto-Reconnecting (2nd devices blocked; click Unbind to switch phones)."
                        ),
                        fg="#38BDF8",
                    )
                else:
                    if snap.get("tunnel_active"):
                        route_hint = " · HTTPS remote route READY (Wi-Fi / mobile data)"
                    elif snap.get("anywhere_internet_mode") and str(snap.get("tunnel_provider") or "") == "lan_and_stun":
                        route_hint = " · HTTPS tunnel unavailable; cross-network QR withheld"
                    elif snap.get("anywhere_internet_mode"):
                        route_hint = " · secure internet tunnel starting"
                    else:
                        route_hint = " · LAN only (same local network)"
                    st_lbl.configure(
                        text=f"Bridge {snap.get('lan_ip')}:{snap.get('port')}{route_hint}",
                        fg=col["acc2"],
                    )
            except Exception:
                pass
            if poll_alive["run"] and qwin.winfo_exists():
                qwin.after(1500, _poll_device_status)

        qwin.after(600, _poll_device_status)

        def _close_mob_qr():
            poll_alive["run"] = False
            try:
                qwin.destroy()
            except Exception:
                pass

        qwin.protocol("WM_DELETE_WINDOW", _close_mob_qr)

        brow = tk.Frame(qwin, bg=col["bg"])
        brow.pack(fill="x", padx=16, pady=(6, 10))
        remote_btn_ref = {"button": None}

        def _start_cross_network_pairing(already_confirmed=False):
            if not already_confirmed:
                try:
                    from tkinter import messagebox
                    confirmed = messagebox.askyesno(
                        "Enable Any Network pairing",
                        "Start an authenticated HTTPS tunnel so this single QR works over mobile data and different Wi-Fi networks? The PC bridge becomes internet-reachable; capture permissions remain separate.",
                        parent=qwin,
                    )
                except Exception:
                    confirmed = False
                if not confirmed:
                    return
            remote_pending["value"] = True
            last_qr_wan["internet_mode"] = True
            qr_box.configure(image="", text="Waiting for HTTPS tunnel…", width=36, height=14, fg=col["acc2"])
            url_lbl.configure(text="")
            st_lbl.configure(text="Starting the authenticated cross-network route; the one QR will appear when ready.", fg=col["acc2"])
            button = remote_btn_ref.get("button")
            if button is not None:
                try:
                    button.configure(text="Starting…", state="disabled")
                except Exception:
                    pass

            def _enable_remote_worker():
                error = ""
                result = {}
                try:
                    result = bridge.set_anywhere_internet_mode(True)
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"

                def _finish_enable():
                    if not qwin.winfo_exists():
                        return
                    if error:
                        if button is not None:
                            button.configure(text="Retry HTTPS", state="normal")
                        st_lbl.configure(
                            text=f"Could not start the cross-network route: {error[:180]}. No LAN-only QR was substituted.",
                            fg=col["red"],
                        )
                        return
                    remote_pending["value"] = False
                    snap_enabled = result or bridge.get_status_snapshot()
                    if button is not None:
                        if snap_enabled.get("tunnel_active"):
                            button.configure(text="HTTPS ready", state="disabled")
                        else:
                            button.configure(text="Waiting for HTTPS…", state="disabled")
                    _render_current_qr()

                self._safe_ui(_finish_enable)

            threading.Thread(target=_enable_remote_worker, daemon=True, name="SonuMobileAnyNetworkPairing").start()

        def _copy_pair_url():
            try:
                if remote_pending["value"]:
                    st_lbl.configure(text="The universal HTTPS address is not ready yet; no link was copied.", fg=col["acc2"])
                    return
                u = bridge.get_pairing_url()
                self.root.clipboard_clear()
                self.root.clipboard_append(u)
                st_lbl.configure(text="Pairing link copied. Keep it private.", fg=col["green"])
            except Exception as exc:
                st_lbl.configure(text=f"Pairing link unavailable yet: {exc}", fg=col["acc2"])

        def _regen_qr():

            try:
                from core.mobile.mobile_bridge import get_mobile_bridge
                get_mobile_bridge().regenerate_pair_token()
                _render_current_qr()
                st_lbl.configure(text="\u2713 Unbound old phone & generated fresh 256-bit QR Code!", fg=col["green"])
            except Exception:
                pass

        tk.Button(
            brow, text="Copy Link", command=_copy_pair_url,
            bg="#10B981", fg="#051b14", relief="flat", borderwidth=0,
            font=("Segoe UI", 9, "bold"), cursor="hand2", padx=12, pady=5,
        ).pack(side="left")
        tk.Button(
            brow, text="Unbind / New QR", command=_regen_qr,
            bg=col["pri"], fg="#120b14", relief="flat", borderwidth=0,
            font=("Segoe UI", 9, "bold"), cursor="hand2", padx=8, pady=5,
        ).pack(side="left", padx=(6, 0))
        remote_btn = tk.Button(
            brow,
            text=("HTTPS ready" if initial_mobile_snapshot.get("tunnel_active") else "Waiting for HTTPS…")
                 if initial_remote_mode else "Enable Any Network",
            command=_start_cross_network_pairing,
            bg="#0F766E", fg="#FFFFFF", activebackground="#0D9488",
            activeforeground="#FFFFFF", relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), cursor="hand2", padx=7, pady=5,
        )
        remote_btn.pack(side="left", padx=(6, 0))
        remote_btn_ref["button"] = remote_btn
        if initial_remote_mode or remote_pending["value"]:
            remote_btn.configure(state="disabled")
        if remote_pending["value"]:
            remote_btn.configure(text="Starting…")
        tk.Button(
            brow, text="Close", command=_close_mob_qr,
            bg=col["input"], fg=col["text"], relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=col["mid"],
            font=("Segoe UI", 9), cursor="hand2", padx=14, pady=5,
        ).pack(side="right")
        if remote_pending["value"]:
            _start_cross_network_pairing(already_confirmed=True)

    def _settings_rerun_wizard(self):
        try:
            self._settings_win.destroy()
        except Exception:
            pass
        self._deck_command("__rerun_wizard__")

    def _settings_toggle_screen(self):
        """Backward-compatible alias for the consolidated Privacy settings tab."""
        self._settings_save_privacy()


    def _settings_pick_brain(self):
        """Toggle agent brain route; Groq requires a saved key."""
        try:
            from providers import set_brain, groq_configured
            choice = self._brain_var.get()
            if choice == "groq" and not groq_configured():
                # keep radio on google until a key exists
                self._brain_var.set("google")
                if getattr(self, "_brain_status", None) is not None:
                    self._brain_status.configure(
                        text="\u2717 save a Groq key first", fg=self.col["red"])
                return
            set_brain(choice)
            if getattr(self, "_brain_status", None) is not None:
                if choice == "groq":
                    self._brain_status.configure(
                        text="\u2713 Groq active for plan + text",
                        fg=self.col["green"])
                else:
                    self._brain_status.configure(
                        text="Google (default) \u2014 all workloads",
                        fg=self.col["green"])
            self.write_log(f"SYS: Agent brain -> {choice} (Settings).")
        except Exception as e:
            print(f"[UI] brain toggle failed: {e}")

    def _settings_pick_gemini_model(self, choice=None):
        """Persist the selected free Gemini text model immediately."""
        try:
            from providers import save_config as _psave
            m = (self._gemini_model_var.get() or "").strip()
            if m:
                _psave({"gemini_text_model": m})
                self.write_log(f"SYS: Gemini text model -> {m} (Settings).")
                if getattr(self, "_api_status", None) is not None:
                    self._api_status.configure(
                        text=f"\u2713 model saved \u2014 {m}",
                        fg=self.col["green"])
        except Exception as e:
            print(f"[UI] gemini model save failed: {e}")

    def _settings_save_grok(self):
        """Persist Groq API key + model; does not enable the toggle alone."""
        raw = (self._grok_key_entry.get() or "").strip()
        try:
            from providers import migrate_groq_model as _mgm
        except Exception:
            def _mgm(m): return m
        model = _mgm((self._grok_model_var.get() or "").strip()) \
            or "openai/gpt-oss-120b"
        if not raw:
            if getattr(self, "_brain_status", None) is not None:
                self._brain_status.configure(
                    text="\u2717 Enter a Groq API key first", fg=self.col["red"])
            return
        try:
            from providers import set_grok_key, CONFIG_PATH as _PV_PATH
            from core.security import keyring as _kr
            set_grok_key(raw, model=model)
            _gbadge = " 🔒 DPAPI" if _kr.file_is_secured(_PV_PATH) else ""
            if getattr(self, "_brain_status", None) is not None:
                self._brain_status.configure(
                    text="\u2713 Groq key saved" + _gbadge, fg=self.col["green"])
            self.write_log("SYS: Groq API key saved (Settings).")
        except Exception as e:
            if getattr(self, "_brain_status", None) is not None:
                self._brain_status.configure(
                    text=f"\u2717 save failed: {e}", fg=self.col["red"])

    def _settings_save_api(self):
        raw = self._set_api_entry.get().strip()
        if not raw or set(raw) <= set("\u2022\u00b7. "):
            self._api_status.configure(
                text="\u2717 Enter an API key first", fg=self.col["red"])
            return
        try:
            from core.security import keyring as _kr
            cfg = _kr.load_json(API_FILE)
            cfg["gemini_api_key"] = raw
            _kr.save_json(API_FILE, cfg)
            _badge = " 🔒 DPAPI" if _kr.file_is_secured(API_FILE) else ""
            if getattr(self, "setup_frame", None) is not None:
                try:
                    self.setup_frame.destroy()
                    self.setup_frame = None
                except Exception:
                    pass
            self._api_key_ready = True
            self._api_status.configure(text="✓ saved" + _badge,
                                       fg=self.col["green"])
            self.write_log("SYS: Gemini API key saved (Settings).")
        except Exception as e:
            self._api_status.configure(text=f"\u2717 {e}",
                                       fg=self.col["red"])

    # ── Customizable Bottom-Right Composer Suite (v1.5.8) ──────────────────

    _COMPOSER_DEFAULTS = {
        "font_size": 10,              # 9 | 10 | 12 | 14
        "height_mode": "standard",    # compact (44) | standard (54) | expanded (76)
        "send_mode": "enter",         # enter | ctrl_enter
        "border_style": "rose",       # rose | glow | matte | gold
        "placeholder": "",            # custom placeholder ("" -> default)
        "quick_prompts": [
            "Summarize what is on my screen right now",
            "Check my PC health, CPU & RAM status",
            "Give me today's daily briefing",
            "Translate my clipboard text to Bangla",
        ],
    }

    def _load_composer_cfg(self) -> dict:
        cfg = dict(self._COMPOSER_DEFAULTS)
        cfg["quick_prompts"] = list(self._COMPOSER_DEFAULTS["quick_prompts"])
        try:
            import user_profile as _up
            raw = _up._read_json(_up.PROFILE_PATH).get("composer")
            if isinstance(raw, dict):
                if raw.get("font_size") in (9, 10, 12, 14):
                    cfg["font_size"] = int(raw["font_size"])
                if raw.get("height_mode") in ("compact", "standard", "expanded"):
                    cfg["height_mode"] = str(raw["height_mode"])
                if raw.get("send_mode") in ("enter", "ctrl_enter"):
                    cfg["send_mode"] = str(raw["send_mode"])
                if raw.get("border_style") in ("rose", "glow", "matte", "gold"):
                    cfg["border_style"] = str(raw["border_style"])
                if isinstance(raw.get("placeholder"), str):
                    cfg["placeholder"] = raw["placeholder"][:90]
                if isinstance(raw.get("quick_prompts"), list) and raw["quick_prompts"]:
                    cfg["quick_prompts"] = [str(x)[:160] for x in raw["quick_prompts"][:10] if str(x).strip()]
        except Exception:
            pass
        return cfg

    def _save_composer_cfg(self):
        try:
            import user_profile as _up
            _up.save_profile({"composer": dict(self._composer_cfg)})
        except Exception:
            pass

    def _composer_box_height(self) -> int:
        hm = (getattr(self, "_composer_cfg", None) or {}).get("height_mode", "standard")
        return 86 if hm == "compact" else (112 if hm == "expanded" else 96)

    def _composer_active_placeholder(self) -> str:
        if not getattr(self, "_agent_power", True):
            return "\U0001f512 Agent is OFF \u2014 Turn ON to type or speak\u2026"
        custom = ((getattr(self, "_composer_cfg", None) or {}).get("placeholder") or "").strip()
        if custom:
            return custom
        lang = str(getattr(self, "_lang", "hi") or "hi").lower()
        if lang == "hi":
            return "Sonu \u0938\u0947 \u0915\u0939\u0947\u0902\u2026"
        if lang == "bn":
            return "Sonu-\u0995\u09c7 \u09ac\u09b2\u09c1\u09a8\u2026"
        return "Tell Sonu\u2026"

    def _composer_hint_string(self) -> str:
        if not getattr(self, "_agent_power", True):
            return "\U0001f512 AGENT OFF \u00b7 LOCKED"
        sm = (getattr(self, "_composer_cfg", None) or {}).get("send_mode", "enter")
        base = "CTRL+ENTER TO SEND" if sm == "ctrl_enter" else "ENTER TO SEND"
        txt = self._get_input()
        n = len(txt)
        if n > 0:
            return f"{base} \u00b7 {n}"
        return base

    def _open_composer_plus_menu(self):
        """Clean popup menu on the '+' button inside the unified composer card
        (replaces the old clutter bar above the composer)."""
        if not getattr(self, "_agent_power", True):
            return
        col = self.col
        m = tk.Menu(
            self.root, tearoff=0,
            bg=col["panel"], fg=col["text"],
            activebackground=col["pri"], activeforeground="#120b14",
            font=("Segoe UI", 9), relief="flat", borderwidth=1,
        )
        m.add_command(label="\U0001f4cb  Paste from clipboard", command=self._composer_paste)
        m.add_command(label="\u26a1  Quick prompts\u2026", command=self._open_quick_prompts_menu)
        m.add_command(label="\U0001f9f9  Clear text", command=self._composer_clear)
        m.add_separator()
        m.add_command(label="\u25b1  Open Projects", command=self._nav_projects)
        try:
            btn = getattr(self, "_attach_btn", None)
            bx = btn.winfo_rootx() if btn else self.root.winfo_pointerx()
            by = (btn.winfo_rooty() - 118) if btn else self.root.winfo_pointery()
            m.tk_popup(bx, max(20, by))
        finally:
            m.grab_release()

    def _draw_composer_plus_pill(self, hover: bool = False):
        """Render a perfectly centered 4x-supersampled '+' icon button
        on the bottom-left of the unified composer card (matches new.png)."""
        cv = getattr(self, "_attach_canvas", None)
        if cv is None or not cv.winfo_exists():
            return
        cv.delete("all")
        p_on = getattr(self, "_agent_power", True)
        card_fill = "#181018" if p_on else "#140d14"
        cv.configure(bg=card_fill, cursor="hand2" if p_on else "arrow")
        if hover and p_on:
            self._rrect(cv, 1, 1, 27, 27, 7, "#2a1b29", "#5c3752", 1)
        fg_hex = "#6e5869" if not p_on else ("#f6dce9" if hover else "#cbb3c4")
        key = ("plus_vec", fg_hex)
        if key not in self._composer_icons:
            S = 4
            sz = 20
            im = Image.new("RGBA", (sz * S, sz * S), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            mid = (sz * S) // 2
            arm = 5 * S
            w = max(2, int(1.8 * S))
            rgb = tuple(int(fg_hex[i:i + 2], 16) for i in (1, 3, 5)) + (255,)
            d.rounded_rectangle([mid - arm, mid - w // 2, mid + arm, mid + w // 2],
                                radius=w // 2, fill=rgb)
            d.rounded_rectangle([mid - w // 2, mid - arm, mid + w // 2, mid + arm],
                                radius=w // 2, fill=rgb)
            im = im.resize((sz, sz), Image.LANCZOS)
            self._composer_icons[key] = ImageTk.PhotoImage(im, master=cv)
        cv.create_image(14, 14, image=self._composer_icons[key])

    def _draw_composer_send_pill(self, hover: bool = False):
        """Render smooth 4x-supersampled rose rounded-square '↗' send button
        matching new.png inside the bottom-right of the unified composer card."""
        cv = getattr(self, "_send_canvas", None)
        if cv is None or not cv.winfo_exists():
            return
        cv.delete("all")
        p_on = getattr(self, "_agent_power", True)
        card_fill = "#181018" if p_on else "#140d14"
        cv.configure(bg=card_fill, cursor="hand2" if p_on else "arrow")
        if not p_on:
            fill_hex, bd_hex, fg_hex = "#261824", "#3d293a", "#6e5869"
        elif hover:
            fill_hex, bd_hex, fg_hex = "#a64c78", "#e9a0c0", "#ffffff"
        else:
            fill_hex, bd_hex, fg_hex = "#8d4166", "#c2789d", "#ffe9f6"
        self._rrect(cv, 1, 1, 33, 29, 8, fill_hex, bd_hex, 1)
        try:
            key = ("send_arrow", fg_hex)
            if key not in self._composer_icons:
                self._composer_icons[key] = _icons.glyph_photo(
                    "\u2197", 14, fg_hex, master=self.root)
            cv.create_image(17, 15, image=self._composer_icons[key])
        except Exception:
            cv.create_text(17, 15, text="\u2197", fill=fg_hex,
                           font=("Segoe UI", 11, "bold"))

    def _build_input_bar(self, lw: int, y: int):
        # Unified sleek 2-tier rounded card composer matching new.png (v1.5.9).
        # Top toolbar & Customize button removed per user request.
        col = self.col
        self._composer_cfg = self._load_composer_cfg()
        self._inp_focused  = False
        self._cmp_bar      = None
        self._cmp_paste_btn  = None
        self._cmp_clear_btn  = None
        self._cmp_prompt_btn = None
        self._cmp_cust_btn   = None

        card_bg = "#181018"
        x0      = self.W - self.CHW + 12
        cw      = self.CHW - 24
        card_h  = self._composer_box_height()

        self._input_text = tk.Text(
            self.root,
            fg=col["text"], bg=card_bg,
            insertbackground=col["pri"],
            selectbackground="#6d2b4e",
            selectforeground="#ffffff",
            borderwidth=0,
            font=("Segoe UI", int(self._composer_cfg.get("font_size", 10))),
            wrap="word",
            height=2,
            padx=6, pady=4,
            undo=True,
            highlightthickness=0,   # rounded bar is drawn on the bg canvas
            highlightcolor=col["pri"],
        )
        self._input_text.bind("<Return>", self._on_return_key)
        self._input_text.bind("<KP_Enter>", self._on_return_key)
        self._input_text.bind("<Control-Return>", self._on_input_submit)
        self._input_text.bind("<Control-KP_Enter>", self._on_input_submit)
        self._input_text.bind("<Shift-Return>", self._on_newline)
        self._input_text.bind("<Shift-KP_Enter>", self._on_newline)
        self._input_text.bind("<Control-a>", self._on_select_all)
        self._input_text.bind("<Control-A>", self._on_select_all)
        self._input_text.bind("<Up>", self._on_hist_prev)
        self._input_text.bind("<Down>", self._on_hist_next)
        self._input_text.bind("<Button-3>", self._show_input_context_menu)

        # Placeholder lives INSIDE the Text widget.
        self._ph_text   = self._composer_active_placeholder()
        self._ph_active = True
        try:
            self._input_text.insert("1.0", self._ph_text, ("ph",))
            self._input_text.tag_configure("ph", foreground="#8e7789")
        except Exception:
            pass
        self._input_text.bind("<Key>", self._on_input_key)
        self._input_text.bind("<<Paste>>", self._on_input_paste_guard)
        self._input_text.bind("<FocusIn>", self._on_input_focus)
        self._input_text.bind("<FocusOut>", self._on_input_blur)
        self._input_text.bind("<KeyRelease>", self._sync_placeholder)
        self._input_text.bind("<ButtonRelease-1>", self._sync_placeholder)

        self._cmd_history = []
        self._hist_idx    = -1
        self._draft       = ""

        # Smooth-rendered glyph images (4x supersample + LANCZOS).
        self._composer_icons = {}
        try:
            self._composer_icons["plus"] = _icons.photo(
                "plus", 15, "#cdb5c6", master=self.root)
        except Exception:
            self._composer_icons = {}

        # Bottom-left crisp anti-aliased '+' button inside the unified rounded card
        self._attach_canvas = tk.Canvas(
            self.root, width=28, height=28, bg=card_bg,
            highlightthickness=0, borderwidth=0, relief="flat", cursor="hand2",
        )
        self._attach_btn = self._attach_canvas
        self._attach_canvas.bind("<Button-1>", lambda _e: self._open_composer_plus_menu())
        self._attach_canvas.bind("<Enter>", lambda _e: self._draw_composer_plus_pill(True))
        self._attach_canvas.bind("<Leave>", lambda _e: self._draw_composer_plus_pill(False))
        self._draw_composer_plus_pill(False)

        # Bottom-center 'ENTER TO SEND' subtle hint label inside the card
        self._send_hint = tk.Label(
            self.root, text=self._composer_hint_string(),
            bg=card_bg, fg="#887083", font=("Consolas", 7),
            anchor="center",
        )

        # Bottom-right smooth anti-aliased rounded-square '↗' send pill
        self._send_canvas = tk.Canvas(
            self.root, width=34, height=30, bg=card_bg,
            highlightthickness=0, borderwidth=0, cursor="hand2",
        )
        self._send_btn = None
        self._send_canvas.bind(
            "<Button-1>",
            lambda e: self._on_input_submit(e) if getattr(self, "_agent_power", True) else None,
        )
        self._send_canvas.bind("<Enter>", lambda _e: self._draw_composer_send_pill(True))
        self._send_canvas.bind("<Leave>", lambda _e: self._draw_composer_send_pill(False))
        self._draw_composer_send_pill(False)

        # Initial placement (refined immediately by _relayout)
        cy = self.H - 92 - card_h
        self._input_text.place(x=x0 + 10, y=cy + 8, width=cw - 20, height=card_h - 46)
        self._attach_btn.place(x=x0 + 10, y=cy + card_h - 35, width=28, height=28)
        self._send_hint.place(x=x0 + 46, y=cy + card_h - 29, width=cw - 96, height=18)
        self._send_canvas.place(x=x0 + cw - 44, y=cy + card_h - 37, width=34, height=30)

        # Bottom-right clickable TITON developer credit (URL hidden; click opens browser)
        self._titon_footer_lbl = tk.Label(
            self.root, text="TITON",
            bg=col["panel"], fg=col["acc2"],
            font=("Consolas", 7, "bold"), cursor="hand2", padx=0, pady=0,
        )
        self._titon_footer_lbl.bind("<Button-1>", self._open_developer_link)
        self._titon_footer_lbl.bind("<Enter>", lambda _e: self._titon_footer_lbl.configure(
            fg=self.col["pri"], font=("Consolas", 7, "bold", "underline")))
        self._titon_footer_lbl.bind("<Leave>", lambda _e: self._titon_footer_lbl.configure(
            fg=self.col["acc2"], font=("Consolas", 7, "bold")))

    def _on_return_key(self, event=None):
        if not getattr(self, "_agent_power", True):
            return "break"
        sm = (getattr(self, "_composer_cfg", None) or {}).get("send_mode", "enter")
        if sm == "ctrl_enter":
            return self._on_newline(event)
        return self._on_input_submit(event)

    def _on_select_all(self, _event=None):
        if not getattr(self, "_agent_power", True) or getattr(self, "_ph_active", False):
            return "break"
        try:
            self._input_text.tag_add("sel", "1.0", "end-1c")
        except Exception:
            pass
        return "break"

    def _on_input_paste_guard(self, _event=None):
        if not getattr(self, "_agent_power", True):
            return "break"
        if getattr(self, "_ph_active", False):
            try:
                self._input_text.delete("1.0", "end")
                self._ph_active = False
            except Exception:
                pass
        self.root.after(10, self._update_composer_hint)

    def _composer_paste(self):
        if not getattr(self, "_agent_power", True):
            return
        try:
            clip = self.root.clipboard_get()
            if not clip:
                return
            if getattr(self, "_ph_active", False):
                self._input_text.delete("1.0", "end")
                self._ph_active = False
            self._input_text.insert(tk.INSERT, clip)
            self._input_text.focus_set()
            self._update_composer_hint()
        except Exception:
            pass

    def _composer_clear(self):
        if not getattr(self, "_agent_power", True):
            return
        self._set_input("")
        self._update_composer_hint()

    def _show_input_context_menu(self, event):
        if not getattr(self, "_agent_power", True):
            return "break"
        col = self.col
        m = tk.Menu(self.root, tearoff=0, bg=col["input"], fg=col["text"],
                    activebackground=col["pri"], activeforeground=col["bg"],
                    font=("Segoe UI", 9))
        m.add_command(label="Cut", command=lambda: self._input_text.event_generate("<<Cut>>"))
        m.add_command(label="Copy", command=lambda: self._input_text.event_generate("<<Copy>>"))
        m.add_command(label="Paste", command=self._composer_paste)
        m.add_command(label="Select All", command=self._on_select_all)
        m.add_separator()
        m.add_command(label="Clear Text", command=self._composer_clear)
        m.add_command(label="\u2699 Customize Text Box\u2026", command=self._open_composer_customizer)
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            m.grab_release()
        return "break"

    def _open_quick_prompts_menu(self):
        if not getattr(self, "_agent_power", True):
            return
        col = self.col
        m = tk.Menu(self.root, tearoff=0, bg=col["input"], fg=col["text"],
                    activebackground=col["pri"], activeforeground=col["bg"],
                    font=("Segoe UI", 9))
        prompts = (self._composer_cfg.get("quick_prompts")
                   or self._COMPOSER_DEFAULTS["quick_prompts"])
        for p in prompts:
            def _pick(_p=p):
                self._set_input(_p)
                self._input_text.focus_set()
                self._update_composer_hint()
            lbl = p if len(p) <= 44 else p[:41] + "\u2026"
            m.add_command(label=f"\u26a1 {lbl}", command=_pick)
        cur = self._get_input().strip()
        if cur:
            m.add_separator()
            def _save_cur():
                lst = list(self._composer_cfg.get("quick_prompts") or [])
                if cur not in lst:
                    lst.insert(0, cur[:140])
                    self._composer_cfg["quick_prompts"] = lst[:10]
                    self._save_composer_cfg()
                    self.write_log("SYS: Saved current draft to Quick Prompts.")
            m.add_command(label="\uff0b Save current text to Quick Prompts", command=_save_cur)
        try:
            bx = self._cmp_prompt_btn.winfo_rootx()
            by = self._cmp_prompt_btn.winfo_rooty() - 8
            m.tk_popup(bx, by)
        finally:
            m.grab_release()

    def _apply_composer_cfg_live(self):
        try:
            fs = int(self._composer_cfg.get("font_size", 10))
            self._input_text.configure(font=("Segoe UI", fs))
            self._ph_text = self._composer_active_placeholder()
            if getattr(self, "_ph_active", False) and getattr(self, "_agent_power", True):
                self._input_text.configure(state="normal")
                self._input_text.delete("1.0", "end")
                self._input_text.insert("1.0", self._ph_text, ("ph",))
            self._relayout()
            self._update_composer_hint()
        except Exception:
            pass

    def _open_composer_customizer(self):
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self._open_composer_customizer)
            return
        if not getattr(self, "_agent_power", True):
            return
        old = getattr(self, "_cmp_cust_win", None)
        if old is not None:
            try:
                if old.winfo_exists():
                    old.lift()
                    old.focus_force()
                    return
            except Exception:
                pass
        col = self.col
        win = tk.Toplevel(self.root)
        self._cmp_cust_win = win
        win.withdraw()
        win.title("Customize Text Composer — Sonu AI")
        win.configure(bg=col["bg"])
        win.resizable(False, False)
        cw, ch = 420, 350
        rx = max(20, self.root.winfo_rootx() + self.W - cw - 24)
        ry = max(20, self.root.winfo_rooty() + self.H - ch - 170)
        win.geometry(f"{cw}x{ch}+{rx}+{ry}")
        try:
            from core.ui.window_chrome import apply_dark_chrome
            apply_dark_chrome(win, icon_dir=BASE_DIR / "assets")
        except Exception:
            pass

        wrap = tk.Frame(win, bg=col["panel"], highlightbackground=col["pri"],
                        highlightthickness=1, padx=16, pady=14)
        wrap.pack(fill="both", expand=True, padx=10, pady=10)

        tk.Label(wrap, text="\u2726 TEXT BOX CUSTOMIZATION", bg=col["panel"],
                 fg=col["pri"], font=("Consolas", 10, "bold")).pack(anchor="w")
        tk.Label(wrap, text="Personalize font size, box height, send shortcut & glow style.",
                 bg=col["panel"], fg=col["dim"], font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 10))

        def _seg_row(parent, label, options, cur_val, on_pick):
            row = tk.Frame(parent, bg=col["panel"])
            row.pack(fill="x", pady=5)
            tk.Label(row, text=label, width=13, anchor="w", bg=col["panel"],
                     fg=col["text"], font=("Segoe UI", 9, "bold")).pack(side="left")
            btns = {}
            def _sel(val):
                on_pick(val)
                for k, b in btns.items():
                    act = (k == val)
                    b.configure(bg=col["pri"] if act else col["input"],
                                fg=col["bg"] if act else col["text"])
            for val, title in options:
                act = (val == cur_val)
                b = tk.Button(
                    row, text=title, command=lambda v=val: _sel(v),
                    bg=col["pri"] if act else col["input"],
                    fg=col["bg"] if act else col["text"],
                    activebackground=col["pri"], activeforeground=col["bg"],
                    relief="flat", borderwidth=0, cursor="hand2",
                    font=("Segoe UI", 8, "bold"), padx=8, pady=3,
                )
                b.pack(side="left", padx=2)
                btns[val] = b

        _seg_row(
            wrap, "Font Size",
            [(9, "S (9)"), (10, "M (10)"), (12, "L (12)"), (14, "XL (14)")],
            self._composer_cfg.get("font_size", 10),
            lambda v: (self._composer_cfg.__setitem__("font_size", v),
                       self._save_composer_cfg(), self._apply_composer_cfg_live()),
        )
        _seg_row(
            wrap, "Box Height",
            [("compact", "Compact"), ("standard", "Standard"), ("expanded", "Tall")],
            self._composer_cfg.get("height_mode", "standard"),
            lambda v: (self._composer_cfg.__setitem__("height_mode", v),
                       self._save_composer_cfg(), self._apply_composer_cfg_live()),
        )
        _seg_row(
            wrap, "Send Key",
            [("enter", "Enter \u21b5"), ("ctrl_enter", "Ctrl+Enter")],
            self._composer_cfg.get("send_mode", "enter"),
            lambda v: (self._composer_cfg.__setitem__("send_mode", v),
                       self._save_composer_cfg(), self._apply_composer_cfg_live()),
        )
        _seg_row(
            wrap, "Border Style",
            [("rose", "Rose"), ("glow", "Neon"), ("matte", "Matte"), ("gold", "Gold")],
            self._composer_cfg.get("border_style", "rose"),
            lambda v: (self._composer_cfg.__setitem__("border_style", v),
                       self._save_composer_cfg(), self._apply_composer_cfg_live()),
        )

        ph_row = tk.Frame(wrap, bg=col["panel"])
        ph_row.pack(fill="x", pady=(8, 4))
        tk.Label(ph_row, text="Placeholder", width=13, anchor="w", bg=col["panel"],
                 fg=col["text"], font=("Segoe UI", 9, "bold")).pack(side="left")
        ph_ent = tk.Entry(ph_row, bg=col["input"], fg=col["text"],
                          insertbackground=col["pri"], relief="flat",
                          highlightthickness=1, highlightbackground=col["mid"],
                          font=("Segoe UI", 9))
        ph_ent.pack(side="left", fill="x", expand=True, ipady=3)
        ph_ent.insert(0, self._composer_cfg.get("placeholder", ""))

        foot = tk.Frame(wrap, bg=col["panel"])
        foot.pack(fill="x", pady=(14, 0))

        def _reset_defaults():
            self._composer_cfg = dict(self._COMPOSER_DEFAULTS)
            self._composer_cfg["quick_prompts"] = list(self._COMPOSER_DEFAULTS["quick_prompts"])
            self._save_composer_cfg()
            self._apply_composer_cfg_live()
            win.destroy()

        def _save_close():
            self._composer_cfg["placeholder"] = ph_ent.get().strip()[:90]
            self._save_composer_cfg()
            self._apply_composer_cfg_live()
            win.destroy()

        tk.Button(
            foot, text="Reset Default", command=_reset_defaults,
            bg=col["input"], fg=col["dim"], relief="flat", borderwidth=0,
            font=("Segoe UI", 8, "bold"), padx=10, pady=5, cursor="hand2",
        ).pack(side="left")
        tk.Button(
            foot, text="\u2713 Save & Done", command=_save_close,
            bg="#9a3d6b", fg="#ffe9f6", activebackground=col["pri"],
            activeforeground=col["bg"], relief="flat", borderwidth=0,
            font=("Segoe UI", 9, "bold"), padx=14, pady=5, cursor="hand2",
        ).pack(side="right")

        win.deiconify()
        win.lift()
        try:
            from core.ui.window_chrome import apply_dark_chrome
            win.after(40, lambda: apply_dark_chrome(win, icon_dir=BASE_DIR / "assets"))
        except Exception:
            pass

    def _update_composer_hint(self):
        lbl = getattr(self, "_send_hint", None)
        if lbl is not None:
            try:
                lbl.configure(text=self._composer_hint_string())
            except Exception:
                pass

    def _on_input_key(self, event):
        if not getattr(self, "_agent_power", True):
            return "break"
        # First keystroke removes the in-widget placeholder before insert.
        if not getattr(self, "_ph_active", False):
            return
        nav = {"Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L",
               "Alt_R", "Left", "Right", "Up", "Down", "Home", "End",
               "Prior", "Next", "Escape", "Tab", "Caps_Lock"}
        if event.keysym in nav:
            return
        # Ignore bare Ctrl/Alt shortcuts other than paste/printable input
        if (event.state & 0x4) and event.keysym.lower() in ("c", "a"):
            return
        try:
            self._input_text.delete("1.0", "end")
            self._ph_active = False
        except Exception:
            pass

    def _on_input_focus(self, event=None):
        if not getattr(self, "_agent_power", True):
            return "break"
        self._inp_focused = True
        try:
            if not self._input_text.get("1.0", "end-1c").strip():
                if not self._ph_active:
                    self._ph_text = self._composer_active_placeholder()
                    self._input_text.insert("1.0", self._ph_text, ("ph",))
                    self._ph_active = True
        except Exception:
            pass

    def _on_input_blur(self, event=None):
        self._inp_focused = False
        self._sync_placeholder()

    def _sync_placeholder(self, event=None):
        if not getattr(self, "_agent_power", True):
            return
        try:
            if not getattr(self, "_ph_active", False):
                if not self._input_text.get("1.0", "end-1c").strip():
                    self._ph_text = self._composer_active_placeholder()
                    self._input_text.insert("1.0", self._ph_text, ("ph",))
                    self._ph_active = True
                    self._input_text.mark_set(tk.INSERT, "1.0")
            self._update_composer_hint()
        except Exception:
            pass

    def _toggle_fullscreen(self):
        try:
            if str(self.root.state()) == "zoomed":
                self.root.state("normal")
            else:
                self.root.state("zoomed")
        except Exception:
            try:
                cur = bool(self.root.attributes("-fullscreen"))
                self.root.attributes("-fullscreen", not cur)
            except Exception:
                pass

    def _relayout(self):
        W, H = self.W, self.H
        self._update_geo()
        wx1 = self._wx1

        # sidebar
        self._left_deck.place(x=0, y=0, width=self.SBW, height=H)

        # Unified rounded card composer geometry matching new.png (v1.5.9)
        card_h = self._composer_box_height()
        iy = H - 92 - card_h
        chat_h = max(160, iy - 10)

        # chat column
        self.log_frame.place(x=W - self.CHW, y=0,
                             width=self.CHW, height=chat_h)

        # unified composer card + internal bottom row (+ · ENTER TO SEND · ↗)
        x0 = W - self.CHW + 12
        cw = self.CHW - 24
        self._geo_inp_bar = (x0, iy, x0 + cw, iy + card_h)
        self._geo_send = None
        self._input_text.place(
            x=x0 + 10, y=iy + 8,
            width=max(80, cw - 20), height=max(32, card_h - 46),
        )
        if getattr(self, "_attach_btn", None) is not None:
            self._attach_btn.place(
                x=x0 + 10, y=iy + card_h - 35, width=28, height=28,
            )
        if getattr(self, "_send_hint", None) is not None:
            self._send_hint.place(
                x=x0 + 44, y=iy + card_h - 29,
                width=max(60, cw - 92), height=18,
            )
            self._sync_placeholder()
        if getattr(self, "_send_canvas", None) is not None:
            self._send_canvas.place(
                x=x0 + cw - 44, y=iy + card_h - 37, width=34, height=30,
            )
        if getattr(self, "_titon_footer_lbl", None) is not None:
            self._titon_footer_lbl.place(x=W - 12, y=H - 28, anchor="e")

        # stage voice row (v1.6.1 smooth 8x-LANCZOS circles: 40px · 58px · 40px)
        self._mute_canvas.place(x=self.FCX - 29, y=self._btn_y - 11, width=58, height=58)
        if getattr(self, "_silent_canvas", None) is not None:
            self._silent_canvas.place(x=self.FCX - 87, y=self._btn_y - 2, width=40, height=40)
        if getattr(self, "_stop_canvas", None) is not None:
            self._stop_canvas.place(x=self.FCX + 47, y=self._btn_y - 2, width=40, height=40)

        # topbar controls
        if getattr(self, "_gpu_btn", None) is not None:
            self._gpu_btn.place(x=wx1 - 344, y=16, width=90, height=30)
        if getattr(self, "_lang_menu", None) is not None:
            self._lang_menu.place(x=wx1 - 246, y=16, width=120, height=30)
        if getattr(self, "_settings_btn", None) is not None:
            self._settings_btn.place(x=wx1 - 70, y=16, width=34, height=30)
        if getattr(self, "_fs_btn", None) is not None:
            self._fs_btn.place(x=wx1 - 122, y=16, width=34, height=30)

        # Desktop tools window position
        try:
            if not self._tools_win.winfo_viewable():
                # 900x600 — same page size as Projects (v1.5.0 work order)
                self._tools_win.geometry(
                    f"900x600+{max(8, (W - 900) // 2)}+"
                    f"{max(20, (H - 600) // 2)}")
        except Exception:
            pass

    def _on_configure(self, event=None):
        if event is None or event.widget is not self.root:
            return
        if event.width == self.W and event.height == self.H:
            return
        self.W = event.width
        self.H = event.height
        self.bg.configure(width=self.W, height=self.H)
        self._relayout()

    def _get_input(self) -> str:
        if not getattr(self, "_agent_power", True):
            return ""
        if getattr(self, "_ph_active", False):
            return ""
        return self._input_text.get("1.0", "end-1c")

    def _set_input(self, text: str):
        if not getattr(self, "_agent_power", True):
            return
        self._input_text.configure(state="normal")
        self._input_text.delete("1.0", tk.END)
        if text:
            self._input_text.insert("1.0", text)
            self._ph_active = False
        else:
            try:
                self._ph_text = self._composer_active_placeholder()
                self._input_text.insert("1.0", self._ph_text, ("ph",))
                self._ph_active = True
            except Exception:
                self._ph_active = False
        self._input_text.mark_set(tk.INSERT, "end-1c")
        self._update_composer_hint()

    def _on_newline(self, event=None):
        self._input_text.insert(tk.INSERT, "\n")
        return "break"

    def _on_hist_prev(self, event=None):
        if not self._cmd_history:
            return "break"
        if self._hist_idx == -1:
            self._draft    = self._get_input()
            self._hist_idx = len(self._cmd_history)
        if self._hist_idx > 0:
            self._hist_idx -= 1
            self._set_input(self._cmd_history[self._hist_idx])
        return "break"

    def _on_hist_next(self, event=None):
        if self._hist_idx == -1:
            return "break"
        if self._hist_idx < len(self._cmd_history) - 1:
            self._hist_idx += 1
            self._set_input(self._cmd_history[self._hist_idx])
        else:
            self._hist_idx = -1
            self._set_input(self._draft)
        return "break"

    def _on_input_submit(self, event=None):
        text = self._get_input().strip()
        if not text:
            return "break"
        if not getattr(self, "_agent_power", True):
            self.write_log("SYS: Agent is OFF — press PC AGENT ON first.")
            return "break"
        # ── Strict default-language lock (typed chat) ── Only the selected
        # default language is shown/acted on; an explicit "switch to
        # <language>" command passes (main.py flips the default).
        try:
            from core.live_language import detect_language_switch as _dls_ui, text_matches_language as _tml_ui
            _ui_lang = str(getattr(self, "_lang", "hi") or "hi").lower()
            if _ui_lang not in ("hi", "en", "bn"):
                _ui_lang = "hi"
            if not _dls_ui(text) and not _tml_ui(text, _ui_lang):
                _notices = {
                    "hi": "SYS: केवल हिन्दी में बात करें — अन्य भाषा का संदेश छोड़ दिया गया।",
                    "en": "SYS: Please use English only — messages in other languages are skipped.",
                    "bn": "SYS: শুধু বাংলায় কথা বলুন — অন্য ভাষার বার্তা বাদ দেওয়া হয়েছে।",
                }
                self.write_log(_notices.get(_ui_lang, _notices["hi"]))
                return "break"
        except Exception:
            pass
        self._set_input("")
        self._cmd_history.append(text)
        if len(self._cmd_history) > 50:
            del self._cmd_history[0]
        self._hist_idx = -1
        self._draft    = ""
        self.write_log(f"You: {text}")
        if self.on_text_command:
            threading.Thread(
                target=self.on_text_command,
                args=(text,),
                daemon=True
            ).start()
        return "break"

    def _on_clear_log(self):
        self._safe_ui(self._clear_log)

    def _clear_log(self):
        self.typing_queue.clear()
        self._chat_clear_all()
        self._seed_conversation()
        _at = getattr(self, "_action_text", None)
        if _at is not None:
            try:
                _at.configure(state="normal")
                _at.delete("1.0", tk.END)
                _at.insert(tk.END, "No PC actions yet — actions Sonu takes on this computer will appear here.", "act_dim")
                _at.configure(state="disabled")
            except Exception:
                pass
        self._action_started = False

    # ── State management ─────────────────────────────────────────────────────

    def _safe_ui(self, fn, *args):
        """Run a UI mutation on the Tk main thread only (thread-safe)."""
        if threading.current_thread() is self._main_thread:
            return fn(*args)
        self._ui_deferred.append((fn, args))

    def record_job_duration(self, duration_s: float, label: str = ""):
        """Record real measured execution duration for the bottom `LAST JOB` telemetry slot."""
        try:
            d = max(0.01, float(duration_s))
            if d < 10.0:
                fmt = f"{d:.2f}s"
            elif d < 60.0:
                fmt = f"{d:.1f}s"
            else:
                mins = int(d // 60)
                secs = int(round(d % 60))
                fmt = f"{mins}m {secs:02d}s"
            self._last_job_dur_str = fmt
            if label:
                self._last_job_label = "MEASURED DURATION"
        except Exception:
            pass

    def set_state(self, state: str):
        self._safe_ui(self._set_state, state)

    def _set_state(self, state: str):
        """
        Called from main.py.
        state: LISTENING | SPEAKING | THINKING | MUTED | ONLINE | PROCESSING | OFF
        """
        # Hard invariant (v1.5.8): while Agent is OFF, state can NEVER leave OFF.
        if not getattr(self, "_agent_power", True):
            state = "OFF"
        prev_state = getattr(self, "_state", "")
        if state in ("THINKING", "PROCESSING"):
            if getattr(self, "_active_job_t0", None) is None:
                self._active_job_t0 = time.perf_counter()
        elif prev_state in ("THINKING", "PROCESSING") and getattr(self, "_active_job_t0", None) is not None:
            dur = time.perf_counter() - float(self._active_job_t0)
            self._active_job_t0 = None
            if dur >= 0.02:
                self.record_job_duration(dur, prev_state)
        self._state = state
        if state == "MUTED":
            self.status_text = "MUTED"
            self.speaking    = False
        elif state == "SPEAKING":
            self.status_text = "SPEAKING"
            self.speaking    = True
        elif state == "THINKING":
            self.status_text = "THINKING"
            self.speaking    = False
        elif state == "LISTENING":
            self.status_text = "LISTENING"
            self.speaking    = False
        elif state == "PROCESSING":
            self.status_text = "PROCESSING"
            self.speaking    = False
        elif state == "OFF":
            self.status_text = "AGENT OFF"
            self.speaking    = False
            self._lvl_mic    = 0.0
            self._lvl_out    = 0.0
        else:
            self.status_text = "ONLINE"
            self.speaking    = False
        self._refresh_chat_status()

    def set_agent_power(self, on: bool):
        """Master agent switch (PC AGENT chip ↔ main.py agent_on/off).

        OFF → ALL systems off: mic off, wave off, avatar shaded, textbox &
              composer buttons completely locked.
        ON  → shade lifts, mic/voice controls restored, textbox ready.
        """
        if threading.current_thread() is not self._main_thread:
            self._safe_ui(self.set_agent_power, on)
            return
        self._agent_power = bool(on)
        if not on:
            self.speaking = False
            self._lvl_mic = 0.0
            self._lvl_out = 0.0
            self.connecting = False
            self.connected = False
        chip = getattr(self, "_agent_chip", None)
        try:
            if chip is not None and chip.winfo_exists():
                ic_map = getattr(self, "_chat_ui_icons", {})
                if on:
                    chip.configure(
                        text=" PC AGENT ON",
                        image=ic_map.get("dot_on") or "",
                        compound="left",
                        fg=self.col["green"],
                    )
                else:
                    chip.configure(
                        text=" PC AGENT OFF",
                        image=ic_map.get("dot_off") or "",
                        compound="left",
                        fg=self.col["mutcol"],
                    )
        except Exception:
            pass
        self._apply_input_power()
        self._draw_mute_button()
        self._draw_silent_button()
        self._draw_stop_button()
        self._refresh_mini_dock()
        self._refresh_chat_status()
        if not on:
            self.set_state("OFF")

    def _apply_input_power(self):
        """Textbox & composer controls follow agent power: 100% locked while OFF."""
        box = getattr(self, "_input_text", None)
        if box is None:
            return
        try:
            card_fill = "#181018" if self._agent_power else "#140d14"
            if self._agent_power:
                box.configure(state="normal",
                              bg=card_fill,
                              fg=self.col["text"],
                              insertbackground=self.col["pri"],
                              cursor="xterm")
                self._ph_text = self._composer_active_placeholder()
                box.delete("1.0", "end")
                box.insert("1.0", self._ph_text, ("ph",))
                self._ph_active = True
            else:
                cw = getattr(self, "_cmp_cust_win", None)
                if cw is not None:
                    try:
                        cw.destroy()
                    except Exception:
                        pass
                self._inp_focused = False
                box.configure(state="normal", bg=card_fill)
                box.delete("1.0", "end")
                self._ph_text = self._composer_active_placeholder()
                box.insert("1.0", self._ph_text, ("ph",))
                self._ph_active = True
                box.configure(state="disabled",
                              fg=self.col["dim"],
                              insertbackground=self.col["bg"],
                              cursor="arrow")
            self._draw_composer_plus_pill(False)
            sh = getattr(self, "_send_hint", None)
            if sh is not None and sh.winfo_exists():
                sh.configure(bg=card_fill)
            self._draw_composer_send_pill(False)
            self._update_composer_hint()
        except Exception:
            pass

    def add_api_stats(self, calls: int = 0, tokens: int = 0):
        """Live API counters for the footer metrics (thread-safe ints)."""
        try:
            self._api_calls += int(calls)
            self._api_tokens += int(tokens)
        except Exception:
            pass

    def _api_metrics(self):
        """(calls, tokens) — local counters + text-provider counters."""
        pc = pt = 0
        try:
            import providers as _prov
            s = _prov.get_stats()
            pc, pt = s.get("calls", 0), s.get("tokens", 0)
        except Exception:
            pass
        return self._api_calls + pc, self._api_tokens + pt

    def set_audio_levels(self, mic: float = None, out: float = None):
        """Real-time voice levels (0..1) — called from audio threads.

        Only stores floats (atomic enough); the animation loop decays
        them every frame, so a stuck callback can't freeze the wave.
        """
        try:
            if mic is not None:
                self._lvl_mic = max(0.0, min(1.0, float(mic)))
            if out is not None:
                self._lvl_out = max(0.0, min(1.0, float(out)))
        except Exception:
            pass

    # ── Face loading ─────────────────────────────────────────────────────────

    def _load_face(self, path):
        FW = self.FACE_SZ
        try:
            # v1.5.2: build the circular mask at 4x and downscale — a
            # feathered, perfectly smooth avatar edge at every size.
            SS = 4
            big = FW * SS
            img = Image.open(path).convert("RGBA")
            side = min(img.size)
            _l = (img.width - side) // 2
            _t = (img.height - side) // 2
            img = img.crop((_l, _t, _l + side, _t + side))
            img = img.resize((big, big), Image.LANCZOS)
            mask = Image.new("L", (big, big), 0)
            ImageDraw.Draw(mask).ellipse((SS * 2, SS * 2,
                                          big - SS * 2, big - SS * 2),
                                         fill=255)
            mask = mask.resize((FW, FW), Image.LANCZOS)
            img = img.resize((FW, FW), Image.LANCZOS)
            img.putalpha(mask)
            self._face_pil = img
            self._has_face = True
        except Exception:
            self._has_face = False

    @staticmethod
    def _ac(r, g, b, a):
        f = a / 255.0
        return f"#{int(r*f):02x}{int(g*f):02x}{int(b*f):02x}"

    # ── Rounded cards + shadows (Template border-radius / box-shadow) ───────

    _rr_cache = {}   # (w,h,r,fill,outline,…) → supersampled PhotoImage

    @staticmethod
    def _rr_hex(color, alpha=255):
        """'#rrggbb' → RGBA tuple."""
        c = str(color or "").lstrip("#")
        if len(c) != 6:
            return (0, 0, 0, 0)
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), alpha)

    @staticmethod
    def _rr_png(w, h, r, fill, outline, ow, shadow, shadow_on):
        """Supersampled rounded-rect RGBA image (smooth edges + soft
        shadow) — canvas pieslices are aliased and leave corner crescents."""
        from PIL import ImageFilter
        S = 3
        W, H, R = w * S, h * S, r * S
        pad = (shadow + ow + 2) * S
        full = Image.new("RGBA", (W + 2 * pad, H + 2 * pad), (0, 0, 0, 0))
        if shadow:
            sh = Image.new("RGBA", full.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(sh)
            for dy, aa in ((shadow * 0.55, 70), (shadow * 0.3, 45)):
                d.rounded_rectangle(
                    [pad + S, pad + int(dy * S),
                     pad + W + S, pad + H + int(dy * S)],
                    radius=R, fill=(0, 0, 0, aa))
            sh = sh.filter(ImageFilter.GaussianBlur(
                radius=max(2.0, shadow * 0.4 * S)))
            full = Image.alpha_composite(full, sh)
        if fill or (outline and ow > 0):
            body = Image.new("RGBA", full.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(body)
            if fill:
                d.rounded_rectangle([pad, pad, pad + W, pad + H], radius=R,
                                    fill=SonuAIUI._rr_hex(fill))
            if outline and ow > 0:
                half = ow * S / 2.0
                d.rounded_rectangle(
                    [pad + half, pad + half, pad + W - half, pad + H - half],
                    radius=max(1, R - half),
                    outline=SonuAIUI._rr_hex(outline), width=int(ow * S))
            full = Image.alpha_composite(full, body)
        return full.resize((full.width // S, full.height // S),
                           Image.LANCZOS)

    @staticmethod
    def _rfill(c, x1, y1, x2, y2, r, color):
        """Primitive fallback:4 rects + 4 corner pieslices."""
        c.create_rectangle(x1 + r, y1, x2 - r, y2, fill=color, outline="")
        c.create_rectangle(x1, y1 + r, x2, y2 - r, fill=color, outline="")
        for cx, cy, a0 in ((x1 + r, y1 + r, 180), (x2 - r, y1 + r, 270),
                           (x1 + r, y2 - r, 90), (x2 - r, y2 - r, 0)):
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=a0,
                         extent=90, fill=color, outline="", style="pieslice")

    @staticmethod
    def _rrect(c, x1, y1, x2, y2, r, fill, outline="", width=1,
               shadow=0, shadow_on=(13, 10, 16)):
        """Rounded rectangle with optional soft drop shadow.

        Port of the template's border-radius + box-shadow onto the Tk
        canvas (e.g. .companion-card radius:20 / 0 18px 70px #00000017).
        Renders ONE supersampled PIL image per geometry (cached) so the
        edges are smooth — raw canvas arcs are jagged.
        """
        try:
            x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
            w, h = x2 - x1, y2 - y1
            if w <= 0 or h <= 0:
                return
            r = int(min(max(0, r), w // 2, h // 2))
            if r < 1 or (not fill and not outline):
                if fill or outline:
                    c.create_rectangle(x1, y1, x2, y2, fill=fill or "",
                                       outline=outline or "", width=width)
                return
            pad = shadow + width + 2
            tk_id = id(getattr(c, "tk", c))
            key = (tk_id, w, h, r, fill, outline, width, shadow, shadow_on)
            img = SonuAIUI._rr_cache.get(key)
            if img is None:
                rgba = SonuAIUI._rr_png(w, h, r, fill, outline, width,
                                        shadow, shadow_on)
                img = ImageTk.PhotoImage(rgba, master=c)
                SonuAIUI._rr_cache[key] = img
            c.create_image(x1 - pad, y1 - pad, image=img, anchor="nw")
        except Exception:
            # Fallback: primitive canvas arcs (aliased but correct).
            try:
                SonuAIUI._rfill(c, x1, y1, x2, y2, max(1, r), fill or "")
                if outline and width > 0:
                    c.create_rectangle(x1, y1, x2, y2, outline=outline,
                                       fill="", width=width)
            except Exception:
                pass

    @staticmethod
    def _round_img(w, h, r, c_top, c_bot, outline=None):
        """Static rounded gradient tile (template .mark 12px + gradient),
        supersampled for smooth edges."""
        S = 3
        img = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        t = tuple(int(c_top[i:i + 2], 16) for i in (1, 3, 5))
        b = tuple(int(c_bot[i:i + 2], 16) for i in (1, 3, 5))
        for y in range(h * S):
            f = y / max(1, h * S - 1)
            d.line([(0, y), (w * S, y)],
                   fill=tuple(int(t[i] + (b[i] - t[i]) * f)
                             for i in range(3)) + (255,))
        mask = Image.new("L", (w * S, h * S), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            [0, 0, w * S - 1, h * S - 1], radius=r * S, fill=255)
        img.putalpha(mask)
        if outline:
            oc = tuple(int(outline[i:i + 2], 16) for i in (1, 3, 5)) + (255,)
            ImageDraw.Draw(img).rounded_rectangle(
                [0, 0, w * S - 1, h * S - 1], radius=r * S, outline=oc,
                width=S)
        return ImageTk.PhotoImage(
            img.resize((w, h), Image.LANCZOS))

    # ── Animation loop ───────────────────────────────────────────────────────

    def _animate(self):
        # Cap the drain per frame (v2.9.5 perf): an unbounded drain of
        # queued UI updates could monopolize the Tk thread.
        _drained = 0
        while self._ui_deferred and _drained < 48:
            _fn, _args = self._ui_deferred.popleft()
            try:
                _fn(*_args)
            except Exception:
                pass
            _drained += 1
        self.tick += 1
        t   = self.tick
        now = time.time()

        if not getattr(self, "motion_on", True):
            self.target_scale = 1.006
            self.target_halo  = 145.0
        if now - self.last_t > (0.11 if self.speaking else 0.45):
            if self.speaking:
                # Sonu's real voice + natural syllabic cadence drives bright aura + avatar pulse
                _out = min(1.0, getattr(self, "_lvl_out", 0.0) * 1.8)
                self.target_scale = random.uniform(1.05, 1.11) + _out * 0.03
                self.target_halo  = random.uniform(210, 245) + _out * 10.0
            elif self.muted:
                self.target_scale = random.uniform(0.998, 1.003)
                self.target_halo  = random.uniform(95, 120)
            else:
                self.target_scale = random.uniform(1.002, 1.012)
                self.target_halo  = random.uniform(140, 175)
            self.last_t = now

        sp = 0.35 if self.speaking else 0.16
        self.scale  += (self.target_scale - self.scale) * sp
        self.halo_a += (self.target_halo  - self.halo_a) * sp

        if getattr(self, "motion_on", True):
            for i, spd in enumerate([1.2, -0.8, 1.9] if self.speaking else [0.5, -0.3, 0.82]):
                self.rings_spin[i] = (self.rings_spin[i] + spd) % 360

            self.scan_angle  = (self.scan_angle  + (2.8 if self.speaking else 1.2)) % 360
            self.scan2_angle = (self.scan2_angle + (-1.7 if self.speaking else -0.68)) % 360

            pspd  = 3.8 if self.speaking else 1.8
            limit = self.FACE_SZ * 0.72
            new_p = [r + pspd for r in self.pulse_r if r + pspd < limit]
            if len(new_p) < 3 and random.random() < (0.06 if self.speaking else 0.022):
                new_p.append(0.0)
            self.pulse_r = new_p

        if t % 40 == 0:
            self.status_blink = not self.status_blink

        # Power management:
        #  * while the window is minimized (iconic), sleep 500ms (~0% CPU);
        #  * while the window is being MOVED/resized, skip full repaint;
        #  * adaptive frame pacing: 36ms (~28 FPS) while speaking/listening,
        #    66ms (~15 FPS) during calm idle, 250ms (4 FPS) while OFF.
        try:
            if self.root.state() == "iconic":
                self.root.after(500, self._animate)
                return
        except Exception:
            pass
        moving = getattr(self, "_window_moving", 0.0)
        if moving and time.time() - moving < 0.35:
            self.root.after(33 if self.speaking else 80, self._animate)
            return
        if getattr(self, "_agent_power", True) or self._off_shade < 0.98:
            self._draw()
            if getattr(self, "_gpu_engine", None) is not None:
                try:
                    self._gpu_engine.sync_from_ui()
                except Exception:
                    pass
            _active_voice = bool(self.speaking or self._state == "SPEAKING" or getattr(self, "_lvl_mic", 0.0) > 0.03 or getattr(self, "_lvl_out", 0.0) > 0.025)
            _fps_ms = 36 if _active_voice else 66
            self.root.after(_fps_ms, self._animate)
        else:
            # Repaint calmly at 4 fps while OFF so clock, resize & OFF pills stay fresh
            self._draw()
            if getattr(self, "_gpu_engine", None) is not None:
                try:
                    self._gpu_engine.sync_from_ui()
                except Exception:
                    pass
            self.root.after(250, self._animate)

    def _on_window_move(self, _e=None):
        """<Configure> hook: throttle full repaints while dragging."""
        self._window_moving = time.time()

    # ── Battery (cached, lightweight) ─────────────────────────────────────────

    def _battery_text(self) -> str:
        now = time.time()
        if self._batt_cache is None or now - self._batt_ts > 5:
            self._batt_ts = now
            try:
                import psutil
                batt = psutil.sensors_battery()
                if batt is None:
                    self._batt_cache = None
                else:
                    self._batt_cache = int(batt.percent)
            except Exception:
                self._batt_cache = None
        if self._batt_cache is None:
            return ""
        return f"🔋 {self._batt_cache}%"

    # ── Drawing ──────────────────────────────────────────────────────────────

    # ── GPU Studio Stage Compositors (Exact `Screenshot_551.png` Configuration) ──

    def _get_gpu_stage_aura_tk(self, av_r: int, alive: bool, spk_bucket: int):
        """Render & cache smooth 2x-supersampled cosmic plum radial glow + 3 crisp
        anti-aliased concentric orbital rings (`1.16x`, `1.38x`, `1.62x`) matching
        `Screenshot_551.png` pixel-for-pixel at zero per-frame CPU overhead."""
        from PIL import ImageFilter
        card_hex = str(self.col.get("panel", "#191119")).lstrip("#")
        card_rgb = (
            int(card_hex[0:2], 16),
            int(card_hex[2:4], 16),
            int(card_hex[4:6], 16),
        ) if len(card_hex) == 6 else (21, 11, 20)
        key = (int(av_r), bool(alive), int(spk_bucket), card_rgb)
        cached = self._gpu_aura_cache.get(key)
        if cached is not None:
            return cached

        outer_r = int(av_r * 1.68)
        blur_r = max(12, int(av_r * 0.24))
        pad_a = blur_r * 3 + 8
        sz = (outer_r + pad_a) * 2
        cx = cy = sz // 2

        # 1. Soft cosmic plum-magenta radial studio aura (fades to 0 well inside image bounds)
        aura = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        ad = ImageDraw.Draw(aura)
        boost = 1.28 if spk_bucket > 0 else (1.0 if alive else 0.45)
        for frac, rgb, base_a in (
            (1.00, (38, 16, 54), 48),
            (0.84, (58, 22, 76), 74),
            (0.68, (86, 28, 104), 98),
            (0.52, (118, 36, 128), 124),
        ):
            rr = int(outer_r * frac)
            al = max(0, min(225, int(base_a * boost)))
            ad.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=(*rgb, al))
        aura = aura.filter(ImageFilter.GaussianBlur(radius=blur_r))

        # 2. Three 3x-supersampled anti-aliased full concentric orbital rings
        SS = 3
        rsz = sz * SS
        rcx = rcy = rsz // 2
        rings_hi = Image.new("RGBA", (rsz, rsz), (0, 0, 0, 0))
        rd = ImageDraw.Draw(rings_hi)
        ring_specs = (
            (1.16, (158, 68, 146) if spk_bucket == 0 else (222, 98, 190), 218 if alive else 95, 4),
            (1.38, (100, 60, 136) if spk_bucket == 0 else (148, 92, 224), 184 if alive else 80, 4),
            (1.62, (58, 68, 116)  if spk_bucket == 0 else (88, 130, 218), 158 if alive else 68, 3),
        )
        for mult, rgb_r, alpha_r, w_px in ring_specs:
            rr_s = int(av_r * mult * SS)
            rd.ellipse(
                (rcx - rr_s, rcy - rr_s, rcx + rr_s, rcy + rr_s),
                outline=(*rgb_r, alpha_r),
                width=w_px,
            )
        rings_lo = rings_hi.resize((sz, sz), Image.LANCZOS)
        comp = Image.alpha_composite(aura, rings_lo)
        card_bg = Image.new("RGBA", (sz, sz), (*card_rgb, 255))
        flat_rgb = Image.alpha_composite(card_bg, comp).convert("RGB")
        tk_aura = ImageTk.PhotoImage(flat_rgb)
        if len(self._gpu_aura_cache) > 12:
            self._gpu_aura_cache.clear()
        self._gpu_aura_cache[key] = tk_aura
        return tk_aura

    def _get_gpu_conic_face_tk(self, fw: int, dim_bucket: float, spk_bucket: int):
        """Render & cache Sonu's circular portrait framed by the exact `Screenshot_551.png`
        4x-supersampled Conic Neon Gradient Ring (`#ec4899` Magenta → `#a855f7` Orchid →
        `#4fa8ff` Electric Sky Blue → `#8b5cf6` Violet) + soft outer neon bloom!"""
        from PIL import ImageFilter, ImageEnhance as _IE
        key = (int(fw), float(dim_bucket), int(spk_bucket), id(self._face_pil))
        cached = self._gpu_conic_cache.get(key)
        if cached is not None:
            return cached

        pad = 16
        total = fw + pad * 2
        SS = 3
        hi_sz = total * SS
        hcx = hcy = hi_sz // 2
        ring_outer_r = int((fw * 0.5 + 4.2) * SS)
        ring_inner_r = int((fw * 0.5 - 0.5) * SS)

        # Conic color stops around 360 degrees matching Screenshot_551.png:
        # Left (180°): Hot Pink #ec4899, Top (90°): Orchid #b45af7, Right (0°/360°): Sky Blue #4fa8ff, Bottom (270°): Indigo-Violet #7c5dfa
        stops = (
            (0.0,   (79, 168, 255)),
            (90.0,  (180, 90, 247)),
            (180.0, (236, 72, 153)),
            (270.0, (124, 93, 250)),
            (360.0, (79, 168, 255)),
        )

        def _interp_conic(deg: float):
            d = deg % 360.0
            for idx in range(len(stops) - 1):
                d0, c0 = stops[idx]
                d1, c1 = stops[idx + 1]
                if d0 <= d <= d1:
                    u = (d - d0) / max(1e-6, d1 - d0)
                    return (
                        int(c0[0] + (c1[0] - c0[0]) * u),
                        int(c0[1] + (c1[1] - c0[1]) * u),
                        int(c0[2] + (c1[2] - c0[2]) * u),
                    )
            return stops[0][1]

        ring_hi = Image.new("RGBA", (hi_sz, hi_sz), (0, 0, 0, 0))
        rd = ImageDraw.Draw(ring_hi)
        # Draw 90 smooth 4-degree conic wedges and punch inner hole
        bbox_out = (hcx - ring_outer_r, hcy - ring_outer_r, hcx + ring_outer_r, hcy + ring_outer_r)
        rot_shift = (spk_bucket * 24.0) % 360.0
        for seg in range(90):
            a0 = seg * 4.0
            rgb = _interp_conic(a0 + rot_shift)
            rd.pieslice(bbox_out, start=a0, end=a0 + 4.6, fill=(*rgb, 255))
        # Dark studio backdrop inside portrait disc (`#121016` matching Screenshot_551.png)
        rd.ellipse(
            (hcx - ring_inner_r, hcy - ring_inner_r, hcx + ring_inner_r, hcy + ring_inner_r),
            fill=(18, 16, 22, 255),
        )
        ring_lo = ring_hi.resize((total, total), Image.LANCZOS)

        # Soft outer neon bloom halo around the conic ring
        bloom = ring_lo.filter(ImageFilter.GaussianBlur(radius=5 if spk_bucket == 0 else 7))
        out_img = Image.alpha_composite(bloom, ring_lo)

        # Composite circular portrait inside
        scaled_face = self._face_pil.resize(
            (fw, fw), Image.LANCZOS if fw >= self.FACE_SZ else Image.BILINEAR
        )
        if dim_bucket > 0.01:
            scaled_face = _IE.Brightness(scaled_face).enhance(1.0 - 0.32 * dim_bucket)
        out_img.alpha_composite(scaled_face, dest=(pad, pad))

        tk_img = ImageTk.PhotoImage(out_img)
        if len(self._gpu_conic_cache) >= 48:
            try:
                self._gpu_conic_cache.pop(next(iter(self._gpu_conic_cache)))
            except Exception:
                self._gpu_conic_cache.clear()
        self._gpu_conic_cache[key] = tk_img
        return tk_img

    def _hex_to_rgb_safe(self, hx: str, default=(24, 16, 24)) -> tuple[int, int, int]:
        h = str(hx or "").lstrip("#")
        if len(h) == 6:
            try:
                return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            except Exception:
                pass
        return default

    def _get_particle_sprite_tk(self, color_hex: str, r_bucket: int, alive: bool):
        """Render & cache a 4x-supersampled anti-aliased glowing starlight pearl sprite
        (fixes jagged Win32 GDI `create_oval` pixelation in Screenshot_555.png at 0% CPU)."""
        from PIL import ImageFilter
        use_hex = color_hex if alive else str(self.col.get("mid", "#4b3248"))
        key = (use_hex, int(r_bucket), bool(alive))
        cached = self._particle_sprite_cache.get(key)
        if cached is not None:
            return cached

        rgb = self._hex_to_rgb_safe(use_hex, (232, 153, 184))
        pad = 5
        sz = max(10, int(r_bucket * 2 + pad * 2))
        SS = 4
        hi_sz = sz * SS
        cx = cy = hi_sz // 2
        rr = max(3, int(r_bucket * SS))

        hi = Image.new("RGBA", (hi_sz, hi_sz), (0, 0, 0, 0))
        hd = ImageDraw.Draw(hi)
        # Soft outer starlight glow
        hd.ellipse(
            (cx - int(rr * 1.45), cy - int(rr * 1.45), cx + int(rr * 1.45), cy + int(rr * 1.45)),
            fill=(*rgb, 95 if alive else 55),
        )
        # Smooth main disc
        hd.ellipse(
            (cx - rr, cy - rr, cx + rr, cy + rr),
            fill=(*rgb, 232 if alive else 135),
        )
        # Luminous pearl core
        core_r = max(1, int(rr * 0.45))
        core_rgb = (
            min(255, rgb[0] + 34),
            min(255, rgb[1] + 34),
            min(255, rgb[2] + 34),
        )
        hd.ellipse(
            (cx - core_r, cy - core_r, cx + core_r, cy + core_r),
            fill=(*core_rgb, 250 if alive else 150),
        )
        lo = hi.resize((sz, sz), Image.LANCZOS)
        tk_sp = ImageTk.PhotoImage(lo)
        if len(self._particle_sprite_cache) >= 64:
            try:
                self._particle_sprite_cache.pop(next(iter(self._particle_sprite_cache)))
            except Exception:
                self._particle_sprite_cache.clear()
        self._particle_sprite_cache[key] = tk_sp
        return tk_sp

    def _get_static_stage_backdrop_tk(
        self, W: int, H: int, wx0: int, wx1: int,
        card_box: tuple, inp_box: tuple | None, foc: bool, p_on: bool,
    ):
        """Pre-bake workspace + chat zones, BOTH dot-grids (~750 dots), topbar/footer rules,
        and anti-aliased rounded Companion + Composer cards with Gaussian drop-shadows into
        ONE cached PhotoImage — cutting per-frame Tk canvas items from ~850 down to ~55!"""
        from PIL import ImageFilter
        col = self.col
        c_box = tuple(int(v) for v in card_box)
        i_box = tuple(int(v) for v in inp_box) if inp_box else None
        key = (
            int(W), int(H), int(wx0), int(wx1), c_box, i_box, bool(foc), bool(p_on),
            col.get("bg"), col.get("panel"), col.get("mid"), col.get("dimmer"),
        )
        cached = self._stage_bg_cache.get(key)
        if cached is not None:
            return cached

        bg_rgb = self._hex_to_rgb_safe(col.get("bg"), (17, 11, 17))
        panel_rgb = self._hex_to_rgb_safe(col.get("panel"), (25, 17, 25))
        mid_rgb = self._hex_to_rgb_safe(col.get("mid"), (58, 38, 54))
        dimmer_rgb = self._hex_to_rgb_safe(col.get("dimmer"), (42, 28, 40))

        base = Image.new("RGBA", (max(1, W), max(1, H)), (*bg_rgb, 255))
        bd = ImageDraw.Draw(base)
        # Right chat column panel
        bd.rectangle((wx1, 0, W, H), fill=(*panel_rgb, 255))
        # Outer workspace 44px dot grid
        for gx in range(int(wx0), int(wx1), 44):
            for gy in range(0, int(H), 44):
                bd.rectangle((gx, gy, gx + 1, gy + 1), fill=(*dimmer_rgb, 255))
        # Topbar divider + chat footer divider
        bd.line((wx0, 62, wx1, 62), fill=(*mid_rgb, 255), width=1)
        bd.line((wx1 + 12, H - 44, W - 12, H - 44), fill=(*mid_rgb, 255), width=1)

        # Soft Gaussian drop shadows for Companion card (shadow=16) & Composer card (shadow=10)
        sh_layer = Image.new("RGBA", (max(1, W), max(1, H)), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh_layer)
        x1, y1, x2, y2 = c_box
        sd.rounded_rectangle((x1 - 2, y1 + 3, x2 + 2, y2 + 5), radius=22, fill=(6, 3, 8, 125))
        if i_box:
            sd.rounded_rectangle((i_box[0] - 1, i_box[1] + 2, i_box[2] + 1, i_box[3] + 4), radius=16, fill=(8, 4, 10, 110))
        sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(radius=8))
        base = Image.alpha_composite(base, sh_layer)

        # Anti-aliased 2x-supersampled cards for crisp rounded borders
        bd = ImageDraw.Draw(base)
        if i_box:
            if not p_on:
                c_fill, c_bd = self._hex_to_rgb_safe("#140d14"), self._hex_to_rgb_safe("#352334")
            elif foc:
                c_fill, c_bd = self._hex_to_rgb_safe("#181018"), self._hex_to_rgb_safe("#90517a")
            else:
                c_fill, c_bd = self._hex_to_rgb_safe("#181018"), self._hex_to_rgb_safe("#4d2d44")
            bd.rounded_rectangle(i_box, radius=15, fill=(*c_fill, 255), outline=(*c_bd, 255), width=1)

        bd.rounded_rectangle((x1, y1, x2, y2), radius=20, fill=(*panel_rgb, 255), outline=(*mid_rgb, 255), width=1)
        # Stage inner 26px dot grid
        for gx in range(int(x1) + 12, int(x2) - 10, 26):
            for gy in range(int(y1) + 34, int(y2) - 100, 26):
                bd.rectangle((gx, gy, gx + 1, gy + 1), fill=(*dimmer_rgb, 255))
        # Companion card foot divider
        bd.line((x1 + 16, y2 - 38, x2 - 16, y2 - 38), fill=(*mid_rgb, 255), width=1)

        tk_bg = ImageTk.PhotoImage(base.convert("RGB"))
        if len(self._stage_bg_cache) >= 8:
            self._stage_bg_cache.clear()
        self._stage_bg_cache[key] = tk_bg
        return tk_bg

    def _draw(self):
        c    = self.bg
        W, H = self.W, self.H
        # decay live audio levels — audio threads re-raise them every block
        try:
            self._lvl_mic *= 0.86
            self._lvl_out *= 0.82
        except Exception:
            pass
        t    = self.tick
        FCX  = self.FCX
        FCY  = self.FCY
        FW   = self.FACE_SZ
        col  = self.col
        wx0  = getattr(self, "_wx0", self.SBW)
        wx1  = getattr(self, "_wx1", W - self.CHW)
        c.delete("all")

        # ── Pre-baked Zero-CPU Stage Backdrop (replaces ~790 grid/shadow/rect items!) ──
        _p_on = getattr(self, "_agent_power", True)
        _foc = bool(getattr(self, "_inp_focused", False)) and _p_on
        g = getattr(self, "_geo_inp_bar", None)
        x1, y1, x2, y2 = getattr(self, "_card", (wx0 + 14, 96, wx1 - 14, H - 64))
        _stage_bg_tk = self._get_static_stage_backdrop_tk(
            W, H, wx0, wx1, (x1, y1, x2, y2), g, _foc, _p_on
        )
        c.create_image(0, 0, anchor="nw", image=_stage_bg_tk)

        # ── topbar text ───────────────────────────────────────────────────
        c.create_text(wx0 + 18, 13, text="WORKSPACE / COMPANION",
                      fill=col["dim"], font=("Consolas", 8), anchor="w")
        c.create_text(wx0 + 18, 36, text="A softer kind of presence.",
                      fill=col["text"], font=("Segoe UI", 15), anchor="w")

        # ── statusline: live connPill + preview badge (Template A) ──
        if not getattr(self, "_agent_power", True) or self._state == "OFF":
            pill_txt, pill_col = "AGENT OFF \u00b7 ALL SYSTEMS OFF", col["mutcol"]
        elif self.connecting:
            pill_txt, pill_col = "CONNECTING", col["acc2"]
        elif not self.connected:
            # v7 rule: the app NEVER shows OFFLINE — it silently reconnects.
            pill_txt, pill_col = "RECONNECTING", col["acc2"]
        elif self._state == "LISTENING":
            pill_txt, pill_col = "LISTENING", col["green"]
        elif self._state in ("THINKING", "PROCESSING"):
            pill_txt, pill_col = "THINKING", col["acc2"]
        elif self.speaking or self._state == "SPEAKING":
            pill_txt, pill_col = "SPEAKING", col["pri"]
        elif self.muted:
            pill_txt, pill_col = "READY \u00b7 MICROPHONE OFF", col["dim"]
        else:
            pill_txt, pill_col = "MIC ON", col["green"]
        c.create_oval(wx0 + 18, 81, wx0 + 24, 87, fill=pill_col, outline="")
        c.create_text(wx0 + 31, 84, text=pill_txt, fill=col["text"],
                      font=("Consolas", 9), anchor="w")
        pv = "SONU AI \u00b7 LOCAL VOICE"
        pw = 20 + len(pv) * 5
        # Template .previewpill: border-radius 5px
        self._rrect(c, wx1 - 18 - pw, 74, wx1 - 18, 96, 5,
                    col["panel"], "#503749", 1)
        c.create_text(wx1 - 18 - pw // 2, 85, text=pv, fill=col["acc2"],
                      font=("Consolas", 7))

        # ── GPU Studio Avatar, 3 Concentric Orbits, Conic Neon Ring & Starlight Particles (`Screenshot_551.png`) ──
        _p_alive = bool(getattr(self, "_agent_power", True)) and self._state != "OFF"
        _out_lvl = float(getattr(self, "_lvl_out", 0.0))
        _mic_lvl = float(getattr(self, "_lvl_mic", 0.0))
        _is_spk = bool(_p_alive and (self.speaking or self._state == "SPEAKING" or _out_lvl > 0.025))
        if _is_spk:
            _spk_energy = max(
                min(1.0, _out_lvl * 1.85),
                0.46 + 0.36 * abs(math.sin(t * 0.29)) * (0.65 + 0.35 * math.cos(t * 0.14)),
            )
            _bob_y = int(round(math.sin(t * 0.34) * (2.6 + 2.2 * _spk_energy)))
        else:
            _spk_energy = 0.0
            _bob_y = int(round(math.sin(t * 0.08) * 1.2)) if (_p_alive and getattr(self, "motion_on", True)) else 0

        _av_y = FCY + _bob_y
        _av_r = max(48, FW // 2)
        _spk_bucket = int(round(_spk_energy * 3)) if _is_spk else 0

        # 1. Cosmic Plum Radial Glow + 3 Smooth Full Concentric Orbital Rings (`Screenshot_551.png`)
        try:
            _aura_tk = self._get_gpu_stage_aura_tk(_av_r, _p_alive, _spk_bucket)
            c.create_image(FCX, FCY, image=_aura_tk)
        except Exception:
            for _mult, _ocol in ((1.16, "#7a3b6e"), (1.38, "#4e3168"), (1.62, "#2f375b")):
                _rr = int(_av_r * _mult)
                c.create_oval(FCX - _rr, FCY - _rr, FCX + _rr, FCY + _rr, outline=_ocol, width=1)

        # 2. Live Expanding Vocal Ripples (when Sonu speaks or listens actively)
        if _is_spk or (_p_alive and not self.muted and _mic_lvl > 0.05):
            for p_idx, pr in enumerate(self.pulse_r):
                r_rip = int(_av_r * 1.04 + pr * 0.85)
                if r_rip <= int(_av_r * 1.72):
                    pa = max(25, int(195 * (1.0 - pr / max(1.0, FW * 0.72))))
                    rip_rgb = (236, 72, 153) if p_idx % 2 == 0 else (96, 165, 250)
                    c.create_oval(
                        FCX - r_rip, FCY - r_rip, FCX + r_rip, FCY + r_rip,
                        outline=self._ac(*rip_rgb, pa), width=2,
                    )

        # 3. 46 Floating & Gently Orbiting Anti-Aliased Starlight Pearl Sprites (`Screenshot_555.png` Smooth Fix)
        _motion_mult = (2.0 if _is_spk else 0.85) if (_p_alive and getattr(self, "motion_on", True)) else 0.0
        for _ang0, _rmult, _prad, _pcol, _pspd, _pphase in getattr(self, "_gpu_particles", ()):
            _ang = _ang0 + (t * _pspd * _motion_mult)
            _drift = 1.0 + (0.025 * math.sin(t * 0.05 + _pphase) if _motion_mult > 0 else 0.0)
            _rad_p = _av_r * _rmult * _drift
            _px = FCX + _rad_p * math.cos(_ang)
            _py = FCY + _rad_p * math.sin(_ang)
            if _px < x1 + 18 or _px > x2 - 18 or _py < y1 + 30 or _py > (getattr(self, "_iy", y2 - 190) - 8):
                continue
            _twinkle = 0.68 + 0.32 * math.sin(t * 0.11 + _pphase)
            _r_draw = max(1.5, _prad * (0.85 + 0.30 * _twinkle + 0.18 * _spk_energy))
            if not _p_alive:
                _r_draw *= 0.75
            _r_bucket = max(2, min(5, int(round(_r_draw))))
            _sp_tk = self._get_particle_sprite_tk(_pcol, _r_bucket, _p_alive)
            c.create_image(int(round(_px)), int(round(_py)), image=_sp_tk)

        # 4. Circular Portrait + Conic Magenta-Orchid-Blue Neon Ring (Quantized 4px Cache — Zero Thrashing!)
        if not getattr(self, "_agent_power", True):
            self._off_shade = min(1.0, getattr(self, "_off_shade", 0.0) + 0.14)
        else:
            self._off_shade = max(0.0, getattr(self, "_off_shade", 0.0) - 0.14)
        _shade = getattr(self, "_off_shade", 0.0)

        if self._has_face and not getattr(self, "_orb_mode", False):
            _eff_scale = self.scale * (1.0 + 0.028 * math.sin(t * 0.42) * _spk_energy) if _is_spk else self.scale
            fw = max(48, int(((int(FW * _eff_scale) + 2) // 4) * 4))
            _dim_bucket = round(_shade * 4) / 4.0
            _conic_tk = self._get_gpu_conic_face_tk(fw, _dim_bucket, _spk_bucket)
            c.create_image(FCX, _av_y, image=_conic_tk)
        else:
            orb_r = int(FW * 0.28 * (self.scale * (1.0 + 0.04 * _spk_energy)))
            # Vivid multi-stop luminous orb (Pearl Rose -> Pink -> Orchid Violet, never pitch black!)
            _orb_stops = [
                (1.00, (124, 58, 158)),
                (0.84, (168, 76, 178)),
                (0.68, (218, 92, 162)),
                (0.50, (255, 107, 154)),
                (0.32, (255, 158, 198)),
                (0.16, (255, 218, 236)),
            ]
            for frac, rgb_s in _orb_stops:
                r2 = max(6, int(orb_r * frac))
                ga = max(90, min(255, int(self.halo_a * 1.15)))
                if _shade > 0.05:
                    ga = int(ga * (1.0 - 0.35 * _shade))
                c.create_oval(FCX - r2, _av_y - r2, FCX + r2, _av_y + r2,
                              fill=self._ac(rgb_s[0], rgb_s[1], rgb_s[2], ga),
                              outline="")
            c.create_text(FCX, _av_y, text=SYSTEM_NAME,
                          fill="#ffffff",
                          font=("Segoe UI", 14, "bold"))

        if _shade > 0.55:
            # Clean pill badge below portrait instead of covering the face in black
            _by = FCY + int(FW * 0.30)
            self._rrect(c, FCX - 58, _by - 11, FCX + 58, _by + 11, 10,
                        "#231222", col["mutcol"], 1)
            c.create_text(FCX, _by, text="\u23fb AGENT OFF",
                          fill=col["pri"], font=("Consolas", 8, "bold"))

        c.create_text(x1 + 16, y1 + 16, text="A QUIETER SPACE, JUST FOR YOU",
                      fill=col["dim"], font=("Consolas", 7), anchor="w")
        # CHARACTER | ORB mode chips (Template A)
        cw2, ch_y0, ch_y1 = 86, y1 + 8, y1 + 26
        orb_x1 = x2 - 16 - cw2
        chr_x1 = orb_x1 - 6 - cw2
        _orb_on = getattr(self, "_orb_mode", False)
        self._rrect(c, chr_x1, ch_y0, chr_x1 + cw2, ch_y1, 4,
                    col["pri"] if not _orb_on else "",
                    col["pri"] if not _orb_on else "", 1)
        c.create_text(chr_x1 + cw2 // 2, (ch_y0 + ch_y1) // 2,
                      text="\u2726 Character",
                      fill=col["bg"] if not _orb_on else col["dim"],
                      font=("Segoe UI", 8, "bold"))
        self._rrect(c, orb_x1, ch_y0, orb_x1 + cw2, ch_y1, 4,
                    col["pri"] if _orb_on else "",
                    col["pri"] if _orb_on else "", 1)
        c.create_text(orb_x1 + cw2 // 2, (ch_y0 + ch_y1) // 2,
                      text="\u25c9 Orb",
                      fill=col["bg"] if _orb_on else col["dim"],
                      font=("Segoe UI", 8, "bold"))
        self._hit["char"] = (chr_x1, ch_y0, chr_x1 + cw2, ch_y1)
        self._hit["orb"]  = (orb_x1, ch_y0, orb_x1 + cw2, ch_y1)

        ry = getattr(self, "_fy", y2 - 60)
        c.create_text(x2 - 20, ry - 52, text="INTERACTION MODE",
                      fill=col["dim"], font=("Consolas", 8), anchor="e")
        c.create_text(x2 - 20, ry - 36,
                      text="ABSTRACT ORB" if getattr(self, "_orb_mode", False)
                           else "CHARACTER",
                      fill=col["acc2"], font=("Consolas", 9), anchor="e")

        fy = getattr(self, "_fy", FCY + FW // 2 + 30)

        # ── intro (trimmed: one greeting + a rose accent underline) ────────
        iy = getattr(self, "_iy", fy + 34)
        _greet, _sub = self._greeting_pair()
        c.create_text(FCX, iy + 6, text=_greet,
                      fill=col["text"], font=("Segoe UI", 15))
        c.create_line(FCX - 44, iy + 20, FCX + 44, iy + 20,
                      fill=col["acc2"], width=2, smooth=True,
                      capstyle="round")

        # ── voice wave: REAL audio levels — premium bar visualizer ────────
        wy = getattr(self, "_wy", iy + 68)
        N   = 28
        bw2 = 8                       # bar pitch (width + gap)
        wx  = FCX - (N * bw2) // 2
        cy  = wy + 8                  # center line of the bars
        lvl = getattr(self, "_lvl_mic", 0.0)
        agent_on = (self._state != "OFF" and getattr(self, "_agent_power", True))
        voice_on = agent_on and not self.muted and lvl > 0.03
        if voice_on:
            target = 4.0 + min(18.0, lvl * 34.0)
        else:
            target = 1.2              # asleep: calm minimal dots
        self._wave_amp += (target - self._wave_amp) * 0.3
        amp = self._wave_amp
        wcol = col["mutcol"] if not agent_on else (
            col["mutcol"] if self.muted else (
                col["pri"] if self.speaking else col["acc2"]))
        for i in range(N):
            env = (math.sin(math.pi * i / (N - 1)) ** 0.8)
            liveliness = (0.55 + 0.45 * math.sin(t * 0.15 + i * 0.7)
                          * math.cos(t * 0.07 + i * 1.3))
            h = max(1.5, amp * env * liveliness)
            x = wx + i * bw2 + bw2 // 2
            # color: dim at the edges → accent mid → primary center
            if env > 0.86:
                bar_col = wcol
            elif env > 0.55:
                bar_col = col["acc2"] if not voice_on else wcol
            else:
                bar_col = col["dim"] if voice_on else col["mid"]
            c.create_line(x, cy - h, x, cy + h, fill=bar_col,
                          width=4, capstyle="round")

        # ── mic hint + session timer ──────────────────────────────────────
        hint_y = getattr(self, "_hint_y", wy + 34)
        if self._state == "OFF":
            mic = "AGENT OFF"
        elif self.muted:
            mic = "MICROPHONE OFF"
        elif self.speaking or self._state == "SPEAKING":
            mic = "SPEAKING\u2026"
        elif self._state == "LISTENING":
            mic = "LISTENING\u2026"
        elif self._state in ("THINKING", "PROCESSING"):
            mic = "THINKING\u2026"
        else:
            mic = "MICROPHONE ON"
        c.create_text(FCX, hint_y, text=mic,
                      fill=col["dim"], font=("Consolas", 8))
        # v1.7.3: bottom #speechReadiness status pill removed per user design spec

        # ── card foot (divider baked into _stage_bg_tk) ──────────────────
        sess = int(time.time() - getattr(self, "_session_t0", time.time()))
        c.create_text(FCX, y2 - 20,
                      text=f"\u25cf SESSION {sess // 60:02d}:{sess % 60:02d}",
                      fill=col["dim"], font=("Consolas", 8))

        # ── metrics row (below the card) ──────────────────────────────────
        my = y2 + 12
        zone_w = (wx1 - wx0) - 36
        _ac_, _tk_ = self._api_metrics()
        _lj_val = getattr(self, "_last_job_dur_str", "\u2014")
        _lj_sub = getattr(self, "_last_job_label", "MEASURED DURATION")
        metrics = [
            ("API CALLS", str(_ac_), "THIS JOB"),
            ("TOKENS", str(_tk_), "PROVIDER + EST."),
            ("LAST JOB", _lj_val, _lj_sub),
            ("LOCAL TIME", time.strftime("%I:%M %p"),
             time.strftime("%d %b").upper()),
        ]
        for i, (k, v, sub) in enumerate(metrics):
            cx = wx0 + 18 + (zone_w // 4) * i
            c.create_text(cx, my, text=k, fill=col["dim"],
                          font=("Consolas", 7), anchor="w")
            c.create_text(cx, my + 17, text=v, fill=col["text"],
                          font=("Consolas", 12), anchor="w")
            c.create_text(cx + 16 + len(v) * 8, my + 18, text=sub,
                          fill=col["dim"], font=("Consolas", 7), anchor="w")

        # ── chat column chrome (disclaimer + build strip, matching new.png) ──
        ccx = wx1 + self.CHW // 2
        c.create_text(
            ccx, H - 68,
            text="Live requests use your selected provider and quota.\n"
                 "Mic is off until consent \u00b7 Stop: app/tray; default Ctrl+Alt+Shift+F12.",
            fill=col["dim"], font=("Segoe UI", 7), justify="center",
            width=max(200, self.CHW - 24),
        )
        active_badge = ""
        try:
            from core.automation.task_supervisor import get_task_supervisor
            active_badge = get_task_supervisor().get_live_badge_text()
        except Exception:
            active_badge = ""
        if active_badge:
            pill_txt = f"{active_badge} [\u2715]"
            c.create_text(wx1 + 12, H - 28, text=pill_txt[:42],
                          fill=col["acc2"], font=("Segoe UI", 7, "bold"), anchor="w")
            self._hit["stop_active_tasks"] = (wx1 + 10, H - 38, W - 72, H - 18)
        else:
            self._hit.pop("stop_active_tasks", None)
            c.create_text(wx1 + 12, H - 28, text="\u2726 SONU AI \u00b7 ALWAYS ON",
                          fill=col["dim"], font=("Consolas", 7), anchor="w")
        c.create_text(W - 12, H - 28,
                      text=f"{APP_VERSION} / TITON",
                      fill=col["dim"], font=("Consolas", 7), anchor="e")
        self._hit["titon"] = (W - 58, H - 38, W - 8, H - 18)

    # ── Visual Permission Gate (Publish / High-Risk Action Modal) ────────────

    def show_approval_prompt(self, description: str, on_approve=None, on_cancel=None, on_approve_all=None):
        """Show an unmistakable, user-friendly one-click Permission Card.
        One click configures and authorizes the entire task/session without repeated prompts."""
        self._safe_ui(self._show_approval_prompt_ui, description, on_approve, on_cancel, on_approve_all)

    def dismiss_approval_prompt(self):
        self._safe_ui(self._dismiss_approval_prompt_ui)

    def _dismiss_approval_prompt_ui(self):
        win = getattr(self, "_approval_win", None)
        self._approval_win = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    def _show_approval_prompt_ui(self, description: str, on_approve=None, on_cancel=None, on_approve_all=None):
        self._dismiss_approval_prompt_ui()
        if not getattr(self, "root", None):
            return
        try:
            win = tk.Toplevel(self.root)
            win.title("SonuAI — এক ক্লিকে অনুমতি (One-Click Permission)")
            win.configure(bg="#111622")
            win.attributes("-topmost", True)
            win.resizable(False, False)
            w, h = 520, 245
            sx = max(40, (win.winfo_screenwidth() - w) // 2)
            sy = max(60, (win.winfo_screenheight() - h) // 3)
            win.geometry(f"{w}x{h}+{sx}+{sy}")

            hdr = tk.Label(
                win,
                text="🛡️  একবারে অনুমতি দিন  ·  ONE-CLICK SMART PERMISSION",
                bg="#111622", fg="#38BDF8",
                font=("Segoe UI", 10, "bold"), anchor="w", padx=16, pady=10,
            )
            hdr.pack(fill="x")

            body = tk.Label(
                win,
                text=(
                    f"SonuAI কাজটি সম্পন্ন করতে একবার অনুমতি চাইছে (একবার অনুমতি দিলেই সব ধাপ চালু হবে):\n"
                    f"• {description[:220]}"
                ),
                bg="#182032", fg="#F1F5F9",
                font=("Segoe UI", 9), justify="left", anchor="nw",
                wraplength=484, padx=14, pady=12,
            )
            body.pack(fill="both", expand=True, padx=14, pady=(0, 10))

            btn_row = tk.Frame(win, bg="#111622")
            btn_row.pack(fill="x", padx=14, pady=(0, 12))

            def _do_ok():
                self._dismiss_approval_prompt_ui()
                if callable(on_approve):
                    threading.Thread(target=on_approve, daemon=True).start()

            def _do_all():
                self._dismiss_approval_prompt_ui()
                cb = on_approve_all if callable(on_approve_all) else on_approve
                if callable(cb):
                    threading.Thread(target=cb, daemon=True).start()

            def _do_no():
                self._dismiss_approval_prompt_ui()
                if callable(on_cancel):
                    threading.Thread(target=on_cancel, daemon=True).start()

            tk.Button(
                btn_row,
                text="✅ অনুমতি দিন (Allow & Configure)",
                command=_do_ok,
                bg="#10B981", fg="#FFFFFF", activebackground="#059669",
                relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=7, cursor="hand2",
            ).pack(side="left", expand=True, fill="x", padx=(0, 5))

            tk.Button(
                btn_row,
                text="🔓 সব অনুমতি (Full Session)",
                command=_do_all,
                bg="#2563EB", fg="#FFFFFF", activebackground="#1D4ED8",
                relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=7, cursor="hand2",
            ).pack(side="left", expand=True, fill="x", padx=(0, 5))

            tk.Button(
                btn_row,
                text="❌ বাতিল",
                command=_do_no,
                bg="#EF4444", fg="#FFFFFF", activebackground="#DC2626",
                relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=7, cursor="hand2",
            ).pack(side="right", padx=(4, 0))

            win.protocol("WM_DELETE_WINDOW", _do_no)
            self._approval_win = win
        except Exception:
            pass

    # ── Log ───────────────────────────────────────────────────────────────────

    def write_log(self, text: str):
        self._safe_ui(self._write_log, text)

    # ── PC actions feed (separate from conversation, 2026-12-30) ──────────
    _ACTION_EMOJI_PREFIXES = (
        "\u25b6", "\u2713", "\u2714", "\u2705", "\u274c", "\u26a0", "\u2139",
        "\U0001f50c", "\U0001f6d1", "\U0001f4e5", "\U0001f4e4", "\u23f3",
        "\U0001f50a", "\U0001f507", "\U0001f4f7", "\U0001f5a5", "\U0001f5a5\ufe0f",
        "\U0001f310", "\U0001f50d", "\U0001f50e", "\u26a1", "\U0001f680",
        "\U0001f4c2", "\U0001f4c4", "\U0001f4cb", "\U0001f4dd", "\U0001f4be",
        "\U0001f4f1", "\U0001f4bb", "\U0001f3b5", "\U0001f3a7", "\U0001f3a4",
        "\U0001f3ac", "\U0001f3a5", "\U0001f5bc", "\U0001f4ca", "\U0001f517",
        "\U0001f527", "\U0001f9f9", "\U0001f4e6", "\U0001f504", "\U0001f501",
        "\u23f9", "\u23f8", "\u23ef", "\u26d4", "\u23ed", "\U0001f40d",
        "\U0001f3af", "\u25cf", "\U0001f534", "\U0001f7e2",
        "\U0001f4ac", "\U0001f514", "\u2709", "\U0001f197", "\u2b07", "\u2b06",
    )

    @classmethod
    def _is_action_line(cls, s: str) -> bool:
        t = str(s or "").strip()
        low = t.lower()
        for _pfx in ("sys:", "tool:"):
            if low.startswith(_pfx):
                t = t[len(_pfx):].strip()
                break
        # Project-engine progress/status lines are ACTIONS, never
        # conversation turns (v2.9.5 user directive + flood/hang fix).
        if (t.startswith("PROJECT [") or "[Chief Researcher]" in t
                or "[Sonu Security Gate]" in t or "[Sub-Agent" in t):
            return True
        return any(t.startswith(p) for p in cls._ACTION_EMOJI_PREFIXES)

    def write_action(self, text: str):
        """Record a PC action in the actions feed above the conversation."""
        self._safe_ui(self._emit_action_entry, str(text or ""))

    def _emit_action_entry(self, raw_text: str):
        s = str(raw_text or "").strip()
        if not s:
            return
        _slow = s.lower()
        for _pfx in ("sys:", "tool:"):
            if _slow.startswith(_pfx):
                s = s[len(_pfx):].strip()
                break
        widget = getattr(self, "_action_text", None)
        if widget is None:
            return
        try:
            widget.configure(state="normal")
            if not getattr(self, "_action_started", False):
                widget.delete("1.0", tk.END)
                self._action_started = True
            widget.insert(tk.END, s + "\n", "act")
            # Trim to the most recent ~60 action lines.
            try:
                lines = int(widget.index("end-1c").split(".")[0])
                if lines > 60:
                    widget.delete("1.0", f"{lines - 59}.0")
            except Exception:
                pass
            widget.see(tk.END)
            widget.configure(state="disabled")
        except Exception:
            pass

    def _write_log(self, text: str):
        self.typing_queue.append(text)
        if getattr(self, "_gpu_engine", None) is not None:
            try:
                tl0 = text.lower()
                role = "you" if tl0.startswith("you:") else ("ai" if tl0.startswith(("sonu ai:", "sonuai:", "ai:")) else "sys")
                self._gpu_engine.push_message(role, text)
            except Exception:
                pass
        stripped = text
        for prefix in ("[Guardian]", "[Monitor]", "[Email]", "⏰", "SYS:"):
            if text.startswith(prefix):
                stripped = text[len(prefix):].strip(" :")
                break
        self.last_event = stripped or self.last_event
        tl = text.lower()
        if tl.startswith("you:"):
            self.set_state("PROCESSING")
        elif tl.startswith("sonuai:") or tl.startswith("ai:"):
            self.set_state("SPEAKING")
        if not self.is_typing:
            self._start_typing()

    def _trim_log_if_needed(self):
        """Bound the number of message widgets in long sessions."""
        self._chat_trim_records()

    # ── Conversation bubbles (frame-based, advanced layout) ─────────────
    # Every message is a real widget column (header row + bubble) packed
    # into a scrolling canvas. Bubble Text widgets are measured and sized
    # to hug their text. The old single-tk.Text tag-band painting made
    # bubbles span the pane / leave huge empty colour blocks no matter
    # how margins were tuned (repeated user report) — this replaces it.

    def _chat_fonts(self):
        cfg = getattr(self, "_chat_style_cfg", None) or {}
        try:
            cfg = normalize_chat_style(cfg)
            self._chat_style_cfg = cfg
        except Exception:
            pass
        family = cfg.get("font_family", "Segoe UI")
        try:
            size = int(cfg.get("font_size", 11) or 11)
        except Exception:
            size = 11
        return (family, size), (family, max(7, size - 2), "bold")

    def _chat_font_obj(self, font_tuple):
        try:
            cache = getattr(self, "_chat_font_cache", None)
            if cache is None:
                cache = self._chat_font_cache = {}
            fnt = cache.get(font_tuple)
            if fnt is None:
                import tkinter.font as _tkf

                fnt = _tkf.Font(root=self.root, font=font_tuple)
                cache[font_tuple] = fnt
            return fnt
        except Exception:
            return None

    def _measure_chat_px(self, text, font_tuple):
        fnt = self._chat_font_obj(font_tuple)
        if fnt is not None:
            try:
                return float(fnt.measure(text or ""))
            except Exception:
                pass
        return float(len(text or "")) * 8.0

    def _chat_pane_width(self):
        try:
            w = int(self._chat_canvas.winfo_width())
        except Exception:
            w = 0
        return max(280, w - 20) if w > 80 else 640

    def _wrap_chat_lines(self, text, font_tuple, width_px):
        """Simulate word-wrap at width_px; returns (lines, widest_px)."""
        width_px = max(30, int(width_px or 300))
        lines: list[str] = []
        widest = 0.0
        for para in str(text or "").split("\n"):
            words = para.split(" ")
            cur = ""
            for w in words:
                trial = f"{cur} {w}".strip() if cur else w
                tw = self._measure_chat_px(trial, font_tuple)
                if tw <= width_px or not cur:
                    cur = trial
                    widest = max(widest, tw)
                else:
                    lines.append(cur)
                    cur = w
                    widest = max(widest, self._measure_chat_px(cur, font_tuple))
            lines.append(cur)
        fixed: list[str] = []
        for ln in lines:
            lw = self._measure_chat_px(ln, font_tuple)
            if lw > width_px and len(ln) > 1:
                n = int(lw // width_px) + 1
                per = max(1, len(ln) // n)
                for i in range(0, len(ln), per):
                    fixed.append(ln[i:i + per])
            else:
                fixed.append(ln)
        return fixed or [""], widest

    def _chat_bubble_geometry(self, text, font_tuple, pane_w):
        """(chars, lines) so the bubble hugs its text within 96% of pane.

        v2.9.6 (user directive): at most ~5-10px may stay empty beside a
        message box. ``_chat_pane_width`` already nets 20px (10px/side),
        so long messages now fill the pane to that 10px edge instead of
        stopping at 80% with a wide blank strip."""
        max_px = max(130, int(pane_w * 0.96))
        _lines, widest = self._wrap_chat_lines(text, font_tuple, max_px)
        astral = sum(1 for ch in str(text or "") if ord(ch) > 0xFFFF)
        target_px = min(max_px, widest + 18 + astral * 4)
        fnt = self._chat_font_obj(font_tuple)
        char_px = 7.0
        if fnt is not None:
            try:
                char_px = max(3.0, fnt.measure("x" * 10) / 10.0)
            except Exception:
                pass
        chars = max(4, int(target_px / char_px) + 1)
        real_lines, _w = self._wrap_chat_lines(
            text, font_tuple, max(40, int(chars * char_px) - 16))
        lines = max(1, len(real_lines) + (1 if astral else 0))
        return chars, lines

    def _chat_at_bottom(self):
        try:
            return float(self._chat_canvas.yview()[1]) >= 0.999
        except Exception:
            return True

    def _chat_should_follow(self):
        """Auto-follow the newest output (v2.9.5): True when pinned to
        the bottom OR the user hasn't scrolled up in the last 8s. The
        old at-bottom-only check went permanently False whenever the
        layout grew mid-stream, leaving the view stuck at the top."""
        if self._chat_at_bottom():
            return True
        try:
            return (time.monotonic() - float(getattr(self, "_chat_user_up_ts", 0.0) or 0.0)) > 8.0
        except Exception:
            return True

    def _chat_scroll_bottom(self):
        try:
            self._chat_canvas.yview_moveto(1.0)
            # Scrollregion can lag one layout pass behind a fresh
            # resize; re-pin on idle so the tail is always visible.
            self._chat_canvas.after_idle(
                lambda: self._chat_canvas.yview_moveto(1.0))
        except Exception:
            pass

    def _chat_on_body_configure(self, _event=None):
        try:
            self._chat_canvas.configure(
                scrollregion=self._chat_canvas.bbox("all"))
        except Exception:
            pass

    def _chat_on_canvas_configure(self, event=None):
        try:
            if event is not None and getattr(event, "widget", None) is self._chat_canvas:
                self._chat_canvas.itemconfigure(self._chat_win, width=event.width)
            aid = getattr(self, "_chat_resize_after", None)
            if aid is not None:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
            self._chat_resize_after = self.root.after(160, self._chat_rewrap_all)
        except Exception:
            pass

    def _chat_on_wheel(self, event):
        try:
            x0 = self._chat_canvas.winfo_rootx()
            y0 = self._chat_canvas.winfo_rooty()
            x1 = x0 + self._chat_canvas.winfo_width()
            y1 = y0 + self._chat_canvas.winfo_height()
            if not (x0 <= event.x_root < x1 and y0 <= event.y_root < y1):
                return
            delta = getattr(event, "delta", 0) or 0
            if delta > 0:
                self._chat_user_up_ts = time.monotonic()
                self._chat_canvas.yview_scroll(-3, "units")
            elif delta < 0:
                self._chat_canvas.yview_scroll(3, "units")
            elif str(getattr(event, "num", "")) == "4":
                self._chat_user_up_ts = time.monotonic()
                self._chat_canvas.yview_scroll(-3, "units")
            elif str(getattr(event, "num", "")) == "5":
                self._chat_canvas.yview_scroll(3, "units")
        except Exception:
            pass

    def _chat_insert_rich(self, widget, text_str, bg_hex):
        """Insert text (+ astral-emoji badge images) into a bubble Text."""
        if not text_str:
            return
        try:
            emj_sz = max(12, min(22, int((getattr(self, "_chat_style_cfg", {}) or {}).get("font_size", 11) or 11) + 6))
        except Exception:
            emj_sz = 16
        for kind, val in _icons.split_tk_safe_segments(str(text_str)):
            if kind == "emoji":
                ph = _icons.inline_emoji_photo(val, size=emj_sz, bg=bg_hex, master=self.root)
                if ph is not None:
                    self._inline_chat_imgs.append(ph)
                    widget.image_create(tk.END, image=ph, padx=2)
                else:
                    widget.insert(tk.END, val)
            elif val:
                widget.insert(tk.END, val)

    def _chat_add_record(self, role, header, text, *, before_frame=None, before_rec=None):
        """Create one message bubble (or sys line / chips row); return record."""
        rec = {"role": role, "header": header or "", "text": text if text is not None else "",
               "frame": None, "body": None}
        if not hasattr(self, "_chat_records"):
            self._chat_records = []
        body = getattr(self, "_chat_body", None)
        if body is None or tk is None:
            if isinstance(before_rec, dict):
                try:
                    self._chat_records.insert(self._chat_records.index(before_rec), rec)
                    return rec
                except Exception:
                    pass
            self._chat_records.append(rec)
            return rec
        was_bottom = self._chat_should_follow()
        palette = self._chat_palette()
        panel = palette.get("panel", "#000000")
        body_font, header_font = self._chat_fonts()
        outer = tk.Frame(body, bg=panel)
        rec["frame"] = outer
        if role == "chips":
            row = tk.Frame(outer, bg=panel)
            row.pack(side="left", anchor="w", padx=(8, 8), pady=(2, 6))
            for label in (text or []):
                tk.Button(
                    row, text=str(label),
                    command=(lambda v=str(label): self._use_suggestion(v)),
                    bg=self.col.get("input", panel), fg=self.col.get("text", "#ffffff"),
                    activebackground=self.col.get("mid", panel),
                    activeforeground=self.col.get("text", "#ffffff"),
                    relief="flat", borderwidth=0, cursor="hand2",
                    font=("Segoe UI", 8, "bold"), padx=9, pady=3,
                    highlightthickness=1,
                    highlightbackground=palette.get("border", panel),
                ).pack(side="left", padx=(0, 6), pady=2)
            rec["body"] = row
        elif role == "sys":
            lab = tk.Label(
                outer, text=f"{header} {text}".strip(), bg=panel,
                fg=self.col.get("acc", "#ffffff"), font=header_font,
                wraplength=max(200, int(self._chat_pane_width() * 0.9)),
                justify="left", anchor="w",
            )
            lab.pack(side="left", anchor="w", padx=(10, 10), pady=(4, 2))
            rec["body"] = lab
        else:
            is_you = role == "you"
            bubble_bg = palette.get("user_bg" if is_you else "ai_bg", panel)
            hdr_fg = self.col.get("pri" if is_you else "acc", "#ffffff")
            row = tk.Frame(outer, bg=panel)
            if is_you:
                row.pack(side="right", anchor="e", padx=(8, 8), pady=(7, 1))  # v2.9.6: side gap <=8px (was 70px reserved blank)
            else:
                row.pack(side="left", anchor="w", padx=(8, 8), pady=(7, 1))  # v2.9.6: side gap <=8px (was 70px reserved blank)
            hdr = tk.Frame(row, bg=panel)
            hdr.pack(fill="x")
            ic = self._chat_icon("user_badge" if is_you else "ai_badge")
            hlab = tk.Label(hdr, text=header, bg=panel, fg=hdr_fg, font=header_font)
            if is_you:
                hlab.pack(side="right")
                if ic is not None:
                    tk.Label(hdr, image=ic, bg=panel).pack(side="right", padx=(4, 0))
            else:
                if ic is not None:
                    tk.Label(hdr, image=ic, bg=panel).pack(side="left", padx=(0, 4))
                hlab.pack(side="left")
            # Rounded-corner bubble (v2.9.5): a Canvas draws the rounded
            # rect (fill + border); the measured Text sits inside it
            # inset so the corners stay visible. Tk Frames are square —
            # the canvas polygon is what gives the radius.
            bubble = tk.Canvas(row, bg=panel, highlightthickness=0, borderwidth=0)
            bubble.pack(pady=(2, 2), anchor="e" if is_you else "w")
            bubble_item = bubble.create_polygon(
                (0, 0, 0, 0), fill=bubble_bg,
                outline=palette.get("border", bubble_bg), width=1, smooth=True,
            )
            txt = tk.Text(
                bubble, bg=bubble_bg, fg=self.col.get("text", "#ffffff"),
                font=body_font, wrap="word", borderwidth=0, highlightthickness=0,
                padx=7, pady=4, insertbackground=self.col.get("pri", "#ffffff"),
                selectbackground=self.col.get("mid", bubble_bg),
                selectforeground=self.col.get("text", "#ffffff"),
            )
            bubble.create_window(10, 8, window=txt, anchor="nw")
            rec["body"] = txt
            rec["bubble"] = bubble
            rec["bubble_item"] = bubble_item
            self._chat_fill_bubble(rec)
        if isinstance(before_rec, dict) and before_frame is None:
            before_frame = before_rec.get("frame")
        if before_frame is not None:
            try:
                outer.pack(fill="x", before=before_frame)
            except Exception:
                outer.pack(fill="x")
        else:
            outer.pack(fill="x")
        # Keep record order == visual order (matters for restyles).
        _inserted = False
        if isinstance(before_rec, dict):
            try:
                _idx = self._chat_records.index(before_rec)
                self._chat_records.insert(_idx, rec)
                _inserted = True
            except Exception:
                pass
        if not _inserted:
            self._chat_records.append(rec)
        self._chat_trim_records()
        if was_bottom:
            self._chat_scroll_bottom()
        return rec

    def _chat_fill_bubble(self, rec):
        """(Re)fill a bubble Text from rec['text'] and resize it to hug."""
        txt = rec.get("body") if isinstance(rec, dict) else None
        if txt is None:
            return
        try:
            palette = self._chat_palette()
            bg = palette.get("user_bg" if rec.get("role") == "you" else "ai_bg", "#000000")
            txt.configure(state="normal")
            txt.delete("1.0", tk.END)
            self._chat_insert_rich(txt, rec.get("text", "") or "", bg)
            txt.configure(state="disabled")
        except Exception:
            pass
        self._chat_resize_bubble(rec, force=True)

    def _rounded_rect_points(self, x0, y0, x1, y1, r):
        """Polygon points for a rounded rectangle (canvas smooth=True)."""
        import math as _math
        r = max(1.0, min(float(r), (x1 - x0) / 2.0, (y1 - y0) / 2.0))
        pts = []
        for cx, cy, a0 in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0),
                           (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
            for i in range(5):
                ang = _math.radians(a0 + i * 22.5)
                pts.append(cx + r * _math.cos(ang))
                pts.append(cy + r * _math.sin(ang))
        return pts

    def _chat_resize_bubble(self, rec, force=False):
        txt = rec.get("body") if isinstance(rec, dict) else None
        if txt is None:
            return
        # Throttle during streaming: a resize per token forced full Tk
        # idle/layout passes and could swamp the UI thread (hang risk).
        _now = time.monotonic()
        if not force and _now - float(rec.get("_last_resize_ts") or 0.0) < 0.07:
            return
        rec["_last_resize_ts"] = _now
        try:
            body_font, _hf = self._chat_fonts()
            text = rec.get("text", "") or ""
            pane_w = self._chat_pane_width()
            max_px = max(150, int(pane_w * 0.96))  # v2.9.6: fill to ~10px of pane edge
            chars, _lines0 = self._chat_bubble_geometry(text, body_font, pane_w)
            astral = sum(1 for ch in text if ord(ch) > 0xFFFF)
            reqw = 0
            # Self-fitting loop: Tk's char-width unit can differ from
            # font.measure("x"), which made bubbles wider than the pane
            # and clipped text at the right edge. Measure the widget's
            # OWN requested width and shrink until it fits — no
            # update_idletasks forcing (that stalled the UI thread).
            for _try in range(4):
                txt.configure(width=chars, height=1)
                try:
                    reqw = int(txt.winfo_reqwidth())
                except Exception:
                    reqw = 0
                if not reqw or reqw <= max_px + 20:
                    break
                chars = max(4, int(chars * (max_px + 20) / reqw * 0.97))
            # Fresh-measure the FINAL char width so the wrap estimate
            # matches what Tk will actually lay out (never clips).
            try:
                txt.configure(width=chars, height=1)
                reqw = int(txt.winfo_reqwidth()) or reqw
            except Exception:
                pass
            inner_px = max(40, (reqw or max_px) - 20 - 14)
            real_lines, _w = self._wrap_chat_lines(text, body_font, inner_px)
            lines = max(1, len(real_lines) + (1 if astral else 0))
            txt.configure(width=chars, height=lines)
            # Size the rounded-rect canvas to hug the Text (inset 10/8).
            bubble = rec.get("bubble") if isinstance(rec, dict) else None
            item = rec.get("bubble_item") if isinstance(rec, dict) else None
            if bubble is not None and item is not None:
                try:
                    tw = int(txt.winfo_reqwidth())
                    th = int(txt.winfo_reqheight())
                    if tw > 0 and th > 0:
                        W, H = tw + 20, th + 16
                        bubble.configure(width=W, height=H)
                        bubble.coords(
                            item, *self._rounded_rect_points(1, 1, W - 1, H - 1, 11))
                except Exception:
                    pass
        except Exception:
            pass

    def _chat_trim_records(self, keep=180):
        try:
            recs = getattr(self, "_chat_records", []) or []
            while len(recs) > keep:
                victim = None
                for r in recs:
                    if r is not getattr(self, "_chat_stream_rec", None):
                        victim = r
                        break
                if victim is None:
                    break
                recs.remove(victim)
                fr = victim.get("frame") if isinstance(victim, dict) else None
                if fr is not None:
                    try:
                        fr.destroy()
                    except Exception:
                        pass
        except Exception:
            pass

    def _chat_destroy_record(self, rec):
        try:
            _st = getattr(self, "_type_reveal", None)
            if isinstance(_st, dict) and _st.get("rec") is rec:
                self._type_reveal = None
                _aid = _st.get("after")
                if _aid is not None:
                    try:
                        self.root.after_cancel(_aid)
                    except Exception:
                        pass
        except Exception:
            pass
        try:
            self._chat_records.remove(rec)
        except Exception:
            pass
        fr = rec.get("frame") if isinstance(rec, dict) else None
        if fr is not None:
            try:
                fr.destroy()
            except Exception:
                pass

    def _chat_clear_all(self):
        for rec in list(getattr(self, "_chat_records", []) or []):
            fr = rec.get("frame") if isinstance(rec, dict) else None
            if fr is not None:
                try:
                    fr.destroy()
                except Exception:
                    pass
        self._chat_records = []
        self._chat_stream_rec = None
        self._stream_active = False

    def _chat_rewrap_all(self):
        # Slice the work across idle ticks (v2.9.5 perf): rewrapping
        # every record synchronously during a resize drag could peg
        # the UI thread and trip Windows "(Not Responding)".
        self._chat_rewrap_todo = [
            r for r in list(getattr(self, "_chat_records", []) or [])
            if isinstance(r, dict) and r.get("role") in ("you", "ai")
        ]
        self._chat_rewrap_next()

    def _chat_rewrap_next(self):
        todo = list(getattr(self, "_chat_rewrap_todo", None) or [])
        self._chat_rewrap_todo = todo[10:]
        for rec in todo[:10]:
            self._chat_resize_bubble(rec, force=True)
        if self._chat_rewrap_todo:
            try:
                self.root.after(16, self._chat_rewrap_next)
            except Exception:
                pass

    def _chat_restyle_all(self):
        """Rebuild every bubble with current palette/fonts (theme/style)."""
        recs = list(getattr(self, "_chat_records", []) or [])
        if not recs or getattr(self, "_chat_body", None) is None:
            return
        stream_rec = getattr(self, "_chat_stream_rec", None)
        was_bottom = self._chat_should_follow()
        for rec in recs:
            fr = rec.get("frame") if isinstance(rec, dict) else None
            if fr is not None:
                try:
                    fr.destroy()
                except Exception:
                    pass
        self._chat_records = []
        self._chat_stream_rec = None
        for rec in recs:
            if not isinstance(rec, dict):
                continue
            new_rec = self._chat_add_record(
                rec.get("role", "ai"), rec.get("header", ""), rec.get("text", ""))
            if rec is stream_rec:
                self._chat_stream_rec = new_rec
        if was_bottom:
            self._chat_scroll_bottom()

    def _finish_stream(self):
        self._chat_stream_rec = None
        self._stream_active = False

    def _ensure_clean_turn_break(self):
        """Compatibility: streamed bubbles finalize themselves."""
        self._finish_stream()

    def _emit_turn_entry(self, raw_text: str):
        """Render one turn as a measured bubble; route system/tool/error
        notices to the PC actions feed (never into the conversation)."""
        s = str(raw_text or "").strip()
        if not s:
            return
        tl = s.lower()
        ts_suffix = self._chat_timestamp()

        if tl.startswith("you:"):
            body = s[4:].strip()
            stream_rec = getattr(self, "_chat_stream_rec", None)
            if getattr(self, "_stream_active", False) and isinstance(stream_rec, dict):
                self._chat_add_record("you", f"YOU{ts_suffix}", body, before_rec=stream_rec)
            else:
                self._chat_add_record("you", f"YOU{ts_suffix}", body)
            return

        for ai_pref in ("sonu ai:", "sonuai:", "ai:"):
            if tl.startswith(ai_pref):
                body = s[len(ai_pref):].strip()
                # A queued AI reply ends any in-flight stream bubble first.
                self._finish_stream()
                self._chat_complete_type_reveal()
                _rec = self._chat_add_record("ai", f"SONU AI{ts_suffix}", body)
                # Typing-script reveal (v2.9.6): while Sonu speaks, her
                # words appear progressively instead of the whole bubble
                # popping in at once. Headless records (no widget) keep
                # the full text immediately.
                if (isinstance(_rec, dict) and _rec.get("body") is not None
                        and len(body) > 24):
                    _rec["text"] = ""
                    try:
                        self._chat_fill_bubble(_rec)
                    except Exception:
                        pass
                    self._chat_start_type_reveal(_rec, body)
                return

        # PC actions go to their own feed above the conversation — never
        # mixed into the chat (2026-12-30 user directive).
        if self._is_action_line(s):
            self._emit_action_entry(s)
            return

        # System/tool/error notices likewise live in the actions feed,
        # NOT the conversation stream: the chat shows only YOU and
        # SONU AI bubbles (user directive).
        if (tl.startswith(("sys:", "[", "err:"))
                or "error" in tl or "failed" in tl):
            clean_note = s[4:].strip() if tl.startswith(("sys:", "err:")) else s
            if tl.startswith("err:") or "error" in tl or "failed" in tl:
                clean_note = "\u26a0 " + clean_note
            self._emit_action_entry(clean_note)
            return

        self._chat_add_record("sys", "", s)

    def _start_typing(self):
        if not self.typing_queue:
            self.is_typing = False
            if not self.speaking and not self.muted:
                self.set_state("LISTENING")
            return
        self.is_typing = True
        text = self.typing_queue.popleft()
        try:
            self._emit_turn_entry(text)
        except Exception:
            pass
        self._type_state = None
        self._type_after = self.root.after(18, self._start_typing)

    # ── Typing-script reveal (v2.9.6) ────────────────────────────────────
    # While Sonu is speaking, her conversation text appears immediately
    # and progressively (typing-script style), paced at roughly speech
    # speed (~16 chars/s). The Live path already streams chunk-by-chunk
    # via write_log_stream; this covers queued replies (offline voice,
    # announcements, typed commands) written via write_log("Sonu AI: …").

    def _chat_complete_type_reveal(self):
        """Finish any in-flight typing reveal instantly (full text in)."""
        st = getattr(self, "_type_reveal", None)
        if not isinstance(st, dict):
            return
        self._type_reveal = None
        aid = st.get("after")
        if aid is not None:
            try:
                self.root.after_cancel(aid)
            except Exception:
                pass
        rec = st.get("rec")
        full = st.get("full") or ""
        if isinstance(rec, dict) and (rec.get("text") or "") != full:
            rec["text"] = full
            if rec.get("body") is not None:
                try:
                    self._chat_fill_bubble(rec)
                except Exception:
                    pass

    def _chat_start_type_reveal(self, rec, full_text):
        full = str(full_text or "")
        if not full or not isinstance(rec, dict) or rec.get("body") is None:
            return
        self._chat_complete_type_reveal()
        dur = min(24.0, max(0.35, len(full) / 16.0))  # ~16 chars/s ≈ speech pace
        self._type_reveal = {
            "rec": rec, "full": full, "t0": time.monotonic(),
            "dur": dur, "shown": 0, "after": None,
        }
        self._chat_type_reveal_tick()

    def _chat_type_reveal_tick(self):
        st = getattr(self, "_type_reveal", None)
        if not isinstance(st, dict):
            return
        rec = st["rec"]
        full = st["full"]
        try:
            elapsed = time.monotonic() - float(st.get("t0") or 0.0)
            target = int(len(full) * min(1.0, elapsed / float(st.get("dur") or 1.0)))
            target = min(len(full), target)
            if target > int(st.get("shown") or 0):
                chunk = full[int(st["shown"]):target]
                st["shown"] = target
                rec["text"] = (rec.get("text") or "") + chunk
                txt = rec.get("body")
                if txt is not None:
                    was_bottom = self._chat_should_follow()
                    try:
                        pal = self._chat_palette()
                        txt.configure(state="normal")
                        self._chat_insert_rich(
                            txt, chunk, pal.get("ai_bg", "#000000"))
                        txt.configure(state="disabled")
                    except Exception:
                        pass
                    self._chat_resize_bubble(rec)
                    if was_bottom:
                        self._chat_scroll_bottom()
            if int(st.get("shown") or 0) >= len(full):
                self._type_reveal = None
                try:
                    self._chat_resize_bubble(rec, force=True)
                except Exception:
                    pass
                return
            st["after"] = self.root.after(24, self._chat_type_reveal_tick)
        except Exception:
            self._type_reveal = None

    # ── Live typing (real-time streamed replies — text appears WHILE the
    #    companion speaks, chunk by chunk, not after the turn) ──────────────
    def write_log_stream(self, chunk: str):
        self._safe_ui(self._write_log_stream, chunk)

    def write_log_stream_end(self):
        self._safe_ui(self._write_log_stream_end)

    def clear_active_ai_turn(self):
        """Delete the in-flight streamed AI turn (used by the strict
        default-language lock when a reply turns out to be in another
        language). Safe no-op when no stream is active."""
        self._safe_ui(self._clear_active_ai_turn)

    def _clear_active_ai_turn(self):
        try:
            rec = getattr(self, "_chat_stream_rec", None)
            if rec is not None:
                self._chat_destroy_record(rec)
            self._finish_stream()
        except Exception:
            pass

    def _flush_typing_now(self):
        """Finish any in-flight queued entries instantly before streaming."""
        try:
            self._chat_complete_type_reveal()
        except Exception:
            pass
        aid = getattr(self, "_type_after", None)
        if aid is not None:
            try:
                self.root.after_cancel(aid)
            except Exception:
                pass
            self._type_after = None
        self._type_state = None
        self.is_typing = False
        q = getattr(self, "typing_queue", None)
        if q:
            try:
                while q:
                    self._emit_turn_entry(str(q.popleft()))
            except Exception:
                pass

    def _write_log_stream(self, chunk: str):
        if not chunk:
            return
        try:
            self._flush_typing_now()
            rec = getattr(self, "_chat_stream_rec", None)
            if not getattr(self, "_stream_active", False) or rec is None:
                rec = self._chat_add_record(
                    "ai", f"SONU AI{self._chat_timestamp()}", "")
                self._chat_stream_rec = rec
                self._stream_active = True
            rec["text"] = (rec.get("text") or "") + str(chunk)
            txt = rec.get("body")
            if txt is not None:
                was_bottom = self._chat_should_follow()
                try:
                    palette = self._chat_palette()
                    txt.configure(state="normal")
                    self._chat_insert_rich(
                        txt, str(chunk), palette.get("ai_bg", "#000000"))
                    txt.configure(state="disabled")
                except Exception:
                    pass
                self._chat_resize_bubble(rec)
                if was_bottom:
                    self._chat_scroll_bottom()
        except Exception:
            pass

    def _write_log_stream_end(self):
        try:
            _rec = getattr(self, "_chat_stream_rec", None)
            if isinstance(_rec, dict):
                self._chat_resize_bubble(_rec, force=True)
            self._finish_stream()
        except Exception:
            pass

    # ── Legacy compat methods (main.py may still call them) ──────────────────

    def start_speaking(self):
        self.set_state("SPEAKING")

    def stop_speaking(self):
        if not self.muted:
            self.set_state("LISTENING")

    # ── API key ───────────────────────────────────────────────────────────────

    def _api_keys_exist(self):
        """A usable Gemini key must exist (env or config), not just the file."""
        if os.environ.get("SONUAI_GEMINI_API_KEY", "").strip():
            return True
        if os.environ.get("SONUAI_GEMINI_API_KEYS", "").strip():
            return True
        try:
            from core.security import keyring as _kr
            cfg = _kr.load_json(API_FILE)
        except Exception:
            # Fail closed if secret decryption/secure storage is unavailable.
            return False
        if isinstance(cfg.get("gemini_api_key"), str) and cfg["gemini_api_key"].strip():
            return True
        keys = cfg.get("gemini_api_keys")
        return bool(isinstance(keys, list) and
                    any(isinstance(k, str) and k.strip() for k in keys))

    def wait_for_api_key(self):
        while not self._api_key_ready:
            time.sleep(0.1)

    def _show_setup_ui(self):
        self.setup_frame = tk.Frame(
            self.root, bg=THEMES[self._theme]["hdr"],
            highlightbackground=THEMES[self._theme]["pri"], highlightthickness=1
        )
        self.setup_frame.place(relx=0.5, rely=0.5, anchor="center")

        tk.Label(self.setup_frame, text="◈  INITIALISATION REQUIRED",
                 fg=THEMES[self._theme]["pri"], bg=THEMES[self._theme]["hdr"],
                 font=("Segoe UI", 13, "bold")).pack(padx=28, pady=(20, 4))
        tk.Label(self.setup_frame,
                 text="Enter your free Gemini API key to start Sonu AI.",
                 fg=THEMES[self._theme]["dim"], bg=THEMES[self._theme]["hdr"],
                 font=("Segoe UI", 10)).pack(padx=28, pady=(0, 10))

        tk.Label(self.setup_frame, text="GEMINI API KEY  (encrypted locally with DPAPI)",
                 fg=THEMES[self._theme]["dim"], bg=THEMES[self._theme]["hdr"],
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=28, pady=(4, 3))
        self.gemini_entry = tk.Entry(
            self.setup_frame, width=48, fg=THEMES[self._theme]["text"],
            bg=THEMES[self._theme]["input"],
            insertbackground=THEMES[self._theme]["text"], borderwidth=0,
            highlightthickness=1, highlightbackground=THEMES[self._theme]["inp_border"],
            highlightcolor=THEMES[self._theme]["pri"],
            font=("Consolas", 10), show="•"
        )
        self.gemini_entry.pack(padx=28, pady=(0, 8), ipady=6)
        self.gemini_entry.bind("<Return>", lambda _e: self._save_api_keys())

        b_row = tk.Frame(self.setup_frame, bg=THEMES[self._theme]["hdr"])
        b_row.pack(fill="x", padx=28, pady=(6, 18))
        tk.Button(
            b_row, text="Get Free Key ↗",
            command=lambda: self._open_url("https://aistudio.google.com/apikey"),
            bg=THEMES[self._theme]["input"], fg=THEMES[self._theme]["dim"],
            activebackground=THEMES[self._theme]["mid"],
            activeforeground=THEMES[self._theme]["text"],
            font=("Segoe UI", 9), relief="flat", borderwidth=0,
            cursor="hand2", padx=12, pady=6
        ).pack(side="left")
        tk.Button(
            b_row, text="▸  INITIALISE SYSTEMS",
            command=self._save_api_keys, bg=THEMES[self._theme]["pri"],
            fg="#120b14", activebackground=THEMES[self._theme]["acc2"],
            activeforeground="#120b14", font=("Segoe UI", 10, "bold"),
            relief="flat", borderwidth=0, cursor="hand2", padx=18, pady=6
        ).pack(side="right")

    def _save_api_keys(self):
        gemini = self.gemini_entry.get().strip()
        if not gemini:
            return
        try:
            from core.security import keyring as _kr
            cfg = _kr.load_json(API_FILE)
            cfg["gemini_api_key"] = gemini
            _kr.save_json(API_FILE, cfg)
        except Exception as exc:
            # Never bypass DPAPI with a plaintext fallback if protected storage
            # fails. Keep setup active and avoid logging the entered secret.
            self._api_key_ready = False
            try:
                self.write_log(
                    "SYS: API key was not saved; secure storage failed ("
                    f"{type(exc).__name__}). Plaintext fallback is disabled."
                )
            except Exception:
                pass
            status = getattr(self, "_api_status", None)
            if status is not None:
                try:
                    status.configure(
                        text="Key not saved — secure storage failed.",
                        fg=THEMES[self._theme]["red"],
                    )
                except Exception:
                    pass
            return
        self.setup_frame.destroy()
        self._api_key_ready = True
        self.set_state("LISTENING")
        self.write_log("SYS: Systems initialised. SonuAI online.")
