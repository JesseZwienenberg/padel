"""The Alembic migrations must produce exactly the schema the models describe.

Runs on SQLite always, and also on Postgres when TEST_POSTGRES_URL is set, e.g.
    set TEST_POSTGRES_URL=postgresql://user:pass@localhost:5432/padel_test
(use an empty scratch database: the test drops and recreates its tables).
"""
import copy
import os

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

from padel import db, importer
from padel.core import db as core_db

URLS = ["sqlite"]
if os.environ.get("TEST_POSTGRES_URL"):
    URLS.append("postgres")


@pytest.fixture(params=URLS)
def url(request, db_url):
    if request.param == "sqlite":
        yield db_url
        return
    pg = core_db.normalize_url(os.environ["TEST_POSTGRES_URL"])
    engine = create_engine(pg)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    db._engines.pop(pg, None)
    yield pg
    db._engines.pop(pg).dispose()


def schema_diff(engine) -> list:
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        return compare_metadata(ctx, db.Base.metadata)


def test_fresh_database_matches_models(url):
    engine = db.get_engine(url)
    assert schema_diff(engine) == []
    with engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() is not None


def test_upgrade_is_idempotent(url):
    engine = db.get_engine(url)
    core_db.upgrade(engine)
    core_db.upgrade(engine)
    assert schema_diff(engine) == []


def test_database_from_before_alembic_is_adopted(url):
    """A database made by the old `create_all` keeps its data and gets stamped."""
    engine = create_engine(url)
    # the old create_all made the baseline schema (0001) without an alembic_version table
    command.upgrade(core_db.alembic_config(engine), core_db.BASELINE_REVISION)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE alembic_version"))
        conn.execute(text("INSERT INTO settings (key, value) VALUES ('gender_constant', '0.25')"))
    assert "alembic_version" not in inspect(engine).get_table_names()
    engine.dispose()

    with db.session_scope(url) as s:
        assert db.get_gender_constants(s) == (0.25, 0.25, 0.25)
    engine = db.get_engine(url)
    assert "alembic_version" in inspect(engine).get_table_names()
    assert schema_diff(engine) == []


def test_downgrade_and_back(url):
    engine = db.get_engine(url)
    cfg = core_db.alembic_config(engine)
    command.downgrade(cfg, "base")
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    command.upgrade(cfg, "head")
    assert schema_diff(engine) == []


def test_import_works_on_migrated_database(url, page):
    with db.session_scope(url) as s:
        res = importer.import_page(s, copy.deepcopy(page), "daan.html")
        assert res.n_new == 62
    with db.session_scope(url) as s:
        assert len(db.load_matches_df(s)) == 62


def test_profile_id_migration_on_a_filled_database(url, page):
    """0006 adds players.profile_id to a database that already holds players and matches."""
    with db.session_scope(url) as s:
        importer.import_page(s, copy.deepcopy(page), "daan.html")
    engine = db.get_engine(url)
    cfg = core_db.alembic_config(engine)
    command.downgrade(cfg, "0005")
    command.upgrade(cfg, "head")
    assert schema_diff(engine) == []
    with db.session_scope(url) as s:
        assert len(db.load_matches_df(s)) == 62
        assert s.query(db.Player).filter(db.Player.profile_id.is_(None)).count() == len(db.load_players_df(s))



def test_profile_id_keys_migration(url, history_page):
    """0007: stored matches of a player without a member number are keyed by profile id instead of name.
    Down and up again is lossless; a match stored under a name the player no longer has is left alone."""
    from sqlalchemy import select

    def keys():         # by column: at revision 0006 the table lacks the columns added since
        with db.session_scope(url) as s:
            return {mid: key for mid, key in s.execute(select(db.Match.id, db.Match.dedupe_key))}

    with db.session_scope(url) as s:
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
    before = keys()
    assert any("pid:" in k for k in before.values())
    engine = db.get_engine(url)
    cfg = core_db.alembic_config(engine)

    command.downgrade(cfg, "0006")
    old = keys()
    assert not any("pid:" in k for k in old.values()) and any("name:" in k for k in old.values())
    command.upgrade(cfg, "head")
    assert schema_diff(engine) == [] and keys() == before
    with db.session_scope(url) as s:
        assert importer.import_page(s, copy.deepcopy(history_page), "olaf.html").n_new == 0

    command.downgrade(cfg, "0006")
    with db.session_scope(url) as s:
        player = s.execute(select(db.Player).where(db.Player.member_no.is_(None),
                                                   db.Player.profile_id.is_not(None))).scalars().first()
        player.name, pid = "Someone Renamed", player.id
        theirs = {mid for mid, *ids in s.execute(select(
            db.Match.id, db.Match.team1_p1, db.Match.team1_p2, db.Match.team2_p1, db.Match.team2_p2)) if pid in ids}
    command.upgrade(cfg, "head")
    after = keys()
    assert theirs and all(after[i] == old[i] for i in theirs)                 # left as they were
    assert all(after[i] == before[i] for i in after if i not in theirs)       # the rest: by profile id
