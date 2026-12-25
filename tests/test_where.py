"""Stage, category, club and length of a match, and what Stats makes of them."""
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


def test_clubs():
    club = metrics.match_club
    assert club("Padelplein Duinhaven - Baan 3") == club("Padelplein Duinhaven, Baan 3") == "Padelplein Duinhaven"
    assert club("Sporthal Kraanvoort - Baan 5 - Sportief") == "Sporthal Kraanvoort"
    assert club("A,B, van Eikpark - Baan 1") == "A,B, van Eikpark"
    assert club("Tennis & Padel Hazelveld") == "Tennis & Padel Hazelveld"
    assert club("Padel - Padelbaan 1") is club("Baan 3") is club("") is club(None) is None
    names = metrics.club_names(pd.Series(["AB van Eikpark - Baan 3", "A,B, van Eikpark - Baan 1", "", "AB van Eikpark"]))
    assert names[0] == names[1] == names[3] == "AB van Eikpark" and pd.isna(names[2])


@pytest.fixture()
def table(page, db_url):
    with db.session_scope(db_url) as s:
        me = importer.import_page(s, copy.deepcopy(page), "daan.html").owner_player_id
        return db.load_matches_df(s), metrics.player_table(db.load_matches_df(s), me)


def test_lengths_nobody_played_are_left_out(table):
    raw, t = table
    raw = raw.copy()
    raw.loc[raw["match_id"] == t["match_id"].iloc[0], "duration_min"] = 1729        # a clock nobody stopped
    raw.loc[raw["match_id"] == t["match_id"].iloc[1], "duration_min"] = 4
    minutes = metrics.match_minutes(raw, t)
    assert pd.isna(minutes.iloc[0]) and pd.isna(minutes.iloc[1])
    assert minutes.notna().sum() > 10 and minutes.dropna().between(15, 240).all()


def test_stats_by_round_category_length_and_club(table):
    raw, t = table
    minutes = metrics.match_minutes(raw, t)
    rows = {(r["section"], r["stat"]): r for r in metrics.stats(t, t, minutes)}
    stage = pd.Series([metrics.match_stage(*x) for x in zip(t["draw"], t["round"], t["event_type"])])
    group = t[(stage == "Group").to_numpy()]
    tile = rows[("By round", "Group matches")]
    assert tile["value"] == f"{100 * group['won'].mean():.0f}%" and tile["detail"].startswith(metrics.wl(group))
    finals = t[(stage == "Final").to_numpy()]
    assert rows[("By round", "Finals")]["value"] == (metrics.wl(finals) if len(finals) else "–")
    # every match is in one group of rounds, one category, and (if known) one length
    counted = sum((stage == x).sum() for x in metrics.STAGES)
    assert counted == len(t)
    lengths = [((minutes >= low) & (minutes < high)).sum() for _, low, high in metrics.LENGTH_SPLITS]
    assert sum(lengths) == minutes.notna().sum()
    assert rows[("By match length", "Typical match")]["value"] == f"{minutes.median():.0f} min"
    assert not any(s == "By match length" for s, _ in {(r["section"], r["stat"]) for r in metrics.stats(t, t)})
    clubs = metrics.club_stats(t)
    assert clubs["club"].is_unique and clubs["matches"].sum() == metrics.club_names(t["location"]).notna().sum()


async def test_stats_page_shows_them(page, history_page, db_url, user: User, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    with db.session_scope(db_url) as s:
        importer.import_page(s, copy.deepcopy(page), "daan.html")
    kit.refresh()
    await user.open("/stats")
    for text in ("By round", "Semi-finals and finals", "By category", "Men's", "By match length", "By club"):
        await user.should_see(text)
    # a player with only the new page: no lengths, so no section that would stay empty
    kit.refresh()
    with db.session_scope(db_url) as s:
        other = importer.import_page(s, copy.deepcopy(history_page), "olaf.html").owner_player_id
        db.set_setting(s, "me_player_id", other)
    kit.refresh()
    await user.open(f"/stats?player={other}")
    await user.should_see("By round")
    await user.should_not_see("By match length")
    kit.refresh()
