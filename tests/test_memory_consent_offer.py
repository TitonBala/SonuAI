"""Memory-consent first-run offer logic (Phase 0 fix).

The bug: memory/cloud_memory consents default OFF and were never asked,
so automatic extraction never ran and saved facts never reached the
provider prompt. The offer must appear once until decided, and never
re-ask after any explicit choice.
"""

from core.privacy.consent import (
    ensure_first_run_memory_consent,
    has_explicit_choice,
    needs_memory_consent_prompt,
)


def test_explicit_choice_detection():
    assert has_explicit_choice("memory", {}) is False
    assert has_explicit_choice("memory", {"privacy_memory_capture_enabled": False}) is True
    assert has_explicit_choice("memory", {"privacy_cloud_memory_enabled": True}) is False
    assert has_explicit_choice("cloud_memory", {"privacy_cloud_memory_enabled": False}) is True
    assert has_explicit_choice("nonsense", {"privacy_memory_capture_enabled": True}) is False


def test_needs_prompt_only_when_never_decided():
    assert needs_memory_consent_prompt({}) is True
    assert needs_memory_consent_prompt({"memory_consent_prompt_seen": True}) is False
    assert needs_memory_consent_prompt({"privacy_memory_capture_enabled": False}) is False
    assert needs_memory_consent_prompt({"privacy_cloud_memory_enabled": True}) is False


class _StubUI:
    def __init__(self):
        self.calls = 0

    def offer_first_run_memory_consent(self):
        self.calls += 1


def test_ensure_offers_once_when_undecided():
    ui = _StubUI()
    assert ensure_first_run_memory_consent(ui, profile={}) is True
    assert ui.calls == 1


def test_ensure_skips_when_already_seen_or_decided():
    ui = _StubUI()
    assert ensure_first_run_memory_consent(ui, profile={"memory_consent_prompt_seen": True}) is False
    assert ensure_first_run_memory_consent(ui, profile={"privacy_memory_capture_enabled": False}) is False
    assert ui.calls == 0


def test_ensure_tolerates_missing_ui():
    assert ensure_first_run_memory_consent(None, profile={}) is False
