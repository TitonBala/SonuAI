"""SonuAI built-in MCP server: text-to-image generation (v2.9.5).

A tiny stdio JSON-RPC MCP server (protocol 2025-03-26) exposing ONE
tool — `generate_image` — backed by Project Studio's multi-provider
image hub (`call_project_studio_image_gen`: OpenRouter image models →
FreeLLMAPI → native Gemini/Imagen). Project Studio image agents and
external MCP clients call it like any other MCP server; the manager
registers it as the built-in `sonu-image` server (see mcp_manager).

Run:  python -m core.studio.mcp_image_server [workspace_dir]
Protocol: newline-delimited JSON-RPC 2.0 on stdin/stdout (stderr = logs).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

try:
    from core.version import APP_VERSION
except Exception:  # pragma: no cover
    APP_VERSION = "0.0.0"

PROTOCOL_VERSION = "2025-03-26"
SERVER_NAME = "sonu-image"

TOOLS = [
    {
        "name": "generate_image",
        "description": (
            "Generate a real AI image from a text prompt (the exact subject "
            "the user asked for — preserve specific objects, people, places "
            "and details verbatim) and save it as a PNG file. Returns the "
            "saved file path. Uses SonuAI's configured providers "
            "(OpenRouter/Gemini/Imagen) with automatic fallback."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Detailed prompt describing the exact image to generate.",
                },
                "filename": {
                    "type": "string",
                    "description": "Optional output filename (e.g. hero.png). Defaults to a timestamped name.",
                },
                "directory": {
                    "type": "string",
                    "description": "Optional output directory (absolute or relative to the workspace).",
                },
            },
            "required": ["prompt"],
        },
    }
]


def _log(msg: str) -> None:
    try:
        print(f"[{SERVER_NAME}] {msg}", file=sys.stderr, flush=True)
    except Exception:
        pass


def _workspace() -> Path:
    if len(sys.argv) > 1 and str(sys.argv[1]).strip() and sys.argv[1].strip() != "{workspace}":
        return Path(sys.argv[1]).expanduser()
    return Path.cwd()


def _generate_image(args: dict) -> dict:
    """tools/call handler: hub-generate, save PNG, return text result."""
    prompt = str((args or {}).get("prompt") or "").strip()
    if not prompt:
        return {"content": [{"type": "text", "text": "Error: prompt is required."}], "isError": True}
    try:
        from core.studio.project_api_hub import call_project_studio_image_gen
    except Exception as exc:  # pragma: no cover - import guard
        return {"content": [{"type": "text", "text": f"Error: image hub unavailable ({type(exc).__name__})."}], "isError": True}

    def _mcp_log(m: str) -> None:
        _log(str(m))

    raw = call_project_studio_image_gen(prompt, log=_mcp_log)
    if not raw:
        raw = call_project_studio_image_gen(prompt, log=_mcp_log)  # one retry
    if not raw:
        return {
            "content": [{"type": "text", "text": (
                "Image generation failed: no provider returned artwork "
                "(check SonuAI API keys / provider quota). "
                f"Requested subject: {prompt[:140]}"
            )}],
            "isError": True,
        }
    ws = _workspace()
    directory = str((args or {}).get("directory") or "").strip()
    out_dir = (Path(directory).expanduser() if directory else ws / "output" / "images")
    if not out_dir.is_absolute():
        out_dir = ws / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = str((args or {}).get("filename") or "").strip() or f"sonu_image_{int(time.time())}.png"
    safe_name = Path(filename).name or f"sonu_image_{int(time.time())}.png"
    dest = out_dir / safe_name
    dest.write_bytes(bytes(raw))
    _log(f"saved {dest} ({len(raw)} bytes)")
    return {
        "content": [{"type": "text", "text": f"Generated image saved to: {dest} ({len(raw)} bytes)"}],
        "isError": False,
    }


def _handle(msg: dict) -> dict | None:
    method = str(msg.get("method") or "")
    mid = msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    def _result(result) -> dict:
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def _error(code: int, text: str) -> dict:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}

    if method == "initialize":
        return _result({
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": APP_VERSION},
        })
    if method in ("notifications/initialized", "initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return _result({})
    if method == "tools/list":
        return _result({"tools": TOOLS})
    if method == "tools/call":
        name = str(params.get("name") or "")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        if name != "generate_image":
            return _error(-32602, f"Unknown tool: {name}")
        try:
            return _result(_generate_image(arguments))
        except Exception as exc:
            return _result({
                "content": [{"type": "text", "text": f"Error: {type(exc).__name__}: {exc}"}],
                "isError": True,
            })
    if mid is None:
        return None
    return _error(-32601, f"Method not found: {method}")


def serve() -> int:
    _log(f"started (workspace={_workspace()}, version={APP_VERSION})")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        if not isinstance(msg, dict):
            continue
        try:
            resp = _handle(msg)
        except Exception as exc:  # never die on one bad message
            _log(f"handler error: {type(exc).__name__}: {exc}")
            resp = {"jsonrpc": "2.0", "id": msg.get("id"),
                    "error": {"code": -32603, "message": f"Internal error: {type(exc).__name__}"}}
        if resp is not None:
            try:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
            except Exception:
                break
    return 0


if __name__ == "__main__":
    raise SystemExit(serve())
