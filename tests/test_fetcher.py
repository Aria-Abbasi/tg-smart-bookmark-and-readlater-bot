"""HTTP fetcher policy: redirects, size, content type, and failures."""

from __future__ import annotations

import httpx
import pytest

from archiver.fetch import BlockedUrlError, Fetcher, FetchError, SSRFGuard
from config import Settings


async def public_resolver(_host: str) -> list[str]:
    return ["93.184.216.34"]


def build_fetcher(settings: Settings, handler) -> Fetcher:
    return Fetcher(
        settings,
        guard=SSRFGuard(resolver=public_resolver),
        transport=httpx.MockTransport(handler),
    )


async def test_fetch_returns_decoded_html(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["user-agent"].startswith("TelegramReadLaterBot")
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=iso-8859-1"},
            content="<html><body><p>café</p></body></html>".encode("latin-1"),
            request=request,
        )

    result = await build_fetcher(settings, handler).fetch("https://example.com/a")
    assert result.status_code == 200
    assert "café" in result.html
    assert result.final_url == "https://example.com/a"
    assert result.byte_size > 0


async def test_fetch_follows_relative_redirect(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "/final"}, request=request)
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text="<html><body>final</body></html>",
            request=request,
        )

    result = await build_fetcher(settings, handler).fetch("https://example.com/start")
    assert result.final_url == "https://example.com/final"
    assert result.redirects == 1


async def test_fetch_rejects_too_many_redirects(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "/again"}, request=request)

    with pytest.raises(FetchError):
        await build_fetcher(settings, handler).fetch("https://example.com/start")


async def test_fetch_rejects_non_html_content(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "application/pdf"},
            content=b"%PDF-1.4",
            request=request,
        )

    with pytest.raises(FetchError):
        await build_fetcher(settings, handler).fetch("https://example.com/file.pdf")


async def test_fetch_rejects_error_status(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable", request=request)

    with pytest.raises(FetchError):
        await build_fetcher(settings, handler).fetch("https://example.com/a")


async def test_fetch_enforces_streamed_size_cap(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"x" * (settings.fetch_max_bytes + 10),
            request=request,
        )

    with pytest.raises(FetchError):
        await build_fetcher(settings, handler).fetch("https://example.com/huge")


async def test_fetch_enforces_declared_content_length(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "content-type": "text/html",
                "content-length": str(settings.fetch_max_bytes + 1),
            },
            content=b"small",
            request=request,
        )

    with pytest.raises(FetchError):
        await build_fetcher(settings, handler).fetch("https://example.com/huge")


async def test_fetch_blocks_redirect_to_private_address(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"}, request=request)

    with pytest.raises(BlockedUrlError):
        await build_fetcher(settings, handler).fetch("https://example.com/start")


async def test_fetch_wraps_network_errors(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    with pytest.raises(FetchError):
        await build_fetcher(settings, handler).fetch("https://example.com/a")


async def test_fetch_checks_every_redirect_host(settings: Settings) -> None:
    seen: list[str] = []

    async def resolver(host: str) -> list[str]:
        seen.append(host)
        return ["93.184.216.34"]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(
                301,
                headers={"location": "https://second.example.org/final"},
                request=request,
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text="<html><body>ok</body></html>",
            request=request,
        )

    fetcher = Fetcher(
        settings,
        guard=SSRFGuard(resolver=resolver),
        transport=httpx.MockTransport(handler),
    )
    result = await fetcher.fetch("https://first.example.com/start")
    assert result.final_url == "https://second.example.org/final"
    assert seen == ["first.example.com", "second.example.org"]
