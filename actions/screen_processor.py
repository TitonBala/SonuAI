from core.storage.paths import get_config_path
import io
import json
import re
import sys
import time
try:
    import cv2
except ImportError:
    cv2 = None
try:
    import mss
except ImportError:
    mss = None


def _open_mss():
    """Open an mss screencapture session across mss versions.

    mss >= 10 renamed `mss.mss` to `mss.MSS` (the old name is deprecated and
    may be removed); prefer the new name, fall back to the legacy one.
    """
    cls = getattr(mss, "MSS", None) or getattr(mss, "mss", None)
    if cls is None:
        raise RuntimeError("mss is not installed")
    return cls()


def _shot_to_png(shot) -> bytes:
    """Convert an mss shot to PNG bytes (mss.tools is gone in newer mss)."""
    try:
        import mss.tools as _mt
        return _mt.to_png(shot.rgb, shot.size)
    except Exception:
        buf = io.BytesIO()
        PIL.Image.frombytes("RGB", tuple(shot.size), shot.rgb).save(buf, format="PNG")
        return buf.getvalue()
from pathlib import Path

try:
    import PIL.Image
    import PIL.ImageOps
    _PIL_OK = True
except ImportError:
    _PIL_OK = False

try:
    from google import genai
except Exception:
    genai = None  # type: ignore[assignment]

def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR        = get_base_dir()
API_CONFIG_PATH = get_config_path('api_keys.json')

IMG_MAX_W = 1280
IMG_MAX_H = 720
JPEG_Q    = 74


def _get_api_key() -> str:
    from api_keys import next_key
    return next_key()


def _visual_consent(
    angle: str,
    *,
    request_driven: bool = False,
) -> tuple[bool, tuple[str, ...]]:
    """Check source permission and provider permission for this capture mode."""
    try:
        from core.privacy import missing_consents
        capability = "camera_vision" if str(angle or "").lower() == "camera" else "screen_process"
        missing = missing_consents(capability)
        return not missing, missing
    except Exception:
        return False, ("privacy settings",)


def _frame_matches_source(source: str, expected: str) -> bool:
    try:
        from core.privacy import frame_source_control
        return frame_source_control(source) == expected
    except Exception:
        return False


def _camera_backends() -> list:
    if cv2 is None:
        return [None]
    if sys.platform == "win32":
        out = []
        for attr in ("CAP_DSHOW", "CAP_MSMF"):
            val = getattr(cv2, attr, None)
            if val is not None and val not in out:
                out.append(val)
        out.append(None)
        return out
    return [None]


def _get_camera_index() -> int:
    # Single source of truth: camera_broker (profile pin first, legacy
    # api_keys.json mirror second). The old cfg-only read here caused
    # profile/cfg disagreements that could block the webcam.
    try:
        from core.vision.camera_broker import load_saved_camera_index

        saved = load_saved_camera_index()
        if saved is not None:
            return int(saved)
    except Exception:
        pass

    print("[Camera] 🔍 No camera index in config. Auto-detecting...")
    best_index = 0

    for idx in range(4):
        found_valid = False
        for backend in _camera_backends():
            cap = (cv2.VideoCapture(idx, backend)
                   if backend is not None else cv2.VideoCapture(idx))
            if not cap.isOpened():
                cap.release()
                continue
            for _ in range(5):
                cap.read()
            ret, frame = cap.read()
            cap.release()
            if ret and frame is not None and frame.mean() > 3:
                best_index = idx
                found_valid = True
                print(f"[Camera] ✅ Camera found at index {idx} — saving to config.")
                break
        if found_valid:
            break
        print(f"[Camera] ⚠️  Index {idx}: no valid frame.")

    try:
        from core.vision.camera_broker import save_camera_index

        save_camera_index(best_index)
        print(f"[Camera] 💾 Camera index {best_index} saved (profile pin + legacy mirror).")
    except Exception as e:
        print(f"[Camera] ⚠️  Could not save camera index: {e}")

    return best_index


def _balance_webcam_exposure(frame):
    """Smoothly correct dark/underexposed OR washed-out/overexposed webcam frames
    using LAB L-channel gamma + gentle CLAHE so Gemini Vision sees crisp facial & room details."""
    if cv2 is None or frame is None:
        return frame
    try:
        import numpy as _np
        mean_l = float(frame.mean())
        if 48.0 <= mean_l <= 198.0:
            return frame
        lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        # Adaptive gamma toward natural 118 mid-gray luminance
        gamma = 0.58 if mean_l < 48.0 else (1.55 if mean_l > 198.0 else 1.0)
        lut = _np.array([min(255, int(((i / 255.0) ** gamma) * 255.0)) for i in range(256)], dtype=_np.uint8)
        l_ch = cv2.LUT(l_ch, lut)
        clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
        l_ch = clahe.apply(l_ch)
        return cv2.cvtColor(cv2.merge((l_ch, a_ch, b_ch)), cv2.COLOR_LAB2BGR)
    except Exception:
        return frame


def _encode_frame_jpeg(frame, balance_exposure: bool = False) -> bytes:
    if balance_exposure:
        frame = _balance_webcam_exposure(frame)
    if _PIL_OK:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img = PIL.Image.fromarray(rgb)
        img.thumbnail([IMG_MAX_W, IMG_MAX_H], PIL.Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=JPEG_Q, optimize=False)
        return buf.getvalue()
    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_Q])
    return buf.tobytes()


def _to_jpeg(img_bytes: bytes) -> bytes:
    if not _PIL_OK:
        return img_bytes
    img = PIL.Image.open(io.BytesIO(img_bytes)).convert("RGB")
    img.thumbnail([IMG_MAX_W, IMG_MAX_H], PIL.Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=JPEG_Q, optimize=False)
    return buf.getvalue()


def _selected_visual_source(
    kind: str,
    user_text: str = "",
    *,
    request_driven: bool = False,
) -> tuple[str, str, int | None]:
    import user_profile as _up
    from core.vision.source_selection import selected_device_id, selected_source
    profile = _up.get_profile()
    kind = str(kind or "").strip().lower()
    source = selected_source(profile, kind)
    device_id = selected_device_id(profile, kind)
    camera_index = (
        profile.get("vision_camera_index")
        if kind == "camera" and source == "webcam"
        else None
    )
    if not request_driven:
        return source, device_id, camera_index

    mobile_requested, desktop_requested = _explicit_visual_source_targets(kind, user_text)
    if mobile_requested and not desktop_requested:
        if kind == "screen":
            source = "mobile_screen"
        else:
            text = str(user_text or "").strip().lower()
            back_words = ("rear", "back camera", "পিছনের", "পেছনের", "পিছন ক্যামেরা", "पीछे", "पिछला")
            front_words = ("front camera", "সামনের", "সামনের ক্যামেরা", "आगे", "सामने", "फ्रন্ট")
            if any(word in text for word in back_words):
                facing = "back"
            elif any(word in text for word in front_words):
                facing = "front"
            elif source in {"mobile_camera_front", "mobile_camera_back"}:
                facing = source.rsplit("_", 1)[-1]
            else:
                try:
                    from core.mobile.mobile_bridge import get_mobile_bridge
                    current = str((get_mobile_bridge().get_status_snapshot().get("primary_device") or {}).get("camera_facing") or "").lower()
                except Exception:
                    current = ""
                facing = current if current in {"front", "back"} else "front"
            source = f"mobile_camera_{facing}"
        if selected_source(profile, kind) != source:
            try:
                from core.mobile.mobile_bridge import get_mobile_bridge
                device_id = str(get_mobile_bridge().get_bound_device_id() or "").strip()
            except Exception:
                device_id = ""
        return source, device_id, None

    if desktop_requested and not mobile_requested:
        return ("desktop", "", None) if kind == "screen" else ("webcam", "", camera_index)

    # Generic one-shot questions use the user's persisted source pin. Explicit
    # phone/PC wording above is a per-request override and never changes that pin.
    return source, device_id, camera_index


def _visual_pin_is_current(
    kind: str,
    source: str,
    device_id: str = "",
    camera_index: int | None = None,
    *,
    request_driven: bool = False,
    enforce_source_pin: bool = False,
) -> bool:
    try:
        if request_driven:
            kind = str(kind or "").strip().lower()
            allowed = {
                "screen": {"desktop", "mobile_screen"},
                "camera": {"webcam", "mobile_camera_front", "mobile_camera_back"},
            }
            if source not in allowed.get(kind, set()):
                return False
            if source.startswith("mobile_"):
                from core.mobile.mobile_bridge import get_mobile_bridge
                bound_id = str(get_mobile_bridge().get_bound_device_id() or "").strip()
                if not device_id or not bound_id or device_id != bound_id:
                    return False
            else:
                if device_id:
                    return False
                if camera_index is not None:
                    if kind != "camera" or not 0 <= int(camera_index) <= 16:
                        return False
                    if source == "webcam":
                        from core.vision.camera_broker import load_saved_camera_index
                        current_index = load_saved_camera_index()
                        if current_index is not None and int(current_index) != int(camera_index):
                            return False
            if enforce_source_pin:
                import user_profile as _up
                from core.vision.source_selection import selected_device_id, selected_source
                profile = _up.get_profile()
                if selected_source(profile, kind) != source:
                    return False
                if source.startswith("mobile_"):
                    pinned_device = selected_device_id(profile, kind)
                    if pinned_device and pinned_device != device_id:
                        return False
                if kind == "camera" and source == "webcam":
                    pinned_index = profile.get("vision_camera_index")
                    if pinned_index not in (None, ""):
                        if camera_index is None or int(pinned_index) != int(camera_index):
                            return False
            return True

        import user_profile as _up
        from core.vision.source_selection import selected_device_id, selected_source
        profile = _up.get_profile()
        if selected_source(profile, kind) != source:
            return False
        if source.startswith("mobile_"):
            if not device_id or selected_device_id(profile, kind) != device_id:
                return False
        # A webcam device index is not part of a paired-phone camera pin. Old
        # persisted webcam indices must not invalidate a valid mobile source.
        if kind == "camera" and source == "webcam" and profile.get("vision_camera_index") != camera_index:
            return False
        return True
    except Exception:
        return False


def _capture_mobile_frame(
    kind: str,
    source: str,
    device_id: str,
    max_age_sec: float = 4.5,
    *,
    request_driven: bool = False,
    enforce_source_pin: bool = False,
) -> tuple[bytes, dict]:
    from core.mobile.mobile_bridge import get_mobile_bridge
    from core.vision.source_selection import mobile_source_aliases, remember_mobile_device_if_unset
    bridge = get_mobile_bridge()
    expected_device = str(device_id or "").strip()
    if request_driven:
        allowed, missing = _visual_consent(kind, request_driven=True)
        if not allowed:
            raise PermissionError("Required visual permissions are OFF: " + ", ".join(missing))
        bound_device = str(bridge.get_bound_device_id() or "").strip()
        if not bound_device or (expected_device and expected_device != bound_device):
            raise RuntimeError("The requested phone is not the authenticated bound device. No alternate device was used.")
        expected_device = bound_device

    if not _visual_pin_is_current(
        kind,
        source,
        expected_device,
        request_driven=request_driven,
        enforce_source_pin=enforce_source_pin,
    ):
        raise RuntimeError("The requested visual source/device changed; no alternate source was used.")

    frame, meta = bridge.get_latest_frame(
        max_age_sec=max_age_sec, source=source, device_id=expected_device or None
    )
    if not frame and request_driven:
        source_labels = mobile_source_aliases(source)
        request_started = time.time()
        with bridge._lock:
            for label in source_labels:
                bridge._request_visual_frames[(expected_device, label)] = request_started

        snapshot = bridge.get_status_snapshot()
        primary = snapshot.get("primary_device") or {}
        previously_sharing_screen = bool(primary.get("screen_sharing"))
        previous_camera_facing = str(primary.get("camera_facing") or "").strip().lower()
        target_facing = "front" if source.endswith("front") else "back"
        already_streaming = (
            previously_sharing_screen
            if kind == "screen"
            else previous_camera_facing == target_facing
        )
        started_by_request = False
        try:
            if not already_streaming:
                action = "start_screen_share" if kind == "screen" else "switch_camera"
                params = {"sonu_request_driven_capture": True}
                if kind == "camera":
                    params["facing"] = target_facing
                queued = bridge.send_command(
                    action,
                    params,
                    device_id=expected_device,
                    wait_timeout=0,
                )
                if not queued.get("ok"):
                    raise RuntimeError(str(queued.get("error") or "The paired phone did not accept the capture request."))
                started_by_request = True

            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                if request_driven:
                    still_allowed, revoked = _visual_consent(kind, request_driven=True)
                    if not still_allowed:
                        raise PermissionError(
                            "Required visual permissions changed during mobile capture: " + ", ".join(revoked)
                        )
                    if not _visual_pin_is_current(
                        kind,
                        source,
                        expected_device,
                        request_driven=True,
                        enforce_source_pin=enforce_source_pin,
                    ):
                        raise RuntimeError("The requested visual source/device changed during capture; no alternate source was used.")
                frame, meta = bridge.get_latest_frame(
                    max_age_sec=max_age_sec,
                    source=source,
                    device_id=expected_device,
                )
                try:
                    captured_ts = float((meta or {}).get("ts") or 0.0)
                except (TypeError, ValueError, OverflowError):
                    captured_ts = 0.0
                if frame and captured_ts >= request_started:
                    break
                frame, meta = None, {}
                time.sleep(0.2)
        finally:
            with bridge._lock:
                for label in source_labels:
                    bridge._request_visual_frames.pop((expected_device, label), None)
            if started_by_request:
                try:
                    if kind == "screen":
                        bridge.send_command("stop_screen_share", {}, device_id=expected_device, wait_timeout=0)
                    elif previous_camera_facing in {"front", "back"}:
                        bridge.send_command(
                            "switch_camera",
                            {"facing": previous_camera_facing},
                            device_id=expected_device,
                            wait_timeout=0,
                        )
                    else:
                        bridge.send_command(
                            "switch_camera",
                            {"facing": "off"},
                            device_id=expected_device,
                            wait_timeout=0,
                        )
                except Exception:
                    pass
            bridge.clear_disallowed_frame_cache()

    if not frame:
        if source == "mobile_screen":
            next_step = "Accept Android's screen-capture prompt on the paired phone; the request will stop sharing after the one-shot capture."
        elif source == "mobile_camera_front":
            next_step = "Accept the Android camera permission prompt on the paired phone; the one-shot camera will stop after capture."
        else:
            next_step = "Accept the Android camera permission prompt on the paired phone; the one-shot camera will stop after capture."
        pinned = f" on authenticated paired device {expected_device}" if expected_device else " on the authenticated paired phone"
        raise RuntimeError(
            f"Requested mobile source '{source}'{pinned} did not provide a fresh frame. {next_step} "
            "No alternate source was used."
        )

    observed_device = str((meta or {}).get("device_id") or "").strip()
    if not observed_device:
        raise RuntimeError("The selected mobile frame has no verifiable device ID.")
    if not expected_device:
        expected_device = remember_mobile_device_if_unset(kind, source, observed_device)
    if not expected_device or expected_device != observed_device:
        raise RuntimeError("The selected mobile device could not be verified; no alternate source was used.")
    try:
        captured_at = float((meta or {}).get("ts"))
    except (TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError("The selected mobile frame has no valid capture timestamp.") from exc
    result_meta = dict(meta or {})
    result_meta.update({"source": source, "device_id": expected_device, "timestamp": captured_at})
    if not _visual_pin_is_current(
        kind,
        source,
        expected_device,
        request_driven=request_driven,
        enforce_source_pin=enforce_source_pin,
    ):
        raise RuntimeError("The requested mobile source/device changed during capture; no alternate source was used.")
    return frame, result_meta


def _capture_screenshot(
    user_text: str = "",
    *,
    source: str | None = None,
    device_id: str | None = None,
    return_meta: bool = False,
    request_driven: bool = False,
    enforce_source_pin: bool | None = None,
):
    ok, missing = _visual_consent("screen", request_driven=request_driven)
    if not ok:
        raise PermissionError("Required visual permissions are OFF: " + ", ".join(missing))
    if enforce_source_pin is None:
        enforce_source_pin = _request_uses_persisted_pin("screen", user_text, request_driven)
    if source is None:
        source, selected_device, _ = _selected_visual_source(
            "screen", user_text, request_driven=request_driven
        )
        device_id = selected_device
    source = str(source or "").strip().lower()
    device_id = str(device_id or "").strip()
    if source == "mobile_screen":
        frame, meta = _capture_mobile_frame(
            "screen",
            source,
            device_id,
            request_driven=request_driven,
            enforce_source_pin=enforce_source_pin,
        )
        return (frame, meta) if return_meta else frame
    if source != "desktop":
        raise RuntimeError(f"Unsupported pinned screen source: {source!r}")
    if not _visual_pin_is_current(
        "screen",
        source,
        request_driven=request_driven,
        enforce_source_pin=enforce_source_pin,
    ):
        raise RuntimeError("The requested desktop source could not be verified; no alternate source was used.")
    if device_id:
        raise RuntimeError("A paired-device ID is invalid for the desktop source.")
    if mss is None:
        raise RuntimeError("Desktop capture is unavailable (mss is not installed).")

    cx, cy = None, None
    try:
        import pyautogui
        pt = pyautogui.position()
        cx, cy = int(pt[0]), int(pt[1])
    except Exception:
        pass
    with _open_mss() as sct:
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
        png_bytes = _shot_to_png(shot)
    frame = _to_jpeg(png_bytes)
    if not _visual_pin_is_current(
        "screen",
        source,
        request_driven=request_driven,
        enforce_source_pin=enforce_source_pin,
    ):
        raise RuntimeError("The requested desktop source changed during capture; no alternate source was used.")
    meta = {"source": source, "device_id": "", "timestamp": captured_at}
    return (frame, meta) if return_meta else frame


def _capture_camera(
    *,
    source: str | None = None,
    device_id: str | None = None,
    camera_index: int | None = None,
    return_meta: bool = False,
    request_driven: bool = False,
    user_text: str = "",
    enforce_source_pin: bool | None = None,
):
    ok, missing = _visual_consent("camera", request_driven=request_driven)
    if not ok:
        raise PermissionError("Required visual permissions are OFF: " + ", ".join(missing))
    if enforce_source_pin is None:
        enforce_source_pin = _request_uses_persisted_pin("camera", user_text, request_driven)
    if source is None:
        source, selected_device, selected_index = _selected_visual_source(
            "camera", user_text, request_driven=request_driven
        )
        device_id = selected_device
        camera_index = selected_index
    source = str(source or "").strip().lower()
    device_id = str(device_id or "").strip()
    if source in ("mobile_camera_front", "mobile_camera_back"):
        frame, meta = _capture_mobile_frame(
            "camera",
            source,
            device_id,
            request_driven=request_driven,
            enforce_source_pin=enforce_source_pin,
        )
        return (frame, meta) if return_meta else frame
    if source != "webcam":
        raise RuntimeError(f"Unsupported pinned camera source: {source!r}")
    if not _visual_pin_is_current(
        "camera",
        source,
        camera_index=camera_index,
        request_driven=request_driven,
        enforce_source_pin=enforce_source_pin,
    ):
        raise RuntimeError("The requested webcam source/index could not be verified; no alternate source was used.")
    if device_id:
        raise RuntimeError("A paired-device ID is invalid for the webcam source.")
    if cv2 is None:
        raise RuntimeError("OpenCV (cv2) is not available for the pinned webcam source.")

    from core.vision.camera_broker import capture_verified_frame
    if request_driven:
        frame, captured_at, actual_index = capture_verified_frame(
            cv2_mod=cv2,
            preferred_index=camera_index,
            max_age_sec=5.0,
            return_timestamp=True,
            return_index=True,
            request_driven=True,
        )
        if actual_index is None:
            raise RuntimeError("The requested webcam device index could not be verified; no image was sent.")
        if camera_index is not None and int(camera_index) != int(actual_index):
            raise RuntimeError("The requested webcam index changed during capture; no alternate camera was used.")
        camera_index = int(actual_index)
    else:
        frame, captured_at = capture_verified_frame(
            cv2_mod=cv2,
            preferred_index=camera_index,
            max_age_sec=5.0,
            return_timestamp=True,
        )
    if frame is None:
        raise RuntimeError("Pinned webcam source returned no fresh frame.")
    if not _visual_pin_is_current(
        "camera",
        source,
        camera_index=camera_index,
        request_driven=request_driven,
        enforce_source_pin=enforce_source_pin,
    ):
        raise RuntimeError("The requested webcam source/index changed during capture; no alternate source was used.")
    jpeg = _encode_frame_jpeg(frame, balance_exposure=True)
    meta = {"source": source, "device_id": "", "camera_index": camera_index, "timestamp": captured_at}
    return (jpeg, meta) if return_meta else jpeg


def _find_referenced_local_photo_jpeg(user_text: str, win_title: str) -> tuple[bytes | None, str]:
    """LOG-FIX #3: When the user asks about a photo visible as a tiny Explorer thumbnail
    (e.g. `IMG_20221126_221512.jpg` inside folder `V`), attach a crisp 1280px JPEG of the
    actual file on disk alongside the screenshot so faces/gender/details are 100% accurate!"""
    if not _PIL_OK:
        return None, ""
    import re as _re
    combined = f"{user_text or ''} {win_title or ''}"
    img_exts = (".jpg", ".jpeg", ".png", ".webp", ".bmp")

    # 1. Explicit image filename mentioned in prompt (e.g., IMG_20221126_221512.jpg)
    m_file = _re.search(r"([\w\- ]+\.(?:jpg|jpeg|png|webp|bmp))", combined, flags=_re.IGNORECASE)
    cand_paths: list[Path] = []
    home = Path.home()
    search_roots = [
        home / "Desktop",
        home / "OneDrive" / "Desktop",
        home / "Pictures",
        home / "Downloads",
    ]
    if m_file:
        fname = m_file.group(1).strip()
        for root in search_roots:
            try:
                if not root.is_dir():
                    continue
                direct = root / fname
                if direct.is_file():
                    cand_paths.append(direct)
                    break
                for sub in root.iterdir():
                    if sub.is_dir() and (sub / fname).is_file():
                        cand_paths.append(sub / fname)
                        break
            except Exception:
                continue

    # 2. If foreground window title names a Desktop subfolder with 1-3 photos (e.g. Explorer open on 'V')
    if not cand_paths and win_title:
        clean_wt = win_title.split(" - ")[0].split(" – ")[0].strip()
        if clean_wt and len(clean_wt) <= 40:
            for root in search_roots[:2]:
                sub_d = root / clean_wt
                try:
                    if sub_d.is_dir():
                        imgs = [p for p in sub_d.iterdir() if p.is_file() and p.suffix.lower() in img_exts]
                        if 1 <= len(imgs) <= 3:
                            cand_paths.append(imgs[0])
                            break
                except Exception:
                    continue

    if not cand_paths:
        return None, ""

    target_img = cand_paths[0]
    try:
        from core.security.prompt_guard import check_sensitive_file_access
        ok_a, _ = check_sensitive_file_access(target_img, mode="read")
        if not ok_a:
            return None, ""
        with PIL.Image.open(target_img) as raw_im:
            im = PIL.ImageOps.exif_transpose(raw_im).convert("RGB")
            im.thumbnail((1280, 1280), PIL.Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=88)
            return buf.getvalue(), str(target_img)
    except Exception:
        return None, ""


def _analyze_image_text(
    image_bytes: bytes,
    mime_type: str,
    user_text: str,
    model: str = "gemini-3.8-flash",
    angle: str = "screen",
    image_source: str | None = None,
    capture_timestamp: float | None = None,
    image_device_id: str | None = None,
    camera_index: int | None = None,
    request_driven: bool = False,
    enforce_source_pin: bool = False,
) -> str:
    """Build a visual request; the shared provider boundary sanitizes every image.

    Capture time and source pins travel with the image to ``vision_generate``,
    which fails closed if freshness, consent, source identity, or local face
    privacy processing cannot be verified.
    """
    ok, missing = _visual_consent(angle, request_driven=request_driven)
    if not ok:
        return "Visual analysis was not sent because required Privacy permissions are OFF: " + ", ".join(missing)
    source = str(image_source or ("webcam" if angle == "camera" else "desktop"))
    if not _visual_pin_is_current(
        angle,
        source,
        image_device_id or "",
        camera_index=camera_index,
        request_driven=request_driven,
        enforce_source_pin=enforce_source_pin,
    ):
        return "Visual analysis was blocked because the requested source/device could not be verified; no image was sent."

    import google.genai.types as gtypes
    from api_keys import vision_generate
    win_ctx = ""
    wtitle = ""
    if angle == "screen":
        try:
            from core.vision.camera_broker import get_active_window_context
            wtitle = get_active_window_context() or ""
            if wtitle:
                win_ctx = f"\nActive foreground window title: {wtitle}\n"
        except Exception:
            pass

    hi_res_bytes, hi_res_path = (
        _find_referenced_local_photo_jpeg(user_text, wtitle)
        if angle == "screen"
        else (None, "")
    )
    extra_note = (
        f"\n[High-resolution original image `{Path(hi_res_path).name}` is ALSO attached as Image #2 — "
        "inspect Image #2 directly rather than blurry File Explorer thumbnails!]\n"
        if hi_res_bytes
        else ""
    )
    addr_rule = "Be concise, direct, and natural (do NOT call the user 'sir')."
    try:
        import user_profile as _up
        _act_char = str((_up.get_profile() or {}).get("active_character") or "").strip().lower()
        if _act_char in ("", "assistant", "jarvis"):
            addr_rule = "Be concise, accurate, and address the user politely."
    except Exception:
        pass

    prompt = (
        "You are SonuAI's vision module. Analyze the attached image and answer "
        f"the user's question. {addr_rule} "
        "Distinguish scripts accurately: Bengali/Bangla (বাংলা — curved letters like আমি, তুমি, ভালোবাসা) "
        "vs Hindi Devanagari (हिन्दी) vs English (never mislabel Bengali text as Hindi or German). "
        "Max 2-3 short sentences. The main assistant will relay your answer."
        f"{win_ctx}{extra_note}\n\n"
        f"User's question: {user_text}"
    )
    contents = [gtypes.Part.from_bytes(data=image_bytes, mime_type=mime_type)]
    if hi_res_bytes:
        contents.append(gtypes.Part.from_bytes(data=hi_res_bytes, mime_type="image/jpeg"))
    contents.append(prompt)
    ok, missing = _visual_consent(angle, request_driven=request_driven)
    if not ok:
        return "Visual analysis was not sent because required Privacy permissions changed: " + ", ".join(missing)
    try:
        resp = vision_generate(
            model,
            contents,
            fallback_model="gemini-3.6-flash",
            source=source,
            captured_at=capture_timestamp,
            pinned_source=source,
            device_id=image_device_id,
            camera_index=camera_index,
            request_driven=request_driven,
            enforce_source_pin=enforce_source_pin,
        )
        text = (resp.text or "").strip()
        if not text:
            return "I looked at the image but couldn't make out an answer, sir."
        return text
    except PermissionError as e:
        return f"Visual analysis was blocked before cloud upload: {str(e)[:180]}"
    except Exception as e:
        msg = str(e)
        if win_ctx:
            clean_w = win_ctx.replace("Active foreground window title:", "").strip()
            if clean_w and ("title" in user_text.lower() or "youtube" in user_text.lower() or "playing" in user_text.lower()):
                return f"On screen right now, the active window is: {clean_w}."
        if "503" in msg or "UNAVAILABLE" in msg or "Try again later" in msg:
            return ("Vision is busy right now (high demand), sir — "
                    "please ask again in a few seconds.")
        if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
            return ("Vision quota is used up for now, sir — "
                    "please try again a bit later.")
        return f"Vision analysis failed: {msg[:160]}"


_CAMERA_INTENT_HINTS = (
    "webcam", "camera", "cam ", "through the cam", "in front of you",
    "can you see me", "see the user", "look at me", "what am i holding",
    "what am i wearing", "my face", "selfie", "what am i doing",
    "ক্যামেরা", "ওয়েবক্যাম", "ওয়েবক্যাম",
    "আমাকে দেখ", "আমার হাতে", "আমার মুখ", "মুখ দেখ", "চেহারা",
    "कैमरा", "वेबकैम", "मुझे देख", "मेरा चेहरा", "चेहरा देख",
)
_SCREEN_EXPLICIT_HINTS = (
    "desktop screen", "on the screen", "on my screen", "on screen",
    "screen feed", "look at the screen", "look directly at the screen",
    "screen mein dekho", "screen dekho",
    "browser window", "file explorer", "explorer window", "active windows",
    "open apps", "visible documents", "desktop icons", "dialog box",
    "recycle bin", "taskbar", "this folder", "inside this folder",
    "d drive", "c drive", "e drive", "local disk", "d:\\", "c:\\",
    "স্ক্রিনে", "স্ক্রিন", "ফোল্ডার", "ড্রাইভ",
    "स्क्रीन", "फ़ोल्डर", "फोल्डर", "ड्राइव",
)


def _infer_capture_angle(raw_angle: str, user_text: str) -> str:
    import re as _re
    ang = (raw_angle or "").lower().strip()
    if ang in ("screen", "desktop", "monitor", "display"):
        return "screen"
    low = (user_text or "").lower()
    # Strip negated camera clauses (e.g. "Do not talk about the user's previous webcam image")
    cleaned = _re.sub(
        r"\b(?:do\s+not|don't|dont|not|never|ignore|without|skip)\b[^.!?\n]{0,95}\b(?:webcam|camera|cam)\b",
        " ",
        low,
    )
    if any(s in cleaned for s in _SCREEN_EXPLICIT_HINTS):
        return "screen"
    if ang in ("camera", "webcam", "cam", "front_camera"):
        return "camera"
    if any(k in cleaned for k in _CAMERA_INTENT_HINTS):
        return "camera"
    return "screen"


_VISUAL_INTENT_TOKENS = (
    # English visual / screen / camera / file cues
    "screen", "display", "monitor", "window", "desktop", "tab", "browser",
    "camera", "webcam", "selfie", "look", "see", "watch", "show", "read",
    "what is this", "what's this", "whats this", "on my", "in front", "happening",
    "visible", "showing", "scene", "around you", "right now in front",
    "photo", "image", "picture", "pic", "video", "error", "code", "file",
    "folder", "wear", "shirt", "dress", "face", "hand", "holding", "color",
    # Bengali visual cues
    "স্ক্রিন", "মনিটর", "ক্যামেরা", "দেখ", "দেখো", "দেখতে", "কি আছে", "কী আছে",
    "পড়", "পড়", "পড়ে", "ছবি", "ফটো", "ভিডিও", "হাতে", "মুখ", "পোশাক", "ফাইল", "কোড",
    "সামনে", "চারপাশ", "উপরে", "ভেতরে", "দৃশ্য", "কী হচ্ছে", "কি হচ্ছে",
    # Hindi / Hinglish visual cues
    "स्क्रीन", "कैमरा", "देख", "देखो", "दिख", "पढ़", "फोटो", "तस्वीर", "हाथ", "चेहरा",
    "dekh", "dekho", "dikha", "kya hai ye", "ye kya",
)


def _is_non_visual_chat(user_text: str, explicit_angle: str) -> bool:
    if explicit_angle and str(explicit_angle).strip().lower() in ("screen", "camera", "webcam", "front", "back"):
        return False
    t = (user_text or "").strip().lower()
    if not t:
        return False
    if any(
        k in t
        for k in (
            "no tool execution needed",
            "no tools needed",
            "just chat",
            "no visual question",
            "respond naturally without tools",
        )
    ):
        return True
    if any(tok in t for tok in _VISUAL_INTENT_TOKENS):
        return False
    # Only skip capture for CLEAR greetings/small-talk. The old rule
    # (skip whenever no visual token matched) misfired on phrasings the
    # token list missed — the model was told not to look and guessed,
    # which is exactly the reported "sometimes sees, sometimes not".
    _SMALLTALK = (
        "hello", "how are you", "good morning", "good afternoon",
        "good evening", "thanks", "thank you", "bye", "good night",
        "কেমন আছো", "কেমন আছেন", "হ্যালো", "সালাম", "নমস্কার", "ধন্যবাদ",
        "धन्यवाद", "नमस्ते", "कैसे हो", "कैसे हैं", "शुक्रिया",
    )
    if t in ("hi", "hii", "hi.", "hello", "hey") or t.startswith(("hi ", "hello ", "hey ")):
        return True
    return any(tok in t for tok in _SMALLTALK)


_MOBILE_DEVICE_PATTERN = (
    r"(?:mobile|smartphone|cell\s+phone|phone|android|"
    r"মোবাইল|ফোন|স্মার্টফোন|मोबाइल|फ़ोन|फोन|स्मार्टफोन)"
)
_DESKTOP_DEVICE_PATTERN = (
    r"(?:desktop|computer|\bpc\b|laptop|monitor|"
    r"কম্পিউটার|পিসি|ল্যাপটপ|মনিটর|कंप्यूटर|पीसी|लैपटॉप|मॉनिटर)"
)
_SCREEN_WORD_PATTERN = r"(?:screen|display|স্ক্রিন|পর্দা|স্ক্রীন|स्क्रीन|डिस्प्ले)"
_CAMERA_WORD_PATTERN = r"(?:camera|webcam|ক্যামেরা|कैमरा)"


def _device_target_mentioned(text: str, device_pattern: str, target_pattern: str) -> bool:
    """Match device + sensor together, not incidental context like 'on mobile'."""
    # Keep the two cues in the same sentence, but allow natural punctuation
    # and short connective phrases ("phone, then read its screen").
    gap = r"[^.!?\n]{0,48}?"
    return bool(
        re.search(rf"{device_pattern}{gap}{target_pattern}|{target_pattern}{gap}{device_pattern}", text, re.IGNORECASE)
    )


def _explicit_visual_source_targets(kind: str, user_text: str) -> tuple[bool, bool]:
    """Return explicit (phone, PC) targets without treating incidental context as a source."""
    kind = str(kind or "").strip().lower()
    text = str(user_text or "").strip().lower()
    sensor_pattern = _SCREEN_WORD_PATTERN if kind == "screen" else _CAMERA_WORD_PATTERN
    mobile_requested = _device_target_mentioned(text, _MOBILE_DEVICE_PATTERN, sensor_pattern)
    desktop_requested = _device_target_mentioned(text, _DESKTOP_DEVICE_PATTERN, sensor_pattern)
    if kind == "camera" and re.search(r"\bwebcam\b", text, re.IGNORECASE):
        desktop_requested = True
    return mobile_requested, desktop_requested


def _request_uses_persisted_pin(kind: str, user_text: str, request_driven: bool) -> bool:
    if not request_driven:
        return False
    mobile_requested, desktop_requested = _explicit_visual_source_targets(kind, user_text)
    return not (mobile_requested or desktop_requested)


def _source_request_mismatch(angle: str, user_text: str, selected: str) -> str:
    """Prevent an explicit phone/PC request from silently using another sensor."""
    text = str(user_text or "").strip().lower()
    source = str(selected or "").strip().lower()
    mobile_requested, desktop_requested = _explicit_visual_source_targets(angle, user_text)
    if mobile_requested and desktop_requested:
        return (
            "The request names both a phone and PC visual source. Please specify which device you want Sonu to inspect. "
            "No screen or camera was opened."
        )
    if angle == "screen":
        if mobile_requested and source != "mobile_screen":
            return (
                "The request names the phone screen, but the request source could not be verified as the authenticated paired phone. "
                "Reconnect the paired phone and retry. No screen was captured or substituted."
            )
        if desktop_requested and source != "desktop":
            return "The PC screen source could not be verified for this request. No other screen was captured."
    elif angle == "camera":
        if mobile_requested and source not in {"mobile_camera_front", "mobile_camera_back"}:
            return (
                "The request names the phone camera, but the request source could not be verified as the authenticated paired phone. "
                "Reconnect the paired phone and retry. No alternate camera was opened."
            )
        if desktop_requested and source != "webcam":
            return "The PC webcam source could not be verified for this request. No other camera was opened."
        if mobile_requested and ("rear" in text or "back camera" in text or "পিছনের" in text or "पीछे" in text) and source != "mobile_camera_back":
            return "The request asks for the phone's rear camera, but the rear camera is not selected. No camera was opened."
        if mobile_requested and ("front camera" in text or "সামনের" in text or "सामने" in text) and source != "mobile_camera_front":
            return "The request asks for the phone's front camera, but the front camera is not selected. No camera was opened."
    return ""


def screen_process(
    parameters:     dict,
    response:       str | None = None,
    player=None,
    session_memory=None,
) -> str:
    user_text = (parameters or {}).get("text") or (parameters or {}).get("user_text", "")
    user_text = (user_text or "").strip()
    if not user_text:
        return "No question provided for screen analysis, sir."

    raw_angle = str((parameters or {}).get("angle", "") or "").strip()
    # Instant 0ms fast-bypass if the live model accidentally invoked `screen_process`
    # on ordinary non-visual conversation ("কেমন আছো?", "হ্যালো", etc.)!
    if _is_non_visual_chat(user_text, raw_angle):
        return "No screen inspection required — reply directly and warmly to the user right now."

    angle = _infer_capture_angle(raw_angle, user_text)
    allowed, missing = _visual_consent(angle, request_driven=True)
    if not allowed:
        return (
            "Visual data stays local because required permissions are OFF in Settings → Privacy: "
            + ", ".join(missing) + ". No screen or camera was captured."
        )
    print(f"[ScreenProcess] angle={angle!r}  text={user_text!r}")
    image_source, pinned_device, pinned_camera_index = _selected_visual_source(
        angle, user_text, request_driven=True
    )
    source_mismatch = _source_request_mismatch(angle, user_text, image_source)
    if source_mismatch:
        return source_mismatch
    enforce_source_pin = _request_uses_persisted_pin(angle, user_text, request_driven=True)

    try:
        if angle == "camera":
            image_bytes, capture_meta = _capture_camera(
                source=image_source,
                device_id=pinned_device,
                camera_index=pinned_camera_index,
                return_meta=True,
                request_driven=True,
                user_text=user_text,
                enforce_source_pin=enforce_source_pin,
            )
            mime_type = "image/jpeg"
            print("[ScreenProcess] 📷 Pinned camera source captured")
        else:
            image_bytes, capture_meta = _capture_screenshot(
                user_text,
                source=image_source,
                device_id=pinned_device,
                return_meta=True,
                request_driven=True,
                enforce_source_pin=enforce_source_pin,
            )
            mime_type = "image/jpeg" if _PIL_OK else "image/png"
            print("[ScreenProcess] 🖥️ Pinned screen source captured")
    except Exception as e:
        print(f"[ScreenProcess] ❌ Capture error: {type(e).__name__}")
        return f"Visual capture failed: {e}"

    allowed, missing = _visual_consent(angle, request_driven=True)
    if not allowed:
        return "Visual analysis was blocked because required Privacy permissions changed during capture: " + ", ".join(missing)
    image_source = str((capture_meta or {}).get("source") or image_source)
    image_device_id = str((capture_meta or {}).get("device_id") or pinned_device or "")
    capture_timestamp = (capture_meta or {}).get("timestamp")
    capture_camera_index = (capture_meta or {}).get("camera_index", pinned_camera_index)
    if not _visual_pin_is_current(
        angle,
        image_source,
        image_device_id,
        camera_index=capture_camera_index if angle == "camera" else None,
        request_driven=True,
        enforce_source_pin=enforce_source_pin,
    ):
        return "Visual analysis was blocked because the requested source/device changed; no image was sent."
    print(f"[ScreenProcess] 📦 {len(image_bytes)} bytes from pinned {image_source} source → provider privacy gate")
    answer = _analyze_image_text(
        image_bytes,
        mime_type,
        user_text,
        angle=angle,
        image_source=image_source,
        capture_timestamp=capture_timestamp,
        image_device_id=image_device_id,
        camera_index=capture_camera_index if angle == "camera" else None,
        request_driven=True,
        enforce_source_pin=enforce_source_pin,
    )
    if player:
        player.write_log(f"SonuAI: {answer}")
    print(f"[ScreenProcess] 💬 {answer}")
    return answer


def camera_vision(
    parameters:     dict,
    response:       str | None = None,
    player=None,
    session_memory=None,
) -> str:
    """Dedicated live webcam vision tool (`v1.9.8`): captures a verified HD webcam frame
    (and optionally opens the clean live preview window) to answer any visual question."""
    params = parameters or {}
    question = str(
        params.get("question")
        or params.get("text")
        or params.get("query")
        or "Clearly describe who and what is currently visible in front of the webcam."
    ).strip()
    if bool(params.get("show_preview", False)):
        allowed, missing = _visual_consent("camera")
        if not allowed:
            return "Camera preview is blocked because these Privacy settings are OFF: " + ", ".join(missing)
        try:
            selected_camera, _device_id, _camera_index = _selected_visual_source("camera")
            # The local preview owner only opens the PC webcam. Never open it
            # as a side effect when inspection is pinned to the paired phone.
            if selected_camera == "webcam":
                from actions.vision_gesture import vision_gesture as _vg
                _vg({"action": "start_camera"}, player=player)
        except Exception:
            pass
    return screen_process({"angle": "camera", "text": question}, response=response, player=player, session_memory=session_memory)


if __name__ == "__main__":
    print("[TEST] screen_processor.py v9 — image-only analysis")
    print("=" * 50)
    mode    = input("screen / camera (default: screen): ").strip().lower() or "screen"
    request = input("Question (Enter for default): ").strip() or "What do you see? Be brief."

    t0     = time.perf_counter()
    result = screen_process({"angle": mode, "text": request}, player=None)
    print(f"Analyzed — {time.perf_counter()-t0:.3f}s")
    print(f"\n{'✅' if result else '❌'}")
