"""Process entrypoint: Telegram polling, embedded reader API, and scheduler."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import signal
import sys

import uvicorn

from archiver.fetch import Fetcher
from archiver.service import Archiver
from bot.digest import DigestService
from bot.factory import create_bot, create_dispatcher, set_bot_commands
from bot.services import Services
from config import ConfigError, Settings
from db.bookmark_store import BookmarkStore
from db.database import Database
from db.user_store import UserStore
from logging_setup import configure_logging
from scheduler.jobs import build_scheduler
from web.app import WebContext, create_app
from web.security import LinkSigner

logger = logging.getLogger("readlater")


class EmbeddedServer(uvicorn.Server):
    """Uvicorn server that leaves signal handling to the process entrypoint."""

    def install_signal_handlers(self) -> None:
        return None


async def run(settings: Settings) -> None:
    configure_logging(settings.log_level, settings.log_json)
    settings.require_bot_token()
    secret = settings.resolve_signing_secret()
    database = Database(settings.database_file)
    await database.initialize()
    users = UserStore(database)
    bookmarks = BookmarkStore(database)
    await bookmarks.fail_stale_pending()
    signer = LinkSigner(secret, ttl_seconds=settings.signed_url_ttl_seconds)
    services = Services(
        settings=settings,
        users=users,
        bookmarks=bookmarks,
        archiver=Archiver(bookmarks, settings, fetcher=Fetcher(settings)),
        signer=signer,
    )
    bot = create_bot(settings)
    dispatcher = create_dispatcher(services)
    await set_bot_commands(bot)
    digest_service = DigestService(services)
    scheduler = build_scheduler(services, digest_service, bot)
    scheduler.start()
    app = create_app(
        WebContext(
            database=database,
            bookmarks=bookmarks,
            signer=signer,
            settings=settings,
        )
    )
    server = EmbeddedServer(
        uvicorn.Config(
            app,
            host=settings.web_host,
            port=settings.web_port,
            log_config=None,
            access_log=False,
            server_header=False,
        )
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for handled_signal in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(RuntimeError):
            loop.add_signal_handler(handled_signal, stop.set)
    polling_task = asyncio.create_task(
        dispatcher.start_polling(bot, handle_signals=False),
        name="telegram-polling",
    )
    web_task = asyncio.create_task(server.serve(), name="web-reader")
    stop_task = asyncio.create_task(stop.wait(), name="shutdown-signal")
    logger.info("runtime_started", extra={"status": "ok"})
    try:
        done, _pending = await asyncio.wait(
            {stop_task, polling_task, web_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for finished in done:
            if finished is stop_task:
                continue
            error = finished.exception()
            if error is not None:
                logger.error(
                    "runtime_task_failed",
                    exc_info=(type(error), error, error.__traceback__),
                    extra={"status": "error"},
                )
    finally:
        server.should_exit = True
        stop_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, asyncio.TimeoutError):
            await asyncio.wait_for(stop_task, timeout=1)
        await asyncio.wait_for(
            _shutdown_polling(polling_task),
            timeout=10,
        )
        with contextlib.suppress(asyncio.CancelledError, asyncio.TimeoutError):
            await asyncio.wait_for(web_task, timeout=10)
        scheduler.shutdown(wait=False)
        await bot.session.close()
        await database.close()
        logger.info("runtime_stopped", extra={"status": "ok"})


async def _shutdown_polling(task: asyncio.Task) -> None:
    if task.done():
        with contextlib.suppress(asyncio.CancelledError, Exception):
            task.result()
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await task


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tg-smart-bookmark-and-readlater-bot",
        description="Archive shared links, search them, and serve a private reader.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate configuration and exit without starting long-lived processes.",
    )
    args = parser.parse_args(argv)
    try:
        settings = Settings.from_env()
        if args.check:
            settings.require_bot_token()
            settings.resolve_signing_secret()
            print(json.dumps({"status": "ok", "config": settings.describe()}, indent=2))
            return 0
        asyncio.run(run(settings))
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
