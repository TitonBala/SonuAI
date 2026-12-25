"""Hardware device layer — GPU / CPU Auto-Detection & DirectML/CUDA/CPU Failover (v1.7.3).

Auto-detects physical GPU adapters on Windows/Linux:
  - Dedicated/Integrated GPU (AMD / NVIDIA / Intel) -> DirectML / CUDA -> CPU safety net
  - Headless / GPU-less laptop (or WARP-only software adapter) -> Pure CPU mode
    with `--disable-gpu` Chromium flags so WebView/Chrome never crashes on broken drivers.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

# Reentrant lock prevents deadlock when provider_chain() calls available_providers() -> has_hardware_gpu()
_LOCK = threading.RLock()
_CACHE = None                # (chain, label) memo
_GPU_ADAPTERS_CACHE = None   # list[str] | None

_SOFTWARE_ADAPTER_KEYWORDS = (
    "microsoft basic render",
    "microsoft basic display",
    "remote desktop",
    "hyper-v video",
    "vmware svga",
    "virtualbox",
    "llvmpipe",
    "softpipe",
)


def detect_gpu_adapters() -> list[str]:
    """Detect real physical/integrated hardware GPUs (filtering software WARP drivers)."""
    global _GPU_ADAPTERS_CACHE
    with _LOCK:
        if _GPU_ADAPTERS_CACHE is not None:
            return list(_GPU_ADAPTERS_CACHE)

        adapters: list[str] = []
        if sys.platform == "win32":
            try:
                kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
                r = subprocess.run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-Command",
                        "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=3.5,
                    **kw,
                )
                for ln in (r.stdout or "").splitlines():
                    name = ln.strip()
                    if name and not any(sw in name.lower() for sw in _SOFTWARE_ADAPTER_KEYWORDS):
                        adapters.append(name)
            except Exception:
                pass
        else:
            try:
                if Path("/dev/nvidia0").exists():
                    adapters.append("NVIDIA GPU")
                elif Path("/dev/dri").exists():
                    cards = [p.name for p in Path("/dev/dri").glob("renderD*")]
                    if cards:
                        adapters.append(f"DRM GPU ({cards[0]})")
            except Exception:
                pass

        _GPU_ADAPTERS_CACHE = adapters
        return list(adapters)


def has_hardware_gpu() -> bool:
    """Return True if at least one non-software hardware GPU adapter is detected."""
    with _LOCK:
        return len(detect_gpu_adapters()) > 0


def available_providers() -> list[str]:
    """Providers compiled into installed onnxruntime, filtered for real GPU presence on Windows."""
    with _LOCK:
        try:
            import onnxruntime as ort
            provs = list(ort.get_available_providers())
        except Exception:
            return []
        if sys.platform == "win32" and not has_hardware_gpu():
            provs = [p for p in provs if p not in ("DmlExecutionProvider", "CUDAExecutionProvider", "TensorrtExecutionProvider")]
            if "CPUExecutionProvider" not in provs:
                provs.append("CPUExecutionProvider")
        return provs


def _label_for(provs: list[str]) -> str:
    adapters = detect_gpu_adapters()
    suffix = f" [{adapters[0]}]" if adapters else ""
    if "DmlExecutionProvider" in provs:
        return f"GPU · AMD/Intel (DirectML){suffix}"
    if "CUDAExecutionProvider" in provs:
        return f"GPU · NVIDIA (CUDA){suffix}"
    return "CPU mode"


def provider_chain() -> list[str]:
    """Best execution-provider chain for InferenceSession(providers=…)."""
    global _CACHE
    with _LOCK:
        if _CACHE is None:
            provs = available_providers()
            gpu_ok = has_hardware_gpu() or sys.platform != "win32"
            chain: list[str] = []
            if gpu_ok and "DmlExecutionProvider" in provs:
                chain.append("DmlExecutionProvider")
            if gpu_ok and "CUDAExecutionProvider" in provs:
                chain.append("CUDAExecutionProvider")
            if "CPUExecutionProvider" not in chain:
                chain.append("CPUExecutionProvider")
            _CACHE = (chain, _label_for(chain))
        return list(_CACHE[0])


def mode_label() -> str:
    """Human badge for Settings — which mode this machine actually uses."""
    with _LOCK:
        if _CACHE is None:
            provider_chain()
        return _CACHE[1] if _CACHE is not None else _label_for(available_providers())


def browser_gpu_flags() -> list[str]:
    """Return Chromium CLI flags matched to hardware GPU availability."""
    if has_hardware_gpu():
        return [
            "--enable-gpu-rasterization",
            "--enable-zero-copy",
            "--ignore-gpu-blocklist",
        ]
    return [
        "--disable-gpu",
        "--disable-gpu-compositing",
    ]


def create_ort_session(model_path: str | os.PathLike, sess_options=None,
                       preferred: str = "auto"):
    """Create an ONNX session through the shared provider policy.

    ``preferred`` can request CPU, DirectML, or CUDA when installed. Any
    unavailable/failed GPU request degrades to CPU; automatic mode preserves
    the existing DirectML/CUDA/CPU chain.
    """
    import onnxruntime as ort

    mpath = str(model_path)
    chain = provider_chain()
    request = str(preferred or "auto").strip().lower()
    if request in {"cpu", "cpuexecutionprovider"}:
        chain = ["CPUExecutionProvider"]
    elif request in {"dml", "directml", "dmlexecutionprovider"}:
        chain = (["DmlExecutionProvider", "CPUExecutionProvider"]
                 if "DmlExecutionProvider" in chain else ["CPUExecutionProvider"])
    elif request in {"cuda", "cudaexecutionprovider"} or (
        request.startswith("cuda:") and request.partition(":")[2].isdigit()
    ):
        chain = (["CUDAExecutionProvider", "CPUExecutionProvider"]
                 if "CUDAExecutionProvider" in chain else ["CPUExecutionProvider"])
    kwargs = {}
    if sess_options is not None:
        kwargs["sess_options"] = sess_options
    try:
        return ort.InferenceSession(mpath, providers=chain, **kwargs)
    except Exception:
        return ort.InferenceSession(mpath, providers=["CPUExecutionProvider"], **kwargs)
