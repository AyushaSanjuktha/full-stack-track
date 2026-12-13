"""add AI suggested reply to ticket suggestion log

Revision ID: 3e7f9a1b2c4d
Revises: 8c3d5e6f7a02
Create Date: 2026-12-09
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "3e7f9a1b2c4d"
down_revision: Union[str, Sequence[str], None] = "8c3d5e6f7a02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add suggested, final, and acceptance fields for the AI reply."""
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")

    with op.batch_alter_table("ticket_ai_suggestions") as batch_op:
        batch_op.add_column(
            sa.Column(
                "suggested_reply",
                sa.Text(),
                nullable=False,
                server_default="",
            )
        )
        batch_op.add_column(
            sa.Column("final_reply", sa.Text(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("reply_accepted", sa.Boolean(), nullable=True)
        )


def downgrade() -> None:
    """Remove the AI reply fields from the suggestion log."""
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")

    with op.batch_alter_table("ticket_ai_suggestions") as batch_op:
        batch_op.drop_column("reply_accepted")
        batch_op.drop_column("final_reply")
        batch_op.drop_column("suggested_reply")
