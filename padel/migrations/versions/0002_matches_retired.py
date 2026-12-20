"""matches.retired: a team retired ("Opgave" on the page). NULL = imported before it was parsed.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-17
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("matches") as batch:
        batch.add_column(sa.Column("retired", sa.Boolean(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("matches") as batch:
        batch.drop_column("retired")
