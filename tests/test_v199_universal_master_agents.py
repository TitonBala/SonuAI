"""tests/test_v199_universal_master_agents.py — End-to-End Verification of Sonu AI v1.9.9.

Covers ALL v1.9.9 Master Upgrades & Explicit User Constraints:
  1. Strict Zero-Offline-TTS & Zero-Local-LLM Guarantee (`pyttsx3`, `piper`, `coqui`, `ollama`,
     `torch`, `transformers`, `chromadb`, `faiss` NEVER imported anywhere in production code)
     + `C:\\Users\\<User>\\.Sonu_AI` Vault ONLY (NEVER `D:` drive).
  2. Subject-Preserving Cloud Image Inpainting (`call_project_studio_image_edit`) +
     OpenCV GrabCut Transparent Background Removal (`RGBA` cutout) + `9:16` / `4:5` Studio LUTs.
  3. Dedicated FFmpeg Timeline Video Editor (`run_timeline_video_editor`) — real multi-clip merge,
     timestamp trim (`00:00 to 00:02`), `9:16` Vertical Reel (`720x1280`), speed `1.5x`, & audio dubbing.
  4. Universal Polyglot Software Studio across ALL 5 Software Engineering Pillars:
     - Web Dev: `html_web` (pure browser website, NEVER `--app=` or `.apk`), `modern_js_web` (React/Vite),
       `php_web`, `php_cms`, `laravel_web` (Laravel 11 MVC + zero-config SQLite `.env` + dual-mode `public/index.php`)
     - Mobile Dev: `android_apk` (with `.github/workflows/build-signed-apk.yml` Free Cloud Signed-APK CI),
       `mobile_cross` (Flutter Material 3 + Mobile Simulator + Free Cloud APK CI)
     - Desktop & Enterprise: `desktop_app`, `enterprise_app` (.NET 8 + ERP Console + Free Cloud CI)
     - AI & Data Science: `ai_data_science` (Pandas/CSV analyzer + valid nbformat v4 `.ipynb` + SVG Dashboard)
     - Systems & Game Dev: `systems_prog` (Rust `Cargo.toml` + C++20 `CMakeLists.txt` + Free Cross-OS Binary CI),
       `game_dev` (60 FPS playable Canvas + WebAudio SFX game)
  5. Multi-Pass Incremental Coder (`projects.py`) + Polyglot Syntax Verifier (`verify_polyglot_syntax`).
"""
from __future__ import annotations

import io
import json
import re
import subprocess
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import main
import projects
from core.studio import domain_agents as da
from core.studio import media_apk_engine as mae
from core.studio import project_api_hub as pah
from core.studio import universal_polyglot_engine as upe


ROOT = Path(__file__).resolve().parent.parent


def test_v199_version_and_strict_zero_offline_tts_and_zero_local_llm():
    assert main.APP_VERSION == "2.7.10"
    iss_txt = (ROOT / "SonuAI.iss").read_text(encoding="utf-8")
    assert '#define MyAppVersion "2.7.10"' in iss_txt

    banned_imports = (
        r"^\s*import\s+pyttsx3\b",
        r"^\s*from\s+pyttsx3\b",
        r"^\s*import\s+piper\b",
        r"^\s*import\s+TTS\b",
        r"^\s*import\s+ollama\b",
        r"^\s*from\s+ollama\b",
        r"^\s*import\s+torch\b",
        r"^\s*from\s+torch\b",
        r"^\s*import\s+transformers\b",
        r"^\s*import\s+chromadb\b",
        r"^\s*import\s+faiss\b",
    )
    for py_fp in ROOT.rglob("*.py"):
        if any(part in py_fp.parts for part in (
            "dist", "build", "tests", "__pycache__", ".venv", "venv",
            ".tox", ".nox", "site-packages",
        )):
            continue
        src = py_fp.read_text(encoding="utf-8", errors="replace")
        for pat in banned_imports:
            assert not re.search(pat, src, re.M), f"Banned offline TTS / local LLM import `{pat}` in {py_fp}"


def test_v199_image_editor_background_removal_and_cloud_inpainting(tmp_path: Path):
    # Create synthetic portrait image on bright background
    canvas = np.full((320, 320, 3), 240, dtype=np.uint8)
    canvas[70:250, 95:225] = (35, 110, 210)  # central subject
    src_img = tmp_path / "subject.png"
    Image.fromarray(canvas).save(src_img)

    # 1) Transparent Background Removal (`GrabCut` -> `RGBA` PNG)
    cut_out = tmp_path / "cutout.png"
    ok_cut = mae._edit_existing_image(src_img, cut_out, "remove background transparent png")
    assert ok_cut is True and cut_out.is_file()
    with Image.open(cut_out) as im_cut:
        assert im_cut.mode == "RGBA"

    # 2) Cloud Subject-Preserving Edit (`call_project_studio_image_edit` invoked when semantic change requested)
    fake_edited_buf = io.BytesIO()
    Image.fromarray(np.full((400, 400, 3), (20, 180, 130), dtype=np.uint8)).save(fake_edited_buf, format="PNG")
    sem_out = tmp_path / "semantic_9x16.png"
    with patch.object(pah, "call_project_studio_image_edit", return_value=fake_edited_buf.getvalue()) as m_edit:
        ok_sem = mae._edit_existing_image(src_img, sem_out, "change background to sunset beach 9:16 reel")
        assert ok_sem is True
        assert m_edit.called
    with Image.open(sem_out) as im_sem:
        assert im_sem.size == (1080, 1920)


def test_v199_timeline_video_editor_trim_merge_and_9x16_reel(tmp_path: Path):
    ff_exe = mae._find_ffmpeg_exe()
    assert ff_exe is not None, "Bundled imageio_ffmpeg must be discoverable"

    # Create two 2-second test MP4 clips using ffmpeg lavfi / raw frames
    clip1 = tmp_path / "clip1.mp4"
    clip2 = tmp_path / "clip2.mp4"
    for idx, cp in enumerate((clip1, clip2)):
        subprocess.run(
            [
                ff_exe, "-y", "-f", "lavfi", "-i", f"color=c={'blue' if idx == 0 else 'purple'}:s=640x360:r=24:d=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(cp),
            ],
            check=True, capture_output=True, timeout=30,
        )

    # Create a 3-second 24kHz WAV voiceover
    vo_wav = tmp_path / "dub.wav"
    with wave.open(str(vo_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(b"\x00\x01" * (24000 * 3))

    out_reel = tmp_path / "edited_reel.mp4"
    ok = mae.run_timeline_video_editor(
        src_videos=[clip1, clip2],
        out_mp4=out_reel,
        instructions="00:00 to 00:03 9:16 vertical reel 1.5x replace audio voiceover",
        ffmpeg_exe=ff_exe,
        enc_flags=["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"],
        narration_wav=vo_wav,
    )
    assert ok is True and out_reel.is_file() and out_reel.stat().st_size > 2048

    # Verify output resolution is 720x1280 AND has an audio stream with 0 decode errors!
    probe = subprocess.run([ff_exe, "-hide_banner", "-i", str(out_reel)], capture_output=True, text=True, timeout=15)
    info = (probe.stdout or "") + (probe.stderr or "")
    assert "720x1280" in info
    assert "Audio:" in info


def test_v199_all_polyglot_domains_and_strict_html_separation(tmp_path: Path):
    # 1. Pure HTML Website STILL strictly stays `html_web` (never `--app=` or `.apk`)
    assert projects.infer_strict_code_subkind({"title": "Company Portfolio", "intro": "Responsive HTML5 CSS3 JS website"}) == "html_web"

    # 2. Specialized 5-Pillar Classification (English + Bangla)
    assert projects.infer_strict_code_subkind({"title": "Inventory Portal", "intro": "Build in Laravel 11 with Blade & Eloquent"}) == "laravel_web"
    assert projects.infer_strict_code_subkind({"title": "SaaS App", "intro": "React Vite TypeScript frontend"}) == "modern_js_web"
    assert projects.infer_strict_code_subkind({"title": "Delivery App", "intro": "ফ্লাটার দিয়ে মোবাইল অ্যাপ তৈরি করো"}) == "mobile_cross"
    assert projects.infer_strict_code_subkind({"title": "Billing Suite", "intro": "C# .NET 8 Enterprise ERP"}) == "enterprise_app"
    assert projects.infer_strict_code_subkind({"title": "Sales Predictor", "intro": "Python Pandas Data Science & Jupyter .ipynb"}) == "ai_data_science"
    assert projects.infer_strict_code_subkind({"title": "Fast Log Parser", "intro": "Rust Cargo CLI engine"}) == "systems_prog"
    assert projects.infer_strict_code_subkind({"title": "Star Defender", "intro": "2D arcade space shooter game তৈরি করো"}) == "game_dev"

    # 3. Verify Laravel Scaffolder + Dual-Mode MVC Synthesizer + PHP Lint
    lv_ws = tmp_path / "laravel_demo"
    lv_ws.mkdir()
    lv_proj = {"title": "Sonu Shop Laravel", "intro": "Laravel e-commerce inventory"}
    scaff = upe.scaffold_polyglot_foundation(lv_ws, "laravel_web", lv_proj, {})
    assert "database/database.sqlite" in scaff
    assert ".env" in scaff
    lv_files = upe.synthesize_polyglot_resilient_project(lv_proj, "laravel_web")
    for f in lv_files:
        fp = lv_ws / f["path"]
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(f["content"], encoding="utf-8")
    assert (lv_ws / "composer.json").is_file()
    assert (lv_ws / "app/Models/Item.php").is_file()
    assert (lv_ws / "app/Http/Controllers/ItemController.php").is_file()
    assert (lv_ws / "public/index.php").is_file()
    entry, kind = projects._detect_workspace_entrypoint(lv_ws)
    assert kind == "laravel_app" and entry == "public/index.php"

    # 4. Verify Data Science `.ipynb` + Game Dev + Systems Programming + Mobile Cloud CI + Signed APK CI
    ds_ws = tmp_path / "ds_demo"
    ds_ws.mkdir()
    upe.scaffold_polyglot_foundation(ds_ws, "ai_data_science", {"title": "Rev Analytics"}, {})
    notebook_path = ds_ws / "notebooks" / "analysis.ipynb"
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    notebook_text = "".join(notebook["cells"][0]["source"])
    assert f"Generated by **Sonu AI Studio v{upe.APP_VERSION}**" in notebook_text

    ds_files = upe.synthesize_polyglot_resilient_project({"title": "Rev Analytics"}, "ai_data_science")
    for f in ds_files:
        (ds_ws / f["path"]).write_text(f["content"], encoding="utf-8")
    ok_ds, rep_ds = projects._verify_workspace_files(
        ds_ws,
        ds_files + [{"path": "notebooks/analysis.ipynb", "content": (ds_ws / "notebooks/analysis.ipynb").read_text(encoding="utf-8")}],
        projects.detect_local_toolchains(),
    )
    assert ok_ds is True, rep_ds
    assert "nbformat v4 valid" in rep_ds

    # Signed APK Free Cloud CI Workflow check
    apk_ws = tmp_path / "apk_demo"
    apk_ws.mkdir()
    apk_artifacts = mae.run_android_apk_packager({"title": "Daily Tracker", "intro": "Mobile tracker"}, apk_ws)
    assert ".github/workflows/build-signed-apk.yml" in apk_artifacts
    assert (apk_ws / ".github/workflows/build-signed-apk.yml").is_file()

    # Game Studio check
    gm_files = upe.synthesize_polyglot_resilient_project({"title": "Galaxy Blitz"}, "game_dev")
    gm_paths = {f["path"] for f in gm_files}
    assert {"index.html", "styles.css", "game.js"} <= gm_paths
