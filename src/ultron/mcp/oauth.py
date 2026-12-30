"""OAuth 2.1 for remote MCP servers (discovery, client registration, PKCE).

Runs entirely in the backend, so there is no browser CORS to fight and tokens
never reach the frontend. Tokens live in ``<config dir>/mcp_oauth.json``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode, urlsplit

import httpx

from ultron.core.paths import get_config_dir

logger = logging.getLogger(__name__)

_PENDING_TTL = 600
_pending: dict[str, dict[str, Any]] = {}
_lock = threading.RLock()


def _store_path() -> Path:
    return get_config_dir() / "mcp_oauth.json"


def _load() -> dict[str, Any]:
    try:
        return json.loads(_store_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data: dict[str, Any]) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    os.replace(tmp, path)


def _origin(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("MCP server URL must be an http(s) URL")
    return f"{parts.scheme}://{parts.netloc}"


def _get_json(url: str) -> Optional[dict[str, Any]]:
    try:
        response = httpx.get(url, headers={"Accept": "application/json"}, timeout=10)
        data = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def discover(server_url: str) -> dict[str, str]:
    """Find the authorization server of an MCP endpoint (RFC 9728 / RFC 8414)."""
    origin = _origin(server_url)
    path = urlsplit(server_url).path.rstrip("/")

    candidates = []
    try:
        probe = httpx.post(
            server_url,
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"Accept": "application/json, text/event-stream"},
            timeout=10,
        )
        match = re.search(
            r'resource_metadata="([^"]+)"', probe.headers.get("www-authenticate", "")
        )
        if match:
            candidates.append(match.group(1))
    except httpx.HTTPError as exc:
        raise ValueError(f"MCP server is not reachable: {exc}") from exc
    candidates += [
        f"{origin}/.well-known/oauth-protected-resource{path}",
        f"{origin}/.well-known/oauth-protected-resource",
    ]

    resource_meta = next((m for m in map(_get_json, candidates) if m), {})
    servers = resource_meta.get("authorization_servers") or [origin]
    issuer = str(servers[0]).rstrip("/")
    issuer_origin = _origin(issuer)
    issuer_path = urlsplit(issuer).path.rstrip("/")

    meta = (
        _get_json(
            f"{issuer_origin}/.well-known/oauth-authorization-server{issuer_path}"
        )
        or _get_json(f"{issuer}/.well-known/openid-configuration")
        or {}
    )
    return {
        "authorization_endpoint": meta.get("authorization_endpoint")
        or f"{issuer_origin}/authorize",
        "token_endpoint": meta.get("token_endpoint") or f"{issuer_origin}/token",
        "registration_endpoint": meta.get("registration_endpoint")
        or f"{issuer_origin}/register",
        "resource": resource_meta.get("resource") or server_url,
    }


def start(server_url: str, redirect_uri: str) -> str:
    """Register a client and return the URL the user has to open."""
    meta = discover(server_url)
    try:
        response = httpx.post(
            meta["registration_endpoint"],
            json={
                "client_name": "OpenUltron",
                "redirect_uris": [redirect_uri],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
            timeout=15,
        )
        response.raise_for_status()
        client = response.json()
        client_id = client["client_id"]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise ValueError(f"OAuth client registration failed: {exc}") from exc

    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    state = secrets.token_urlsafe(24)
    with _lock:
        now = time.time()
        for key in [
            k for k, v in _pending.items() if now - v["created"] > _PENDING_TTL
        ]:
            del _pending[key]
        _pending[state] = {
            "created": now,
            "server_url": server_url,
            "redirect_uri": redirect_uri,
            "verifier": verifier,
            "client_id": client_id,
            "client_secret": client.get("client_secret"),
            "token_endpoint": meta["token_endpoint"],
            "resource": meta["resource"],
        }

    separator = "&" if "?" in meta["authorization_endpoint"] else "?"
    return (
        meta["authorization_endpoint"]
        + separator
        + urlencode(
            {
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": state,
                "resource": meta["resource"],
            }
        )
    )


def _request_token(entry: dict[str, Any], grant: dict[str, str]) -> dict[str, Any]:
    form = {**grant, "client_id": entry["client_id"], "resource": entry["resource"]}
    if entry.get("client_secret"):
        form["client_secret"] = entry["client_secret"]
    try:
        response = httpx.post(entry["token_endpoint"], data=form, timeout=15)
        response.raise_for_status()
        token = response.json()
        access = token["access_token"]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise ValueError(f"OAuth token request failed: {exc}") from exc
    return {
        "access_token": access,
        "refresh_token": token.get("refresh_token") or entry.get("refresh_token"),
        "expires_at": time.time() + float(token.get("expires_in") or 3600),
        "client_id": entry["client_id"],
        "client_secret": entry.get("client_secret"),
        "token_endpoint": entry["token_endpoint"],
        "resource": entry["resource"],
    }


def finish(state: str, code: str) -> None:
    """Exchange the authorization code from the callback and store the token."""
    with _lock:
        entry = _pending.pop(state, None)
    if not entry or time.time() - entry["created"] > _PENDING_TTL:
        raise ValueError("Unknown or expired sign-in. Please start again.")
    token = _request_token(
        entry,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": entry["redirect_uri"],
            "code_verifier": entry["verifier"],
        },
    )
    with _lock:
        data = _load()
        data[entry["server_url"]] = token
        _save(data)


def get_access_token(server_url: str) -> Optional[str]:
    """Return a valid access token for *server_url*, refreshing it if needed."""
    with _lock:
        data = _load()
        entry = data.get(server_url)
        if not entry:
            return None
        if time.time() < entry["expires_at"] - 60:
            return entry["access_token"]
        if not entry.get("refresh_token"):
            return None
        try:
            entry = _request_token(
                entry,
                {
                    "grant_type": "refresh_token",
                    "refresh_token": entry["refresh_token"],
                },
            )
        except ValueError as exc:
            logger.warning("%s", exc)
            return None
        data[server_url] = entry
        _save(data)
        return entry["access_token"]


def forget(server_url: str) -> None:
    with _lock:
        data = _load()
        if data.pop(server_url, None) is not None:
            _save(data)
