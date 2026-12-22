"""Tests for the fixes and additions from REVIEW.md (the item id is in each test's docstring)."""
from __future__ import annotations

import pandas as pd
import pytest

from padel import metrics
from padel.core import theme


def test_page_titles_are_the_menu_labels():
    """F17: the browser tab shows the page's menu label, not the module name."""
    assert theme.page_title("/") == "Dashboard"
    assert theme.page_title("/time") == "Time"
    assert theme.page_title("/import") == "Import"
    assert theme.page_title("/nope") == "Padel"


def _split_frame(values):
    """A minimal player table for `partner_strength_split`."""
    n = len(values)
    return pd.DataFrame({
        "partner_minus_own": values, "won": [True] * n, "three_setter": [False] * n,
        "games_won": [12] * n, "games_lost": [6] * n, "gain": [0.01] * n, "performance": [0.01] * n,
        "partner_rating": [6.0] * n, "team_avg": [6.0] * n, "opp_avg": [6.2] * n, "expected": [0.55] * n,
        "game_diff": [6] * n, "tiebreaks_won": [0] * n, "tiebreaks_lost": [0] * n,
        "super_tiebreak_won": [False] * n, "super_tiebreak_lost": [False] * n,
        "score_s": [0.75] * n, "own_rating": [6.0] * n,
    })


def test_partner_split_labels():
    """F9: a split at 0 reads 'Partner stronger' / 'Partner weaker'."""
    out = metrics.partner_strength_split(_split_frame([-0.5, 0.5]), [0.0])
    assert list(out["partner_bin"]) == ["Partner stronger", "Partner weaker"]
    out = metrics.partner_strength_split(_split_frame([-1.0, 0.0, 1.0]), [-0.5, 0.5])
    assert list(out["partner_bin"]) == ["Partner stronger by more than 0.5", "-0.5 to +0.5",
                                        "Partner weaker by more than 0.5"]


def test_unknown_column_label_keeps_capitals():
    """F7: a player's name used as a column header is not lowercased."""
    from padel import ui as kit
    assert kit.col_label("Daan Duinroos") == "Daan Duinroos"
    assert kit.col_label("fitting value") == "Fitting value"
    assert kit.col_label("header_start") == "Header start"


def test_gender_constants_set_flags(db_url):
    """F8: an unset c2 / c3 falls back to c1, and that can be told apart from a saved value."""
    from padel import db
    with db.session_scope(db_url) as s:
        db.set_gender_constants(s, c1=1.6)
    with db.session_scope(db_url) as s:
        assert db.get_gender_constants(s) == (1.6, 1.6, 1.6)
        assert db.gender_constants_set(s) == (True, False, False)
        db.set_gender_constants(s, c3=1.5)
    with db.session_scope(db_url) as s:
        assert db.gender_constants_set(s) == (True, False, True)


def test_nemesis_needs_enough_matches():
    """F11: two matches do not make a nemesis or a favourite opponent."""
    per = pd.DataFrame({"opponent": ["A", "B", "C"], "matches": [2, 3, 4], "net_gain": [-0.5, -0.1, 0.2]})
    nemesis, fav = metrics.nemesis_and_favourite(per)
    assert nemesis["opponent"] == "B" and fav["opponent"] == "C"
    assert metrics.nemesis_and_favourite(per[per["matches"] < 3]) == (None, None)
    only_gains = pd.DataFrame({"opponent": ["A"], "matches": [5], "net_gain": [0.3]})
    nemesis, fav = metrics.nemesis_and_favourite(only_gains)
    assert nemesis is None and fav["opponent"] == "A"


def test_best_month_needs_enough_matches():
    """F11: a month with two matches cannot be the best or worst month."""
    months = pd.DataFrame({"month": ["2026-01", "2026-02", "2026-03"], "matches": [2, 5, 6],
                           "avg_performance": [0.5, 0.01, -0.02]})
    best, worst = metrics.best_and_worst_month(months)
    assert best["month"] == "2026-02" and worst["month"] == "2026-03"
    assert metrics.best_and_worst_month(months.head(2)) == (None, None)


def test_month_labels_and_range():
    """F17: months read 'Nov 2026', and the monthly chart covers months without matches."""
    assert metrics.month_label("2026-11") == "Nov 2026"
    assert metrics.month_label("nonsense") == "nonsense"
    assert metrics.month_range("2026-11", "2027-02") == ["2026-11", "2026-12", "2027-01", "2027-02"]
    assert metrics.month_range("2026-03", "2026-03") == ["2026-03"]


def test_result_column_is_coloured():
    """Quick win 11: the W / L column of a match table carries the win / loss colour classes."""
    from padel import ui as kit
    spec, _, _ = kit._table_spec(pd.DataFrame({"result": ["W", "L"], "sets": ["6-0 6-0", "0-6 0-6"]}), None, None, None)
    by = {col["name"]: col for col in spec}
    assert "ph-win" in by["result"][":classes"] and "ph-loss" in by["result"][":classes"]
    assert ":classes" not in by["sets"]


def test_newest_first_sorts_on_date_then_order():
    """F13: lists show the latest date first even when the processing order differs from the calendar."""
    df = pd.DataFrame({"date": pd.to_datetime(["2026-06-16", "2026-07-02", "2026-06-26", "2026-06-26"]),
                       "match_no": [1, 2, 3, 4]})
    assert list(metrics.newest_first(df)["match_no"]) == [2, 4, 3, 1]


def _chain_breaks(t: pd.DataFrame) -> int:
    t = t.dropna(subset=["own_rating", "rating_after"])
    return int(((t["own_rating"] - t["rating_after"].shift(1)).abs() > 0.00015).sum())


@pytest.fixture()
def late_round_table(db_url, late_round_page):
    """(raw matches, owner id, the owner's list order) of the page where a league round was played late."""
    import copy
    from padel import db, importer
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, copy.deepcopy(late_round_page), "late.html")
        return db.load_matches_df(s), res.owner_player_id, db.load_orders(s)[res.owner_player_id]


def test_page_order_differs_from_date_order(late_round_table):
    """F1: on this page round 3 (2 July) is processed before round 5 (26 June); the list order chains."""
    raw, pid, orders = late_round_table
    t = metrics.player_table(raw, pid, orders=orders)
    assert len(t) == 40 and _chain_breaks(t) == 0
    assert not t["date"].is_monotonic_increasing
    by_date = metrics.player_table(raw, pid, orders=None)       # no list order at all: the date order
    assert _chain_breaks(by_date) > 0


@pytest.mark.parametrize("drop", ["last", "middle", "first", "three"])
def test_partly_known_order_keeps_the_chain(late_round_table, drop):
    """F1: a match that came from someone else's page (no list position) does not re-sort the history."""
    raw, pid, orders = late_round_table
    full = metrics.player_table(raw, pid, orders=orders)
    ids = list(full["match_id"])
    gone = {"last": ids[-1:], "middle": ids[21:22], "first": ids[:1], "three": [ids[5], ids[22], ids[-1]]}[drop]
    part = metrics.player_table(raw, pid, orders={k: v for k, v in orders.items() if k not in gone})
    assert len(part) == 40 and _chain_breaks(part) == 0
    assert list(part["match_no"]) == list(range(1, 41))
    if drop != "three":
        assert list(part["match_id"]) == ids


def test_matches_without_a_date_are_kept(no_date_page):
    """F2: the one-set semi-final and final without a date get the date of the event's group match."""
    from datetime import date
    from padel import importer
    page = no_date_page
    assert len(page.matches) == 52 == page.season.n_matches and not page.skipped
    inferred = [m for m in page.matches if m.date_inferred]
    assert sorted(m.round for m in inferred) == ["Finale", "Halve finale"]
    assert {m.date for m in inferred} == {date(2026, 10, 17)}
    assert all(len(m.sets) == 1 for m in inferred)
    report = {c["name"]: c for c in importer.validate(page)["checks"]}
    assert report["Match count"]["status"] == "ok"
    assert report["Rating chain"]["status"] == "ok"          # same-date matches re-ordered to fit
    assert report["End rating"]["status"] == "ok"
    assert report["Formula"]["status"] == "ok" and report["Formula"]["detail"].startswith("51 of 51")
    assert report["Dates"]["status"] == "info" and len(report["Dates"]["items"]) == 2


def test_inferred_date_is_stored_and_replaced_by_a_real_one(db_url, no_date_page):
    """F2: the inferred date is flagged in the database; another page with the real date takes it over."""
    import copy
    from datetime import date, timedelta
    from padel import db, importer
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, copy.deepcopy(no_date_page), "a.html")
        assert res.n_new == 52
        assert s.query(db.Match).filter(db.Match.date_inferred.is_(True)).count() == 2
    # the same page again: nothing new, nothing changed
    with db.session_scope(db_url) as s:
        assert importer.import_page(s, copy.deepcopy(no_date_page), "a.html").n_new == 0
    # a page that knows the real date of the final (the day after) takes over the stored match
    other = copy.deepcopy(no_date_page)
    final = next(m for m in other.matches if m.date_inferred and m.round == "Finale")
    final.date, final.date_inferred = final.date + timedelta(days=1), False
    with db.session_scope(db_url) as s:
        assert importer.import_page(s, other, "b.html").n_new == 0
        assert s.query(db.Match).count() == 52
        assert s.query(db.Match).filter(db.Match.date_inferred.is_(True)).count() == 1
        assert s.query(db.Match).filter(db.Match.date == date(2026, 10, 18)).count() == 1
    # and the page without the date still finds it
    with db.session_scope(db_url) as s:
        assert importer.import_page(s, copy.deepcopy(no_date_page), "a.html").n_new == 0
        assert s.query(db.Match).count() == 52


def test_current_rating_prefers_the_fresher_source():
    """F16: the page header's rating only wins when the page was saved after the last known match."""
    ts = pd.Timestamp
    assert metrics.current_rating(5.6, ts("2026-11-17 20:00"), 5.5, ts("2026-11-13")) == (5.6, ts("2026-11-17"))
    assert metrics.current_rating(5.6, ts("2026-10-01 20:00"), 5.5, ts("2026-11-13")) == (5.5, ts("2026-11-13"))
    assert metrics.current_rating(None, None, 5.5, ts("2026-11-13")) == (5.5, ts("2026-11-13"))
    assert metrics.current_rating(5.6, None, None, None)[0] == 5.6
    assert metrics.current_rating(float("nan"), None, float("nan"), None)[0] is None


def test_player_names_in_tables_carry_their_ids():
    """I2: a name column becomes a link when the frame has the player's id."""
    from padel import ui as kit
    df = pd.DataFrame({"partner": ["A"], "partner_id": [7], "opponents": ["B / C"], "opp1": ["B"], "opp2": ["C"],
                       "opp1_id": [8], "opp2_id": [9], "sets": ["6-0 6-0"]})
    rows = [{"_i": 0}]
    slots = kit._player_links(df, ["partner", "opponents", "sets"], rows)
    assert rows[0]["_id_partner"] == 7 and (rows[0]["_id_opp1"], rows[0]["_id_opp2"]) == (8, 9)
    assert set(slots) == {"body-cell-partner", "body-cell-opponents"}
    rows = [{"_i": 0}]
    assert not kit._player_links(df.drop(columns=["partner_id"]), ["partner"], rows)     # no id: plain text
    assert "_id_partner" not in rows[0]


def test_wins_above_expected_uses_the_win_chance(late_round_table):
    """F3: 'wins above expected' counts against the win chance by default, the expected score on request."""
    from padel import rating
    raw, pid, orders = late_round_table
    t = metrics.player_table(raw, pid, orders=orders)
    assert (t["win_chance"] - [rating.win_chance(d) for d in t["rating_diff"]]).abs().max() < 1e-12
    assert (t["win_expect"] == t["win_chance"]).all()
    # the win chance is further from 50% than the expected score, on the same side
    assert ((t["win_chance"] - 0.5).abs() >= (t["expected"] - 0.5).abs() - 1e-12).all()
    wins = int(t["won"].sum())
    assert metrics.wins_above_expected(t) == pytest.approx(wins - t["win_chance"].sum())
    by = {i["stat"]: i for i in metrics.stats(t)}
    assert by["Wins above expected"]["value"] == f"{wins - t['win_chance'].sum():+.1f}"
    old = metrics.player_table(raw, pid, orders=orders, wins_above="expected_score")
    assert (old["win_expect"] == old["expected"]).all()
    assert metrics.wins_above_expected(old) == pytest.approx(wins - old["expected"].sum())
    steeper = metrics.player_table(raw, pid, orders=orders, win_k=3.0)
    assert ((steeper["win_chance"] - 0.5).abs() >= (t["win_chance"] - 0.5).abs() - 1e-12).all()


def test_win_chance_calibration_table(late_round_table):
    """F3: the calibration table on Data checks: favourites per band of expected score."""
    raw, _, _ = late_round_table
    gaps = metrics.match_gaps(raw)
    assert len(gaps) == 40 and (gaps["d"] >= 0).all() and (gaps["expected"] >= 0.5).all()
    cal = metrics.win_chance_calibration(gaps)
    assert cal["matches"].sum() == 40
    assert ((cal["avg_win_chance"] >= cal["avg_expected"] - 1e-9)).all()
    assert metrics.win_chance_calibration(gaps.head(0)).empty


def test_performance_ratings_stay_on_the_scale(late_round_table):
    """F6: off-scale values are shown as the edge; the player version needs 5 matches."""
    assert metrics.perf_text(-0.84) == "≤ 1.00" and metrics.perf_text(11.89) == "≥ 9.00"
    assert metrics.perf_text(5.567) == "5.57" and metrics.perf_text(None) == "–" and metrics.perf_text(float("nan")) == "–"
    assert metrics.perf_text(1.0) == "1.00" and metrics.perf_text(9.0) == "9.00"
    raw, pid, orders = late_round_table
    t = metrics.player_table(raw, pid, orders=orders)
    per_partner = metrics.partner_stats(t)
    few = per_partner[per_partner["matches"] < metrics.PLAYER_PERF_MIN_MATCHES]
    enough = per_partner[per_partner["matches"] >= metrics.PLAYER_PERF_MIN_MATCHES]
    assert len(few) and few["player_perf_rating"].isna().all() and few["team_perf_rating"].notna().all()
    assert len(enough) and enough["player_perf_rating"].notna().all()
    by = {i["stat"]: i for i in metrics.stats(t.head(3))}
    assert by["Player performance rating"]["value"] == "–"
    from padel import ui as kit
    assert "≤ 1.00" in kit._js_format("prf2") and "≥ 9.00" in kit._js_format("prf2")


def test_count_new_before_importing(db_url, late_round_page, no_date_page):
    """I4: the preview knows how many matches an import would add."""
    import copy
    from padel import db, importer
    with db.session_scope(db_url) as s:
        assert importer.count_new(s, late_round_page) == (40, 0)
        importer.import_page(s, copy.deepcopy(late_round_page), "a.html")
    with db.session_scope(db_url) as s:
        assert importer.count_new(s, late_round_page) == (0, 40)
        new, known = importer.count_new(s, no_date_page)        # the two pages share one match
        assert (new, known) == (51, 1)
        res = importer.import_page(s, copy.deepcopy(no_date_page), "b.html")
        assert (res.n_new, res.n_existing) == (new, known)
    assert importer.report_status({"checks": [{"status": "ok"}, {"status": "info"}]}) == "ok"
    assert importer.report_status({"checks": [{"status": "ok"}, {"status": "warning"}]}) == "warning"


def test_import_freshness_flags_pages_that_are_behind(db_url, late_round_page):
    """I5: a page is out of date when newer matches of its owner arrived through someone else's page."""
    import copy
    from padel import db, importer
    with db.session_scope(db_url) as s:
        pid = importer.import_page(s, copy.deepcopy(late_round_page), "late.html").owner_player_id
    with db.session_scope(db_url) as s:
        args = (db.load_player_seasons_df(s), db.load_imports_df(s), db.load_matches_df(s))
        orders, players = db.load_orders(s), db.load_players_df(s)
    fresh = metrics.import_freshness(*args, orders, players)
    row = fresh.iloc[0]
    assert len(fresh) == 1 and row["player"] == "Sven IJsvogel" and row["newer_elsewhere"] == 0
    assert row["last_match"] == pd.Timestamp("2026-10-30") and pd.notna(row["imported_at"])
    assert row["page_url"] is None              # no profile id known: no link (the old Rating tab is gone)
    mine = metrics.import_freshness(*args, orders, players, me_id=pid).iloc[0]
    assert mine["page_url"] == "https://profiel.knltb.nl/wedstrijdgeschiedenis?sport=Padel"     # yours
    # as if the two matches of 30 October had come from another player's page instead
    raw = args[2]
    late = set(raw.loc[pd.to_datetime(raw["date"]) == pd.Timestamp("2026-10-30"), "match_id"])
    older = {pid: {k: v for k, v in orders[pid].items() if k not in late}}
    behind = metrics.import_freshness(*args, older, players).iloc[0]
    assert behind["newer_elsewhere"] == 2 and behind["last_match"] == pd.Timestamp("2026-10-16")
    assert behind["newest_match"] == pd.Timestamp("2026-10-30") and pd.isna(row["newest_match"])
    # FB5: the pages that are behind, by name
    assert metrics.stale_pages(fresh).empty
    assert list(metrics.stale_pages(metrics.import_freshness(*args, older, players))["player"]) == ["Sven IJsvogel"]
    assert metrics.import_freshness(args[0].head(0), args[1], raw, orders, players).empty


def test_groups_are_stored_and_edited(db_url, late_round_page):
    """N1: a group is a named list of players; deleting it leaves the players alone."""
    import copy
    from padel import db, importer
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(late_round_page), "a.html")
        ids = [p.id for p in s.query(db.Player).limit(4)]
        gid = db.create_group(s, "  HD5  ")
        assert db.create_group(s, "HD5") == gid                       # the same name is the same group
        db.set_group_members(s, gid, ids[:3] + [10 ** 9])             # an unknown player id is ignored
    with db.session_scope(db_url) as s:
        assert db.load_groups(s) == {gid: {"name": "HD5", "members": sorted(ids[:3]), "roster": [],
                                               "roster_at": None, "starts_on": None, "draws": []}}
        db.set_group_members(s, gid, ids[1:4])
    with db.session_scope(db_url) as s:
        assert db.load_groups(s)[gid]["members"] == sorted(ids[1:4])
        n_players = s.query(db.Player).count()
        db.delete_group(s, gid)
    with db.session_scope(db_url) as s:
        assert db.load_groups(s) == {} and s.query(db.Player).count() == n_players
        with pytest.raises(ValueError):
            db.create_group(s, "   ")


def test_match_names_from_a_pasted_list():
    """N1: names pasted from a tournament's player list are matched; the rest is reported."""
    labels = {1: "Jan Jansen", 2: "Piet de Vries (123)", 3: "Jan Jansen (999)"}
    text = "1. Jan Jansen (TC X)\nPiet de Vries / jan jansen; Onbekende Speler\n99000024\n"
    assert metrics.match_names(text, labels) == ([1, 2], ["Onbekende Speler"])
    assert metrics.match_names("", labels) == ([], [])


def test_group_pairs_and_outlook(late_round_table):
    """N1: the pairs within a group, and what a match against one of them would do."""
    from padel import rating
    raw, pid, orders = late_round_table
    t = metrics.player_table(raw, pid, orders=orders)
    members = set(t["opp1_id"]) | set(t["opp2_id"])
    pairs = metrics.group_pairs(raw, members)
    assert len(pairs) and (pairs["p1_id"] < pairs["p2_id"]).all() and pairs["matches"].is_monotonic_decreasing
    assert pid not in set(pairs["p1_id"]) | set(pairs["p2_id"])
    assert metrics.group_pairs(raw, [pid]).empty
    o = metrics.pair_outlook([5.5, 6.0], [6.0, 6.5])
    assert o["opp_avg"] == 6.25 and o["expected"] == pytest.approx(rating.f(0.5))
    assert o["win_chance"] == pytest.approx(rating.win_chance(0.5)) and o["win_chance"] > o["expected"]
    win = rating.predict([5.5, 6.0], [6.0, 6.5], [(6, 4), (6, 4)])
    assert o["gain_if_won"] == pytest.approx(win.gain_a) and o["gain_if_lost"] < 0 <= o["gain_if_won"]
    h2h = metrics.head_to_head_records(t, [int(t["opp1_id"].iloc[0]), int(t["partner_id"].iloc[0])])
    assert h2h["vs_me"].iloc[0] is not None and h2h["with_me"].iloc[1] is not None


def test_corrected_score_is_flagged_and_updated_on_request(db_url, late_round_page):
    """F15: a re-import with a corrected score adds a duplicate unless the update is asked for;
    with it, the stored match changes in place and keeps its annotation."""
    import copy
    from padel import db, importer
    with db.session_scope(db_url) as s:
        pid = importer.import_page(s, copy.deepcopy(late_round_page), "a.html").owner_player_id
    changed = copy.deepcopy(late_round_page)
    m = changed.matches[0]
    old_key = importer.dedupe_key(m)
    m.sets = [(a, b) if i else ((6, 0) if a > b else (0, 6)) for i, (a, b) in enumerate(m.sets)]   # first set corrected
    with db.session_scope(db_url) as s:
        stored = s.query(db.Match).filter(db.Match.dedupe_key == old_key).one()
        db.upsert_annotation(s, stored.id, pid, side="R", note="keep")
        mid = stored.id
        conflicts = importer.score_conflicts(s, changed)
        assert len(conflicts) == 1 and conflicts[0]["stored"].id == mid
        assert importer.score_conflicts(s, late_round_page) == []          # the unchanged page: none
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, copy.deepcopy(changed), "b.html", update_scores=True)
        assert (res.n_new, res.n_updated) == (0, 1) and s.query(db.Match).count() == 40
        row = s.get(db.Match, mid)
        assert row.score_text == m.score_text and row.dedupe_key == importer.dedupe_key(m)
        assert s.get(db.MatchAnnotation, (mid, pid)).note == "keep"
    # without asking, the old behaviour: the corrected match is added next to the stored one
    again = copy.deepcopy(changed)
    again.matches[1].sets = [(6, 0), (6, 0)] if again.matches[1].winner == 1 else [(0, 6), (0, 6)]
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, again, "c.html")
        assert (res.n_new, res.n_updated) == (1, 0) and s.query(db.Match).count() == 41


def test_dashboard_period_falls_back_to_twelve_months(late_round_table):
    """I7: with fewer than five matches in the newest season the Dashboard shows the last 12 months."""
    raw, pid, orders = late_round_table
    t = metrics.player_table(raw, pid, orders=orders)
    label, period = metrics.dashboard_period(t)
    assert label == "Season 2025 - 2026" and len(period) == 40
    t2 = t.copy()
    t2.loc[t2.index[-2:], "season"] = "2026 - 2027"
    label, period = metrics.dashboard_period(t2)
    assert label == "Last 12 months" and len(period) == 40
    t2.loc[t2.index[-6:], "season"] = "2026 - 2027"
    assert metrics.dashboard_period(t2)[0] == "Season 2026 - 2027"


def test_compare_rows_mark_the_better_value(late_round_table):
    """I12: Compare's key stats are numbers with a tone and a 'better' mark, not a table of text."""
    raw, pid, orders = late_round_table
    a = metrics.player_table(raw, pid, orders=orders)
    b = a.head(12)
    rows = {r["stat"]: r for r in metrics.compare_rows({"A": a, "B": b})}
    assert rows["Matches"]["values"] == ["40", "12"] and rows["Matches"]["best"] is None
    wa, wb = a["won"].mean(), b["won"].mean()
    assert rows["Win %"]["best"] == (0 if wa > wb else 1 if wb > wa else None)
    la, lb = a["rating_after"].iloc[-1], b["rating_after"].iloc[-1]
    assert rows["Latest rating"]["best"] == (0 if la < lb else 1)                 # lower is better
    assert rows["Net rating change"]["tones"][0] == metrics.change_tone(a["gain"].sum())
    assert rows["Net rating change"]["values"][0] == metrics.change_text(a["gain"].sum())
    same = {r["stat"]: r for r in metrics.compare_rows({"A": a, "B": a})}
    assert all(r["best"] is None for r in same.values())                         # a tie has no better
    assert metrics.compare_rows({"A": a, "B": a.head(0)}) == []


def test_opponents_show_how_they_moved_since_we_met(late_round_table):
    """A6: per opponent their rating when we last met, their rating now and the change."""
    raw, pid, orders = late_round_table
    t = metrics.player_table(raw, pid, orders=orders)
    latest = metrics.latest_ratings(raw)
    per = metrics.opponent_stats(t, latest)
    assert {"rating_last_met", "rating_now", "change_since", "win_pct"} <= set(per.columns)
    known = per.dropna(subset=["change_since"])
    assert len(known) and ((known["rating_now"] - known["rating_last_met"]) - known["change_since"]).abs().max() < 1e-12
    row = per.iloc[0]
    meetings = metrics.opponent_rows(t)
    last = meetings[meetings["opp_id"] == row["opp_id"]].sort_values(["date", "match_id"]).iloc[-1]
    assert row["rating_last_met"] == last["opp_rating"]
    assert metrics.opponent_stats(t)["rating_now"].isna().all()          # without the latest ratings: empty


def test_level_boundaries_estimated_from_headers():
    """A1: the boundary between two levels lies between the weakest rating that got the better level
    and the strongest that got the worse one."""
    players = pd.DataFrame({"next_level": [4, 4, 5, 5, 5, 6, None], "current_rating": [4.41, 4.44, 4.86, 5.11, 5.75, 5.90, 5.0]})
    est = metrics.estimate_level_boundaries(players).set_index("level")
    assert list(est.index) == [4, 5]
    assert (est.loc[4, "low"], est.loc[4, "high"]) == (4.44, 4.86) and est.loc[4, "estimate"] == pytest.approx(4.65)
    assert (est.loc[5, "low"], est.loc[5, "high"], est.loc[5, "n_better"], est.loc[5, "n_worse"]) == (5.75, 5.90, 3, 1)
    bounds = metrics.level_bounds(est.reset_index(), None)
    out = metrics.level_position(5.11, 5, bounds)["up"]
    assert out["level"] == 4 and out["nearest"] == pytest.approx(0.25) and out["farthest"] == pytest.approx(0.67)
    assert metrics.level_position(5.11, 4, bounds)["up"] is None                # no level 3 / 4 boundary known
    assert metrics.estimate_level_boundaries(players.head(0)).empty


def test_rating_chart_by_match_number(late_round_table):
    """A8: the rating chart can step per match instead of per date."""
    from padel import ui as kit
    raw, pid, orders = late_round_table
    t = metrics.player_table(raw, pid, orders=orders)
    by_date, by_match = kit.rating_chart(t), kit.rating_chart(t, by_match=True)
    assert list(by_match.data[0].x) == list(range(1, 41))
    assert len(by_date.data[0].x) == 40 and by_match.layout.xaxis.title.text == "Match number"
    est = pd.DataFrame({"level": [5], "low": [5.4], "high": [5.6], "estimate": [5.5], "n_better": [1], "n_worse": [1]})
    bounds = metrics.level_bounds(est, None)
    assert len(kit.rating_chart(t, bounds).layout.shapes) == 1               # the estimated boundary line
    assert len(kit.rating_chart(t, bounds.assign(value=1.0)).layout.shapes) == 0   # far outside the chart


def test_format_value_matches_the_table_formats():
    """I10: the phone match list formats values the way the tables do."""
    from padel import ui as kit
    assert kit.format_value(0.4012, "pct") == "40%" and kit.format_value(40.2, "pct0") == "40%"
    assert kit.format_value(0.0614, "gain4") == "-0.0614" and kit.format_value(0.0614, "chg4") == "+0.0614"
    assert kit.format_value(5.4321, "f2") == "5.43" and kit.format_value(1.5, "+f1") == "+1.5"
    assert kit.format_value(-0.84, "prf2") == "≤ 1.00" and kit.format_value(3, "+d") == "+3"
    assert kit.format_value(None, "f2") == "–" and kit.format_value(float("nan"), "pct") == "–"
    assert kit.format_value(pd.Timestamp("2026-11-13"), "date") == "13-11-2026"
    assert kit.format_value("2026-11", "month") == "Nov 2026" and kit.format_value(True, "bool") == "✓"
    assert kit.format_value("text", None) == "text"


# ------------------------------------------------------------------ FB3: group from a tournament page

def test_category_page_is_parsed(category_page, page):
    import parser as p
    from pathlib import Path
    FIXTURES = Path(__file__).parent / "fixtures"
    c = category_page
    assert c.ok and (c.tournament, c.category) == ("Zilverdam Jubileum: 1 Jaar Padel op de Baan", "HD5")
    assert (str(c.starts_on), str(c.ends_on)) == ("2026-11-23", "2026-11-29")
    assert len(c.entries) == 17 and len(c.players) == 34 and all(len(e.players) == 2 for e in c.entries)
    first = c.entries[0]
    assert first.seed == 1 and first.status == "Hoofdschema" and c.entries[-1].seed is None
    assert [x.rating for x in first.players] == [5.859, 5.6322] and first.players[0].club == "Distelbroek-Tennis"
    assert all(x.url.startswith("https://mijnknltb.toernooi.nl/sport/player.aspx?") for x in c.players)
    assert {"Daan Duinroos", "Pepijn Merelveld"} <= {x.name for x in c.players}
    # a rating page is not a category page, and says so instead of raising
    html = (FIXTURES / "made_up_rating_2025-2026.html").read_bytes()
    assert not p.is_category_page(html) and p.is_category_page((FIXTURES / "made_up_category_hd5.html").read_bytes())
    wrong = p.parse_category_page(html)
    assert not wrong.ok and "Inschrijvingen" in wrong.errors[0]
    # only links to MijnKNLTB itself are kept
    assert p._knltb_url("https://evil.example/sport/player.aspx?id=1") is None
    assert p._knltb_url("javascript:alert(1)") is None and p._knltb_url("http://mijnknltb.toernooi.nl/x") is None


def test_category_import_makes_and_updates_a_group(db_url, category_page, page):
    import copy
    from padel import db, importer
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(page), "daan.html")
        gid = importer.import_category(s, category_page)
    with db.session_scope(db_url) as s:
        g = db.load_groups(s)[gid]
    assert g["name"] == "Zilverdam Jubileum: 1 Jaar Padel op de Baan · HD5" and g["members"] == []
    assert len(g["roster"]) == 34 and str(g["starts_on"]) == "2026-11-23" and g["roster_at"] is not None
    assert g["roster"][0] == {"team": 1, "slot": 1, "name": "Siebe Oude merelveld", "club": "Distelbroek-Tennis",
                              "rating": 5.859, "seed": 1, "status": "Hoofdschema", "url": g["roster"][0]["url"],
                              "profile_guid": None, "member_no": None, "played": None}     # saved by hand: no matches
    shorter = copy.deepcopy(category_page)
    shorter.entries = shorter.entries[:3]
    with db.session_scope(db_url) as s:                 # the same category again: the roster is replaced
        assert importer.import_category(s, shorter) == gid
    with db.session_scope(db_url) as s:
        assert len(db.load_groups(s)[gid]["roster"]) == 6 and len(db.load_groups(s)) == 1
        db.delete_group(s, gid)
    with db.session_scope(db_url) as s:
        assert db.load_groups(s) == {} and s.query(db.GroupRoster).count() == 0
    empty = copy.deepcopy(category_page)
    empty.entries = []
    with db.session_scope(db_url) as s, pytest.raises(ValueError):
        importer.import_category(s, empty)


def test_roster_matching_prefers_the_closest_rating():
    players = pd.DataFrame({"player_id": [1, 2, 3, 4], "name": ["Jan  Jansen", "jan jansen", "Piet Pit", "Kees Kas"]})
    roster = [{"name": "Jan Jansen", "rating": 6.1}, {"name": "PIET PIT", "rating": 5.0}, {"name": "Nobody", "rating": 5.0}]
    counts, ratings = pd.Series({1: 50, 2: 3, 3: 9}), pd.Series({1: 4.2, 2: 6.0, 3: 5.1})
    assert metrics.match_roster(roster, players, counts, ratings) == [2, 3, None]
    assert metrics.match_roster(roster, players, counts) == [1, 3, None]          # no ratings: the most matches
    assert metrics.match_roster(roster, players.head(0)) == [None, None, None]


def test_roster_table_says_what_the_database_has():
    roster = [{"team": 1, "slot": 1, "name": "A", "rating": 5.5, "seed": 1, "status": "Hoofdschema", "url": "t/1"},
              {"team": 1, "slot": 2, "name": "B", "rating": 5.6, "seed": 1, "status": "Hoofdschema", "url": "t/2"},
              {"team": 2, "slot": 1, "name": "C", "rating": 6.0, "seed": None, "status": "Hoofdschema", "url": "t/3"},
              {"team": 2, "slot": 2, "name": "D", "rating": 6.1, "seed": None, "status": "Hoofdschema", "url": "t/4"}]
    known = pd.DataFrame({"player_id": [1, 2, 3], "rating_now": [5.40, 5.61, 6.05],
                          "rating_date": pd.to_datetime(["2026-11-20", "2026-10-01", "2026-11-01"])})
    fresh = pd.DataFrame({"player_id": [1, 2, 2], "season": ["2026", "2025", "2026"],
                          "imported_at": pd.to_datetime(["2026-11-20", "2026-01-05", "2026-10-02"]),
                          "last_match": pd.to_datetime(["2026-11-20", "2025-12-20", "2026-10-01"]),
                          "newer_elsewhere": [0, 0, 2], "page_url": ["r/1", "r/2", "r/2"]})
    t = metrics.roster_table(roster, [1, 2, 3, None], pd.Timestamp("2026-11-15 10:00"), known, fresh,
                             pd.Series({1: 40, 2: 30, 3: 4}))
    assert list(t["state"]) == ["imported", "out of date", "no own page", "not in database"]
    assert list(t["page_url"]) == ["r/1", "r/2", "t/3", "t/4"]              # rating page when the profile is known
    assert t.loc[1, "imported_at"] == pd.Timestamp("2026-10-02") and t.loc[1, "newer_elsewhere"] == 2
    # a player without an own page, whose profile is known from someone else's page: their match history
    linked = metrics.roster_table(roster, [1, 2, 3, None], pd.Timestamp("2026-11-15 10:00"), known, fresh,
                                  pd.Series({1: 40, 2: 30, 3: 4}), {3: "003FAKE00000003AAA", 2: None})
    assert list(linked["page_url"]) == ["r/1", "r/2", metrics.rating_page_url("003FAKE00000003AAA"), "t/4"]
    # the rating on the list, unless the database has one from after the list was saved
    assert list(t["rating_use"]) == [5.40, 5.6, 6.0, 6.1] and list(t["matches"]) == [40, 30, 4, 0]
    assert metrics.roster_summary(t) == ("4 players in 2 teams · 2 pages imported (1 out of date) · "
                                         "1 known through other pages · 1 not in the database")
    teams = metrics.roster_teams(t)
    assert [x["seed"] for x in teams] == [1, None] and teams[1]["players"][1] == {"name": "D", "player_id": None, "rating": 6.1}
