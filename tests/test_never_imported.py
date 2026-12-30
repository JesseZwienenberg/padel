"""Reading my players who were never imported: who is in the job and in what order, how a missing link is looked
for, players without any match, and what "What's new" makes of all those old matches."""
import copy
from datetime import date, datetime, timedelta

import pandas as pd
import pytest
from nicegui import ui
from nicegui.testing import User

from conftest import main_of
from padel import db, importer, metrics, parser
from padel import ui as kit
from test_collect import many_file

ME, ANNA, BRAM, CEES, DORA, EVA, FRED = 1, 2, 3, 4, 5, 6, 7
NAMES = {ME: "Ik Zelf", ANNA: "Anna Appelvink", BRAM: "Bram Boomklever", CEES: "Cees Ciskool", DORA: "Dora Duif",
         EVA: "Eva Ekster", FRED: "Fred Fuut"}


def link(pid: int) -> str:
    return f"003FAKE0000{pid:04d}AAA"


def raw(*matches) -> pd.DataFrame:
    """(date, four player ids) each."""
    return pd.DataFrame([{"match_id": i, "date": date.fromisoformat(day), "season": "2026 - 2027", "walkover": False,
                          "t1p1_id": a, "t1p2_id": b, "t2p1_id": c, "t2p2_id": d}
                         for i, (day, a, b, c, d) in enumerate(matches)])


def players(without_link=()) -> pd.DataFrame:
    return pd.DataFrame([{"player_id": p, "name": n, "profile_id": None if p in without_link else link(p)}
                         for p, n in NAMES.items()])


# I met Bram three times, Cees twice, Anna and Dora once; Eva and Fred never
MATCHES = raw(("2026-10-01", ME, BRAM, CEES, ANNA), ("2026-10-08", ME, BRAM, CEES, DORA), ("2026-10-15", ME, BRAM, 98, 99),
              ("2026-10-20", ANNA, EVA, 98, 99))


def job(starred=(), own=(ME,), without_link=(), matches=MATCHES, **kw) -> dict:
    seasons = pd.DataFrame({"player_id": list(own), "season": "2026 - 2027", "n_matches": 1})
    everyone = players(without_link)
    mine = metrics.my_players(matches, ME, starred) & set(NAMES)
    never = metrics.never_imported(seasons, mine, ME)
    entries = metrics.collect_entries(never, seasons, None, matches, {}, everyone, ME)
    return metrics.new_players_job(entries, starred, matches, everyone, ME, **kw)


def names(rows) -> list[str]:
    return [r["name"].split()[0] for r in rows]


# ------------------------------------------------------------------ who, and in what order

def test_starred_first_then_who_i_met_most():
    j = job(starred={EVA, ANNA})
    assert names(j["players"]) == ["Anna", "Eva", "Bram", "Cees", "Dora"] and j["starred"] == 2
    assert all(p["seasons"] == {} and p["last"] is None for p in j["players"])      # read in full
    assert names(job(starred={EVA, ANNA}, only_starred=True)["players"]) == ["Anna", "Eva"]


def test_players_with_an_own_page_are_not_in_it():
    assert names(job(starred={EVA}, own=(ME, BRAM, EVA))["players"]) == ["Cees", "Anna", "Dora"]
    # me neither, also when my own page is not there
    assert "Ik" not in names(job(own=())["players"])


def test_minimum_number_of_meetings_does_not_count_for_starred_players():
    j = job(starred={EVA}, min_met=2)
    assert names(j["players"]) == ["Eva", "Bram", "Cees"] and j["skipped"]["few"] == 2


def test_nobody_left():
    j = job(own=(ME, ANNA, BRAM, CEES, DORA))
    assert j["players"] == j["find"] == j["via"] == [] and not any(j["skipped"].values())
    assert job(only_starred=True)["players"] == []


def test_without_matches_is_left_out_for_a_while():
    read = {BRAM: date(2026, 12, 1)}
    j = job(empty=read, today="2026-12-20")
    assert "Bram" not in names(j["players"]) and j["skipped"]["empty"] == 1
    j = job(empty=read, today="2027-01-20")
    assert "Bram" in names(j["players"]) and j["skipped"]["empty"] == 0


# ------------------------------------------------------------------ players without a link

def test_missing_link_is_looked_for_at_who_they_played_last():
    j = job(without_link={ANNA})
    assert names(j["find"]) == ["Anna"] and "Anna" not in names(j["players"])
    assert {b["name"].split()[0]: b["dates"] for b in j["via"]} == {
        "Eva": ["2026-10-20"], "Bram": ["2026-10-01"], "Cees": ["2026-10-01"]}
    assert all(b["for"] == ["Anna Appelvink"] and b["id"] for b in j["via"])     # never my own page
    assert j["skipped"]["no_link"] == j["skipped"]["via"] == 1


def test_nobody_is_looked_for_without_a_place_to_look():
    """In "find" without a "via", the script would read dozens of others."""
    only_me = raw(("2026-10-01", ME, FRED, 98, 99))
    j = job(without_link={FRED}, matches=only_me)
    assert j["find"] == j["via"] == [] and j["skipped"]["no_link"] == 1 and j["skipped"]["via"] == 0


def test_a_link_can_be_found_through_someone_who_is_found():
    chain = raw(("2026-10-01", ME, FRED, DORA, 99), ("2026-10-05", DORA, 98, EVA, 99))
    j = job(without_link={FRED, DORA}, matches=chain)
    assert sorted(names(j["find"])) == ["Dora", "Fred"]
    assert [(b["name"], b["for"]) for b in j["via"]] == [("Eva Ekster", ["Dora Duif"])]


def test_no_more_than_a_few_pages_per_missing_link():
    many = raw(*[(f"2026-10-{d:02d}", ANNA, p, 98, 99) for d, p in ((1, BRAM), (2, CEES), (3, DORA), (4, EVA), (5, FRED))])
    j = job(starred={ANNA}, without_link={ANNA}, matches=many)
    assert sorted(names(j["via"])) == ["Dora", "Eva", "Fred"]           # the last three


# ------------------------------------------------------------------ a match history without matches

def empty_main(history_html: bytes, seasons: bool = True) -> str:
    """The made-up page without its matches: "0 gespeeld", or not even a list of seasons."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(main_of(history_html), "html.parser")
    for card in parser._history_cards(soup):
        card.decompose()
    for dd in soup.find_all("dd"):
        if "gespeeld" in dd.get_text():
            dd.string = "0 gespeeld"
    if not seasons:
        for tag in soup.find_all(["button", "span", "li"]):
            if tag.get_text(strip=True).startswith("Seizoen"):
                tag.decompose()
    return str(soup)


def url_of(n: int) -> str:
    return f"https://profiel.knltb.nl/profiel/{link(n)}/wedstrijdgeschiedenis?sport=Padel"


@pytest.mark.parametrize("seasons", [True, False])
def test_read_without_matches_is_recognised(history_html, seasons):
    main = empty_main(history_html, seasons)
    count = len(parser.parse_history_page(main_of(history_html)).seasons_available) if seasons else 1
    assert count >= 1
    sections = [(f"Seizoen {2026 - i}-{2027 - i}" if seasons else "", url_of(8), main, False) for i in range(count)]
    full = ("Seizoen 2026-2027", url_of(9), main_of(history_html), False)
    pages = parser.parse_file(many_file([*sections, full]))
    assert parser.players_without_matches(pages) == [(link(8), "Olaf Goudvink")]
    if count > 1:       # stopped halfway: the seasons not read may have matches
        assert parser.players_without_matches(parser.parse_file(many_file([*sections[:-1], full]))) == []


def test_season_that_did_not_load_is_not_empty(history_html):
    main = empty_main(history_html).replace("0 gespeeld", "6 gespeeld")
    assert parser.players_without_matches(parser.parse_file(many_file([("Seizoen 2026-2027", url_of(8), main, False)]))) == []


def test_empty_histories_are_remembered(db_url):
    with db.session_scope(db_url) as s:
        s.add_all([db.Player(id=1, name="Anna", profile_id=link(1)), db.Player(id=2, name="Bram"),
                   db.Player(id=3, name="Cees"), db.Player(id=4, name="Cees")])
        s.flush()
        db.add_empty_histories(s, [(link(1), "Anna"), (link(2), "Bram"), (link(3), "Cees"), (link(5), "Eva")], date(2026, 12, 1))
        assert db.get_empty_histories(s) == {1: date(2026, 12, 1), 2: date(2026, 12, 1)}    # two called Cees: unknown which
        db.add_empty_histories(s, [(link(1), "Anna")], date(2026, 12, 9))
        assert db.get_empty_histories(s) == {1: date(2026, 12, 9), 2: date(2026, 12, 1)}
        db.set_setting(s, db.EMPTY_HISTORY_KEY, '{"x": 1, "4": "no day"}')
        assert db.get_empty_histories(s) == {}


# ------------------------------------------------------------------ what's new

def test_old_matches_of_a_new_player_are_no_news():
    now = pd.Timestamp("2026-12-30 20:00")
    m = pd.DataFrame({"match_id": [1, 2, 3, 4, 5], "news_at": [pd.NaT, now, now, now, now],
                      "date": [date(2026, 9, 1), date(2026, 10, 1), date(2026, 12, 28), date(2026, 10, 2), date(2026, 10, 3)]})
    imports = pd.DataFrame({"owner_player_id": [BRAM, ANNA, BRAM],
                            "imported_at": [now - timedelta(days=5), now + timedelta(seconds=9), now + timedelta(seconds=9)]})
    orders = {BRAM: {1: 0, 4: 1, 5: 2}, ANNA: {2: 0, 3: 1, 5: 2}}
    found = metrics.latest_news(m)
    assert found["ids"] == {2, 3, 4, 5}
    # 2: only Anna, first time, long ago. 3: played since. 4 and 5: on the page of Bram, imported before
    assert metrics.old_news(m, imports, orders, found) == {2}
    assert metrics.old_news(m, imports.iloc[1:], orders, found) == set()        # the first import of all
    assert metrics.old_news(m, imports.iloc[:0], orders, found) == set()


# ------------------------------------------------------------------ the page

@pytest.fixture()
def my_db(page, db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    with db.session_scope(db_url) as s:
        me = importer.import_page(s, copy.deepcopy(page), "daan.html").owner_player_id
        others = s.query(db.Player).filter(db.Player.id != me).order_by(db.Player.id).all()
        for p in others:
            p.profile_id = link(p.id)
    kit.refresh()
    yield db_url
    kit.refresh()


async def test_the_new_choices_on_the_page(my_db, user: User):
    c = kit.ctx()
    n = len(metrics.never_imported(c.seasons, c.mine, c.me_id))
    kit.set_my_player(next(p for p in c.mine if p != c.me_id), True)
    await user.open("/import?collect=1")
    await user.should_see(f"{n} of your players were never imported")
    await user.should_not_see(marker="collect-min-met")
    what = next(iter(user.find(marker="collect-what").elements))
    what.value = "starred"
    await user.should_see("1 player to read")
    await user.should_not_see(marker="collect-days")
    what.value = "met"
    await user.should_see(f"{n} players to read, 1 starred first, then the ones you met most")
    await user.should_see("stop at any time")
    met = next(iter(user.find(marker="collect-min-met").elements))
    met.value = 99
    user.find(marker="collect-min-met").trigger("change")
    await user.should_see("1 player to read")
    await user.should_see(f"Left out: {n - 1} you met fewer than 99 times.")


async def test_a_file_with_an_empty_history_is_remembered(my_db, user: User, history_html):
    with db.session_scope(my_db) as s:
        pid = s.query(db.Player.id).filter(db.Player.profile_id.isnot(None)).first()[0]
    file = many_file([("", url_of(pid), empty_main(history_html, seasons=False), False)], note="Never imported: 1 player read")
    await user.open("/import")
    upload = next(iter(user.find(kind=ui.upload).elements))
    await upload.handle_uploads([ui.upload.SmallFileUpload("new.html", "text/html", file.encode())])
    await user.should_see("Read, but without any padel match: Olaf Goudvink.", retries=100)
    await user.should_not_see(marker="import-button")
    with db.session_scope(my_db) as s:
        assert list(db.get_empty_histories(s)) == [pid]
    kit.save_prefs("collect", {"what": "met", "days": 4, "min_met": 1})
    await user.open("/import?collect=1")
    await user.should_see("Left out: 1 read in the last 30 days who had no matches.")


async def test_whats_new_leaves_out_the_history_of_a_new_player(my_db, history_page, user: User):
    then, now = datetime(2026, 12, 20, 20), datetime(2026, 12, 24, 20)
    with db.session_scope(my_db) as s:
        s.query(db.Import).update({"imported_at": then})
        s.query(db.Match).update({"news_at": then})
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html", now=now)
        s.query(db.Import).filter(db.Import.filename == "olaf.html").update({"imported_at": now})
    kit.refresh()
    await user.open("/")
    await user.should_see("Import of 24-12-2026")
    await user.should_see("are older matches of players you imported for the first time")
    await user.should_not_see("Your players who moved most")
