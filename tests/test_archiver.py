"""Archive pipeline: deduplication, refresh policy, and failures."""

from __future__ import annotations

from datetime import timedelta

import pytest
from conftest import NOW, OTHER_USER_ID, USER_ID, FakeFetcher, sample_fetch_result

from archiver.fetch import FetchError
from archiver.urls import InvalidUrlError
from db.bookmark_store import BookmarkStore
from db.user_store import UserStore


async def test_archive_creates_a_snapshot(make_services, users: UserStore, bookmarks: BookmarkStore) -> None:
    await users.ensure_user(USER_ID)
    fetcher = FakeFetcher(sample_fetch_result())
    services = make_services(fetcher)
    outcome = await services.archiver.archive(
        USER_ID,
        "https://example.com/article?utm_source=chat#fragment",
        extra_tags=("weekly-read",),
    )
    assert outcome.created is True
    assert outcome.ok
    assert outcome.bookmark.canonical_url == "https://example.com/article"
    assert outcome.bookmark.status == "archived"
    assert outcome.bookmark.title == "Archiving articles with Python and SQLite"
    assert "weekly-read" in outcome.bookmark.tags
    assert fetcher.calls == ["https://example.com/article"]
    assert (await bookmarks.count_bookmarks(USER_ID, "all")) == 1


async def test_archive_deduplicates_without_refetching(
    make_services,
    users: UserStore,
    bookmarks: BookmarkStore,
) -> None:
    await users.ensure_user(USER_ID)
    fetcher = FakeFetcher(sample_fetch_result())
    services = make_services(fetcher)
    first = await services.archiver.archive(USER_ID, "https://example.com/article")
    second = await services.archiver.archive(
        USER_ID,
        "https://example.com/article?utm_campaign=again",
    )
    assert first.created is True
    assert second.created is False
    assert second.bookmark.id == first.bookmark.id
    assert len(fetcher.calls) == 1
    assert await bookmarks.count_bookmarks(USER_ID, "all") == 1


async def test_same_url_is_isolated_between_users(
    make_services,
    users: UserStore,
    bookmarks: BookmarkStore,
) -> None:
    await users.ensure_user(USER_ID)
    await users.ensure_user(OTHER_USER_ID)
    services = make_services()
    first = await services.archiver.archive(USER_ID, "https://example.com/article")
    second = await services.archiver.archive(OTHER_USER_ID, "https://example.com/article")
    assert first.bookmark.id != second.bookmark.id
    assert (await bookmarks.count_bookmarks(USER_ID, "all")) == 1
    assert (await bookmarks.count_bookmarks(OTHER_USER_ID, "all")) == 1


async def test_stale_snapshot_is_refreshed_on_reshare(
    make_services,
    users: UserStore,
    bookmarks: BookmarkStore,
    article_factory,
) -> None:
    await users.ensure_user(USER_ID)
    fetcher = FakeFetcher(
        sample_fetch_result(
            "<html><head><title>Updated article title</title></head><body><article>"
            "<h1>Updated article title</h1><p>Fresh article text that replaces the old "
            "snapshot and has enough words for extraction.</p></article></body></html>"
        )
    )
    services = make_services(fetcher)
    first = await services.archiver.archive(USER_ID, "https://example.com/article")
    old_article = article_factory(
        title="Old snapshot title",
        content="The old snapshot body that will be replaced.",
        url="https://example.com/article",
    )
    await bookmarks.apply_snapshot(
        first.bookmark.id,
        USER_ID,
        old_article,
        now=NOW - timedelta(days=30),
    )
    refreshed = await services.archiver.archive(USER_ID, "https://example.com/article")
    assert refreshed.created is False
    assert refreshed.refreshed is True
    assert refreshed.bookmark.id == first.bookmark.id
    assert refreshed.bookmark.title == "Updated article title"
    assert len(fetcher.calls) == 2


async def test_recent_snapshot_is_not_refreshed(
    make_services,
    users: UserStore,
    bookmarks: BookmarkStore,
) -> None:
    await users.ensure_user(USER_ID)
    fetcher = FakeFetcher(sample_fetch_result())
    services = make_services(fetcher)
    await services.archiver.archive(USER_ID, "https://example.com/article")
    again = await services.archiver.archive(USER_ID, "https://example.com/article")
    assert again.refreshed is False
    assert len(fetcher.calls) == 1


async def test_refresh_failure_keeps_existing_snapshot(
    make_services,
    users: UserStore,
    bookmarks: BookmarkStore,
) -> None:
    await users.ensure_user(USER_ID)
    success = make_services()
    first = await success.archiver.archive(USER_ID, "https://example.com/article")
    failing = make_services(FakeFetcher(error=FetchError("The page could not be downloaded")))
    outcome = await failing.archiver.archive(USER_ID, "https://example.com/article", force=True)
    assert outcome.error is not None
    assert outcome.bookmark.id == first.bookmark.id
    current = await bookmarks.get_for_user(first.bookmark.id, USER_ID)
    assert current is not None and current.status == "archived"
    assert current.content_hash == first.bookmark.content_hash
    assert current.title == first.bookmark.title


async def test_failed_archive_can_be_retried(
    make_services,
    users: UserStore,
    bookmarks: BookmarkStore,
) -> None:
    await users.ensure_user(USER_ID)
    failing = make_services(FakeFetcher(error=FetchError("The site was unavailable")))
    failed = await failing.archiver.archive(USER_ID, "https://example.com/retry")
    assert failed.bookmark.status == "failed"
    assert failed.error == "The site was unavailable"
    retry = make_services()
    recovered = await retry.archiver.archive(USER_ID, "https://example.com/retry")
    assert recovered.bookmark.id == failed.bookmark.id
    assert recovered.bookmark.status == "archived"
    assert recovered.error is None


async def test_refresh_preserves_manual_tags(
    make_services,
    users: UserStore,
    bookmarks: BookmarkStore,
) -> None:
    await users.ensure_user(USER_ID)
    services = make_services()
    created = await services.archiver.archive(USER_ID, "https://example.com/tagged")
    manual = [f"topic{index}" for index in range(7)]
    await bookmarks.set_tags(created.bookmark.id, USER_ID, manual)
    refreshed = await services.archiver.refresh(USER_ID, created.bookmark.id)
    assert refreshed is not None
    assert set(manual) <= set(refreshed.bookmark.tags)
    assert len(refreshed.bookmark.tags) <= 8


async def test_refresh_preserves_five_explicit_hashtags(
    make_services,
    users: UserStore,
) -> None:
    await users.ensure_user(USER_ID)
    requested = ("alpha", "beta", "gamma", "delta", "epsilon")
    services = make_services()
    created = await services.archiver.archive(
        USER_ID,
        "https://example.com/five-tags",
        extra_tags=requested,
    )
    assert tuple(created.bookmark.tags[:5]) == requested
    refreshed = await services.archiver.refresh(USER_ID, created.bookmark.id)
    assert refreshed is not None
    assert refreshed.refreshed is True
    assert set(requested) <= set(refreshed.bookmark.tags)
    assert len(refreshed.bookmark.tags) <= 8


async def test_invalid_url_is_rejected(make_services) -> None:
    services = make_services()
    with pytest.raises(InvalidUrlError):
        await services.archiver.archive(USER_ID, "javascript:alert(1)")


async def test_refresh_uses_stored_url(make_services, users: UserStore) -> None:
    await users.ensure_user(USER_ID)
    fetcher = FakeFetcher(sample_fetch_result())
    services = make_services(fetcher)
    created = await services.archiver.archive(USER_ID, "https://example.com/article")
    refreshed = await services.archiver.refresh(USER_ID, created.bookmark.id)
    assert refreshed is not None
    assert refreshed.bookmark.id == created.bookmark.id
    assert len(fetcher.calls) == 2
    assert await services.archiver.refresh(USER_ID, 99999) is None
