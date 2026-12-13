"""add ticket category and AI suggestion logging

Revision ID: 8c3d5e6f7a02
Revises: 7b2c4d5e6f01
Create Date: 2026-12-09
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "8c3d5e6f7a02"
down_revision: Union[str, Sequence[str], None] = "7b2c4d5e6f01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the ticket category and the AI suggestion log table."""
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")

    with op.batch_alter_table("tickets") as batch_op:
        batch_op.add_column(
            sa.Column(
                "category",
                sa.String(length=20),
                nullable=False,
                server_default="other",
            )
        )

    op.create_table(
        "ticket_ai_suggestions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "ticket_id",
            sa.Integer(),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("suggested_category", sa.String(length=20), nullable=False),
        sa.Column("suggested_priority", sa.String(length=10), nullable=False),
        sa.Column("final_category", sa.String(length=20), nullable=True),
        sa.Column("final_priority", sa.String(length=10), nullable=True),
        sa.Column("category_accepted", sa.Boolean(), nullable=True),
        sa.Column("priority_accepted", sa.Boolean(), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_ticket_ai_suggestions_ticket_id",
        "ticket_ai_suggestions",
        ["ticket_id"],
    )
    op.create_index(
        "ix_ticket_ai_suggestions_user_id",
        "ticket_ai_suggestions",
        ["user_id"],
    )


def downgrade() -> None:
    """Remove the AI suggestion log table and the ticket category."""
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")

    op.drop_index(
        "ix_ticket_ai_suggestions_user_id",
        table_name="ticket_ai_suggestions",
    )
    op.drop_index(
        "ix_ticket_ai_suggestions_ticket_id",
        table_name="ticket_ai_suggestions",
    )
    op.drop_table("ticket_ai_suggestions")

    with op.batch_alter_table("tickets") as batch_op:
        batch_op.drop_column("category")
