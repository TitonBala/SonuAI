"""Focused release-gate regressions for SSRF, exposure, artifact and log boundaries."""
from __future__ import annotations

import hashlib
import json
import socket
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core.mobile import cloud_tunnel, mobile_bridge
from core.mobile.rendezvous import compute_request_hmac
from core.studio.agent_protocol import validate_deliverables


def test_legacy_mobile_wan_default_migrates_off_and_requires_explicit_opt_in(tmp_path):
    config = tmp_path / "bridge.json"
    config.write_text(json.dumps({"anywhere_internet_mode": True}), encoding="utf-8")
    bridge = mobile_bridge.SonuMobileBridge.__new__(mobile_bridge.SonuMobileBridge)
    bridge._cfg_path = config
    loaded = bridge._load_config()
    assert loaded["anywhere_internet_mode"] is False
    assert loaded["anywhere_internet_mode_user_opt_in"] is False

    config.write_text(json.dumps({
        "anywhere_internet_mode": True,
        "anywhere_internet_mode_user_opt_in": True,
    }), encoding="utf-8")
    loaded = bridge._load_config()
    assert loaded["anywhere_internet_mode"] is True
    assert loaded["anywhere_internet_mode_user_opt_in"] is True


def test_proxy_requests_require_complete_hmac_and_reject_replay():
    bridge = mobile_bridge.SonuMobileBridge.__new__(mobile_bridge.SonuMobileBridge)
    bridge._lock = threading.RLock()
    bridge._cfg = {"pair_token": "SonuPair_test_token", "secret_hex": "ab" * 32}
    bridge._seen_nonces = OrderedDict()

    assert not bridge.verify_request_security(
        "SonuPair_test_token", {"CF-Connecting-IP": "203.0.113.7"}, "/api/mobile/pair"
    )
    assert bridge.verify_request_security("SonuPair_test_token", {}, "/api/mobile/pair")
    assert not bridge.verify_request_security(
        "SonuPair_test_token", {}, "/api/mobile/pair", require_hmac=True
    )
    assert not mobile_bridge._request_requires_hmac({}, "192.168.1.20")
    assert mobile_bridge._request_requires_hmac({}, "8.8.8.8")
    assert mobile_bridge._request_requires_hmac({"Origin": "https://tunnel.example"}, "127.0.0.1")

    ts = str(int(time.time()))
    nonce = "nonce-unique-01"
    path = "/api/mobile/pair"
    sig = compute_request_hmac(bridge.secret_hex, ts, nonce, path)
    headers = {
        "CF-Connecting-IP": "203.0.113.7",
        "X-Sonu-Ts": ts,
        "X-Sonu-Nonce": nonce,
        "X-Sonu-Sig": sig,
    }
    assert bridge.verify_request_security("SonuPair_test_token", headers, path)
    assert not bridge.verify_request_security("SonuPair_test_token", headers, path)
    assert not bridge.verify_request_security(
        "wrong-token", headers, path
    )


def test_cloudflared_cache_requires_pinned_sha256(tmp_path, monkeypatch):
    trusted = b"verified cloudflared payload"
    monkeypatch.setattr(cloud_tunnel, "_CLOUDFLARED_WIN_SIZE", len(trusted))
    monkeypatch.setattr(cloud_tunnel, "_CLOUDFLARED_WIN_SHA256", hashlib.sha256(trusted).hexdigest())
    cached = tmp_path / "cloudflared.exe"
    cached.write_bytes(trusted)
    assert cloud_tunnel._cloudflared_file_is_verified(cached)
    cached.write_bytes(b"untrusted payload")
    assert not cloud_tunnel._cloudflared_file_is_verified(cached)


def test_cloudflared_download_is_rejected_on_digest_mismatch(tmp_path, monkeypatch):
    monkeypatch.setattr(cloud_tunnel, "_CLOUDFLARED_WIN_SIZE", 7)
    monkeypatch.setattr(cloud_tunnel, "_CLOUDFLARED_WIN_SHA256", "0" * 64)
    monkeypatch.setattr(cloud_tunnel, "_sonu_bin_cache_dir", lambda: tmp_path)
    monkeypatch.setattr(cloud_tunnel.shutil, "which", lambda _name: None)
    monkeypatch.setattr(cloud_tunnel, "sys", SimpleNamespace(platform="win32"))

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size):
            if not hasattr(self, "done"):
                self.done = True
                return b"payload"
            return b""

    with patch.object(cloud_tunnel.urllib.request, "urlopen", return_value=Response()):
        assert cloud_tunnel.find_or_provision_cloudflared(auto_download=True) is None
    assert not (tmp_path / "cloudflared.exe").exists()
    assert not list(tmp_path.glob("*.downloading"))


def test_studio_deliverables_cannot_escape_workspace_or_domain(tmp_path):
    workspace = tmp_path / "task"
    workspace.mkdir()
    good = workspace / "preview.png"
    good.write_bytes(b"x" * 64)
    wrong_domain = workspace / "installer.exe"
    wrong_domain.write_bytes(b"y" * 64)
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"z" * 64)

    verified = validate_deliverables(
        workspace, [str(good), str(wrong_domain), str(outside)], expected_domain="image_studio"
    )
    assert verified == ["preview.png"]

    try:
        escape = workspace / "escape.png"
        escape.symlink_to(outside)
    except (OSError, NotImplementedError):
        return
    assert validate_deliverables(workspace, ["escape.png"]) == []


def test_mixed_studio_deliverables_accept_only_requested_domain_union(tmp_path):
    workspace = tmp_path / "mixed"
    workspace.mkdir()
    (workspace / "banner.png").write_bytes(b"image" * 32)
    (workspace / "POST_PREVIEW.txt").write_bytes(b"draft" * 32)
    (workspace / "installer.exe").write_bytes(b"not a studio deliverable" * 8)

    verified = validate_deliverables(
        workspace,
        ["banner.png", "POST_PREVIEW.txt", "installer.exe"],
        expected_domain="image_studio+social_draft",
    )
    assert verified == ["banner.png", "POST_PREVIEW.txt"]


def test_deliverable_fallback_scan_respects_expected_domain(tmp_path):
    workspace = tmp_path / "task"
    workspace.mkdir()
    (workspace / "app.apk").write_bytes(b"apk" * 32)
    (workspace / "preview.png").write_bytes(b"png" * 32)
    assert validate_deliverables(workspace, [], expected_domain="android_apk") == ["app.apk"]


def test_web_search_uses_existing_model_agnostic_api_key_contract(monkeypatch):
    import types
    import api_keys
    import actions.web_search as web_search

    seen = []

    class Models:
        def generate_content(self, **_kwargs):
            return types.SimpleNamespace(candidates=[types.SimpleNamespace(
                content=types.SimpleNamespace(parts=[types.SimpleNamespace(text="answer")])
            )])

    fake_google = types.ModuleType("google")
    fake_google.genai = types.SimpleNamespace(Client=lambda **_kwargs: types.SimpleNamespace(models=Models()))
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setattr(api_keys, "get_all_keys", lambda: ["test-api-key"])
    monkeypatch.setattr(api_keys, "next_key", lambda: seen.append("next") or "test-api-key")
    monkeypatch.setattr(api_keys, "mark_exhausted", lambda key: seen.append(("exhausted", key)))
    monkeypatch.setattr(web_search, "_GEMINI_SEARCH_COOLDOWN_UNTIL", 0.0)

    assert web_search._gemini_search("test query") == "answer"
    assert seen == ["next"]


def test_compare_fallback_keeps_source_citations_and_reports_no_results(monkeypatch):
    import actions.web_search as web_search

    monkeypatch.setattr(web_search, "_gemini_search", lambda _query: (_ for _ in ()).throw(RuntimeError()))
    monkeypatch.setattr(web_search, "_ddg_search", lambda *_args, **_kwargs: [{
        "title": "Source title", "snippet": "Unverified snippet", "url": "https://example.com/source"
    }])
    output = web_search._compare(["item A", "item B"], "price")
    assert "Source title" in output
    assert "Unverified snippet" in output
    assert "https://example.com/source" in output
    assert "unverified" in output.lower()

    monkeypatch.setattr(web_search, "_ddg_search", lambda *_args, **_kwargs: [])
    assert "could not be completed" in web_search._compare(["item A"], "price").lower()


def test_planner_examples_match_safety_rules_and_tool_actions():
    from agent.planner import PLANNER_PROMPT
    assert "file_controller | action: largest" in PLANNER_PROMPT
    assert '"largest"' in PLANNER_PROMPT.split("file_controller", 1)[1]
    assert "cmd_control | task:" not in PLANNER_PROMPT
    assert "open_app | app_name: notepad" in PLANNER_PROMPT


def test_android_pairing_credentials_are_keystore_encrypted_and_excluded_from_backup():
    root = Path(__file__).resolve().parent.parent
    store = (root / "mobile_app/src/ai/sonu/companion/PairingSecretStore.java").read_text(encoding="utf-8")
    activity = (root / "mobile_app/src/ai/sonu/companion/MainActivity.java").read_text(encoding="utf-8")
    service = (root / "mobile_app/src/ai/sonu/companion/SonuBridgeService.java").read_text(encoding="utf-8")
    manifest = (root / "mobile_app/AndroidManifest.xml").read_text(encoding="utf-8")
    assert '"AndroidKeyStore"' in store and 'AES/GCM/NoPadding' in store
    assert 'android:allowBackup="false"' in manifest
    assert "sonu_pairing_secrets.xml" in (root / "mobile_app/res/xml/backup_rules.xml").read_text(encoding="utf-8")
    assert "sonu_pairing_secrets.xml" in (root / "mobile_app/res/xml/data_extraction_rules.xml").read_text(encoding="utf-8")
    assert 'PairingSecretStore.put(this, "pair_token"' in activity
    assert 'PairingSecretStore.get(this, "pair_token")' in service
    assert '.putString("pair_token"' not in activity
    assert '.putString("secret_key_hex"' not in service
    assert '.putString("last_pair_raw"' not in activity


def test_mobile_app_limits_public_cleartext_urls_and_documents_residual_policy():
    root = Path(__file__).resolve().parent.parent
    policy = (root / "mobile_app/src/ai/sonu/companion/BridgeUrlPolicy.java").read_text(encoding="utf-8")
    service = (root / "mobile_app/src/ai/sonu/companion/SonuBridgeService.java").read_text(encoding="utf-8")
    config = (root / "mobile_app/res/xml/network_security_config.xml").read_text(encoding="utf-8")
    assert "isPrivateLiteralHost" in policy
    assert "BridgeUrlPolicy.isAllowed" in service
    assert 'cleartextTrafficPermitted="true"' in config
    assert "known residual" in config


def test_persistent_logger_omits_raw_console_and_tool_content(tmp_path):
    import logger

    old_out, old_err = sys.stdout, sys.stderr
    logfile = None
    try:
        logfile = logger.setup_logger(tmp_path)
        logger.log("user query = Private phrase https://example.com/?token=secret-value")
        logger.log_tool(
            "web_search", {"query": "Private phrase", "token": "secret-value"},
            result="Private result text",
        )
        logger._LOGFILE.close()
        persistent = logfile.read_text(encoding="utf-8")
        assert "Private phrase" not in persistent
        assert "Private result text" not in persistent
        assert "secret-value" not in persistent
        assert "https://example.com" not in persistent
        assert "details omitted for privacy" in persistent
    finally:
        sys.stdout, sys.stderr = old_out, old_err
        if logger._LOGFILE is not None:
            logger._LOGFILE.close()
            logger._LOGFILE = None
        logger._PRIMARY_OUT = None
        logger._PRIMARY_ERR = None
