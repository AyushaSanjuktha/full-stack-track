"""Unit tests for database URL normalization and engine wiring."""

import os

import pytest

from ticket_api import db
from ticket_api.db import (
    DEFAULT_DATABASE_URL,
    _async_database_url,
    _connect_args,
    _is_postgres,
    _sync_database_url,
)

DATABASE_URL_OVERRIDDEN = "DATABASE_URL" in os.environ
POSTGRES_URL = "postgresql://tickets:secret@db:5432/tickets"
POSTGRES_PSYCOPG_URL = "postgresql+psycopg://tickets:secret@db:5432/tickets"
SQLITE_URL = "sqlite:///./ticket_api/ticket_api.db"
SQLITE_ASYNC_URL = "sqlite+aiosqlite:///./ticket_api/ticket_api.db"


def test_default_database_url_stays_sqlite() -> None:
    assert DEFAULT_DATABASE_URL == SQLITE_URL
    assert DEFAULT_DATABASE_URL.startswith("sqlite")


@pytest.mark.parametrize(
    "url",
    [POSTGRES_URL, "postgresql://user@localhost/db", "postgresql:///db"],
)
def test_sync_database_url_adds_psycopg_driver(url: str) -> None:
    assert _sync_database_url(url) == url.replace(
        "postgresql://", "postgresql+psycopg://", 1
    )


@pytest.mark.parametrize(
    "url",
    [POSTGRES_URL, "postgresql://user@localhost/db", "postgresql:///db"],
)
def test_async_database_url_adds_psycopg_driver(url: str) -> None:
    assert _async_database_url(url) == url.replace(
        "postgresql://", "postgresql+psycopg://", 1
    )


def test_sync_database_url_converts_sqlite_async_to_sync() -> None:
    assert _sync_database_url(SQLITE_ASYNC_URL) == SQLITE_URL


def test_sync_database_url_keeps_sqlite_sync_url() -> None:
    assert _sync_database_url(SQLITE_URL) == SQLITE_URL


def test_async_database_url_converts_sqlite_sync_to_async() -> None:
    assert _async_database_url(SQLITE_URL) == SQLITE_ASYNC_URL


def test_async_database_url_keeps_sqlite_async_url() -> None:
    assert _async_database_url(SQLITE_ASYNC_URL) == SQLITE_ASYNC_URL


@pytest.mark.parametrize(
    "url",
    [
        POSTGRES_PSYCOPG_URL,
        "postgresql+psycopg_async://tickets@db/tickets",
        "mysql+pymysql://user:secret@localhost/db",
        "oracle+oracledb://user:secret@localhost/db",
        "sqlite://",
        "not-a-url",
    ],
)
def test_sync_database_url_leaves_unrelated_urls_unchanged(url: str) -> None:
    assert _sync_database_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        POSTGRES_PSYCOPG_URL,
        "postgresql+psycopg_async://tickets@db/tickets",
        "mysql+pymysql://user:secret@localhost/db",
        "oracle+oracledb://user:secret@localhost/db",
        "not-a-url",
    ],
)
def test_async_database_url_leaves_unrelated_urls_unchanged(url: str) -> None:
    assert _async_database_url(url) == url


@pytest.mark.parametrize(
    "url", [POSTGRES_URL, POSTGRES_PSYCOPG_URL, SQLITE_URL, SQLITE_ASYNC_URL]
)
def test_normalizers_are_idempotent(url: str) -> None:
    assert _sync_database_url(_sync_database_url(url)) == _sync_database_url(url)
    assert _async_database_url(_async_database_url(url)) == _async_database_url(url)


def test_sync_and_async_urls_agree_on_sqlite() -> None:
    # The async URL feeds the async engine, the sync URL feeds Alembic/seeding.
    assert _sync_database_url(_async_database_url(SQLITE_URL)) == SQLITE_URL


def test_connect_args_keep_sqlite_thread_option() -> None:
    assert _connect_args(SQLITE_URL) == {"check_same_thread": False}
    assert _connect_args(SQLITE_ASYNC_URL) == {"check_same_thread": False}


def test_connect_args_are_empty_for_postgres() -> None:
    assert _connect_args(POSTGRES_PSYCOPG_URL) == {}


@pytest.mark.parametrize(
    "url", [POSTGRES_URL, POSTGRES_PSYCOPG_URL, "postgresql+psycopg_async://h/db"]
)
def test_is_postgres_matches_postgres_urls(url: str) -> None:
    assert _is_postgres(url) is True


@pytest.mark.parametrize("url", [SQLITE_URL, SQLITE_ASYNC_URL, "mysql://h/db"])
def test_is_postgres_ignores_other_urls(url: str) -> None:
    assert _is_postgres(url) is False


def test_sqlite_engine_keeps_default_pool_pre_ping_off() -> None:
    # pool_pre_ping is enabled for PostgreSQL only, so SQLite is unaffected.
    assert db.engine.pool._pre_ping is False
    assert db.engine.dialect.name == "sqlite"


@pytest.mark.skipif(
    DATABASE_URL_OVERRIDDEN,
    reason="module-level engines follow the DATABASE_URL override",
)
def test_module_urls_are_derived_from_default() -> None:
    # No DATABASE_URL override is present while this suite runs, so the
    # module-level values must reflect the SQLite default.
    assert db.engine.url.drivername == "sqlite"
    assert db.async_engine.url.drivername == "sqlite+aiosqlite"
