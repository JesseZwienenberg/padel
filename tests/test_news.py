"""What's new after an import: when a match came in, what counts as one import, and what the Dashboard says."""
import copy
from datetime import datetime, timedelta

import pandas as pd
import pytest
from alembic import command
from nicegui.testing import User
from sqlalchemy import select, text

from padel import db, importer, metrics
from padel import ui as kit
from padel.core import db as core_db
from test_migrations import url  # noqa: F401 - SQLite, and Postgres on CI

DAY = datetime(2026, 12, 24, 20, 0)


# ------------------------------------------------------------------ stored

def test_the_migration_keeps_every_match_and_calls_none_of_them_news(url, page):  # noqa: F811
    with db.session_scope(url) as s:
        importer.import_page(s, copy.deepcopy(page), "daan.html")
        before = [tuple(r) for r in s.execute(text("SELECT id, dedupe_key, score_text, reported_change FROM matches ORDER BY id"))]
    engine = db.get_engine(url)
    cfg = core_db.alembic_config(engine)
    command.downgrade(cfg, "0009")              # the database as it is online today
    command.upgrade(cfg, "head")
    with db.session_scope(url) as s:
        after = [tuple(r) for r in s.execute(text("SELECT id, dedupe_key, score_text, reported_change FROM matches ORDER BY id"))]
        raw = db.load_matches_df(s)
    assert after == before and len(before) == 62
    assert raw["news_at"].isna().all() and metrics.latest_news(raw) is None


def test_only_what_an_import_brought_is_news(page, db_url):
    old, new = copy.deepcopy(page), copy.deepcopy(page)
    old.matches = old.matches[5:]               # the page of before the last five matches (newest first)
    with db.session_scope(db_url) as s:
        importer.import_page(s, old, "old.html", now=DAY - timedelta(days=30))
        importer.import_page(s, new, "new.html", now=DAY)
        raw = db.load_matches_df(s)
    found = metrics.latest_news(raw)
    assert len(found["ids"]) == 5 and found["first"] == found["last"] == pd.Timestamp(DAY)
    with db.session_scope(db_url) as s:         # the same page once more brings nothing, so nothing changes
        importer.import_page(s, copy.deepcopy(page), "again.html", now=DAY + timedelta(days=1))
        assert metrics.latest_news(db.load_matches_df(s)) == found


def test_a_rating_that_comes_later_is_news_unless_the_match_is_old(page, db_url):
    first = copy.deepcopy(page)
    last = max(m.date for m in first.matches)
    recent = next(m for m in first.matches if m.date == last and m.reported_change is not None and not m.walkover)
    old = min((m for m in first.matches if m.reported_change is not None and not m.walkover), key=lambda m: m.date)
    keys = [importer.dedupe_key(recent), importer.dedupe_key(old)]
    recent.reported_change = old.reported_change = None         # not rated by KNLTB yet
    with db.session_scope(db_url) as s:
        importer.import_page(s, first, "a.html", now=datetime(2026, 10, 20))
        importer.import_page(s, copy.deepcopy(page), "b.html", now=datetime.combine(last, datetime.min.time()) + timedelta(days=10))
        rows = [s.execute(select(db.Match).where(db.Match.dedupe_key == k)).scalar_one() for k in keys]
        assert all(m.reported_change is not None for m in rows)
        assert rows[0].news_at > datetime(2026, 10, 20) and rows[1].news_at == datetime(2026, 10, 20)


# ------------------------------------------------------------------ worked out

def moments(*hours) -> pd.DataFrame:
    return pd.DataFrame({"match_id": range(len(hours)),
                         "news_at": [None if h is None else DAY + timedelta(hours=h) for h in hours]})


def test_imports_of_one_evening_are_one():
    found = metrics.latest_news(moments(None, -72, -5, -1, 0))
    assert found["ids"] == {2, 3, 4} and found["last"] == pd.Timestamp(DAY)
    assert metrics.latest_news(moments(None, -72, -5, 0), after=DAY - timedelta(hours=2))["ids"] == {3}     # the rest was seen
    assert metrics.latest_news(moments(None, -72), after=DAY) is None
    assert metrics.latest_news(moments(None, None)) is None
    assert metrics.latest_news(pd.DataFrame()) is None


def test_my_news(page, db_url):
    with db.session_scope(db_url) as s:
        me = importer.import_page(s, copy.deepcopy(page), "daan.html").owner_player_id
        t = metrics.player_table(db.load_matches_df(s), me, orders=db.load_orders(s)[me])
    ids = set(t["match_id"].tail(4))
    d = metrics.my_news(t, ids)
    assert list(d["matches"]["match_id"]) == list(t["match_id"].tail(4))
    assert d["before"] == t["rating_after"].iloc[-5] and d["after"] == t["rating_after"].iloc[-1]
    # with the best win and the biggest upset among the new ones, both are records, with what they were
    best = t[t["won"]].sort_values("opp_avg").iloc[0]
    d = metrics.my_news(t, {int(best["match_id"])})
    hit = next(r for r in d["records"] if r["record"].startswith("Best win"))
    assert hit["value"] == f"{best['opp_avg']:.4f}" and float(hit["was"]) > best["opp_avg"]
    assert all(r["good"] is True for r in d["records"])
    # a first import is not a list of records
    assert metrics.my_news(t, set(t["match_id"]))["records"] == []
    assert metrics.my_news(t, set())["records"] == [] and metrics.my_news(t, set())["before"] == d["after"]


def test_players_news():
    """Me at 6.0. A goes past me, B stays behind, C moves but is not one of my players."""
    def rows(pid, *after):
        return [{"player_id": pid, "match_id": 100 * pid + i, "rating_after": r} for i, r in enumerate(after)]
    me, a, b, c = 1, 2, 3, 4
    t = pd.DataFrame(rows(me, 6.2, 6.0) + rows(a, 6.3, 5.8) + rows(b, 6.1, 6.1) + rows(c, 7.0, 5.0))
    ids = {101, 201, 401}
    d = metrics.players_news(t, ids, {me, a, b}, me, min_matches=2)
    assert list(d["movers"]["player_id"]) == [a] and d["movers"]["change"].iloc[0] == pytest.approx(-0.5)
    assert d["movers"]["matches"].iloc[0] == 1
    assert (d["place_before"], d["place"], d["n"]) == (2, 2, 3)     # past B, and A past me
    assert d["passed"] == [b] and d["passed_by"] == [a]
    assert metrics.players_news(t, ids, {me, a, b}, me, min_matches=3)["place"] is None
    assert metrics.players_news(t, set(), {me, a, b}, me, min_matches=2)["movers"].empty


# ------------------------------------------------------------------ shown

@pytest.fixture()
def two_imports(page, history_page, db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    old = copy.deepcopy(page)
    old.matches = old.matches[4:]
    with db.session_scope(db_url) as s:
        importer.import_page(s, old, "old.html", now=DAY - timedelta(days=30))
        importer.import_page(s, copy.deepcopy(page), "new.html", now=DAY)
    kit.refresh()
    yield db_url
    kit.refresh()


async def test_the_card_and_got_it(two_imports, history_page, user: User):
    await user.open("/")
    await user.should_see("What's new")
    await user.should_see("Import of 24-12-2026: 4 matches, 4 of them yours.")
    await user.should_see("Your 4 new matches")
    user.find(marker="news-seen").click()
    await user.should_not_see("What's new")
    await user.open("/")
    await user.should_not_see("What's new")
    await user.open("/?news=1")                         # the button on the Import page
    await user.should_see("What's new")
    # the next import, the same evening: only what it brought
    with db.session_scope(two_imports) as s:
        res = importer.import_page(s, copy.deepcopy(history_page), "olaf.html", now=DAY + timedelta(hours=1))
    kit.refresh()
    await user.open("/")
    await user.should_see(f"Import of 24-12-2026: {res.n_new} matches")
    # someone else's Dashboard is not about me
    await user.open(f"/?player={res.owner_player_id}")
    await user.should_not_see("What's new")


async def test_no_card_for_matches_from_before(page, db_url, user: User, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(page), "daan.html")
        for m in s.execute(select(db.Match)).scalars():
            m.news_at = None
    kit.refresh()
    await user.open("/")
    await user.should_see("Current rating")
    await user.should_not_see("What's new")
    kit.refresh()
