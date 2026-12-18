"""Mirror-write and delete failures must remain visible to local callers."""
from __future__ import annotations

import json

import pytest

from core.mobile import mobile_memory_ingestor as ingestor


def _state(summary: str):
    return {
        "schema_version": 1,
        "device_name": "Test phone",
        "installed_apps": [],
        "recent_observations": [{
            "memory_key": "mobile_screen_test_1",
            "kind": "screen",
            "summary": summary,
        }],
    }


def test_secondary_mirror_write_failure_is_not_reported_as_persisted(tmp_path, monkeypatch):
    local = tmp_path / "memory" / "mobile_calibration.json"
    mirror = tmp_path / "vault" / "mobile_calibration.json"
    monkeypatch.setattr(ingestor, "_calibration_paths", lambda _base=None: (local, mirror))
    monkeypatch.setattr(ingestor, "_MEM_SNAPSHOT", None)
    actual_write = ingestor._atomic_write_state_file

    def _fail_mirror(path, raw):
        if path == mirror:
            return False
        return actual_write(path, raw)

    monkeypatch.setattr(ingestor, "_atomic_write_state_file", _fail_mirror)
    state = _state("local private screen summary")

    assert ingestor._save_state_unlocked(state) is False
    assert local.is_file()
    assert ingestor._MEM_SNAPSHOT["recent_observations"] == state["recent_observations"]


def test_noop_mobile_clear_retries_mirror_reconciliation(tmp_path, monkeypatch):
    local = tmp_path / "memory" / "mobile_calibration.json"
    mirror = tmp_path / "vault" / "mobile_calibration.json"
    local.parent.mkdir(parents=True)
    mirror.parent.mkdir(parents=True)
    canonical_state = _state("")
    canonical_state["recent_observations"] = []
    local.write_text(json.dumps(canonical_state), encoding="utf-8")
    stale_state = _state("stale legacy copy")
    mirror.write_text(json.dumps(stale_state), encoding="utf-8")
    monkeypatch.setattr(ingestor, "_calibration_paths", lambda _base=None: (local, mirror))
    monkeypatch.setattr(ingestor, "_MEM_SNAPSHOT", None)

    result = ingestor.clear_mobile_memory()

    assert result["persisted"] is True
    assert result["observations"] == 0
    assert json.loads(mirror.read_text(encoding="utf-8"))["recent_observations"] == []


def test_mobile_forget_raises_when_secondary_copy_cannot_be_updated(tmp_path, monkeypatch):
    local = tmp_path / "memory" / "mobile_calibration.json"
    mirror = tmp_path / "vault" / "mobile_calibration.json"
    local.parent.mkdir(parents=True)
    mirror.parent.mkdir(parents=True)
    raw = json.dumps(_state("local private screen summary"), ensure_ascii=False)
    local.write_text(raw, encoding="utf-8")
    mirror.write_text(raw, encoding="utf-8")
    monkeypatch.setattr(ingestor, "_calibration_paths", lambda _base=None: (local, mirror))
    monkeypatch.setattr(ingestor, "_MEM_SNAPSHOT", None)
    monkeypatch.setattr(ingestor, "_RECENT_HASHES", {})
    actual_write = ingestor._atomic_write_state_file

    def _fail_mirror(path, payload):
        if path == mirror:
            return False
        return actual_write(path, payload)

    monkeypatch.setattr(ingestor, "_atomic_write_state_file", _fail_mirror)
    with pytest.raises(ingestor.MobileMemoryPersistenceError, match="could not be persisted"):
        ingestor.forget_mobile_memory("mobile_screen_test_1")

    assert json.loads(local.read_text(encoding="utf-8"))["recent_observations"] == []
    assert json.loads(mirror.read_text(encoding="utf-8"))["recent_observations"]
    # The in-process cache follows the canonical local file, not the stale mirror.
    assert ingestor._MEM_SNAPSHOT["recent_observations"] == []

    # A retry that sees no canonical row must still repair the legacy mirror.
    monkeypatch.setattr(ingestor, "_atomic_write_state_file", actual_write)
    assert ingestor.forget_mobile_memory("mobile_screen_test_1") == 0
    assert json.loads(mirror.read_text(encoding="utf-8"))["recent_observations"] == []
