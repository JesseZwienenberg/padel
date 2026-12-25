"""The leaderboard: one row per player from the same match tables the other pages use, the cutoffs, and
that a player the cutoff hides is never computed (it is the slow part)."""
import copy

import pandas as pd
import pytest

from padel import db, importer, metrics


@pytest.fixture()
def sample_board(page, db_url):
    """(raw, players, orders, annotations, daan's player id) of the imported sample page."""
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, copy.deepcopy(page), "daan.html")
        return (db.load_matches_df(s), db.load_players_df(s), db.load_orders(s), db.load_annotations_df(s),
                res.owner_player_id)


def _board(sample_board, **kw):
    raw, players, orders, ann, _ = sample_board
    return metrics.leaderboard(raw, players, orders=orders, annotations=ann, **kw)


def test_leaderboard_defaults():
    assert metrics.LEADERBOARD_MIN_MATCHES == 10
    assert metrics.LEADERBOARD_RATING_CUTOFF == 4.0
    assert set(metrics.DEFAULT_LEADERBOARD_COLUMNS) <= set(metrics.LEADERBOARD_COLUMNS)
    assert metrics.DEFAULT_LEADERBOARD_COLUMNS == ["rating_now", "form_rating", "matches", "net_gain",
                                                   "win_pct", "games_won_pct"]
    assert metrics.LEADERBOARD_LOWER_FIRST <= set(metrics.LEADERBOARD_COLUMNS)
    assert metrics.LEADERBOARD_COLUMNS[0] == "player"


def test_leaderboard_has_one_row_per_player_and_every_column(sample_board):
    raw = sample_board[0]
    board = _board(sample_board)
    played = raw[~raw["walkover"]]
    ids = set(pd.concat([played[f"{s}_id"] for s in ("t1p1", "t1p2", "t2p1", "t2p2")]))
    assert list(board.columns) == ["player_id", *metrics.LEADERBOARD_COLUMNS]
    assert board["player_id"].is_unique and set(board["player_id"]) == ids
    assert len(board) == 100


def test_leaderboard_row_equals_the_player_table(sample_board):
    raw, players, orders, _, daan = sample_board
    board = _board(sample_board)
    row = board[board["player_id"] == daan].iloc[0]
    t = metrics.player_table(raw, daan, orders=orders[daan])
    assert (row["matches"], row["wins"], row["losses"]) == (58, 34, 24)
    assert row["win_pct"] == pytest.approx(100 * 34 / 58)
    assert row["net_gain"] == pytest.approx(t["gain"].sum())
    assert row["avg_gain"] == pytest.approx(t["gain"].mean())
    assert row["games_won"] == t["games_won"].sum() and row["games_lost"] == t["games_lost"].sum()
    assert row["games_won_pct"] == pytest.approx(100 * t["games_won"].sum() / (t["games_won"].sum() + t["games_lost"].sum()))
    assert row["rating_start"] == 6.3
    assert row["rating_best"] == t["rating_after"].min() and row["rating_worst"] == t["rating_after"].max()
    assert row["player_perf_rating"] == pytest.approx(metrics.period_performance_ratings(t).player)
    assert row["perf_rating"] == pytest.approx(metrics.period_performance(t))
    assert row["longest_win_streak"] == metrics.streaks(t)["longest_win"]
    assert row["last_played"] == t["date"].max() and row["first_played"] == t["date"].min()
    assert row["partners_n"] == t["partner_id"].nunique()
    assert row["wins_above_expected"] == pytest.approx(t["won"].sum() - t["win_chance"].sum())


def test_leaderboard_rating_now_is_the_page_header_rating(sample_board):
    """Like the Dashboard: the header when the player's page was imported, else after the last match."""
    raw, players, orders, _, daan = sample_board
    board = _board(sample_board)
    assert board.loc[board["player_id"] == daan, "rating_now"].iloc[0] == pytest.approx(5.4124, abs=1e-4)
    others = board[board["player_id"] != daan]
    for r in others.head(5).itertuples():
        t = metrics.player_table(raw, r.player_id)
        assert r.rating_now == pytest.approx(t["rating_after"].dropna().iloc[-1])


def test_leaderboard_is_sorted_strongest_rating_first(sample_board):
    board = _board(sample_board)
    assert board["rating_now"].is_monotonic_increasing


def test_leaderboard_leaves_out_excluded_matches(sample_board):
    raw, players, orders, ann, daan = sample_board
    mid = int(metrics.player_table(raw, daan).iloc[0]["match_id"])
    ann = pd.DataFrame([{"match_id": mid, "player_id": daan, "side": None, "note": None, "exclude": True}])
    board = metrics.leaderboard(raw, players, orders=orders, annotations=ann)
    assert board.loc[board["player_id"] == daan, "matches"].iloc[0] == 57


def test_leaderboard_min_matches_only_skips_small_players(sample_board):
    full = _board(sample_board)
    cut = _board(sample_board, min_matches=10)
    assert len(cut) == 2 and (cut["matches"] >= 10).all()
    pd.testing.assert_frame_equal(cut, metrics.filter_leaderboard(full, 10))


def test_leaderboard_same_name_gets_the_member_number(sample_board):
    raw, players, orders, ann, _ = sample_board
    a, b = players[players["member_no"].notna()]["player_id"].iloc[[0, 1]]
    players = players.copy()
    players.loc[players["player_id"] == b, "name"] = players.loc[players["player_id"] == a, "name"].iloc[0]
    board = metrics.leaderboard(raw, players, orders=orders, annotations=ann)
    names = board.set_index("player_id").loc[[a, b], "player"]
    assert names.is_unique and all(n.endswith(")") for n in names)


def test_leaderboard_of_an_empty_database():
    empty = pd.DataFrame(columns=["player_id", "name"])
    board = metrics.leaderboard(pd.DataFrame(), empty)
    assert board.empty and list(board.columns) == ["player_id", *metrics.LEADERBOARD_COLUMNS]


def test_filter_leaderboard_cutoffs():
    board = pd.DataFrame({"player": ["a", "b", "c", "d"], "matches": [12, 9, 30, 15],
                          "rating_now": [3.9, 3.5, None, 4.5]})
    assert list(metrics.filter_leaderboard(board)["player"]) == ["a", "c", "d"]            # 10 matches, no rating cutoff
    assert list(metrics.filter_leaderboard(board, 10, 4.0)["player"]) == ["d"]             # 4.0 or higher (weaker); no rating drops out
    assert list(metrics.filter_leaderboard(board, 10, 3.9)["player"]) == ["a", "d"]        # the cutoff itself is included
    assert list(metrics.filter_leaderboard(board, 0)["player"]) == ["a", "b", "c", "d"]
    assert list(metrics.filter_leaderboard(board, None)["player"]) == ["a", "b", "c", "d"]
    assert list(metrics.filter_leaderboard(board, 0, 4.0)["player"]) == ["d"]
    assert list(metrics.filter_leaderboard(board, 0, 3.5)["player"]) == ["a", "b", "d"]


def test_sort_ranked_ranks_the_sorted_column_with_ties_and_missing_values():
    from padel import ui as kit
    df = pd.DataFrame({"player": ["a", "b", "c", "d", "e"], "win_pct": [50.0, 70.0, 70.0, None, 60.0]})
    out, rank = kit.sort_ranked(df, "win_pct", ascending=False)
    assert list(out["player"]) == ["b", "c", "e", "a", "d"]              # stable on ties, missing last
    assert list(rank.dropna()) == [1, 1, 3, 4] and rank.iloc[-1] != rank.iloc[-1]
    out, rank = kit.sort_ranked(df, "win_pct", ascending=True)
    assert list(out["player"]) == ["a", "e", "b", "c", "d"] and list(rank.dropna()) == [1, 2, 3, 3]


def test_sort_ranked_sorts_a_gain_column_as_shown_and_text_without_case():
    from padel import ui as kit
    df = pd.DataFrame({"player": ["bob", "Anna", "carl"], "net_gain": [0.5, 2.0, -1.0]})
    out, _ = kit.sort_ranked(df, "net_gain", ascending=True, fmt="gain4")    # shown as -gain: the best gain first
    assert list(out["player"]) == ["Anna", "bob", "carl"]
    out, rank = kit.sort_ranked(df, "player", ascending=True)
    assert list(out["player"]) == ["Anna", "bob", "carl"] and list(rank) == [1, 2, 3]


def test_ranked_rows_highlight_and_pin_a_selected_row_far_down(sample_board):
    from padel import ui as kit
    board = _board(sample_board)
    me = int(sample_board[4])
    fmts = {"player": None, "rating_now": "f4", "matches": "int"}
    rows = kit.ranked_rows(board, ["player", "rating_now", "matches"], fmts, sort="rating_now", ascending=True,
                           selected_id=me, pin_after=0)
    assert rows[0]["_pin"] and rows[0]["_i"] == -1                       # the pinned copy comes first
    pinned, own = rows[0], next(r for r in rows[1:] if r["_sel"])
    assert {k: v for k, v in pinned.items() if k not in ("_i", "_pin")} == {k: v for k, v in own.items() if k != "_i"}
    assert [r["_rank"] for r in rows[1:]][:3] == [1, 2, 3]
    assert own["player"] == board.set_index("player_id").loc[me, "player"]
    rows = kit.ranked_rows(board, ["player", "matches"], fmts, sort="matches", ascending=False, selected_id=me)
    assert not any(r.get("_pin") for r in rows) and rows[0]["_sel"] and rows[0]["_rank"] == 1   # most matches: first
    assert not any(r["_sel"] for r in kit.ranked_rows(board, ["player"], fmts, sort="player", ascending=True))


def test_leaderboard_history_coverage_and_freshness(sample_board):
    """I1: a player whose page was imported has a full history and a coverage; the others are partial."""
    raw, players, orders, ann, daan = sample_board
    seasons = pd.DataFrame([{"player_id": daan, "season": "2025 - 2026", "n_matches": 62}])
    board = metrics.leaderboard(raw, players, orders=orders, annotations=ann, seasons=seasons)
    me = board[board["player_id"] == daan].iloc[0]
    assert me["history"] == "full" and me["coverage"] == pytest.approx(1.0)      # 62 stored, walkovers included
    others = board[board["player_id"] != daan]
    assert (others["history"] == "partial").all() and others["coverage"].isna().all()
    assert board["rating_date"].notna().all()
    full = metrics.filter_leaderboard(board, 1, full_only=True)
    assert list(full["player_id"]) == [daan]
    # a rating is stale when it is older than 60 days on the day you look
    last = pd.Timestamp(me["rating_date"])
    assert not metrics.stale_ratings(board[board["player_id"] == daan], today=last + pd.Timedelta(days=60)).any()
    assert metrics.stale_ratings(board[board["player_id"] == daan], today=last + pd.Timedelta(days=61)).all()
    # without the seasons table nothing is known about pages: everyone is partial
    assert (metrics.leaderboard(raw, players, orders=orders, annotations=ann)["history"] == "partial").all()


def test_form_rating_covers_the_last_ten_matches(sample_board):
    """I9: the form rating is the performance rating of the last 10 rated matches; offsets say how far
    from the own rating the player played (negative = better)."""
    from padel import rating
    raw, players, orders, ann, daan = sample_board
    t = metrics.player_table(raw, daan, orders=orders[daan])
    o = metrics.performance_offsets(t)
    last = t.dropna(subset=["score_s"]).tail(10)
    x = rating.period_performance_offset(list(last["team_avg"]), list(last["opp_avg"]), list(last["score_s"]))
    assert o["form_offset"] == pytest.approx(x) and o["form_rating"] == pytest.approx(last["own_rating"].mean() + x)
    assert o["perf_offset"] == pytest.approx(metrics.period_performance(t) - t["own_rating"].mean())
    few = metrics.performance_offsets(t.head(4))
    assert pd.isna(few["form_rating"]) and pd.isna(few["form_offset"]) and not pd.isna(few["perf_offset"])
    board = metrics.leaderboard(raw, players, orders=orders, annotations=ann)
    assert board.loc[board["player_id"] == daan, "form_rating"].iloc[0] == pytest.approx(o["form_rating"])


def test_stat_ranks_among_the_leaderboard(sample_board):
    """A2: the Stats page shows the player's place on a number among the leaderboard's players."""
    raw, players, orders, ann, daan = sample_board
    board = metrics.leaderboard(raw, players, orders=orders, annotations=ann)
    ranks = metrics.stat_ranks(board, daan)
    n = len(board)
    assert ranks["Matches"] == (1, n, "matches")                         # the page owner played the most
    by_rating = board.sort_values("rating_now").reset_index(drop=True)
    assert ranks["Latest rating"][0] == int(by_rating[by_rating["player_id"] == daan].index[0]) + 1
    better = (board["win_pct"] > board.loc[board["player_id"] == daan, "win_pct"].iloc[0]).sum()
    assert ranks["Win %"][0] == better + 1
    assert metrics.stat_ranks(board, -1) == {} and metrics.stat_ranks(board.head(0), daan) == {}
    assert [metrics.ordinal(i) for i in (1, 2, 3, 4, 11, 12, 13, 21, 22, 101, 111)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "101st", "111th"]


def test_leaderboard_gender_and_recency_filters(sample_board):
    """A3: filter on gender and on 'played since'."""
    board = _board(sample_board)
    men = metrics.filter_leaderboard(board, 1, gender="M")
    assert len(men) and (men["gender"] == "M").all()
    assert len(metrics.filter_leaderboard(board, 1, gender="F")) + len(men) <= len(board)
    cut = board["last_played"].sort_values().iloc[len(board) // 2]
    recent = metrics.filter_leaderboard(board, 1, played_since=cut)
    assert 0 < len(recent) < len(board) and (recent["last_played"] >= cut).all()
    assert len(metrics.filter_leaderboard(board, 1, played_since=str(cut.date()))) == len(recent)


@pytest.fixture()
def many_pages(page, retired_page, late_round_page, no_date_page, history_page, db_url):
    """(raw, players, orders, annotations) with every made-up page imported: full and partial histories,
    a late league round, retirements, matches without a list order, one note and one excluded match."""
    with db.session_scope(db_url) as s:
        for i, p in enumerate((page, retired_page, late_round_page, no_date_page, history_page)):
            res = importer.import_page(s, copy.deepcopy(p), f"{i}.html")
        mids = list(db.load_orders(s)[res.owner_player_id])
        db.upsert_annotation(s, mids[0], res.owner_player_id, side="L", note="wind")
        db.upsert_annotation(s, mids[1], res.owner_player_id, exclude=True)
        return db.load_matches_df(s), db.load_players_df(s), db.load_orders(s), db.load_annotations_df(s)


def test_everybodys_tables_in_one_pass_equal_the_player_tables(many_pages):
    """F12: the long table behind the leaderboard holds exactly what the other pages show per player."""
    raw, _, orders, ann = many_pages
    kw = dict(c=(1.6, 1.4, 1.6), annotations=ann, drop_excluded=True)
    long = metrics.match_tables(raw, orders=orders, **kw)
    text = {"rated_as": "", "side": "", "note": ""}         # empty text is None or NaN
    for pid, part in long.groupby("player_id"):
        one = metrics.player_table(raw, pid, orders=orders.get(pid), **kw)
        pd.testing.assert_frame_equal(part.drop(columns="player_id").reset_index(drop=True).astype(
            {k: object for k in text}).fillna(text), one.astype({k: object for k in text}).fillna(text),
            check_dtype=False)
    some = set(long["player_id"].unique()[:7])
    few = metrics.match_tables(raw, orders=orders, only=some, **kw)
    assert set(few["player_id"]) == some
    assert len(few) == int(long["player_id"].isin(some).sum())


def test_the_numbers_of_all_players_at_once_equal_those_of_one(many_pages):
    """F12: `summaries` does for everybody what the functions behind the other pages do for one table."""
    raw, _, orders, ann = many_pages
    long = metrics.match_tables(raw, orders=orders, annotations=ann, c=(1.6, 1.4, 1.6))
    board = metrics.summaries(long)
    assert set(board.index) == set(long["player_id"])
    for pid, t in long.groupby("player_id"):
        row, g, s = board.loc[pid], metrics.group_stats(t.assign(_all=0), "_all").iloc[0], metrics.streaks(t)
        same = lambda got, want: got == pytest.approx(want if want is not None else float("nan"), nan_ok=True)
        for col in ("matches", "wins", "losses", "win_pct", "net_gain", "total_performance", "avg_performance",
                    "avg_partner_rating", "avg_team_avg", "avg_opp_avg", "avg_expected", "avg_game_diff",
                    "games_won_pct", "player_perf_rating", "team_perf_rating"):
            assert same(row[col], g[col]), (pid, col)
        for col, want in metrics.performance_offsets(t).items():
            assert same(row[col], want), (pid, col)
        assert same(row["perf_rating"], metrics.period_performance(t))
        assert same(row["consistency"], metrics.consistency(t))
        assert same(row["wins_above_expected"], metrics.wins_above_expected(t))
        assert row["current_streak"] == (s["current_win"] or -s["current_loss"])
        assert row["longest_win_streak"] == s["longest_win"]
        assert same(row["last10_win_pct"], 100 * t.tail(10)["won"].mean())
        assert row["opponents_n"] == pd.concat([t["opp1_id"], t["opp2_id"]]).nunique()
        assert row["days_played"] == t["date"].dt.normalize().nunique()


def test_same_day_matches_follow_the_rating_chain():
    """Without a list order the matches of one day go where each starts at the rating the last one left."""
    t = pd.DataFrame({"season": "2025 - 2026", "seq": float("nan"), "date": pd.Timestamp("2026-01-10"),
                      "match_id": [1, 2, 3], "own_rating": [5.8, 6.0, 5.9], "rating_after": [5.7, 5.9, 5.8]})
    out = metrics.sort_chronological(t)
    assert list(out["match_id"]) == [2, 3, 1] and list(out["match_no"]) == [1, 2, 3]
