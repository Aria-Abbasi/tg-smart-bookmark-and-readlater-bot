"""URL validation, canonicalization, and extraction from chat messages."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

URL_PATTERN = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
TRAILING_PUNCTUATION = ".,;:!?"
MATCHING_CLOSERS = {")": "(", "]": "[", "}": "{"}
TRACKING_PREFIXES = ("utm_", "pk_", "mtm_", "piwik_", "hsa_", "vero_", "oly_", "at_")
TRACKING_PARAMS = frozenset(
    {
        "fbclid",
        "gclid",
        "dclid",
        "gbraid",
        "wbraid",
        "msclkid",
        "yclid",
        "igshid",
        "mc_cid",
        "mc_eid",
        "_hsenc",
        "_hsmi",
        "hsctatracking",
        "ref_src",
        "ref_url",
        "spm",
        "scm",
        "mkt_tok",
        "trk",
        "trkcampaign",
        "cmpid",
        "ncid",
        "sr_share",
    }
)


class InvalidUrlError(ValueError):
    """Raised when a shared string is not a safe, fetchable web URL."""


def _is_tracking_param(name: str) -> bool:
    lowered = name.strip().lower()
    return lowered in TRACKING_PARAMS or lowered.startswith(TRACKING_PREFIXES)


def _strip_trailing_punctuation(candidate: str) -> str:
    value = candidate
    while value and value[-1] in TRAILING_PUNCTUATION:
        value = value[:-1]
    while value and value[-1] in MATCHING_CLOSERS:
        closer = value[-1]
        opener = MATCHING_CLOSERS[closer]
        if value.count(opener) >= value.count(closer):
            break
        value = value[:-1]
    return value


def extract_urls(text: str, limit: int = 5) -> list[str]:
    """Return unique http(s) URLs in first-seen order, trimmed of chat punctuation."""
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for match in URL_PATTERN.finditer(text):
        candidate = _strip_trailing_punctuation(match.group(0))
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        found.append(candidate)
        if len(found) >= limit:
            break
    return found


def canonicalize_url(raw_url: str) -> str:
    """Validate an http(s) URL and strip fragments, credentials, and tracking noise.

    The returned URL is deterministic: lowercase scheme/host, no default port,
    sorted query parameters, and no tracking parameters. Paths are preserved.
    """
    if not isinstance(raw_url, str):
        raise InvalidUrlError("URL must be text")
    candidate = raw_url.strip()
    if not candidate:
        raise InvalidUrlError("URL is empty")
    if len(candidate) > 2048:
        raise InvalidUrlError("URL is longer than 2048 characters")
    if any(character.isspace() or ord(character) < 32 for character in candidate):
        raise InvalidUrlError("URL contains whitespace or control characters")
    try:
        parts = urlsplit(candidate)
    except ValueError as exc:
        raise InvalidUrlError("URL could not be parsed") from exc
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise InvalidUrlError("Only http and https URLs are supported")
    if parts.username or parts.password:
        raise InvalidUrlError("URLs with embedded credentials are not allowed")
    try:
        host = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise InvalidUrlError("URL contains an invalid port") from exc
    if not host:
        raise InvalidUrlError("URL is missing a host")
    try:
        host = host.encode("idna").decode("ascii").lower().rstrip(".")
    except UnicodeError as exc:
        raise InvalidUrlError("URL host is not a valid domain") from exc
    if not host or len(host) > 253 or ".." in host:
        raise InvalidUrlError("URL host is not a valid domain")
    netloc = f"[{host}]" if ":" in host else host
    if port is not None and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{netloc}:{port}"
    path = parts.path or "/"
    if not path.startswith("/"):
        path = f"/{path}"
    query_items = [
        (name, value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
        if not _is_tracking_param(name)
    ]
    query_items.sort(key=lambda item: (item[0], item[1]))
    query = urlencode(query_items)
    return urlunsplit((scheme, netloc, path, query, ""))
