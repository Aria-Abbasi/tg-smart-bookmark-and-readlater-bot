"""Typed request and response schemas for the reader API."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class BookmarkItem(BaseModel):
    id: int
    url: str
    canonical_url: str
    title: str
    author: str | None = None
    site: str | None = None
    published_at: str | None = None
    saved_at: str
    read_at: str | None = None
    reading_minutes: int | None = None
    word_count: int | None = None
    tags: list[str] = Field(default_factory=list)
    status: str
    excerpt: str | None = None
    failure_reason: str | None = None
    rank: float | None = None
    snippet: str | None = None


class HighlightOut(BaseModel):
    id: int
    bookmark_id: int
    quote: str
    start_offset: int
    end_offset: int
    note: str | None = None
    created_at: str


class BookmarkDetail(BookmarkItem):
    content_md: str | None = None
    content_html: str
    highlights: list[HighlightOut] = Field(default_factory=list)


class BookmarkList(BaseModel):
    items: list[BookmarkItem]
    total: int
    limit: int
    offset: int
    query: str | None = None
    scope: str | None = None


class TagItem(BaseModel):
    name: str
    slug: str
    count: int


class TagList(BaseModel):
    items: list[TagItem]


class HighlightList(BaseModel):
    items: list[HighlightOut]


class ReadRequest(BaseModel):
    read: bool = True


class TagsRequest(BaseModel):
    tags: list[str] | None = Field(default=None, max_length=8)
    add: list[str] | None = Field(default=None, max_length=8)
    remove: list[str] | None = Field(default=None, max_length=8)

    @model_validator(mode="after")
    def require_operation(self) -> TagsRequest:
        if self.tags is None and self.add is None and self.remove is None:
            raise ValueError("Provide tags, add, or remove")
        return self


class HighlightRequest(BaseModel):
    quote: str = Field(min_length=1, max_length=2000)
    start_offset: int = Field(ge=0)
    end_offset: int = Field(ge=1)
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_offsets(self) -> HighlightRequest:
        if self.end_offset <= self.start_offset:
            raise ValueError("end_offset must be greater than start_offset")
        return self


class HealthResponse(BaseModel):
    status: str
    database: str
