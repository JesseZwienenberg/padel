"""matches.date_inferred: the page showed no date; the date of another match of the event was used.

Additive: one nullable column. NULL = imported before this existed (the date was on the page).

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-21
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("matches") as batch:
        batch.add_column(sa.Column("date_inferred", sa.Boolean(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("matches") as batch:
        batch.drop_column("date_inferred")
