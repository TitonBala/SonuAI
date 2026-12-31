"""Current routed image/video editing helpers for SonuAI Studio.

The public action names, aliases, inputs, outputs, data-flow, and known test
evidence live in ``actions/studio_action_manifest.py``. The action count in
that manifest is the set currently dispatched, not the larger release target.
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Optional

from actions.studio_action_manifest import (
    IMAGE_EDITOR_ACTION_GROUPS,
    IMAGE_EDITOR_DEFAULT_ACTION,
    VIDEO_EDITOR_ACTION_GROUPS,
    VIDEO_EDITOR_DEFAULT_ACTION,
)


def _default_studio_output_dir(sub: str = "Images") -> Path:
    home = Path.home()
    out = home / "Pictures" / "SonuStudio" if sub == "Images" else home / "Videos" / "SonuStudio"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _resolve_existing_file(raw_path: str) -> Optional[Path]:
    if not (raw_path or "").strip():
        return None
    p = Path(raw_path).expanduser()
    if p.is_file():
        return p.resolve()
    try:
        from actions.file_controller import _resolve_path
        rp = _resolve_path(raw_path, fuzzy_existing=True)
        if rp.is_file():
            return rp.resolve()
    except Exception:
        pass
    return None


def _open_generated_image_viewer(dest) -> None:
    """Show a freshly generated image in its own Sonu native window
    (reused/navigated on repeat generations). Never raises."""
    try:
        from core.media.native_window import get_window_manager

        mgr = get_window_manager()
        url = Path(dest).resolve().as_uri()
        mgr.open_window(
            "image_viewer", url, title="Sonu AI \u2022 Image",
            width=1000, height=760, hidden=False, timeout=15.0,
        )
    except Exception:
        pass


def image_editor(parameters: dict, response=None, player=None, session_memory=None) -> str:
    """Dispatch a public image action; see the Studio action manifest for its contract."""
    import cv2
    import numpy as np
    from PIL import Image

    params = parameters or {}
    action = str(params.get("action") or IMAGE_EDITOR_DEFAULT_ACTION).strip().lower()
    src_raw = str(params.get("image_path") or params.get("path") or params.get("input_path") or "").strip()
    out_raw = str(params.get("output_path") or "").strip()
    prompt = str(params.get("prompt") or params.get("description") or "").strip()
    ts = int(time.time())

    # 1. Luxury Brand Logo Studio
    if action in IMAGE_EDITOR_ACTION_GROUPS["create_logo"]:
        from core.studio.logo_engine import generate_brand_logo_bundle
        brand = str(params.get("brand_name") or params.get("title") or prompt or "Sonu Brand").strip()[:36]
        tagline = str(params.get("tagline") or "").strip()
        primary = str(params.get("primary_color") or "#f43f7e").strip()
        accent = str(params.get("accent_color") or "#6366f1").strip()
        out_dir = Path(out_raw) if out_raw else (_default_studio_output_dir("Images") / f"Logo_{brand.replace(' ', '_')}_{ts}")
        bundle = generate_brand_logo_bundle(
            brand_name=brand,
            industry_or_prompt=prompt or brand,
            out_dir=out_dir,
            primary_hex=primary,
            accent_hex=accent,
            tagline=tagline,
        )
        return (
            f"Created Luxury Brand Logo Kit for '{brand}':\n"
            f"- Transparent HD PNG (1024x1024): {bundle['logo_transparent_png']}\n"
            f"- Vector SVG Lockup: {bundle['logo_svg']}\n"
            f"- Brand Showcase Card: {bundle['logo_showcase_png']}"
        )

    # 2. AI Scene / Poster Generation
    if action in IMAGE_EDITOR_ACTION_GROUPS["generate"]:
        if not prompt:
            return "Please provide a prompt describing the image to generate."
        from core.studio.project_api_hub import call_project_studio_image_gen

        def _hub_log(_m):
            try:
                if player is not None and hasattr(player, "write_log"):
                    player.write_log(f"SYS: {_m}")
            except Exception:
                pass

        # v2.9.5: the SPECIFIC subject the user named is the point. Pass
        # the prompt through faithfully and surface provider failures —
        # never silently substitute a random decorative backdrop (that
        # fake-success is why specific-subject requests "did nothing").
        raw_bytes = call_project_studio_image_gen(prompt, log=_hub_log)
        if not raw_bytes:
            _hub_log("Studio Image: no provider returned artwork — retrying once…")
            raw_bytes = call_project_studio_image_gen(prompt, log=_hub_log)
        if not raw_bytes:
            return (
                "Image generation failed: no image provider returned artwork. "
                "Check Settings -> API keys / provider quota, then ask again. "
                f"Requested subject: {prompt[:140]}"
            )
        im = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        arr = np.asarray(im, dtype=np.uint8)

        lut_preset = str(params.get("lut_preset") or "").strip()
        if lut_preset:
            from core.studio.cinematic_lut_3d import apply_pro_cinematic_grade_rgb
            arr = apply_pro_cinematic_grade_rgb(arr, lut_name=lut_preset, lut_intensity=0.82)

        dest = Path(out_raw) if out_raw else (_default_studio_output_dir("Images") / f"Sonu_AI_Artwork_{ts}.png")
        dest.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(arr).save(dest, format="PNG", optimize=True)
        _open_generated_image_viewer(dest)
        return f"Generated image saved to: {dest} ({arr.shape[1]}x{arr.shape[0]})"

    # All remaining operations edit an existing image!
    src_path = _resolve_existing_file(src_raw)
    if src_path is None:
        return f"Source image not found: '{src_raw}'. Please specify a valid image_path."

    im_in = Image.open(src_path)
    rgb = np.asarray(im_in.convert("RGB"), dtype=np.uint8)

    if action in IMAGE_EDITOR_ACTION_GROUPS["beauty_retouch"]:
        from core.studio.beauty_engine import apply_portrait_beauty_rgb
        preset = str(params.get("preset") or "natural_studio").strip()
        out_rgb, meta = apply_portrait_beauty_rgb(rgb, preset=preset)
        dest = Path(out_raw) if out_raw else src_path.with_name(f"{src_path.stem}_retouched.png")
        Image.fromarray(out_rgb).save(dest, format="PNG", optimize=True)
        return f"Portrait beauty retouch ('{preset}', faces={meta.get('faces_detected', 0)}) saved to: {dest}"

    if action in IMAGE_EDITOR_ACTION_GROUPS["color_grade"]:
        from core.studio.cinematic_lut_3d import apply_pro_cinematic_grade_rgb, CINEMATIC_3D_LUTS
        lut_name = str(params.get("lut_preset") or "teal_and_orange_cinema").strip()
        if lut_name not in CINEMATIC_3D_LUTS:
            lut_name = "teal_and_orange_cinema"
        strength = float(params.get("intensity", 0.85))
        graded = apply_pro_cinematic_grade_rgb(rgb, lut_name=lut_name, lut_intensity=strength, halation=0.22)
        dest = Path(out_raw) if out_raw else src_path.with_name(f"{src_path.stem}_{lut_name}.png")
        Image.fromarray(graded).save(dest, format="PNG", optimize=True)
        return f"Applied 33³ 3D LUT '{lut_name}' (intensity={strength:.2f}) → saved to: {dest}"

    if action in IMAGE_EDITOR_ACTION_GROUPS["remove_background"]:
        h, w = rgb.shape[:2]
        mask = np.zeros((h, w), np.uint8)
        bgd_model = np.zeros((1, 65), np.float64)
        fgd_model = np.zeros((1, 65), np.float64)
        rect = (max(1, int(w * 0.06)), max(1, int(h * 0.05)), max(10, int(w * 0.88)), max(10, int(h * 0.90)))
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        cv2.grabCut(bgr, mask, rect, bgd_model, fgd_model, 4, cv2.GC_INIT_WITH_RECT)
        fg_mask = np.where((mask == 2) | (mask == 0), 0, 255).astype(np.uint8)
        fg_mask = cv2.GaussianBlur(fg_mask, (5, 5), 1.2)
        rgba = np.dstack([rgb, fg_mask])
        dest = Path(out_raw) if out_raw else src_path.with_name(f"{src_path.stem}_transparent_cutout.png")
        Image.fromarray(rgba, mode="RGBA").save(dest, format="PNG", optimize=True)
        return f"Removed background cleanly (transparent RGBA PNG) → saved to: {dest}"

    if action in IMAGE_EDITOR_ACTION_GROUPS["upscale_sharpen"]:
        scale = float(params.get("scale", 2.0))
        scale = max(1.0, min(4.0, scale))
        nh, nw = int(rgb.shape[0] * scale), int(rgb.shape[1] * scale)
        u_src = cv2.UMat(rgb) if cv2.ocl.haveOpenCL() else rgb
        u_up = cv2.resize(u_src, (nw, nh), interpolation=cv2.INTER_LANCZOS4)
        u_blur = cv2.GaussianBlur(u_up, (0, 0), 1.5)
        u_sharp = cv2.addWeighted(u_up, 1.42, u_blur, -0.42, 0)
        res_arr = u_sharp.get() if hasattr(u_sharp, "get") else u_sharp
        dest = Path(out_raw) if out_raw else src_path.with_name(f"{src_path.stem}_upscaled_{int(scale)}x.png")
        Image.fromarray(res_arr).save(dest, format="PNG", optimize=True)
        return f"GPU Upscaled & Sharpened ({nw}x{nh}) → saved to: {dest}"

    if action in IMAGE_EDITOR_ACTION_GROUPS["crop_resize"]:
        ratio = str(params.get("aspect_ratio") or "9:16").strip()
        rmap = {"1:1": (1080, 1080), "9:16": (1080, 1920), "16:9": (1920, 1080), "4:5": (1080, 1350)}
        tw = int(params.get("width") or rmap.get(ratio, (1080, 1080))[0])
        th = int(params.get("height") or rmap.get(ratio, (1080, 1080))[1])
        sw, sh = im_in.size
        sc = max(tw / max(1, sw), th / max(1, sh))
        nw, nh = int(sw * sc), int(sh * sc)
        im_r = im_in.convert("RGB").resize((nw, nh), Image.Resampling.LANCZOS)
        lx, ly = (nw - tw) // 2, (nh - th) // 2
        im_c = im_r.crop((lx, ly, lx + tw, ly + th))
        dest = Path(out_raw) if out_raw else src_path.with_name(f"{src_path.stem}_{tw}x{th}.png")
        im_c.save(dest, format="PNG", optimize=True)
        return f"Smart cover-cropped & resized to {tw}x{th} → saved to: {dest}"

    if action in IMAGE_EDITOR_ACTION_GROUPS["add_typography"]:
        from core.studio.media_apk_engine import _compose_hybrid_2layer_artwork
        headline = str(params.get("headline") or params.get("text") or prompt).strip()
        subtext = str(params.get("subtext") or "").strip()
        buf_in = io.BytesIO()
        im_in.convert("RGB").save(buf_in, format="PNG")
        out_b = _compose_hybrid_2layer_artwork(
            buf_in.getvalue(),
            headline=headline,
            subtext=subtext,
            width=im_in.width,
            height=im_in.height,
        )
        dest = Path(out_raw) if out_raw else src_path.with_name(f"{src_path.stem}_titled.png")
        dest.write_bytes(out_b)
        return f"Added crisp studio typography overlay → saved to: {dest}"

    return f"Unknown image_editor action '{action}'."


def video_editor(parameters: dict, response=None, player=None, session_memory=None) -> str:
    """Dispatch a public video action; see the Studio action manifest for its contract."""
    from core.device.gpu_compute import select_best_video_encoder
    from core.studio.media_apk_engine import _find_ffmpeg_exe

    params = parameters or {}
    action = str(params.get("action") or VIDEO_EDITOR_DEFAULT_ACTION).strip().lower()
    src_raw = str(params.get("video_path") or params.get("path") or params.get("input_path") or "").strip()
    out_raw = str(params.get("output_path") or "").strip()
    ts = int(time.time())

    # Route full multi-scene video creation directly through Project Studio (with Video <-> Image Agent collaboration!)
    if action in VIDEO_EDITOR_ACTION_GROUPS["create_video"]:
        import projects as _pmod
        title = str(params.get("title") or "Cinema Video Studio").strip()
        brief = str(params.get("prompt") or params.get("description") or title).strip()
        files = [src_raw] if src_raw and os.path.exists(src_raw) else []
        return _pmod.project_manager_tool(
            {
                "action": "create_and_build",
                "title": title,
                "project_kind": "video",
                "intro": brief,
                "files": files,
                "wait": False,
            },
            ui=player,
        )

    ffmpeg_exe = _find_ffmpeg_exe()
    if not ffmpeg_exe:
        return "FFmpeg binary not found for timeline editing."
    enc_name, enc_flags = select_best_video_encoder(ffmpeg_exe)

    if action in VIDEO_EDITOR_ACTION_GROUPS["merge"]:
        raw_clips = list(params.get("clips") or [])
        resolved = [_resolve_existing_file(str(c)) for c in raw_clips]
        valid = [p for p in resolved if p is not None]
        if len(valid) < 2:
            return "Provide at least 2 valid video paths in `clips` to merge."
        dest = Path(out_raw) if out_raw else (_default_studio_output_dir("Videos") / f"Sonu_Merged_{ts}.mp4")
        list_txt = dest.with_suffix(".concat.txt")
        list_txt.write_text(
            "\n".join(f"file '{str(p).replace(chr(39), '')}'" for p in valid),
            encoding="utf-8",
        )
        cmd = [
            ffmpeg_exe, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(list_txt),
            *enc_flags, "-c:a", "aac", "-b:a", "192k", str(dest),
        ]
        kw = {"capture_output": True, "timeout": 180}
        if sys.platform == "win32":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        res = subprocess.run(cmd, **kw)
        list_txt.unlink(missing_ok=True)
        if res.returncode == 0 and dest.is_file():
            return f"Merged {len(valid)} clips via GPU ({enc_name}) → {dest}"
        return f"Merge error: {(res.stderr or b'').decode('utf-8', 'ignore')[:200]}"

    src_v = _resolve_existing_file(src_raw)
    if src_v is None:
        return f"Source video not found: '{src_raw}'."

    kw_run: dict[str, Any] = {"capture_output": True, "timeout": 240}
    if sys.platform == "win32":
        kw_run["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    if action in VIDEO_EDITOR_ACTION_GROUPS["trim"]:
        start_s = float(params.get("start_sec", 0.0))
        end_s = float(params.get("end_sec", 0.0))
        dur_s = float(params.get("duration_sec", 0.0))
        if dur_s <= 0 and end_s > start_s:
            dur_s = end_s - start_s
        dest = Path(out_raw) if out_raw else src_v.with_name(f"{src_v.stem}_trimmed.mp4")
        t_args = ["-t", f"{dur_s:.2f}"] if dur_s > 0 else []
        cmd = [
            ffmpeg_exe, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{start_s:.2f}", "-i", str(src_v), *t_args,
            *enc_flags, "-c:a", "aac", "-b:a", "192k", str(dest),
        ]
        res = subprocess.run(cmd, **kw_run)
        if res.returncode == 0 and dest.is_file():
            return f"Trimmed video ({start_s:.1f}s, {enc_name}) → {dest}"
        return f"Trim failed: {(res.stderr or b'').decode('utf-8', 'ignore')[:200]}"

    if action in VIDEO_EDITOR_ACTION_GROUPS["reframe_9_16"]:
        dest = Path(out_raw) if out_raw else src_v.with_name(f"{src_v.stem}_9x16_Reels.mp4")
        vf = (
            "split[bg][fg];"
            "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:4[bg2];"
            "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[fg2];"
            "[bg2][fg2]overlay=(W-w)/2:(H-h)/2"
        )
        cmd = [
            ffmpeg_exe, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src_v), "-vf", vf, *enc_flags, "-c:a", "copy", str(dest),
        ]
        res = subprocess.run(cmd, **kw_run)
        if res.returncode == 0 and dest.is_file():
            return f"Reframed to 9:16 TikTok/Reels glass layout ({enc_name}) → {dest}"
        return f"Reframe error: {(res.stderr or b'').decode('utf-8', 'ignore')[:200]}"

    if action in VIDEO_EDITOR_ACTION_GROUPS["speed_ramp"]:
        spd = max(0.5, min(2.0, float(params.get("speed", 1.5))))
        dest = Path(out_raw) if out_raw else src_v.with_name(f"{src_v.stem}_{spd:.2f}x.mp4")
        pts = 1.0 / spd
        cmd = [
            ffmpeg_exe, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src_v),
            "-filter:v", f"setpts={pts:.4f}*PTS",
            "-filter:a", f"atempo={spd:.4f}",
            *enc_flags, "-c:a", "aac", str(dest),
        ]
        res = subprocess.run(cmd, **kw_run)
        if res.returncode == 0 and dest.is_file():
            return f"Changed playback speed to {spd:.2f}x ({enc_name}) → {dest}"
        return f"Speed change failed: {(res.stderr or b'').decode('utf-8', 'ignore')[:200]}"

    if action in VIDEO_EDITOR_ACTION_GROUPS["color_grade_lut"]:
        from core.studio.gpu_shader_engine import export_ffmpeg_cube_file
        lut_name = str(params.get("lut_preset") or "teal_and_orange_cinema").strip()
        dest = Path(out_raw) if out_raw else src_v.with_name(f"{src_v.stem}_{lut_name}.mp4")
        cube_p = dest.with_suffix(".cube")
        export_ffmpeg_cube_file(lut_name, cube_p)
        cube_esc = str(cube_p).replace("\\", "/").replace(":", "\\:")
        cmd = [
            ffmpeg_exe, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src_v), "-vf", f"lut3d='{cube_esc}'",
            *enc_flags, "-c:a", "copy", str(dest),
        ]
        res = subprocess.run(cmd, **kw_run)
        cube_p.unlink(missing_ok=True)
        if res.returncode == 0 and dest.is_file():
            return f"Graded video with 33³ 3D LUT '{lut_name}' ({enc_name}) → {dest}"
        return f"Color grade error: {(res.stderr or b'').decode('utf-8', 'ignore')[:200]}"

    if action in VIDEO_EDITOR_ACTION_GROUPS["extract_audio"]:
        dest = Path(out_raw) if out_raw else src_v.with_suffix(".mp3")
        cmd = [
            ffmpeg_exe, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src_v), "-vn", "-acodec", "libmp3lame", "-b:a", "192k", str(dest),
        ]
        res = subprocess.run(cmd, **kw_run)
        if res.returncode == 0 and dest.is_file():
            return f"Extracted MP3 audio → {dest}"
        return f"Audio extraction error: {(res.stderr or b'').decode('utf-8', 'ignore')[:200]}"

    return f"Unknown video_editor action '{action}'."
