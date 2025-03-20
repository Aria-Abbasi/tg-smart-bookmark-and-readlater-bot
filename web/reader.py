"""Reader-page view models built from stored bookmark snapshots."""

from __future__ import annotations

from typing import Any

from archiver.sanitizer import sanitize_html
from db.models import Bookmark, Highlight, SearchHit
from time_utils import human_date, parse_iso


def safe_content(bookmark: Bookmark) -> str:
    return sanitize_html(bookmark.content_html or "", base_url=bookmark.canonical_url)


def bookmark_summary(bookmark: Bookmark) -> dict[str, Any]:
    return bookmark.as_summary()


def search_hit_payload(hit: SearchHit) -> dict[str, Any]:
    payload = hit.bookmark.as_summary()
    payload["rank"] = hit.rank
    payload["snippet"] = hit.snippet
    return payload


def highlight_payload(highlight: Highlight) -> dict[str, Any]:
    return highlight.as_dict()


def build_reader_context(
    bookmark: Bookmark,
    highlights: list[Highlight],
    *,
    auth_mode: str,
    auth_token: str,
) -> dict[str, Any]:
    published = parse_iso(bookmark.published_at)
    return {
        "bookmark": bookmark,
        "title": bookmark.display_title,
        "content_html": safe_content(bookmark),
        "site": bookmark.site or bookmark.canonical_url,
        "author": bookmark.author,
        "published_date": human_date(published, fallback=""),
        "saved_date": human_date(bookmark.saved_at),
        "reading_minutes": bookmark.reading_minutes or 1,
        "word_count": bookmark.word_count or 0,
        "tags": bookmark.tags,
        "highlights": highlights,
        "auth_mode": auth_mode,
        "auth_token": auth_token,
    }
