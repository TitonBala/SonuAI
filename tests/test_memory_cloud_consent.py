"""Local-first memory, provider-consent, and mobile-memory integration regressions."""
from __future__ import annotations

import json


def test_memory_extraction_helpers_recheck_consent_before_provider_calls(monkeypatch):
    from memory import memory_manager
    import api_keys
    import providers

    provider_calls = []
    monkeypatch.setattr(providers, "route", lambda *_args, **_kwargs: "gemini")
    monkeypatch.setattr(
        api_keys,
        "generate_with_retry",
        lambda *args, **kwargs: provider_calls.append((args, kwargs)),
    )
    monkeypatch.setattr(memory_manager, "_looks_like_pure_command", lambda _text: False)

    for function, expected in (
        (memory_manager.should_extract_memory, False),
        (memory_manager.extract_memory, {}),
    ):
        states = iter((True, False))
        monkeypatch.setattr(memory_manager, "_cloud_memory_enabled", lambda: next(states))
        assert function("I moved to a new city and love jasmine tea", "Noted", "test-key") == expected

    assert provider_calls == []


def test_cloud_embedding_is_blocked_without_opt_in_even_when_cached(monkeypatch):
    from memory import lifelong_engine as engine

    text = "private memory query that must stay local"
    monkeypatch.setitem(engine._QUERY_EMBED_CACHE, text, b"cached-vector")
    monkeypatch.setattr(engine, "_cloud_memory_enabled", lambda: False)
    network_calls = []
    monkeypatch.setattr(
        engine.urllib.request,
        "urlopen",
        lambda *args, **kwargs: network_calls.append((args, kwargs)),
    )

    assert engine._fetch_cloud_embedding(text) is None
    assert network_calls == []


def test_cloud_embedding_requires_opt_in_and_sends_key_in_header(monkeypatch):
    from memory import lifelong_engine as engine
    import api_keys

    text = "consented memory embedding test"
    monkeypatch.setattr(engine, "_cloud_memory_enabled", lambda: True)
    monkeypatch.setattr(api_keys, "next_key", lambda: "test-memory-key")
    captured = []

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps({"embedding": {"values": [0.125] * engine.EMBED_DIM}}).encode()

    def _urlopen(request, timeout):
        captured.append((request, timeout))
        return _Response()

    monkeypatch.setattr(engine.urllib.request, "urlopen", _urlopen)
    packed = engine._fetch_cloud_embedding(text)

    assert isinstance(packed, bytes) and len(packed) > 0
    assert len(captured) == 1
    request, timeout = captured[0]
    assert "test-memory-key" not in request.full_url
    assert request.get_header("X-goog-api-key") == "test-memory-key"
    assert json.loads(request.data)["content"]["parts"][0]["text"] == text
    assert timeout > 0


def test_embedding_rechecks_cloud_memory_consent_before_network(monkeypatch):
    from memory import lifelong_engine as engine
    import api_keys

    states = iter((True, True, False))
    monkeypatch.setattr(engine, "_cloud_memory_enabled", lambda: next(states))
    monkeypatch.setattr(api_keys, "next_key", lambda: "test-memory-key")
    network_calls = []
    monkeypatch.setattr(
        engine.urllib.request,
        "urlopen",
        lambda *args, **kwargs: network_calls.append((args, kwargs)),
    )

    assert engine._fetch_cloud_embedding("revoked before send") is None
    assert network_calls == []


def test_saved_memory_is_omitted_from_provider_prompt_without_cloud_opt_in(monkeypatch):
    from memory import memory_manager

    memory = {
        "identity": {"name": {"value": "Private Test User"}},
        "notes": {"private_fact": {"value": "local only fact"}},
    }
    monkeypatch.setattr(memory_manager, "_cloud_memory_enabled", lambda: False)

    assert "Private Test User" in memory_manager.format_memory_for_prompt(memory)
    assert memory_manager.format_memory_for_prompt(memory, for_provider=True) == ""

    monkeypatch.setattr(memory_manager, "_cloud_memory_enabled", lambda: True)
    provider_context = memory_manager.format_memory_for_prompt(memory, for_provider=True)
    assert "Private Test User" in provider_context
    assert "local only fact" in provider_context


def test_mobile_memory_source_consent_is_rechecked_at_local_write_boundary(monkeypatch, tmp_path):
    from core import privacy
    from core.mobile import mobile_memory_ingestor as ingestor

    monkeypatch.setattr(ingestor, "_memory_consent_enabled", lambda: True)
    # Simulate revocation after initial validation but before state persistence.
    allowed = iter((True, True, False))
    monkeypatch.setattr(
        privacy,
        "is_frame_source_enabled",
        lambda source: source == "mobile_screen" and next(allowed),
    )
    monkeypatch.setattr(ingestor, "_MEM_SNAPSHOT", None)
    monkeypatch.setattr(ingestor, "_RECENT_HASHES", {})

    assert not ingestor.ingest_mobile_screen_or_vision_memory(
        "Client requested a logo revision by Friday",
        app_name="Fiverr",
        base_dir=tmp_path,
        persist_lifelong=False,
    )
    assert not (tmp_path / "memory" / "mobile_calibration.json").exists()


def test_mobile_memory_prompt_needs_cloud_opt_in_for_provider_context(monkeypatch, tmp_path):
    from core.mobile import mobile_memory_ingestor as ingestor

    monkeypatch.setattr(ingestor, "_memory_consent_enabled", lambda: True)
    monkeypatch.setattr(ingestor, "_cloud_memory_consent_enabled", lambda: False)
    monkeypatch.setattr(
        ingestor,
        "_calibration_paths",
        lambda _base=None: (
            tmp_path / "mobile_calibration.json",
            tmp_path / "vault" / "mobile_calibration.json",
        ),
    )
    monkeypatch.setattr(ingestor, "_MEM_SNAPSHOT", None)
    ingestor._save_state_unlocked({
        "schema_version": 1,
        "device_name": "Test phone",
        "installed_apps": [],
        "recent_observations": [{
            "datetime": "2026-12-17 12:00",
            "app": "Fiverr",
            "summary": "Local screen summary",
        }],
    }, tmp_path)

    assert "Local screen summary" in ingestor.format_mobile_memory_for_prompt(base_dir=tmp_path)
    assert ingestor.format_mobile_memory_for_prompt(base_dir=tmp_path, for_provider=True) == ""

    monkeypatch.setattr(ingestor, "_cloud_memory_consent_enabled", lambda: True)
    assert "Local screen summary" in ingestor.format_mobile_memory_for_prompt(
        base_dir=tmp_path,
        for_provider=True,
    )


def test_mobile_memory_write_and_clear_failures_are_not_reported_as_success(monkeypatch, tmp_path):
    from core.mobile import mobile_memory_ingestor as ingestor

    local_path = tmp_path / "mobile_calibration.json"
    monkeypatch.setattr(
        ingestor,
        "_calibration_paths",
        lambda _base=None: (local_path, tmp_path / "vault" / "mobile_calibration.json"),
    )
    monkeypatch.setattr(ingestor, "_memory_consent_enabled", lambda: True)
    monkeypatch.setattr(ingestor, "_mobile_observation_write_allowed", lambda _source: True)
    monkeypatch.setattr(ingestor, "_atomic_write_state_file", lambda *_args: False)
    monkeypatch.setattr(ingestor, "_MEM_SNAPSHOT", None)
    monkeypatch.setattr(ingestor, "_RECENT_HASHES", {})

    assert not ingestor.ingest_mobile_screen_or_vision_memory(
        "Client requested a logo revision by Friday",
        base_dir=tmp_path,
        persist_lifelong=False,
    )
    assert ingestor.sync_mobile_installed_apps(
        [{"name": "Fiverr", "package": "com.fiverr.fiverr"}],
        base_dir=tmp_path,
    ) == 0
    assert not local_path.exists()

    local_path.write_text(json.dumps({
        "schema_version": 1,
        "device_name": "Test phone",
        "installed_apps": [],
        "recent_observations": [{"memory_key": "mobile_screen_test_1"}],
    }), encoding="utf-8")
    clear_result = ingestor.clear_mobile_memory(base_dir=tmp_path)
    assert clear_result["persisted"] is False
    assert len(json.loads(local_path.read_text(encoding="utf-8"))["recent_observations"]) == 1


def test_memory_search_requests_cloud_embedding_only_after_opt_in(monkeypatch, tmp_path):
    from memory import lifelong_engine as engine
    from memory import memory_manager

    calls = []
    monkeypatch.setattr(memory_manager, "_lifelong_paths", lambda: (tmp_path / "memory.db", None))
    monkeypatch.setattr(memory_manager, "_collect_memory_sources", lambda: [])
    monkeypatch.setattr(memory_manager, "_pc_inventory_memory_enabled", lambda: False)
    monkeypatch.setattr(memory_manager, "_cloud_memory_enabled", lambda: False)
    monkeypatch.setattr(
        engine,
        "search_lifelong_memory",
        lambda *args, **kwargs: calls.append(kwargs.get("use_cloud_embedding")) or [],
    )

    memory_manager.search_memory("private recall query")
    assert calls == [False]


def test_mobile_memory_recall_tool_does_not_expose_saved_text_without_cloud_opt_in(monkeypatch):
    from actions import mobile_control as action
    from core import privacy

    class _Bridge:
        def start(self):
            return None

    monkeypatch.setattr(action, "get_mobile_bridge", lambda: _Bridge())
    monkeypatch.setattr(privacy, "is_enabled", lambda control: control == "memory")
    monkeypatch.setattr(
        action,
        "search_mobile_memories",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("memory text must not be returned")),
    )

    result = action.mobile_control({"action": "recall_memory", "query": "private fact"})
    assert "remain local" in result.lower()
    assert "enable cloud memory" in result.lower()


def test_forget_and_clear_memory_remove_linked_mobile_observations(monkeypatch, tmp_path):
    from core import privacy
    from core.mobile import mobile_memory_ingestor as ingestor
    from memory import memory_manager

    monkeypatch.setattr(ingestor, "_memory_consent_enabled", lambda: True)
    monkeypatch.setattr(
        privacy,
        "is_frame_source_enabled",
        lambda source: source == "mobile_screen",
    )
    monkeypatch.setattr(
        ingestor,
        "_calibration_paths",
        lambda _base=None: (
            tmp_path / "mobile_calibration.json",
            tmp_path / "vault" / "mobile_calibration.json",
        ),
    )
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", tmp_path / "memory" / "long_term.json")
    monkeypatch.setattr(memory_manager, "_lifelong_paths", lambda: (tmp_path / "lifelong.db", None))
    monkeypatch.setattr(ingestor, "_MEM_SNAPSHOT", None)
    monkeypatch.setattr(ingestor, "_RECENT_HASHES", {})

    assert ingestor.sync_mobile_installed_apps(
        [{"name": "Fiverr", "package": "com.fiverr.fiverr"}],
    ) == 1
    assert ingestor.ingest_mobile_screen_or_vision_memory(
        "Client requested a logo revision by Friday", app_name="Fiverr",
        persist_lifelong=False,
    )
    state = ingestor._load_state_unlocked()
    memory_key = state["recent_observations"][-1]["memory_key"]

    result = memory_manager.forget(memory_key, "notes")
    assert "Forgotten" in result
    assert ingestor.search_mobile_memories("logo revision") == []
    assert "logo revision" not in ingestor.format_mobile_memory_for_prompt()

    assert ingestor.ingest_mobile_screen_or_vision_memory(
        "A WhatsApp contact shared a project deadline", app_name="WhatsApp",
        persist_lifelong=False,
    )
    cleared = memory_manager.clear_memory("notes")
    assert "Cleared 'notes' memory" in cleared
    assert ingestor.search_mobile_memories("project deadline") == []

    # Full clear also removes cached installed-app calibration, not only observations.
    assert ingestor.sync_mobile_installed_apps(
        [{"name": "Maps", "package": "com.google.android.apps.maps"}],
    ) == 1
    memory_manager.clear_memory()
    state_after = ingestor._load_state_unlocked()
    assert state_after["installed_apps"] == []
    assert state_after["recent_observations"] == []
