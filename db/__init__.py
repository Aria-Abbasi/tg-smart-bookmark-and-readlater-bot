"""SQLite persistence layer for users, bookmarks, tags, digests, and highlights."""

from db.bookmark_store import BookmarkNotFoundError, BookmarkStore
from db.database import Database
from db.user_store import UserStore

__all__ = ["BookmarkNotFoundError", "BookmarkStore", "Database", "UserStore"]
