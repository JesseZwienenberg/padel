"""A tournament category read with the bookmark on MijnKNLTB: per registered player the matches on their
profile (who they played with and against, and when). The app finds them in its data through those
matches, and tells the run on profiel.knltb.nl whom to look at first."""
import copy
from datetime import date

import pandas as pd
import pytest

from conftest import FIXTURE
from padel import browser, db, importer, metrics, parser

BUNDLE = FIXTURE.parent / "made_up_category_bundle.html"
T = "00000029-0000-4000-8000-000000000000"


@pytest.fixture(scope="module")
def bundle():
    return parser.parse_category_page(BUNDLE.read_bytes())


# ------------------------------------------------------------------ the file

def test_player_key_takes_every_way_the_link_is_written():
    key = f"{T}:57"
    assert parser.player_key(f"https://mijnknltb.toernooi.nl/sport/player.aspx?id={T}&player=57") == key
    assert parser.player_key(f"player.aspx?id={T.upper()}&player=57") == key
    assert parser.player_key(f"https://mijnknltb.toernooi.nl/tournament/{T}/player/57") == key
    assert parser.player_key("https://mijnknltb.toernooi.nl/sport/draw.aspx?id=x") == ""
    assert parser.player_key(None) == ""


def test_bundle_holds_the_category_and_what_its_players_played(bundle, category_page):
    assert bundle.ok and parser.is_category_page(BUNDLE.read_bytes())
    # the list itself is the same as from the page saved by hand
    assert (bundle.tournament, bundle.category, bundle.starts_on) == (
        category_page.tournament, category_page.category, category_page.starts_on)
    assert [p.name for p in bundle.players] == [p.name for p in category_page.players]
    assert not category_page.played
    siebe = bundle.played[f"{T}:57"]
    assert siebe.profile_guid == "00000101-0000-4000-8000-000000000000" and siebe.member_no == "99000101"
    # newest first; the singles match, the one without a result and the walkover are left out
    assert [(m.date, m.partner, m.opponents, m.league) for m in siebe.matches] == [
        (date(2026, 11, 29), ["Gijs Boomklever"], ["Daan Duinroos", "Pepijn Merelveld"], False),
        (date(2026, 11, 28), ["Bram Wulpenveld"], ["Mats Sleedoorn", "Koen Goudvink"], False),
        (date(2026, 10, 9), ["Bram Wulpenveld"], ["Sven IJsvogel", "Abel Eikelboom"], True)]
    assert siebe.matches[0].members == ["99000101", "99000102", "99000103", "99000104"]
    # always with the same partner: two numbers are in every match, so neither is taken as theirs
    teunis = bundle.played[f"{T}:91"]
    assert teunis.member_no is None and len(teunis.matches) == 2
    assert teunis.matches[0].to_json() == {"d": "2026-11-29", "p": ["Jelle Duizendblad"],
                                           "o": ["Olaf Dennenappel", "Koen Goudvink"],
                                           "m": ["99000106", "99000113", "99000114", "99000115"], "l": 0}
    # no profile link: nothing to go on
    assert bundle.played[f"{T}:93"].profile_guid is None and not bundle.played[f"{T}:93"].matches
    assert parser.export_note(BUNDLE.read_bytes()).startswith("17 registered players")


def test_import_keeps_what_was_played_also_when_the_page_comes_again_by_hand(bundle, category_page, db_url):
    with db.session_scope(db_url) as s:
        gid = importer.import_category(s, copy.deepcopy(bundle))
    with db.session_scope(db_url) as s:
        roster = db.load_groups(s)[gid]["roster"]
    siebe = next(r for r in roster if r["name"] == "Siebe Oude merelveld")
    assert siebe["member_no"] == "99000101" and siebe["profile_guid"].startswith("00000101")
    assert [m["d"] for m in siebe["played"]] == ["2026-11-29", "2026-11-28", "2026-10-09"]
    assert next(r for r in roster if r["name"] == "Gijs Boomklever")["played"] is None     # not read
    with db.session_scope(db_url) as s:                    # the list saved by hand later: the matches stay
        assert importer.import_category(s, copy.deepcopy(category_page)) == gid
    with db.session_scope(db_url) as s:
        again = db.load_groups(s)[gid]["roster"]
    assert next(r for r in again if r["name"] == "Siebe Oude merelveld")["played"] == siebe["played"]
    assert len(again) == len(roster)


# ------------------------------------------------------------------ finding them in the data

PLAYERS = pd.DataFrame({
    "player_id": [1, 2, 3, 4, 5, 6, 7, 8, 9],
    "name": ["Siebe Oude Merelveld-Jansen", "Gijs Boomklever", "Daan Duinroos", "Pepijn Merelveld",
             "Siebe Oude merelveld", "Bram Wulpenveld", "Mats Sleedoorn", "Koen Goudvink", "Abel Eikelboom"],
    "member_no": [None, "99000102", None, None, None, None, None, None, None],
    "profile_guid": [None] * 9,
    "profile_id": ["003FAKE00000001AAA", "003FAKE00000002AAA", None, "003FAKE00000004AAA", None,
                   "003FAKE00000006AAA", None, None, None],
})


def raw(*matches) -> pd.DataFrame:
    return pd.DataFrame([{"date": date.fromisoformat(d), "t1p1_id": a, "t1p2_id": b, "t2p1_id": c, "t2p2_id": e}
                         for d, (a, b), (c, e) in matches])


def siebe_row(bundle, **extra) -> dict:
    h = bundle.played[f"{T}:57"]
    return {"name": "Siebe Oude merelveld", "rating": 6.0, "member_no": None, "profile_guid": None,
            "played": [m.to_json() for m in h.matches], **extra}


def test_a_stored_match_finds_them_under_another_name(bundle):
    # the database knows Siebe as player 1 (another spelling); player 5 is a namesake of the list's spelling
    stored = raw(("2026-11-29", (1, 2), (3, 4)))
    assert metrics.match_roster([siebe_row(bundle)], PLAYERS, raw=stored) == [1]
    assert metrics.match_roster([siebe_row(bundle)], PLAYERS) == [5]                 # by name only
    # the other way round in the match (opponents' side), and only two of the three fit: still one vote
    weak = raw(("2026-11-28", (7, 99), (1, 6)))
    assert metrics.match_roster([siebe_row(bundle)], PLAYERS, raw=weak) == [5]      # one weak vote is not enough
    assert metrics.match_roster([siebe_row(bundle)], PLAYERS, raw=pd.concat([weak, weak])) == [1]


def test_no_match_where_only_one_of_them_was_there(bundle):
    stored = raw(("2026-11-29", (1, 7), (3, 9)), ("2026-11-30", (1, 2), (3, 4)))   # wrong partner / other day
    assert metrics.match_roster([siebe_row(bundle)], PLAYERS, raw=stored) == [5]


def test_two_candidates_with_as_many_votes_is_no_answer(bundle):
    stored = raw(("2026-11-29", (1, 2), (3, 4)), ("2026-11-29", (9, 2), (3, 4)))
    assert metrics.match_roster([siebe_row(bundle)], PLAYERS, raw=stored) == [5]


def test_profile_or_member_number_comes_first(bundle):
    players = PLAYERS.assign(member_no=PLAYERS["member_no"].where(PLAYERS["player_id"] != 9, "99000101"),
                             profile_guid=PLAYERS["profile_guid"].where(PLAYERS["player_id"] != 7,
                                                                        "00000101-0000-4000-8000-000000000000"))
    stored = raw(("2026-11-29", (1, 2), (3, 4)))
    assert metrics.match_roster([siebe_row(bundle, member_no="99000101")], players, raw=stored) == [9]
    assert metrics.match_roster([siebe_row(bundle, member_no="99000101",
                                           profile_guid="00000101-0000-4000-8000-000000000000")],
                                players, raw=stored) == [7]


def test_member_numbers_count_once_their_own_is_known(bundle):
    # the partner is stored under another name, but with his member number
    players = PLAYERS.assign(name=PLAYERS["name"].replace("Gijs Boomklever", "G. Boomklever"))
    stored = raw(("2026-11-29", (1, 2), (3, 4)))
    assert metrics.match_roster([siebe_row(bundle)], players, raw=stored) == [5]            # 2 of 3 once: no
    assert metrics.match_roster([siebe_row(bundle, member_no="99000101")], players, raw=stored) == [1]


# ------------------------------------------------------------------ whom to look at on profiel.knltb.nl

def test_bridges_are_the_linked_people_they_played(bundle):
    rows = [siebe_row(bundle), {"name": "Gijs Boomklever", "played": None}]
    via = metrics.roster_bridges(rows, [None, 2], PLAYERS)
    # Gijs has a link: he is no one to find. Siebe played Gijs, Pepijn and Bram (the ones with a link); the
    # most recent meeting first: its read ends soonest
    assert [(b["name"], b["dates"], b["for"]) for b in via] == [
        ("Gijs Boomklever", ["2026-11-29"], ["Siebe Oude merelveld"]),
        ("Pepijn Merelveld", ["2026-11-29"], ["Siebe Oude merelveld"]),
        ("Bram Wulpenveld", ["2026-11-28", "2026-10-09"], ["Siebe Oude merelveld"])]
    assert via[2]["id"] == "003FAKE00000006AAA"
    # stored without a link: looked for under the database's name
    [b, *_] = metrics.roster_bridges([siebe_row(bundle)], [5], PLAYERS)
    assert b["for"] == ["Siebe Oude merelveld"]
    # stored with a link: nobody to look for
    assert metrics.roster_bridges([siebe_row(bundle)], [1], PLAYERS) == []


def test_group_job_passes_on_the_bridges_for_players_it_looks_for(bundle):
    via = metrics.roster_bridges([siebe_row(bundle)], [None], PLAYERS)
    via.append({"id": "003FAKE00000009AAA", "name": "Iemand", "dates": ["2026-01-01"], "for": ["Niet Gezocht"]})
    job = metrics.group_job("HD5", [], ["Siebe Oude merelveld"], via)
    assert [b["name"] for b in job["via"]] == ["Gijs Boomklever", "Pepijn Merelveld", "Bram Wulpenveld"]
    assert job["skipped"]["via"] == 1 and job["find"][0]["name"] == "Siebe Oude merelveld"
    assert metrics.group_job("HD5", [], [])["via"] == []


# ------------------------------------------------------------------ the browser script

def test_receiver_listens_to_the_site_it_is_for():
    assert "const SITE = 'https://profiel.knltb.nl';" in browser.receiver(7)
    tournament = browser.receiver(7, browser.TOURNAMENT_SITE)
    assert "const SITE = 'https://mijnknltb.toernooi.nl';" in tournament and "profiel" not in tournament.split("(() =>")[1]
    with pytest.raises(ValueError):
        browser.receiver(7, "https://example.com")


def test_script_reads_the_category_page_and_sends_it_to_scouting():
    code = browser.script("https://padel.example")
    assert "const TOURNEY = 'https://mijnknltb.toernooi.nl';" in code
    assert "'/scouting?from=mijnknltb'" in code and "padel-app-played" in code and "padel-app-category" in code
    assert "job.via" in code
