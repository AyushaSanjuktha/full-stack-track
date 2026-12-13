# Day 17 Mini-Project 2 — Environment

Environment details were taken from the actual project configuration and the
installed tooling on 2026-12-13. This file records variable **names only**; no
secret values are stored here.

---

## 1. Repository layout

| Area | Path |
| --- | --- |
| Mini-project root | `sla-tracking-mini-project/` |
| Backend | `sla-tracking-mini-project/backend/` |
| Frontend | `sla-tracking-mini-project/frontend/` |
| Evidence | `sla-tracking-mini-project/docs/day17-mini-project-2/` |

Backend commands below run from `sla-tracking-mini-project/backend`; frontend
commands run from `sla-tracking-mini-project/frontend`.

---

## 2. Runtime versions

| Tool | Version |
| --- | --- |
| Python | 3.12.16 |
| uv | 0.13.9 |
| Node.js | 24.13.0 |
| npm | 11.6.2 |
| SQLite (Python module) | 3.53.1 |

`backend/pyproject.toml` declares `requires-python = ">=3.12"`.

---

## 3. Backend framework and libraries

FastAPI application with asynchronous SQLAlchemy, served by uvicorn.

| Package | Installed version |
| --- | --- |
| FastAPI | 0.165.2 |
| Uvicorn | 0.56.0 |
| SQLAlchemy | 2.1.10 |
| aiosqlite | 0.22.1 |
| Alembic | 1.20.1 |
| Pydantic | 2.14.4 |
| google-genai | 3.8.0 |
| httpx | 0.29.0 |
| PyJWT | 2.15.1 |
| pwdlib | 0.4.2 |
| greenlet | 3.5.6 |
| python-multipart | 0.0.34 |
| pytest | 9.2.0 |
| pytest-cov | 7.1.0 |

- Application entry point: `ticket_api.main:app`.
- Database access: async SQLAlchemy sessions over `aiosqlite`, plus a
  synchronous engine for seeding, backfill, and Alembic.
- Authentication: JWT via PyJWT and password hashing via `pwdlib[argon2]`.
- Embeddings: Gemini through `google-genai`.

---

## 4. Frontend framework and tooling

React single-page application built with TypeScript and Vite.

| Package / tool | Installed version |
| --- | --- |
| React | 19.3.1 |
| React DOM | 19.3.1 |
| react-router-dom | 7.18.7 |
| TypeScript | 7.0.2 |
| Vite | 8.4.1 |
| oxlint | 1.96.0 |
| @playwright/test | 1.65.2 |
| @vitejs/plugin-react | 6.3.1 |
| Node.js | 24.13.0 |
| npm | 11.6.2 |

- Build: `tsc -b && vite build`.
- Lint: `oxlint`.
- E2E: Playwright with Chromium, `testDir: ./e2e`, base URL
  `http://localhost:5173`, one worker, tests run sequentially.

---

## 5. Database and migration setup

| Item | Setting |
| --- | --- |
| Database | SQLite |
| Default URL | `sqlite:///./ticket_api/ticket_api.db` (relative to the backend directory) |
| Async URL | Normalized to `sqlite+aiosqlite://` at runtime |
| URL override | `DATABASE_URL` |
| Alembic config | `ticket_api/alembic.ini` |
| Alembic script location | `ticket_api/alembic/` |
| Migration head | `9c4d2e6f8a10` (`add_ticket_embeddings`) |

Commands (from the backend directory):

```powershell
uv run alembic -c ticket_api/alembic.ini upgrade head
uv run alembic -c ticket_api/alembic.ini current
uv run alembic -c ticket_api/alembic.ini heads
```

Use a disposable `DATABASE_URL` when validating migrations. Do not migrate or
seed the real local database for evaluation checks. The root `alembic.ini` and
root `alembic/` directory are older learning code; the mini-project uses
`ticket_api/alembic.ini`.

Feature data commands:

```powershell
$env:SEED_PASSWORD = "<synthetic-password>"
uv run python -m ticket_api.seed_resolved
uv run python -m ticket_api.backfill_embeddings
```

`seed_resolved.py` is idempotent. `backfill_embeddings.py` embeds resolved
tickets and repeats as a no-op when cached rows are current.

---

## 6. Gemini embedding configuration

| Item | Value |
| --- | --- |
| Default model | `gemini-embedding-001` |
| Default dimensions | 768 |
| Task type | `SEMANTIC_SIMILARITY` |
| Model override | `GEMINI_EMBEDDING_MODEL` |
| Dimensions override | `GEMINI_EMBEDDING_DIMENSIONS` |
| Provider timeout override | `GEMINI_TIMEOUT_MS` (default 30000 ms) |

Embedding text is the PII-masked ticket title plus description. Comments and
resolution notes are excluded.

---

## 7. Environment variables (names only)

Required for the backend and the similar-tickets feature:

| Variable | Purpose |
| --- | --- |
| `JWT_SECRET_KEY` | JWT signing secret; must be at least 32 characters |
| `GEMINI_API_KEY` | Gemini embeddings and LLM calls |

Optional overrides and feature setup:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Alternative SQLite or database URL |
| `GEMINI_EMBEDDING_MODEL` | Override the embedding model |
| `GEMINI_EMBEDDING_DIMENSIONS` | Override embedding dimensions |
| `GEMINI_TIMEOUT_MS` | Override the Gemini timeout in milliseconds |
| `SEED_PASSWORD` | Required only when the seed script must create accounts |
| `VITE_API_URL` | Frontend API base URL; defaults to `http://localhost:8000` |

Other project features use these names, but they are not required for the
similar-tickets endpoint: `GEMINI_MODEL`, `GROQ_API_KEY`, `GROQ_BASE_URL`,
`GROQ_MODEL`, `GROQ_TIMEOUT_SECONDS`, `MCP_USER_EMAIL`, `MCP_MASK_PII`.

Never commit secret values or write them to documentation or logs.

---

## 8. Test tools and commands

Backend (from `sla-tracking-mini-project/backend`):

```powershell
$env:JWT_SECRET_KEY = "<at-least-32-character-secret>"
uv run pytest -q
```

- Pytest 9.2.0 with pytest-cov 7.1.0.
- Coverage configuration: source `ticket_api`, `fail_under = 80`,
  `show_missing = true`.
- Test path: `ticket_api/tests`.
- Focused SLA tests that do not require the full auth setup:

```powershell
uv run pytest -q ticket_api/tests/test_sla.py
```

Frontend (from `sla-tracking-mini-project/frontend`):

```powershell
npm run lint
npm run build
```

Playwright E2E:

```powershell
# Terminal 1 - the Playwright config expects localhost:5173
npm run dev -- --host 127.0.0.1 --port 5173

# Terminal 2
npx playwright test e2e/similar-tickets.spec.ts
```

The Playwright spec mocks API responses, so a backend server is not required
for those tests; the Vite dev server is required.

---

## 9. How to run the application

Backend (from `sla-tracking-mini-project/backend`):

```powershell
$env:JWT_SECRET_KEY = "<at-least-32-character-secret>"
$env:GEMINI_API_KEY = "<gemini-api-key>"
uv run uvicorn ticket_api.main:app --reload
```

The API listens on `http://localhost:8000` by default.

Frontend (from `sla-tracking-mini-project/frontend`):

```powershell
npm run dev
```

Vite serves the UI on `http://localhost:5173` by default. Set `VITE_API_URL` in
a local `.env` file only when the API is not at `http://localhost:8000`.
