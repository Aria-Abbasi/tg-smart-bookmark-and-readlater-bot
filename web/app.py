"""FastAPI application serving signed reader pages and a token-protected API."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from config import Settings
from db.bookmark_store import BookmarkNotFoundError, BookmarkStore
from db.database import Database
from db.models import Bookmark
from web.reader import (
    bookmark_summary,
    build_reader_context,
    highlight_payload,
    safe_content,
    search_hit_payload,
)
from web.schemas import (
    BookmarkDetail,
    BookmarkItem,
    BookmarkList,
    HealthResponse,
    HighlightList,
    HighlightOut,
    HighlightRequest,
    ReadRequest,
    TagItem,
    TagList,
    TagsRequest,
)
from web.security import (
    ExpiredToken,
    InvalidToken,
    LinkSigner,
    TokenError,
    constant_time_equals,
)

logger = logging.getLogger(__name__)
WEB_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' https: data:; style-src 'self'; "
        "script-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), interest-cohort=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Cache-Control": "no-store",
}


@dataclass(slots=True)
class WebContext:
    database: Database
    bookmarks: BookmarkStore
    signer: LinkSigner
    settings: Settings
    dashboard_token: str | None = None

    @property
    def expected_dashboard_token(self) -> str | None:
        if self.dashboard_token is not None:
            return self.dashboard_token
        return self.settings.dashboard_token


def _provided_dashboard_token(request: Request) -> str | None:
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        candidate = authorization[7:].strip()
        if candidate:
            return candidate
    header = request.headers.get("x-dashboard-token")
    if header:
        return header.strip()
    query_token = request.query_params.get("token")
    return query_token.strip() if query_token else None


def _dashboard_allowed(context: WebContext, request: Request) -> bool:
    expected = context.expected_dashboard_token
    if not expected:
        return False
    return constant_time_equals(expected, _provided_dashboard_token(request))


def _require_dashboard(context: WebContext, request: Request) -> None:
    if not context.expected_dashboard_token:
        raise HTTPException(status_code=503, detail="Dashboard API is not configured")
    if not _dashboard_allowed(context, request):
        raise HTTPException(
            status_code=401,
            detail="A valid dashboard token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _authorize_target(context: WebContext, request: Request, bookmark_id: int) -> None:
    """Check authorization before revealing whether a bookmark id exists."""
    if _dashboard_allowed(context, request):
        return
    reader_token = request.headers.get("x-reader-token")
    try:
        payload = context.signer.verify(reader_token)
    except TokenError as exc:
        raise HTTPException(status_code=401, detail="A valid reader token is required") from exc
    if payload.bookmark_id != bookmark_id:
        raise HTTPException(status_code=403, detail="Token does not grant access to this bookmark")


def _authorize_bookmark(context: WebContext, request: Request, bookmark: Bookmark) -> None:
    if _dashboard_allowed(context, request):
        return
    reader_token = request.headers.get("x-reader-token")
    try:
        payload = context.signer.verify(reader_token)
    except TokenError as exc:
        raise HTTPException(status_code=401, detail="A valid reader token is required") from exc
    if payload.bookmark_id != bookmark.id or payload.user_id != bookmark.user_id:
        raise HTTPException(status_code=403, detail="Token does not grant access to this bookmark")


def _resolve_owner(context: WebContext, request: Request) -> int:
    """Resolve the Telegram user whose data a dashboard request addresses."""
    raw_user_id = request.query_params.get("user_id")
    if raw_user_id:
        try:
            user_id = int(raw_user_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="user_id must be an integer") from exc
        if user_id <= 0:
            raise HTTPException(status_code=422, detail="user_id must be positive")
        return user_id
    allowed = context.settings.allowed_user_ids
    if len(allowed) == 1:
        return next(iter(allowed))
    raise HTTPException(
        status_code=422,
        detail="Provide user_id or configure exactly one ALLOWED_USER_IDS entry",
    )


def create_app(context: WebContext) -> FastAPI:
    app = FastAPI(
        title="Read Later Reader",
        description="Tokenized, distraction-free article reader and bookmark API.",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        return response

    def error_page(request: Request, status_code: int, message: str, title: str = "Page unavailable"):
        return templates.TemplateResponse(
            request=request,
            name="error.html",
            context={"status_code": status_code, "message": message, "title": title},
            status_code=status_code,
        )

    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        healthy = await context.database.check()
        payload = HealthResponse(
            status="ok" if healthy else "degraded",
            database="ok" if healthy else "unavailable",
        )
        return JSONResponse(payload.model_dump(), status_code=200 if healthy else 503)

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={"dashboard_enabled": bool(context.expected_dashboard_token)},
        )

    @app.get("/b/{token}", response_class=HTMLResponse)
    async def reader_page(request: Request, token: str):
        auth_mode = "reader"
        auth_token = token
        bookmark: Bookmark | None
        if token.isdigit():
            if not _dashboard_allowed(context, request):
                return error_page(request, 404, "This reading link is not valid.")
            bookmark = await context.bookmarks.get(int(token))
            auth_mode = "dashboard"
            auth_token = _provided_dashboard_token(request) or ""
        else:
            try:
                payload = context.signer.verify(token)
            except ExpiredToken:
                return error_page(
                    request,
                    410,
                    "This reading link has expired. Open /library in Telegram to get a fresh link.",
                    title="Link expired",
                )
            except InvalidToken:
                return error_page(request, 404, "This reading link is not valid.")
            bookmark = await context.bookmarks.get_for_user(payload.bookmark_id, payload.user_id)
        if bookmark is None:
            return error_page(request, 404, "This bookmark does not exist.")
        if bookmark.status != "archived":
            return error_page(
                request,
                409,
                "This bookmark has no archived snapshot yet. Retry it from Telegram.",
                title="Snapshot unavailable",
            )
        highlights = await context.bookmarks.list_highlights(bookmark.id, bookmark.user_id)
        reader_context = build_reader_context(
            bookmark,
            highlights,
            auth_mode=auth_mode,
            auth_token=auth_token,
        )
        return templates.TemplateResponse(
            request=request,
            name="reader.html",
            context=reader_context,
        )

    @app.get("/api/bookmarks", response_model=BookmarkList)
    async def list_bookmarks(
        request: Request,
        q: str | None = Query(default=None, max_length=200),
        scope: str = Query(default="all", pattern="^(all|unread|read)$"),
        limit: int = Query(default=20, ge=1, le=50),
        offset: int = Query(default=0, ge=0, le=100_000),
    ) -> BookmarkList:
        _require_dashboard(context, request)
        user_id = _resolve_owner(context, request)
        query = (q or "").strip()
        if query:
            hits, total = await context.bookmarks.search(
                user_id=user_id,
                query=query,
                limit=limit,
                offset=offset,
                scope=scope,
            )
            items = [BookmarkItem.model_validate(search_hit_payload(hit)) for hit in hits]
            return BookmarkList(
                items=items,
                total=total,
                limit=limit,
                offset=offset,
                query=query,
                scope=scope,
            )
        bookmarks = await context.bookmarks.list_bookmarks(
            user_id=user_id,
            scope=scope,
            limit=limit,
            offset=offset,
        )
        total = await context.bookmarks.count_bookmarks(user_id=user_id, scope=scope)
        return BookmarkList(
            items=[BookmarkItem.model_validate(bookmark_summary(item)) for item in bookmarks],
            total=total,
            limit=limit,
            offset=offset,
            scope=scope,
        )

    async def _load_bookmark(bookmark_id: int) -> Bookmark:
        bookmark = await context.bookmarks.get(bookmark_id)
        if bookmark is None:
            raise HTTPException(status_code=404, detail="Bookmark not found")
        return bookmark

    @app.get("/api/bookmarks/{bookmark_id}", response_model=BookmarkDetail)
    async def get_bookmark(request: Request, bookmark_id: int) -> BookmarkDetail:
        _require_dashboard(context, request)
        bookmark = await _load_bookmark(bookmark_id)
        highlights = await context.bookmarks.list_highlights(bookmark.id, bookmark.user_id)
        payload = bookmark_summary(bookmark)
        payload["content_md"] = bookmark.content_md
        payload["content_html"] = safe_content(bookmark)
        payload["highlights"] = [highlight_payload(item) for item in highlights]
        return BookmarkDetail.model_validate(payload)

    @app.post("/api/bookmarks/{bookmark_id}/read", response_model=BookmarkItem)
    async def mark_read(request: Request, bookmark_id: int, body: ReadRequest) -> BookmarkItem:
        _require_dashboard(context, request)
        bookmark = await _load_bookmark(bookmark_id)
        updated = await context.bookmarks.mark_read(bookmark.id, bookmark.user_id, read=body.read)
        if updated is None:
            raise HTTPException(status_code=404, detail="Bookmark not found")
        return BookmarkItem.model_validate(bookmark_summary(updated))

    @app.post("/api/bookmarks/{bookmark_id}/tags", response_model=BookmarkItem)
    async def update_tags(request: Request, bookmark_id: int, body: TagsRequest) -> BookmarkItem:
        _authorize_target(context, request, bookmark_id)
        bookmark = await _load_bookmark(bookmark_id)
        _authorize_bookmark(context, request, bookmark)
        current = list(bookmark.tags)
        if body.tags is not None:
            proposed = list(body.tags)
        else:
            proposed = current
            if body.add:
                proposed.extend(body.add)
            if body.remove:
                removed = {item.strip().lower() for item in body.remove}
                proposed = [tag for tag in proposed if tag.lower() not in removed]
        try:
            updated = await context.bookmarks.set_tags(bookmark.id, bookmark.user_id, proposed)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if updated is None:
            raise HTTPException(status_code=404, detail="Bookmark not found")
        return BookmarkItem.model_validate(bookmark_summary(updated))

    @app.post("/api/bookmarks/{bookmark_id}/highlight", response_model=HighlightOut, status_code=201)
    async def create_highlight(
        request: Request,
        bookmark_id: int,
        body: HighlightRequest,
    ) -> HighlightOut:
        _authorize_target(context, request, bookmark_id)
        bookmark = await _load_bookmark(bookmark_id)
        _authorize_bookmark(context, request, bookmark)
        try:
            highlight = await context.bookmarks.add_highlight(
                bookmark_id=bookmark.id,
                user_id=bookmark.user_id,
                quote=body.quote,
                start_offset=body.start_offset,
                end_offset=body.end_offset,
                note=body.note,
            )
        except BookmarkNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Bookmark not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return HighlightOut.model_validate(highlight_payload(highlight))

    @app.get("/api/bookmarks/{bookmark_id}/highlights", response_model=HighlightList)
    async def list_highlights(request: Request, bookmark_id: int) -> HighlightList:
        _authorize_target(context, request, bookmark_id)
        bookmark = await _load_bookmark(bookmark_id)
        _authorize_bookmark(context, request, bookmark)
        highlights = await context.bookmarks.list_highlights(bookmark.id, bookmark.user_id)
        return HighlightList(
            items=[HighlightOut.model_validate(highlight_payload(item)) for item in highlights]
        )

    @app.get("/api/tags", response_model=TagList)
    async def list_tags(request: Request) -> TagList:
        _require_dashboard(context, request)
        user_id = _resolve_owner(context, request)
        tags = await context.bookmarks.list_tags(user_id)
        return TagList(items=[TagItem(name=tag.name, slug=tag.slug, count=tag.count) for tag in tags])

    @app.exception_handler(Exception)
    async def unhandled_exception(request: Request, _exc: Exception):
        logger.exception("web_request_failed", extra={"status": "error"})
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "Internal server error"}, status_code=500)
        return error_page(request, 500, "The reader encountered an unexpected error.")

    return app
