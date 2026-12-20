"""matches.dedupe_key: a player without a member number is in it by KNLTB profile id, not by name.

The match history page of profiel.knltb.nl shows no member numbers, so its players were in the key by
name, and two players of one name could be taken for one. From now on such a player is in it by profile
id ("pid:<id>"). This rewrites the keys of stored matches with a player who has a profile id and no
member number. A key is only rewritten when it is exactly what the old rule gives from the stored
match (a player renamed since keeps the old key) and when the new key is not taken.

Data only, no schema change. Downgrade puts the keys back.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

players = sa.table("players", sa.column("id", sa.Integer), sa.column("member_no", sa.String),
                   sa.column("profile_id", sa.String), sa.column("name", sa.String))
matches = sa.table("matches", sa.column("id", sa.Integer), sa.column("dedupe_key", sa.String),
                   sa.column("date", sa.Date), sa.column("sets", sa.JSON),
                   *(sa.column(c, sa.Integer) for c in ("team1_p1", "team1_p2", "team2_p1", "team2_p2")))


def by_name(p) -> str:
    return p.member_no or "name:" + p.name.lower()


def by_profile(p) -> str:
    return p.member_no or (f"pid:{p.profile_id}" if p.profile_id else "name:" + p.name.lower())


def key(date, team1: list[str], team2: list[str], sets: list) -> str:
    """importer.dedupe_key as it is at this revision."""
    t1, t2 = tuple(sorted(team1)), tuple(sorted(team2))
    sets = [tuple(s) for s in sets or []]
    if t2 < t1:
        t1, t2 = t2, t1
        sets = [(b, a) for a, b in sets]
    score = " ".join(f"{a}-{b}" for a, b in sets) or "wo"
    return f"{date.isoformat()}|{'+'.join(t1)}|{'+'.join(t2)}|{score}"


def rekey(old, new) -> None:
    bind = op.get_bind()
    people = {p.id: p for p in bind.execute(sa.select(players)).all()}
    changing = {i for i, p in people.items() if not p.member_no and p.profile_id}
    if not changing:
        return
    taken = set(bind.execute(sa.select(matches.c.dedupe_key)).scalars())
    for m in bind.execute(sa.select(matches)).all():
        ids = [m.team1_p1, m.team1_p2, m.team2_p1, m.team2_p2]
        if not changing & set(ids):
            continue
        four = [people[i] for i in ids]
        before = key(m.date, [old(p) for p in four[:2]], [old(p) for p in four[2:]], m.sets)
        after = key(m.date, [new(p) for p in four[:2]], [new(p) for p in four[2:]], m.sets)
        if m.dedupe_key != before or after == before or after in taken:
            continue
        bind.execute(sa.update(matches).where(matches.c.id == m.id).values(dedupe_key=after))
        taken.discard(before)
        taken.add(after)


def upgrade() -> None:
    rekey(by_name, by_profile)


def downgrade() -> None:
    rekey(by_profile, by_name)
