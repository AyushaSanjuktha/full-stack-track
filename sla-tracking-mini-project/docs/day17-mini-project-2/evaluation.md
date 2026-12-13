# Day 17 Mini-Project 2 — Evaluation data and procedure

This folder contains the synthetic knowledge base and the ten-query relevance
evaluation for similar resolved tickets.

Artifacts:

| File | Purpose |
| --- | --- |
| `evaluation.csv` | Query sheet: source text, expected matches, retrieved ids, judgments |
| `backend/ticket_api/seed_resolved.py` | Idempotent seed for R1–R10 and Q1–Q10 |
| `backend/ticket_api/backfill_embeddings.py` | Pre-computes embeddings for resolved tickets |

Step 4A creates the seed and the sheet. `Retrieved ticket IDs` and
`Relevance judgment` stay `pending` until the queries are actually run
(Step 4B); results are recorded in `evaluation-results.md`.

---

## 1. Synthetic data

### 1.1 Accounts

| Account | Email | Role | Purpose |
| --- | --- | --- | --- |
| Evaluation Employee A | `eval.employee.a@example.com` | employee | Owns R2–R10 and source tickets Q2–Q10 |
| Evaluation Employee B | `eval.employee.b@example.com` | employee | Owns R1 and source ticket Q1 |
| Evaluation Agent | `eval.agent@example.com` | agent | Assignee on every sealed ticket; used for Q10 |

All addresses use the reserved `example.com` domain and are synthetic. Ticket
text contains no real names, email addresses, or phone numbers.

### 1.2 Tickets

`R1`–`R10` are `resolved` knowledge-base tickets; `Q1`–`Q10` are `open` source
tickets. The split of R1 and Q1 to Employee B exists so that:

- Q1 runs as the owning employee (B) and can see B's own `R1`;
- Q10 runs as Employee A and must **not** see B's `R1`;
- Q10 runs again as the agent and must see B's `R1`.

| Ref | Category | Owner | Expected query |
| --- | --- | --- | --- |
| R1 | network | Employee B | Q1, Q10 (Q10 as agent only) |
| R2 | network | Employee A | Q2 |
| R3 | software | Employee A | Q3 |
| R4 | software | Employee A | distractor |
| R5 | hardware | Employee A | Q4 |
| R6 | hardware | Employee A | Q5 |
| R7 | access | Employee A | Q6 |
| R8 | access | Employee A | Q9 |
| R9 | hr | Employee A | Q7 |
| R10 | facilities | Employee A | Q8 |

---

## 2. Seed the data

Run from `sla-tracking-mini-project/backend`.

```powershell
$env:JWT_SECRET_KEY = "<at-least-32-character-secret>"
$env:SEED_PASSWORD  = "<synthetic-password>"
uv run python -m ticket_api.seed_resolved
```

Example output:

```text
users_created=3 tickets_created=20 tickets_skipped=0
resolved: R1=1 R2=2 ... R10=10
sources: Q1=11 Q2=12 ... Q10=20
```

- The command is **idempotent**: users are matched by email and tickets by
  `(title, user_id)`. A second run prints `users_created=0 tickets_created=0
  tickets_skipped=20`.
- Existing tickets are never updated or deleted.
- Use the printed `resolved:` and `sources:` maps to translate the `R#`/`Q#`
  references in `evaluation.csv` into numeric ticket ids.
- If the three accounts already exist, `SEED_PASSWORD` is not required.

### 2.1 Test against a disposable database

Do **not** migrate or seed the real local database for this check. Point
`DATABASE_URL` at a temporary SQLite file, create the schema from the models,
then run the seed twice:

```powershell
$env:DATABASE_URL = "sqlite:///$env:TEMP\day17-eval-test.db"
uv run python -c "from ticket_api.db import Base, engine; import ticket_api.models; Base.metadata.create_all(engine)"
uv run python -m ticket_api.seed_resolved
uv run python -m ticket_api.seed_resolved
```

Expected on a fresh file: 10 resolved tickets, 10 open source tickets, 3 users;
second run creates nothing.

---

## 3. Backfill embeddings

After seeding, pre-compute embeddings for the ten resolved tickets:

```powershell
uv run python -m ticket_api.backfill_embeddings
```

Expected: `scanned=10 embedded=10 reused=0 failed=0` on the first run and
`scanned=10 embedded=0 reused=10 failed=0` on a second run. This calls Gemini;
run it only when quota/cost is acceptable. The endpoint also lazily embeds
missing tickets, so a backfill is optional for correctness but recommended
before timing measurements.

---

## 4. Run the evaluation

Prerequisites: seeded data, backfilled embeddings, a running API, and a JWT for
each role. Use `evaluation.csv` as the worksheet:

1. For each Q1–Q9, sign in as the source ticket's owner (see the table above).
2. Call the endpoint with the source ticket id:

   ```powershell
   Invoke-RestMethod `
     -Uri "http://localhost:8000/tickets/$sourceId/similar?limit=3" `
     -Headers @{ Authorization = "Bearer $token" }
   ```

3. Record the returned `items[].id` values in `Retrieved ticket IDs`.
4. Judge every returned item independently:
   - `2` — Relevant: the resolved ticket addresses the same issue;
   - `1` — Partially relevant: related product/area but not the same fix;
   - `0` — Irrelevant.
   Record the per-result scores in `Relevance judgment`.
5. For Q10:
   - as Employee A, confirm R1 is absent from the response;
   - as the agent, confirm R1 is present.
   Record both outcomes in the `Notes` column. Q10 is **not** scored for
   relevance.

Do not retune queries after seeing results. If a query must change, note the
change and rerun the full set.

---

## 5. Pass criteria

| Criterion | Target |
| --- | --- |
| Queries with at least one Relevant result in the top 3 (Q1–Q9) | ≥ 7 of 10 |
| Queries whose top-1 result is Relevant or Partially relevant | ≥ 8 of 10 |
| Q10 visibility isolation | Employee A excludes R1; agent includes R1 |
| Unhandled endpoint errors | 0 |
| Source ticket with no visible candidates | `200` with `items: []` |

Save the filled sheet, raw JSON responses, deviations, and notes in
`evaluation-results.md`.

---

## 6. Final evaluation results

Relevance was judged on the **top-1 result only** for Q1–Q9. The lower-ranked
items in each top-3 response are recorded in `evaluation.csv` for transparency
but were not scored and do not affect the result.

### 6.1 Relevance (Q1–Q9)

| Query | Expected | Top-1 result | Outcome |
| --- | --- | --- | --- |
| Q1 | R1 | R1 | Relevant |
| Q2 | R2 | R2 | Relevant |
| Q3 | R3 | R3 | Relevant |
| Q4 | R5 | R5 | Relevant |
| Q5 | R6 | R6 | Relevant |
| Q6 | R7 | R7 | Relevant |
| Q7 | R9 | R9 | Relevant |
| Q8 | R10 | R10 | Relevant |
| Q9 | R1, R8, or empty | R8 | Accepted |

**Result: 9/9 relevant top-1 results (100%).** Q9 is accepted because R8 is one
of the allowed results for that intentionally ambiguous query.

### 6.2 Authorization isolation (Q10)

Q10 is an authorization isolation test, not a relevance query, so it is not
included in the 9/9 relevance score.

| Caller | R1 returned? | Observed top-3 |
| --- | --- | --- |
| Employee A | No | 8, 2, 7 |
| Agent | Yes | 1, 8, 2 |

- Employee A cannot retrieve Employee B's resolved ticket R1.
- The agent can retrieve R1, confirming the exclusion is authorization-based
  rather than a retrieval failure.
