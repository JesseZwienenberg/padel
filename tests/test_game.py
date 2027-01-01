"""The players for the game Glass & Glory, and the list with what was written about them. All of it is made up."""
import io
import json

import pytest
from nicegui import ui
from nicegui.testing import User
from openpyxl import Workbook

from padel import db, game, importer
from padel import ui as kit
from test_app import empty_db, filled_db  # noqa: F401 - fixtures

HEAD = ["Player", "Description", "Traits", "Side", "Other"]


def sheet(*rows, head=HEAD) -> bytes:
    book = Workbook()
    for row in (head, *rows):
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def made(c, said=None, only=None):
    return game.people(c.raw, c.players, c.tables(), said or {}, "secret", only=only)


def test_read_list():
    said, problems = game.read_list(sheet(
        [3, "  Plays in a   purple hat ", None, "Always left", None], ["4", None, "Quick, Wall", None, "Left-handed"],
        [5, None, None, None, None], [None, None, None, None, None], ["Nobody", "Tall", None, None, None],
        [3, "Somebody else", None, None, None], [None, "Who is this", None, None, None]))
    assert said == {3: {"looks": "Plays in a purple hat", "side": "Always left"},
                    4: {"traits": "Quick, Wall", "other": "Left-handed"}}
    assert len(problems) == 3 and "Nobody" in problems[0] and "twice" in problems[1] and "Row 8" in problems[2]


@pytest.mark.parametrize("data", [b"", b"not a spreadsheet", b"PK\x03\x04 broken", sheet(head=["Name", "Age"])])
def test_read_list_says_when_it_is_something_else(data):
    with pytest.raises(game.ListError):
        game.read_list(data)


def test_people_go_along_without_anything_that_finds_them(filled_db):   # noqa: F811
    c = kit.ctx()
    who = made(c, {c.me_id: {"looks": "Tall guy"}})
    me = next(p for p in who if p["id"] == game.game_id(c.me_id, "secret"))
    assert set(me) <= {"id", "first", "last", "rating", "woman", "partner", "mates", "said"}
    assert f"{me['first']} {me['last']}" == c.name(c.me_id)
    assert me["rating"] == 5.41 and me["said"] == {"looks": "Tall guy"}
    text = json.dumps(who)
    for number in c.players["member_no"].dropna():
        assert str(number) not in text
    assert len({p["id"] for p in who}) == len(who) > 50
    assert all(p["id"].startswith("own-") for p in who)


def test_ratings_are_those_of_the_leaderboard(filled_db):   # noqa: F811
    c = kit.ctx()
    board = c.leaderboard(1).dropna(subset=["rating_now"]).set_index("player_id")["rating_now"]
    mine = game.ratings(c.players, c.tables())
    assert {p: round(r, 4) for p, r in board.items()} == {p: round(mine[p], 4) for p in board.index}


def test_everybody_goes_along_also_without_a_rating(filled_db):   # noqa: F811
    c = kit.ctx()
    assert len(made(c)) == len(c.players)
    four = [int(c.raw.iloc[0][f"{x}_id"]) for x in ("t1p1", "t1p2", "t2p1", "t2p2")]
    raw = c.raw.iloc[:1]
    known = {four[1]: 5.0, four[2]: 6.0, four[3]: 7.0}
    assert game.guesses(raw, known) == {four[0]: 6.0}
    assert game.guesses(raw, {}) == {}          # nothing to go by


def test_mates_are_who_they_played_with_most(filled_db):   # noqa: F811
    c = kit.ctx()
    ids = {game.game_id(p, "secret"): p for p in c.players["player_id"]}
    me = next(p for p in made(c) if ids[p["id"]] == c.me_id)
    want = c.table(c.me_id, drop_excluded=False)["partner_id"].value_counts()
    assert [m["times"] for m in me["mates"]] == sorted(want, reverse=True)[:game.MATES]
    assert all(want[ids[m["id"]]] == m["times"] for m in me["mates"])
    assert me["partner"] == me["mates"][0]["id"]
    # of a part of the players only partners who go along as well
    few = {c.me_id, ids[me["partner"]]}
    assert [len(p["mates"]) for p in made(c, only=few)] == [1, 1]


def test_the_ids_stay_the_same(empty_db):   # noqa: F811
    with db.session_scope(empty_db) as s:
        secret = game.get_secret(s)
    with db.session_scope(empty_db) as s:
        assert game.get_secret(s) == secret and len(secret) == 64
    assert game.game_id(7, secret) == game.game_id(7, secret) != game.game_id(7, "another")


def test_what_was_said_moves_along_with_a_merge(filled_db):     # noqa: F811
    with db.session_scope(filled_db) as s:
        keep = s.get(db.Player, db.get_me_id(s))
        copy = db.Player(name=keep.name)
        s.add(copy)
        s.flush()
        game.set_said(s, {copy.id: {"looks": "Tall guy"}})
        importer.merge_players(s, keep.id, copy.id)
        assert game.get_said(s) == {keep.id: {"looks": "Tall guy"}}


async def test_the_page_fetches_the_parcel(filled_db, user: User):  # noqa: F811
    with db.session_scope(filled_db) as s:
        game.set_said(s, {db.get_me_id(s): {"side": "Left"}})
    everyone, mine = [(await user.http_client.get(f"/game/players.json?scope={x}")) for x in ("all", "mine")]
    assert everyone.headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in everyone.headers
    assert everyone.json()["padelApp"] == "people"
    assert len(everyone.json()["people"]) >= len(mine.json()["people"]) > 50
    assert [p["said"] for p in mine.json()["people"] if "said" in p] == [{"side": "Left"}]


def test_players_only_go_to_the_game(monkeypatch):
    from padel.pages import game as page
    monkeypatch.delenv("GAME_ORIGIN", raising=False)
    assert page.game_origin() == "https://jessezwienenberg.github.io"
    assert "game.postMessage(parcel, origin)" in page.send_script("all", page.game_origin())


async def test_the_page_takes_a_list_and_shows_the_names_first(filled_db, user: User):  # noqa: F811
    me = kit.ctx().me_id
    await user.open("/game")
    await user.should_see("Nobody described yet.")
    upload = next(iter(user.find(kind=ui.upload).elements))
    data = sheet([me, "Plays in a purple hat", None, "Left", None], [99999, "A stranger", None, None, None])
    await upload.handle_uploads([ui.upload.SmallFileUpload("list.xlsx", "application/octet-stream", data)])
    await user.should_see("1 player in this list", retries=30)
    await user.should_see(kit.ctx().name(me))
    await user.should_see("left out: player 99999")
    with db.session_scope(filled_db) as s:
        assert game.get_said(s) == {}           # nothing is kept before Save
    user.find(marker="said-save").click()
    await user.should_see("1 players described", retries=30)
    with db.session_scope(filled_db) as s:
        assert game.get_said(s) == {me: {"looks": "Plays in a purple hat", "side": "Left"}}


async def test_the_page_without_matches(empty_db, user: User):  # noqa: F811
    await user.open("/game")
    await user.should_see("Glass & Glory")
    await user.should_not_see("Send to Glass & Glory")
