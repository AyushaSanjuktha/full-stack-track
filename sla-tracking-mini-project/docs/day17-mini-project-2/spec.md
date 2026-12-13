# Day 17 Mini-Project 2 — AI Knowledge-Base Similar-Ticket Search

| Item | Value |
| --- | --- |
| Date | 2026-12-13 |
| Branch | `feat/sla-tracking` |
| Status | Design approved; Step 1 documents created; no application code changed |
| Scope | Find the top 3 similar resolved tickets for an existing ticket using Gemini embeddings |
| Active app | `sla-tracking-mini-project/backend` + `sla-tracking-mini-project/frontend` |

This document defines **what** the feature must do and **how success is judged**.
Implementation steps are in `plan.md`; the execution checklist is in `tasks.md`.

---

## 1. Problem statement and objectives

### 1.1 Problem statement

Support agents and employees solve the same kinds of issues repeatedly. When a
new ticket arrives, the person handling it has no fast way to discover how a
similar issue was resolved before. The ticket list only exposes status and SLA
fields, and the existing AI features (triage suggestions, chat, agent drafts) do
not search historical resolutions.

As a result:

- agents spend time re-diagnosing problems that already have a known fix;
- employees wait longer for answers;
- resolution knowledge stays trapped in individual tickets;
- response consistency varies between agents.

### 1.2 Objectives

| ID | Objective |
| --- | --- |
| O1 | For an existing ticket, return the **top 3** semantically similar tickets whose status is `resolved`. |
| O2 | Reuse the existing Gemini integration and `google-genai` dependency; add no new runtime packages. |
| O3 | Store embeddings locally in SQLite with a small, auditable schema. |
| O4 | Preserve the current access model: employees see only their own data; agents see all data. |
| O5 | Keep the endpoint fast enough for interactive use: **p95 latency below 1.5 seconds**. |
| O6 | Ship with automated tests, a manual ten-query evaluation, and reproducible evidence. |
| O7 | Do not expose ticket text, embeddings, or API keys in logs or the response beyond what the caller may already see. |

### 1.3 Non-goals

- No create-ticket-form similarity search (`POST /tickets/similar` is explicitly
  deferred).
- No comments or resolution notes in the embedding text.
- No vector database, `pgvector`, `sqlite-vec`, FAISS, NumPy, or SciPy.
- No real-time re-indexing hook on status change; lazy caching covers new
  resolutions.
- No cross-tenant or public knowledge base.
- No model fine-tuning, reranking model, or LLM-generated explanation of why a
  ticket matched.
- No changes to Day 17 Activity 3 evidence or benchmark files.

---

## 2. Approved design decisions

| Decision | Approved choice |
| --- | --- |
| Visibility | Employees see similar resolved tickets **belonging only to themselves**. Agents see **all** resolved tickets. |
| Embedded text | Masked ticket `title` + `description` only. Comments are excluded. |
| Index lifecycle | One-time backfill plus lazy caching of missing or stale embeddings. |
| API surface | `GET /tickets/{ticket_id}/similar?limit=3` first. No create-form variant. |
| Provider | Gemini `gemini-embedding-001`. |
| Dimensions | 768. |
| Storage | SQLite table `ticket_embeddings`, vector stored as JSON text. |
| Similarity | Pure Python cosine similarity. |
| Stack | FastAPI + SQLAlchemy async + React/TypeScript. |

### 2.1 System context

```text
React TicketDetailPage
  └─ GET /tickets/{ticket_id}/similar?limit=3
       └─ FastAPI router (JWT auth + visibility check)
            └─ embedding service (mask → Gemini embed → cache → cosine)
                 └─ SQLite ticket_embeddings
```

### 2.2 High-level data flow

1. The client requests similarity for an existing ticket.
2. The router authenticates the caller and loads the source ticket through the
   existing visibility helper.
3. The service selects visible `resolved` candidates, excluding the source.
4. If there are no candidates, it returns an empty list without calling Gemini.
5. Otherwise it builds masked text, reuses or generates embeddings, and caches
   them in `ticket_embeddings`.
6. It scores candidates with cosine similarity, sorts them, keeps the top
   `limit`, and returns the response.

A detailed architecture, sequence diagram, and component design are in
`plan.md`.

---

## 3. Functional requirements

### 3.1 Endpoint

| ID | Requirement |
| --- | --- |
| FR-1 | The system exposes `GET /tickets/{ticket_id}/similar`. |
| FR-2 | The endpoint accepts an optional `limit` query parameter, integer `1..10`, default `3`. |
| FR-3 | The endpoint requires a valid JWT via the existing `get_current_user` dependency. |
| FR-4 | The source ticket is resolved through the existing `get_visible_ticket_or_404` helper, so an unknown or non-visible ticket returns `404`. |
| FR-5 | Only tickets with `status = "resolved"` are candidates. |
| FR-6 | The source ticket is always excluded from its own results. |
| FR-7 | Results are ordered by cosine similarity descending. Ties break by ticket `id` descending for deterministic output. |
| FR-8 | At most `limit` items are returned. |
| FR-9 | When there are no visible resolved candidates, the endpoint returns `200` with an empty `items` list and does not call Gemini. |
| FR-10 | The endpoint returns the ticket id, model, dimensions, applied limit, and result items. |

### 3.2 Access control

| ID | Requirement |
| --- | --- |
| FR-11 | An `employee` may request similarity only for a ticket they own. |
| FR-12 | An `employee` receives only resolved tickets where `tickets.user_id` equals their own user id. |
| FR-13 | An `agent` may request similarity for any ticket and receives resolved tickets from every user. |
| FR-14 | Visibility filtering happens in the database query, not only after ranking. |

### 3.3 Embedding generation and caching

| ID | Requirement |
| --- | --- |
| FR-15 | The embedding input is `mask_pii(title) + "\n\n" + mask_pii(description)`, reusing `ticket_api.pii.mask_pii`. |
| FR-16 | The embedding model defaults to `gemini-embedding-001` and is overridable with `GEMINI_EMBEDDING_MODEL`. |
| FR-17 | Dimensions default to `768` and are overridable with `GEMINI_EMBEDDING_DIMENSIONS`. |
| FR-18 | The Gemini task type is `SEMANTIC_SIMILARITY`. |
| FR-19 | Embeddings are cached in `ticket_embeddings`, keyed by `ticket_id`. |
| FR-20 | A cached embedding is reused only when `model`, `dimensions`, and `content_hash` all match the current values. |
| FR-21 | Missing or stale embeddings for the source ticket and visible candidates are generated lazily during the request and persisted. |
| FR-22 | If the source ticket already has a valid cached embedding, the endpoint does not call Gemini for it. |
| FR-23 | A ticket that becomes `resolved` after the last backfill is included by lazy generation; no status-change hook is required. |
| FR-24 | A one-off backfill command can pre-generate embeddings for all resolved tickets. |

### 3.4 Failure behavior

| ID | Requirement |
| --- | --- |
| FR-25 | A missing `GEMINI_API_KEY` returns `503` with an actionable message. |
| FR-26 | Provider rate limiting (`429`) is mapped to `429`. |
| FR-27 | Provider timeout is mapped to `504`. |
| FR-28 | Other provider or parsing failures are mapped to `502`. |
| FR-29 | Error responses use the existing Problem Details shape produced by `ticket_api.errors`. |
| FR-30 | Ticket text, vector contents, and API keys are never logged. |

### 3.5 Frontend integration

| ID | Requirement |
| --- | --- |
| FR-31 | `frontend/src/api/client.ts` exposes typed `getSimilarTickets(ticketId, limit?)`. |
| FR-32 | `TicketDetailPage.tsx` shows a “Similar resolved tickets” section. |
| FR-33 | The section renders loading, empty, error, and populated states. |
| FR-34 | Each result links to `/tickets/{id}` and shows title, category, priority, status, and similarity percentage. |
| FR-35 | The similarity call does not block or replace the existing ticket/comment load. |

---

## 4. Non-functional requirements

| ID | Requirement |
| --- | --- |
| NFR-1 | **Performance:** p95 end-to-end response time below **1,500 ms** for the ten-query evaluation once the backfill has run and the source ticket is cached or cheaply embeddable. |
| NFR-2 | **Cold path transparency:** the first request after a large backfill gap may exceed the target; this must be measured and documented, not hidden. |
| NFR-3 | **No new runtime dependencies:** `google-genai`, FastAPI, SQLAlchemy, and `aiosqlite` already cover the feature. |
| NFR-4 | **Async safety:** the synchronous Gemini SDK call runs in a worker thread and never blocks the event loop. |
| NFR-5 | **Database compatibility:** the migration works on the current SQLite database and follows the existing Alembic chain. |
| NFR-6 | **Data volume:** the design must remain practical for at least 1,000 resolved tickets on SQLite. |
| NFR-7 | **Determinism:** identical stored vectors and a fixed query vector produce identical ordering. |
| NFR-8 | **Testability:** embedding calls can be replaced without network access. |
| NFR-9 | **Backward compatibility:** all 17 existing API routes and 245 existing backend tests keep passing. |
| NFR-10 | **Reproducibility:** every performance and relevance claim is backed by a saved artifact under `docs/day17-mini-project-2/`. |
| NFR-11 | **Maintainability:** embedding logic lives in one service module, not inside the route handler. |
| NFR-12 | **Configurability:** model and dimensions can change without editing code. |

---

## 5. API contract

### 5.1 Request

```http
GET /tickets/42/similar?limit=3 HTTP/1.1
Host: localhost:8000
Authorization: Bearer <jwt>
```

| Parameter | Location | Type | Rules |
| --- | --- | --- | --- |
| `ticket_id` | path | integer | Must exist and be visible to the caller |
| `limit` | query | integer | `1..10`, default `3` |

### 5.2 Success response — populated

```json
{
  "ticket_id": 42,
  "model": "gemini-embedding-001",
  "dimensions": 768,
  "limit": 3,
  "items": [
    {
      "id": 17,
      "title": "VPN authentication failure after password reset",
      "description": "Users cannot connect to the VPN after resetting their domain password.",
      "status": "resolved",
      "category": "network",
      "priority": "high",
      "similarity": 0.8731
    },
    {
      "id": 23,
      "title": "VPN client rejects saved credentials",
      "description": "The VPN client keeps rejecting valid credentials until the profile is recreated.",
      "status": "resolved",
      "category": "network",
      "priority": "medium",
      "similarity": 0.8124
    },
    {
      "id": 31,
      "title": "Remote access fails after password change",
      "description": "Remote access and VPN both fail immediately after an account password change.",
      "status": "resolved",
      "category": "access",
      "priority": "high",
      "similarity": 0.7688
    }
  ]
}
```

Response fields:

| Field | Type | Notes |
| --- | --- | --- |
| `ticket_id` | integer | Source ticket |
| `model` | string | Embedding model used for ranking |
| `dimensions` | integer | Vector length |
| `limit` | integer | Effective limit |
| `items[].id` | integer | Resolved ticket id |
| `items[].title` | string | Resolved ticket title |
| `items[].description` | string | Resolved ticket description |
| `items[].status` | string | Always `resolved` |
| `items[].category` | string | Existing category enum |
| `items[].priority` | string | Existing priority enum |
| `items[].similarity` | number | Cosine similarity, rounded to 4 decimals |

`description` is included because the caller is already authorized to view the
ticket: agents may view all tickets, and employees only match their own. The UI
shows an excerpt, not the full text.

### 5.3 Success response — no candidates

```json
{
  "ticket_id": 42,
  "model": "gemini-embedding-001",
  "dimensions": 768,
  "limit": 3,
  "items": []
}
```

### 5.4 Error responses

| Status | Condition | Example `detail` |
| --- | --- | --- |
| `401` | Missing/invalid token | `Could not validate credentials` |
| `404` | Ticket missing or not visible | `Ticket 42 not found` |
| `422` | Invalid `limit` | `limit: Input should be between 1 and 10` |
| `429` | Gemini rate limit | `Gemini rate limit reached. Please wait and try again later.` |
| `502` | Other Gemini/network failure | `Gemini API request failed (500): ...` |
| `503` | `GEMINI_API_KEY` missing | `GEMINI_API_KEY is not set. Set it in the environment before running.` |
| `504` | Gemini timeout | `Gemini request timed out after 30000 ms.` |

Problem Details example:

```json
{
  "type": "about:blank",
  "title": "Error",
  "status": 503,
  "detail": "GEMINI_API_KEY is not set. Set it in the environment before running.",
  "instance": "/tickets/42/similar"
}
```

---

## 6. Database design

### 6.1 New table: `ticket_embeddings`

| Column | Type | Constraints | Purpose |
| --- | --- | --- | --- |
| `id` | INTEGER | PK | Surrogate key |
| `ticket_id` | INTEGER | NOT NULL, UNIQUE, FK → `tickets.id` ON DELETE CASCADE | One embedding per ticket |
| `model` | VARCHAR(100) | NOT NULL | Model used to generate the vector |
| `dimensions` | INTEGER | NOT NULL | Vector length |
| `embedding` | TEXT | NOT NULL | JSON array of floats |
| `content_hash` | VARCHAR(64) | NOT NULL | SHA-256 hex of the masked source text |
| `created_at` | DATETIME | NOT NULL | Generation time |

Indexes and constraints:

- unique constraint on `ticket_id`;
- index on `model` to support invalidation scans;
- foreign key with cascade delete so deleting a ticket removes its vector.

### 6.2 Equivalent SQLite DDL

```sql
CREATE TABLE ticket_embeddings (
    id INTEGER NOT NULL PRIMARY KEY,
    ticket_id INTEGER NOT NULL,
    model VARCHAR(100) NOT NULL,
    dimensions INTEGER NOT NULL,
    embedding TEXT NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL,
    CONSTRAINT uq_ticket_embeddings_ticket_id UNIQUE (ticket_id),
    CONSTRAINT fk_ticket_embeddings_ticket_id
        FOREIGN KEY (ticket_id) REFERENCES tickets (id) ON DELETE CASCADE
);

CREATE INDEX ix_ticket_embeddings_model ON ticket_embeddings (model);
```

### 6.3 Migration

- New Alembic revision under
  `sla-tracking-mini-project/backend/ticket_api/alembic/versions/`.
- `down_revision = "4f8a1b2c3d5e"` (current head).
- Upgrade creates only the new table, unique constraint, and index.
- Downgrade drops the table.
- No existing table is altered.

### 6.4 Storage and invalidation rules

| Situation | Action |
| --- | --- |
| No row for a resolved candidate | Embed and insert |
| Row exists, `model` differs | Re-embed and update |
| Row exists, `dimensions` differs | Re-embed and update |
| Row exists, `content_hash` differs | Re-embed and update |
| Row matches all three | Reuse |
| Ticket deleted | Row removed by cascade |

Storage estimate: a 768-float JSON array rounded to six decimals is roughly
8–12 KB per ticket. At 1,000 resolved tickets this is about 8–12 MB, acceptable
for SQLite.

### 6.5 Why not a vector database

The candidate set is small, the deployment is a local SQLite app, and the
feature only needs top-3 over resolved tickets. Loading a few thousand vectors
and computing cosine similarity in Python is simpler and requires no new
dependency or service. This decision is revisited only if the resolved-ticket
count reaches tens of thousands or latency evidence fails the target.

---

## 7. Privacy and security considerations

| ID | Consideration | Control |
| --- | --- | --- |
| P-1 | Employee data isolation | Candidate query filters `Ticket.user_id == current_user.id` for employees. |
| P-2 | Unauthorized ticket probing | Source ticket resolution uses `get_visible_ticket_or_404`, returning `404` instead of revealing existence. |
| P-3 | PII sent to Gemini | Reuse `pii.mask_pii()`; emails and phone numbers are replaced before embedding. |
| P-4 | PII gaps | Names and addresses are not currently masked; document this limitation and avoid adding comments, which are more likely to contain personal details. |
| P-5 | Secret exposure | Read `GEMINI_API_KEY` from the environment only; never return, log, or persist it. |
| P-6 | Sensitive logging | Do not log ticket text, vectors, or similarity input. Log only counts, durations, and ticket ids when needed. |
| P-7 | Cross-user leakage in vectors | Vectors are stored per ticket but only used for authorized candidates; they are never returned by the API. |
| P-8 | Agent visibility | Agents intentionally see all resolved tickets, matching the current ticket-detail policy. |
| P-9 | Response minimization | Return only the fields needed by the panel; do not include comments, user ids, or emails. |
| P-10 | Injection/abuse | `limit` is bounded to `1..10`; no user text is accepted by this endpoint other than the path id. |
| P-11 | Cost abuse | Empty candidate sets skip Gemini; embeddings are cached. |
| P-12 | Data at rest | Embeddings are stored in the existing local SQLite database; no new external store receives them. |
| P-13 | Third-party retention | Gemini receives masked ticket text; this is the same trust boundary as existing triage and chat features. |
| P-14 | Error leakage | Provider error details are mapped, but raw upstream payloads are not returned or logged. |

---

## 8. Similarity and ranking behavior

1. Build the masked source text.
2. Obtain the source vector from cache or Gemini.
3. Fetch visible resolved candidates (excluding the source).
4. Obtain each candidate vector from cache or Gemini, batching where practical.
5. Compute cosine similarity:

   ```text
   similarity(a, b) = dot(a, b) / (||a|| * ||b||)
   ```

6. Treat a zero-norm vector as similarity `0.0`.
7. Sort by `(-similarity, -id)`.
8. Truncate to `limit`.
9. Round reported similarity to four decimals.

No minimum-similarity threshold is applied in the MVP. The UI communicates
ranking, not certainty, and the manual evaluation records whether low-similarity
results are still useful. A threshold can be added later if evaluation shows
consistently irrelevant top results.

---

## 9. Ten-query manual evaluation strategy

### 9.1 Goal

Verify that the feature returns genuinely useful resolved tickets, not merely
that it returns something. This is a relevance evaluation, separate from the
automated unit/API tests.

### 9.2 Prerequisite data

The default database currently has **0 resolved tickets** and `seed.py` creates
only open tickets. Manual evaluation therefore requires an idempotent seed script
that creates a controlled knowledge base. Proposed resolved set:

| Ref | Category | Title |
| --- | --- | --- |
| R1 | network | VPN authentication failure after password reset |
| R2 | network | Office Wi-Fi drops every few minutes on laptop |
| R3 | software | Excel crashes when opening a large CSV export |
| R4 | software | Outlook not syncing after a Windows update |
| R5 | hardware | Laptop battery drains within one hour |
| R6 | hardware | External monitor flickers with docking station |
| R7 | access | Cannot access shared finance folder after team change |
| R8 | access | Password reset link expires before use |
| R9 | hr | Incorrect leave balance after policy update |
| R10 | facilities | Meeting room projector shows no signal |

Evaluation source tickets (open) are created separately so each query has a
real ticket id.

### 9.3 Query set

| Query | Source ticket text (short) | Expected best match | What is being tested |
| --- | --- | --- | --- |
| Q1 | “VPN keeps asking for my password after I reset it” | R1 | Paraphrase of a network issue |
| Q2 | “My Wi-Fi disconnects every few minutes” | R2 | Same concept, different words |
| Q3 | “Excel freezes when I open a big CSV file” | R3 | Product + symptom match |
| Q4 | “Laptop battery only lasts about an hour” | R5 | Hardware symptom match |
| Q5 | “Second monitor blinking when connected to the dock” | R6 | Hardware + accessory match |
| Q6 | “Finance shared folder says access denied” | R7 | Access + resource match |
| Q7 | “My leave balance is wrong after the policy change” | R9 | HR policy match |
| Q8 | “Projector in the meeting room has no input” | R10 | Facilities match |
| Q9 | “I cannot log in” (ambiguous) | R1, R8, or empty | Ambiguity handling; no confident wrong answer required |
| Q10 | Employee A searches “VPN password reset”; Employee B owns a highly similar resolved VPN ticket | B's ticket must not appear for A | Visibility isolation |

For Q10, the same request executed as an agent must include B's ticket, proving
the exclusion is authorization-based and not accidental.

### 9.4 Procedure

1. Run the backfill.
2. Create or confirm the R1–R10 tickets and the ten source tickets.
3. Sign in as an employee who owns the source tickets.
4. Call `GET /tickets/{id}/similar?limit=3` for Q1–Q9.
5. Record the returned ids and similarity values.
6. Run Q10 as an employee, then as an agent.
7. Judge each result independently as Relevant (2), Partially relevant (1), or
   Irrelevant (0).
8. Save the table and raw JSON to
   `docs/day17-mini-project-2/evaluation-results.md`.
9. Do not retune queries after seeing results; if a query is changed, record the
   change and rerun the full set.

### 9.5 Pass criteria

| Criterion | Target |
| --- | --- |
| Queries with at least one Relevant result in the top 3 | ≥ 7 of 10 |
| Queries whose top-1 result is Relevant or Partially relevant | ≥ 8 of 10 |
| Visibility isolation for Q10 | 10/10 pass (employee excludes, agent includes) |
| Endpoint errors during evaluation | 0 unhandled errors |
| Source tickets with no visible candidates | Empty list, not an error |

Results below target are reported honestly; they are not removed or cherry-picked.

---

## 10. Performance target and measurement

### 10.1 Target

**p95 end-to-end latency < 1,500 ms** for the ten-query manual evaluation after
the backfill has completed, measured from HTTP request start to full JSON
response.

### 10.2 What is in scope

| Path | Expected cost |
| --- | --- |
| Cached source + cached candidates | DB read + JSON decode + cosine; target well under 100 ms |
| Source needs one embedding call | Typically a few hundred ms; target under 1.5 s |
| Large cold backfill | Explicitly out of scope for the p95 target; measured separately |

### 10.3 Measurement method

- 10 evaluation queries × 5 repetitions = 50 requests.
- Warm-up: one request per query, discarded.
- Record `time.perf_counter()` around each HTTP call in a script saved under
  `docs/day17-mini-project-2/`.
- Save CSV columns: `query_id`, `ticket_id`, `attempt`, `status_code`,
  `latency_ms`, `result_count`, `cold_cache`.
- Compute p95 with the nearest-rank method: sort ascending, take index
  `ceil(0.95 * n) - 1`.
- Report p50, p95, max, and error count.
- Also record the first cold request per query separately so the cold path is
  visible, not hidden.

### 10.4 Failure response

If p95 is at or above 1.5 s:

1. confirm the backfill is complete;
2. measure whether the time is Gemini or SQLite/Python;
3. add batching for missing candidate embeddings;
4. reduce Python overhead (pre-parse vectors once per request);
5. only then consider a different storage strategy.

Any optimization must be re-measured with the same script and documented.

---

## 11. Testing strategy

### 11.1 Test pyramid

| Layer | What is covered | Location |
| --- | --- | --- |
| Unit | Text builder, PII masking, hash, cosine, ranking, staleness, error mapping | `ticket_api/tests/test_embeddings.py` |
| API | Auth, visibility, validation, ordering, empty state, caching | `ticket_api/tests/test_api.py` |
| Migration | Upgrade/downgrade of the new table | migration verification step |
| Backfill | Idempotency, resolved-only selection, stale refresh | `ticket_api/tests/test_embeddings.py` |
| Frontend build | TypeScript compile and lint | `npm run build`, `npm run lint` |
| Manual | Ten-query relevance and latency | `docs/day17-mini-project-2/` |

### 11.2 Required unit tests

| Test | Assertion |
| --- | --- |
| `test_build_ticket_text_masks_email_and_phone` | Masked placeholders appear; raw values do not |
| `test_content_hash_is_stable` | Same input → same SHA-256 |
| `test_content_hash_changes_with_text` | Different text → different hash |
| `test_cosine_identical_vectors` | Returns `1.0` |
| `test_cosine_orthogonal_vectors` | Returns `0.0` |
| `test_cosine_zero_vector` | Returns `0.0`, no division error |
| `test_rank_excludes_source_ticket` | Source id never present |
| `test_rank_excludes_non_resolved` | Open/in-progress/closed tickets absent |
| `test_rank_order_is_descending` | Similarity non-increasing |
| `test_rank_tie_break_is_deterministic` | Equal scores ordered by id |
| `test_employee_visibility_filter` | Only own resolved tickets |
| `test_agent_visibility_includes_all_users` | All resolved tickets |
| `test_limit_is_applied` | At most `limit` items |
| `test_cached_embedding_is_reused` | No second Gemini call |
| `test_stale_model_triggers_refresh` | Row updated |
| `test_stale_hash_triggers_refresh` | Row updated |
| `test_missing_api_key_raises_config_error` | `LLMConfigError` |
| `test_rate_limit_maps_to_429` | `LLMRateLimitError` |
| `test_timeout_maps_to_504` | `LLMTimeoutError` |
| `test_empty_candidates_skips_gemini` | No embedding call, empty result |

Embedding calls must be replaced at the service boundary (monkeypatch
`ticket_api.embeddings.embed_texts` or inject a fake), so tests never need a
network or API key. The existing `FakeClient` pattern in
`tests/test_suggestions.py` is the reference for provider-shape fakes, but
service-level monkeypatching is preferred for API tests.

### 11.3 Required API tests

| Test | Assertion |
| --- | --- |
| `test_similar_requires_auth` | `401` |
| `test_similar_unknown_ticket` | `404` |
| `test_similar_employee_other_user_ticket` | `404` |
| `test_similar_happy_path_top_three` | Ordered ids, `200` |
| `test_similar_empty_when_no_resolved` | `200`, `items == []` |
| `test_similar_limit_bounds` | `1`, `3`, `10` accepted; `0`, `11`, non-int → `422` |
| `test_similar_excludes_self` | Source not in items |
| `test_similar_does_not_leak_other_employee_tickets` | Other user's resolved ticket absent |
| `test_similar_agent_sees_other_users_tickets` | Present for agent |
| `test_similar_caches_embeddings` | Row count/values after first call; no duplicate on second |
| `test_similar_missing_api_key` | `503` when no cache and no key |

### 11.4 Regression and quality gates

- Full backend suite: `uv run pytest -q` with `JWT_SECRET_KEY` at least 32
  characters.
- Coverage must remain above the existing `fail_under = 80` threshold.
- Existing 17 routes must still be present.
- Frontend: `npm run build` and `npm run lint`.
- No secrets or ticket text in the diff.
- Day 17 Activity 3 files unchanged.

### 11.5 Test data notes

- `test_api.py` creates a temporary SQLite database and calls
  `Base.metadata.create_all()`, so the new model table exists automatically in
  tests.
- Real databases still require the Alembic migration.
- Tests should create resolved tickets directly instead of relying on seed data.

---

## 12. Acceptance criteria

The feature is accepted when all of the following are true:

1. `GET /tickets/{ticket_id}/similar?limit=3` returns the top 3 resolved tickets
   ordered by cosine similarity.
2. Employees see only their own resolved tickets; agents see all.
3. Source tickets that are not visible return `404`.
4. No resolved candidates returns `200` with `items: []` and no Gemini call.
5. Embeddings are cached and reused; stale rows refresh.
6. Missing API key returns `503`; provider errors map correctly.
7. The frontend panel renders loading, empty, error, and populated states.
8. Full backend suite passes with coverage above 80%.
9. The ten-query evaluation meets its pass criteria and is saved.
10. p95 latency is below 1.5 s, or the miss is documented with analysis.
11. No Activity 3 evidence is modified and no secrets are present.

---

## 13. Grading rubric

| Criterion | Weight | What earns full credit |
| --- | ---: | --- |
| Functional endpoint and contract | 20 | Correct route, schema, limit handling, empty state, deterministic ordering |
| Retrieval quality | 15 | Ten-query evaluation meets relevance targets; honest reporting |
| Privacy and access control | 15 | Employee isolation and agent visibility proven by tests; PII masking; no leakage |
| Embedding and index lifecycle | 10 | Backfill, lazy caching, staleness detection, idempotency |
| Automated testing | 15 | Unit + API + regression coverage; no network dependence; coverage gate |
| Performance evidence | 10 | Reproducible latency artifact; p95 target met or miss analyzed |
| Frontend integration | 10 | Typed client, accessible panel, all states handled, build/lint clean |
| Documentation and reproducibility | 5 | Spec, plan, tasks, migration/backfill commands, evaluation artifacts |
| **Total** | **100** | |

---

## 14. Evidence checklist

| Evidence | Required artifact |
| --- | --- |
| Design documents | `docs/day17-mini-project-2/spec.md`, `plan.md`, `tasks.md` |
| Migration | new Alembic revision file + `uv run alembic upgrade head` output |
| Embedding service | `ticket_api/embeddings.py` |
| Model and schema | `ticket_api/models.py`, `ticket_api/schemas.py` |
| Route | `ticket_api/routers/ai.py` + OpenAPI entry for `GET /tickets/{ticket_id}/similar` |
| Backfill | command output showing embedded/skipped counts |
| Unit tests | `ticket_api/tests/test_embeddings.py` output |
| API tests | `ticket_api/tests/test_api.py` output |
| Full regression | `uv run pytest -q` summary and coverage |
| Frontend | `npm run build`, `npm run lint`, screenshot or manual note |
| Manual evaluation | `docs/day17-mini-project-2/evaluation-results.md` with ten-query table |
| Performance | latency CSV + p50/p95/max summary under `docs/day17-mini-project-2/` |
| Privacy check | diff/search showing no key, no ticket text logs, no comment embedding |
| Activity 3 preservation | `git status`/diff check confirming `docs/day17-activity3/` untouched |
| Scope check | no new dependency in `pyproject.toml` |

---

## 15. Open risks

| Risk | Impact | Mitigation |
| --- | --- | --- |
| No resolved tickets in the current DB | Feature appears empty in demos | Controlled seed script + backfill before evaluation |
| Gemini embedding model unavailable to the key | Feature cannot run | Verify access before implementation; model name is env-configurable |
| Rate limits during backfill | Partial index | Batch, throttle, rerun idempotently |
| PII masker misses names/addresses | Residual privacy exposure | Document limitation; exclude comments; avoid logging text |
| 768 dimensions reduce quality | Weaker matches | Evaluate; dimensions are configurable if a change is approved |
| Cold cache exceeds p95 target | Misleading performance claim | Measure cold path separately and document |
| SQLite write contention | Slow lazy cache updates | Small writes, unique constraint, graceful retry |
