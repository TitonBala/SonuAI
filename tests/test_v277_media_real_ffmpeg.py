"""Real-FFmpeg acceptance for the public video_editor routes (v2.7.7 Phase 6).

The existing studio manifest tests stub the encoder. This module instead
runs the *actual* installed FFmpeg binary through ``video_editor`` trim and
merge, decodes the outputs with OpenCV, and proves the source clip is
byte-identical afterwards. Skipped when FFmpeg/OpenCV are unavailable so
minimal environments still collect cleanly; GitHub's Linux runner provides
FFmpeg, so CI exercises the real mux path.
"""
from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

cv2 = pytest.importorskip("cv2")

from actions.media_studio_tools import video_editor  # noqa: E402
from core.studio.media_apk_engine import _find_ffmpeg_exe  # noqa: E402

pytestmark = pytest.mark.skipif(
    _find_ffmpeg_exe() is None or shutil.which("ffmpeg") is None,
    reason="requires a real FFmpeg binary on PATH",
)


def _write_clip(path: Path, frames: int = 20, fps: int = 20) -> None:
    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (160, 120)
    )
    assert writer.isOpened(), "OpenCV could not create the synthetic source clip"
    try:
        for index in range(frames):
            frame = np_frame(index)
            writer.write(frame)
    finally:
        writer.release()


def np_frame(index: int):
    import numpy as np

    frame = np.zeros((120, 160, 3), dtype="uint8")
    frame[:] = (30, 60, 90)
    cv2.rectangle(frame, (index * 3, 40), (index * 3 + 30, 80), (0, 200, 255), -1)
    return frame


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _decoded_frame_count(path: Path) -> tuple[int, int, int]:
    cap = cv2.VideoCapture(str(path))
    assert cap.isOpened(), f"OpenCV could not decode produced video: {path}"
    try:
        count = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            count += 1
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        return count, width, height
    finally:
        cap.release()


def test_real_ffmpeg_trim_and_merge_produce_decodable_video(tmp_path):
    source = tmp_path / "clip.mp4"
    _write_clip(source)
    source_hash_before = _sha256(source)
    frames_before, width_before, _ = _decoded_frame_count(source)
    assert frames_before >= 15 and width_before == 160

    trimmed = tmp_path / "trimmed.mp4"
    result = video_editor(
        {
            "action": "trim",
            "video_path": str(source),
            "output_path": str(trimmed),
            "start_sec": 0.0,
            "end_sec": 0.5,
        }
    )
    assert "Trimmed video" in result, result
    assert trimmed.is_file() and trimmed.stat().st_size > 0
    trimmed_frames, trimmed_width, _ = _decoded_frame_count(trimmed)
    assert 3 <= trimmed_frames < frames_before
    assert trimmed_width == 160

    second = tmp_path / "clip2.mp4"
    _write_clip(second, frames=10)
    merged = tmp_path / "merged.mp4"
    merge_result = video_editor(
        {
            "action": "merge",
            "clips": [str(source), str(second)],
            "output_path": str(merged),
        }
    )
    assert "Merged" in merge_result, merge_result
    merged_frames, _, _ = _decoded_frame_count(merged)
    assert merged_frames >= frames_before

    # Originals must be immutable inputs for every route.
    assert _sha256(source) == source_hash_before
