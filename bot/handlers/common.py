"""Start, help, and cancellation handlers."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.callbacks import NavCB
from bot.keyboards import help_keyboard, start_keyboard
from bot.services import Services
from bot.texts import cancelled_text, help_text, start_text


async def start(message: Message, app_user, services: Services) -> None:
    await message.answer(
        start_text(app_user.first_name),
        reply_markup=start_keyboard(),
        disable_web_page_preview=True,
    )


async def help_command(message: Message) -> None:
    await message.answer(help_text(), reply_markup=help_keyboard(), disable_web_page_preview=True)


async def cancel_command(message: Message, state: FSMContext) -> None:
    active = await state.get_state()
    await state.clear()
    text = cancelled_text() if active else "Nothing is in progress. Use /help to see commands."
    await message.answer(text)


async def help_callback(callback: CallbackQuery) -> None:
    await callback.answer()
    if callback.message is not None:
        await callback.message.edit_text(
            help_text(),
            reply_markup=help_keyboard(),
            disable_web_page_preview=True,
        )


async def cancel_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer("Cancelled")
    if callback.message is not None:
        try:
            await callback.message.edit_text(cancelled_text(), reply_markup=None)
        except Exception:
            await callback.message.answer(cancelled_text())




def build_router() -> Router:
    router = Router(name="common")
    router.message.register(start, CommandStart())
    router.message.register(help_command, Command("help"))
    router.message.register(cancel_command, Command("cancel"))
    router.callback_query.register(help_callback, NavCB.filter(F.target == "help"))
    router.callback_query.register(cancel_callback, NavCB.filter(F.target == "cancel"))
    return router
