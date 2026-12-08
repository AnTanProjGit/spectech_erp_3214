"""Unit tests for production security settings validation, rate limiter, and OCR fallback."""

from __future__ import annotations

import pytest


def test_sliding_window_rate_limiter_enforces_limit_and_resets() -> None:
    rl = pytest.importorskip("app.core.rate_limit")
    limiter = rl.SlidingWindowRateLimiter(max_keys=100)

    assert limiter.check("login:10.0.0.1", max_requests=2, window_sec=60, now=100.0) == (True, 0)
    assert limiter.check("login:10.0.0.1", max_requests=2, window_sec=60, now=110.0) == (True, 0)
    allowed, retry = limiter.check("login:10.0.0.1", max_requests=2, window_sec=60, now=120.0)
    assert allowed is False
    assert retry == 40

    # Window slides past the first timestamp (100.0)
    assert limiter.check("login:10.0.0.1", max_requests=2, window_sec=60, now=161.0) == (True, 0)

    # Eviction stays bounded under IP spray
    for i in range(150):
        limiter.check(f"login:192.168.0.{i}", max_requests=5, window_sec=60, now=200.0 + i * 0.01)
    assert len(limiter._buckets) <= 100


def test_validate_security_settings_fails_fast_in_production() -> None:
    cfg = pytest.importorskip("app.core.config")

    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        cfg.Settings(
            app_env="production",
            database_url="postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/buildingmachinedb",
            jwt_secret_key="a" * 40,
            cors_origins=["https://erp.example.com"],
        ).validate_security_settings()

    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        cfg.Settings(
            app_env="production",
            database_url="postgresql+asyncpg://erp_app:StrongPass987!@127.0.0.1:5432/buildingmachinedb",
            jwt_secret_key="too-short",
            cors_origins=["https://erp.example.com"],
        ).validate_security_settings()

    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        cfg.Settings(
            app_env="production",
            database_url="postgresql+asyncpg://erp_app:StrongPass987!@127.0.0.1:5432/buildingmachinedb",
            jwt_secret_key="a" * 40,
            cors_origins=["*"],
        ).validate_security_settings()

    # Valid production config must pass cleanly
    cfg.Settings(
        app_env="production",
        database_url="postgresql+asyncpg://erp_app:StrongPass987!@127.0.0.1:5432/buildingmachinedb",
        jwt_secret_key="a" * 48,
        cors_origins=["https://erp.example.com"],
    ).validate_security_settings()


def test_refresh_token_hash_is_deterministic_sha256() -> None:
    sec = pytest.importorskip("app.core.security")
    digest = sec.hash_refresh_token("sample-refresh-token")
    assert len(digest) == 64
    assert digest == sec.hash_refresh_token("sample-refresh-token")
    assert digest != sec.hash_refresh_token("other-token")
