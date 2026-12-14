import os
from collections.abc import AsyncIterator, Generator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DEFAULT_DATABASE_URL = "sqlite:///./ticket_api/ticket_api.db"


def _sync_database_url(url: str) -> str:
    """Normalize a database URL for the synchronous engine consumers."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("sqlite+aiosqlite://"):
        return url.replace("sqlite+aiosqlite://", "sqlite://", 1)
    return url


def _async_database_url(url: str) -> str:
    """Return the database URL used by the asynchronous engine."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("sqlite://"):
        return url.replace("sqlite://", "sqlite+aiosqlite://", 1)
    return url


def _is_postgres(url: str) -> bool:
    """Report whether a normalized URL targets PostgreSQL."""
    return url.startswith("postgresql")


# DATABASE_URL stays synchronous for Alembic, seed.py, and the MCP subprocess.
DATABASE_URL = _sync_database_url(
    os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)
)
ASYNC_DATABASE_URL = _async_database_url(DATABASE_URL)


def _connect_args(url: str) -> dict[str, object]:
    if url.startswith("sqlite"):
        return {"check_same_thread": False}
    return {}


engine = create_engine(
    DATABASE_URL,
    connect_args=_connect_args(DATABASE_URL),
    pool_pre_ping=_is_postgres(DATABASE_URL),
)
async_engine = create_async_engine(
    ASYNC_DATABASE_URL,
    connect_args=_connect_args(ASYNC_DATABASE_URL),
    pool_pre_ping=_is_postgres(ASYNC_DATABASE_URL),
)

if DATABASE_URL.startswith("sqlite"):

    @event.listens_for(Engine, "connect")
    def _set_sqlite_pragma(dbapi_connection: object, _connection_record: object) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
AsyncSessionLocal = async_sessionmaker(bind=async_engine, autoflush=False)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncIterator[AsyncSession]:
    """Yield an async session for FastAPI request handlers."""
    async with AsyncSessionLocal() as db:
        yield db


def get_sync_db() -> Generator[Session, None, None]:
    """Yield a sync session for direct synchronous consumers."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_sync_session_factory() -> sessionmaker[Session]:
    """Return a factory for sync sessions opened inside worker threads."""
    return SessionLocal
