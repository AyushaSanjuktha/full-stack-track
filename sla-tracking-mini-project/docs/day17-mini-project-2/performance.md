# Day 17 Mini-Project 2 — Phase 11 Performance Profiling

Formal latency evidence for `GET /tickets/{ticket_id}/similar`, split into a
cold path (source embedding missing) and a warm path (all embeddings cached).
Measurements were taken on 2026-12-13 against a disposable SQLite database.
Only values actually recorded in `performance.csv` are reported here.

---

## 1. Environment and setup

| Item | Value |
| --- | --- |
| Platform | Windows 11 (10.0.26300), local loopback |
| Python | 3.12.16 (via `uv`) |
| SQLite | 3.53.1 |
| Server | FastAPI + uvicorn, single worker, `127.0.0.1:8018` |
| Embedding model | `gemini-embedding-001` (defaults), 768 dimensions |
| Database | Disposable SQLite file outside the repository |
| Migrations | Full Alembic chain to `9c4d2e6f8a10` |
| Dataset | 3 synthetic users, R1–R10 resolved, Q1–Q10 open source tickets |

Setup sequence:

1. Created a fresh disposable database and applied `alembic upgrade head`.
2. Seeded the same synthetic dataset used in the relevance evaluation.
3. Backfilled the **ten resolved tickets only** (`scanned=10 embedded=10`).
4. Left the ten source tickets unembedded so each cold query performs exactly
   one real Gemini embedding call for its own source ticket.
5. Started the backend and issued Q1–Q10 with `limit=3`.

Embedding time was separated from total HTTP time by wrapping
`ticket_api.embeddings.embed_texts_async` in the temporary launcher and
timestamping every provider call. The application source was not modified. No
API keys, ticket text, or vectors were printed.

Timing method:

- `time.perf_counter()` around each HTTP GET, from request start to full JSON
  response.
- Login time and server startup are excluded; Q1–Q10 use pre-acquired tokens.
- Requests run sequentially; no concurrency, so samples are comparable.
- p95 uses the nearest-rank method: sort ascending, take
  `ceil(0.95 × n) − 1`. p50 uses the same method.

### Request counts

| Phase | Requests | Included in statistics |
| --- | ---: | --- |
| Cold (one per query, source not cached) | 10 | Yes, cold set |
| Warm-up round (discarded) | 10 | No |
| Warm measured (10 queries × 5 repetitions) | 50 | Yes, warm set |
| **Total measured** | **60** | — |

---

## 2. Cold path results

One request per query while the source ticket had no cached embedding. Total
latency includes one Gemini call plus query/visibility filtering, vector
decode, cosine scoring, and response serialization. "Other" is
`total − embedding`.

| Query | Source ticket | Total (ms) | Embedding (ms) | Other (ms) | Status | Top ids |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Q1 | 11 | 1701.64 | 1658.24 | 43.40 | 200 | 1 |
| Q2 | 12 | 735.20 | 698.01 | 37.19 | 200 | 2, 5, 6 |
| Q3 | 13 | 1142.79 | 1106.43 | 36.36 | 200 | 3, 4, 5 |
| Q4 | 14 | 1221.37 | 1188.13 | 33.24 | 200 | 5, 2, 8 |
| Q5 | 15 | 949.52 | 916.33 | 33.19 | 200 | 6, 10, 2 |
| Q6 | 16 | 602.02 | 567.93 | 34.09 | 200 | 7, 8, 10 |
| Q7 | 17 | 817.68 | 781.85 | 35.83 | 200 | 9, 7, 5 |
| Q8 | 18 | 569.44 | 543.67 | 25.77 | 200 | 10, 2, 5 |
| Q9 | 19 | 1047.66 | 1015.28 | 32.38 | 200 | 8, 7, 10 |
| Q10 | 20 | 1547.48 | 1517.20 | 30.28 | 200 | 8, 2, 7 |

| Cold statistic | Value |
| --- | ---: |
| Minimum (ms) | 569.44 |
| Maximum (ms) | 1701.64 |
| Mean (ms) | 1033.48 |
| Median / p50 (ms) | 949.52 |
| p95 (ms) | 1701.64 |
| Successful requests | 10 |
| Failed requests | 0 |

Every cold request made exactly one embedding call (batch size 1 for the
source ticket). Embedding generation accounted for roughly **95.5–97.5%** of
cold latency; the remaining **25.77–43.40 ms** covers SQLite reads, visibility
filtering, vector decoding, cosine scoring, and JSON serialization.

Two cold requests exceeded 1,500 ms (Q1 at 1701.64 ms and Q10 at 1547.48 ms)
because provider latency for that single embedding call was high. The cold
path is measured and reported separately; it is not part of the warm-path p95
target.

---

## 3. Warm path results

Fifty measured requests (10 queries × 5 sequential repetitions) after a
discarded warm-up round. All embeddings were cached before this phase.

| Query | n | Min (ms) | Median (ms) | Mean (ms) | Max (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Q1 | 5 | 8.70 | 9.10 | 9.22 | 9.79 |
| Q2 | 5 | 13.40 | 14.92 | 14.70 | 15.74 |
| Q3 | 5 | 14.35 | 15.05 | 15.33 | 16.93 |
| Q4 | 5 | 12.93 | 15.05 | 14.79 | 16.18 |
| Q5 | 5 | 13.23 | 15.26 | 14.87 | 16.26 |
| Q6 | 5 | 13.37 | 14.77 | 14.67 | 15.86 |
| Q7 | 5 | 14.27 | 14.68 | 14.69 | 15.32 |
| Q8 | 5 | 12.88 | 14.00 | 14.06 | 14.99 |
| Q9 | 5 | 12.70 | 14.15 | 14.87 | 18.91 |
| Q10 | 5 | 13.82 | 14.97 | 15.46 | 17.44 |

| Warm statistic | Value |
| --- | ---: |
| Minimum (ms) | 8.70 |
| Maximum (ms) | 18.91 |
| Mean (ms) | 14.27 |
| Median / p50 (ms) | 14.68 |
| p95 (ms) | 16.93 |
| Successful requests | 50 |
| Failed requests | 0 |

The returned ticket ids were identical in all 50 warm responses and matched
the cold-pass ids for every query. Similarity scores were also stable within
the run (for example Q5: `0.9173, 0.7983, 0.7935` on every repetition).

---

## 4. Cold vs warm comparison

| Metric | Cold | Warm |
| --- | ---: | ---: |
| Requests | 10 | 50 |
| Min (ms) | 569.44 | 8.70 |
| Mean (ms) | 1033.48 | 14.27 |
| Median / p50 (ms) | 949.52 | 14.68 |
| p95 (ms) | 1701.64 | 16.93 |
| Max (ms) | 1701.64 | 18.91 |
| Success / failure | 10 / 0 | 50 / 0 |
| Embedding calls | 10 | 0 |

Warm latency is roughly **1/60th** of the cold mean because the warm path
performs no provider calls. The cold numbers must not be blended into the
warm p95.

---

## 5. Cache verification

| Check | Result |
| --- | --- |
| Embedding rows after resolved backfill | 10 (R1–R10) |
| Embedding rows after cold pass | 20 (ten source embeddings added lazily) |
| Embedding rows after warm pass | 20 |
| Resolved rows unchanged before/after warm | Yes (`model`, `dimensions`, `content_hash`, `created_at`) |
| Source rows unchanged before/after warm | Yes |
| Embedding calls during 50 warm requests | **0** |
| Total embedding time during warm requests | 0 ms |
| Post-run backfill | `scanned=10 embedded=0 reused=10 failed=0` |
| IDs consistent across cold, warm-up, and 5 repetitions | Yes, all Q1–Q10 |

Cached embeddings were reused, not regenerated, and repeated warm queries
returned the same ordering.

---

## 6. Gemini and API errors

- All 10 cold embedding calls completed with status `ok`.
- All 70 HTTP requests (10 cold + 10 warm-up + 50 warm) returned `200`.
- No timeouts, retries, 5xx responses, or embedding-count mismatches were
  observed.
- Logins and server startup were outside the timed sections.

---

## 7. Target assessment

| Target | Measured | Result |
| --- | ---: | --- |
| Warm-path API p95 < 1,500 ms | **16.93 ms** | **PASS** |

The warm p95 is about **89× below** the 1,500 ms target. The cold-path p95
(1701.64 ms) exceeds the target on this run, which is expected for a request
that performs a live Gemini embedding call. It is reported separately and does
not change the warm-path result, consistent with the spec's cold-path
transparency requirement (NFR-2 and §10.2–10.3).

---

## 8. Limitations

- **Small dataset:** 20 tickets total. Employee A sees 9 resolved candidates;
  Employee B sees 1. The Python cosine/scoring cost is therefore tiny and this
  run does not prove the 1,000-ticket design target (NFR-6).
- **Local loopback:** no TLS, proxy, or WAN hop; server and client share the
  same machine.
- **Warm OS/DB caches:** warm measurements follow a cold pass and warm-up
  round, so SQLite pages are resident. This matches the definition of the warm
  path but is not a cold-disk measurement.
- **Cold scope:** the cold path measures one source-embedding call per query,
  with the ten resolved tickets already backfilled. A full historical cold
  backfill is explicitly out of scope for the p95 target and was not timed
  here.
- **Provider variability:** embeddings and similarity scores can vary slightly
  between independent runs. Within this run ordering was perfectly stable;
  scores differ marginally from the Step 4B run (for example Q3 top result
  `0.9279` there versus `0.9285` here), which does not change any ranking.
- **p50 method:** the median uses nearest-rank on 50 observed values (the 25th
  sorted sample) rather than an interpolated median.
- **Instrumentation overhead:** the cold embedding durations include a small
  JSONL append per provider call. The warm path made no instrumented calls, so
  its timings are unaffected.

---

## 9. Artifacts and reproduction

| File | Contents |
| --- | --- |
| `performance.csv` | 60 measured rows: 10 cold + 50 warm, with ids and scores |
| `measure_similar_latency.py` | Reproducible warm (and optional cold) measurement script |
| `performance.md` | This report |

Reproduction outline (after seeding and backfilling resolved tickets):

```powershell
$env:SIMILAR_BASE_URL = "http://127.0.0.1:8018"
$env:SIMILAR_TOKEN_A  = "<employee-a-jwt>"
$env:SIMILAR_TOKEN_B  = "<employee-b-jwt>"
uv run python docs/day17-mini-project-2/measure_similar_latency.py --cold
```

Tokens are supplied via arguments/environment; no credentials are stored in the
repository. Omit `--cold` for a warm-only run.
