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


def validate_performance_baseline(
    baseline_text: str,
    workspace: str | Path,
) -> tuple[dict[str, Any] | None, str]:
    """Return a bounded evidence record, or a human-readable block reason."""
    text = str(baseline_text or "").strip()
    if not text:
        return None, "No user-approved measurable performance baseline is recorded in the Charter."
    values: dict[str, str] = {}
    for line in text.splitlines()[:30]:
        match = re.match(r"\s*(metric|baseline|method|evidence)\s*:\s*(.*?)\s*$", line, re.IGNORECASE)
        if match and match.group(1).lower() not in values:
            values[match.group(1).lower()] = match.group(2)[:500]
    missing = [key for key in _REQUIRED_FIELDS if not values.get(key)]
    if missing:
        return None, "Baseline requires labeled fields: " + ", ".join(missing) + "."
    evidence = values["evidence"].replace("\\", "/").strip()
    posix = PurePosixPath(evidence)
    windows = PureWindowsPath(evidence)
    if (
        not evidence or posix.is_absolute() or windows.is_absolute() or windows.drive
        or ".." in posix.parts or "\x00" in evidence or len(evidence) > 260
    ):
        return None, "Baseline evidence must be a safe relative path inside the project workspace."
    root = Path(workspace).expanduser().resolve()
    if root == Path(root.anchor):
        return None, "The project workspace is not a safe optimization evidence root."
    target = root.joinpath(*posix.parts)
    cursor = root
    for part in posix.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            return None, "Baseline evidence cannot traverse symlinks."
    try:
        resolved = target.resolve(strict=True)
        resolved.relative_to(root)
        if not resolved.is_file() or resolved.stat().st_size > 1_000_000:
            return None, "Baseline evidence must be a regular in-workspace file under 1 MB."
        content = resolved.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None, "Baseline evidence file is missing or unreadable in the project workspace."
    if values["metric"].casefold() not in content.casefold() or values["baseline"].casefold() not in content.casefold():
        return None, "Baseline evidence must contain the declared metric and measured baseline value."
    digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
    return {
        "metric": values["metric"],
        "baseline": values["baseline"],
        "method": values["method"],
        "evidence_ref": resolved.relative_to(root).as_posix(),
        "evidence_sha256": digest,
    }, ""
