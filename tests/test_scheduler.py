"""Weekly digest delivery, scheduler wiring, and stale snapshot refresh."""

from __future__ import annotations

from datetime import UTC, timedelta

from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramAPIError
from aiogram.methods import SendMessage
from conftest import NOW, USER_ID, FakeFetcher, RecordingSession, sample_fetch_result

from archiver.fetch import FetchError
from bot.digest import DigestService
from scheduler.jobs import RefreshJob, build_scheduler
from time_utils import local_week_start


async def test_weekly_digest_sends_three_and_is_idempotent(
    services,
    users,
    make_bookmark,
    bot,
    session,
) -> None:
    await users.ensure_user(USER_ID)
    for index in range(5):
        await make_bookmark(title=f"Unread {index}", saved_at=NOW - timedelta(days=index + 1))
    digest = DigestService(services)
    result = await digest.run_weekly(bot, now=NOW)
    assert result.users_sent == 1
    assert result.articles_sent == 3
    assert len(session.sent_texts()) == 4
    week = local_week_start(NOW, services.settings.timezone)
    assert await services.bookmarks.digest_exists(USER_ID, week)
    sent_after_first = len(session.sent_texts())
    second = await digest.run_weekly(bot, now=NOW)
    assert second.users_skipped == 1
    assert second.articles_sent == 0
    assert len(session.sent_texts()) == sent_after_first


async def test_weekly_digest_skips_empty_backlog(
    services,
    users,
    bot,
    session,
) -> None:
    await users.ensure_user(USER_ID)
    result = await DigestService(services).run_weekly(bot, now=NOW)
    assert result.users_processed == 1
    assert result.users_sent == 0
    assert session.sent_texts() == []
    week = local_week_start(NOW, services.settings.timezone)
    assert not await services.bookmarks.digest_exists(USER_ID, week)


async def test_weekly_digest_skips_recently_digested_articles(
    services,
    users,
    make_bookmark,
    bot,
    session,
) -> None:
    await users.ensure_user(USER_ID)
    recently = await make_bookmark(title="Recently digested")
    await make_bookmark(title="Fresh")
    await services.bookmarks.record_digest(USER_ID, "2025-03-03", [recently.id], now=NOW)
    result = await DigestService(services).run_weekly(bot, now=NOW)
    assert result.articles_sent == 1
    cards = [text for text in session.sent_texts() if "Fresh" in text]
    assert cards
    assert not any("Recently digested" in text for text in session.sent_texts())


async def test_weekly_digest_respects_disabled_users(
    services,
    users,
    make_bookmark,
    bot,
    session,
) -> None:
    await users.ensure_user(USER_ID)
    await users.set_digest_enabled(USER_ID, False)
    await make_bookmark(title="Disabled user article")
    result = await DigestService(services).run_weekly(bot, now=NOW)
    assert result.users_processed == 0
    assert session.sent_texts() == []


async def test_manual_digest_does_not_mark_the_week(
    services,
    users,
    make_bookmark,
    bot,
    session,
) -> None:
    await users.ensure_user(USER_ID)
    await make_bookmark(title="Manual article")
    digest = DigestService(services)
    result = await digest.send_manual(bot, USER_ID, now=NOW)
    assert result.found == 1
    assert result.sent == 1
    assert "Manual article" in session.sent_texts()[-1]
    assert not await services.bookmarks.digest_exists(USER_ID, local_week_start(NOW, UTC))
    empty = await digest.send_manual(bot, 999, now=NOW)
    assert empty.found == 0


async def test_weekly_digest_skips_users_outside_the_allowlist(
    services,
    users,
    make_bookmark,
    bot,
    session,
) -> None:
    await users.ensure_user(999)
    await make_bookmark(user_id=999, title="Removed user article")
    result = await DigestService(services).run_weekly(bot, now=NOW)
    assert result.users_processed == 0
    assert session.sent_texts() == []


async def test_weekly_digest_records_only_delivered_ids(
    services,
    users,
    make_bookmark,
    bot,
) -> None:
    await users.ensure_user(USER_ID)
    first = await make_bookmark(title="First card", saved_at=NOW - timedelta(days=3))
    second = await make_bookmark(title="Second card", saved_at=NOW - timedelta(days=2))
    third = await make_bookmark(title="Third card", saved_at=NOW - timedelta(days=1))
    bot.session = PartialFailureSession("Second card")
    result = await DigestService(services).run_weekly(bot, now=NOW)
    assert result.articles_sent == 2
    week = local_week_start(NOW, services.settings.timezone)
    assert await services.bookmarks.digest_exists(USER_ID, week)
    first_after = await services.bookmarks.get_for_user(first.id, USER_ID)
    second_after = await services.bookmarks.get_for_user(second.id, USER_ID)
    third_after = await services.bookmarks.get_for_user(third.id, USER_ID)
    assert first_after is not None and first_after.last_digested_at is not None
    assert second_after is not None and second_after.last_digested_at is None
    assert third_after is not None and third_after.last_digested_at is not None


async def test_digest_records_only_after_successful_delivery(
    services,
    users,
    make_bookmark,
    bot,
) -> None:
    await users.ensure_user(USER_ID)
    await make_bookmark(title="Will fail")
    failing = FailingSession()
    session = failing
    bot.session = session
    result = await DigestService(services).run_weekly(bot, now=NOW)
    assert result.users_failed == 1
    assert not await services.bookmarks.digest_exists(
        USER_ID,
        local_week_start(NOW, services.settings.timezone),
    )


def test_scheduler_registers_digest_and_refresh_jobs(services, bot) -> None:
    digest = DigestService(services)
    scheduler = build_scheduler(services, digest, bot)
    jobs = {job.id: job for job in scheduler.get_jobs()}
    assert set(jobs) == {"weekly-digest", "stale-snapshot-refresh"}
    digest_trigger = jobs["weekly-digest"].trigger
    assert f"day_of_week='{services.settings.digest_weekday}'" in str(digest_trigger)
    assert str(digest_trigger.timezone) == services.settings.digest_timezone


async def test_refresh_job_updates_stale_snapshots(
    make_services,
    users,
    bookmarks,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    stale = await make_bookmark(
        title="Old snapshot",
        saved_at=NOW - timedelta(days=45),
    )
    fresh = await make_bookmark(title="Fresh snapshot", saved_at=NOW - timedelta(days=2))
    updated_html = (
        "<html><head><title>Refreshed title</title></head><body><article>"
        "<h1>Refreshed title</h1><p>Refreshed body text with enough content for extraction.</p>"
        "</article></body></html>"
    )
    services = make_services(FakeFetcher(sample_fetch_result(updated_html)))
    result = await RefreshJob(services).run(now=NOW)
    assert result.scanned == 1
    assert result.refreshed == 1
    assert (await bookmarks.get_for_user(stale.id, USER_ID)).title == "Refreshed title"
    assert (await bookmarks.get_for_user(fresh.id, USER_ID)).title == "Fresh snapshot"


async def test_refresh_job_keeps_snapshot_on_failure(
    make_services,
    users,
    bookmarks,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    stale = await make_bookmark(title="Keep me", saved_at=NOW - timedelta(days=45))
    services = make_services(FakeFetcher(error=FetchError("network failure")))
    result = await RefreshJob(services).run(now=NOW)
    assert result.scanned == 1
    assert result.failed == 1
    current = await bookmarks.get_for_user(stale.id, USER_ID)
    assert current is not None
    assert current.title == "Keep me"
    assert current.status == "archived"


async def test_refresh_job_respects_limit(
    make_services,
    users,
    make_bookmark,
) -> None:
    await users.ensure_user(USER_ID)
    for index in range(4):
        await make_bookmark(title=f"Stale {index}", saved_at=NOW - timedelta(days=60))
    services = make_services()
    result = await RefreshJob(services).run(now=NOW, limit=2)
    assert result.scanned == 2


class PartialFailureSession(RecordingSession):
    def __init__(self, fail_fragment: str) -> None:
        super().__init__()
        self.fail_fragment = fail_fragment

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, SendMessage) and self.fail_fragment in (method.text or ""):
            self.requests.append(method)
            raise TelegramAPIError(method=method, message="simulated card failure")
        return await super().make_request(bot, method, timeout=timeout)


class FailingSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[object] = []

    async def make_request(self, bot, method, timeout=None):
        self.requests.append(method)
        raise TelegramAPIError(method=method, message="simulated failure")

    async def stream_content(self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        yield b""

    async def close(self) -> None:
        return None
