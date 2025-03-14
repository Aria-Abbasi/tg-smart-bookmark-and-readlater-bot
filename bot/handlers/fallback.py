"""Catch-all handlers for stale callbacks and unrecognized messages."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message


async def stale_callback(callback: CallbackQuery) -> None:
    await callback.answer(
        "This button is out of date. Open /library or /help to continue.",
        show_alert=True,
    )


async def unknown_text(message: Message) -> None:
    if message.chat.type != "private":
        return
    if message.text and message.text.startswith("/"):
        await message.answer(
            "I do not know that command. Use /help for the command list, or share an article link."
        )
        return
    await message.answer(
        "I archive article links. Share an http(s) URL, or use /help to see commands."
    )


def build_router() -> Router:
    router = Router(name="fallback")
    router.callback_query.register(stale_callback)
    router.message.register(unknown_text, F.text)
    return router
