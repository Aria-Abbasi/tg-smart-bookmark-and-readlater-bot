"""Full-text search with FSM-backed pagination."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.callbacks import NavCB, SearchCB
from bot.handlers.utils import (
    clamp_page,
    require_private_callback,
    require_private_message,
    show_card,
    total_pages,
)
from bot.keyboards import cancel_keyboard, search_keyboard
from bot.services import Services
from bot.states import SearchStates
from bot.texts import search_text

SEARCH_PAGE_SIZE = 5


async def _send_results(
    message: Message,
    services: Services,
    user_id: int,
    query: str,
    state: FSMContext,
) -> None:
    hits, total = await services.bookmarks.search(
        user_id,
        query,
        limit=SEARCH_PAGE_SIZE,
        offset=0,
    )
    pages = total_pages(total, SEARCH_PAGE_SIZE)
    reader_urls = {
        hit.bookmark.id: services.reader_url(hit.bookmark) for hit in hits
    }
    await state.update_data(search_query=query)
    await message.answer(
        search_text(
            query,
            hits,
            page=0,
            pages=pages,
            total=total,
            page_size=SEARCH_PAGE_SIZE,
        ),
        reply_markup=search_keyboard(hits, page=0, pages=pages, reader_urls=reader_urls),
        disable_web_page_preview=True,
    )


async def search_command(
    message: Message,
    command: CommandObject,
    services: Services,
    app_user,
    state: FSMContext,
) -> None:
    if not await require_private_message(message):
        return
    query = (command.args or "").strip()
    if not query:
        await state.set_state(SearchStates.waiting_query)
        await message.answer(
            "Send the words you want to find in your archived articles.",
            reply_markup=cancel_keyboard(),
        )
        return
    await _send_results(message, services, app_user.user_id, query, state)


async def search_query_message(
    message: Message,
    services: Services,
    app_user,
    state: FSMContext,
) -> None:
    if not await require_private_message(message):
        return
    query = (message.text or "").strip()
    if not query or query.startswith("/"):
        await message.answer("Send search words, or use /cancel to stop.")
        return
    await _send_results(message, services, app_user.user_id, query, state)


async def search_page(
    callback: CallbackQuery,
    callback_data: SearchCB,
    services: Services,
    app_user,
    state: FSMContext,
) -> None:
    if not await require_private_callback(callback):
        return
    data = await state.get_data()
    query = data.get("search_query")
    if not query:
        await callback.answer(
            "That search expired. Start a new one with /search.",
            show_alert=True,
        )
        return
    hits, total = await services.bookmarks.search(
        app_user.user_id,
        query,
        limit=SEARCH_PAGE_SIZE,
        offset=max(callback_data.page, 0) * SEARCH_PAGE_SIZE,
    )
    pages = total_pages(total, SEARCH_PAGE_SIZE)
    page = clamp_page(callback_data.page, pages)
    if page != callback_data.page:
        hits, total = await services.bookmarks.search(
            app_user.user_id,
            query,
            limit=SEARCH_PAGE_SIZE,
            offset=page * SEARCH_PAGE_SIZE,
        )
    reader_urls = {hit.bookmark.id: services.reader_url(hit.bookmark) for hit in hits}
    await callback.answer()
    await show_card(
        callback,
        search_text(
            query,
            hits,
            page=page,
            pages=pages,
            total=total,
            page_size=SEARCH_PAGE_SIZE,
        ),
        search_keyboard(hits, page=page, pages=pages, reader_urls=reader_urls),
    )


async def new_search_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_private_callback(callback):
        return
    await state.set_state(SearchStates.waiting_query)
    await callback.answer()
    input = "Send the words you want to find in your archived articles."
    if callback.message is not None:
        await callback.message.answer(input, reply_markup=cancel_keyboard())
    else:
        await callback.bot.send_message(
            callback.from_user.id,
            input,
            reply_markup=cancel_keyboard(),
        )


def build_router() -> Router:
    router = Router(name="search")
    router.message.register(search_command, Command("search"))
    router.message.register(search_query_message, SearchStates.waiting_query)
    router.callback_query.register(search_page, SearchCB.filter())
    router.callback_query.register(new_search_callback, NavCB.filter(F.target == "search"))
    return router
