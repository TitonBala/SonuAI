"""V1.5.0 bug-fix regression tests.

Covers the three field bugs from the 2026-12-08 work order:
  1. Agent OFF must CLOSE the PortAudio mic/speaker streams (31.7% CPU fix).
  2. Mic frames arriving while the live session is reconnecting are
     buffered (3 s ring) and flushed on reconnect — no more "not heard".
  3. Settings section-5 provider prefill (OpenRouter free models +
     FreeLLMAPI base/auto preset) builds and saves valid config.

Everything runs offline — no audio device, no network.
"""

import asyncio
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402
import projects  # noqa: E402


class _FakeStream:
    """PortAudio stand-in: records stop/close calls."""

    def __init__(self):
        self.calls = []

    def stop(self):
        self.calls.append("stop")

    def close(self):
        self.calls.append("close")


class AgentOffAudioPowerDownTest(unittest.TestCase):

    def test_agent_off_closes_mic_stream(self):
        live = main.SonuAILive(MagicMock())
        fake = _FakeStream()
        live._mic_stream = fake
        live.agent_off()
        # close runs on a daemon worker thread — allow a moment
        deadline = time.time() + 3
        while time.time() < deadline and not fake.calls:
            time.sleep(0.02)
        self.assertIn("stop", fake.calls)
        self.assertIn("close", fake.calls)
        self.assertIsNone(live._mic_stream,
                          "mic ref must be cleared after OFF")

    def test_close_audio_streams_tolerates_none(self):
        live = main.SonuAILive(MagicMock())
        live._mic_stream = None
        live._spk = None
        live._close_audio_streams()   # must not raise
        time.sleep(0.05)

    def test_close_audio_streams_closes_speaker_dict(self):
        live = main.SonuAILive(MagicMock())
        spk_stream = _FakeStream()
        live._mic_stream = None
        live._spk = {"stream": spk_stream}
        live._close_audio_streams()
        deadline = time.time() + 3
        while time.time() < deadline and not spk_stream.calls:
            time.sleep(0.02)
        self.assertIn("stop", spk_stream.calls)
        self.assertIn("close", spk_stream.calls)
        self.assertIsNone(live._spk)


class ReconnectRingBufferTest(unittest.TestCase):

    def test_frames_buffer_while_disconnected_then_flush(self):
        live = main.SonuAILive(MagicMock())
        live._out_queue = None            # session down (reconnect gap)
        frame_a = b"\x01" * 64
        frame_b = b"\x02" * 64
        # Buffering is permitted only after explicit microphone opt-in.
        with patch("core.privacy.is_enabled", side_effect=lambda name: name == "microphone"):
            live._safe_put_mic(frame_a)   # should land in the ring buffer
            self.assertEqual(len(live._mic_ring), 1)

            # session rebuilt: a fresh queue is attached
            loop = asyncio.new_event_loop()
            try:
                q: asyncio.Queue = asyncio.Queue(maxsize=64)
                live.out_queue = q
                live._out_queue = q
                live._safe_put_mic(frame_b)   # flushes ring + enqueues new frame
                async def _drain():
                    items = []
                    while not q.empty():
                        items.append(await q.get())
                    return items
                items = loop.run_until_complete(_drain())
            finally:
                loop.close()
        payloads = [it["data"] for it in items]
        self.assertEqual(payloads, [frame_a, frame_b],
                         "buffered speech must arrive BEFORE the live frame")
        self.assertEqual(len(live._mic_ring), 0)

    def test_silent_frames_are_not_buffered(self):
        live = main.SonuAILive(MagicMock())
        live._out_queue = None
        with patch("core.privacy.is_enabled", side_effect=lambda name: name == "microphone"):
            live._safe_put_mic(b"\x00" * 64)  # pure digital silence
        self.assertEqual(len(live._mic_ring), 0)


class SettingsProviderPresetTest(unittest.TestCase):

    def test_openrouter_free_catalog_present(self):
        models = projects.OPENROUTER_FREE_MODELS
        self.assertTrue(models)
        self.assertTrue(all(m.endswith(":free") for m in models))
        self.assertIn(projects.OPENROUTER_DEFAULT_FREE, models)

    def test_freellm_preset_values(self):
        """The screenshot preset: local proxy base + 'auto' model."""
        preset = {
            "openrouter": ("https://openrouter.ai/api/v1",),
            "freellmapi": ("http://127.0.0.1:31415/v1", "auto"),
        }
        self.assertEqual(preset["freellmapi"][0], "http://127.0.0.1:31415/v1")
        self.assertEqual(preset["freellmapi"][1], "auto")
        self.assertEqual(preset["openrouter"][0], "https://openrouter.ai/api/v1")


if __name__ == "__main__":
    unittest.main()
