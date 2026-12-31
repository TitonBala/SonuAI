"""Rose-brand-safe chat appearance preferences and derived transcript colors.

User preferences control typography, spacing, message treatment, timestamps, and
speaker badges only. Accent colors are always derived from the application's
fixed Rose palette; callers cannot replace the brand color from this module.
"""
from __future__ import annotations

from typing import Any


CHAT_STYLE_DEFAULTS: dict[str, Any] = {
    "font_size": 10,
    "font_family": "Segoe UI",
    "density": "comfortable",
    "bubble_style": "soft",
    "show_timestamps": True,
    "show_icons": True,
}
CHAT_FONT_SIZES = (9, 10, 12, 14)
CHAT_FONT_FAMILIES = ("Segoe UI", "Arial", "Consolas")
CHAT_DENSITIES = ("compact", "comfortable", "spacious")
CHAT_BUBBLE_STYLES = ("soft", "outline", "minimal")


def normalize_chat_style(raw: object) -> dict[str, Any]:
    """Return an allow-listed chat-style mapping, ignoring malformed values."""
    cfg = dict(CHAT_STYLE_DEFAULTS)
    if not isinstance(raw, dict):
        return cfg

    size = raw.get("font_size")
    if isinstance(size, int) and not isinstance(size, bool) and size in CHAT_FONT_SIZES:
        cfg["font_size"] = size
    family = raw.get("font_family")
    if isinstance(family, str) and family in CHAT_FONT_FAMILIES:
        cfg["font_family"] = family
    density = raw.get("density")
    if isinstance(density, str) and density in CHAT_DENSITIES:
        cfg["density"] = density
    bubble_style = raw.get("bubble_style")
    if isinstance(bubble_style, str) and bubble_style in CHAT_BUBBLE_STYLES:
        cfg["bubble_style"] = bubble_style
    for flag in ("show_timestamps", "show_icons"):
        if isinstance(raw.get(flag), bool):
            cfg[flag] = raw[flag]
    return cfg


def _mix_hex(base: str, accent: str, weight: float) -> str:
    """Blend an accent into a base color; inputs come from the trusted palette."""
    ratio = max(0.0, min(1.0, float(weight)))
    try:
        base_rgb = tuple(int(base[i:i + 2], 16) for i in (1, 3, 5))
        accent_rgb = tuple(int(accent[i:i + 2], 16) for i in (1, 3, 5))
        return "#" + "".join(
            f"{round(b * (1.0 - ratio) + a * ratio):02x}"
            for b, a in zip(base_rgb, accent_rgb)
        )
    except (TypeError, ValueError, IndexError):
        return base


def resolve_chat_palette(colors: dict[str, Any], raw_style: object = None) -> dict[str, Any]:
    """Build transcript surfaces from the existing Rose palette, never new hues."""
    cfg = normalize_chat_style(raw_style)
    panel = str(colors["panel"])
    primary = str(colors["pri"])
    # Messenger-style two-tint bubbles (user directive 2026-12-31): your
    # bubbles keep the brand primary tint; Sonu's bubbles use a contrasting
    # cool steel-blue so the two speakers are unmistakable at a glance.
    rose_accent = "#2e6db4"
    danger = str(colors["red"])

    if cfg["bubble_style"] == "soft":
        user_weight, ai_weight, system_weight, error_weight = 0.34, 0.30, 0.10, 0.14
        borderwidth, relief = 0, "flat"
    elif cfg["bubble_style"] == "outline":
        user_weight, ai_weight, system_weight, error_weight = 0.20, 0.17, 0.06, 0.08
        borderwidth, relief = 1, "solid"
    else:
        user_weight = ai_weight = system_weight = error_weight = 0.0
        borderwidth, relief = 0, "flat"

    return {
        "panel": panel,
        "border": str(colors["mid"]),
        "chip_bg": str(colors["input"]),
        "user_bg": _mix_hex(panel, primary, user_weight),
        "ai_bg": _mix_hex(panel, rose_accent, ai_weight),
        "system_bg": _mix_hex(panel, primary, system_weight),
        "error_bg": _mix_hex(panel, danger, error_weight),
        "borderwidth": borderwidth,
        "relief": relief,
    }


def chat_density_metrics(raw_style: object = None) -> dict[str, int]:
    """Return readable transcript spacing values for the normalized density."""
    density = normalize_chat_style(raw_style)["density"]
    return {
        "compact": {"spacing1": 4, "spacing3": 5, "margin": 16},
        "comfortable": {"spacing1": 8, "spacing3": 9, "margin": 22},
        "spacious": {"spacing1": 13, "spacing3": 14, "margin": 28},
    }[density]
