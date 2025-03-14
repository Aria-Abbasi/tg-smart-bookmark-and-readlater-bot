"""Weekly and on-demand digest delivery with per-week idempotency."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from bot.keyboards import digest_keyboard
from bot.services import Services
from bot.texts import digest_card, digest_intro
from time_utils import local_week_start

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ManualDigestResult:
    found: int
    sent: int


@dataclass(frozen=True, slots=True)
class WeeklyDigestResult:
    users_processed: int = 0
    users_sent: int = 0
    users_skipped: int = 0
    users_failed: int = 0
    articles_sent: int = 0


class DigestService:
    def __init__(self, services: Services) -> None:
        self._services = services

    async def collect(self, user_id: int, now: datetime | None = None):
        return await self._services.bookmarks.digest_candidates(
            user_id=user_id,
            now=now or self._services.now(),
            limit=self._services.settings.digest_articles,
        )

    async def _deliver(self, bot: Bot, user_id: int, articles) -> list[int]:
        await bot.send_message(
            chat_id=user_id,
            text=digest_intro(len(articles)),
            disable_web_page_preview=True,
        )
        sent_ids: list[int] = []
        for bookmark in articles:
            reader_url = self._services.reader_url(bookmark)
            try:
                await bot.send_message(
                    chat_id=user_id,
                    text=digest_card(bookmark, reader_url),
                    reply_markup=digest_keyboard(bookmark, reader_url),
                    disable_web_page_preview=True,
                )
                sent_ids.append(bookmark.id)
            except TelegramAPIError:
                logger.warning(
                    "digest_card_failed",
                    extra={"user_id": user_id, "bookmark_id": bookmark.id},
                )
        return sent_ids

    async def send_manual(
        self,
        bot: Bot,
        user_id: int,
        now: datetime | None = None,
    ) -> ManualDigestResult:
        articles = await self.collect(user_id, now=now)
        if not articles:
            return ManualDigestResult(found=0, sent=0)
        sent_ids = await self._deliver(bot, user_id, articles)
        return ManualDigestResult(found=len(articles), sent=len(sent_ids))

    async def run_weekly(
        self,
        bot: Bot,
        now: datetime | None = None,
    ) -> WeeklyDigestResult:
        current = now or self._services.now()
        settings = self._services.settings
        week_start = local_week_start(current, settings.timezone)
        processed = sent_users = skipped = failed = articles_sent = 0
        for user in await self._services.users.list_digest_users():
            if not settings.is_user_allowed(user.user_id):
                continue
            processed += 1
            if await self._services.bookmarks.digest_exists(user.user_id, week_start):
                skipped += 1
                continue
            articles = await self.collect(user.user_id, now=current)
            if not articles:
                continue
            try:
                sent_ids = await self._deliver(bot, user.user_id, articles)
            except TelegramAPIError:
                failed += 1
                logger.warning("digest_delivery_failed", extra={"user_id": user.user_id})
                continue
            articles_sent += len(sent_ids)
            if sent_ids:
                recorded = await self._services.bookmarks.record_digest(
                    user.user_id,
                    week_start,
                    sent_ids,
                    now=current,
                )
                if recorded:
                    sent_users += 1
        return WeeklyDigestResult(
            users_processed=processed,
            users_sent=sent_users,
            users_skipped=skipped,
            users_failed=failed,
            articles_sent=articles_sent,
        )


