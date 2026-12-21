"""Three columns on group_roster: what the browser script read of a registered player on MijnKNLTB.

Additive: three nullable columns, nothing existing changes. Rosters imported before stay as they were
(the columns are empty until the category page is read with the bookmark).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("group_roster") as batch:
        batch.add_column(sa.Column("profile_guid", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("member_no", sa.String(length=20), nullable=True))
        batch.add_column(sa.Column("played", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("group_roster") as batch:
        batch.drop_column("played")
        batch.drop_column("member_no")
        batch.drop_column("profile_guid")
