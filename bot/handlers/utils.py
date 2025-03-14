"""Shared handler helpers for privacy checks and resilient message editing."""

from __future__ import annotations

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

PRIVATE_ONLY_TEXT = (
    "For privacy, open a private chat with me to browse your library. "
    "Sharing links in groups still works."
)


async def require_private_message(message: Message) -> bool:
    if message.chat.type == "private":
        return True
    await message.answer(PRIVATE_ONLY_TEXT)
    return False


async def require_private_callback(callback: CallbackQuery) -> bool:
    if callback.message is None or callback.message.chat.type == "private":
        return True
    await callback.answer(PRIVATE_ONLY_TEXT, show_alert=True)
    return False


async def show_card(
    callback: CallbackQuery,
    text: str,
    keyboard: InlineKeyboardMarkup | None,
) -> None:
    message = callback.message
    if message is None:
        await callback.bot.send_message(
            callback.from_user.id,
            text,
            reply_markup=keyboard,
            disable_web_page_preview=True,
        )
        return
    if message.text == text:
        try:
            await message.edit_reply_markup(reply_markup=keyboard)
        except TelegramBadRequest:
            await message.answer(text, reply_markup=keyboard, disable_web_page_preview=True)
        return
    try:
        await message.edit_text(
            text,
            reply_markup=keyboard,
            disable_web_page_preview=True,
        )
    except TelegramBadRequest:
        await message.answer(text, reply_markup=keyboard, disable_web_page_preview=True)


async def answer_callback(callback: CallbackQuery, text: str, alert: bool = False) -> None:
    try:
        await callback.answer(text, show_alert=alert)
    except TelegramBadRequest:
        await callback.answer()


async def send_typing(message: Message) -> None:
    try:
        await message.bot.send_chat_action(chat_id=message.chat.id, action="typing")
    except TelegramBadRequest:
        return


def clamp_page(page: int, pages: int) -> int:
    if pages <= 0:
        return 0
    return max(0, min(page, pages - 1))


def total_pages(total: int, page_size: int) -> int:
    if total <= 0:
        return 1
    return (total + page_size - 1) // page_size

