"""The fixtures hold made-up players only: a real saved page names other people, with their ratings.

They are made with scripts/anonymise_page.py. The first test fails on a page that was not: its players,
member numbers and links do not look made up. The others test the script itself, on the made-up pages.
"""
import importlib.util
import re
from pathlib import Path

import pytest

from padel import importer, parser

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = sorted((ROOT / "tests" / "fixtures").iterdir())
_spec = importlib.util.spec_from_file_location("anonymise_page", ROOT / "scripts" / "anonymise_page.py")
anon = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(anon)


def players_on(raw: str) -> set[str]:
    if parser.is_category_page(raw):
        page = parser.parse_category_page(raw)
        played = {n for h in page.played.values() for m in h.matches for n in [h.name, *m.partner, *m.opponents]}
        return {p.name for p in page.players} | played
    page = parser.parse_page(raw)
    return {p.name for m in page.matches for p in m.players} | {page.owner_name}


def is_made_up(kind: str, value: str) -> bool:
    made = {"guid": rf"\d{{8}}{anon.GUID_TAIL}", "hex": r"0{20,}\d+", "number": r"\d{1,3}",
            "profile": rf"{anon.PROFILE_PREFIX}\d{{8}}AAA", "member": rf"{anon.MEMBER_PREFIX}\d{{6}}"}
    return bool(re.fullmatch(made[kind], value)) or value.lower() in anon.PUBLIC_GUIDS | anon.PUBLIC_HEX


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_every_fixture_is_made_up(path):
    assert path.name.startswith(anon.PREFIX) and path.suffix == ".html", "make it with scripts/anonymise_page.py"
    raw = path.read_text(encoding="utf-8")
    firsts = set(anon.MEN + anon.WOMEN + anon.ACCENTS)
    lasts = {x.lower() for x in [*anon.LAST, anon.LAST_ACCENT]}
    players = players_on(raw)
    assert players and all(n.split()[0] in firsts and set(n.split()[-1].lower().split("-")) <= lasts for n in players)
    found = [(m.lastgroup, m.group(0)) for m in anon.NUMBERS.finditer(raw)]
    assert found and all(is_made_up(kind, value) for kind, value in found)
    assert not re.search(r"<script|<iframe|<img[^>]+https?:|url\(|@", raw)       # nothing about who was logged in


def as_if_real(name: str) -> str:
    """A made-up page with other numbers and places than the script comes up with, so that it can be told
    whether they were replaced."""
    raw = (ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8")
    raw = re.sub(rf"(?<![\dA-Za-z]){anon.MEMBER_PREFIX}(\d{{6}})(?!\d)", r"42\1", raw)
    raw = raw.replace(anon.PROFILE_PREFIX, "003REAL").replace(anon.GUID_TAIL, "-1111-4111-8111-111111111111")
    raw = re.sub(r"0{20,}(?=\d)", lambda m: "1" * len(m.group(0)), raw)
    for place in anon.PLACES:
        raw = raw.replace(place, "Oud" + place.lower()).replace(place.upper(), "OUD" + place.upper())
    return raw


def test_anonymise_changes_the_people_and_nothing_the_tests_need():
    old = [as_if_real(f) for f in ("made_up_history_2026-2027.html", "made_up_rating_retired.html",
                                   "made_up_category_hd5.html")]
    new, fake = anon.anonymise(old, seed=1)
    changed = {a: b for a, b in fake.people.items() if a != b}
    assert len(changed) > 100
    for a, b in zip(old, new):
        assert {fake.people[n] for n in players_on(a)} == players_on(b)
        if parser.is_category_page(a):
            continue
        pa, pb = parser.parse_page(a), parser.parse_page(b)
        moves = {}
        for x, y in zip(pa.matches, pb.matches):
            assert (x.date, x.sets, x.winner, x.walkover) == (y.date, y.sets, y.winner, y.walkover)
            for p, q in zip(x.players, y.players):
                if p.rating is not None:
                    moves.setdefault(p.name, set()).add(round(q.rating - p.rating, 4))
        # every player moves by one amount, and far enough
        assert moves and all(len(v) == 1 and min(v) >= anon.LEAST / 10000 for v in moves.values())
        # so the app finds the same: the rating chain, the formula and the header still fit
        a_checks, b_checks = ([(c["name"], c["status"]) for c in importer.validate(p)["checks"]] for p in (pa, pb))
        assert a_checks == b_checks and ("Formula", "ok") in b_checks


def test_anonymise_stops_when_something_real_is_left():
    raw = as_if_real("made_up_history_2026-2027.html")
    name = sorted(players_on(raw))[0]
    hidden = raw.replace("<main ", f'<main data-note="{name}" ', 1)        # a place the script does not know
    with pytest.raises(SystemExit, match="still there"):
        anon.anonymise([hidden], seed=1)
