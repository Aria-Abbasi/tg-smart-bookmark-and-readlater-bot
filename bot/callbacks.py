"""Compact callback-data factories shared by keyboards and handlers."""

from __future__ import annotations

from aiogram.filters.callback_data import CallbackData


class BookmarkCB(CallbackData, prefix="b"):
    action: str
    id: int = 0
    page: int = 0
    scope: str = "unread"
    tag: str = ""


class LibraryCB(CallbackData, prefix="l"):
    scope: str = "unread"
    page: int = 0


class SearchCB(CallbackData, prefix="s"):
    page: int = 0


class TagCB(CallbackData, prefix="t"):
    action: str
    bookmark_id: int = 0
    tag: str = ""
    page: int = 0


class DigestCB(CallbackData, prefix="d"):
    action: str
    id: int = 0


class NavCB(CallbackData, prefix="n"):
    target: str
