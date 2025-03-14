"""Inline keyboards and compact callback payloads."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.callbacks import BookmarkCB, DigestCB, LibraryCB, NavCB, SearchCB, TagCB
from bot.texts import shorten
from db.models import Bookmark, SearchHit, TagCount


def _button(text: str, callback) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=callback.pack())


def _url_button(text: str, url: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, url=url)


def _rows_markup(rows: list[list[InlineKeyboardButton]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _markup_or_none(rows: list[list[InlineKeyboardButton]]) -> InlineKeyboardMarkup | None:
    return _rows_markup(rows) if rows else None


def start_keyboard() -> InlineKeyboardMarkup:
    return _rows_markup(
        [
            [
                _button("Unread shelf", LibraryCB(scope="unread", page=0)),
                _button("All saved", LibraryCB(scope="all", page=0)),
            ],
            [
                _button("Random unread", NavCB(target="random")),
                _button("Tags", TagCB(action="list")),
                _button("Help", NavCB(target="help")),
            ],
        ]
    )


def help_keyboard() -> InlineKeyboardMarkup:
    return start_keyboard()


def cancel_keyboard() -> InlineKeyboardMarkup:
    return _rows_markup([[_button("Cancel", NavCB(target="cancel"))]])


def bookmark_keyboard(
    bookmark: Bookmark,
    reader_url: str | None,
    *,
    page: int = 0,
    scope: str = "unread",
    tag: str = "",
) -> InlineKeyboardMarkup | None:
    rows: list[list[InlineKeyboardButton]] = []
    if bookmark.status == "archived" and reader_url:
        rows.append([_url_button("Read online", reader_url)])
    if bookmark.status == "failed":
        rows.append(
            [
                _button(
                    "Retry archive",
                    BookmarkCB(action="archive", id=bookmark.id, page=page, scope=scope, tag=tag),
                ),
                _button(
                    "Delete",
                    BookmarkCB(action="delete", id=bookmark.id, page=page, scope=scope, tag=tag),
                ),
            ]
        )
    else:
        read_action = "mark_unread" if bookmark.is_read else "mark_read"
        read_label = "Mark unread" if bookmark.is_read else "Mark read"
        rows.append(
            [
                _button(
                    read_label,
                    BookmarkCB(action=read_action, id=bookmark.id, page=page, scope=scope, tag=tag),
                ),
                _button(
                    "Archive",
                    BookmarkCB(action="archive", id=bookmark.id, page=page, scope=scope, tag=tag),
                ),
            ]
        )
        rows.append(
            [
                _button(
                    "Retag",
                    BookmarkCB(action="retag", id=bookmark.id, page=page, scope=scope, tag=tag),
                ),
                _button(
                    "Delete",
                    BookmarkCB(action="delete", id=bookmark.id, page=page, scope=scope, tag=tag),
                ),
            ]
        )
    rows.append(
        [
            _button(
                "Back to library",
                LibraryCB(scope=scope if scope in {"unread", "read", "all"} else "unread", page=page),
            )
        ]
    )
    return _markup_or_none(rows)


def delete_confirmation_keyboard(
    bookmark: Bookmark,
    *,
    page: int = 0,
    scope: str = "unread",
    tag: str = "",
) -> InlineKeyboardMarkup:
    return _rows_markup(
        [
            [
                _button(
                    "Delete permanently",
                    BookmarkCB(action="confirm_delete", id=bookmark.id, page=page, scope=scope, tag=tag),
                ),
                _button(
                    "Cancel",
                    BookmarkCB(action="open", id=bookmark.id, page=page, scope=scope, tag=tag),
                ),
            ]
        ]
    )


def library_keyboard(
    items: Sequence[Bookmark],
    *,
    page: int,
    pages: int,
    scope: str,
    reader_urls: Mapping[int, str],
    tag: str | None = None,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for item in items:
        title = shorten(item.display_title, 44)
        if item.status == "archived" and item.id in reader_urls:
            rows.append([_url_button(title, reader_urls[item.id])])
        else:
            rows.append(
                [
                    _button(
                        title,
                        BookmarkCB(action="open", id=item.id, page=page, scope=scope, tag=tag or ""),
                    )
                ]
            )
        if item.status == "failed":
            action_row = [
                _button(
                    "Retry",
                    BookmarkCB(action="archive", id=item.id, page=page, scope=scope, tag=tag or ""),
                ),
                _button(
                    "Delete",
                    BookmarkCB(action="delete", id=item.id, page=page, scope=scope, tag=tag or ""),
                ),
            ]
        else:
            read_label = "Mark unread" if item.is_read else "Mark read"
            read_action = "mark_unread" if item.is_read else "mark_read"
            action_row = [
                _button(
                    read_label,
                    BookmarkCB(
                        action=read_action,
                        id=item.id,
                        page=page,
                        scope=scope,
                        tag=tag or "",
                    ),
                ),
                _button(
                    "Tags",
                    TagCB(action="manage", bookmark_id=item.id, page=page, tag=tag or ""),
                ),
                _button(
                    "Delete",
                    BookmarkCB(action="delete", id=item.id, page=page, scope=scope, tag=tag or ""),
                ),
            ]
        rows.append(action_row)
    if tag:
        previous = (
            [_button("Previous", TagCB(action="page", tag=tag, page=page - 1))] if page > 0 else []
        )
        following = (
            [_button("Next", TagCB(action="page", tag=tag, page=page + 1))]
            if page + 1 < pages
            else []
        )
    else:
        previous = (
            [_button("Previous", LibraryCB(scope=scope, page=page - 1))] if page > 0 else []
        )
        following = (
            [_button("Next", LibraryCB(scope=scope, page=page + 1))]
            if page + 1 < pages
            else []
        )
    if previous or following:
        page_button = (
            _button("Refresh page", TagCB(action="page", tag=tag, page=page))
            if tag
            else _button("Refresh page", LibraryCB(scope=scope, page=page))
        )
        rows.append([*previous, page_button, *following])
    filter_row = [
        _button("Unread", LibraryCB(scope="unread", page=0)),
        _button("All saved", LibraryCB(scope="all", page=0)),
        _button("Read", LibraryCB(scope="read", page=0)),
        _button("Tags", TagCB(action="list")),
    ]
    if tag:
        filter_row.append(_button("Clear tag filter", LibraryCB(scope="all", page=0)))
    rows.append(filter_row)
    return _rows_markup(rows)


def search_keyboard(
    hits: Sequence[SearchHit],
    *,
    page: int,
    pages: int,
    reader_urls: Mapping[int, str],
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for hit in hits:
        item = hit.bookmark
        title = shorten(item.display_title, 44)
        if item.id in reader_urls:
            rows.append([_url_button(title, reader_urls[item.id])])
        else:
            rows.append(
                [
                    _button(
                        title,
                        BookmarkCB(action="open", id=item.id, page=page, scope="search"),
                    )
                ]
            )
        rows.append(
            [
                _button(
                    "Mark read",
                    BookmarkCB(action="mark_read", id=item.id, page=page, scope="search"),
                ),
                _button("Tags", TagCB(action="manage", bookmark_id=item.id, page=page)),
            ]
        )
    navigation: list[InlineKeyboardButton] = []
    if page > 0:
        navigation.append(_button("Previous", SearchCB(page=page - 1)))
    navigation.append(_button("Refresh", SearchCB(page=page)))
    if page + 1 < pages:
        navigation.append(_button("Next", SearchCB(page=page + 1)))
    if len(navigation) > 1:
        rows.append(navigation)
    rows.append(
        [
            _button("New search", NavCB(target="search")),
            _button("Library", LibraryCB(scope="all", page=0)),
        ]
    )
    return _rows_markup(rows)


def tags_keyboard(tags: Sequence[TagCount]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    current: list[InlineKeyboardButton] = []
    for tag in tags[:20]:
        current.append(
            _button(f"#{tag.name} ({tag.count})", TagCB(action="filter", tag=tag.slug, page=0))
        )
        if len(current) == 2:
            rows.append(current)
            current = []
    if current:
        rows.append(current)
    rows.append([_button("All saved", LibraryCB(scope="all", page=0))])
    return _rows_markup(rows)


def tag_manage_keyboard(
    bookmark: Bookmark,
    *,
    page: int = 0,
    scope: str = "unread",
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    current: list[InlineKeyboardButton] = []
    for tag in bookmark.tags:
        current.append(
            _button(
                f"Remove #{tag}",
                TagCB(action="toggle", bookmark_id=bookmark.id, tag=tag, page=page),
            )
        )
        if len(current) == 2:
            rows.append(current)
            current = []
    if current:
        rows.append(current)
    rows.append(
        [_button("Add tag", TagCB(action="add", bookmark_id=bookmark.id, page=page))]
    )
    rows.append(
        [
            _button(
                "Done",
                TagCB(action="done", bookmark_id=bookmark.id, page=page),
            ),
            _button(
                "Delete",
                BookmarkCB(action="delete", id=bookmark.id, page=page, scope=scope),
            ),
        ]
    )
    return _rows_markup(rows)


def digest_keyboard(bookmark: Bookmark, reader_url: str) -> InlineKeyboardMarkup:
    return _rows_markup(
        [
            [_url_button("Read online", reader_url)],
            [_button("Mark read", DigestCB(action="mark_read", id=bookmark.id))],
        ]
    )
