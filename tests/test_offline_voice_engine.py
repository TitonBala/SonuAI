"""Offline voice engine (Phase 1): emotion profiles, shaping, graceful absence."""

import json
from pathlib import Path

import numpy as np
import pytest

from core.voice import emotion_profiles as ep
from core.voice.offline_tts import OfflineTTS, _TinySwaraEngine
from core.voice.voice_manager import OfflineVoiceManager


def test_resolve_profile_mapping():
    assert ep.resolve_profile("girlfriend", "romantic") == "romantic"
    assert ep.resolve_profile("crazy_friend", "playful") == "happy"
    assert ep.resolve_profile("girlfriend", "calm") == "sulky"  # অভিমান
    assert ep.resolve_profile("sister", "calm") == "sulky"
    assert ep.resolve_profile("normal", "strict") == "angry"  # রাগ
    assert ep.resolve_profile("normal", "angry") == "angry"
    assert ep.resolve_profile("friend", "calm") == "calm"
    assert ep.resolve_profile("friend", "sad") == "sad"
    assert ep.resolve_profile("", "") == "calm"


def test_profile_params_direction():
    assert ep.profile_params("angry")["speed"] > ep.profile_params("calm")["speed"]
    assert ep.profile_params("sulky")["pause_scale"] > ep.profile_params("calm")["pause_scale"]
    assert ep.profile_params("sad")["pitch_pct"] < 0 < ep.profile_params("happy")["pitch_pct"]
    assert ep.profile_params("unknown") == ep.profile_params("calm")


def test_pitch_shift_direction():
    x = np.sin(np.linspace(0, 6 * np.pi, 2400)).astype(np.float32)
    up = ep.pitch_shift_samples(x, 12.0)
    down = ep.pitch_shift_samples(x, -10.0)
    assert len(up) < len(x)  # higher pitch -> shorter
    assert len(down) > len(x)
    assert ep.pitch_shift_samples(x, 0.0) is x


def test_shape_waveform_peaks_and_volume():
    x = np.full(1000, 2.0, dtype=np.float32)  # clipping-loud input
    out = ep.shape_waveform(x, {"pitch_pct": 0.0, "volume": 1.0})
    assert float(np.max(np.abs(out))) <= 0.95
    quiet = ep.shape_waveform(np.full(100, 0.1, dtype=np.float32), {"pitch_pct": 0.0, "volume": 0.5})
    assert float(np.max(np.abs(quiet))) == pytest.approx(0.05)


def test_offline_tts_absent_assets_is_graceful(tmp_path, monkeypatch):
    monkeypatch.setenv("SONUAI_VOICE_DIR", str(tmp_path))  # empty dir
    tts = OfflineTTS()
    avail = tts.available_languages()
    assert avail == {"bn": False, "hi": False, "en": False}
    assert tts.synthesize("hello", "en") is None
    assert tts.synthesize("আসসালামু আলাইকুম", "bn") is None
    assert tts.synthesize("", "hi") is None


def test_voice_manager_speak_false_without_assets(tmp_path, monkeypatch):
    monkeypatch.setenv("SONUAI_VOICE_DIR", str(tmp_path))
    mgr = OfflineVoiceManager()
    assert mgr.speak("hello", "en", character_id="girlfriend", mood="romantic", mode="girlfriend") is False
    assert mgr.available_speak_languages() == {"bn": False, "hi": False, "en": False}


def test_tinyasr_bridge_absent_is_graceful():
    from core.voice import tinyasr_bridge

    if not tinyasr_bridge.available("bn"):
        assert tinyasr_bridge.transcribe(np.zeros(16000, dtype=np.float32), "bn") is None


def test_tiny_swara_tokenize_shape():
    pytest.importorskip("piper_tts")
    from piper_tts.phonemize_espeak import EspeakPhonemizer

    eng = _TinySwaraEngine()
    eng._vocab = json.loads(
        (Path(__file__).resolve().parents[1] / "core" / "voice" / "tiny_swara_vocab.json").read_text(
            encoding="utf-8"
        )
    )
    eng._phonemizer = EspeakPhonemizer()
    ids, stress = eng._tokenize("আমি তোমাকে ভালোবাসি")
    assert ids[0] == 1 and ids[-1] == 2  # bos/eos
    # v2.9.3: REAL lexical stress (not the old all-zero feed that made
    # Bengali speech flat/robotic) — parallel to ids, same length.
    assert len(stress) == len(ids)
    assert any(s > 0 for s in stress)
    assert len(ids) > 5
    valid = set(eng._vocab.values())
    assert all(i in valid for i in ids)
