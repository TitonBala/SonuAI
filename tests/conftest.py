"""Shared pytest setup.

MCP auto-start spawns real server processes (npx/uvx downloads) — tests
must never do that implicitly through ProjectRunner/hub code paths.
`SONUAI_DISABLE_MCP=1` turns the singleton manager into a soft no-op;
MCP unit tests instantiate `MCPServerManager` directly (unaffected) or
patch `get_mcp_manager`.
"""
import os

os.environ.setdefault("SONUAI_DISABLE_MCP", "1")
