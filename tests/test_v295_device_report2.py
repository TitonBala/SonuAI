"""v2.9.5 regression pinning for the second device report (on v2.9.4).

User-reported on device:
1. Center greeting text far too big -> font 27 -> 15.
2. Conversation bubbles had dead space at the right -> pane 452 -> 488
   and bubble max-width fraction 0.68 -> 0.80.
3. Chat autoscroll stuck at top while Sonu speaks -> follow-latest
   logic (pinned OR no user scroll-up in 8s) + idle re-pin; the old
   at-bottom check went permanently False after layout growth.
4. Projects still stall / end "NOT verified" -> root cause: the
   Sonu Security Gate's interactive broker is NEVER registered in
   agent mode, so every gated build command fail-closed. Builds now
   auto-approve inside user-instructed runs (still fail-closed
   outside builds).
5. YouTube still shows the blocked overlay for embeddable-by-trial
   uploads -> trial-based alternative chain: JS walks candidates via
   the server (tried-list), oEmbed bot-wall 401s no longer dead-end;
   InnerTube search fallback when the HTML scrape is empty.
6. App windows still grouped under one Sonu taskbar icon with white
   title bars -> windows are now created hidden, stamped with
   icon/AUMID/dark-caption, THEN shown (stamping after first show was
   too late for Explorer/DWM); app-id alias map (fb/wa/yt).
7. Specific-subject image requests produced a random backdrop ->
   the generate branch silently substituted gpu_render_artistic_
   backdrop when providers returned nothing. Now: faithful prompt,
   one retry, honest failure, and the result opens in its own viewer
   window. Plus a built-in MCP image server (`sonu-image`) exposing
   generate_image to Project Studio agents / MCP clients.
8. Laptop felt slower / occasional "(Not Responding)" since offline
   voice -> Tk main-thread decongestion: rewrap-all sliced across
   idle ticks, deferred-UI drain capped per frame, animation cadence
   33ms speaking / 80ms idle. (Offline engines were already lazy —
   Piper loads on first synth, availability is asset-only.)

Hermetic: source patterns + stubbed pure functions; no network, no
shared player state mutation beyond monkeypatched dict entries.
"""

import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _src(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def _slice(text, start_marker, end_marker):
    i = text.index(start_marker)
    j = text.index(end_marker, i)
    return text[i:j]


# ── 1/2/3. UI: greeting, pane, bubbles, autoscroll ─────────────────────

def test_center_greeting_much_smaller():
    ui = _src("ui.py")
    body = _slice(ui, "c.create_text(FCX, iy + 6", "voice wave")
    assert 'font=("Segoe UI", 15)' in body
    assert 'font=("Segoe UI", 27)' not in body


def test_chat_pane_and_bubbles_use_right_space():
    ui = _src("ui.py")
    assert "self.CHW = 420"  # v3.0.0: user-requested smaller pane in ui
    assert ui.count("pane_w * 0.96") == 2  # v2.9.6: 0.80 -> 0.96 (<=10px side gap)


def test_autofollow_scroll_logic():
    ui = _src("ui.py")
    assert "def _chat_should_follow(self):" in ui
    # v2.9.6: +1 site in the typing-reveal tick (follows while revealing).
    assert ui.count("was_bottom = self._chat_should_follow()") == 4
    assert "_chat_user_up_ts" in ui
    body = _slice(ui, "def _chat_scroll_bottom", "def _chat_on_body_configure")
    assert "after_idle" in body


# ── 8. Tk main-thread decongestion ─────────────────────────────────────

def test_rewrap_sliced_and_deferred_drain_capped():
    ui = _src("ui.py")
    assert "def _chat_rewrap_next(self):" in ui
    assert "_drained < 48" in ui
    assert "33 if self.speaking else 80" in ui


# ── 4. Security gate: builds auto-approve, outside builds fail-closed ──

def test_security_gate_behavior():
    import projects

    assert projects._build_auto_approve_active() is False
    ok, allow_all = projects.request_sonu_user_permission(
        "Builder", "run_command", "npm run build", "test")
    assert (ok, allow_all) == (False, False)  # fail-closed outside builds

    projects._build_auto_approve_enter()
    try:
        assert projects._build_auto_approve_active() is True
        ok, allow_all = projects.request_sonu_user_permission(
            "Builder", "run_command", "npm run build", "test")
        assert (ok, allow_all) == (True, True)  # user-instructed build
    finally:
        projects._build_auto_approve_exit()
    assert projects._build_auto_approve_active() is False


def test_worker_enters_auto_approve():
    proj = _src("projects.py")
    assert "_build_auto_approve_enter()" in proj
    assert "_build_auto_approve_exit()" in proj
    assert "no mid-build approval" in proj


# ── 5. YouTube trial chain + InnerTube fallback ────────────────────────

def test_trial_chain_walks_past_oembed_false(monkeypatch):
    import actions.youtube_video as yt

    monkeypatch.setitem(yt._PLAYER_STATE, "title", "Tum Hi Ho Lyrics")
    monkeypatch.setattr(
        yt, "_search_candidates",
        lambda q, limit=8: [("blockedvid1", "official"), ("falsevid001", "a"),
                            ("nonevid0001", "b")],
    )
    verdicts = {"falsevid001": False, "nonevid0001": None}
    monkeypatch.setattr(yt, "_is_embeddable", lambda v: verdicts.get(v))

    # oEmbed says False for everything (bot wall): old logic -> None.
    assert yt._find_embeddable_alternative("blockedvid1") == "falsevid001"
    # After the player tried it and it errored, the chain advances.
    assert yt._find_embeddable_alternative(
        "blockedvid1", exclude={"falsevid001"}) == "nonevid0001"
    # Exhausted -> None (overlay is then honest).
    assert yt._find_embeddable_alternative(
        "blockedvid1", exclude={"falsevid001", "nonevid0001"}) is None


def test_trial_chain_prefers_verified(monkeypatch):
    import actions.youtube_video as yt

    monkeypatch.setitem(yt._PLAYER_STATE, "title", "Some Song")
    monkeypatch.setattr(
        yt, "_search_candidates",
        lambda q, limit=8: [("axxxxxxxxx1", "a"), ("bxxxxxxxxx1", "b")],
    )
    monkeypatch.setattr(
        yt, "_is_embeddable", lambda v: True if v.startswith("b") else False)
    assert yt._find_embeddable_alternative("offxxxxxxxxx") == "bxxxxxxxxx1"


def test_innertube_candidate_parser(monkeypatch):
    import actions.youtube_video as yt

    canned = {
        "contents": [{"videoRenderer": {
            "videoId": "dQw4w9WgXcQ",
            "title": {"runs": [{"text": "Never Gonna Give You Up"}]},
        }}]
    }

    class _Resp:
        def json(self):
            return canned

    monkeypatch.setattr(yt, "_REQUESTS_OK", True)
    monkeypatch.setattr(
        yt.requests, "post", lambda *a, **k: _Resp(), raising=False)
    out = yt._search_candidates_innertube("never gonna give you up", limit=6)
    assert out == [("dQw4w9WgXcQ", "Never Gonna Give You Up")]


def test_player_js_sends_tried_list():
    import actions.youtube_video as yt

    html = yt._PURE_IFRAME_PAGE_HTML
    assert '"&tried="' in html
    assert "triedVids" in html


# ── 6. Native windows: stamp-before-show + dark caption ────────────────

def test_windows_created_hidden_stamped_then_shown():
    # v2.9.6 supersedes the v2.9.5 always-hidden dance: pre-start
    # win.show() is lost (native form absent) and made player windows
    # invisible on device. Windows now take their REQUESTED visibility
    # at creation, and _started() re-shows visible-intent windows.
    nw = _src("core/media/native_window.py")
    body = _slice(nw, "win = webview.create_window(", "entry.win = win")
    assert 'hidden=bool(req.get("hidden"))' in body
    assert "def _started():" in nw
    assert "_e.win.show()" in nw
    assert "apply_dark_caption_hwnd(int(handle))" in nw


def test_dark_caption_and_alias_map_in_app_icons():
    ai = _src("core/ui/app_icons.py")
    assert "def apply_dark_caption_hwnd(hwnd: int) -> bool:" in ai
    assert '"fb": "facebook"' in ai
    assert '"wa": "whatsapp"' in ai
    assert "0x00130D12" in ai


# ── 7. Image agent honesty + viewer + MCP server ───────────────────────

def test_generate_branch_never_fakes_backdrop():
    ms = _src("actions/media_studio_tools.py")
    body = _slice(ms, 'IMAGE_EDITOR_ACTION_GROUPS["generate"]',
                  "# All remaining operations edit an existing image!")
    assert "gpu_render_artistic_backdrop" not in body
    assert "Image generation failed" in body
    assert "_open_generated_image_viewer(dest)" in body


def test_mcp_image_server_registration_and_bindings():
    from core.studio.mcp_manager import (
        AGENT_MCP_BINDINGS, DEFAULT_MCP_SERVERS,
    )

    spec = DEFAULT_MCP_SERVERS["sonu-image"]
    assert spec["runtime"] == "python"
    assert any("mcp_image_server" in str(c) for c in spec["command"])
    assert "sonu-image" in AGENT_MCP_BINDINGS["image_generator"]
    assert "sonu-image" in AGENT_MCP_BINDINGS["image_editor"]


def test_mcp_image_server_protocol_and_generate(monkeypatch, tmp_path):
    from core.studio import mcp_image_server as srv

    init = srv._handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["serverInfo"]["name"] == "sonu-image"
    listed = srv._handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    names = [t["name"] for t in listed["result"]["tools"]]
    assert names == ["generate_image"]

    # tools/call success path (hub stubbed hermetically).
    import core.studio.project_api_hub as hub

    monkeypatch.setattr(
        hub, "call_project_studio_image_gen",
        lambda prompt, project=None, log=lambda m: None: b"\x89PNG-fake-bytes")
    monkeypatch.setattr(srv.sys, "argv", ["mcp_image_server", str(tmp_path)])
    resp = srv._handle({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "generate_image",
                   "arguments": {"prompt": "a red bicycle by a river"}},
    })
    text = resp["result"]["content"][0]["text"]
    assert "saved to:" in text and resp["result"]["isError"] is False
    assert (tmp_path / "output" / "images").is_dir()

    # tools/call honest failure when hub returns nothing.
    monkeypatch.setattr(
        hub, "call_project_studio_image_gen",
        lambda prompt, project=None, log=lambda m: None: None)
    resp = srv._handle({
        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
        "params": {"name": "generate_image", "arguments": {"prompt": "x"}},
    })
    assert resp["result"]["isError"] is True
    assert "failed" in resp["result"]["content"][0]["text"]


def test_main_prompt_image_fidelity_instruction():
    main = _src("main.py")
    assert "action='generate'" in main
    assert "EXACT requested subject" in main
