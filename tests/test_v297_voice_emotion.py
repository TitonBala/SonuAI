"""v2.9.7 voice-emotion pinning (device report: "still not speaking with
full emotion" — sometimes soft/flat, no dynamics).

Root causes found in the v2.9.6 voice section:
1. Offline mood was a STATIC per-character default — good news and bad
   news were synthesized with identical prosody. No reply-content
   emotion detection existed anywhere in the voice path.
2. Piper output was never loudness-normalized (peaks ~0.4-0.7), so the
   offline voice sounded audibly softer than Live/tiny-swara.
3. One speed/volume for the whole reply — "!" and "?" sentences got no
   prosody lift or linger.
4. Raw reply text (markdown, URLs, emoji) went straight to the
   phonemizer.
5. Online: the "calm" delivery direction literally asked for "soft
   volume" (whisper-quiet for sister/daughter/friend), and the prompt
   never instructed per-turn loudness/pitch dynamics.

Fixes pinned here: content emotion detection (bn/hi/en) blended with
the character base, speech-text cleaning, per-sentence prosody,
loudness normalization at piper + playback, romantic-detection age
gate mirror, prompt/model delivery wording.

Hermetic: stubbed engines/sessions; no audio hardware, no network.
"""

import pathlib

import numpy as np
import pytest

from core.voice import emotion_profiles as ep

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _src(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


# ── 1. Content emotion detection ───────────────────────────────────────

def test_detect_emotion_bengali():
    assert ep.detect_text_emotion("দারুণ খবর! তুমি পাস করেছো!") == "happy"
    assert ep.detect_text_emotion("আমি খুব দুঃখিত, মন খারাপ লাগছে") == "sad"
    assert ep.detect_text_emotion("আমি তোমাকে ভালোবাসি, প্রিয়") == "romantic"
    assert ep.detect_text_emotion("তোমার ওপর খুব রাগ হচ্ছে, বিরক্তিকর") == "angry"


def test_detect_emotion_english_and_punctuation_energy():
    assert ep.detect_text_emotion("Congratulations, wonderful news!") == "happy"
    assert ep.detect_text_emotion("I love you, my dear sweetheart") == "romantic"
    assert ep.detect_text_emotion("haha that was funny") == "happy"
    # Punctuation energy alone (no lexicon words) still reads as excitement.
    assert ep.detect_text_emotion("সত্যিই!! হ্যাঁ!!") == "happy"


def test_detect_emotion_neutral_is_none():
    assert ep.detect_text_emotion("আজ আবহাওয়া ভালো, বৃষ্টি হচ্ছে") is None
    assert ep.detect_text_emotion("The meeting is at 3 pm.") is None
    assert ep.detect_text_emotion("") is None


# ── 2. Blending stays inside sane prosody bounds ───────────────────────

def test_blend_tilts_toward_detected_emotion():
    calm = ep.profile_params("calm")
    happy_p, eff = ep.blend_profile_params("calm", "happy")
    assert eff == "happy"
    assert happy_p["speed"] > calm["speed"]
    assert happy_p["pitch_pct"] > calm["pitch_pct"]
    sad_p, _ = ep.blend_profile_params("calm", "sad")
    assert sad_p["speed"] < calm["speed"]
    assert sad_p["pitch_pct"] < calm["pitch_pct"]
    assert sad_p["pause_scale"] > calm["pause_scale"]


def test_blend_same_or_none_returns_base():
    assert ep.blend_profile_params("romantic", "romantic")[0] == ep.profile_params("romantic")
    assert ep.blend_profile_params("calm", None)[0] == ep.profile_params("calm")


def test_blend_all_pairs_bounded():
    for base in ep.PROFILES:
        for det in ep.PROFILES:
            p, _ = ep.blend_profile_params(base, det)
            assert 0.78 <= p["speed"] <= 1.28
            assert -9.0 <= p["pitch_pct"] <= 10.0
            assert 0.82 <= p["volume"] <= 1.18
            assert 0.6 <= p["pause_scale"] <= 1.9


# ── 3. Speech-text cleaning ────────────────────────────────────────────

def test_clean_text_for_speech_strips_markup_and_emoji():
    out = ep.clean_text_for_speech(
        "## হ্যালো **সোনু**! দেখো https://example.com/a 😄 [লিংক](https://y.com) শেষ!!!"
    )
    assert "হ্যালো" in out and "সোনু" in out and "লিংক" in out
    assert "http" not in out and "example.com" not in out
    assert "**" not in out and "#" not in out and "😄" not in out
    assert "!!!" not in out and out.endswith("!!")


def test_clean_text_for_speech_keeps_terminal_punctuation():
    out = ep.clean_text_for_speech("কেমন আছো? আমি ভালো আছি। ধন্যবাদ!")
    assert "কেমন আছো?" in out
    assert "ভালো আছি।" in out
    assert out.endswith("!")


# ── 4. Loudness normalization ──────────────────────────────────────────

def test_normalize_loudness_boosts_quiet_and_tames_hot():
    quiet = np.full(2000, 0.1, dtype=np.float32)
    out = ep.normalize_loudness(quiet)
    assert float(np.max(np.abs(out))) == pytest.approx(0.35, abs=0.02)  # 3.5x cap
    hot = np.full(2000, 0.99, dtype=np.float32)
    out_hot = ep.normalize_loudness(hot)
    assert float(np.max(np.abs(out_hot))) == pytest.approx(0.90, abs=0.02)
    silence = np.zeros(100, dtype=np.float32)
    assert float(np.max(np.abs(ep.normalize_loudness(silence)))) == 0.0
    assert ep.normalize_loudness(None) is None


# ── 5. Per-sentence prosody ────────────────────────────────────────────

def test_sentence_prosody_dynamics():
    ex = ep.sentence_prosody("দারুণ খবর!")
    q = ep.sentence_prosody("কেমন আছো?")
    trail = ep.sentence_prosody("আচ্ছা...")
    plain = ep.sentence_prosody("ঠিক আছে।")
    assert ex["speed_mult"] > 1.0 and ex["pitch_add"] > 0 and ex["volume_mult"] > 1.0
    assert q["pause_mult"] > ex["pause_mult"] > 1.0
    assert q["speed_mult"] < 1.0
    assert trail["pause_mult"] > q["pause_mult"]
    assert plain == {"speed_mult": 1.0, "pitch_add": 0.0, "volume_mult": 1.0, "pause_mult": 1.0}


# ── 6. Piper: per-sentence synth + normalized output ───────────────────

def test_piper_synthesizes_per_sentence_with_varied_rate():
    pytest.importorskip("piper_tts")
    from core.voice.offline_tts import _PiperEngine

    calls = []

    class _Chunk:
        sample_rate = 22050

        def __init__(self):
            self.audio_float_array = (0.2 * np.ones(2205)).astype(np.float32)

    class _FakeVoice:
        def synthesize(self, text, syn_config=None):
            calls.append((text, syn_config))
            return [_Chunk()]

    eng = _PiperEngine("en", "x.onnx")
    eng._voice = _FakeVoice()
    eng._tried = True
    params = ep.profile_params("calm")
    res = eng.synthesize("Great news! How are you? All done.", params, 0.0)
    assert res is not None
    samples, sr = res
    assert sr == 22050
    assert len(calls) >= 2  # per-sentence, not one flat call
    scales = [round(float(c.length_scale), 4) for _t, c in calls]
    assert len(set(scales)) > 1  # "!" sentence faster than plain
    assert float(np.max(np.abs(samples))) > 0.2  # loudness-normalized up


# ── 7. Router: clean + blend at the single choke point ─────────────────

def test_router_blends_detected_emotion_and_cleans(monkeypatch):
    from core.voice.offline_tts import OfflineTTS

    tts = OfflineTTS()
    captured = {}

    def _fake_synth(text, params, character_id=""):
        captured["text"] = text
        captured["params"] = dict(params)
        return np.zeros(2400, dtype=np.float32), 24000

    monkeypatch.setattr(tts._swara, "synthesize", _fake_synth)
    monkeypatch.setattr(tts._piper["bn"], "available", lambda: False)
    out = tts.synthesize(
        "**দারুণ** খবর!! https://x.com 😄", "bn",
        character_id="sister", mood="calm", mode="friend",
    )
    assert out is not None
    assert "**" not in captured["text"] and "http" not in captured["text"]
    calm = ep.profile_params("calm")
    # Happy content tilts the calm base up (speed/pitch), bounds intact.
    assert captured["params"]["speed"] > calm["speed"]
    assert captured["params"]["pitch_pct"] > calm["pitch_pct"]


def test_router_romantic_detection_gated_to_girlfriend_mode(monkeypatch):
    from core.voice.offline_tts import OfflineTTS

    tts = OfflineTTS()
    captured = {}

    def _fake_synth(text, params, character_id=""):
        captured["params"] = dict(params)
        return np.zeros(2400, dtype=np.float32), 24000

    monkeypatch.setattr(tts._swara, "synthesize", _fake_synth)
    monkeypatch.setattr(tts._piper["bn"], "available", lambda: False)
    tts.synthesize(
        "আমি তোমাকে ভালোবাসি, প্রিয়", "bn",
        character_id="sister", mood="calm", mode="sister",
    )
    # Romantic detection must NOT ride a non-girlfriend mode: base here
    # is sulky (sister+calm); happy-route blend gives pitch_range ~0.97,
    # a romantic-route blend would give ~0.90.
    assert captured["params"]["pitch_range"] > 0.94


# ── 8. Tiny-swara: per-sentence speed reaches the session ───────────────

def test_swara_per_sentence_speed_feeds(monkeypatch):
    pytest.importorskip("onnxruntime")
    from core.voice.offline_tts import _TinySwaraEngine

    eng = _TinySwaraEngine()
    eng._tried = True
    eng._load = lambda: True
    eng._tokenize = lambda s: ([1, 5, 2], [0, 0, 0])
    speeds = []

    class _FakeSession:
        def run(self, _outs, feeds):
            speeds.append(float(feeds["speed"].numpy()[0]))
            return [np.full(1200, 0.2, dtype=np.float32)]

    eng._session = _FakeSession()
    res = eng.synthesize("দারুণ! কেমন আছো? ঠিক আছে।", ep.profile_params("calm"), "")
    assert res is not None
    assert len(speeds) == 3
    assert speeds[0] > speeds[2]  # "!" faster than plain sentence
    assert speeds[1] < speeds[0]  # "?" gentler than "!"


# ── 9. Playback choke point normalizes ──────────────────────────────────

def test_voice_manager_normalizes_before_play(monkeypatch):
    import sys
    import types as _types

    from core.voice.voice_manager import OfflineVoiceManager

    mgr = OfflineVoiceManager.__new__(OfflineVoiceManager)
    mgr._play_lock = __import__("threading").Lock()

    class _FakeTTS:
        def synthesize(self, *a, **k):
            return np.full(2205, 0.1, dtype=np.float32), 22050

    mgr._tts = _FakeTTS()
    played = {}

    fake_sd = _types.ModuleType("sounddevice")
    fake_sd.play = lambda samples, sr: played.update(peak=float(np.max(np.abs(samples))), sr=sr)
    fake_sd.wait = lambda: None
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)

    assert mgr.speak("hello", "en") is True
    assert played["peak"] > 0.1  # boosted from piper-soft 0.1


# ── 10. Online delivery wording ────────────────────────────────────────

def test_online_calm_delivery_no_longer_whisper_quiet():
    main_src = _src("main.py")
    assert "never whisper-quiet" in main_src


def test_prompt_has_voice_dynamics_rules():
    prompt = _src("core/prompt.txt")
    assert "VOICE DYNAMICS" in prompt
    assert "never flat or monotone" in prompt
