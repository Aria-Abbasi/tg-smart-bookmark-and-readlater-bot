"""SSRF-guarded HTTP fetching with size, redirect, and content-type limits."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from config import Settings

ALLOWED_CONTENT_TYPES = frozenset({"text/html", "application/xhtml+xml"})
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})


class FetchError(Exception):
    """Raised when a page cannot be fetched or fails an archival policy."""


class BlockedUrlError(FetchError):
    """Raised when a URL targets a non-public or credential-bearing host."""


@dataclass(frozen=True, slots=True)
class FetchResult:
    url: str
    final_url: str
    html: str
    content_type: str
    status_code: int
    byte_size: int
    redirects: int


def _ip_is_public(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return not (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
        or not address.is_global
    )


class SSRFGuard:
    """Reject loopback, private, link-local, and otherwise non-public targets."""

    def __init__(self, resolver=None, timeout: float = 5.0) -> None:
        self._resolver = resolver or self._default_resolve
        self._timeout = timeout

    async def _default_resolve(self, host: str) -> list[str]:
        try:
            infos = await asyncio.wait_for(
                asyncio.to_thread(socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM),
                timeout=self._timeout,
            )
        except (OSError, TimeoutError) as exc:
            raise BlockedUrlError("The host could not be resolved") from exc
        return sorted({str(info[4][0]) for info in infos})

    async def validate(self, url: str) -> None:
        if not isinstance(url, str) or len(url) > 2048:
            raise BlockedUrlError("URL is not a valid web address")
        try:
            parts = urlsplit(url)
        except ValueError as exc:
            raise BlockedUrlError("URL is not a valid web address") from exc
        if parts.scheme.lower() not in {"http", "https"}:
            raise BlockedUrlError("Only http and https URLs can be archived")
        if parts.username or parts.password:
            raise BlockedUrlError("URLs with embedded credentials are not allowed")
        host = (parts.hostname or "").strip().rstrip(".").lower()
        if not host:
            raise BlockedUrlError("URL has no host")
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".home.arpa")):
            raise BlockedUrlError("Local and internal hosts are not allowed")
        try:
            port = parts.port
        except ValueError as exc:
            raise BlockedUrlError("URL has an invalid port") from exc
        if port is not None and not 1 <= port <= 65_535:
            raise BlockedUrlError("URL has an invalid port")

        addresses: list[str]
        try:
            addresses = [str(ipaddress.ip_address(host))]
        except ValueError:
            addresses = await self._resolver(host)
        if not addresses:
            raise BlockedUrlError("The host did not resolve to a public address")
        if any(not _ip_is_public(address) for address in addresses):
            raise BlockedUrlError("The host resolves to a private or non-public address")


class Fetcher:
    """Fetch article HTML through a bounded, injectable HTTP client."""

    def __init__(
        self,
        settings: Settings,
        guard: SSRFGuard | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        client_factory=None,
    ) -> None:
        self._settings = settings
        self._guard = guard or SSRFGuard(timeout=min(settings.fetch_timeout_seconds, 10.0))
        self._transport = transport
        self._client_factory = client_factory or self._build_client
        self._semaphore = asyncio.Semaphore(settings.fetch_concurrency)

    def _build_client(self) -> httpx.AsyncClient:
        kwargs: dict[str, object] = {
            "timeout": httpx.Timeout(self._settings.fetch_timeout_seconds),
            "follow_redirects": False,
            "headers": {
                "User-Agent": self._settings.user_agent,
                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
            },
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def fetch(self, url: str) -> FetchResult:
        async with self._semaphore:
            return await self._fetch_with_client(url)

    async def _fetch_with_client(self, url: str) -> FetchResult:
        client = self._client_factory()
        async with client:
            current = url
            redirects = 0
            while True:
                await self._guard.validate(current)
                try:
                    async with client.stream("GET", current) as response:
                        if response.status_code in REDIRECT_CODES and response.headers.get("location"):
                            if redirects >= self._settings.fetch_max_redirects:
                                raise FetchError("The page redirected too many times")
                            redirects += 1
                            current = urljoin(current, response.headers["location"])
                            continue
                        if not 200 <= response.status_code < 300:
                            raise FetchError(f"The site returned HTTP {response.status_code}")
                        media_type = (
                            response.headers.get("content-type", "").split(";")[0].strip().lower()
                        )
                        if media_type not in ALLOWED_CONTENT_TYPES:
                            raise FetchError("The link does not point to an HTML article")
                        declared = response.headers.get("content-length")
                        if declared and declared.isdigit() and int(declared) > self._settings.fetch_max_bytes:
                            raise FetchError("The page is larger than the archive size limit")
                        buffer = bytearray()
                        async for chunk in response.aiter_bytes():
                            buffer.extend(chunk)
                            if len(buffer) > self._settings.fetch_max_bytes:
                                raise FetchError("The page is larger than the archive size limit")
                        charset = response.charset_encoding or "utf-8"
                        try:
                            html = bytes(buffer).decode(charset, errors="replace")
                        except LookupError:
                            html = bytes(buffer).decode("utf-8", errors="replace")
                        return FetchResult(
                            url=url,
                            final_url=current,
                            html=html,
                            content_type=media_type,
                            status_code=response.status_code,
                            byte_size=len(buffer),
                            redirects=redirects,
                        )
                except FetchError:
                    raise
                except (httpx.HTTPError, OSError, TimeoutError) as exc:
                    raise FetchError("The page could not be downloaded") from exc
