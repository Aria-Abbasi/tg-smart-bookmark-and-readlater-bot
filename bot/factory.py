"""Bot and Dispatcher composition with routers, middleware, and error handling."""

from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BotCommand, ErrorEvent

from bot.handlers import bookmarks, common, digest, fallback, library, search, share, tags
from bot.middlewares import AccessMiddleware
from bot.services import Services
from bot.texts import error_text

logger = logging.getLogger(__name__)

BOT_COMMANDS = (
    BotCommand(command="start", description="Welcome and quick actions"),
    BotCommand(command="help", description="Command reference"),
    BotCommand(command="library", description="Browse saved articles"),
    BotCommand(command="unread", description="Open the unread shelf"),
    BotCommand(command="search", description="Search archived article text"),
    BotCommand(command="tags", description="List tags"),
    BotCommand(command="tag", description="Filter by tag"),
    BotCommand(command="digest", description="Send the reading digest"),
    BotCommand(command="random", description="Pick a random unread article"),
    BotCommand(command="stats", description="Reading statistics"),
    BotCommand(command="cancel", description="Cancel the current input"),
)


def create_bot(settings) -> Bot:
    return Bot(
        token=settings.require_bot_token(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )


async def set_bot_commands(bot: Bot) -> None:
    await bot.set_my_commands(list(BOT_COMMANDS))


async def handle_error(event: ErrorEvent) -> bool:
    update = event.update
    logger.error(
        "update_failed",
        exc_info=(type(event.exception), event.exception, event.exception.__traceback__),
        extra={"status": "error"},
    )
    try:
        if update.callback_query is not None:
            await update.callback_query.answer(error_text(), show_alert=True)
        elif update.message is not None:
            await update.message.answer(error_text())
    except TelegramAPIError:
        logger.warning("error_notification_failed", extra={"status": "error"})
    return True


def create_dispatcher(services: Services) -> Dispatcher:
    dispatcher = Dispatcher()
    access = AccessMiddleware(services)
    dispatcher.message.outer_middleware(access)
    dispatcher.callback_query.outer_middleware(access)
    dispatcher.include_router(common.build_router())
    dispatcher.include_router(library.build_router())
    dispatcher.include_router(search.build_router())
    dispatcher.include_router(tags.build_router())
    dispatcher.include_router(digest.build_router())
    dispatcher.include_router(bookmarks.build_router())
    dispatcher.include_router(share.build_router())
    dispatcher.include_router(fallback.build_router())
    dispatcher.errors.register(handle_error)
    logger.info("dispatcher_ready", extra={"status": "ok"})
    return dispatcher


def dispatcher_router_names(dispatcher: Dispatcher) -> list[str]:
    return [router.name for router in dispatcher.sub_routers]


def command_names() -> list[str]:
    return [command.command for command in BOT_COMMANDS]
