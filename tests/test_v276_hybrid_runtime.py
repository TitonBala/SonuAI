"""Focused coverage for V2.7.6 hardware-aware hybrid runtime changes."""
from __future__ import annotations

import asyncio
import sys
import time
import types
from types import SimpleNamespace

import pytest

import api_keys
import providers
from vision.camera_manager import CameraConfig, CameraManager, FramePacket
from vision.object_detector import DetectorConfig, ObjectDetector
from vision.runtime import HardwareSnapshot, PerformanceMeter, RuntimeConfig
from vision.vision_events import VisionEvent
from vision.vision_pipeline import VisionPipeline


class CountingDetector:
    def __init__(self, fail: bool = False, after_detect=None):
        self.calls = 0
        self.fail = fail
        self.after_detect = after_detect

    def detect(self, frame, timestamp):
        self.calls += 1
        if self.fail:
            raise ValueError("frame contents must not leak into diagnostics")
        if self.after_detect:
            self.after_detect()
        return [VisionEvent(type="object_detected", label="chair", timestamp=timestamp)]


def _snapshot(*, ram_available=4 * 1024**3, vram_free=None, device="cpu"):
    return HardwareSnapshot(
        logical_cpu_count=8,
        ram_total_bytes=8 * 1024**3,
        ram_available_bytes=ram_available,
        gpu_adapters=("Test GPU",) if device != "cpu" else (),
        onnx_providers=("CPUExecutionProvider",),
        selected_device=device,
        nvidia_vram_free_bytes=vram_free,
    )


def test_runtime_config_clamps_limits_and_selects_conservative_auto_profile():
    config = RuntimeConfig(
        device="nonsense", max_fps=999, detection_interval=0,
        max_concurrent_inferences=8, cache_max_entries=500,
        cache_ttl_seconds=-1, cache_enabled="false",
    )
    assert config.device == "auto"
    assert config.max_fps == 120
    assert config.detection_interval == 1
    assert config.max_concurrent_inferences == 1
    assert config.cache_max_entries == 64
    assert config.cache_ttl_seconds == 0
    assert config.cache_enabled is False

    assert RuntimeConfig.for_hardware("auto", snapshot=_snapshot()).profile == "balanced"
    low = RuntimeConfig.for_hardware(
        "auto", snapshot=_snapshot(ram_available=512 * 1024**2)
    )
    assert low.profile == "low_power"
    assert low.max_fps == 10
    assert low.detection_interval == 3
    # Performance remains explicit opt-in, not the automatic recommendation.
    assert RuntimeConfig.for_hardware("performance", snapshot=_snapshot()).profile == "performance"


def test_performance_meter_reports_bounded_latency_samples():
    meter = PerformanceMeter(sample_limit=3)
    meter.tick(4.0)
    meter.tick(8.0)
    meter.tick(12.0)
    meter.tick(100.0)
    snapshot = meter.snapshot()
    assert snapshot["frames"] == 4
    assert snapshot["latency_samples"] == 3
    assert snapshot["latency_average_ms"] == pytest.approx(40.0)
    assert snapshot["latency_p95_ms"] == 100.0


def test_pipeline_requires_source_consent_and_does_not_retain_frames(monkeypatch):
    detector = CountingDetector()
    pipeline = VisionPipeline(detector=detector)
    monkeypatch.setattr("core.privacy.is_frame_source_enabled", lambda _source: False)
    result = pipeline.process(FramePacket(b"private frame", 1, time.time(), source="camera"))
    assert result.skipped_reason == "waiting_permission"
    assert detector.calls == 0
    assert pipeline.status()["state"] == "waiting_permission"
    assert not hasattr(pipeline, "last_frame")
    assert "private frame" not in repr(pipeline.status())


def test_pipeline_rechecks_consent_after_local_inference_before_publication(monkeypatch):
    consent = {"enabled": True}
    published = []
    detector = CountingDetector(after_detect=lambda: consent.update(enabled=False))
    pipeline = VisionPipeline(detector=detector, on_event=published.append)
    monkeypatch.setattr(
        "core.privacy.is_frame_source_enabled",
        lambda _source: consent["enabled"],
    )
    result = pipeline.process(FramePacket(b"revoked during inference", 1, time.time(), source="camera"))
    assert detector.calls == 1
    assert result.skipped_reason == "waiting_permission"
    assert result.events == []
    assert published == []
    assert pipeline.status()["state"] == "waiting_permission"


def test_pipeline_short_cache_is_consent_aware_bounded_and_never_replays_side_effects(monkeypatch):
    detector = CountingDetector()
    received = []
    runtime = RuntimeConfig(max_fps=120, cache_ttl_seconds=10, cache_max_entries=2)
    pipeline = VisionPipeline(detector=detector, on_event=received.append, runtime_config=runtime)
    monkeypatch.setattr("core.privacy.is_frame_source_enabled", lambda _source: True)

    first_ts = time.time()
    first = pipeline.process(FramePacket(b"same camera bytes", 1, first_ts, source="camera"))
    second_ts = time.time()
    second = pipeline.process(FramePacket(b"same camera bytes", 2, second_ts, source="camera"))

    assert not first.cache_hit
    assert first.events[0].source == "camera"
    assert second.cache_hit
    assert second.events[0].timestamp == second_ts
    assert detector.calls == 1
    assert len(received) == 1
    assert pipeline.status()["cache_hits"] == 1


def test_pipeline_obeys_frame_age_and_profile_interval(monkeypatch):
    detector = CountingDetector()
    config = RuntimeConfig(
        max_fps=120, detection_interval=2, max_frame_age_seconds=2,
        cache_enabled=False,
    )
    pipeline = VisionPipeline(detector=detector, runtime_config=config)
    monkeypatch.setattr("core.privacy.is_frame_source_enabled", lambda _source: True)

    stale = pipeline.process(FramePacket(b"old", 1, time.time() - 10, source="screen"))
    assert stale.skipped_reason == "stale_frame"
    assert detector.calls == 0

    now = time.time()
    first = pipeline.process(FramePacket(b"frame one", 2, now, source="screen"))
    time.sleep(0.01)
    second = pipeline.process(FramePacket(b"frame two", 3, time.time(), source="screen"))
    assert first.skipped_reason is None
    assert second.skipped_reason == "detection_interval"
    assert detector.calls == 1


def test_pipeline_processor_error_is_redacted_and_other_status_is_stable():
    detector = CountingDetector(fail=True)
    pipeline = VisionPipeline(detector=detector, runtime_config=RuntimeConfig(cache_enabled=False))
    result = pipeline.process(FramePacket("user image", 1, time.time(), source="user_image"))
    assert result.errors == (("detector", "ValueError"),)
    status = pipeline.status()
    assert status["state"] == "error"
    assert status["modules"]["detector"]["state"] == "error"
    assert "private frame" not in repr(status)
    assert "frame contents must not leak" not in repr(status)


def test_object_detector_reuses_shared_onnx_provider_owner(tmp_path, monkeypatch):
    model_path = tmp_path / "detector.onnx"
    model_path.write_bytes(b"test model placeholder")

    class FakeSession:
        def get_inputs(self):
            return [SimpleNamespace(name="images")]

        def get_modelmeta(self):
            return SimpleNamespace(custom_metadata_map={})

        def get_providers(self):
            return ["DmlExecutionProvider", "CPUExecutionProvider"]

    class FakeOrt(types.ModuleType):
        @staticmethod
        def InferenceSession(_path, providers=None, **_kwargs):
            assert providers == ["DmlExecutionProvider", "CPUExecutionProvider"]
            return FakeSession()

    monkeypatch.setitem(sys.modules, "onnxruntime", FakeOrt("onnxruntime"))
    monkeypatch.setattr(
        "core.device.hardware.provider_chain",
        lambda: ["DmlExecutionProvider", "CPUExecutionProvider"],
    )
    detector = ObjectDetector(DetectorConfig(model_path=model_path))
    assert detector.load() is True
    status = detector.status()
    assert status["state"] == "ready"
    assert status["active_provider"] == "DmlExecutionProvider"


def test_shared_ort_session_honors_explicit_cpu_preference(monkeypatch):
    calls = []

    class FakeOrt(types.ModuleType):
        @staticmethod
        def InferenceSession(_path, providers=None, **_kwargs):
            calls.append(list(providers or []))
            return object()

    monkeypatch.setitem(sys.modules, "onnxruntime", FakeOrt("onnxruntime"))
    monkeypatch.setattr(
        "core.device.hardware.provider_chain",
        lambda: ["DmlExecutionProvider", "CPUExecutionProvider"],
    )
    from core.device.hardware import create_ort_session

    create_ort_session("model.onnx", preferred="cpu")
    assert calls == [["CPUExecutionProvider"]]


def test_camera_manager_fails_closed_without_camera_consent(monkeypatch):
    manager = CameraManager()
    monkeypatch.setattr(manager, "_camera_consent_enabled", lambda: False)
    assert manager.start() is False
    assert not manager.is_running
    assert manager.latest() is None
    assert manager.status()["state"] == "waiting_permission"


def test_camera_and_runtime_limits_are_bounded():
    camera = CameraConfig(index=-2, width=20_000, height=30, fps=500)
    assert (camera.index, camera.width, camera.height, camera.fps) == (0, 3840, 120, 60)
    status = VisionPipeline().status()
    assert status["state"] == "disabled"
    assert status["runtime_limits"]["max_concurrent_inferences"] == 1
    missing_model = VisionPipeline(detector=ObjectDetector()).status()
    assert missing_model["modules"]["detector"]["state"] == "model_missing"
    assert missing_model["state"] == "degraded"


def test_provider_usage_metadata_separates_actual_and_estimated_tokens():
    providers.reset_stats()
    providers._record_stats(
        {"usage": {"total_tokens": 37}}, chars=400,
        provider="groq", kind="plan", model="remote-model-a",
    )
    providers._record_stats(
        {}, chars=20, provider="google", kind="vision", model="remote-model-b",
    )
    stats = providers.get_stats()
    assert stats["calls"] == 2
    assert stats["tokens"] == 42
    assert stats["estimated_tokens"] == 5
    assert stats["by_provider"]["groq"]["tokens"] == 37
    assert stats["by_kind"]["vision"]["estimated_tokens"] == 5
    assert stats["by_model"]["remote-model-a"]["calls"] == 1
    stats["by_provider"]["groq"]["calls"] = 999
    assert providers.get_stats()["by_provider"]["groq"]["calls"] == 1
    assert "frame contents" not in repr(providers.get_stats())


def test_api_key_usage_helper_records_provider_model_and_workload():
    providers.reset_stats()
    api_keys._record_provider_usage(
        {"usage": {"total_tokens": 19}},
        provider="groq", kind="vision", model="remote-vision-model", chars=200,
    )
    stats = providers.get_stats()
    assert stats["calls"] == 1
    assert stats["tokens"] == 19
    assert stats["estimated_tokens"] == 0
    assert stats["by_kind"]["vision"]["calls"] == 1
    assert stats["by_model"]["remote-vision-model"]["tokens"] == 19


def test_sync_google_retry_usage_is_recorded_once_without_network(monkeypatch):
    providers.reset_stats()

    class FakeModels:
        def generate_content(self, **_kwargs):
            return SimpleNamespace(
                text="remote result",
                usage_metadata=SimpleNamespace(total_token_count=23),
            )

    fake_client = SimpleNamespace(models=FakeModels())
    fake_genai = SimpleNamespace(Client=lambda **_kwargs: fake_client)
    monkeypatch.setitem(sys.modules, "google", types.ModuleType("google"))
    monkeypatch.setattr(sys.modules["google"], "genai", fake_genai, raising=False)
    monkeypatch.setattr(api_keys, "get_all_keys", lambda: ["AIza-test-only"])
    monkeypatch.setattr(api_keys, "_config_has_tools", lambda _config: False)
    monkeypatch.setattr(api_keys, "_expand_model_chain", lambda *_args, **_kwargs: ["test-model"])
    monkeypatch.setattr(api_keys, "_is_model_cooling", lambda *_args: False)

    result = api_keys.generate_with_retry("test-model", "prompt must not be retained")
    assert result.text == "remote result"
    stats = providers.get_stats()
    assert stats["calls"] == 1
    assert stats["tokens"] == 23
    assert stats["by_provider"]["google"]["calls"] == 1
    assert stats["by_kind"]["other"]["calls"] == 1
    assert "prompt must not be retained" not in repr(stats)


def test_async_google_retry_records_usage_once_without_network(monkeypatch):
    providers.reset_stats()

    class FakeAsyncModels:
        async def generate_content(self, **_kwargs):
            return SimpleNamespace(
                text="async result",
                usage_metadata=SimpleNamespace(total_token_count=11),
            )

    fake_client = SimpleNamespace(aio=SimpleNamespace(models=FakeAsyncModels()))
    fake_genai = SimpleNamespace(Client=lambda **_kwargs: fake_client)
    monkeypatch.setitem(sys.modules, "google", types.ModuleType("google"))
    monkeypatch.setattr(sys.modules["google"], "genai", fake_genai, raising=False)
    monkeypatch.setattr(api_keys, "get_all_keys", lambda: ["AIza-test-only"])
    monkeypatch.setattr(api_keys, "_config_has_tools", lambda _config: False)
    monkeypatch.setattr(api_keys, "_expand_model_chain", lambda *_args, **_kwargs: ["test-model"])
    monkeypatch.setattr(api_keys, "_is_model_cooling", lambda *_args: False)

    result = asyncio.run(api_keys.aio_generate("test-model", "private prompt"))
    assert result.text == "async result"
    assert providers.get_stats()["calls"] == 1
    assert providers.get_stats()["tokens"] == 11


def test_vision_retry_requires_cloud_and_source_consent_then_counts_usage(monkeypatch):
    providers.reset_stats()

    class FakeModels:
        def generate_content(self, **_kwargs):
            return SimpleNamespace(
                text="cloud vision response",
                usage_metadata=SimpleNamespace(total_token_count=31),
            )

    fake_client = SimpleNamespace(models=FakeModels())
    fake_genai = SimpleNamespace(Client=lambda **_kwargs: fake_client)
    monkeypatch.setitem(sys.modules, "google", types.ModuleType("google"))
    monkeypatch.setattr(sys.modules["google"], "genai", fake_genai, raising=False)
    monkeypatch.setattr(api_keys, "_require_visual_source_consent", lambda _source=None, **_kwargs: None)
    monkeypatch.setattr(api_keys, "get_all_keys", lambda: ["AIza-test-only"])
    monkeypatch.setattr(api_keys, "_expand_vision_model_chain", lambda *_args: ["vision-model"])
    monkeypatch.setattr(api_keys, "_is_model_cooling", lambda *_args: False)

    result = api_keys.vision_generate("vision-model", ["image payload"], source="camera")
    assert result.text == "cloud vision response"
    stats = providers.get_stats()
    assert stats["calls"] == 1
    assert stats["by_provider"]["google"]["calls"] == 1
    assert stats["by_kind"]["vision"]["calls"] == 1


def test_failed_vision_permission_gate_never_reaches_provider(monkeypatch):
    providers.reset_stats()
    monkeypatch.setattr(
        api_keys, "_require_visual_source_consent",
        lambda _source=None, **_kwargs: (_ for _ in ()).throw(PermissionError("consent required")),
    )
    with pytest.raises(PermissionError):
        api_keys.vision_generate("vision-model", ["private image"], source="camera")
    assert providers.get_stats()["calls"] == 0
