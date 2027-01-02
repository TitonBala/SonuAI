"""v2.9.6 regression pinning for the third device report (on v2.9.5).

User-reported on device (v2.9.5), with standing corrections:
1. Left sidebar too narrow — project names/statuses clipped at the
   right edge. Standing instruction: sidebar minimum width 230px.
2. Conversation bubbles still left large empty areas beside messages.
   Standing instruction: at most 5-10px empty beside message boxes.
3. An extra "Vision: Screen" button/pill sits beside the on/off
   controls. Standing instruction: NO extra Vision button — vision is
   always ON, permission by voice / existing Privacy settings.
4. Project "Love Heart with Doves" reported NOT verified:
   "(Project introduction changed after Charter preparation.)" and
   builds stall midway. Root cause: the runtime legitimately appends
   build tasks/notes to project intro AFTER Charter preparation, and
   the verifier demanded exact equality — append-only growth now
   verifies (the original brief is still preserved verbatim).
5. Connected apps / YouTube player must run ONLY inside Sonu's own
   software windows (own process/icon/taskbar identity) — never in
   Chrome/Edge or any system browser (mixes with the user's browser).
   AND the v2.9.5 YouTube window "does not open at all": root cause
   was the always-hidden create + pre-start win.show() (lost before
   the native form exists) leaving the player permanently hidden.
   Fixed: requested visibility at creation + _started() show pass.
   No Chrome-app backend may exist.
6. While Sonu speaks, her conversation text must appear immediately
   in a typing-script style (progressive reveal), not pop in whole.

Hermetic: source patterns + pure functions; no network/GUI devices.
"""

import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _src(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def _slice(text, start_marker, end_marker):
    i = text.index(start_marker)
    j = text.index(end_marker, i)
    return text[i:j]


# ── 1. Sidebar: minimum 230px + unclipped project titles ───────────────

def test_sidebar_minimum_230px():
    ui = _src("ui.py")
    assert "self.SBW = 230" in ui
    assert "self.SBW = 208" not in ui


def test_sidebar_project_titles_not_hard_clipped_at_15():
    ui = _src("ui.py")
    body = _slice(ui, "def refresh_sidebar_projects", "tag_txt =")
    assert "len(title) > 26" in body
    assert "len(title) > 15" not in body


# ── 2. Bubbles: <= ~10px empty at the sides ────────────────────────────

def test_bubble_side_reservation_is_8px_not_70px():
    ui = _src("ui.py")
    assert 'padx=(8, 8), pady=(7, 1)' in ui
    assert "padx=(70, 8)" not in ui
    assert "padx=(8, 70)" not in ui


def test_bubble_max_fraction_fills_pane():
    ui = _src("ui.py")
    # Two measuring sites (geometry + resize) both fill to 96% of a pane
    # that already nets 20px => ~10px empty at the far edge.
    assert ui.count("pane_w * 0.96") == 2
    assert "pane_w * 0.80" not in ui


# ── 3. Vision: no button, always on ────────────────────────────────────

def test_no_vision_button_anywhere_in_topbar():
    ui = _src("ui.py")
    assert "_vision_chip = tk.Button" not in ui
    assert "_cycle_vision_chip" not in ui
    assert "Vision: Off" not in ui


def test_vision_defaults_always_on_screen():
    import user_profile

    assert user_profile._default_profile()["vision_live_source"] == "screen"
    # Missing/unknown pin -> screen (always on); only explicit off sticks.
    assert user_profile._normalize_vision_preferences({})["vision_live_source"] == "screen"
    assert user_profile._normalize_vision_preferences(
        {"vision_live_source": "bogus"})["vision_live_source"] == "screen"
    assert user_profile._normalize_vision_preferences(
        {"vision_live_source": "off"})["vision_live_source"] == "off"
    assert user_profile._normalize_vision_preferences(
        {"vision_live_source": "camera"})["vision_live_source"] == "camera"


# ── 4. Project intro: append-only growth still verifies ────────────────

def test_introduction_preserved_append_only():
    from core.studio.project_charter import _introduction_preserved

    orig = "Build a romantic dove artwork page."
    assert _introduction_preserved(orig, orig)
    # Runtime appends (Build Task / UPDATE brief / reference website):
    assert _introduction_preserved(orig, orig + "\n\nBuild Task: add music")
    assert _introduction_preserved(orig, "  " + orig + "  ")
    # Genuine rewrites / replacements still fail:
    assert not _introduction_preserved(orig, "Something else entirely.")
    assert not _introduction_preserved(orig, "")
    # No original brief recorded -> nothing to protect:
    assert _introduction_preserved("", "anything")


def test_verifiers_no_longer_demand_exact_intro_equality():
    projects = _src("projects.py")
    body = _slice(projects, "def _validate_project_charter_artifacts",
                  "Generated Charter PDF path is invalid")
    assert "_cur_intro.startswith(_orig_intro)" in body
    assert "Project introduction changed after Charter preparation." in body
    charter = _src("core/studio/project_charter.py")
    assert charter.count("_introduction_preserved(charter.get(") == 2


# ── 5. Own-software windows only; no Chrome backend; visible player ────

def test_no_chrome_app_backend_anywhere():
    assert not (ROOT / "core/media/chrome_app_window.py").exists()
    for rel in ("core/media/native_window.py", "actions/youtube_video.py",
                "actions/sonu_video_player.py", "connected_apps.py"):
        src = _src(rel)
        assert "chrome_app_window" not in src, rel
        assert "--app=" not in src, rel


def test_windows_created_with_requested_visibility_not_forced_hidden():
    nw = _src("core/media/native_window.py")
    body = _slice(nw, "def _create_window_on_gui", "def _create_window(")
    assert 'hidden=bool(req.get("hidden"))' in body
    # The lost pre-start show() must not be the visibility mechanism:
    # no executable win.show() call inside the create routine itself
    # (comment mentions and the _started()/focus() calls don't count).
    tail = body.split("entry.win = win", 1)[1]
    code_lines = [ln.strip() for ln in tail.splitlines()
                  if ln.strip() and not ln.strip().startswith("#")]
    assert not any("win.show()" in ln for ln in code_lines)


def test_started_callback_shows_visible_intent_windows():
    nw = _src("core/media/native_window.py")
    body = _slice(nw, "def _started():", "# pywebview's WinForms backend")
    assert "_e.win.show()" in body
    assert "_MASTER_WINDOW" in body


def test_player_and_apps_use_sonus_own_native_window():
    yt = _src("actions/youtube_video.py")
    assert "get_native_window().show(" in yt
    assert 'title="Sonu AI • YouTube"' in yt
    conn = _src("connected_apps.py")
    assert "mgr.open_window(" in conn


# ── 6. Typing-script reveal while speaking ─────────────────────────────

def test_typing_reveal_wired_into_ai_turns():
    ui = _src("ui.py")
    assert "def _chat_start_type_reveal(self, rec, full_text):" in ui
    assert "def _chat_complete_type_reveal(self):" in ui
    assert "self._chat_start_type_reveal(_rec, body)" in ui
    # Flushing before a Live stream completes the reveal instantly:
    body = _slice(ui, "def _flush_typing_now", "def _write_log_stream")
    assert "_chat_complete_type_reveal()" in body


def test_typing_reveal_pacing_and_completion():
    ui = _src("ui.py")
    body = _slice(ui, "def _chat_start_type_reveal", "def _chat_type_reveal_tick")
    # ~16 chars/s ≈ speech pace, bounded so long replies finish.
    assert "len(full) / 16.0" in body
    tick = _slice(ui, "def _chat_type_reveal_tick", "# ── Live typing")
    assert "_chat_insert_rich(" in tick
    assert "_chat_resize_bubble(rec, force=True)" in tick


# ── Version pins ───────────────────────────────────────────────────────

def test_version_is_297():
    from core.version import VERSION_CODE, __version__

    assert __version__ == "3.0.0"
    assert VERSION_CODE == 30000
    iss = _src("SonuAI.iss")
    assert '#define MyAppVersion "3.0.0"' in iss
