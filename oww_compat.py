"""Keep ``import openwakeword`` working in the packaged EXE.

openwakeword's ``__init__`` eagerly imports ``custom_verifier_model``, which
needs scipy + scikit-learn — but only for *training* custom verifier models,
something the app never does at runtime (wake-word inference uses
onnxruntime + the shipped .onnx feature extractors).

The v11 build excludes scipy/sklearn (~56 MB) from the package, so this
module pre-seeds a tiny stub for ``openwakeword.custom_verifier_model``
before the real package initialises.  On dev machines the real module
imports normally and this file changes nothing.
"""
from __future__ import annotations

import sys
import types


def ensure() -> None:
    """Idempotent: make openwakeword importable without scipy/sklearn."""
    if "openwakeword.custom_verifier_model" in sys.modules:
        return
    try:
        # Dev machine: scipy present → load the real module once.
        import openwakeword.custom_verifier_model  # noqa: F401
        return
    except ImportError:
        pass

    stub = types.ModuleType("openwakeword.custom_verifier_model")

    def train_custom_verifier(*_a, **_k):
        raise RuntimeError(
            "Custom verifier training needs scipy/scikit-learn, which are "
            "not shipped in the packaged app. Wake-word detection itself "
            "works without them.")

    stub.train_custom_verifier = train_custom_verifier
    stub.__all__ = ["train_custom_verifier"]
    sys.modules["openwakeword.custom_verifier_model"] = stub
