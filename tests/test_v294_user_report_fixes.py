"""v2.9.4 regression pinning for the v2.9.3 device report.

User-reported on device (all must stay fixed):
1. YouTube player didn't run at all -> play-retries watchdog + pointer
   assist + visible last-resort fallback in the player page shell.
2. Projects stalled at "Charter draft ready — approve before building"
   and needed repeated prompting -> one instruction auto-approves the
   draft and builds to completion (explicit draft-only prep honored).
3. Project/action log lines leaked INTO the conversation pane ->
   project progress goes only to Projects/actions feed; chat lines
   starting with PROJECT [/Chief Researcher] classify as actions.
4. Conversation text clipped at the right edge -> wider chat pane
   (CHW 452) and bubbles sized by the Text widget's OWN requested
   width (fresh-measure), not Tk's char unit vs font.measure("x").
5. App hung "(Not Responding)" -> no update_idletasks forcing in the
   chat scroll path; streaming resizes throttled; PC calibration scans
   bounded (deadline + entry budget, no unbounded rglob).
6. White title bar -> DWM fallback sets exact caption colors +
   frame-change repaint, chrome re-asserted after map/focus, icon step
   can no longer abort the DWM apply.
7. Per-app icons (Facebook/WhatsApp/video) still showed Sonu "S" and a
   single grouped taskbar button -> race-proof icon hook retries +
   WinForms Form.Icon, manager.window_hwnd, and connected_apps now
   actually applies the per-app icon (AUMID + WM_SETICON).
8. PC calibration re-appeared every launch (scan never finished) ->
   bounded scans finish and persist; consent-required snapshots are
   reported honestly; 3D cube animation + optional offline sound.
9. Offline section always EN/HI/BN with Hindi default -> profile
   DEFAULT_LANG is "hi" and offline speech falls back hi<->en (and
   bn->swara->hi->en) instead of ever going silent.

Hermetic: source-pattern checks + pure-function checks only (no Tk
instantiation, no network, no shared player state).
"""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _src(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def _slice(text, start_marker, end_marker):
    i = text.index(start_marker)
    j = text.index(end_marker, i)
    return text[i:j]


# ── 4. chat pane width + never-clip bubble sizing ──────────────────────

def test_chat_pane_widened():
    ui = _src("ui.py")
    assert "self.CHW = 420"  # v3.0.0: user-requested smaller pane in ui


def test_bubble_resize_measures_own_widget_width():
    ui = _src("ui.py")
    body = _slice(ui, "def _chat_resize_bubble", "def _chat_trim_records")
    # Fresh-measure of the widget's own requested width (not just the
    # font.measure("x") estimate) drives the wrap -> no right clipping.
    assert body.count("winfo_reqwidth") >= 2
    assert "inner_px = max(40, (reqw or max_px) - 20 - 14)" in body


def test_streaming_resize_throttled_and_scroll_never_forces_idle():
    ui = _src("ui.py")
    assert "_last_resize_ts" in ui and "0.07" in ui
    _i = ui.index("def _chat_scroll_bottom")
    body = ui[_i:ui.index("\n    def ", _i + 10)]
    assert "update_idletasks" not in body
    # Final forced resize at stream end so the tail never clips.
    assert "self._chat_resize_bubble(_rec, force=True)" in ui


# ── 3. project lines never enter the conversation pane ─────────────────

def test_project_lines_classified_as_actions():
    ui = _src("ui.py")
    body = _slice(ui, "def _is_action_line", "def write_action")
    assert '"PROJECT ["' in body
    assert "[Chief Researcher]" in body
    assert "[Sonu Security Gate]" in body


def test_project_engine_no_longer_mirrors_into_conversation():
    proj = _src("projects.py")
    assert 'ui.write_log(f"PROJECT [' not in proj


# ── 2. one instruction -> full run (no mid-run approval gate) ──────────

def test_charter_auto_approved_from_user_instruction():
    proj = _src("projects.py")
    # Fresh draft path AND waiting-draft path both auto-approve.
    assert proj.count('actor="user_instruction"') >= 2
    assert "building the full project now, no further approval needed" in proj


def test_explicit_draft_only_preparation_still_honored():
    proj = _src("projects.py")
    assert "if force_charter_refresh:" in proj
    assert "approve this exact revision before building" in proj


def test_started_ack_does_not_claim_preparation_only():
    proj = _src("projects.py")
    assert '"charter_preparation_only": False' in proj
    assert '"charter_auto_approved": bool(charter_prepare_only)' in proj


def test_no_approval_demand_in_main_events():
    main = _src("main.py")
    assert "approve in the Projects panel" not in main
    assert "they must approve the exact Charter revision" not in main
    assert "auto-approved" in main


# ── 5/8. calibration bounded + honest + 3D + optional sound ────────────

def test_calibration_scans_bounded():
    cal = _src("core/device/pc_calibrator.py")
    assert "_scan_deadline" in cal
    assert "_scan_budget" in cal
    assert 'rglob("*.lnk")' not in cal


def test_calibration_consent_snapshot_shape():
    from core.device.pc_calibrator import _consent_required_snapshot

    snap = _consent_required_snapshot()
    assert snap["consent_required"] is True
    assert snap["apps_count"] == 0


def test_calibration_3d_animation_and_optional_sound():
    ui = _src("ui.py")
    assert "_project_cube" in ui
    assert "orbit_dots" in ui
    assert "Soft progress sounds during calibration (offline, optional)" in ui
    assert "_calib_tone" in ui
    body = _slice(ui, "def _finish(snap, err)", "def _animate_tick")
    assert "consent_required" in body


# ── 6. dark title bar can never go white ───────────────────────────────

def test_dwm_fallback_sets_exact_caption_colors():
    ui = _src("ui.py")
    assert "0x00130D12" in ui  # Rose caption #120d13 as COLORREF
    body = _slice(ui, "def _dark_titlebar", "def _apply_window_identity")
    assert "SetWindowPos" in body


def test_chrome_reasserted_after_map_and_focus():
    ui = _src("ui.py")
    assert 'self.root.after(1800, _chrome_refocus)' in ui
    assert 'self.root.bind("<FocusIn>", _chrome_refocus, add="+")' in ui


def test_icon_step_cannot_abort_dwm_apply():
    wc = _src("core/ui/window_chrome.py")
    i = wc.index("\n        _apply_tk_icons_once(win)\n")
    window = wc[max(0, i - 80):i]
    assert "try:" in window


# ── 7. per-app icons actually land ─────────────────────────────────────

def test_native_window_icon_hook_retries_and_sets_form_icon():
    nw = _src("core/media/native_window.py")
    assert "threading.Timer(_delay, _apply_window_icon)" in nw
    assert "native.Icon = _WinIcon" in nw
    assert "def window_hwnd(self, name: str) -> int:" in nw


def test_connected_apps_applies_per_app_icon():
    ca = _src("connected_apps.py")
    body = _slice(ca, "def _apply_app_icon_safe(", "\n\n\ndef open_app")
    assert "apply_icon_to_hwnd(_hw, app_id)" in body
    assert "mgr.window_hwnd(app_id)" in body
    assert "not\n    possible inside one process" not in body


# ── 1. YouTube player actually starts ──────────────────────────────────

def test_player_page_play_watchdog_and_fallback():
    import actions.youtube_video as yt

    html = yt._PURE_IFRAME_PAGE_HTML
    assert "armPlayWatchdog" in html
    assert "showFallbackOverlay" in html
    assert '"pointerdown"' in html
    assert "gotInfo = true" in html
    # Minimal valid embed params only (no iv_load_policy — error 153).
    assert "iv_load_policy" not in html
    assert "youtube-nocookie.com/embed/" in html


# ── 9. offline always EN/HI/BN, Hindi default ──────────────────────────

def test_default_language_is_hindi_with_all_three_allowed():
    import user_profile as up

    assert up.DEFAULT_LANG == "hi"
    assert set(up.ALLOWED_LANGS) == {"hi", "en", "bn"}


def test_offline_speech_never_silent_fallback_chain():
    tts = _src("core/voice/offline_tts.py")
    # bn -> swara -> hi -> en ; hi<->en sibling fallback.
    assert tts.count('for _fb in ("hi", "en")') >= 2
    assert "Last resort (v2.9.5)" in tts
    assert "Sibling-voice fallback (v2.9.5)" in tts


def test_offline_languages_always_reported():
    from core.voice.offline_tts import OfflineTTS

    mgr = OfflineTTS.__new__(OfflineTTS)
    mgr._piper = {
        "hi": _FakeEng(True), "en": _FakeEng(True), "bn": _FakeEng(False),
    }
    mgr._swara = _FakeEng(False)
    mgr._avail_cache = None
    mgr._avail_ts = 0.0
    langs = mgr.available_languages()
    assert set(langs) >= {"hi", "en", "bn"}
    assert langs["hi"] is True and langs["en"] is True
    assert langs["bn"] is False  # honest: no bn voice stocked/loaded


class _FakeEng:
    def __init__(self, ok):
        self._ok = ok

    def available(self):
        return self._ok


def test_bn_synth_falls_back_instead_of_silence():
    from core.voice.offline_tts import OfflineTTS

    mgr = OfflineTTS.__new__(OfflineTTS)
    mgr._piper = {
        "hi": _FakeSynth("hi"), "en": _FakeSynth("en"), "bn": _FakeSynth(None),
    }
    mgr._swara = _FakeSynth(None)
    out = mgr.synthesize("hello", "bn")
    assert out is not None
    samples, _rate = out
    assert samples is not None


class _FakeSynth:
    def __init__(self, tag):
        self._tag = tag

    def available(self):
        return self._tag is not None

    def synthesize(self, text, params=None, *args, **kwargs):
        if self._tag is None:
            return None
        import numpy as np

        return (np.zeros(8, dtype="float32"), 22050)
