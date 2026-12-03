"""OAA MCP server.

Phase 0 exposes a small stub tool set that proves the transport, the embedded
runtime and the Blender thread. Later phases register the full production tool
groups (project, bible, story, board, draw, char, env3d, anim, fx, audio, edit,
render, review, data); see doc/oaa/DESIGN.md §6.

Transports:
  * Streamable HTTP on 127.0.0.1 with a bearer token (default), for clients
    such as Claude Code and for the built-in orchestrator.
  * stdio, for clients that only launch local servers.
"""

from __future__ import annotations

import argparse
import hmac
import os
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import Image, MCPServer

from oaa import runtime
from oaa.blender import bpy_available, probes

SERVER_NAME = "oaa"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
TOKEN_ENV = "OAA_MCP_TOKEN"

INSTRUCTIONS = """\
OAA (Open Art Animation) is an anime production engine driven through code.
Phase 0 build: only diagnostic tools are available. Use `oaa_info` to see the
runtime, `blender_render_test_cube` to check that 3D rendering works, and
`blender_lineart_probe` to check that line extraction works."""


def build_server() -> MCPServer:
    """Create the MCP server with every currently implemented tool registered."""
    from oaa import __version__

    server = MCPServer(name=SERVER_NAME, title="OAA", version=__version__, instructions=INSTRUCTIONS)

    @server.tool(title="OAA runtime info")
    def oaa_info() -> dict[str, Any]:
        """Describe the OAA runtime: versions, platform, whether it runs embedded in
        the OAA app, and whether Blender (bpy) is available."""
        data = runtime.info()
        data["bpy_available"] = bpy_available()
        if data["bpy_available"]:
            data["blender"] = probes.blender_version()
        return data

    @server.tool(title="Render a test cube in Blender", structured_output=False)
    def blender_render_test_cube(width: int = 320, height: int = 180) -> list[Any]:
        """Render a lit cube with Blender (Cycles, CPU, fixed seed) and return the
        image. Proves that the embedded 3D engine works. Max size 1920x1080."""
        width = max(16, min(width, 1920))
        height = max(16, min(height, 1080))
        _require_bpy()
        with tempfile.TemporaryDirectory(prefix="oaa-mcp-") as tmp:
            out = Path(tmp) / "cube.png"
            meta = probes.render_test_cube(out, width=width, height=height)
            data = out.read_bytes()
        meta.pop("path", None)
        return [Image(data=data, format="png"), meta]

    @server.tool(title="Probe Blender Line Art")
    def blender_lineart_probe() -> dict[str, Any]:
        """Generate Line Art for a test scene and report how many strokes and
        points were extracted. Proves that line extraction works headless."""
        _require_bpy()
        return probes.lineart_probe()

    return server


def _require_bpy() -> None:
    if not bpy_available():
        raise RuntimeError("Blender (bpy) is not available in this OAA runtime")


# ---------------------------------------------------------------------------
# HTTP transport with bearer-token auth


class BearerTokenMiddleware:
    """Rejects requests that do not carry `Authorization: Bearer <token>`."""

    def __init__(self, app: Any, token: str) -> None:
        self.app = app
        self._expected = f"Bearer {token}".encode()

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            supplied = headers.get(b"authorization", b"")
            if not hmac.compare_digest(supplied, self._expected):
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [(b"content-type", b"text/plain"), (b"www-authenticate", b"Bearer")],
                    }
                )
                await send({"type": "http.response.body", "body": b"Unauthorized"})
                return
        await self.app(scope, receive, send)


def resolve_token(token: str | None = None) -> str:
    """Use the given token, else $OAA_MCP_TOKEN, else a new random token."""
    return token or os.environ.get(TOKEN_ENV) or secrets.token_urlsafe(32)


def http_app(server: MCPServer, token: str, host: str = DEFAULT_HOST) -> Any:
    return BearerTokenMiddleware(server.streamable_http_app(host=host), token)


def serve_http(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, token: str | None = None) -> None:
    import uvicorn

    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("OAA's MCP server only listens on the local machine")
    token = resolve_token(token)
    url = f"http://{host}:{port}/mcp"
    print(f"OAA MCP server: {url}", file=sys.stderr)
    print(f"  Authorization: Bearer <token from ${TOKEN_ENV}, or shown once below>", file=sys.stderr)
    if not os.environ.get(TOKEN_ENV):
        print(f"  token: {token}", file=sys.stderr)
    print(
        f"  Claude Code: claude mcp add --transport http oaa {url} "
        f'--header "Authorization: Bearer <token>"',
        file=sys.stderr,
    )
    uvicorn.run(http_app(build_server(), token, host), host=host, port=port, log_level="warning")


def serve_stdio() -> None:
    build_server().run("stdio")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="oaa-mcp", description="Run the OAA MCP server.")
    parser.add_argument("--stdio", action="store_true", help="serve over stdio instead of HTTP")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    if args.stdio:
        serve_stdio()
    else:
        serve_http(args.host, args.port)
    return 0
