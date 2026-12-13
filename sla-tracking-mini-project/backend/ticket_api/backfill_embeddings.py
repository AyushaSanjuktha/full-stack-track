"""Idempotent embedding backfill for resolved tickets.

Run from ``sla-tracking-mini-project/backend``::

    uv run python -m ticket_api.backfill_embeddings

Only aggregate counts are printed; ticket text, PII, vectors, and API keys are
never written to the console.
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ticket_api import llm
from ticket_api.db import SessionLocal
from ticket_api.embeddings import ensure_embedding
from ticket_api.models import Ticket
from ticket_api.schemas import TicketStatus


DEFAULT_BATCH_SIZE = 50


@dataclass
class BackfillStats:
    """Aggregate results of a backfill run."""

    scanned: int = 0
    embedded: int = 0
    reused: int = 0
    failed: int = 0


def backfill_resolved_embeddings(
    session: Session,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> BackfillStats:
    """Embed every resolved ticket, reusing valid cached rows."""
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")

    tickets = list(
        session.scalars(
            select(Ticket)
            .where(Ticket.status == TicketStatus.RESOLVED.value)
            .order_by(Ticket.id)
        )
    )
    stats = BackfillStats()

    for start in range(0, len(tickets), batch_size):
        batch = tickets[start : start + batch_size]

        for ticket in batch:
            stats.scanned += 1

            try:
                result = ensure_embedding(session, ticket)
            except llm.LLMConfigError:
                session.rollback()
                raise
            except (llm.LLMError, ValueError):
                stats.failed += 1
            else:
                if result.reused:
                    stats.reused += 1
                else:
                    stats.embedded += 1

        session.commit()

    return stats


def main(argv: Sequence[str] | None = None) -> int:
    """Run the backfill and return a process exit code."""
    parser = argparse.ArgumentParser(
        description="Backfill embeddings for resolved tickets.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help="number of tickets committed per batch",
    )
    args = parser.parse_args(argv)

    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")

    with SessionLocal() as session:
        try:
            stats = backfill_resolved_embeddings(
                session,
                batch_size=args.batch_size,
            )
        except llm.LLMConfigError as exc:
            print(f"Backfill aborted: {exc}", file=sys.stderr)
            return 2

    print(
        "scanned={scanned} embedded={embedded} reused={reused} "
        "failed={failed}".format(
            scanned=stats.scanned,
            embedded=stats.embedded,
            reused=stats.reused,
            failed=stats.failed,
        )
    )
    return 0 if stats.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
