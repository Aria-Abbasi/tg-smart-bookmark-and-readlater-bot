"""Domain models and row mapping helpers for the persistence layer."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from time_utils import parse_iso, to_iso, utc_now

BOOKMARK_STATUSES = frozenset({"pending", "archived", "failed"})


def _tags_from_json(raw: str | None) -> Sequence[str]:
    if not raw:
        return ()
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return ()
    if not isinstance(parsed, list):
        return ()
    return tuple(str(item) for item in parsed if isinstance(item, str) and item)


@dataclass(frozen=True, slots=True)
class User:
    user_id: int
    username: str | None
    first_name: str | None
    created_at: datetime
    digest_enabled: bool

    @classmethod
    def from_row(cls, row: Any) -> User:
        return cls(
            user_id=int(row["user_id"]),
            username=row["username"],
            first_name=row["first_name"],
            created_at=parse_iso(row["created_at"]) or utc_now(),
            digest_enabled=bool(row["digest_enabled"]),
        )


@dataclass(frozen=True, slots=True)
class Bookmark:
    id: int
    user_id: int
    url: str
    canonical_url: str
    title: str | None
    author: str | None
    site: str | None
    published_at: str | None
    saved_at: datetime
    read_at: datetime | None
    archived_at: datetime | None
    reading_minutes: int | None
    word_count: int | None
    excerpt: str | None
    tags: Sequence[str]
    content_md: str | None
    content_html: str | None
    status: str
    content_hash: str | None
    failure_reason: str | None
    last_digested_at: datetime | None
    updated_at: datetime

    @property
    def is_read(self) -> bool:
        return self.read_at is not None

    @property
    def is_failed(self) -> bool:
        return self.status == "failed"

    @property
    def display_title(self) -> str:
        return self.title or self.canonical_url

    @classmethod
    def from_row(cls, row: Any) -> Bookmark:
        return cls(
            id=int(row["id"]),
            user_id=int(row["user_id"]),
            url=row["url"],
            canonical_url=row["canonical_url"],
            title=row["title"],
            author=row["author"],
            site=row["site"],
            published_at=row["published_at"],
            saved_at=parse_iso(row["saved_at"]) or utc_now(),
            read_at=parse_iso(row["read_at"]),
            archived_at=parse_iso(row["archived_at"]),
            reading_minutes=row["reading_minutes"],
            word_count=row["word_count"],
            excerpt=row["excerpt"],
            tags=_tags_from_json(row["tags"]),
            content_md=row["content_md"],
            content_html=row["content_html"],
            status=row["status"],
            content_hash=row["content_hash"],
            failure_reason=row["failure_reason"],
            last_digested_at=parse_iso(row["last_digested_at"]),
            updated_at=parse_iso(row["updated_at"]) or utc_now(),
        )

    def as_summary(self) -> dict[str, object]:
        return {
            "id": self.id,
            "url": self.url,
            "canonical_url": self.canonical_url,
            "title": self.display_title,
            "author": self.author,
            "site": self.site,
            "published_at": self.published_at,
            "saved_at": to_iso(self.saved_at),
            "read_at": to_iso(self.read_at),
            "reading_minutes": self.reading_minutes,
            "word_count": self.word_count,
            "tags": list(self.tags),
            "status": self.status,
            "excerpt": self.excerpt,
            "failure_reason": self.failure_reason,
        }


@dataclass(frozen=True, slots=True)
class SearchHit:
    bookmark: Bookmark
    rank: float
    snippet: str


@dataclass(frozen=True, slots=True)
class TagCount:
    name: str
    slug: str
    count: int


@dataclass(frozen=True, slots=True)
class Highlight:
    id: int
    bookmark_id: int
    user_id: int
    quote: str
    start_offset: int
    end_offset: int
    note: str | None
    created_at: datetime

    @classmethod
    def from_row(cls, row: Any) -> Highlight:
        return cls(
            id=int(row["id"]),
            bookmark_id=int(row["bookmark_id"]),
            user_id=int(row["user_id"]),
            quote=row["quote"],
            start_offset=int(row["start_offset"]),
            end_offset=int(row["end_offset"]),
            note=row["note"],
            created_at=parse_iso(row["created_at"]) or utc_now(),
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "bookmark_id": self.bookmark_id,
            "quote": self.quote,
            "start_offset": self.start_offset,
            "end_offset": self.end_offset,
            "note": self.note,
            "created_at": to_iso(self.created_at),
        }


@dataclass(frozen=True, slots=True)
class Stats:
    total: int
    unread: int
    read: int
    failed: int
    total_words: int
    total_minutes: int
    top_tags: Sequence[TagCount]
