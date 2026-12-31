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


def test_all_image_editor_actions_use_separate_outputs_and_keep_source_immutable(tmp_path, monkeypatch):
    import hashlib

    import cv2
    import numpy as np
    from PIL import Image

    from actions.media_studio_tools import image_editor
    from core.device import gpu_compute
    from core.studio import beauty_engine, cinematic_lut_3d, logo_engine, media_apk_engine, project_api_hub

    source = tmp_path / "reference.png"
    source_pixels = np.zeros((48, 64, 3), dtype=np.uint8)
    source_pixels[8:40, 12:52] = (210, 90, 45)
    Image.fromarray(source_pixels).save(source)
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()

    # v2.9.5: the hub returns REAL image bytes and the generate branch
    # must save THAT subject. (The old stub returned b"" to force the
    # silent decorative-backdrop fallback — the exact fake-success
    # behavior the user reported for specific-subject requests.)
    import io as _io

    _buf = _io.BytesIO()
    Image.new("RGB", (24, 16), (20, 60, 100)).save(_buf, format="PNG")
    _png_bytes = _buf.getvalue()
    monkeypatch.setattr(
        project_api_hub, "call_project_studio_image_gen",
        lambda _prompt, **_kwargs: _png_bytes,
    )
    import actions.media_studio_tools as _mst
    monkeypatch.setattr(_mst, "_open_generated_image_viewer", lambda _dest: None)
    monkeypatch.setattr(
        gpu_compute,
        "gpu_render_artistic_backdrop",
        lambda **_kwargs: np.full((16, 24, 3), (20, 60, 100), dtype=np.uint8),
    )
    monkeypatch.setattr(cinematic_lut_3d, "apply_pro_cinematic_grade_rgb", lambda arr, **_kwargs: arr.copy())
    monkeypatch.setattr(beauty_engine, "apply_portrait_beauty_rgb", lambda arr, **_kwargs: (arr.copy(), {"faces_detected": 1}))
    monkeypatch.setattr(
        cv2,
        "grabCut",
        lambda _image, mask, _rect, _bgd, _fgd, _iterations, _mode: mask.__setitem__(slice(None), cv2.GC_PR_FGD),
    )
    monkeypatch.setattr(media_apk_engine, "_compose_hybrid_2layer_artwork", lambda image_bytes, **_kwargs: image_bytes)

    logo_dir = tmp_path / "logo_bundle"

    def _fake_logo_bundle(**kwargs):
        out_dir = Path(kwargs["out_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        png = out_dir / "transparent.png"
        svg = out_dir / "lockup.svg"
        showcase = out_dir / "showcase.png"
        Image.new("RGBA", (8, 8), (255, 0, 0, 255)).save(png)
        svg.write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8")
        Image.new("RGB", (8, 8), (20, 20, 20)).save(showcase)
        return {"logo_transparent_png": str(png), "logo_svg": str(svg), "logo_showcase_png": str(showcase)}

    monkeypatch.setattr(logo_engine, "generate_brand_logo_bundle", _fake_logo_bundle)
    generated = tmp_path / "generated.png"
    logo_result = image_editor({"action": "create_logo", "brand_name": "Northstar", "output_path": str(logo_dir)})
    generate_result = image_editor({"action": "generate", "prompt": "A quiet blue landscape", "output_path": str(generated)})
    assert "Created Luxury Brand Logo Kit" in logo_result and (logo_dir / "lockup.svg").is_file()
    assert "Generated image saved to:" in generate_result and Image.open(generated).size == (24, 16)

    cases = (
        ("beauty_retouch", {"preset": "natural_studio"}, "retouched.png"),
        ("color_grade", {"lut_preset": "teal_and_orange_cinema"}, "graded.png"),
        ("remove_background", {}, "cutout.png"),
        ("upscale_sharpen", {"scale": 1.5}, "upscaled.png"),
        ("crop_resize", {"width": 40, "height": 40}, "cropped.png"),
        ("add_typography", {"headline": "Hello", "subtext": "World"}, "titled.png"),
    )
    for action, options, filename in cases:
        output = tmp_path / filename
        result = image_editor({
            "action": action,
            "image_path": str(source),
            "output_path": str(output),
            **options,
        })
        assert output.is_file(), (action, result)
        with Image.open(output) as image:
            image.verify()
        assert str(output) in result, (action, result)

    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash


def test_video_editor_public_local_routes_write_outputs_without_mutating_sources(tmp_path, monkeypatch):
    import hashlib
    from types import SimpleNamespace

    from actions import media_studio_tools
    from core.device import gpu_compute
    from core.studio import gpu_shader_engine, media_apk_engine
    import projects

    source = tmp_path / "source.mp4"
    second = tmp_path / "second.mp4"
    source.write_bytes(b"video source one")
    second.write_bytes(b"video source two")
    source_hashes = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in (source, second)}
    monkeypatch.setattr(media_apk_engine, "_find_ffmpeg_exe", lambda: "mock-ffmpeg")
    monkeypatch.setattr(gpu_compute, "select_best_video_encoder", lambda _exe: ("mock-encoder", []))

    commands = []

    def _fake_run(command, **_kwargs):
        commands.append(command)
        Path(command[-1]).write_bytes(b"mocked ffmpeg output")
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(media_studio_tools.subprocess, "run", _fake_run)
    monkeypatch.setattr(
        gpu_shader_engine,
        "export_ffmpeg_cube_file",
        lambda _name, path: Path(path).write_text("LUT_3D_SIZE 2\\n", encoding="utf-8"),
    )

    delegated = {}
    monkeypatch.setattr(projects, "project_manager_tool", lambda params, **_kwargs: delegated.setdefault("params", params) or "Build queued")
    create_result = media_studio_tools.video_editor({
        "action": "create_video",
        "title": "Northstar story",
        "prompt": "A short cinematic launch video",
        "video_path": str(source),
    })
    assert delegated["params"]["project_kind"] == "video"
    assert str(source) in delegated["params"]["files"]
    assert create_result

    actions = (
        ("trim", {"video_path": str(source), "start_sec": 1, "duration_sec": 2}, "trimmed.mp4"),
        ("merge", {"clips": [str(source), str(second)]}, "merged.mp4"),
        ("reframe_9_16", {"video_path": str(source)}, "reframed.mp4"),
        ("speed_ramp", {"video_path": str(source), "speed": 1.5}, "sped.mp4"),
        ("color_grade_lut", {"video_path": str(source), "lut_preset": "teal_and_orange_cinema"}, "graded.mp4"),
        ("extract_audio", {"video_path": str(source)}, "audio.mp3"),
    )
    for action, options, filename in actions:
        output = tmp_path / filename
        result = media_studio_tools.video_editor({"action": action, "output_path": str(output), **options})
        assert output.is_file(), (action, result)
        assert "error" not in result.lower() and "failed" not in result.lower(), (action, result)

    assert len(commands) == len(actions)
    assert all(hashlib.sha256(path.read_bytes()).hexdigest() == digest for path, digest in source_hashes.items())
    assert not list(tmp_path.glob("*.cube")), "Temporary 3D LUT export should be removed after rendering."
