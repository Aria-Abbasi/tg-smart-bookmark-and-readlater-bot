"""Access control and dependency injection middleware."""

from __future__ import annotations

import logging
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from bot.services import Services

logger = logging.getLogger(__name__)

DENIED_TEXT = "This bot is private. Ask the operator to add your Telegram account to the allowlist."


class AccessMiddleware(BaseMiddleware):
    """Block users outside the allowlist and attach the shared services container."""

    def __init__(self, services: Services) -> None:
        self._services = services

    async def __call__(
        self,
        handler,
        event: TelegramObject,
        data: dict[str, Any],
    ):
        user = data.get("event_from_user")
        if user is None or user.is_bot:
            return None
        if not self._services.settings.is_user_allowed(user.id):
            logger.info("access_denied", extra={"user_id": user.id})
            if isinstance(event, CallbackQuery):
                await event.answer(DENIED_TEXT, show_alert=True)
            elif isinstance(event, Message):
                await event.answer(DENIED_TEXT)
            return None
        data["services"] = self._services
        data["app_user"] = await self._services.users.ensure_user(
            user.id,
            username=user.username,
            first_name=user.first_name,
            now=self._services.now(),
        )
        return await handler(event, data)
