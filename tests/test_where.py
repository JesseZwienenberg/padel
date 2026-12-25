"""Stage and category of a match, and what Stats makes of them."""
import copy

import pandas as pd
import pytest
from nicegui.testing import User

from padel import db, importer, metrics
from padel import ui as kit


@pytest.mark.parametrize("draw, round_name, kind, stage", [
    ("Padel HD5 - Groep E", "Ronde 2", "tournament", "Group"),
    ("Padel HD5 - HD5 B", "Ronde 1", "tournament", "Group"),
    ("Padel HD5", "Ronde 3", "tournament", "Group"),            # the new page leaves the group's name out
    ("Padel HD6 - Groep A", "", "tournament", "Group"),
    ("Padel HD5", "Ronde van 16", "tournament", "Last 16"),
    ("Padel HD5", "Ronde van 32", "tournament", "Last 32"),
    ("Padel HD5", "Kwartfinale", "tournament", "Quarter-final"),
    ("Padel HD5", "Halve finale", "tournament", "Semi-final"),
    ("Padel HD5", "Finale", "tournament", "Final"),
    ("Padel HD5", "Troostfinale", "tournament", "Round not known"),     # not the final
    ("Padel HD6", "", "tournament", "Round not known"),
    (None, None, "tournament", "Round not known"),
    ("Padel Vrijdag Avond (4D) – 4e klasse – Afdeling 50", "Ronde 2", "league", "League"),
])
def test_stage(draw, round_name, kind, stage):
    assert metrics.match_stage(draw, round_name, kind) == stage
    assert stage in metrics.STAGES


def test_category_and_class():
    assert metrics.match_category("Padel HD5 - Groep E", "Open Toernooi") == "Men's"
    assert metrics.match_category("Padel GD6", "") == "Mixed"
    assert metrics.match_category("Padel DD7", "") == "Women's"
    assert metrics.match_category("Padel Zondag (4D) – 2e klasse", "") == "Open or not known"
    assert metrics.match_class("Padel HD5 - Groep E") == metrics.match_class("Padel HD 5") == "HD5"
    assert metrics.match_class("Padel D5 - Groep A") == "D5"
    assert metrics.match_class("Padel Zondag (4D) – 2e klasse") == "Zondag (4D) – 2e klasse"
    assert metrics.match_class(None) == ""


@pytest.fixture()
def table(page, db_url):
    with db.session_scope(db_url) as s:
        me = importer.import_page(s, copy.deepcopy(page), "daan.html").owner_player_id
        return db.load_matches_df(s), metrics.player_table(db.load_matches_df(s), me)


def test_stats_by_round_and_category(table):
    raw, t = table
    rows = {(r["section"], r["stat"]): r for r in metrics.stats(t, t)}
    stage = pd.Series([metrics.match_stage(*x) for x in zip(t["draw"], t["round"], t["event_type"])])
    group = t[(stage == "Group").to_numpy()]
    tile = rows[("By round", "Group matches")]
    assert tile["value"] == f"{100 * group['won'].mean():.0f}%" and tile["detail"].startswith(metrics.wl(group))
    finals = t[(stage == "Final").to_numpy()]
    assert rows[("By round", "Finals")]["value"] == (metrics.wl(finals) if len(finals) else "–")
    # every match is in one group of rounds
    counted = sum((stage == x).sum() for x in metrics.STAGES)
    assert counted == len(t)


async def test_stats_page_shows_them(page, db_url, user: User, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(page), "daan.html")
    kit.refresh()
    await user.open("/stats")
    for text in ("By round", "Semi-finals and finals", "By category", "Men's"):
        await user.should_see(text)
    kit.refresh()
