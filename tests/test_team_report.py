"""The team report on Scouting: a pair of opponents as the database knows them, and the win chance on form."""
import pandas as pd
import pytest

from padel import metrics


def raw(*matches) -> pd.DataFrame:
    """(day, (a, b), (c, d), winner): every player rated 6.0, won 6-4 6-4."""
    rows = []
    for n, (day, t1, t2, winner) in enumerate(matches, start=1):
        row = {"match_id": n, "date": pd.Timestamp(day), "season": "2026-2027", "event_name": "T", "draw": "HD5",
               "round": "1", "event_type": "tournament", "winner": winner, "walkover": False, "reported_change": None,
               "sets": [(6, 4), (6, 4)] if winner == 1 else [(4, 6), (4, 6)]}
        for slot, pid in zip(("t1p1", "t1p2", "t2p1", "t2p2"), (*t1, *t2)):
            row |= {f"{slot}_id": pid, f"{slot}_name": f"P{pid}", f"{slot}_rating": 6.0, f"{slot}_gender": "M"}
        rows.append(row)
    return pd.DataFrame(rows)


ME, MATE, A, B = 1, 2, 3, 4
RAW = raw(("2026-10-01", (ME, MATE), (A, B), 1),        # the four of us
          ("2026-10-02", (A, 9), (ME, 8), 1),           # me against one of them
          ("2026-10-03", (MATE, 7), (B, 9), 2),         # my partner against one of them
          ("2026-10-04", (ME, 7), (5, 6), 1),           # 5 and 6: faced by both sides
          ("2026-10-05", (A, B), (5, 6), 2),
          ("2026-10-06", (A, 5), (B, 6), 1),            # against each other: no common opponent comes of it
          ("2026-10-07", (ME, 5), (MATE, 10), 1), ("2026-10-08", (A, 7), (10, 11), 1))


def table(pid):
    return metrics.player_table(RAW, pid)


def report(theirs=(A, B)):
    return metrics.team_report({p: table(p) for p in (ME, MATE)}, {p: table(p) for p in theirs})


def test_together_and_meetings():
    r = report()
    assert sorted(r["together"]["match_id"]) == [1, 5] and metrics.wl(r["together"]) == "0-2"
    assert r["pair_offset"] is None                      # two matches are too few to say
    m = r["meetings"].set_index("match_id")
    assert {i: (m.at[i, "result"], m.at[i, "who_ids"], bool(m.at[i, "both"])) for i in m.index} == {
        1: ("W", (ME, MATE), True), 2: ("L", (ME,), False), 3: ("L", (MATE,), False)}


def test_common_opponents_count_every_match_once():
    common = report()["common"].set_index("opp_id")
    # 9 was only ever our opponent, 10 only through me against my own partner
    assert {i: (common.at[i, "us"], common.at[i, "them"]) for i in common.index} == {5: ("1-0", "0-1"), 6: ("1-0", "0-1")}


def test_pair_offset_from_five_matches():
    played = raw(*[(f"2026-10-0{d}", (A, B), (5, 6), 1) for d in range(1, 6)])
    t = {p: metrics.player_table(played, p) for p in (A, B)}
    assert metrics.team_report({ME: table(ME)}, t)["pair_offset"] < 0        # won more than expected: stronger


@pytest.mark.parametrize("theirs", [(), (A,)])
def test_opponents_who_are_not_in_the_database(theirs):
    r = report(theirs)
    assert r["together"].empty and r["pair_offset"] is None
    assert sorted(r["meetings"]["match_id"]) == ([1, 2] if theirs else [])


def test_form_win_chance():
    ours = [(6.0, None), (6.0, float("nan"))]
    even = metrics.form_win_chance(ours, [(6.0, 6.0), (6.0, None)])
    assert even == pytest.approx(0.5)
    assert metrics.form_win_chance(ours, [(6.0, 5.6), (6.0, None)]) < 0.5       # they play better than their rating
    assert metrics.form_win_chance([(6.0, 5.5), (6.0, None)], [(6.0, 6.0), (6.0, 6.0)]) > 0.5
    assert metrics.form_win_chance(ours, [(6.0, None), (6.0, None)]) is None    # nothing known of their form
