"""group_roster and two columns on groups: a group made from a saved tournament category page.

Additive: one new table and two nullable columns, nothing existing changes.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-21
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("groups") as batch:
        batch.add_column(sa.Column("roster_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("starts_on", sa.Date(), nullable=True))
    op.create_table(
        "group_roster",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("team", sa.Integer(), nullable=False),
        sa.Column("slot", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("club", sa.String(length=120), nullable=True),
        sa.Column("rating", sa.Float(), nullable=True),
        sa.Column("seed", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=60), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_group_roster_group_id", "group_roster", ["group_id"])


def downgrade() -> None:
    op.drop_index("ix_group_roster_group_id", table_name="group_roster")
    op.drop_table("group_roster")
    with op.batch_alter_table("groups") as batch:
        batch.drop_column("starts_on")
        batch.drop_column("roster_at")
