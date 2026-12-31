"""Free MCP (Model Context Protocol) servers for the Project Studio.

Design goals (user directive):
- Best *free*, well-known servers, grouped by domain (coding / image /
  video / office / general).
- **Auto-start on demand**: a server process launches only when a project
  run (or the MCP panel) actually needs it.
- **Auto-stop after work**: servers are stopped when the project run
  finishes, when idle past a timeout, or on explicit stop / app exit.
- **Best skills per agent**: each Project Studio agent profile is bound to
  the servers its domain needs; `mcp_context_for_agent` renders the live
  tool list into that agent's system prompt.
- Fail-closed isolation: a missing runtime (Node/uv) or a crashing server
  never breaks a project build — the built-in tools remain the fallback.

No third-party `mcp` SDK is required: the manager speaks line-delimited
JSON-RPC 2.0 over stdio directly, keeping SonuAI's zero-bloat policy.
User overrides live in ``config/mcp_servers.json``
(``{"servers": {"<id>": {"enabled": false, "command": [...], "env": {...}}}}``).
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

try:
    from core.version import APP_VERSION
except Exception:  # pragma: no cover
    APP_VERSION = "0.0.0"

PROTOCOL_VERSION = "2025-03-26"
DEFAULT_IDLE_TIMEOUT_S = 180.0
DEFAULT_CALL_TIMEOUT_S = 60.0
DEFAULT_START_TIMEOUT_S = 60.0

# Domains: coding | image | video | office | general
# `runtime` is the local executable that must exist for the server to start.
# Media servers are opt-in (they need a local ComfyUI / ffmpeg setup) and
# therefore disabled by default; everything else is free and keyless.
DEFAULT_MCP_SERVERS: dict[str, dict[str, Any]] = {
    "filesystem": {
        "display": "Filesystem (official)",
        "domains": ("coding", "office", "general"),
        "runtime": "npx",
        "command": ["npx", "-y", "@modelcontextprotocol/server-filesystem", "{workspace}"],
        "description": "Scoped read/write/list of project files inside the workspace.",
        "enabled_by_default": True,
    },
    "git": {
        "display": "Git (official)",
        "domains": ("coding",),
        "runtime": "uvx",
        "command": ["uvx", "mcp-server-git", "--repository", "{workspace}"],
        "description": "Git status/log/diff inside the project repository.",
        "enabled_by_default": True,
    },
    "context7": {
        "display": "Context7 docs (Upstash)",
        "domains": ("coding",),
        "runtime": "npx",
        "command": ["npx", "-y", "@upstash/context7-mcp"],
        "description": "Up-to-date library documentation lookup for coding agents.",
        "enabled_by_default": True,
    },
    "sqlite": {
        "display": "SQLite (official sample)",
        "domains": ("coding", "office"),
        "runtime": "uvx",
        "command": ["uvx", "mcp-server-sqlite", "--db-path", "{workspace}/sonuai_project.db"],
        "description": "Query/inspect a project-local SQLite database.",
        "enabled_by_default": True,
    },
    "memory": {
        "display": "Memory graph (official)",
        "domains": ("general", "coding"),
        "runtime": "npx",
        "command": ["npx", "-y", "@modelcontextprotocol/server-memory"],
        "description": "Persistent knowledge-graph memory for the project.",
        "enabled_by_default": True,
    },
    "sequential-thinking": {
        "display": "Sequential Thinking (official)",
        "domains": ("coding", "general"),
        "runtime": "npx",
        "command": ["npx", "-y", "@modelcontextprotocol/server-sequential-thinking"],
        "description": "Structured step-by-step reasoning aid for planning agents.",
        "enabled_by_default": True,
    },
    "fetch": {
        "display": "Fetch (official)",
        "domains": ("general", "coding"),
        "runtime": "uvx",
        "command": ["uvx", "mcp-server-fetch"],
        "description": "Fetch/read web pages as markdown (research agent).",
        "enabled_by_default": True,
    },
    "sonu-image": {
        "display": "Sonu Image (built-in)",
        "domains": ("image", "general"),
        "runtime": "python",
        "command": ["python", "-m", "core.studio.mcp_image_server", "{workspace}"],
        "description": "SonuAI's own text-to-image MCP server (OpenRouter/Gemini/Imagen hub with fallback).",
        "enabled_by_default": True,
    },
    "comfyui": {
        "display": "ComfyUI (local, opt-in)",
        "domains": ("image", "video"),
        "runtime": "python",
        "command": ["python", "-m", "comfyui_mcp_server"],
        "description": "Local ComfyUI image/video generation when the user runs ComfyUI.",
        "enabled_by_default": False,
        "requires_env": "SONUAI_MCP_COMFYUI",
    },
    "ffmpeg": {
        "display": "FFmpeg media (opt-in)",
        "domains": ("video",),
        "runtime": "ffmpeg",
        "command": ["ffmpeg", "-version"],
        "description": "Media probing/processing helper bound to the system FFmpeg.",
        "enabled_by_default": False,
        "requires_env": "SONUAI_MCP_FFMPEG",
    },
}

# Which servers each Project Studio agent (goal_agent_registry ids + stage
# aliases) should have available as skills. Keyed by agent id; stage aliases
# resolve through `agent_id_for_stage`.
AGENT_MCP_BINDINGS: dict[str, tuple[str, ...]] = {
    "chief_researcher": ("fetch", "memory", "filesystem"),
    "project_architect": ("sequential-thinking", "memory", "filesystem"),
    "code_engineer": ("filesystem", "git", "context7", "sqlite", "sequential-thinking"),
    "code_optimizer": ("filesystem", "git", "sqlite"),
    "builder_verifier": ("filesystem", "git", "sqlite"),
    "reviewer": ("filesystem", "git", "context7"),
    "fixer": ("filesystem", "git", "context7"),
    "delivery_reporter": ("filesystem", "git", "memory"),
    "office_manager": ("filesystem", "sqlite", "memory"),
    "document_specialist": ("filesystem", "sqlite"),
    "spreadsheet_specialist": ("filesystem", "sqlite"),
    "presentation_specialist": ("filesystem", "sqlite"),
    "pdf_export_specialist": ("filesystem",),
    "image_manager": ("filesystem", "memory", "sonu-image", "comfyui"),
    "image_generator": ("filesystem", "sonu-image", "comfyui"),
    "image_editor": ("filesystem", "sonu-image", "comfyui"),
    "image_composer": ("filesystem", "sonu-image", "comfyui"),
    "video_manager": ("filesystem", "memory", "comfyui", "ffmpeg"),
    "video_producer": ("filesystem", "comfyui", "ffmpeg"),
    "video_editor": ("filesystem", "ffmpeg"),
    "video_composer": ("filesystem", "ffmpeg"),
    "media_reviewer": ("filesystem", "ffmpeg"),
    "social_draft_agent": ("memory", "filesystem", "fetch"),
}


def _user_config_path() -> Path:
    try:
        from core.storage.paths import get_config_dir
        return get_config_dir() / "mcp_servers.json"
    except Exception:
        return Path(__file__).resolve().parents[2] / "config" / "mcp_servers.json"


def load_mcp_config() -> dict[str, dict[str, Any]]:
    """User overrides from config/mcp_servers.json (fail-safe to {})."""
    try:
        raw = json.loads(_user_config_path().read_text(encoding="utf-8"))
        servers = raw.get("servers") if isinstance(raw, dict) else None
        if isinstance(servers, dict):
            return {str(k): v for k, v in servers.items() if isinstance(v, dict)}
    except Exception:
        pass
    return {}


def _filtered_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for server subprocesses: inherit basics, drop secrets."""
    env: dict[str, str] = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if any(tok in upper for tok in ("SECRET", "TOKEN", "PASSWORD", "PASSWD")):
            continue
        if upper.endswith("_API_KEY") or upper.endswith("_API_KEYS"):
            continue
        env[key] = value
    if extra:
        for key, value in extra.items():
            env[str(key)] = str(value)
    return env


def _runtime_path(runtime: str) -> str | None:
    if runtime == "python":
        return sys.executable or shutil.which("python")
    return shutil.which(runtime)


class _MCPServerProcess:
    """One stdio MCP server: handshake, tools/list, tools/call."""

    def __init__(self, server_id: str, spec: dict[str, Any], workspace: str):
        self.server_id = server_id
        self.spec = spec
        self.workspace = workspace or "."
        self.proc: subprocess.Popen | None = None
        self.tools: list[dict[str, Any]] = []
        self._inbox: queue.Queue[str] = queue.Queue()
        self._reader: threading.Thread | None = None
        self._next_id = 0
        self._lock = threading.RLock()  # RLock: call_tool -> start re-enters
        self.last_used = 0.0
        self.error = ""

    # ── lifecycle ──────────────────────────────────────────────────────────
    def is_running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, timeout: float = DEFAULT_START_TIMEOUT_S) -> bool:
        with self._lock:
            if self.is_running():
                return True
            argv = self._argv()
            if argv is None:
                return False
            exe = _runtime_path(str(self.spec.get("runtime") or ""))
            if exe is None:
                self.error = f"runtime '{self.spec.get('runtime')}' not found on PATH"
                return False
            argv[0] = exe
            env = _filtered_env(self.spec.get("env") if isinstance(self.spec.get("env"), dict) else None)
            try:
                if sys.platform.startswith("win") and str(argv[0]).lower().endswith((".cmd", ".bat")):
                    cmdline = subprocess.list2cmdline(argv)
                    self.proc = subprocess.Popen(
                        cmdline, shell=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, cwd=self.workspace, env=env, text=True,
                        encoding="utf-8", errors="replace",
                    )
                else:
                    self.proc = subprocess.Popen(
                        argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, cwd=self.workspace, env=env, text=True,
                        encoding="utf-8", errors="replace",
                    )
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"
                self.proc = None
                return False
            self._inbox = queue.Queue()
            self._reader = threading.Thread(target=self._read_loop, daemon=True,
                                            name=f"mcp-{self.server_id}")
            self._reader.start()
            try:
                init = self._request("initialize", {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "SonuAI", "version": APP_VERSION},
                }, timeout=timeout)
                if not isinstance(init, dict):
                    raise RuntimeError("initialize returned no result")
                self._notify("notifications/initialized")
                listed = self._request("tools/list", {}, timeout=timeout)
                tools = listed.get("tools") if isinstance(listed, dict) else None
                self.tools = [t for t in tools if isinstance(t, dict) and t.get("name")] if isinstance(tools, list) else []
                self.last_used = time.monotonic()
                self.error = ""
                return True
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {str(exc)[:200]}"
                self.stop()
                return False

    def stop(self) -> None:
        with self._lock:
            proc, self.proc = self.proc, None
            self.tools = []
            if proc is None:
                return
            try:
                if proc.stdin:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    # ── JSON-RPC ───────────────────────────────────────────────────────────
    def _argv(self) -> list[str] | None:
        template = self.spec.get("command")
        if not isinstance(template, list) or not template:
            self.error = "no command configured"
            return None
        ws = str(self.workspace)
        return [str(part).replace("{workspace}", ws) for part in template]

    def _read_loop(self) -> None:
        proc = self.proc
        if proc is None or proc.stdout is None:
            return
        try:
            for line in proc.stdout:
                line = line.strip()
                if line:
                    self._inbox.put(line)
        except Exception:
            pass

    def _send(self, payload: dict[str, Any]) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise RuntimeError("server is not running")
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()

    def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params:
            payload["params"] = params
        self._send(payload)

    def _request(self, method: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        self._next_id += 1
        req_id = self._next_id
        self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"{method} timed out after {timeout:.0f}s")
            try:
                line = self._inbox.get(timeout=remaining)
            except queue.Empty:
                raise TimeoutError(f"{method} timed out after {timeout:.0f}s")
            try:
                msg = json.loads(line)
            except Exception:
                continue
            if msg.get("id") != req_id:
                continue  # server notification / progress — ignore
            if isinstance(msg.get("error"), dict):
                raise RuntimeError(f"{method} failed: {str(msg['error'])[:240]}")
            result = msg.get("result")
            return result if isinstance(result, dict) else {}

    def call_tool(self, name: str, arguments: dict[str, Any] | None,
                  timeout: float = DEFAULT_CALL_TIMEOUT_S) -> dict[str, Any]:
        with self._lock:
            if not self.is_running():
                if not self.start():
                    return {"ok": False, "error": self.error or "server unavailable"}
            try:
                result = self._request("tools/call", {
                    "name": name, "arguments": arguments or {},
                }, timeout=timeout)
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {str(exc)[:200]}"
                self.stop()
                return {"ok": False, "error": self.error}
            self.last_used = time.monotonic()
            texts: list[str] = []
            content = result.get("content")
            if isinstance(content, list):
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                        texts.append(item["text"])
            return {"ok": not bool(result.get("isError")), "content": content,
                    "text": "\n".join(texts), "structured": result.get("structuredContent")}


class MCPServerManager:
    """Process-wide lazy MCP server pool with auto-start/auto-stop."""

    def __init__(self, idle_timeout_s: float = DEFAULT_IDLE_TIMEOUT_S, disabled: bool = False):
        self.idle_timeout_s = float(idle_timeout_s)
        # Kill-switch (tests/CI/headless): SONUAI_DISABLE_MCP=1 makes every
        # ensure/call a soft no-op so project builds never spawn processes.
        self.disabled = bool(disabled)
        self._servers: dict[str, _MCPServerProcess] = {}
        self._specs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._reaper: threading.Thread | None = None
        self._closed = False
        self.refresh_specs()

    # ── registry ───────────────────────────────────────────────────────────
    def refresh_specs(self) -> None:
        overrides = load_mcp_config()
        specs: dict[str, dict[str, Any]] = {}
        for sid, base in DEFAULT_MCP_SERVERS.items():
            spec = dict(base)
            override = overrides.get(sid, {})
            if override.get("enabled") is False:
                spec["enabled"] = False
            elif override.get("enabled") is True:
                spec["enabled"] = True
            else:
                requires_env = str(base.get("requires_env") or "")
                spec["enabled"] = bool(base.get("enabled_by_default")) or (
                    bool(requires_env) and bool(os.environ.get(requires_env))
                )
            if isinstance(override.get("command"), list) and override["command"]:
                spec["command"] = [str(p) for p in override["command"]]
            if isinstance(override.get("env"), dict):
                spec["env"] = override["env"]
            if override.get("idle_timeout_s"):
                try:
                    spec["idle_timeout_s"] = float(override["idle_timeout_s"])
                except Exception:
                    pass
            specs[sid] = spec
        # Brand-new user-defined servers (command provided in config).
        for sid, override in overrides.items():
            if sid not in specs and isinstance(override.get("command"), list) and override["command"]:
                specs[sid] = {
                    "display": str(override.get("display") or sid),
                    "domains": tuple(override.get("domains") or ("general",)),
                    "runtime": str(override.get("runtime") or "npx"),
                    "command": [str(p) for p in override["command"]],
                    "description": str(override.get("description") or ""),
                    "enabled": override.get("enabled") is not False,
                }
        with self._lock:
            self._specs = specs

    def server_ids(self) -> list[str]:
        with self._lock:
            return list(self._specs.keys())

    def spec(self, server_id: str) -> dict[str, Any]:
        with self._lock:
            return dict(self._specs.get(server_id) or {})

    def servers_for_domain(self, domain: str) -> list[str]:
        dom = str(domain or "").strip().lower()
        if not dom:
            return []
        with self._lock:
            return [sid for sid, spec in self._specs.items()
                    if spec.get("enabled") and dom in tuple(spec.get("domains") or ())]

    def servers_for_agent(self, agent_id: str) -> list[str]:
        resolved = self._resolve_agent_id(agent_id)
        bound = AGENT_MCP_BINDINGS.get(resolved, ())
        with self._lock:
            return [sid for sid in bound if sid in self._specs and self._specs[sid].get("enabled")]

    @staticmethod
    def _resolve_agent_id(agent_id: str) -> str:
        try:
            from core.studio.goal_agent_registry import agent_id_for_stage
            return agent_id_for_stage(agent_id)
        except Exception:
            return str(agent_id or "").strip().lower()

    def project_domain(self, project: dict[str, Any] | None) -> str:
        try:
            from core.studio.goal_agent_registry import _domain_for_project
            return str(_domain_for_project(project or {}) or "general")
        except Exception:
            kind = str((project or {}).get("project_kind") or (project or {}).get("app_kind") or "").lower()
            if "image" in kind:
                return "image"
            if "video" in kind:
                return "video"
            if "office" in kind or "document" in kind:
                return "office"
            if "social" in kind:
                return "general"
            return "coding"

    # ── lifecycle ──────────────────────────────────────────────────────────
    def _get_or_create(self, server_id: str, workspace: str) -> _MCPServerProcess | None:
        def _norm(p: str) -> str:
            try:
                return str(Path(p or ".").resolve())
            except Exception:
                return str(p or ".")

        want = _norm(workspace)
        with self._lock:
            entry = self._servers.get(server_id)
            if entry is not None and _norm(entry.workspace) != want and entry.is_running():
                entry.stop()
                entry = None
            if entry is None:
                spec = dict(self._specs.get(server_id) or {})
                if not spec:
                    return None
                entry = _MCPServerProcess(server_id, spec, want)
                self._servers[server_id] = entry
            elif _norm(entry.workspace) != want:
                entry.workspace = want
                entry.spec = dict(self._specs.get(server_id) or entry.spec)
            return entry

    def ensure_started(self, server_id: str, workspace: str = ".") -> bool:
        """Auto-start one server on demand (lazy). False when unavailable."""
        if self.disabled:
            return False
        entry = self._get_or_create(server_id, workspace)
        if entry is None:
            return False
        if entry.is_running():
            entry.last_used = time.monotonic()
            return True
        ok = entry.start()
        if ok:
            self._ensure_reaper()
        return ok

    def ensure_for_project(self, project: dict[str, Any] | None, workspace: str = ".") -> list[str]:
        """Start every enabled server the project's domain needs.

        Returns the ids that started successfully (failures are skipped —
        a down MCP server must never block a build).
        """
        if self.disabled:
            return []
        domain = self.project_domain(project)
        wanted = set(self.servers_for_domain(domain))
        wanted |= set(self.servers_for_domain("general"))
        started: list[str] = []
        for sid in sorted(wanted):
            if self.ensure_started(sid, workspace):
                started.append(sid)
        return started

    def ensure_for_agent(self, agent_id: str, workspace: str = ".") -> list[str]:
        if self.disabled:
            return []
        started: list[str] = []
        for sid in self.servers_for_agent(agent_id):
            if self.ensure_started(sid, workspace):
                started.append(sid)
        return started

    def stop(self, server_id: str) -> None:
        with self._lock:
            entry = self._servers.get(server_id)
        if entry is not None:
            entry.stop()

    def stop_all(self, server_ids: list[str] | None = None) -> None:
        with self._lock:
            targets = list(self._servers.values()) if server_ids is None else [
                self._servers[s] for s in server_ids if s in self._servers
            ]
        for entry in targets:
            entry.stop()

    def stop_idle(self) -> list[str]:
        stopped: list[str] = []
        now = time.monotonic()
        with self._lock:
            entries = list(self._servers.items())
        for sid, entry in entries:
            if not entry.is_running():
                continue
            timeout = float(entry.spec.get("idle_timeout_s") or self.idle_timeout_s)
            if entry.last_used and (now - entry.last_used) >= timeout:
                entry.stop()
                stopped.append(sid)
        return stopped

    def _ensure_reaper(self) -> None:
        if self._reaper is not None and self._reaper.is_alive():
            return
        self._reaper = threading.Thread(target=self._reap_loop, daemon=True, name="mcp-reaper")
        self._reaper.start()

    def _reap_loop(self) -> None:
        while not self._closed:
            time.sleep(15)
            try:
                self.stop_idle()
            except Exception:
                pass

    def close(self) -> None:
        self._closed = True
        self.stop_all()

    # ── tools ──────────────────────────────────────────────────────────────
    def status(self, server_id: str) -> dict[str, Any]:
        spec = self.spec(server_id)
        with self._lock:
            entry = self._servers.get(server_id)
        running = bool(entry and entry.is_running())
        runtime_ok = _runtime_path(str(spec.get("runtime") or "")) is not None
        if not spec:
            state = "unknown"
        elif not spec.get("enabled"):
            state = "disabled"
        elif running:
            state = "running"
        elif not runtime_ok:
            state = "unavailable"
        else:
            state = "stopped"
        return {
            "id": server_id,
            "display": spec.get("display") or server_id,
            "description": spec.get("description") or "",
            "domains": list(spec.get("domains") or ()),
            "enabled": bool(spec.get("enabled")),
            "state": state,
            "runtime": spec.get("runtime") or "",
            "runtime_ok": runtime_ok,
            "tools": [str(t.get("name")) for t in (entry.tools if entry else [])],
            "error": (entry.error if entry else ""),
            "agents": [a for a, bound in AGENT_MCP_BINDINGS.items() if server_id in bound],
        }

    def all_status(self) -> list[dict[str, Any]]:
        return [self.status(sid) for sid in self.server_ids()]

    def tools_for_agent(self, agent_id: str, workspace: str = ".",
                        auto_start: bool = True) -> list[dict[str, Any]]:
        """Live tool descriptors for one agent (starts bound servers lazily)."""
        out: list[dict[str, Any]] = []
        for sid in self.servers_for_agent(agent_id):
            if auto_start:
                self.ensure_started(sid, workspace)
            with self._lock:
                entry = self._servers.get(sid)
            if entry is None or not entry.is_running():
                continue
            for tool in entry.tools:
                out.append({
                    "server": sid,
                    "name": str(tool.get("name") or ""),
                    "qualified": f"mcp__{sid}__{tool.get('name')}",
                    "description": str(tool.get("description") or ""),
                    "inputSchema": tool.get("inputSchema") or {},
                })
        return out

    def call_tool(self, server_id: str, tool_name: str, arguments: dict[str, Any] | None = None,
                  workspace: str = ".", timeout: float = DEFAULT_CALL_TIMEOUT_S) -> dict[str, Any]:
        """Call one MCP tool (auto-starts the server; restarts once on crash)."""
        if self.disabled:
            return {"ok": False, "error": "MCP disabled (SONUAI_DISABLE_MCP)"}
        entry = self._get_or_create(server_id, workspace)
        if entry is None:
            return {"ok": False, "error": f"Unknown MCP server: {server_id}"}
        return entry.call_tool(tool_name, arguments or {}, timeout=timeout)

    def call_qualified(self, qualified: str, arguments: dict[str, Any] | None = None,
                       workspace: str = ".", timeout: float = DEFAULT_CALL_TIMEOUT_S) -> dict[str, Any]:
        parts = str(qualified or "").split("__")
        if len(parts) >= 3 and parts[0] == "mcp":
            return self.call_tool(parts[1], "__".join(parts[2:]), arguments, workspace, timeout)
        return {"ok": False, "error": f"Invalid MCP tool name: {qualified}"}

    # ── agent skill context ────────────────────────────────────────────────
    def mcp_context_for_agent(self, agent_id: str, workspace: str = ".",
                              auto_start: bool = True, max_chars: int = 2400) -> str:
        """Prompt block listing this agent's MCP skills (best tools per agent)."""
        bound = self.servers_for_agent(agent_id)
        if not bound:
            return ""
        lines = [
            "[MCP SKILLS — auto-started free servers bound to this agent]",
            "These Model Context Protocol tools are available on demand; servers "
            "start automatically when needed and stop when the work finishes. "
            "Prefer them over guessing file/system facts:",
        ]
        for sid in bound:
            spec = self.spec(sid)
            tools = self.tools_for_agent(agent_id, workspace, auto_start=auto_start) if False else None
            entry_tools: list[str] = []
            if auto_start:
                self.ensure_started(sid, workspace)
            with self._lock:
                entry = self._servers.get(sid)
            if entry is not None and entry.is_running():
                entry_tools = [str(t.get("name")) for t in entry.tools]
                state = "running"
            else:
                state = "available on demand" if spec.get("enabled") else "disabled"
            tool_txt = ", ".join(entry_tools) if entry_tools else "(starts on demand)"
            lines.append(f"- mcp__{sid}__* [{spec.get('display') or sid}] ({state}): {tool_txt}"
                         + (f" — {spec.get('description')}" if spec.get("description") else ""))
        text = "\n".join(lines)
        return text[:max_chars]


_MANAGER: MCPServerManager | None = None
_MANAGER_LOCK = threading.Lock()


def get_mcp_manager() -> MCPServerManager:
    global _MANAGER
    with _MANAGER_LOCK:
        if _MANAGER is None:
            _MANAGER = MCPServerManager(
                disabled=bool(os.environ.get("SONUAI_DISABLE_MCP")))
            try:
                atexit.register(_MANAGER.close)
            except Exception:
                pass
        return _MANAGER


def reset_mcp_manager_for_tests() -> None:
    global _MANAGER
    with _MANAGER_LOCK:
        if _MANAGER is not None:
            _MANAGER.close()
        _MANAGER = None
