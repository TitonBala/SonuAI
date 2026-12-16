"""
fonts.py — central design tokens for SonuAI UI + wizard (typography & spacing).
Every new widget should take its font/size from here so the whole app stays
consistent across DPI scales and the 3 supported languages (hi / en / bn).
"""

# ── Font stacks ──────────────────────────────────────────────────────────────
PRIMARY = "Segoe UI"          # Latin
INDIC   = "Nirmala UI"        # Devanagari + Bengali glyph coverage (Windows)
MONO    = "Consolas"          # logs / status / code

# Indic-aware family pick (Tk falls back per-glyph, but explicit is better)
def family_for(lang: str = "en") -> str:
    return INDIC if str(lang).lower() in ("hi", "bn") else PRIMARY


# ── Size tokens (px before tk scaling) ───────────────────────────────────────
H1      = (PRIMARY, 18, "bold")     # wizard step titles
H2      = (PRIMARY, 14, "bold")     # card titles
BODY    = (PRIMARY, 11)             # normal text
SMALL   = (PRIMARY, 9)              # captions / labels
BTN     = (PRIMARY, 11, "bold")     # buttons
BTN_BIG = (PRIMARY, 13, "bold")     # wizard primary buttons
MONO_S  = (MONO, 9, "bold")         # status bar
MONO_XS = (MONO, 8)                 # deck labels / logs

# ── Spacing / shape ──────────────────────────────────────────────────────────
SPACE_XS, SPACE_SM, SPACE_MD, SPACE_LG, SPACE_XL = 4, 8, 12, 16, 24
RADIUS = 10
BTN_MIN_H = 40                      # min button height (px)

# ── Wizard palette (Rose — matches the main app's single-color build) ────────
# Values mirror ui.THEMES["rose"] so first-run and the app look identical.
WIZ_BG      = "#0d0a10"   # rose bg
WIZ_PANEL   = "#171019"   # rose panel
WIZ_PANEL2  = "#1e1520"   # rose input
WIZ_BORDER  = "#463247"   # rose inp_border
WIZ_TEXT    = "#f2e6ee"   # rose text
WIZ_DIM     = "#b08aa0"   # rose dim (readable)
WIZ_ACCENT  = "#e9a0c0"   # rose pri — primary action
WIZ_ACCENT2 = "#db7aa8"   # rose acc — secondary (was cyan)
WIZ_OK      = "#7fd6a8"   # rose green — confirm
WIZ_WARN    = "#ba477f"   # rose acc2 — default highlight
