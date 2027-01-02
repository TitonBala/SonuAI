"""On-device self-check (v3.2.4, master-plan P1 helper).

One spoken command — "সব চেক করো" / "test everything" — runs the
`self_check` tool, which probes every sense of the agent on the real
device: ears (bn/hi/en offline hearing models), mouth (offline
voices per language), the ONE core memory (save probe in the same
store online + offline share), screen capture (a real frame only in
deep mode), wake word, and the Live connection.

Each probe is independently guarded: a missing DLL, an OFF consent
switch or a missing voice asset becomes a ⚠️ line, never an
exception. The module does no network I/O of its own (the Live probe
is reported by the caller, who owns the session) and its only write
is a throwaway probe fact forgotten again in a finally block.
"""

from __future__ import annotations


def _check(name: str, ok: bool, detail: str = "") -> dict:
    return {"name": name, "ok": bool(ok), "detail": str(detail or "")}


def run_self_check(*, live_up=None, probe_screen: bool = False) -> dict:
    """Probe ears/mouth/memory/screen/wake/connection. Never raises.

    Returns {"ok": bool, "checks": [...], "summary": str, "report": str}
    where `summary` is the one-line spoken version and `report` is the
    full per-check listing for the tool result.
    """
    checks: list[dict] = []

    # ── version ────────────────────────────────────────────────────────
    version = ""
    try:
        from core.version import __version__ as _v

        version = str(_v or "")
        checks.append(_check("version", bool(version), f"SonuAI v{version}"))
    except Exception as e:  # pragma: no cover - defensive
        checks.append(_check("version", False, str(e)[:80]))

    # ── ears: offline hearing models bn/hi/en ──────────────────────────
    try:
        from core.voice import tinyasr_bridge as _bridge

        _ears = []
        for _lang in ("bn", "hi", "en"):
            try:
                _ears.append(f"{_lang} {'OK' if _bridge.available(_lang) else 'missing'}")
            except Exception:
                _ears.append(f"{_lang} ?")
        checks.append(_check(
            "ears (offline hearing bn/hi/en)",
            all(x.endswith("OK") for x in _ears),
            ", ".join(_ears),
        ))
    except Exception as e:
        checks.append(_check("ears (offline hearing bn/hi/en)", False, str(e)[:80]))

    # ── mouth: offline voices per language ─────────────────────────────
    try:
        from core.voice.voice_manager import get_offline_voice_manager

        _mouth = (get_offline_voice_manager().status() or {}).get("mouth") or {}
        _parts = [f"{k} {'OK' if v else 'missing'}" for k, v in sorted(_mouth.items())]
        checks.append(_check(
            "mouth (offline voices)",
            bool(_mouth) and all(bool(v) for v in _mouth.values()),
            ", ".join(_parts) or "no engine reported",
        ))
    except Exception as e:
        checks.append(_check("mouth (offline voices)", False, str(e)[:80]))

    # ── core memory: ONE store, save probe round-trip ──────────────────
    try:
        import memory.memory_manager as _mm

        _mem_on = True
        try:
            from core.privacy import is_enabled as _pe

            _mem_on = bool(_pe("memory"))
        except Exception:
            pass
        if not _mem_on:
            checks.append(_check(
                "core memory (ONE store, online+offline)", False,
                "memory consent is OFF in Privacy settings"))
        else:
            _mem = _mm.load_memory() or {}
            _n = sum(len(v) for v in _mem.values() if isinstance(v, dict))
            _probe_ok = False
            _probe_detail = "save probe skipped"
            try:
                _r = _mm.remember("__self_check_probe__", "probe", category="notes")
                _probe_ok = str(_r or "").startswith("Remembered")
                _probe_detail = ("save probe OK" if _probe_ok
                                 else f"save probe: {_r}"[:100])
            except Exception as e:
                _probe_detail = f"save probe failed: {e}"[:100]
            finally:
                try:
                    _mm.forget("__self_check_probe__", category="notes")
                except Exception:
                    pass
            # v3.2.5: verify the throwaway probe really is gone — a
            # failed cleanup would otherwise leave a junk note in the
            # user's ONE core memory forever, unreported.
            try:
                _after = _mm.load_memory() or {}
                _notes = _after.get("notes") if isinstance(_after, dict) else None
                if isinstance(_notes, dict) and "__self_check_probe__" in _notes:
                    _probe_ok = False
                    _probe_detail += "; probe cleanup incomplete (leftover probe fact)"
            except Exception:
                pass
            checks.append(_check(
                "core memory (ONE store, online+offline)", _probe_ok,
                f"{_n} saved facts; {_probe_detail}"))
    except Exception as e:
        checks.append(_check(
            "core memory (ONE store, online+offline)", False, str(e)[:80]))

    # ── screen capture (real frame only in deep mode) ──────────────────
    try:
        import importlib

        _sp = importlib.import_module("actions.screen_processor")

        if probe_screen:
            _cname = "screen capture (deep probe)"
            try:
                _frame = _sp._capture_screenshot()
                _sz = len(_frame) if _frame else 0
                checks.append(_check(_cname, _sz > 0, f"captured {_sz} bytes"))
            except PermissionError as e:
                checks.append(_check(
                    _cname, False,
                    f"screen consent OFF or blocked: {str(e)[:90]}"))
            except Exception as e:
                checks.append(_check(_cname, False, str(e)[:100]))
        else:
            # v3.2.9: hasattr() alone is the same false-✅ class as
            # the pre-v3.2.7 wake-word line — with screen consent OFF
            # every capture is refused, so "ready" would be a lie.
            _scr_on = True
            try:
                from core.privacy import is_enabled as _pe_scr

                _scr_on = bool(_pe_scr("screen"))
            except Exception:
                pass
            if _scr_on:
                checks.append(_check(
                    "screen capture",
                    hasattr(_sp, "_capture_screenshot"),
                    "capture ready (ask for a deep check to grab a real frame)"))
            else:
                checks.append(_check(
                    "screen capture", False,
                    "screen consent OFF in Privacy settings — capture would be refused"))
    except Exception as e:
        checks.append(_check("screen capture", False, str(e)[:80]))

    # ── wake word ──────────────────────────────────────────────────────
    try:
        from actions.wake_word import DETECT_THRESHOLD as _wt
        from actions.wake_word import WakeWordService as _WWS

        # v3.2.7: the detector CODE shipping is not enough — the wake
        # word only fires with the trained hey_sonuai model present.
        # Reporting ✅ from the threshold import alone sent owners
        # hunting for a mic fault that was really a missing model.
        _wst = _WWS().status()
        _model_present = "model=present" in _wst
        _runtime_ok = "runtime=available" in _wst
        if _model_present and _runtime_ok:
            _wdetail = (f"trained model ready, threshold {_wt} "
                        "(device tuning lives in actions/wake_word.py)")
        elif not _model_present:
            _wdetail = ("detector present but trained wake-word model "
                        "missing — say 'wake word record', then "
                        "'train wake word' once")
        else:
            _wdetail = f"wake-word runtime unavailable; threshold {_wt}"
        checks.append(_check(
            "wake word", _model_present and _runtime_ok, _wdetail))
    except Exception as e:
        checks.append(_check("wake word", False, str(e)[:80]))

    # ── Live connection (reported by the caller, who owns the session) ─
    if live_up is None:
        checks.append(_check("Live connection", False, "not queried (standalone check)"))
    elif live_up:
        checks.append(_check("Live connection", True, "Live session is up"))
    else:
        checks.append(_check(
            "Live connection", False,
            "Live down — offline ears/mouth/memory still work"))

    # ── default language ───────────────────────────────────────────────
    try:
        import user_profile as _up

        _lang = "hi"
        try:
            _lang = str((_up.load_profile() or {}).get("language")
                        or getattr(_up, "DEFAULT_LANG", "") or "hi")
        except Exception:
            pass
        _lang_base = str(_lang).lower().replace("_", "-").split("-")[0]
        if _lang_base in ("bn", "hi", "en"):
            checks.append(_check(
                "default language", True,
                f"{_lang} (agent default is hi; an explicit choice is respected)"))
        else:
            # v3.2.9: an unsupported profile language silently breaks
            # ears/mouth selection — say so instead of ✅.
            checks.append(_check(
                "default language", False,
                f"unsupported language '{_lang}' — set bn/hi/en in Settings (agent default is hi)"))
    except Exception:
        pass  # non-critical line; absence is not a failure

    fails = [c for c in checks if not c["ok"]]
    lines = [f"{c['name']}: {'✅' if c['ok'] else '⚠️'} {c['detail']}".rstrip()
             for c in checks]
    summary = f"SonuAI self-check (v{version}): " + "; ".join(lines)
    if len(summary) > 900:
        summary = summary[:897] + "…"
    if fails:
        summary += (f" — {len(fails)} item(s) need attention: "
                    + ", ".join(c["name"] for c in fails))
    report = (f"SonuAI self-check (v{version}) — "
              f"{len(checks) - len(fails)}/{len(checks)} OK:\n"
              + "\n".join("- " + line for line in lines))
    return {"ok": not fails, "checks": checks, "summary": summary, "report": report}
