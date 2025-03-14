"""HTML-safe Telegram message rendering and length handling."""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from datetime import datetime

from archiver.tagger import normalize_tag
from db.models import Bookmark, SearchHit, Stats, TagCount
from time_utils import human_date

MESSAGE_LIMIT = 3900
SNIPPET_TAG_PATTERN = re.compile(r"(</?b>)")


def escape(value: object) -> str:
    return html.escape(str(value), quote=False)


def shorten(value: str, limit: int) -> str:
    collapsed = " ".join(str(value).split())
    if len(collapsed) <= limit:
        return collapsed
    cut = collapsed[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:-")
    return f"{cut}\u2026"


def fit_message(text: str, limit: int = MESSAGE_LIMIT) -> str:
    if len(text) <= limit:
        return text
    window = text[:limit]
    newline = window.rfind("\n")
    if newline >= limit // 2:
        return f"{window[:newline].rstrip()}\n\u2026"
    cut = window.rsplit(" ", 1)[0].rstrip(" ,.;:-")
    return f"{cut}\u2026"


def safe_snippet(snippet: str) -> str:
    parts = SNIPPET_TAG_PATTERN.split(snippet or "")
    rendered: list[str] = []
    for part in parts:
        if part in {"<b>", "</b>"}:
            rendered.append(part)
        else:
            rendered.append(html.escape(part, quote=False))
    return "".join(rendered)


def reading_label(minutes: int | None) -> str:
    value = minutes or 1
    return f"{value} min read"


def date_label(value: datetime | None) -> str:
    return human_date(value)


def tags_line(tags: Sequence[str]) -> str:
    if not tags:
        return "Tags: none yet"
    return "Tags: " + " ".join(f"#{escape(tag)}" for tag in tags)


def bookmark_card(bookmark: Bookmark, reader_url: str | None = None, note: str | None = None) -> str:
    title = escape(bookmark.display_title)
    lines = [f"<b>{title}</b>"]
    meta: list[str] = []
    if bookmark.site:
        meta.append(escape(bookmark.site))
    if bookmark.status == "archived":
        meta.append(reading_label(bookmark.reading_minutes))
        if bookmark.word_count:
            meta.append(f"{bookmark.word_count:,} words")
    if meta:
        lines.append(" · ".join(meta))
    if bookmark.status == "failed":
        lines.append(f"Saved {date_label(bookmark.saved_at)} · snapshot unavailable")
    else:
        state = "read" if bookmark.is_read else "unread"
        lines.append(f"Saved {date_label(bookmark.saved_at)} · {state}")
    if bookmark.status == "archived":
        lines.append(tags_line(bookmark.tags))
        if bookmark.excerpt:
            lines.append("")
            lines.append(escape(shorten(bookmark.excerpt, 260)))
    elif bookmark.failure_reason:
        lines.append("")
        lines.append(escape(shorten(bookmark.failure_reason, 220)))
    if note:
        lines.append("")
        lines.append(f"<i>{escape(note)}</i>")
    return fit_message("\n".join(lines))


def confirmation_text(
    bookmark: Bookmark,
    *,
    created: bool,
    refreshed: bool,
    error: str | None,
) -> str:
    if error and bookmark.status == "failed":
        header = "Saved the link, but the article could not be archived."
    elif error:
        header = "The refresh failed, so your existing snapshot was kept."
    elif created:
        header = "Saved to your library."
    elif refreshed:
        header = "Snapshot refreshed."
    else:
        header = "Already in your library. Here is the saved copy."
    card = bookmark_card(bookmark)
    if error and bookmark.status == "failed":
        footer = "The URL is stored so you can retry. No article text was invented."
        return fit_message(f"{header}\n\n{card}\n\n{escape(footer)}")
    return fit_message(f"{header}\n\n{card}")


def page_label(page: int, pages: int) -> str:
    return f"Page {page + 1}/{max(pages, 1)}"


def library_text(
    items: list[Bookmark],
    *,
    scope: str,
    page: int,
    pages: int,
    total: int,
    tag: str | None = None,
    page_size: int = 4,
) -> str:
    scope_label = {"unread": "Unread", "read": "Read", "all": "All saved"}.get(scope, "Library")
    heading = (
        f"<b>Library · #{escape(tag)}</b>" if tag else f"<b>Library · {scope_label}</b>"
    )
    if not items:
        if tag:
            message = f"No saved articles tagged #{escape(tag)}. Add tags from a bookmark card."
        elif scope == "unread":
            message = (
                "Your unread shelf is empty. Share an article link in this chat and it will "
                "be archived here."
            )
        elif scope == "read":
            message = "No articles marked read yet. Open a bookmark and tap Mark read."
        else:
            message = "Your library is empty. Share an article link in this chat to start."
        return f"{heading}\n\n{escape(message)}"
    lines = [heading]
    if tag:
        lines.append(f"Tag filter · {page_label(page, pages)} · {total} matching")
    else:
        lines.append(f"{page_label(page, pages)} · {total} article{'s' if total != 1 else ''}")
    for index, item in enumerate(items, start=1):
        number = page * page_size + index
        title = escape(shorten(item.display_title, 70))
        meta = [f"#{number}"]
        if item.site:
            meta.append(escape(item.site))
        if item.status == "failed":
            meta.append("snapshot unavailable")
        else:
            meta.append(reading_label(item.reading_minutes))
            meta.append("read" if item.is_read else "unread")
        lines.append("")
        lines.append(f"<b>{title}</b>")
        lines.append(" · ".join(meta))
    return fit_message("\n".join(lines))


def search_text(
    query: str,
    hits: list[SearchHit],
    *,
    page: int,
    pages: int,
    total: int,
    page_size: int = 5,
) -> str:
    heading = f"<b>Search · {escape(shorten(query, 80))}</b>"
    if not hits:
        return (
            f"{heading}\n\nNo matches in your archived articles. Try fewer or broader words, "
            "or share a new link to archive it."
        )
    lines = [heading, f"{page_label(page, pages)} · {total} match{'es' if total != 1 else ''}"]
    for index, hit in enumerate(hits, start=1):
        item = hit.bookmark
        number = page * page_size + index
        lines.append("")
        lines.append(f"<b>{number}. {escape(shorten(item.display_title, 70))}</b>")
        meta = []
        if item.site:
            meta.append(escape(item.site))
        meta.append(date_label(item.saved_at))
        meta.append(reading_label(item.reading_minutes))
        lines.append(" · ".join(meta))
        snippet = safe_snippet(shorten(hit.snippet, 180))
        if snippet:
            lines.append(snippet)
    return fit_message("\n".join(lines))


def tags_text(tags: list[TagCount]) -> str:
    if not tags:
        return (
            "<b>Tags</b>\n\nNo tags yet. Tags are derived from the article text when a link "
            "is archived, and you can edit them from any bookmark card."
        )
    lines = ["<b>Tags</b>", "Tap a tag to filter your library."]
    for tag in tags:
        lines.append(f"#{escape(tag.name)} · {tag.count}")
    return fit_message("\n".join(lines))


def retag_text(bookmark: Bookmark) -> str:
    lines = [
        f"<b>Tags for {escape(shorten(bookmark.display_title, 70))}</b>",
        "Tap a tag to toggle it, or add a new tag.",
        "",
        tags_line(bookmark.tags),
        "Up to 8 tags per bookmark.",
    ]
    return fit_message("\n".join(lines))


def stats_text(stats: Stats) -> str:
    lines = [
        "<b>Reading stats</b>",
        "",
        f"Saved articles: {stats.total}",
        f"Unread: {stats.unread}",
        f"Read: {stats.read}",
    ]
    if stats.failed:
        lines.append(f"Needs retry: {stats.failed}")
    lines.append(f"Words archived: {stats.total_words:,}")
    lines.append(f"Reading time archived: {stats.total_minutes} min")
    if stats.top_tags:
        lines.append("")
        lines.append("Top tags: " + " ".join(f"#{escape(tag.name)}" for tag in stats.top_tags))
    return fit_message("\n".join(lines))


def digest_intro(count: int) -> str:
    if count == 0:
        return "No unread backlog to resurface. Share something new to keep the queue moving."
    return (
        f"<b>Your weekly reading digest</b>\n\n"
        f"{count} unread article{'s' if count != 1 else ''} picked for spaced repetition: "
        "older saves and shorter reads come first."
    )


def digest_card(bookmark: Bookmark, reader_url: str) -> str:
    return bookmark_card(bookmark, reader_url=reader_url)


def help_text() -> str:
    return fit_message(
        "<b>Read Later bot</b>\n\n"
        "Share an http(s) link in a private chat or a group and I will archive the readable "
        "article, estimate reading time, and tag it.\n\n"
        "<b>Commands</b>\n"
        "/library [unread|all] - browse saved articles\n"
        "/unread - open the unread shelf\n"
        "/search &lt;query&gt; - full-text search with highlighted snippets\n"
        "/tags - list your tags\n"
        "/tag &lt;name&gt; - filter by tag\n"
        "/digest - send the digest on demand\n"
        "/random - pick a random unread article\n"
        "/stats - reading totals\n"
        "/cancel - cancel the current input\n"
        "/help - this message\n\n"
        "Add hashtags such as #python when sharing a link to attach your own tags. Send a "
        "hashtag alone, for example #python, to filter the library by that tag.\n\n"
        "In groups, personal browsing commands ask you to open a private chat so your library "
        "is not posted publicly."
    )


def start_text(first_name: str | None) -> str:
    greeting = f"Hi {escape(first_name)}." if first_name else "Hi."
    return fit_message(
        f"<b>Read Later</b>\n\n"
        f"{greeting} Share any article link and I will keep the readable text, not just the URL. "
        "The snapshot is searchable, tagged automatically, and readable in a distraction-free "
        "web reader.\n\n"
        "Use /help for commands, /library to browse, or /search to find a phrase."
    )


def error_text() -> str:
    return "Something went wrong while handling that request. Please try again in a moment."


def cancelled_text() -> str:
    return "Cancelled. Nothing was changed."


def invalid_tag_text() -> str:
    return "Use a tag with letters, numbers, or hyphens, up to 24 characters."


def tag_limit_text() -> str:
    return "A bookmark can have at most 8 tags. Remove one before adding another."


def tag_added_text(tag: str) -> str:
    return f"Added #{escape(normalize_tag(tag))}."
