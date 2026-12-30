"""Canonical inventory for the currently exposed Studio tool actions.

The user has frozen the V2.7.6 supported scope at the existing 8 image + 7
video routes. The earlier 14 image + 17 video count remains a future target,
not a V2.7.6 acceptance gate or implementation claim. Keep aliases, public
action enums, and current evidence notes here so schema/dispatcher drift is
testable; do not expose speculative routes.
"""
from __future__ import annotations


FUTURE_STUDIO_ACTION_TARGETS = {"image": 14, "video": 17}

# ``aliases`` are accepted by the implementation but intentionally omitted
# from the public model-tool enum. ``evidence`` only describes current tests;
# engine-level tests are not represented as end-to-end wrapper coverage.
_IMAGE_ACTION_SPECS = (
    {
        "name": "generate",
        "aliases": ("create",),
        "inputs": ("prompt", "output_path", "lut_preset"),
        "output": "PNG image file",
        "data_flow": "Prompt-only text-to-image; source-image upload is not involved.",
        "evidence": "Offline image_editor success/fallback path is covered by tests/test_studio_action_manifest.py::test_all_image_editor_actions_use_separate_outputs_and_keep_source_immutable; provider quality is not tested.",
    },
    {
        "name": "create_logo",
        "aliases": ("logo", "generate_logo"),
        "inputs": ("brand_name", "tagline", "primary_color", "accent_color", "output_path"),
        "output": "Transparent PNG, SVG lockup, and showcase PNG",
        "data_flow": "Local logo bundle generation; no screen/camera capture.",
        "evidence": "Logo engine output is tested in tests/test_v230_comprehensive_upgrades.py; wrapper dispatch is covered by tests/test_studio_action_manifest.py::test_all_image_editor_actions_use_separate_outputs_and_keep_source_immutable.",
    },
    {
        "name": "beauty_retouch",
        "aliases": ("retouch", "enhance_portrait"),
        "inputs": ("image_path", "preset", "output_path"),
        "output": "Retouched PNG image file",
        "data_flow": "Local processing of a user-provided image file.",
        "evidence": "Wrapper success, separate output and source immutability are covered by tests/test_studio_action_manifest.py::test_all_image_editor_actions_use_separate_outputs_and_keep_source_immutable; face-quality behavior needs visual acceptance.",
    },
    {
        "name": "color_grade",
        "aliases": ("apply_lut", "filter"),
        "inputs": ("image_path", "lut_preset", "intensity", "output_path"),
        "output": "Color-graded PNG image file",
        "data_flow": "Local processing of a user-provided image file.",
        "evidence": "Direct image-editor success path in tests/test_v230_comprehensive_upgrades.py; all-route/source-immutability smoke is also covered in tests/test_studio_action_manifest.py.",
    },
    {
        "name": "remove_background",
        "aliases": ("remove_bg", "cutout"),
        "inputs": ("image_path", "output_path"),
        "output": "RGBA PNG image file",
        "data_flow": "Local OpenCV processing of a user-provided image file.",
        "evidence": "Mocked GrabCut wrapper output and source immutability are covered in tests/test_studio_action_manifest.py; segmentation quality requires visual acceptance.",
    },
    {
        "name": "upscale_sharpen",
        "aliases": ("upscale", "sharpen"),
        "inputs": ("image_path", "scale", "output_path"),
        "output": "Upscaled PNG image file",
        "data_flow": "Local OpenCV processing of a user-provided image file.",
        "evidence": "Local OpenCV wrapper output and source immutability are covered in tests/test_studio_action_manifest.py; visual fidelity is not certified.",
    },
    {
        "name": "crop_resize",
        "aliases": ("crop", "resize"),
        "inputs": ("image_path", "aspect_ratio", "width", "height", "output_path"),
        "output": "Resized/cropped PNG image file",
        "data_flow": "Local processing of a user-provided image file.",
        "evidence": "Direct crop/resize coverage in tests/test_v230_comprehensive_upgrades.py and tests/test_studio_action_manifest.py; source immutability is checked by the latter.",
    },
    {
        "name": "add_typography",
        "aliases": ("add_text", "watermark"),
        "inputs": ("image_path", "headline", "subtext", "output_path"),
        "output": "PNG image file with text overlay",
        "data_flow": "Local processing of a user-provided image file.",
        "evidence": "Wrapper routing/output and source immutability are covered with a deterministic renderer stub in tests/test_studio_action_manifest.py; rendered text quality needs review.",
    },
)

_VIDEO_ACTION_SPECS = (
    {
        "name": "create_video",
        "aliases": ("generate", "create"),
        "inputs": ("title", "prompt", "video_path", "output_path"),
        "output": "Project build request; output is asynchronous and owned by project_manager.",
        "data_flow": "May delegate to configured project/media providers; not a local-only guarantee.",
        "evidence": "Project-manager delegation and source reference preservation are covered with a mock in tests/test_studio_action_manifest.py; provider/render acceptance is separate.",
    },
    {
        "name": "trim",
        "aliases": ("cut",),
        "inputs": ("video_path", "start_sec", "end_sec", "duration_sec", "output_path"),
        "output": "Trimmed MP4 video file",
        "data_flow": "Local FFmpeg processing of a user-provided video file.",
        "evidence": "Alias `cut` is covered by tests/test_studio_action_manifest.py::test_video_editor_cut_alias_runs_local_trim_and_writes_output; real FFmpeg output remains unverified here.",
    },
    {
        "name": "merge",
        "aliases": (),
        "inputs": ("clips", "output_path"),
        "output": "Merged MP4 video file",
        "data_flow": "Local FFmpeg processing of user-provided video files.",
        "evidence": "Mocked FFmpeg wrapper output and source immutability are covered in tests/test_studio_action_manifest.py; actual mux/decode acceptance remains open.",
    },
    {
        "name": "reframe_9_16",
        "aliases": ("vertical", "tiktok_reframe"),
        "inputs": ("video_path", "output_path"),
        "output": "Reframed 9:16 MP4 video file",
        "data_flow": "Local FFmpeg processing of a user-provided video file.",
        "evidence": "Mocked FFmpeg wrapper output and source immutability are covered in tests/test_studio_action_manifest.py; aspect/crop quality and decode remain separate acceptance.",
    },
    {
        "name": "speed_ramp",
        "aliases": ("speed",),
        "inputs": ("video_path", "speed", "output_path"),
        "output": "Speed-adjusted MP4 video file",
        "data_flow": "Local FFmpeg processing of a user-provided video file.",
        "evidence": "Mocked FFmpeg wrapper output and source immutability are covered in tests/test_studio_action_manifest.py; real audio/video sync needs media acceptance.",
    },
    {
        "name": "color_grade_lut",
        "aliases": ("color_grade", "apply_lut"),
        "inputs": ("video_path", "lut_preset", "output_path"),
        "output": "LUT-graded MP4 video file",
        "data_flow": "Local FFmpeg processing of a user-provided video file.",
        "evidence": "Mocked FFmpeg and temporary-LUT cleanup are covered in tests/test_studio_action_manifest.py; actual color/render quality is unverified.",
    },
    {
        "name": "extract_audio",
        "aliases": ("mp3",),
        "inputs": ("video_path", "output_path"),
        "output": "MP3 audio file",
        "data_flow": "Local FFmpeg processing of a user-provided video file.",
        "evidence": "Mocked FFmpeg wrapper output and source immutability are covered in tests/test_studio_action_manifest.py; actual audio decode/listen check remains open.",
    },
)


def _index_specs(specs: tuple[dict, ...], handler: str) -> dict[str, dict]:
    return {
        spec["name"]: {**spec, "handler": handler}
        for spec in specs
    }


IMAGE_EDITOR_ACTIONS = _index_specs(
    _IMAGE_ACTION_SPECS, "actions.media_studio_tools.image_editor"
)
VIDEO_EDITOR_ACTIONS = _index_specs(
    _VIDEO_ACTION_SPECS, "actions.media_studio_tools.video_editor"
)

IMAGE_EDITOR_ACTION_GROUPS = {
    name: (name, *spec["aliases"]) for name, spec in IMAGE_EDITOR_ACTIONS.items()
}
VIDEO_EDITOR_ACTION_GROUPS = {
    name: (name, *spec["aliases"]) for name, spec in VIDEO_EDITOR_ACTIONS.items()
}

IMAGE_EDITOR_PUBLIC_ACTIONS = tuple(IMAGE_EDITOR_ACTIONS)
VIDEO_EDITOR_PUBLIC_ACTIONS = tuple(VIDEO_EDITOR_ACTIONS)
V2_7_6_SUPPORTED_ACTION_COUNTS = {
    "image": len(IMAGE_EDITOR_PUBLIC_ACTIONS),
    "video": len(VIDEO_EDITOR_PUBLIC_ACTIONS),
}
IMAGE_EDITOR_DEFAULT_ACTION = "generate"
VIDEO_EDITOR_DEFAULT_ACTION = "trim"

# A historical module-header claim; it has no dispatcher branch or
# model-tool schema action and is tracked here as unimplemented.
DOCUMENTED_UNIMPLEMENTED_VIDEO_ACTIONS = ("add_voiceover",)
