"""APScheduler configuration and the stale-snapshot refresh job."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from bot.digest import DigestService
from bot.services import Services

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RefreshResult:
    scanned: int
    refreshed: int
    failed: int


class RefreshJob:
    """Re-fetch the oldest archived snapshots without deleting good copies."""

    def __init__(self, services: Services) -> None:
        self._services = services

    async def run(self, now: datetime | None = None, limit: int = 5) -> RefreshResult:
        current = now or self._services.now()
        stale = await self._services.bookmarks.list_stale(
            now=current,
            older_than_days=self._services.settings.stale_refresh_days,
            limit=limit,
        )
        refreshed = failed = 0
        for bookmark in stale:
            outcome = await self._services.archiver.refresh(bookmark.user_id, bookmark.id)
            if outcome is None or outcome.error:
                failed += 1
                logger.warning(
                    "stale_refresh_failed",
                    extra={"user_id": bookmark.user_id, "bookmark_id": bookmark.id},
                )
            elif outcome.refreshed:
                refreshed += 1
        return RefreshResult(scanned=len(stale), refreshed=refreshed, failed=failed)


def build_scheduler(
    services: Services,
    digest_service: DigestService,
    bot: Bot,
    refresh_job: RefreshJob | None = None,
) -> AsyncIOScheduler:
    settings = services.settings
    scheduler = AsyncIOScheduler(timezone=settings.timezone)
    job = refresh_job or RefreshJob(services)

    async def weekly_digest() -> None:
        result = await digest_service.run_weekly(bot)
        logger.info(
            "weekly_digest_finished",
            extra={"status": f"sent={result.users_sent} skipped={result.users_skipped}"},
        )

    async def refresh_snapshots() -> None:
        result = await job.run()
        logger.info(
            "snapshot_refresh_finished",
            extra={"status": f"refreshed={result.refreshed} failed={result.failed}"},
        )

    scheduler.add_job(
        weekly_digest,
        CronTrigger(
            day_of_week=settings.digest_weekday,
            hour=settings.digest_hour,
            minute=settings.digest_minute,
            timezone=settings.timezone,
        ),
        id="weekly-digest",
        name="Weekly reading digest",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        refresh_snapshots,
        CronTrigger(hour=3, minute=30, timezone=settings.timezone),
        id="stale-snapshot-refresh",
        name="Refresh stale snapshots",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=3600,
    )
    return scheduler
