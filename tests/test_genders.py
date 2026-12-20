import copy

import pytest
from sqlalchemy import select

from padel import db, genders, importer
from padel.genders import MatchTeams


@pytest.mark.parametrize("draw,expected", [
    ("Padel HD5 - Groep E", "M"),
    ("Padel Heren Zaterdag (4HD) – 3e klasse – Afdeling 7", "M"),
    ("Padel 100 A HD", "M"),
    ("Padel DD6 - Groep A", "F"),
    ("Padel Dames Zondag (4DD) – 3e klasse – Afdeling 1", "F"),
    ("Padel GD7 - Groep C", "X"),
    ("Padel Zondag (4D) – 2e klasse – Afdeling 6", None),
    ("Padel Vrijdag Avond (4D) – 4e klasse – Afdeling 74", None),
    ("Padel D5 - Poule A", None),
    ("Padel HD5 - DD5", None),               # contradicting hints
    ("", None),
    (None, None),
])
def test_draw_category(draw, expected):
    assert genders.draw_category(draw) == expected


def test_event_name_is_the_fallback():
    assert genders.draw_category("Padel 250 A", "Herentoernooi") is None      # 'heren' must be a word
    assert genders.draw_category("Padel 250 A", "Heren Open 2026") == "M"
    assert genders.draw_category("Padel DD6", "Heren Open 2026") == "F"         # the draw wins


def test_infer_direct_and_mixed():
    matches = [
        MatchTeams("Padel HD5", "", (1, 2), (3, 4)),
        MatchTeams("Padel DD6", "", (5, 6), (7, 8)),
        MatchTeams("Padel GD7", "", (1, 10), (5, 11)),       # 10 partners a man, 11 a woman
        MatchTeams("Padel GD7", "", (10, 12), (13, 14)),     # 12 partners 10 (inferred F) -> M
        MatchTeams("Padel Zondag (4D)", "", (20, 21), (22, 23)),
    ]
    out = genders.infer(matches)
    assert {pid: out[pid].gender for pid in (1, 2, 3, 4)} == {1: "M", 2: "M", 3: "M", 4: "M"}
    assert out[5].gender == "F" and out[5].reason == "Padel DD6"
    assert out[10].gender == "F" and out[11].gender == "M" and out[12].gender == "M"
    assert not {13, 14, 20, 21, 22, 23} & set(out)


def test_conflicting_draws_give_nothing():
    out = genders.infer([MatchTeams("Padel HD5", "", (1, 2), (3, 4)),
                         MatchTeams("Padel DD5", "", (1, 5), (6, 7))])
    assert 1 not in out and out[2].gender == "M" and out[5].gender == "F"


def test_manual_gender_feeds_mixed_inference():
    out = genders.infer([MatchTeams("Padel GD7", "", (1, 2), (3, 4))], manual={1: "F"})
    assert out[2].gender == "M" and 3 not in out and 4 not in out


def test_manual_always_wins_and_is_never_overwritten(page, db_url):
    """The sample is Daan's men's and mixed draws; a manual 'F' on a man stays 'F', also after a
    re-import, and clearing it falls back to the inferred 'M'."""
    with db.session_scope(db_url) as s:
        owner = importer.import_page(s, copy.deepcopy(page), "daan.html").owner_player_id
        eff = db.effective_genders(s)
        assert eff[owner][:2] == ("M", "inferred")
        db.set_player_gender(s, owner, "F")
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(page), "daan.html")
        assert s.get(db.Player, owner).gender == "F"
        assert db.effective_genders(s)[owner] == ("F", "manual", None)
        players = db.load_players_df(s).set_index("player_id")
        assert players.loc[owner, "gender"] == "F" and players.loc[owner, "gender_manual"] == "F"
        raw = db.load_matches_df(s)
        assert set(raw.loc[raw["t1p1_id"] == owner, "t1p1_gender"]) <= {"F"}
        db.set_player_gender(s, owner, None)
    with db.session_scope(db_url) as s:
        assert s.get(db.Player, owner).gender is None                 # inference is never stored
        assert db.effective_genders(s)[owner][:2] == ("M", "inferred")
        assert s.execute(select(db.Player.gender).where(db.Player.gender.is_not(None))).first() is None
