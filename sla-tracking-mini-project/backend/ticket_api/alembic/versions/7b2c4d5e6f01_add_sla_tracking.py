"""add SLA tracking timestamps and status/due index

Revision ID: 7b2c4d5e6f01
Revises: f9a0bcd2132c
Create Date: 2026-12-08

Backfilled created_at values are approximate. The old schema did not store
ticket creation times, so existing tickets receive the migration timestamp as
their creation time and their due_at is derived from that value.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from ticket_api.sla import SLA_HOURS, calculate_due_at, to_naive_utc, utc_now


# revision identifiers, used by Alembic.
revision: str = "7b2c4d5e6f01"
down_revision: Union[str, Sequence[str], None] = "f9a0bcd2132c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add, backfill, and enforce the SLA timestamp columns."""
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
    migration_timestamp = to_naive_utc(utc_now())

    with op.batch_alter_table("tickets") as batch_op:
        batch_op.add_column(
            sa.Column("created_at", sa.DateTime(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("due_at", sa.DateTime(), nullable=True)
        )

    rows = connection.execute(
        sa.text("SELECT id, priority FROM tickets")
    ).fetchall()

    for ticket_id, priority in rows:
        supported_priority = priority if priority in SLA_HOURS else "medium"
        due_at = to_naive_utc(
            calculate_due_at(migration_timestamp, supported_priority)
        )
        connection.execute(
            sa.text(
                "UPDATE tickets "
                "SET created_at = :created_at, due_at = :due_at "
                "WHERE id = :ticket_id"
            ),
            {
                "created_at": migration_timestamp,
                "due_at": due_at,
                "ticket_id": ticket_id,
            },
        )

    with op.batch_alter_table("tickets") as batch_op:
        batch_op.alter_column(
            "created_at",
            existing_type=sa.DateTime(),
            nullable=False,
        )
        batch_op.alter_column(
            "due_at",
            existing_type=sa.DateTime(),
            nullable=False,
        )

    op.create_index(
        "ix_tickets_status_due_at",
        "tickets",
        ["status", "due_at"],
    )


def downgrade() -> None:
    """Remove the SLA index and timestamp columns."""
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")

    op.drop_index("ix_tickets_status_due_at", table_name="tickets")

    with op.batch_alter_table("tickets") as batch_op:
        batch_op.drop_column("due_at")
        batch_op.drop_column("created_at")
