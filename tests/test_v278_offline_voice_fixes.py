"""v2.9.3 offline-voice bugfix regressions.

- Sister/girlfriend + calm mood -> sulky (অভিমান) profile in the router.
- Daughter + calm stays calm (no false sulky).
- Tiny-swara tokenization keeps <eos> last even when truncated to 512.
"""

import json
from pathlib import Path

import numpy as np

from core.voice import emotion_profiles as ep
from core.voice.offline_tts import OfflineTTS, _TinySwaraEngine


def _capture_bn(monkeypatch):
    tts = OfflineTTS()
    seen = {}

    def fake_synth(text, params, character_id=""):
        seen["params"] = dict(params)
        seen["character_id"] = character_id
        return np.zeros(16, dtype=np.float32), 24000

    monkeypatch.setattr(tts._swara, "synthesize", fake_synth)
    return tts, seen


def test_sister_calm_is_sulky(monkeypatch):
    tts, seen = _capture_bn(monkeypatch)
    tts.synthesize("হ্যালো", "bn", character_id="sister", mood="calm", mode="casual")
    assert seen["params"]["pitch_pct"] == ep.PROFILES["sulky"]["pitch_pct"]
    assert seen["params"]["speed"] == ep.PROFILES["sulky"]["speed"]


def test_girlfriend_calm_is_sulky(monkeypatch):
    tts, seen = _capture_bn(monkeypatch)
    tts.synthesize("হ্যালো", "bn", character_id="girlfriend", mood="calm", mode="girlfriend")
    assert seen["params"]["pitch_pct"] == ep.PROFILES["sulky"]["pitch_pct"]


def test_daughter_calm_stays_calm(monkeypatch):
    tts, seen = _capture_bn(monkeypatch)
    tts.synthesize("হ্যালো", "bn", character_id="daughter", mood="calm", mode="friend")
    assert seen["params"]["pitch_pct"] == ep.PROFILES["calm"]["pitch_pct"]


def test_piper_hi_sister_calm_is_sulky(monkeypatch):
    tts = OfflineTTS()
    seen = {}

    def fake_synth(text, params, extra_pitch_pct):
        seen["params"] = dict(params)
        seen["extra"] = extra_pitch_pct
        return np.zeros(16, dtype=np.float32), 22050

    monkeypatch.setattr(tts._piper["hi"], "synthesize", fake_synth)
    tts.synthesize("नमस्ते", "hi", character_id="sister", mood="calm", mode="casual")
    assert seen["params"]["pitch_pct"] == ep.PROFILES["sulky"]["pitch_pct"]
    assert seen["extra"] == ep.CHARACTER_PITCH_PCT["sister"]


class _FakePhonemizer:
    def __init__(self, phonemes):
        self._phonemes = phonemes

    def phonemize(self, lang, sentence):
        return [self._phonemes]


def test_tokenize_long_keeps_eos_last():
    eng = _TinySwaraEngine()
    vocab_path = (
        Path(__file__).resolve().parents[1] / "core" / "voice" / "tiny_swara_vocab.json"
    )
    eng._vocab = json.loads(vocab_path.read_text(encoding="utf-8"))
    eng._vocab_keys = sorted(
        (k for k in eng._vocab if k and not k.startswith("<")), key=len, reverse=True
    )
    eng._phonemizer = _FakePhonemizer(["ক"] * 800)
    ids, _stress = eng._tokenize("long sentence")
    assert len(ids) == 512
    assert ids[0] == 1  # <bos>
    assert ids[-1] == 2  # <eos> preserved after truncation
