"""SSRF guard: private addresses, credentials, and DNS resolution policy."""

from __future__ import annotations

import pytest

from archiver.fetch import BlockedUrlError, SSRFGuard

PUBLIC_IP = "93.184.216.34"


async def public_resolver(_host: str) -> list[str]:
    return [PUBLIC_IP]


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/admin",
        "http://127.0.0.1:8080/",
        "http://10.1.2.3/",
        "http://192.168.1.10/",
        "http://169.254.169.254/latest/meta-data/",
        "http://172.16.0.5/",
        "http://224.0.0.1/",
        "http://[::1]/",
        "http://0.0.0.0/",
        "http://user:pass@example.com/",
        "ftp://example.com/file",
        "file:///etc/passwd",
        "https://example.local/",
        "https://printer.internal/",
    ],
)
async def test_guard_blocks_non_public_targets(url: str) -> None:
    guard = SSRFGuard(resolver=public_resolver)
    with pytest.raises(BlockedUrlError):
        await guard.validate(url)


async def test_guard_allows_public_literal_address() -> None:
    guard = SSRFGuard(resolver=public_resolver)
    await guard.validate("https://93.184.216.34/article")


async def test_guard_allows_public_hostname() -> None:
    guard = SSRFGuard(resolver=public_resolver)
    await guard.validate("https://example.com/article")


async def test_guard_blocks_hostname_resolving_to_private_address() -> None:
    async def resolver(_host: str) -> list[str]:
        return ["10.0.0.7"]

    guard = SSRFGuard(resolver=resolver)
    with pytest.raises(BlockedUrlError):
        await guard.validate("https://intranet.example.com/")


async def test_guard_blocks_mixed_public_and_private_resolution() -> None:
    async def resolver(_host: str) -> list[str]:
        return [PUBLIC_IP, "127.0.0.1"]

    guard = SSRFGuard(resolver=resolver)
    with pytest.raises(BlockedUrlError):
        await guard.validate("https://rebind.example.com/")


async def test_guard_blocks_empty_resolution() -> None:
    async def resolver(_host: str) -> list[str]:
        return []

    guard = SSRFGuard(resolver=resolver)
    with pytest.raises(BlockedUrlError):
        await guard.validate("https://missing.example.com/")
