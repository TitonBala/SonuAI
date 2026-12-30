"""Audio stream state must remain user-controlled across mobile reconnects."""
from __future__ import annotations

from pathlib import Path

from core.mobile.mobile_bridge import SonuMobileBridge


def _bridge(tmp_path: Path) -> SonuMobileBridge:
    return SonuMobileBridge(config_path=tmp_path / "mobile-audio.json")


def test_mobile_connection_and_mic_activity_never_enable_speaker_implicitly(tmp_path):
    bridge = _bridge(tmp_path)
    try:
        bridge.register_or_update_device({
            "device_id": "phone-a",
            "mic_streaming": True,
            "speaker_streaming": False,
        })
        bridge._ws_senders.append(lambda _message: True)

        bridge.ensure_mobile_speaker_ready()
        assert bridge._devices["phone-a"]["speaker_streaming"] is False
        assert bridge.should_mute_laptop_speaker() is False
        assert bridge.push_speaker_pcm(b"\x01\x00" * 1200) is False
        assert not bridge._speaker_queues["phone-a"]
        assert not bridge._cmd_queues["phone-a"]
    finally:
        bridge.stop()


def test_mobile_mic_pcm_requires_explicit_local_opt_in_and_respects_off(tmp_path, monkeypatch):
    import core.mobile.mobile_bridge as mobile_bridge

    monkeypatch.setattr(mobile_bridge, "_privacy_enabled", lambda control: control == "microphone")
    bridge = _bridge(tmp_path)
    received = []
    bridge.set_callbacks(mic_pcm_cb=lambda pcm, sample_rate: received.append((pcm, sample_rate)))
    pcm = b"\x33\x01" * 800
    try:
        bridge.register_or_update_device({
            "device_id": "phone-mic",
            "mic_streaming": False,
            "speaker_streaming": False,
        })
        assert bridge.ingest_mobile_mic_pcm_raw("phone-mic", pcm, 16000) is False
        assert bridge._devices["phone-mic"]["mic_streaming"] is False
        assert received == []

        bridge.register_or_update_device({
            "device_id": "phone-mic",
            "mic_streaming": True,
            "speaker_streaming": False,
        })
        assert bridge.ingest_mobile_mic_pcm_raw("phone-mic", pcm, 16000) is True
        assert received == [(pcm, 16000)]

        bridge.register_or_update_device({
            "device_id": "phone-mic",
            "mic_streaming": False,
            "speaker_streaming": False,
        })
        assert bridge.ingest_mobile_mic_pcm_raw("phone-mic", pcm, 16000) is False
        assert bridge._devices["phone-mic"]["mic_streaming"] is False
        assert received == [(pcm, 16000)]
    finally:
        bridge.stop()


def test_speaker_off_telemetry_clears_queued_audio_and_stays_off(tmp_path):
    bridge = _bridge(tmp_path)
    try:
        bridge.register_or_update_device({
            "device_id": "phone-b",
            "mic_streaming": True,
            "speaker_streaming": True,
        })
        audio = b"\x22\x04" * 1200
        assert bridge.push_speaker_pcm(audio) is True
        assert bridge._speaker_queues["phone-b"]
        assert bridge.should_mute_laptop_speaker() is True

        bridge.register_or_update_device({
            "device_id": "phone-b",
            "mic_streaming": False,
            "speaker_streaming": False,
        })
        assert bridge._devices["phone-b"]["speaker_streaming"] is False
        assert not bridge._speaker_queues["phone-b"]
        assert bridge.push_speaker_pcm(audio) is False
        assert bridge._pop_speaker_pcm_ex("phone-b")[0] == b""
        assert bridge.is_mobile_speaker_physically_playing() is False
    finally:
        bridge.stop()


def test_disabled_speaker_long_poll_sleeps_and_wakes_only_after_opt_in(tmp_path):
    import threading
    import time

    bridge = _bridge(tmp_path)
    bridge.register_or_update_device({
        "device_id": "phone-wake",
        "mic_streaming": False,
        "speaker_streaming": False,
    })
    result = []

    def read_speaker():
        result.append(bridge._pop_speaker_pcm_ex("phone-wake", wait_ms=500))

    reader = threading.Thread(target=read_speaker)
    reader.start()
    try:
        time.sleep(0.05)
        bridge.register_or_update_device({
            "device_id": "phone-wake",
            "mic_streaming": False,
            "speaker_streaming": True,
        })
        pcm = b"\x17\x02" * 600
        assert bridge.push_speaker_pcm(pcm) is True
        reader.join(timeout=1.0)
        assert not reader.is_alive()
        assert result and result[0][0] == pcm
    finally:
        bridge.stop()


def test_mobile_voice_input_routes_replies_to_phone_by_default_and_preserves_user_speaker_off():
    root = Path(__file__).resolve().parents[1]
    service = (root / "mobile_app/src/ai/sonu/companion/SonuBridgeService.java").read_text(encoding="utf-8")
    mic_setter = service.split("public synchronized void setMicStreaming(boolean enable)", 1)[1]
    mic_setter = mic_setter.split("private float currentMicBoostFactor()", 1)[0]

    assert "prefAutoVoiceOnConnect" not in service
    assert "prefPhoneReplyAudio && !speakerStreaming" in mic_setter
    assert "setSpeakerStreaming(true)" in mic_setter
    assert 'sp.getBoolean("pref_phone_reply_audio", true)' in service
    assert 'putBoolean("pref_phone_reply_audio", enable)' in service
    activity = (root / "mobile_app/src/ai/sonu/companion/MainActivity.java").read_text(encoding="utf-8")
    assert "setSpeakerStreamingByUser(!s.speakerStreaming)" in activity
    assert "kind == 0x02 && agentMasterEnabled && speakerStreaming" in service
    assert "generation == speakerStreamGeneration.get()" in service
    fetch_loop = service.split("private void runSpeakerFetchLoop(int generation)", 1)[1]
    fetch_loop = fetch_loop.split("private AudioTrack buildSpeakerAudioTrack", 1)[0]
    assert "if (!speakerStreaming || generation != speakerStreamGeneration.get()) break;" in fetch_loop
    assert "enqueueSpeakerPcmIfCurrent(pcm, generation)" in fetch_loop
    assert "enable the phone microphone with its local microphone control" in service
    assert "enabled with its local speaker control" in service
    assert 'sp.getBoolean("pref_auto_voice", false)' in service
    assert 'j.put("audio_state_seq", audioStateSeq)' in service
    assert "bumpAudioStateSequence();" in service
    assert "includeMicAudio = hasMicPerm && micStreaming" in service


def test_audio_off_epoch_rejects_delayed_on_telemetry_until_a_new_local_opt_in(tmp_path):
    bridge = _bridge(tmp_path)
    try:
        bridge.register_or_update_device({
            "device_id": "phone-off-epoch",
            "mic_streaming": True,
            "speaker_streaming": True,
            "audio_state_seq": 40,
        })
        assert bridge.should_mute_laptop_speaker() is True

        bridge.register_or_update_device({
            "device_id": "phone-off-epoch",
            "mic_streaming": False,
            "speaker_streaming": False,
            "audio_state_seq": 41,
        })
        assert bridge._devices["phone-off-epoch"]["mic_streaming"] is False
        assert bridge._devices["phone-off-epoch"]["speaker_streaming"] is False
        assert bridge.should_mute_laptop_speaker() is False

        # Late requests from before the user switched both controls OFF must not
        # resurrect streams. Equal-version contradictory telemetry is also stale.
        for seq in (40, 41):
            bridge.register_or_update_device({
                "device_id": "phone-off-epoch",
                "mic_streaming": True,
                "speaker_streaming": True,
                "audio_state_seq": seq,
            })
            assert bridge._devices["phone-off-epoch"]["mic_streaming"] is False
            assert bridge._devices["phone-off-epoch"]["speaker_streaming"] is False

        # Sequence-less compatibility traffic cannot undo a protected OFF either.
        bridge.register_or_update_device({
            "device_id": "phone-off-epoch",
            "mic_streaming": True,
            "speaker_streaming": True,
        })
        assert bridge._devices["phone-off-epoch"]["mic_streaming"] is False
        assert bridge._devices["phone-off-epoch"]["speaker_streaming"] is False

        # A newer explicit local user action may turn on only the chosen stream.
        bridge.register_or_update_device({
            "device_id": "phone-off-epoch",
            "mic_streaming": True,
            "speaker_streaming": False,
            "audio_state_seq": 42,
        })
        assert bridge._devices["phone-off-epoch"]["mic_streaming"] is True
        assert bridge._devices["phone-off-epoch"]["speaker_streaming"] is False
    finally:
        bridge.stop()


def test_mobile_portal_audio_toggles_cancel_pending_and_inflight_playback():
    root = Path(__file__).resolve().parents[1]
    source = (root / "core/mobile/mobile_bridge.py").read_text(encoding="utf-8")
    portal = source.split("let micStream = null", 1)[1].split("</script>", 1)[0]

    assert "audio_state_seq: audioStateSeq" in portal
    assert "micRequestGeneration" in portal
    assert "generation !== micRequestGeneration || !micRequested" in portal
    assert "speakerAbortController.abort()" in portal
    assert "for (const source of speakerSources)" in portal
    assert 'window.addEventListener("pagehide"' in portal
    assert 'replyAudioOptOut = localStorage.getItem("sonu_reply_audio_opt_out") === "true"' in portal
    assert "if (!replyAudioOptOut && !spkActive)" in portal
    assert "void toggleSpeaker(false)" in portal
    assert 'localStorage.setItem("sonu_reply_audio_opt_out", String(replyAudioOptOut))' in portal
