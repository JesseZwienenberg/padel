"""The match history page of profiel.knltb.nl (Wedstrijdgeschiedenis), which replaced the Rating tab.

The fixture is Olaf Goudvink's page, saved while logged in as Daan: the page shows a rating change
only next to Daan, so Olaf's other changes are worked out from his rating before each match.
"""
import copy
import re
import shutil
import subprocess
from datetime import date

import pytest
from sqlalchemy import func, select

from conftest import export_file, main_of, without_result
from padel import db, importer, metrics, parser

OLAF = "003FAKE00000002AAA"


def status(report, name):
    return next(c for c in report["checks"] if c["name"] == name)["status"]


def detail(report, name):
    return next(c for c in report["checks"] if c["name"] == name)["detail"]


# ------------------------------------------------------------------ parsing

def test_layout_is_detected(history_html, html, history_page, page):
    assert parser.is_history_page(history_html) and not parser.is_history_page(html)
    assert history_page.layout == "history" and page.layout == "rating"


def test_header_and_season(history_page):
    p = history_page
    assert p.ok and p.kind == "page" and p.has_padel_summary and p.match_list_loaded
    assert (p.owner_name, p.member_no, p.profile_id) == ("Olaf Goudvink", "99000114", OLAF)
    assert (p.level, p.current_rating) == (6, 6.897)
    s = p.season
    assert (s.label, s.start_rating, s.n_matches, s.end_rating) == ("2026 - 2027", 6.8743, 6, 6.897)
    assert s.is_current and s.total_change == 0.0227 and s.improved is False   # the rating number went up
    assert [label for label, _ in p.seasons_available] == ["2026 - 2027", "2025 - 2026", "2024 - 2025"]


def test_matches_newest_first(history_page):
    ms = history_page.matches
    assert len(ms) == 6 and not history_page.skipped
    assert [m.date for m in ms] == [date(2026, 12, 2), date(2026, 12, 1)] + [date(2026, 11, 28)] * 3 + [
        date(2026, 11, 24)]
    assert all(len(m.team1) == 2 and len(m.team2) == 2 for m in ms)


def test_match_fields(history_page):
    m = history_page.matches[1]
    assert (m.event_name, m.draw, m.round) == ("P100 Indoor Winter Padelplein Duinhaven", "Padel HD5", "Ronde 1")
    assert m.event_type == "tournament" and m.location == "Padelplein Duinhaven, Baan 3"
    assert [p.name for p in m.team1] == ["Daan Duinroos", "Koen Tapuit"]
    assert [p.rating for p in m.team2] == [6.8907, 6.8667]
    assert m.sets == [(6, 7), (6, 2), (10, 1)] and m.winner == 1 and not m.walkover
    assert (m.owner_team, m.owner_result) == (2, "L")
    # the owner's entry carries the header's member number and the page's profile id; Daan's (the
    # logged-in player's) entry links to his dashboard, so it has no profile id
    olaf = m.team2[0]
    assert (olaf.member_no, olaf.profile_id) == ("99000114", OLAF)
    assert m.team1[0].profile_id is None and m.team1[1].profile_id == "003FAKE00000001AAA"


def test_viewer_change_is_turned_into_the_owners(history_page):
    # Daan won and his rating number went down by 0.0062: Olaf's went up by as much
    m = history_page.matches[1]
    assert m.reported_change == 0.0062 and not m.change_derived


def test_other_changes_are_worked_out_from_the_owners_ratings(history_page):
    ms = history_page.matches
    # 28-11 loss: 6.7659 before it, 6.8907 before the next match
    assert ms[2].reported_change == 0.1248 and ms[2].change_derived and ms[2].owner_result == "L"
    # 28-11 win: 6.8743 -> 6.7659
    assert ms[3].reported_change == -0.1084 and ms[3].change_derived
    # 24-11 win against a much weaker pair: no change
    assert ms[5].reported_change == 0.0 and ms[5].change_derived


def test_walkover_and_match_not_rated_yet(history_page):
    wo = history_page.matches[4]
    assert wo.walkover and wo.sets == [] and wo.winner == 1 and wo.message == "Walkover"
    assert wo.reported_change is None and all(p.rating is None for p in wo.players)
    new = history_page.matches[0]       # played the day after the last rated match: no ratings yet
    assert not new.walkover and new.sets == [(4, 6), (4, 6)] and new.winner == 2
    assert new.reported_change is None and all(p.rating is None for p in new.players)


def test_match_without_a_result_yet_is_left_out(history_html):
    p = parser.parse_page(without_result(history_html))
    assert len(p.matches) == 5 and len(p.pending) == 1 and "2026-12-02" in p.pending[0]
    assert all(m.date != date(2026, 12, 2) for m in p.matches)
    report = importer.validate(p)
    assert status(report, "No result yet") == "info" and "import this page again later" in detail(report, "No result yet")
    assert status(report, "Match count") == "ok"     # the header counts it too
    assert "1 without a result yet" in detail(report, "Match count")
    assert importer.report_status(report) == "ok"
    # a walkover shows its winner and the tag: it stays a walkover
    assert sum(m.walkover for m in p.matches) == 1


def test_match_without_a_result_comes_in_with_the_next_import(history_html, history_page, db_url):
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, parser.parse_page(without_result(history_html)), "olaf-early.html")
        assert res.n_new == 5
    with db.session_scope(db_url) as s:
        assert importer.count_new(s, copy.deepcopy(history_page)) == (1, 5)
        res = importer.import_page(s, copy.deepcopy(history_page), "olaf-later.html")
        assert (res.n_new, res.n_existing, res.n_filled) == (1, 5, 0)
        assert s.query(db.Match).count() == 6


def test_match_stored_without_a_result_gets_its_score(history_page, db_url):
    """Imported before such matches were left out: stored as a walkover without a winner. The page with
    the score fills that match in, without asking and without a second copy."""
    early = copy.deepcopy(history_page)
    m = early.matches[0]
    m.sets, m.winner, m.owner_result, m.walkover = [], None, None, True
    with db.session_scope(db_url) as s:
        importer.import_page(s, early, "olaf-early.html")
        assert s.query(db.Match).filter(db.Match.walkover.is_(True), db.Match.winner.is_(None)).count() == 1
    with db.session_scope(db_url) as s:
        later = copy.deepcopy(history_page)
        assert importer.count_new(s, later) == (0, 6)
        assert importer.score_conflicts(s, later) == []
        res = importer.import_page(s, later, "olaf-later.html")
        assert (res.n_new, res.n_filled, res.n_updated) == (0, 1, 0)
        assert s.query(db.Match).count() == 6
        stored = s.execute(select(db.Match).where(db.Match.date == date(2026, 12, 2))).scalar_one()
        assert not stored.walkover and stored.winner is not None and stored.score_text == "4-6 4-6"
        assert stored.dedupe_key == importer.dedupe_key(later.matches[0])


def test_tennis_tab_is_refused(history_html):
    text = history_html.decode("utf-8").replace(
        '<button class="font-heading text-xl px-5 py-3 hover:bg-surface rounded-xl transition-colors">Tennis',
        '<button aria-current="true">Tennis', 1).replace(
        'bg-surface" aria-current="true">Padel', 'bg-surface">Padel', 1)
    assert parser.parse_page(text).errors == ["This is the Tennis match history. Choose Padel on the page "
                                              "and save it again."]


def test_page_without_matches_is_refused(history_html):
    text = history_html.decode("utf-8").replace("<h3", "<h4").replace("</h3>", "</h4>")
    p = parser.parse_page(text)
    assert p.errors == [parser.NO_HISTORY_MATCHES_MESSAGE] and p.season.n_matches == 6


def test_validation_report(history_page):
    rep = importer.validate(history_page)
    assert rep["ok"] and importer.report_status(rep) == "ok"
    for name in ("Match count", "Rating chain", "End rating", "Start rating", "Formula"):
        assert status(rep, name) == "ok", name
    assert "4 of 4" in detail(rep, "Formula")
    assert status(rep, "Rating changes") == "info"
    assert "(1 here); 3 were worked out" in detail(rep, "Rating changes")
    assert "1 without a known change" in detail(rep, "Rating changes")
    assert next(c for c in rep["checks"] if c["name"] == "Rating changes")["items"][0]["why"] == "not rated yet"
    # no member numbers on this page, but every player is known by their profile (or is you): no note
    assert "Player ids" not in [c["name"] for c in rep["checks"]]
    page = copy.deepcopy(history_page)
    stranger = next(p for p in page.matches[0].players if p.profile_id and p.profile_id != OLAF)
    stranger.profile_id = None
    rep = importer.validate(page)
    assert status(rep, "Player ids") == "info" and "recognised by name" in detail(rep, "Player ids")


# ------------------------------------------------------------------ importing

def as_history(page: parser.ParsedPage) -> parser.ParsedPage:
    """An old Rating page as the match history page would give it: member numbers only for the owner,
    a profile id for everyone."""
    h = copy.deepcopy(page)
    h.layout, h.profile_id = "history", "PID" + page.member_no
    for m in h.matches:
        for p in m.players:
            p.profile_id = "PID" + p.member_no
            if p.member_no != page.member_no:
                p.member_no = None
    return h


def test_same_matches_from_the_new_page_are_recognised(page, db_url):
    """Players are matched by name to the stored ones, so the matches get the same keys as before."""
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(page), "old.html")
        n_players = s.scalar(select(func.count()).select_from(db.Player))
    with db.session_scope(db_url) as s:
        h = as_history(page)
        assert importer.count_new(s, h) == (0, 62)
        res = importer.import_page(s, h, "new.html")
        assert (res.n_new, res.n_existing, res.n_players_new) == (0, 62, 0)
    with db.session_scope(db_url) as s:
        assert s.scalar(select(func.count()).select_from(db.Player)) == n_players
        # every player now has a profile id, so the next page finds them by it
        assert s.scalar(select(func.count()).select_from(db.Player).where(db.Player.profile_id.is_(None))) == 0
        pepijn = s.execute(select(db.Player).where(db.Player.name == "Pepijn Merelveld")).scalar_one()
        assert pepijn.profile_id == "PID" + pepijn.member_no
        res = importer.import_page(s, as_history(page), "new-again.html")
        assert (res.n_new, res.n_players_new) == (0, 0)


def test_history_import_is_idempotent(history_page, db_url):
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
        assert (res.n_new, res.n_existing, res.n_players_new) == (6, 0, 15)
        assert res.season == "2026 - 2027" and importer.report_status(res.report) == "ok"
        olaf = s.get(db.Player, res.owner_player_id)
        assert (olaf.name, olaf.member_no, olaf.profile_id) == ("Olaf Goudvink", "99000114", OLAF)
        assert (olaf.level, olaf.current_rating) == (6, 6.897)
        ps = s.execute(select(db.PlayerSeason)).scalar_one()
        assert (ps.season, ps.start_rating, ps.end_rating, ps.n_matches) == ("2026 - 2027", 6.8743, 6.897, 6)
        # stored from the winners' side: Olaf's 28-11 loss (+0.1248) is -0.1248 for the winners
        m = s.execute(select(db.Match).where(db.Match.date == date(2026, 11, 28),
                                             db.Match.score_text == "6-3 6-7 6-3")).scalar_one()
        assert m.reported_change == -0.1248
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, copy.deepcopy(history_page), "olaf-again.html")
        assert (res.n_new, res.n_existing, res.n_players_new) == (0, 6, 0)
        assert s.scalar(select(func.count()).select_from(db.Player)) == 15


def test_match_rated_later_gets_its_ratings(history_page, db_url):
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
    later = copy.deepcopy(history_page)
    m = later.matches[0]
    for p, r in zip(m.players, (6.897, 6.48, 6.1, 6.2)):
        p.rating = r
    m.reported_change = 0.05            # Olaf lost
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, later, "olaf-later.html")
        assert res.n_new == 0
        stored = s.execute(select(db.Match).where(db.Match.date == date(2026, 12, 2))).scalar_one()
        ratings = sorted([stored.team1_p1_rating, stored.team1_p2_rating, stored.team2_p1_rating,
                          stored.team2_p2_rating])
        assert ratings == [6.1, 6.2, 6.48, 6.897]
        assert stored.reported_change == -0.05


def test_player_with_another_profile_id_is_someone_else(history_page, db_url):
    with db.session_scope(db_url) as s:
        s.add(db.Player(name="Stijn Kwikstaart", profile_id="003SOMEONEELSE1"))
        s.add(db.Player(name="Jelle Meidoorn"))                  # known by name only
        s.flush()
        page = copy.deepcopy(history_page)
        found = importer.resolve_players(s, page)
        names = {p.name for m in page.matches for p in m.players if id(p) in found}
        assert names == {"Jelle Meidoorn"}


def test_owner_without_member_number_is_known_by_profile_id(history_page, db_url):
    """An owner stored without a member number (first seen on someone else's match history page) is
    found by profile id, and is in the matches' keys by that id."""
    with db.session_scope(db_url) as s:
        s.add(db.Player(name="Olaf Goudvink", profile_id=OLAF))
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
        olaf = s.execute(select(db.Player).where(db.Player.name == "Olaf Goudvink")).scalar_one()
        assert res.owner_player_id == olaf.id and olaf.member_no is None
        keys = list(s.execute(select(db.Match.dedupe_key)).scalars())
        assert all(f"pid:{OLAF}" in k for k in keys) and not any("name:olaf" in k for k in keys)
    with db.session_scope(db_url) as s:
        assert importer.import_page(s, copy.deepcopy(history_page), "olaf.html").n_new == 0


def test_player_known_by_name_only_gets_the_profile_id(history_page, db_url):
    """A player stored by name alone (an old Rating page without their member number) gets the profile id
    the page shows, and their stored matches move with them: nothing is added twice."""
    with db.session_scope(db_url) as s:
        s.add(db.Player(name="Olaf Goudvink"))
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
        olaf = s.execute(select(db.Player).where(db.Player.name == "Olaf Goudvink")).scalar_one()
        assert olaf.profile_id == OLAF
        assert all(f"pid:{OLAF}" in k for k in s.execute(select(db.Match.dedupe_key)).scalars())
    with db.session_scope(db_url) as s:
        assert importer.import_page(s, copy.deepcopy(history_page), "olaf.html").n_new == 0


def test_profile_ids_filled_in_by_a_later_import(history_page, db_url):
    """As on 20 December: a bookmark file whose players came without profile ids stored them by name.
    The same page with the ids, imported later, gives every one of them their id and moves their matches;
    the preview counts nothing new and the import adds nothing."""
    bare = copy.deepcopy(history_page)
    for m in bare.matches:
        for p in m.players:
            if p.profile_id != OLAF:
                p.profile_id = p.href = None
    with db.session_scope(db_url) as s:
        importer.import_page(s, bare, "bookmark.html")
        n_players, n_matches = s.query(db.Player).count(), s.query(db.Match).count()
        by_name = s.query(db.Player).filter(db.Player.profile_id.is_(None), db.Player.member_no.is_(None)).count()
        assert by_name >= 10
    with db.session_scope(db_url) as s:
        assert importer.count_new(s, copy.deepcopy(history_page)) == (0, len(history_page.matches))
    with db.session_scope(db_url) as s:
        assert importer.import_page(s, copy.deepcopy(history_page), "again.html").n_new == 0
    with db.session_scope(db_url) as s:
        assert (s.query(db.Player).count(), s.query(db.Match).count()) == (n_players, n_matches)
        on_page = {p.name for m in history_page.matches for p in m.players if p.profile_id}
        rows = s.execute(select(db.Player).where(db.Player.name.in_(on_page))).scalars().all()
        assert rows and all(r.profile_id for r in rows)
        assert not any("name:" + n.lower() in k for k in s.execute(select(db.Match.dedupe_key)).scalars()
                       for n in on_page)
    with db.session_scope(db_url) as s:
        assert importer.import_page(s, copy.deepcopy(history_page), "third.html").n_new == 0



def test_two_players_of_one_name_stay_two(history_page, db_url):
    """Without member numbers, two people of the same name are told apart by their KNLTB profile."""
    page = copy.deepcopy(history_page)
    others = {}
    for m in page.matches:
        for p in m.players:
            if p.profile_id and p.profile_id != OLAF:
                others.setdefault(p.profile_id, p.name)
    (a, name_a), (b, _) = list(others.items())[:2]
    for m in page.matches:
        for p in m.players:
            if p.profile_id == b:
                p.name = name_a                         # a namesake with another profile
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, page, "olaf.html")
        rows = s.execute(select(db.Player).where(db.Player.name == name_a)).scalars().all()
        assert sorted(r.profile_id for r in rows) == sorted([a, b])
        assert res.n_new == len([m for m in history_page.matches])


def test_link_to_the_match_history_page():
    assert metrics.rating_page_url(OLAF) == f"https://profiel.knltb.nl/profiel/{OLAF}/wedstrijdgeschiedenis?sport=Padel"
    assert metrics.rating_page_url(OLAF, me=True) == metrics.rating_page_url(OLAF)
    assert metrics.rating_page_url(None, me=True) == "https://profiel.knltb.nl/wedstrijdgeschiedenis?sport=Padel"
    assert metrics.rating_page_url(None) is None and metrics.rating_page_url(float("nan")) is None


def test_two_stored_players_of_one_name_closest_rating_wins(history_page, db_url):
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
        for p in s.execute(select(db.Player)).scalars():
            p.profile_id = None                     # as if they came from old Rating pages
        jelle = s.execute(select(db.Player).where(db.Player.name == "Jelle Meidoorn")).scalar_one()
        s.add(db.Player(name="Jelle Meidoorn"))       # another Jelle, without matches
        s.flush()
        page = copy.deepcopy(history_page)
        found = importer.resolve_players(s, page)
        assert {found[id(p)].id for m in page.matches for p in m.players if p.name == "Jelle Meidoorn"} == {jelle.id}


# ------------------------------------------------------------------ your own page, pages, league matches

def test_own_page_has_no_name_line(own_history_page):
    """Your own page: no name or member number; you are the player without a link in every match."""
    p = own_history_page
    assert p.ok and (p.owner_name, p.member_no, p.profile_id) == ("Daan Duinroos", None, None)
    assert (p.page_no, p.page_count, p.page_numbers) == (1, 2, [1])
    assert len(p.matches) == 10 and p.season.n_matches == 13
    assert p.season.end_rating == 5.4059 and p.season.improved is True


def test_own_page_shows_every_change(own_history_page):
    ms = own_history_page.matches
    assert not any(m.change_derived for m in ms)
    assert [m.reported_change for m in ms] == [-0.0062, -0.0206, 0.1298, None, 0.1014, 0.0, 0.0, -0.0989,
                                               -0.0542, -0.0798]
    # a rated match of yours without a change on the page: 0 (the site leaves out a change of 0)
    assert ms[5].sets == [(7, 6), (7, 5)] and ms[5].reported_change == 0.0


def test_league_match(own_history_page):
    m = own_history_page.matches[7]
    assert (m.event_type, m.event_name, m.draw, m.round, m.match_code) == (
        "league", "Wintercompetitie Padel 2026/2027", "3e klasse", "", "4")
    # saved before KNLTB took the ratings over: the league showed its own rating for you (5.4124), not the
    # one of your tournament matches (5.17), and the shown changes say so
    assert parser._history_owner_player(own_history_page, m).rating == 5.4124
    assert own_history_page.league_own_rating
    assert parser.owner_view(own_history_page, m) is None       # so it is left out of the chain check


def league_in_the_running_rating(page):
    """The page as the site shows it now: a league match carries the running rating (and its change
    counts), so every later rating moves with the league matches' changes."""
    page = copy.deepcopy(page)
    moved, prev = 0.0, None             # the league matches' changes so far; the match before
    for m in reversed(page.matches):                            # oldest first
        me = parser._history_owner_player(page, m)
        if me is None or me.rating is None:
            continue
        if m.event_type == "league":
            me.rating = round(prev[0] + prev[1], 4)             # the rating the match before led to
            moved += m.reported_change
        else:
            me.rating = round(me.rating + moved, 4)
        prev = (me.rating, m.reported_change)
    page.season.end_rating = round(page.season.end_rating + moved, 4)
    parser._derive_owner_changes(page)
    return page


def test_league_matches_in_the_running_rating(own_history_page):
    """The current site: league matches count like any other, so the chain, start and end fit."""
    page = league_in_the_running_rating(own_history_page)
    assert not page.league_own_rating
    league = [m for m in page.matches if m.event_type == "league"]
    assert len(league) == 2 and all(parser.owner_view(page, m) is not None for m in league)
    rep = importer.validate(page)
    assert status(rep, "Rating chain") == "ok" and "All 9 rated" in detail(rep, "Rating chain")
    assert "league match" not in detail(rep, "Rating changes")


def test_own_page_report(own_history_page):
    rep = importer.validate(own_history_page)
    assert status(rep, "Rating chain") == "ok" and "All 7 rated" in detail(rep, "Rating chain")
    assert status(rep, "Formula") == "ok" and "9 of 9" in detail(rep, "Formula")
    assert status(rep, "Pages") == "warning" and "Missing: page 2" in detail(rep, "Pages")
    # the page's current rating lags behind its newest matches: reported, not a warning
    assert status(rep, "End rating") == "info" and status(rep, "Start rating") == "info"
    assert "Owner" not in [c["name"] for c in rep["checks"]]


def test_league_match_on_someone_elses_page(history_page, monkeypatch):
    """On someone else's page, with no shown change saying otherwise, a league match is in the running
    rating (the current site): its change is worked out like any other."""
    page = copy.deepcopy(history_page)
    m = page.matches[3]                       # 28-11 win, worked out as -0.1084
    m.event_type = "league"
    for x in page.matches:
        if x.change_derived:
            x.reported_change, x.change_derived = None, False
    parser._derive_owner_changes(page)
    assert not page.league_own_rating
    assert m.reported_change == -0.1084 and m.change_derived
    # on a page whose league matches show the league's own rating, it is left out and the chain runs past it
    for x in page.matches:
        if x.change_derived:
            x.reported_change, x.change_derived = None, False
    monkeypatch.setattr(parser, "_league_shows_own_rating", lambda _page: True)
    parser._derive_owner_changes(page)
    assert page.league_own_rating
    assert m.reported_change is None
    assert page.matches[5].reported_change == -0.1084 and page.matches[2].reported_change == 0.1248


def split(page, at, count=2):
    a, b = copy.deepcopy(page), copy.deepcopy(page)
    a.matches, b.matches = a.matches[:at], b.matches[at:]
    a.page_no, b.page_no = 1, 2
    a.page_count = b.page_count = count
    a.page_numbers, b.page_numbers = [1], [2]
    for part in (a, b):
        for m in part.matches:
            if m.change_derived:
                m.reported_change, m.change_derived = None, False
        parser._derive_owner_changes(part)
    return a, b


def test_pages_are_put_together(history_page):
    first, second = split(history_page, 3)
    # on its own, the newest rated match of page 2 has no next match to work its change out from
    assert second.matches[0].reported_change is None
    merged = parser.merge_history_pages([second, first, second])       # any order, a page twice
    assert merged.page_numbers == [1, 2] and len(merged.matches) == 6
    assert [m.reported_change for m in merged.matches] == [m.reported_change for m in history_page.matches]
    assert importer.validate(merged)["ok"] and "Pages" not in [c["name"] for c in importer.validate(merged)["checks"]]
    assert second.matches[0].reported_change is None                   # the parts are left alone


def test_own_page_after_olaf_and_old_pages(page, history_page, own_history_page, db_url):
    """Your own page finds you (stored with your member number) by name; the match you and Olaf
    both have (Ronde 1, 01-12) is stored once."""
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(page), "old.html")
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, copy.deepcopy(own_history_page), "own.html")
        me = s.get(db.Player, res.owner_player_id)
        assert (me.name, me.member_no) == ("Daan Duinroos", "99000024")
        assert (res.n_matches, res.n_new, res.n_existing) == (10, 9, 1)
        ronde1 = s.execute(select(db.Match).where(db.Match.date == date(2026, 12, 1))).scalar_one()
        assert ronde1.reported_change == -0.0062
        assert s.scalar(select(func.count()).select_from(db.Player).where(
            db.Player.name == "Daan Duinroos")) == 1


# ------------------------------------------------------------------ the browser script's file

OLAF_URL = f"https://profiel.knltb.nl/profiel/{OLAF}/wedstrijdgeschiedenis?sport=Padel"


def test_script_file_with_seasons(history_html, history_page):
    text = export_file(OLAF_URL, [("Seizoen 2026-2027", main_of(history_html)),
                                    ("Seizoen 2025-2026", main_of(history_html))])
    pages = parser.parse_file(text)
    assert [p.season.label for p in pages] == ["2026 - 2027", "2025 - 2026"]
    newest, older = pages
    assert newest.ok and (newest.owner_name, newest.member_no, newest.profile_id) == ("Olaf Goudvink", "99000114", OLAF)
    assert newest.page_count == 1 and len(newest.matches) == 6
    assert [m.reported_change for m in newest.matches] == [m.reported_change for m in history_page.matches]
    # every season says "Huidige rating"; only the newest is the current one
    assert newest.season.is_current and newest.current_rating == 6.897
    assert not older.season.is_current and older.current_rating is None


def test_script_file_of_your_own_page(own_history_html):
    pages = parser.parse_file(export_file("https://profiel.knltb.nl/wedstrijdgeschiedenis?sport=Padel",
                                          [("Seizoen 2026-2027", main_of(own_history_html))]))
    assert len(pages) == 1 and pages[0].ok
    p = pages[0]
    assert (p.owner_name, p.member_no, p.profile_id, p.page_count) == ("Daan Duinroos", None, None, 1)
    assert "Pages" not in [c["name"] for c in importer.validate(p)["checks"]]


def test_other_files_give_one_page(html, history_html):
    assert [p.layout for p in parser.parse_file(html)] == ["rating"]
    assert [p.layout for p in parser.parse_file(history_html)] == ["history"]
    empty = parser.parse_file(export_file(OLAF_URL, []))
    assert len(empty) == 1 and "no seasons" in empty[0].errors[0]


def node_check(code: str) -> None:
    """The code is valid JavaScript (only checked when node is installed)."""
    node = shutil.which("node")
    if node:
        res = subprocess.run([node, "--check", "-"], input=code, capture_output=True, text=True, encoding="utf-8")
        assert res.returncode == 0, res.stderr


@pytest.mark.parametrize("app_url", ["", "https://padel.example", "http://localhost:8081"])
def test_bookmarklet_is_one_line_of_script(app_url):
    from padel import browser
    b = browser.bookmarklet(app_url)
    assert b.startswith("javascript:(async () => {") and "\n" not in b
    assert "%" not in b                     # a browser would read %xx in a bookmark as an escape
    assert not re.search(r"(?<!:)//", b)    # no comment left that would swallow the rest of the line
    assert "wedstrijdgeschiedenis" in browser.script(app_url)
    for code in (b[len("javascript:"):], browser.script(app_url)):
        node_check(code)


def test_script_knows_the_address_of_the_app_it_was_copied_from():
    from padel import browser
    for make in (browser.script, browser.bookmarklet):
        assert 'const APP = "https://padel.example" ||' in make("https://padel.example")
        assert "const APP = '' ||" in make()        # no address: the loader's, else only the download is offered


def test_both_halves_of_sending_speak_the_same_language():
    """save_history.js (on MijnKNLTB) sends, receive_history.js (on the Import page) takes."""
    from padel import browser
    send, take = browser.script("https://padel.example"), browser.receiver(12)
    node_check(take)
    assert "getElement(12)" in take
    assert "'/import?from=knltb'" in send           # what makes the Import page run the other half
    assert "e.data.padelApp === 'ready'" in send and "{ padelApp: 'ready' }" in take
    assert "{ padelApp: 'matches', name: file.name, html: file.html }" in send
    assert "data.padelApp !== 'matches'" in take and "e.data.html" in take and "e.data.name" in take
    # each side only talks to the other: the matches go to the app's own address, and only MijnKNLTB is heard
    assert "e.origin !== APP" in send and "}, APP);" in send
    assert f"const SITE = 'https://{parser.HISTORY_HOST}';" in take
    assert "e.origin !== SITE" in take and "}, SITE);" in take
    assert "'*'" not in send + take


def test_started_on_the_dashboard_the_script_offers_the_full_list():
    """profiel.knltb.nl opens on the Dashboard, with only the latest matches: the script offers a button to
    the full match history there (checked by eye in Chrome; these tests run no browser)."""
    from padel import browser
    s = browser.script("https://padel.example")
    assert "'Open all matches'" in s and "start the bookmark (psave) again there" in s
    assert "'/wedstrijdgeschiedenis'" in s and "searchParams.set('sport', 'Padel')" in s
    assert "const SITE = 'https://profiel.knltb.nl';" in s and f"https://{parser.HISTORY_HOST}" == "https://profiel.knltb.nl"


def test_the_bookmark_is_short_and_loads_exactly_this_script(monkeypatch):
    """Chrome on Android does not run a long bookmark (7,800 characters did nothing, 300 worked)."""
    import base64
    import hashlib
    from padel import browser
    sha = "a" * 40
    b = browser.loader("https://padel.example", sha)
    assert b.startswith("javascript:(()=>{") and len(b) < 600 and "\n" not in b and "%" not in b
    node_check(b[len("javascript:"):])
    assert 'window.padelAppOptions={app:"https://padel.example"};' in b
    assert f'"https://cdn.jsdelivr.net/gh/JesseZwienenberg/padel@{sha}/padel/browser/save_history.js"' in b
    digest = base64.b64encode(hashlib.sha384(browser.SCRIPT_FILE.read_bytes()).digest()).decode()
    assert f's.integrity="sha384-{digest}";s.crossOrigin="anonymous";' in b
    assert "s.onerror=()=>alert(" in b                   # blocked by the site: it says so instead of doing nothing
    # the deployed commit comes from the environment; without one (on a PC) it loads main, unchecked
    monkeypatch.setenv("PADEL_COMMIT", sha)
    assert browser.loader("https://padel.example") == b
    monkeypatch.delenv("PADEL_COMMIT")
    local = browser.loader("http://localhost:8081")
    assert "@main/padel/browser/save_history.js" in local and "integrity" not in local


def test_the_loaded_script_takes_the_address_from_the_bookmark():
    from padel import browser
    s = browser.script()
    assert "const APP = '' || (window.padelAppOptions || {}).app || '';" in s
    assert "window.open(APP + sendTo" in s                           # sends only to that address:
    assert set(re.findall(r"sendTo = '([^']*)'", s)) == {"/import?from=knltb", "/scouting?from=mijnknltb"}


def relative_links(html: bytes) -> str:
    """<main> as the browser script copies it: links to profiles are relative there ("/profiel/<id>")."""
    return main_of(html).replace("https://profiel.knltb.nl/profiel/", "/profiel/")


def test_bookmark_file_keeps_the_profile_ids(history_html, history_page):
    """A file from the browser script has relative links; its players still carry their profile id."""
    url = f"https://profiel.knltb.nl/profiel/{OLAF}/wedstrijdgeschiedenis?sport=Padel"
    page = parser.parse_file(export_file(url, [("Seizoen 2026-2027", relative_links(history_html))]).encode())[0]
    saved = {(p.name, p.profile_id) for m in history_page.matches for p in m.players}
    sent = {(p.name, p.profile_id) for m in page.matches for p in m.players}
    assert sent == saved and sum(1 for _, pid in sent if pid) >= 10
    assert all(p.href.startswith("https://profiel.knltb.nl/") for m in page.matches for p in m.players if p.href)


def test_saved_page_then_bookmark_file_stores_nobody_twice(history_html, history_page, db_url):
    """The same match history saved by hand and later sent by the bookmark: same players, same matches."""
    url = f"https://profiel.knltb.nl/profiel/{OLAF}/wedstrijdgeschiedenis?sport=Padel"
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(history_page), "saved.html")
    page = parser.parse_file(export_file(url, [("Seizoen 2026-2027", relative_links(history_html))]).encode())[0]
    with db.session_scope(db_url) as s:
        assert importer.count_new(s, page) == (0, len(page.matches))
        assert importer.import_page(s, page, "bookmark.html").n_new == 0
        names = [r.name for r in s.execute(select(db.Player)).scalars()]
        assert len(names) == len(set(names))


def test_own_page_after_the_preview_is_imported_as_you(page, own_history_page, db_url):
    """The Import page previews first (count_new gives your appearances your member number); the import
    after it still takes you as the page's owner, not a new player of your name."""
    with db.session_scope(db_url) as s:
        me = importer.import_page(s, copy.deepcopy(page), "daan.html").owner_player_id
    own = copy.deepcopy(own_history_page)
    with db.session_scope(db_url) as s:
        importer.count_new(s, own)
        assert importer.import_page(s, own, "own.html").owner_player_id == me
        assert s.execute(select(func.count()).select_from(db.Player).where(db.Player.name == own.owner_name)).scalar() == 1
        assert s.query(db.PlayerMatchOrder).filter_by(player_id=me).count() >= len(own.matches)
