#!/usr/bin/env python
"""Print a read-only usage report for persisted Gemini triage suggestions.

The report reads only the ``ticket_ai_suggestions`` table with SELECT
statements and groups the rows by UTC date and model. It never writes to
the database, never changes the schema, never calls an external API, and
never reads prompts, ticket text, ticket IDs, user data, or secrets.

Run from ``sla-tracking-mini-project/backend``::

    uv run python scripts/observability_report.py \
        --database-url "sqlite:///./ticket_api/ticket_api.db"

    uv run python scripts/observability_report.py \
        --database-url "postgresql://user:pass@localhost:5432/tickets" \
        --input-price-per-1m-usd 0.10 \
        --output-price-per-1m-usd 0.40 \
        --price-source "provider price sheet" \
        --price-date "2026-12-14"

``DATABASE_URL`` is used when ``--database-url`` is omitted. SQLite files
must already exist; the report never creates a database. Cost is reported
as ``NOT CONFIGURED`` unless both token prices are explicitly supplied and
the matching token counts are present.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError

TABLE_NAME = "ticket_ai_suggestions"
MODEL_COLUMN_LIMIT = 24
REPORT_WIDTH = 78

_GROUP_QUERY = text(
    f"""
    SELECT
        date(created_at) AS usage_date,
        model AS model,
        COUNT(*) AS calls,
        SUM(prompt_tokens) AS prompt_tokens,
        SUM(completion_tokens) AS completion_tokens,
        SUM(total_tokens) AS total_tokens,
        AVG(latency_ms) AS avg_latency_ms,
        MIN(latency_ms) AS min_latency_ms,
        MAX(latency_ms) AS max_latency_ms,
        COUNT(prompt_tokens) AS prompt_token_rows,
        COUNT(completion_tokens) AS completion_token_rows,
        COUNT(total_tokens) AS total_token_rows
    FROM {TABLE_NAME}
    GROUP BY date(created_at), model
    ORDER BY 1, 2
    """
)

_LATENCY_QUERY = text(
    f"""
    SELECT
        date(created_at) AS usage_date,
        model AS model,
        latency_ms AS latency_ms
    FROM {TABLE_NAME}
    WHERE latency_ms IS NOT NULL
    ORDER BY 1, 2, 3
    """
)

_REDACT_CREDENTIALS = re.compile(
    r"(?P<prefix>[A-Za-z][A-Za-z0-9+.\-]*://[^:/@]+:)[^@]*@"
)
_REDACT_QUERY_SECRET = re.compile(r"(?i)(password=)[^&;]*")


class ReportError(Exception):
    """Raised for invalid report configuration (never for database data)."""


@dataclass
class UsageGroup:
    """Aggregated usage for one UTC date and model."""

    usage_date: str
    model: str
    calls: int
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    avg_latency_ms: float | None
    min_latency_ms: int | None
    max_latency_ms: int | None
    prompt_token_rows: int
    completion_token_rows: int
    total_token_rows: int
    latencies: list[int] = field(default_factory=list)

    @property
    def p50_latency_ms(self) -> float | None:
        return _percentile(self.latencies, 0.50)

    @property
    def p95_latency_ms(self) -> float | None:
        return _percentile(self.latencies, 0.95)

    @property
    def tokens_partial(self) -> bool:
        return (
            self.prompt_token_rows < self.calls
            or self.completion_token_rows < self.calls
            or self.total_token_rows < self.calls
        )


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only report of persisted Gemini triage usage "
            f"({TABLE_NAME}), grouped by UTC date and model."
        ),
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="SQLAlchemy database URL. Falls back to the DATABASE_URL env var.",
    )
    parser.add_argument(
        "--input-price-per-1m-usd",
        type=float,
        default=None,
        help="USD per 1M prompt tokens (both prices are required for cost).",
    )
    parser.add_argument(
        "--output-price-per-1m-usd",
        type=float,
        default=None,
        help="USD per 1M completion tokens (both prices are required for cost).",
    )
    parser.add_argument(
        "--price-source",
        default=None,
        help="Optional description of where the prices came from.",
    )
    parser.add_argument(
        "--price-date",
        default=None,
        help="Optional date the prices were published or checked.",
    )
    args = parser.parse_args(argv)
    for flag, value in (
        ("--input-price-per-1m-usd", args.input_price_per_1m_usd),
        ("--output-price-per-1m-usd", args.output_price_per_1m_usd),
    ):
        if value is not None and (math.isnan(value) or value < 0):
            parser.error(f"{flag} must be a non-negative number")
    return args


def _normalize_database_url(raw_url: str) -> str:
    """Normalize a URL for a synchronous engine and the installed drivers."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    if url.startswith("postgresql+psycopg2://"):
        url = "postgresql+psycopg://" + url[len("postgresql+psycopg2://") :]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    if url.startswith("sqlite+aiosqlite://"):
        url = "sqlite://" + url[len("sqlite+aiosqlite://") :]
    return url


def _redact_database_url(url: str) -> str:
    """Return the URL without credentials or query-string secrets."""
    redacted = _REDACT_CREDENTIALS.sub(r"\g<prefix>***@", url)
    return _REDACT_QUERY_SECRET.sub(r"\1***", redacted)


def _validate_sqlite_target(url: str) -> None:
    """Reject missing or in-memory SQLite targets before connecting."""
    database = make_url(url).database
    if not database or database == ":memory:":
        raise ReportError(
            "SQLite in-memory databases hold no persisted rows; "
            "use a file database instead."
        )
    path = Path(database).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    if path.is_dir():
        raise ReportError(f"SQLite path is a directory, not a file: {path}")
    if not path.exists():
        raise ReportError(
            f"SQLite database file not found: {path}\n"
            "The report never creates databases. Check --database-url "
            "(or DATABASE_URL) and run from the backend directory."
        )


def _create_report_engine(url: str) -> Engine:
    is_sqlite = make_url(url).get_backend_name() == "sqlite"
    if is_sqlite:
        _validate_sqlite_target(url)
    return create_engine(url, pool_pre_ping=not is_sqlite)


def _start_read_only_session(conn: Connection, is_sqlite: bool) -> None:
    """Make the current connection refuse writes, as a second safety net.

    The report only issues SELECT statements; these session settings make
    an accidental write fail instead of modifying data.
    """
    if is_sqlite:
        conn.execute(text("PRAGMA query_only = ON"))
    else:
        conn.execute(text("SET TRANSACTION READ ONLY"))


def _read_groups(conn: Connection) -> list[UsageGroup]:
    groups: list[UsageGroup] = []
    for row in conn.execute(_GROUP_QUERY).mappings():
        groups.append(
            UsageGroup(
                usage_date=_format_date(row["usage_date"]),
                model=str(row["model"]),
                calls=int(row["calls"]),
                prompt_tokens=_as_int(row["prompt_tokens"]),
                completion_tokens=_as_int(row["completion_tokens"]),
                total_tokens=_as_int(row["total_tokens"]),
                avg_latency_ms=_as_float(row["avg_latency_ms"]),
                min_latency_ms=_as_int(row["min_latency_ms"]),
                max_latency_ms=_as_int(row["max_latency_ms"]),
                prompt_token_rows=int(row["prompt_token_rows"]),
                completion_token_rows=int(row["completion_token_rows"]),
                total_token_rows=int(row["total_token_rows"]),
            )
        )
    return groups


def _read_latencies(conn: Connection) -> dict[tuple[str, str], list[int]]:
    latencies: dict[tuple[str, str], list[int]] = {}
    for row in conn.execute(_LATENCY_QUERY).mappings():
        key = (_format_date(row["usage_date"]), str(row["model"]))
        latencies.setdefault(key, []).append(int(row["latency_ms"]))
    return latencies


def _collect(engine: Engine) -> tuple[list[UsageGroup], bool]:
    """Return the grouped rows; the flag reports whether the table exists."""
    is_sqlite = engine.dialect.name == "sqlite"
    if not inspect(engine).has_table(TABLE_NAME):
        return [], False
    with engine.connect() as conn:
        _start_read_only_session(conn, is_sqlite)
        groups = _read_groups(conn)
        latencies = _read_latencies(conn) if groups else {}
    for group in groups:
        group.latencies = latencies.get(
            (group.usage_date, group.model), []
        )
    return groups, True


def _percentile(values: Sequence[int], fraction: float) -> float | None:
    """Percentile with linear interpolation between closest ranks."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * fraction
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return float(ordered[lower])
    weight = rank - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * weight


def _as_int(value: Any) -> int | None:
    return None if value is None else int(value)


def _as_float(value: Any) -> float | None:
    return None if value is None else float(value)


def _format_date(value: Any) -> str:
    if value is None:
        return "unknown"
    if hasattr(value, "isoformat"):
        return str(value.isoformat())[:10]
    return str(value)[:10]


def _format_int(value: int | None, partial: bool = False) -> str:
    if value is None:
        return "-"
    return f"{value:,}" + ("*" if partial else "")


def _format_float(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "-"
    return f"{value:,.{digits}f}"


def _format_cost(
    cost: float | None,
    *,
    configured: bool,
    partial: bool = False,
) -> str:
    if not configured or cost is None:
        return "NOT CONFIGURED"
    return f"${cost:,.6f}" + ("*" if partial else "")


def _compute_cost(
    prompt_tokens: int | None,
    completion_tokens: int | None,
    input_price: float | None,
    output_price: float | None,
) -> float | None:
    if input_price is None or output_price is None:
        return None
    if prompt_tokens is None or completion_tokens is None:
        return None
    return (
        prompt_tokens / 1_000_000 * input_price
        + completion_tokens / 1_000_000 * output_price
    )


def _shorten_model(model: str) -> tuple[str, bool]:
    if len(model) <= MODEL_COLUMN_LIMIT:
        return model, False
    return model[: MODEL_COLUMN_LIMIT - 3] + "...", True


def _render_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    widths = [
        max(len(header), *(len(row[index]) for row in rows))
        for index, header in enumerate(headers)
    ]
    numeric_columns = set(range(2, len(headers)))

    def render(cells: Sequence[str]) -> str:
        parts = [
            cell.rjust(width) if index in numeric_columns else cell.ljust(width)
            for index, (cell, width) in enumerate(zip(cells, widths, strict=True))
        ]
        return "  ".join(parts).rstrip()

    rule = "  ".join("-" * width for width in widths).rstrip()
    return [render(headers), rule, *(render(row) for row in rows)]


def _scope_lines() -> list[str]:
    return [
        "Scope:",
        "  * Counts only rows persisted in ticket_ai_suggestions, i.e.",
        "    successful Gemini triage suggestions from POST /tickets/suggest.",
        "  * Excluded: fallback responses, failed or retried attempts, and",
        "    chat, agent, streaming, and embedding calls. Those operations do",
        "    not write usage rows to this table.",
        "  * No prompts, ticket text, ticket IDs, user data, or secrets are",
        "    read or printed.",
    ]


def _note_lines(
    *,
    prices_configured: bool,
    input_price: float | None,
    output_price: float | None,
    price_source: str | None,
    price_date: str | None,
    model_truncated: bool,
) -> list[str]:
    notes = [
        "Notes:",
        "  * p50/p95 use linear interpolation between closest ranks.",
        "  * latency_ms covers client setup, retries, and retry backoff, so it",
        "    is end-to-end triage latency, not pure provider latency.",
    ]
    if prices_configured:
        notes.append(
            f"  * Cost uses the supplied prices: ${input_price:g} per 1M prompt"
            f" tokens and ${output_price:g} per 1M completion tokens."
        )
        notes.append(
            f"    Source: {price_source or 'not supplied'}."
            f" Dated: {price_date or 'not supplied'}."
        )
    else:
        missing = [
            flag
            for flag, value in (
                ("--input-price-per-1m-usd", input_price),
                ("--output-price-per-1m-usd", output_price),
            )
            if value is None
        ]
        notes.append(
            "  * Cost: NOT CONFIGURED. This script assumes no pricing and makes"
        )
        notes.append(
            "    no external calls. Supply both --input-price-per-1m-usd and"
        )
        notes.append("    --output-price-per-1m-usd to calculate it.")
        if missing:
            notes.append(f"    Missing: {', '.join(missing)}.")
    notes.append(
        "  * A trailing '*' marks token or cost totals that exclude rows with"
    )
    notes.append("    NULL token values.")
    if model_truncated:
        notes.append(
            f"  * Model names longer than {MODEL_COLUMN_LIMIT} characters are"
            " truncated in the table."
        )
    return notes


def _render_report(
    *,
    groups: Sequence[UsageGroup],
    table_exists: bool,
    database_display: str,
    input_price: float | None,
    output_price: float | None,
    price_source: str | None,
    price_date: str | None,
) -> str:
    prices_configured = input_price is not None and output_price is not None
    lines = [
        "=" * REPORT_WIDTH,
        "Gemini triage usage report (read-only)",
        "=" * REPORT_WIDTH,
        f"Database: {database_display}",
        f"Table:    {TABLE_NAME}",
        "Grouping: UTC date (created_at is stored as naive UTC) + model",
        "",
        *_scope_lines(),
    ]

    if not table_exists:
        lines.extend(
            [
                "",
                f"Table {TABLE_NAME} was not found.",
                "Apply the backend migrations and retry.",
            ]
        )
        return "\n".join(lines)

    if not groups:
        lines.extend(
            [
                "",
                f"No rows found in {TABLE_NAME} (empty table or no data yet).",
                "",
                *_note_lines(
                    prices_configured=prices_configured,
                    input_price=input_price,
                    output_price=output_price,
                    price_source=price_source,
                    price_date=price_date,
                    model_truncated=False,
                ),
            ]
        )
        return "\n".join(lines)

    headers = [
        "Date (UTC)",
        "Model",
        "Suggestions",
        "Prompt",
        "Completion",
        "Total",
        "Avg ms",
        "Min",
        "Max",
        "p50 ms",
        "p95 ms",
        "Cost (USD)",
    ]
    rows: list[list[str]] = []
    model_truncated = False
    total_cost = 0.0
    cost_groups_known = 0
    cost_partial = False

    for group in groups:
        model_cell, truncated = _shorten_model(group.model)
        model_truncated = model_truncated or truncated
        cost = _compute_cost(
            group.prompt_tokens,
            group.completion_tokens,
            input_price,
            output_price,
        )
        if cost is not None:
            total_cost += cost
            cost_groups_known += 1
        if group.tokens_partial:
            cost_partial = True
        rows.append(
            [
                group.usage_date,
                model_cell,
                f"{group.calls:,}",
                _format_int(group.prompt_tokens, group.tokens_partial),
                _format_int(group.completion_tokens, group.tokens_partial),
                _format_int(group.total_tokens, group.tokens_partial),
                _format_float(group.avg_latency_ms),
                _format_int(group.min_latency_ms),
                _format_int(group.max_latency_ms),
                _format_float(group.p50_latency_ms),
                _format_float(group.p95_latency_ms),
                _format_cost(
                    cost,
                    configured=prices_configured,
                    partial=group.tokens_partial,
                ),
            ]
        )

    all_latencies = [value for group in groups for value in group.latencies]
    sum_latencies = sum(all_latencies)
    total_calls = sum(group.calls for group in groups)
    total_prompt = _sum_optional(group.prompt_tokens for group in groups)
    total_completion = _sum_optional(
        group.completion_tokens for group in groups
    )
    total_tokens = _sum_optional(group.total_tokens for group in groups)
    tokens_partial = any(group.tokens_partial for group in groups)
    total_avg = sum_latencies / len(all_latencies) if all_latencies else None
    total_min = min(all_latencies) if all_latencies else None
    total_max = max(all_latencies) if all_latencies else None
    total_percentiles_known = bool(all_latencies)

    rows.append(
        [
            "TOTAL",
            f"{len(groups)} group(s)",
            f"{total_calls:,}",
            _format_int(total_prompt, tokens_partial),
            _format_int(total_completion, tokens_partial),
            _format_int(total_tokens, tokens_partial),
            _format_float(total_avg),
            _format_int(total_min),
            _format_int(total_max),
            _format_float(_percentile(all_latencies, 0.50)),
            _format_float(_percentile(all_latencies, 0.95)),
            _format_cost(
                total_cost if cost_groups_known else None,
                configured=prices_configured,
                partial=cost_partial
                or (
                    prices_configured
                    and cost_groups_known < len(groups)
                ),
            ),
        ]
    )

    lines.extend(
        [
            "",
            f"Rows: {total_calls:,} successful suggestion(s) across "
            f"{len(groups)} day/model group(s).",
            "",
            *_render_table(headers, rows),
        ]
    )
    if not total_percentiles_known:
        lines.append("")
        lines.append("Latency percentiles are unavailable (no latency values).")
    lines.extend(
        [
            "",
            *_note_lines(
                prices_configured=prices_configured,
                input_price=input_price,
                output_price=output_price,
                price_source=price_source,
                price_date=price_date,
                model_truncated=model_truncated,
            ),
        ]
    )
    return "\n".join(lines)


def _sum_optional(values: Iterable[int | None]) -> int | None:
    present = [value for value in values if value is not None]
    return sum(present) if present else None


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    raw_url = (args.database_url or os.getenv("DATABASE_URL") or "").strip()
    if not raw_url:
        print(
            "error: no database URL. Pass --database-url or set DATABASE_URL.",
            file=sys.stderr,
        )
        print(
            'example: --database-url "sqlite:///./ticket_api/ticket_api.db"',
            file=sys.stderr,
        )
        return 2

    input_price = args.input_price_per_1m_usd
    output_price = args.output_price_per_1m_usd
    if (input_price is None) != (output_price is None):
        print(
            "warning: cost not calculated; both --input-price-per-1m-usd and "
            "--output-price-per-1m-usd are required.",
            file=sys.stderr,
        )

    try:
        normalized_url = _normalize_database_url(raw_url)
        engine = _create_report_engine(normalized_url)
    except (ArgumentError, ReportError, ValueError) as exc:
        print(
            f"error: {_redact_database_url(str(exc))}",
            file=sys.stderr,
        )
        return 2
    except Exception as exc:  # driver import/engine errors, no secrets added
        print(
            "error: could not create database engine: "
            f"{_redact_database_url(str(exc))}",
            file=sys.stderr,
        )
        return 2

    try:
        groups, table_exists = _collect(engine)
    except SQLAlchemyError as exc:
        print(
            "error: could not read "
            f"{TABLE_NAME}: {_redact_database_url(str(exc))}",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()

    print(
        _render_report(
            groups=groups,
            table_exists=table_exists,
            database_display=_redact_database_url(normalized_url),
            input_price=input_price,
            output_price=output_price,
            price_source=args.price_source,
            price_date=args.price_date,
        )
    )
    return 0 if table_exists else 1


if __name__ == "__main__":
    raise SystemExit(main())
