"""Short-term context persists locally and is restored into prompts only with consent."""
from __future__ import annotations

import threading


def test_rolling_context_survives_agent_restart_and_respects_cloud_memory_opt_in(monkeypatch):
    import main
    from core import privacy
    from memory import memory_manager

    store = {"notes": {}}

    def _load_memory():
        return store

    def _update_memory(update):
        for section, values in (update or {}).items():
            store.setdefault(section, {}).update(values or {})
        return True

    cloud_allowed = {"value": True}
    monkeypatch.setattr(main, "load_memory", _load_memory)
    monkeypatch.setattr(main, "update_memory", _update_memory)
    monkeypatch.setattr(
        privacy,
        "is_enabled",
        lambda control: control == "memory" or (control == "cloud_memory" and cloud_allowed["value"]),
    )
    monkeypatch.setattr(memory_manager, "force_lifelong_backup_and_gc", lambda: None)

    live = main.SonuAILive.__new__(main.SonuAILive)
    live._phase_lock = threading.Lock()
    live._roll_turns = 2
    live._rolling_parts = ["User: check the mobile camera flow\nSonu AI: cloud consent remains required\n"]
    live._rolling_len = len(live._rolling_parts[0])
    live._persist_rolling_summary()

    saved = store["notes"]["latest_session_context"]["value"]
    assert "check the mobile camera flow" in saved

    reopened = main.SonuAILive.__new__(main.SonuAILive)
    reopened._rolling_parts = []
    assert "Prior saved session context" in reopened._rolling_digest()
    assert "cloud consent remains required" in reopened._rolling_digest()

    cloud_allowed["value"] = False
    assert reopened._rolling_digest() == ""
