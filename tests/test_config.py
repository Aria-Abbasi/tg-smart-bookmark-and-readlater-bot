"""Environment configuration parsing and validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from config import DEFAULT_USER_AGENT, ConfigError, Settings, load_dotenv, parse_weekday


def test_from_env_parses_all_values(tmp_path: Path) -> None:
    env = {
        "BOT_TOKEN": "123456789:" + "A" * 35,
        "ALLOWED_USER_IDS": "111, 222",
        "DATABASE_PATH": str(tmp_path / "bookmarks.db"),
        "WEB_HOST": "127.0.0.1",
        "WEB_PORT": "9090",
        "WEB_BASE_URL": "https://reader.example.com",
        "SIGNING_SECRET": "s" * 32,
        "SIGNED_URL_TTL_SECONDS": "3600",
        "DASHBOARD_TOKEN": "d" * 32,
        "DIGEST_DAY": "Monday",
        "DIGEST_HOUR": "7",
        "DIGEST_MINUTE": "5",
        "DIGEST_TIMEZONE": "Europe/Berlin",
        "DIGEST_ARTICLES": "4",
        "FETCH_TIMEOUT_SECONDS": "9.5",
        "FETCH_MAX_BYTES": "1048576",
        "FETCH_MAX_REDIRECTS": "3",
        "FETCH_CONCURRENCY": "3",
        "USER_AGENT": "TestAgent/1.0",
        "SNAPSHOT_MAX_CHARS": "250000",
        "REFRESH_MAX_AGE_DAYS": "5",
        "STALE_REFRESH_DAYS": "20",
        "LOG_LEVEL": "debug",
        "LOG_JSON": "false",
        "ENVIRONMENT": "test",
    }
    settings = Settings.from_env(env)
    assert settings.bot_token.startswith("123456789:")
    assert settings.allowed_user_ids == frozenset({111, 222})
    assert settings.database_path == tmp_path / "bookmarks.db"
    assert settings.web_host == "127.0.0.1"
    assert settings.web_port == 9090
    assert settings.web_base_url == "https://reader.example.com"
    assert settings.signed_url_ttl_seconds == 3600
    assert settings.dashboard_token == "d" * 32
    assert settings.digest_weekday == 0
    assert settings.digest_hour == 7
    assert settings.digest_minute == 5
    assert settings.digest_timezone == "Europe/Berlin"
    assert settings.digest_articles == 4
    assert settings.fetch_timeout_seconds == 9.5
    assert settings.fetch_max_bytes == 1_048_576
    assert settings.fetch_max_redirects == 3
    assert settings.fetch_concurrency == 3
    assert settings.user_agent == "TestAgent/1.0"
    assert settings.snapshot_max_chars == 250_000
    assert settings.refresh_max_age_days == 5
    assert settings.stale_refresh_days == 20
    assert settings.log_level == "DEBUG"
    assert settings.log_json is False
    assert settings.environment == "test"
    assert settings.timezone.key == "Europe/Berlin"


def test_load_dotenv_supports_comments_quotes_and_export(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text(
        "# comment\n"
        "export BOT_TOKEN='123456789:example'\n"
        'SIGNING_SECRET="quoted-secret"\n'
        "EMPTY=\n"
        "NO_EQUALS\n",
        encoding="utf-8",
    )
    values = load_dotenv(path)
    assert values["BOT_TOKEN"] == "123456789:example"
    assert values["SIGNING_SECRET"] == "quoted-secret"
    assert values["EMPTY"] == ""
    assert "NO_EQUALS" not in values
    assert load_dotenv(tmp_path / "missing.env") == {}


def test_from_env_loads_dotenv_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    path = tmp_path / ".env"
    path.write_text(
        "BOT_TOKEN=123456789:from-file\n"
        "SIGNING_SECRET=dotenv-signing-secret-0123456789\n"
        "SNAPSHOT_MAX_CHARS=250000\n",
        encoding="utf-8",
    )
    settings = Settings.from_env(dotenv_path=path)
    assert settings.bot_token == "123456789:from-file"
    assert settings.signing_secret == "dotenv-signing-secret-0123456789"
    assert settings.snapshot_max_chars == 250_000


def test_from_env_reads_default_dotenv_from_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    for key in ("BOT_TOKEN", "SIGNING_SECRET", "SNAPSHOT_MAX_CHARS"):
        monkeypatch.delenv(key, raising=False)
    (tmp_path / ".env").write_text(
        "BOT_TOKEN=123456789:from-default-dotenv\n"
        "SIGNING_SECRET=default-dotenv-signing-secret\n"
        "SNAPSHOT_MAX_CHARS=350000\n",
        encoding="utf-8",
    )
    settings = Settings.from_env()
    assert settings.bot_token == "123456789:from-default-dotenv"
    assert settings.signing_secret == "default-dotenv-signing-secret"
    assert settings.snapshot_max_chars == 350_000


def test_process_environment_wins_over_dotenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "123456789:from-process")
    monkeypatch.setenv("SNAPSHOT_MAX_CHARS", "180000")
    path = tmp_path / ".env"
    path.write_text(
        "BOT_TOKEN=123456789:from-file\nSNAPSHOT_MAX_CHARS=250000\n",
        encoding="utf-8",
    )
    settings = Settings.from_env(dotenv_path=path)
    assert settings.bot_token == "123456789:from-process"
    assert settings.snapshot_max_chars == 180_000


def test_from_env_defaults_are_safe() -> None:
    settings = Settings.from_env({})
    assert settings.bot_token == ""
    assert settings.allowed_user_ids == frozenset()
    assert settings.web_base_url == "http://localhost:8080"
    assert settings.dashboard_token is None
    assert settings.digest_weekday == 6
    assert settings.digest_timezone == "UTC"
    assert settings.user_agent == DEFAULT_USER_AGENT
    assert settings.environment == "production"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("WEB_PORT", "0"),
        ("WEB_PORT", "not-a-number"),
        ("DIGEST_DAY", "funday"),
        ("DIGEST_DAY", "9"),
        ("DIGEST_HOUR", "24"),
        ("ALLOWED_USER_IDS", "abc"),
        ("ALLOWED_USER_IDS", "-1"),
        ("DIGEST_TIMEZONE", "Mars/Olympus"),
        ("SIGNING_SECRET", "short"),
        ("DASHBOARD_TOKEN", "short"),
        ("LOG_LEVEL", "LOUD"),
        ("LOG_JSON", "maybe"),
        ("FETCH_CONCURRENCY", "0"),
        ("FETCH_MAX_BYTES", "1"),
        ("SNAPSHOT_MAX_CHARS", "10"),
        ("SIGNED_URL_TTL_SECONDS", "5"),
    ],
)
def test_from_env_rejects_bad_values(key: str, value: str) -> None:
    with pytest.raises(ConfigError):
        Settings.from_env({key: value})


def test_parse_weekday_accepts_names_and_numbers() -> None:
    assert parse_weekday("sunday") == 6
    assert parse_weekday("MONDAY") == 0
    assert parse_weekday("3") == 3
    with pytest.raises(ConfigError):
        parse_weekday("8")


def test_allowlist_and_signing_secret_helpers() -> None:
    settings = Settings(allowed_user_ids=frozenset({7}), signing_secret="x" * 20)
    assert settings.is_user_allowed(7) is True
    assert settings.is_user_allowed(8) is False
    assert Settings().is_user_allowed(8) is True
    assert Settings().is_user_allowed(None) is False
    assert settings.resolve_signing_secret() == "x" * 20
    derived = Settings(bot_token="123:abc").resolve_signing_secret()
    assert len(derived) == 64
    with pytest.raises(ConfigError):
        Settings().resolve_signing_secret()
    with pytest.raises(ConfigError):
        Settings().require_bot_token()


def test_describe_does_not_leak_credentials() -> None:
    settings = Settings(
        bot_token="123456789:" + "A" * 35,
        signing_secret="super-secret-signing-value",
        dashboard_token="secret-dashboard-value",
        allowed_user_ids=frozenset({1, 2}),
    )
    description = str(settings.describe())
    assert "super-secret" not in description
    assert "secret-dashboard" not in description
    assert "123456789" not in description
    assert "allowlist_size" in description


def test_reader_base_url_and_database_file(tmp_path: Path) -> None:
    settings = Settings(web_base_url="https://example.com/reader/", database_path=tmp_path / "x.db")
    assert settings.reader_base_url == "https://example.com/reader"
    assert settings.database_file == tmp_path / "x.db"
