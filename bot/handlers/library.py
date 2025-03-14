"""Library, random pick, and reading statistics handlers."""

from __future__ import annotations

import random

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from bot.callbacks import LibraryCB, NavCB
from bot.handlers.utils import (
    clamp_page,
    require_private_callback,
    require_private_message,
    show_card,
    total_pages,
)
from bot.keyboards import bookmark_keyboard, library_keyboard
from bot.services import Services
from bot.texts import bookmark_card, library_text, stats_text

LIBRARY_SCOPES = {"unread", "read", "all"}


async def render_library(
    target: Message | None,
    services: Services,
    user_id: int,
    scope: str,
    page: int,
    *,
    callback: CallbackQuery | None = None,
) -> None:
    page_size = services.library_page_size
    total = await services.bookmarks.count_bookmarks(user_id, scope=scope)
    pages = total_pages(total, page_size)
    page = clamp_page(page, pages)
    items = await services.bookmarks.list_bookmarks(
        user_id,
        scope=scope,
        limit=page_size,
        offset=page * page_size,
    )
    reader_urls = {
        item.id: services.reader_url(item) for item in items if item.status == "archived"
    }
    text = library_text(
        items,
        scope=scope,
        page=page,
        pages=pages,
        total=total,
        page_size=page_size,
    )
    keyboard = library_keyboard(
        items,
        page=page,
        pages=pages,
        scope=scope,
        reader_urls=reader_urls,
    )
    if callback is not None:
        await show_card(callback, text, keyboard)
    elif target is not None:
        await target.answer(text, reply_markup=keyboard, disable_web_page_preview=True)


async def library_command(
    message: Message,
    command: CommandObject,
    services: Services,
    app_user,
) -> None:
    if not await require_private_message(message):
        return
    scope = (command.args or "unread").strip().lower()
    if scope not in {"unread", "all"}:
        await message.answer("Usage: /library [unread|all]")
        return
    await render_library(message, services, app_user.user_id, scope, 0)


async def unread_command(message: Message, services: Services, app_user) -> None:
    if not await require_private_message(message):
        return
    await render_library(message, services, app_user.user_id, "unread", 0)


async def random_command(message: Message, services: Services, app_user) -> None:
    if not await require_private_message(message):
        return
    items = await services.bookmarks.list_bookmarks(
        app_user.user_id,
        scope="unread",
        limit=50,
    )
    if not items:
        await message.answer(
            "No unread articles to pick from. Share a link or open /library to see everything."
        )
        return
    bookmark = random.choice(items)
    reader_url = services.reader_url(bookmark)
    await message.answer(
        bookmark_card(bookmark, reader_url),
        reply_markup=bookmark_keyboard(bookmark, reader_url, scope="unread"),
        disable_web_page_preview=True,
    )


async def stats_command(message: Message, services: Services, app_user) -> None:
    if not await require_private_message(message):
        return
    stats = await services.bookmarks.stats(app_user.user_id)
    await message.answer(stats_text(stats))


async def library_callback(
    callback: CallbackQuery,
    callback_data: LibraryCB,
    services: Services,
    app_user,
) -> None:
    if not await require_private_callback(callback):
        return
    if callback_data.scope not in LIBRARY_SCOPES:
        await callback.answer("That library view is out of date.", show_alert=True)
        return
    await callback.answer()
    await render_library(
        None,
        services,
        app_user.user_id,
        callback_data.scope,
        callback_data.page,
        callback=callback,
    )


async def random_callback(
    callback: CallbackQuery,
    services: Services,
    app_user,
) -> None:
    if not await require_private_callback(callback):
        return
    items = await services.bookmarks.list_bookmarks(
        app_user.user_id,
        scope="unread",
        limit=50,
    )
    if not items:
        await callback.answer("No unread articles yet. Share a link first.", show_alert=True)
        return
    await callback.answer()
    bookmark = random.choice(items)
    reader_url = services.reader_url(bookmark)
    await show_card(
        callback,
        bookmark_card(bookmark, reader_url),
        bookmark_keyboard(bookmark, reader_url, scope="unread"),
    )


def build_router() -> Router:
    router = Router(name="library")
    router.message.register(library_command, Command("library"))
    router.message.register(unread_command, Command("unread"))
    router.message.register(random_command, Command("random"))
    router.message.register(stats_command, Command("stats"))
    router.callback_query.register(library_callback, LibraryCB.filter())
    router.callback_query.register(random_callback, NavCB.filter(F.target == "random"))
    return router
