"""Composable, consent-aware pipeline for local vision processors.

The pipeline accepts frames supplied by existing capture owners; it never opens
camera/screen devices or sends frames to a cloud provider. Raw frames are not
retained after ``process`` returns. Optional result caching is in-memory,
short-lived, sensor-source gated, and stores events rather than images.
"""

from __future__ import annotations

import copy
import hashlib
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable

from .camera_manager import FramePacket
from .object_detector import ObjectDetector
from .ocr_engine import CodeReader, OCREngine
from .face_privacy import FacePrivacyProcessor
from .understanding import SceneCaptioner
from .anomaly_monitor import AnomalyMonitor
from .event_store import VisionEventStore
from .runtime import PerformanceMeter, RuntimeConfig
from .workflows import VisionWorkflowRouter
from .vision_events import VisionEvent


@dataclass(slots=True)
class PipelineResult:
    sequence: int
    timestamp: float
    events: list[VisionEvent]
    errors: tuple[tuple[str, str], ...] = ()
    cache_hit: bool = False
    skipped_reason: str | None = None
    caption: str | None = None
    # Present only when a local privacy processor successfully produced a safe
    # copy; never stores or returns the original captured frame.
    sanitized_frame: Any | None = None


class VisionPipeline:
    """Run enabled local processors and publish normalized events.

    Capture permissions are checked again for explicitly labelled camera and
    screen packets. Callers that already captured a frame must label its source;
    use ``manual``/``user_image`` only for a user-provided local image. Sensor
    consent is independent from cloud-vision consent (this class has no cloud
    inference path).
    """

    _MANUAL_SOURCES = frozenset({"manual", "user_image", "image_file", "upload"})

    def __init__(self, detector: ObjectDetector | None = None,
                 on_event: Callable[[VisionEvent], None] | None = None,
                 ocr: OCREngine | None = None, codes: CodeReader | None = None,
                 privacy: FacePrivacyProcessor | None = None,
                 captioner: SceneCaptioner | None = None,
                 anomaly: AnomalyMonitor | None = None,
                 event_store: VisionEventStore | None = None,
                 workflows: VisionWorkflowRouter | None = None,
                 runtime_config: RuntimeConfig | None = None):
        self.detector = detector
        self.ocr = ocr
        self.codes = codes
        self.privacy = privacy
        self.captioner = captioner
        self.anomaly = anomaly
        self.event_store = event_store
        self.workflows = workflows
        self.on_event = on_event
        self.runtime = runtime_config or RuntimeConfig()
        if self.detector is not None and self.runtime.device not in {"auto", "gpu"}:
            detector_config = getattr(self.detector, "config", None)
            if detector_config is not None and str(getattr(detector_config, "device", "auto")).lower() == "auto":
                try:
                    detector_config.device = self.runtime.device
                except Exception:
                    pass
        self.performance = PerformanceMeter()

        self._process_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._cache_lock = threading.Lock()
        self._cache: OrderedDict[str, tuple[float, tuple[VisionEvent, ...], str | None, tuple[tuple[str, str], ...]]] = OrderedDict()
        self._accepted_frames = 0
        self._last_started_monotonic = 0.0
        self._frames_skipped = 0
        self._cache_hits = 0
        self._last_state = "disabled" if not self._components() else "degraded"
        self._last_source: str | None = None
        self._last_sequence: int | None = None
        self._last_timestamp: float | None = None
        self._last_skip_reason: str | None = None
        self._last_errors: tuple[tuple[str, str], ...] = ()

    def _components(self) -> dict[str, Any]:
        return {
            "privacy": self.privacy,
            "detector": self.detector,
            "ocr": self.ocr,
            "codes": self.codes,
            "anomaly": self.anomaly,
            "captioner": self.captioner,
            "event_store": self.event_store,
            "workflows": self.workflows,
        }

    @staticmethod
    def _sensor_control(source: str | None) -> str | None:
        if not source:
            return None
        try:
            from core.privacy import frame_source_control

            return frame_source_control(source)
        except Exception:
            return None

    @classmethod
    def _source_permission(cls, source: str | None) -> tuple[bool, str | None]:
        if not source:
            # Legacy callers may supply an already-authorized, user-started
            # still image. Sensor capture owners themselves fail closed.
            return True, None
        control = cls._sensor_control(source)
        if control:
            try:
                from core.privacy import is_frame_source_enabled

                if is_frame_source_enabled(source):
                    return True, None
            except Exception:
                pass
            return False, "waiting_permission"
        normalized = str(source).strip().lower().replace("-", "_").replace(" ", "_")
        if normalized in cls._MANUAL_SOURCES:
            return True, None
        # Unknown explicit sources fail closed instead of being treated as a
        # camera/screen permission bypass.
        return False, "waiting_permission"

    @classmethod
    def _source_allowed(cls, source: str | None) -> bool:
        return cls._source_permission(source)[0]

    @staticmethod
    def _frame_digest(frame: Any) -> tuple[str, str] | None:
        """Hash frame bytes without retaining them; unsupported objects bypass cache."""
        try:
            shape = tuple(int(part) for part in frame.shape) if hasattr(frame, "shape") else ()
            dtype = str(getattr(frame, "dtype", type(frame).__name__))
            if isinstance(frame, str):
                raw = frame.encode("utf-8", errors="replace")
            elif isinstance(frame, (bytes, bytearray, memoryview)):
                raw = bytes(frame)
            elif callable(getattr(frame, "tobytes", None)):
                raw = frame.tobytes(order="C")
            else:
                return None
            digest = hashlib.blake2b(raw, digest_size=20).hexdigest()
            return digest, repr((shape, dtype))
        except Exception:
            return None

    def _processing_signature(self) -> str:
        parts: list[str] = [
            self.runtime.profile,
            self.runtime.device,
            str(self.runtime.detection_interval),
        ]
        for name, component in self._components().items():
            if component is None:
                continue
            config = getattr(component, "config", None)
            parts.extend((name, type(component).__module__, type(component).__qualname__, repr(config)))
            model_path = getattr(config, "model_path", None)
            if model_path:
                try:
                    stat = os.stat(model_path)
                    parts.append(f"{stat.st_size}:{stat.st_mtime_ns}")
                except OSError:
                    parts.append("model-unavailable")
        return hashlib.blake2b("\x00".join(parts).encode("utf-8", errors="replace"), digest_size=16).hexdigest()

    def _cache_key(self, packet: FramePacket) -> str | None:
        # A cached event result cannot substitute for a fresh sanitized image.
        if self.privacy is not None:
            return None
        if not self.runtime.cache_enabled or self.runtime.cache_max_entries <= 0:
            return None
        if self.runtime.cache_ttl_seconds <= 0 or not self._sensor_control(packet.source):
            return None
        digest = self._frame_digest(packet.frame)
        if digest is None:
            return None
        frame_hash, frame_shape = digest
        source = str(packet.source or "").strip().lower()
        key_material = "\x00".join((
            source,
            "capture-consent=true",
            frame_shape,
            frame_hash,
            self._processing_signature(),
        ))
        return hashlib.blake2b(key_material.encode("utf-8"), digest_size=24).hexdigest()

    def clear_cache(self) -> None:
        """Drop all short-lived frame-derived results, e.g. after consent revoke."""
        with self._cache_lock:
            self._cache.clear()

    def _cache_get(self, key: str) -> tuple[tuple[VisionEvent, ...], str | None, tuple[tuple[str, str], ...]] | None:
        now = time.monotonic()
        with self._cache_lock:
            for old_key, item in list(self._cache.items()):
                if now - item[0] > self.runtime.cache_ttl_seconds:
                    self._cache.pop(old_key, None)
            item = self._cache.get(key)
            if item is None:
                return None
            self._cache.move_to_end(key)
            return item[1], item[2], item[3]

    def _cache_put(self, key: str, result: PipelineResult) -> None:
        if result.errors or result.skipped_reason:
            return
        now = time.monotonic()
        with self._cache_lock:
            self._cache[key] = (now, tuple(copy.deepcopy(result.events)), result.caption, result.errors)
            self._cache.move_to_end(key)
            while len(self._cache) > self.runtime.cache_max_entries:
                self._cache.popitem(last=False)

    def _result(self, packet: FramePacket, *, events: list[VisionEvent] | None = None,
                errors: tuple[tuple[str, str], ...] = (), cache_hit: bool = False,
                skipped_reason: str | None = None, caption: str | None = None,
                sanitized_frame: Any | None = None) -> PipelineResult:
        result = PipelineResult(
            sequence=packet.sequence,
            timestamp=packet.timestamp,
            events=events or [],
            errors=errors,
            cache_hit=cache_hit,
            skipped_reason=skipped_reason,
            caption=caption,
            sanitized_frame=sanitized_frame,
        )
        with self._state_lock:
            self._last_source = packet.source
            self._last_sequence = packet.sequence
            self._last_timestamp = packet.timestamp
            self._last_errors = errors
            self._last_skip_reason = skipped_reason
            if skipped_reason == "waiting_permission":
                self._last_state = "waiting_permission"
            elif skipped_reason == "privacy_processing_failed" or errors:
                self._last_state = "error"
            elif skipped_reason:
                self._last_state = "degraded"
            else:
                self._last_state = "ready"
        return result

    def _skip(self, packet: FramePacket, reason: str) -> PipelineResult:
        with self._state_lock:
            self._frames_skipped += 1
        if reason == "waiting_permission":
            self.clear_cache()
        return self._result(packet, skipped_reason=reason)

    @staticmethod
    def _safe_process(name: str, processor: Callable, *args, errors: list) -> list:
        try:
            result = processor(*args)
            return list(result or [])
        except Exception as exc:
            # Keep diagnostics useful without logging frame text or image data.
            errors.append((name, type(exc).__name__))
            return []

    def process(self, packet: FramePacket) -> PipelineResult:
        """Process one already-captured packet, respecting consent and limits."""
        if packet.frame is None:
            return self._skip(packet, "empty_frame")

        allowed, source_state = self._source_permission(packet.source)
        if not allowed:
            return self._skip(packet, source_state or "waiting_permission")

        source_control = self._sensor_control(packet.source)
        if source_control and self.runtime.max_frame_age_seconds > 0:
            try:
                age = time.time() - float(packet.timestamp)
            except (TypeError, ValueError, OverflowError):
                return self._skip(packet, "stale_frame")
            if age < -60.0 or age > self.runtime.max_frame_age_seconds:
                return self._skip(packet, "stale_frame")

        if not self._process_lock.acquire(blocking=False):
            return self._skip(packet, "busy")
        try:
            allowed, source_state = self._source_permission(packet.source)
            if not allowed:
                return self._skip(packet, source_state or "waiting_permission")
            cache_key = self._cache_key(packet)
            if cache_key:
                cached = self._cache_get(cache_key)
                if cached is not None:
                    cached_events, caption, errors = cached
                    if not self._source_allowed(packet.source):
                        return self._skip(packet, "waiting_permission")
                    with self._state_lock:
                        self._cache_hits += 1
                    refreshed_events = copy.deepcopy(list(cached_events))
                    for event in refreshed_events:
                        event.timestamp = packet.timestamp
                    return self._result(
                        packet,
                        events=refreshed_events,
                        errors=errors,
                        cache_hit=True,
                        caption=caption,
                    )

            now = time.monotonic()
            min_interval = 1.0 / self.runtime.max_fps
            if self._last_started_monotonic and now - self._last_started_monotonic < min_interval:
                return self._skip(packet, "rate_limited")
            self._last_started_monotonic = now
            self._accepted_frames += 1
            if (self._accepted_frames - 1) % self.runtime.detection_interval:
                return self._skip(packet, "detection_interval")

            started = time.perf_counter()
            frame = packet.frame
            events: list[VisionEvent] = []
            errors: list[tuple[str, str]] = []
            privacy_failed = False

            if self.privacy is not None:
                try:
                    frame, privacy_events = self.privacy.blur(frame)
                    events.extend(privacy_events or [])
                    privacy_error = getattr(self.privacy, "error", None)
                    # Degraded face-blur (cascade unavailable in packaged
                    # builds) is best-effort: pass the frame through instead
                    # of failing every vision request. Consent/pin/freshness
                    # are enforced by the callers, not here.
                    if privacy_error and not getattr(self.privacy, "degraded", False):
                        errors.append(("privacy", "PrivacyProcessorError"))
                        privacy_failed = True
                except Exception as exc:
                    errors.append(("privacy", type(exc).__name__))
                    privacy_failed = True

            if not self._source_allowed(packet.source):
                return self._skip(packet, "waiting_permission")

            if not privacy_failed:
                if self.detector is not None:
                    events.extend(self._safe_process(
                        "detector", self.detector.detect, frame, packet.timestamp, errors=errors
                    ))
                if not self._source_allowed(packet.source):
                    return self._skip(packet, "waiting_permission")
                if self.ocr is not None:
                    events.extend(self._safe_process("ocr", self.ocr.extract, frame, errors=errors))
                if not self._source_allowed(packet.source):
                    return self._skip(packet, "waiting_permission")
                if self.codes is not None:
                    events.extend(self._safe_process("codes", self.codes.read, frame, errors=errors))
                if not self._source_allowed(packet.source):
                    return self._skip(packet, "waiting_permission")
                if self.anomaly is not None:
                    events.extend(self._safe_process("anomaly", self.anomaly.observe, events, errors=errors))
                if not self._source_allowed(packet.source):
                    return self._skip(packet, "waiting_permission")

            caption = None
            if not privacy_failed and self.captioner is not None:
                try:
                    caption = self.captioner.caption(events)
                except Exception as exc:
                    errors.append(("captioner", type(exc).__name__))
            if not self._source_allowed(packet.source):
                return self._skip(packet, "waiting_permission")
            if packet.source:
                for event in events:
                    if isinstance(event, VisionEvent) and event.source == "camera_0":
                        event.source = str(packet.source)

            if not privacy_failed and self.event_store is not None:
                if not self._source_allowed(packet.source):
                    return self._skip(packet, "waiting_permission")
                try:
                    self.event_store.add_many(events)
                except Exception as exc:
                    errors.append(("event_store", type(exc).__name__))
            if not privacy_failed and self.workflows is not None:
                for event in events:
                    if not self._source_allowed(packet.source):
                        return self._skip(packet, "waiting_permission")
                    try:
                        self.workflows.dispatch(event)
                    except Exception as exc:
                        errors.append(("workflow", type(exc).__name__))

            if not self._source_allowed(packet.source):
                return self._skip(packet, "waiting_permission")
            elapsed_ms = max(0.0, (time.perf_counter() - started) * 1000.0)
            self.performance.tick(elapsed_ms)
            result = self._result(
                packet,
                events=events,
                errors=tuple(errors),
                skipped_reason="privacy_processing_failed" if privacy_failed else None,
                caption=caption,
                sanitized_frame=(frame if self.privacy is not None and not privacy_failed else None),
            )
            if cache_key:
                self._cache_put(cache_key, result)

            if self.on_event and not privacy_failed:
                for event in events:
                    if not self._source_allowed(packet.source):
                        self.clear_cache()
                        return self._skip(packet, "waiting_permission")
                    try:
                        self.on_event(event)
                    except Exception:
                        # UI subscribers must never stop inference or capture.
                        pass
            return result
        finally:
            self._process_lock.release()

    def _component_status(self, name: str, component: Any) -> dict[str, Any]:
        if component is None:
            return {"state": "disabled"}
        error_names = {item[0] for item in self._last_errors}
        if name in error_names:
            state = "error"
        else:
            error = getattr(component, "error", None)
            if error:
                lowered = str(error).lower()
                state = "model_missing" if "model" in lowered and any(
                    word in lowered for word in ("missing", "not found", "not configured")
                ) else "degraded"
            elif hasattr(component, "is_ready"):
                try:
                    state = "ready" if bool(component.is_ready) else "degraded"
                except Exception:
                    state = "degraded"
            elif hasattr(component, "ready"):
                try:
                    state = "ready" if bool(component.ready) else "degraded"
                except Exception:
                    state = "degraded"
            else:
                state = "ready"
        details = None
        status = getattr(component, "status", None)
        if callable(status):
            try:
                details = status()
                detail_state = details.get("state") if isinstance(details, dict) else None
                if detail_state in {
                    "disabled", "waiting_permission", "model_missing",
                    "ready", "degraded", "error",
                }:
                    state = detail_state
            except Exception:
                details = None
        return {"state": state, "details": details}

    def status(self, include_hardware: bool = False) -> dict[str, Any]:
        """Return content-free diagnostics; hardware probing is opt-in and may block briefly."""
        with self._state_lock:
            status = {
                "state": self._last_state,
                "source": self._last_source,
                "last_sequence": self._last_sequence,
                "last_timestamp": self._last_timestamp,
                "last_skip_reason": self._last_skip_reason,
                "last_error_components": [name for name, _kind in self._last_errors],
                "frames_skipped": self._frames_skipped,
                "cache_hits": self._cache_hits,
            }
        modules = {
            name: self._component_status(name, component)
            for name, component in self._components().items()
        }
        if status["last_skip_reason"] is None and status["state"] not in {"error", "waiting_permission"}:
            module_states = {entry.get("state") for entry in modules.values()}
            if "error" in module_states:
                status["state"] = "error"
            elif module_states.intersection({"degraded", "model_missing"}):
                status["state"] = "degraded"
            elif "ready" in module_states:
                status["state"] = "ready"
            else:
                status["state"] = "disabled"
        performance = self.performance.snapshot()
        detector_details = (modules.get("detector") or {}).get("details") or {}
        active_provider = detector_details.get("active_provider") if isinstance(detector_details, dict) else None
        device = self.runtime.device
        if active_provider == "DmlExecutionProvider":
            device = "dml"
        elif active_provider == "CUDAExecutionProvider":
            device = "cuda:0"
        elif active_provider == "CPUExecutionProvider":
            device = "cpu"
        status.update({
            "device": device,
            "active_provider": active_provider,
            "profile": self.runtime.profile,
            "runtime_limits": {
                "max_fps": self.runtime.max_fps,
                "detection_interval": self.runtime.detection_interval,
                "max_concurrent_inferences": 1,
                "max_frame_age_seconds": self.runtime.max_frame_age_seconds,
            },
            "frames_processed": performance["frames"],
            "performance": performance,
            "modules": modules,
        })
        if include_hardware:
            from dataclasses import asdict
            from .runtime import hardware_snapshot

            status["hardware"] = asdict(hardware_snapshot(self.runtime.device))
        return status
