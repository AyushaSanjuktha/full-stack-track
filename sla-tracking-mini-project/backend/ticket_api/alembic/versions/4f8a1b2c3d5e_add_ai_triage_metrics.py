"""add AI triage token usage and latency

Revision ID: 4f8a1b2c3d5e
Revises: 3e7f9a1b2c4d
Create Date: 2026-12-09
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "4f8a1b2c3d5e"
down_revision: Union[str, Sequence[str], None] = "3e7f9a1b2c4d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add token usage, latency, and prompt version to the suggestion log."""
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")

    with op.batch_alter_table("ticket_ai_suggestions") as batch_op:
        batch_op.add_column(
            sa.Column("prompt_tokens", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("completion_tokens", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("total_tokens", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("latency_ms", sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "prompt_version",
                sa.String(length=50),
                nullable=False,
                server_default="unknown",
            )
        )


def downgrade() -> None:
    """Remove token usage, latency, and prompt version fields."""
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")

    with op.batch_alter_table("ticket_ai_suggestions") as batch_op:
        batch_op.drop_column("prompt_version")
        batch_op.drop_column("latency_ms")
        batch_op.drop_column("total_tokens")
        batch_op.drop_column("completion_tokens")
        batch_op.drop_column("prompt_tokens")
