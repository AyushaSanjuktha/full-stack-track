# Day 17 Mini-Project 2 — Implementation Plan

| Item | Value |
| --- | --- |
| Date | 2026-12-13 |
| Branch | `feat/sla-tracking` |
| Status | Design approved; planning complete; no application code changed |
| Related spec | `docs/day17-mini-project-2/spec.md` |
| Task checklist | `docs/day17-mini-project-2/tasks.md` |

This plan describes **how** the approved design will be implemented. It is
intentionally concrete about files, functions, control flow, and verification so
that implementation can follow without re-deciding architecture.

---

## 1. Current-state findings that constrain the plan

Verified by code inspection on 2026-12-13:

| Finding | Consequence |
| --- | --- |
| Active backend is `sla-tracking-mini-project/backend/ticket_api` | All edits target this package, not legacy `ticket_api/` at the repo root |
| Active frontend is `sla-tracking-mini-project/frontend` | All edits target this app, not `Day11/ticket-ui` |
| `google-genai` 3.8.0 already installed | Use `client.models.embed_content`; no new dependency |
| `Ticket` has no `resolved_at` or resolution text | Embed `title` + `description` only |
| `Ticket` status values are `open`, `in_progress`, `resolved`, `closed` | Candidate filter is `status == "resolved"` |
| `TicketUpdate` only allows status/priority/assignee | Ticket text is effectively immutable after creation, but hash-based staleness still added for safety |
| Existing access helper is `get_visible_ticket_or_404` | Reuse it for the source ticket |
| Employees may only see their own tickets | Candidate query must filter by `user_id` for employees |
| Alembic head is `4f8a1b2c3d5e` | New migration must chain from it |
| Test DBs use `Base.metadata.create_all()` | New model appears automatically in tests |
| Default DB has 0 resolved tickets | Manual evaluation needs a seed script |
| `pii.mask_pii()` exists | Reuse it before sending text to Gemini |
| `llm` exposes `_require_api_key`, `_create_client`, `_timeout_ms`, and error classes | Reuse client/config/error behavior |
| Frontend `TicketDetailPage` loads ticket then comments sequentially | Add similarity as an independent effect so failures do not block the page |
| `client.ts` centralizes requests with auth headers | Add `getSimilarTickets` there |

No application file was modified while producing this plan.

---

## 2. Architecture

### 2.1 Component view

```text
┌─────────────────────────────────────────────────────────────────────┐
│ React (sla-tracking-mini-project/frontend)                         │
│  TicketDetailPage.tsx                                               │
│    └── SimilarTickets.tsx                                           │
│          └── api/client.ts :: getSimilarTickets(ticketId, limit)    │
└───────────────────────────────┬─────────────────────────────────────┘
                                │ GET /tickets/{id}/similar?limit=3
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│ FastAPI (ticket_api)                                                │
│  routers/ai.py :: similar_tickets()                                 │
│    ├── Depends(get_current_user)                                    │
│    ├── Depends(get_db)                                              │
│    ├── routers/common.get_visible_ticket_or_404()                   │
│    ├── schemas.SimilarTicketsRead                                   │
│    └── embeddings.similar_resolved_tickets()                        │
│          ├── pii.mask_pii()                                         │
│          ├── llm._require_api_key/_create_client/_timeout_ms        │
│          ├── run_in_threadpool(embeddings.embed_texts)              │
│          ├── models.TicketEmbedding cache                           │
│          └── pure-Python cosine ranking                             │
└───────────────────────────────┬─────────────────────────────────────┘
                                │ async SQLAlchemy
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│ SQLite                                                              │
│  tickets            (existing)                                      │
│  ticket_embeddings  (new: ticket_id unique, model, dimensions,      │
│                      embedding JSON, content_hash, created_at)      │
└─────────────────────────────────────────────────────────────────────┘
```

### 2.2 New and changed modules

| File | Change | Responsibility |
| --- | --- | --- |
| `ticket_api/embeddings.py` | **New** | Text building, masking, hashing, Gemini embedding, cosine, ranking, cache orchestration |
| `ticket_api/models.py` | Modify | Add `TicketEmbedding` |
| `ticket_api/schemas.py` | Modify | Add `SimilarTicketRead`, `SimilarTicketsRead` |
| `ticket_api/routers/ai.py` | Modify | Add the GET route |
| `ticket_api/alembic/versions/<rev>_add_ticket_embeddings.py` | **New** | Create the table |
| `ticket_api/backfill_embeddings.py` | **New** | One-off index builder |
| `ticket_api/seed_resolved.py` | **New** | Idempotent resolved demo data for manual evaluation |
| `ticket_api/tests/test_embeddings.py` | **New** | Unit tests |
| `ticket_api/tests/test_api.py` | Modify | Endpoint tests |
| `frontend/src/api/client.ts` | Modify | Types + `getSimilarTickets` |
| `frontend/src/components/SimilarTickets.tsx` | **New** | Panel |
| `frontend/src/components/SimilarTickets.css` | **New** | Styling |
| `frontend/src/pages/TicketDetailPage.tsx` | Modify | Render panel |
| `docs/day17-mini-project-2/` | Add evidence | Evaluation and performance artifacts |

No change is planned to:

- `ticket_api/main.py` — `routers/ai.py` is already registered;
- `ticket_api/sla.py`;
- `ticket_api/mcp_server.py`;
- existing migrations;
- existing Activity 3 benchmark files;
- `pyproject.toml` — no new dependency.

### 2.3 Why the route lives in `routers/ai.py`

- The feature is AI/embedding functionality, consistent with the existing
  `suggest`, `chat`, and `agent-*` routes.
- `main.py` already registers the `ai` router; no app wiring change is required.
- A new router module would add registration and test surface without a
  functional benefit.
- The handler stays thin; all logic lives in `embeddings.py`.

---

## 3. Data flow

### 3.1 Request flow (existing ticket)

1. Client calls `GET /tickets/{ticket_id}/similar?limit=3` with a Bearer token.
2. FastAPI resolves `current_user` via `get_current_user` and an `AsyncSession`.
3. The handler validates `limit` (`1..10`, default `3`).
4. `get_visible_ticket_or_404(db, ticket_id, current_user)` returns the source
   ticket or raises `NotFoundError` (mapped to `404`).
5. The service queries visible resolved candidates:
   - agent: all `status = "resolved"` tickets;
   - employee: `status = "resolved"` **and** `user_id = current_user.id`;
   - always `id != source.id`.
6. If the candidate list is empty, the service returns `[]` immediately. Gemini
   is not called.
7. The service builds the source text:
   `mask_pii(title) + "\n\n" + mask_pii(description)`.
8. It computes the source hash and looks up `ticket_embeddings`.
   - valid row → reuse;
   - missing/stale → embed via Gemini in a worker thread, then upsert.
9. It loads candidate embeddings in one query and identifies missing/stale rows.
10. Missing/stale candidate texts are embedded, ideally in one batched Gemini
    call, then upserted.
11. Vectors are decoded and scored with cosine similarity.
12. Results are sorted by `(-similarity, -id)`, truncated to `limit`, and mapped
    to response schemas with similarity rounded to four decimals.
13. The handler returns `SimilarTicketsRead`.

### 3.2 Sequence diagram

```text
Client          Router              embeddings service        SQLite        Gemini
  │               │                        │                    │             │
  │ GET similar   │                        │                    │             │
  ├──────────────>│                        │                    │             │
  │               │ get_visible_ticket     │                    │             │
  │               ├───────────────────────>│                    │             │
  │               │<───────────────────────┤                    │             │
  │               │ similar_resolved_tickets                    │             │
  │               ├───────────────────────>│                    │             │
  │               │                        │ select candidates  │             │
  │               │                        ├───────────────────>│             │
  │               │                        │<───────────────────┤             │
  │               │                        │ select embeddings  │             │
  │               │                        ├───────────────────>│             │
  │               │                        │<───────────────────┤             │
  │               │                        │ embed missing      │             │
  │               │                        ├─────────────────────────────────>│
  │               │                        │<─────────────────────────────────┤
  │               │                        │ upsert embeddings  │             │
  │               │                        ├───────────────────>│             │
  │               │                        │ cosine + rank      │             │
  │               │<───────────────────────┤                    │             │
  │<──────────────┤ 200 JSON               │                    │             │
```

### 3.3 Lazy caching timeline

```text
Backfill (once)               First similar request          Later requests
──────────────                ─────────────────────          ──────────────
resolved tickets ──embed──►   source missing ──embed──►       all valid
                              candidates missing ──embed──►    cache hit
                              rows persisted                   no Gemini call
```

New resolutions after a backfill are picked up through the same lazy path; no
event listener is needed for the MVP.

---

## 4. Backend design

### 4.1 Configuration

| Variable | Default | Notes |
| --- | --- | --- |
| `GEMINI_API_KEY` | none | Required; existing variable |
| `GEMINI_EMBEDDING_MODEL` | `gemini-embedding-001` | New, optional |
| `GEMINI_EMBEDDING_DIMENSIONS` | `768` | New, optional; positive integer |
| `GEMINI_TIMEOUT_MS` | `30000` | Existing; reused |
| `DATABASE_URL` | `sqlite:///./ticket_api/ticket_api.db` | Existing |

Rules:

- Trim environment values.
- Reject a non-positive or non-integer dimensions value with `LLMConfigError`.
- Keep the embedding model separate from `GEMINI_MODEL` so triage/chat model
  changes do not silently change vectors.

### 4.2 `ticket_api/embeddings.py`

Proposed public surface:

```python
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
DEFAULT_EMBEDDING_DIMENSIONS = 768
EMBEDDING_TASK_TYPE = "SEMANTIC_SIMILARITY"
MAX_EMBED_BATCH = 16

def embedding_model_name() -> str: ...
def embedding_dimensions() -> int: ...
def build_ticket_text(title: str, description: str) -> str: ...
def content_hash(text: str) -> str: ...
def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float: ...
def embed_texts(texts: Sequence[str]) -> list[list[float]]: ...
def parse_embedding(raw: str) -> list[float]: ...
def serialize_embedding(values: Sequence[float]) -> str: ...

async def similar_resolved_tickets(
    db: AsyncSession,
    source: Ticket,
    current_user: User,
    limit: int,
) -> list[tuple[Ticket, float]]: ...
```

Internal helpers:

```python
def _valid_row(row: TicketEmbedding | None, model: str, dims: int, digest: str) -> bool
async def _load_embeddings(db, ticket_ids: Sequence[int]) -> dict[int, TicketEmbedding]
async def _upsert_embedding(db, ticket: Ticket, values: Sequence[float]) -> None
def _candidate_stmt(source, current_user) -> Select
```

Implementation notes:

- `embed_texts` is **synchronous** because the Gemini SDK is synchronous. The
  route/service calls it through `fastapi.concurrency.run_in_threadpool`.
- Do not pass an `AsyncSession` into the worker thread. Only strings go in and
  vectors come out; persistence happens back on the event loop.
- Batch candidate texts up to `MAX_EMBED_BATCH` per call. For the MVP candidate
  set this is usually one call.
- Use `types.EmbedContentConfig(task_type=..., output_dimensionality=...)`.
- Validate each returned vector length; a mismatch raises `LLMAPIError`.
- JSON-encode vectors with a fixed precision (six decimals) to control size.
- Parse once per request and reuse the decoded vectors for scoring.
- Use the existing `llm` error classes and `llm_http.llm_error_to_http` mapping.
- No logging of text or vectors; log only counts and elapsed milliseconds.

### 4.3 Provider call shape

```python
with llm._create_client(api_key, timeout_ms) as client:
    response = client.models.embed_content(
        model=model,
        contents=texts,
        config=types.EmbedContentConfig(
            task_type="SEMANTIC_SIMILARITY",
            output_dimensionality=dimensions,
        ),
    )
values = [list(item.values) for item in response.embeddings]
```

Error handling mirrors `llm.generate_text`:

| Exception | Mapping |
| --- | --- |
| `errors.APIError` code `429` | `LLMRateLimitError` |
| Other `errors.APIError` | `LLMAPIError` |
| `_TIMEOUT_EXCEPTIONS` | `LLMTimeoutError` |
| `_HTTP_EXCEPTIONS` | `LLMAPIError` |
| Empty/malformed response | `LLMAPIError` |

### 4.4 Candidate query

```python
stmt = select(Ticket).where(
    Ticket.status == TicketStatus.RESOLVED.value,
    Ticket.id != source.id,
)
if current_user.role == "employee":
    stmt = stmt.where(Ticket.user_id == current_user.id)
stmt = stmt.order_by(Ticket.id)
```

Ordering is not the final ranking; it makes lazy work deterministic. Visibility
is enforced in SQL, so unauthorized rows are never loaded or embedded.

### 4.5 Cache validity

```python
valid = (
    row is not None
    and row.model == model
    and row.dimensions == dimensions
    and row.content_hash == digest
)
```

If invalid, re-embed. For an existing row use `UPDATE`; otherwise `INSERT`.
Because `ticket_id` is unique, handle `IntegrityError` from a concurrent insert
by re-reading and retrying the update once.

### 4.6 Error behavior in the service

| Situation | Service behavior |
| --- | --- |
| No candidates | Return `[]` before any Gemini call |
| Missing API key | Raise `LLMConfigError` |
| Provider failure | Raise the mapped `LLMError` subclass |
| Bad vector length | Raise `LLMAPIError` |
| Cache row unreadable | Treat as missing and re-embed |
| Zero-norm vector | Similarity `0.0` |

### 4.7 Route handler

```python
@router.get(
    "/tickets/{ticket_id}/similar",
    response_model=SimilarTicketsRead,
)
async def similar_tickets(
    ticket_id: int,
    limit: int = Query(default=3, ge=1, le=10),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SimilarTicketsRead:
    source = await get_visible_ticket_or_404(db, ticket_id, current_user)
    try:
        ranked = await embeddings.similar_resolved_tickets(
            db, source, current_user, limit
        )
    except llm.LLMError as exc:
        raise llm_error_to_http(exc) from exc
    return embeddings.to_response(source.id, ranked, limit)
```

`to_response` (or inline mapping) returns the effective model, dimensions, and
rounded similarities. The handler contains no similarity or provider logic.

### 4.8 Schemas

```python
class SimilarTicketRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    status: TicketStatus
    category: TicketCategory
    priority: TicketPriority
    similarity: float = Field(ge=0.0, le=1.0)


class SimilarTicketsRead(BaseModel):
    ticket_id: int
    model: str
    dimensions: int
    limit: int
    items: list[SimilarTicketRead]
```

### 4.9 Model

```python
class TicketEmbedding(Base):
    __tablename__ = "ticket_embeddings"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
```

### 4.10 Migration

| Item | Value |
| --- | --- |
| File | `ticket_api/alembic/versions/<revision>_add_ticket_embeddings.py` |
| `down_revision` | `4f8a1b2c3d5e` |
| Upgrade | `op.create_table(...)`, unique constraint, FK with cascade, index on `model` |
| Downgrade | `op.drop_index(...)`, `op.drop_table("ticket_embeddings")` |
| Existing tables | Untouched |

Verification:

```powershell
uv run alembic upgrade head
uv run alembic downgrade -1
uv run alembic upgrade head
```

### 4.11 Backfill command

`sla-tracking-mini-project/backend/ticket_api/backfill_embeddings.py`:

- Open a sync session with `SessionLocal`.
- Select resolved tickets.
- For each, compute text/hash; reuse a valid row or embed and upsert.
- Process in batches; commit per batch.
- Print counts: `scanned`, `embedded`, `reused`, `failed`.
- Exit non-zero if any failure, but keep successfully committed batches.
- Be idempotent: rerunning should embed `0` when everything is current.
- Never print ticket text or vectors.

Command:

```powershell
uv run python -m ticket_api.backfill_embeddings
```

### 4.12 Demo data

`ticket_api/seed_resolved.py`:

- Idempotent by title per user.
- Creates R1–R10 from the spec as `resolved`, with sensible categories and
  priorities.
- Creates ten open source tickets for the evaluation queries.
- Uses `SEED_PASSWORD` only if it also creates users; prefer reusing existing
  seeded users and skipping user creation.
- Does not modify `seed.py` or existing tickets.
- Prints created/skipped counts.

This script exists only to make manual evaluation reproducible; it is not part
of the API surface.

---

## 5. Frontend design

### 5.1 API client

Add near the ticket types:

```ts
export type SimilarTicket = {
  id: number;
  title: string;
  description: string;
  status: TicketStatus;
  category: TicketCategory;
  priority: TicketPriority;
  similarity: number;
};

export type SimilarTicketsResponse = {
  ticket_id: number;
  model: string;
  dimensions: number;
  limit: number;
  items: SimilarTicket[];
};

export async function getSimilarTickets(
  ticketId: number,
  limit = 3
): Promise<SimilarTicketsResponse> {
  return request<SimilarTicketsResponse>(
    `/tickets/${ticketId}/similar?limit=${limit}`
  );
}
```

`request` already attaches the Bearer token and normalizes errors.

### 5.2 Component

`SimilarTickets.tsx`:

```ts
type SimilarTicketsProps = { ticketId: number };
```

Behavior:

- Independent `useEffect` keyed by `ticketId`.
- States: `loading`, `error`, `items`.
- `aria-busy` while loading; `role="alert"` for errors.
- Empty message: “No similar resolved tickets found.”
- Render up to three entries in a list.
- Each entry links to `/tickets/{id}`.
- Show a short description excerpt (CSS line clamp or a trimmed string).
- Similarity display: `Math.round(item.similarity * 100)`%.
- Use `formatLabel`-style category/priority text, consistent with
  `TicketCard.tsx`.
- Ignore stale responses with a `cancelled` flag in the effect cleanup.

### 5.3 Page integration

Insert after the ticket metadata and before comments:

```tsx
<SimilarTickets ticketId={ticket.id} />
```

The panel owns its fetch and does not change `loading` for the whole page.

### 5.4 Styling

`SimilarTickets.css`:

- Reuse existing spacing/colors from `TicketCard.css` and `App.css`.
- Use a bordered section, compact cards, and a similarity badge.
- No new dependency or CSS framework.

### 5.5 Accessibility and failure behavior

- Section has a heading (`<h2>Similar resolved tickets</h2>`).
- Loading text is announced.
- Errors do not break ticket details or comments.
- Links have descriptive text (ticket title, not “click here”).
- Long titles/descriptions wrap; no horizontal scrolling.

---

## 6. Testing plan

### 6.1 Unit tests — `ticket_api/tests/test_embeddings.py`

Cover:

1. text building and masking;
2. hash stability and change detection;
3. cosine for identical, orthogonal, zero, and mismatched-length vectors
   (mismatched length should raise `ValueError`);
4. ranking excludes source and non-resolved;
5. employee vs agent visibility;
6. limit and deterministic tie-break;
7. cache reuse and refresh for model, dimensions, and hash changes;
8. empty candidates skip Gemini;
9. provider 429/timeout/other mapping;
10. vector-length validation;
11. serialize/parse round trip;
12. backfill selection and idempotency (using a sync test DB or a service-level
    helper).

Tests must not require `GEMINI_API_KEY` or network access. Monkeypatch
`ticket_api.embeddings.embed_texts` with deterministic vectors.

### 6.2 API tests — `ticket_api/tests/test_api.py`

Use the existing temporary SQLite fixture. Create resolved tickets directly.
Monkeypatch the embedding boundary.

Cover:

- `401` without auth;
- `404` unknown ticket;
- `404` employee requesting another user's ticket;
- `200` happy path with ordered top 3;
- empty list when no resolved candidates;
- `limit` bounds and validation;
- source excluded;
- employee isolation;
- agent sees other users' tickets;
- caching behavior across two calls;
- `503` when the key is absent and no cache exists;
- response schema fields and rounding.

### 6.3 Migration and backfill tests

- Apply the migration to a temporary database; assert table, unique constraint,
  FK, and index exist.
- Downgrade and confirm the table is gone.
- Run backfill twice; second run reports zero embedded.
- Mark a row stale; confirm refresh.

### 6.4 Regression suite

```powershell
$env:JWT_SECRET_KEY = "<at-least-32-character-secret>"
uv run pytest -q
```

Expected: all existing tests plus new tests pass, coverage above 80%.

### 6.5 Frontend checks

```powershell
cd sla-tracking-mini-project/frontend
npm run build
npm run lint
```

### 6.6 Manual evaluation

Follow section 9 of the spec. Save:

- `docs/day17-mini-project-2/evaluation-results.md`
- raw JSON responses under the same folder (optional but recommended).

### 6.7 Performance measurement

Add `docs/day17-mini-project-2/measure_similar_latency.py` (evidence script,
not application code). It should:

- authenticate;
- run warm-ups;
- execute 10 queries × 5 repetitions;
- record status, latency, result count;
- write CSV and print p50/p95/max.

The script must read credentials from environment variables or arguments and
must not hard-code tokens.

---

## 7. Performance analysis

### 7.1 Expected costs

| Operation | Estimated cost |
| --- | --- |
| SQLite candidate query | < 10 ms for 1,000 rows |
| Load and decode 1,000 × 768 floats | ~50–150 ms in pure Python |
| Cosine over 1,000 vectors | ~20–50 ms |
| One Gemini embedding call | ~200–600 ms typical |
| Batched candidate embeddings (cold) | Proportional to batch count |

### 7.2 Target

`p95 < 1,500 ms` across the ten-query evaluation after backfill. A warm source
should be well under 200 ms. A cold source with one embedding call should still
fit within the target under normal provider latency.

### 7.3 Optimizations reserved for evidence-based use

Do not pre-optimize. Apply in order only if measured p95 misses:

1. ensure the backfill is complete;
2. batch missing candidate embeddings;
3. parse each vector once and reuse;
4. avoid loading the `embedding` column for rows that will not be scored;
5. consider a compact binary encoding or `sqlite-vec` only if the dataset grows
   far beyond the project scale.

### 7.4 Reporting

Report both:

- **warm/cached** latency (the target), and
- **cold first request** latency (separate line item).

Do not present the warm number as if it covered cold backfill.

---

## 8. Privacy and security implementation

1. **Mask before leaving the process.**
   `mask_pii(title)` and `mask_pii(description)` happen inside
   `build_ticket_text`; `embed_texts` only ever receives masked strings.
2. **Authorize before ranking.**
   The candidate SQL includes the employee `user_id` filter. No post-hoc
   filtering.
3. **Do not return vectors.**
   Response schemas contain only ticket fields and similarity.
4. **Do not log sensitive data.**
   Logs may include ticket id, counts, duration, and error class. Never text,
   hashes of text, vectors, or keys.
5. **Do not expose provider payloads.**
   Use the existing error mapping; never include the raw request body.
6. **Environment-only secrets.**
   No `.env` file is currently present; continue relying on environment
   variables and never commit a key.
7. **Document masking limits.**
   Names and addresses are not masked; comments are excluded to reduce risk.
8. **Cascade deletion.**
   Deleting a ticket removes its embedding.

---

## 9. Rollout and verification order

1. Verify embedding model access with a tiny smoke call (no app change).
2. Add `TicketEmbedding` and the migration; upgrade a copy of the DB.
3. Implement `embeddings.py` with unit tests.
4. Add schemas and the route; run API tests.
5. Add the backfill; run on the local DB and record counts.
6. Add the resolved seed script; confirm the knowledge base.
7. Add the frontend client/component; run build and lint.
8. Run the full regression suite.
9. Run the ten-query evaluation and save results.
10. Measure latency and save evidence.
11. Review the diff for secrets, scope, and Activity 3 preservation.

Steps 1–10 are future work; only this documentation step is complete.

---

## 10. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| Embedding model not enabled for the key | Medium | Blocks feature | Smoke-test before coding; keep model configurable |
| No resolved data for demo | High | Empty results | Seed script + backfill |
| Rate limit during backfill | Medium | Partial index | Batch, throttle, idempotent rerun |
| Cold cache misses p95 | Medium | Performance claim weak | Measure separately; document |
| Gemini latency variance | Medium | p95 noise | 5 repetitions, report distribution |
| SQLite lock during lazy upsert | Low | 500 errors | Short transactions, retry on integrity/lock |
| Vector size grows | Low | DB bloat | Round to six decimals; 768 dims |
| Employee leakage | Low but critical | Privacy incident | SQL filter + dedicated tests |
| PII in names/addresses | Medium | Residual exposure | Document; exclude comments; no logging |
| Model change invalidates cache | Medium | Stale vectors | `model` + `dimensions` + hash check |
| Route ordering conflict | Low | Wrong handler | Static paths are distinct; OpenAPI test confirms |
| Frontend failure blocks page | Low | Poor UX | Independent effect and error state |

---

## 11. Definition of done

- [ ] Spec, plan, and tasks exist and match the approved decisions.
- [ ] Migration applies and rolls back cleanly.
- [ ] `GET /tickets/{ticket_id}/similar` matches the documented contract.
- [ ] Employee/agent visibility is enforced and tested.
- [ ] Embeddings are cached, refreshed when stale, and backfillable.
- [ ] Frontend panel handles all states and builds/lints cleanly.
- [ ] Full backend suite passes with coverage above 80%.
- [ ] Ten-query evaluation meets its criteria and is saved.
- [ ] p95 latency is measured and reported against 1.5 s.
- [ ] No new dependency, no secret exposure, no Activity 3 changes.
