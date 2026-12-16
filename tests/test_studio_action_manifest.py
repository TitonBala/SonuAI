"""Keep Studio tool schemas and dispatchers aligned without overstating coverage."""
from __future__ import annotations

import inspect
from pathlib import Path

from actions import media_studio_tools
from actions.studio_action_manifest import (
    FUTURE_STUDIO_ACTION_TARGETS,
    DOCUMENTED_UNIMPLEMENTED_VIDEO_ACTIONS,
    IMAGE_EDITOR_ACTION_GROUPS,
    IMAGE_EDITOR_ACTIONS,
    IMAGE_EDITOR_PUBLIC_ACTIONS,
    VIDEO_EDITOR_ACTION_GROUPS,
    VIDEO_EDITOR_ACTIONS,
    VIDEO_EDITOR_PUBLIC_ACTIONS,
    V2_7_6_SUPPORTED_ACTION_COUNTS,
)

ROOT = Path(__file__).resolve().parents[1]


def test_manifest_is_the_canonical_exposed_action_and_alias_map():
    assert IMAGE_EDITOR_PUBLIC_ACTIONS == tuple(IMAGE_EDITOR_ACTIONS)
    assert VIDEO_EDITOR_PUBLIC_ACTIONS == tuple(VIDEO_EDITOR_ACTIONS)
    assert len(IMAGE_EDITOR_PUBLIC_ACTIONS) == 8
    assert len(VIDEO_EDITOR_PUBLIC_ACTIONS) == 7
    assert V2_7_6_SUPPORTED_ACTION_COUNTS == {"image": 8, "video": 7}
    assert FUTURE_STUDIO_ACTION_TARGETS == {"image": 14, "video": 17}
    assert len(IMAGE_EDITOR_PUBLIC_ACTIONS) == V2_7_6_SUPPORTED_ACTION_COUNTS["image"]
    assert len(VIDEO_EDITOR_PUBLIC_ACTIONS) == V2_7_6_SUPPORTED_ACTION_COUNTS["video"]

    for specs, groups, expected_handler in (
        (
            IMAGE_EDITOR_ACTIONS,
            IMAGE_EDITOR_ACTION_GROUPS,
            "actions.media_studio_tools.image_editor",
        ),
        (
            VIDEO_EDITOR_ACTIONS,
            VIDEO_EDITOR_ACTION_GROUPS,
            "actions.media_studio_tools.video_editor",
        ),
    ):
        seen = set()
        for name, spec in specs.items():
            accepted = groups[name]
            assert accepted[0] == name
            assert accepted == (name, *spec["aliases"])
            assert len(accepted) == len(set(accepted))
            assert not (seen & set(accepted))
            seen.update(accepted)
            assert spec["handler"] == expected_handler
            assert spec["inputs"]
            assert spec["output"]
            assert spec["data_flow"]
            assert spec["evidence"]

    assert DOCUMENTED_UNIMPLEMENTED_VIDEO_ACTIONS == ("add_voiceover",)
    assert "add_voiceover" not in VIDEO_EDITOR_PUBLIC_ACTIONS
    assert all("add_voiceover" not in aliases for aliases in VIDEO_EDITOR_ACTION_GROUPS.values())


def test_video_editor_cut_alias_runs_local_trim_and_writes_output(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from core.device import gpu_compute
    from core.studio import media_apk_engine

    source = tmp_path / "source.mp4"
    source.write_bytes(b"input video placeholder")
    output = tmp_path / "trimmed.mp4"
    monkeypatch.setattr(media_apk_engine, "_find_ffmpeg_exe", lambda: "fake-ffmpeg")
    monkeypatch.setattr(
        gpu_compute, "select_best_video_encoder", lambda _exe: ("test-encoder", [])
    )
    commands = []

    def _fake_run(command, **_kwargs):
        commands.append(command)
        Path(command[-1]).write_bytes(b"test encoded output")
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(media_studio_tools.subprocess, "run", _fake_run)
    result = media_studio_tools.video_editor({
        "action": "cut",
        "video_path": str(source),
        "start_sec": 1,
        "duration_sec": 2,
        "output_path": str(output),
    })

    assert "Trimmed video" in result
    assert output.read_bytes() == b"test encoded output"
    assert commands and commands[0][0] == "fake-ffmpeg"
    assert "-ss" in commands[0] and "-t" in commands[0]


def test_dispatcher_and_model_tool_schema_consume_the_manifest():
    image_source = inspect.getsource(media_studio_tools.image_editor)
    video_source = inspect.getsource(media_studio_tools.video_editor)
    for name in IMAGE_EDITOR_ACTIONS:
        assert f'IMAGE_EDITOR_ACTION_GROUPS["{name}"]' in image_source
    for name in VIDEO_EDITOR_ACTIONS:
        assert f'VIDEO_EDITOR_ACTION_GROUPS["{name}"]' in video_source

    main_source = (ROOT / "main.py").read_text(encoding="utf-8")
    assert '"description": " | ".join(IMAGE_EDITOR_PUBLIC_ACTIONS)' in main_source
    assert '"description": " | ".join(VIDEO_EDITOR_PUBLIC_ACTIONS)' in main_source
    assert '", ".join(IMAGE_EDITOR_PUBLIC_ACTIONS)' in main_source
    assert '", ".join(VIDEO_EDITOR_PUBLIC_ACTIONS)' in main_source
