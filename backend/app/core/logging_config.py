"""Structured JSON / text logging configuration and X-Request-ID context propagation."""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

REQUEST_ID_HEADER = "X-Request-ID"
SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

request_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

_EXTRA_FIELDS = (
    "method",
    "path",
    "status_code",
    "duration_ms",
    "client_ip",
    "user_id",
)


def resolve_request_id(incoming: Optional[str]) -> str:
    """Return a sanitized incoming X-Request-ID or generate a compact random hex ID."""
    if incoming:
        candidate = incoming.strip()
        if SAFE_REQUEST_ID_RE.match(candidate):
            return candidate
    return uuid.uuid4().hex[:16]


def get_current_request_id() -> str:
    return request_id_ctx.get()


class RequestIdFilter(logging.Filter):
    """Attach the active correlation request_id to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", None):
            record.request_id = request_id_ctx.get()
        return True


class JsonLogFormatter(logging.Formatter):
    """Compact single-line JSON log formatter suitable for Loki, ELK, Docker, and systemd journal."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", request_id_ctx.get()),
        }
        for key in _EXTRA_FIELDS:
            val = getattr(record, key, None)
            if val is not None:
                payload[key] = val
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(log_level: str = "INFO", log_format: str = "auto", is_production: bool = False) -> None:
    """Configure root logging in JSON (default in production) or readable text mode."""
    resolved_format = (log_format or "auto").strip().lower()
    if resolved_format == "auto":
        resolved_format = "json" if is_production else "text"

    level_name = (log_level or "INFO").strip().upper()
    level = getattr(logging, level_name, logging.INFO)

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestIdFilter())
    if resolved_format == "json":
        handler.setFormatter(JsonLogFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(
                fmt="%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(level)
    root.addHandler(handler)

    for noisy in ("uvicorn.access",):
        logging.getLogger(noisy).setLevel(logging.WARNING if resolved_format == "json" else level)
