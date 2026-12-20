import math

import pytest

import rating
from importer import predicted_owner_change


def test_known_match_from_sample():
    # the sample page's 18-10-2026 HD1 match: won 2-6 6-2 6-2, reported -0.0610
    p = rating.predict([5.7920, 7.4109], [7.6159, 5.9846], [(2, 6), (6, 2), (6, 2)])
    assert p.winner == "a" and p.v == 4
    assert p.change_a == pytest.approx(-0.0610, abs=5e-5)
    assert p.change_b == pytest.approx(0.0610, abs=5e-5)
    assert p.gain_a == pytest.approx(0.0610, abs=5e-5)


def test_predicted_equals_reported_for_every_sample_match(page):
    played = [m for m in page.matches if not m.walkover]
    assert len(played) == 58
    mismatches = [m for m in played
                  if rating.is_mismatch(m.reported_change, predicted_owner_change(m))]
    assert mismatches == []


def test_winners_never_worse_losers_never_better():
    # heavy favourites win narrowly: raw > 0, nobody changes
    p = rating.predict([4.0, 4.0], [7.0, 7.0], [(7, 6), (7, 6)])
    assert p.raw > 0 and p.change_a == 0 and p.change_b == 0
    assert p.perf_a < 0 and p.clamp_a == pytest.approx(p.perf_a)      # rating saved
    assert p.perf_b > 0 and p.clamp_b == pytest.approx(p.perf_b)      # rating missed
    assert p.break_even_margin > 2


def test_super_tiebreak_counts_as_one_game():
    p = rating.predict([6, 6], [6, 6], [(6, 4), (4, 6), (10, 8)])
    assert p.v == 1
    assert p.raw == pytest.approx(0.5 * (0.5 - 0.5 - 1 / 24))
    assert rating.set_games(8, 10) == (0, 1) and rating.set_games(7, 6) == (7, 6)


def test_v_is_clamped_at_zero():
    # winners won fewer games: 0-6 7-6 7-6 -> V = 14 - 18 = -4 -> clamped to 0
    p = rating.predict([6, 6], [6, 6], [(0, 6), (7, 6), (7, 6)])
    assert p.v_unclamped == -4 and p.v == 0 and p.raw == 0
    assert p.score_a == 0.5


def test_loser_perspective_and_symmetry():
    a = rating.predict([6.2, 6.0], [5.5, 5.8], [(3, 6), (2, 6)])
    assert a.winner == "b"
    b = rating.predict([5.5, 5.8], [6.2, 6.0], [(6, 3), (6, 2)])
    assert a.change_a == pytest.approx(b.change_b) and a.change_b == pytest.approx(b.change_a)
    assert a.expected_a + a.expected_b == pytest.approx(1)
    assert a.score_a + a.score_b == pytest.approx(1)
    assert a.perf_a == pytest.approx(-a.perf_b)


def test_gender_constant_only_matters_when_asymmetric():
    sets = [(6, 3), (6, 3)]
    base = rating.predict([6, 6], [6, 6], sets)
    same = rating.predict([6, 6], [6, 6], sets, genders=(["M", "F"], ["F", "M"]), c=0.7)
    assert same.raw == pytest.approx(base.raw)
    asym = rating.predict([6, 6], [6, 6], sets, genders=(["M", "F"], ["M", "M"]), c=0.7)
    assert asym.avg_a == pytest.approx(6.35) and asym.raw != pytest.approx(base.raw)


def test_estimate_c_recovers_constant():
    true_c = 0.45
    samples = []
    for ta, tb, sets in [([6.0, 6.4], [6.1, 6.2], [(6, 3), (6, 4)]),
                         ([5.5, 7.0], [6.0, 6.0], [(6, 2), (6, 2)]),
                         ([6.8, 6.9], [6.2, 6.6], [(7, 5), (6, 3)])]:
        g = (["M", "F"], ["M", "M"])
        p = rating.predict(ta, tb, sets, g, true_c)
        samples.append({"team_a": ta, "team_b": tb, "sets": sets, "genders": g, "winner": p.winner,
                        "reported_winner_change": round(p.change_a, 4)})
    c, n = rating.estimate_c(samples)
    assert n == 3 and c == pytest.approx(true_c, abs=0.01)
    assert rating.estimate_c([]) == (None, 0)


def test_match_performance_rating():
    # an even match won 6-0 6-0: S = 1 is clipped to 0.98
    r = rating.match_performance_rating(1.0, own_rating=6.0, own_avg=6.0, opp_avg=6.0)
    assert r == pytest.approx(6.0 - math.log(0.98 / 0.02) / 0.9)
    # scoring exactly as expected against equal opponents = own rating
    assert rating.match_performance_rating(0.5, 6.3, 6.0, 6.0) == pytest.approx(6.3)


def test_player_and_team_performance_ratings():
    x = rating.match_performance_offset(0.7, own_avg=5.5, opp_avg=5.8)
    assert rating.match_performance_rating(0.7, 6.0, 5.5, 5.8) == pytest.approx(6.0 + x)
    pr = rating.performance_ratings(6.0, 5.0, x)
    assert pr.shared == pytest.approx(6.0 + x)
    assert pr.player == pytest.approx(6.0 + 2 * x)
    assert pr.team == pytest.approx(5.5 + x)
    # the player rating with the partner at their own rating gives the team rating, and a team at that
    # average is expected to score exactly what it scored
    assert (pr.player + 5.0) / 2 == pytest.approx(pr.team)
    assert rating.f(5.8 - pr.team) == pytest.approx(0.7)
    # as expected: all three equal the ratings
    x0 = rating.match_performance_offset(rating.f(5.8 - 5.5), own_avg=5.5, opp_avg=5.8)
    pr0 = rating.performance_ratings(6.0, 5.0, x0)
    assert (pr0.shared, pr0.player, pr0.team) == pytest.approx((6.0, 6.0, 5.5))


def test_period_performance_rating():
    own, opp = [6.0, 6.0, 6.0], [6.0, 6.5, 5.5]
    expected = [rating.f(o - a) for a, o in zip(own, opp)]
    assert rating.period_performance_rating(own, own, opp, expected) == pytest.approx(6.0, abs=1e-6)
    better = [min(1, e + 0.1) for e in expected]
    assert rating.period_performance_rating(own, own, opp, better) < 6.0
    assert rating.period_performance_rating([], [], [], []) is None


def test_whatif_grid_has_one_row_per_margin():
    grid = rating.whatif_grid([6, 6], [6, 6])
    assert [r["margin"] for r in grid] == list(range(12, -5, -1))      # 12 down to -4: 17 rows
    by = {r["margin"]: r for r in grid}
    assert by[12]["score"] == "6-0 6-0" and by[4]["score"] == "6-4 6-4" and by[0]["score"] == "6-4 3-6 10-8"
    assert by[-4]["score"] == "7-6 0-6 10-8"
    assert by[12]["gain_if_won"] == pytest.approx(0.25)
    assert by[12]["gain_if_lost"] == pytest.approx(-0.25)
    assert by[1]["gain_if_won"] == pytest.approx(0.5 / 24)
    # even teams: f(0) = 0.5, so raw = -V / 48 for the winners, with V clamped to >= 0
    for m, r in by.items():
        v = max(m, 0)
        assert r["gain_if_won"] == pytest.approx(v / 48) and r["gain_if_lost"] == pytest.approx(-v / 48)


def test_whatif_example_scores_have_their_margin():
    for margin, sets in rating.MARGIN_SCORES:
        p = rating.predict([6, 6], [6, 6], sets, winner="a")
        assert p.v_unclamped == margin and p.v == max(margin, 0) and not p.retired
        assert all(rating.is_finished_set(*s) for s in sets)


def test_no_win_has_more_than_four_games_fewer():
    """The winners' two sets cost at least one game each over the loser (7-6, or a super tiebreak = 1-0)
    and the lost set at most six (0-6): -4 is the lowest margin, so the grid covers every win."""
    won = [(7, 6), (10, 8)]
    lowest = min(rating.predict([6, 6], [6, 6], [a, (0, 6), b], winner="a").v_unclamped
                 for a in won for b in won)
    assert lowest == -4 == min(m for m, _ in rating.MARGIN_SCORES)


@pytest.mark.parametrize("team_a,team_b", [([5.0, 5.4], [6.1, 5.9]), ([6.2, 6.0], [5.1, 5.3])])
def test_whatif_grid_equals_any_score_with_that_margin(team_a, team_b):
    """The grid's change for a margin is the change of every score with that margin, clamping included,
    for the favourite and the underdog alike."""
    by = {r["margin"]: r for r in rating.whatif_grid(team_a, team_b)}
    others = {0: [(2, 6), (6, 4), (7, 5)], 1: [(7, 6), (6, 7), (7, 6)], 2: [(6, 4), (4, 6), (6, 4)],
              3: [(6, 3), (3, 6), (6, 3)], 4: [(7, 5), (7, 5)], 6: [(6, 0), (0, 6), (6, 0)],
              8: [(6, 4), (6, 0)], 12: [(6, 0), (6, 0)]}
    others_neg = {-4: [(0, 6), (7, 6), (7, 6)], -1: [(6, 4), (1, 6), (7, 5)],     # three full sets
                  -3: [(1, 6), (7, 6), (10, 4)]}                                  # seen in the real data
    for margin, sets in [*others.items(), *others_neg.items()]:
        win = rating.predict(team_a, team_b, sets, winner="a")
        loss = rating.predict(team_a, team_b, [(y, x) for x, y in sets], winner="b")
        assert by[margin]["gain_if_won"] == pytest.approx(win.gain_a)
        assert by[margin]["gain_if_lost"] == pytest.approx(loss.gain_a)
    # fewer games than the losers counts as margin 0
    for margin in (-1, -2, -3, -4):
        assert by[margin]["gain_if_won"] == pytest.approx(by[0]["gain_if_won"])
        assert by[margin]["gain_if_lost"] == pytest.approx(by[0]["gain_if_lost"])


def test_gender_bonus_by_pairing():
    c = (1.6, 1.4, 1.0)
    assert rating.gender_bonus((1, 0), c) == (0.8, 0.0)
    assert rating.gender_bonus((0, 2), c) == (0.0, 1.4)
    assert rating.gender_bonus((2, 1), c) == (0.5, 0.0)            # c3 / 2, not c2 - c1 / 2
    assert rating.gender_bonus((1, 1), c) == rating.gender_bonus((2, 2), c) == (0.0, 0.0)
    assert rating.gender_bonus(None, c) == (0.0, 0.0)
    assert rating.gender_constants(0.5) == (0.5, 0.5, 0.5)         # one number: the old single c
    assert rating.gender_constants((1.6, 1.4)) == (1.6, 1.4, 1.6)  # no c3: c3 = c1
    sets = [(6, 3), (6, 3)]
    two_v_one = rating.predict([6, 6], [6, 6], sets, (["F", "F"], ["M", "F"]), c)
    assert two_v_one.avg_a - two_v_one.avg_b == pytest.approx(0.5)
    unknown = rating.predict([6, 6], [6, 6], sets, (["F", None], ["M", "M"]), c)
    assert unknown.avg_a == unknown.avg_b == 6                     # a gender unknown: no bonus
    assert rating.women_counts((["F", "F"], ["M", "F"])) == (2, 1)
    assert rating.women_counts((["F", None], ["M", "F"])) is None


def test_estimate_uses_only_its_own_pairing():
    c = (1.6, 1.4, 1.0)
    samples = []
    for ta, tb, g in [([7.0, 7.2], [5.9, 6.1], (["F", "F"], ["M", "M"])),     # 2 v 0
                      ([6.0, 6.5], [5.8, 6.2], (["M", "F"], ["M", "M"])),     # 1 v 0
                      ([6.4, 6.6], [6.0, 6.1], (["F", "F"], ["M", "F"])),     # 2 v 1
                      ([6.1, 6.3], [6.7, 6.6], (["M", "F"], ["F", "F"]))]:    # 1 v 2
        p = rating.predict(ta, tb, [(6, 2), (6, 4)], g, c, winner="a")
        assert p.change_a < 0
        samples.append({"team_a": ta, "team_b": tb, "sets": [(6, 2), (6, 4)], "genders": g, "winner": "a",
                        "reported_winner_change": round(p.change_a, 4)})
    for pairing, n_expected, value in (((1, 0), 1, 1.6), ((2, 0), 1, 1.4), ((2, 1), 2, 1.0)):
        est, n = rating.estimate_c(samples, pairing)
        assert n == n_expected and est == pytest.approx(value, abs=0.01)


@pytest.mark.parametrize("sets,winner,expected", [
    ([(6, 4), (6, 2)], "a", [[(6, 4), (6, 2)]]),                              # complete
    ([(6, 4), (4, 6), (10, 8)], "a", [[(6, 4), (4, 6), (10, 8)]]),
    ([(2, 6)], "b", [[(2, 6)]]),                                               # a one-set match
    ([(6, 4), (3, 0)], "a", [[(6, 4), (6, 0)]]),                               # retired, leader wins
    ([(6, 4), (5, 5)], "a", [[(6, 4), (7, 5)]]),
    ([(6, 4), (6, 6)], "a", [[(6, 4), (7, 6)]]),
    ([(6, 4), (2, 1)], "b", [[(6, 4), (2, 6), (0, 6)], [(6, 4), (2, 6), (0, 10)]]),
    ([(2, 6), (4, 5)], "a", [[(2, 6), (7, 5), (6, 0)], [(2, 6), (7, 5), (10, 0)]]),
    ([(6, 4)], "b", [[(6, 4), (0, 6), (0, 6)], [(6, 4), (0, 6), (0, 10)]]),   # retired after one set
    ([(6, 4), (4, 6)], "a", [[(6, 4), (4, 6), (6, 0)], [(6, 4), (4, 6), (10, 0)]]),
    ([(6, 4), (4, 6), (3, 2)], "a", [[(6, 4), (4, 6), (6, 2)], [(6, 4), (4, 6), (10, 2)]]),
    ([(6, 4), (4, 6), (8, 7)], "a", [[(6, 4), (4, 6), (10, 7)]]),             # 8+ games: a super tiebreak
])
def test_completions_after_retirement(sets, winner, expected):
    assert rating.completions(sets, winner) == expected


def test_retired_match_picks_the_third_set_that_fits():
    ta, tb, sets = [6.2, 6.4], [6.0, 6.3], [(2, 6), (4, 5)]          # team a wins: b retired while ahead
    full = rating.predict(ta, tb, [(2, 6), (7, 5), (6, 0)], winner="a")
    stb = rating.predict(ta, tb, [(2, 6), (7, 5), (10, 0)], winner="a")
    assert full.change_a != pytest.approx(stb.change_a)
    default = rating.predict(ta, tb, sets, winner="a")
    assert default.retired and default.sets_used == ((2, 6), (7, 5), (6, 0))
    assert default.change_a == pytest.approx(full.change_a)
    picked = rating.predict(ta, tb, sets, winner="a", reported_winner_change=round(stb.change_a, 4))
    assert picked.sets_used == ((2, 6), (7, 5), (10, 0)) and picked.change_a == pytest.approx(stb.change_a)
    assert not rating.predict(ta, tb, [(6, 4), (6, 2)]).retired


def test_one_odd_match_does_not_move_the_estimate():
    """Seen in the real data: one 1 v 0 match that only fits without a bonus."""
    samples = []
    for i, (ta, tb, sets) in enumerate([([6.0, 6.5], [5.8, 6.2], [(6, 3), (6, 4)]),
                                         ([5.9, 6.3], [5.7, 6.0], [(6, 2), (6, 1)]),
                                         ([6.2, 6.4], [6.0, 5.9], [(7, 5), (6, 4)]),
                                         ([9.0, 9.2], [8.2, 8.3], [(6, 0), (6, 1)])]):
        g = (["F", "M"], ["M", "M"])
        p = rating.predict(ta, tb, sets, g, 0.0 if i == 3 else 1.6, winner="a")   # the last one: no bonus
        assert p.change_a < 0
        samples.append({"team_a": ta, "team_b": tb, "sets": sets, "genders": g, "winner": "a",
                        "reported_winner_change": round(p.change_a, 4)})
    est, n = rating.estimate_c(samples)
    assert n == 4 and est == pytest.approx(1.6, abs=0.01)


def test_win_chance_curve_and_fit():
    """F3: the win chance is the expected-score curve with its own slope; the fit recovers that slope."""
    import random
    assert rating.win_chance(0.0) == 0.5
    assert rating.win_chance(0.5, 0.9) == pytest.approx(rating.f(0.5))
    assert rating.win_chance(0.5) > rating.f(0.5) and rating.win_chance(-0.5) < rating.f(-0.5)
    assert rating.win_chance(1.0) + rating.win_chance(-1.0) == pytest.approx(1.0)
    rnd = random.Random(7)
    ds = [rnd.uniform(-2, 2) for _ in range(4000)]
    won = [rnd.random() < rating.win_chance(d, 1.4) for d in ds]
    assert rating.fit_win_chance_k(ds, won) == pytest.approx(1.4, abs=0.12)
    assert rating.fit_win_chance_k(ds[:10], won[:10]) is None            # too few matches
    assert rating.fit_win_chance_k(ds, [d > 0 for d in ds]) is None      # the favourite always won: no finite k
