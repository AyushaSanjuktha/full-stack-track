"""add ticket embeddings

Revision ID: 9c4d2e6f8a10
Revises: 4f8a1b2c3d5e
Create Date: 2026-12-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "9c4d2e6f8a10"
down_revision: Union[str, Sequence[str], None] = "4f8a1b2c3d5e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the ticket embedding cache table."""
    op.create_table(
        "ticket_embeddings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "ticket_id",
            sa.Integer(),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("embedding", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "ticket_id",
            name="uq_ticket_embeddings_ticket_id",
        ),
    )
    op.create_index(
        "ix_ticket_embeddings_model",
        "ticket_embeddings",
        ["model"],
    )


def downgrade() -> None:
    """Drop the ticket embedding cache table."""
    op.drop_index(
        "ix_ticket_embeddings_model",
        table_name="ticket_embeddings",
    )
    op.drop_table("ticket_embeddings")
