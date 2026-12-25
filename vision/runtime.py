"""Hardware-aware runtime policy for local perception workloads.

This module only selects and measures local perception runtimes. Language
models and speech synthesis remain with their existing remote provider owners.
"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass


_DEVICE_RE = re.compile(r"^(?:auto|cpu|gpu|dml|directml|cuda(?::\d+)?)$", re.IGNORECASE)
_GIB = 1024**3
_MIB = 1024**2


def _clamp_int(value: object, default: int, low: int, high: int) -> int:
    try:
        value = int(value)
    except (TypeError, ValueError, OverflowError):
        value = default
    return max(low, min(high, value))


def _clamp_float(value: object, default: float, low: float, high: float) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        value = default
    if not math.isfinite(value):
        value = default
    return max(low, min(high, value))


def _coerce_bool(value: object, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        choice = value.strip().lower()
        if choice in {"1", "true", "yes", "on", "enabled"}:
            return True
        if choice in {"0", "false", "no", "off", "disabled", ""}:
            return False
    return default


@dataclass(slots=True)
class RuntimeConfig:
    """Bounded controls for a local perception pipeline.

    FPS values are scheduling caps, not performance guarantees. The explicit
    ``performance`` profile is opt-in; automatic selection remains balanced or
    low-power when available memory is constrained.
    """

    device: str = "auto"
    max_fps: int = 30
    detection_interval: int = 1
    max_concurrent_inferences: int = 1
    profile: str = "auto"
    max_frame_age_seconds: float = 5.0
    cache_enabled: bool = True
    cache_ttl_seconds: float = 0.75
    cache_max_entries: int = 8

    def __post_init__(self) -> None:
        device = str(self.device or "auto").strip().lower()
        self.device = device if _DEVICE_RE.fullmatch(device) else "auto"
        profile = str(self.profile or "balanced").strip().lower()
        self.profile = profile if profile in {"auto", "balanced", "performance", "low_power"} else "balanced"
        self.max_fps = _clamp_int(self.max_fps, 30, 1, 120)
        self.detection_interval = _clamp_int(self.detection_interval, 1, 1, 120)
        # The current detector/session owner is not guaranteed thread-safe, so
        # keep inference serialized until device-specific concurrency is tested.
        self.max_concurrent_inferences = _clamp_int(self.max_concurrent_inferences, 1, 1, 1)
        self.max_frame_age_seconds = _clamp_float(self.max_frame_age_seconds, 5.0, 0.0, 120.0)
        self.cache_ttl_seconds = _clamp_float(self.cache_ttl_seconds, 0.75, 0.0, 30.0)
        self.cache_max_entries = _clamp_int(self.cache_max_entries, 8, 0, 64)
        self.cache_enabled = _coerce_bool(self.cache_enabled, True)

    @classmethod
    def for_hardware(
        cls,
        profile: str = "auto",
        *,
        preferred_device: str = "auto",
        snapshot: "HardwareSnapshot | None" = None,
        **overrides,
    ) -> "RuntimeConfig":
        """Recommend bounded scheduling settings from a best-effort snapshot.

        The auto profile does not select the performance profile. It picks
        low-power only when available system RAM or known NVIDIA free VRAM is
        low; unknown VRAM is not treated as zero.
        """
        snapshot = snapshot or hardware_snapshot(preferred_device)
        requested = str(profile or "auto").strip().lower()
        if requested not in {"auto", "balanced", "performance", "low_power"}:
            requested = "balanced"
        resolved = requested
        if resolved == "auto":
            ram_low = snapshot.ram_available_bytes is not None and snapshot.ram_available_bytes < _GIB
            vram_low = (
                snapshot.nvidia_vram_free_bytes is not None
                and snapshot.nvidia_vram_free_bytes < 512 * _MIB
            )
            resolved = "low_power" if ram_low or vram_low else "balanced"
        defaults = {
            "balanced": {"max_fps": 30, "detection_interval": 1},
            "performance": {"max_fps": 60, "detection_interval": 1},
            "low_power": {"max_fps": 10, "detection_interval": 3},
        }[resolved]
        selected_device = snapshot.selected_device or "cpu"
        if str(preferred_device or "auto").strip().lower() != "auto":
            selected_device = select_device(preferred_device)
        values = {
            "profile": resolved,
            "device": selected_device,
            **defaults,
            "max_concurrent_inferences": 1,
        }
        values.update(overrides)
        return cls(**values)


@dataclass(frozen=True, slots=True)
class HardwareSnapshot:
    """Best-effort host/resource snapshot; unavailable readings stay ``None``."""

    logical_cpu_count: int
    ram_total_bytes: int | None
    ram_available_bytes: int | None
    gpu_adapters: tuple[str, ...]
    onnx_providers: tuple[str, ...]
    selected_device: str
    nvidia_vram_total_bytes: int | None = None
    nvidia_vram_used_bytes: int | None = None
    nvidia_vram_free_bytes: int | None = None


def _provider_chain() -> list[str]:
    """Reuse the project's single GPU/CPU provider policy."""
    try:
        from core.device.hardware import provider_chain

        return list(provider_chain()) or ["CPUExecutionProvider"]
    except Exception:
        return ["CPUExecutionProvider"]


def select_device(preferred: str = "auto") -> str:
    """Select an installed ONNX provider, respecting the shared hardware policy.

    A requested but unavailable GPU always degrades to CPU rather than claiming
    that an uninstalled execution provider is usable.
    """
    request = str(preferred or "auto").strip().lower()
    aliases = {"cpuexecutionprovider": "cpu", "directml": "dml",
               "dmlexecutionprovider": "dml", "cudaexecutionprovider": "cuda:0"}
    request = aliases.get(request, request)
    if request not in {"auto", "cpu", "gpu", "dml"} and not re.fullmatch(r"cuda(?::\d+)?", request):
        request = "auto"
    chain = _provider_chain()
    if request == "cpu":
        return "cpu"
    if request == "dml":
        return "dml" if "DmlExecutionProvider" in chain else "cpu"
    if request == "gpu":
        request = "auto"
    if request.startswith("cuda"):
        if "CUDAExecutionProvider" not in chain:
            return "cpu"
        # The provider is installed; leave device-index validation to ONNX
        # Runtime, but normalize the common `cuda` spelling.
        return request if request != "cuda" else "cuda:0"
    for provider in chain:
        if provider == "DmlExecutionProvider":
            return "dml"
        if provider == "CUDAExecutionProvider":
            return "cuda:0"
    return "cpu"


def _nvidia_vram_snapshot() -> tuple[int | None, int | None, int | None]:
    """Read NVIDIA VRAM in bytes when ``nvidia-smi`` is available; never guess."""
    executable = shutil.which("nvidia-smi")
    if not executable:
        return None, None, None
    try:
        result = subprocess.run(
            [
                executable,
                "--query-gpu=memory.total,memory.used,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            return None, None, None
        first_line = (result.stdout or "").splitlines()[0]
        total_mib, used_mib, free_mib = (int(part.strip()) for part in first_line.split(","))
        if min(total_mib, used_mib, free_mib) < 0:
            return None, None, None
        return total_mib * _MIB, used_mib * _MIB, free_mib * _MIB
    except Exception:
        return None, None, None


def hardware_snapshot(preferred: str = "auto") -> HardwareSnapshot:
    """Return safe, best-effort hardware telemetry without persisting it."""
    try:
        import psutil

        memory = psutil.virtual_memory()
        ram_total = int(memory.total)
        ram_available = int(memory.available)
    except Exception:
        ram_total = ram_available = None

    try:
        from core.device.hardware import available_providers, detect_gpu_adapters

        providers = tuple(available_providers())
        adapters = tuple(detect_gpu_adapters())
    except Exception:
        providers = tuple(_provider_chain())
        adapters = ()

    vram_total = vram_used = vram_free = None
    if "CUDAExecutionProvider" in providers:
        vram_total, vram_used, vram_free = _nvidia_vram_snapshot()

    return HardwareSnapshot(
        logical_cpu_count=max(1, int(os.cpu_count() or 1)),
        ram_total_bytes=ram_total,
        ram_available_bytes=ram_available,
        gpu_adapters=adapters,
        onnx_providers=providers,
        selected_device=select_device(preferred),
        nvidia_vram_total_bytes=vram_total,
        nvidia_vram_used_bytes=vram_used,
        nvidia_vram_free_bytes=vram_free,
    )


class PerformanceMeter:
    """Thread-safe rolling frame-rate and inference-latency telemetry."""

    def __init__(self, sample_limit: int = 120):
        self.frames = 0
        self._started = time.perf_counter()
        self._lock = threading.Lock()
        self._latencies_ms: deque[float] = deque(maxlen=_clamp_int(sample_limit, 120, 1, 10_000))

    def tick(self, duration_ms: float | None = None) -> float:
        """Record one completed frame and return the average frames per second."""
        with self._lock:
            self.frames += 1
            if duration_ms is not None:
                self._append_latency(float(duration_ms))
            elapsed = max(0.001, time.perf_counter() - self._started)
            return self.frames / elapsed

    def record_latency(self, duration_ms: float) -> None:
        """Record inference duration without advancing the frame counter."""
        with self._lock:
            self._append_latency(float(duration_ms))

    def _append_latency(self, duration_ms: float) -> None:
        if math.isfinite(duration_ms) and duration_ms >= 0:
            self._latencies_ms.append(duration_ms)

    def snapshot(self) -> dict[str, float | int]:
        with self._lock:
            elapsed = max(0.001, time.perf_counter() - self._started)
            samples = sorted(self._latencies_ms)
            count = len(samples)
            avg_ms = sum(samples) / count if count else 0.0
            p95_index = max(0, math.ceil(count * 0.95) - 1) if count else 0
            return {
                "frames": self.frames,
                "fps_average": self.frames / elapsed,
                "latency_average_ms": avg_ms,
                "latency_p95_ms": samples[p95_index] if count else 0.0,
                "latency_samples": count,
            }
