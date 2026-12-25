from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("choices", ([False], [True, False]))
def test_social_media_image_never_reaches_cloud_after_missing_or_revoked_consent(
    tmp_path: Path, monkeypatch, choices
):
    from core import privacy
    from core.studio import social_agent
    import providers

    image_path = tmp_path / "private-reference.png"
    image_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"private-image-bytes" * 8)
    image_calls: list[bytes] = []

    def vision_generate(_model, contents, **_kwargs):
        image_calls.append(contents[0].inline_data.data)
        return SimpleNamespace(text="caption")

    fake_api = SimpleNamespace(
        get_all_keys=lambda: [],
        generate_text=lambda *_args, **_kwargs: SimpleNamespace(text=""),
        vision_generate=vision_generate,
    )
    monkeypatch.setitem(sys.modules, "api_keys", fake_api)
    monkeypatch.setattr(providers, "load_config", lambda: {"groq_api_key": ""})
    values = iter(choices)
    monkeypatch.setattr(privacy, "is_enabled", lambda control: next(values, False) if control == "cloud_vision" else True)

    out = social_agent.call_social_google_groq_llm(
        system="Write a short caption.",
        user="Caption this local image.",
        media_path=str(image_path),
    )
    assert out == ""
    assert image_calls == []
