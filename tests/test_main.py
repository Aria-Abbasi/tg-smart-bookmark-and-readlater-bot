"""Process entrypoint configuration check."""

from __future__ import annotations

import json

import pytest

from main import main


def test_check_prints_safe_configuration(monkeypatch: pytest.MonkeyPatch, capsys, tmp_path) -> None:
    monkeypatch.setenv("BOT_TOKEN", "123456789:" + "A" * 35)
    monkeypatch.setenv("SIGNING_SECRET", "unit-test-signing-secret-0123456789")
    monkeypatch.setenv("DASHBOARD_TOKEN", "unit-test-dashboard-token-0123456789")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "bookmarks.db"))
    monkeypatch.setenv("ALLOWED_USER_IDS", "111")
    assert main(["--check"]) == 0
    output = capsys.readouterr().out
    payload = json.loads(output)
    assert payload["status"] == "ok"
    assert payload["config"]["dashboard_api"] is True
    assert payload["config"]["allowlist_size"] == 1
    assert "BOT_TOKEN" not in output
    assert "unit-test-signing-secret" not in output
    assert "unit-test-dashboard-token" not in output


def test_check_fails_without_bot_token(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setenv("BOT_TOKEN", "")
    assert main(["--check"]) == 2
    assert "configuration error" in capsys.readouterr().err
