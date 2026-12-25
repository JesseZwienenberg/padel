"""The Tournaments page: matches put together per event, how far someone got, and one event as a story."""
import copy

import pandas as pd
import pytest
from nicegui import ui
from nicegui.testing import User

from padel import db, importer, metrics
from padel import ui as kit


def raw(*matches) -> pd.DataFrame:
    """(day, event, draw, round, winner[, walkover]) for A and B against C and D."""
    rows = []
    for i, (day, event, draw, rnd, winner, *wo) in enumerate(matches):
        row = {"match_id": 50 + i, "date": pd.Timestamp(day), "season": "2025 - 2026", "event_name": event, "draw": draw,
               "round": rnd, "event_type": "league" if "competitie" in event else "tournament", "location": "Hal - Baan 1",
               "duration_min": 60, "sets": [] if wo else [(6, 4), (6, 4)] if winner == 1 else [(4, 6), (4, 6)],
               "winner": winner, "reported_change": -0.1, "walkover": bool(wo), "retired": False}
        for n, slot in enumerate(("t1p1", "t1p2", "t2p1", "t2p2"), 1):
            row |= {f"{slot}_id": n, f"{slot}_name": "ABCD"[n - 1], f"{slot}_gender": "M", f"{slot}_rating": 6.0}
        rows.append(row)
    return pd.DataFrame(rows)


def events_of(r, player=1):
    return metrics.events(metrics.player_table(r, player), metrics.walkovers_of(r, player))


@pytest.mark.parametrize("stages, text", [
    ([("Group", True), ("Group", False)], "Group stage"),
    ([("Group", True), ("Quarter-final", False)], "Quarter-final"),
    ([("Quarter-final", True), ("Semi-final", True), ("Final", True)], "Winner"),
    ([("Semi-final", True), ("Final", False)], "Runner-up"),
    ([("Group", True), ("Semi-final", True)], "Won the semi-final"),        # the final itself is not here
    ([("Round not known", True), ("Round not known", False)], "Round not known"),
    ([("Group", True), ("Round not known", False)], "Round not known"),     # perhaps a knock-out match: no guess
    ([("League", True)], "League"),
])
def test_reached(stages, text):
    assert metrics.reached(stages)[0] == text


def test_further_is_a_higher_rank():
    order = [[("Round not known", True)], [("Group", True)], [("Last 16", False)], [("Last 16", True)],
             [("Quarter-final", False)], [("Semi-final", False)], [("Semi-final", True)], [("Final", False)], [("Final", True)]]
    ranks = [metrics.reached(s)[1] for s in order]
    assert ranks == sorted(ranks) and len(set(ranks)) == len(ranks)


def test_the_same_name_a_year_later_is_another_event():
    ev = events_of(raw(("2025-06-01", "Open Hal", "Padel HD6", "Finale", 1), ("2026-06-01", "Open Hal", "Padel HD5 - Groep A", "Ronde 1", 2),
                       ("2026-06-03", "Open Hal", "Padel HD5 - Groep A", "Ronde 2", 1)))
    assert list(ev["last"]) == [pd.Timestamp("2026-06-03"), pd.Timestamp("2025-06-01")]        # newest first
    assert list(ev["matches"]) == [2, 1] and list(ev["reached"]) == ["Group stage", "Winner"]
    assert list(ev["titles"]) == [0, 1] and list(ev["key"]) == [51, 50]


def test_two_categories_in_one_event():
    r = raw(("2026-06-01", "Open Hal", "Padel HD5 - Groep A", "Ronde 1", 2), ("2026-06-02", "Open Hal", "Padel HD6 - Groep B", "Ronde 1", 1),
            ("2026-06-03", "Open Hal", "Padel HD6", "Finale", 1))
    ev = events_of(r)
    assert len(ev) == 1 and ev["reached"][0] == "HD5: Group stage · HD6: Winner" and ev["classes"][0] == "HD5, HD6"
    assert ev["net_gain"][0] == pytest.approx(0.1) and ev["wins"][0] == 2
    story = metrics.event_story(metrics.player_table(r, 1), 52)
    assert [p["class"] for p in story["parts"]] == ["HD5", "HD6"] and len(story["matches"]) == 3
    assert list(story["matches"]["stage"]) == ["Group, round 1", "Group, round 1", "Final"]
    # the other side of the same matches
    assert events_of(r, 3)["reached"][0] == "HD5: Group stage · HD6: Runner-up"


def test_a_walkover_counts_for_how_far_but_not_as_a_match():
    r = raw(("2026-06-01", "Open Hal", "Padel HD5", "Halve finale", 1), ("2026-06-02", "Open Hal", "Padel HD5", "Finale", 1, "wo"))
    ev = events_of(r)
    assert ev["matches"][0] == 1 and ev["reached"][0] == "Winner"
    part = metrics.event_story(metrics.player_table(r, 1), 50, metrics.walkovers_of(r, 1))["parts"][0]
    assert len(part["walkovers"]) == 1 and bool(part["walkovers"]["won"].iloc[0])
    assert events_of(r, 4)["reached"][0] == "Runner-up"


def test_nothing_to_show():
    assert metrics.events(metrics.player_table(raw(), 1)).empty
    assert metrics.event_story(metrics.player_table(raw(("2026-06-01", "Open Hal", "", "", 1)), 1), 999) is None


def test_every_match_is_in_one_event(page, db_url):
    with db.session_scope(db_url) as s:
        me = importer.import_page(s, copy.deepcopy(page), "daan.html").owner_player_id
        r = db.load_matches_df(s)
    t = metrics.player_table(r, me)
    ev = metrics.events(t, metrics.walkovers_of(r, me))
    assert ev["matches"].sum() == len(t) and ev["wins"].sum() == t["won"].sum()
    assert ev["net_gain"].sum() == pytest.approx(t["gain"].sum())
    finals = t[t["round"] == "Finale"]
    assert ev["titles"].sum() >= finals["won"].sum()


# ------------------------------------------------------------------ the page

@pytest.fixture()
def filled(page, db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(page), "daan.html")
    kit.refresh()
    yield db_url
    kit.refresh()


async def test_the_list_and_a_story(filled, user: User):
    await user.open("/events")
    await user.should_see("Titles")
    table = next(iter(user.find(marker="events-table").elements))
    row = table.rows[0]
    assert row["_key"] and "_s_reached" in row and row["_line"]
    c = kit.ctx()
    best = metrics.events(c.table(c.me_id), metrics.walkovers_of(c.raw, c.me_id)).sort_values("reached_rank").iloc[-1]
    await user.open(f"/events?match={best['key']}")
    await user.should_see(best["event"])
    await user.should_see("Performance rating")
    await user.should_see("Tap a match for the details.")
    await user.should_not_see("From the side of")


async def test_a_story_from_someone_elses_side(filled, user: User):
    c = kit.ctx()
    t = c.table(c.me_id)
    first = t.iloc[0]
    await user.open(f"/events?match={first['match_id']}&id={first['opp1_id']}")
    await user.should_see("From the side of")
    await user.should_see(first["opp1"])
    await user.open("/events")                                          # and it is still about me here
    assert any(e.value == c.me_id for e in user.find(kind=ui.select).elements)
    await user.open("/events?match=999999")
    await user.should_see("not in this player's matches")
