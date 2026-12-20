"""scripts/migrate_to_cloud.py: copying the local database into another one.

Runs on SQLite always, and with Postgres as the target too when
TEST_POSTGRES_URL is set (that database is wiped by these tests).
"""
import copy
import importlib.util
import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select, text

from padel import db, importer
from padel.core import db as core_db

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("migrate_to_cloud", ROOT / "scripts" / "migrate_to_cloud.py")
mtc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mtc)

TARGETS = ["sqlite"] + (["postgres"] if os.environ.get("TEST_POSTGRES_URL") else [])


@pytest.fixture()
def source(page, tmp_path):
    """A local database with an import, an annotation, a manual gender, settings
    and level boundaries."""
    url = f"sqlite:///{tmp_path / 'local.db'}"
    with db.session_scope(url) as s:
        res = importer.import_page(s, copy.deepcopy(page), "daan.html")
        mid = s.execute(select(db.Match.id).where(db.Match.walkover.is_(False))).scalars().first()
        db.upsert_annotation(s, mid, res.owner_player_id, side="L", note="keep me", exclude=True)
        s.execute(select(db.Player)).scalars().first().gender = "F"
        db.set_gender_constants(s, 0.25, 0.4, 0.1)
        s.add(db.LevelBoundary(year=2026, level=6, max_rating=5.5))
        gid = db.create_group(s, "My club")
        db.set_group_members(s, gid, [res.owner_player_id])
        db.set_group_roster(s, gid, [{"team": 1, "slot": 1, "name": "Somebody Else", "rating": 5.5}])
    db._engines.pop(url).dispose()
    return url


@pytest.fixture(params=TARGETS)
def target(request, tmp_path):
    if request.param == "sqlite":
        yield f"sqlite:///{tmp_path / 'online.db'}"
        return
    url = core_db.normalize_url(os.environ["TEST_POSTGRES_URL"])
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    yield url
    stale = db._engines.pop(url, None)
    if stale is not None:
        stale.dispose()


def snapshot(url) -> dict:
    """Every table's rows, comparable across databases."""
    engine = mtc._engine(core_db.normalize_url(url))
    try:
        with engine.connect() as conn:
            return {t.name: mtc._rows(conn, t) for t in mtc.TABLES}
    finally:
        engine.dispose()


def quiet(*_):
    pass


def test_copies_every_table(source, target):
    summary = mtc.migrate(target, source, out=quiet)
    assert summary["after"] == summary["source"]
    assert all(n > 0 for n in summary["source"].values()), summary["source"]
    assert snapshot(target) == snapshot(source)


def test_the_app_reads_the_copy(source, target):
    mtc.migrate(target, source, out=quiet)
    with db.session_scope(target) as s:
        assert s.scalar(select(func.count()).select_from(db.Match)) == 62
        assert db.get_gender_constants(s) == (0.25, 0.4, 0.1)
        notes = s.execute(select(db.MatchAnnotation)).scalars().all()
        assert [(a.side, a.note, a.exclude) for a in notes] == [("L", "keep me", True)]
        # new rows get ids after the copied ones (Postgres sequences moved on)
        top = s.scalar(select(func.max(db.Player.id)))
        s.add(db.Player(name="New player"))
        s.flush()
        assert s.execute(select(db.Player.id).where(db.Player.name == "New player")).scalar_one() > top


def test_running_twice_adds_nothing(source, target):
    mtc.migrate(target, source, out=quiet)
    again = mtc.migrate(target, source, out=quiet)
    assert sum(again["added"].values()) == 0
    assert again["after"] == again["before"]


def test_new_local_rows_are_sent_on_a_second_run(source, target):
    mtc.migrate(target, source, out=quiet)
    with db.session_scope(source) as s:
        db.set_setting(s, "some_new_setting", "1")
    db._engines.pop(source).dispose()
    again = mtc.migrate(target, source, out=quiet)
    assert again["added"]["settings"] == 1
    assert sum(again["added"].values()) == 1


def test_clashing_rows_stop_until_you_choose(source, target):
    mtc.migrate(target, source, out=quiet)
    with db.session_scope(target) as s:
        db.set_gender_constants(s, c1=0.9)
    with pytest.raises(mtc.MigrationError, match="different data"):
        mtc.migrate(target, source, out=quiet)

    kept = mtc.migrate(target, source, keep_target=True, out=quiet)
    assert kept["kept"]["settings"] == 1
    with db.session_scope(target) as s:
        assert db.get_gender_constants(s)[0] == 0.9

    mtc.migrate(target, source, overwrite=True, out=quiet)
    with db.session_scope(target) as s:
        assert db.get_gender_constants(s)[0] == 0.25
    assert snapshot(target) == snapshot(source)


def test_same_data_under_another_id_is_refused(source, target):
    with db.session_scope(target) as s:            # e.g. imported online first: other ids
        s.add(db.Player(id=99999, name="Daan, online", member_no="99000024"))
    with pytest.raises(mtc.MigrationError, match="under other ids"):
        mtc.migrate(target, source, out=quiet)
    with db.session_scope(target) as s:            # and nothing was written
        assert s.scalar(select(func.count()).select_from(db.Player)) == 1
        assert s.scalar(select(func.count()).select_from(db.Match)) == 0


def test_dry_run_saves_nothing(source, target):
    summary = mtc.migrate(target, source, dry_run=True, out=quiet)
    assert summary["dry_run"] and sum(summary["added"].values()) > 0
    after = mtc.migrate(target, source, dry_run=True, out=quiet)
    assert after["before"] == summary["before"]


def test_refuses_unsafe_requests(source, tmp_path, monkeypatch):
    with pytest.raises(mtc.MigrationError, match="same database"):
        mtc.migrate(source, source, out=quiet)
    with pytest.raises(mtc.MigrationError, match="not both"):
        mtc.migrate(f"sqlite:///{tmp_path / 'x.db'}", source, overwrite=True, keep_target=True,
                    out=quiet)
    with pytest.raises(mtc.MigrationError, match="No database"):
        mtc.migrate(f"sqlite:///{tmp_path / 'x.db'}", f"sqlite:///{tmp_path / 'missing.db'}",
                    out=quiet)
    monkeypatch.setattr(mtc.config, "DB_PATH", tmp_path / "nothing" / "padel.db")
    monkeypatch.setattr(mtc.config, "LEGACY_DB_PATH", tmp_path / "nothing" / "old.db")
    with pytest.raises(mtc.MigrationError, match="No local database"):
        mtc.migrate(f"sqlite:///{tmp_path / 'x.db'}", out=quiet)


def test_command_line(source, tmp_path, capsys):
    target = f"sqlite:///{tmp_path / 'cli.db'}"
    assert mtc.main(["--target", target, "--source", source]) == 0
    printed = capsys.readouterr().out
    assert "Target rows (before -> after):" in printed and "Added" in printed
    assert mtc.main(["--target", target, "--source", source]) == 0
    assert "already up to date" in capsys.readouterr().out
    assert mtc.main(["--target", source, "--source", source]) == 1
    assert "Stopped:" in capsys.readouterr().err
