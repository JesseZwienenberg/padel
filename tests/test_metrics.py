import copy
from datetime import date

import pandas as pd
import pytest

import db
import importer
import metrics
import rating


def raw_match(mid, d, own, partner, opps, sets, winner, change, season="2025 - 2026", team=1):
    """One raw row with player 1 (+ partner 2) on `team`, opponents 3 and 4."""
    mine = {"p1": (1, "Me", own), "p2": (2, "Partner", partner)}
    theirs = {"p1": (3, "Opp A", opps[0]), "p2": (4, "Opp B", opps[1])}
    row = {"match_id": mid, "date": d, "season": season, "event_name": "Event", "draw": "HD5",
           "round": "R1", "match_code": "", "event_type": "tournament", "location": "",
           "duration_min": None, "sets": sets, "winner": winner, "reported_change": change,
           "walkover": False, "source_order": mid}
    for t, grp in ((team, mine), (3 - team, theirs)):
        for p, (pid, name, r) in grp.items():
            row[f"t{t}{p}_id"], row[f"t{t}{p}_name"] = pid, name
            row[f"t{t}{p}_rating"], row[f"t{t}{p}_gender"] = r, None
    return row


@pytest.fixture()
def sample_table(page, db_url):
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, copy.deepcopy(page), "daan.html")
        raw = db.load_matches_df(s)
        orders = db.load_orders(s)
        return raw, metrics.player_table(raw, res.owner_player_id, orders=orders[res.owner_player_id])


def test_sample_table(sample_table):
    raw, t = sample_table
    assert len(raw) == 62 and len(t) == 58            # walkovers are not in the table
    assert metrics.wl(t) == "34-24"
    assert not t["mismatch"].any()
    assert (t["gain"] - t["predicted_gain"]).abs().max() < 2e-4
    # chronological and chained: every start rating is the previous rating_after
    assert (t["own_rating"].iloc[1:].values - t["rating_after"].iloc[:-1].values).__abs__().max() < 1.5e-4
    assert t["rating_after"].iloc[-1] == pytest.approx(5.7310, abs=1e-4)
    assert t["own_rating"].iloc[0] == 6.3
    assert t["gain"].sum() == pytest.approx(6.3 - 5.7310, abs=1e-3)


def test_sample_row_values(sample_table):
    _, t = sample_table
    r = t[(t["date"] == "2026-10-18") & (t["partner"] == "Wout Roodborst")].iloc[0]
    assert r["result"] == "W" and r["sets"] == "2-6 6-2 6-2"
    assert (r["games_won"], r["games_lost"], r["game_diff"]) == (14, 10, 4)
    assert r["three_setter"] and r["lost_first_set_but_won"]
    assert r["gain"] == pytest.approx(0.0610) and r["rating_after"] == pytest.approx(5.7310)
    assert r["team_avg"] == pytest.approx((5.7920 + 7.4109) / 2)
    assert r["partner_minus_own"] == pytest.approx(7.4109 - 5.7920)
    assert r["expected"] > 0.5 and not r["upset"]


def test_super_tiebreak_columns(sample_table):
    _, t = sample_table
    won = t[(t["date"] == "2026-07-23") & (t["sets"] == "4-6 6-4 10-8")].iloc[0]
    assert won["super_tiebreak_won"] and not won["super_tiebreak_lost"]
    assert (won["games_won"], won["games_lost"]) == (11, 10)     # 4+6+1 vs 6+4+0
    assert won["lost_first_set_but_won"] and won["tiebreaks_won"] == 0
    lost = t[(t["date"] == "2026-06-12")].iloc[0]
    assert lost["sets"] == "6-3 6-7 8-10" and lost["super_tiebreak_lost"]
    assert lost["tiebreaks_lost"] == 1 and lost["gain"] == 0


def test_clamp_and_break_even():
    # favourites (us) win narrowly: nobody's rating moves, but we underperformed
    raw = pd.DataFrame([raw_match(1, date(2026, 3, 1), 4.0, 4.0, (7.0, 7.0), [(7, 6), (7, 6)], 1, 0.0)])
    r = metrics.player_table(raw, 1).iloc[0]
    assert r["gain"] == 0 and r["predicted_gain"] == 0 and not r["mismatch"]
    assert r["performance"] < 0 and r["clamp_effect"] == pytest.approx(r["performance"])
    assert r["break_even_margin"] > 2
    # the same match seen by an underdog who lost: a good loss that earned nothing
    o = metrics.player_table(raw, 3).iloc[0]
    assert o["result"] == "L" and o["gain"] == 0
    assert o["clamp_effect"] > 0 and o["clamp_effect"] == pytest.approx(o["performance"])
    assert not o["bad_loss"]
    assert list(metrics.apply_preset(metrics.player_table(raw, 3), "Good losses that earned nothing")["match_id"]) == [1]
    assert list(metrics.apply_preset(metrics.player_table(raw, 1), "Lucky escapes")["match_id"]) == [1]


def test_v_clamp_comeback_and_bagels_from_team_two():
    # we are team 2 and win 0-6 7-6 7-6 with fewer games: V clamps to 0
    raw = pd.DataFrame([raw_match(1, date(2026, 3, 1), 6.0, 6.0, (6.0, 6.0),
                                  [(6, 0), (6, 7), (6, 7)], 2, 0.0, team=2)])
    r = metrics.player_table(raw, 1).iloc[0]
    assert r["result"] == "W" and r["sets"] == "0-6 7-6 7-6"
    assert (r["games_won"], r["games_lost"], r["game_diff"]) == (14, 18, -4)
    assert r["lost_first_set_but_won"] and r["three_setter"]
    assert (r["tiebreaks_won"], r["bagels_against"], r["bagels_for"]) == (2, 1, 0)
    assert r["predicted_gain"] == 0 and r["score_s"] == 0.5 and r["performance"] == pytest.approx(0)


def test_upset_bad_loss_and_mismatch():
    rows = [
        raw_match(1, date(2026, 3, 1), 7.0, 7.0, (5.0, 5.0), [(6, 4), (6, 4)], 1, -0.2),      # upset, wrong change
        raw_match(2, date(2026, 3, 2), 5.0, 5.0, (7.0, 7.0), [(4, 6), (4, 6)], 2, None),      # bad loss, no change
    ]
    t = metrics.player_table(pd.DataFrame(rows), 1)
    assert list(t["upset"]) == [True, False] and list(t["bad_loss"]) == [False, True]
    assert list(t["mismatch"]) == [True, False]
    assert pd.isna(t["gain"].iloc[1])


def test_formula_columns_are_empty_before_the_cutoff_season():
    raw = pd.DataFrame([raw_match(1, date(2025, 3, 1), 6.0, 6.0, (6.0, 6.0), [(6, 2), (6, 2)], 1, -0.11,
                                  season="2024 - 2025")])
    r = metrics.player_table(raw, 1).iloc[0]
    assert r["gain"] == pytest.approx(0.11) and r["expected"] == pytest.approx(0.5)
    for col in ("predicted_gain", "performance", "clamp_effect", "break_even_margin", "match_perf_rating",
                "player_perf_rating", "team_perf_rating"):
        assert pd.isna(r[col])
    assert not r["mismatch"]


def test_streaks_form_and_same_date_order_without_seq():
    rows = [
        raw_match(1, date(2026, 3, 1), 6.00, 6.0, (6.0, 6.0), [(6, 2), (6, 2)], 1, -0.10),
        # same date, stored in the wrong order: the chain puts match 3 before match 2
        raw_match(2, date(2026, 3, 2), 5.80, 6.0, (6.0, 6.0), [(6, 2), (6, 2)], 1, -0.10),
        raw_match(3, date(2026, 3, 2), 5.90, 6.0, (6.0, 6.0), [(6, 2), (6, 2)], 1, -0.10),
        raw_match(4, date(2026, 3, 3), 5.70, 6.0, (6.0, 6.0), [(2, 6), (2, 6)], 2, -0.10),
    ]
    t = metrics.player_table(pd.DataFrame(rows), 1)
    assert list(t["match_id"]) == [1, 3, 2, 4]
    s = metrics.streaks(t)
    assert (s["current_win"], s["longest_win"], s["current_loss"]) == (0, 3, 1)
    assert metrics.form(t, 2) == {"n": 2, "record": "1-1", "net_gain": pytest.approx(0.0), "sequence": "WL"}


def test_aggregations(sample_table):
    raw, t = sample_table
    partners = metrics.partner_stats(t)
    assert partners["matches"].sum() == 58
    top = partners.iloc[0]
    assert top["partner"] == "Pepijn Merelveld" and top["wins"] + top["losses"] == top["matches"]
    opp = metrics.opponent_stats(t)
    assert opp["matches"].sum() == 116
    assert metrics.opponent_pair_stats(t)["matches"].sum() == 58
    split = metrics.partner_strength_split(t, [0.0])
    assert split["matches"].sum() == 58 and len(split) == 2
    months = metrics.monthly_stats(t)
    assert months["matches"].sum() == 58 and list(months["month"]) == sorted(months["month"])
    recs = {r["record"]: r for r in metrics.records(t)}
    assert recs["Peak rating"]["value"] == "5.6002"
    # shown as the change of the rating number: the best match lowered the rating by 0.2306
    assert recs["Biggest single improvement"]["value"] == "-0.2306"
    assert recs["Biggest single setback"]["value"] == "+0.2756"
    assert metrics.period_performance(t) < t["own_rating"].mean() + 1
    latest = metrics.latest_ratings(raw).set_index("name")
    assert latest.loc["Daan Duinroos", "rating"] == pytest.approx(5.7310, abs=1e-4)
    assert latest.loc["Thijs Boomklever", "rating"] == pytest.approx(6.0456, abs=1e-4)
    stats = metrics.summary_stats(t)
    assert stats["Record (W-L)"] == "34-24"


def test_improvers_common_opponents_head_to_head(sample_table):
    raw, t = sample_table
    latest = metrics.latest_ratings(raw)
    imp = metrics.improvers(t, latest, min_improvement=0.2)
    assert (imp["improvement"] >= 0.2).all()
    pepijn = int(t.loc[t["partner"] == "Pepijn Merelveld", "partner_id"].iloc[0])
    tj = metrics.player_table(raw, pepijn)
    common = metrics.common_opponents({"Daan": t, "Pepijn": tj})
    assert len(common) > 0 and "Daan: W-L" in common.columns
    against, together = metrics.head_to_head(t, pepijn)
    assert len(against) == 0 and len(together) == len(tj)


def test_entered_level_boundary_replaces_the_estimate():
    """FB6: level 5 entered at 5.7 is the level 5 / 6 boundary, also when it is the only row."""
    est = pd.DataFrame({"level": [4, 5], "low": [4.44, 5.75], "high": [4.86, 5.90], "estimate": [4.65, 5.825],
                        "n_better": [2, 3], "n_worse": [3, 1]})
    entered = pd.DataFrame({"year": [2025, 2026], "level": [5, 5], "max_rating": [5.6, 5.7]})
    b = metrics.level_bounds(est, entered).set_index("level")
    assert b.loc[5, "value"] == 5.7 and b.loc[5, "entered"]              # the newest year counts
    assert b.loc[4, "value"] == pytest.approx(4.65) and not b.loc[4, "entered"]
    pos = metrics.level_position(5.11, 5, b.reset_index())
    assert pos["up"]["level"] == 4 and pos["up"]["nearest"] == pytest.approx(0.25) and pos["up"]["farthest"] == pytest.approx(0.67)
    assert pos["down"] == {"level": 6, "nearest": pytest.approx(0.59), "farthest": pytest.approx(0.59), "entered": True}
    assert metrics.level_position_text(pos) == "about 0.25 to 0.67 short of level 4 · 0.5900 clear of level 6"
    assert metrics.level_position_text(metrics.level_position(5.75, 5, b.reset_index())).endswith("0.0500 into level 6")
    only = metrics.level_bounds(est.head(0), entered.tail(1))
    assert metrics.level_position_text(metrics.level_position(5.11, 5, only)) == "0.5900 clear of level 6"
    assert metrics.level_position_text(metrics.level_position(5.11, 6, only)) == "0.5900 into level 5"
    assert metrics.level_position(None, 5, only) == {"up": None, "down": None}


def test_change_text_shows_the_change_of_the_rating_number():
    # a gain of +0.3186 (improvement) is the rating number going down by 0.3186
    assert metrics.change_text(0.3186) == "-0.3186"
    assert metrics.change_text(-0.0736) == "+0.0736"
    assert metrics.change_text(0.0) == metrics.change_text(-0.0) == metrics.change_text(0.00001) == "0.0000"
    assert metrics.change_text(None) == metrics.change_text(float("nan")) == "–"
    assert metrics.change_text(0.25, digits=2) == "-0.25"
    assert metrics.change_tone(0.3186) == "win" and metrics.change_tone(-0.0736) == "loss"
    assert metrics.change_tone(0.00001) is None and metrics.change_tone(float("nan")) is None


def test_summary_stats_show_changes(sample_table):
    _, t = sample_table
    stats = metrics.summary_stats(t)
    assert stats["Net rating change"] == metrics.change_text(t["gain"].sum())
    assert stats["Net rating change"].startswith("-")          # the sample season is an improvement


def test_player_and_team_performance_ratings_per_match(sample_table):
    _, t = sample_table
    d = t.dropna(subset=["score_s"])
    assert len(d) == len(t)                      # every sample match is rated
    for r in d.itertuples():
        x = r.match_perf_rating - r.own_rating    # the team's offset; the original rating is unchanged
        assert r.match_perf_rating == pytest.approx(
            rating.match_performance_rating(r.score_s, r.own_rating, r.team_avg, r.opp_avg))
        assert r.player_perf_rating == pytest.approx(r.own_rating + 2 * x)
        assert r.team_perf_rating == pytest.approx((r.own_rating + r.partner_rating) / 2 + x)


def test_period_performance_ratings(sample_table):
    _, t = sample_table
    prs = metrics.period_performance_ratings(t)
    assert prs.shared == pytest.approx(metrics.period_performance(t))
    x = prs.shared - t["own_rating"].mean()
    assert prs.player == pytest.approx(t["own_rating"].mean() + 2 * x)
    assert prs.team == pytest.approx(((t["own_rating"] + t["partner_rating"]) / 2).mean() + x)
    assert metrics.period_performance_ratings(t.iloc[0:0]) is None


def test_performance_ratings_in_aggregations(sample_table):
    _, t = sample_table
    partners = metrics.partner_stats(t)
    top = partners.iloc[0]
    prs = metrics.period_performance_ratings(t[t["partner_id"] == top["partner_id"]])
    assert top["player_perf_rating"] == pytest.approx(prs.player)
    assert top["team_perf_rating"] == pytest.approx(prs.team)
    assert metrics.season_stats(t)["team_perf_rating"].iloc[0] == pytest.approx(
        metrics.period_performance_ratings(t).team)
    stats = metrics.summary_stats(t)
    assert stats["Player performance rating"] == f"{metrics.period_performance_ratings(t).player:.2f}"
    assert stats["Team performance rating"] == f"{metrics.period_performance_ratings(t).team:.2f}"
    recs = {r["record"]: r for r in metrics.records(t)}
    assert "Best player performance rating" not in recs       # single-match player version: off the scale
    assert recs["Best team performance rating"]["value"] == f"{t['team_perf_rating'].min():.2f}"
    # older seasons: no formula, so no performance ratings, and the aggregations still work
    old = t.assign(score_s=float("nan"))
    assert metrics.period_performance_ratings(old) is None
    assert metrics.group_stats(old, "season")["team_perf_rating"].isna().all()


def test_losing_streaks():
    t = pd.DataFrame({"won": [True, False, False, True, False, False, False],
                      "date": pd.date_range("2026-03-01", periods=7)})
    s = metrics.streaks(t)
    assert (s["longest_win"], s["current_win"]) == (1, 0)
    assert (s["longest_loss"], s["current_loss"]) == (3, 3)
    assert s["longest_loss_from"] == pd.Timestamp("2026-03-05") and s["longest_loss_to"] == pd.Timestamp("2026-03-07")


def test_low_point_records(sample_table):
    _, t = sample_table
    recs = {r["record"]: r for r in metrics.records(t)}
    assert all(r["good"] in (True, False, None) for r in recs.values())
    lows = {name for name, r in recs.items() if r["good"] is False}
    assert lows == {"Worst loss (lost as the biggest favourite)", "Weakest team lost to", "Heaviest defeat",
                    "Biggest single setback", "Worst match performance rating",
                    "Worst team performance rating", "Longest losing streak", "Worst rating"}
    losses = t[~t["won"]]
    assert recs["Worst loss (lost as the biggest favourite)"]["value"] == f"{losses['expected'].max():.0%}"
    assert recs["Weakest team lost to"]["value"] == f"{losses['opp_avg'].max():.4f}"
    worst = losses.loc[losses["game_diff"].idxmin()]
    assert recs["Heaviest defeat"]["value"] == f"{worst['games_won']}-{worst['games_lost']}"
    for col, label in (("match_perf_rating", "match"), ("team_perf_rating", "team")):
        assert recs[f"Worst {label} performance rating"]["value"] == metrics.perf_text(t[col].max())
        assert recs[f"Best {label} performance rating"]["value"] == metrics.perf_text(t[col].min())
    assert recs["Worst rating"]["value"] == f"{t['rating_after'].max():.4f}"
    longest = run = 0
    for won in t["won"]:
        run = 0 if won else run + 1
        longest = max(longest, run)
    assert recs["Longest losing streak"]["value"] == f"{longest}"


def test_stats_page_values(sample_table):
    _, t = sample_table
    items = metrics.stats(t)
    assert [s for s in dict.fromkeys(i["section"] for i in items)] == [
        "Opponents", "Partners", "Your team", "Your rating", "Results", "By rating gap", "By situation",
        "By round", "By category",
        "Rating changes", "Performance", "Activity"]
    by = {i["stat"]: i for i in items}
    assert len(by) == len(items)                                    # every stat once
    opp = pd.concat([t["opp1_rating"], t["opp2_rating"]])
    assert by["Avg opponent rating"]["value"] == f"{opp.mean():.2f}"
    assert by["Avg opponent rating"]["detail"] == f"median {opp.median():.2f}"
    assert by["Avg partner rating"]["value"] == f"{t['partner_rating'].mean():.2f}"
    assert by["Avg team rating"]["value"] == f"{((t['own_rating'] + t['partner_rating']) / 2).mean():.2f}"
    assert by["Strongest team faced"]["value"] == f"{((t['opp1_rating'] + t['opp2_rating']) / 2).min():.2f}"
    assert by["Start rating"]["value"] == "6.3000" and by["Latest rating"]["value"] == "5.7310"
    assert "Best rating" not in by and "Avg opponent team" not in by      # on Records / a duplicate (I8)
    assert by["Win %"]["value"] == "59%" and by["Win %"]["detail"] == "34-24"
    fav = t[t["expected"] > 0.5]
    assert by["Win % as favourite"]["detail"] == f"{int(fav['won'].sum())}-{len(fav) - int(fav['won'].sum())}"
    assert by["Wins above expected"]["value"] == f"{34 - t['win_chance'].sum():+.1f}"
    assert by["Net change"]["value"] == metrics.change_text(t["gain"].sum()) and by["Net change"]["tone"] == "win"
    assert by["Clamp rule, net"]["value"] == metrics.change_text(-t["clamp_effect"].sum())
    assert by["Player performance rating"]["value"] == f"{metrics.period_performance_ratings(t).player:.2f}"
    assert by["Matches"]["value"] == "58"
    per_day = t.groupby(t["date"].dt.normalize()).size()
    assert by["Most matches in one day"]["value"] == f"{per_day.max()}"
    assert by["Comebacks"]["value"] == f"{int(t['lost_first_set_but_won'].sum())}"
    assert metrics.stats(t.iloc[0:0]) == []
    # an older season without the formula: no performance ratings, nothing breaks
    old = t.assign(score_s=float("nan"), player_perf_rating=float("nan"), clamp_effect=float("nan"))
    old_by = {i["stat"]: i for i in metrics.stats(old)}
    assert old_by["Player performance rating"]["value"] == "–" and "Clamp rule, net" not in old_by


def split_table(matches, me=5.0, partner=5.0):
    """Player 1's table from (match id, date, (opp ids), (opp ratings), sets, won) rows; the change is 0."""
    rows = []
    for mid, day, ids, opps, sets, won in matches:
        games = [tuple(map(int, x.split("-"))) for x in sets.split()]
        r = raw_match(mid, pd.Timestamp(day), me, partner, opps, games, 1 if won else 2, 0.0)
        r["t2p1_id"], r["t2p2_id"] = ids
        rows.append(r)
    return metrics.player_table(pd.DataFrame(rows), 1)


def test_stats_splits_add_up(sample_table):
    """Every group of 'By rating gap' and 'By situation' against a count made the long way round."""
    _, t = sample_table
    items = metrics.stats(t)
    by = {i["stat"]: i for i in items}
    d = t["opp_avg"] - t["team_avg"]
    seen, familiar, days, later = set(), [], set(), []
    for r in t.sort_values(["date", "match_no"]).itertuples():
        familiar += [r.match_id] if {r.opp1_id, r.opp2_id} & seen else []
        later += [r.match_id] if r.date in days else []
        seen |= {r.opp1_id, r.opp2_id}
        days.add(r.date)
    apart = (t["opp1_rating"] - t["opp2_rating"]).abs()
    groups = {"Clear favourite": d > 0.25, "About even": d.between(-0.25, 0.25), "Clear underdog": d < -0.25,
              "First match of the day": ~t["match_id"].isin(later), "Later that day": t["match_id"].isin(later),
              "New opponents": ~t["match_id"].isin(familiar), "Familiar opponents": t["match_id"].isin(familiar),
              "Even pairs": apart < 0.5, "Uneven pairs": apart >= 0.5}
    assert [i["stat"] for i in items if i["section"] in ("By rating gap", "By situation")] == list(groups)
    for stat, mask in groups.items():
        g = t[mask]
        assert len(g) >= metrics.SPLIT_MIN_MATCHES, stat
        assert by[stat]["value"] == f"{100 * g['won'].mean():.0f}%", stat
        assert by[stat]["detail"] == f"{metrics.wl(g)} · perf. {metrics.change_text(g['performance'].mean())}", stat
        assert by[stat]["detail_tone"] == metrics.change_tone(g["performance"].mean()), stat
    assert by["Typical rating gap"]["value"] == f"{d.abs().median():.2f}"
    won_first = t[t["sets"].str.match(r"(7-[56]|6-[0-4]) ")]
    assert by["After winning the first set"]["detail"] == f"won {int(won_first['won'].sum())} of {len(won_first)}"
    # without the formula (an older season) the groups keep their record and have no performance
    old = {i["stat"]: i for i in metrics.stats(t.assign(performance=float("nan"), match_perf_rating=float("nan")))}
    assert old["Clear favourite"]["detail"] == metrics.wl(t[d > 0.25]) and old["Consistency"]["value"] == "–"


def test_stats_splits_need_enough_matches():
    t = split_table([(i, f"2026-01-0{i}", (3, 4), (6.0, 6.0), "6-4 6-4", True) for i in range(1, 5)])
    by = {i["stat"]: i for i in metrics.stats(t)}
    assert (by["Clear favourite"]["value"], by["Clear favourite"]["detail"]) == ("–", "4-0 · needs 5 matches")
    assert by["Clear underdog"]["detail"] == "0-0 · needs 5 matches"
    assert (by["Consistency"]["value"], by["Consistency"]["detail"]) == ("–", "needs 10 rated matches")


def test_gap_and_pair_edges():
    """A gap of exactly 0.25 is still about even; opponents exactly 0.5 apart are an uneven pair."""
    t = split_table([(i, f"2026-01-0{i}", (3, 4), (5.0, 5.5), "6-4 6-4", True) for i in range(1, 7)])
    by = {i["stat"]: i for i in metrics.stats(t)}
    assert by["About even"]["value"] == "100%" and by["Uneven pairs"]["value"] == "100%"
    assert by["Even pairs"]["detail"].startswith("0-0") and by["Clear favourite"]["detail"].startswith("0-0")
    assert by["Typical rating gap"]["value"] == "0.25"


def test_faced_before_and_later_that_day():
    t = split_table([(1, "2025-10-01", (3, 4), (5, 5), "6-4 6-4", True), (2, "2026-01-02", (5, 6), (5, 5), "6-4 6-4", True),
                     (3, "2026-01-02", (6, 7), (5, 5), "6-4 6-4", True), (4, "2026-01-03", (4, 8), (5, 5), "6-4 6-4", True)])
    t = t.sort_values("match_id")
    assert list(metrics.faced_before(t)) == [False, False, True, True]
    assert list(metrics.later_that_day(t)) == [False, False, True, False]
    # with only the later matches picked, the opponent of October still counts as met before
    picked = t[t["match_id"] > 1]
    assert list(metrics.faced_before(picked)) == [False, True, False]
    assert list(metrics.faced_before(picked, t)) == [False, True, True]
    # a round played late is processed first: the calendar decides who was met first
    late = t[t["match_id"].isin([2, 3])].assign(match_no=[1, 2], date=[pd.Timestamp("2026-02-01"), pd.Timestamp("2026-01-02")])
    assert dict(zip(late["match_id"], metrics.faced_before(late))) == {2: True, 3: False}


def test_after_winning_the_first_set_leaves_out_one_set_matches():
    t = split_table([(1, "2026-01-01", (3, 4), (5, 5), "9-5", True), (2, "2026-01-02", (3, 4), (5, 5), "6-4 6-4", True),
                     (3, "2026-01-03", (3, 4), (5, 5), "6-4 4-6 8-10", False), (4, "2026-01-04", (3, 4), (5, 5), "4-6 6-4 10-8", True)])
    by = {i["stat"]: i for i in metrics.stats(t)}
    assert (by["After winning the first set"]["value"], by["After winning the first set"]["detail"]) == ("50%", "won 1 of 2")


def test_consistency():
    t = pd.DataFrame({"own_rating": [5.0] * 10, "match_perf_rating": [5.0 + x for x in (-9, -.4, -.3, -.2, -.1, .1, .2, .3, .4, 9)]})
    assert metrics.consistency(t) == pytest.approx(0.3)        # the two freak matches do not decide it
    assert metrics.consistency(t.assign(own_rating=t["own_rating"] - 1)) == pytest.approx(0.3)   # always 1 worse: as steady
    assert metrics.consistency(t.head(9)) is None


# ------------------------------------------------------------------ one match (A4)

def _one_match(sets, winner, change, season="2025 - 2026", retired=None, genders="MMMM"):
    row = {"match_id": 7, "date": pd.Timestamp("2026-03-01"), "season": season, "event_name": "Toernooi", "draw": "HD 5",
           "round": "Finale", "event_type": "tournament", "location": "", "duration_min": None, "sets": sets,
           "winner": winner, "reported_change": change, "walkover": False, "retired": retired}
    for i, (slot, r) in enumerate((("t1p1", 5.0), ("t1p2", 6.0), ("t2p1", 5.4), ("t2p2", 6.0))):
        row |= {f"{slot}_id": i + 1, f"{slot}_name": "ABCD"[i], f"{slot}_gender": genders[i], f"{slot}_rating": r}
    return pd.DataFrame([row])


def test_match_detail_ratings_steps_and_margins():
    from padel import rating
    p = rating.predict([5.0, 6.0], [5.4, 6.0], [(6, 4), (6, 3)], winner="a")
    raw = _one_match([(6, 4), (6, 3)], 1, round(p.change_a, 4))
    d = metrics.match_detail(raw, 7, 4)                    # from the losing side, the second player of team 2
    assert not d["won"] and d["sets"] == "4-6 3-6" and not d["check"]
    ours, theirs = d["teams"]
    assert [x["name"] for x in ours] == ["D", "C"] and [x["name"] for x in theirs] == ["A", "B"]
    assert ours[0]["before"] == 6.0 and ours[0]["after"] == pytest.approx(6.0 - round(p.change_a, 4))
    assert theirs[0]["after"] == pytest.approx(5.0 + round(p.change_a, 4))
    steps = {s["label"]: s for s in d["steps"]}
    assert steps["Winners' average"]["value"] == "5.5000" and steps["Rating gap"]["value"] == "+0.2000"
    assert steps["Expected score of the winners"]["value"] == f"{p.expected_winner:.1%}"
    assert steps["Actual score of the winners"]["value"] == f"{0.5 + 5 / 24:.1%}"
    assert steps["Change for the winners"]["gain"] == pytest.approx(-p.raw)
    assert steps["Official change"]["gain"] == pytest.approx(-round(p.change_a, 4))
    assert "After the rule" not in steps
    played = [m for m in d["margins"] if m["played"]]
    assert len(played) == 1 and played[0]["margin"] == 5
    assert played[0]["gain_if_lost"] == pytest.approx(ours[0]["gain"], abs=1e-4)      # our side of the table
    assert d["win_chance"] < d["expected"] < 0.5


def test_match_detail_of_the_special_cases():
    # a favourite's narrow win: the rule keeps the winners from getting worse
    d = metrics.match_detail(_one_match([(7, 6), (0, 6), (10, 8)], 1, 0.0), 7, 1)
    steps = {s["label"]: s for s in d["steps"]}
    assert steps["After the rule"]["gain"] == 0.0 and steps["Change for the winners"]["gain"] < 0
    assert "Fewer games than the losers counts as 0" in steps["Actual score of the winners"]["how"]
    assert "super tiebreak is one game" in steps["Actual score of the winners"]["how"]
    # a retirement says what it was rated as; a gender bonus is in the average
    d = metrics.match_detail(_one_match([(6, 4), (3, 1)], 1, -0.2, retired=True, genders="MFMM"), 7, 1, c=1.6)
    steps = {s["label"]: s for s in d["steps"]}
    assert "rated as 6-4 6-1 after the retirement" in steps["Actual score of the winners"]["how"]
    assert "0.8000 for more women" in steps["Winners' average"]["how"] and steps["Winners' average"]["value"] == "6.3000"
    # a season before the formula: no change is worked out, and no other margins
    d = metrics.match_detail(_one_match([(6, 4), (6, 3)], 1, -0.1, season="2023 - 2024"), 7, 1)
    assert not d["formula"] and d["margins"] == [] and "2025 - 2026" in d["steps"][-1]["how"]
    # without a rating there is nothing to work out, and a walkover has no detail
    raw = _one_match([(6, 4), (6, 3)], 1, None)
    raw["t2p1_rating"] = float("nan")
    d = metrics.match_detail(raw, 7, 1)
    assert d["steps"] == [] and d["expected"] is None and d["teams"][0][0]["after"] is None
    assert metrics.match_detail(raw.assign(walkover=True), 7, 1) is None
    assert metrics.match_detail(raw, 8, 1) is None and metrics.match_detail(raw, 7, 99) is None
    assert metrics.match_owner(raw, 7, [2, 3, 4]) == 1 and metrics.match_owner(raw, 7, [2, 3]) is None
