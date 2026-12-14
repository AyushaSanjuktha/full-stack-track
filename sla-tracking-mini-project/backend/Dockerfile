# syntax=docker/dockerfile:1
# Multi-stage image for the FastAPI ticket API.
# Dependencies come from the committed uv.lock; no dev dependencies and no
# secrets are baked in. Runtime configuration is supplied via environment
# variables (DATABASE_URL, JWT_SECRET_KEY, CORS_ALLOW_ORIGINS, ...).

# ---------------------------------------------------------------------------
# Stage 1: build the virtualenv from the lockfile
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS builder

# Pin uv to the version used by the project tooling.
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /app

# Install only third-party dependencies first so this layer is cached until the
# lockfile changes. Both optional extras are included: postgres (psycopg) and
# mcp (chat tool-calling subprocess).
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project \
    --extra postgres --extra mcp

# ---------------------------------------------------------------------------
# Stage 2: minimal runtime image
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PATH="/opt/venv/bin:$PATH"

RUN groupadd --system --gid 1001 app \
    && useradd --system --uid 1001 --gid app --create-home --home-dir /home/app app

WORKDIR /app

# Runtime dependencies (includes psycopg + mcp extras, excludes dev tools).
COPY --from=builder --chown=app:app /opt/venv /opt/venv

# Application source, including Alembic scripts/prompts and the authoritative
# ticket_api/alembic.ini config.
COPY --chown=app:app pyproject.toml uv.lock ./
COPY --chown=app:app ticket_api ./ticket_api

USER app

EXPOSE 8000

# Liveness probe only: no database access, so it never fails during a DB blip.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"

# Apply migrations with the authoritative config, then serve the API.
CMD ["sh", "-c", "alembic -c ticket_api/alembic.ini upgrade head && exec uvicorn ticket_api.main:app --host 0.0.0.0 --port 8000 --root-path /api"]
