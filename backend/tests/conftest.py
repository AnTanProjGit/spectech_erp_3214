"""Shared pytest fixtures for unit and optional PostgreSQL 17 integration tests."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import AsyncGenerator

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture
def test_db_url() -> str:
    url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip(
            "TEST_DATABASE_URL не задан — интеграционные тесты с PostgreSQL 17 пропущены. "
            "Задайте TEST_DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/buildingmachinedb_test"
        )
    return url


@pytest.fixture
async def api_client(test_db_url: str) -> AsyncGenerator:
    """Async httpx client bound directly to the FastAPI ASGI app against TEST_DATABASE_URL."""
    httpx = pytest.importorskip("httpx")
    os.environ["DATABASE_URL"] = test_db_url
    os.environ.setdefault("APP_ENV", "test")
    os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-at-least-32-characters-long-123456")

    from app.core.config import get_settings

    get_settings.cache_clear()
    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
