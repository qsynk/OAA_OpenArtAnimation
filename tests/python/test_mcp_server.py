import asyncio
import socket
import threading
import time

import pytest
from mcp import Client

from oaa.mcp import build_server
from oaa.mcp.server import http_app

from .conftest import requires_bpy

EXPECTED_TOOLS = {"oaa_info", "blender_render_test_cube", "blender_lineart_probe"}


def _run(coro):
    return asyncio.run(coro)


def test_lists_phase0_tools():
    async def go():
        async with Client(build_server()) as client:
            return {t.name for t in (await client.list_tools()).tools}

    assert EXPECTED_TOOLS <= _run(go())


def test_oaa_info_reports_runtime():
    async def go():
        async with Client(build_server()) as client:
            return await client.call_tool("oaa_info", {})

    result = _run(go())
    assert not result.is_error
    assert result.structured_content["oaa_python_version"]
    assert "bpy_available" in result.structured_content


@requires_bpy
def test_render_tool_returns_png_image():
    async def go():
        async with Client(build_server()) as client:
            return await client.call_tool("blender_render_test_cube", {"width": 64, "height": 36})

    result = _run(go())
    assert not result.is_error
    kinds = [c.type for c in result.content]
    assert "image" in kinds
    image = next(c for c in result.content if c.type == "image")
    assert image.mime_type == "image/png"


# --- HTTP transport and bearer-token auth ----------------------------------


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def http_server():
    import uvicorn

    token = "test-token"
    port = _free_port()
    config = uvicorn.Config(http_app(build_server(), token), host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("uvicorn did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp", token
    server.should_exit = True
    thread.join(timeout=10)


def test_http_rejects_missing_or_wrong_token(http_server):
    import httpx

    url, _ = http_server
    assert httpx.post(url, json={}).status_code == 401
    assert httpx.post(url, json={}, headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_http_client_with_token_lists_tools(http_server):
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client

    url, token = http_server

    async def go():
        async with create_mcp_http_client(headers={"Authorization": f"Bearer {token}"}) as http:
            async with Client(streamable_http_client(url, http_client=http)) as client:
                return {t.name for t in (await client.list_tools()).tools}

    assert EXPECTED_TOOLS <= _run(go())
