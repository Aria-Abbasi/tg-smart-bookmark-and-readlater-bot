"""HMAC-signed reader links and constant-time token comparison."""

from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime

from time_utils import coerce_utc, utc_now

TOKEN_VERSION = "v1"
MIN_SECRET_LENGTH = 16
SIGNATURE_BYTES = 18


class TokenError(Exception):
    """Base class for reader-token failures."""


class InvalidToken(TokenError):
    """Raised when a token is malformed or its signature does not match."""


class ExpiredToken(TokenError):
    """Raised when a correctly signed token has expired."""


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def constant_time_equals(expected: str | None, provided: str | None) -> bool:
    if not expected or not provided:
        return False
    return hmac.compare_digest(
        hashlib.sha256(expected.encode("utf-8")).digest(),
        hashlib.sha256(provided.encode("utf-8")).digest(),
    )


@dataclass(frozen=True, slots=True)
class ReaderToken:
    bookmark_id: int
    user_id: int
    expires_at: datetime


class LinkSigner:
    """Issue and verify per-bookmark reader links with expiring HMAC signatures."""

    def __init__(self, secret: str, ttl_seconds: int = 604_800) -> None:
        if not secret or len(secret) < MIN_SECRET_LENGTH:
            raise ValueError(f"Link signing secret must be at least {MIN_SECRET_LENGTH} characters")
        if ttl_seconds < 60:
            raise ValueError("Reader token lifetime must be at least 60 seconds")
        self._secret = secret.encode("utf-8")
        self.ttl_seconds = int(ttl_seconds)

    def _signature(self, payload: bytes) -> bytes:
        return hmac.new(self._secret, payload, hashlib.sha256).digest()[:SIGNATURE_BYTES]

    def issue(self, bookmark_id: int, user_id: int, now: datetime | None = None) -> str:
        if bookmark_id <= 0 or user_id <= 0:
            raise ValueError("Bookmark and user ids must be positive")
        expires = int(coerce_utc(now or utc_now()).timestamp()) + self.ttl_seconds
        payload = f"{TOKEN_VERSION}:{int(bookmark_id)}:{int(user_id)}:{expires}".encode("ascii")
        return f"{_encode(payload)}.{_encode(self._signature(payload))}"

    def verify(self, token: str | None, now: datetime | None = None) -> ReaderToken:
        if not token or not isinstance(token, str):
            raise InvalidToken("Reader token is missing")
        parts = token.split(".")
        if len(parts) != 2:
            raise InvalidToken("Reader token is malformed")
        try:
            payload = _decode(parts[0])
            signature = _decode(parts[1])
        except (ValueError, TypeError) as exc:
            raise InvalidToken("Reader token is malformed") from exc
        if not hmac.compare_digest(signature, self._signature(payload)):
            raise InvalidToken("Reader token signature is invalid")
        try:
            version, bookmark_raw, user_raw, expires_raw = payload.decode("ascii").split(":")
        except (UnicodeDecodeError, ValueError) as exc:
            raise InvalidToken("Reader token payload is invalid") from exc
        if version != TOKEN_VERSION:
            raise InvalidToken("Reader token version is unsupported")
        try:
            bookmark_id = int(bookmark_raw)
            user_id = int(user_raw)
            expires = int(expires_raw)
        except ValueError as exc:
            raise InvalidToken("Reader token payload is invalid") from exc
        if bookmark_id <= 0 or user_id <= 0:
            raise InvalidToken("Reader token payload is invalid")
        current = int(coerce_utc(now or utc_now()).timestamp())
        if current >= expires:
            raise ExpiredToken("Reader link has expired")
        return ReaderToken(
            bookmark_id=bookmark_id,
            user_id=user_id,
            expires_at=datetime.fromtimestamp(expires, tz=coerce_utc(utc_now()).tzinfo),
        )

    def build_url(
        self,
        base_url: str,
        bookmark_id: int,
        user_id: int,
        now: datetime | None = None,
    ) -> str:
        token = self.issue(bookmark_id, user_id, now=now)
        return f"{base_url.rstrip('/')}/b/{token}"
