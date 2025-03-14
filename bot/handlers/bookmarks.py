"""Inline actions on a single bookmark: open, read state, refresh, retag, delete."""

from __future__ import annotations

import contextlib

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from bot.callbacks import BookmarkCB, LibraryCB
from bot.handlers.utils import show_card
from bot.keyboards import (
    bookmark_keyboard,
    delete_confirmation_keyboard,
    tag_manage_keyboard,
)
from bot.services import Services
from bot.texts import bookmark_card, confirmation_text, escape, retag_text


async def _load(callback: CallbackQuery, services: Services, app_user, bookmark_id: int):
    bookmark = await services.bookmarks.get_for_user(bookmark_id, app_user.user_id)
    if bookmark is None:
        await callback.answer("That bookmark no longer exists.", show_alert=True)
    return bookmark


async def _refresh_card(
    callback: CallbackQuery,
    services: Services,
    bookmark,
    *,
    page: int,
    scope: str,
    tag: str,
    note: str | None = None,
) -> None:
    reader_url = services.reader_url(bookmark) if bookmark.status == "archived" else None
    await show_card(
        callback,
        bookmark_card(bookmark, reader_url, note=note),
        bookmark_keyboard(bookmark, reader_url, page=page, scope=scope, tag=tag),
    )


async def open_bookmark(
    callback: CallbackQuery,
    callback_data: BookmarkCB,
    services: Services,
    app_user,
) -> None:
    bookmark = await _load(callback, services, app_user, callback_data.id)
    if bookmark is None:
        return
    await callback.answer()
    await _refresh_card(
        callback,
        services,
        bookmark,
        page=callback_data.page,
        scope=callback_data.scope,
        tag=callback_data.tag,
    )


async def mark_read(
    callback: CallbackQuery,
    callback_data: BookmarkCB,
    services: Services,
    app_user,
) -> None:
    bookmark = await services.bookmarks.mark_read(callback_data.id, app_user.user_id, read=True)
    if bookmark is None:
        await callback.answer("That bookmark no longer exists.", show_alert=True)
        return
    await callback.answer("Marked read")
    await _refresh_card(
        callback,
        services,
        bookmark,
        page=callback_data.page,
        scope=callback_data.scope,
        tag=callback_data.tag,
        note="Marked as read.",
    )


async def mark_unread(
    callback: CallbackQuery,
    callback_data: BookmarkCB,
    services: Services,
    app_user,
) -> None:
    bookmark = await services.bookmarks.mark_read(callback_data.id, app_user.user_id, read=False)
    if bookmark is None:
        await callback.answer("That bookmark no longer exists.", show_alert=True)
        return
    await callback.answer("Marked unread")
    await _refresh_card(
        callback,
        services,
        bookmark,
        page=callback_data.page,
        scope=callback_data.scope,
        tag=callback_data.tag,
        note="Moved back to unread.",
    )


async def archive_bookmark(
    callback: CallbackQuery,
    callback_data: BookmarkCB,
    services: Services,
    app_user,
) -> None:
    if callback.message is not None:
        with contextlib.suppress(Exception):
            await callback.bot.send_chat_action(chat_id=callback.message.chat.id, action="typing")
    outcome = await services.archiver.refresh(app_user.user_id, callback_data.id)
    if outcome is None:
        await callback.answer("That bookmark no longer exists.", show_alert=True)
        return
    await callback.answer("Snapshot refreshed" if outcome.ok else "Refresh failed")
    bookmark = outcome.bookmark
    reader_url = services.reader_url(bookmark) if bookmark.status == "archived" else None
    text = confirmation_text(
        bookmark,
        created=False,
        refreshed=outcome.refreshed,
        error=outcome.error,
    )
    await show_card(
        callback,
        text,
        bookmark_keyboard(
            bookmark,
            reader_url,
            page=callback_data.page,
            scope=callback_data.scope,
            tag=callback_data.tag,
        ),
    )


async def retag_bookmark(
    callback: CallbackQuery,
    callback_data: BookmarkCB,
    services: Services,
    app_user,
) -> None:
    bookmark = await _load(callback, services, app_user, callback_data.id)
    if bookmark is None:
        return
    await callback.answer()
    await show_card(
        callback,
        retag_text(bookmark),
        tag_manage_keyboard(bookmark, page=callback_data.page, scope=callback_data.scope),
    )


async def delete_bookmark(
    callback: CallbackQuery,
    callback_data: BookmarkCB,
    services: Services,
    app_user,
) -> None:
    bookmark = await _load(callback, services, app_user, callback_data.id)
    if bookmark is None:
        return
    await callback.answer()
    text = (
        f"<b>Delete this bookmark?</b>\n\n{escape(bookmark.display_title)}\n\n"
        "The stored snapshot, tags, and highlights will be removed."
    )
    await show_card(
        callback,
        text,
        delete_confirmation_keyboard(
            bookmark,
            page=callback_data.page,
            scope=callback_data.scope,
            tag=callback_data.tag,
        ),
    )


async def confirm_delete(
    callback: CallbackQuery,
    callback_data: BookmarkCB,
    services: Services,
    app_user,
) -> None:
    deleted = await services.bookmarks.delete(callback_data.id, app_user.user_id)
    if not deleted:
        await callback.answer("That bookmark no longer exists.", show_alert=True)
        return
    await callback.answer("Deleted")
    scope = callback_data.scope if callback_data.scope in {"unread", "read", "all"} else "unread"
    await show_card(
        callback,
        "<b>Bookmark deleted.</b>\n\nThe snapshot and its highlights are gone.",
        InlineKeyboardMarkup(
            inline_keyboard=[[_library_button(scope, callback_data.page)]]
        ),
    )


def _library_button(scope: str, page: int) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text="Back to library",
        callback_data=LibraryCB(scope=scope, page=page).pack(),
    )


def build_router() -> Router:
    router = Router(name="bookmarks")
    router.callback_query.register(open_bookmark, BookmarkCB.filter(F.action == "open"))
    router.callback_query.register(mark_read, BookmarkCB.filter(F.action == "mark_read"))
    router.callback_query.register(mark_unread, BookmarkCB.filter(F.action == "mark_unread"))
    router.callback_query.register(archive_bookmark, BookmarkCB.filter(F.action == "archive"))
    router.callback_query.register(retag_bookmark, BookmarkCB.filter(F.action == "retag"))
    router.callback_query.register(delete_bookmark, BookmarkCB.filter(F.action == "delete"))
    router.callback_query.register(
        confirm_delete,
        BookmarkCB.filter(F.action == "confirm_delete"),
    )
    return router
