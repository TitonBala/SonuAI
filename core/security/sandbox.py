"""core/security/sandbox.py — OS-Level Process & Hardware Sandbox Isolation (v1.7.0).

Provides defense-in-depth process containment whenever Builder (Agent 3) or
automated verification executes local toolchain commands — EVEN AFTER the user
grants permission at the Chief Agent Sonu Security Gate:

1. Windows Kernel Job Object (`CreateJobObjectW` + `SetInformationJobObject`):
   - `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`: kills the entire process tree on exit/timeout.
   - `JOB_OBJECT_LIMIT_PROCESS_MEMORY` (512 MB) & `JOB_OBJECT_LIMIT_JOB_MEMORY` (1 GB):
     prevents runaway scripts from freezing the laptop.
   - `JOB_OBJECT_LIMIT_ACTIVE_PROCESS` (24): blocks fork-bombs.
   - `JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION`: suppresses Windows WER crash popups.
   - `JobObjectBasicUIRestrictions`: blocks child processes from reading/writing the
     system Clipboard, changing display settings, or calling `ExitWindows`.
2. POSIX / Linux Fallback:
   - `start_new_session=True` + `resource.setrlimit` memory/CPU caps + `os.killpg`
     process-group tree kill on timeout.
3. Secret Environment Scrubbing & Workspace Temp Confinement:
   - Strips all `*API_KEY*`, `*SECRET*`, `*TOKEN*`, `*PASSWORD*` variables from child env.
   - Redirects `TEMP`, `TMP`, `TMPDIR`, `PIP_CACHE_DIR`, `NPM_CONFIG_CACHE` into
     `<workspace>/.sonu_sandbox_tmp` so system directories stay untouched.
4. Catastrophic Command Firewall:
   - Hard-blocks OS-destructive patterns (`format `, `diskpart`, `bcdedit`, `vssadmin`,
     `reg delete`, `rm -rf /`, `del /s /q c:\\`, etc.) unconditionally.
"""
from __future__ import annotations

import ctypes
import os
import platform
import re
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence


# ── 1. Unconditional Catastrophic Command Firewall ───────────────────────────

_CATASTROPHIC_PATTERNS = (
    re.compile(r"\b(?:format|diskpart|bcdedit|vssadmin|cipher\s+/w|wbadmin)\b", re.I),
    re.compile(r"\breg\s+(?:delete|add)\s+hk(?:lm|cu|cr)", re.I),
    re.compile(r"\b(?:rm\s+-rf\s+/(?:\s|$|\*)|rd\s+/s\s+/q\s+[a-z]:\\(?:\s|$))", re.I),
    re.compile(r"\bdel\s+/[fqs]+\s+[a-z]:\\(?:windows|users|program\s*files)", re.I),
    re.compile(r"\b(?:shutdown|restart-computer|stop-computer)\b", re.I),
    re.compile(r"\bpowershell(?:\.exe)?\b[^\n]*\s-(?:e|enc|encodedcommand)\b", re.I),
    re.compile(r"\b(?:curl|wget|iwr|invoke-webrequest)\b[^\n]*\|\s*(?:sh|bash|cmd|powershell|pwsh)", re.I),
)

_SECRET_ENV_RE = re.compile(
    r"(?:API_KEY|SECRET|TOKEN|PASSWORD|PRIVATE_KEY|CREDENTIAL|OAUTH|AUTH_KEY)",
    re.I,
)


def is_catastrophic_command(cmd: str | Sequence[str]) -> tuple[bool, str]:
    """Return `(blocked, reason)` if `cmd` matches an OS-destructive pattern."""
    raw = cmd if isinstance(cmd, str) else " ".join(str(x) for x in cmd)
    text = (raw or "").strip()
    if not text:
        return False, ""
    for pat in _CATASTROPHIC_PATTERNS:
        m = pat.search(text)
        if m:
            return True, f"Blocked by Sonu OS Sandbox Firewall (forbidden pattern: {m.group(0)!r})"
    return False, ""


is_command_catastrophic = is_catastrophic_command


def build_sanitized_env(
    workspace: Path,
    extra_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build a scrubbed environment dictionary with secrets stripped and temp
    / cache directories confined inside `<workspace>/.sonu_sandbox_tmp`."""
    ws = Path(workspace).resolve()
    sb_tmp = ws / ".sonu_sandbox_tmp"
    try:
        sb_tmp.mkdir(parents=True, exist_ok=True)
    except Exception:
        sb_tmp = ws

    clean: dict[str, str] = {}
    for k, v in os.environ.items():
        if _SECRET_ENV_RE.search(k):
            continue
        clean[k] = v

    tmp_str = str(sb_tmp)
    clean["TEMP"] = tmp_str
    clean["TMP"] = tmp_str
    clean["TMPDIR"] = tmp_str
    clean["PIP_CACHE_DIR"] = str(sb_tmp / "pip_cache")
    clean["NPM_CONFIG_CACHE"] = str(sb_tmp / "npm_cache")
    clean["PYTHONDONTWRITEBYTECODE"] = "1"
    clean["PYTHONUTF8"] = "1"
    clean["SONU_SANDBOX"] = "1"
    clean["SONU_SANDBOX_ROOT"] = str(ws)

    if extra_env:
        for k, v in extra_env.items():
            if not _SECRET_ENV_RE.search(str(k)):
                clean[str(k)] = str(v)
    return clean


# ── 2. Windows Kernel Job Object Wrapper ─────────────────────────────────────

class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _JOBOBJECT_BASIC_UI_RESTRICTIONS(ctypes.Structure):
    _fields_ = [("UIRestrictionsClass", ctypes.c_uint32)]


# Windows Job Object constants
_JobObjectBasicUIRestrictions = 4
_JobObjectExtendedLimitInformation = 9

_JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
_JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
_JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
_JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

_JOB_OBJECT_UILIMIT_READCLIPBOARD = 0x00000002
_JOB_OBJECT_UILIMIT_WRITECLIPBOARD = 0x00000004
_JOB_OBJECT_UILIMIT_SYSTEMPARAMETERS = 0x00000008
_JOB_OBJECT_UILIMIT_DISPLAYSETTINGS = 0x00000010
_JOB_OBJECT_UILIMIT_EXITWINDOWS = 0x00000080


class _WindowsJobGuard:
    """Context manager wrapping a restricted Win32 Job Object."""

    def __init__(
        self,
        process_mem_mb: int = 512,
        job_mem_mb: int = 1024,
        max_procs: int = 24,
    ):
        self.handle = None
        self.active = False
        self.process_mem_mb = max(64, int(process_mem_mb))
        self.job_mem_mb = max(self.process_mem_mb, int(job_mem_mb))
        self.max_procs = max(2, int(max_procs))

    def __enter__(self) -> "_WindowsJobGuard":
        if platform.system() != "Windows":
            return self
        try:
            k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            k32.CreateJobObjectW.restype = ctypes.c_void_p
            h = k32.CreateJobObjectW(None, None)
            if not h:
                return self
            self.handle = h

            ext = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            ext.BasicLimitInformation.LimitFlags = (
                _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                | _JOB_OBJECT_LIMIT_PROCESS_MEMORY
                | _JOB_OBJECT_LIMIT_JOB_MEMORY
                | _JOB_OBJECT_LIMIT_ACTIVE_PROCESS
                | _JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
            )
            ext.BasicLimitInformation.ActiveProcessLimit = self.max_procs
            ext.ProcessMemoryLimit = self.process_mem_mb * 1024 * 1024
            ext.JobMemoryLimit = self.job_mem_mb * 1024 * 1024

            ok = k32.SetInformationJobObject(
                ctypes.c_void_p(h),
                _JobObjectExtendedLimitInformation,
                ctypes.byref(ext),
                ctypes.sizeof(ext),
            )
            ui_rest = _JOBOBJECT_BASIC_UI_RESTRICTIONS()
            ui_rest.UIRestrictionsClass = (
                _JOB_OBJECT_UILIMIT_READCLIPBOARD
                | _JOB_OBJECT_UILIMIT_WRITECLIPBOARD
                | _JOB_OBJECT_UILIMIT_SYSTEMPARAMETERS
                | _JOB_OBJECT_UILIMIT_DISPLAYSETTINGS
                | _JOB_OBJECT_UILIMIT_EXITWINDOWS
            )
            k32.SetInformationJobObject(
                ctypes.c_void_p(h),
                _JobObjectBasicUIRestrictions,
                ctypes.byref(ui_rest),
                ctypes.sizeof(ui_rest),
            )
            self.active = bool(ok)
        except Exception:
            self.active = False
        return self

    def assign(self, proc: subprocess.Popen) -> bool:
        if not self.handle or platform.system() != "Windows":
            return False
        try:
            k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            proc_handle = int(proc._handle)  # type: ignore[attr-defined]
            res = k32.AssignProcessToJobObject(
                ctypes.c_void_p(self.handle),
                ctypes.c_void_p(proc_handle),
            )
            return bool(res)
        except Exception:
            return False

    def terminate_all(self) -> None:
        if not self.handle or platform.system() != "Windows":
            return
        try:
            k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            k32.TerminateJobObject(ctypes.c_void_p(self.handle), 1)
        except Exception:
            pass

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.handle and platform.system() == "Windows":
            try:
                k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
                k32.CloseHandle(ctypes.c_void_p(self.handle))
            except Exception:
                pass
        self.handle = None
        self.active = False


# ── 3. Unified Cross-Platform Sandboxed Subprocess Runner ────────────────────

@dataclass
class SandboxResult:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    blocked: bool = False
    isolation_mode: str = "standard"
    duration_s: float = 0.0


def run_sandboxed_command(
    cmd: str | Sequence[str],
    workspace: str | Path,
    timeout: float = 90.0,
    timeout_sec: float | None = None,
    shell: bool = True,
    process_mem_mb: int = 512,
    job_mem_mb: int = 1024,
    max_procs: int = 24,
    extra_env: Mapping[str, str] | None = None,
) -> SandboxResult:
    """Execute `cmd` inside `workspace` with OS-level process tree, memory,
    UI-clipboard, and secret-environment isolation."""
    if timeout_sec is not None:
        timeout = float(timeout_sec)
    t0 = time.monotonic()
    blocked, reason = is_catastrophic_command(cmd)
    if blocked:
        return SandboxResult(
            returncode=126,
            stdout="",
            stderr=reason,
            blocked=True,
            isolation_mode="firewall-blocked",
            duration_s=0.0,
        )

    ws = Path(workspace).resolve()
    ws.mkdir(parents=True, exist_ok=True)
    env = build_sanitized_env(ws, extra_env=extra_env)
    is_win = platform.system() == "Windows"

    popen_kwargs: dict = dict(
        cwd=str(ws),
        env=env,
        shell=shell if isinstance(cmd, str) else False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    if is_win:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        creationflags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        popen_kwargs["creationflags"] = creationflags
    else:
        popen_kwargs["start_new_session"] = True

        def _posix_limits():
            try:
                import resource
                mem_bytes = max(128, int(job_mem_mb)) * 1024 * 1024
                try:
                    resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
                except Exception:
                    pass
                cpu_s = max(10, int(timeout) + 5)
                try:
                    resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 5))
                except Exception:
                    pass
            except Exception:
                pass

        popen_kwargs["preexec_fn"] = _posix_limits

    with _WindowsJobGuard(
        process_mem_mb=process_mem_mb,
        job_mem_mb=job_mem_mb,
        max_procs=max_procs,
    ) as job:
        proc = subprocess.Popen(cmd, **popen_kwargs)
        assigned = job.assign(proc) if is_win else False
        iso_mode = (
            "win32-job-object" if (is_win and assigned)
            else ("win32-restricted-env" if is_win else "posix-rlimit-pgid")
        )
        try:
            out, err = proc.communicate(timeout=max(1.0, float(timeout)))
            return SandboxResult(
                returncode=int(proc.returncode or 0),
                stdout=out or "",
                stderr=err or "",
                timed_out=False,
                blocked=False,
                isolation_mode=iso_mode,
                duration_s=round(time.monotonic() - t0, 3),
            )
        except subprocess.TimeoutExpired:
            if is_win:
                job.terminate_all()
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        capture_output=True,
                        timeout=4,
                    )
                except Exception:
                    pass
            else:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except Exception:
                    pass
            try:
                proc.kill()
                out, err = proc.communicate(timeout=2.0)
            except Exception:
                out, err = "", ""
            return SandboxResult(
                returncode=124,
                stdout=out or "",
                stderr=(err or "") + f"\n[Sonu Sandbox] Terminated after {timeout}s timeout.",
                timed_out=True,
                blocked=False,
                isolation_mode=iso_mode,
                duration_s=round(time.monotonic() - t0, 3),
            )
