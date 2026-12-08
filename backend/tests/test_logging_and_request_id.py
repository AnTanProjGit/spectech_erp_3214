"""Unit tests for structured JSON logging and X-Request-ID sanitization."""

from __future__ import annotations

import json
import logging

from app.core.logging_config import (
    JsonLogFormatter,
    RequestIdFilter,
    request_id_ctx,
    resolve_request_id,
)


def test_resolve_request_id_accepts_safe_values() -> None:
    assert resolve_request_id("req-abc_123.45") == "req-abc_123.45"
    assert resolve_request_id("  trace-001  ") == "trace-001"


def test_resolve_request_id_rejects_unsafe_or_empty_values() -> None:
    for bad in (None, "", "   ", "bad\nheader", "x" * 65, "id with spaces", "<script>"):
        generated = resolve_request_id(bad)
        assert len(generated) == 16
        assert generated.isalnum()


def test_json_log_formatter_emits_valid_json_with_request_id() -> None:
    formatter = JsonLogFormatter()
    filt = RequestIdFilter()
    token = request_id_ctx.set("req-test-42")
    try:
        record = logging.LogRecord(
            name="specialtech.access",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="%s %s -> %s",
            args=("GET", "/api/v1/health/live", 200),
            exc_info=None,
        )
        record.method = "GET"
        record.path = "/api/v1/health/live"
        record.status_code = 200
        record.duration_ms = 1.25
        record.client_ip = "127.0.0.1"
        assert filt.filter(record) is True
        raw = formatter.format(record)
        data = json.loads(raw)
        assert data["request_id"] == "req-test-42"
        assert data["level"] == "INFO"
        assert data["method"] == "GET"
        assert data["path"] == "/api/v1/health/live"
        assert data["status_code"] == 200
        assert data["duration_ms"] == 1.25
        assert data["client_ip"] == "127.0.0.1"
        assert "timestamp" in data
    finally:
        request_id_ctx.reset(token)
