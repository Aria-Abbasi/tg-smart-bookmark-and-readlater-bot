"""FastAPI reader links, secure headers, API auth, CRUD, and highlighting."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import httpx
import pytest
import pytest_asyncio
from conftest import USER_ID
from fastapi.testclient import TestClient

from config import Settings
from db.bookmark_store import BookmarkStore
from time_utils import utc_now
from web.app import WebContext, create_app
from web.security import LinkSigner

DASHBOARD = "test-dashboard-token-0123456789"
AUTH = {"X-Dashboard-Token": DASHBOARD}


class HealthyDatabase:
    async def check(self) -> bool:
        return True


@pytest.fixture
def disabled_api_app(settings: Settings, database, bookmarks: BookmarkStore, signer: LinkSigner):
    disabled = replace(settings, dashboard_token=None)
    return create_app(
        WebContext(database=database, bookmarks=bookmarks, signer=signer, settings=disabled)
    )


@pytest_asyncio.fixture
async def disabled_client(disabled_api_app):
    transport = httpx.ASGITransport(app=disabled_api_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        yield http_client


async def test_healthz_and_security_headers(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["cache-control"] == "no-store"


async def test_landing_page_has_no_private_data(client: httpx.AsyncClient) -> None:
    response = await client.get("/")
    assert response.status_code == 200
    assert "Your saved articles" in response.text
    assert "No trackers" in response.text


async def test_signed_reader_page_renders_snapshot(
    client: httpx.AsyncClient,
    signer: LinkSigner,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(
        title="Reader test article",
        content="A distraction free reading test with unique content.",
        tags=("python", "data"),
    )
    token = signer.issue(bookmark.id, USER_ID)
    response = await client.get(f"/b/{token}")
    assert response.status_code == 200
    assert "Reader test article" in response.text
    assert "min read" in response.text
    assert "#python" in response.text
    assert "A distraction free reading test" in response.text
    assert "reader.js" in response.text
    assert 'id="tag-input"' in response.text
    assert "Add tag" in response.text
    assert 'id="find-input"' in response.text
    assert "Find" in response.text


@pytest.mark.parametrize("mutate", ["tamper", "expired"])
async def test_reader_link_tamper_and_expiry(
    client: httpx.AsyncClient,
    signer: LinkSigner,
    make_bookmark,
    settings: Settings,
    mutate: str,
) -> None:
    bookmark = await make_bookmark(title="Protected")
    if mutate == "expired":
        token = signer.issue(
            bookmark.id,
            USER_ID,
            now=utc_now() - timedelta(seconds=settings.signed_url_ttl_seconds + 120),
        )
        response = await client.get(f"/b/{token}")
        assert response.status_code == 410
        assert "expired" in response.text.lower()
        return
    token = signer.issue(bookmark.id, USER_ID)
    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
    response = await client.get(f"/b/{tampered}")
    assert response.status_code == 404


async def test_dashboard_fallback_needs_the_dashboard_token(
    client: httpx.AsyncClient,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Dashboard fallback")
    assert (await client.get(f"/b/{bookmark.id}")).status_code == 404
    allowed = await client.get(f"/b/{bookmark.id}", params={"token": DASHBOARD})
    assert allowed.status_code == 200
    wrong = await client.get(f"/b/{bookmark.id}", params={"token": "wrong-dashboard-token"})
    assert wrong.status_code == 404


async def test_signed_link_cannot_read_another_users_bookmark(
    client: httpx.AsyncClient,
    signer: LinkSigner,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Owned by 111")
    token = signer.issue(bookmark.id, 222)
    response = await client.get(f"/b/{token}")
    assert response.status_code == 404


async def test_api_requires_dashboard_token(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/bookmarks", params={"user_id": USER_ID})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    response = await client.get(
        "/api/bookmarks",
        params={"user_id": USER_ID},
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert response.status_code == 401


async def test_api_disabled_without_dashboard_configuration(disabled_client: httpx.AsyncClient) -> None:
    response = await disabled_client.get("/api/bookmarks", params={"user_id": USER_ID})
    assert response.status_code == 503
    assert (await disabled_client.get("/healthz")).status_code == 200


async def test_api_list_pagination_and_owner_resolution(
    client: httpx.AsyncClient,
    make_bookmark,
) -> None:
    for index in range(3):
        await make_bookmark(title=f"Listed {index}")
    response = await client.get(
        "/api/bookmarks",
        params={"user_id": USER_ID, "limit": 2, "offset": 0, "scope": "all"},
        headers=AUTH,
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert len(payload["items"]) == 2
    assert payload["limit"] == 2
    assert payload["items"][0]["title"]
    second = await client.get(
        "/api/bookmarks",
        params={"user_id": USER_ID, "limit": 2, "offset": 2, "scope": "all"},
        headers=AUTH,
    )
    assert len(second.json()["items"]) == 1
    missing_owner = await client.get("/api/bookmarks", headers=AUTH)
    assert missing_owner.status_code == 422


async def test_api_search_returns_rank_and_snippet(
    client: httpx.AsyncClient,
    make_bookmark,
) -> None:
    await make_bookmark(title="Search me", content="A unique needle phrase in the body.")
    response = await client.get(
        "/api/bookmarks",
        params={"user_id": USER_ID, "q": "needle"},
        headers=AUTH,
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    item = payload["items"][0]
    assert item["rank"] is not None
    assert "<b>needle</b>" in item["snippet"].lower()


async def test_api_detail_sanitizes_content(
    client: httpx.AsyncClient,
    make_bookmark,
    article_factory,
    bookmarks: BookmarkStore,
    users,
) -> None:
    await users.ensure_user(USER_ID)
    bookmark = await make_bookmark(title="Detail article", content="Plain detail body")
    dirty = article_factory(
        title="Detail article",
        content_html=(
            "<h1>Detail article</h1><p>Safe text.</p><script>alert(1)</script>"
            '<img src="x" onerror="alert(2)">'
        ),
    )
    await bookmarks.apply_snapshot(bookmark.id, USER_ID, dirty)
    response = await client.get(f"/api/bookmarks/{bookmark.id}", headers=AUTH)
    assert response.status_code == 200
    payload = response.json()
    assert payload["content_md"]
    assert "script" not in payload["content_html"].lower()
    assert "onerror" not in payload["content_html"].lower()
    assert (await client.get("/api/bookmarks/99999", headers=AUTH)).status_code == 404


async def test_api_mark_read_and_unread(client: httpx.AsyncClient, make_bookmark) -> None:
    bookmark = await make_bookmark(title="Read state")
    read = await client.post(
        f"/api/bookmarks/{bookmark.id}/read",
        headers=AUTH,
        json={"read": True},
    )
    assert read.status_code == 200
    assert read.json()["read_at"] is not None
    unread = await client.post(
        f"/api/bookmarks/{bookmark.id}/read",
        headers=AUTH,
        json={"read": False},
    )
    assert unread.status_code == 200
    assert unread.json()["read_at"] is None
    invalid = await client.post(
        f"/api/bookmarks/{bookmark.id}/read",
        headers=AUTH,
        json={"read": "not-a-bool"},
    )
    assert invalid.status_code == 422


async def test_api_tag_updates_and_limits(client: httpx.AsyncClient, make_bookmark) -> None:
    bookmark = await make_bookmark(title="Tagged through API", tags=("python",))
    added = await client.post(
        f"/api/bookmarks/{bookmark.id}/tags",
        headers=AUTH,
        json={"add": ["Reading List"]},
    )
    assert added.status_code == 200
    assert "reading-list" in added.json()["tags"]
    replaced = await client.post(
        f"/api/bookmarks/{bookmark.id}/tags",
        headers=AUTH,
        json={"tags": ["alpha", "beta"]},
    )
    assert replaced.status_code == 200
    assert replaced.json()["tags"] == ["alpha", "beta"]
    removed = await client.post(
        f"/api/bookmarks/{bookmark.id}/tags",
        headers=AUTH,
        json={"remove": ["alpha"]},
    )
    assert removed.json()["tags"] == ["beta"]
    too_many = await client.post(
        f"/api/bookmarks/{bookmark.id}/tags",
        headers=AUTH,
        json={"tags": [f"tag{index}" for index in range(9)]},
    )
    assert too_many.status_code == 422
    empty = await client.post(
        f"/api/bookmarks/{bookmark.id}/tags",
        headers=AUTH,
        json={},
    )
    assert empty.status_code == 422


async def test_reader_token_can_create_and_list_highlights(
    client: httpx.AsyncClient,
    signer: LinkSigner,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(content="A sentence worth keeping for later.")
    token = signer.issue(bookmark.id, USER_ID)
    created = await client.post(
        f"/api/bookmarks/{bookmark.id}/highlight",
        headers={"X-Reader-Token": token},
        json={
            "quote": "sentence worth keeping",
            "start_offset": 2,
            "end_offset": 24,
            "note": "Keep this",
        },
    )
    assert created.status_code == 201
    payload = created.json()
    assert payload["quote"] == "sentence worth keeping"
    listed = await client.get(
        f"/api/bookmarks/{bookmark.id}/highlights",
        headers={"X-Reader-Token": token},
    )
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [payload["id"]]
    assert listed.json()["items"][0]["note"] == "Keep this"


async def test_highlight_authorization_and_validation(
    client: httpx.AsyncClient,
    signer: LinkSigner,
    make_bookmark,
) -> None:
    first = await make_bookmark(content="First article body text")
    second = await make_bookmark(content="Second article body text")
    foreign_token = signer.issue(second.id, USER_ID)
    forbidden = await client.post(
        f"/api/bookmarks/{first.id}/highlight",
        headers={"X-Reader-Token": foreign_token},
        json={"quote": "article", "start_offset": 0, "end_offset": 7},
    )
    assert forbidden.status_code == 403
    unauthorized = await client.post(
        f"/api/bookmarks/{first.id}/highlight",
        json={"quote": "article", "start_offset": 0, "end_offset": 7},
    )
    assert unauthorized.status_code == 401
    invalid = await client.post(
        f"/api/bookmarks/{first.id}/highlight",
        headers=AUTH,
        json={"quote": "article", "start_offset": 10, "end_offset": 5},
    )
    assert invalid.status_code == 422
    dashboard = await client.post(
        f"/api/bookmarks/{first.id}/highlight",
        headers=AUTH,
        json={"quote": "article", "start_offset": 0, "end_offset": 7},
    )
    assert dashboard.status_code == 201


async def test_reader_page_escapes_stored_xss(
    client: httpx.AsyncClient,
    signer: LinkSigner,
    make_bookmark,
    bookmarks: BookmarkStore,
    article_factory,
) -> None:
    bookmark = await make_bookmark(title="XSS reader")
    dirty = article_factory(
        title="XSS reader",
        content_html=(
            "<h1>XSS reader</h1><p>Safe paragraph.</p><script>alert(1)</script>"
            '<a href="javascript:alert(2)">bad link</a><img src="x" onerror="alert(3)">'
        ),
    )
    await bookmarks.apply_snapshot(bookmark.id, USER_ID, dirty)
    token = signer.issue(bookmark.id, USER_ID)
    response = await client.get(f"/b/{token}")
    assert response.status_code == 200
    lowered = response.text.lower()
    assert "alert(1)" not in lowered
    assert "javascript:" not in lowered
    assert "onerror" not in lowered
    assert "safe paragraph" in lowered


async def test_static_stylesheet_is_served(client: httpx.AsyncClient) -> None:
    response = await client.get("/static/reader.css")
    assert response.status_code == 200
    assert "text/css" in response.headers["content-type"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_healthz_with_fastapi_testclient(
    settings: Settings,
    bookmarks: BookmarkStore,
    signer: LinkSigner,
) -> None:
    app = create_app(
        WebContext(
            database=HealthyDatabase(),
            bookmarks=bookmarks,
            signer=signer,
            settings=settings,
        )
    )
    with TestClient(app) as test_client:
        response = test_client.get("/healthz")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert test_client.get("/").status_code == 200
