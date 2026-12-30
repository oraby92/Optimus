"""Tests for SSRF redirect protection and response capping in bugbounty._probe."""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from ultron.server import bugbounty


def _make_mock_client_factory(handler, seen_urls: list[str] | None = None):
    """Build a drop-in httpx.Client replacement backed by MockTransport."""
    real_client = httpx.Client

    def _wrapped_handler(request: httpx.Request) -> httpx.Response:
        if seen_urls is not None:
            seen_urls.append(str(request.url))
        return handler(request)

    transport = httpx.MockTransport(_wrapped_handler)

    def _factory(**kwargs):
        return real_client(transport=transport, **kwargs)

    return _factory


def _fake_public_dns(host, port, *args, **kwargs):
    return [(2, 1, 6, "", ("93.184.216.34", 0))]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/v1/health",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]:8080/admin",
        "http://10.0.0.5/internal",
        "file:///etc/passwd",
        "ftp://example.com/resource",
        "gopher://127.0.0.1:6379/_INFO",
    ],
)
def test_probe_blocks_direct_private_metadata_and_bad_schemes(url):
    seen: list[str] = []
    factory = _make_mock_client_factory(
        lambda req: httpx.Response(200, text="should not be reached"),
        seen_urls=seen,
    )
    with patch("ultron.server.bugbounty.httpx.Client", side_effect=factory):
        result = bugbounty._probe(url)

    assert result is None
    assert seen == []


@pytest.mark.parametrize(
    "location",
    [
        "http://127.0.0.1:8000/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "file:///etc/passwd",
    ],
)
def test_probe_blocks_redirect_to_internal_or_disallowed_target(location):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "example.com":
            return httpx.Response(302, headers={"Location": location})
        return httpx.Response(200, text="<title>INTERNAL SECRET</title>")

    factory = _make_mock_client_factory(handler, seen_urls=seen)
    with (
        patch("ultron._rust_bridge.RUST_AVAILABLE", False),
        patch("ultron.security.ssrf.socket.getaddrinfo", side_effect=_fake_public_dns),
        patch("ultron.server.bugbounty.httpx.Client", side_effect=factory),
    ):
        result = bugbounty._probe("https://example.com/start")

    assert result is None
    assert seen == ["https://example.com/start"]


def test_probe_allows_public_url_and_relative_redirect():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(302, headers={"Location": "/home"})
        return httpx.Response(
            200,
            headers={"Server": "example-httpd", "Strict-Transport-Security": "max-age=31536000"},
            text="<html><head><title>Example Home</title></head><body>hi</body></html>",
        )

    factory = _make_mock_client_factory(handler, seen_urls=seen)
    with (
        patch("ultron._rust_bridge.RUST_AVAILABLE", False),
        patch("ultron.security.ssrf.socket.getaddrinfo", side_effect=_fake_public_dns),
        patch("ultron.server.bugbounty.httpx.Client", side_effect=factory),
    ):
        result = bugbounty._probe("https://example.com/")

    assert result is not None
    assert result["url"] == "https://example.com/home"
    assert result["status"] == 200
    assert result["title"] == "Example Home"
    assert result["server"] == "example-httpd"
    assert seen == ["https://example.com/", "https://example.com/home"]


def test_probe_stops_on_excessive_redirects():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        step = int(request.url.path.strip("/") or "0")
        return httpx.Response(302, headers={"Location": f"/{step + 1}"})

    factory = _make_mock_client_factory(handler, seen_urls=seen)
    with (
        patch("ultron._rust_bridge.RUST_AVAILABLE", False),
        patch("ultron.security.ssrf.socket.getaddrinfo", side_effect=_fake_public_dns),
        patch("ultron.server.bugbounty.httpx.Client", side_effect=factory),
    ):
        result = bugbounty._probe("https://example.com/0")

    assert result is None
    assert len(seen) == bugbounty._MAX_REDIRECTS + 1


def test_read_capped_truncates_stream_at_max_bytes():
    chunks_yielded = 0

    class _HugeStream(httpx.SyncByteStream):
        def __iter__(self):
            nonlocal chunks_yielded
            for _ in range(100):
                chunks_yielded += 1
                yield b"A" * 1024

    response = httpx.Response(200, stream=_HugeStream())
    data = bugbounty._read_capped(response, max_bytes=2500)

    assert len(data) == 2500
    # Should stop reading shortly after hitting the cap, not consume all 100 chunks.
    assert chunks_yielded == 3
