# Day 17 Mini-Project 2 — Task Checklist

| Item | Value |
| --- | --- |
| Date | 2026-12-13 |
| Branch | `feat/sla-tracking` |
| Status | Step 1 (documents) complete; application tasks not started |
| Spec | `docs/day17-mini-project-2/spec.md` |
| Plan | `docs/day17-mini-project-2/plan.md` |

Legend: `[ ]` not started · `[~]` in progress · `[x]` done · `[!]` blocked

---

## Phase 0 — Documentation (Step 1, complete)

- [x] **T0.1** Inspect backend models, schemas, routes, DB, auth, LLM helpers,
  tests, migrations, dependencies, and frontend ticket screens without modifying
  code.
- [x] **T0.2** Confirm active app paths and that no embedding/vector code or
  dependency already exists.
- [x] **T0.3** Confirm approved design decisions and record them.
- [x] **T0.4** Create `docs/day17-mini-project-2/spec.md`.
- [x] **T0.5** Create `docs/day17-mini-project-2/plan.md`.
- [x] **T0.6** Create `docs/day17-mini-project-2/tasks.md`.
- [x] **T0.7** Confirm no application source, migration, dependency, or
  Activity 3 evidence was changed.

**Evidence:** this folder; `git status` reviewed before/after.

---

## Phase 1 — Provider readiness

- [ ] **T1.1** Verify `gemini-embedding-001` is available to the configured key
  with a one-off smoke call.
  - Input: short non-sensitive string.
  - Assert: returned vector length equals 768.
  - Do not print the key or the full vector.
- [ ] **T1.2** Record the observed model name, dimensions, and approximate
  latency in `docs/day17-mini-project-2/environment.md`.
- [ ] **T1.3** If unavailable, stop and report; do not silently switch models.

**Command shape (no app change):**

```powershell
uv run python -c "..."   # uses GEMINI_API_KEY from the environment
```

**Acceptance:** a documented 768-length response or a clearly reported blocker.

**Evidence:** `environment.md` with model, dimensions, latency, timestamp.

---

## Phase 2 — Persistence

- [ ] **T2.1** Add `TicketEmbedding` to `ticket_api/models.py` with:
  `id`, `ticket_id` (unique, indexed, cascade FK), `model`, `dimensions`,
  `embedding` (Text), `content_hash`, `created_at`.
- [ ] **T2.2** Create the Alembic revision with
  `down_revision = "4f8a1b2c3d5e"`.
- [ ] **T2.3** Implement upgrade/downgrade for the table, unique constraint,
  cascade FK, and `model` index.
- [ ] **T2.4** Apply, roll back, and re-apply on a disposable database copy.

**Commands:**

```powershell
uv run alembic upgrade head
uv run alembic downgrade -1
uv run alembic upgrade head
```

**Acceptance:**

- table, unique constraint, FK, and index exist after upgrade;
- table is gone after downgrade;
- no existing table altered;
- re-upgrade succeeds.

**Evidence:** revision filename + command output.

---

## Phase 3 — Embedding service

- [ ] **T3.1** Create `ticket_api/embeddings.py` with configuration helpers:
  `embedding_model_name`, `embedding_dimensions`.
- [ ] **T3.2** Implement `build_ticket_text` using `pii.mask_pii` and
  `content_hash` using SHA-256.
- [ ] **T3.3** Implement `cosine_similarity` with zero-norm and length checks.
- [ ] **T3.4** Implement `embed_texts` with `SEMANTIC_SIMILARITY`, configured
  dimensions, batching, timeout, and Gemini error mapping.
- [ ] **T3.5** Implement vector serialization/parsing with six-decimal rounding.
- [ ] **T3.6** Implement cache validity (`model`, `dimensions`, `content_hash`)
  and upsert with one retry on `IntegrityError`.
- [ ] **T3.7** Implement candidate query with status and employee visibility
  filters, excluding the source.
- [ ] **T3.8** Implement `similar_resolved_tickets`: empty-candidate short
  circuit, source embedding, candidate embeddings, scoring, ranking, limit.
- [ ] **T3.9** Keep all provider calls off the event loop via
  `run_in_threadpool`; never pass the async session into the thread.
- [ ] **T3.10** Do not log text, hashes, vectors, or keys.

**Acceptance:**

- no candidate → `[]`, no Gemini call;
- cached rows → no Gemini call;
- stale rows → exactly one refresh;
- deterministic order;
- provider failures map to `LLMError` subclasses.

**Evidence:** module + unit tests from Phase 6.

---

## Phase 4 — API contract

- [ ] **T4.1** Add `SimilarTicketRead` and `SimilarTicketsRead` to
  `ticket_api/schemas.py`.
- [ ] **T4.2** Add `GET /tickets/{ticket_id}/similar` to
  `ticket_api/routers/ai.py` with `limit: int = Query(3, ge=1, le=10)`.
- [ ] **T4.3** Resolve the source with `get_visible_ticket_or_404`.
- [ ] **T4.4** Map `llm.LLMError` with `llm_error_to_http`.
- [ ] **T4.5** Return model, dimensions, effective limit, and rounded
  similarities.
- [ ] **T4.6** Confirm the route appears in OpenAPI and all 17 existing routes
  remain.

**Acceptance:**

- contract matches the spec examples;
- `401`, `404`, `422`, `429`, `502`, `503`, `504` behave as documented;
- source ticket excluded;
- no vector data in the response.

**Evidence:** OpenAPI snippet and API test output.

---

## Phase 5 — Backfill and demo data

- [ ] **T5.1** Create `ticket_api/backfill_embeddings.py`:
  sync session, resolved-only, idempotent, per-batch commit, counts.
- [ ] **T5.2** Run the backfill on the local DB.
- [ ] **T5.3** Re-run and confirm `embedded = 0` (idempotent).
- [ ] **T5.4** Create `ticket_api/seed_resolved.py` with R1–R10 and ten open
  source tickets, idempotent by title/user.
- [ ] **T5.5** Run the seed, run the backfill, and record counts.
- [ ] **T5.6** Confirm `ticket_api/seed.py` and existing tickets are unchanged.

**Commands:**

```powershell
uv run python -m ticket_api.backfill_embeddings
uv run python -m ticket_api.seed_resolved
uv run python -m ticket_api.backfill_embeddings
```

**Acceptance:**

- resolved tickets have one row each;
- rerun reports zero embedded;
- open tickets are not embedded;
- seed rerun creates nothing new.

**Evidence:** command output and row counts in
`docs/day17-mini-project-2/evaluation-results.md`.

---

## Phase 6 — Unit tests

- [ ] **T6.1** Create `ticket_api/tests/test_embeddings.py`.
- [ ] **T6.2** Cover text masking, hash stability/change, cosine (identical,
  orthogonal, zero, mismatched length).
- [ ] **T6.3** Cover ranking: source exclusion, non-resolved exclusion,
  descending order, deterministic ties, limit.
- [ ] **T6.4** Cover visibility: employee own-only, agent all.
- [ ] **T6.5** Cover cache: reuse, stale model, stale dimensions, stale hash,
  upsert.
- [ ] **T6.6** Cover empty candidates skip Gemini.
- [ ] **T6.7** Cover provider mapping: 429, timeout, other, malformed vector.
- [ ] **T6.8** Cover serialize/parse round trip.
- [ ] **T6.9** Ensure no test needs network or `GEMINI_API_KEY`; monkeypatch the
  embedding boundary.

**Command:**

```powershell
uv run pytest -q --no-cov ticket_api/tests/test_embeddings.py
```

**Acceptance:** all new unit tests pass deterministically; no external calls.

**Evidence:** test output.

---

## Phase 7 — API tests

- [ ] **T7.1** Extend `ticket_api/tests/test_api.py` using the existing
  temporary SQLite fixture.
- [ ] **T7.2** Add auth/not-found/visibility tests.
- [ ] **T7.3** Add happy-path ordering and schema tests.
- [ ] **T7.4** Add empty-candidate and no-Gemini-call test.
- [ ] **T7.5** Add `limit` bounds tests (`1`, `3`, `10` valid; `0`, `11`,
  non-integer invalid).
- [ ] **T7.6** Add employee isolation and agent cross-user tests.
- [ ] **T7.7** Add cache reuse across two requests and `503` without key.
- [ ] **T7.8** Add source-exclusion test.

**Commands:**

```powershell
$env:JWT_SECRET_KEY = "<at-least-32-character-secret>"
uv run pytest -q --no-cov ticket_api/tests/test_api.py
```

**Acceptance:** all API tests pass; no endpoint leaks another employee's
ticket.

**Evidence:** test output.

---

## Phase 8 — Frontend

- [ ] **T8.1** Add `SimilarTicket`, `SimilarTicketsResponse`, and
  `getSimilarTickets` to `frontend/src/api/client.ts`.
- [ ] **T8.2** Create `frontend/src/components/SimilarTickets.tsx`.
- [ ] **T8.3** Create `frontend/src/components/SimilarTickets.css`.
- [ ] **T8.4** Render `<SimilarTickets ticketId={ticket.id} />` in
  `TicketDetailPage.tsx`.
- [ ] **T8.5** Implement loading, empty, error, and populated states with
  accessible markup.
- [ ] **T8.6** Link each item to `/tickets/{id}` and show similarity percentage.
- [ ] **T8.7** Confirm the panel failure does not block ticket/comments.
- [ ] **T8.8** Run build and lint.

**Commands:**

```powershell
cd sla-tracking-mini-project/frontend
npm run build
npm run lint
```

**Acceptance:** build and lint pass; panel works for agent and employee
accounts; empty state is clear.

**Evidence:** build/lint output; short manual note or screenshot.

---

## Phase 9 — Regression

- [ ] **T9.1** Run the full backend suite with `JWT_SECRET_KEY`.
- [ ] **T9.2** Confirm coverage remains above 80%.
- [ ] **T9.3** Confirm 17 pre-existing routes plus the new route are present.
- [ ] **T9.4** Confirm no changes to `docs/day17-activity3/`.
- [ ] **T9.5** Confirm `pyproject.toml` has no new dependency.
- [ ] **T9.6** Search the diff for secrets and ticket text logging.

**Commands:**

```powershell
$env:JWT_SECRET_KEY = "<at-least-32-character-secret>"
uv run pytest -q

git -C C:\Users\91778\full-stack-track status --porcelain
git -C C:\Users\91778\full-stack-track diff --stat
```

**Acceptance:**

- full suite passes;
- coverage above 80%;
- route inventory correct;
- Activity 3 untouched;
- no secret or PII logging added.

**Evidence:** suite summary and route inventory.

---

## Phase 10 — Ten-query manual evaluation

- [ ] **T10.1** Confirm R1–R10 and the ten source tickets exist.
- [ ] **T10.2** Run Q1–Q9 as the owning employee; capture top 3 ids and
  similarities.
- [ ] **T10.3** Run Q10 as an employee: another user's similar resolved ticket
  must be absent.
- [ ] **T10.4** Run Q10 as an agent: the ticket must be present.
- [ ] **T10.5** Score each result Relevant (2), Partially (1), Irrelevant (0).
- [ ] **T10.6** Verify pass criteria: ≥7/10 queries have a Relevant result in
  the top 3; ≥8/10 top-1 is Relevant or Partially relevant; Q10 passes both
  roles.
- [ ] **T10.7** Save the table, raw responses, and any deviations to
  `docs/day17-mini-project-2/evaluation-results.md`.
- [ ] **T10.8** Do not retune queries after seeing results; record any change
  and rerun the full set.

**Acceptance:** evaluation file is complete, honest, and reproducible.

**Evidence:** `evaluation-results.md` + raw JSON.

---

## Phase 11 — Performance evidence

- [ ] **T11.1** Create
  `docs/day17-mini-project-2/measure_similar_latency.py`.
- [ ] **T11.2** Read base URL and token from environment/arguments; do not
  hard-code credentials.
- [ ] **T11.3** Warm up once per query, then run 10 queries × 5 repetitions.
- [ ] **T11.4** Record `query_id`, `ticket_id`, `attempt`, `status_code`,
  `latency_ms`, `result_count`, `cold_cache`.
- [ ] **T11.5** Write CSV and print p50, p95, max, and error count using the
  nearest-rank method.
- [ ] **T11.6** Record the cold first-request latency separately.
- [ ] **T11.7** Compare p95 to the 1,500 ms target.
- [ ] **T11.8** If the target is missed, document the cause and any measured
  optimization; rerun with the same script.

**Acceptance:** a saved CSV and summary under
`docs/day17-mini-project-2/`, with a clear pass/fail statement.

**Evidence:** latency CSV + summary table.

---

## Phase 12 — Final documentation and review

- [ ] **T12.1** Update `docs/day17-mini-project-2/environment.md` with model,
  dimensions, and commands used.
- [ ] **T12.2** Add implementation notes to `evaluation-results.md`.
- [ ] **T12.3** Record the final test and coverage summary.
- [ ] **T12.4** Record the p95 result and target comparison.
- [ ] **T12.5** Confirm all acceptance criteria in the spec are met.
- [ ] **T12.6** Review the diff for scope, style, and accidental changes.
- [ ] **T12.7** Do not commit or push unless explicitly approved.

**Acceptance:** every spec acceptance criterion has a linked artifact.

**Evidence:** final review section in the docs folder.

---

## Cross-cutting requirements (apply to every phase)

| Rule | Check |
| --- | --- |
| No new runtime dependency | `pyproject.toml` diff is empty |
| No application code before approval | only docs created in Step 1 |
| Activity 3 preserved | `docs/day17-activity3/` diff is empty |
| No secrets | no key/token committed or logged |
| Employee privacy | SQL-level `user_id` filter + tests |
| PII masking | `mask_pii` used before Gemini |
| Async safety | Gemini calls only via threadpool |
| Determinism | explicit tie-break ordering |
| Honest reporting | cold vs warm measured separately; no cherry-picking |

---

## Suggested commit boundaries (only after approval)

Do not commit automatically. If asked, keep changes reviewable:

1. docs (this Step 1);
2. model + migration;
3. embedding service + unit tests;
4. schemas + route + API tests;
5. backfill + seed;
6. frontend;
7. evaluation and performance artifacts.

---

## Task summary

| Phase | Tasks | Status |
| --- | ---: | --- |
| 0 — Documentation | 7 | Complete |
| 1 — Provider readiness | 3 | Not started |
| 2 — Persistence | 4 | Not started |
| 3 — Embedding service | 10 | Not started |
| 4 — API contract | 6 | Not started |
| 5 — Backfill and demo data | 6 | Not started |
| 6 — Unit tests | 9 | Not started |
| 7 — API tests | 8 | Not started |
| 8 — Frontend | 8 | Not started |
| 9 — Regression | 6 | Not started |
| 10 — Manual evaluation | 8 | Not started |
| 11 — Performance | 8 | Not started |
| 12 — Final documentation | 7 | Not started |
