"""Timezone-aware UTC helpers shared across the application."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, tzinfo


def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def coerce_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def to_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return coerce_utc(value).isoformat(timespec="seconds")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return coerce_utc(parsed)


def human_date(value: datetime | None, fallback: str = "unknown") -> str:
    if value is None:
        return fallback
    return coerce_utc(value).strftime("%d %b %Y")


def local_week_start(moment: datetime, timezone: tzinfo) -> str:
    local = coerce_utc(moment).astimezone(timezone)
    monday = local.date() - timedelta(days=local.weekday())
    return monday.isoformat()


def week_bounds(week_start: date) -> tuple[date, date]:
    return week_start, week_start + timedelta(days=6)


def age_days(saved_at: datetime, now: datetime) -> float:
    delta = coerce_utc(now) - coerce_utc(saved_at)
    return max(delta.total_seconds() / 86_400.0, 0.0)
