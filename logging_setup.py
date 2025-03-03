"""Structured JSON logging with credential redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

TOKEN_PATTERN = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{20,}\b")
SECRET_PATTERN = re.compile(r"(?i)(token|secret|authorization|password)=([^\s&]+)")
REDACTED = "<redacted>"
EXTRA_FIELDS = ("user_id", "bookmark_id", "chat_id", "command", "job", "duration_ms", "status")


def redact(text: str) -> str:
    text = TOKEN_PATTERN.sub(REDACTED, text)
    return SECRET_PATTERN.sub(lambda match: f"{match.group(1)}={REDACTED}", text)


class JsonFormatter(logging.Formatter):
    """One JSON object per line, suitable for container log collectors."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "event": redact(record.getMessage()),
        }
        for field in EXTRA_FIELDS:
            if hasattr(record, field):
                payload[field] = getattr(record, field)
        if record.exc_info:
            payload["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        return redact(message)


def configure_logging(level: str = "INFO", json_logs: bool = True) -> None:
    """Install a single stdout handler on the root logger, idempotently."""
    handler = logging.StreamHandler(sys.stdout)
    if json_logs:
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(TextFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level.upper())
    for noisy in ("aiogram.event", "httpx", "httpcore", "uvicorn.access", "trafilatura"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
