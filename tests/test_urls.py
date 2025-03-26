"""URL validation, canonicalization, and chat extraction."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest

from archiver.urls import InvalidUrlError, canonicalize_url, extract_urls


def test_canonicalize_lowercases_host_and_strips_tracking() -> None:
    raw = (
        "HTTPS://Example.COM:443/Path?utm_source=newsletter&b=2&a=1"
        "&fbclid=abc&gclid=xyz#section"
    )
    assert canonicalize_url(raw) == "https://example.com/Path?a=1&b=2"


def test_canonicalize_keeps_meaningful_query_parameters() -> None:
    canonical = canonicalize_url("https://example.com/search?q=read+later&page=2&utm_medium=email")
    parsed = urlsplit(canonical)
    assert parsed.hostname == "example.com"
    assert parse_qs(parsed.query) == {"q": ["read later"], "page": ["2"]}


def test_canonicalize_adds_root_path_and_drops_default_http_port() -> None:
    assert canonicalize_url("http://Example.com:80") == "http://example.com/"
    assert canonicalize_url("http://example.com:8080/a") == "http://example.com:8080/a"


def test_canonicalize_preserves_non_default_port_and_ipv6() -> None:
    assert canonicalize_url("https://[::1]:8443/x") == "https://[::1]:8443/x"


def test_canonicalize_sorts_repeated_parameters() -> None:
    canonical = canonicalize_url("https://example.com/a?z=2&a=3&a=1")
    assert parse_qs(urlsplit(canonical).query) == {"a": ["1", "3"], "z": ["2"]}


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "example.com/no-scheme",
        "ftp://example.com/file",
        "javascript:alert(1)",
        "https://",
        "https://user:password@example.com/a",
        "https://example.com/a b",
        "https://example.com/" + "a" * 2100,
    ],
)
def test_canonicalize_rejects_invalid_urls(raw: str) -> None:
    with pytest.raises(InvalidUrlError):
        canonicalize_url(raw)


def test_extract_urls_trims_chat_punctuation_and_deduplicates() -> None:
    text = (
        "Read https://example.com/a?x=1, and (https://example.org/b). "
        "Again https://example.com/a?x=1!"
    )
    assert extract_urls(text) == [
        "https://example.com/a?x=1",
        "https://example.org/b",
    ]


def test_extract_urls_respects_limit_and_ignores_plain_text() -> None:
    assert extract_urls("no links here") == []
    text = " ".join(f"https://example.com/{index}" for index in range(5))
    assert extract_urls(text, limit=2) == [
        "https://example.com/0",
        "https://example.com/1",
    ]


def test_extract_urls_keeps_balanced_parentheses() -> None:
    assert extract_urls("See https://en.wikipedia.org/wiki/Foo_(bar).") == [
        "https://en.wikipedia.org/wiki/Foo_(bar)"
    ]
