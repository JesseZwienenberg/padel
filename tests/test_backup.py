"""The backup from Settings: one file that is a complete padel database, and that can be put back."""
import os
from datetime import date

import pytest
from nicegui.testing import User
from sqlalchemy import create_engine, inspect, text

from padel import backup, db
from padel import ui as kit
from padel.core import db as core_db
from tests.test_migrate_to_cloud import mtc, snapshot, source, target  # noqa: F401 - fixtures


def _file(tmp_path, url) -> str:
    path = tmp_path / "copy.db"
    path.write_bytes(backup.make(url))
    return f"sqlite:///{path}"


def test_backup_holds_every_row_and_is_a_database_the_app_can_open(source, tmp_path):  # noqa: F811
    before = snapshot(source)
    copy = _file(tmp_path, source)
    assert snapshot(copy) == before == snapshot(source)         # the source is only read
    assert before["match_annotations"] and before["groups"] and before["players"]
    engine = create_engine(copy)
    assert "alembic_version" in inspect(engine).get_table_names()
    engine.dispose()
    with db.session_scope(copy) as s:                           # opens like any local database
        assert len(db.load_matches_df(s)) == len(before["matches"])
        assert db.load_annotations_df(s)["note"].tolist() == ["keep me"]
    db._engines.pop(copy).dispose()


def test_backup_is_the_same_to_the_letter(source, tmp_path):  # noqa: F811
    """What is in the files themselves, before SQLAlchemy reads it: an empty JSON field stays empty."""
    with db.session_scope(source) as s:
        s.add(db.Import(filename="no report", imported_at=db.utcnow(), n_matches=0, n_new=0))
        s.execute(text("UPDATE imports SET validation_report = NULL WHERE filename = 'no report'"))
    copy = _file(tmp_path, source)

    def contents(url):
        engine = create_engine(url)
        with engine.connect() as conn:
            rows = {t: sorted(map(repr, conn.execute(text(f'SELECT * FROM "{t}"')).all()))
                    for t in inspect(engine).get_table_names()}
        engine.dispose()
        return rows
    before = contents(source)
    assert contents(copy) == before and any("None" in r for r in before["imports"])
    db._engines.pop(source).dispose()


def test_a_backup_can_be_put_back(source, target, tmp_path):  # noqa: F811
    """Into an empty database, with the script that also moved the data online (SQLite, and Postgres on CI)."""
    copy = _file(tmp_path, source)
    mtc.migrate(target, copy, out=lambda *_: None)
    assert snapshot(target) == snapshot(source)


@pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="needs Postgres")
def test_backup_of_the_online_database(source, tmp_path):  # noqa: F811
    """Online the app runs on Postgres; the backup is an SQLite file all the same."""
    pg = core_db.normalize_url(os.environ["TEST_POSTGRES_URL"])
    engine = create_engine(pg)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    db._engines.pop(pg, None)
    mtc.migrate(pg, source, out=lambda *_: None)
    try:
        assert snapshot(_file(tmp_path, pg)) == snapshot(source)
    finally:
        db._engines.pop(pg).dispose()


def test_an_incomplete_copy_is_never_handed_out(source, monkeypatch):  # noqa: F811
    monkeypatch.setattr(backup.sa.func, "count", lambda: backup.sa.literal(0), raising=False)
    with pytest.raises(backup.BackupError, match="in the backup"):
        backup.make(source)


def test_the_name_has_the_day():
    assert backup.filename(date(2026, 12, 25)) == "padel-backup-2026-12-25.db"


async def test_backup_button(source, user: User, monkeypatch):  # noqa: F811
    monkeypatch.setenv("DATABASE_URL", source)
    kit.refresh()
    await user.open("/settings")
    await user.should_see("No backup made yet.")
    user.find(marker="backup").click()
    response = await user.download.next()
    assert response.content[:15] == b"SQLite format 3"
    await user.should_see("(today)")
    kit.refresh()
