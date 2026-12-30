"""Multi-key Gemini API rotation.

Reads all configured API keys (legacy `gemini_api_key` + new list
`gemini_api_keys`) from config/api_keys.json. When a key hits the free-tier
daily quota (429 RESOURCE_EXHAUSTED), it is marked exhausted with a cooldown
and the next configured key is tried automatically. Keys recover once the
cooldown expires (daily quota resets), so old keys keep working again later.
"""
from core.storage.paths import get_config_path, get_state_dir
from core.version import __version__ as APP_VERSION
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


CONFIG_PATH = get_config_path("api_keys.json")
STATE_PATH = get_state_dir("api_key_state.json")

# Free-tier daily quota resets ~midnight; 8h cooldown is a safe approximation.
RESET_COOLDOWN = 8 * 3600

_lock  = threading.Lock()
_state = None  # {key_hash: {"until": ts}}
_pos   = 0


def _hash(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def _load_state() -> dict:
    global _state
    if _state is None:
        try:
            _state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            _state = {}
    return _state


def _save_state() -> None:
    try:
        tmp = STATE_PATH.with_suffix(STATE_PATH.suffix + ".tmp")
        tmp.write_text(json.dumps(_state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, STATE_PATH)
    except Exception:
        pass


def get_all_keys() -> list:
    keys = []
    # Environment variables first (dev / CI / docker friendly).
    env_key = os.environ.get("SONUAI_GEMINI_API_KEY", "").strip()
    env_keys = os.environ.get("SONUAI_GEMINI_API_KEYS", "").strip()
    if env_key:
        keys.append(env_key)
    if env_keys:
        keys.extend(k.strip() for k in env_keys.split(",") if k.strip())
    try:
        from core.security import keyring as _kr
        cfg = _kr.load_json(CONFIG_PATH)
    except Exception:
        # Do not interpret encrypted JSON as a usable plaintext key if the
        # keyring is unavailable; environment keys above remain usable.
        cfg = {}
    lst = cfg.get("gemini_api_keys")
    if isinstance(lst, list):
        keys.extend(k for k in lst if isinstance(k, str) and k.strip())
    single = cfg.get("gemini_api_key")
    if isinstance(single, str) and single.strip():
        keys.insert(0, single)
    seen, out = set(), []
    for k in keys:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


# Backwards-compatible alias so `api_keys.load_keys()` resolves identically to `get_all_keys()`
load_keys = get_all_keys


def mark_exhausted(key: str) -> None:
    if not key:
        return
    with _lock:
        st = _load_state()
        st[_hash(key)] = {"until": time.time() + RESET_COOLDOWN}
        _save_state()


def next_key() -> str:
    """Return the next available key, preferring ones not in cooldown."""
    global _pos
    with _lock:
        keys = get_all_keys()
        if not keys:
            raise KeyError("gemini_api_key not configured in config/api_keys.json")
        st = _load_state()
        now = time.time()
        n   = len(keys)
        pos = _pos % n
        for i in range(n):
            k = keys[(pos + i) % n]
            entry = st.get(_hash(k))
            if not entry or entry.get("until", 0) <= now:
                _pos = (pos + i + 1) % n
                return k
        # All keys in cooldown — force a retry on the next one (may have recovered).
        k = keys[pos]
        _pos = (pos + 1) % n
        st.pop(_hash(k), None)
        _save_state()
        return k


def _is_quota_error(e) -> bool:
    msg = str(e)
    return ("429" in msg) or ("RESOURCE_EXHAUSTED" in msg)


def _is_invalid_key_error(e) -> bool:
    msg = str(e)
    return (
        ("API_KEY_INVALID" in msg)
        or ("API key not valid" in msg)
        or ("API_KEY_EXPIRED" in msg)
    )


def _is_model_not_found(e) -> bool:
    msg = str(e)
    low = msg.lower()
    return (
        ("404" in msg and ("not_found" in low or "not found" in low or "models/" in low))
        or ("is not found for api version" in low)
        or ("model is not supported" in low)
    )


_RESOLVED_MODELS: dict[str, str] = {}
_MODEL_COOLDOWNS: dict[tuple[str, str], float] = {}


def _is_model_cooling(key: str, model: str) -> bool:
    now_t = time.time()
    until = max(
        _MODEL_COOLDOWNS.get((_hash(key), model), 0.0),
        _MODEL_COOLDOWNS.get(("*", model), 0.0),
    )
    return until > now_t


def _mark_model_cooling(key: str, model: str, seconds: float = 25.0) -> None:
    if key and model:
        _MODEL_COOLDOWNS[(_hash(key), model)] = time.time() + seconds


def _quota_cooldown_seconds(err) -> float:
    """Return long cooldown (3600s) for daily quota caps, short (25s) for RPM bursts."""
    import re as _re
    s = str(err or "")
    low = s.lower().replace(" ", "")
    if "perday" in low or "daily" in low or "generaterequestsperday" in low:
        return 3600.0
    m = _re.search(r"retrydelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s", low)
    if m:
        try:
            delay_s = float(m.group(1))
            if delay_s > 300.0:
                return min(delay_s, 3600.0)
            return max(15.0, min(delay_s, 90.0))
        except Exception:
            pass
    return 25.0


def _expand_model_chain(model: str, fallback_model: str | None = None,
                        allow_gemma: bool = True) -> list[str]:
    """Build an ordered high-quota free-tier fallback chain.

    On Google AI Studio Free Tier (Dec 2026):
      - gemini-3.8-flash / gemini-3.6-flash are current multimodal Flash models
      - gemini-3.5-flash-lite / gemini-3.1-flash-lite are high-quota multimodal fallbacks
      - legacy 2.5 IDs remain for text compatibility; 2.5 Flash is deprecated and
        Flash-Lite access is restricted for new accounts. The vision chain filters both.
      - gemma-4-31b-it: 14,400 RPD (text-only, no native tool declarations)
    Quota is enforced PER MODEL, so falling over across models prevents 429 walls.
    """
    primary = _RESOLVED_MODELS.get(model, model)
    raw = [primary]
    if fallback_model:
        raw.append(_RESOLVED_MODELS.get(fallback_model, fallback_model))
    for alt in (
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ):
        raw.append(alt)
    if allow_gemma:
        raw.append("gemma-3-27b-it")
        raw.append("gemma-4-31b-it")
    out: list[str] = []
    for m in raw:
        if m and m not in out:
            out.append(m)
    return out


def _is_retriable_error(e) -> bool:
    """Transient backend errors worth retrying or failing over (503 high-demand, 5xx, timeouts)."""
    msg = str(e)
    return any(t in msg for t in (
        "503", "UNAVAILABLE", "500", "INTERNAL", "502", "504",
        "DeadlineExceeded", "deadline", "timed out", "timeout",
        "Try again later", "temporary", "overloaded",
    ))


def _config_has_tools(config) -> bool:
    if config is None:
        return False
    if isinstance(config, dict):
        return bool(config.get("tools"))
    return bool(getattr(config, "tools", None))


def _require_cloud_vision_consent() -> None:
    """Raise before any image-bearing request if opt-in is missing or unreadable."""
    try:
        from core.privacy import is_enabled
        if not is_enabled("cloud_vision"):
            raise PermissionError(
                "Cloud vision is disabled in Privacy settings; no image was sent."
            )
    except PermissionError:
        raise
    except Exception as exc:
        raise PermissionError(
            "Cloud vision consent could not be verified; no image was sent."
        ) from exc


def _require_visual_source_consent(
    source: str | None = None,
    *,
    request_driven: bool = False,
) -> None:
    """Recheck cloud consent and, for background work, the source capture opt-in.

    A direct one-shot vision tool call is itself the user's capture request; the
    provider boundary still requires cloud-vision consent and verifies the
    source/device pin, timestamp, freshness, and local image sanitization.
    """
    _require_cloud_vision_consent()
    if source is None or request_driven:
        return
    try:
        from core.privacy import is_frame_source_enabled
        if not is_frame_source_enabled(source):
            raise PermissionError(
                "Source capture consent is disabled or unavailable; no image was sent."
            )
    except PermissionError:
        raise
    except Exception as exc:
        raise PermissionError(
            "Source capture consent could not be verified; no image was sent."
        ) from exc


_UNAVAILABLE_TO_NEW_VISION_ACCOUNTS = frozenset({
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
})
_VISION_PRIMARY_MODEL = "gemini-3.8-flash"
_VISION_FALLBACK_MODELS = ("gemini-3.6-flash",)


def _expand_vision_model_chain(model, fallback_model=None) -> list[str]:
    """Build an image-capable chain that works for new Google AI Studio accounts.

    The supplied Windows logs show 404s for both Gemini 2.5 Flash model IDs:
    2.5 Flash is deprecated, and 2.5 Flash-Lite is restricted for new accounts.
    Prefer current stable multimodal models, then retain any eligible caller
    preference and the supported Lite fallbacks from the shared model chain.
    """
    raw_seq = _expand_model_chain(model, fallback_model, allow_gemma=False)
    seq: list[str] = []
    for cand_m in [_VISION_PRIMARY_MODEL, *_VISION_FALLBACK_MODELS, *raw_seq]:
        if not cand_m:
            continue
        resolved = str(_RESOLVED_MODELS.get(cand_m, cand_m) or "").strip()
        if not resolved:
            continue
        # SDK responses may spell the same model as either `gemini-…` or
        # `models/gemini-…`; normalize only for the availability check.
        model_id = resolved.rsplit("/", 1)[-1]
        if model_id in _UNAVAILABLE_TO_NEW_VISION_ACCOUNTS or resolved in seq:
            continue
        seq.append(resolved)
    return seq


def _inline_image_payload(part):
    """Return inline image bytes and MIME from a Google Part/dict, or None."""
    inline = None
    if isinstance(part, dict):
        inline = part.get("inline_data") or part.get("inlineData")
    else:
        inline = getattr(part, "inline_data", None)
    if inline is None:
        return None
    if isinstance(inline, dict):
        raw = inline.get("data")
        mime = inline.get("mime_type") or inline.get("mimeType") or "image/jpeg"
    else:
        raw = getattr(inline, "data", None)
        mime = getattr(inline, "mime_type", None) or "image/jpeg"
    if not str(mime).lower().startswith("image/"):
        return None
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise PermissionError("Visual upload is not locally decodable; no image was sent.")
    return bytes(raw), str(mime)


def _has_remote_image_payload(part) -> bool:
    if isinstance(part, dict):
        return bool(part.get("file_data") or part.get("fileData"))
    return getattr(part, "file_data", None) is not None


def _require_selected_visual_pin(
    *, source: str,
    pinned_source: str | None,
    device_id: str | None,
    camera_index: int | None,
    request_driven: bool = False,
    enforce_source_pin: bool = False,
) -> None:
    """Verify an ephemeral request source or the persisted background source pin.

    Request-driven mobile captures must still match the authenticated one-to-one
    paired-device lock; automatic/background captures retain the profile pin.
    """
    try:
        from core.privacy import frame_source_control
        control = frame_source_control(source)
        if control not in {"screen", "camera"}:
            raise PermissionError("Visual source is unknown; no image was sent.")
        kind = control
        expected = str(pinned_source or "").strip().lower()
        if not expected:
            raise PermissionError("The captured image has no verified source pin; no image was sent.")
        if request_driven:
            allowed = {
                "screen": {"desktop", "mobile_screen"},
                "camera": {"webcam", "mobile_camera_front", "mobile_camera_back"},
            }
            if expected not in allowed[kind] or expected != str(source or "").strip().lower():
                raise PermissionError("The requested visual source is invalid; no image was sent.")
            if expected.startswith("mobile_"):
                expected_device = str(device_id or "").strip()
                from core.mobile.mobile_bridge import get_mobile_bridge
                bound_device = str(get_mobile_bridge().get_bound_device_id() or "").strip()
                if not expected_device or not bound_device or expected_device != bound_device:
                    raise PermissionError("The requested paired device is not the authenticated bound phone; no image was sent.")
            elif str(device_id or "").strip():
                raise PermissionError("A paired-device ID does not belong to the requested local source; no image was sent.")
            if kind == "camera" and camera_index is not None:
                try:
                    expected_index = int(camera_index)
                    if not 0 <= expected_index <= 16:
                        raise PermissionError("The requested webcam index is invalid; no image was sent.")
                    if expected == "webcam":
                        from core.vision.camera_broker import load_saved_camera_index
                        current_index = load_saved_camera_index()
                        if current_index is not None and int(current_index) != expected_index:
                            raise PermissionError("The requested webcam index changed; no image was sent.")
                except PermissionError:
                    raise
                except (TypeError, ValueError, OverflowError) as exc:
                    raise PermissionError("The requested webcam index is invalid; no image was sent.") from exc
            if enforce_source_pin:
                from core.vision.source_selection import selected_device_id, selected_source
                import user_profile as _up
                profile = _up.get_profile()
                if selected_source(profile, kind) != expected:
                    raise PermissionError("The selected visual source changed; no image was sent.")
                if expected.startswith("mobile_"):
                    pinned_device = selected_device_id(profile, kind)
                    if pinned_device and pinned_device != str(device_id or "").strip():
                        raise PermissionError("The selected paired device changed; no image was sent.")
                if kind == "camera" and expected == "webcam":
                    pinned_index = profile.get("vision_camera_index")
                    if pinned_index not in (None, ""):
                        if camera_index is None or int(pinned_index) != int(camera_index):
                            raise PermissionError("The selected webcam index changed; no image was sent.")
            return

        from core.vision.source_selection import selected_device_id, selected_source
        import user_profile as _up
        profile = _up.get_profile()
        if selected_source(profile, kind) != expected:
            raise PermissionError("The selected visual source changed; no image was sent.")
        if expected.startswith("mobile_"):
            expected_device = str(device_id or "").strip()
            if not expected_device or selected_device_id(profile, kind) != expected_device:
                raise PermissionError("The selected paired device changed or is unpinned; no image was sent.")
        if kind == "camera":
            current_index = profile.get("vision_camera_index")
            if camera_index is not None:
                try:
                    if int(current_index) != int(camera_index):
                        raise PermissionError("The selected webcam index changed; no image was sent.")
                except (TypeError, ValueError, OverflowError):
                    raise PermissionError("The selected webcam index changed; no image was sent.")
            elif current_index not in (None, ""):
                raise PermissionError("The selected webcam index is not pinned to this capture; no image was sent.")
    except PermissionError:
        raise
    except Exception as exc:
        raise PermissionError("The visual source pin could not be verified; no image was sent.") from exc


def _sanitize_visual_contents(
    contents,
    *,
    source: str | None,
    captured_at: float | None,
    pinned_source: str | None,
    device_id: str | None,
    camera_index: int | None,
    request_driven: bool = False,
    enforce_source_pin: bool = False,
):
    """Replace every inline image with a fresh local face-blurred JPEG.

    Sensor images require an explicit capture timestamp and a still-current
    source/device pin. User-provided image parts use the same best-effort local
    face-privacy pass but are not treated as sensor captures.
    """
    sensor_control = None
    if source is not None:
        try:
            from core.privacy import frame_source_control
            sensor_control = frame_source_control(source)
        except Exception:
            sensor_control = None

    image_count = 0
    remote_image = False

    def _count(item):
        nonlocal image_count, remote_image
        if isinstance(item, (list, tuple)):
            for child in item:
                _count(child)
            return
        if _has_remote_image_payload(item):
            remote_image = True
            return
        if _inline_image_payload(item) is not None:
            image_count += 1

    _count(contents)
    if remote_image:
        raise PermissionError("Remote image references cannot be locally privacy-checked; no image was sent.")
    if image_count == 0:
        return contents, False

    if sensor_control:
        if captured_at is None:
            raise PermissionError("Capture time could not be verified; no image was sent.")
        _require_selected_visual_pin(
            source=source or "",
            pinned_source=pinned_source,
            device_id=device_id,
            camera_index=camera_index,
            request_driven=request_driven,
            enforce_source_pin=enforce_source_pin,
        )
        privacy_source = str(source or "")
        timestamp = captured_at
        max_age = 5.0
    else:
        # Cloud consent is checked by vision_generate; this label only signals
        # an explicitly supplied still image to the local sanitizer.
        privacy_source = "user_image"
        timestamp = time.time()
        max_age = 24 * 60 * 60

    try:
        from google.genai import types as gtypes
        from vision.cloud_sanitizer import sanitize_image_for_cloud
    except Exception as exc:
        raise PermissionError("Local visual privacy processing is unavailable; no image was sent.") from exc

    def _replace(item):
        if isinstance(item, (list, tuple)):
            mapped = [_replace(child) for child in item]
            return tuple(mapped) if isinstance(item, tuple) else mapped
        payload = _inline_image_payload(item)
        if payload is None:
            return item
        raw, _mime = payload
        safe, state = sanitize_image_for_cloud(
            raw,
            source=privacy_source,
            timestamp=timestamp,
            max_age_sec=max_age,
            request_driven=request_driven,
        )
        if not safe:
            raise PermissionError(
                f"Local visual privacy processing failed ({state}); no image was sent."
            )
        return gtypes.Part.from_bytes(data=safe, mime_type="image/jpeg")

    sanitized = _replace(contents)
    if sensor_control:
        _require_selected_visual_pin(
            source=source or "",
            pinned_source=pinned_source,
            device_id=device_id,
            camera_index=camera_index,
            request_driven=request_driven,
            enforce_source_pin=enforce_source_pin,
        )
    return sanitized, True


def vision_generate(
    model,
    contents,
    fallback_model=None,
    *,
    source=None,
    captured_at: float | None = None,
    pinned_source: str | None = None,
    device_id: str | None = None,
    camera_index: int | None = None,
    request_driven: bool = False,
    enforce_source_pin: bool = False,
):
    """Send visual content only after consent, pin, freshness, and local privacy checks."""
    _require_visual_source_consent(source, request_driven=request_driven)
    contents, has_inline_images = _sanitize_visual_contents(
        contents,
        source=source,
        captured_at=captured_at,
        pinned_source=pinned_source,
        device_id=device_id,
        camera_index=camera_index,
        request_driven=request_driven,
        enforce_source_pin=enforce_source_pin,
    )

    def _check_egress_policy():
        _require_visual_source_consent(source, request_driven=request_driven)
        if has_inline_images and source is not None:
            try:
                age = time.time() - float(captured_at)
            except (TypeError, ValueError, OverflowError) as exc:
                raise PermissionError("Capture time could not be verified; no image was sent.") from exc
            # Mobile frames carry the PHONE's clock, which can skew minutes
            # from the PC clock; the frame was still requested-and-received
            # just now, so allow a wider window for phone sources.
            _is_mobile_src = str(source or "").startswith("mobile_")
            _max_age = 120.0 if _is_mobile_src else 5.0
            _min_age = -300.0 if _is_mobile_src else -60.0
            if age < _min_age or age > _max_age:
                raise PermissionError("The captured image is stale; no image was sent.")
            _require_selected_visual_pin(
                source=source,
                pinned_source=pinned_source,
                device_id=device_id,
                camera_index=camera_index,
                request_driven=request_driven,
                enforce_source_pin=enforce_source_pin,
            )

    # 20s per attempt + key rotation + automatic 404/429/503/timeout model
    # fallback + Groq Vision failover. Import remains lazy for test/CLI startup.
    # (The old 7.5s attempt timeout killed every vision call on slower
    # networks/connections — user-initiated one-shots may take longer.)
    from google import genai          # ← kept inside vision_generate (test pin)
    import time
    seq = _expand_vision_model_chain(model, fallback_model)
    last_err = None
    keys = get_all_keys()
    if not keys:
        raise KeyError(
            "No Gemini API keys configured — add one in config/api_keys.json")
    t_start = time.monotonic()
    for m in seq:
        if (time.monotonic() - t_start) > 45.0:
            break
        _check_egress_policy()
        for idx, k in enumerate(keys):
            if _is_model_cooling(k, m):
                continue
            _check_egress_policy()
            try:
                client = genai.Client(
                    api_key=k,
                    http_options={"api_version": "v1beta", "timeout": 20000},
                )
                _check_egress_policy()
                resp = client.models.generate_content(
                    model=m, contents=contents)
                _record_provider_usage(resp, provider="google", kind="vision", model=m)
                return resp
            except Exception as e:
                last_err = e
                if _is_model_not_found(e):
                    _mark_model_cooling(k, m, 3600.0)
                    _MODEL_COOLDOWNS[("*", m)] = time.time() + 3600.0
                    break
                if _is_invalid_key_error(e):
                    mark_exhausted(k)
                    continue
                if _is_quota_error(e):
                    _cool_s = _quota_cooldown_seconds(e)
                    _mark_model_cooling(k, m, _cool_s)
                    continue
                if _is_retriable_error(e):
                    _mark_model_cooling(k, m, 25.0)
                    # On read timeout, switch immediately to next model / Groq instead of stalling Live WS
                    break
                raise
    if last_err is None:
        # Second pass ignoring transient cooldowns (fixes "vision_generate: no response"!)
        for m in seq[:2]:
            _check_egress_policy()
            for k in keys[:2]:
                _check_egress_policy()
                try:
                    client = genai.Client(
                        api_key=k,
                        http_options={"api_version": "v1beta", "timeout": 7500},
                    )
                    _check_egress_policy()
                    resp = client.models.generate_content(
                        model=m, contents=contents)
                    _record_provider_usage(resp, provider="google", kind="vision", model=m)
                    return resp
                except Exception as e:
                    last_err = e
                    if _is_invalid_key_error(e):
                        mark_exhausted(k)
    # Cloud fallback to Groq Llama-4 Vision when Gemini daily free-tier quota is exhausted
    _check_egress_policy()
    try:
        import base64
        import urllib.request
        import providers as _prov
        pcfg = _prov.load_config()
        gkey = (pcfg.get("groq_api_key") or pcfg.get("grok_api_key") or "").strip()
        if gkey.startswith("gsk_") and isinstance(contents, (list, tuple)):
            img_b64, mime_t, q_txt = "", "image/jpeg", ""
            for item in contents:
                if isinstance(item, str):
                    q_txt = item
                elif getattr(item, "inline_data", None) is not None:
                    raw_d = getattr(item.inline_data, "data", b"")
                    mime_t = getattr(item.inline_data, "mime_type", "image/jpeg") or "image/jpeg"
                    if isinstance(raw_d, (bytes, bytearray)):
                        img_b64 = base64.b64encode(raw_d).decode("ascii")
            if img_b64 and q_txt:
                for g_vis_model in ("meta-llama/llama-4-scout-17b-16e-instruct", "llama-3.2-90b-vision-preview"):
                    _check_egress_policy()
                    try:
                        body = json.dumps({
                            "model": g_vis_model,
                            "messages": [{
                                "role": "user",
                                "content": [
                                    {"type": "text", "text": q_txt},
                                    {"type": "image_url", "image_url": {"url": f"data:{mime_t};base64,{img_b64}"}},
                                ],
                            }],
                            "max_tokens": 550,
                        }).encode("utf-8")
                        req = urllib.request.Request(
                            "https://api.groq.com/openai/v1/chat/completions",
                            data=body,
                            headers={
                                "Authorization": f"Bearer {gkey}",
                                "Content-Type": "application/json",
                                "User-Agent": f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) SonuAI/{APP_VERSION}",
                            },
                            method="POST",
                        )
                        _check_egress_policy()
                        with urllib.request.urlopen(req, timeout=25) as r:
                            j = json.loads(r.read().decode("utf-8", errors="replace"))
                        ans = (((j.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
                        if ans:
                            _record_provider_usage(
                                j, provider="groq", kind="vision",
                                model=g_vis_model, chars=len(ans),
                            )
                            class _GroqVisionResp:
                                def __init__(self, t: str):
                                    self.text = t
                            return _GroqVisionResp(ans)
                    except Exception:
                        continue
    except Exception:
        pass
    _check_egress_policy()
    if last_err is not None:
        raise last_err
    raise RuntimeError("Vision models are temporarily cooling down; please retry in a few seconds.")


def add_key(key: str) -> int:
    key = (key or "").strip()
    if not key:
        raise ValueError("Empty API key.")
    if not key.startswith("AIza"):
        raise ValueError("That doesn't look like a Gemini API key (should start with 'AIza').")
    with _lock:
        from core.security import keyring as _kr
        cfg = _kr.load_json(CONFIG_PATH)
        keys = cfg.get("gemini_api_keys")
        if not isinstance(keys, list):
            keys = []
        if key not in keys:
            keys.append(key)
        cfg["gemini_api_keys"] = keys
        if not cfg.get("gemini_api_key"):
            cfg["gemini_api_key"] = key
        _kr.save_json(CONFIG_PATH, cfg)
    return len(keys)


async def aio_generate(model, contents, config=None, api_version=None):
    """Generate content, automatically rotating keys AND failing over across
    high-quota free models on 429 (per-model quota), 503 (high demand), or 404."""
    from google import genai

    keys = get_all_keys()
    if not keys:
        raise KeyError("No Gemini API keys configured — add one in config/api_keys.json")
    has_tools = _config_has_tools(config)
    chain = _expand_model_chain(model, allow_gemma=(not has_tools))
    last_err = None
    for m in chain:
        for k in keys:
            if _is_model_cooling(k, m):
                continue
            try:
                kwargs = {}
                if api_version:
                    kwargs["http_options"] = {"api_version": api_version}
                client = genai.Client(api_key=k, **kwargs)
                use_cfg = config
                use_contents = contents
                # Gemma models do not accept system_instruction in GenerateContentConfig
                if m.startswith("gemma-") and config is not None:
                    sys_inst = getattr(config, "system_instruction", None)
                    if sys_inst and isinstance(contents, str):
                        use_contents = f"{sys_inst}\n\n{contents}"
                        use_cfg = None
                resp = await client.aio.models.generate_content(
                    model=m, contents=use_contents, config=use_cfg)
                _record_provider_usage(resp, provider="google", kind=None, model=m)
                return resp
            except Exception as e:
                last_err = e
                if _is_model_not_found(e):
                    _mark_model_cooling(k, m, 3600.0)
                    break
                if _is_invalid_key_error(e):
                    mark_exhausted(k)
                    continue
                if _is_quota_error(e):
                    _cool_s = _quota_cooldown_seconds(e)
                    _mark_model_cooling(k, m, _cool_s)
                    continue
                if _is_retriable_error(e):
                    _mark_model_cooling(k, m, 18.0)
                    break
                if m.startswith("gemma-") and "400" in str(e):
                    break
                raise
    # Second pass ignoring soft cooldowns in case quota just reset
    if last_err is None:
        for m in chain[:3]:
            for k in keys:
                try:
                    kwargs = {"http_options": {"api_version": api_version}} if api_version else {}
                    client = genai.Client(api_key=k, **kwargs)
                    resp = await client.aio.models.generate_content(
                        model=m, contents=contents, config=config)
                    _record_provider_usage(resp, provider="google", kind=None, model=m)
                    return resp
                except Exception as e:
                    last_err = e
    raise last_err


def generate_text(model, contents, system_instruction=None):
    """Sync text generation with multi-key rotation and multi-model failover."""
    config = None
    if system_instruction:
        from google.genai import types as gtypes
        config = gtypes.GenerateContentConfig(system_instruction=system_instruction)
    return generate_with_retry(model, contents, config=config)


def _record_provider_usage(response, *, provider: str, kind: str | None,
                           model: str, chars: int | None = None) -> None:
    """Best-effort, content-free usage accounting shared with the provider router."""
    try:
        import providers as _providers

        if chars is None:
            text = getattr(response, "text", "") or ""
            chars = len(text)
        _providers._record_stats(
            response,
            chars=chars,
            provider=provider,
            kind=kind or _providers.current_usage_kind(),
            model=model,
        )
    except Exception:
        # Telemetry must never turn a successful provider response into a failure.
        pass


def generate_with_retry(model, contents, config=None, api_version=None):
    """Sync version of aio_generate with 429/503/404 multi-model failover."""
    from google import genai

    keys = get_all_keys()
    if not keys:
        raise KeyError("No Gemini API keys configured — add one in config/api_keys.json")
    has_tools = _config_has_tools(config)
    chain = _expand_model_chain(model, allow_gemma=(not has_tools))
    last_err = None
    for m in chain:
        for k in keys:
            if _is_model_cooling(k, m):
                continue
            try:
                kwargs = {}
                if api_version:
                    kwargs["http_options"] = {"api_version": api_version}
                client = genai.Client(api_key=k, **kwargs)
                use_cfg = config
                use_contents = contents
                if m.startswith("gemma-") and config is not None:
                    sys_inst = getattr(config, "system_instruction", None)
                    if sys_inst and isinstance(contents, str):
                        use_contents = f"{sys_inst}\n\n{contents}"
                        use_cfg = None
                resp = client.models.generate_content(
                    model=m, contents=use_contents, config=use_cfg)
                _record_provider_usage(resp, provider="google", kind=None, model=m)
                return resp
            except Exception as e:
                last_err = e
                if _is_model_not_found(e):
                    _mark_model_cooling(k, m, 3600.0)
                    break
                if _is_invalid_key_error(e):
                    mark_exhausted(k)
                    continue
                if _is_quota_error(e):
                    # Per-minute RPM bursts reset within ~25-60s; keep daily exhaustion shorter so next model takes over cleanly
                    _cool_s = _quota_cooldown_seconds(e)
                    _mark_model_cooling(k, m, _cool_s)
                    continue
                if _is_retriable_error(e):
                    _mark_model_cooling(k, m, 18.0)
                    break
                if m.startswith("gemma-") and "400" in str(e):
                    break
                raise
    # Second pass if every model was in a short RPM cooldown window
    if last_err is None:
        time.sleep(1.5)
        for m in [x for x in chain if not x.startswith(("gemini-3.", "gemma-4"))][:4]:
            for k in keys:
                try:
                    kwargs = {"http_options": {"api_version": api_version}} if api_version else {}
                    client = genai.Client(api_key=k, **kwargs)
                    use_cfg = config
                    use_contents = contents
                    if m.startswith("gemma-") and config is not None:
                        sys_inst = getattr(config, "system_instruction", None)
                        if sys_inst and isinstance(contents, str):
                            use_contents = f"{sys_inst}\n\n{contents}"
                            use_cfg = None
                    resp = client.models.generate_content(
                        model=m, contents=use_contents, config=use_cfg)
                    _record_provider_usage(resp, provider="google", kind=None, model=m)
                    return resp
                except Exception as e:
                    last_err = e
    raise last_err
