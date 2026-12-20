from datetime import date

import parser


def test_header(page):
    assert page.kind == "page" and page.ok
    assert page.owner_name == "Daan Duinroos"
    assert page.member_no == "99000024"
    assert page.profile_guid == "00000030-0000-4000-8000-000000000000"
    assert (page.level, page.next_level, page.next_level_from) == (6, 5, "1-1-2027")
    assert page.current_rating == 5.4124


def test_season_summary(page):
    s = page.season
    assert s.label == "2025 - 2026"
    assert s.snapshot_guid == "00000015-0000-4000-8000-000000000000"
    assert (s.start_rating, s.n_matches, s.end_rating, s.total_change) == (9.0, 62, 5.731, 3.269)
    assert s.improved is True and s.is_current is False
    assert ("2026 - 2027", "00000014-0000-4000-8000-000000000000") in page.seasons_available
    assert len(page.seasons_available) == 8


def test_match_count_equals_header(page):
    assert len(page.matches) == 62
    assert sum(m.walkover for m in page.matches) == 4
    assert all(len(m.team1) == 2 and len(m.team2) == 2 for m in page.matches)
    assert all(p.member_no for m in page.matches for p in m.players)


def test_first_match_fields(page):
    m = page.matches[0]
    assert m.date == date(2026, 10, 18)
    assert m.event_name == "Najaarscompetitie Padel 2026"
    assert m.draw.startswith("Padel Heren Zondag (4HD)")
    assert (m.round, m.match_code, m.event_type) == ("Ronde 2", "HD3", "league")
    assert (m.team1_name, m.team2_name) == ("EIKENRODE 2", "Padelhal Zilverdam 1")
    assert [p.name for p in m.team1] == ["Gijs Kruisbek", "Thijs Boomklever"]
    assert [p.rating for p in m.team2] == [7.0443, 5.731]
    assert [p.member_no for p in m.players] == ["99000072", "99000073", "99000074", "99000024"]
    assert m.sets == [(6, 1), (3, 6), (5, 7)]
    assert (m.winner, m.owner_team, m.owner_result) == (2, 2, "W")
    assert m.reported_change == 0.0


def test_tournament_match_with_super_tiebreak_duration_and_location(page):
    m = next(x for x in page.matches if x.date == date(2026, 7, 23) and x.round == "Ronde 2")
    assert m.event_type == "tournament"
    assert m.sets == [(6, 4), (4, 6), (8, 10)] and m.winner == 2
    assert m.duration_min == 104 and m.location == "Padel - Padelbaan 1"
    assert m.reported_change == -0.0406


def test_duration_uses_visible_text(page):
    # datetime="PT4H49M" but the page shows 28h 49m
    m = next(x for x in page.matches if x.date == date(2026, 8, 12) and x.draw.startswith("Padel HD6"))
    assert m.duration_min == 28 * 60 + 49


def test_walkover(page):
    m = next(x for x in page.matches if x.date == date(2026, 6, 1))
    assert m.walkover and m.sets == [] and m.reported_change is None
    assert m.winner == 2 and m.owner_result == "W"
    assert all(p.rating is None for p in m.players)


def test_loss_has_positive_change(page):
    m = next(x for x in page.matches if x.date == date(2026, 9, 27))
    assert m.owner_result == "L" and m.reported_change == 0.1709


def test_fragment(html):
    text = html.decode("utf-8")
    start = text.index('<ol class="match-group">')
    end = text.index("</ol>", start) + len("</ol>")
    frag = parser.parse_page(text[start:end])
    assert frag.kind == "fragment" and frag.ok
    assert len(frag.matches) == 62
    assert frag.member_no == "99000024" and frag.owner_name == "Daan Duinroos"
    assert frag.season is None


def test_page_saved_without_match_list(html):
    text = html.decode("utf-8")
    start = text.index('<ol class="match-group">')
    end = text.index("</ol>", start) + len("</ol>")
    collapsed = parser.parse_page(text[:start] + text[end:])
    assert collapsed.has_padel_summary and not collapsed.match_list_loaded
    assert collapsed.errors == [parser.NOT_EXPANDED_MESSAGE]
    assert collapsed.season.n_matches == 62


def test_tennis_sections_are_ignored(html):
    # put a (fake) tennis match in the tennis panel: it must not be picked up
    text = html.decode("utf-8")
    start = text.index('<li class="match-group__item">')
    end = text.index("</li>", text.index('class="match__footer"', start))
    one = text[start:end] + "</li>"
    marker = "Geen wedstrijden gevonden</p>"
    hacked = text.replace(marker, marker + '<ol class="match-group">' + one + "</ol>", 1)
    assert len(parser.parse_page(hacked).matches) == 62


def test_dutch_numbers():
    assert parser.parse_dutch_number("5,4124") == 5.4124
    assert parser.parse_dutch_number(" (6,8831)") == 6.8831
    assert parser.parse_dutch_number("-0,0610") == -0.061
    assert parser.parse_dutch_number("") is None
    assert parser.normalize_season("Seizoen 2019-2021") == "2019 - 2021"


def test_member_numbers_follow_names_not_h2h_order(page):
    # 21-6-2026: the H2H link lists the owner's team first although his row is second
    ms = [m for m in page.matches if m.date == date(2026, 6, 21)]
    assert len(ms) == 2 and all(m.ids_reordered for m in ms)
    assert sum(m.ids_reordered for m in page.matches) == 2
    by_name = {p.name: p.member_no for m in ms for p in m.players}
    assert by_name["Daan Duinroos"] == "99000024"
    assert by_name["Ruben Vuurdoorn"] == "99000123"
    assert by_name["Milan ten Winterkoning"] == "99000119"
    names, members = {}, {}
    for m in page.matches:
        for p in m.players:
            names.setdefault(p.name, set()).add(p.member_no)
            members.setdefault(p.member_no, set()).add(p.name)
    assert all(len(v) == 1 for v in names.values())
    assert all(len(v) == 1 for v in members.values())
    assert all("99000024" in [p.member_no for p in (m.team1 if m.owner_team == 1 else m.team2)]
               for m in page.matches)
