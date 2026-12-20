import copy

import pytest
from sqlalchemy import func, select

import db
import importer
import parser


def status(report, name):
    return next(c for c in report["checks"] if c["name"] == name)["status"]


def test_validation_report(page):
    rep = importer.validate(page)
    assert rep["ok"]
    assert status(rep, "Match count") == "ok"
    assert status(rep, "Rating chain") == "ok"
    assert status(rep, "End rating") == "ok"
    assert status(rep, "Formula") == "ok"
    # header start 9.0000 but first rated match starts at 6.3000: reported, not an error
    assert status(rep, "Start rating") == "info"
    assert "58 of 58" in next(c for c in rep["checks"] if c["name"] == "Formula")["detail"]


def test_chain_order_is_oldest_first(page):
    ordered, breaks, reordered = importer.chronological(page)
    assert breaks == [] and reordered is False
    assert ordered[0].date.isoformat() == "2026-02-14" and ordered[-1].date.isoformat() == "2026-10-18"


def test_chain_break_and_mismatch_are_flagged(html):
    page = parser.parse_page(html)
    m = next(x for x in page.matches if x.reported_change == -0.2044)
    m.reported_change = -0.1044
    rep = importer.validate(page)
    assert status(rep, "Rating chain") == "warning"
    assert status(rep, "Formula") == "warning"
    assert status(rep, "End rating") == "ok"   # the last match is untouched


def test_same_date_matches_are_reordered_to_fit_the_chain(html):
    page = parser.parse_page(html)
    i = next(k for k, x in enumerate(page.matches) if x.date.isoformat() == "2026-10-18")
    page.matches[i], page.matches[i + 1] = page.matches[i + 1], page.matches[i]
    ordered, breaks, reordered = importer.chronological(page)
    assert breaks == [] and reordered is True


def test_old_season_gets_no_formula_check(page):
    rep = importer.validate(page, season="2024 - 2025")
    assert status(rep, "Formula") == "info"


def test_import_is_idempotent_and_keeps_annotations(page, db_url):
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, copy.deepcopy(page), "daan.html")
        assert (res.n_matches, res.n_new, res.n_existing) == (62, 62, 0)
        me = db.get_me_id(s)
        assert me == res.owner_player_id
        mid = s.execute(select(db.Match.id).where(db.Match.walkover.is_(False))).scalars().first()
        db.upsert_annotation(s, mid, me, side="L", note="keep me")
        partner = s.execute(select(db.Player).where(db.Player.name == "Pepijn Merelveld")).scalar_one()
        partner.gender = "M"
        n_players = s.scalar(select(func.count()).select_from(db.Player))

    with db.session_scope(db_url) as s:
        res = importer.import_page(s, copy.deepcopy(page), "daan-again.html")
        assert (res.n_new, res.n_existing, res.n_players_new) == (0, 62, 0)
        assert s.scalar(select(func.count()).select_from(db.Match)) == 62
        assert s.scalar(select(func.count()).select_from(db.Player)) == n_players
        assert s.scalar(select(func.count()).select_from(db.PlayerSeason)) == 1
        assert s.scalar(select(func.count()).select_from(db.Import)) == 2
        a = s.get(db.MatchAnnotation, (mid, me))
        assert (a.side, a.note) == ("L", "keep me")
        assert s.execute(select(db.Player).where(db.Player.name == "Pepijn Merelveld")).scalar_one().gender == "M"
        owner = s.get(db.Player, me)
        assert (owner.member_no, owner.level, owner.next_level, owner.current_rating) == ("99000024", 6, 5, 5.4124)
        ps = s.execute(select(db.PlayerSeason)).scalar_one()
        assert (ps.season, ps.start_rating, ps.end_rating, ps.n_matches) == ("2025 - 2026", 9.0, 5.731, 62)


def test_dedupe_key_is_the_same_from_the_opponents_page(page):
    m = next(x for x in page.matches if not x.walkover)
    other = copy.deepcopy(m)
    other.team1, other.team2 = list(reversed(m.team2)), m.team1
    other.sets = [(b, a) for a, b in m.sets]
    other.winner, other.owner_team = 3 - m.winner, 1
    other.reported_change = -m.reported_change
    assert importer.dedupe_key(other) == importer.dedupe_key(m)
    assert importer.winner_change(other) == pytest.approx(importer.winner_change(m))


def test_fragment_import_needs_a_season(html, db_url):
    text = html.decode("utf-8")
    start = text.index('<ol class="match-group">')
    frag = parser.parse_page(text[start:text.index("</ol>", start) + 5])
    with db.session_scope(db_url) as s:
        with pytest.raises(ValueError):
            importer.import_page(s, copy.deepcopy(frag), "frag.html")
    with db.session_scope(db_url) as s:
        res = importer.import_page(s, frag, "frag.html", season="2025 - 2026")
        assert res.n_new == 62 and res.owner_player_id is not None


def test_unexpanded_page_is_rejected(html, db_url):
    text = html.decode("utf-8")
    start = text.index('<ol class="match-group">')
    page = parser.parse_page(text[:start] + text[text.index("</ol>", start) + 5:])
    assert importer.validate(page)["ok"] is False
    with db.session_scope(db_url) as s:
        with pytest.raises(ValueError, match="saved without the match list"):
            importer.import_page(s, page, "x.html")
