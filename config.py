"""Environment-driven configuration for the read-later bot.

Configuration is loaded lazily so importing the package never requires a live
Telegram token. The bot token is only enforced by the process entrypoint.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import dotenv_values

TRUE_VALUES = {"1", "true", "yes", "on"}
FALSE_VALUES = {"0", "false", "no", "off", ""}
LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
DEFAULT_USER_AGENT = (
    "TelegramReadLaterBot/1.0 "
    "(+https://github.com/Aria-Abbasi/tg-smart-bookmark-and-readlater-bot)"
)
WEEKDAY_NAMES = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


class ConfigError(ValueError):
    """Raised when an environment value is missing or malformed."""


def _env_value(env: Mapping[str, str], name: str, default: str) -> str:
    value = env.get(name)
    return default if value is None else value.strip()


def load_dotenv(path: str | Path) -> dict[str, str]:
    """Load a dotenv file with python-dotenv and return plain key/value pairs.

    Full-line comments, blank lines, an optional leading "export", single or
    double quoted values, and inline comments are supported. Values are parsed
    without shell interpolation so a .env file cannot rewrite process values.
    Existing process environment values win when this mapping is merged.
    """
    dotenv_path = Path(path)
    if not dotenv_path.is_file():
        return {}
    values: dict[str, str] = {}
    for key, value in dotenv_values(dotenv_path, interpolate=False).items():
        if key and value is not None:
            values[key] = value
    return values


def _env_int(env: Mapping[str, str], name: str, default: int, minimum: int, maximum: int) -> int:
    raw = _env_value(env, name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc
    if not minimum <= value <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}, got {value}")
    return value


def _env_float(env: Mapping[str, str], name: str, default: float, minimum: float, maximum: float) -> float:
    raw = _env_value(env, name, str(default))
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from exc
    if not minimum <= value <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}, got {value}")
    return value


def _env_bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = _env_value(env, name, "true" if default else "false").lower()
    if raw in TRUE_VALUES:
        return True
    if raw in FALSE_VALUES:
        return False
    raise ConfigError(f"{name} must be a boolean, got {raw!r}")


def _parse_user_ids(raw: str) -> frozenset[int]:
    if not raw:
        return frozenset()
    ids: set[int] = set()
    for chunk in raw.split(","):
        item = chunk.strip()
        if not item:
            continue
        try:
            user_id = int(item)
        except ValueError as exc:
            raise ConfigError(f"ALLOWED_USER_IDS contains a non-numeric value: {item!r}") from exc
        if user_id <= 0:
            raise ConfigError(f"ALLOWED_USER_IDS must contain positive ids, got {user_id}")
        ids.add(user_id)
    return frozenset(ids)


def parse_weekday(raw: str) -> int:
    value = raw.strip().lower()
    if value in WEEKDAY_NAMES:
        return WEEKDAY_NAMES[value]
    try:
        number = int(value)
    except ValueError as exc:
        raise ConfigError(
            f"DIGEST_DAY must be 0-6 or a weekday name, got {raw!r}"
        ) from exc
    if not 0 <= number <= 6:
        raise ConfigError(f"DIGEST_DAY must be between 0 and 6, got {number}")
    return number


@dataclass(frozen=True, slots=True)
class Settings:
    """Validated runtime settings shared by the bot, scheduler, and web reader."""

    bot_token: str = ""
    allowed_user_ids: frozenset[int] = field(default_factory=frozenset)
    database_path: Path = Path("./data/bookmarks.db")
    web_host: str = "0.0.0.0"
    web_port: int = 8080
    web_base_url: str = "http://localhost:8080"
    signing_secret: str = ""
    signed_url_ttl_seconds: int = 604_800
    dashboard_token: str | None = None
    digest_weekday: int = 6
    digest_hour: int = 9
    digest_minute: int = 0
    digest_timezone: str = "UTC"
    digest_articles: int = 3
    fetch_timeout_seconds: float = 15.0
    fetch_max_bytes: int = 3 * 1024 * 1024
    fetch_max_redirects: int = 5
    fetch_concurrency: int = 4
    user_agent: str = DEFAULT_USER_AGENT
    refresh_max_age_days: int = 7
    stale_refresh_days: int = 30
    snapshot_max_chars: int = 400_000
    log_level: str = "INFO"
    log_json: bool = True
    environment: str = "production"

    def __post_init__(self) -> None:
        if not 1 <= self.web_port <= 65_535:
            raise ConfigError(f"WEB_PORT must be between 1 and 65535, got {self.web_port}")
        if not 60 <= self.signed_url_ttl_seconds <= 31_536_000:
            raise ConfigError("SIGNED_URL_TTL_SECONDS must be between 60 and 31536000")
        if not 0 <= self.digest_weekday <= 6:
            raise ConfigError("DIGEST_DAY must be between 0 and 6")
        if not 0 <= self.digest_hour <= 23:
            raise ConfigError("DIGEST_HOUR must be between 0 and 23")
        if not 0 <= self.digest_minute <= 59:
            raise ConfigError("DIGEST_MINUTE must be between 0 and 59")
        if not 1 <= self.digest_articles <= 10:
            raise ConfigError("DIGEST_ARTICLES must be between 1 and 10")
        if not 1.0 <= self.fetch_timeout_seconds <= 120.0:
            raise ConfigError("FETCH_TIMEOUT_SECONDS must be between 1 and 120")
        if not 64 * 1024 <= self.fetch_max_bytes <= 10 * 1024 * 1024:
            raise ConfigError("FETCH_MAX_BYTES must be between 65536 and 10485760")
        if not 0 <= self.fetch_max_redirects <= 10:
            raise ConfigError("FETCH_MAX_REDIRECTS must be between 0 and 10")
        if not 1 <= self.fetch_concurrency <= 16:
            raise ConfigError("FETCH_CONCURRENCY must be between 1 and 16")
        if self.refresh_max_age_days < 1 or self.stale_refresh_days < 1:
            raise ConfigError("refresh day limits must be at least 1")
        if self.snapshot_max_chars < 1000:
            raise ConfigError("snapshot_max_chars must be at least 1000")
        if self.signing_secret and len(self.signing_secret) < 16:
            raise ConfigError("SIGNING_SECRET must be at least 16 characters")
        if self.dashboard_token is not None and len(self.dashboard_token) < 16:
            raise ConfigError("DASHBOARD_TOKEN must be at least 16 characters when set")
        if self.log_level.upper() not in LOG_LEVELS:
            raise ConfigError(f"LOG_LEVEL must be one of {sorted(LOG_LEVELS)}")
        if any(user_id <= 0 for user_id in self.allowed_user_ids):
            raise ConfigError("ALLOWED_USER_IDS must contain positive ids")
        try:
            ZoneInfo(self.digest_timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ConfigError(f"Unknown DIGEST_TIMEZONE: {self.digest_timezone!r}") from exc

    @property
    def timezone(self) -> ZoneInfo:
        return ZoneInfo(self.digest_timezone)

    @property
    def reader_base_url(self) -> str:
        return self.web_base_url.rstrip("/")

    @property
    def database_file(self) -> Path:
        return Path(self.database_path).expanduser()

    def is_user_allowed(self, user_id: int | None) -> bool:
        if user_id is None:
            return False
        return not self.allowed_user_ids or user_id in self.allowed_user_ids

    def require_bot_token(self) -> str:
        token = self.bot_token.strip()
        if not token or ":" not in token:
            raise ConfigError("BOT_TOKEN is required and must look like '<id>:<secret>'")
        return token

    def resolve_signing_secret(self) -> str:
        if self.signing_secret:
            return self.signing_secret
        if self.bot_token:
            digest = hashlib.sha256(f"reader-links:{self.bot_token}".encode()).hexdigest()
            return digest
        raise ConfigError("SIGNING_SECRET is required when BOT_TOKEN is not configured")

    def describe(self) -> dict[str, object]:
        """Safe, loggable summary that never exposes credentials."""
        return {
            "environment": self.environment,
            "database_path": str(self.database_file),
            "web_base_url": self.reader_base_url,
            "digest_schedule": (
                f"weekday={self.digest_weekday} "
                f"{self.digest_hour:02d}:{self.digest_minute:02d}"
            ),
            "digest_timezone": self.digest_timezone,
            "allowlist_size": len(self.allowed_user_ids),
            "dashboard_api": self.dashboard_token is not None,
            "log_level": self.log_level,
        }

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        dotenv_path: str | Path | None = None,
    ) -> Settings:
        if env is not None:
            source = dict(env)
        else:
            source = dict(os.environ)
            for key, value in load_dotenv(dotenv_path or Path(".env")).items():
                source.setdefault(key, value)
        web_port = _env_int(source, "WEB_PORT", 8080, 1, 65_535)
        dashboard_raw = _env_value(source, "DASHBOARD_TOKEN", "")
        return cls(
            bot_token=_env_value(source, "BOT_TOKEN", ""),
            allowed_user_ids=_parse_user_ids(_env_value(source, "ALLOWED_USER_IDS", "")),
            database_path=Path(_env_value(source, "DATABASE_PATH", "./data/bookmarks.db")),
            web_host=_env_value(source, "WEB_HOST", "0.0.0.0"),
            web_port=web_port,
            web_base_url=_env_value(source, "WEB_BASE_URL", f"http://localhost:{web_port}"),
            signing_secret=_env_value(source, "SIGNING_SECRET", ""),
            signed_url_ttl_seconds=_env_int(source, "SIGNED_URL_TTL_SECONDS", 604_800, 60, 31_536_000),
            dashboard_token=dashboard_raw or None,
            digest_weekday=parse_weekday(_env_value(source, "DIGEST_DAY", "sunday")),
            digest_hour=_env_int(source, "DIGEST_HOUR", 9, 0, 23),
            digest_minute=_env_int(source, "DIGEST_MINUTE", 0, 0, 59),
            digest_timezone=_env_value(source, "DIGEST_TIMEZONE", "UTC"),
            digest_articles=_env_int(source, "DIGEST_ARTICLES", 3, 1, 10),
            fetch_timeout_seconds=_env_float(source, "FETCH_TIMEOUT_SECONDS", 15.0, 1.0, 120.0),
            fetch_max_bytes=_env_int(source, "FETCH_MAX_BYTES", 3 * 1024 * 1024, 65_536, 10_485_760),
            fetch_max_redirects=_env_int(source, "FETCH_MAX_REDIRECTS", 5, 0, 10),
            fetch_concurrency=_env_int(source, "FETCH_CONCURRENCY", 4, 1, 16),
            user_agent=_env_value(source, "USER_AGENT", DEFAULT_USER_AGENT),
            snapshot_max_chars=_env_int(source, "SNAPSHOT_MAX_CHARS", 400_000, 10_000, 2_000_000),
            refresh_max_age_days=_env_int(source, "REFRESH_MAX_AGE_DAYS", 7, 1, 365),
            stale_refresh_days=_env_int(source, "STALE_REFRESH_DAYS", 30, 1, 3650),
            log_level=_env_value(source, "LOG_LEVEL", "INFO").upper(),
            log_json=_env_bool(source, "LOG_JSON", True),
            environment=_env_value(source, "ENVIRONMENT", "production"),
        )
