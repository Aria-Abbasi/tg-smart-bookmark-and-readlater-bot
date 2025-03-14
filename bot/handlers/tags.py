"""Tag listing, tag filtering, and interactive retagging."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from archiver.tagger import extract_hashtags, normalize_tag
from bot.callbacks import TagCB
from bot.handlers.utils import (
    clamp_page,
    require_private_callback,
    require_private_message,
    show_card,
    total_pages,
)
from bot.keyboards import (
    bookmark_keyboard,
    cancel_keyboard,
    library_keyboard,
    tag_manage_keyboard,
    tags_keyboard,
)
from bot.services import Services
from bot.states import FilterStates, TagStates
from bot.texts import (
    bookmark_card,
    escape,
    invalid_tag_text,
    library_text,
    retag_text,
    tag_added_text,
    tag_limit_text,
    tags_text,
)

TAG_PAGE_SIZE = 4


async def render_tag_library(
    services: Services,
    user_id: int,
    tag: str,
    page: int,
    *,
    callback: CallbackQuery | None = None,
    message: Message | None = None,
) -> None:
    total = await services.bookmarks.count_bookmarks(user_id, scope="all", tag=tag)
    pages = total_pages(total, TAG_PAGE_SIZE)
    page = clamp_page(page, pages)
    items = await services.bookmarks.list_bookmarks(
        user_id,
        scope="all",
        tag=tag,
        limit=TAG_PAGE_SIZE,
        offset=page * TAG_PAGE_SIZE,
    )
    reader_urls = {
        item.id: services.reader_url(item) for item in items if item.status == "archived"
    }
    text = library_text(
        items,
        scope="all",
        page=page,
        pages=pages,
        total=total,
        tag=tag,
        page_size=TAG_PAGE_SIZE,
    )
    keyboard = library_keyboard(
        items,
        page=page,
        pages=pages,
        scope="all",
        reader_urls=reader_urls,
        tag=tag,
    )
    if callback is not None:
        await show_card(callback, text, keyboard)
    elif message is not None:
        await message.answer(text, reply_markup=keyboard, disable_web_page_preview=True)


async def _show_retag(
    callback: CallbackQuery,
    services: Services,
    app_user,
    bookmark_id: int,
    page: int,
) -> bool:
    bookmark = await services.bookmarks.get_for_user(bookmark_id, app_user.user_id)
    if bookmark is None:
        await callback.answer("That bookmark no longer exists.", show_alert=True)
        return False
    await show_card(
        callback,
        retag_text(bookmark),
        tag_manage_keyboard(bookmark, page=page),
    )
    return True


async def tags_command(message: Message, services: Services, app_user) -> None:
    if not await require_private_message(message):
        return
    tags = await services.bookmarks.list_tags(app_user.user_id)
    await message.answer(tags_text(tags), reply_markup=tags_keyboard(tags))


async def tag_command(
    message: Message,
    command: CommandObject,
    services: Services,
    app_user,
    state: FSMContext,
) -> None:
    if not await require_private_message(message):
        return
    raw_tag = (command.args or "").strip()
    if not raw_tag:
        await state.set_state(FilterStates.waiting_tag)
        await message.answer(
            "Send a tag name to filter your library, for example python.",
            reply_markup=cancel_keyboard(),
        )
        return
    tag = normalize_tag(raw_tag)
    if not tag:
        await message.answer(invalid_tag_text())
        return
    await render_tag_library(services, app_user.user_id, tag, 0, message=message)


async def tag_filter_message(
    message: Message,
    services: Services,
    app_user,
    state: FSMContext,
) -> None:
    if not await require_private_message(message):
        return
    tag = normalize_tag(message.text or "")
    if not tag:
        await message.answer(invalid_tag_text())
        return
    await state.clear()
    await render_tag_library(services, app_user.user_id, tag, 0, message=message)


async def _hashtag_only(message: Message) -> bool:
    text = message.text or ""
    if not text.lstrip().startswith("#"):
        return False
    if "http://" in text or "https://" in text:
        return False
    return bool(extract_hashtags(text))


async def hashtag_filter(message: Message, services: Services, app_user) -> None:
    if not await require_private_message(message):
        return
    tags = extract_hashtags(message.text or "")
    if not tags:
        return
    await render_tag_library(services, app_user.user_id, tags[0], 0, message=message)


async def tag_list_callback(
    callback: CallbackQuery,
    services: Services,
    app_user,
) -> None:
    if not await require_private_callback(callback):
        return
    tags = await services.bookmarks.list_tags(app_user.user_id)
    await callback.answer()
    await show_card(callback, tags_text(tags), tags_keyboard(tags))


async def tag_filter_callback(
    callback: CallbackQuery,
    callback_data: TagCB,
    services: Services,
    app_user,
) -> None:
    if not await require_private_callback(callback):
        return
    tag = normalize_tag(callback_data.tag)
    if not tag:
        await callback.answer("That tag filter is out of date.", show_alert=True)
        return
    await callback.answer()
    await render_tag_library(
        services,
        app_user.user_id,
        tag,
        callback_data.page,
        callback=callback,
    )


async def tag_manage_callback(
    callback: CallbackQuery,
    callback_data: TagCB,
    services: Services,
    app_user,
) -> None:
    await callback.answer()
    await _show_retag(callback, services, app_user, callback_data.bookmark_id, callback_data.page)


async def tag_toggle_callback(
    callback: CallbackQuery,
    callback_data: TagCB,
    services: Services,
    app_user,
) -> None:
    try:
        bookmark, added = await services.bookmarks.toggle_tag(
            callback_data.bookmark_id,
            app_user.user_id,
            callback_data.tag,
        )
    except ValueError:
        await callback.answer(tag_limit_text(), show_alert=True)
        return
    if bookmark is None:
        await callback.answer("That bookmark no longer exists.", show_alert=True)
        return
    await callback.answer("Tag added" if added else "Tag removed")
    await show_card(
        callback,
        retag_text(bookmark),
        tag_manage_keyboard(bookmark, page=callback_data.page),
    )


async def tag_add_callback(
    callback: CallbackQuery,
    callback_data: TagCB,
    services: Services,
    app_user,
    state: FSMContext,
) -> None:
    bookmark = await services.bookmarks.get_for_user(
        callback_data.bookmark_id,
        app_user.user_id,
    )
    if bookmark is None:
        await callback.answer("That bookmark no longer exists.", show_alert=True)
        return
    await state.set_state(TagStates.waiting_new_tag)
    await state.update_data(tag_bookmark_id=bookmark.id, tag_page=callback_data.page)
    input = (
        f"Send a new tag for {escape(bookmark.display_title)}. "
        "Letters, numbers, and hyphens are allowed."
    )
    await callback.answer()
    if callback.message is not None:
        await callback.message.answer(input, reply_markup=cancel_keyboard())
    else:
        await callback.bot.send_message(
            callback.from_user.id,
            input,
            reply_markup=cancel_keyboard(),
        )


async def tag_new_message(
    message: Message,
    services: Services,
    app_user,
    state: FSMContext,
) -> None:
    if not await require_private_message(message):
        return
    tag = normalize_tag(message.text or "")
    if not tag:
        await message.answer(invalid_tag_text())
        return
    data = await state.get_data()
    bookmark_id = int(data.get("tag_bookmark_id") or 0)
    page = int(data.get("tag_page") or 0)
    try:
        bookmark = await services.bookmarks.add_tag(bookmark_id, app_user.user_id, tag)
    except ValueError:
        await state.clear()
        await message.answer(tag_limit_text())
        return
    await state.clear()
    if bookmark is None:
        await message.answer("That bookmark no longer exists.")
        return
    await message.answer(tag_added_text(tag))
    await message.answer(
        retag_text(bookmark),
        reply_markup=tag_manage_keyboard(bookmark, page=page),
    )


async def tag_done_callback(
    callback: CallbackQuery,
    callback_data: TagCB,
    services: Services,
    app_user,
) -> None:
    bookmark = await services.bookmarks.get_for_user(
        callback_data.bookmark_id,
        app_user.user_id,
    )
    if bookmark is None:
        await callback.answer("That bookmark no longer exists.", show_alert=True)
        return
    reader_url = services.reader_url(bookmark) if bookmark.status == "archived" else None
    await callback.answer()
    await show_card(
        callback,
        bookmark_card(bookmark, reader_url),
        bookmark_keyboard(bookmark, reader_url, page=callback_data.page),
    )


def build_router() -> Router:
    router = Router(name="tags")
    router.message.register(tags_command, Command("tags"))
    router.message.register(tag_command, Command("tag"))
    router.message.register(tag_filter_message, FilterStates.waiting_tag)
    router.message.register(hashtag_filter, _hashtag_only)
    router.callback_query.register(tag_list_callback, TagCB.filter(F.action == "list"))
    router.callback_query.register(
        tag_filter_callback,
        TagCB.filter(F.action.in_({"filter", "page"})),
    )
    router.callback_query.register(tag_manage_callback, TagCB.filter(F.action == "manage"))
    router.callback_query.register(tag_toggle_callback, TagCB.filter(F.action == "toggle"))
    router.callback_query.register(tag_add_callback, TagCB.filter(F.action == "add"))
    router.message.register(tag_new_message, TagStates.waiting_new_tag)
    router.callback_query.register(tag_done_callback, TagCB.filter(F.action == "done"))
    return router
