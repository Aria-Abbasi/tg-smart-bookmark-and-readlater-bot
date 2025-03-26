"""End-to-end aiogram Update/CallbackQuery handler tests with a mocked Bot API."""

from __future__ import annotations

from aiogram.methods import AnswerCallbackQuery, SendMessage
from aiogram.types import Chat, User
from conftest import (
    OTHER_USER,
    USER_ID,
    FakeFetcher,
    callback_update,
    message_update,
)

from archiver.fetch import FetchError
from bot.callbacks import BookmarkCB, LibraryCB, SearchCB, TagCB
from bot.factory import create_dispatcher
from db.user_store import UserStore


def find_button(markup, label: str) -> str:
    for row in markup.inline_keyboard:
        for button in row:
            if button.text == label:
                assert button.callback_data is not None
                return button.callback_data
    raise AssertionError(f"Button {label!r} not found")


def all_callback_data(markup) -> list[str]:
    data: list[str] = []
    for row in markup.inline_keyboard:
        for button in row:
            if button.callback_data:
                data.append(button.callback_data)
    return data


async def test_start_command_sends_welcome(dispatcher, bot, session) -> None:
    await dispatcher.feed_update(bot, message_update("/start"))
    texts = session.sent_texts()
    assert len(texts) == 1
    assert "Read Later" in texts[0]
    markup = session.of_type(SendMessage)[-1].reply_markup
    assert any(button.text == "Unread shelf" for row in markup.inline_keyboard for button in row)


async def test_help_and_cancel_commands(dispatcher, bot, session) -> None:
    await dispatcher.feed_update(bot, message_update("/help"))
    assert "Commands" in session.sent_texts()[-1]
    await dispatcher.feed_update(bot, message_update("/cancel", message_id=2, update_id=2))
    assert "Nothing is in progress" in session.sent_texts()[-1]


async def test_share_link_archives_and_confirms(
    dispatcher,
    bot,
    session,
    bookmarks,
    services,
) -> None:
    await dispatcher.feed_update(
        bot,
        message_update("Worth reading https://example.com/article?utm_source=chat #python"),
    )
    texts = session.sent_texts()
    assert any("Saved to your library" in text for text in texts)
    confirmation = next(text for text in texts if "Saved to your library" in text)
    assert "Archiving articles with Python and SQLite" in confirmation
    assert "min read" in confirmation
    assert "#python" in confirmation
    send = session.of_type(SendMessage)[-1]
    assert send.reply_markup is not None
    url_buttons = [
        button
        for row in send.reply_markup.inline_keyboard
        for button in row
        if button.url
    ]
    assert url_buttons and url_buttons[0].url.startswith("https://reader.example.test/b/")
    stored, total = await bookmarks.search(USER_ID, "snapshot")
    assert total == 1
    assert stored[0].bookmark.canonical_url == "https://example.com/article"


async def test_duplicate_share_returns_existing(
    dispatcher,
    bot,
    session,
    bookmarks,
    services,
) -> None:
    await dispatcher.feed_update(bot, message_update("https://example.com/article"))
    await dispatcher.feed_update(
        bot,
        message_update("https://example.com/article?utm_campaign=again", message_id=2, update_id=2),
    )
    texts = session.sent_texts()
    assert any("Already in your library" in text for text in texts)
    assert await bookmarks.count_bookmarks(USER_ID, "all") == 1


async def test_failed_fetch_saves_retryable_reference(
    make_services,
    users: UserStore,
    bot,
    session,
) -> None:
    services = make_services(FakeFetcher(error=FetchError("The page could not be downloaded")))
    dispatcher = create_dispatcher(services)
    await dispatcher.feed_update(bot, message_update("https://example.com/broken"))
    text = session.sent_texts()[-1]
    assert "could not be archived" in text
    assert "page could not be downloaded" in text
    assert "Retry archive" in [
        button.text
        for row in session.of_type(SendMessage)[-1].reply_markup.inline_keyboard
        for button in row
    ]
    stored = await services.bookmarks.list_bookmarks(USER_ID, "all")
    assert len(stored) == 1
    assert stored[0].status == "failed"


async def test_mark_read_callback_updates_database(
    dispatcher,
    bot,
    session,
    bookmarks,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Callback article")
    data = BookmarkCB(action="mark_read", id=bookmark.id, page=0, scope="unread").pack()
    update, callback = callback_update(data)
    await dispatcher.feed_update(bot, update)
    updated = await bookmarks.get_for_user(bookmark.id, USER_ID)
    assert updated is not None and updated.is_read
    assert session.of_type(AnswerCallbackQuery)[-1].text == "Marked read"
    assert any("Marked as read." in text for text in session.edited_texts())


async def test_callback_cannot_touch_another_users_bookmark(
    dispatcher,
    bot,
    session,
    bookmarks,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Private article")
    data = BookmarkCB(action="mark_read", id=bookmark.id, page=0, scope="unread").pack()
    update, callback = callback_update(data, user=OTHER_USER, chat=Chat(id=222, type="private"))
    await dispatcher.feed_update(bot, update)
    unchanged = await bookmarks.get_for_user(bookmark.id, USER_ID)
    assert unchanged is not None and not unchanged.is_read
    answer = session.of_type(AnswerCallbackQuery)[-1]
    assert "no longer exists" in answer.text


async def test_library_pagination_callbacks(
    dispatcher,
    bot,
    session,
    make_bookmark,
) -> None:
    for index in range(6):
        await make_bookmark(title=f"Library article {index}")
    await dispatcher.feed_update(bot, message_update("/library"))
    first = session.sent_texts()[-1]
    assert "Page 1/2" in first
    markup = session.of_type(SendMessage)[-1].reply_markup
    await dispatcher.feed_update(
        bot,
        callback_update(LibraryCB(scope="unread", page=1).pack())[0],
    )
    assert any("Page 2/2" in text for text in session.edited_texts())
    assert markup is not None


async def test_search_command_and_pagination(
    dispatcher,
    bot,
    session,
    make_bookmark,
) -> None:
    for index in range(7):
        await make_bookmark(
            title=f"Needle article {index}",
            content=f"needle unique phrase number {index}",
        )
    await dispatcher.feed_update(bot, message_update("/search needle"))
    results = session.sent_texts()[-1]
    assert "Search ·" in results
    assert "Page 1/2" in results
    await dispatcher.feed_update(bot, callback_update(SearchCB(page=1).pack())[0])
    assert any("Page 2/2" in text for text in session.edited_texts())


async def test_search_fsm_input_and_empty_state(
    dispatcher,
    bot,
    session,
) -> None:
    await dispatcher.feed_update(bot, message_update("/search"))
    assert "Send the words" in session.sent_texts()[-1]
    await dispatcher.feed_update(
        bot,
        message_update("nothing matches this", message_id=2, update_id=2),
    )
    assert "No matches" in session.sent_texts()[-1]


async def test_tag_listing_filtering_and_toggle(
    dispatcher,
    bot,
    session,
    bookmarks,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Tag test", tags=("python", "data"))
    await dispatcher.feed_update(bot, message_update("/tags"))
    assert "#python" in session.sent_texts()[-1]
    await dispatcher.feed_update(
        bot,
        callback_update(TagCB(action="filter", tag="python", page=0).pack())[0],
    )
    assert any("Tag test" in text for text in session.edited_texts())
    await dispatcher.feed_update(
        bot,
        callback_update(
            TagCB(action="toggle", bookmark_id=bookmark.id, tag="python", page=0).pack(),
            update_id=21,
        )[0],
    )
    updated = await bookmarks.get_for_user(bookmark.id, USER_ID)
    assert updated is not None and "python" not in updated.tags
    answer = session.of_type(AnswerCallbackQuery)[-1]
    assert answer.text == "Tag removed"


async def test_retag_fsm_adds_valid_tag(
    dispatcher,
    bot,
    session,
    bookmarks,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Retag me", tags=("python",))
    await dispatcher.feed_update(
        bot,
        callback_update(
            TagCB(action="add", bookmark_id=bookmark.id, page=0).pack()
        )[0],
    )
    assert "Send a new tag" in session.sent_texts()[-1]
    await dispatcher.feed_update(
        bot,
        message_update("Research Notes", message_id=3, update_id=3),
    )
    updated = await bookmarks.get_for_user(bookmark.id, USER_ID)
    assert updated is not None and "research-notes" in updated.tags
    assert any("Added #research-notes" in text for text in session.sent_texts())


async def test_delete_flow_removes_bookmark(
    dispatcher,
    bot,
    session,
    bookmarks,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Delete me")
    await dispatcher.feed_update(
        bot,
        callback_update(
            BookmarkCB(action="delete", id=bookmark.id, page=0).pack()
        )[0],
    )
    assert any("Delete this bookmark?" in text for text in session.edited_texts())
    await dispatcher.feed_update(
        bot,
        callback_update(
            BookmarkCB(action="confirm_delete", id=bookmark.id, page=0).pack(),
            update_id=22,
        )[0],
    )
    assert await bookmarks.get_for_user(bookmark.id, USER_ID) is None
    assert any("Bookmark deleted." in text for text in session.edited_texts())


async def test_stale_callback_and_unknown_text(dispatcher, bot, session) -> None:
    await dispatcher.feed_update(bot, callback_update("garbage-data")[0])
    answer = session.of_type(AnswerCallbackQuery)[-1]
    assert "out of date" in answer.text
    await dispatcher.feed_update(
        bot,
        message_update("just chatting", message_id=4, update_id=4),
    )
    assert "I archive article links" in session.sent_texts()[-1]


async def test_access_middleware_blocks_non_allowlisted_user(
    dispatcher,
    bot,
    session,
    users: UserStore,
) -> None:
    stranger = User(id=999, is_bot=False, first_name="Stranger")
    update = message_update("/start", user=stranger, chat=Chat(id=999, type="private"), update_id=9)
    await dispatcher.feed_update(bot, update)
    assert "This bot is private" in session.sent_texts()[-1]
    assert await users.get(999) is None


async def test_access_middleware_blocks_callback(
    dispatcher,
    bot,
    session,
) -> None:
    stranger = User(id=999, is_bot=False, first_name="Stranger")
    update, _callback = callback_update(
        LibraryCB(scope="all", page=0).pack(),
        user=stranger,
        chat=Chat(id=999, type="private"),
        update_id=10,
    )
    await dispatcher.feed_update(bot, update)
    answer = session.of_type(AnswerCallbackQuery)[-1]
    assert "This bot is private" in answer.text
