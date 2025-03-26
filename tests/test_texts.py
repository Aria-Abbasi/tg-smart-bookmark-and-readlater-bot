"""HTML-safe message rendering, length limits, and keyboard callback sizes."""

from __future__ import annotations

from bot.keyboards import (
    bookmark_keyboard,
    digest_keyboard,
    library_keyboard,
    search_keyboard,
    start_keyboard,
    tag_manage_keyboard,
    tags_keyboard,
)
from bot.texts import (
    bookmark_card,
    confirmation_text,
    fit_message,
    help_text,
    library_text,
    safe_snippet,
    search_text,
    stats_text,
    tags_text,
)
from db.models import SearchHit, Stats, TagCount


def test_safe_snippet_preserves_markers_and_escapes_content() -> None:
    rendered = safe_snippet("Hello <script>alert(1)</script> about <b>sqlite</b> & search")
    assert "<b>sqlite</b>" in rendered
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "&amp;" in rendered


def test_bookmark_card_escapes_user_content(article_factory) -> None:
    article = article_factory(
        title="<script>alert(1)</script>",
        content="Readable body about Python and SQLite.",
        tags=("python",),
    )
    from datetime import UTC, datetime

    from db.models import Bookmark

    bookmark = Bookmark(
        id=1,
        user_id=111,
        url="https://example.com/a",
        canonical_url="https://example.com/a",
        title=article.title,
        author=article.author,
        site=article.site,
        published_at=article.published_at,
        saved_at=datetime(2025, 3, 10, tzinfo=UTC),
        read_at=None,
        archived_at=datetime(2025, 3, 10, tzinfo=UTC),
        reading_minutes=3,
        word_count=120,
        excerpt=article.excerpt,
        tags=("python",),
        content_md=article.content_md,
        content_html=article.content_html,
        status="archived",
        content_hash=article.content_hash,
        failure_reason=None,
        last_digested_at=None,
        updated_at=datetime(2025, 3, 10, tzinfo=UTC),
    )
    card = bookmark_card(bookmark, "https://reader.example/b/token")
    assert "<script>" not in card
    assert "&lt;script&gt;" in card
    assert "3 min read" in card
    assert "#python" in card


def test_fit_message_truncates_safely() -> None:
    text = "\n".join("A fairly long line of text " * 5 for _ in range(100))
    fitted = fit_message(text, limit=500)
    assert len(fitted) <= 502
    assert fitted.endswith("\u2026")


def test_library_search_and_stats_text() -> None:
    from datetime import UTC, datetime

    from db.models import Bookmark

    bookmark = Bookmark(
        id=2,
        user_id=111,
        url="https://example.com/b",
        canonical_url="https://example.com/b",
        title="Searchable article",
        author=None,
        site="Example",
        published_at=None,
        saved_at=datetime(2025, 3, 10, tzinfo=UTC),
        read_at=None,
        archived_at=datetime(2025, 3, 10, tzinfo=UTC),
        reading_minutes=4,
        word_count=500,
        excerpt="Excerpt",
        tags=("data",),
        content_md="Body",
        content_html="<p>Body</p>",
        status="archived",
        content_hash="hash",
        failure_reason=None,
        last_digested_at=None,
        updated_at=datetime(2025, 3, 10, tzinfo=UTC),
    )
    library = library_text(
        [bookmark],
        scope="unread",
        page=0,
        pages=1,
        total=1,
    )
    assert "Library" in library and "Searchable article" in library
    empty = library_text([], scope="unread", page=0, pages=1, total=0)
    assert "unread shelf is empty" in empty
    hit = SearchHit(bookmark=bookmark, rank=-1.0, snippet="a <b>needle</b> here")
    search = search_text("needle", [hit], page=0, pages=1, total=1)
    assert "<b>needle</b>" in search
    assert "Search" in search
    stats = Stats(
        total=2,
        unread=1,
        read=1,
        failed=0,
        total_words=1000,
        total_minutes=8,
        top_tags=(TagCount(name="python", slug="python", count=2),),
    )
    rendered_stats = stats_text(stats)
    assert "Saved articles: 2" in rendered_stats
    assert "#python" in rendered_stats
    assert tags_text([]).startswith("<b>Tags</b>")
    assert len(help_text()) < 4096
    assert "Already in your library" in confirmation_text(
        bookmark,
        created=False,
        refreshed=False,
        error=None,
    )


async def test_keyboard_callback_data_fits_telegram_limits(
    services,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Keyboard article", tags=("a" * 24,))
    markups = [
        start_keyboard(),
        bookmark_keyboard(bookmark, "https://reader.example/b/token", tag="x" * 24),
        library_keyboard(
            [bookmark],
            page=0,
            pages=1,
            scope="unread",
            reader_urls={bookmark.id: "https://reader.example/b/token"},
            tag="x" * 24,
        ),
        tag_manage_keyboard(bookmark),
        tags_keyboard([TagCount(name="python", slug="python", count=1)]),
        digest_keyboard(bookmark, "https://reader.example/b/token"),
    ]
    for markup in markups:
        assert markup is not None
        for row in markup.inline_keyboard:
            for button in row:
                if button.callback_data:
                    assert len(button.callback_data.encode("utf-8")) <= 64
                    assert button.text


async def test_search_keyboard_uses_urls(make_bookmark) -> None:
    bookmark = await make_bookmark(title="Search keyboard")
    hit = SearchHit(bookmark=bookmark, rank=-1.0, snippet="snippet")
    markup = search_keyboard(
        [hit],
        page=0,
        pages=1,
        reader_urls={bookmark.id: "https://reader.example/b/token"},
    )
    assert any(button.url for row in markup.inline_keyboard for button in row)
