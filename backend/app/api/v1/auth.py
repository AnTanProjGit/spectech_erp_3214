import hmac
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, status
from pydantic import EmailStr, Field
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import rate_limit_dependency
from app.core.security import (
    create_token,
    decode_token,
    get_current_user,
    hash_password,
    hash_refresh_token,
    PLACEHOLDER_PASSWORD_HASH,
    require_roles,
    verify_password,
)
from app.models.admin import RefreshSession, RoleAccessPolicy, User
from app.models.enums import SystemRoleEnum
from app.schemas.admin_legal import RoleAccessFieldsPolicy, RoleAccessPolicySchema
from app.schemas.base import CamelModel, SystemRoleId

router = APIRouter(prefix="/auth", tags=["Auth & RBAC"])

LOGIN_RATE_LIMIT = rate_limit_dependency(
    bucket="auth_login",
    max_requests_fn=lambda: get_settings().auth_rate_limit_max,
    window_sec_fn=lambda: get_settings().auth_rate_limit_window_sec,
    detail="Слишком много попыток входа.",
)
REFRESH_RATE_LIMIT = rate_limit_dependency(
    bucket="auth_refresh",
    max_requests_fn=lambda: get_settings().auth_rate_limit_max * 2,
    window_sec_fn=lambda: get_settings().auth_rate_limit_window_sec,
    detail="Слишком много запросов обновления сессии.",
)
BOOTSTRAP_RATE_LIMIT = rate_limit_dependency(
    bucket="auth_bootstrap",
    max_requests_fn=lambda: get_settings().bootstrap_rate_limit_max,
    window_sec_fn=lambda: get_settings().auth_rate_limit_window_sec,
    detail="Слишком много попыток первичной настройки пароля.",
)


class LoginRequest(CamelModel):
    username: str = Field(..., min_length=3)
    password: str = Field(..., min_length=1)


class RefreshRequest(CamelModel):
    refresh_token: str = Field(..., min_length=10)


class LogoutRequest(CamelModel):
    refresh_token: Optional[str] = None
    revoke_all: bool = False


class RegisterUserRequest(CamelModel):
    email: EmailStr
    password: str = Field(..., min_length=8)
    full_name: str = Field(..., min_length=2, max_length=150)
    role: SystemRoleId = SystemRoleId.FLEET_MANAGER
    branch_id: Optional[str] = "branch-hq"
    phone: Optional[str] = None


class BootstrapPasswordRequest(CamelModel):
    email: EmailStr
    new_password: str = Field(..., min_length=8)
    setup_token: str = Field(..., min_length=8)


class UserBrief(CamelModel):
    id: str
    email: str
    full_name: str
    role: SystemRoleId
    branch_id: Optional[str] = None


class AuthTokensResponse(CamelModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserBrief


async def _revoke_all_user_sessions(db: AsyncSession, user_id: int, now: datetime) -> int:
    result = await db.execute(
        update(RefreshSession)
        .where(RefreshSession.user_id == user_id, RefreshSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    return int(result.rowcount or 0)


async def _store_refresh_session(
    db: AsyncSession,
    user_id: int,
    refresh_token: str,
    expires_at: datetime,
    now: datetime,
) -> None:
    # Opportunistic cleanup of expired sessions older than 24 hours for this user
    cutoff = now - timedelta(days=1)
    await db.execute(
        delete(RefreshSession).where(
            RefreshSession.user_id == user_id,
            RefreshSession.expires_at < cutoff,
        )
    )
    db.add(
        RefreshSession(
            user_id=user_id,
            token_hash=hash_refresh_token(refresh_token),
            expires_at=expires_at,
        )
    )


def _build_user_brief(user: User) -> UserBrief:
    return UserBrief(
        id=str(user.id),
        email=user.email,
        full_name=user.full_name,
        role=SystemRoleId(user.role.value),
        branch_id=user.branch_id,
    )


@router.post("/login", response_model=AuthTokensResponse, dependencies=[Depends(LOGIN_RATE_LIMIT)])
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)) -> AuthTokensResponse:
    user = (await db.execute(select(User).where(User.email == payload.username.strip()))).scalar_one_or_none()
    if user and user.is_active and user.hashed_password == PLACEHOLDER_PASSWORD_HASH:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Пароль ещё не задан. Обратитесь к администратору для его назначения.",
        )
    if not user or not user.is_active or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный логин или пароль",
        )

    settings = get_settings()
    now = datetime.now(timezone.utc)
    refresh_delta = timedelta(days=settings.refresh_token_expire_days)
    role_val = user.role.value
    access_token = create_token(str(user.id), role_val, user.branch_id, "access")
    refresh_token = create_token(str(user.id), role_val, user.branch_id, "refresh", refresh_delta)

    await _store_refresh_session(db, user.id, refresh_token, now + refresh_delta, now)
    await db.commit()

    return AuthTokensResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.access_token_expire_minutes * 60,
        user=_build_user_brief(user),
    )


@router.post("/refresh", response_model=AuthTokensResponse, dependencies=[Depends(REFRESH_RATE_LIMIT)])
async def refresh_tokens(payload: RefreshRequest, db: AsyncSession = Depends(get_db)) -> AuthTokensResponse:
    decoded = decode_token(payload.refresh_token)
    if decoded.get("type") != "refresh":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Ожидается refresh-токен")

    raw_sub = decoded.get("sub")
    try:
        user_id = int(str(raw_sub))
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Некорректный идентификатор пользователя в refresh-токене",
        ) from exc

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Пользователь не найден или деактивирован",
        )

    now = datetime.now(timezone.utc)
    token_hash = hash_refresh_token(payload.refresh_token)
    session_row = (
        await db.execute(select(RefreshSession).where(RefreshSession.token_hash == token_hash))
    ).scalar_one_or_none()

    if not session_row or session_row.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Сессия обновления недействительна — выполните вход заново",
        )

    if session_row.revoked_at is not None:
        # Refresh token reuse detected: revoke all active sessions for this account
        await _revoke_all_user_sessions(db, user.id, now)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Обнаружено повторное использование токена обновления. Все активные сессии сброшены.",
        )

    if session_row.expires_at <= now:
        session_row.revoked_at = now
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Срок действия сессии истёк — выполните вход заново",
        )

    # Atomic single-use rotation with FRESH role & branch_id from PostgreSQL
    session_row.revoked_at = now
    settings = get_settings()
    refresh_delta = timedelta(days=settings.refresh_token_expire_days)
    fresh_role = user.role.value
    fresh_branch_id = user.branch_id
    new_access_token = create_token(str(user.id), fresh_role, fresh_branch_id, "access")
    new_refresh_token = create_token(str(user.id), fresh_role, fresh_branch_id, "refresh", refresh_delta)

    await _store_refresh_session(db, user.id, new_refresh_token, now + refresh_delta, now)
    await db.commit()

    return AuthTokensResponse(
        access_token=new_access_token,
        refresh_token=new_refresh_token,
        expires_in=settings.access_token_expire_minutes * 60,
        user=_build_user_brief(user),
    )


@router.post("/logout")
async def logout(
    payload: Optional[LogoutRequest] = Body(default=None),
    authorization: Optional[str] = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Revokes current refresh session (or all sessions of caller when requested)."""
    now = datetime.now(timezone.utc)
    revoked_count = 0

    caller_user_id: Optional[int] = None
    if authorization and authorization.lower().startswith("bearer "):
        raw_token = authorization.split(" ", 1)[1].strip()
        try:
            decoded = decode_token(raw_token)
            if decoded.get("type") == "access" and decoded.get("sub") is not None:
                caller_user_id = int(str(decoded["sub"]))
        except (HTTPException, ValueError):
            caller_user_id = None

    if payload and payload.refresh_token:
        token_hash = hash_refresh_token(payload.refresh_token)
        stmt = (
            update(RefreshSession)
            .where(RefreshSession.token_hash == token_hash, RefreshSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        res = await db.execute(stmt)
        revoked_count += int(res.rowcount or 0)

    if caller_user_id is not None and ((payload and payload.revoke_all) or not (payload and payload.refresh_token)):
        revoked_count += await _revoke_all_user_sessions(db, caller_user_id, now)

    if revoked_count > 0:
        await db.commit()

    return {"success": True, "revoked": revoked_count}


@router.get("/me")
async def get_me(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    policy_row = (
        await db.execute(select(RoleAccessPolicy).where(RoleAccessPolicy.role_code == current_user.role))
    ).scalar_one_or_none()
    policy_dto = None
    if policy_row:
        policy_dto = RoleAccessPolicySchema(
            role=SystemRoleId(policy_row.role_code.value),
            label=policy_row.label,
            description=policy_row.description,
            pages=policy_row.pages or {},
            fields=RoleAccessFieldsPolicy.model_validate(policy_row.fields or {}),
        ).model_dump(by_alias=True)
    return {
        "user": _build_user_brief(current_user).model_dump(by_alias=True),
        "policy": policy_dto,
    }


@router.post("/register", response_model=UserBrief, status_code=status.HTTP_201_CREATED)
async def register_user(
    payload: RegisterUserRequest,
    _admin: User = Depends(require_roles(SystemRoleEnum.admin)),
    db: AsyncSession = Depends(get_db),
) -> UserBrief:
    existing = (await db.execute(select(User).where(User.email == str(payload.email)))).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Пользователь с таким email уже существует")
    user = User(
        email=str(payload.email),
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
        role=SystemRoleEnum(payload.role.value),
        branch_id=payload.branch_id,
        phone=payload.phone,
        is_active=True,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return _build_user_brief(user)


@router.get("/bootstrap-status")
async def get_bootstrap_status() -> dict:
    expected_token = (get_settings().bootstrap_setup_token or os.getenv("BOOTSTRAP_SETUP_TOKEN") or "").strip()
    return {
        "bootstrapEnabled": bool(expected_token),
    }


@router.post("/bootstrap-password", dependencies=[Depends(BOOTSTRAP_RATE_LIMIT)])
async def bootstrap_initial_password(
    payload: BootstrapPasswordRequest, db: AsyncSession = Depends(get_db)
) -> dict:
    """Allows initial local deployment password setup only when BOOTSTRAP_SETUP_TOKEN env var is set."""
    expected_token = (get_settings().bootstrap_setup_token or os.getenv("BOOTSTRAP_SETUP_TOKEN") or "").strip()
    if not expected_token or not hmac.compare_digest(payload.setup_token, expected_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Недействительный токен первичной настройки",
        )
    user = (await db.execute(select(User).where(User.email == str(payload.email)))).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if user.hashed_password != PLACEHOLDER_PASSWORD_HASH:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Пароль уже установлен. Обратитесь к администратору для его смены.",
        )
    user.hashed_password = hash_password(payload.new_password)
    await _revoke_all_user_sessions(db, user.id, datetime.now(timezone.utc))
    await db.commit()
    return {"success": True, "email": user.email}
