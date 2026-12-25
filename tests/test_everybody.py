"""The views over all players: the pair leaderboard (N5), the head-to-head matrix (N4), the records of everybody
(A7), and the season review (N6)."""
import copy

import pandas as pd
import pytest
from nicegui.testing import User

from padel import db, importer, metrics
from padel import ui as kit

NAMES = {1: "Dirk", 2: "Anna", 3: "Cees", 4: "Bibi", 5: "Egon"}


def raw(*matches) -> pd.DataFrame:
    """(day, (a, b), (c, d), winner[, sets]): everybody rated 6.0 minus a tenth of their number."""
    rows = []
    for i, (day, one, two, winner, *sets) in enumerate(matches):
        sets = sets[0] if sets else [(6, 4), (6, 4)]
        sets = sets if winner == 1 else [(b, a) for a, b in sets]
        row = {"match_id": 100 + i, "date": pd.Timestamp(day), "season": "2025 - 2026", "event_name": "Toernooi",
               "draw": "", "round": "", "event_type": "tournament", "location": "", "sets": sets, "winner": winner,
               "reported_change": -0.1, "walkover": False, "retired": False}
        for slot, pid in zip(("t1p1", "t1p2", "t2p1", "t2p2"), (*one, *two)):
            row |= {f"{slot}_id": pid, f"{slot}_name": NAMES[pid], f"{slot}_gender": "F" if pid in (2, 4) else "M",
                    f"{slot}_rating": 6.0 - pid / 10}
        rows.append(row)
    return pd.DataFrame(rows)


@pytest.fixture()
def table():
    return metrics.match_tables(raw(
        ("2026-01-10", (1, 2), (3, 4), 1), ("2026-01-10", (4, 3), (2, 1), 2), ("2026-02-01", (1, 2), (3, 5), 2),
        ("2026-02-08", (1, 3), (2, 4), 1, [(7, 6), (6, 7), (7, 6)]), ("2026-03-01", (1, 5), (2, 3), 1)))


def test_pairs_count_each_match_once_and_in_either_order(table):
    df = metrics.pair_leaderboard(table, NAMES, min_matches=1)
    by = df.set_index("pair_name")
    assert len(df) == 7 and df["pair_name"].is_unique
    anna_dirk = by.loc["Anna / Dirk"]                           # alphabetical, whatever the ids or the page's order
    assert (anna_dirk["p1_id"], anna_dirk["p2_id"]) == (2, 1)
    assert (anna_dirk["matches"], anna_dirk["wins"], anna_dirk["losses"]) == (3, 2, 1)
    assert anna_dirk["net_gain"] == pytest.approx(0.1) and anna_dirk["last_played"] == pd.Timestamp("2026-02-01")
    one = table[(table["player_id"] == 1) & (table["partner_id"] == 2)]
    prs = metrics.period_performance_ratings(one)
    assert anna_dirk["team_perf_rating"] == pytest.approx(prs.team)
    assert df["team_perf_rating"].is_monotonic_increasing       # the strongest play first


def test_pairs_filters(table):
    kw = dict(names=NAMES, min_matches=1)
    assert set(metrics.pair_leaderboard(table, NAMES, min_matches=2)["pair_name"]) == {"Anna / Dirk", "Bibi / Cees"}
    assert set(metrics.pair_leaderboard(table, only={1, 2, 3}, **kw)["pair_name"]) == {
        "Anna / Dirk", "Cees / Dirk", "Anna / Cees"}
    genders = {1: "M", 2: "F", 3: "M", 4: "F", 5: None}
    assert set(metrics.pair_leaderboard(table, gender="F", genders=genders, **kw)["pair_name"]) == {"Anna / Bibi"}
    assert set(metrics.pair_leaderboard(table, gender="M", genders=genders, **kw)["pair_name"]) == {"Cees / Dirk"}
    assert set(metrics.pair_leaderboard(table, gender="X", genders=genders, **kw)["pair_name"]) == {
        "Anna / Dirk", "Bibi / Cees", "Anna / Cees"}
    assert len(metrics.pair_leaderboard(table, played_since="2026-02-08", **kw)) == 4
    assert metrics.pair_leaderboard(table, NAMES, min_matches=9).empty
    assert metrics.pair_leaderboard(metrics.match_tables(raw()), NAMES).empty
    assert set(metrics.PAIR_LOWER_FIRST) <= set(metrics.PAIR_COLUMNS) <= set(kit.COLUMNS)


def test_a_match_one_of_the_pair_left_out_does_not_count():
    r = raw(("2026-01-10", (1, 2), (3, 4), 1), ("2026-01-11", (1, 2), (3, 4), 1))
    for pid in (1, 2):
        ann = pd.DataFrame([{"match_id": 100, "player_id": pid, "side": None, "note": None, "exclude": True}])
        df = metrics.pair_leaderboard(metrics.match_tables(r, annotations=ann, drop_excluded=True), NAMES, 1)
        assert df.set_index("pair_name").loc["Anna / Dirk", "matches"] == 1
        assert df.set_index("pair_name").loc["Bibi / Cees", "matches"] == 2


def test_head_to_head_matrix(table):
    ids = [1, 2, 3, 4, 5]
    m = metrics.head_to_head_matrix(table, ids)
    assert m[(1, 3)] == (3, 1) and m[(3, 1)] == (1, 3)              # each side sees the other's losses as wins
    assert all(m[(b, a)] == (l, w) for (a, b), (w, l) in m.items())
    against, together = metrics.head_to_head(table[table["player_id"] == 1], 2)
    assert m[(1, 2)] == (int(against["won"].sum()), int((~against["won"]).sum())) == (2, 0)
    p = metrics.head_to_head_matrix(table, ids, together=True)
    assert p[(1, 2)] == p[(2, 1)] == (2, 1) == (int(together["won"].sum()), int((~together["won"]).sum()))
    assert (4, 5) not in p and (1, 4) not in p
    # who is in it: the ones who met each other most, nobody without a meeting
    assert metrics.matrix_players(table, {1, 2, 3, 4, 5}, 3) == [1, 2, 3]
    assert metrics.matrix_players(table, {4, 5}, 8) == []
    assert set(metrics.matrix_players(table, {1, 2, 4}, 8, together=True)) == {1, 2, 4}


def test_everyones_records(table):
    recs = {r["record"]: r for r in metrics.everyones_records(table, NAMES)}
    upsets = recs["Biggest upsets"]["rows"]
    assert len(upsets) == 5 and len({r["match_id"] for r in upsets}) == 5       # a match counts once, not per player
    assert all(len(r["players"]) == 2 for r in upsets)
    expected = sorted(table[table["won"]].drop_duplicates("match_id")["expected"])
    assert [r["value"] for r in upsets] == [f"{e:.0%}" for e in expected]
    longest = recs["Longest matches"]["rows"][0]
    assert longest["value"] == "20-19" and longest["match_id"] == 103
    most = recs["Most matches"]["rows"][0]
    assert most["value"] == "5" and {p for r in recs["Most matches"]["rows"][:3] for p, _ in r["players"]} == {1, 2, 3}
    assert recs["Most matches in one day"]["rows"][0]["value"] == "2"
    pair = recs["Most matches as a pair"]["rows"][0]
    assert {p for p, _ in pair["players"]} == {1, 2} and pair["detail"] == "2-1 together"
    rivals = recs["Biggest rivals"]["rows"][0]
    assert {p for p, _ in rivals["players"]} == {1, 3} and rivals["detail"] == "Dirk won 3, Cees won 1"
    assert "Best win %" not in recs                                             # nobody has 20 matches
    streak = recs["Longest win streaks"]["rows"][0]
    assert streak["value"] == "2" and " to " in streak["detail"]
    assert metrics.everyones_records(table.iloc[0:0], NAMES) == []
    # one player of a pair in the selection: the match still counts, once
    only = {r["record"]: r for r in metrics.everyones_records(table[table["player_id"] == 5], NAMES)}
    assert len(only["Biggest upsets"]["rows"]) == 2


def test_season_review_next_to_the_season_before(page, db_url):
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, copy.deepcopy(page), "daan.html")
        r, orders = db.load_matches_df(s), db.load_orders(s)
    t = metrics.player_table(r, res.owner_player_id, orders=orders[res.owner_player_id])
    assert metrics.review_seasons(t) == (["2025 - 2026"], "2025 - 2026")
    one = metrics.season_review(t, "2025 - 2026")
    assert one["before"] is None and one["tiles"][0]["value"] == "34-24"
    assert not any("season before" in (x["sub"] or "") for x in one["tiles"])
    assert one["rating_from"] == 6.3 and one["rating_to"] == pytest.approx(t["rating_after"].dropna().iloc[-1])
    assert [h["record"] for h in one["highlights"]] == list(metrics.SEASON_HIGHLIGHTS)
    assert one["most_with"]["matches"] == t.groupby("partner_id").size().max()
    assert one["best_partner"]["matches"] >= metrics.SEASON_PARTNER_MATCHES and one["best_partner"]["avg_performance"] > 0

    # the last three matches as a new season: too few to open with, and the old one becomes "before"
    two = t.assign(season=["2025 - 2026"] * (len(t) - 3) + ["2026 - 2027"] * 3)
    assert metrics.review_seasons(two) == (["2026 - 2027", "2025 - 2026"], "2025 - 2026")
    new = metrics.season_review(two, "2026 - 2027")
    assert new["before_season"] == "2025 - 2026" and len(new["matches"]) == 3 and len(new["before"]) == len(t) - 3
    assert f"season before: {metrics.wl(new['before'])}" in new["tiles"][0]["sub"]
    assert new["best_partner"] is None or new["best_partner"]["matches"] == 3


# ------------------------------------------------------------------ the pages

@pytest.fixture()
def two_pages(db_url, page, history_page, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    with db.session_scope(db_url) as s:
        me = importer.import_page(s, copy.deepcopy(page), "daan.html").owner_player_id
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
        db.set_setting(s, "me_player_id", me)
        gid = db.create_group(s, "HD 5")
        db.set_group_members(s, gid, [me, *sorted(p.id for p in s.query(db.Player).limit(6))])
    kit.refresh()
    yield db_url
    kit.refresh()


def _set(user: User, marker: str, value) -> None:
    next(iter(user.find(marker=marker).elements)).set_value(value)


async def test_pairs_view(two_pages, user: User):
    await user.open("/leaderboard")
    _set(user, "leaderboard-view", "pairs")
    await user.should_see("at least 5 matches together")
    _set(user, "pairs-min", 1)
    await user.should_see("at least 1 match together · both one of my players")
    rows = next(iter(user.find(marker="pairs-table").elements)).rows
    assert rows[0]["_name"] and rows[0]["_name2"] and rows[0]["_id"] != rows[0]["_id2"] and rows[0]["_rank"] == 1
    me = kit.ctx().me_id
    assert all(r["_sel"] == (me in (r["_id"], r["_id2"])) for r in rows) and any(r["_sel"] for r in rows)
    assert any(r["pair_rating"] for r in rows)
    mine = len(rows)
    _set(user, "pairs-mine", False)
    await user.should_not_see("both one of my players")
    assert len(next(iter(user.find(marker="pairs-table").elements)).rows) > mine
    await user.open("/leaderboard")                                     # the view is remembered
    await user.should_see(marker="pairs-summary")
    await user.open("/leaderboard?sort=win_pct")                        # a link that sorts players shows players
    await user.should_see(marker="min-matches")


async def test_matrix_view_opens_the_matches(two_pages, user: User):
    await user.open("/leaderboard?view=matrix")
    await user.should_see("who played against each other most")
    grid = next(iter(user.find(marker="matrix-table").elements))
    me = kit.ctx().me_id
    row = next(r for r in grid.rows if r["_id"] == me)
    assert row["_me"] and row[f"p{me}"] == ""
    other = next(b for b in (r["_id"] for r in grid.rows) if "-" in row[f"p{b}"])
    with user:
        for listener in list(grid._event_listeners.values()):
            if listener.type == "meet":
                listener.handler(type("E", (), {"args": [me, other]})())
    await user.should_see(marker="matrix-matches")
    against, _ = metrics.head_to_head(kit.ctx().table(me), other)
    assert row[f"p{other}"] == metrics.wl(against)
    await user.should_see(f"{metrics.wl(against)} · rating change")
    _set(user, "matrix-kind", "together")
    await user.should_see("who played with each other most")


async def test_records_of_everyone(two_pages, user: User):
    await user.open("/records")
    await user.should_see("Bests")
    _set(user, "records-view", "everyone")
    for text in ("Biggest upsets", "Longest win streaks", "Biggest rivals", "their own page imported"):
        await user.should_see(text)
    _set(user, "everyone-season", "2026 - 2027")
    await user.should_see("Biggest upsets")


async def test_views_wait_for_a_big_database(two_pages, user: User, monkeypatch):
    """Going through a big database happens after the page is sent, with a note in the meantime."""
    monkeypatch.setattr(kit, "QUICK_BUILD_MATCHES", 0)
    await user.open("/records?view=everyone")
    await user.should_see("Biggest upsets", retries=100)
    kit.refresh()
    await user.open("/leaderboard?view=pairs")
    await user.should_see(marker="pairs-summary", retries=100)


async def test_season_review_page(two_pages, user: User):
    await user.open("/season")
    await user.should_see("Rating over the season")
    await user.should_see("Highlights")
    await user.should_see("Most played with")
    if user.find(marker="review-season").elements:
        c = kit.ctx()
        oldest = metrics.review_seasons(c.table(c.me_id))[0][-1]
        _set(user, "review-season", oldest)
        await user.should_not_see("Next to the season before")
