from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.mobile.payment_app_policy import (
    PAYMENT_APP_BLOCK_MESSAGE,
    PAYMENT_APP_PACKAGES,
    _FINANCE_WORDS,
    _PAYMENT_BRAND_TOKENS,
    filter_mobile_payment_apps,
    is_mobile_payment_app,
)

ROOT = Path(__file__).resolve().parents[1]


def test_payment_policy_covers_known_wallets_categories_and_localized_names():
    blocked = (
        ("com.bKash.customerapp", "bKash"),
        ("com.konasl.nagad", "Nagad"),
        ("com.dbbl.mbs.apps.main", "Rocket"),
        ("bd.com.upay.customer", "upay"),
        ("net.one97.paytm", "Paytm"),
        ("com.phonepe.app", "PhonePe"),
        ("com.paypal.android.p2pmobile", "PayPal"),
        ("com.example.mypay.app", "MyPay"),
        ("com.example.esewa", "eSewa"),
        ("com.example.firstbank.mobile", "FirstBank"),
        ("com.example.anything", "Easypaisa"),
        ("com.example.anything", "JazzCash"),
        ("com.example.anything", "বিকাশ"),
        ("com.example.anything", "Mobile Wallet"),
    )
    for package, name in blocked:
        assert is_mobile_payment_app(package, name, ""), (package, name)
    assert is_mobile_payment_app("com.example.newbank.client", "Example", "finance")
    assert is_mobile_payment_app("com.example.newbank.client", "", "CATEGORY_FINANCE")

    # Heuristics must not block ordinary apps just because their prose contains "pay"
    # or because a payment-brand word overlaps an unrelated product name.
    assert not is_mobile_payment_app("com.daraz.android", "Daraz Shopping", "shopping")
    assert not is_mobile_payment_app("com.whatsapp", "WhatsApp Messenger", "social")
    assert not is_mobile_payment_app("com.rocket.league", "Rocket League", "game")
    assert not is_mobile_payment_app("com.example.rocket.launcher", "Rocket Launcher", "game")
    assert not is_mobile_payment_app("com.example.display", "Display settings", "productivity")


def test_filter_removes_payment_apps_and_finance_category():
    apps = [
        {"name": "bKash", "package": "com.bKash.customerapp"},
        {"name": "Nagad", "package": "com.konasl.nagad"},
        {"name": "Online banking", "package": "com.example.financial.client"},
        {"name": "Store", "package": "com.example.store", "category": "finance"},
        {"name": "Daraz", "package": "com.daraz.android", "category": "shopping"},
        None,
    ]
    assert filter_mobile_payment_apps(apps) == [apps[4]]
    assert "com.bkash.customerapp" in PAYMENT_APP_PACKAGES
    assert "com.konasl.nagad" in PAYMENT_APP_PACKAGES


def test_installed_app_sync_filters_and_erases_stale_payment_records(tmp_path, monkeypatch):
    import core.mobile.mobile_memory_ingestor as ingestor

    monkeypatch.setattr(ingestor, "_memory_consent_enabled", lambda: True)
    incoming = [
        {"name": "bKash", "package": "com.bKash.customerapp"},
        {"name": "Nagad", "package": "com.konasl.nagad"},
        {"name": "Rocket", "package": "com.dbbl.mbs.apps.main"},
        {"name": "Other Wallet", "package": "com.example.other", "category": "finance"},
        {"name": "Daraz", "package": "com.daraz.android", "category": "shopping"},
    ]

    assert ingestor.sync_mobile_installed_apps(incoming, "test phone", base_dir=tmp_path) == 1
    state_path = tmp_path / "memory" / "mobile_calibration.json"
    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert [app["package"] for app in saved["installed_apps"]] == ["com.daraz.android"]
    assert ingestor.resolve_calibrated_mobile_app("bKash", base_dir=tmp_path) is None
    assert ingestor.resolve_calibrated_mobile_app("com.konasl.nagad", base_dir=tmp_path) is None
    assert ingestor.resolve_calibrated_mobile_app("Daraz", base_dir=tmp_path)["package"] == "com.daraz.android"

    # An empty filtered result is still persisted so old payment records cannot remain discoverable.
    assert ingestor.sync_mobile_installed_apps([], "test phone", base_dir=tmp_path) == 0
    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert saved["installed_apps"] == []


def test_legacy_payment_records_are_never_resolved_or_prompted(tmp_path, monkeypatch):
    import core.mobile.mobile_memory_ingestor as ingestor

    monkeypatch.setattr(ingestor, "_memory_consent_enabled", lambda: True)
    state_path = tmp_path / "memory" / "mobile_calibration.json"
    state_path.parent.mkdir(parents=True)
    state_path.write_text(json.dumps({
        "schema_version": 1,
        "device_name": "test phone",
        "installed_apps": [
            {"name": "Nagad", "package": "com.konasl.nagad", "compact": "nagad"},
            {"name": "bKash", "package": "com.bKash.customerapp", "compact": "bkash"},
            {"name": "Daraz", "package": "com.daraz.android", "compact": "daraz"},
        ],
        "recent_observations": [],
    }), encoding="utf-8")

    assert ingestor.resolve_calibrated_mobile_app("Nagad", base_dir=tmp_path) is None
    prompt = ingestor.format_mobile_memory_for_prompt(base_dir=tmp_path)
    assert "Daraz" in prompt
    assert "Nagad" not in prompt
    assert "bKash" not in prompt


def test_direct_launch_and_app_search_are_rejected_before_mobile_connection(monkeypatch):
    import actions.mobile_control as mobile_control_module

    def no_connection_must_be_started(*_args, **_kwargs):
        pytest.fail("blocked payment-app requests must not connect to the mobile bridge")

    monkeypatch.setattr(mobile_control_module, "get_mobile_bridge", no_connection_must_be_started)
    cases = (
        {"action": "open_app", "app_name": "bKash"},
        {"action": "open_app", "package": "com.konasl.nagad"},
        {"action": "open_app", "app_name": "Rocket"},
        {"action": "search_in_app", "app_name": "Paytm", "query": "balance"},
        {"action": "send_message", "app_name": "Mobile Wallet", "text": "pay"},
        {"action": "open_app", "app_name": "Example", "candidates": ["com.dbbl.mbs.apps.main"]},
    )
    for params in cases:
        assert mobile_control_module.mobile_control(params) == PAYMENT_APP_BLOCK_MESSAGE

    with pytest.raises(ValueError, match="Mobile-payment"):
        mobile_control_module.resolve_android_package("বিকাশ")
    with pytest.raises(ValueError, match="Mobile-payment"):
        mobile_control_module.resolve_android_package("com.konasl.nagad")


def test_adb_package_parser_and_shell_fail_closed_for_payment_or_unknown_foreground():
    from core.mobile.adb_controller import SonuAdbController

    controller = SonuAdbController.__new__(SonuAdbController)
    controller._shell = lambda *_args, **_kwargs: (
        True,
        "topResumedActivity=ActivityRecord{abc u0 com.konasl.nagad/.MainActivity t10}",
    )
    assert controller.get_foreground_package() == "com.konasl.nagad"
    assert controller._payment_safety_check()[0] is False

    controller._shell = lambda *_args, **_kwargs: (False, "ADB query failed")
    assert controller.get_foreground_package() is None
    safe, reason = controller._payment_safety_check()
    assert not safe and "could not verify" in reason.lower()

    commands = []
    safety_calls = []
    controller._shell = SonuAdbController._shell.__get__(controller, SonuAdbController)

    def fail_closed(**kwargs):
        safety_calls.append(kwargs)
        return False, "foreground app not verified"

    controller._payment_safety_check = fail_closed
    controller.ensure_connected = lambda phone_ip="": "serial"
    controller._run_adb = lambda args, **_kwargs: commands.append(args) or (True, "executed")
    ok, message = controller._shell("input tap 10 10")
    assert not ok and "not verified" in message
    ok, message = controller._shell("cat /sdcard/sonu_ui.xml")
    assert not ok and "not verified" in message
    controller._shell("monkey -p com.konasl.nagad -c android.intent.category.LAUNCHER 1")
    controller._shell("am start -n com.bkash.customerapp/.MainActivity")
    assert any(call.get("target_package") == "com.konasl.nagad" for call in safety_calls)
    assert any(call.get("target_package") == "com.bkash.customerapp" for call in safety_calls)
    assert commands == []

    ok, message = controller.open_package(["com.bKash.customerapp"])
    assert not ok and PAYMENT_APP_BLOCK_MESSAGE == message
    assert commands == []


def test_android_companion_filters_discovery_and_guards_remote_ui_operations():
    manifest = (ROOT / "mobile_app" / "AndroidManifest.xml").read_text(encoding="utf-8")
    service = (ROOT / "mobile_app/src/ai/sonu/companion/SonuBridgeService.java").read_text(encoding="utf-8")
    safety = (ROOT / "mobile_app/src/ai/sonu/companion/MobileAppSafety.java").read_text(encoding="utf-8")
    activity = (ROOT / "mobile_app/src/ai/sonu/companion/MainActivity.java").read_text(encoding="utf-8")

    assert "android.permission.PACKAGE_USAGE_STATS" in manifest
    assert 'android:name="com.bKash.customerapp"' not in manifest
    assert 'android:name="com.konasl.nagad"' not in manifest
    assert "MobileAppSafety.isPaymentApp(pkg, name, category)" in service
    assert "paymentSafetyBlockReason(action, params)" in service
    assert "MobileAppSafety.currentForegroundPackage(this)" in service
    assert "intentTargetsPaymentApp(intent)" in service
    assert "isPaymentResolveInfo(candidate)" in service
    assert "Only HTTP and HTTPS links can be opened remotely." in service
    assert "MobileAppSafety.CATEGORY_FINANCE" not in service  # category handled by the shared Java policy
    assert "ApplicationInfo.CATEGORY_FINANCE" not in safety
    assert "Android's ApplicationInfo categories do not include a finance category" in safety
    assert "UsageStatsManager" in safety and "hasUsageAccess" in safety
    assert "resumedPackages.size() == 1" in safety
    assert "foregroundCacheAtMs" not in safety  # protected actions query fresh foreground state
    assert "MobileAppSafety.isPaymentApp(rPkg, paymentLabel, candidateCategory)" in service
    assert "Sync Eligible Installed Apps (Payment Apps Excluded)" in activity
    assert "MobileAppSafety.isPaymentApp(pkg, label" in activity
    assert "Payment and financial apps are blocked" in activity

    for package in PAYMENT_APP_PACKAGES:
        assert f'"{package}"' in safety.lower()
    for marker in _FINANCE_WORDS | _PAYMENT_BRAND_TOKENS:
        assert f'"{marker.lower()}"' in safety.lower()
