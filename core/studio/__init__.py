"""Sonu AI Universal Multi-Modal Projects Studio (`v2.2.0`).

Provides local + AI multi-modal creation, beauty, 3D LUT, 3D depth, talking lip-sync & low-token engines for Projects:
- AI Image Generation, MediaPipe/YuNet Portrait Beauty & 33³ 3D LUT Grading (`media_apk_engine`, `beauty_engine`, `cinematic_lut_3d`)
- AI Video Creation, True 3D Depth-Map Camera, Talking Portrait Lip-Sync, Bokeh DoF, Kinetic VFX & Mood Music (`animation_engine`, `cinematic_lut_3d`, `talking_avatar`, `music_composer`)
- Live Headless Runtime Smoke Verifier & Tail-Continuation Stitcher (`runtime_verifier`)
- 60%–78% Low-Token Optimization Engine (`token_optimizer`)
- Android `.apk` Packaging & Hybrid Mobile Project Compiler
- Office Document & Campaign Asset Bundling (`DELIVERABLES_MANIFEST.json`)

SECURITY INVARIANT:
Zero external social/email/messaging publishing code is permitted inside `core.studio`
or `projects.py`. All publishing is exclusively gated through Chief Agent `SONU AI`
with explicit user confirmation.
"""
from .media_apk_engine import (
    detect_project_modalities,
    run_image_studio_agent,
    run_video_studio_agent,
    run_android_apk_packager,
    run_office_and_draft_bundler,
    write_deliverables_manifest,
)
from .beauty_engine import apply_portrait_beauty, apply_portrait_beauty_rgb, detect_beauty_request_and_preset
from .cinematic_lut_3d import (
    CINEMATIC_3D_LUTS,
    apply_3d_lut_trilinear,
    apply_pro_cinematic_grade_rgb,
    build_procedural_3d_lut,
    estimate_scene_depth_map,
    render_cinema_transition_rgb,
    render_true_3d_depth_camera_frame,
)
from .token_optimizer import (
    FrameDiffVisionGate,
    compact_live_tool_declarations,
    get_frame_diff_vision_gate,
    get_studio_prompt_cache,
    get_token_ledger,
    is_explicit_language_switch_command,
)
from .talking_avatar import (
    extract_audio_viseme_envelope,
    extract_portrait_talking_rig,
    render_talking_portrait_frame,
    wants_talking_portrait_mode,
)
from .runtime_verifier import (
    detect_truncated_code_file,
    stitch_truncated_file_if_needed,
    verify_live_runtime_and_dom_wiring,
)

__all__ = [
    "detect_project_modalities",
    "run_image_studio_agent",
    "run_video_studio_agent",
    "run_android_apk_packager",
    "run_office_and_draft_bundler",
    "write_deliverables_manifest",
    "apply_portrait_beauty",
    "apply_portrait_beauty_rgb",
    "detect_beauty_request_and_preset",
    "CINEMATIC_3D_LUTS",
    "apply_3d_lut_trilinear",
    "apply_pro_cinematic_grade_rgb",
    "build_procedural_3d_lut",
    "estimate_scene_depth_map",
    "render_cinema_transition_rgb",
    "render_true_3d_depth_camera_frame",
    "FrameDiffVisionGate",
    "get_frame_diff_vision_gate",
    "get_studio_prompt_cache",
    "get_token_ledger",
]
