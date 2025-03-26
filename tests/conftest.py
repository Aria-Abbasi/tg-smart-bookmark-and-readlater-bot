"""Shared pytest fixtures: database, services, fake Telegram session, and builders."""

from __future__ import annotations

import hashlib
import html
import itertools
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from math import ceil
from pathlib import Path

import pytest
import pytest_asyncio
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMessage,
    EditMessageReplyMarkup,
    EditMessageText,
    GetMe,
    SendChatAction,
    SendMessage,
    SetMyCommands,
)
from aiogram.types import CallbackQuery, Chat, Message, Update, User

from archiver.extractor import Article
from archiver.fetch import FetchError, FetchResult
from archiver.service import Archiver
from bot.factory import create_dispatcher
from bot.services import Services
from config import Settings
from db.bookmark_store import BookmarkStore
from db.database import Database
from db.user_store import UserStore
from web.app import WebContext, create_app
from web.security import LinkSigner

NOW = datetime(2025, 3, 10, 9, 0, tzinfo=UTC)
BOT_TOKEN = "123456789:" + "A" * 35
USER_ID = 111
OTHER_USER_ID = 222
USER = User(id=USER_ID, is_bot=False, first_name="Ada", username="ada")
OTHER_USER = User(id=OTHER_USER_ID, is_bot=False, first_name="Grace", username="grace")
CHAT = Chat(id=USER_ID, type="private")

SAMPLE_HTML = """<!doctype html>
<html lang="en">
<head>
  <title>Archiving articles with Python and SQLite</title>
  <meta name="author" content="Jane Writer">
  <meta property="og:site_name" content="Example Journal">
  <meta property="article:published_time" content="2025-02-14T08:30:00Z">
</head>
<body>
  <nav><a href="/">Home</a><a href="/about">About</a></nav>
  <article>
    <h1>Archiving articles with Python and SQLite</h1>
    <p>Sharing a link is easy, but the original page can disappear. This article explains
    how to keep a readable snapshot with Python, SQLite, and full-text search.</p>
    <h2>Why snapshots matter</h2>
    <p>An archive stores the readable text, headings, and code examples. Readers can search
    the content later even when the site goes offline.</p>
    <ul><li>Strip navigation and advertisements</li><li>Estimate reading time</li></ul>
    <pre><code>print("archived")</code></pre>
  </article>
  <aside>Advertisement: buy something</aside>
  <footer>Copyright Example Journal</footer>
  <script>alert("tracker")</script>
</body>
</html>"""


class RecordingSession(BaseSession):
    """Minimal Telegram Bot API session that records outgoing methods."""

    def __init__(self) -> None:
        super().__init__()
        self.requests: list[object] = []
        self._message_id = 500
        self.bot_user = User(id=999, is_bot=True, first_name="Read Later", username="read_later_bot")

    async def make_request(self, bot, method, timeout=None):
        self.requests.append(method)
        if isinstance(method, GetMe):
            return self.bot_user
        if isinstance(method, (SendMessage, EditMessageText)):
            self._message_id += 1
            chat_id = getattr(method, "chat_id", None)
            chat = Chat(id=int(chat_id), type="private") if chat_id is not None else None
            return Message(
                message_id=self._message_id,
                date=NOW,
                chat=chat,
                text=getattr(method, "text", None),
                reply_markup=getattr(method, "reply_markup", None),
            )
        if isinstance(
            method,
            (
                AnswerCallbackQuery,
                SendChatAction,
                DeleteMessage,
                SetMyCommands,
                EditMessageReplyMarkup,
            ),
        ):
            return True
        return True

    async def stream_content(self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        yield b""

    async def close(self) -> None:
        return None

    def sent_texts(self) -> list[str]:
        return [method.text for method in self.requests if isinstance(method, SendMessage)]

    def edited_texts(self) -> list[str]:
        return [method.text for method in self.requests if isinstance(method, EditMessageText)]

    def of_type(self, method_type):
        return [method for method in self.requests if isinstance(method, method_type)]


class FakeFetcher:
    """Injectable fetcher used in place of outbound HTTP."""

    def __init__(self, result: FetchResult | None = None, error: Exception | None = None) -> None:
        self._result = result
        self._error = error
        self.calls: list[str] = []

    async def fetch(self, url: str) -> FetchResult:
        self.calls.append(url)
        if self._error is not None:
            raise self._error
        if self._result is None:
            raise FetchError("No fixture page configured")
        return replace(self._result, url=url, final_url=url)


def sample_fetch_result(html_text: str = SAMPLE_HTML) -> FetchResult:
    return FetchResult(
        url="https://example.com/article",
        final_url="https://example.com/article",
        html=html_text,
        content_type="text/html",
        status_code=200,
        byte_size=len(html_text.encode("utf-8")),
        redirects=0,
    )


def make_article(
    *,
    title: str = "Archiving articles with Python and SQLite",
    content: str | None = None,
    tags: Sequence[str] = ("python", "data"),
    url: str = "https://example.com/article",
    reading_minutes: int | None = None,
    word_count: int | None = None,
    author: str | None = "Jane Writer",
    site: str | None = "Example Journal",
    published_at: str | None = "2025-02-14T08:30:00+00:00",
    content_html: str | None = None,
) -> Article:
    body = content or (
        "Sharing a link is easy, but the original page can disappear. This article explains how "
        "to keep a readable snapshot with Python and SQLite. Full-text search makes the archive "
        "useful even after the source goes offline."
    )
    rendered_html = content_html or (
        f"<h1>{html.escape(title)}</h1><p>{html.escape(body)}</p>"
    )
    markdown = f"# {title}\n\n{body}"
    words = word_count if word_count is not None else len(body.split())
    return Article(
        url=url,
        canonical_url=url,
        title=title,
        author=author,
        site=site,
        published_at=published_at,
        content_html=rendered_html,
        content_md=markdown,
        excerpt=body[:200],
        word_count=words,
        reading_minutes=reading_minutes or max(1, ceil(words / 220)),
        language="en",
        tags=tags,
        content_hash=hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
    )


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        bot_token=BOT_TOKEN,
        allowed_user_ids=frozenset({USER_ID, OTHER_USER_ID}),
        database_path=tmp_path / "test.db",
        web_base_url="https://reader.example.test",
        signing_secret="test-signing-secret-0123456789abcdef",
        signed_url_ttl_seconds=604_800,
        dashboard_token="test-dashboard-token-0123456789",
        digest_weekday=6,
        digest_hour=9,
        digest_minute=0,
        digest_timezone="UTC",
        digest_articles=3,
        fetch_timeout_seconds=5.0,
        fetch_max_bytes=65_536,
        fetch_max_redirects=2,
        fetch_concurrency=2,
        refresh_max_age_days=7,
        stale_refresh_days=30,
        log_level="INFO",
        log_json=True,
        environment="test",
    )


@pytest_asyncio.fixture
async def database(settings: Settings):
    db = Database(settings.database_path)
    await db.initialize()
    yield db
    await db.close()


@pytest_asyncio.fixture
async def users(database: Database) -> UserStore:
    return UserStore(database)


@pytest_asyncio.fixture
async def bookmarks(database: Database) -> BookmarkStore:
    return BookmarkStore(database)


@pytest.fixture
def signer(settings: Settings) -> LinkSigner:
    return LinkSigner(settings.signing_secret, settings.signed_url_ttl_seconds)


@pytest.fixture
def web_app(settings: Settings, database: Database, bookmarks: BookmarkStore, signer: LinkSigner):
    return create_app(
        WebContext(database=database, bookmarks=bookmarks, signer=signer, settings=settings)
    )


@pytest_asyncio.fixture
async def client(web_app):
    import httpx

    transport = httpx.ASGITransport(app=web_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        yield http_client


@pytest.fixture
def article_factory():
    return make_article


@pytest.fixture
def make_services(settings: Settings, users: UserStore, bookmarks: BookmarkStore, signer: LinkSigner):
    def factory(fetcher=None, *, clock=None, allowed_user_ids=None, dashboard_token=None):
        effective = settings
        if allowed_user_ids is not None:
            effective = replace(effective, allowed_user_ids=frozenset(allowed_user_ids))
        if dashboard_token is not None:
            effective = replace(effective, dashboard_token=dashboard_token)
        effective_clock = clock or (lambda: NOW)
        archiver = Archiver(
            bookmarks,
            effective,
            fetcher=fetcher or FakeFetcher(sample_fetch_result()),
            clock=effective_clock,
        )
        return Services(
            settings=effective,
            users=users,
            bookmarks=bookmarks,
            archiver=archiver,
            signer=signer,
            clock=effective_clock,
        )

    return factory


@pytest.fixture
def services(make_services) -> Services:
    return make_services()


@pytest.fixture
def dispatcher(services: Services) -> Dispatcher:
    return create_dispatcher(services)


@pytest.fixture
def bot() -> Bot:
    return Bot(token=BOT_TOKEN, session=RecordingSession())


@pytest.fixture
def session(bot: Bot) -> RecordingSession:
    return bot.session


@pytest.fixture
def make_bookmark(users: UserStore, bookmarks: BookmarkStore):
    counter = itertools.count(1)

    async def factory(
        *,
        user_id: int = USER_ID,
        title: str | None = None,
        content: str | None = None,
        tags: Sequence[str] = ("python", "data"),
        read: bool = False,
        status: str = "archived",
        saved_at: datetime | None = None,
        url: str | None = None,
        reading_minutes: int | None = None,
    ):
        await users.ensure_user(user_id, username=f"user{user_id}", first_name="Test")
        index = next(counter)
        article_title = title or f"Test article {index}"
        article_url = url or f"https://example.com/articles/{user_id}-{index}"
        bookmark = await bookmarks.create_pending(
            user_id,
            article_url,
            article_url,
            now=saved_at or NOW,
        )
        if status == "archived":
            article = make_article(
                title=article_title,
                content=content,
                tags=tags,
                url=article_url,
                reading_minutes=reading_minutes,
            )
            bookmark = await bookmarks.apply_snapshot(
                bookmark.id,
                user_id,
                article,
                now=saved_at or NOW,
            )
        elif status == "failed":
            bookmark = await bookmarks.mark_failed(
                bookmark.id,
                user_id,
                "The page could not be read",
                now=saved_at or NOW,
            )
        if read:
            bookmark = await bookmarks.mark_read(
                bookmark.id,
                user_id,
                read=True,
                now=saved_at or NOW,
            )
        return bookmark

    return factory


def message_update(
    text: str,
    *,
    user: User = USER,
    chat: Chat = CHAT,
    message_id: int = 1,
    update_id: int = 1,
    caption: str | None = None,
) -> Update:
    message = Message(
        message_id=message_id,
        date=NOW,
        chat=chat,
        from_user=user,
        text=text,
        caption=caption,
    )
    return Update(update_id=update_id, message=message)


def callback_update(
    data: str,
    *,
    user: User = USER,
    chat: Chat = CHAT,
    text: str = "Previous message",
    message_id: int = 10,
    update_id: int = 20,
) -> tuple[Update, CallbackQuery]:
    message = Message(
        message_id=message_id,
        date=NOW,
        chat=chat,
        from_user=user,
        text=text,
    )
    callback = CallbackQuery(
        id=f"callback-{update_id}",
        from_user=user,
        chat_instance="test-chat-instance",
        message=message,
        data=data,
    )
    return Update(update_id=update_id, callback_query=callback), callback
