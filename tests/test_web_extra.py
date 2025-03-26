"""Reader API authorization ordering, limits, and failed snapshots."""

from __future__ import annotations

import httpx
import pytest
from conftest import USER_ID

from web.security import LinkSigner

DASHBOARD = "test-dashboard-token-0123456789"
AUTH = {"X-Dashboard-Token": DASHBOARD}


async def test_highlight_rejects_missing_authentication_before_lookup(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(
        "/api/bookmarks/99999/highlight",
        json={"quote": "text", "start_offset": 0, "end_offset": 4},
    )
    assert response.status_code == 401


async def test_highlight_missing_bookmark_with_valid_token_is_404(
    client: httpx.AsyncClient,
    signer: LinkSigner,
) -> None:
    token = signer.issue(99999, USER_ID)
    response = await client.get(
        "/api/bookmarks/99999/highlights",
        headers={"X-Reader-Token": token},
    )
    assert response.status_code == 404


async def test_reader_page_for_failed_snapshot(
    client: httpx.AsyncClient,
    signer: LinkSigner,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Failed snapshot", status="failed")
    token = signer.issue(bookmark.id, USER_ID)
    response = await client.get(f"/b/{token}")
    assert response.status_code == 409
    assert "no archived snapshot" in response.text


async def test_reader_token_can_edit_tags(
    client: httpx.AsyncClient,
    signer: LinkSigner,
    make_bookmark,
) -> None:
    bookmark = await make_bookmark(title="Reader tags", tags=("python",))
    token = signer.issue(bookmark.id, USER_ID)
    added = await client.post(
        f"/api/bookmarks/{bookmark.id}/tags",
        headers={"X-Reader-Token": token},
        json={"add": ["reading-list"]},
    )
    assert added.status_code == 200
    assert "reading-list" in added.json()["tags"]
    removed = await client.post(
        f"/api/bookmarks/{bookmark.id}/tags",
        headers={"X-Reader-Token": token},
        json={"remove": ["python"]},
    )
    assert "python" not in removed.json()["tags"]
    other = await make_bookmark(title="Other reader tags")
    foreign = await client.post(
        f"/api/bookmarks/{other.id}/tags",
        headers={"X-Reader-Token": token},
        json={"add": ["blocked"]},
    )
    assert foreign.status_code == 403


async def test_api_query_limits_and_scope_validation(
    client: httpx.AsyncClient,
    make_bookmark,
) -> None:
    await make_bookmark()
    too_large = await client.get(
        "/api/bookmarks",
        params={"user_id": USER_ID, "limit": 51},
        headers=AUTH,
    )
    assert too_large.status_code == 422
    bad_scope = await client.get(
        "/api/bookmarks",
        params={"user_id": USER_ID, "scope": "everything"},
        headers=AUTH,
    )
    assert bad_scope.status_code == 422
    negative_offset = await client.get(
        "/api/bookmarks",
        params={"user_id": USER_ID, "offset": -1},
        headers=AUTH,
    )
    assert negative_offset.status_code == 422


async def test_api_accepts_bearer_auth_and_lists_tags(
    client: httpx.AsyncClient,
    make_bookmark,
) -> None:
    await make_bookmark(title="Tag API article", tags=("python", "data"))
    response = await client.get(
        "/api/tags",
        params={"user_id": USER_ID},
        headers={"Authorization": f"Bearer {DASHBOARD}"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert {item["slug"] for item in payload["items"]} == {"python", "data"}


@pytest.mark.parametrize("path", ["/api/bookmarks", "/api/tags"])
async def test_api_error_responses_keep_security_headers(
    client: httpx.AsyncClient,
    path: str,
) -> None:
    response = await client.get(path, params={"user_id": USER_ID})
    assert response.status_code == 401
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
