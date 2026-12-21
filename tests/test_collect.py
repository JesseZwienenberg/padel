"""Collecting many players at once: what the app tells the browser script (who to read, what it has),
files with several players and partly read seasons, and their import."""
import copy
from datetime import date

import pandas as pd
import pytest
from sqlalchemy import select

from conftest import FIXTURE_HISTORY, main_of
from padel import browser, db, importer, metrics, parser

OLAF_URL = "https://profiel.knltb.nl/profiel/003FAKE00000001AAA/wedstrijdgeschiedenis?sport=Padel"


def frames(s):
    return dict(seasons=db.load_player_seasons_df(s), imports=db.load_imports_df(s), raw=db.load_matches_df(s),
                orders=db.load_orders(s), players=db.load_players_df(s), me_id=db.get_me_id(s))


def many_file(sections: list[tuple[str, str, str, bool]], note: str = "") -> str:
    """A file as the browser script writes it for several players: (season, url, <main>, partial)."""
    head = ('<!DOCTYPE html>\n<!-- saved from url=https://profiel.knltb.nl/dashboard -->\n<html><head>'
            '<meta charset="utf-8"><meta name="padel-app-export" content="1">'
            + (f'<meta name="padel-app-note" content="{note}">' if note else "") + "</head><body>")
    return head + "\n".join(
        f'<section class="padel-app-season" data-season="{label}" data-url="{url}"'
        + (' data-partial="1"' if partial else "") + f">{main}</section>"
        for label, url, main, partial in sections) + "</body></html>"


def newest(page: parser.ParsedPage, n: int, partial: bool = True) -> parser.ParsedPage:
    """The page with only its `n` newest matches, as an update reads it."""
    p = copy.deepcopy(page)
    p.matches, p.partial = p.matches[:n], partial
    return p


def oldest(page: parser.ParsedPage, n: int) -> parser.ParsedPage:
    p = copy.deepcopy(page)
    p.matches = p.matches[-n:]
    for i, m in enumerate(p.matches):
        m.list_index = i
    return p


# ------------------------------------------------------------------ who to read

def test_entry_of_an_imported_player(history_page, db_url):
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
    with db.session_scope(db_url) as s:
        f = frames(s)
        [e] = metrics.collect_entries([f["me_id"]], **f, days=4, today=pd.Timestamp.now())
        assert e["me"] and e["id"] == ""                     # your own page has no id in its address
        assert e["last"] == "2026-12-02" and e["seasons"] == {"2026 - 2027": "done"} and e["newest"] == "2026 - 2027"
        assert e["recent"]                                   # imported just now
        later = pd.Timestamp.now() + pd.Timedelta(days=5)
        assert not metrics.collect_entries([f["me_id"]], **f, days=4, today=later)[0]["recent"]
        assert not metrics.collect_entries([f["me_id"]], **f, days=0, today=pd.Timestamp.now())[0]["recent"]


def test_season_stored_far_short_of_its_header_is_read_again(history_page, db_url):
    page = oldest(history_page, 2)          # 2 of the 6 matches the header counts
    with db.session_scope(db_url) as s:
        importer.import_page(s, page, "olaf.html")
    with db.session_scope(db_url) as s:
        f = frames(s)
        assert metrics.collect_entries([f["me_id"]], **f)[0]["seasons"] == {"2026 - 2027": "part"}


def test_update_job_is_you_first_then_who_you_meet_most(history_page, db_url):
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
    with db.session_scope(db_url) as s:
        f = frames(s)
        t = metrics.player_table(f["raw"], f["me_id"])
        partner = int(t["partner_id"].value_counts().index[0])
        once = int(t.loc[t["partner_id"] != partner, "opp1_id"].iloc[0])
        # two more players get an own page: a frequent partner and someone met once
        for pid in (once, partner):
            s.add(db.PlayerSeason(player_id=pid, season="2026 - 2027", n_matches=1))
        s.flush()
        f = frames(s)
        entries = metrics.collect_entries(list(f["seasons"]["player_id"]), **f, days=0)
        assert [e["player_id"] for e in entries][0] == f["me_id"]
        mine = [e["mine"] for e in entries[1:]]
        assert mine == sorted(mine, reverse=True) and entries[1]["mine"] >= entries[2]["mine"]
        job = metrics.update_job(entries)
        # (a player without a known link to their profile cannot be read: counted, not in the job)
        linked = [e["name"] for e in entries if e["id"] is not None]
        assert job["mode"] == "update" and [p["name"] for p in job["players"]] == linked
        assert job["skipped"]["no_link"] == len(entries) - len(linked)
        assert set(job["players"][0]) == {"id", "name", "last", "seasons", "newest"}
        # days: imported less than 4 days ago = left out
        recent = metrics.update_job(metrics.collect_entries(list(f["seasons"]["player_id"]), **f, days=4))
        assert recent["skipped"]["recent"] >= 1 and f["me_id"] not in [p.get("player_id") for p in recent["players"]]
        assert "Olaf Goudvink" not in [p["name"] for p in recent["players"]]


def test_group_job_keeps_recent_players_for_when_it_is_stuck(history_page, db_url):
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
    with db.session_scope(db_url) as s:
        f = frames(s)
        linked = f["players"][f["players"]["profile_id"].notna() & (f["players"]["player_id"] != f["me_id"])]
        other = int(linked["player_id"].iloc[0])
        s.execute(db.Player.__table__.update().where(db.Player.id == other).values(profile_id=None))
        unlinked = other
        other = int(linked["player_id"].iloc[1])
        f = frames(s)
        entries = metrics.collect_entries([f["me_id"], other, unlinked], **f, days=4)
        job = metrics.group_job("HD5", entries, ["Nieuwe Speler", f["players"].set_index("player_id")["name"][other]])
        assert job["label"] == "HD5" and job["mode"] == "group"
        assert [p["name"] for p in job["recent"]] == ["Olaf Goudvink"]       # imported today: only when stuck
        assert [p["id"] for p in job["players"]] == [f["players"].set_index("player_id")["profile_id"][other]]
        assert job["players"][0]["seasons"] == {}                           # never imported: read in full
        names = [p["name"] for p in job["find"]]
        assert "Nieuwe Speler" in names and f["players"].set_index("player_id")["name"][unlinked] in names
        assert len(names) == 2 and all(p["id"] is None for p in job["find"])


# ------------------------------------------------------------------ the file

def test_file_with_several_players_and_a_partly_read_season(history_html, own_history_html):
    file = many_file([
        ("Seizoen 2026-2027", OLAF_URL, main_of(history_html), True),
        ("Seizoen 2026-2027", "https://profiel.knltb.nl/wedstrijdgeschiedenis?sport=Padel", main_of(own_history_html), False),
    ], note="HD5: 2 players read, 16 matches. No link found for: Nieuwe Speler.")
    olaf, own = parser.parse_file(file)
    assert olaf.ok and olaf.owner_name == "Olaf Goudvink" and olaf.profile_id == "003FAKE00000001AAA" and olaf.partial
    assert own.ok and own.profile_id is None and not own.partial and own.owner_name != olaf.owner_name
    assert parser.history_key(olaf) != parser.history_key(own)
    assert parser.export_note(file) == "HD5: 2 players read, 16 matches. No link found for: Nieuwe Speler."
    assert parser.export_note(history_html) is None


def test_namesakes_in_one_file_stay_two_players(history_html):
    other = main_of(history_html)
    file = many_file([("Seizoen 2026-2027", OLAF_URL, main_of(history_html), False),
                      ("Seizoen 2026-2027", OLAF_URL.replace("0001AAA", "0099AAA"), other, False)])
    a, b = parser.parse_file(file)
    assert a.owner_name == b.owner_name and parser.history_key(a) != parser.history_key(b)


def test_partly_read_season_is_no_warning(history_page):
    report = importer.validate(newest(history_page, 3))
    count = next(c for c in report["checks"] if c["name"] == "Match count")
    assert count["status"] == "info" and "newest 3 of the season's 6" in count["detail"]
    assert importer.report_status(report) == "ok"
    # the same page not marked as partly read on purpose: a page that was cut off
    cut = next(c for c in importer.validate(newest(history_page, 3, partial=False))["checks"] if c["name"] == "Match count")
    assert cut["status"] == "warning"


@pytest.mark.parametrize("first", [4, 2])
def test_update_continues_the_stored_list_order(history_page, db_url, first):
    """The older matches are stored; an update brings the newest ones (overlapping the stored ones or
    not). The player's list order ends up the same as after importing the whole season at once."""
    with db.session_scope(db_url) as s:
        importer.import_page(s, oldest(history_page, first), "olaf-old.html")
        res = importer.import_page(s, newest(history_page, 4), "olaf-update.html")
        assert (res.n_new, res.n_existing) == (6 - first, 4 - (6 - first))
        got = {m.dedupe_key: o.source_order for o, m in s.execute(
            select(db.PlayerMatchOrder, db.Match).join(db.Match, db.Match.id == db.PlayerMatchOrder.match_id))}
    url2 = db_url.replace(".db", "_whole.db")
    with db.session_scope(url2) as s:
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
        whole = {m.dedupe_key: o.source_order for o, m in s.execute(
            select(db.PlayerMatchOrder, db.Match).join(db.Match, db.Match.id == db.PlayerMatchOrder.match_id))}
    assert sorted(got, key=got.get) == sorted(whole, key=whole.get) and len(set(got.values())) == 6


def test_update_of_a_season_without_new_matches_changes_nothing(history_page, db_url):
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
        before = dict(s.execute(select(db.PlayerMatchOrder.match_id, db.PlayerMatchOrder.source_order)).all())
        res = importer.import_page(s, newest(history_page, 3), "olaf-update.html")
        assert (res.n_new, res.n_existing) == (0, 3)
        assert dict(s.execute(select(db.PlayerMatchOrder.match_id, db.PlayerMatchOrder.source_order)).all()) == before
        assert s.query(db.Import).count() == 2          # it counts as imported today


# ------------------------------------------------------------------ the script

def test_script_reads_only_what_can_be_new_and_can_be_stopped():
    s = browser.script("https://padel.example")
    assert "'/import?collect=1'" in s and "e.data.padelApp === 'job'" in s and "e.source === jobTab" in s
    assert "plan.seasons[key] === 'done'" in s and "key !== plan.newest" in s      # old whole seasons are skipped
    assert "data-partial=\"1\"" in s and "data-url=" in s
    assert "Stop and keep what was read" in s and "stop.asked = true" in s
    assert "if (!p && wanted.size && recent.length) p = recent.shift();" in s      # recent players: only when stuck
    # the wider search: only when stuck, within limits, and its pages are not kept
    assert "if (!p && wanted.size && bridged < BRIDGE_MAX && dry < BRIDGE_DRY) {" in s
    assert "await collect(await open(frame, p), null, tell, [], seenWith(1), BRIDGE_SEASONS);" in s
    assert "%" not in s
