from __future__ import annotations

from typing import Self

import pytest
from init_db import ensure_schema_and_data


class FakeCursor:
    def __init__(self, results: list[tuple[str, ...] | None]) -> None:
        self.results = results
        self.executed: list[str] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, query: str) -> None:
        self.executed.append(query)

    def fetchone(self) -> tuple[str, ...] | None:
        return self.results.pop(0)


class FakeConnection:
    def __init__(self, cursor: FakeCursor) -> None:
        self._cursor = cursor

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def cursor(self) -> FakeCursor:
        return self._cursor


def test_initialization_refuses_existing_tables_without_meta_users(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = FakeCursor([None, ("branch", "branches")])
    monkeypatch.setattr("init_db.psycopg.connect", lambda **_: FakeConnection(cursor))

    with pytest.raises(RuntimeError, match=r"branch\.branches"):
        ensure_schema_and_data({"host": "db", "port": 5432, "user": "test", "password": "test", "dbname": "test"})

    assert len(cursor.executed) == 2


def test_initialization_is_skipped_when_meta_users_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = FakeCursor([("meta.users",)])
    monkeypatch.setattr("init_db.psycopg.connect", lambda **_: FakeConnection(cursor))

    assert not ensure_schema_and_data(
        {"host": "db", "port": 5432, "user": "test", "password": "test", "dbname": "test"}
    )
    assert len(cursor.executed) == 1


def test_initialization_loads_schema_and_seed_data_for_empty_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = FakeCursor([None, None])
    monkeypatch.setattr("init_db.psycopg.connect", lambda **_: FakeConnection(cursor))

    assert ensure_schema_and_data(
        {"host": "db", "port": 5432, "user": "test", "password": "test", "dbname": "test"}
    )
    assert "CREATE SCHEMA IF NOT EXISTS branch;" in cursor.executed[2]
    assert "TRUNCATE TABLE" in cursor.executed[3]
