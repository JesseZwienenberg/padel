"""The groups (Groep A, B, ...) of a tournament category: reading the page, storing it, everybody's chances."""
import copy
import itertools

import pytest

from padel import db, importer, metrics, parser

T = "00000029-0000-4000-8000-000000000000"          # the tournament of the made-up category page


def draw_html(teams, matches=(), number=14, name="Groep C", tournament=T, standings=True, tag="html", others=(),
              menu=True):
    """The page of a group with MijnKNLTB's markup. teams: [[(player number, name), ...], ...]; matches:
    (team, team, "di 24-11-2026 18:00" or "", sets, winner[, round]); a team None is a bye.
    menu=False: the other groups are links and only the Favoriet button has the group's number."""
    link = lambda n, x: (f'<a class="nav-link" href="https://mijnknltb.toernooi.nl/tournament/{tournament}/Player/{n}">'      # noqa: E731
                         f'<span class="nav-link__value">{x}</span></a>')
    mlink = lambda n, x: f'<a class="nav-link" href="/sport/player.aspx?id={tournament}&amp;player={n}"><span class="nav-link__value">{x}</span></a>'      # noqa: E731

    def row(team, won):
        people = "".join(f'<div class="match__row-title-value"><span class="match__row-title-value-content">'
                         f'{mlink(n, x + (" [3]" if i == 0 else ""))}</span></div>' for i, (n, x) in enumerate(teams[team])) \
            if team is not None else '<div class="match__row-title-value"><span class="nav-link__value">Bye</span></div>'
        return f'<div class="match__row{" has-won" if won else ""}"><div class="match__row-title">{people}</div></div>'

    blocks = "".join(
        f'<div class="match"><div class="match__header"><ul class="match__header-title"><li class="match__header-title-item">'
        f'Ronde {rnd[0] if rnd else 1}</li></ul></div><div class="match__body"><div class="match__row-wrapper">{row(a, w == 1)}{row(b, w == 2)}</div>'
        f'<div class="match__result">' + "".join(f'<ul class="points"><li class="points__cell">{x}</li><li class="points__cell">{y}'
                                                 f'</li></ul>' for x, y in sets)
        + f'</div></div><div class="match__footer"><ul class="match__footer-list"><li class="match__footer-list-item">{at}'
          f'</li></ul></div></div>' for a, b, at, sets, w, *rnd in matches)
    table = ("<table class='table--new'><thead><tr><th></th><th>Spelers</th><th>GS</th><th>W</th><th>Pt</th></tr></thead><tbody>"
             + "".join(f"<tr><td>{i}</td><td>{''.join(link(n, x) for n, x in t)}</td><td>0</td><td>0</td><td>0</td></tr>"
                       for i, t in enumerate(teams, 1)) + "</tbody></table>") if standings else ""
    options = "".join(f'<option value="/tournament/{tournament.upper()}/Draw/{n}"{" selected" if n == number else ""}>x</option>'
                      for n in sorted({number, *others}))
    top = f"<select>{options}</select>" if menu else (
        "".join(f'<a href="/tournament/{tournament.upper()}/Draw/{n}" class="nav-link">x</a>' for n in others)
        + f'<button class="media__favorite" data-uldata1="{tournament}" data-uldata2="{number}">Favoriet</button>')
    body = (f'<div class="page-subhead module"><h4 class="media__title">Padel HD5 - {name}</h4>{top}</div>'
            f'<div class="module module--card">{table}</div><div class="module module--card">{blocks}</div>')
    if tag == "section":
        return f'<section class="padel-app-draw">{body}</section>'
    return f"<!DOCTYPE html><html><head><title>Schema - X | MijnKNLTB</title></head><body>{body}</body></html>"


@pytest.fixture()
def teams(category_page):
    """The first six registered pairs, as (number, name)."""
    return [[(p.url.rsplit("=", 1)[1], p.name) for p in e.players] for e in category_page.entries[:6]]


def test_an_upcoming_group_has_its_teams_and_schedule_but_no_results(teams):
    [d] = parser.parse_draws(draw_html(teams[:3], [(2, 0, "di 24-11-2026 18:00", [], None), (0, None, "", [], 1),
                                                   (1, 2, "", [], None)]))
    assert (d.key, d.name, d.category, d.tournament_id) == (f"{T}:14", "Groep C", "HD5", T)
    assert d.teams == [[(f"{T}:{n}", name) for n, name in t] for t in teams[:3]]
    # the bye is left out; no time yet is no time
    assert [(m.team1, m.team2, m.at, m.winner, m.sets) for m in d.matches] == [
        (2, 0, "2026-11-24T18:00", None, []), (1, 2, None, None, [])]


def test_a_group_page_with_links_in_place_of_the_menu(teams):
    # how a category with few groups looks before anything is planned: the byes count as played
    matches = [(0, None, "", [], 1), (1, None, "", [], 1), (0, 1, "", [], None), (1, 2, "", [], None), (2, 0, "", [], None)]
    [d] = parser.parse_draws(draw_html(teams[:3], matches, number=7, name="Groep A", others=(8, 9, 11), menu=False))
    assert (d.key, d.name, d.category) == (f"{T}:7", "Groep A", "HD5")
    assert [(m.team1, m.team2, m.at, m.winner) for m in d.matches] == [(0, 1, None, None), (1, 2, None, None), (2, 0, None, None)]


def test_matches_without_a_time_go_by_round(teams):
    v = view(teams[:3], [(1, 0, "", [], None, 3), (0, 2, "", [], None, 2), (2, 1, "", [], None, 1)], [6.0, 5.0, 7.0])
    assert [m["round"] for m in v["matches"]] == [1, 2, 3]
    names = [t["players"][0]["name"] for t in v["teams"]]
    played = [{names[m["a"]], names[m["b"]]} for m in v["matches"]]
    first = [t[0][1] for t in teams[:3]]
    assert played == [{first[2], first[1]}, {first[0], first[2]}, {first[1], first[0]}]


def test_results_and_pages_that_are_no_group(teams, category_page):
    [d] = parser.parse_draws(draw_html(teams[:3], [(2, 0, "di 24-11-2026 18:00", [(3, 6), (5, 7)], 2)]))
    assert (d.matches[0].winner, d.matches[0].sets) == (2, [(3, 6), (5, 7)])
    assert parser.parse_draws(draw_html(teams[:4], standings=False)) == []       # a knock-out draw
    assert parser.parse_draws("<html><body>nothing</body></html>") == []


def test_groups_are_stored_with_their_category(teams, category_page, db_url):
    pages = lambda *a, **k: parser.parse_draws(draw_html(*a, **k))      # noqa: E731
    with db.session_scope(db_url) as s:
        assert importer.import_draws(s, pages(teams[:3])) is None           # the category is not here yet
        gid = importer.import_category(s, copy.deepcopy(category_page))
        assert importer.import_draws(s, pages(teams[:3]) + pages(teams[3:6], number=12, name="Groep A")) == gid
        # half of the players: the group of another category (a mixed one)
        assert importer.import_draws(s, pages([[t[0], (9000 + i, "X Y")] for i, t in enumerate(teams[:3])])) is None
    stored = lambda: db.load_groups(s)[gid]["draws"]      # noqa: E731
    with db.session_scope(db_url) as s:
        assert [d["name"] for d in stored()] == ["Groep A", "Groep C"]
        importer.import_draws(s, pages(teams[:3], [(0, 1, "", [(6, 1), (6, 1)], 1)]))      # read again: replaced
        assert [len(d["matches"]) for d in stored()] == [0, 1]
        importer.import_draws(s, pages(teams[2:5], number=20, name="Groep B"))              # drawn again
        assert [d["name"] for d in stored()] == ["Groep B"]
        importer.import_category(s, copy.deepcopy(category_page))                           # the list again: kept
        assert [d["name"] for d in stored()] == ["Groep B"]


# ------------------------------------------------------------------ chances

def test_forecast_of_an_even_group():
    for n in (3, 4):
        even = {p: 0.5 for p in itertools.combinations(range(n), 2)}
        f = metrics.pool_forecast(n, {}, even)
        assert [x["first"] for x in f] == pytest.approx([1 / n] * n) and [x["top2"] for x in f] == pytest.approx([2 / n] * n)


def test_forecast_by_hand():
    # 0 beat 1. 0 wins the group by beating 2 (.6); if not: 2 beats 1 (.5) gives 2 the group, else a circle of three
    f = metrics.pool_forecast(3, {(0, 1): 0}, {(0, 2): 0.6, (1, 2): 0.5})
    assert [x["first"] for x in f] == pytest.approx([0.6 + 0.2 / 3, 0.2 / 3, 0.2 + 0.2 / 3])
    assert sum(x["top2"] for x in f) == pytest.approx(2)
    assert metrics.pool_forecast(3, {}, {(0, 1): 0.5, (0, 2): None, (1, 2): 0.5}) is None


def test_equal_on_wins_the_match_between_them_decides():
    order = lambda beat: metrics._pool_order([0, 1, 2, 3], beat)      # noqa: E731
    assert order({(0, 1), (0, 2), (3, 0), (1, 2), (1, 3), (2, 3)}) == [[0], [1], [2], [3]]      # 2-1 2-1 1-2 1-2
    assert order({(0, 1), (0, 2), (3, 0), (1, 2), (1, 3), (3, 2)}) == [[0, 1, 3], [2]]          # a circle of three


def test_large_group_is_sampled():
    f = metrics.pool_forecast(6, {}, {p: 0.5 for p in itertools.combinations(range(6), 2)})
    assert [x["first"] for x in f] == pytest.approx([1 / 6] * 6, abs=0.03) and sum(x["first"] for x in f) == pytest.approx(1)


def view(teams, matches, ratings, form=None):
    [d] = parser.parse_draws(draw_html(teams, matches))
    players = {f"{T}:{n}": {"name": x, "player_id": None, "rating": r} for t, r in zip(teams, ratings) for n, x in t}
    chance = lambda a, b: (0.5 + (b[0]["rating"] - a[0]["rating"]) / 10, form)      # noqa: E731
    return metrics.pool_view(d.to_json(), players, chance)


def test_view_orders_teams_and_turns_matches(teams):
    v = view(teams[:3], [(2, 0, "di 24-11-2026 18:00", [(3, 6), (5, 7)], 2)], [6.0, 5.0, 7.0])
    names = [t["players"][0]["name"] for t in v["teams"]]
    assert names[-1] == teams[2][0][1] and not v["complete"]
    first = v["matches"][0]                          # the scheduled one first, the pairs without a match after it
    assert len(v["matches"]) == 3 and first["at"] == "2026-11-24T18:00"
    assert names[first["winner"]] == teams[0][0][1] and names[first["a"]] == teams[0][0][1]
    assert first["sets"] == [(6, 3), (7, 5)] and first["chance"] is None
    assert v["teams"][0]["first_form"] is None       # nobody's form is known
    assert sum(t["first"] for t in v["teams"]) == pytest.approx(1)


def test_finished_group_keeps_the_order_of_the_page(teams):
    v = view(teams[:3], [(0, 1, "", [(6, 0)], 2), (0, 2, "", [(6, 0)], 1), (1, 2, "", [(6, 0)], 2)], [6.0, 5.0, 7.0])
    assert v["complete"] and [t["players"][0]["name"] for t in v["teams"]] == [t[0][1] for t in teams[:3]]
    assert [t["first"] for t in v["teams"]] == [1, 0, 0]


def test_a_team_without_a_rating_gives_no_chances(teams):
    v = view(teams[:3], [], [6.0, None, 7.0])
    assert [t["first"] for t in v["teams"]] == [None] * 3
