from core.storage.paths import get_data_dir, get_user_data_dir
# actions/vision_gesture.py
# SonuAI — Full-body computer vision service (FREE, local, no AI API)
#
# Uses Google MediaPipe Tasks (free, on-device, accurate) + OpenCV:
#   - HolisticLandmarker: full-body pose (33 pts) + hands (21 pts ×2) + face mesh
#   - FaceDetector: count people
#   - cv2.QRCodeDetector: read QR / barcodes
#
# Modes (continuous, background thread):
#   gesture   — count fingers, detect gestures (peace, thumbs up, point, fist, open hand)
#   air_mouse — index finger moves the cursor, thumb+index pinch = click
#   volume    — thumb–index pinch distance controls system volume
#   motion    — security mode: frame-diff motion detection
#   posture   — full-body posture reporting (arms up/down, lean, sitting/standing)
#   focus     — warns when hand/head leaves the frame
#
# One-shot actions (return a value, no continuous loop):
#   face_count — how many faces/people in frame
#   qr         — read QR / barcode from camera
#   snapshot   — capture one frame & summarize what's on camera

import time
import math
import threading
from pathlib import Path

import cv2
from vision.camera_manager import CameraConfig, CameraManager
from vision.object_detector import DetectorConfig, ObjectDetector
from vision.ocr_engine import CodeReader, OCREngine
from vision.face_privacy import FacePrivacyProcessor
from vision.segmentation import ForegroundSegmenter
from vision.understanding import SceneCaptioner, VisualQuestionAnswering
from vision.anomaly_monitor import AnomalyMonitor
from vision.face_recognition import FaceProfileStore, FaceRecognitionEngine
from vision.multimodal import MultimodalVision
from vision.recording import VisionRecorder
from vision.opencv_face_verifier import OpenCVFaceVerifier
from vision.event_store import VisionEventStore

_MP = None  # None=not checked yet, False=unavailable, tuple=available


def _get_mp():
    """Lazily import mediapipe; returns (mp_python, mp_vision, MPImage, MPImageFormat) or None."""
    global _MP
    if _MP is None:
        try:
            from mediapipe.tasks import python as mp_python
            from mediapipe.tasks.python import vision as mp_vision
            from mediapipe import Image as MPImage
            from mediapipe import ImageFormat as MPImageFormat
            _MP = (mp_python, mp_vision, MPImage, MPImageFormat)
        except ImportError:
            _MP = False
    return _MP or None

_PYAUTOGUI = None  # None=not checked yet, False=unavailable, True=available


def _camera_consent_enabled() -> bool:
    try:
        from core.privacy import is_enabled
        return is_enabled("camera")
    except Exception:
        return False


def _camera_source_info() -> tuple[str, str, int | None]:
    try:
        import user_profile as _up
        from core.vision.source_selection import selected_device_id, selected_source
        profile = _up.get_profile()
        return (
            selected_source(profile, "camera"),
            selected_device_id(profile, "camera"),
            profile.get("vision_camera_index"),
        )
    except Exception:
        return "", "", None


def _webcam_pin_matches(camera) -> bool:
    source, _device_id, preferred_index = _camera_source_info()
    if source != "webcam":
        return False
    if preferred_index is None:
        return True
    return getattr(getattr(camera, "config", None), "index", None) == preferred_index


def _get_pyautogui():
    """Lazily import pyautogui; returns the module or None."""
    global _PYAUTOGUI
    if _PYAUTOGUI is None:
        try:
            import pyautogui
            _PYAUTOGUI = pyautogui
        except ImportError:
            _PYAUTOGUI = False
    return _PYAUTOGUI or None


BASE_DIR = __import__("pathlib").Path(__import__("sys").executable).parent if getattr(__import__("sys"), "frozen", False) else __import__("pathlib").Path(__file__).resolve().parent.parent
MODELS_DIR = BASE_DIR / "models"

MODES = {"gesture", "air_mouse", "volume", "motion", "posture", "objects", "preview"}
_MP_OPTIONAL_MODES = {"motion", "objects", "preview"}

# ── Landmark indices ──────────────────────────────────────────────────────────
HAND_INDEX_TIP  = 8
HAND_THUMB_TIP  = 4
HAND_THUMB_IP   = 3
HAND_WRIST      = 0
HAND_PINKY_PIP  = 18

POS_SHOULDER_L = 11
POS_SHOULDER_R = 12
POS_ELBOW_L    = 13
POS_ELBOW_R    = 14
POS_WRIST_L    = 15
POS_WRIST_R    = 16
POS_HIP_L      = 23
POS_HIP_R      = 24
POS_NOSE       = 0


def _dist(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def _finger_count(hand) -> int:
    """Counts extended fingers for a MediaPipe hand landmark list."""
    if not hand:
        return 0
    tips = [8, 12, 16, 20]
    mcp  = [5, 9, 13, 17]
    count = 0
    for tip, base in zip(tips, mcp):
        if hand[tip].y < hand[base].y:
            count += 1
    # thumb: compare thumb tip x vs pinky MCP x on the same hand
    if hand[4].x < hand[17].x:
        count += 1
    return count


def _gesture_name(fingers: int, pinch: bool, point: bool) -> str:
    if pinch and fingers <= 1:
        return "pinch / grab"
    if fingers == 0:
        return "fist"
    if fingers == 5:
        return "open hand"
    if fingers == 1 and point:
        return "pointing"
    if fingers == 1:
        return "one finger (index)"
    if fingers == 2 and not point:
        return "peace sign"
    if fingers == 2:
        return "two fingers"
    if fingers == 3:
        return "three fingers"
    if fingers == 4:
        return "four fingers"
    return f"{fingers} fingers"


class VisionService:
    """Background-thread camera service with switchable modes."""

    def __init__(self):
        self._lock      = threading.Lock()
        self._init_lock = threading.Lock()
        self._running   = False
        self._mode      = "gesture"
        self._thread    = None
        self._cap       = None
        self._camera    = None
        self._last_capture_timestamp = None
        self._last_capture_source = ""
        self._last_capture_device_id = ""
        self._last_capture_camera_index = None
        self._player    = None
        self._speak     = None
        self._ts        = 0
        self._last_tell = 0
        self._holistic  = None
        self._faces     = None
        self._prev_gray = None
        self._ready     = threading.Event()
        self._start_error = None
        self._object_detector = ObjectDetector(
            DetectorConfig(model_path=MODELS_DIR / "yolo11n.onnx")
        )
        self._ocr_engine = OCREngine()
        self._code_reader = CodeReader()
        self._privacy_processor = FacePrivacyProcessor()
        self._segmenter = ForegroundSegmenter()
        self._captioner = SceneCaptioner()
        self._vqa = VisualQuestionAnswering()
        self._anomaly_monitor = AnomalyMonitor()
        self._event_store = VisionEventStore(get_data_dir() / "vision" / "events.db")
        self._face_profiles = FaceProfileStore(get_data_dir() / "vision" / "face_profiles.json")
        self._face_recognition = FaceRecognitionEngine(self._face_profiles)
        self._opencv_identity = OpenCVFaceVerifier(
            MODELS_DIR / "face_detection_yunet_2023mar.onnx",
            MODELS_DIR / "face_recognition_sface_2021dec.onnx",
            self._face_profiles,
        )
        self._multimodal = MultimodalVision()
        self._recorder = VisionRecorder()

    # ── Setup / control ───────────────────────────────────────────────────────
    def configure(self, player=None, speak=None):
        self._player = player
        self._speak  = speak

    def start(self, mode: str = "gesture") -> str:
        mode = (mode or "gesture").lower().strip()
        if not _camera_consent_enabled():
            return "Camera capture is disabled in Privacy settings. Enable it before starting vision."
        selected_camera, _device_id, _camera_index = _camera_source_info()
        if selected_camera != "webcam":
            return (
                f"Continuous VisionService requires the pinned PC webcam; the selected camera source is {selected_camera or 'unavailable'}. "
                "No alternate camera was opened. Use camera_vision for a supported one-shot source."
            )
        if mode not in MODES:
            return f"Unknown vision mode: {mode}. Use: gesture, air_mouse, volume, motion, posture, objects, preview"
        if mode not in _MP_OPTIONAL_MODES and _get_mp() is None:
            return "MediaPipe is not installed. Run: pip install mediapipe"
        with self._init_lock:
            with self._lock:
                already = self._running
                self._mode = mode
            self._start_error = None
            if not already:
                self._ready.clear()
                self._thread = threading.Thread(target=self._loop, daemon=True, name="VisionGestureThread")
                self._thread.start()
                ok = self._ready.wait(timeout=32)
                if not ok:
                    return "Camera failed to open in time, sir."
                err = getattr(self, "_start_error", None)
                if err:
                    if str(err).startswith("camera-source-pinned:"):
                        return f"VisionService stayed closed: {str(err).split(':', 1)[1].strip()}. No alternate camera was opened."
                    # v1.5.1 / v1.7.1: NEVER claim "Vision mode active" when camera or model failed
                    if str(err).startswith("model-load-failed:"):
                        return f"Vision model failed to initialize: {err.split(':', 1)[1].strip()}"
                    return ("Camera is not available right now, sir — another "
                            "app may be using it, or no camera is connected.")
            return f"Vision mode active: {mode}. Say 'stop vision' when done."

    def stop(self) -> str:
        # Only flag stop; the loop thread owns the capture object and releases
        # it on exit — releasing here races with the loop's read()/release().
        with self._lock:
            self._running = False
        try:
            self._recorder.stop()
        except Exception:
            pass
        return "Vision stopped, sir."

    @property
    def is_running(self) -> bool:
        return self._running

    def _make_base_options(self, mp_python, model_file: Path):
        """Prefer MediaPipe GPU delegate when hardware GPU is available, with
        automatic CPU fallback on Windows/CPU-only systems."""
        try:
            from core.device.hardware import has_hardware_gpu
            if has_hardware_gpu() and hasattr(mp_python.BaseOptions, "Delegate"):
                return mp_python.BaseOptions(
                    model_asset_path=str(model_file),
                    delegate=mp_python.BaseOptions.Delegate.GPU,
                )
        except Exception:
            pass
        return mp_python.BaseOptions(model_asset_path=str(model_file))

    def _build_tools(self):
        mp = _get_mp()
        if mp is None:
            return False
        mp_python, mp_vision, MPImage, MPImageFormat = mp
        self._mp_image_factory = MPImage
        self._mp_image_format = MPImageFormat

        holistic_path = MODELS_DIR / "holistic_landmarker.task"
        try:
            base = self._make_base_options(mp_python, holistic_path)
            self._holistic = mp_vision.HolisticLandmarker.create_from_options(
                mp_vision.HolisticLandmarkerOptions(
                    base_options=base,
                    running_mode=mp_vision.RunningMode.VIDEO,
                    min_pose_detection_confidence=0.5,
                    min_hand_landmarks_confidence=0.5,
                    min_face_landmarks_confidence=0.5,
                )
            )
        except Exception:
            base = mp_python.BaseOptions(model_asset_path=str(holistic_path))
            self._holistic = mp_vision.HolisticLandmarker.create_from_options(
                mp_vision.HolisticLandmarkerOptions(
                    base_options=base,
                    running_mode=mp_vision.RunningMode.VIDEO,
                    min_pose_detection_confidence=0.5,
                    min_hand_landmarks_confidence=0.5,
                    min_face_landmarks_confidence=0.5,
                )
            )

        face_path = MODELS_DIR / "face_detector.tflite"
        try:
            fbase = self._make_base_options(mp_python, face_path)
            self._faces = mp_vision.FaceDetector.create_from_options(
                mp_vision.FaceDetectorOptions(
                    base_options=fbase,
                    running_mode=mp_vision.RunningMode.VIDEO,
                )
            )
        except Exception:
            self._faces = mp_vision.FaceDetector.create_from_options(
                mp_vision.FaceDetectorOptions(
                    base_options=mp_python.BaseOptions(model_asset_path=str(face_path)),
                    running_mode=mp_vision.RunningMode.VIDEO,
                )
            )
        return True

    # ── Main loop ─────────────────────────────────────────────────────────────
    def _loop(self):
        # Recheck just before touching the hardware in case consent was revoked
        # between the UI action and the worker startup.
        if not _camera_consent_enabled():
            with self._lock:
                self._running = False
            self._start_error = "camera-consent-disabled"
            self._ready.set()
            return
        selected_camera, _device_id, _camera_index = _camera_source_info()
        if selected_camera != "webcam":
            with self._lock:
                self._running = False
            self._start_error = f"camera-source-pinned:{selected_camera or 'unavailable'}"
            self._ready.set()
            return
        # v1.9.8: try saved camera index first, then probe 0..4 with 10s hardware warmup
        cam = None
        probe_order: list[int] = []
        try:
            from core.vision.camera_broker import load_saved_camera_index, save_camera_index
            saved_idx = load_saved_camera_index()
            if saved_idx is not None:
                probe_order = [int(saved_idx)]
        except Exception:
            save_camera_index = None  # type: ignore[assignment]
        if not probe_order:
            probe_order = [0, 1, 2, 3, 4]

        for idx in probe_order:
            c = CameraManager(CameraConfig(index=idx, width=640, height=480))
            if c.start():
                cam = c
                try:
                    if callable(save_camera_index):
                        save_camera_index(idx)
                except Exception:
                    pass
                print(f"[VisionGesture] ✅ Camera opened on index {idx}")
                break
            else:
                try:
                    c.stop()
                except Exception:
                    pass
        if cam is None:
            print("[VisionGesture] ❌ Camera failed to open (indices 0-4)")
            with self._lock:
                self._running = False
            self._start_error = "camera-unavailable"
            self._ready.set()
            return
        self._camera = cam

        with self._lock:
            cur_mode = self._mode

        self._holistic = None
        self._faces = None
        if cur_mode not in _MP_OPTIONAL_MODES:
            try:
                self._build_tools()
            except Exception as e:
                print(f"[VisionGesture] ❌ Model load failed: {e}")
                # If preview or arcade window is open, keep camera live in preview/objects fallback!
                preview_active = bool(
                    self._player and (
                        getattr(self._player, "vision_preview_open", False)
                        or getattr(self._player, "arcade_open", False)
                    )
                )
                if preview_active:
                    with self._lock:
                        self._mode = "preview"
                else:
                    self._start_error = f"model-load-failed: {e}"
                    self._camera.stop()
                    self._camera = None
                    with self._lock:
                        self._running = False
                    self._ready.set()
                    return

        with self._lock:
            self._running = True
        self._ready.set()
        print("[VisionGesture] ✅ Camera running")

        blur_preview = False
        try:
            import user_profile as _up
            blur_preview = bool((_up.get_profile() or {}).get("privacy_blur_preview", False))
        except Exception:
            blur_preview = False

        while self._running and _camera_consent_enabled() and _webcam_pin_matches(self._camera):
            packet = self._camera.latest()
            if packet is None or packet.sequence <= self._ts:
                time.sleep(0.02)
                continue
            self._ts = packet.sequence
            if self._player and getattr(self._player, "vision_preview_open", False):
                preview_frame = self._privacy_processor.blur(packet.frame)[0] if blur_preview else packet.frame
                try:
                    self._player.set_vision_frame(preview_frame)
                except Exception:
                    pass
            if self._player and getattr(self._player, "arcade_open", False):
                try:
                    self._player.set_arcade_frame(packet.frame)
                except Exception:
                    pass
            if self._recorder.is_recording:
                safe_frame, _ = self._privacy_processor.blur(packet.frame)
                self._recorder.write(safe_frame)
            with self._lock:
                mode = self._mode
            try:
                self._process(packet.frame, mode, self._ts)
            except Exception as e:
                print(f"[VisionGesture] ⚠️ {e}")
            time.sleep(0.02)

        try:
            self._recorder.stop()
        except Exception:
            pass
        if self._camera:
            self._camera.stop()
        self._camera = None
        with self._lock:
            self._running = False
        print("[VisionGesture] 🔴 Camera stopped")

    def _process(self, frame, mode: str, ts: int):
        if mode == "preview":
            return
        if mode == "motion":
            self._handle_motion(frame)
            return
        if mode == "objects":
            self._handle_objects(frame, ts)
            return
        if self._holistic is None:
            self._build_tools()
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_image = self._mp_image_factory(image_format=self._mp_image_format.SRGB, data=rgb)

        res = self._holistic.detect_for_video(mp_image, ts * 20)
        pose = res.pose_landmarks if res.pose_landmarks else None
        hands = []
        if res.right_hand_landmarks:
            hands.append(res.right_hand_landmarks)
        if res.left_hand_landmarks:
            hands.append(res.left_hand_landmarks)

        if mode == "gesture":
            self._handle_gesture(hands)
        elif mode == "air_mouse":
            self._handle_air_mouse(hands)
        elif mode == "volume":
            self._handle_volume(hands)
        elif mode == "posture":
            self._handle_posture(pose)

    # ── Mode handlers ─────────────────────────────────────────────────────────
    def _tell(self, text: str, cooldown: float = 1.5):
        now = time.time()
        if now - self._last_tell < cooldown:
            return
        self._last_tell = now
        if self._speak:
            try:
                self._speak(text)
            except Exception:
                pass
        if self._player:
            self._player.write_log(f"Vision: {text}")
            try:
                self._player.set_vision_signal(text)
            except Exception:
                pass
        print(f"[VisionGesture] 💬 {text}")

    def _handle_gesture(self, hands):
        if not hands:
            return
        hand = hands[0]
        fingers = _finger_count(hand)
        thumb = hand[HAND_THUMB_TIP]
        idx   = hand[HAND_INDEX_TIP]
        pinch = _dist(thumb, idx) < 0.07
        point = not pinch and fingers == 1 and hand[HAND_INDEX_TIP].y < hand[HAND_WRIST].y
        name  = _gesture_name(fingers, pinch, point)
        self._tell(f"Gesture detected: {name}.", cooldown=2.0)
        if self._player and hasattr(self._player, "set_arcade_signal"):
            self._player.set_arcade_signal(name, idx.x)

    def _handle_air_mouse(self, hands):
        pyautogui = _get_pyautogui()
        if not hands or pyautogui is None:
            return
        hand = hands[0]
        idx = hand[HAND_INDEX_TIP]
        scr_w, scr_h = pyautogui.size()
        # Kamera mirror ko'rgani uchun x ni teskari qilish:
        # barmoq chapga yursa kursor ham chapga yurishi kerak.
        x = int((1.0 - idx.x) * scr_w)
        y = int(idx.y * scr_h)
        try:
            pyautogui.moveTo(x, y, duration=0.05)
        except Exception:
            pass
        thumb = hand[HAND_THUMB_TIP]
        if _dist(thumb, idx) < 0.06:
            try:
                pyautogui.click()
            except Exception:
                pass
            self._tell("Click.", cooldown=1.0)

    def _handle_volume(self, hands):
        if not hands:
            return
        hand = hands[0]
        thumb = hand[HAND_THUMB_TIP]
        idx   = hand[HAND_INDEX_TIP]
        d = _dist(thumb, idx)
        pct = int(max(0, min(100, (1 - d / 0.4) * 100)))
        try:
            from actions.computer_settings import volume_set
            volume_set(pct)
        except Exception:
            pass
        self._tell(f"Volume {pct}%.", cooldown=3.0)

    def _handle_posture(self, pose):
        if not pose:
            if self._player and hasattr(self._player, "set_arcade_pose"):
                self._player.set_arcade_pose(False, 0.0)
            self._tell("No body detected in frame.", cooldown=5.0)
            return
        nose = pose[POS_NOSE]
        so   = (pose[POS_SHOULDER_L], pose[POS_SHOULDER_R])
        sh_mid = ((so[0].x + so[1].x) / 2, (so[0].y + so[1].y) / 2)
        wrist_top = min(pose[POS_WRIST_L].y, pose[POS_WRIST_R].y)
        shoulder_y = min(so[0].y, so[1].y)

        if wrist_top < shoulder_y - 0.1:
            if self._player and hasattr(self._player, "set_arcade_pose"):
                self._player.set_arcade_pose(True, 0.0)
            self._tell("Arms are raised.", cooldown=4.0)
        elif abs(nose.x - sh_mid[0]) > 0.12:
            if self._player and hasattr(self._player, "set_arcade_pose"):
                self._player.set_arcade_pose(False, abs(nose.x - sh_mid[0]))
            self._tell("Leaning to the side.", cooldown=4.0)
        else:
            if self._player and hasattr(self._player, "set_arcade_pose"):
                self._player.set_arcade_pose(False, 0.0)
            self._tell("Body detected, neutral posture.", cooldown=8.0)

    def _handle_motion(self, frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (21, 21), 0)
        if self._prev_gray is None:
            self._prev_gray = gray
            return
        diff = cv2.absdiff(self._prev_gray, gray)
        self._prev_gray = gray
        thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)[1]
        motion_pct = (thresh > 0).mean()
        if motion_pct > 0.15:
            self._tell(f"Motion detected, sir. Coverage {motion_pct * 100:.0f}%.", cooldown=3.0)

    def _handle_objects(self, frame, ts):
        events = self._object_detector.detect(frame, timestamp=time.time())
        if events:
            anomalies = self._anomaly_monitor.observe(events)
            self._event_store.add_many(events + anomalies)
            counts = {}
            for event in events:
                counts[event.label] = counts.get(event.label, 0) + 1
            summary = ", ".join(f"{count} {label}" for label, count in counts.items())
            self._tell(f"Objects detected: {summary}.", cooldown=2.0)
            if anomalies:
                self._tell("Anomaly detected: scene changed.", cooldown=4.0)
            if self._player and hasattr(self._player, "set_vision_detections"):
                self._player.set_vision_detections(events)
                self._player.set_vision_signal(self._captioner.caption(events))
        elif self._object_detector.error and self._player and hasattr(self._player, "set_vision_signal"):
            self._player.set_vision_signal("OBJECT DETECTION: " + self._object_detector.error)

    # ── One-shot actions ──────────────────────────────────────────────────────
    def _open_camera(self):
        if not _camera_consent_enabled() or _camera_source_info()[0] != "webcam":
            return None
        try:
            from core.vision.camera_broker import open_verified_capture
            cap, _frm, _idx = open_verified_capture(cv2)
            return cap
        except Exception:
            return None

    def _capture_frames(self, count: int = 5):
        if not _camera_consent_enabled():
            return []
        source, device_id, camera_index = _camera_source_info()
        if source in {"mobile_camera_front", "mobile_camera_back"}:
            try:
                from core.mobile.mobile_bridge import get_mobile_bridge
                from core.vision.source_selection import remember_mobile_device_if_unset
                frame_bytes, meta = get_mobile_bridge().get_latest_frame(
                    max_age_sec=4.5,
                    source=source,
                    device_id=device_id or None,
                )
                if not frame_bytes:
                    return []
                observed_device = str((meta or {}).get("device_id") or "").strip()
                if not observed_device:
                    return []
                expected_device = device_id or remember_mobile_device_if_unset(
                    "camera", source, observed_device
                )
                if not expected_device or expected_device != observed_device:
                    return []
                if not _camera_consent_enabled():
                    return []
                current_source, current_device, current_index = _camera_source_info()
                if current_source != source or current_device != expected_device:
                    return []
                captured_at = float((meta or {}).get("ts"))
                if time.time() - captured_at > 4.5 or captured_at - time.time() > 60.0:
                    return []
                import numpy as np
                frame = cv2.imdecode(
                    np.frombuffer(frame_bytes, dtype=np.uint8), cv2.IMREAD_COLOR
                )
                if frame is None:
                    return []
                self._last_capture_timestamp = captured_at
                self._last_capture_source = source
                self._last_capture_device_id = expected_device
                self._last_capture_camera_index = current_index
                return [frame]
            except Exception:
                return []
        if source != "webcam":
            return []

        # Reuse only fresh frames from the selected PC webcam owner.
        if self._running and self._camera is not None:
            frames = []
            seen_sequences = set()
            deadline = time.monotonic() + max(0.25, min(2.0, max(1, count) * 0.08))
            while len(frames) < max(1, count) and time.monotonic() < deadline:
                pkt = self._camera.latest()
                if pkt is not None:
                    try:
                        captured_at = float(pkt.timestamp)
                        age = time.time() - captured_at
                        packet_index = getattr(getattr(self._camera, "config", None), "index", None)
                        if (
                            age <= 5.0
                            and age >= -60.0
                            and (camera_index is None or packet_index == camera_index)
                            and pkt.sequence not in seen_sequences
                            and pkt.frame is not None
                        ):
                            frames.append(pkt.frame.copy())
                            seen_sequences.add(pkt.sequence)
                            self._last_capture_timestamp = captured_at
                            self._last_capture_source = "webcam"
                            self._last_capture_device_id = ""
                            self._last_capture_camera_index = camera_index
                    except Exception:
                        pass
                time.sleep(0.035)
            if frames:
                return frames

        cap = self._open_camera()
        if cap is None or not cap.isOpened():
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
            return []
        for _ in range(5):
            current_source, _current_device, current_index = _camera_source_info()
            if (
                not _camera_consent_enabled()
                or current_source != "webcam"
                or current_index != camera_index
            ):
                cap.release()
                return []
            cap.read()
        frames = []
        for _ in range(max(1, count)):
            current_source, _current_device, current_index = _camera_source_info()
            if (
                not _camera_consent_enabled()
                or current_source != "webcam"
                or current_index != camera_index
            ):
                break
            ok, frame = cap.read()
            captured_at = time.time()
            if ok and frame is not None:
                frames.append(frame)
                self._last_capture_timestamp = captured_at
                self._last_capture_source = "webcam"
                self._last_capture_device_id = ""
                self._last_capture_camera_index = camera_index
            if count > 1:
                time.sleep(0.04)
        cap.release()
        return frames

    def _ask_multimodal(self, frame, question: str) -> str:
        return self._multimodal.ask(
            frame,
            question,
            captured_at=self._last_capture_timestamp,
            source=self._last_capture_source or "webcam",
            device_id=self._last_capture_device_id,
            camera_index=self._last_capture_camera_index,
        )

    def face_count(self) -> str:
        frames = self._capture_frames(6)
        if not frames:
            return "Could not capture camera frame, sir."
        mp = _get_mp()
        if mp is not None:
            mp_python, mp_vision, MPImage, MPImageFormat = mp
            try:
                det = mp_vision.FaceDetector.create_from_options(
                    mp_vision.FaceDetectorOptions(
                        base_options=mp_python.BaseOptions(model_asset_path=str(MODELS_DIR / "face_detector.tflite")),
                        running_mode=mp_vision.RunningMode.IMAGE,
                    )
                )
                n_faces = 0
                for frame in frames:
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    mp_image = MPImage(image_format=MPImageFormat.SRGB, data=rgb)
                    res = det.detect(mp_image)
                    if res.detections:
                        n_faces = max(n_faces, len(res.detections))
                return f"I see {n_faces} person(s) in front of the camera, sir."
            except Exception:
                pass
        # OpenCV Haar fallback if MediaPipe is unavailable
        try:
            n_faces = max(len(self._privacy_processor.detect(f)) for f in frames)
            return f"I see {n_faces} person(s) in front of the camera, sir."
        except Exception as e:
            return f"Face detection failed: {e}"

    def read_qr(self) -> str:
        try:
            qd = cv2.QRCodeDetector()
            frames = self._capture_frames(10)
            for frame in frames:
                data, *_ = qd.detectAndDecode(frame)
                if data:
                    return f"QR code read: {data[:150]}"
            return "I couldn't find a QR code, sir. Make sure it's fully visible."
        except Exception as e:
            return f"QR reading failed: {e}"

    def read_text(self) -> str:
        """Capture one frame and return readable text (Tesseract OCR -> Multimodal fallback)."""
        try:
            frame = self._capture_frame()
            if frame is None:
                return "Could not capture camera frame, sir."
            events = self._ocr_engine.extract(frame)
            if events:
                text = " ".join(event.label for event in events)
                return f"I can read: {text[:1000]}"
            # Fallback to Multimodal Vision when native Tesseract is not installed on Windows
            mm_ans = self._ask_multimodal(frame, "Read all visible text in this camera frame accurately.")
            if mm_ans and not mm_ans.lower().startswith("multimodal"):
                return mm_ans
            return self._ocr_engine.error or "I couldn't find readable text, sir."
        except Exception as e:
            return f"OCR failed: {e}"

    def remove_background_snapshot(self) -> str:
        """Capture a frame, remove its background, and save a PNG artifact."""
        try:
            frame = self._capture_frame()
            if frame is None:
                return "Could not capture camera frame, sir."
            output = self._segmenter.remove_background(frame, transparent=True)
            if output is None:
                return self._segmenter.error or "Background removal failed, sir."
            out_dir = get_data_dir() / "vision"
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / f"foreground_{int(time.time())}.png"
            cv2.imwrite(str(path), output)
            return f"Background removed. Saved transparent image to {path}."
        except Exception as e:
            return f"Background removal failed: {e}"

    def describe_scene(self, question: str = "") -> str:
        """Capture one frame and answer from local detector/OCR evidence (with Multimodal fallback)."""
        try:
            frame = self._capture_frame()
            if frame is None:
                return "Could not capture camera frame, sir."
            events = self._object_detector.detect(frame, timestamp=time.time())
            events.extend(self._ocr_engine.extract(frame))
            events.extend(self._privacy_processor.detect(frame))
            if events:
                if question:
                    return self._vqa.answer(question, events)
                return self._captioner.caption(events)
            mm_q = question or "Describe what you see in front of the camera in 2 concise sentences."
            mm_ans = self._ask_multimodal(frame, mm_q)
            if mm_ans and not mm_ans.lower().startswith("multimodal"):
                return mm_ans
            return self._captioner.caption(events)
        except Exception as e:
            return f"Scene understanding failed: {e}"

    def _capture_frame(self):
        frames = self._capture_frames(1)
        return frames[-1] if frames else None

    def register_face(self, name: str) -> str:
        if not str(name).strip():
            return "Please provide a profile name, for example: register my face as Doniyor."
        frame = self._capture_frame()
        if self._opencv_identity.load():
            if self._opencv_identity.enroll(name, frame):
                return f"Face profile registered for {name} using local OpenCV verification."
            return self._opencv_identity.error or "Face registration failed, sir."
        embedding = self._face_recognition.embedding_from_frame(frame)
        if embedding is None:
            return self._face_recognition.error or "Face registration is unavailable, sir."
        self._face_profiles.add(name, embedding)
        return f"Face profile registered for {name}."

    def identify_face(self) -> str:
        self._face_profiles.load()
        if not self._face_profiles.profiles:
            return (
                "No face profile is registered yet, sir. "
                "Do NOT retry identify_face — offer to enroll the user's face once using "
                "vision_gesture(action='register_face', name='<user_name>')."
            )
        if self._opencv_identity.load():
            best = (False, None, None)
            for frame in self._capture_frames(5):
                result = self._opencv_identity.verify(frame)
                if result[2] is not None and (best[2] is None or result[2] > best[2]):
                    best = result
                if result[0]:
                    return f"Identity verified: {result[1]} (match {result[2]:.2f}), sir."
            if best[1] is not None:
                return f"Identity verification failed: best match {best[1]} scored {best[2]:.2f}, sir."
            return "Identity verification failed: face not recognized, sir."
        frame = self._capture_frame()
        embedding = self._face_recognition.embedding_from_frame(frame)
        if embedding is None:
            return self._face_recognition.error or "Face recognition is unavailable, sir."
        name = self._face_recognition.identify(embedding)
        return f"I recognize {name}, sir." if name else "Unknown face, sir."

    def ask_multimodal(self, question: str = "Describe this scene.") -> str:
        frame = self._capture_frame()
        return self._ask_multimodal(frame, question)

    def start_recording(self) -> str:
        if not self._running or not self._camera:
            return "Start a vision camera mode before recording, sir."
        packet = self._camera.latest()
        if packet is None:
            return "Camera has not produced a frame yet, sir."
        height, width = packet.frame.shape[:2]
        path = self._recorder.start(
            VisionRecorder.default_path(get_user_data_dir(create=True)),
            (width, height),
        )
        return f"Privacy-safe recording started: {path}"

    def stop_recording(self) -> str:
        path = self._recorder.stop()
        return f"Recording saved: {path}" if path else "No recording is active, sir."

    def snapshot(self, question: str = "") -> str:
        frame = self._capture_frame()
        if frame is None:
            return "Could not capture camera frame, sir."
        mp = _get_mp()
        if mp is not None:
            mp_python, mp_vision, MPImage, MPImageFormat = mp
            try:
                det = mp_vision.HolisticLandmarker.create_from_options(
                    mp_vision.HolisticLandmarkerOptions(
                        base_options=mp_python.BaseOptions(model_asset_path=str(MODELS_DIR / "holistic_landmarker.task")),
                        running_mode=mp_vision.RunningMode.IMAGE,
                        min_pose_detection_confidence=0.5,
                    )
                )
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                mp_image = MPImage(image_format=MPImageFormat.SRGB, data=rgb)
                res = det.detect(mp_image)
                pose  = res.pose_landmarks if res.pose_landmarks else None
                hands = []
                if res.right_hand_landmarks:
                    hands.append(res.right_hand_landmarks)
                if res.left_hand_landmarks:
                    hands.append(res.left_hand_landmarks)
                desc = []
                if pose:
                    desc.append("a person is in frame")
                else:
                    desc.append("no person detected")
                if hands:
                    n_hands = len(hands)
                    n_fingers = sum(_finger_count(h) for h in hands)
                    desc.append(f"{n_hands} hand(s), {n_fingers} fingers visible")
                return "On camera: " + ", ".join(desc) + "."
            except Exception:
                pass
        return self.describe_scene(question)


_service = VisionService()


def vision_gesture(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
    speak=None,
) -> str:
    """Control the full-body vision service.
    action: start | stop | record_start | record_stop | face_count | qr | ocr | background_remove | describe | vqa | register_face | identify_face | multimodal | snapshot | status
    mode (for start): gesture | air_mouse | volume | motion | posture | focus"""
    params     = parameters or {}
    action     = str(params.get("action", "status")).lower().strip()
    mode       = str(params.get("mode", "gesture")).lower().strip()

    _service.configure(player=player, speak=speak)

    if action in ("start", "start_camera", "camera_on", "open_camera", "enable_camera", "turn_on_camera", "preview"):
        eff_mode = (
            "preview"
            if (action in ("start_camera", "camera_on", "open_camera", "enable_camera", "turn_on_camera", "preview") and "mode" not in params)
            else mode
        )
        # Preview WINDOW only when the user explicitly asks to SEE the
        # preview (user directive): merely turning the camera on / looking
        # captures silently — no window pops up.
        if action in ("preview", "open_preview", "show_preview", "camera_preview", "show_camera") and player is not None and hasattr(player, "open_vision_preview"):
            try:
                player.open_vision_preview()
            except Exception:
                pass
        return _service.start(eff_mode)
    if action in ("stop", "stop_camera", "camera_off", "close_camera", "disable_camera", "turn_off_camera"):
        return _service.stop()
    if action in ("record_start", "start_recording"):
        return _service.start_recording()
    if action in ("record_stop", "stop_recording"):
        return _service.stop_recording()
    if action == "face_count":
        return _service.face_count()
    if action == "qr":
        return _service.read_qr()
    if action in ("ocr", "read_text", "text"):
        return _service.read_text()
    if action in ("background_remove", "remove_background", "cutout"):
        return _service.remove_background_snapshot()
    if action in ("describe", "caption", "scene"):
        return _service.describe_scene()
    if action in ("vqa", "ask_scene", "visual_question"):
        return _service.describe_scene(str(params.get("text", "")))
    if action in ("register_face", "enroll_face"):
        name = params.get("name") or params.get("text") or params.get("person") or ""
        return _service.register_face(str(name))
    if action in ("identify_face", "recognize_face", "verify_identity"):
        return _service.identify_face()
    if action in ("multimodal", "vision_ai"):
        return _service.ask_multimodal(str(params.get("text", "Describe this scene.")))
    if action == "snapshot":
        return _service.snapshot(params.get("text", ""))
    if action in ("status", "info"):
        running = _service.is_running
        with _service._lock:
            mode = _service._mode
        return f"Vision service is {'active' if running else 'stopped'} (mode: {mode})."
    return f"Unknown vision action: {action}, sir. Use start | stop | face_count | qr | snapshot | status"
