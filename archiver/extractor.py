"""Readable-article extraction with trafilatura and a BeautifulSoup fallback."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import ceil
from urllib.parse import urlsplit

import trafilatura
from bs4 import BeautifulSoup, Tag

from archiver.sanitizer import excerpt_from_text, html_to_markdown, plain_text, sanitize_html
from archiver.tagger import normalize_tag, suggest_tags

MIN_ARTICLE_WORDS = 5
MAX_ARTICLE_TAGS = 8
WORDS_PER_MINUTE = 220
LANGUAGE_PATTERN = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?$")


class ExtractionError(Exception):
    """Raised when a fetched page contains no usable article body."""


@dataclass(frozen=True, slots=True)
class Article:
    url: str
    canonical_url: str
    title: str
    author: str | None
    site: str | None
    published_at: str | None
    content_html: str
    content_md: str
    excerpt: str
    word_count: int
    reading_minutes: int
    language: str | None
    tags: Sequence[str]
    content_hash: str


def _meta_value(soup: BeautifulSoup, attribute: str, value: str) -> str | None:
    tag = soup.find("meta", attrs={attribute: value})
    if tag is None:
        return None
    content = tag.get("content")
    return str(content).strip() if content else None


def _first(*values: str | None) -> str | None:
    for value in values:
        if value and value.strip():
            return " ".join(value.split())
    return None


def _guess_host(url: str) -> str | None:
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    return host.lower().rstrip(".") if host else None


def _normalize_published(raw: str | None) -> str | None:
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            parsed = None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat(timespec="seconds")


def _extract_metadata(html: str, url: str) -> dict[str, str | None]:
    soup = BeautifulSoup(html, "html.parser")
    host = _guess_host(url)
    document = None
    try:
        document = trafilatura.extract_metadata(html, default_url=url)
    except Exception:
        document = None
    meta_title = getattr(document, "title", None) if document is not None else None
    meta_author = getattr(document, "author", None) if document is not None else None
    meta_date = getattr(document, "date", None) if document is not None else None
    meta_site = getattr(document, "sitename", None) if document is not None else None
    meta_language = getattr(document, "language", None) if document is not None else None

    title_tag = soup.title.get_text() if soup.title is not None else None
    site_selectors = (
        meta_site,
        _meta_value(soup, "property", "og:site_name"),
        _meta_value(soup, "name", "application-name"),
        host,
    )
    title = _first(
        meta_title,
        _meta_value(soup, "property", "og:title"),
        _meta_value(soup, "name", "twitter:title"),
        title_tag,
        host,
    )
    author = _first(
        meta_author,
        _meta_value(soup, "name", "author"),
        _meta_value(soup, "property", "article:author"),
    )
    published = _first(
        meta_date,
        _meta_value(soup, "property", "article:published_time"),
        _meta_value(soup, "name", "pubdate"),
        _meta_value(soup, "name", "date"),
    )
    if published is None:
        time_tag = soup.find("time")
        if isinstance(time_tag, Tag):
            published = _first(time_tag.get("datetime"), time_tag.get_text())
    language = _first(meta_language, soup.html.get("lang") if soup.html is not None else None)
    return {
        "title": title[:300] if title else None,
        "author": author[:160] if author else None,
        "site": _first(*site_selectors),
        "published_at": _normalize_published(published),
        "language": language if language and LANGUAGE_PATTERN.match(language) else None,
        "host": host,
    }


def _best_block(soup: BeautifulSoup) -> Tag | None:
    best: Tag | None = None
    best_score = 0
    for candidate in soup.find_all(["div", "section"]):
        text = candidate.get_text(" ", strip=True)
        if len(text) < 80:
            continue
        link_text = sum(len(link.get_text(" ", strip=True)) for link in candidate.find_all("a"))
        score = len(text) - 2 * link_text
        if score > best_score:
            best = candidate
            best_score = score
    return best


def _fallback_content(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    junk_tags = ["script", "style", "noscript", "iframe", "svg", "form", "nav", "footer", "aside"]
    for tag in soup.find_all(junk_tags):
        tag.decompose()
    container = soup.find("article") or soup.find("main") or soup.find(attrs={"role": "main"})
    if container is None:
        container = _best_block(soup)
    if container is None:
        container = soup.body
    if container is None:
        raise ExtractionError("The page did not contain a readable article body")
    text = container.get_text(" ", strip=True)
    if len(text) < 20:
        raise ExtractionError("The page did not contain enough readable text")
    return str(container)


def _select_content(html: str, url: str) -> str:
    extracted = None
    try:
        extracted = trafilatura.extract(
            html,
            url=url,
            output_format="html",
            include_links=True,
            include_formatting=True,
            include_images=True,
            include_comments=False,
            favor_recall=True,
        )
    except Exception:
        extracted = None
    if extracted and len(plain_text(extracted)) >= 40:
        return extracted
    return _fallback_content(html)


def _truncate_markdown(markdown: str, max_chars: int) -> str:
    if len(markdown) <= max_chars:
        return markdown
    cut = markdown[:max_chars].rsplit("\n", 1)[0].rstrip()
    return f"{cut}\n\n[Snapshot truncated]"


def extract_article(
    html: str,
    url: str,
    canonical_url: str | None = None,
    extra_tags: Sequence[str] = (),
    max_chars: int = 400_000,
) -> Article:
    """Extract a cleaned article snapshot or raise ExtractionError."""
    if not html or not html.strip():
        raise ExtractionError("The page was empty")
    metadata = _extract_metadata(html, url)
    content_html = sanitize_html(_select_content(html, url), base_url=url)
    markdown = _truncate_markdown(html_to_markdown(content_html), max_chars)
    text = plain_text(content_html)
    words = text.split()
    if len(words) < MIN_ARTICLE_WORDS or not markdown.strip():
        raise ExtractionError("The page did not contain enough readable text")
    title = metadata.get("title") or ""
    if not title:
        clean_soup = BeautifulSoup(content_html, "html.parser")
        heading = clean_soup.find(["h1", "h2"])
        title = heading.get_text(" ", strip=True) if heading is not None else (metadata.get("host") or url)
    site = metadata.get("site") or metadata.get("host")
    clean_soup = BeautifulSoup(content_html, "html.parser")
    headings = [tag.get_text(" ", strip=True) for tag in clean_soup.find_all(["h1", "h2", "h3"])][:20]
    requested_tags: list[str] = []
    for raw in extra_tags:
        tag = normalize_tag(str(raw))
        if tag and tag not in requested_tags:
            requested_tags.append(tag)
    automatic_tags = suggest_tags(
        title=title,
        headings=headings,
        text=text,
        site=site,
        limit=3,
    )
    tags = list(dict.fromkeys([*requested_tags, *automatic_tags]))[:MAX_ARTICLE_TAGS]
    excerpt = excerpt_from_text(text)
    return Article(
        url=url,
        canonical_url=canonical_url or url,
        title=" ".join(title.split())[:300],
        author=metadata.get("author"),
        site=site[:120] if site else None,
        published_at=metadata.get("published_at"),
        content_html=content_html,
        content_md=markdown,
        excerpt=excerpt,
        word_count=len(words),
        reading_minutes=max(1, ceil(len(words) / WORDS_PER_MINUTE)),
        language=metadata.get("language"),
        tags=tuple(tags),
        content_hash=hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
    )
