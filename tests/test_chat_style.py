"""Pure preference and palette tests for the Rose-branded chat customizer."""

from core.ui.chat_style import (
    CHAT_STYLE_DEFAULTS,
    chat_density_metrics,
    normalize_chat_style,
    resolve_chat_palette,
)


ROSE = {
    "panel": "#171019",
    "pri": "#e9a0c0",
    "mid": "#302331",
    "input": "#1e1520",
    "acc": "#db7aa8",
    "red": "#f4787a",
}


def test_chat_style_rejects_unrecognized_values_and_color_overrides():
    cfg = normalize_chat_style({
        "font_size": 99,
        "font_family": "Comic Sans",
        "density": "giant",
        "bubble_style": "blue",
        "show_timestamps": "false",
        "show_icons": 1,
        "accent": "#00aaff",
    })

    assert cfg == CHAT_STYLE_DEFAULTS


def test_chat_palette_keeps_brand_surfaces_and_uses_rose_derived_tints():
    palette = resolve_chat_palette(ROSE, {"bubble_style": "soft"})

    assert palette["panel"] == ROSE["panel"]
    assert palette["border"] == ROSE["mid"]
    assert palette["chip_bg"] == ROSE["input"]
    assert palette["user_bg"] != ROSE["panel"]
    assert palette["ai_bg"] != ROSE["panel"]
    assert palette["user_bg"].startswith("#") and len(palette["user_bg"]) == 7
    assert palette["ai_bg"].startswith("#") and len(palette["ai_bg"]) == 7
    # User-supplied color data is intentionally ignored; every surface comes
    # from the supplied Rose palette.
    assert "accent" not in palette


def test_minimal_style_is_flat_and_density_changes_spacing():
    minimal = resolve_chat_palette(ROSE, {"bubble_style": "minimal"})
    assert minimal["user_bg"] == ROSE["panel"]
    assert minimal["ai_bg"] == ROSE["panel"]
    assert minimal["borderwidth"] == 0

    compact = chat_density_metrics({"density": "compact"})
    spacious = chat_density_metrics({"density": "spacious"})
    assert compact["spacing3"] < spacious["spacing3"]
    assert compact["margin"] < spacious["margin"]
