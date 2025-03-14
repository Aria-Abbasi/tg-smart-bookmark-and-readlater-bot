"""Link-sharing handler that archives read-later snapshots."""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.types import Message

from archiver.tagger import extract_hashtags
from archiver.urls import InvalidUrlError, extract_urls
from bot.handlers.utils import send_typing
from bot.keyboards import bookmark_keyboard
from bot.services import Services
from bot.texts import confirmation_text, escape
from db.bookmark_store import MAX_TAGS_PER_BOOKMARK

logger = logging.getLogger(__name__)
MAX_URLS_PER_MESSAGE = 3


async def _has_urls(message: Message) -> bool:
    return bool(extract_urls(message.text or message.caption or ""))


async def share_link(message: Message, services: Services, app_user) -> None:
    text = message.text or message.caption or ""
    urls = extract_urls(text)
    if not urls:
        return
    if len(urls) > MAX_URLS_PER_MESSAGE:
        await message.answer(
            f"Share up to {MAX_URLS_PER_MESSAGE} links at a time. "
            "I archived none of these; send them in smaller batches."
        )
        return
    hashtags = tuple(extract_hashtags(text, limit=MAX_TAGS_PER_BOOKMARK))
    for url in urls:
        await send_typing(message)
        try:
            outcome = await services.archiver.archive(
                app_user.user_id,
                url,
                extra_tags=hashtags,
            )
        except InvalidUrlError as exc:
            await message.answer(f"That link cannot be archived: {escape(str(exc))}")
            continue
        bookmark = outcome.bookmark
        reader_url = services.reader_url(bookmark) if bookmark.status == "archived" else None
        await message.answer(
            confirmation_text(
                bookmark,
                created=outcome.created,
                refreshed=outcome.refreshed,
                error=outcome.error,
            ),
            reply_markup=bookmark_keyboard(bookmark, reader_url, scope="unread"),
            disable_web_page_preview=True,
        )


def build_router() -> Router:
    router = Router(name="share")
    router.message.register(share_link, _has_urls)
    return router
