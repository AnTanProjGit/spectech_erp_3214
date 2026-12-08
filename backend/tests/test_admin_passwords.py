from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from app.api.v1.admin import _serialize_admin_user, reset_admin_user_password
from app.api.v1.auth import BootstrapPasswordRequest, bootstrap_initial_password
from app.core.security import PLACEHOLDER_PASSWORD_HASH, verify_password
from app.models.enums import SystemRoleEnum
from app.schemas.maintenance_subrent import AdminResetPasswordRequest
from fastapi import HTTPException
from pydantic import ValidationError


class FakeResult:
    def __init__(self, value: object) -> None:
        self.value = value

    def scalar_one_or_none(self) -> object:
        return self.value


class FakeDatabase:
    def __init__(self, user: SimpleNamespace) -> None:
        self.user = user
        self.statements: list[object] = []
        self.committed = False

    async def execute(self, statement: object) -> FakeResult | None:
        self.statements.append(statement)
        if len(self.statements) == 1:
            return FakeResult(self.user)
        return None

    async def commit(self) -> None:
        self.committed = True


def test_admin_user_response_reports_placeholder_without_exposing_hash() -> None:
    user = SimpleNamespace(
        id=42,
        branch_id="branch-hq",
        email="driver@example.test",
        full_name="Test Driver",
        role=SystemRoleEnum.driver,
        phone=None,
        is_active=True,
        created_at=None,
        hashed_password=PLACEHOLDER_PASSWORD_HASH,
    )

    response = _serialize_admin_user(user)

    assert response.password_configured is False
    assert "hashed_password" not in response.model_dump()


def test_admin_password_reset_hashes_password_and_revokes_refresh_sessions() -> None:
    user = SimpleNamespace(id=42, email="driver@example.test", hashed_password=PLACEHOLDER_PASSWORD_HASH)
    db = FakeDatabase(user)

    result = asyncio.run(
        reset_admin_user_password(
            user_id="42",
            payload=AdminResetPasswordRequest(new_password="new-password-123"),
            _admin=SimpleNamespace(),
            db=db,
        )
    )

    assert result["success"] is True
    assert db.committed
    assert verify_password("new-password-123", user.hashed_password)
    assert "UPDATE meta.refresh_sessions" in str(db.statements[1])


def test_bootstrap_token_cannot_overwrite_an_assigned_password(monkeypatch: pytest.MonkeyPatch) -> None:
    token = "test-bootstrap-token"
    monkeypatch.setenv("BOOTSTRAP_SETUP_TOKEN", token)
    user = SimpleNamespace(email="driver@example.com", hashed_password="already-configured-hash")
    db = FakeDatabase(user)

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            bootstrap_initial_password(
                BootstrapPasswordRequest(
                    email="driver@example.com",
                    new_password="new-password-123",
                    setup_token=token,
                ),
                db,
            )
        )

    assert exc_info.value.status_code == 409
    assert not db.committed


@pytest.mark.parametrize(
    ("password", "is_valid"),
    [
        ("12345678", True),
        ("x" * 73, False),
        ("я" * 36, True),
        ("я" * 37, False),
    ],
)
def test_admin_password_length_uses_utf8_byte_limit(password: str, is_valid: bool) -> None:
    if is_valid:
        assert AdminResetPasswordRequest(new_password=password).new_password == password
    else:
        with pytest.raises(ValidationError):
            AdminResetPasswordRequest(new_password=password)
