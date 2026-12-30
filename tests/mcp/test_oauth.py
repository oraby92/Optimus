"""OAuth flow against a fake authorization server."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.mcp import oauth
from ultron.server.auth_middleware import AuthMiddleware
from ultron.server.mcp_proxy import mcp_router

SERVER = "https://panel.example/mcp"


@pytest.fixture
def fake_server(monkeypatch, tmp_path):
    seen: list[dict] = []
    monkeypatch.setattr(oauth, "_store_path", lambda: tmp_path / "mcp_oauth.json")

    def post(url, **kwargs):
        request = httpx.Request("POST", url)
        if url == SERVER:
            return httpx.Response(401, request=request)
        if url.endswith("/register"):
            return httpx.Response(201, json={"client_id": "abc"}, request=request)
        seen.append(kwargs["data"])
        return httpx.Response(
            200,
            json={"access_token": "tok", "refresh_token": "ref", "expires_in": 1},
            request=request,
        )

    monkeypatch.setattr(oauth.httpx, "post", post)
    monkeypatch.setattr(
        oauth.httpx,
        "get",
        lambda url, **_: httpx.Response(404, request=httpx.Request("GET", url)),
    )
    return seen


def test_login_and_refresh(fake_server):
    app = FastAPI()
    app.include_router(mcp_router)
    app.add_middleware(AuthMiddleware, api_key="secret")
    client = TestClient(app)
    auth = {"Authorization": "Bearer secret"}

    started = client.post(
        "/api/mcp/oauth/start", json={"serverUrl": SERVER}, headers=auth
    ).json()
    query = parse_qs(urlsplit(started["authorizationUrl"]).query)
    assert query["client_id"] == ["abc"]
    assert query["code_challenge_method"] == ["S256"]

    # The browser redirect has no API key and must still get through.
    params = {"code": "xyz", "state": query["state"][0]}
    assert client.get("/mcp-oauth/callback", params=params).status_code == 200
    assert client.get("/mcp-oauth/callback", params=params).status_code == 400

    # Already expired (expires_in=1), so this goes through the refresh grant.
    assert oauth.get_access_token(SERVER) == "tok"
    assert [form["grant_type"] for form in fake_server] == [
        "authorization_code",
        "refresh_token",
    ]
