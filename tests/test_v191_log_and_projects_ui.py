"""tests/test_v191_log_and_projects_ui.py — Comprehensive Verification of SonuAI v1.9.1 Fixes.

Covers every issue from `Screenshot_18.png` and `sonuai-2026-12-10_16-36-58.log`:
  1. Strict Per-Project Agent Visibility in Projects UI (Image -> 3 pills only; Video -> 3 pills only; Code -> 6 pills only; ✓ READY status)
  2. `screen_process` negated webcam & folder/drive screen-angle accuracy
  3. Windows Drive Volume-Label stripping (`D:\\Others\\Parsonal` -> `D:\\Parsonal`) & natural drive phrases (`open D drive`)
  4. Layer-1 diffusion prompt sanitizer (zero typography/script leak into AI background generation)
  5. `computer_settings(close_app='SonuAI - v1.9.1 - Projects Studio')` safely closing ONLY the Projects Toplevel modal
  6. Working-memory tool continuity (`_record_working_action` + clean `latest_session_context`)
"""
from __future__ import annotations

from collections import deque
from pathlib import Path

import pytest

import actions.computer_settings as cs
import actions.file_controller as fc
import actions.screen_processor as sp
from core.studio.media_apk_engine import _sanitize_layer1_visual_prompt
import main
import projects


def test_v191_version_bumped():
    assert main.APP_VERSION == "2.7.10"


def test_screen_process_never_picks_camera_on_negated_webcam_or_explorer_queries():
    q1 = (
        "User asks 'what can I see now?' Look directly at the screen feed only. "
        "Summarize prominent items: active windows, open apps, visible documents, "
        "desktop icons, or browser content, and describe their arrangement. "
        "Do not talk about the user's previous webcam image."
    )
    q2 = (
        "User has navigated to the 'Others' folder on the D: drive and asks "
        "'what's inside this folder?'. Analyze the file explorer window and list "
        "prominent item names. Do not repeat previous context about other drives or webcam image."
    )
    assert sp._infer_capture_angle("", q1) == "screen"
    assert sp._infer_capture_angle("", q2) == "screen"
    assert sp._infer_capture_angle("", "can you see me?") == "camera"


def test_file_controller_strips_drive_volume_label_and_fuzzy_matches_folder(tmp_path: Path, monkeypatch):
    fake_d_root = tmp_path / "fake_d_drive"
    parsonal_dir = fake_d_root / "Parsonal"
    parsonal_dir.mkdir(parents=True)

    monkeypatch.setitem(fc._VOLUME_LABEL_OVERRIDES, "D", "Others")
    monkeypatch.setitem(fc._VOLUME_LABEL_OVERRIDES, "D_ROOT", str(fake_d_root))

    # 1. D:\Others -> D:\ (when 'Others' is the volume label of D:)
    assert fc._resolve_path(r"D:\Others") == fake_d_root
    # 2. D:\Others\Parsonal -> D:\Parsonal
    assert fc._resolve_path(r"D:\Others\Parsonal") == parsonal_dir
    # 3. Fuzzy spelling D:\Others\Personal -> D:\Parsonal when opening/listing
    assert fc._resolve_path(r"D:\Others\Personal", fuzzy_existing=True) == parsonal_dir
    # 4. Natural drive phrase "open D drive" -> D:\
    drv_p = fc._resolve_drive_phrase_or_volume_prefix("open D drive")
    assert drv_p is not None and str(drv_p).upper().startswith("D:")


def test_layer1_prompt_sanitizer_removes_typography_and_script_triggers():
    s = _sanitize_layer1_visual_prompt(
        "A romantic image for Titon, with a few lines of Bangla typography. ভালোবাসা"
    )
    low = s.lower()
    assert "typography" not in low
    assert "with a few lines" not in low
    assert "ভালোবাসা" not in s
    assert "no text, no letters, no words" in low


def test_projects_domain_ui_spec_shows_only_relevant_agents(tmp_path: Path):
    img_proj = {
        "id": "titon-img-1",
        "title": "Titon Romantic Image",
        "intro": "A romantic image for Titon, with a few lines of Bangla typography.",
        "project_kind": "image_studio",
        "runs": 1,
        "last_status": "completed",
        "last_mode": "Built by 6-Agent Team (4 files · image_studio · 8.8s)",
        "workspace": str(tmp_path / "img_ws"),
    }
    img_spec = projects.get_project_domain_ui_spec(img_proj)
    assert img_spec["domain"] == "image"
    assert img_spec["uses_code_provider"] is True
    assert "OpenRouter" in img_spec["engine_label"] and "FreeLLMAPI" in img_spec["engine_label"]
    assert img_spec["pills"] == ["1·Deep Thinker", "2·Pure Image (GPU)", "3·Vision Critic"]
    assert all("Code" not in p and "Video" not in p and "APK" not in p for p in img_spec["pills"])

    # Status upgrades legacy 'Built by 6-Agent Team' and marks completed deliverable as ✓ READY
    st_img = projects.get_project_status(img_proj)
    assert st_img["is_completed"] is True
    assert st_img["ui_badge"] == "✓ READY"
    assert "Pure Image Studio Agent (GPU)" in st_img["how_working"]
    assert "6-Agent Team" not in st_img["how_working"]

    vid_proj = {
        "id": "titon-vid-1",
        "title": "Titon Romantic Video",
        "intro": "Create a 10s romantic video with music.",
        "project_kind": "video_studio",
    }
    vid_spec = projects.get_project_domain_ui_spec(vid_proj)
    assert vid_spec["domain"] == "video"
    assert vid_spec["pills"] == ["1·Deep Thinker", "2·GPU Video Agent", "3·Neural Audio Mix"]
    assert all("Code" not in p and "Image" not in p for p in vid_spec["pills"])

    code_proj = {
        "id": "saas-web-1",
        "title": "Inventory Web App",
        "intro": "Build a fullstack Python + JS inventory dashboard.",
        "project_kind": "fullstack_app",
    }
    code_spec = projects.get_project_domain_ui_spec(code_proj)
    assert code_spec["domain"] == "code"
    assert code_spec["uses_code_provider"] is True
    assert len(code_spec["pills"]) == 6
    assert all("Image" not in p and "Video" not in p for p in code_spec["pills"])


def test_close_app_closes_projects_studio_modal_without_killing_sonu():
    class _DummyUI:
        def __init__(self):
            self.closed_calls = 0

        def close_projects_window(self) -> bool:
            self.closed_calls += 1
            return True

    ui_stub = _DummyUI()
    out = cs.computer_settings(
        {"action": "close_app", "app_name": "SonuAI - v1.9.1 - Projects Studio"},
        player=ui_stub,
    )
    assert ui_stub.closed_calls == 1
    assert "Closed Projects Studio window" in out


def test_working_memory_records_tool_actions_into_rolling_digest():
    core = main.SonuAILive.__new__(main.SonuAILive)
    core._rolling_parts = []
    core._rolling_len = 0
    core._working_actions = deque(maxlen=10)
    core._record_working_action(
        "project_manager",
        {"title": "Titon Romantic Image", "action": "create_and_build"},
        "Dispatched Pure Image Studio Agent (GPU · Zero HTML)",
    )
    digest = core._rolling_digest(limit=2800)
    assert "[Tool Executed] project_manager:" in digest
    assert "Titon Romantic Image" in core._working_actions[0]


def test_live_tkinter_projects_window_renders_only_image_agents_and_ready_badge(tmp_path: Path, monkeypatch):
    try:
        import tkinter as tk
    except ImportError as exc:
        pytest.skip(f"Python Tcl/Tk bindings are not installed: {exc}")
    try:
        probe = tk.Tk()
        probe.withdraw()
        probe.destroy()
    except Exception as exc:
        pytest.skip(f"Tk display is unavailable: {exc}")
    from ui import SonuAIUI

    proj_file = tmp_path / "projects.json"
    ws_dir = tmp_path / "titon_romantic_image"
    ws_dir.mkdir(parents=True)
    (ws_dir / "titon_romantic_image.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    projects.save_projects(
        [
            {
                "id": "titon-romantic-image",
                "title": "Titon Romantic Image",
                "intro": "A romantic image for Titon, with a few lines of Bangla typography.",
                "project_kind": "image_studio",
                "runs": 1,
                "last_status": "completed",
                "last_mode": "Built by 6-Agent Team (4 files · image_studio · 8.8s)",
                "workspace": str(ws_dir),
            }
        ],
        path=proj_file,
    )
    monkeypatch.setattr(projects, "PROJECTS_PATH", proj_file)

    ui = SonuAIUI("face.png")
    try:
        ui._nav_projects()
        pw = ui._proj_win
        pw.geometry("1020x680+20+20")
        pw.update_idletasks()
        pw.update()

        pills_dict = getattr(ui, "_proj_stage_pills", {})
        pills_texts = [lbl.cget("text") for lbl in pills_dict.values()]
        assert pills_texts == ["1·Deep Thinker", "2·Pure Image (GPU)", "3·Vision Critic"]
        assert all("Code" not in t and "Video" not in t and "APK" not in t for t in pills_texts)

        all_labels = []
        all_buttons = []

        def _walk(w):
            for ch in w.winfo_children():
                if isinstance(ch, tk.Label):
                    all_labels.append(str(ch.cget("text")))
                elif isinstance(ch, tk.Button):
                    all_buttons.append(str(ch.cget("text")))
                _walk(ch)

        _walk(ui._proj_right)
        joined_lbls = " | ".join(all_labels)
        assert "COMPLETED · DELIVERABLE READY" in joined_lbls
        assert "Pure Image Studio Agent (GPU)" in joined_lbls
        assert "6-Agent Team" not in joined_lbls
        assert "🖼 VIEW IMAGE" in all_buttons
        assert "▶ RUN IMAGE AGENT" in all_buttons

        assert ui.close_projects_window() is True
    finally:
        try:
            ui.root.destroy()
        except Exception:
            pass
