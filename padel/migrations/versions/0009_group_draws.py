"""One column on groups: the draws (Groep A, B, ...) of a tournament category, as JSON.

Additive: a nullable column, nothing existing changes.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-22
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("groups") as batch:
        batch.add_column(sa.Column("draws", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("groups") as batch:
        batch.drop_column("draws")
