"""Signed reader tokens and constant-time comparisons."""

from __future__ import annotations

from datetime import timedelta

import pytest

from time_utils import utc_now
from web.security import (
    ExpiredToken,
    InvalidToken,
    LinkSigner,
    constant_time_equals,
)


def test_signed_token_roundtrip() -> None:
    signer = LinkSigner("unit-test-secret-0123456789", ttl_seconds=3600)
    token = signer.issue(12, 34)
    payload = signer.verify(token)
    assert payload.bookmark_id == 12
    assert payload.user_id == 34
    assert payload.expires_at > utc_now()


def test_signed_token_expires() -> None:
    signer = LinkSigner("unit-test-secret-0123456789", ttl_seconds=60)
    token = signer.issue(1, 2, now=utc_now() - timedelta(seconds=120))
    with pytest.raises(ExpiredToken):
        signer.verify(token)


@pytest.mark.parametrize("token", ["", "garbage", "a.b.c", "!!!.???"])
def test_malformed_tokens_are_rejected(token: str) -> None:
    signer = LinkSigner("unit-test-secret-0123456789")
    with pytest.raises(InvalidToken):
        signer.verify(token)


def test_tampered_payload_is_rejected() -> None:
    signer = LinkSigner("unit-test-secret-0123456789")
    token = signer.issue(1, 2)
    payload, signature = token.split(".")
    tampered = payload[:-2] + ("AA" if payload[-2:] != "AA" else "BB") + "." + signature
    with pytest.raises((InvalidToken, ExpiredToken)):
        signer.verify(tampered)


def test_wrong_secret_is_rejected() -> None:
    first = LinkSigner("unit-test-secret-0123456789")
    second = LinkSigner("different-secret-9876543210")
    with pytest.raises(InvalidToken):
        second.verify(first.issue(1, 2))


def test_short_secret_and_invalid_ids_are_rejected() -> None:
    with pytest.raises(ValueError):
        LinkSigner("short")
    signer = LinkSigner("unit-test-secret-0123456789")
    with pytest.raises(ValueError):
        signer.issue(0, 1)
    with pytest.raises(ValueError):
        signer.issue(1, 0)


def test_build_url_contains_encoded_token() -> None:
    signer = LinkSigner("unit-test-secret-0123456789")
    url = signer.build_url("https://reader.example/", 4, 5)
    assert url.startswith("https://reader.example/b/")
    assert signer.verify(url.rsplit("/", 1)[-1]).bookmark_id == 4


def test_constant_time_equals() -> None:
    assert constant_time_equals("abc", "abc") is True
    assert constant_time_equals("abc", "abd") is False
    assert constant_time_equals(None, "abc") is False
    assert constant_time_equals("", "") is False
