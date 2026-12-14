"""Focused tests for the liveness/readiness probes and CORS configuration."""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from ticket_api.db import Base, get_db
from ticket_api.main import (
    CORS_ALLOW_ORIGINS,
    DEFAULT_CORS_ALLOW_ORIGINS,
    app,
    parse_cors_origins,
)
from ticket_api.routers.health import EXPECTED_ALEMBIC_REVISION

OLD_REVISION = "54157857e3ae"
CORS_ENV_SET = "CORS_ALLOW_ORIGINS" in os.environ
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def _create_schema(engine, revision: str | None, *, create_revision_table: bool) -> None:
    Base.metadata.create_all(bind=engine)

    if not create_revision_table:
        return

    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"
        )
        if revision is not None:
            connection.exec_driver_sql(
                "INSERT INTO alembic_version (version_num) VALUES (?)",
                (revision,),
            )


@contextmanager
def _client_with_database(
    tmp_path: Path,
    *,
    revision: str | None = EXPECTED_ALEMBIC_REVISION,
    create_revision_table: bool = True,
    create_parent_dir: bool = True,
) -> Iterator[TestClient]:
    """Start the app against an isolated SQLite database file."""
    db_dir = tmp_path / "data" if create_parent_dir else tmp_path / "missing" / "data"
    db_path = db_dir / "readyz.db"

    if create_parent_dir:
        db_dir.mkdir(parents=True, exist_ok=True)
        engine = create_engine(
            f"sqlite:///{db_path.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        _create_schema(
            engine,
            revision,
            create_revision_table=create_revision_table,
        )
        engine.dispose()

    async_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )
    session_factory = async_sessionmaker(bind=async_engine, autoflush=False)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)
        asyncio.run(async_engine.dispose())


def test_healthz_returns_ok_without_database() -> None:
    async def exploding_get_db() -> AsyncIterator[AsyncSession]:
        raise AssertionError("liveness probe must not use the database")
        yield  # pragma: no cover - never reached

    app.dependency_overrides[get_db] = exploding_get_db
    try:
        with TestClient(app) as client:
            response = client.get("/healthz")
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_ready_when_database_and_migrations_match(tmp_path: Path) -> None:
    with _client_with_database(tmp_path) as client:
        response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "database": "ok",
        "current_revision": EXPECTED_ALEMBIC_REVISION,
        "expected_revision": EXPECTED_ALEMBIC_REVISION,
    }


def test_readyz_unavailable_when_database_unreachable(tmp_path: Path) -> None:
    with _client_with_database(tmp_path, create_parent_dir=False) as client:
        response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "reason": "database_unavailable",
        "current_revision": None,
        "expected_revision": EXPECTED_ALEMBIC_REVISION,
    }


def test_readyz_unavailable_when_revision_is_behind(tmp_path: Path) -> None:
    with _client_with_database(tmp_path, revision=OLD_REVISION) as client:
        response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "reason": "migrations_pending",
        "current_revision": OLD_REVISION,
        "expected_revision": EXPECTED_ALEMBIC_REVISION,
    }


def test_readyz_unavailable_when_revision_table_is_missing(tmp_path: Path) -> None:
    with _client_with_database(tmp_path, create_revision_table=False) as client:
        response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json()["reason"] == "migrations_pending"
    assert response.json()["current_revision"] is None


def test_readyz_never_leaks_exception_details(tmp_path: Path) -> None:
    with _client_with_database(tmp_path, create_parent_dir=False) as client:
        body = client.get("/readyz").text

    assert "readyz.db" not in body
    assert "sqlite" not in body.lower()
    assert "operationalerror" not in body.lower()
    assert tmp_path.as_posix() not in body


def test_expected_revision_matches_alembic_head() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))

    assert script.get_current_head() == EXPECTED_ALEMBIC_REVISION


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://localhost:5173", ["http://localhost:5173"]),
        (
            "http://localhost:5173,https://tickets.example.com",
            ["http://localhost:5173", "https://tickets.example.com"],
        ),
        (
            " http://localhost:5173 , http://localhost:4173 , ",
            ["http://localhost:5173", "http://localhost:4173"],
        ),
        ("", [DEFAULT_CORS_ALLOW_ORIGINS]),
        (" , , ", [DEFAULT_CORS_ALLOW_ORIGINS]),
    ],
)
def test_parse_cors_origins(raw: str, expected: list[str]) -> None:
    assert parse_cors_origins(raw) == expected


def test_default_cors_origins_preserve_frontend_dev() -> None:
    assert DEFAULT_CORS_ALLOW_ORIGINS == "http://localhost:5173"


@pytest.mark.skipif(
    CORS_ENV_SET,
    reason="module-level CORS config follows the CORS_ALLOW_ORIGINS override",
)
def test_default_cors_allows_frontend_dev_origin() -> None:
    assert CORS_ALLOW_ORIGINS == ["http://localhost:5173"]

    with TestClient(app) as client:
        allowed = client.options(
            "/healthz",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        denied = client.options(
            "/healthz",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in denied.headers


def test_custom_cors_origins_allow_multiple_frontends() -> None:
    origins = parse_cors_origins(
        "http://localhost:5173, https://tickets.example.com,http://localhost:4173"
    )
    test_app = FastAPI()
    test_app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @test_app.get("/ping")
    async def ping() -> dict[str, str]:
        return {"status": "ok"}

    with TestClient(test_app) as client:
        for origin in origins:
            response = client.get("/ping", headers={"Origin": origin})
            assert response.headers["access-control-allow-origin"] == origin

        rejected = client.get(
            "/ping", headers={"Origin": "https://evil.example"}
        )

    assert "access-control-allow-origin" not in rejected.headers
