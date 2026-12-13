# Day 17 Mini-Project 2 — Evaluation Results

Recorded results for the Step 4B retrieval evaluation and the Phase 11
performance profiling. Values are taken from `evaluation.csv` and
`performance.csv`; they are not re-derived or rounded beyond the recorded
precision.

---

## 1. Scope and setup

- Dataset: R1–R10 resolved tickets and Q1–Q10 open source tickets.
- Ownership: Employee B owns R1/Q1; Employee A owns R2–R10 and Q2–Q10; the agent
  is the assignee on all seeded tickets.
- Database: disposable SQLite file outside the repository, migrated with the
  full Alembic chain to `9c4d2e6f8a10` and seeded with `seed_resolved.py`.
- Retrieval: `GET /tickets/{ticket_id}/similar?limit=3` per query.
- Relevance judgments in Step 4B evaluate the **top-1 result only**. The
  remaining top-3 items are listed for transparency.
- Q10 is an authorization isolation test, not a relevance query.

---

## 2. Embedding backfill

First backfill run over the ten resolved tickets:

```text
scanned=10 embedded=10 reused=0 failed=0
```

All ten resolved tickets were embedded with `gemini-embedding-001` at 768
dimensions, with no failures. The retrieval run then reused those cached rows
rather than re-embedding the resolved tickets.

Phase 11 re-verified reuse after the latency run:

```text
scanned=10 embedded=0 reused=10 failed=0
```

---

## 3. Q1–Q9 retrieved top-3

IDs and cosine similarity scores as recorded in `evaluation.csv`.

| Query | Retrieved top-3 (id, score) | Top-1 expected | Top-1 relevant |
| --- | --- | --- | --- |
| Q1 | 1 (0.9204) | R1 | Yes |
| Q2 | 2 (0.9451); 5 (0.8159); 6 (0.8147) | R2 | Yes |
| Q3 | 3 (0.9279); 4 (0.7478); 5 (0.7349) | R3 | Yes |
| Q4 | 5 (0.9388); 2 (0.8013); 8 (0.7458) | R5 | Yes |
| Q5 | 6 (0.9179); 10 (0.7983); 2 (0.7935) | R6 | Yes |
| Q6 | 7 (0.9321); 8 (0.7719); 10 (0.7672) | R7 | Yes |
| Q7 | 9 (0.9298); 7 (0.7819); 5 (0.7494) | R9 | Yes |
| Q8 | 10 (0.9199); 2 (0.7720); 5 (0.7652) | R10 | Yes |
| Q9 | 8 (0.8030); 7 (0.7945); 10 (0.7568) | R1, R8, or empty | Accepted |

---

## 4. Relevance result

| Metric | Result |
| --- | --- |
| Queries with a relevant top-1 (Q1–Q9) | **9 / 9** |
| Relevance rate | **100%** |
| Failed relevance queries | 0 |

Q9 is accepted because R8 is one of the allowed results for that intentionally
ambiguous query; R1 and an empty result were also acceptable. Lower-ranked top-3
items were not scored.

---

## 5. Q10 authorization isolation

| Caller | R1 returned? | Top-3 (id, score) |
| --- | --- | --- |
| Employee A | No | 8 (0.8163); 2 (0.7858); 7 (0.7733) |
| Agent | Yes | 1 (0.8859); 8 (0.8163); 2 (0.7858) |

- Employee A cannot retrieve Employee B's resolved ticket R1.
- The agent can retrieve R1, so the exclusion is authorization-based rather than
  a retrieval failure.
- Q10 is not included in the 9/9 relevance score.

---

## 6. API success and error counts

| Measure | Result |
| --- | --- |
| Step 4B retrieval calls | 11 (Q1–Q9 plus Q10 as employee and as agent) |
| Calls returning results | 11 |
| Endpoint errors / unhandled failures | 0 |
| Visibility-isolation checks | 2 / 2 passed |

All Step 4B calls returned the results recorded above; no endpoint errors were
observed.

---

## 7. Disposable database safety and cleanup

- Step 4B and Phase 11 both used a disposable SQLite database created outside
  the repository and migrated with the full Alembic chain.
- The real local database `backend/ticket_api/ticket_api.db` was not migrated,
  seeded, or modified; it remained at 61,440 bytes with last-write
  `2026-12-12 23:54:19`.
- Temporary databases and the temporary measurement server were removed after
  the runs.
- No API keys, ticket text, or embedding vectors were written to logs or to the
  evidence files.

---

## 8. Phase 11 performance summary

Measured on 2026-12-13 against a disposable SQLite database, sequential requests,
`limit=3`, p95 by the nearest-rank method.

### 8.1 Cold path

| Statistic | Value |
| --- | ---: |
| Requests | 10 |
| Mean (ms) | 1033.48 |
| p95 (ms) | 1701.64 |
| Successful | 10 |
| Failed | 0 |

Each cold request performs one live Gemini embedding call for the source ticket,
which dominates the total latency.

### 8.2 Warm path

| Statistic | Value |
| --- | ---: |
| Requests | 50 |
| Mean (ms) | 14.27 |
| p95 (ms) | 16.93 |
| Successful | 50 |
| Failed | 0 |

### 8.3 Target assessment

| Target | Measured | Result |
| --- | ---: | --- |
| Warm-path API p95 < 1,500 ms | **16.93 ms** | **PASS** |

All 50 warm requests succeeded and made zero embedding calls. Returned ids were
identical across the cold pass, the discarded warm-up round, and all five warm
repetitions.

---

## 9. Artifacts

| File | Contents |
| --- | --- |
| `evaluation.csv` | Query sheet with Step 4B retrieved ids and scores |
| `evaluation.md` | Evaluation procedure, pass criteria, and final top-1 summary |
| `performance.csv` | 60 measured latency rows (10 cold, 50 warm) |
| `performance.md` | Full Phase 11 profiling report |
| `environment.md` | Verified runtime, library, and configuration details |
