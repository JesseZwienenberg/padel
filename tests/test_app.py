"""NiceGUI smoke tests with the built-in `user` fixture (no browser needed).

Every page must load, empty and with the sample imported, without an exception
or an ERROR log; the dashboard shows the known numbers of the sample; and
uploading the fixture on the Import page shows and stores the right match count.
"""
import asyncio
import copy
import re

import pandas as pd
import pytest
from nicegui import ui
from nicegui.testing import User

from padel import db, importer, metrics, parser
from padel import ui as kit
from padel.core import theme

PAGES = [(url, label) for _group, items in theme.NAV for _key, label, _icon, url in items]
FIXTURE_NAME = "made_up_rating_2025-2026.html"


@pytest.fixture()
def empty_db(db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    kit.refresh()
    yield db_url
    kit.refresh()


@pytest.fixture()
def filled_db(empty_db, page):
    with db.session_scope(empty_db) as s:
        res = importer.import_page(s, copy.deepcopy(page), "daan.html")
        mid = s.query(db.Match).filter(db.Match.walkover.is_(False)).first().id
        db.upsert_annotation(s, mid, res.owner_player_id, side="L", note="test")
        db.set_setting(s, "me_player_id", res.owner_player_id)
    kit.refresh()
    return empty_db


def test_every_route_is_in_the_navigation():
    from padel.main import ROUTES
    assert sorted(ROUTES) == sorted(url for url, _ in PAGES)


@pytest.mark.parametrize("url,label", PAGES)
async def test_page_loads_without_data(empty_db, user: User, url, label):
    await user.open(url)
    await user.should_see(label)


@pytest.mark.parametrize("url,label", PAGES)
async def test_page_loads_with_sample(filled_db, user: User, url, label):
    await user.open(url)
    await user.should_see(label)
    await user.should_not_see("No matches yet")


async def test_dashboard_numbers(filled_db, user: User):
    await user.open("/")
    await user.should_see("Current rating")
    await user.should_see("5.4124")
    await user.should_see("6 → 5")
    await user.should_see("34-24")
    # the season's improvement reads as the rating number going down
    await user.should_see("-0.5690 season 2025 - 2026")
    await user.should_see("Season 2025 - 2026")
    await user.should_see("Last 10")
    # I7 / I8: streaks and performance ratings moved to Stats and Records
    await user.should_not_see("Longest win streak")
    await user.should_not_see("Player performance rating")


async def test_stats_page(filled_db, user: User):
    await user.open("/stats")
    await user.should_see("Avg opponent rating")
    await user.should_see("Current streak")
    await user.should_see("Player performance rating")
    await user.should_not_see("Avg opponent team")
    await user.should_see("Wins above expected")
    await user.should_see("34-24")
    await user.should_see("Typical rating gap")
    await user.should_see("a win chance of about 40% to 60%")
    for stat in ("Clear underdog", "Later that day", "Familiar opponents", "Uneven pairs", "Consistency"):
        await user.should_see(stat)


async def test_explorer_counts_and_filters(filled_db, user: User):
    await user.open("/matches")
    await user.should_see("58 matches · 34-24")
    next(iter(user.find(kind=ui.toggle).elements)).set_value("Won")     # the result filter
    await user.should_see("34 matches · 34-0")


async def test_leaderboard_cutoffs(filled_db, user: User):
    await user.open("/leaderboard")
    # by default only the match cutoff is on: 10 matches, no rating cutoff
    await user.should_see("2 of 100 players · at least 10 matches · my players")
    await user.should_not_see("or higher")
    set_value = lambda marker, v: next(iter(user.find(marker=marker).elements)).set_value(v)
    set_value("min-matches", 1)
    await user.should_see("100 of 100 players · at least 1 match · my players")
    set_value("rating-switch", True)                      # on, at its default of 4.0: keeps players rated 4.0 or higher
    await user.should_see("100 of 100 players · at least 1 match · my players · rating 4.00 or higher")
    set_value("min-rating", 5.0)
    await user.should_see("96 of 100 players · at least 1 match · my players · rating 5.00 or higher")
    set_value("min-rating", 9.5)
    await user.should_see("0 of 100 players · at least 1 match · my players · rating 9.50 or higher")
    await user.should_see("No players for these cutoffs.")
    set_value("rating-switch", False)
    await user.should_see("100 of 100 players · at least 1 match · my players")
    set_value("min-matches", 10)
    await user.should_see("2 of 100 players · at least 10 matches · my players")


async def test_leaderboard_filters_fold_away_on_a_phone(filled_db, user: User):
    """The stylesheet hides the panel on a phone until the button opens it; it is always in the page."""
    await user.open("/leaderboard")
    panel = next(e for e in user.find(kind=ui.element).elements if "ph-filters" in e.classes)
    assert "ph-open" not in panel.classes
    user.find(marker="filters-toggle").click()
    assert "ph-open" in panel.classes
    user.find(marker="filters-toggle").click()
    assert "ph-open" not in panel.classes


@pytest.fixture()
def mixed_db(filled_db, history_page):
    """My page and Olaf's: Olaf's opponents never played me, so they are not my players."""
    with db.session_scope(filled_db) as s:
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
    kit.refresh()
    return filled_db


async def test_leaderboard_shows_only_my_players_by_default(mixed_db, user: User):
    await user.open("/leaderboard")
    next(iter(user.find(marker="min-matches").elements)).set_value(1)
    c = kit.ctx()
    total, mine = len(c.match_counts()), len(set(c.match_counts().index) & c.mine)
    assert mine < total
    await user.should_see(f"{mine} of {total} players · at least 1 match · my players")
    next(iter(user.find(marker="mine-only").elements)).set_value(False)
    await user.should_see(f"{total} of {total} players · at least 1 match")
    await user.open("/leaderboard")                         # remembered
    assert next(iter(user.find(marker="mine-only").elements)).value is False


async def test_star_in_the_leaderboard_changes_the_row_in_place(mixed_db, user: User):
    await user.open("/leaderboard")
    next(iter(user.find(marker="mine-only").elements)).set_value(False)
    await user.should_see("players · at least 10 matches")
    next(iter(user.find(marker="min-matches").elements)).set_value(1)
    await user.should_see("players · at least 1 match")
    table = next(e for e in user.find(kind=ui.table).elements if "ph-ranked" in e.classes)
    assert "ph-starring" not in table.classes                    # the stars are out of sight at first
    next(iter(user.find(marker="star-players").elements)).set_value(True)
    assert "ph-starring" in table.classes                        # shown, without a new list
    row = next(r for r in table.rows if r.get("_star") == "off")
    pid = row["_id"]
    assert row["_who"] == "ph-other"
    table.run_method = lambda *a, **k: None
    for listener in table._event_listeners.values():
        if listener.type == "star":
            listener.handler(type("E", (), {"args": pid})())
    with db.session_scope(mixed_db) as s:
        assert db.get_added_players(s) == {pid}
    row = next(r for r in table.rows if r.get("_id") == pid)
    assert row["_star"] == "on" and row["_who"] == ""          # the same table, changed in place
    await user.open("/leaderboard")                              # remembered
    assert next(iter(user.find(marker="star-players").elements)).value is True


async def test_star_adds_a_player_to_my_players(mixed_db, user: User):
    c = kit.ctx()
    stranger = next(pid for pid in c.player_labels() if pid not in c.mine)
    partner = next(pid for pid in c.player_labels() if pid in c.mine and pid != c.me_id)
    await user.open(f"/?player={c.me_id}")
    await user.should_not_see(marker="my-player-star")      # not on your own page
    await user.open(f"/?player={partner}")
    await user.should_see(marker="my-player-star")          # a filled star: you played together
    await user.should_not_see(kind=ui.button, marker="my-player-star")      # nothing to tap
    await user.open(f"/?player={stranger}")
    assert "ph-other" in next(iter(user.find(marker="player-name").elements)).classes
    user.find(kind=ui.button, marker="my-player-star").click()
    with db.session_scope(mixed_db) as s:
        assert db.get_added_players(s) == {stranger}
    assert stranger in kit.ctx().mine


async def test_search_lists_my_players_first(mixed_db, user: User):
    await user.open("/leaderboard")
    user.find(marker="search-button").click()
    await user.should_see(marker="player-search", retries=30)
    search = next(iter(user.find(marker="player-search").elements))
    c = kit.ctx()
    flags = [pid in c.mine for pid in search.options]
    assert flags == sorted(flags, reverse=True) and not all(flags)
    assert f"props.opt.value >= {flags.index(False)}" in search.slots["option"].template


async def test_leaderboard_player_picker_and_hidden_player_note(filled_db, user: User):
    await user.open("/leaderboard")
    await user.should_not_see("is not in this list")       # Daan (58 matches) passes the 10-match cutoff
    picker = next(e for e in user.find(kind=ui.select).elements if e.props.get("label") == "Player")
    picker.set_value(list(picker.options)[-1])             # the player with the fewest matches
    await user.should_see("is not in this list")           # hidden by the default cutoff, and the page says why
    await user.should_see("below the minimum of 10")


async def test_leaderboard_empty_without_data(empty_db, user: User):
    await user.open("/leaderboard")
    await user.should_see("No matches yet")


async def test_import_fixture_shows_and_stores_match_count(empty_db, user: User, html):
    await user.open("/import")
    await user.should_see("Nothing imported yet.")
    upload = next(iter(user.find(kind=ui.upload).elements))
    await upload.handle_uploads([ui.upload.SmallFileUpload(FIXTURE_NAME, "text/html", html)])

    # the preview: 62 matches on the page, 4 of them walkovers
    await user.should_see(FIXTURE_NAME, retries=100)     # parsing runs in a worker thread
    await user.should_see("62")
    await user.should_see("4 walkovers")
    await user.should_see("Preview of the 62 parsed matches")
    # I4: one line per file says what the import would add, before anything is written
    await user.should_see("62 matches (4 walkovers) · 62 new, 0 already in the database")
    await user.should_see("all checks ok")

    user.find(marker="import-button").click()
    await user.should_see(f"{FIXTURE_NAME}: 62 new matches, 0 already present", retries=100)
    await user.should_see("62 matches and")
    await user.should_see(marker="see-news")
    with db.session_scope(empty_db) as s:
        assert s.query(db.Match).count() == 62

    # importing the same page again adds nothing
    await upload.handle_uploads([ui.upload.SmallFileUpload(FIXTURE_NAME, "text/html", html)])
    await user.should_see("Preview of the 62 parsed matches", retries=100)
    await user.should_see("0 new, 62 already in the database")
    user.find(marker="import-button").click()
    await user.should_see(f"{FIXTURE_NAME}: 0 new matches, 62 already present", retries=100)
    await user.should_not_see(marker="see-news")                # nothing came in, so nothing is new


async def test_import_button_shows_it_is_busy(empty_db, user: User, html, monkeypatch):
    """While the import runs the Import button shows a spinner and a second tap does nothing; a message
    says when it is done."""
    import threading
    gate, calls, real = threading.Event(), [], importer.import_page

    def held(*args, **kwargs):
        calls.append(1)
        gate.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(importer, "import_page", held)
    await user.open("/import")
    upload = next(iter(user.find(kind=ui.upload).elements))
    await upload.handle_uploads([ui.upload.SmallFileUpload(FIXTURE_NAME, "text/html", html)])
    await user.should_see("all checks ok", retries=100)
    button = next(iter(user.find(marker="import-button").elements))
    assert "loading" not in button.props
    await user.should_not_see(marker="import-status")
    user.find(marker="import-button").click()
    for _ in range(100):
        if calls:
            break
        await asyncio.sleep(0.05)
    assert calls and "loading" in button.props
    await user.should_see("Importing 1 season… this takes a few seconds")
    user.find(marker="import-button").click()       # a second tap while it is busy
    gate.set()
    await user.should_see(f"{FIXTURE_NAME}: 62 new matches", retries=100)
    assert len(calls) == 1
    assert "Import done: 62 new matches" in user.notify.messages
    with db.session_scope(empty_db) as s:
        assert s.query(db.Match).count() == 62


async def test_import_match_history_page(filled_db, user: User, history_html):
    """The newer match history page (profiel.knltb.nl) is recognised and imported next to the old pages."""
    await user.open("/import")
    upload = next(iter(user.find(kind=ui.upload).elements))
    name = "made_up_history_2026-2027.html"
    await upload.handle_uploads([ui.upload.SmallFileUpload(name, "text/html", history_html)])
    await user.should_see("Olaf Goudvink · 2026 - 2027 · 6 matches (1 walkovers) · 6 new, 0 already in the database",
                          retries=100)
    await user.should_see("all checks ok")
    await user.should_see("Rating changes · The page shows rating changes only for the logged-in player", retries=5)
    user.find(marker="import-button").click()
    await user.should_see(f"{name}: 6 new matches, 0 already present", retries=100)
    with db.session_scope(filled_db) as s:
        assert s.query(db.Match).count() == 62 + 6
        # Daan (logged in when the page was saved) is the stored Daan, found by name
        assert s.query(db.Player).filter(db.Player.name == "Daan Duinroos").count() == 1


async def test_match_without_a_result_yet_is_left_out_of_the_import(empty_db, user: User, history_html):
    """A match KNLTB has not processed yet (no score, no winner) is named in the preview and not imported."""
    from conftest import without_result
    await user.open("/import")
    upload = next(iter(user.find(kind=ui.upload).elements))
    await upload.handle_uploads([ui.upload.SmallFileUpload("early.html", "text/html", without_result(history_html).encode())])
    await user.should_see("5 matches (1 walkovers) + 1 without a result yet · 5 new, 0 already in the database",
                          retries=100)
    await user.should_see("all checks ok")
    user.find(marker="import-button").click()
    await user.should_see("early.html: 5 new matches", retries=100)
    with db.session_scope(empty_db) as s:
        assert s.query(db.Match).count() == 5


async def test_own_page_with_a_missing_page(filled_db, user: User, own_history_html):
    """Your own match history, page 1 of 2: imported only after 'Import anyway', with a note to save page 2."""
    await user.open("/import")
    upload = next(iter(user.find(kind=ui.upload).elements))
    await upload.handle_uploads([ui.upload.SmallFileUpload("own.html", "text/html", own_history_html)])
    await user.should_see("Daan Duinroos · 2026 - 2027 · 10 matches (1 walkovers)", retries=100)
    await user.should_see("Missing: page 2")
    await user.should_see("Import anyway")
    await user.should_not_see(marker="import-button")


async def test_script_file_gives_a_line_per_season(empty_db, user: User, history_html):
    """A file from the browser script (every season of a player) becomes one line per season; the
    Import page offers that script to copy."""
    from conftest import export_file, main_of
    await user.open("/import")
    await user.should_see("Every season and page in one go, on phone or PC")
    await user.should_see(marker="copy-bookmarklet")
    data = export_file("https://profiel.knltb.nl/profiel/003FAKE00000002AAA/wedstrijdgeschiedenis?sport=Padel",
                       [("Seizoen 2026-2027", main_of(history_html)), ("Seizoen 2025-2026", main_of(history_html))])
    upload = next(iter(user.find(kind=ui.upload).elements))
    await upload.handle_uploads([ui.upload.SmallFileUpload("olaf.html", "text/html", data.encode())])
    await user.should_see("olaf.html · 2026 - 2027", retries=100)
    await user.should_see("olaf.html · 2025 - 2026")
    await user.should_see("Import 2 seasons")


@pytest.mark.parametrize("address,local", [("https://padel.example", False), ("http://localhost:8081", True)])
async def test_copied_bookmark_sends_to_the_app_it_was_copied_from(empty_db, user: User, monkeypatch, address, local):
    copied = []
    monkeypatch.setattr(ui.clipboard, "write", copied.append)
    user.javascript_rules[re.compile(r"window\.location\.origin")] = lambda _: address
    await user.open("/import")
    user.find(marker="copy-bookmarklet").click()
    await user.should_see("Bookmark copied", retries=10)
    user.find(marker="copy-script").click()
    await user.should_see("Script copied", retries=10)
    assert copied[0].startswith("javascript:") and not copied[1].startswith("javascript:")
    assert f'window.padelAppOptions={{app:"{address}"}};' in copied[0]     # the short bookmark
    assert f'const APP = "{address}" ||' in copied[1]                      # the whole script
    # copied on the PC itself it only works there, so that is said
    assert all(("for your phone, copy it from the online app" in m) == local for m in user.notify.messages)


async def test_matches_sent_by_the_bookmark(empty_db, user: User, history_html):
    """'Send to padel app' opens /import?from=knltb: it waits for the matches, shows them, and is a normal
    Import page again after the import."""
    from conftest import export_file, main_of
    await user.open("/import?from=knltb")
    await user.should_see("Waiting for the matches from the KNLTB tab")
    data = export_file("https://profiel.knltb.nl/profiel/003FAKE00000002AAA/wedstrijdgeschiedenis?sport=Padel",
                       [("Seizoen 2026-2027", main_of(history_html))])
    upload = next(iter(user.find(kind=ui.upload).elements))
    await upload.handle_uploads([ui.upload.SmallFileUpload("olaf.html", "text/html", data.encode())])
    await user.should_see("6 matches (1 walkovers) · 6 new", retries=100)
    await user.should_not_see("Waiting for the matches")
    user.find(marker="import-button").click()
    await user.should_see("olaf.html: 6 new matches", retries=100)
    await user.should_not_see("Waiting for the matches")


async def test_import_page_does_not_wait_when_you_open_it_yourself(empty_db, user: User):
    await user.open("/import")
    await user.should_see("Nothing imported yet.")
    await user.should_not_see("Waiting for the matches")


def test_uploaded_pages_are_put_together(history_page):
    """Pages of one match history (same player and season) uploaded one by one become one entry."""
    from padel.pages.import_data import add_file
    first, second = copy.deepcopy(history_page), copy.deepcopy(history_page)
    first.matches, second.matches = first.matches[:3], second.matches[3:]
    first.page_count = second.page_count = 2
    second.page_no, second.page_numbers = 2, [2]
    files = []
    add_file(files, "p1.html", first)
    add_file(files, "p2.html", second)
    assert len(files) == 1 and files[0]["name"] == "p1.html + p2.html"
    assert files[0]["page"].page_numbers == [1, 2] and len(files[0]["page"].matches) == 6
    add_file(files, "p2.html", second)          # the same file again replaces it
    assert files[0]["names"] == ["p1.html", "p2.html"] and len(files[0]["page"].matches) == 6
    add_file(files, "old.html", copy.deepcopy(history_page).__class__(kind="fragment"))
    assert len(files) == 2


async def test_side_annotation_is_saved(filled_db, user: User):
    await user.open("/annotations")
    await user.should_see("Only matches without a side (57 of 58)")
    with db.session_scope(filled_db) as s:
        assert s.query(db.MatchAnnotation).filter(db.MatchAnnotation.side.isnot(None)).count() == 1


async def test_data_checks_with_unmarked_genders(filled_db, user: User):
    """A flagged match whose players' genders are partly unmarked (NaN in the frame) must not crash."""
    with db.session_scope(filled_db) as s:
        m = s.query(db.Match).filter(db.Match.walkover.is_(False), db.Match.reported_change < 0).first()
        m.reported_change -= 0.01                       # force a 'check' flag
        db.set_player_gender(s, m.team1_p1, "M")         # one gender known, the rest missing
    kit.refresh()
    await user.open("/checks")
    await user.should_see("Flagged 'check'")
    await user.should_see("Gender constants")


async def test_annotations_show_inferred_genders(filled_db, user: User):
    await user.open("/annotations")
    user.find("Genders").click()
    await user.should_see("inferred: Padel HD", retries=5)


async def test_cut_off_file_needs_a_confirmation(empty_db, user: User, html):
    """F14: a file with fewer matches than its header says is only imported after ticking 'Import anyway'."""
    await user.open("/import")
    upload = next(iter(user.find(kind=ui.upload).elements))
    await upload.handle_uploads([ui.upload.SmallFileUpload("cut.html", "text/html", html[:int(len(html) * 0.6)])])
    await user.should_see("Import anyway", retries=100)
    await user.should_not_see(marker="import-button")
    user.find(marker="short-ok").click()
    await user.should_see(marker="import-button")


async def test_whatif_waits_for_four_players(filled_db, user: User):
    """I11: with only 'me' filled in, the calculator asks for the other three instead of showing a result."""
    await user.open("/whatif")
    await user.should_see("Pick 3 more players")
    await user.should_not_see("Break-even margin")


async def test_player_link_sets_the_perspective(filled_db, user: User):
    """I2: /?player=<id> (what a name in a table links to) shows that player and offers 'Compare with me'."""
    with db.session_scope(filled_db) as s:
        me = db.get_me_id(s)
        other = s.query(db.Player).filter(db.Player.name == "Pepijn Merelveld").one().id
    await user.open(f"/?player={other}")
    await user.should_see("Pepijn Merelveld", marker="player-name")
    await user.should_see(marker="compare-with-me")
    await user.open(f"/compare?player={me}&with={other}")
    await user.should_see("Daan Duinroos and Pepijn Merelveld")
    await user.open(f"/?player={me}")
    await user.should_see("Daan Duinroos", marker="player-name")
    await user.should_not_see(marker="compare-with-me")
    await user.open("/?player=nonsense")                 # ignored
    await user.should_see("Daan Duinroos", marker="player-name")


async def test_leaderboard_remembers_its_settings(filled_db, user: User):
    """I3: cutoffs, columns and sort survive a new visit (they are stored in the settings table)."""
    await user.open("/leaderboard")
    await user.should_see("2 of 100 players · at least 10 matches")
    next(iter(user.find(marker="min-matches").elements)).set_value(3)
    await user.should_see("at least 3 matches")
    await user.open("/leaderboard")
    await user.should_see("at least 3 matches")
    with db.session_scope(filled_db) as s:
        assert db.get_json_setting(s, "ui_leaderboard")["min_matches"] == 3


def test_prefs_ignore_unknown_and_wrongly_typed_values(db_url, monkeypatch):
    """I3: a saved state from an older version can never break a page."""
    monkeypatch.setenv("DATABASE_URL", db_url)
    with db.session_scope(db_url) as s:
        db.set_json_setting(s, "ui_x", {"n": 5, "cols": "not a list", "gone": 1, "rate": 4})
    assert kit.load_prefs("x", {"n": 10, "cols": ["a"], "rate": 4.0}) == {"n": 5, "cols": ["a"], "rate": 4}
    assert kit.load_prefs("nothing_saved", {"n": 10}) == {"n": 10}
    kit.save_prefs("x", {"n": 7})
    assert kit.load_prefs("x", {"n": 10}) == {"n": 7}


async def test_scouting_group_flow(filled_db, user: User):
    """N1: make a group, put players in it, and see them lined up against me."""
    await user.open("/scouting")
    await user.should_see("No groups yet")
    user.find(marker="group-name").type("HD5 Zilverdam")
    user.find(marker="group-add").click()
    await user.should_see("This group has no players yet")
    with db.session_scope(filled_db) as s:
        gid = next(iter(db.load_groups(s)))
        me = db.get_me_id(s)
        t = metrics.player_table(db.load_matches_df(s), me)
        ids = [int(x) for x in pd.concat([t["opp1_id"], t["opp2_id"]]).value_counts().index[:6]]
    next(iter(user.find(marker="group-members").elements)).set_value(ids)
    await user.should_see("The players")
    await user.should_see("Pairs against me")
    with db.session_scope(filled_db) as s:
        group = db.load_groups(s)[gid]
        assert (group["name"], group["members"], group["roster"]) == ("HD5 Zilverdam", sorted(ids), [])
    await user.open("/leaderboard")           # the group is a filter on the leaderboard
    await user.should_see(marker="group")


async def test_scouting_group_from_a_tournament_page(filled_db, category_page, user: User):
    """FB3: a saved category page becomes a group with its registered teams."""
    with db.session_scope(filled_db) as s:
        importer.import_category(s, copy.deepcopy(category_page))
    kit.refresh()
    await user.open("/scouting")
    await user.should_see("Registered teams")
    await user.should_see("34 players in 17 teams")
    await user.should_see(marker="roster")
    await user.should_see("Teams against me")
    await user.should_see(marker="pairs")
    await user.should_see(marker="tournament-upload")


async def test_group_of_the_draw_shows_chances_and_opens_a_report(mixed_db, category_page, user: User):
    """The page of a group, uploaded on Scouting: my group on top, with everybody's chances."""
    from test_draw import draw_html
    page = copy.deepcopy(category_page)
    c = kit.ctx()
    me, mate = c.name(c.me_id), c.name(int(c.table(c.me_id)["partner_id"].mode().iloc[0]))
    for p, name in zip(page.entries[0].players, (me, mate)):
        p.name = name
    with db.session_scope(mixed_db) as s:
        importer.import_category(s, page)
    kit.refresh()
    teams = [[(p.url.rsplit("=", 1)[1], p.name) for p in e.players] for e in page.entries[:4]]
    html = draw_html(teams, [(1, 0, "di 24-11-2026 18:00", [], None), (2, 3, "", [(6, 3), (6, 4)], 1)])
    await user.open("/scouting")
    upload = next(iter(user.find(marker="tournament-upload").elements))
    await upload.handle_uploads([ui.upload.SmallFileUpload("c.html", "text/html", html.encode())])
    await user.should_see("Groep C of HD5: 4 teams.", retries=100)
    await user.should_see("My group")
    pool = next(iter(user.find(marker="pool").elements))
    assert sum(r["first"] for r in pool.rows) == pytest.approx(1)
    assert [r["vs_us"] for r in pool.rows].count(None) == 1 and "virtual-scroll" not in pool.props
    games = next(iter(user.find(marker="pool-matches").elements)).rows
    assert len(games) == 6 and games[0]["team1"].startswith(me) and games[0]["time"] == "18:00"
    other = next(r["_i"] for r in pool.rows if r["vs_us"])
    user.find(marker="pool").trigger("report", other)
    await user.should_see("Win chance on form", retries=100)
    # the draw is out, the times are not: the rounds instead
    html = draw_html(teams[:3], [(1, 0, "", [], None, 2), (2, 0, "", [], None, 1), (2, 1, "", [], None, 3)], menu=False)
    await user.open("/scouting")
    upload = next(iter(user.find(marker="tournament-upload").elements))
    await upload.handle_uploads([ui.upload.SmallFileUpload("c.html", "text/html", html.encode())])
    await user.should_see("no date yet, against", retries=100)
    await user.should_see("Round 1")
    games = next(iter(user.find(marker="pool-matches").elements))
    assert [r["round"] for r in games.rows] == [1, 2, 3] and "day" not in {col["name"] for col in games.columns}


async def test_team_report_opens_from_the_pairs_table(mixed_db, user: User):
    """Tap a pair: their record, our meetings, common opponents and latest matches."""
    c = kit.ctx()
    r = metrics.newest_first(c.table(c.me_id)).iloc[0]
    with db.session_scope(mixed_db) as s:
        gid = db.create_group(s, "HD5")
        db.set_group_members(s, gid, [int(r["opp1_id"]), int(r["opp2_id"])])
    kit.refresh()
    await user.open("/scouting")
    t = next(iter(user.find(marker="pairs").elements))
    assert {"gap", "win_chance", "form_chance"} <= {col["name"] for col in t.columns}
    assert "virtual-scroll" not in t.props      # it would swallow the tap (no test here runs JavaScript)
    user.find(marker="pairs").trigger("report", 0)
    await user.should_see(marker="team-report")
    await user.should_see("Win chance on form", retries=100)
    for text in ("Rating gap", "Their record together", "Earlier meetings", "Against the two of them",
                 "Common opponents", "Their latest matches"):
        await user.should_see(text)


async def test_tournament_page_saved_as_one_file(filled_db, user: User):
    """A category page saved as .mht (a phone's "save page") makes the group; both upload fields take .mht."""
    from conftest import FIXTURE, as_mhtml
    await user.open("/scouting")
    upload = next(iter(user.find(marker="tournament-upload").elements))
    assert ".mht" in upload.props["accept"].split(",")
    html = (FIXTURE.parent / "made_up_category_hd5.html").read_bytes()
    await upload.handle_uploads([ui.upload.SmallFileUpload("hd5.mht", "multipart/related", as_mhtml(html))])
    await user.should_see("players in 17 teams", retries=100)
    await user.open("/import")
    assert ".mht" in next(iter(user.find(marker="uploader").elements)).props["accept"].split(",")


async def test_tournament_page_from_the_bookmark_brings_what_the_players_played(filled_db, user: User):
    """The bookmark on a MijnKNLTB category page sends the list with the players' matches to Scouting."""
    from conftest import FIXTURE
    await user.open("/scouting?from=mijnknltb")
    await user.should_see("New group from a tournament page")
    upload = next(iter(user.find(marker="tournament-upload").elements))
    html = (FIXTURE.parent / "made_up_category_bundle.html").read_bytes()
    await upload.handle_uploads([ui.upload.SmallFileUpload("hd5.html", "text/html", html)])
    await user.should_see("From MijnKNLTB: 5 padel matches of 2 of them, to find them by. Stopped early.",
                          retries=100)
    await user.should_see("Registered teams")
    with db.session_scope(filled_db) as s:
        rows = s.query(db.GroupRoster).filter(db.GroupRoster.played.isnot(None)).all()
        assert sorted(r.name for r in rows) == ["Pepijn Merelveld", "Siebe Oude merelveld", "Teunis van Dennenappel"]


async def test_more_players_page_looks_first_at_people_a_new_player_played(mixed_db, user: User):
    """A registered player nobody has a link for, who played someone with a link (read with the bookmark on
    MijnKNLTB): the run on profiel.knltb.nl looks at that person first."""
    from conftest import FIXTURE
    page = parser.parse_category_page((FIXTURE.parent / "made_up_category_bundle.html").read_bytes())
    with db.session_scope(mixed_db) as s:
        gid = importer.import_category(s, page)
        siebe = s.query(db.GroupRoster).filter_by(group_id=gid, name="Siebe Oude merelveld").one()
        siebe.played = ('[{"d":"2026-12-02","p":["Gijs Boomklever"],"o":["Boaz Ten Tapuit","Ruben te Rietgors"],'
                        '"m":[],"l":0}]')
    kit.refresh()
    kit.save_prefs("collect", {"what": f"group:{gid}", "days": 0})
    await user.open("/import?collect=1")
    await user.should_see("of this group to read")
    await user.should_see("the app knows people they played")


async def test_more_players_page_says_who_will_be_read(filled_db, category_page, user: User):
    """Opened by the bookmark's "More players": update my players or a group, and the days setting."""
    with db.session_scope(filled_db) as s:
        importer.import_category(s, copy.deepcopy(category_page))
    kit.refresh()
    await user.open("/import?collect=1")
    await user.should_see("Collect more players")
    # imported a moment ago and 4 days is the default: nobody is left to check
    await user.should_see("0 of your players to check")
    await user.should_see("imported in the last 4 days")
    days = next(iter(user.find(marker="collect-days").elements))
    days.value = 0
    days.handle_event_handlers = None
    user.find(marker="collect-days").trigger("change")
    await user.should_see("1 of your players to check: you first")
    what = next(iter(user.find(marker="collect-what").elements))
    assert any(str(v).startswith("Group: ") for v in what.options.values())
    what.value = next(k for k in what.options if k.startswith("group:"))
    await user.should_see("of this group to read")
    await user.should_see("without a link to their profile yet")
    await user.open("/import")
    await user.should_not_see("Collect more players")


async def test_file_with_many_seasons_is_summed_up(empty_db, user: User, history_html):
    """A file from the browser script with many players and seasons: one line says what is in it."""
    from conftest import main_of
    main = main_of(history_html)
    sections = "".join(
        f'<section class="padel-app-season" data-season="Seizoen 2026-2027" data-partial="1" data-url="https://'
        f'profiel.knltb.nl/profiel/003FAKE000000{i:02d}AAA/wedstrijdgeschiedenis?sport=Padel">'
        + main.replace("Olaf Goudvink", f"Speler Nummer{i}").replace("(99000114)", f"(990002{i:02d})")
        + "</section>" for i in range(1, 9))
    file = ('<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="padel-app-export" content="1">'
            '<meta name="padel-app-note" content="Update my players: 8 players read, 48 matches."></head><body>'
            + sections + "</body></html>")
    await user.open("/import")
    upload = next(iter(user.find(kind=ui.upload).elements))
    await upload.handle_uploads([ui.upload.SmallFileUpload("update.html", "text/html", file.encode())])
    await user.should_see("8 seasons of 8 players: 48 new matches.", retries=100)
    await user.should_see("Update my players: 8 players read, 48 matches.")
    # the season lines are folded away, and the button comes before them
    lists = list(user.find(marker="season-list").elements)
    assert lists and not any(x.value for x in lists)
    button = next(iter(user.find(marker="import-button").elements))
    page = list(lists[0].parent_slot.parent.descendants())
    assert page.index(button) < min(page.index(x) for x in lists)
    await user.should_not_see("Import anyway")              # read partly on purpose: nothing to confirm
    user.find(marker="import-button").click()
    await user.should_see("Imported 8 seasons", retries=200)
    with db.session_scope(empty_db) as s:
        assert s.query(db.Match).count() == 48 and s.query(db.Import).count() == 8


async def test_long_list_keeps_a_cut_off_season_in_sight(empty_db, user: User, history_html):
    """Of many seasons only the one that needs an answer is listed, and the button leaves it out until then."""
    from conftest import main_of
    main = main_of(history_html)
    cut = main.replace('>6 <span class="sr-only"> gespeeld', '>9 <span class="sr-only"> gespeeld')
    partial = 'data-partial="1"'
    sections = "".join(
        f'<section class="padel-app-season" data-season="Seizoen 2026-2027" {"" if i == 5 else partial} '
        f'data-url="https://profiel.knltb.nl/profiel/003FAKE000000{i:02d}AAA/wedstrijdgeschiedenis?sport=Padel">'
        + (cut if i == 5 else main).replace(
            "Olaf Goudvink", f"Speler Nummer{i}").replace("(99000114)", f"(990002{i:02d})")
        + "</section>" for i in range(1, 9))
    file = ('<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="padel-app-export" content="1"></head><body>'
            + sections + "</body></html>")
    await user.open("/import")
    upload = next(iter(user.find(kind=ui.upload).elements))
    await upload.handle_uploads([ui.upload.SmallFileUpload("update.html", "text/html", file.encode())])
    await user.should_see("1 season needs a look from you", retries=100)
    await user.should_see("Import anyway: this file has 6 of the 9 matches")
    await user.should_see("Import 7 seasons")
    user.find(marker="short-ok").click()
    await user.should_see("Import 8 seasons")


async def test_scouting_offers_to_collect_the_group(filled_db, category_page, user: User):
    with db.session_scope(filled_db) as s:
        importer.import_category(s, copy.deepcopy(category_page))
    kit.refresh()
    await user.open("/scouting")
    await user.should_see("Import the matches of this whole group")
    await user.should_see(marker="collect-group-open")


async def test_whatif_opens_with_the_players_in_the_url(filled_db, user: User):
    """A5: /whatif?a=..&b=.. (the links on Compare and Scouting) fills the four players in."""
    with db.session_scope(filled_db) as s:
        me = db.get_me_id(s)
        t = metrics.player_table(db.load_matches_df(s), me)
        partner = int(t["partner_id"].iloc[0])
        o1, o2 = int(t["opp1_id"].iloc[0]), int(t["opp2_id"].iloc[0])
    await user.open(f"/whatif?a={me},{partner}&b={o1},{o2}")
    await user.should_see("Break-even margin")
    await user.should_see("Team A win chance")
    await user.open(f"/whatif?a={me}&b={o1}")
    await user.should_see("Pick 2 more players")
    await user.open(f"/compare?with={o1}")
    await user.should_see(marker="to-whatif")


async def test_leaderboard_builds_many_players_in_the_background(filled_db, user: User, monkeypatch):
    """F12: a big build shows a note at once and the table when it is ready, also on the first load."""
    monkeypatch.setattr(kit, "QUICK_BUILD_PLAYERS", 0)
    await user.open("/leaderboard")
    await user.should_see("2 of 100 players · at least 10 matches", retries=100)


async def test_players_stored_twice_are_merged_on_the_import_page(filled_db, user: User):
    with db.session_scope(filled_db) as s:
        you = s.get(db.Player, db.get_me_id(s))
        name, second = you.name, db.Player(name=you.name)
        s.add(second)
        s.flush()
        s.add(db.Import(filename="own.html", imported_at=db.utcnow(), owner_player_id=second.id,
                        season="2026 - 2027", n_matches=0, n_new=0))
    kit.refresh()
    await user.open("/import")
    await user.should_see("Players stored twice")
    await user.should_see(f"{name} · 0 matches under the copy")
    user.find(marker="merge-doubles").click()
    await user.should_see("Merged 1 player", retries=30)
    await user.should_not_see("Players stored twice", retries=30)
    with db.session_scope(filled_db) as s:
        assert s.query(db.Player).filter(db.Player.name == name).count() == 1


async def test_dashboard_links_to_the_match_history(filled_db, user: User):
    """Yours goes to your own match history on profiel.knltb.nl; a player without a known profile gets none."""
    await user.open("/")
    link = user.find(marker="knltb-link").elements.pop()
    assert link.props["href"] == metrics.OWN_HISTORY_URL
    with db.session_scope(filled_db) as s:
        me = db.get_me_id(s)
        other = s.query(db.Player).filter(db.Player.id != me).first()
        other.profile_id, other_id = "003FAKE0000000XYZ", other.id
    kit.refresh()
    await user.open(f"/?player={other_id}")
    link = user.find(marker="knltb-link").elements.pop()
    assert link.props["href"] == metrics.HISTORY_PAGE_URL.format(id="003FAKE0000000XYZ")


async def test_magnifying_glass_opens_a_players_profile(filled_db, user: User):
    """On every page: search a player in the top bar and land on their profile."""
    with db.session_scope(filled_db) as s:
        me = db.get_me_id(s)
    c = kit.ctx()
    other_id, other = next((pid, name) for pid, name in c.player_labels().items() if pid != me)
    await user.open("/leaderboard")
    user.find(marker="search-button").click()
    await user.should_see(marker="player-search", retries=30)
    search = user.find(marker="player-search").elements.pop()
    assert other in search.options.values()
    search.set_value(other_id)
    await user.should_see(marker="as-perspective", retries=30)
    await user.should_see(other)


def _tables(user: User) -> list[ui.table]:
    return [e for e in user.find(kind=ui.table).elements if "ph-table" in e.classes]


async def test_tables_are_lists_on_a_phone(filled_db, user: User):
    """One table, drawn as a list below the phone width: the rows carry what a list row shows, a long
    list starts short with a "Show all" button, and it can be sorted without a header."""
    await user.open("/matches")
    table = _tables(user)[0]
    assert "Screen.width" in table.props[":grid"] and "item" in table.slots
    row = table.rows[0]["_m"]
    assert row["result"] in "WL" and [p["id"] is not None for p in row["players"]] == [True] * 3
    assert "ph-cap-50" in table.classes                          # 58 matches: the first 50 on a phone
    user.find(marker="phone-show-all").click()
    assert "ph-cap-50" not in table.classes
    calls = []
    table.run_method = lambda name, *args: calls.append((name, *args))
    next(iter(user.find(marker="phone-sort").elements)).set_value("gain")
    assert calls[-1][1]["sortBy"] == "gain" and calls[-1][1]["descending"] is False     # biggest improvement first
    user.find(marker="phone-sort-turn").click()
    assert calls[-1][1]["descending"] is True

    for url in ("/partners", "/opponents", "/time"):
        await user.open(url)
        lists = [t for t in _tables(user) if ":grid" in t.props]
        assert lists and any(re.fullmatch(r"\d+ match(es)? · \d+-\d+ · \d+%", t.rows[0].get("_line", "")) for t in lists)


def _emit(element, event: str, args) -> None:
    """An event a cell or row sends from the browser."""
    for listener in list(element._event_listeners.values()):
        if listener.type == event:
            listener.handler(type("E", (), {"args": args})())


async def test_tap_a_match_opens_its_detail_and_saves_side_and_note(filled_db, user: User):
    await user.open("/matches")
    table = _tables(user)[0]
    table.run_method = lambda *a, **k: None
    row = table.rows[0]
    with user:
        _emit(table, "rowClick", [None, {"_mid": row["_mid"]}, None])
    await user.should_see(marker="match-detail")
    await user.should_see("How the change comes about")
    await user.should_see("Official change")
    await user.should_see("Before the match your team had an expected score of")
    await user.should_see("My side and note")
    next(iter(user.find(marker="match-side").elements)).set_value("R")
    with db.session_scope(filled_db) as s:
        a = s.get(db.MatchAnnotation, (row["_mid"], db.get_me_id(s)))
        assert a.side == "R" and a.note is None and not a.exclude
    ann = kit.ctx().annotations                                  # the kept data knows it, without a reload
    assert ann.loc[ann["match_id"] == row["_mid"], "side"].iloc[0] == "R"
    with pytest.raises(KeyError):
        kit.set_annotation(row["_mid"], 1, exclude=True)         # that would change numbers


async def test_match_detail_without_me_has_no_note(mixed_db, user: User):
    """Someone else's match: the ratings and steps, but nothing of mine to fill in."""
    c = kit.ctx()
    raw = c.raw[~c.raw["walkover"]]
    ids = raw[[f"{s}_id" for s in db.SLOTS]]
    other = raw[~(ids == c.me_id).any(axis=1) & raw["t1p1_rating"].notna()].iloc[0]
    await user.open(f"/matches?player={other['t1p1_id']}")
    table = _tables(user)[0]
    table.run_method = lambda *a, **k: None
    with user:
        _emit(table, "open", int(other["match_id"]))
    await user.should_see(marker="match-detail")
    await user.should_see("Before the match the team of")
    await user.should_not_see("My side and note")


async def test_player_profile(mixed_db, user: User):
    """N2: a name opens the player's own page, which leaves alone whose matches the other pages show."""
    c = kit.ctx()
    mine = c.table(c.me_id)
    partner = int(mine["partner_id"].mode().iloc[0])
    against, together = metrics.head_to_head(mine, partner)
    await user.open("/matches")
    assert "/player?id=" in _tables(user)[0].slots["body-cell-partner"].template
    await user.open(f"/player?id={partner}")
    await user.should_see(c.name(partner))
    await user.should_see("Current rating")
    await user.should_see("With and against me")
    await user.should_see(metrics.wl(together))
    await user.should_see("Partners")
    await user.should_see("only their matches with or against imported players")
    await user.should_see(marker="my-player-star")
    await user.should_see(marker="as-perspective")
    await user.open("/")
    assert next(iter(user.find(marker="player-name").elements)).text == c.name(c.me_id)     # still me

    stranger = next(p for p in c.player_labels() if p not in c.mine)
    await user.open(f"/player?id={stranger}")
    await user.should_see(marker="no-head-to-head")
    await user.open("/player")                                  # without an id: me, and nothing about me v me
    await user.should_see(c.name(c.me_id))
    await user.should_not_see("With and against me")
    await user.open("/player?id=999999")
    await user.should_see("no matches in the database")


async def test_player_profile_without_data(empty_db, user: User):
    await user.open("/player")
    await user.should_see("No matches yet")
