"""Liveness and readiness probes for container orchestration."""

import logging
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ticket_api.db import get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])

# Must match the Alembic head; tests assert it stays in sync with the scripts.
EXPECTED_ALEMBIC_REVISION = "9c4d2e6f8a10"

ALEMBIC_REVISION_QUERY = text("SELECT version_num FROM alembic_version")


@router.get("/healthz", summary="Liveness probe")
async def healthz() -> dict[str, str]:
    """Report that the process is running without touching the database."""
    return {"status": "ok"}


def _not_ready(reason: str, current_revision: str | None = None) -> JSONResponse:
    """Build a 503 body that never leaks credentials or exception details."""
    content: dict[str, Any] = {
        "status": "unavailable",
        "reason": reason,
        "current_revision": current_revision,
        "expected_revision": EXPECTED_ALEMBIC_REVISION,
    }
    return JSONResponse(status_code=503, content=content)


@router.get("/readyz", summary="Readiness probe")
async def readyz(db: AsyncSession = Depends(get_db)) -> JSONResponse:
    """Check database connectivity and that migrations are at the head revision."""
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        logger.warning(
            "Readiness check failed: database is not reachable", exc_info=True
        )
        return _not_ready("database_unavailable")

    try:
        current_revision = await db.scalar(ALEMBIC_REVISION_QUERY)
    except Exception:
        logger.warning(
            "Readiness check failed: alembic_version is unreadable", exc_info=True
        )
        return _not_ready("migrations_pending")

    if current_revision != EXPECTED_ALEMBIC_REVISION:
        logger.warning(
            "Readiness check failed: revision %r is not at head %r",
            current_revision,
            EXPECTED_ALEMBIC_REVISION,
        )
        return _not_ready("migrations_pending", current_revision)

    return JSONResponse(
        status_code=200,
        content={
            "status": "ready",
            "database": "ok",
            "current_revision": current_revision,
            "expected_revision": EXPECTED_ALEMBIC_REVISION,
        },
    )
