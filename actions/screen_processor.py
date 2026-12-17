from core.storage.paths import get_config_path
import io
import json
import sys
import time
try:
    import cv2
except ImportError:
    cv2 = None
try:
    import mss
    import mss.tools
except ImportError:
    mss = None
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


def _visual_consent(angle: str) -> tuple[bool, tuple[str, ...]]:
    capability = "camera_vision" if str(angle or "").lower() == "camera" else "screen_process"
    try:
        from core.privacy import is_capability_enabled, missing_consents
        return is_capability_enabled(capability), missing_consents(capability)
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
    try:
        from core.security import keyring as _kr
        cfg = _kr.load_json(API_CONFIG_PATH)
        if isinstance(cfg, dict) and "camera_index" in cfg:
            return int(cfg["camera_index"])
    except Exception:
        # A protected config that cannot be decrypted must not be reread as
        # plaintext or treated as a source of settings.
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
        from core.security import keyring as _kr
        cfg = _kr.load_json(API_CONFIG_PATH)
        cfg["camera_index"] = best_index
        _kr.save_json(API_CONFIG_PATH, cfg)
        print(f"[Camera] 💾 Camera index {best_index} saved to config.")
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


def _capture_screenshot(user_text: str = "") -> bytes:
    ok, missing = _visual_consent("screen")
    if not ok:
        raise PermissionError("Screen capture and cloud-vision consent required: " + ", ".join(missing))
    low_q = (user_text or "").lower()
    explicit_pc = any(
        w in low_q for w in ("desktop", "pc screen", "computer screen", "windows", "file explorer", "taskbar")
    )
    if not explicit_pc:
        try:
            from core.mobile.mobile_bridge import get_mobile_bridge
            _mb = get_mobile_bridge()
            mob_jpg, mob_meta = _mb.get_latest_frame(max_age_sec=12.0)
            if mob_jpg and _frame_matches_source(str((mob_meta or {}).get("source") or ""), "screen"):
                return mob_jpg
        except Exception:
            pass
    cx, cy = None, None
    try:
        import pyautogui
        pt = pyautogui.position()
        cx, cy = int(pt[0]), int(pt[1])
    except Exception:
        pass
    with mss.mss() as sct:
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
        shot      = sct.grab(mon)
        png_bytes = mss.tools.to_png(shot.rgb, shot.size)
    return _to_jpeg(png_bytes)


def _capture_camera() -> bytes:
    ok, missing = _visual_consent("camera")
    if not ok:
        raise PermissionError("Camera capture and cloud-vision consent required: " + ", ".join(missing))
    # 0. If a paired Sonu AI Agent phone is actively streaming its camera, prefer that live feed!
    try:
        from core.mobile.mobile_bridge import get_mobile_bridge
        _mb = get_mobile_bridge()
        mob_jpg, mob_meta = _mb.get_latest_frame(max_age_sec=15.0)
        if mob_jpg and _frame_matches_source(str(mob_meta.get("source") or ""), "camera"):
            return mob_jpg
    except Exception:
        pass

    # 1. If VisionService already owns the webcam, grab its newest live frame directly
    try:
        from actions.vision_gesture import _service as _vs
        if _vs.is_running and _vs._camera is not None:
            pkt = _vs._camera.latest()
            if pkt is not None:
                frm = getattr(pkt, "frame", None)
                if frm is None and isinstance(pkt, tuple) and len(pkt) >= 1:
                    frm = pkt[0]
                if frm is not None:
                    return _encode_frame_jpeg(frm, balance_exposure=True)
    except Exception:
        pass

    if cv2 is not None:
        preferred = _get_camera_index()
        indices = [preferred] + [i for i in (0, 1, 2, 3) if i != preferred]
        fallback_frame = None

        for idx in indices:
            for backend in _camera_backends():
                cap = (cv2.VideoCapture(idx, backend)
                       if backend is not None else cv2.VideoCapture(idx))
                if not cap.isOpened():
                    try:
                        cap.release()
                    except Exception:
                        pass
                    continue
                frame = None
                # Warm up 12 frames so Windows DirectShow/MSMF Auto-Exposure & White-Balance settle!
                for f_i in range(14):
                    ret, frm = cap.read()
                    if ret and frm is not None:
                        frame = frm
                        m_val = float(frm.mean())
                        if f_i >= 8 and 24.0 <= m_val <= 225.0:
                            break
                cap.release()
                if frame is not None:
                    if float(frame.mean()) > 3.0:
                        return _encode_frame_jpeg(frame, balance_exposure=True)
                    if fallback_frame is None:
                        fallback_frame = frame

        if fallback_frame is not None:
            return _encode_frame_jpeg(fallback_frame, balance_exposure=True)
    else:
        indices = [0, 1, 2, 3]

    # 2. Seamless Mobile Camera Fallback for desktop PCs without a USB webcam (v2.4.0 log fix!)
    try:
        import time as _t_cam
        from core.mobile.mobile_bridge import get_mobile_bridge
        _mb = get_mobile_bridge()
        mob_jpg2, mob_meta2 = _mb.get_latest_frame(max_age_sec=30.0)
        if mob_jpg2 and _frame_matches_source(str((mob_meta2 or {}).get("source") or ""), "camera"):
            return mob_jpg2
        if _mb.has_connected_mobile(max_idle_sec=20.0):
            _mb.send_command("switch_camera", {"facing": "front"}, wait_timeout=1.5)
            deadline = _t_cam.time() + 2.8
            while _t_cam.time() < deadline:
                mob_jpg3, mob_meta3 = _mb.get_latest_frame(max_age_sec=8.0)
                if mob_jpg3 and _frame_matches_source(str((mob_meta3 or {}).get("source") or ""), "camera"):
                    return mob_jpg3
                _t_cam.sleep(0.25)
    except Exception:
        pass

    if cv2 is None:
        raise RuntimeError("OpenCV (cv2) is not available for camera capture.")
    raise RuntimeError(f"Camera could not be opened on indices {indices}")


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
) -> str:
    """Synchronous vision: send image + question to Gemini, return the text answer.
    This is the path that feeds vision results BACK into the main conversation.

    Uses vision_generate(): retries 503/high-demand spikes with backoff,
    rotates keys on quota, then falls back to lighter models / Groq Vision.
    """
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
    try:
        resp = vision_generate(
            model,
            contents,
            fallback_model="gemini-3.6-flash",
            source="camera" if angle == "camera" else "screen",
        )
        text = (resp.text or "").strip()
        if not text:
            return "I looked at the image but couldn't make out an answer, sir."
        return text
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
    "what is this", "what's this", "whats this", "on my", "in front",
    "photo", "image", "picture", "pic", "video", "error", "code", "file",
    "folder", "wear", "shirt", "dress", "face", "hand", "holding", "color",
    # Bengali visual cues
    "স্ক্রিন", "মনিটর", "ক্যামেরা", "দেখ", "দেখো", "দেখতে", "কি আছে", "কী আছে",
    "পড়", "পড়", "পড়ে", "ছবি", "ফটো", "ভিডিও", "হাতে", "মুখ", "পোশাক", "ফাইল", "কোড",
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
    return not any(tok in t for tok in _VISUAL_INTENT_TOKENS)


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
    allowed, missing = _visual_consent(angle)
    if not allowed:
        return (
            f"Visual analysis is blocked because these Privacy settings are OFF: {', '.join(missing)}. "
            "Enable them in Settings → Privacy before requesting screen or camera analysis."
        )
    print(f"[ScreenProcess] angle={angle!r}  text={user_text!r}")

    try:
        if angle == "camera":
            image_bytes = _capture_camera()
            mime_type   = "image/jpeg"
            print("[ScreenProcess] 📷 Camera captured")
        else:
            image_bytes = _capture_screenshot(user_text)
            mime_type   = "image/jpeg" if _PIL_OK else "image/png"
            print("[ScreenProcess] 🖥️ Screen captured")
    except Exception as e:
        import traceback; traceback.print_exc()
        print(f"[ScreenProcess] ❌ Capture error: {e}")
        return f"Screen capture failed: {e}"

    print(f"[ScreenProcess] 📦 {len(image_bytes)} bytes → analyzing")
    answer = _analyze_image_text(image_bytes, mime_type, user_text, angle=angle)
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
        try:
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
