"""Initial schema: exactly what `Base.metadata.create_all` made before Alembic.

Revision ID: 0001
Revises:
Create Date: 2026-11-16
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "players",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("profile_guid", sa.String(36), unique=True),
        sa.Column("member_no", sa.String(20), unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("gender", sa.String(1)),
        sa.Column("notes", sa.Text()),
        sa.Column("level", sa.Integer()),
        sa.Column("next_level", sa.Integer()),
        sa.Column("next_level_from", sa.String(20)),
        sa.Column("current_rating", sa.Float()),
        sa.Column("header_seen_at", sa.DateTime()),
    )
    op.create_table(
        "matches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_match_id", sa.String(64), unique=True),
        sa.Column("dedupe_key", sa.String(200), nullable=False, unique=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("season", sa.String(40), nullable=False),
        sa.Column("event_name", sa.String(300), nullable=False),
        sa.Column("draw", sa.String(300)),
        sa.Column("round", sa.String(100)),
        sa.Column("match_code", sa.String(40)),
        sa.Column("event_type", sa.String(20)),
        sa.Column("location", sa.String(300)),
        sa.Column("duration_min", sa.Integer()),
        sa.Column("score_text", sa.String(60), nullable=False),
        sa.Column("sets", sa.JSON(), nullable=False),
        sa.Column("team1_p1", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("team1_p2", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("team2_p1", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("team2_p2", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("team1_p1_rating", sa.Float()),
        sa.Column("team1_p2_rating", sa.Float()),
        sa.Column("team2_p1_rating", sa.Float()),
        sa.Column("team2_p2_rating", sa.Float()),
        sa.Column("team1_name", sa.String(200)),
        sa.Column("team2_name", sa.String(200)),
        sa.Column("winner", sa.Integer()),
        sa.Column("reported_change", sa.Float()),
        sa.Column("walkover", sa.Boolean(), nullable=False),
        sa.Column("source_order", sa.Integer()),
    )
    op.create_index("ix_matches_date", "matches", ["date"])
    op.create_index("ix_matches_season", "matches", ["season"])
    op.create_table(
        "player_match_order",
        sa.Column("player_id", sa.Integer(), sa.ForeignKey("players.id"), primary_key=True),
        sa.Column("match_id", sa.Integer(), sa.ForeignKey("matches.id"), primary_key=True),
        sa.Column("source_order", sa.Integer(), nullable=False),
    )
    op.create_table(
        "player_seasons",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("player_id", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("season", sa.String(40), nullable=False),
        sa.Column("snapshot_guid", sa.String(36)),
        sa.Column("start_rating", sa.Float()),
        sa.Column("end_rating", sa.Float()),
        sa.Column("n_matches", sa.Integer()),
        sa.Column("level", sa.Integer()),
        sa.Column("next_level", sa.Integer()),
        sa.UniqueConstraint("player_id", "season"),
    )
    op.create_table(
        "imports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("filename", sa.String(300), nullable=False),
        sa.Column("imported_at", sa.DateTime(), nullable=False),
        sa.Column("owner_player_id", sa.Integer(), sa.ForeignKey("players.id")),
        sa.Column("season", sa.String(40)),
        sa.Column("n_matches", sa.Integer(), nullable=False),
        sa.Column("n_new", sa.Integer(), nullable=False),
        sa.Column("validation_report", sa.JSON()),
    )
    op.create_table(
        "match_annotations",
        sa.Column("match_id", sa.Integer(), sa.ForeignKey("matches.id"), primary_key=True),
        sa.Column("player_id", sa.Integer(), sa.ForeignKey("players.id"), primary_key=True),
        sa.Column("side", sa.String(1)),
        sa.Column("note", sa.Text()),
        sa.Column("exclude", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "settings",
        sa.Column("key", sa.String(60), primary_key=True),
        sa.Column("value", sa.Text()),
    )
    op.create_table(
        "level_boundaries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("max_rating", sa.Float(), nullable=False),
        sa.UniqueConstraint("year", "level"),
    )


def downgrade() -> None:
    for table in ("level_boundaries", "settings", "match_annotations", "imports",
                  "player_seasons", "player_match_order", "matches", "players"):
        op.drop_table(table)
