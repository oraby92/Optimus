"""Endpoints for signing in to and testing remote MCP servers."""

from __future__ import annotations

import html

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from ultron.mcp import oauth
from ultron.mcp.client import MCPClient
from ultron.mcp.loader import create_mcp_transport

mcp_router = APIRouter()

# Outside /api and /v1 on purpose: the browser redirect from the authorization
# server carries no API key. The single-use random ``state`` protects it.
CALLBACK_PATH = "/mcp-oauth/callback"


class ServerBody(BaseModel):
    serverUrl: str
    headers: dict[str, str] = {}
    token: str | None = None


# Plain ``def`` handlers: they do blocking HTTP, so FastAPI runs them in threads.
@mcp_router.post("/api/mcp/oauth/start")
def oauth_start(request: Request, body: ServerBody) -> dict:
    redirect_uri = str(request.base_url).rstrip("/") + CALLBACK_PATH
    try:
        oauth.forget(body.serverUrl)
        return {"authorizationUrl": oauth.start(body.serverUrl, redirect_uri)}
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@mcp_router.post("/api/mcp/oauth/status")
def oauth_status(body: ServerBody) -> dict:
    return {"connected": oauth.get_access_token(body.serverUrl) is not None}


@mcp_router.get(CALLBACK_PATH, response_class=HTMLResponse)
def oauth_callback(code: str = "", state: str = "", error: str = "") -> HTMLResponse:
    try:
        if error or not code:
            raise ValueError(f"Sign-in was not completed: {error or 'no code'}")
        oauth.finish(state, code)
    except ValueError as exc:
        return HTMLResponse(f"<h2>{html.escape(str(exc))}</h2>", status_code=400)
    return HTMLResponse("<h2>Connected. You can close this window.</h2>")


@mcp_router.post("/api/mcp/test")
def test_server(body: ServerBody) -> dict:
    """Run the real MCP handshake and list the server's tools."""
    client = None
    try:
        client = MCPClient(
            create_mcp_transport(
                {
                    "url": body.serverUrl,
                    "headers": body.headers,
                    "token": body.token,
                }
            )
        )
        client.initialize()
        return {"ok": True, "tools": [tool.name for tool in client.list_tools()]}
    except Exception as exc:  # any transport or protocol failure is the result
        return {"ok": False, "error": str(exc)}
    finally:
        if client is not None:
            client.close()
