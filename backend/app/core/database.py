from typing import AsyncGenerator
import ssl

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

settings = get_settings()

def _build_ssl_context(mode: str):
    if mode == "disable":
        return None
    context = ssl.create_default_context()
    if mode in {"allow", "prefer", "require", "verify-ca"}:
        context.check_hostname = False
    if mode in {"verify-ca", "verify-full"}:
        context.check_hostname = mode == "verify-full"
    return context


ssl_context = _build_ssl_context(settings.db_sslmode)
connect_args = {"timeout": settings.db_connect_timeout}
if ssl_context is not None:
    connect_args["ssl"] = ssl_context

engine = create_async_engine(
    settings.database_url,
    echo=settings.sql_echo,
    pool_pre_ping=True,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    connect_args=connect_args,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    """Base SQLAlchemy 2.0 Declarative model for all 12 PostgreSQL schemas."""


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
