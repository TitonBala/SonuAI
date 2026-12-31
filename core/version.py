"""Single source of truth for SonuAI desktop and companion version metadata."""
from __future__ import annotations

import re

__version__ = "2.9.8"
APP_VERSION = __version__  # convenient alias (MCP servers, tools)

_match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", __version__)
if _match is None:  # Fail during development instead of shipping mismatched metadata.
    raise RuntimeError(f"invalid SonuAI semantic version: {__version__!r}")

_major, _minor, _patch = (int(part) for part in _match.groups())
# Android requires an integer monotonically increasing version code.
VERSION_CODE = _major * 10_000 + _minor * 100 + _patch
