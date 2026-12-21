"""Players stored twice by imports before December 2026 (a bookmark file's players came without their
profile id; your own page made a second you): `importer.find_doubles` lists them, `merge_players` merges."""
import copy
import os

import pytest
from sqlalchemy import create_engine, func, select, text

from padel import db, importer
from padel.core import db as core_db

OLAF = "003FAKE00000002AAA"
URLS = ["sqlite"] + (["postgres"] if os.environ.get("TEST_POSTGRES_URL") else [])


@pytest.fixture(params=URLS)
def any_db(request, db_url):
    """SQLite, and Postgres when TEST_POSTGRES_URL is set (it checks the links between tables strictly)."""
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


def count(s, model, **where):
    return s.execute(select(func.count()).select_from(model).filter_by(**where)).scalar()


def bare_copy(s, of: db.Player) -> db.Player:
    """A player of the same name, by name only: what those imports made."""
    copy_ = db.Player(name=of.name)
    s.add(copy_)
    s.flush()
    return copy_


def rekey(m: db.Match, s) -> None:
    rows = [s.get(db.Player, getattr(m, slot)) for slot in importer.SLOTS]
    m.dedupe_key = importer.match_key(m.date, [importer.stored_key(r) for r in rows[:2]],
                                      [importer.stored_key(r) for r in rows[2:]], m.sets)


def stored_again(s, m: db.Match, player: db.Player, by: db.Player) -> db.Match:
    """Match `m` stored a second time, with `by` where `player` is."""
    cols = {c.name: getattr(m, c.name) for c in db.Match.__table__.columns if c.name not in ("id", "dedupe_key")}
    again = db.Match(**cols, dedupe_key="tmp")
    for slot in importer.SLOTS:
        if getattr(again, slot) == player.id:
            setattr(again, slot, by.id)
    s.add(again)
    s.flush()
    rekey(again, s)
    s.flush()
    return again


@pytest.fixture()
def olaf_db(any_db, history_page):
    with db.session_scope(any_db) as s:
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
    return any_db


def a_player_with_a_profile(s) -> db.Player:
    """The player with a profile id (not the page's owner) who plays the most matches."""
    rows = s.execute(select(db.Player).where(db.Player.profile_id.is_not(None), db.Player.profile_id != OLAF,
                                             db.Player.member_no.is_(None))).scalars().all()
    return max(rows, key=lambda r: (len(matches_of(s, r)), -r.id))


def matches_of(s, p: db.Player) -> list[db.Match]:
    return [m for m in s.execute(select(db.Match)).scalars() if p.id in [getattr(m, x) for x in importer.SLOTS]]


def test_bookmark_copy_is_found_and_merged(olaf_db, history_page):
    with db.session_scope(olaf_db) as s:
        x = a_player_with_a_profile(s)
        first = matches_of(s, x)[0]
        x_copy = bare_copy(s, x)
        again = stored_again(s, first, x, x_copy)                   # a match stored twice
        olaf = s.execute(select(db.Player).where(db.Player.profile_id == OLAF)).scalar_one()
        s.add(db.PlayerMatchOrder(player_id=olaf.id, match_id=again.id, source_order=99))
        s.add(db.MatchAnnotation(match_id=again.id, player_id=olaf.id, note="from the copy"))
        moved = next(m for m in matches_of(s, x) if m.id != first.id)
        for slot in importer.SLOTS:                                 # a match only stored under the copy
            if getattr(moved, slot) == x.id:
                setattr(moved, slot, x_copy.id)
        rekey(moved, s)
        n_matches = count(s, db.Match)
        ids = (x.id, x_copy.id, first.id, again.id, moved.id)
    with db.session_scope(olaf_db) as s:
        pairs = importer.find_doubles(s)
        assert [(p["keep"], p["drop"], p["drop_matches"], p["copies"], p["kept_by"]) for p in pairs] == [
            (ids[0], ids[1], 2, 1, "KNLTB profile")]
        assert importer.merge_players(s, ids[0], ids[1]) == {"matches": 1, "folded": 1}
    with db.session_scope(olaf_db) as s:
        assert s.get(db.Player, ids[1]) is None and s.get(db.Match, ids[3]) is None
        assert count(s, db.Match) == n_matches - 1
        assert s.get(db.MatchAnnotation, (ids[2], olaf.id)).note == "from the copy"       # notes move along
        assert s.get(db.PlayerMatchOrder, (olaf.id, ids[2])).source_order == 99
        moved = s.get(db.Match, ids[4])
        assert ids[0] in [getattr(moved, x) for x in importer.SLOTS] and "pid:" in moved.dedupe_key
        assert importer.find_doubles(s) == []
    with db.session_scope(olaf_db) as s:          # as if it had never happened: the page adds nothing
        assert importer.import_page(s, copy.deepcopy(history_page), "olaf.html").n_new == 0


def test_second_you_is_merged_into_you(any_db, page):
    """Your own page filed under a second player of your name: seasons, imports and page order go to you."""
    db_url = any_db
    with db.session_scope(db_url) as s:
        me = importer.import_page(s, copy.deepcopy(page), "daan.html").owner_player_id
        db.set_setting(s, "me_player_id", me)
        you = s.get(db.Player, me)
        second = bare_copy(s, you)
        s.add(db.PlayerSeason(player_id=second.id, season="2026 - 2027", n_matches=12))
        s.add(db.Import(filename="own.html", imported_at=db.utcnow(), owner_player_id=second.id,
                        season="2026 - 2027", n_matches=12, n_new=0))
        some = s.execute(select(db.Match)).scalars().first()
        s.add(db.PlayerMatchOrder(player_id=second.id, match_id=some.id, source_order=3))
        second_id = second.id
    with db.session_scope(db_url) as s:
        (pair,) = importer.find_doubles(s)
        assert (pair["keep"], pair["drop"], pair["kept_by"], pair["pages"], pair["drop_matches"]) == (
            me, second_id, "member number", 1, 0)
        importer.merge_players(s, me, second_id)
    with db.session_scope(db_url) as s:
        assert {x.season for x in s.execute(select(db.PlayerSeason).filter_by(player_id=me)).scalars()} >= {"2026 - 2027"}
        assert count(s, db.Import, owner_player_id=me) == 2 and count(s, db.Import, owner_player_id=second_id) == 0
        assert s.get(db.PlayerMatchOrder, (me, some.id)).source_order == 3
        assert db.get_me_id(s) == me and s.get(db.Player, second_id) is None


def test_two_people_are_left_alone(olaf_db):
    """A copy that plays in a match with the player kept is someone else; so is a name with two ids."""
    with db.session_scope(olaf_db) as s:
        x = a_player_with_a_profile(s)
        other = bare_copy(s, x)
        m = matches_of(s, x)[0]
        slot = next(sl for sl in importer.SLOTS if getattr(m, sl) != x.id)
        setattr(m, slot, other.id)                  # both in one match
        rekey(m, s)
        s.flush()
        assert importer.find_doubles(s) == []
        with pytest.raises(ValueError):
            importer.merge_players(s, x.id, other.id)
    with db.session_scope(olaf_db) as s:
        y = a_player_with_a_profile(s)
        s.add(db.Player(name=y.name, profile_id="003FAKEOTHER0001"))   # a namesake with their own profile
        bare_copy(s, y)
        assert all(p["name"] != y.name for p in importer.find_doubles(s))
