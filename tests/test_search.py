"""FTS5 search: ranking, snippets, isolation, safety, and pagination."""

from __future__ import annotations

from db.bookmark_store import BookmarkStore, build_fts_query
from db.user_store import UserStore

USER_ID = 111
OTHER_USER = 222


async def test_build_fts_query_strips_operators() -> None:
    assert build_fts_query('"python" AND (sqlite) OR *') == '"python"* AND "sqlite"*'
    assert build_fts_query("how to read this later") == '"read"* AND "later"*'
    assert build_fts_query("   ***   ") is None
    assert build_fts_query("a" * 50) is None
    assert build_fts_query("café naïve") == '"café"* AND "naïve"*'


async def test_search_ranks_repeated_term_higher(
    users: UserStore,
    bookmarks: BookmarkStore,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    sparse = await make_bookmark(title="Sparse", content="python once")
    dense = await make_bookmark(title="Dense", content="python " * 20)
    hits, total = await bookmarks.search(USER_ID, "python")
    assert total == 2
    assert [hit.bookmark.id for hit in hits][0] == dense.id
    assert sparse.id in {hit.bookmark.id for hit in hits}
    assert hits[0].rank < hits[1].rank


async def test_search_returns_highlighted_snippet(
    users: UserStore,
    bookmarks: BookmarkStore,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    await make_bookmark(
        title="Search snippets",
        content="A paragraph that mentions sqlite in the middle of the archived content.",
    )
    hits, total = await bookmarks.search(USER_ID, "sqlite")
    assert total == 1
    assert "<b>sqlite</b>" in hits[0].snippet.lower()


async def test_search_falls_back_to_excerpt_for_title_match(
    users: UserStore,
    bookmarks: BookmarkStore,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    await make_bookmark(title="Unique title token", content="Body without that phrase.")
    hits, total = await bookmarks.search(USER_ID, "unique")
    assert total == 1
    assert hits[0].snippet == hits[0].bookmark.excerpt or "Unique" in hits[0].snippet


async def test_search_matches_tags(users: UserStore, bookmarks: BookmarkStore, make_bookmark) -> None:
    await users.ensure_user(USER_ID)
    bookmark = await make_bookmark(title="Tagged", content="unrelated words", tags=("python",))
    await bookmarks.set_tags(bookmark.id, USER_ID, ["python", "special-topic"])
    hits, total = await bookmarks.search(USER_ID, "special-topic")
    assert total == 1
    assert hits[0].bookmark.id == bookmark.id


async def test_search_is_user_isolated(users: UserStore, bookmarks: BookmarkStore, make_bookmark) -> None:
    await users.ensure_user(USER_ID)
    await users.ensure_user(OTHER_USER)
    first = await make_bookmark(user_id=USER_ID, content="shared keyword alpha")
    second = await make_bookmark(user_id=OTHER_USER, content="shared keyword alpha")
    hits, total = await bookmarks.search(USER_ID, "alpha")
    assert total == 1
    assert hits[0].bookmark.id == first.id
    hits, total = await bookmarks.search(OTHER_USER, "alpha")
    assert total == 1
    assert hits[0].bookmark.id == second.id
    assert await bookmarks.search(999, "alpha") == ([], 0)


async def test_search_special_characters_are_safe(
    users: UserStore,
    bookmarks: BookmarkStore,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    await make_bookmark(content="python sqlite content")
    hits, total = await bookmarks.search(USER_ID, '"python" OR sqlite')
    assert total == 1
    assert hits
    assert (await bookmarks.search(USER_ID, '"python"; DROP TABLE bookmarks; --'))[1] == 0
    assert (await bookmarks.search(USER_ID, "!!! ??? ***"))[1] == 0
    assert (await bookmarks.search(USER_ID, ""))[1] == 0
    row = await bookmarks._db.fetch_one("SELECT name FROM sqlite_master WHERE name = 'bookmarks'")
    assert row is not None


async def test_search_can_filter_by_read_state(
    users: UserStore,
    bookmarks: BookmarkStore,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    unread = await make_bookmark(content="scope keyword unread")
    read = await make_bookmark(content="scope keyword read", read=True)
    unread_hits, unread_total = await bookmarks.search(USER_ID, "scope", scope="unread")
    read_hits, read_total = await bookmarks.search(USER_ID, "scope", scope="read")
    assert unread_total == 1 and read_total == 1
    assert [hit.bookmark.id for hit in unread_hits] == [unread.id]
    assert [hit.bookmark.id for hit in read_hits] == [read.id]


async def test_search_pagination(users: UserStore, bookmarks: BookmarkStore, make_bookmark) -> None:
    await users.ensure_user(USER_ID)
    for index in range(7):
        await make_bookmark(title=f"Python article {index}", content="python " + str(index))
    hits, total = await bookmarks.search(USER_ID, "python", limit=3, offset=0)
    assert total == 7
    assert len(hits) == 3
    second, second_total = await bookmarks.search(USER_ID, "python", limit=3, offset=3)
    assert second_total == 7
    assert len(second) == 3
    assert {hit.bookmark.id for hit in hits}.isdisjoint(
        {hit.bookmark.id for hit in second}
    )


async def test_search_excludes_failed_and_unread_status_accounting(
    users: UserStore,
    bookmarks: BookmarkStore,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    archived = await make_bookmark(content="python archived")
    await make_bookmark(content="python failed", status="failed")
    hits, total = await bookmarks.search(USER_ID, "python")
    assert total == 1
    assert hits[0].bookmark.id == archived.id
