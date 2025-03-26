"""Article extraction: metadata, fallback, sanitizing, and limits."""

from __future__ import annotations

import math

import pytest
from conftest import SAMPLE_HTML

import archiver.extractor as extractor_module
from archiver.extractor import ExtractionError, extract_article


def test_extract_article_metadata_and_clean_content() -> None:
    article = extract_article(SAMPLE_HTML, "https://example.com/article")
    assert article.title == "Archiving articles with Python and SQLite"
    assert article.author == "Jane Writer"
    assert article.site == "Example Journal"
    assert article.published_at is not None
    assert article.published_at.startswith("2025-02-14")
    assert article.word_count > 20
    assert article.reading_minutes == max(1, math.ceil(article.word_count / 220))
    assert article.tags
    assert len(article.tags) <= 3
    assert "# Archiving articles" in article.content_md
    assert "## Why snapshots matter" in article.content_md
    assert "print(\"archived\")" in article.content_md
    assert "Advertisement" not in article.content_md
    assert "tracker" not in article.content_md
    assert "Copyright" not in article.content_md
    assert "<script" not in article.content_html.lower()
    assert "onerror" not in article.content_html.lower()


def test_extract_article_uses_beautifulsoup_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extractor_module.trafilatura, "extract", lambda *args, **kwargs: None)
    html = (
        "<html><head><title>Fallback title</title></head><body>"
        "<nav>Menu</nav><article><h1>Fallback title</h1>"
        "<p>This fallback article has enough readable text to pass the minimum threshold "
        "and should be extracted without trafilatura.</p></article></body></html>"
    )
    article = extract_article(html, "https://example.com/fallback")
    assert article.title == "Fallback title"
    assert "fallback article" in article.content_md
    assert "Menu" not in article.content_md


def test_extract_article_raises_when_no_readable_content(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extractor_module.trafilatura, "extract", lambda *args, **kwargs: None)
    html = "<html><body><nav>Menu</nav><footer>Footer</footer></body></html>"
    with pytest.raises(ExtractionError):
        extract_article(html, "https://example.com/empty")


def test_extract_article_raises_for_empty_input() -> None:
    with pytest.raises(ExtractionError):
        extract_article("", "https://example.com/empty")


def test_reading_minutes_rounds_up() -> None:
    words = " ".join(f"word{index}" for index in range(500))
    html = (
        "<html><head><title>Long read</title></head><body><article><h1>Long read</h1>"
        f"<p>{words}</p></article></body></html>"
    )
    article = extract_article(html, "https://example.com/long")
    assert article.word_count >= 500
    assert article.reading_minutes == math.ceil(article.word_count / 220)


def test_extract_article_truncates_large_snapshots() -> None:
    words = " ".join(f"paragraph{index}" for index in range(800))
    html = (
        "<html><head><title>Long read</title></head><body><article><h1>Long read</h1>"
        f"<p>{words}</p></article></body></html>"
    )
    article = extract_article(html, "https://example.com/long", max_chars=300)
    assert len(article.content_md) <= 340
    assert "[Snapshot truncated]" in article.content_md


def test_invalid_publication_date_is_ignored() -> None:
    html = (
        "<html><head><title>Undated</title>"
        '<meta property="article:published_time" content="not-a-date">'
        "</head><body><article><h1>Undated</h1><p>Enough readable words for this undated "
        "article to be extracted correctly by the pipeline.</p></article></body></html>"
    )
    article = extract_article(html, "https://example.com/undated")
    assert article.published_at is None


def test_metadata_falls_back_to_html_tags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extractor_module.trafilatura, "extract_metadata", lambda *args, **kwargs: None)
    html = (
        "<html lang='fr'><head><title>Meta fallback</title>"
        '<meta name="author" content="Fallback Author">'
        '<meta property="og:site_name" content="Fallback Site"></head>'
        "<body><article><h1>Meta fallback</h1><p>This article has enough text for extraction "
        "and uses only HTML meta tags for its metadata.</p></article></body></html>"
    )
    article = extract_article(html, "https://example.com/meta")
    assert article.title == "Meta fallback"
    assert article.author == "Fallback Author"
    assert article.site == "Fallback Site"
    assert article.language == "fr"


def test_requested_tags_are_preserved_beyond_three() -> None:
    requested = ("alpha", "beta", "gamma", "delta", "epsilon")
    article = extract_article(SAMPLE_HTML, "https://example.com/article", extra_tags=requested)
    assert set(requested) <= set(article.tags)
    assert len(article.tags) <= 8
    assert article.tags[:5] == requested


def test_requested_tags_are_capped_at_eight() -> None:
    requested = tuple(f"topic{index}" for index in range(10))
    article = extract_article(SAMPLE_HTML, "https://example.com/article", extra_tags=requested)
    assert len(article.tags) == 8
    assert article.tags == requested[:8]


def test_tracking_parameters_do_not_change_extraction() -> None:
    article = extract_article(SAMPLE_HTML, "https://example.com/article?utm_source=x")
    assert article.url == "https://example.com/article?utm_source=x"
    assert article.canonical_url == "https://example.com/article?utm_source=x"
