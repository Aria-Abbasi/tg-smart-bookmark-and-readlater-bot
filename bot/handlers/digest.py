"""On-demand digest command and digest-card actions."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.callbacks import DigestCB
from bot.digest import DigestService
from bot.handlers.utils import show_card
from bot.services import Services
from bot.texts import bookmark_card, digest_intro


async def digest_command(message: Message, services: Services, app_user) -> None:
    if message.chat.type != "private":
        await message.answer("Open a private chat with me to receive your digest.")
        return
    result = await DigestService(services).send_manual(message.bot, app_user.user_id)
    if result.found == 0:
        await message.answer(digest_intro(0))


async def digest_mark_read(
    callback: CallbackQuery,
    callback_data: DigestCB,
    services: Services,
    app_user,
) -> None:
    bookmark = await services.bookmarks.mark_read(
        callback_data.id,
        app_user.user_id,
        read=True,
    )
    if bookmark is None:
        await callback.answer("That article is no longer in your library.", show_alert=True)
        return
    await callback.answer("Marked read")
    reader_url = services.reader_url(bookmark)
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Read online", url=reader_url)]]
    )
    await show_card(
        callback,
        bookmark_card(bookmark, reader_url, note="Marked as read."),
        keyboard,
    )


def build_router() -> Router:
    router = Router(name="digest")
    router.message.register(digest_command, Command("digest"))
    router.callback_query.register(
        digest_mark_read,
        DigestCB.filter(F.action == "mark_read"),
    )
    return router
