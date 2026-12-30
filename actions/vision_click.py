from core.storage.paths import get_config_path
# actions/vision_click.py
# SonuAI — click anywhere on screen by describing it (vision → coordinates)

import io
import re
import sys
import time
from pathlib import Path

try:
    import mss
    _MSS = True
except ImportError:
    _MSS = False

try:
    from PIL import Image
    _PIL = True
except ImportError:
    _PIL = False

MODEL = "gemini-3.8-flash"


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


CONFIG_PATH = get_config_path('api_keys.json')


def _get_api_key() -> str:
    from api_keys import next_key
    return next_key()


def _desktop_screen_source_selected() -> bool:
    try:
        import user_profile as _up
        from core.vision.source_selection import selected_source
        return selected_source(_up.get_profile(), "screen") == "desktop"
    except Exception:
        return False


def _screenshot_jpeg_with_geometry() -> tuple[bytes, int, int, int, int, int, int, float]:
    """Capture a screen frame for visual targeting only with screen + cloud consent."""
    try:
        from core.privacy import is_capability_enabled
        if not is_capability_enabled("screen_process"):
            raise PermissionError("Enable screen capture and Cloud vision in Settings → Privacy.")
    except PermissionError:
        raise
    except Exception as exc:
        raise PermissionError("Screen/cloud-vision consent could not be verified.") from exc
    if not _desktop_screen_source_selected():
        raise PermissionError("Desktop targeting is unavailable because the selected screen source is not desktop; no alternate source was used.")
    if not _MSS:
        raise RuntimeError("mss is not installed.")
    cx, cy = None, None
    pg_size = None
    try:
        import pyautogui
        pt = pyautogui.position()
        cx, cy = int(pt[0]), int(pt[1])
        pg_size = pyautogui.size()
    except Exception:
        pass
    with (getattr(mss, "MSS", None) or mss.mss)() as sct:
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        if cx is not None and cy is not None and len(sct.monitors) > 2:
            for cand in sct.monitors[1:]:
                ml = int(cand.get("left", 0))
                mt = int(cand.get("top", 0))
                mw = int(cand.get("width", 0))
                mh = int(cand.get("height", 0))
                if ml <= cx < (ml + mw) and mt <= cy < (mt + mh):
                    mon = cand
                    break
        shot = sct.grab(mon)
        captured_at = time.time()
        try:
            png_bytes = mss.tools.to_png(shot.rgb, shot.size)
        except Exception:
            _buf = io.BytesIO()
            Image.frombytes("RGB", tuple(shot.size), shot.rgb).save(_buf, format="PNG")
            png_bytes = _buf.getvalue()
        mon_left  = int(mon.get("left", 0))
        mon_top   = int(mon.get("top", 0))
        real_w, real_h = int(shot.size[0]), int(shot.size[1])
        # On single-display Windows DPI scaling where pyautogui uses logical coords, align target_w/h to pyautogui.size()
        if pg_size and len(sct.monitors) <= 2 and mon_left == 0 and mon_top == 0:
            pw, ph = int(pg_size[0]), int(pg_size[1])
            if pw > 0 and ph > 0:
                real_w, real_h = pw, ph
    if _PIL:
        img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
        img.thumbnail([1280, 1280], Image.Resampling.LANCZOS)
        img_w, img_h = img.size
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
        if not _desktop_screen_source_selected():
            raise PermissionError("The selected screen source changed during capture; no image was sent.")
        return buf.getvalue(), mon_left, mon_top, real_w, real_h, img_w, img_h, captured_at
    if not _desktop_screen_source_selected():
        raise PermissionError("The selected screen source changed during capture; no image was sent.")
    return png_bytes, mon_left, mon_top, real_w, real_h, real_w, real_h, captured_at


def _screenshot_jpeg() -> bytes:
    return _screenshot_jpeg_with_geometry()[0]


def _scale_vision_coords_to_screen(
    gx: int,
    gy: int,
    mon_left: int,
    mon_top: int,
    real_w: int,
    real_h: int,
    img_w: int,
    img_h: int,
) -> tuple[int, int]:
    """Scale coordinates returned by Gemini in `(img_w, img_h)` (or 0..1000 normalized)
    back to exact OS screen coordinates."""
    sx = mon_left + int(round(float(gx) * (float(real_w) / float(max(1, img_w)))))
    sy = mon_top + int(round(float(gy) * (float(real_h) / float(max(1, img_h)))))
    sx = max(mon_left, min(mon_left + real_w - 1, sx))
    sy = max(mon_top, min(mon_top + real_h - 1, sy))
    return sx, sy


def _find_coordinates(
    image_bytes: bytes,
    target: str,
    *,
    captured_at: float,
) -> tuple[int, int] | None:
    from google.genai import types as gtypes
    from api_keys import vision_generate
    prompt = (
        "You are SonuAI's screen-click module. Find the UI element described "
        "by the user in this screenshot. Return ONLY JSON with the pixel "
        "coordinates of the element's CENTER, in the screenshot's own pixel "
        f"dimensions.\n\nUser wants to click on: \"{target}\"\n\n"
        "Reply with exactly: {\"x\": <int>, \"y\": <int>}"
    )
    try:
        resp = vision_generate(
            MODEL,
            [
                gtypes.Part.from_bytes(data=image_bytes, mime_type="image/jpeg"),
                prompt,
            ],
            fallback_model="gemini-3.6-flash",
            source="desktop",
            captured_at=captured_at,
            pinned_source="desktop",
        )
    except Exception as e:
        raise RuntimeError(f"Vision call failed: {e}")

    text = (resp.text or "").strip()
    match = re.search(r"\{\s*\"x\"\s*:\s*(-?\d+)\s*,\s*\"y\"\s*:\s*(-?\d+)\s*\}",
                      text, re.IGNORECASE)
    if not match:
        raise RuntimeError(f"Could not locate the element: '{target}'.")
    return int(match.group(1)), int(match.group(2))


def vision_click_action(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Click a UI element on screen by describing it."""
    params = parameters or {}
    target = str(params.get("target", params.get("what", ""))).strip()
    double = str(params.get("click", "")).lower() in ("double", "2", "twice")
    just_report = str(params.get("only_coords", "")).lower() in ("true", "1", "yes")

    if not target:
        return ("Tell me what to click on the screen, sir — e.g. 'the Send "
                "button', 'the search box'.")
    try:
        from core.privacy import is_enabled
        if not is_enabled("screen"):
            return "Screen access is disabled in Settings → Privacy."
    except Exception:
        return "Screen permission could not be verified; no screen inspection was performed."
    if not _desktop_screen_source_selected():
        return "Desktop targeting is unavailable because the selected screen source is not desktop; no alternate source was used."

    try:
        # v2.2.0 Tier-1 Zero-Token Windows UIAutomation / Win32 Control Tree (<55ms, 0 API tokens)
        x, y = None, None
        try:
            from core.automation.uia_bridge import locate_desktop_target_zero_token
            uia_hit = locate_desktop_target_zero_token(target)
            if uia_hit is not None:
                x, y, _mth = uia_hit
                from core.studio.token_optimizer import get_token_savings_ledger
                get_token_savings_ledger().record_vision_frame(transmitted=False)
        except Exception:
            x, y = None, None

        if x is None or y is None:
            img, m_left, m_top, r_w, r_h, i_w, i_h, captured_at = _screenshot_jpeg_with_geometry()
            # Tier-2 Zero-Token Local OCR bounding-box check before Cloud Gemini Vision
            try:
                from core.automation.uia_bridge import locate_desktop_target_zero_token
                ocr_hit = locate_desktop_target_zero_token(target, img, m_left, m_top, r_w, r_h, i_w, i_h)
                if ocr_hit is not None:
                    x, y, _mth2 = ocr_hit
            except Exception:
                pass
            if x is None or y is None:
                gx, gy = _find_coordinates(img, target, captured_at=captured_at)
                x, y = _scale_vision_coords_to_screen(gx, gy, m_left, m_top, r_w, r_h, i_w, i_h)
    except Exception as e:
        return f"Vision click failed: {e}"

    if just_report:
        return f"Found '{target}' at screen coordinates ({x}, {y}), sir."

    try:
        import pyautogui
        if double:
            pyautogui.doubleClick(x, y)
            return f"Double-clicked '{target}' at ({x}, {y}), sir."
        pyautogui.click(x, y)
        return f"Clicked '{target}' at ({x}, {y}), sir."
    except Exception as e:
        return f"Found '{target}' at ({x}, {y}) but the click failed: {e}"
