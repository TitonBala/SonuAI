"""Camera index single-source: profile pin is authoritative.

Regression coverage for the dual-store bug where api_keys.json and the
profile disagreed and the webcam could be blocked.
"""

import types

import actions.screen_processor as sp
import core.vision.camera_broker as broker
import user_profile as up


def test_broker_saves_profile_first_and_cfg_mirror(tmp_path, monkeypatch):
    fake_profile: dict = {}
    monkeypatch.setattr(up, "get_profile", lambda: dict(fake_profile))
    monkeypatch.setattr(up, "save_profile", lambda patch: fake_profile.update(patch))

    cfg_store: dict = {}
    monkeypatch.setattr(broker, "_api_cfg_path", lambda: tmp_path / "api_keys.json")
    monkeypatch.setattr(
        "core.security.keyring.load_json", lambda p: dict(cfg_store)
    )
    monkeypatch.setattr(
        "core.security.keyring.save_json",
        lambda p, cfg: cfg_store.update(cfg),
    )

    broker.save_camera_index(2)
    assert fake_profile.get("vision_camera_index") == 2
    assert broker.load_saved_camera_index() == 2

    # Legacy mirror still works when the profile pin is absent.
    fake_profile.clear()
    assert broker.load_saved_camera_index() == 2


def test_screen_processor_prefers_broker_over_autodetect(monkeypatch):
    monkeypatch.setattr(
        "core.vision.camera_broker.load_saved_camera_index", lambda: 3
    )

    def _boom(*a, **k):
        raise AssertionError("camera autodetect must not run when a pin exists")

    monkeypatch.setattr(sp, "cv2", types.SimpleNamespace(VideoCapture=_boom), raising=False)
    assert sp._get_camera_index() == 3
