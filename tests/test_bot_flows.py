"""Additional bot flows: random, stats, tags, digest, archive, and errors."""

from __future__ import annotations

from aiogram.methods import AnswerCallbackQuery
from aiogram.types import Chat, ErrorEvent, Update
from conftest import USER_ID, FakeFetcher, callback_update, message_update

from archiver.fetch import FetchError
from bot.callbacks import BookmarkCB, DigestCB, LibraryCB, NavCB, TagCB
from bot.factory import (
    BOT_COMMANDS,
    command_names,
    create_dispatcher,
    dispatcher_router_names,
    handle_error,
)
from bot.texts import error_text


async def test_random_command_and_callback(dispatcher, bot, session, make_bookmark) -> None:
    bookmark = await make_bookmark(title="Random pick")
    await dispatcher.feed_update(bot, message_update("/random"))
    assert "Random pick" in session.sent_texts()[-1]
    await dispatcher.feed_update(bot, callback_update(NavCB(target="random").pack())[0])
    assert any("Random pick" in text for text in session.edited_texts())
    assert bookmark.id


async def test_random_with_empty_library(dispatcher, bot, session) -> None:
    await dispatcher.feed_update(bot, message_update("/random"))
    assert "No unread articles" in session.sent_texts()[-1]


async def test_stats_command(dispatcher, bot, session, make_bookmark) -> None:
    await make_bookmark(title="Stats unread")
    await make_bookmark(title="Stats read", read=True)
    await dispatcher.feed_update(bot, message_update("/stats"))
    text = session.sent_texts()[-1]
    assert "Saved articles: 2" in text
    assert "Read: 1" in text


async def test_tag_command_and_hashtag_filter(dispatcher, bot, session, make_bookmark) -> None:
    await make_bookmark(title="Tagged article", tags=("python",))
    await dispatcher.feed_update(bot, message_update("/tag python"))
    assert "Tagged article" in session.sent_texts()[-1]
    await dispatcher.feed_update(
        bot,
        message_update("#python", message_id=2, update_id=2),
    )
    assert "Tagged article" in session.sent_texts()[-1]


async def test_tag_command_without_argument_uses_fsm(dispatcher, bot, session, make_bookmark) -> None:
    await make_bookmark(title="FSM tag article", tags=("rust",))
    await dispatcher.feed_update(bot, message_update("/tag"))
    assert "Send a tag name" in session.sent_texts()[-1]
    await dispatcher.feed_update(bot, message_update("rust", message_id=2, update_id=2))
    assert "FSM tag article" in session.sent_texts()[-1]


async def test_library_scope_argument_and_usage(dispatcher, bot, session, make_bookmark) -> None:
    await make_bookmark(title="Read article", read=True)
    await dispatcher.feed_update(bot, message_update("/library all"))
    assert "Read article" in session.sent_texts()[-1]
    await dispatcher.feed_update(
        bot,
        message_update("/library nonsense", message_id=2, update_id=2),
    )
    assert "Usage: /library" in session.sent_texts()[-1]


async def test_personal_commands_are_private_only(
    dispatcher,
    bot,
    session,
    make_bookmark,
) -> None:
    await make_bookmark(title="Private library")
    group = Chat(id=-100123, type="group")
    await dispatcher.feed_update(
        bot,
        message_update("/library", chat=group, update_id=3),
    )
    assert "For privacy" in session.sent_texts()[-1]
    assert "Private library" not in session.sent_texts()[-1]


async def test_archive_callback_refreshes_snapshot(
    dispatcher,
    bot,
    session,
    bookmarks,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Old snapshot title")
    await dispatcher.feed_update(
        bot,
        callback_update(
            BookmarkCB(action="archive", id=bookmark.id, page=0).pack()
        )[0],
    )
    updated = await bookmarks.get_for_user(bookmark.id, USER_ID)
    assert updated is not None
    assert updated.title == "Archiving articles with Python and SQLite"
    assert any("Snapshot refreshed" in text for text in session.edited_texts())


async def test_archive_callback_failure_keeps_snapshot(
    make_services,
    users,
    bookmarks,
    make_bookmark,
    bot,
    session,
) -> None:
    bookmark = await make_bookmark(title="Keep snapshot")
    services = make_services(FakeFetcher(error=FetchError("network down")))
    dispatcher = create_dispatcher(services)
    await dispatcher.feed_update(
        bot,
        callback_update(
            BookmarkCB(action="archive", id=bookmark.id, page=0).pack()
        )[0],
    )
    updated = await bookmarks.get_for_user(bookmark.id, USER_ID)
    assert updated is not None and updated.title == "Keep snapshot"
    assert any("existing snapshot was kept" in text for text in session.edited_texts())
    assert any("Refresh failed" in answer.text for answer in session.of_type(AnswerCallbackQuery))


async def test_mark_unread_callback(dispatcher, bot, session, bookmarks, make_bookmark) -> None:
    bookmark = await make_bookmark(title="Read article", read=True)
    await dispatcher.feed_update(
        bot,
        callback_update(
            BookmarkCB(action="mark_unread", id=bookmark.id, page=0).pack()
        )[0],
    )
    updated = await bookmarks.get_for_user(bookmark.id, USER_ID)
    assert updated is not None and not updated.is_read
    assert any("Moved back to unread" in text for text in session.edited_texts())


async def test_digest_command_sends_manual_digest(
    dispatcher,
    bot,
    session,
    make_bookmark,
) -> None:
    await make_bookmark(title="Digest one")
    await make_bookmark(title="Digest two")
    await dispatcher.feed_update(bot, message_update("/digest"))
    texts = session.sent_texts()
    assert any("weekly reading digest" in text.lower() for text in texts)
    assert any("Digest one" in text for text in texts)
    assert any("Digest two" in text for text in texts)


async def test_digest_mark_read_callback(dispatcher, bot, session, bookmarks, make_bookmark) -> None:
    bookmark = await make_bookmark(title="Digest callback article")
    await dispatcher.feed_update(
        bot,
        callback_update(DigestCB(action="mark_read", id=bookmark.id).pack())[0],
    )
    updated = await bookmarks.get_for_user(bookmark.id, USER_ID)
    assert updated is not None and updated.is_read
    assert any("Marked as read" in text for text in session.edited_texts())


async def test_help_callback(dispatcher, bot, session) -> None:
    await dispatcher.feed_update(bot, callback_update(NavCB(target="help").pack())[0])
    assert any("Commands" in text for text in session.edited_texts())


async def test_open_stale_bookmark_callback(dispatcher, bot, session) -> None:
    await dispatcher.feed_update(
        bot,
        callback_update(BookmarkCB(action="open", id=99999, page=0).pack())[0],
    )
    answer = session.of_type(AnswerCallbackQuery)[-1]
    assert "no longer exists" in answer.text


async def test_share_attaches_all_eight_hashtags(dispatcher, bot, session, bookmarks) -> None:
    requested = {f"topic{index}" for index in range(8)}
    hashtags = " ".join(f"#{tag}" for tag in sorted(requested))
    await dispatcher.feed_update(
        bot,
        message_update(f"https://example.com/eight-tags {hashtags}"),
    )
    items = await bookmarks.list_bookmarks(USER_ID, scope="all")
    assert len(items) == 1
    assert requested <= set(items[0].tags)


async def test_share_more_than_three_links_is_rejected(dispatcher, bot, session) -> None:
    text = " ".join(f"https://example.com/{index}" for index in range(4))
    await dispatcher.feed_update(bot, message_update(text))
    assert "up to 3 links" in session.sent_texts()[-1]


async def test_new_search_callback_inputs_and_runs(
    dispatcher,
    bot,
    session,
    make_bookmark,
) -> None:
    await make_bookmark(title="New search result", content="renewable energy storage")
    await dispatcher.feed_update(
        bot,
        callback_update(NavCB(target="search").pack())[0],
    )
    assert "Send the words" in session.sent_texts()[-1]
    await dispatcher.feed_update(
        bot,
        message_update("renewable", message_id=2, update_id=2),
    )
    assert "New search result" in session.sent_texts()[-1]


async def test_digest_command_with_empty_backlog(dispatcher, bot, session) -> None:
    await dispatcher.feed_update(bot, message_update("/digest"))
    assert "No unread backlog" in session.sent_texts()[-1]


async def test_digest_command_refuses_group_chat(
    dispatcher,
    bot,
    session,
    make_bookmark,
) -> None:
    await make_bookmark(title="Group digest article")
    await dispatcher.feed_update(
        bot,
        message_update("/digest", chat=Chat(id=-100, type="group"), update_id=5),
    )
    assert "Open a private chat" in session.sent_texts()[-1]


async def test_read_filter_callback(dispatcher, bot, session, make_bookmark) -> None:
    await make_bookmark(title="Read filter article", read=True)
    await dispatcher.feed_update(bot, callback_update(LibraryCB(scope="read", page=0).pack())[0])
    assert any("Read filter article" in text for text in session.edited_texts())


async def test_retry_failed_archive_callback(
    dispatcher,
    bot,
    session,
    bookmarks,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Retry me", status="failed")
    await dispatcher.feed_update(
        bot,
        callback_update(
            BookmarkCB(action="archive", id=bookmark.id, page=0).pack()
        )[0],
    )
    updated = await bookmarks.get_for_user(bookmark.id, USER_ID)
    assert updated is not None
    assert updated.status == "archived"


async def test_command_and_router_registry(dispatcher) -> None:
    assert command_names() == [
        "start",
        "help",
        "library",
        "unread",
        "search",
        "tags",
        "tag",
        "digest",
        "random",
        "stats",
        "cancel",
    ]
    assert len(BOT_COMMANDS) == 11
    assert all(command.description for command in BOT_COMMANDS)
    assert dispatcher_router_names(dispatcher) == [
        "common",
        "library",
        "search",
        "tags",
        "digest",
        "bookmarks",
        "share",
        "fallback",
    ]


async def test_search_cancel_clears_state(dispatcher, bot, session) -> None:
    await dispatcher.feed_update(bot, message_update("/search"))
    assert "Send the words" in session.sent_texts()[-1]
    await dispatcher.feed_update(bot, message_update("/cancel", message_id=2, update_id=2))
    assert "Cancelled" in session.sent_texts()[-1]
    await dispatcher.feed_update(bot, message_update("plain text", message_id=3, update_id=3))
    assert "I archive article links" in session.sent_texts()[-1]


async def test_error_handler_sends_generic_message(dispatcher, bot, session) -> None:
    message = message_update("/start").message
    assert message is not None
    bound = message.as_(bot)
    update = Update(update_id=99, message=bound)
    event = ErrorEvent(update=update, exception=RuntimeError("boom"))
    assert await handle_error(event) is True
    assert session.sent_texts()[-1] == error_text()


async def test_tag_limit_is_explained_instead_of_crashing(
    dispatcher,
    bot,
    session,
    bookmarks,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(
        title="Full tag list",
        tags=tuple(f"topic{index}" for index in range(8)),
    )
    await dispatcher.feed_update(
        bot,
        callback_update(
            TagCB(action="add", bookmark_id=bookmark.id, page=0).pack()
        )[0],
    )
    await dispatcher.feed_update(
        bot,
        message_update("overflow", message_id=3, update_id=3),
    )
    assert any("at most 8 tags" in text for text in session.sent_texts())
    unchanged = await bookmarks.get_for_user(bookmark.id, USER_ID)
    assert unchanged is not None and len(unchanged.tags) == 8


async def test_tag_done_callback_returns_to_card(
    dispatcher,
    bot,
    session,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Done callback article", tags=("python",))
    await dispatcher.feed_update(
        bot,
        callback_update(
            TagCB(action="done", bookmark_id=bookmark.id, page=0).pack()
        )[0],
    )
    assert any("Done callback article" in text for text in session.edited_texts())


async def test_library_callback_rejects_bad_scope(dispatcher, bot, session) -> None:
    await dispatcher.feed_update(
        bot,
        callback_update(LibraryCB(scope="nonsense", page=0).pack())[0],
    )
    assert any("out of date" in answer.text for answer in session.of_type(AnswerCallbackQuery))
