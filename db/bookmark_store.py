"""Bookmark, tag, digest, search, and highlight persistence."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from archiver.tagger import normalize_tag
from db.database import Database
from db.models import Bookmark, Highlight, SearchHit, Stats, TagCount
from time_utils import to_iso, utc_now

if TYPE_CHECKING:
    from archiver.extractor import Article

MAX_TAGS_PER_BOOKMARK = 8
MAX_QUOTE_CHARS = 2_000
MAX_HIGHLIGHT_SPAN = 5_000
MAX_NOTE_CHARS = 500
DIGEST_COOLDOWN_DAYS = 14
DEFERRED_FAILURE_REASON = "Archiving was interrupted. Use Retry to archive again."
QUERY_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "near",
        "not",
        "of",
        "on",
        "or",
        "that",
        "the",
        "these",
        "this",
        "those",
        "to",
        "was",
        "what",
        "when",
        "where",
        "which",
        "with",
    }
)


class BookmarkNotFoundError(LookupError):
    """Raised when a bookmark does not exist for the requesting user."""


def build_fts_query(raw_query: str) -> str | None:
    """Turn arbitrary user text into a safe FTS5 AND query with prefix matching."""
    if not raw_query:
        return None
    tokens = re.findall(r"[^\W_]+", raw_query, flags=re.UNICODE)
    tokens = [
        token
        for token in tokens
        if 1 <= len(token) <= 40 and token.lower() not in QUERY_STOPWORDS
    ][:8]
    if not tokens:
        return None
    return " AND ".join(f'"{token}"*' for token in tokens)


def _clamp(value: int, minimum: int, maximum: int) -> int:
    return max(minimum, min(maximum, value))


class BookmarkStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    def _from_row(self, row: Any) -> Bookmark:
        return Bookmark.from_row(row)

    async def create_pending(
        self,
        user_id: int,
        url: str,
        canonical_url: str,
        now: datetime | None = None,
    ) -> Bookmark:
        timestamp = to_iso(now or utc_now())
        try:
            async with self._db.transaction() as connection:
                cursor = await connection.execute(
                    """
                    INSERT INTO bookmarks
                        (user_id, url, canonical_url, saved_at, updated_at, status, tags, tags_search)
                    VALUES (?, ?, ?, ?, ?, 'pending', '[]', '')
                    """,
                    (user_id, url, canonical_url, timestamp, timestamp),
                )
                bookmark_id = int(cursor.lastrowid)
        except sqlite3.IntegrityError:
            existing = await self.find_by_canonical(user_id, canonical_url)
            if existing is None:
                raise
            return existing
        bookmark = await self.get(bookmark_id)
        if bookmark is None:
            raise BookmarkNotFoundError("Bookmark could not be created")
        return bookmark

    async def get(self, bookmark_id: int) -> Bookmark | None:
        row = await self._db.fetch_one("SELECT * FROM bookmarks WHERE id = ?", (bookmark_id,))
        return self._from_row(row) if row is not None else None

    async def get_for_user(self, bookmark_id: int, user_id: int) -> Bookmark | None:
        row = await self._db.fetch_one(
            "SELECT * FROM bookmarks WHERE id = ? AND user_id = ?",
            (bookmark_id, user_id),
        )
        return self._from_row(row) if row is not None else None

    async def find_by_canonical(self, user_id: int, canonical_url: str) -> Bookmark | None:
        row = await self._db.fetch_one(
            "SELECT * FROM bookmarks WHERE user_id = ? AND canonical_url = ?",
            (user_id, canonical_url),
        )
        return self._from_row(row) if row is not None else None

    async def apply_snapshot(
        self,
        bookmark_id: int,
        user_id: int,
        article: Article,
        now: datetime | None = None,
    ) -> Bookmark:
        timestamp = to_iso(now or utc_now())
        tags = [normalize_tag(tag) for tag in article.tags]
        tags = list(dict.fromkeys(tag for tag in tags if tag))[:MAX_TAGS_PER_BOOKMARK]
        async with self._db.transaction() as connection:
            cursor = await connection.execute(
                """
                UPDATE bookmarks SET
                    title = ?, author = ?, site = ?, published_at = ?,
                    archived_at = ?, reading_minutes = ?, word_count = ?, excerpt = ?,
                    tags = ?, tags_search = ?, content_md = ?, content_html = ?,
                    status = 'archived', content_hash = ?, failure_reason = NULL,
                    updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    article.title,
                    article.author,
                    article.site,
                    article.published_at,
                    timestamp,
                    article.reading_minutes,
                    article.word_count,
                    article.excerpt,
                    json.dumps(tags, ensure_ascii=False),
                    " ".join(tags),
                    article.content_md,
                    article.content_html,
                    article.content_hash,
                    timestamp,
                    bookmark_id,
                    user_id,
                ),
            )
            if cursor.rowcount != 1:
                raise BookmarkNotFoundError("Bookmark does not belong to this user")
            await self._sync_tags(connection, bookmark_id, user_id, tags)
        bookmark = await self.get_for_user(bookmark_id, user_id)
        if bookmark is None:
            raise BookmarkNotFoundError("Bookmark disappeared after update")
        return bookmark

    async def mark_failed(
        self,
        bookmark_id: int,
        user_id: int,
        reason: str,
        now: datetime | None = None,
    ) -> Bookmark:
        timestamp = to_iso(now or utc_now())
        async with self._db.transaction() as connection:
            cursor = await connection.execute(
                """
                UPDATE bookmarks
                SET status = 'failed', failure_reason = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (reason[:280], timestamp, bookmark_id, user_id),
            )
            if cursor.rowcount != 1:
                raise BookmarkNotFoundError("Bookmark does not belong to this user")
        bookmark = await self.get_for_user(bookmark_id, user_id)
        if bookmark is None:
            raise BookmarkNotFoundError("Bookmark disappeared after update")
        return bookmark

    async def mark_read(
        self,
        bookmark_id: int,
        user_id: int,
        read: bool = True,
        now: datetime | None = None,
    ) -> Bookmark | None:
        timestamp = to_iso(now or utc_now())
        async with self._db.transaction() as connection:
            cursor = await connection.execute(
                """
                UPDATE bookmarks SET read_at = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (timestamp if read else None, timestamp, bookmark_id, user_id),
            )
            if cursor.rowcount != 1:
                return None
        return await self.get_for_user(bookmark_id, user_id)

    async def delete(self, bookmark_id: int, user_id: int) -> bool:
        async with self._db.transaction() as connection:
            cursor = await connection.execute(
                "DELETE FROM bookmarks WHERE id = ? AND user_id = ?",
                (bookmark_id, user_id),
            )
            deleted = cursor.rowcount == 1
            await connection.execute(
                "DELETE FROM tags WHERE user_id = ? AND id NOT IN (SELECT tag_id FROM bookmark_tags)",
                (user_id,),
            )
        return deleted

    async def fail_stale_pending(self, now: datetime | None = None, older_than_minutes: int = 15) -> int:
        cutoff = to_iso((now or utc_now()) - timedelta(minutes=older_than_minutes))
        async with self._db.transaction() as connection:
            cursor = await connection.execute(
                """
                UPDATE bookmarks
                SET status = 'failed', failure_reason = ?, updated_at = ?
                WHERE status = 'pending' AND updated_at <= ?
                """,
                (DEFERRED_FAILURE_REASON, to_iso(now or utc_now()), cutoff),
            )
            return int(cursor.rowcount)

    def _scope_clause(self, scope: str, tag: str | None) -> tuple[str, list[Any]]:
        if scope == "unread":
            clause = "b.status = 'archived' AND b.read_at IS NULL"
        elif scope == "read":
            clause = "b.status = 'archived' AND b.read_at IS NOT NULL"
        elif scope == "all":
            clause = "b.status IN ('archived', 'failed')"
        else:
            raise ValueError(f"Unknown library scope: {scope}")
        params: list[Any] = []
        if tag:
            slug = normalize_tag(tag)
            if not slug:
                raise ValueError("Tag filter is empty")
            clause += (
                " AND EXISTS (SELECT 1 FROM bookmark_tags bt JOIN tags t ON t.id = bt.tag_id"
                " WHERE bt.bookmark_id = b.id AND t.user_id = b.user_id AND t.slug = ?)"
            )
            params.append(slug)
        return clause, params

    async def list_bookmarks(
        self,
        user_id: int,
        scope: str = "all",
        tag: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[Bookmark]:
        clause, params = self._scope_clause(scope, tag)
        limit = _clamp(int(limit), 1, 50)
        offset = max(int(offset), 0)
        rows = await self._db.fetch_all(
            f"""
            SELECT b.* FROM bookmarks b
            WHERE b.user_id = ? AND {clause}
            ORDER BY b.saved_at DESC, b.id DESC
            LIMIT ? OFFSET ?
            """,
            [user_id, *params, limit, offset],
        )
        return [self._from_row(row) for row in rows]

    async def count_bookmarks(self, user_id: int, scope: str = "all", tag: str | None = None) -> int:
        clause, params = self._scope_clause(scope, tag)
        row = await self._db.fetch_one(
            f"SELECT COUNT(*) AS total FROM bookmarks b WHERE b.user_id = ? AND {clause}",
            [user_id, *params],
        )
        return int(row["total"]) if row is not None else 0

    async def search(
        self,
        user_id: int,
        query: str,
        limit: int = 20,
        offset: int = 0,
        scope: str = "all",
    ) -> tuple[list[SearchHit], int]:
        fts_query = build_fts_query(query)
        if fts_query is None:
            return [], 0
        scope_clause = ""
        if scope == "unread":
            scope_clause = " AND b.read_at IS NULL"
        elif scope == "read":
            scope_clause = " AND b.read_at IS NOT NULL"
        elif scope != "all":
            raise ValueError(f"Unknown search scope: {scope}")
        limit = _clamp(int(limit), 1, 50)
        offset = max(int(offset), 0)
        count_row = await self._db.fetch_one(
            f"""
            SELECT COUNT(*) AS total
            FROM bookmarks_fts
            JOIN bookmarks b ON b.id = bookmarks_fts.rowid
            WHERE bookmarks_fts MATCH ? AND b.user_id = ? AND b.status = 'archived'
            {scope_clause}
            """,
            (fts_query, user_id),
        )
        total = int(count_row["total"]) if count_row is not None else 0
        rows = await self._db.fetch_all(
            f"""
            SELECT b.*,
                   bm25(bookmarks_fts) AS rank,
                   snippet(bookmarks_fts, 5, '<b>', '</b>', '…', 24) AS snippet
            FROM bookmarks_fts
            JOIN bookmarks b ON b.id = bookmarks_fts.rowid
            WHERE bookmarks_fts MATCH ? AND b.user_id = ? AND b.status = 'archived'
            {scope_clause}
            ORDER BY rank ASC, b.saved_at DESC
            LIMIT ? OFFSET ?
            """,
            (fts_query, user_id, limit, offset),
        )
        hits: list[SearchHit] = []
        for row in rows:
            bookmark = self._from_row(row)
            snippet = row["snippet"] or bookmark.excerpt or ""
            hits.append(SearchHit(bookmark=bookmark, rank=float(row["rank"] or 0.0), snippet=snippet))
        return hits, total

    async def list_tags(self, user_id: int, limit: int = 50) -> list[TagCount]:
        rows = await self._db.fetch_all(
            """
            SELECT t.name AS name, t.slug AS slug, COUNT(bt.bookmark_id) AS count
            FROM tags t
            JOIN bookmark_tags bt ON bt.tag_id = t.id
            JOIN bookmarks b ON b.id = bt.bookmark_id
            WHERE t.user_id = ? AND b.user_id = ?
            GROUP BY t.id, t.name, t.slug
            ORDER BY count DESC, t.name ASC
            LIMIT ?
            """,
            (user_id, user_id, _clamp(int(limit), 1, 100)),
        )
        return [
            TagCount(name=row["name"], slug=row["slug"], count=int(row["count"])) for row in rows
        ]

    async def _sync_tags(self, connection, bookmark_id: int, user_id: int, tags: list[str]) -> None:
        await connection.execute("DELETE FROM bookmark_tags WHERE bookmark_id = ?", (bookmark_id,))
        for tag in tags:
            slug = normalize_tag(tag)
            if not slug:
                continue
            await connection.execute(
                """
                INSERT INTO tags (user_id, name, slug) VALUES (?, ?, ?)
                ON CONFLICT(user_id, slug) DO UPDATE SET name = excluded.name
                """,
                (user_id, tag[:40], slug),
            )
            row = await (
                await connection.execute(
                    "SELECT id FROM tags WHERE user_id = ? AND slug = ?",
                    (user_id, slug),
                )
            ).fetchone()
            if row is not None:
                await connection.execute(
                    "INSERT OR IGNORE INTO bookmark_tags (bookmark_id, tag_id) VALUES (?, ?)",
                    (bookmark_id, int(row["id"])),
                )
        await connection.execute(
            "DELETE FROM tags WHERE user_id = ? AND id NOT IN (SELECT tag_id FROM bookmark_tags)",
            (user_id,),
        )

    async def _write_tags(
        self,
        bookmark_id: int,
        user_id: int,
        tags: list[str],
        now: datetime | None = None,
    ) -> Bookmark | None:
        normalized: list[str] = []
        for tag in tags:
            slug = normalize_tag(tag)
            if slug and slug not in normalized:
                normalized.append(slug)
        if len(normalized) > MAX_TAGS_PER_BOOKMARK:
            raise ValueError(f"A bookmark can have at most {MAX_TAGS_PER_BOOKMARK} tags")
        timestamp = to_iso(now or utc_now())
        async with self._db.transaction() as connection:
            row = await (
                await connection.execute(
                    "SELECT id FROM bookmarks WHERE id = ? AND user_id = ?",
                    (bookmark_id, user_id),
                )
            ).fetchone()
            if row is None:
                return None
            await connection.execute(
                """
                UPDATE bookmarks SET tags = ?, tags_search = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    json.dumps(normalized, ensure_ascii=False),
                    " ".join(normalized),
                    timestamp,
                    bookmark_id,
                    user_id,
                ),
            )
            await self._sync_tags(connection, bookmark_id, user_id, normalized)
        return await self.get_for_user(bookmark_id, user_id)

    async def set_tags(
        self,
        bookmark_id: int,
        user_id: int,
        tags: list[str],
        now: datetime | None = None,
    ) -> Bookmark | None:
        return await self._write_tags(bookmark_id, user_id, tags, now=now)

    async def add_tag(
        self,
        bookmark_id: int,
        user_id: int,
        tag: str,
        now: datetime | None = None,
    ) -> Bookmark | None:
        bookmark = await self.get_for_user(bookmark_id, user_id)
        if bookmark is None:
            return None
        merged = [*bookmark.tags, tag]
        return await self._write_tags(bookmark_id, user_id, list(dict.fromkeys(merged)), now=now)

    async def remove_tag(
        self,
        bookmark_id: int,
        user_id: int,
        tag: str,
        now: datetime | None = None,
    ) -> Bookmark | None:
        bookmark = await self.get_for_user(bookmark_id, user_id)
        if bookmark is None:
            return None
        slug = normalize_tag(tag)
        remaining = [existing for existing in bookmark.tags if existing != slug]
        return await self._write_tags(bookmark_id, user_id, remaining, now=now)

    async def toggle_tag(
        self,
        bookmark_id: int,
        user_id: int,
        tag: str,
        now: datetime | None = None,
    ) -> tuple[Bookmark | None, bool]:
        bookmark = await self.get_for_user(bookmark_id, user_id)
        if bookmark is None:
            return None, False
        slug = normalize_tag(tag)
        if not slug:
            return bookmark, False
        if slug in bookmark.tags:
            return await self.remove_tag(bookmark_id, user_id, slug, now=now), False
        return await self.add_tag(bookmark_id, user_id, slug, now=now), True

    async def stats(self, user_id: int) -> Stats:
        row = await self._db.fetch_one(
            """
            SELECT
                COUNT(*) AS total,
                COALESCE(
                    SUM(CASE WHEN status = 'archived' AND read_at IS NULL THEN 1 ELSE 0 END), 0
                ) AS unread,
                COALESCE(
                    SUM(CASE WHEN status = 'archived' AND read_at IS NOT NULL THEN 1 ELSE 0 END), 0
                ) AS read_count,
                COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed,
                COALESCE(SUM(word_count), 0) AS total_words,
                COALESCE(SUM(reading_minutes), 0) AS total_minutes
            FROM bookmarks
            WHERE user_id = ?
            """,
            (user_id,),
        )
        tags = await self.list_tags(user_id, limit=5)
        return Stats(
            total=int(row["total"]) if row is not None else 0,
            unread=int(row["unread"]) if row is not None else 0,
            read=int(row["read_count"]) if row is not None else 0,
            failed=int(row["failed"]) if row is not None else 0,
            total_words=int(row["total_words"]) if row is not None else 0,
            total_minutes=int(row["total_minutes"]) if row is not None else 0,
            top_tags=tuple(tags),
        )

    async def digest_candidates(
        self,
        user_id: int,
        now: datetime | None = None,
        limit: int = 3,
        cooldown_days: int = DIGEST_COOLDOWN_DAYS,
    ) -> list[Bookmark]:
        current = now or utc_now()
        cutoff = to_iso(current - timedelta(days=max(cooldown_days, 0)))
        limit = _clamp(int(limit), 1, 10)
        rows = await self._db.fetch_all(
            """
            SELECT * FROM bookmarks
            WHERE user_id = ?
              AND status = 'archived'
              AND read_at IS NULL
              AND (last_digested_at IS NULL OR last_digested_at <= ?)
            ORDER BY
                (julianday(?) - julianday(saved_at))
                + (30.0 * (220 - MIN(COALESCE(reading_minutes, 1), 220)) / 220.0) DESC,
                saved_at ASC,
                id ASC
            LIMIT ?
            """,
            (user_id, cutoff, to_iso(current), limit),
        )
        return [self._from_row(row) for row in rows]

    async def digest_exists(self, user_id: int, week_start: str) -> bool:
        row = await self._db.fetch_one(
            "SELECT 1 AS found FROM digests WHERE user_id = ? AND week_start = ?",
            (user_id, week_start),
        )
        return row is not None

    async def record_digest(
        self,
        user_id: int,
        week_start: str,
        bookmark_ids: list[int],
        now: datetime | None = None,
    ) -> bool:
        timestamp = to_iso(now or utc_now())
        async with self._db.transaction() as connection:
            cursor = await connection.execute(
                """
                INSERT OR IGNORE INTO digests (user_id, week_start, sent_at, bookmark_ids)
                VALUES (?, ?, ?, ?)
                """,
                (user_id, week_start, timestamp, json.dumps(bookmark_ids)),
            )
            if cursor.rowcount == 0:
                return False
            if bookmark_ids:
                placeholders = ",".join("?" for _ in bookmark_ids)
                await connection.execute(
                    f"UPDATE bookmarks SET last_digested_at = ? WHERE user_id = ? AND id IN ({placeholders})",
                    [timestamp, user_id, *bookmark_ids],
                )
        return True

    async def list_stale(
        self,
        now: datetime | None = None,
        older_than_days: int = 30,
        limit: int = 5,
        user_id: int | None = None,
    ) -> list[Bookmark]:
        cutoff = to_iso((now or utc_now()) - timedelta(days=max(older_than_days, 1)))
        params: list[Any] = [cutoff]
        clause = "status = 'archived' AND archived_at IS NOT NULL AND archived_at <= ?"
        if user_id is not None:
            clause += " AND user_id = ?"
            params.append(user_id)
        params.append(_clamp(int(limit), 1, 25))
        rows = await self._db.fetch_all(
            f"""
            SELECT * FROM bookmarks
            WHERE {clause}
            ORDER BY archived_at ASC
            LIMIT ?
            """,
            params,
        )
        return [self._from_row(row) for row in rows]

    async def add_highlight(
        self,
        bookmark_id: int,
        user_id: int,
        quote: str,
        start_offset: int,
        end_offset: int,
        note: str | None = None,
        now: datetime | None = None,
    ) -> Highlight:
        cleaned_quote = " ".join((quote or "").split())
        if not cleaned_quote:
            raise ValueError("Highlight text is required")
        if len(cleaned_quote) > MAX_QUOTE_CHARS:
            raise ValueError("Highlight text is too long")
        if start_offset < 0 or end_offset <= start_offset:
            raise ValueError("Highlight offsets are invalid")
        if end_offset - start_offset > MAX_HIGHLIGHT_SPAN:
            raise ValueError("Highlight selection is too large")
        cleaned_note = " ".join((note or "").split()) or None
        if cleaned_note and len(cleaned_note) > MAX_NOTE_CHARS:
            raise ValueError("Highlight note is too long")
        bookmark = await self.get_for_user(bookmark_id, user_id)
        if bookmark is None:
            raise BookmarkNotFoundError("Bookmark does not belong to this user")
        if bookmark.status != "archived":
            raise ValueError("Bookmark has no archived content")
        timestamp = to_iso(now or utc_now())
        async with self._db.transaction() as connection:
            cursor = await connection.execute(
                """
                INSERT INTO highlights
                    (bookmark_id, user_id, quote, start_offset, end_offset, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bookmark_id,
                    user_id,
                    cleaned_quote,
                    start_offset,
                    end_offset,
                    cleaned_note,
                    timestamp,
                ),
            )
            highlight_id = int(cursor.lastrowid)
        row = await self._db.fetch_one("SELECT * FROM highlights WHERE id = ?", (highlight_id,))
        if row is None:
            raise RuntimeError("Highlight could not be created")
        return Highlight.from_row(row)

    async def list_highlights(self, bookmark_id: int, user_id: int) -> list[Highlight]:
        rows = await self._db.fetch_all(
            """
            SELECT h.* FROM highlights h
            JOIN bookmarks b ON b.id = h.bookmark_id
            WHERE h.bookmark_id = ? AND h.user_id = ? AND b.user_id = ?
            ORDER BY h.start_offset ASC, h.id ASC
            """,
            (bookmark_id, user_id, user_id),
        )
        return [Highlight.from_row(row) for row in rows]

    async def count_highlights(self, bookmark_id: int, user_id: int) -> int:
        row = await self._db.fetch_one(
            "SELECT COUNT(*) AS total FROM highlights WHERE bookmark_id = ? AND user_id = ?",
            (bookmark_id, user_id),
        )
        return int(row["total"]) if row is not None else 0
