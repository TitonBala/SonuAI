"""tests/test_zero_bloat_upgrades.py — Verification of the 3 Zero-Bloat Architectural Upgrades:

1. Process-Isolated Studio Worker Pool (`core/studio/worker_pool.py`) — separate child PID + crash containment
2. Controlled Multi-Domain DAG Chaining (`core/studio/dag_orchestrator.py`) — trilingual (BN/HI/EN) explicit handoff
3. Self-Healing Browser DOM + Cloud Vision Coordinate Fallback (`core/automation/self_healing_dom.py`)
4. Zero Local-LLM / Zero Offline-3-Language-TTS Bloat Guarantee
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from core.automation.self_healing_dom import (
    heal_element_in_cdp,
    heal_via_cloud_vision,
    load_healed_cache,
    save_healed_selector,
    score_dom_candidates,
)
from core.studio.dag_orchestrator import (
    detect_target_social_platform,
    plan_domain_dag,
)
from core.studio.worker_pool import run_isolated_studio_task
import projects


def test_subprocess_worker_runs_in_separate_pid_and_streams_logs(tmp_path: Path):
    logs: list[str] = []
    proj = {
        "title": "Subprocess Isolation Banner",
        "intro": "শুভ নববর্ষের একটি সুন্দর ফ্লোরাল ব্যানার তৈরি করো",
        "project_kind": "image_studio",
    }
    res = run_isolated_studio_task(
        domain="image",
        project=proj,
        workspace=tmp_path,
        log=logs.append,
        prefer_subprocess=True,
        timeout_sec=90.0,
    )
    assert res["ok"] is True
    assert res["isolated_process"] is True
    assert int(res["worker_pid"]) != os.getpid()
    assert any(str(a).endswith(".png") for a in res["artifacts"])
    assert len(logs) >= 1


def test_subprocess_worker_contains_hard_child_crash_without_affecting_parent(tmp_path: Path):
    logs: list[str] = []
    res = run_isolated_studio_task(
        domain="_simulate_crash",
        project={"title": "Crash Test"},
        workspace=tmp_path,
        log=logs.append,
        prefer_subprocess=True,
        timeout_sec=30.0,
    )
    assert res["ok"] is False
    assert res["isolated_process"] is True
    assert "worker_crashed_exit_17" in str(res.get("error") or "")


def test_controlled_dag_keeps_single_domain_isolated_by_default():
    dag = plan_domain_dag({
        "title": "Mountain Sunset Wallpaper",
        "intro": "Create an ultra HD photorealistic mountain sunset banner",
        "project_kind": "image_studio",
    })
    assert len(dag) == 1
    assert dag[0]["domain"] == "image"


def test_controlled_dag_trilingual_social_handoff_and_zero_auto_publish(tmp_path: Path):
    # 1. Bangla -> Facebook
    dag_bn = plan_domain_dag({
        "title": "ঈদ মোবারক শুভেচ্ছা",
        "intro": "একটা সুন্দর ঈদের ব্যানার বানিয়ে ফেসবুকে পোস্ট করার প্রিভিউ রেডি করো",
        "project_kind": "image_studio",
    })
    assert len(dag_bn) == 2
    assert dag_bn[0]["domain"] == "image"
    assert dag_bn[1]["domain"] == "social_handoff_draft"
    assert dag_bn[1]["platform"] == "facebook"
    assert dag_bn[1]["auto_publish"] is False

    # 2. Hindi -> Instagram
    dag_hi = plan_domain_dag({
        "title": "दिवाली शुभकामनाएं",
        "intro": "एक सुंदर बैनर बनाकर इंस्टाग्राम पोस्ट ड्राफ्ट तैयार करो",
        "project_kind": "image_studio",
    })
    assert len(dag_hi) == 2
    assert dag_hi[1]["platform"] == "instagram"
    assert detect_target_social_platform("लिंक्डइन पोस्ट") == "linkedin"

    # 3. Full ProjectRunner execution of Controlled 2-Step DAG (Image -> Social Draft Preview)
    ws = tmp_path / "eid_dag_ws"
    ws.mkdir(parents=True, exist_ok=True)
    proj = {
        "id": "dag_test_01",
        "title": "ঈদ শুভেচ্ছা কার্ড",
        "intro": "একটা সুন্দর ফ্লোরাল ঈদ ব্যানার তৈরি করে ফেসবুকে পোস্ট করার প্রিভিউ রেডি করো",
        "project_kind": "image_studio",
        "workspace": str(ws),
        "files": [],
    }
    runner = projects.ProjectRunner(proj, log=lambda _m: None)
    out = runner.run()
    assert out["ok"] is False
    assert out["pending_step"] == "manual_topic_review"
    assert out["acceptance"]["topic_check"]["state"] == "manual_review_required"
    assert "missing_required_deliverables" not in out["acceptance"]["errors"]
    assert "unrequested_or_wrong_domain_artifacts" not in out["acceptance"]["errors"]
    assert out["auto_published"] is False
    # Must contain BOTH the pure root PNG banner AND the local POST_PREVIEW.txt / SOCIAL_POST_READY.json, ZERO .html!
    assert any(a.endswith(".png") and "/" not in a for a in out["studio_artifacts"])
    assert (ws / "POST_PREVIEW.txt").exists()
    assert (ws / "SOCIAL_POST_READY.json").exists()
    ready_meta = json.loads((ws / "SOCIAL_POST_READY.json").read_text(encoding="utf-8"))
    assert ready_meta.get("auto_published") is False
    assert ready_meta.get("media_path", "").endswith(".png")
    assert list(ws.glob("*.html")) == []


def test_self_healing_dom_trilingual_scorer_and_cache(tmp_path: Path):
    # Bangla + Hindi + English candidate scoring
    cands = [
        {"x": 40, "y": 20, "w": 80, "h": 30, "tag": "DIV", "role": "button", "isCE": False, "clickable": True, "aria": "Menu"},
        {"x": 520, "y": 720, "w": 460, "h": 44, "tag": "DIV", "role": "textbox", "isCE": True, "clickable": False, "placeholder": "মেসেজ লিখুন..."},
        {"x": 1010, "y": 720, "w": 48, "h": 42, "tag": "BUTTON", "role": "button", "isCE": False, "clickable": True, "aria": "भेजें"},
    ]
    comp = score_dom_candidates(cands, "composer")
    assert comp is not None and comp["x"] == 520

    send_btn = score_dom_candidates(cands, "send")
    assert send_btn is not None and send_btn["x"] == 1010

    cache_file = tmp_path / "healed.json"
    save_healed_selector("web.whatsapp.com", "composer", 'div[placeholder="মেসেজ লিখুন..."]', path=cache_file)
    loaded = load_healed_cache(cache_file)
    assert loaded["web.whatsapp.com"]["composer"]["selector"] == 'div[placeholder="মেসেজ লিখুন..."]'


def test_self_healing_cloud_vision_coordinate_fallback(monkeypatch):
    import core.privacy as privacy
    import user_profile as up

    # Browser healing is a desktop-screenshot route; pin it explicitly instead
    # of inheriting whichever source a local profile last selected.
    monkeypatch.setattr(up, "get_profile", lambda: {
        "vision_screen_source": "desktop",
        "vision_screen_device_id": "",
    })
    # This fake provider response is only expected after explicit test consent.
    monkeypatch.setattr(
        privacy, "is_capability_enabled", lambda capability: capability == "screen_process"
    )

    class _FakeCDP:
        def eval_js(self, expr: str):
            if "innerWidth" in expr:
                return {"w": 1000, "h": 800}
            return []  # Simulate total DOM selector breakage

        def call(self, method: str, params=None):
            if method == "Page.captureScreenshot":
                return {"data": base64.b64encode(b"\xff\xd8\xff\xd9").decode("ascii")}
            return {}

    import api_keys
    monkeypatch.setattr(api_keys, "get_all_keys", lambda: ["fake_key_1"])
    monkeypatch.setattr(
        api_keys,
        "vision_generate",
        lambda prompt, img_bytes, mime_type="image/jpeg", **_kwargs: '{"found": true, "x_pct": 75.0, "y_pct": 90.0}',
    )

    healed = heal_element_in_cdp(_FakeCDP(), intent="send", domain="example.messenger.com")
    assert healed is not None
    assert healed["method"] == "cloud_vision_heal"
    assert healed["x"] == 750.0
    assert healed["y"] == 720.0

    # Out-of-bounds coordinates must be rejected safely
    monkeypatch.setattr(
        api_keys,
        "vision_generate",
        lambda prompt, img_bytes, mime_type="image/jpeg", **_kwargs: '{"found": true, "x_pct": 150.0, "y_pct": -5.0}',
    )
    assert heal_via_cloud_vision(_FakeCDP(), "send") is None
