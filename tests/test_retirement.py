"""Retirements ("Opgave" on the page): parsed, stored, and rated as a completed match."""
import copy
from datetime import date

import pytest
from sqlalchemy import select

from padel import db, importer, metrics, rating


def test_opgave_tag_is_parsed(retired_page, page):
    retired = [m for m in retired_page.matches if m.retired]
    assert len(retired) == 1
    m = retired[0]
    assert (m.date, m.sets, m.winner, m.retired_team) == (date(2026, 6, 19), [(6, 4), (3, 0)], 1, 2)
    assert not m.walkover
    walkover = next(m for m in retired_page.matches if m.walkover)
    assert not walkover.retired and walkover.message == "Walkover"
    assert not any(m.retired for m in page.matches)


def test_page_with_retirement_validates(retired_page):
    report = importer.validate(copy.deepcopy(retired_page))
    formula = next(c for c in report["checks"] if c["name"] == "Formula")
    assert formula["status"] == "ok" and formula["detail"].startswith("35 of 35")


def test_retirement_is_stored_and_rated(retired_page, db_url):
    with db.session_scope(db_url) as s:
        owner = importer.import_page(s, copy.deepcopy(retired_page), "retired.html").owner_player_id
        stored = s.execute(select(db.Match).where(db.Match.retired.is_(True))).scalars().all()
        assert [m.score_text for m in stored] == ["6-4 3-0"]
        assert s.execute(select(db.Match).where(db.Match.retired.is_(None))).first() is None
        t = metrics.player_table(db.load_matches_df(s), owner, orders=db.load_orders(s)[owner])
    r = t[t["retired"]].iloc[0]
    assert r["sets"] == "4-6 0-3" and r["rated_as"] == "4-6 0-6"      # from the owner's side: he retired
    assert not r["mismatch"] and r["gain"] == pytest.approx(-0.1889)
    assert t["retired"].sum() == 1 and not t["mismatch"].any()


def test_reimport_fills_matches_imported_before_the_tag_was_read(retired_page, db_url):
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(retired_page), "retired.html")
        for m in s.execute(select(db.Match)).scalars():
            m.retired = None                                  # as if imported by an older version
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(retired_page), "retired.html")
        assert s.execute(select(db.Match).where(db.Match.retired.is_(None))).first() is None
        assert len(s.execute(select(db.Match).where(db.Match.retired.is_(True))).all()) == 1


@pytest.mark.parametrize("sets,winner,retired,expected", [
    ([(6, 4)], "a", True, [[(6, 4), (6, 0)]]),                     # retired between sets: no longer a one-set match
    ([(6, 4)], "a", None, [[(6, 4)]]),                             # without the tag: taken as a one-set match
    ([(6, 4), (3, 0)], "a", False, [[(6, 4), (3, 0)]]),            # the page says nobody retired
    ([(6, 4), (3, 0)], "a", None, [[(6, 4), (6, 0)]]),             # untagged: the score decides
    ([(6, 4), (6, 2)], "a", True, [[(6, 4), (6, 2)]]),             # already won: nothing to add
])
def test_completions_use_the_tag(sets, winner, retired, expected):
    assert rating.completions(sets, winner, retired) == expected
