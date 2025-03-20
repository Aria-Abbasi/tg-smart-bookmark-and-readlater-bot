"""Archive pipeline: deduplicate, fetch, extract, and persist snapshots."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from archiver.extractor import Article, ExtractionError, extract_article
from archiver.fetch import Fetcher, FetchError
from archiver.tagger import normalize_tag
from archiver.urls import InvalidUrlError, canonicalize_url
from config import Settings
from db.bookmark_store import BookmarkStore
from db.models import Bookmark
from time_utils import age_days, utc_now

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ArchiveOutcome:
    bookmark: Bookmark
    created: bool
    refreshed: bool
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.bookmark.status == "archived"


def _failure_reason(exc: Exception) -> str:
    text = " ".join(str(exc).split()).strip()
    if not text:
        text = "The article could not be archived"
    return text[:280]


class Archiver:
    """Coordinates the archival pipeline for one shared URL."""

    def __init__(
        self,
        store: BookmarkStore,
        settings: Settings,
        fetcher: Fetcher | None = None,
        clock=utc_now,
        extractor=extract_article,
    ) -> None:
        self._store = store
        self._settings = settings
        self._fetcher = fetcher or Fetcher(settings)
        self._clock = clock
        self._extractor = extractor

    def _needs_refresh(self, bookmark: Bookmark, now) -> bool:
        if bookmark.status == "failed":
            return True
        if bookmark.archived_at is None:
            return True
        return age_days(bookmark.archived_at, now) > self._settings.refresh_max_age_days

    async def archive(
        self,
        user_id: int,
        raw_url: str,
        extra_tags: Sequence[str] = (),
        force: bool = False,
    ) -> ArchiveOutcome:
        canonical_url = canonicalize_url(raw_url)
        now = self._clock()
        existing = await self._store.find_by_canonical(user_id, canonical_url)
        if existing is not None and not force and not self._needs_refresh(existing, now):
            return ArchiveOutcome(existing, created=False, refreshed=False)
        bookmark = existing
        if bookmark is None:
            bookmark = await self._store.create_pending(
                user_id=user_id,
                url=raw_url.strip(),
                canonical_url=canonical_url,
                now=now,
            )
        requested_tags = [normalize_tag(tag) for tag in extra_tags]
        requested_tags = [tag for tag in requested_tags if tag]
        if existing is not None:
            requested_tags = [*requested_tags, *existing.tags]
        requested_tags = list(dict.fromkeys(requested_tags))
        try:
            page = await self._fetcher.fetch(canonical_url)
            article: Article = self._extractor(
                page.html,
                url=page.final_url or canonical_url,
                canonical_url=canonical_url,
                extra_tags=requested_tags,
                max_chars=self._settings.snapshot_max_chars,
            )
            updated = await self._store.apply_snapshot(bookmark.id, user_id, article, now=now)
            return ArchiveOutcome(
                bookmark=updated,
                created=existing is None,
                refreshed=existing is not None,
            )
        except (FetchError, ExtractionError, InvalidUrlError) as exc:
            reason = _failure_reason(exc)
            logger.warning(
                "archive_failed",
                extra={"user_id": user_id, "bookmark_id": bookmark.id},
            )
            if existing is not None and existing.status == "archived":
                return ArchiveOutcome(
                    bookmark=existing,
                    created=False,
                    refreshed=False,
                    error=reason,
                )
            failed = await self._store.mark_failed(bookmark.id, user_id, reason, now=now)
            return ArchiveOutcome(
                bookmark=failed,
                created=existing is None,
                refreshed=False,
                error=reason,
            )

    async def refresh(self, user_id: int, bookmark_id: int) -> ArchiveOutcome | None:
        bookmark = await self._store.get_for_user(bookmark_id, user_id)
        if bookmark is None:
            return None
        return await self.archive(user_id, bookmark.url, force=True)
