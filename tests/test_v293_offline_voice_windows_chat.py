"""Regression tests for the v2.9.3 user-report round:

- Offline voice must sound like a natural sweet female voice, not a
  robot: no waveform pitch mangling for normal speech (FFT resample +
  dead-zone + gentle profiles), natural piper voices for bn/hi/en,
  tiny-swara fallback fed REAL lexical stress (all-zero stress was the
  flat/robotic cause).
- Offline hearing: the tinyasr DLL is actually built (cdylib patch),
  and a standalone offline mic supervisor owns the mic while Live is
  down (previously _listen_audio only existed inside a Live session,
  so no-internet meant no microphone at all).
- YouTube: embeddability verified via oEmbed before picking a video;
  blocked videos fall back to a VERIFIED embeddable alternative.
- Native windows: every Sonu window gets its own taskbar icon +
  ungrouped button (brand icons for apps/YouTube).
- Chat: NO visible scrollbar, smaller default text, rounded bubbles.
"""

import inspect
import json
import pathlib
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]


# ── offline voice naturalness ───────────────────────────────────────────

def test_pitch_dead_zone_leaves_voice_untouched():
    import numpy as np

    from core.voice.emotion_profiles import pitch_shift_samples

    x = np.zeros(1000, dtype=np.float32)
    # Small nudges return the pristine waveform (identity), no buzz.
    assert pitch_shift_samples(x, 1.0) is x
    assert pitch_shift_samples(x, -1.5) is x
    assert pitch_shift_samples(x, 0.0) is x


def test_pitch_shift_fft_resample_length():
    import numpy as np

    from core.voice.emotion_profiles import pitch_shift_samples

    x = (0.5 * np.sin(2 * np.pi * 220 * np.arange(22050) / 22050)).astype(np.float32)
    up = pitch_shift_samples(x, 12.0)
    assert len(up) == int(round(22050 / 1.12))
    down = pitch_shift_samples(x, -10.0)
    assert len(down) == int(round(22050 / 0.90))


def test_profiles_are_gentle_and_calm_is_natural():
    from core.voice import emotion_profiles as ep

    assert ep.PROFILES["calm"]["pitch_pct"] == 0.0
    for name, prof in ep.PROFILES.items():
        assert abs(prof["pitch_pct"]) <= 6.0, name
    for cid, pct in ep.CHARACTER_PITCH_PCT.items():
        assert abs(pct) <= 6.0, cid


def test_bn_routes_to_natural_piper_voice_first():
    from core.voice.offline_tts import OfflineTTS

    tts = OfflineTTS()
    assert "rasa_female" in " ".join(tts._piper["bn"].patterns)
    assert "amy" in " ".join(tts._piper["en"].patterns)


def test_tiny_swara_tokenize_carries_real_stress():
    pytest = __import__("pytest")
    pytest.importorskip("piper_tts")
    from piper_tts.phonemize_espeak import EspeakPhonemizer

    from core.voice.offline_tts import _TinySwaraEngine

    eng = _TinySwaraEngine()
    eng._vocab = json.loads((ROOT / "core/voice/tiny_swara_vocab.json").read_text(encoding="utf-8"))
    eng._vocab_keys = sorted(
        (k for k in eng._vocab if k and not k.startswith("<")), key=len, reverse=True)
    eng._phonemizer = EspeakPhonemizer()
    ids, stress = eng._tokenize("আমি তোমাকে ভালোবাসি")
    assert len(ids) == len(stress)
    assert stress[0] == 0 and stress[-1] == 0  # bos/eos unstressed
    assert any(s == 1 for s in stress)          # primary stress present
    assert all(s in (0, 1, 2) for s in stress)


def test_tiny_swara_lexicon_loaded_for_code_mixed_text():
    from core.voice.offline_tts import _TinySwaraEngine

    assert (ROOT / "core/voice/tiny_swara_lexicon.json").is_file()
    eng = _TinySwaraEngine()
    eng._load()  # harmless when assets absent; lexicon attr must exist
    assert isinstance(eng._lexicon, dict)


# ── offline hearing ─────────────────────────────────────────────────────

def test_offline_mic_supervisor_wired_in_main():
    src = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "async def _offline_mic_loop" in src
    assert "create_task(self._offline_mic_loop())" in src
    assert "_offline_mic_put" in src
    assert "[OfflineMic]" in src


def test_ears_wired_status_true():
    from core.voice.voice_manager import OfflineVoiceManager

    mgr = OfflineVoiceManager.__new__(OfflineVoiceManager)
    with mock.patch.object(OfflineVoiceManager, "available_speak_languages",
                           return_value={"bn": True}), \
            mock.patch.object(OfflineVoiceManager, "ear_available", return_value=False):
        st = mgr.status()
    assert st["ears_wired"] is True


def test_ci_builds_real_tinyasr_dll_and_verifies_assets():
    wf = (ROOT / ".github/workflows/windows-installer.yml").read_text(encoding="utf-8")
    # The upstream crate never emitted a DLL without cdylib — the patch
    # (and a hard asset verification) must be in the workflow.
    assert '"staticlib", "cdylib"' in wf
    assert "tinyasr.dll was not produced" in wf
    assert "Verify offline voice assets" in wf
    # tinyasr build step must NOT be best-effort anymore.
    seg = wf[wf.index("Build tinyasr DLL"):]
    seg = seg[:seg.index("- name:", 10)]
    assert "continue-on-error" not in seg
    # Natural voices for all three languages are staged.
    assert "hi_IN-priyamvada" in wf
    assert "en_US-amy" in wf
    assert "bn_IN-rasa_female" in wf
    # v2.9.9: bn piper ships FP32 (int8 sounded harsh/robotic on device).
    assert "quantize_dynamic" not in wf
    assert "bn_IN-rasa_female-medium.onnx" in wf


# ── YouTube embeddability ───────────────────────────────────────────────

def test_is_embeddable_oembed_verdicts_and_cache():
    import actions.youtube_video as yt

    yt._EMBED_CACHE.clear()
    fake = mock.Mock()
    saved = yt.requests
    try:
        yt.requests = mock.Mock(get=mock.Mock(return_value=mock.Mock(status_code=200)))
        assert yt._is_embeddable("vidAAAAAAAA") is True
        assert yt._is_embeddable("vidAAAAAAAA") is True  # cached
        assert yt.requests.get.call_count == 1

        yt._EMBED_CACHE.clear()
        yt.requests = mock.Mock(get=mock.Mock(return_value=mock.Mock(status_code=401)))
        assert yt._is_embeddable("vidBBBBBBBB") is False

        yt._EMBED_CACHE.clear()
        yt.requests = mock.Mock(get=mock.Mock(side_effect=RuntimeError("boom")))
        assert yt._is_embeddable("vidCCCCCCCC") is None  # unknown, never raises
    finally:
        yt.requests = saved
        yt._EMBED_CACHE.clear()


def test_alternative_must_be_verified_embeddable():
    import actions.youtube_video as yt

    saved_title = yt._PLAYER_STATE.get("title", "")
    saved_search, saved_embed = yt._search_candidates, yt._is_embeddable
    try:
        yt._PLAYER_STATE["title"] = "Tum Hi Ho Lyrics | T-Series"
        yt._search_candidates = lambda q, limit=6: [
            ("blockedVid1", "Tum Hi Ho"), ("alsoBlocked", "Tum Hi Ho"), ("goodVid0001", "Tum Hi Ho"),
        ]
        yt._is_embeddable = lambda v: {"blockedVid1": False, "alsoBlocked": False,
                                     "goodVid0001": True}.get(v)
        assert yt._find_embeddable_alternative("blockedVid1") == "goodVid0001"
    finally:
        yt._PLAYER_STATE["title"] = saved_title
        yt._search_candidates, yt._is_embeddable = saved_search, saved_embed


# ── native window identity ──────────────────────────────────────────────

def test_youtube_theme_and_icon_generation():
    from core.ui.app_icons import APP_ICON_THEMES, ensure_app_ico

    assert "youtube" in APP_ICON_THEMES
    p = ensure_app_ico("youtube")
    assert p is not None and p.exists() and p.stat().st_size > 4000
    assert p.read_bytes()[:4] == b"\x00\x00\x01\x00"


def test_apply_icon_to_hwnd_safe_off_windows():
    import sys

    from core.ui.app_icons import apply_icon_to_hwnd

    if sys.platform == "win32":
        return
    assert apply_icon_to_hwnd(0, "youtube") is False
    assert apply_icon_to_hwnd(12345, "whatsapp") is False


def test_native_windows_carry_icon_identity():
    src = (ROOT / "core/media/native_window.py").read_text(encoding="utf-8")
    assert "apply_icon_to_hwnd" in src
    assert 'icon_app="youtube"' in src
    sig = inspect.signature(__import__("core.media.native_window", fromlist=["NativeWindowManager"]).NativeWindowManager.open_window)
    assert "icon_app" in sig.parameters


# ── chat: no scrollbar, smaller text, rounded bubbles ───────────────────

def test_chat_has_no_visible_scrollbar():
    src = (ROOT / "ui.py").read_text(encoding="utf-8")
    assert "_chat_scroll.pack(" not in src
    # wheel + autoscroll navigation remain
    assert "_chat_on_wheel" in src
    assert "_chat_scroll_bottom" in src


def test_chat_default_font_is_smaller():
    from core.ui.chat_style import CHAT_STYLE_DEFAULTS

    assert CHAT_STYLE_DEFAULTS["font_size"] == 9
    src = (ROOT / "ui.py").read_text(encoding="utf-8")
    assert "_small_text_v293" in src  # saved-10 profiles migrate to 9


def test_chat_bubbles_are_rounded_canvas():
    src = (ROOT / "ui.py").read_text(encoding="utf-8")
    assert "create_polygon" in src
    assert "_rounded_rect_points" in src
    assert "bubble_item" in src


def test_calibration_window_centered_over_main():
    src = (ROOT / "ui.py").read_text(encoding="utf-8")
    assert 'win.geometry(f"560x440+{_x}+{_y}")' in src
