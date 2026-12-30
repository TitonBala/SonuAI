"""Validation for optional, evidence-backed code optimization reviews.

The Optimizer is read-only. It is not activated as a project agent unless the
latest user task requests optimization, and it refuses to analyze a claimed
baseline unless the approved Charter identifies a metric, measured value,
repeatable method, and in-workspace evidence file.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any


_REQUIRED_FIELDS = ("metric", "baseline", "method", "evidence")


def _parse_labeled_fields(text: str, labels: tuple[str, ...]) -> dict[str, str]:
    values: dict[str, str] = {}
    pattern = r"\s*(" + "|".join(labels) + r")\s*:\s*(.*?)\s*$"
    for line in str(text or "").splitlines()[:30]:
        match = re.match(pattern, line, re.IGNORECASE)
        if match and match.group(1).lower() not in values:
            values[match.group(1).lower()] = match.group(2)[:500]
    return values


def _resolve_workspace_evidence(
    evidence_value: str,
    workspace: str | Path,
    *,
    kind_label: str,
) -> tuple[Path | None, Path | None, str, str]:
    """Resolve + hash one evidence file; returns (root, resolved, sha256, error)."""
    evidence = str(evidence_value or "").replace("\\", "/").strip()
    posix = PurePosixPath(evidence)
    windows = PureWindowsPath(evidence)
    if (
        not evidence or posix.is_absolute() or windows.is_absolute() or windows.drive
        or ".." in posix.parts or "\x00" in evidence or len(evidence) > 260
    ):
        return None, None, "", f"{kind_label} evidence must be a safe relative path inside the project workspace."
    root = Path(workspace).expanduser().resolve()
    if root == Path(root.anchor):
        return None, None, "", "The project workspace is not a safe optimization evidence root."
    target = root.joinpath(*posix.parts)
    cursor = root
    for part in posix.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            return None, None, "", f"{kind_label} evidence cannot traverse symlinks."
    try:
        resolved = target.resolve(strict=True)
        resolved.relative_to(root)
        if not resolved.is_file() or resolved.stat().st_size > 1_000_000:
            return None, None, "", f"{kind_label} evidence must be a regular in-workspace file under 1 MB."
    except (OSError, ValueError):
        return None, None, "", f"{kind_label} evidence file is missing or unreadable in the project workspace."
    return root, resolved, hashlib.sha256(resolved.read_bytes()).hexdigest(), ""


def validate_performance_baseline(
    baseline_text: str,
    workspace: str | Path,
) -> tuple[dict[str, Any] | None, str]:
    """Return a bounded evidence record, or a human-readable block reason."""
    text = str(baseline_text or "").strip()
    if not text:
        return None, "No user-approved measurable performance baseline is recorded in the Charter."
    values = _parse_labeled_fields(text, _REQUIRED_FIELDS)
    missing = [key for key in _REQUIRED_FIELDS if not values.get(key)]
    if missing:
        return None, "Baseline requires labeled fields: " + ", ".join(missing) + "."
    root, resolved, digest, error = _resolve_workspace_evidence(
        values["evidence"], workspace, kind_label="Baseline"
    )
    if resolved is None or root is None:
        return None, error
    content = resolved.read_text(encoding="utf-8", errors="replace")
    if values["metric"].casefold() not in content.casefold() or values["baseline"].casefold() not in content.casefold():
        return None, "Baseline evidence must contain the declared metric and measured baseline value."
    return {
        "metric": values["metric"],
        "baseline": values["baseline"],
        "method": values["method"],
        "evidence_ref": resolved.relative_to(root).as_posix(),
        "evidence_sha256": digest,
    }, ""


_TIME_UNITS_MS = {
    "ms": 1.0, "msec": 1.0, "millisecond": 1.0, "milliseconds": 1.0,
    "s": 1000.0, "sec": 1000.0, "secs": 1000.0, "second": 1000.0, "seconds": 1000.0,
}
_MEASURED_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*([a-zA-Z%]*)\s*$")


def _parse_measured(value: str) -> tuple[float, str] | None:
    match = _MEASURED_RE.match(str(value or "").strip())
    if not match:
        return None
    return float(match.group(1)), match.group(2).strip().lower()


def _infer_direction(metric: str, unit: str, declared: str) -> str:
    declared_l = str(declared or "").strip().lower()
    if "lower" in declared_l or "decrease" in declared_l or "less" in declared_l:
        return "lower_is_better"
    if "higher" in declared_l or "increase" in declared_l or "more" in declared_l:
        return "higher_is_better"
    metric_l = str(metric or "").lower()
    if unit in _TIME_UNITS_MS or any(
        word in metric_l for word in ("time", "latency", "duration", "rtt", "p95", "p99", "load time", "elapsed")
    ):
        return "lower_is_better"
    if unit in ("fps", "rps", "%") or any(
        word in metric_l for word in ("throughput", "fps", "score", "bandwidth", "requests per")
    ):
        return "higher_is_better"
    return "unjudged"


def validate_performance_remeasurement(
    remeasurement_text: str,
    workspace: str | Path,
    *,
    baseline_record: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, str]:
    """Validate post-change measurement evidence against the approved baseline.

    The Optimizer itself stays read-only and never runs the declared Method.
    Verification requires a *separate* in-workspace evidence record (different
    file, or different content hash) containing the same metric and the
    post-change measured value. Improvement is judged only when both values
    are numeric with comparable units; otherwise ``improved`` is None.
    """
    text = str(remeasurement_text or "").strip()
    if not text:
        return None, "No post-change performance measurement is recorded for re-verification."
    if not baseline_record or not baseline_record.get("evidence_sha256"):
        return None, "A validated baseline record is required before re-verification."
    values = _parse_labeled_fields(text, ("metric", "after", "method", "evidence", "direction"))
    missing = [key for key in ("metric", "after", "method", "evidence") if not values.get(key)]
    if missing:
        return None, "Re-measurement requires labeled fields: " + ", ".join(missing) + "."
    if values["metric"].casefold() != str(baseline_record.get("metric") or "").casefold():
        return None, "Re-measurement metric does not match the approved baseline metric."

    # The baseline evidence captured at proposal time must be untouched.
    base_root, base_resolved, base_sha, base_error = _resolve_workspace_evidence(
        str(baseline_record.get("evidence_ref") or ""), workspace, kind_label="Baseline"
    )
    if base_resolved is None:
        return None, base_error or "Baseline evidence is unavailable for re-verification."
    if base_sha != baseline_record["evidence_sha256"]:
        return None, "Baseline evidence changed during the build; refusing to re-verify against altered evidence."

    root, resolved, digest, error = _resolve_workspace_evidence(
        values["evidence"], workspace, kind_label="Re-measurement"
    )
    if resolved is None or root is None:
        return None, error
    evidence_ref = resolved.relative_to(root).as_posix()
    if evidence_ref == str(baseline_record.get("evidence_ref") or "") and digest == baseline_record["evidence_sha256"]:
        return None, "Post-change evidence repeats the baseline evidence; a new measurement record is required."
    content = resolved.read_text(encoding="utf-8", errors="replace")
    if values["metric"].casefold() not in content.casefold() or values["after"].casefold() not in content.casefold():
        return None, "Re-measurement evidence must contain the declared metric and post-change value."

    baseline_measured = _parse_measured(str(baseline_record.get("baseline") or ""))
    after_measured = _parse_measured(values["after"])
    direction = _infer_direction(values["metric"], after_measured[1] if after_measured else "", values.get("direction", ""))
    improved: bool | None = None
    if baseline_measured and after_measured and direction in ("lower_is_better", "higher_is_better"):
        base_value, base_unit = baseline_measured
        after_value, after_unit = after_measured
        comparable = True
        if base_unit in _TIME_UNITS_MS and after_unit in _TIME_UNITS_MS:
            base_value *= _TIME_UNITS_MS[base_unit]
            after_value *= _TIME_UNITS_MS[after_unit]
        elif base_unit != after_unit:
            comparable = False
        if comparable:
            improved = after_value < base_value if direction == "lower_is_better" else after_value > base_value

    return {
        "metric": values["metric"],
        "baseline": str(baseline_record.get("baseline") or ""),
        "after": values["after"],
        "method": values["method"],
        "direction": direction,
        "improved": improved,
        "evidence_ref": evidence_ref,
        "evidence_sha256": digest,
        "baseline_evidence_sha256": base_sha,
    }, ""
