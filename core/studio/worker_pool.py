"""core/studio/worker_pool.py — Process-Isolated Studio Worker Guardian + Safe-Mode Recovery Engine (v1.9.4).

Runs heavy Specialist Studio tasks (`image`, `video`, `office`, `social_draft`) in a
dedicated child OS process with:
  - 7-bit ASCII-escaped JSON IPC (`ensure_ascii=True`) + immediate UTF-8 stdio
    reconfiguration + atomic `job_result.json` file channel so Windows frozen
    `SonuAI.exe` (`CONSOLE=False`, `cp1252` pipe) NEVER crashes on emojis (`🎨`, `✅`)
    or loses results! (Fixes `20-15-09.log` BUG-01 `0 pure deliverable(s)`).
  - Win32 `CREATE_NO_WINDOW` + `BELOW_NORMAL_PRIORITY_CLASS` so Chief Sonu's live
    Voice WebSocket & 60fps Rose UI NEVER suffer GIL stalls or crash contagion.
  - SMART-01 Safe-Mode Auto-Retry Recovery Engine + SMART-02 Real Output Validator:
    if an isolated worker crashes, times out, or produces 0 verified non-empty files,
    automatically retries ONCE in Safe-Mode before reporting failure!
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from core.studio.agent_protocol import make_agent_result, validate_deliverables

_LOG_PREFIX = "__SONU_WORKER_EVENT__:"


def _contract_fields(project: dict[str, Any], domain: str) -> tuple[str, tuple[str, ...]]:
    contract = project.get("_task_contract")
    if not isinstance(contract, dict):
        return "", ()
    contract_id = str(contract.get("contract_id") or "")
    raw_extensions = contract.get("allowed_extensions") or ()
    extensions = tuple(
        str(ext).strip().lower() if str(ext).strip().startswith(".") else "." + str(ext).strip().lower()
        for ext in raw_extensions if str(ext or "").strip()
    )
    # Keep child validation pinned to the worker's single domain. The contract
    # may permit other explicit handoffs, but this child cannot create them.
    return contract_id, extensions


def _canonical_domain(domain: Any) -> str:
    label = str(domain or "").strip().lower().replace("-", "_")
    return {
        "image_studio": "image",
        "video_studio": "video",
        "office_specialist": "office",
        "social": "social_draft",
    }.get(label, label)


def _ensure_utf8_stdio() -> None:
    """Guarantee UTF-8 stdio even when `--studio-worker-json` exits early in frozen `SonuAI.exe`."""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def should_use_subprocess(prefer_subprocess: bool | None = None) -> bool:
    """Decide whether to isolate a Studio task in a child OS process."""
    if prefer_subprocess is not None:
        return bool(prefer_subprocess)
    env_flag = os.environ.get("SONU_STUDIO_SUBPROCESS", "").strip().lower()
    if env_flag in ("0", "false", "no", "off"):
        return False
    if env_flag in ("1", "true", "yes", "on"):
        return True
    if "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules:
        return False
    return True


def _execute_domain_payload(
    payload: dict[str, Any],
    emit_log: Callable[[str], None],
    *,
    safe_mode: bool = False,
) -> dict[str, Any]:
    """Execute a single pure domain task and validate real non-empty deliverables."""
    domain = str(payload.get("domain") or "").strip().lower()
    project = dict(payload.get("project") or {})
    if safe_mode:
        project["_safe_mode"] = True
    ws = Path(str(payload.get("workspace") or ".")).resolve()
    ws.mkdir(parents=True, exist_ok=True)

    if domain == "_simulate_crash":
        emit_log("Simulating isolated worker crash test…")
        os._exit(17)

    from core.studio.media_apk_engine import (
        run_image_studio_agent,
        run_office_and_draft_bundler,
        run_video_studio_agent,
    )

    contract_id, allowed_extensions = _contract_fields(project, domain)
    validation_kwargs = {
        "expected_domain": domain,
        "allowed_extensions": allowed_extensions or None,
        "task_contract_id": contract_id,
    }

    if domain == "image":
        created = run_image_studio_agent(project, ws, log=emit_log)
        return make_agent_result(
            "image",
            ws,
            created,
            engine_used="openrouter+freellmapi+gpu_image",
            safe_mode_used=safe_mode,
            **validation_kwargs,
        )

    if domain == "video":
        created = run_video_studio_agent(project, ws, log=emit_log)
        return make_agent_result(
            "video",
            ws,
            created,
            engine_used="openrouter+freellmapi+gpu_video",
            safe_mode_used=safe_mode,
            **validation_kwargs,
        )

    if domain in ("office", "social_draft"):
        mods = {domain}
        created = run_office_and_draft_bundler(
            project,
            ws,
            plan_text="",
            summary_text=str(project.get("intro") or ""),
            modalities=mods,
            log=emit_log,
        )
        eng = "google+groq_social" if domain == "social_draft" else "openrouter+freellmapi_office"
        return make_agent_result(
            domain,
            ws,
            created,
            engine_used=eng,
            safe_mode_used=safe_mode,
            **validation_kwargs,
        )

    raise ValueError(f"Unsupported isolated studio domain: {domain}")


def run_worker_cli_from_file(payload_path: str) -> int:
    """Entrypoint executed inside the isolated child process."""
    _ensure_utf8_stdio()
    p_file = Path(payload_path)
    result_file = p_file.parent / "job_result.json"

    def _emit(event: dict[str, Any]) -> None:
        # Always use `ensure_ascii=True` on IPC pipes so cp1252/charmap on Windows
        # can NEVER raise UnicodeEncodeError on emojis or Bangla/Hindi script!
        line = _LOG_PREFIX + json.dumps(event, ensure_ascii=True) + "\n"
        try:
            if sys.stdout is not None:
                sys.stdout.write(line)
                sys.stdout.flush()
        except Exception:
            pass

    def _save_result_file(data: dict[str, Any]) -> None:
        try:
            result_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    payload: dict[str, Any] = {}
    try:
        raw = p_file.read_text(encoding="utf-8")
        parsed_payload = json.loads(raw)
        payload = parsed_payload if isinstance(parsed_payload, dict) else {}
        res = _execute_domain_payload(
            payload,
            emit_log=lambda m: _emit({"type": "log", "msg": str(m)}),
            safe_mode=bool(payload.get("safe_mode", False)),
        )
        res["worker_pid"] = os.getpid()
        res["isolated_process"] = True
        _save_result_file(res)
        _emit({"type": "result", "data": res})
        return 0 if res.get("ok") else 1
    except Exception as exc:
        payload_project = payload.get("project") if isinstance(payload.get("project"), dict) else {}
        payload_domain = str(payload.get("domain") or "")
        contract_id, _ = _contract_fields(dict(payload_project), payload_domain)
        err_res = {
            "ok": False,
            "domain": payload_domain,
            "artifacts": [],
            "verified_files": [],
            "engine_used": "",
            "error_reason": str(exc),
            "error": str(exc),
            "retryable": True,
            "safe_mode_used": False,
            "worker_pid": os.getpid(),
            "isolated_process": True,
            "task_contract_id": contract_id,
        }
        _save_result_file(err_res)
        _emit({"type": "result", "data": err_res})
        return 1


def run_isolated_studio_task(
    domain: str,
    project: dict[str, Any],
    workspace: Path,
    log: Callable[[str], None] = lambda _m: None,
    prefer_subprocess: bool | None = None,
    timeout_sec: float = 420.0,
    auto_retry_safe_mode: bool = True,
) -> dict[str, Any]:
    """Run `domain` (`'image'` | `'video'` | `'office'` | `'social_draft'`) inside an
    isolated worker process when enabled, with automatic Safe-Mode Recovery if a
    subprocess worker fails or yields 0 verified files."""
    ws = Path(workspace).resolve()
    payload = {
        "domain": domain,
        "project": dict(project or {}),
        "workspace": str(ws),
    }

    if not should_use_subprocess(prefer_subprocess):
        res = _execute_domain_payload(payload, emit_log=log)
        res["worker_pid"] = os.getpid()
        res["isolated_process"] = False
        return res

    priv_tmp_dir = Path(tempfile.mkdtemp(prefix="sonu_worker_ipc_"))
    try:
        os.chmod(priv_tmp_dir, 0o700)
    except Exception:
        pass
    tmp_path = str(priv_tmp_dir / "job_payload.json")
    result_file = priv_tmp_dir / "job_result.json"

    subproc_res: dict[str, Any] | None = None
    try:
        Path(tmp_path).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o600)
        except Exception:
            pass

        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--studio-worker-json", tmp_path]
            cwd = str(Path(sys.executable).resolve().parent)
        else:
            root_dir = str(Path(__file__).resolve().parent.parent.parent)
            cmd = [sys.executable, "-m", "core.studio.worker_pool", tmp_path]
            cwd = root_dir

        creationflags = 0
        if os.name == "nt":
            CREATE_NO_WINDOW = 0x08000000
            BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
            creationflags = CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS

        try:
            from core.security.sandbox import build_sanitized_env
            env = build_sanitized_env(ws)
        except Exception:
            env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"

        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )

        deadline = time.monotonic() + max(5.0, float(timeout_sec))
        timed_out = False

        if proc.stdout is not None:
            while True:
                if time.monotonic() > deadline:
                    proc.kill()
                    timed_out = True
                    log(f"⚠️ [Worker Pool] Isolated `{domain}` worker exceeded {timeout_sec:.0f}s timeout — terminated safely.")
                    subproc_res = {
                        "ok": False,
                        "domain": domain,
                        "artifacts": [],
                        "verified_files": [],
                        "error_reason": f"worker_timeout_{int(timeout_sec)}s",
                        "error": f"worker_timeout_{int(timeout_sec)}s",
                        "retryable": True,
                        "worker_pid": proc.pid,
                        "isolated_process": True,
                    }
                    break
                line = proc.stdout.readline()
                if not line:
                    if proc.poll() is not None:
                        break
                    time.sleep(0.02)
                    continue
                s = line.strip()
                if s.startswith(_LOG_PREFIX):
                    try:
                        ev = json.loads(s[len(_LOG_PREFIX):])
                        if ev.get("type") == "log":
                            log(str(ev.get("msg") or ""))
                        elif ev.get("type") == "result" and isinstance(ev.get("data"), dict):
                            subproc_res = ev["data"]
                    except Exception:
                        pass

        if not timed_out:
            try:
                rc = proc.wait(timeout=5.0)
            except Exception:
                rc = -1
            if subproc_res is None and result_file.exists():
                try:
                    subproc_res = json.loads(result_file.read_text(encoding="utf-8"))
                except Exception:
                    subproc_res = None
            if subproc_res is None:
                log(f"⚠️ [Worker Pool] Isolated `{domain}` worker exited unexpectedly (code={rc}) — parent SonuAI unaffected.")
                subproc_res = {
                    "ok": False,
                    "domain": domain,
                    "artifacts": [],
                    "verified_files": [],
                    "error_reason": f"worker_crashed_exit_{rc}",
                    "error": f"worker_crashed_exit_{rc}",
                    "retryable": True,
                    "worker_pid": proc.pid,
                    "isolated_process": True,
                }
    finally:
        try:
            Path(tmp_path).unlink(missing_ok=True)
            result_file.unlink(missing_ok=True)
            priv_tmp_dir.rmdir()
        except Exception:
            pass

    # Verify real deliverables on disk (SMART-02), preserving the worker domain
    # and the exact task contract identity across the IPC boundary.
    contract_id, allowed_extensions = _contract_fields(dict(project or {}), domain)
    returned_contract_id = str((subproc_res or {}).get("task_contract_id") or "")
    contract_matches = not contract_id or returned_contract_id == contract_id
    returned_domain = _canonical_domain((subproc_res or {}).get("domain"))
    expected_domain = _canonical_domain(domain)
    domain_matches = not expected_domain or returned_domain == expected_domain
    # Contract identity and worker domain are acceptance conditions for
    # successful results. Preserve the original diagnostic for a crashed or
    # failed worker; absence of a result ID is not itself the failure reason.
    if subproc_res is not None and bool(subproc_res.get("ok")):
        if not contract_matches:
            subproc_res["ok"] = False
            subproc_res["error_reason"] = "task_contract_id_mismatch"
            subproc_res["error"] = "task_contract_id_mismatch"
        elif not domain_matches:
            subproc_res["ok"] = False
            subproc_res["error_reason"] = "worker_domain_mismatch"
            subproc_res["error"] = "worker_domain_mismatch"
    verified = validate_deliverables(
        ws,
        subproc_res.get("artifacts") if subproc_res else None,
        expected_domain=domain,
        allowed_extensions=allowed_extensions or None,
    )
    if subproc_res and subproc_res.get("ok") and verified and contract_matches and domain_matches:
        subproc_res["verified_files"] = verified
        subproc_res["task_contract_id"] = contract_id or returned_contract_id
        return subproc_res

    # SMART-01 Recovery Engine: Safe-Mode In-Process Auto-Retry (skipped only for deliberate `_simulate_crash` test)
    if auto_retry_safe_mode and domain in ("image", "video", "office", "social_draft"):
        reason = str((subproc_res or {}).get("error_reason") or (subproc_res or {}).get("error") or "zero_deliverables")
        log(f"🔄 [Recovery Engine] `{domain}` worker reported `{reason}` — auto-retrying once in Safe-Mode…")
        try:
            safe_res = _execute_domain_payload(payload, emit_log=log, safe_mode=True)
            safe_res["worker_pid"] = os.getpid()
            safe_res["isolated_process"] = False
            safe_res["recovered_from"] = reason
            safe_contract_id = str(safe_res.get("task_contract_id") or "")
            safe_domain = _canonical_domain(safe_res.get("domain"))
            if contract_id and safe_contract_id != contract_id:
                safe_res["ok"] = False
                safe_res["error_reason"] = "task_contract_id_mismatch"
                safe_res["error"] = "task_contract_id_mismatch"
            elif safe_res.get("ok") and safe_domain != expected_domain:
                safe_res["ok"] = False
                safe_res["error_reason"] = "worker_domain_mismatch"
                safe_res["error"] = "worker_domain_mismatch"
            if safe_res.get("ok"):
                log(f"✅ [Recovery Engine] Safe-Mode retry succeeded ({len(safe_res.get('verified_files', []))} verified deliverable(s))!")
                return safe_res
        except Exception as rec_exc:
            log(f"⚠️ [Recovery Engine] Safe-Mode retry also failed: {rec_exc}")

    return subproc_res or {
        "ok": False,
        "domain": domain,
        "artifacts": [],
        "verified_files": [],
        "error_reason": "worker_unknown_failure",
        "error": "worker_unknown_failure",
        "isolated_process": True,
    }


if __name__ == "__main__":
    if len(sys.argv) >= 2:
        raise SystemExit(run_worker_cli_from_file(sys.argv[1]))
    raise SystemExit(2)
