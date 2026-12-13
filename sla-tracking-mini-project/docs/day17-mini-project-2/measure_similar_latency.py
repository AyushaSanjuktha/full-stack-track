"""Reproducible latency measurement for ``GET /tickets/{id}/similar``.

This script measures end-to-end HTTP latency only; login and server startup are
excluded. Tokens are read from arguments or environment variables so no
credentials are stored in the repository.

Usage (PowerShell)::

    $env:SIMILAR_TOKEN_A = "<employee-a-jwt>"
    $env:SIMILAR_TOKEN_B = "<employee-b-jwt>"
    uv run python docs/day17-mini-project-2/measure_similar_latency.py `
        --base-url http://127.0.0.1:8000 `
        --cold `
        --out docs/day17-mini-project-2/performance.csv

The ten query source-ticket ids and the owning role come from the synthetic
seed (``ticket_api/seed_resolved.py``). Map them to your database ids first if
they differ.

``--cold`` performs one request per query before the warm-up round and marks
those rows ``cold_cache=True``. It is meaningful only when the source tickets
have no cached embeddings yet (for example, after backfilling only resolved
tickets). Without ``--cold`` the script runs the warm-up round and then the
measured warm repetitions.

Columns: ``query_id, ticket_id, attempt, status_code, latency_ms,
result_count, cold_cache, retrieved_ids, similarities``.

The p95 value uses the nearest-rank method: sort ascending and take index
``ceil(0.95 * n) - 1``.
"""

import argparse
import csv
import math
import os
import statistics
import time
from pathlib import Path

import httpx

# Source ticket ids from the synthetic seed and the role that may read them.
QUERIES = {
    "Q1": (11, "B"),
    "Q2": (12, "A"),
    "Q3": (13, "A"),
    "Q4": (14, "A"),
    "Q5": (15, "A"),
    "Q6": (16, "A"),
    "Q7": (17, "A"),
    "Q8": (18, "A"),
    "Q9": (19, "A"),
    "Q10": (20, "A"),
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-url",
        default=os.getenv("SIMILAR_BASE_URL", "http://127.0.0.1:8000"),
        help="API base URL (default: SIMILAR_BASE_URL or localhost:8000)",
    )
    parser.add_argument(
        "--token-a",
        default=os.getenv("SIMILAR_TOKEN_A"),
        help="Employee A JWT (default: SIMILAR_TOKEN_A)",
    )
    parser.add_argument(
        "--token-b",
        default=os.getenv("SIMILAR_TOKEN_B"),
        help="Employee B JWT (default: SIMILAR_TOKEN_B)",
    )
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument(
        "--cold",
        action="store_true",
        help="measure one cold request per query before the warm-up round",
    )
    parser.add_argument(
        "--out",
        default=str(Path(__file__).with_name("performance.csv")),
    )
    return parser.parse_args()


def nearest_rank(values: list[float], percent: float) -> float:
    ordered = sorted(values)
    index = math.ceil(percent * len(ordered)) - 1
    return ordered[max(0, min(index, len(ordered) - 1))]


def summarize(values: list[float]) -> dict[str, float]:
    return {
        "count": len(values),
        "min": round(min(values), 2),
        "max": round(max(values), 2),
        "mean": round(statistics.fmean(values), 2),
        "median": round(nearest_rank(values, 0.50), 2),
        "p95": round(nearest_rank(values, 0.95), 2),
    }


def request_once(
    client: httpx.Client,
    token: str,
    ticket_id: int,
    limit: int,
) -> dict:
    started = time.perf_counter()
    response = client.get(
        f"{client.base_url}/tickets/{ticket_id}/similar",
        params={"limit": limit},
        headers={"Authorization": f"Bearer {token}"},
    )
    latency_ms = round((time.perf_counter() - started) * 1000, 2)

    try:
        body = response.json()
    except ValueError:
        body = {}

    items = body.get("items", []) if isinstance(body, dict) else []
    return {
        "status_code": response.status_code,
        "latency_ms": latency_ms,
        "result_count": len(items),
        "retrieved_ids": [item.get("id") for item in items],
        "similarities": [item.get("similarity") for item in items],
    }


def to_row(
    query_id: str,
    ticket_id: int,
    attempt: int,
    result: dict,
    *,
    cold: bool,
) -> dict:
    return {
        "query_id": query_id,
        "ticket_id": ticket_id,
        "attempt": attempt,
        "status_code": result["status_code"],
        "latency_ms": result["latency_ms"],
        "result_count": result["result_count"],
        "cold_cache": cold,
        "retrieved_ids": " ".join(str(v) for v in result["retrieved_ids"]),
        "similarities": " ".join(str(v) for v in result["similarities"]),
    }


def main() -> None:
    args = parse_args()

    if not args.token_a or not args.token_b:
        raise SystemExit("Provide --token-a/--token-b or SIMILAR_TOKEN_A/B.")

    tokens = {"A": args.token_a, "B": args.token_b}
    rows: list[dict] = []

    with httpx.Client(base_url=args.base_url, timeout=120.0) as client:
        if args.cold:
            for query_id, (ticket_id, role) in QUERIES.items():
                result = request_once(client, tokens[role], ticket_id, args.limit)
                rows.append(
                    to_row(query_id, ticket_id, 0, result, cold=True)
                )

        # Warm-up round, discarded.
        for ticket_id, role in QUERIES.values():
            request_once(client, tokens[role], ticket_id, args.limit)

        for attempt in range(1, args.repetitions + 1):
            for query_id, (ticket_id, role) in QUERIES.items():
                result = request_once(
                    client, tokens[role], ticket_id, args.limit
                )
                rows.append(
                    to_row(query_id, ticket_id, attempt, result, cold=False)
                )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    warm = [row for row in rows if not row["cold_cache"]]
    cold = [row for row in rows if row["cold_cache"]]
    warm_latencies = [row["latency_ms"] for row in warm]

    print(f"wrote {len(rows)} rows to {out_path}")
    if cold:
        print(
            "cold_summary="
            f"{summarize([row['latency_ms'] for row in cold])}"
        )
    print(f"warm_summary={summarize(warm_latencies)}")
    print(
        "warm_successes="
        f"{sum(1 for row in warm if row['status_code'] == 200)} "
        "warm_failures="
        f"{sum(1 for row in warm if row['status_code'] != 200)}"
    )


if __name__ == "__main__":
    main()
