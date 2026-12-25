"""One column on matches: when a match came in, or got its result or rating (UTC), for "What's new".

Additive: a nullable column, nothing existing changes. It stays empty for the matches that are already
stored: when those came in was never written down.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-25
"""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("matches") as batch:
        batch.add_column(sa.Column("news_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("matches") as batch:
        batch.drop_column("news_at")
