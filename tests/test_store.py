"""SQLite persistence: schema, bookmarks, tags, digests, highlights, stats."""

from __future__ import annotations

import sqlite3
from datetime import timedelta

import pytest

from db.bookmark_store import BookmarkNotFoundError, BookmarkStore
from db.database import Database
from db.user_store import UserStore
from time_utils import utc_now

USER_ID = 111
OTHER_USER = 222


async def test_database_uses_wal_foreign_keys_and_schema_version(database: Database) -> None:
    assert await database.journal_mode() == "wal"
    row = await database.fetch_one("PRAGMA foreign_keys")
    assert row is not None and int(row[0]) == 1
    version = await database.fetch_one("PRAGMA user_version")
    assert version is not None and int(version[0]) == 1


async def test_initialize_is_idempotent(database: Database) -> None:
    await database.initialize()
    await database.initialize()
    row = await database.fetch_one("SELECT name FROM sqlite_master WHERE name = 'bookmarks'")
    assert row is not None


async def test_foreign_key_rejects_bookmark_for_unknown_user(bookmarks: BookmarkStore) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        await bookmarks.create_pending(999, "https://example.com/x", "https://example.com/x")


async def test_snapshot_roundtrip_and_fts_index(
    users: UserStore,
    bookmarks: BookmarkStore,
    article_factory,
) -> None:
    await users.ensure_user(USER_ID, "ada", "Ada")
    article = article_factory(
        title="SQLite snapshots",
        content="A durable SQLite snapshot with searchable content.",
        tags=("database", "python"),
    )
    bookmark = await bookmarks.create_pending(
        USER_ID,
        "https://example.com/article?utm_source=x",
        "https://example.com/article",
    )
    assert bookmark.status == "pending"
    updated = await bookmarks.apply_snapshot(bookmark.id, USER_ID, article)
    assert updated.status == "archived"
    assert updated.title == "SQLite snapshots"
    assert updated.tags == ("database", "python")
    assert updated.word_count > 0
    assert updated.content_hash == article.content_hash
    hits, total = await bookmarks.search(USER_ID, "searchable")
    assert total == 1
    assert hits[0].bookmark.id == bookmark.id
    tags = await bookmarks.list_tags(USER_ID)
    assert {tag.slug for tag in tags} == {"database", "python"}


async def test_duplicate_canonical_url_per_user(users: UserStore, bookmarks: BookmarkStore) -> None:
    await users.ensure_user(USER_ID)
    await users.ensure_user(OTHER_USER)
    first = await bookmarks.create_pending(USER_ID, "https://example.com/a", "https://example.com/a")
    duplicate = await bookmarks.create_pending(
        USER_ID,
        "https://example.com/a?utm_source=duplicate",
        "https://example.com/a",
    )
    assert duplicate.id == first.id
    other = await bookmarks.create_pending(
        OTHER_USER,
        "https://example.com/a",
        "https://example.com/a",
    )
    assert other.id != first.id


async def test_list_bookmarks_scopes_and_pagination(
    users: UserStore,
    bookmarks: BookmarkStore,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    for index in range(7):
        await make_bookmark(title=f"Article {index}", saved_at=utc_now() + timedelta(minutes=index))
    assert await bookmarks.count_bookmarks(USER_ID, "all") == 7
    assert await bookmarks.count_bookmarks(USER_ID, "unread") == 7
    page_one = await bookmarks.list_bookmarks(USER_ID, "all", limit=4, offset=0)
    page_two = await bookmarks.list_bookmarks(USER_ID, "all", limit=4, offset=4)
    assert len(page_one) == 4
    assert len(page_two) == 3
    assert {item.id for item in page_one}.isdisjoint({item.id for item in page_two})
    await bookmarks.mark_read(page_one[0].id, USER_ID)
    assert await bookmarks.count_bookmarks(USER_ID, "unread") == 6
    assert await bookmarks.count_bookmarks(USER_ID, "read") == 1


async def test_mark_read_and_unread(users: UserStore, bookmarks: BookmarkStore, make_bookmark) -> None:
    await users.ensure_user(USER_ID)
    bookmark = await make_bookmark()
    updated = await bookmarks.mark_read(bookmark.id, USER_ID, read=True)
    assert updated is not None and updated.is_read
    updated = await bookmarks.mark_read(bookmark.id, USER_ID, read=False)
    assert updated is not None and not updated.is_read
    assert await bookmarks.mark_read(bookmark.id, OTHER_USER, read=True) is None


async def test_tag_toggle_filter_and_cleanup(
    users: UserStore,
    bookmarks: BookmarkStore,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    first = await make_bookmark(tags=("python", "data"))
    second = await make_bookmark(tags=("python", "security"))
    tagged = await bookmarks.toggle_tag(first.id, USER_ID, "Reading List")
    assert tagged[0] is not None
    assert "reading-list" in tagged[0].tags
    assert tagged[1] is True
    toggled_off, added = await bookmarks.toggle_tag(first.id, USER_ID, "reading-list")
    assert toggled_off is not None and "reading-list" not in toggled_off.tags
    assert added is False
    filtered = await bookmarks.list_bookmarks(USER_ID, "all", tag="python")
    assert {item.id for item in filtered} == {first.id, second.id}
    assert await bookmarks.count_bookmarks(USER_ID, "all", tag="python") == 2
    tags = await bookmarks.list_tags(USER_ID)
    assert [tag.slug for tag in tags].count("python") == 1
    await bookmarks.delete(second.id, USER_ID)
    remaining = {tag.slug for tag in await bookmarks.list_tags(USER_ID)}
    assert "security" not in remaining
    assert "python" in remaining


async def test_delete_cascades_highlights_and_fts(
    users: UserStore,
    bookmarks: BookmarkStore,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    bookmark = await make_bookmark(title="Delete me", content="needle unique content")
    await bookmarks.add_highlight(bookmark.id, USER_ID, "needle", 0, 6)
    assert await bookmarks.delete(bookmark.id, USER_ID) is True
    assert await bookmarks.get_for_user(bookmark.id, USER_ID) is None
    assert await bookmarks.count_highlights(bookmark.id, USER_ID) == 0
    hits, total = await bookmarks.search(USER_ID, "needle")
    assert total == 0 and hits == []
    assert await bookmarks.delete(bookmark.id, USER_ID) is False


async def test_failed_snapshot_and_stale_pending_cleanup(
    users: UserStore,
    bookmarks: BookmarkStore,
) -> None:
    await users.ensure_user(USER_ID)
    old = utc_now() - timedelta(hours=2)
    pending = await bookmarks.create_pending(
        USER_ID,
        "https://example.com/a",
        "https://example.com/a",
        now=old,
    )
    recent = await bookmarks.create_pending(USER_ID, "https://example.com/b", "https://example.com/b")
    failed = await bookmarks.mark_failed(
        pending.id,
        USER_ID,
        "The page could not be read",
        now=utc_now(),
    )
    assert failed.status == "failed"
    assert failed.failure_reason == "The page could not be read"
    changed = await bookmarks.fail_stale_pending(now=utc_now(), older_than_minutes=15)
    assert changed == 0
    assert (await bookmarks.get(recent.id)).status == "pending"


async def test_stats_aggregate(users: UserStore, bookmarks: BookmarkStore, make_bookmark) -> None:
    await users.ensure_user(USER_ID)
    first = await make_bookmark(title="One", reading_minutes=4)
    await make_bookmark(title="Two", reading_minutes=6, read=True)
    await make_bookmark(title="Three", status="failed")
    stats = await bookmarks.stats(USER_ID)
    assert stats.total == 3
    assert stats.read == 1
    assert stats.failed == 1
    assert stats.unread == 1
    assert stats.total_minutes == 10
    assert stats.top_tags
    assert first.id in {item.id for item in await bookmarks.list_bookmarks(USER_ID, "all")}


async def test_highlights_are_user_scoped_and_validated(
    users: UserStore,
    bookmarks: BookmarkStore,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    await users.ensure_user(OTHER_USER)
    bookmark = await make_bookmark(content="A memorable sentence for highlighting.")
    highlight = await bookmarks.add_highlight(
        bookmark.id,
        USER_ID,
        "memorable sentence",
        2,
        20,
        note="Important",
    )
    assert highlight.quote == "memorable sentence"
    assert highlight.note == "Important"
    listed = await bookmarks.list_highlights(bookmark.id, USER_ID)
    assert [item.id for item in listed] == [highlight.id]
    assert await bookmarks.list_highlights(bookmark.id, OTHER_USER) == []
    with pytest.raises(ValueError):
        await bookmarks.add_highlight(bookmark.id, USER_ID, "x", 0, 0)
    with pytest.raises(ValueError):
        await bookmarks.add_highlight(bookmark.id, USER_ID, "", 0, 5)
    with pytest.raises(BookmarkNotFoundError):
        await bookmarks.add_highlight(bookmark.id, OTHER_USER, "quote", 0, 5)


async def test_apply_snapshot_wrong_owner_rolls_back(
    users: UserStore,
    bookmarks: BookmarkStore,
    article_factory,
) -> None:
    await users.ensure_user(USER_ID)
    bookmark = await bookmarks.create_pending(USER_ID, "https://example.com/a", "https://example.com/a")
    with pytest.raises(BookmarkNotFoundError):
        await bookmarks.apply_snapshot(bookmark.id, OTHER_USER, article_factory())
    unchanged = await bookmarks.get_for_user(bookmark.id, USER_ID)
    assert unchanged is not None
    assert unchanged.status == "pending"
    assert unchanged.title is None


async def test_snapshot_refresh_replaces_fts_content(
    users: UserStore,
    bookmarks: BookmarkStore,
    article_factory,
) -> None:
    await users.ensure_user(USER_ID)
    bookmark = await bookmarks.create_pending(USER_ID, "https://example.com/a", "https://example.com/a")
    await bookmarks.apply_snapshot(
        bookmark.id,
        USER_ID,
        article_factory(title="Alpha", content="unique alpha term " * 5, tags=("alpha",)),
    )
    assert (await bookmarks.search(USER_ID, "alpha"))[1] == 1
    await bookmarks.apply_snapshot(
        bookmark.id,
        USER_ID,
        article_factory(title="Beta", content="distinct beta term " * 5, tags=("beta",)),
    )
    hits, total = await bookmarks.search(USER_ID, "alpha")
    assert total == 0 and hits == []
    assert (await bookmarks.search(USER_ID, "beta"))[1] == 1
    assert await bookmarks.count_bookmarks(USER_ID, "all") == 1


async def test_digest_candidates_weighting_and_idempotency(
    users: UserStore,
    bookmarks: BookmarkStore,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    now = utc_now()
    old_short = await make_bookmark(
        title="Older short",
        reading_minutes=2,
        saved_at=now - timedelta(days=60),
    )
    await make_bookmark(
        title="Recent long",
        reading_minutes=30,
        saved_at=now - timedelta(days=1),
    )
    await make_bookmark(title="Already read", read=True)
    recently_digested = await make_bookmark(title="Digested recently")
    await bookmarks.record_digest(USER_ID, "2025-03-09", [recently_digested.id], now=now)
    candidates = await bookmarks.digest_candidates(USER_ID, now=now, limit=3)
    assert candidates[0].id == old_short.id
    assert recently_digested.id not in {item.id for item in candidates}
    assert len(candidates) <= 3
    recorded = await bookmarks.record_digest(USER_ID, "2025-03-10", [old_short.id], now=now)
    assert recorded is True
    assert await bookmarks.digest_exists(USER_ID, "2025-03-10") is True
    assert await bookmarks.record_digest(USER_ID, "2025-03-10", [old_short.id], now=now) is False
    excluded = await bookmarks.digest_candidates(USER_ID, now=now, limit=3)
    assert old_short.id not in {item.id for item in excluded}
    later = await bookmarks.digest_candidates(
        USER_ID,
        now=now + timedelta(days=20),
        limit=3,
        cooldown_days=14,
    )
    assert old_short.id in {item.id for item in later}
