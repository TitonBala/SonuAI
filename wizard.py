"""
wizard.py — SonuAI first-run setup wizard (5 steps, Tkinter).
================================================================
  1. Language     → हिन्दी (default) · English · বাংলা   (+ sample sentence)
  2. Character    → Best Friend · Girlfriend · Daughter · Sister (cards)
  3. Identity     → Name + Date of birth + Time zone (validated, saved)
  4. API Key      → Gemini API key (DPAPI encrypted; save now or skip)
  5. Confirm      → finalize_setup() writes profile + seeds 4 memories

`finalize_setup()` is a PURE function (no GUI) so tests can drive it directly.
tkinter is imported lazily inside run_wizard() — unit tests need no display.
"""

from core.storage.paths import get_config_path

from user_profile import (
    ALLOWED_LANGS, CHARACTER_IDS, DEFAULT_LANG, LANG_NAMES, LANG_SAMPLES,
    TIMEZONES, DEFAULT_TIMEZONE,
    ensure_characters, get_profile, normalize_lang, save_profile,
    seed_character_memories, display_name, load_characters,
)


def age_from_dob(day, month, year, _today=None):
    """Compute age in whole years from (day, month, year) strings.

    Returns (age_str, error) — age_str is "" when the date is invalid.
    Uses the DATE OF BIRTH from the wizard calendar fields; keeps the
    AGE_GUARD (<13 → study-companion mode) meaningful.
    """
    import datetime
    try:
        d, m, y = int(str(day).strip()), int(str(month).strip()), int(str(year).strip())
    except Exception:
        return "", "Enter day, month and year as numbers (DD MM YYYY)."
    try:
        dob = datetime.date(y, m, d)
    except ValueError:
        return "", "That date does not exist — check day/month/year."
    today = _today or datetime.date.today()
    if dob > today:
        return "", "Birth date cannot be in the future."
    if y < 1930 or (today - dob).days > 120 * 365.25:
        return "", "Age must be 120 or less."
    age = today.year - y - ((today.month, today.day) < (m, d))
    if age < 5:
        return "", "Age must be at least 5 to use Sonu AI."
    return str(age), ""


# ── pure finalizer (unit-tested) ─────────────────────────────────────────────
def finalize_setup(lang: str = DEFAULT_LANG, cid: str = "",
                   name: str = "", age: str = "",
                   api_key: str = "", dob: str = "",
                   timezone: str = "",
                   setup_voice_guidance=None,
                   pc_calibration_opt_in=None) -> dict:
    """Persist wizard choices + seed every character memory. Returns profile.

    v2.9.8: ``setup_voice_guidance`` (spoken step guidance, default ON,
    fully offline) and ``pc_calibration_opt_in`` (run the one-time PC
    calibration right after setup) persist when the GUI passes them;
    None leaves the stored values untouched (headless/unit defaults)."""
    lang = normalize_lang(lang) or DEFAULT_LANG          # fallback: Hindi
    if cid not in CHARACTER_IDS:
        cid = CHARACTER_IDS[0]
    name = str(name or "").strip()[:60]
    age  = str(age or "").strip()[:4]

    # ── API key (optional — wizard step 4; Settings can set it later) ───────
    api_key = str(api_key or "").strip()
    if api_key:
        try:
            cfg_path = get_config_path("api_keys.json")
            from core.security import keyring as _kr
            cfg = _kr.load_json(cfg_path)
            cfg["gemini_api_key"] = api_key
            _kr.save_json(cfg_path, cfg)
            print("[Wizard] ✅ Gemini API key saved to config/api_keys.json")
        except Exception as e:
            print(f"[Wizard] ⚠️ API key save failed: {e}")

    ensure_characters()
    _patch = {
        "wizard_completed": True,
        "language": lang,
        "active_character": cid,
        "user": {"name": name, "age": age, "dob": dob,
                 "timezone": str(timezone or DEFAULT_TIMEZONE)},
    }
    if setup_voice_guidance is not None:
        _patch["setup_voice_guidance"] = bool(setup_voice_guidance)
    _flow_done = False
    try:
        _flow_done = bool(get_profile().get("pc_calibration_flow_done"))
    except Exception:
        _flow_done = False
    if pc_calibration_opt_in is not None and not _flow_done:
        # One-time calibration consent (wizard Confirm step, default ON):
        # opting in enables the local inventory; opting out declines it
        # AND latches the once-only flow so it never appears again.
        if bool(pc_calibration_opt_in):
            _patch["privacy_pc_inventory_enabled"] = True
            _patch["pc_inventory_declined"] = False
            _patch["pc_calibration_flow_done"] = False
        else:
            _patch["pc_inventory_declined"] = True
            _patch["pc_calibration_flow_done"] = True
    profile = save_profile(_patch)
    seed_character_memories(name, age, lang, dob=dob, timezone=timezone)
    print(f"[Wizard] ✅ setup complete — lang={lang} character={cid} "
          f"name={name!r} age={age!r}")
    return profile


# ── Spoken step guidance (v2.9.8): fully offline bundled voices ────────
_WIZARD_VOICE_LINES = {
    "bn": (
        "স্বাগতম! প্রথমে আপনার ভাষা বেছে নিন।",
        "এখন আপনার সঙ্গী বেছে নিন — best friend, girlfriend, daughter, নাকি sister?",
        "আপনার নাম আর জন্ম তারিখ দিন।",
        "আপনার Gemini API key দিন। না দিলেও চলবে, পরে Settings থেকে দেওয়া যাবে।",
        "সব ঠিক আছে তো? Save and Start চাপুন। এরপর Sonu আপনার PC একবার calibration করবে।",
    ),
    "hi": (
        "स्वागत है! पहले अपनी भाषा चुनें।",
        "अब अपना साथी चुनें — best friend, girlfriend, daughter, या sister?",
        "अपना नाम और जन्म तिथि डालें।",
        "अपनी Gemini API key डालें। न डालें तो भी चलेगा, बाद में Settings से दे सकते हैं।",
        "सब ठीक है? Save and Start दबाएं। इसके बाद Sonu आपका PC एक बार calibrate करेगा।",
    ),
    "en": (
        "Welcome! First, choose your language.",
        "Now choose your companion — best friend, girlfriend, daughter, or sister?",
        "Enter your name and date of birth.",
        "Enter your Gemini API key. You can skip it and add it later in Settings.",
        "All good? Press Save and Start. Then Sonu will run a one-time PC calibration.",
    ),
}


def wizard_voice_line(lang: str, step_idx: int) -> str:
    """Spoken guidance line for a wizard step (pure; tests drive this)."""
    code = normalize_lang(lang) or DEFAULT_LANG
    lines = _WIZARD_VOICE_LINES.get(code) or _WIZARD_VOICE_LINES["en"]
    idx = max(0, min(int(step_idx or 0), len(lines) - 1))
    return lines[idx]


def speak_wizard_line(text: str, lang: str, character_id: str = "",
                      mood: str = "calm") -> bool:
    """Speak one guidance line with the bundled OFFLINE voice on a worker
    thread (never blocks the Tk loop; silent no-op without assets).
    Works with no network and no API key — first-run safe. The welcome
    line rides a warm "happy" tint (calm everywhere else) so the first
    voice a new user hears already sounds alive, not flat."""
    line = str(text or "").strip()
    if not line:
        return False
    try:
        import threading

        def _run():
            try:
                from core.voice.voice_manager import get_offline_voice_manager

                get_offline_voice_manager().speak(
                    line, normalize_lang(lang) or DEFAULT_LANG,
                    character_id=str(character_id or ""),
                    mood=str(mood or "calm"), mode="",
                )
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True, name="wizard-voice").start()
        return True
    except Exception:
        return False


def _apply_wizard_chrome(win) -> None:
    """Apply dark Win32 titlebar (DwmSetWindowAttribute) + Sonu iconbitmap."""
    try:
        from core.ui.window_chrome import apply_window_chrome
        apply_window_chrome(win, "Sonu AI Agent — First-time Setup")
        return
    except Exception:
        pass
    try:
        import sys as _sys
        from pathlib import Path as _P
        import ctypes as _ct
        win.title("Sonu AI Agent — First-time Setup")
        win.update_idletasks()
        if _sys.platform == "win32":
            _hwnd = _ct.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
            _val = _ct.c_int(1)
            for _attr in (20, 19):
                try:
                    _ct.windll.dwmapi.DwmSetWindowAttribute(
                        _hwnd, _attr, _ct.byref(_val), _ct.sizeof(_val))
                except Exception:
                    continue
        _base = (_P(_sys.executable).parent
                 if getattr(_sys, "frozen", False)
                 else _P(__file__).resolve().parent)
        _ico = _base / "assets" / "sonuai.ico"
        if _ico.exists():
            win.iconbitmap(str(_ico))
    except Exception:
        pass


# ── GUI ──────────────────────────────────────────────────────────────────────
def run_wizard() -> dict:
    """Blocking 5-step wizard window. Returns the (now complete) profile."""
    import sys as _sys
    if _sys.platform == "win32":
        try:
            import ctypes as _dpi_ct
            _dpi_ct.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    import tkinter as tk
    import fonts as F
    from core.ui.window_chrome import load_brand_photo

    # Pre-populate from existing profile when re-run from Settings
    existing = {}
    try:
        existing = get_profile() or {}
    except Exception:
        existing = {}
    ex_user = existing.get("user") or {}

    state = {
        "step": 0,
        "lang": normalize_lang(existing.get("language")) or DEFAULT_LANG,
        "cid": (existing.get("active_character")
                if existing.get("active_character") in CHARACTER_IDS
                else None),
        "name": str(ex_user.get("name") or ""),
        "age": str(ex_user.get("age") or ""),
        "dob": str(ex_user.get("dob") or ""),
        "timezone": str(ex_user.get("timezone") or DEFAULT_TIMEZONE),
        "api_key": "",
        "done": False,
        # v2.9.8: spoken guidance default ON (existing explicit False
        # sticks); one-time PC calibration opt-in defaults ON unless
        # the once-only flow already ran.
        "voice_guidance": existing.get("setup_voice_guidance") is not False,
        "calibration_done": bool(existing.get("pc_calibration_flow_done")
                                 or existing.get("pc_calibrated")),
        "pc_opt_in": True,
    }
    chars = load_characters()

    parent_root = getattr(tk, "_default_root", None)
    is_modal = parent_root is not None
    if is_modal:
        try:
            if not parent_root.winfo_exists():
                is_modal = False
        except Exception:
            is_modal = False

    root = tk.Toplevel(parent_root) if is_modal else tk.Tk()
    root.configure(bg=F.WIZ_BG)
    root.resizable(True, True)

    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    W = min(820, max(740, sw - 60))
    H = min(620, max(560, sh - 70))
    root.minsize(740, 540)
    root.geometry(f"{W}x{H}+{max(0, (sw - W) // 2)}+{max(0, (sh - H) // 2)}")

    if not is_modal:
        try:
            dpi = root.winfo_fpixels("1i")
            root.tk.call("tk", "scaling", dpi / 72.0)
        except Exception:
            pass
    else:
        try:
            root.transient(parent_root)
            root.grab_set()
        except Exception:
            pass

    # Apply dark titlebar + Sonu icon AFTER geometry/resizable/transient
    _apply_wizard_chrome(root)

    # ── header (brand emblem + crisp typography + step badge) ───────────────
    hdr = tk.Frame(root, bg=F.WIZ_BG)
    hdr.pack(side="top", fill="x", padx=28, pady=(18, 6))

    hdr_top = tk.Frame(hdr, bg=F.WIZ_BG)
    hdr_top.pack(fill="x")

    _logo_photo = load_brand_photo(root, 28)
    if _logo_photo is not None:
        root._wiz_logo_ref = _logo_photo
        tk.Label(hdr_top, image=_logo_photo, bg=F.WIZ_BG,
                 borderwidth=0).pack(side="left", padx=(0, 10))
    else:
        tk.Label(hdr_top, text="✦", bg=F.WIZ_BG, fg=F.WIZ_ACCENT,
                 font=(F.PRIMARY, 16, "bold")).pack(side="left", padx=(0, 8))

    tk.Label(hdr_top, text="SONU AI  —  SETUP WIZARD", bg=F.WIZ_BG,
             fg=F.WIZ_ACCENT, font=(F.PRIMARY, 15, "bold")).pack(side="left")

    step_pill = tk.Label(
        hdr_top, text="STEP 1 OF 5", bg=F.WIZ_PANEL2, fg=F.WIZ_DIM,
        font=(F.MONO, 9, "bold"), padx=10, pady=3,
        highlightthickness=1, highlightbackground=F.WIZ_BORDER)
    step_pill.pack(side="right")

    tk.Label(
        hdr,
        text="हिन्दी (default)  ·  English  ·  বাংলা   —   4 personal companions with private local memory",
        bg=F.WIZ_BG, fg=F.WIZ_DIM, font=(F.INDIC, 10)
    ).pack(anchor="w", pady=(4, 0))

    # progress bar segments (5 steps)
    dots = tk.Frame(root, bg=F.WIZ_BG)
    dots.pack(side="top", fill="x", padx=28, pady=(8, 0))
    dot_bars = []
    step_names = ("1 · Language", "2 · Companion", "3 · Identity",
                  "4 · API Key", "5 · Confirm")
    for i, sname in enumerate(step_names):
        seg = tk.Frame(dots, bg=F.WIZ_BG)
        seg.pack(side="left", fill="x", expand=True,
                 padx=(0 if i == 0 else 4, 0 if i == 4 else 4))
        bar = tk.Frame(seg, bg=F.WIZ_BORDER, height=3)
        bar.pack(fill="x")
        lbl = tk.Label(seg, text=sname, bg=F.WIZ_BG, fg=F.WIZ_DIM,
                       font=(F.PRIMARY, 8, "bold"), anchor="w")
        lbl.pack(anchor="w", pady=(3, 0))
        dot_bars.append((bar, lbl))

    # ── footer buttons — PACKED SIDE=BOTTOM *BEFORE* BODY so buttons can
    #    NEVER be pushed off-screen at any DPI or resolution! ───────────────
    foot = tk.Frame(root, bg=F.WIZ_BG)
    foot.pack(side="bottom", fill="x", padx=28, pady=(6, 18))

    back_btn = tk.Button(
        foot, text="←  Back", font=(F.PRIMARY, 10, "bold"), relief="flat",
        borderwidth=0, bg=F.WIZ_PANEL2, fg=F.WIZ_TEXT,
        activebackground=F.WIZ_BORDER, activeforeground=F.WIZ_TEXT,
        highlightthickness=1, highlightbackground=F.WIZ_BORDER,
        cursor="hand2", padx=18, pady=7,
        command=lambda: goto(state["step"] - 1))
    back_btn.pack(side="left")

    foot_hint = tk.Label(foot, text="Press Enter ↵ to continue",
                         bg=F.WIZ_BG, fg=F.WIZ_DIM, font=(F.PRIMARY, 9))
    foot_hint.pack(side="left", padx=16)

    next_btn = tk.Button(
        foot, text="Next  →", font=(F.PRIMARY, 11, "bold"), relief="flat",
        borderwidth=0, bg=F.WIZ_ACCENT, fg="#120b14",
        activebackground="#f5b8d2", activeforeground="#120b14",
        cursor="hand2", padx=24, pady=7,
        command=lambda: goto(state["step"] + 1))
    next_btn.pack(side="right")

    # ── main card body (packed AFTER footer -> gets remaining height cleanly) ─
    body = tk.Frame(root, bg=F.WIZ_PANEL, highlightbackground=F.WIZ_BORDER,
                    highlightthickness=1)
    body.pack(side="top", fill="both", expand=True, padx=28, pady=(10, 6))

    def clear_body():
        for w in body.winfo_children():
            w.destroy()

    def set_step_title(text, sub=""):
        top = tk.Frame(body, bg=F.WIZ_PANEL)
        top.pack(fill="x", padx=26, pady=(18, 4))
        tk.Label(top, text=text, bg=F.WIZ_PANEL, fg=F.WIZ_TEXT,
                 font=(F.PRIMARY, 16, "bold")).pack(anchor="w")
        if sub:
            tk.Label(top, text=sub, bg=F.WIZ_PANEL, fg=F.WIZ_DIM,
                     font=(F.PRIMARY, 10), justify="left").pack(
                anchor="w", pady=(2, 0))
        tk.Frame(body, bg=F.WIZ_BORDER, height=1).pack(
            fill="x", padx=26, pady=(8, 4))

    # ── STEP 0: language ─────────────────────────────────────────────────────
    def step_language():
        clear_body()
        set_step_title("1 · Choose Conversation Language",
                       "Hindi is selected by default — switch any time from the top bar or Settings.")
        row = tk.Frame(body, bg=F.WIZ_PANEL)
        row.pack(fill="both", expand=True, padx=26, pady=14)
        lang_btns = {}
        sub_names = {"hi": "Hindi  ·  Default", "en": "English", "bn": "Bengali"}

        sample_card = tk.Frame(body, bg=F.WIZ_PANEL2,
                               highlightbackground=F.WIZ_BORDER,
                               highlightthickness=1)
        sample_card.pack(fill="x", padx=26, pady=(0, 18))
        tk.Label(sample_card, text="VOICE GREETING PREVIEW", bg=F.WIZ_PANEL2,
                 fg=F.WIZ_DIM, font=(F.MONO, 8, "bold")).pack(
            anchor="w", padx=16, pady=(10, 2))
        sample_lbl = tk.Label(sample_card, text="", bg=F.WIZ_PANEL2,
                              fg=F.WIZ_ACCENT, font=F.H2, anchor="w",
                              justify="left", wraplength=700)
        sample_lbl.pack(fill="x", padx=16, pady=(0, 12))

        def pick(l):
            state["lang"] = l
            for k, (card, t1, t2) in lang_btns.items():
                sel = (k == l)
                bgc = "#2b1628" if sel else F.WIZ_PANEL2
                card.configure(bg=bgc,
                               highlightthickness=2 if sel else 1,
                               highlightbackground=F.WIZ_ACCENT if sel else F.WIZ_BORDER)
                t1.configure(bg=bgc, fg=F.WIZ_ACCENT if sel else F.WIZ_TEXT)
                t2.configure(bg=bgc, fg=F.WIZ_TEXT if sel else F.WIZ_DIM)
            sample_lbl.configure(text=f"“{LANG_SAMPLES[l]}”",
                                 font=(F.family_for(l), 13, "bold"))

        for i, l in enumerate(ALLOWED_LANGS):
            card = tk.Frame(row, bg=F.WIZ_PANEL2, cursor="hand2",
                            highlightthickness=1, highlightbackground=F.WIZ_BORDER)
            card.grid(row=0, column=i, padx=7, sticky="nsew")
            row.columnconfigure(i, weight=1)
            row.rowconfigure(0, weight=1)
            t1 = tk.Label(card, text=LANG_NAMES[l],
                          font=(F.family_for(l), 17, "bold"),
                          bg=F.WIZ_PANEL2, fg=F.WIZ_TEXT, cursor="hand2")
            t1.pack(expand=True, pady=(20, 2))
            t2 = tk.Label(card, text=sub_names.get(l, l),
                          font=(F.PRIMARY, 9), bg=F.WIZ_PANEL2,
                          fg=F.WIZ_DIM, cursor="hand2")
            t2.pack(pady=(0, 18))
            for w in (card, t1, t2):
                w.bind("<Button-1>", lambda _e, ll=l: pick(ll))
            lang_btns[l] = (card, t1, t2)

        pick(state["lang"])

        # 🔊 Spoken guidance toggle (default ON; offline bundled voice).
        _vg_row = tk.Frame(body, bg=F.WIZ_PANEL)
        _vg_row.pack(fill="x", padx=26, pady=(0, 16))
        _vg_var = tk.BooleanVar(value=bool(state.get("voice_guidance")))

        def _vg_toggled():
            state["voice_guidance"] = bool(_vg_var.get())
            if state["voice_guidance"]:
                speak_wizard_line(
                    wizard_voice_line(state["lang"], state["step"]),
                    state["lang"], state.get("cid") or "",
                    mood="happy" if state["step"] == 0 else "calm")

        tk.Checkbutton(
            _vg_row, variable=_vg_var, command=_vg_toggled,
            text="\U0001f50a Spoken guidance during setup (offline voice)",
            bg=F.WIZ_PANEL, fg=F.WIZ_TEXT, activebackground=F.WIZ_PANEL,
            activeforeground=F.WIZ_TEXT, selectcolor=F.WIZ_PANEL2,
            font=(F.PRIMARY, 10, "bold"), cursor="hand2",
        ).pack(side="left")
        state["_vg_var"] = _vg_var

    # ── STEP 1: character ────────────────────────────────────────────────────
    def step_character():
        clear_body()
        set_step_title("2 · Choose Your Companion",
                       "Every companion has a distinct personality and a completely separate memory vault.")
        grid = tk.Frame(body, bg=F.WIZ_PANEL)
        grid.pack(fill="both", expand=True, padx=26, pady=12)
        card_btns = {}
        badges = {
            "bestfriend": ("✦", "Playful · Warm · Everyday"),
            "girlfriend": ("♥", "Affectionate · Close · Caring"),
            "daughter":   ("❀", "Gentle · Curious · Safe (<13 guard)"),
            "sister":     ("◈", "Friendly · Supportive · Calm"),
        }

        def pick(c):
            state["cid"] = c
            for k, (card, title_l, sub_l) in card_btns.items():
                sel = (k == c)
                bgc = "#2b1628" if sel else F.WIZ_PANEL2
                card.configure(bg=bgc,
                               highlightthickness=2 if sel else 1,
                               highlightbackground=F.WIZ_ACCENT if sel else F.WIZ_BORDER)
                title_l.configure(bg=bgc, fg=F.WIZ_ACCENT if sel else F.WIZ_TEXT)
                sub_l.configure(bg=bgc, fg=F.WIZ_TEXT if sel else F.WIZ_DIM)

        for i, cid in enumerate(CHARACTER_IDS):
            ch = chars.get(cid, {})
            disp = (ch.get("display") or {}).get(state["lang"]) or \
                   (ch.get("display") or {}).get("en", cid)
            sym, desc = badges.get(cid, ("✦", ch.get("mode", "")))
            voice = ch.get("voice", "Zephyr")
            card = tk.Frame(grid, bg=F.WIZ_PANEL2, cursor="hand2",
                            highlightthickness=1, highlightbackground=F.WIZ_BORDER)
            card.grid(row=i // 2, column=i % 2, padx=7, pady=6, sticky="nsew")
            grid.columnconfigure(i % 2, weight=1)
            grid.rowconfigure(i // 2, weight=1)
            title_l = tk.Label(
                card, text=f"{sym}   {disp}",
                font=(F.family_for(state["lang"]), 13, "bold"),
                bg=F.WIZ_PANEL2, fg=F.WIZ_TEXT, anchor="w", cursor="hand2")
            title_l.pack(fill="x", padx=16, pady=(14, 3))
            sub_l = tk.Label(
                card, text=f"Voice: {voice}   ·   {desc}",
                font=(F.PRIMARY, 9), bg=F.WIZ_PANEL2, fg=F.WIZ_DIM,
                anchor="w", cursor="hand2")
            sub_l.pack(fill="x", padx=16, pady=(0, 14))
            for w in (card, title_l, sub_l):
                w.bind("<Button-1>", lambda _e, c=cid: pick(c))
            card_btns[cid] = (card, title_l, sub_l)

        if state["cid"] is None:
            state["cid"] = CHARACTER_IDS[0]
        pick(state["cid"])

    # ── STEP 2: name + DOB + timezone ────────────────────────────────────────
    def step_identity():
        clear_body()
        set_step_title(
            "3 · Your Identity",
            "Name, date of birth and local time zone — saved privately on your PC.")
        frm = tk.Frame(body, bg=F.WIZ_PANEL)
        frm.pack(fill="x", padx=26, pady=(6, 8))

        tk.Label(frm, text="Your name", bg=F.WIZ_PANEL, fg=F.WIZ_TEXT,
                 font=(F.PRIMARY, 10, "bold")).pack(anchor="w")
        name_ent = tk.Entry(
            frm, font=(F.PRIMARY, 12), relief="flat", borderwidth=0,
            bg=F.WIZ_PANEL2, fg=F.WIZ_TEXT, insertbackground=F.WIZ_TEXT,
            highlightthickness=1, highlightbackground=F.WIZ_BORDER,
            highlightcolor=F.WIZ_ACCENT)
        name_ent.pack(fill="x", pady=(4, 12), ipady=6)
        if state["name"]:
            name_ent.insert(0, state["name"])

        # ── Date of birth: DD / MM / YYYY + inline live age badge ──────
        tk.Label(frm, text="Date of birth  (DD / MM / YYYY)",
                 bg=F.WIZ_PANEL, fg=F.WIZ_TEXT,
                 font=(F.PRIMARY, 10, "bold")).pack(anchor="w")
        drow = tk.Frame(frm, bg=F.WIZ_PANEL)
        drow.pack(fill="x", pady=(4, 12))

        dd_var = tk.StringVar(master=root)
        mm_var = tk.StringVar(master=root)
        yy_var = tk.StringVar(master=root)

        def _dob_entry(width, var):
            return tk.Entry(
                drow, textvariable=var, font=(F.MONO, 12, "bold"), width=width,
                relief="flat", borderwidth=0, bg=F.WIZ_PANEL2, fg=F.WIZ_TEXT,
                insertbackground=F.WIZ_TEXT, highlightthickness=1,
                highlightbackground=F.WIZ_BORDER, highlightcolor=F.WIZ_ACCENT,
                justify="center")

        dd = _dob_entry(4, dd_var)
        mm = _dob_entry(4, mm_var)
        yy = _dob_entry(6, yy_var)
        dd.pack(side="left", ipady=6)
        tk.Label(drow, text=" / ", bg=F.WIZ_PANEL, fg=F.WIZ_DIM,
                 font=(F.PRIMARY, 12, "bold")).pack(side="left", padx=2)
        mm.pack(side="left", ipady=6)
        tk.Label(drow, text=" / ", bg=F.WIZ_PANEL, fg=F.WIZ_DIM,
                 font=(F.PRIMARY, 12, "bold")).pack(side="left", padx=2)
        yy.pack(side="left", ipady=6)

        age_lbl = tk.Label(drow, text="e.g. 15 / 07 / 1992", bg=F.WIZ_PANEL,
                           fg=F.WIZ_DIM, font=(F.PRIMARY, 10, "bold"))
        age_lbl.pack(side="left", padx=(16, 0))

        _dob = str(state.get("dob", "") or "")
        if "/" in _dob:
            _p = _dob.split("/")
            if len(_p) == 3:
                dd.insert(0, _p[0]); mm.insert(0, _p[1]); yy.insert(0, _p[2])

        # ── Time zone: clean searchable selector (no Motif OptionMenu box) ──
        tk.Label(frm, text="Time zone  (used for day/night awareness, alarms & briefings)",
                 bg=F.WIZ_PANEL, fg=F.WIZ_TEXT,
                 font=(F.PRIMARY, 10, "bold")).pack(anchor="w")
        _tzvar = tk.StringVar(master=root,
                              value=str(state.get("timezone") or DEFAULT_TIMEZONE))
        state["_tzvar"] = _tzvar

        tz_box = tk.Frame(frm, bg=F.WIZ_PANEL2, highlightthickness=1,
                          highlightbackground=F.WIZ_BORDER, cursor="hand2")
        tz_box.pack(fill="x", pady=(4, 4))
        tz_val_lbl = tk.Label(tz_box, textvariable=_tzvar, bg=F.WIZ_PANEL2,
                              fg=F.WIZ_TEXT, font=(F.PRIMARY, 11),
                              anchor="w", cursor="hand2")
        tz_val_lbl.pack(side="left", fill="x", expand=True, padx=12, pady=7)
        tz_chev = tk.Label(tz_box, text="▾  Change", bg=F.WIZ_PANEL2,
                           fg=F.WIZ_ACCENT, font=(F.PRIMARY, 9, "bold"),
                           cursor="hand2")
        tz_chev.pack(side="right", padx=12)

        def _open_tz_picker(_event=None):
            pop = tk.Toplevel(root)
            pop.configure(bg=F.WIZ_PANEL)
            pop.resizable(True, True)
            pw, ph = 480, 360
            rx = root.winfo_rootx() + max(20, (root.winfo_width() - pw) // 2)
            ry = root.winfo_rooty() + max(20, (root.winfo_height() - ph) // 2)
            pop.geometry(f"{pw}x{ph}+{rx}+{ry}")
            try:
                pop.transient(root)
                pop.grab_set()
            except Exception:
                pass
            try:
                from core.ui.window_chrome import apply_window_chrome
                apply_window_chrome(pop, "Select Time Zone")
            except Exception:
                pop.title("Select Time Zone")

            tk.Label(pop, text="Search country or city", bg=F.WIZ_PANEL,
                     fg=F.WIZ_DIM, font=(F.PRIMARY, 9, "bold")).pack(
                anchor="w", padx=14, pady=(12, 3))
            q_ent = tk.Entry(
                pop, font=(F.PRIMARY, 11), relief="flat", borderwidth=0,
                bg=F.WIZ_PANEL2, fg=F.WIZ_TEXT, insertbackground=F.WIZ_TEXT,
                highlightthickness=1, highlightbackground=F.WIZ_ACCENT)
            q_ent.pack(fill="x", padx=14, pady=(0, 8), ipady=5)

            lframe = tk.Frame(pop, bg=F.WIZ_PANEL2, highlightthickness=1,
                              highlightbackground=F.WIZ_BORDER)
            lframe.pack(fill="both", expand=True, padx=14, pady=(0, 12))
            sb = tk.Scrollbar(lframe, orient="vertical")
            lb = tk.Listbox(
                lframe, bg=F.WIZ_PANEL2, fg=F.WIZ_TEXT,
                selectbackground=F.WIZ_ACCENT, selectforeground="#120b14",
                relief="flat", borderwidth=0, highlightthickness=0,
                font=(F.PRIMARY, 10), yscrollcommand=sb.set,
                activestyle="none")
            sb.configure(command=lb.yview)
            sb.pack(side="right", fill="y")
            lb.pack(side="left", fill="both", expand=True, padx=4, pady=4)

            def _fill(q=""):
                ql = q.strip().lower()
                lb.delete(0, "end")
                cur = _tzvar.get()
                sel_idx = 0
                shown = [tz for tz in TIMEZONES if not ql or ql in tz.lower()]
                for idx_tz, tz in enumerate(shown):
                    lb.insert("end", tz)
                    if tz == cur:
                        sel_idx = idx_tz
                if shown:
                    lb.selection_set(sel_idx)
                    lb.see(sel_idx)

            def _choose(_e=None):
                sel = lb.curselection()
                if sel:
                    chosen = lb.get(sel[0])
                    _tzvar.set(chosen)
                    state["timezone"] = chosen
                    pop.destroy()

            q_ent.bind("<KeyRelease>", lambda _e: _fill(q_ent.get()))
            q_ent.bind("<Return>", _choose)
            q_ent.bind("<Escape>", lambda _e: pop.destroy())
            lb.bind("<Double-Button-1>", _choose)
            lb.bind("<Return>", _choose)
            _fill()
            q_ent.focus_set()

        for _w in (tz_box, tz_val_lbl, tz_chev):
            _w.bind("<Button-1>", _open_tz_picker)

        err_lbl = tk.Label(frm, text="", bg=F.WIZ_PANEL, fg="#f87171",
                           font=(F.PRIMARY, 9, "bold"))
        err_lbl.pack(anchor="w", pady=(4, 0))
        state["_err"] = err_lbl

        def _live_age(*_a):
            err_lbl.configure(text="")
            d_s, m_s, y_s = dd.get().strip(), mm.get().strip(), yy.get().strip()
            if not (d_s or m_s or y_s):
                age_lbl.configure(text="e.g. 15 / 07 / 1992", fg=F.WIZ_DIM)
                return
            a_str, err = age_from_dob(d_s, m_s, y_s)
            if a_str:
                age_lbl.configure(text=f"✓  Age: {a_str} years", fg=F.WIZ_OK)
            elif len(y_s) >= 4 and err:
                age_lbl.configure(text=err, fg="#f87171")
            else:
                age_lbl.configure(text="DD / MM / YYYY", fg=F.WIZ_DIM)

        def _auto_advance(ent, maxlen, nxt):
            def _on_key(ev):
                _live_age()
                if ev.keysym in ("BackSpace", "Left", "Right", "Tab", "Shift_L", "Shift_R"):
                    return
                if len(ent.get().strip()) >= maxlen:
                    nxt.focus_set()
            return _on_key

        for _dv in (dd_var, mm_var, yy_var):
            _dv.trace_add("write", _live_age)
        dd.bind("<KeyRelease>", _auto_advance(dd, 2, mm))
        mm.bind("<KeyRelease>", _auto_advance(mm, 2, yy))
        yy.bind("<KeyRelease>", _live_age)
        _live_age()

        state["_entries"] = (name_ent, (dd, mm, yy))
        name_ent.focus_set()

    def _harvest_identity(validate: bool = False) -> bool:
        """Read Identity widgets into `state`. When `validate=True` and the
        user typed a partial/invalid birth date, display the inline error and
        return False so they can fix it right on Step 3."""
        if "_entries" in state:
            try:
                ne, (_dd, _mm, _yy) = state["_entries"]
                if ne.winfo_exists():
                    state["name"] = ne.get().strip()
                    d_s = _dd.get().strip()
                    m_s = _mm.get().strip()
                    y_s = _yy.get().strip()
                    if d_s or m_s or y_s:
                        _a, _e = age_from_dob(d_s, m_s, y_s)
                        if _a:
                            state["dob"] = f"{d_s.zfill(2)}/{m_s.zfill(2)}/{y_s}"
                            state["age"] = _a
                        elif validate:
                            if "_err" in state and state["_err"].winfo_exists():
                                state["_err"].configure(text=f"⚠  {_e}")
                            return False
                    else:
                        state["dob"] = ""
                        state["age"] = ""
            except Exception:
                pass
        if "_tzvar" in state:
            try:
                state["timezone"] = state["_tzvar"].get() or DEFAULT_TIMEZONE
            except Exception:
                pass
        return True

    # ── STEP 3: Gemini API key (optional) ───────────────────────────────────
    def step_apikey():
        clear_body()
        set_step_title(
            "4 · Gemini API Key",
            "Paste your free key from aistudio.google.com/apikey — or skip now and add it later in Settings.")
        frm = tk.Frame(body, bg=F.WIZ_PANEL)
        frm.pack(fill="x", padx=26, pady=14)

        tk.Label(frm, text="GEMINI API KEY", bg=F.WIZ_PANEL, fg=F.WIZ_TEXT,
                 font=(F.PRIMARY, 10, "bold")).pack(anchor="w")

        erow = tk.Frame(frm, bg=F.WIZ_PANEL)
        erow.pack(fill="x", pady=(4, 10))
        api_ent = tk.Entry(
            erow, font=(F.MONO, 11), relief="flat", borderwidth=0, show="•",
            bg=F.WIZ_PANEL2, fg=F.WIZ_TEXT, insertbackground=F.WIZ_TEXT,
            highlightthickness=1, highlightbackground=F.WIZ_BORDER,
            highlightcolor=F.WIZ_ACCENT)
        api_ent.pack(side="left", fill="x", expand=True, ipady=7)
        if state.get("api_key"):
            api_ent.insert(0, state["api_key"])
        state["_api_entry"] = api_ent

        shown = {"v": False}

        def _toggle_show():
            shown["v"] = not shown["v"]
            api_ent.configure(show="" if shown["v"] else "•")
            show_btn.configure(text="HIDE" if shown["v"] else "SHOW")

        show_btn = tk.Button(
            erow, text="SHOW", command=_toggle_show, font=(F.MONO, 9, "bold"),
            relief="flat", borderwidth=0, bg=F.WIZ_PANEL2, fg=F.WIZ_DIM,
            activebackground=F.WIZ_BORDER, activeforeground=F.WIZ_TEXT,
            highlightthickness=1, highlightbackground=F.WIZ_BORDER,
            cursor="hand2", padx=12)
        show_btn.pack(side="left", fill="y", padx=(8, 0))

        api_ent.bind("<KeyRelease>",
                     lambda _e: state.__setitem__("api_key", api_ent.get().strip()))

        act_row = tk.Frame(frm, bg=F.WIZ_PANEL)
        act_row.pack(fill="x", pady=(4, 0))

        def _open_studio():
            try:
                import webbrowser
                webbrowser.open("https://aistudio.google.com/apikey")
            except Exception:
                pass

        tk.Button(
            act_row, text="Get Free Key at Google AI Studio  ↗",
            command=_open_studio, font=(F.PRIMARY, 9, "bold"),
            relief="flat", borderwidth=0, bg=F.WIZ_PANEL2, fg=F.WIZ_ACCENT,
            activebackground=F.WIZ_BORDER, activeforeground=F.WIZ_TEXT,
            highlightthickness=1, highlightbackground=F.WIZ_BORDER,
            cursor="hand2", padx=12, pady=5).pack(side="left")

        tk.Label(
            frm,
            text="🔒  Security: Your API key is encrypted locally with Windows DPAPI and never leaves your PC.",
            bg=F.WIZ_PANEL, fg=F.WIZ_OK, font=(F.PRIMARY, 9)
        ).pack(anchor="w", pady=(14, 0))
        api_ent.focus_set()

    # ── STEP 4: confirm ──────────────────────────────────────────────────────
    def step_confirm():
        clear_body()
        cid = state["cid"] or CHARACTER_IDS[0]
        disp = display_name(cid, state["lang"])
        set_step_title("5 · Review & Start",
                       "Check your details below and click “Save & Start Sonu AI”.")
        box = tk.Frame(body, bg=F.WIZ_PANEL2, highlightbackground=F.WIZ_BORDER,
                       highlightthickness=1)
        box.pack(fill="x", padx=26, pady=10)

        dob_age = state.get("dob") or "—"
        if state.get("age"):
            dob_age = f"{dob_age}   ({state['age']} years)"
        key_state = "✓  Provided (will be DPAPI-encrypted)" if state.get("api_key") \
            else "Set later in Settings → API Key"

        lines = [
            ("Language",       f"{LANG_NAMES[state['lang']]}  ({state['lang']})"),
            ("Companion",      f"{disp}   ·   Voice: {chars.get(cid, {}).get('voice', 'Zephyr')}"),
            ("Your Name",      state["name"] or "—"),
            ("Date of Birth",  dob_age),
            ("Time Zone",      state.get("timezone") or DEFAULT_TIMEZONE),
            ("Gemini API Key", key_state),
            ("Voice Guidance", "✓ On — Sonu speaks during setup & calibration"
             if state.get("voice_guidance") else "Off"),
        ]
        for idx_r, (k, v) in enumerate(lines):
            r = tk.Frame(box, bg=F.WIZ_PANEL2)
            r.pack(fill="x", padx=18, pady=(9 if idx_r == 0 else 5, 5))
            tk.Label(r, text=k, bg=F.WIZ_PANEL2, fg=F.WIZ_DIM,
                     font=(F.PRIMARY, 10), width=16, anchor="w").pack(side="left")
            tk.Label(r, text=v, bg=F.WIZ_PANEL2, fg=F.WIZ_TEXT,
                     font=(F.PRIMARY, 10, "bold"), anchor="w").pack(side="left")
        tk.Label(
            box,
            text="✓  Separate private memory vaults will be initialized for all 4 companions.",
            bg=F.WIZ_PANEL2, fg=F.WIZ_OK, font=(F.PRIMARY, 9, "bold")
        ).pack(anchor="w", padx=18, pady=(6, 12))

        # 🔍 One-time PC calibration consent (v2.9.8): runs right after
        # setup with animation + voice narration; never again after.
        if state.get("calibration_done"):
            tk.Label(
                body,
                text="✓  PC calibration already completed — it runs only once, on first setup.",
                bg=F.WIZ_PANEL, fg=F.WIZ_OK, font=(F.PRIMARY, 10, "bold"),
            ).pack(anchor="w", padx=26, pady=(4, 0))
        else:
            _pc_var = tk.BooleanVar(value=bool(state.get("pc_opt_in", True)))

            def _pc_toggled():
                state["pc_opt_in"] = bool(_pc_var.get())

            tk.Checkbutton(
                body, variable=_pc_var, command=_pc_toggled,
                text="\U0001f50d After setup: scan my PC once (apps & folders \u2014 local only, with voice narration)",
                bg=F.WIZ_PANEL, fg=F.WIZ_TEXT, activebackground=F.WIZ_PANEL,
                activeforeground=F.WIZ_TEXT, selectcolor=F.WIZ_PANEL2,
                font=(F.PRIMARY, 10, "bold"), cursor="hand2", anchor="w",
            ).pack(fill="x", padx=26, pady=(10, 0))
            state["_pc_var"] = _pc_var
            tk.Label(
                body,
                text="Sonu learns your installed apps and the files on your Desktop once so it can find and open everything instantly later. Only names/paths are indexed, on this PC only.",
                bg=F.WIZ_PANEL, fg=F.WIZ_DIM, font=(F.PRIMARY, 9),
                justify="left", wraplength=720, anchor="w",
            ).pack(fill="x", padx=26, pady=(2, 0))

    # ── navigation ───────────────────────────────────────────────────────────
    STEPS = [step_language, step_character, step_identity, step_apikey, step_confirm]

    def refresh_chrome():
        cur = state["step"]
        step_pill.configure(text=f"STEP {cur + 1} OF {len(STEPS)}")
        for i, (bar, lbl) in enumerate(dot_bars):
            if i < cur:
                bar.configure(bg=F.WIZ_OK)
                lbl.configure(fg=F.WIZ_OK)
            elif i == cur:
                bar.configure(bg=F.WIZ_ACCENT)
                lbl.configure(fg=F.WIZ_ACCENT)
            else:
                bar.configure(bg=F.WIZ_BORDER)
                lbl.configure(fg=F.WIZ_DIM)
        back_btn.configure(state="normal" if cur > 0 else "disabled")
        if cur == len(STEPS) - 1:
            next_btn.configure(text="✓  Save & Start Sonu AI", bg=F.WIZ_OK,
                               activebackground="#9ae6be")
        elif cur == 2:
            next_btn.configure(text="Save & Next  →", bg=F.WIZ_ACCENT,
                               activebackground="#f5b8d2")
        else:
            next_btn.configure(text="Next  →", bg=F.WIZ_ACCENT,
                               activebackground="#f5b8d2")

    def _harvest_apikey():
        if "_api_entry" in state:
            try:
                if state["_api_entry"].winfo_exists():
                    state["api_key"] = state["_api_entry"].get().strip()
            except Exception:
                pass

    def goto(idx):
        if idx < 0:
            return
        cur = state["step"]
        # Validate Identity right on Step 3 before moving forward
        if cur == 2:
            if not _harvest_identity(validate=(idx > cur)):
                return
        else:
            _harvest_identity(validate=False)
        _harvest_apikey()

        if idx >= len(STEPS):
            try:
                finalize_setup(
                    state["lang"],
                    state["cid"] or CHARACTER_IDS[0],
                    state["name"],
                    state["age"],
                    state.get("api_key", ""),
                    dob=state.get("dob", ""),
                    timezone=state.get("timezone") or DEFAULT_TIMEZONE,
                    setup_voice_guidance=bool(state.get("voice_guidance")),
                    pc_calibration_opt_in=(
                        None if state.get("calibration_done")
                        else bool(state.get("pc_opt_in", True))),
                )
            except Exception as e:
                print(f"[Wizard] finalize error: {e}")
            state["done"] = True
            root.destroy()
            return

        state["step"] = idx
        STEPS[idx]()
        refresh_chrome()
        # Spoken step guidance (offline; toggle lives on the Language step).
        if state.get("voice_guidance"):
            speak_wizard_line(
                wizard_voice_line(state["lang"], idx),
                state["lang"], state.get("cid") or "",
                mood="happy" if idx == 0 else "calm")

    def on_close():
        if not state["done"]:
            _harvest_identity(validate=False)
            _harvest_apikey()
            try:
                finalize_setup(
                    state["lang"],
                    state["cid"] or CHARACTER_IDS[0],
                    state.get("name", ""),
                    state.get("age", ""),
                    state.get("api_key", ""),
                    dob=state.get("dob", ""),
                    timezone=state.get("timezone") or DEFAULT_TIMEZONE,
                    setup_voice_guidance=bool(state.get("voice_guidance")),
                    pc_calibration_opt_in=(
                        None if state.get("calibration_done")
                        else bool(state.get("pc_opt_in", True))),
                )
            except Exception as e:
                print(f"[Wizard] finalize(close) error: {e}")
            state["done"] = True
        root.destroy()

    root.bind("<Return>", lambda _e: goto(state["step"] + 1))
    root.protocol("WM_DELETE_WINDOW", on_close)
    goto(0)
    if is_modal:
        parent_root.wait_window(root)
    else:
        root.mainloop()
    return get_profile()


# ── entry point used by main.py ──────────────────────────────────────────────
def ensure_setup() -> dict:
    """Run the wizard if first-run setup is not complete; return the profile."""
    from user_profile import is_setup_complete
    if is_setup_complete():
        return get_profile()
    try:
        return run_wizard()
    except Exception as e:
        print(f"[Wizard] ⚠️ GUI unavailable ({e}) — using defaults.")
        return finalize_setup(DEFAULT_LANG, CHARACTER_IDS[0], "", "")
