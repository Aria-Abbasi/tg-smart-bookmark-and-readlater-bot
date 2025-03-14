"""Dependency container injected into every bot handler."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from archiver.service import Archiver
from config import Settings
from db.bookmark_store import BookmarkStore
from db.models import Bookmark
from db.user_store import UserStore
from time_utils import utc_now
from web.security import LinkSigner


@dataclass(slots=True)
class Services:
    settings: Settings
    users: UserStore
    bookmarks: BookmarkStore
    archiver: Archiver
    signer: LinkSigner
    clock: Callable[[], datetime] = field(default=utc_now)

    def now(self) -> datetime:
        return self.clock()

    def reader_url(self, bookmark: Bookmark) -> str:
        return self.signer.build_url(
            self.settings.reader_base_url,
            bookmark.id,
            bookmark.user_id,
            now=self.now(),
        )

    @property
    def page_size(self) -> int:
        return 5

    @property
    def library_page_size(self) -> int:
        return 4
