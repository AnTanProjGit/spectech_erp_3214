"""Baseline schema v2.3.0 (db/schema.sql)

Revision ID: 0001_baseline_v2_3_0
Revises:
Create Date: 2026-12-07
"""
from typing import Sequence, Union

revision: str = "0001_baseline_v2_3_0"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Базовая точка отсчёта для БД, развёрнутой из db/schema.sql v2.3.0.

    Для существующей базы выполните:
        alembic stamp 0001_baseline_v2_3_0
        alembic upgrade head
    """
    pass


def downgrade() -> None:
    """Откат базовой схемы не выполняется автоматически во избежание потери данных."""
    pass
