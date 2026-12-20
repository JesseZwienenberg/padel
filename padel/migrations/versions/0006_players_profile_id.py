"""players.profile_id: the KNLTB profile id shown on the match history page (profiel.knltb.nl).

Additive: one nullable column with a unique constraint. NULL = not seen on a match history page yet.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-03
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("players") as batch:
        batch.add_column(sa.Column("profile_id", sa.String(length=20), nullable=True))
        batch.create_unique_constraint("uq_players_profile_id", ["profile_id"])


def downgrade() -> None:
    with op.batch_alter_table("players") as batch:
        batch.drop_constraint("uq_players_profile_id", type_="unique")
        batch.drop_column("profile_id")
