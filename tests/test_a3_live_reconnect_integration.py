"""A3 integration test: real main.run() survives the 2026-12-07 death loop.

Drives the ACTUAL SonuAILive.run() with a fake Live session that behaves
exactly like the real one did in the field logs:
  connect → _schedule_session_reload() (language/character switch)
          → session.close() after 2.5 s
          → session.receive() raises APIError 1000
Old code: TaskGroup teardown → silence forever (conversation dead).
New code: supervision detects the death → capped teardown → reconnect.
"""
import asyncio
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main as mainmod
from google.genai import errors as genai_errors


class FakeLiveSession:
    """Behaves like google-genai AsyncSession around a live ws."""

    def __init__(self, state):
        self._state = state

    async def close(self):
        self._state["closed"] += 1
        self._state["open"] = False

    def receive(self):
        state = self._state

        async def _gen():
            # Mirrors the field logs: after the client closes (reload),
            # recv() raises ConnectionClosed → genai maps it to APIError 1000.
            while state["open"]:
                await asyncio.sleep(0.02)
            genai_errors.APIError.raise_error(1000, None, None)
            yield None  # unreachable

        return _gen()

    async def send_realtime_input(self, **kw):
        state = self._state
        if not state["open"]:
            raise ConnectionError("sent 1000 (OK); then received 1000 (OK)")
        state["sent"] += 1


class FakeConnectCM:
    def __init__(self, state):
        self._state = state

    async def __aenter__(self):
        await asyncio.sleep(0.05)          # handshake
        self._state["open"] = True
        self._state["connects"] += 1
        return FakeLiveSession(self._state)

    async def __aexit__(self, *a):
        self._state["open"] = False


class FakeAioLive:
    def __init__(self, state):
        self._state = state

    def connect(self, model=None, config=None):
        self._state["connect_attempts"] += 1
        return FakeConnectCM(self._state)


class FakeAio:
    def __init__(self, state):
        self.live = FakeAioLive(state)


class FakeClient:
    def __init__(self, **kw):
        self._state = kw.get("_state")
        self.aio = FakeAio(self._state)


class TestRunSurvivesSwitchReload(unittest.TestCase):

    def test_reconnect_after_reload_close_1000(self):
        state = {"open": False, "closed": 0, "connects": 0,
                 "connect_attempts": 0, "sent": 0}

        def fake_client_factory(**kw):
            kw["_state"] = state
            return FakeClient(**kw)

        ui = MagicMock()
        ui.muted = False
        ui.silent_mode = False
        live = mainmod.SonuAILive(ui)

        # The assertion is specifically about session reload/reconnect. The
        # real scheduler and monitor independently dispatch blocking probes via
        # asyncio.to_thread; asyncio.run() joins those executor threads during
        # test shutdown, which can outlive the CI job's hard timeout. Keep the
        # production session runner/tasks intact while idling these unrelated
        # background loops for a deterministic integration test.
        async def _idle_background_service():
            await asyncio.Event().wait()

        live._scheduler_loop = _idle_background_service
        live._monitor_loop = _idle_background_service
        # _watch_screen submits native screen grabs via asyncio.to_thread;
        # on a headless CI runner a wedged grab can block an executor
        # thread forever, and asyncio.run() joins executor threads at
        # shutdown — the >180s CI hangs. Vision is not under test here.
        live._watch_screen = _idle_background_service

        async def scenario():
            run_task = asyncio.create_task(live.run())

            # wait for the first live session
            t0 = time.monotonic()
            while not state["open"] and time.monotonic() - t0 < 15:
                await asyncio.sleep(0.05)
            self.assertTrue(state["open"], "first session never connected")

            # user switches language → Settings/UI deck path
            live._schedule_session_reload()

            # expect: close → APIError 1000 → supervision → reconnect
            t0 = time.monotonic()
            while state["connects"] < 2 and time.monotonic() - t0 < 25:
                await asyncio.sleep(0.05)

            run_task.cancel()
            try:
                await run_task
            except asyncio.CancelledError:
                pass

        with patch.object(mainmod, "genai",
                          SimpleNamespace(Client=fake_client_factory,
                                          types=mainmod.types)), \
             patch.object(mainmod, "sd", None), \
             patch.object(mainmod, "_get_api_key", lambda: "fake-test-key"):
            asyncio.run(scenario())

        self.assertGreaterEqual(
            state["closed"], 1, "reload close never fired")
        self.assertGreaterEqual(
            state["connects"], 2,
            f"run() never reconnected after the reload close "
            f"(connects={state['connects']}) — the 2026-12-07 death bug "
            f"is back")
        self.assertGreaterEqual(state["connect_attempts"], 2)


if __name__ == "__main__":
    unittest.main()
