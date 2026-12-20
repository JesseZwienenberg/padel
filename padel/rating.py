"""KNLTB padel rating formula (reverse-engineered by Jesse) and derived quantities.

Pure Python, no Streamlit and no database. Lower rating = stronger.

    D    = avg rating of opponents - avg rating of own team   (winners' perspective)
    f(D) = 1 / (1 + exp(-0.9 * D))                            expected score of the winners
    V    = games won - games lost by the winners (super tiebreak = one game), clamped to >= 0
    raw  = 0.5 * (f(D) - 0.5 - V / 24)

Winners: new = old + min(0, raw).  Losers: new = old - min(0, raw).

Gender: the team with more women gets a bonus on its average (weaker = higher number), by the
pairing of women per team; equal numbers (0 v 0, 1 v 1, 2 v 2) get nothing:
    1 v 0: +c1/2   (c1 added to the woman's rating)
    2 v 0: +c2     (c2 added to both women's ratings)
    2 v 1: +c3/2   (c3 added to the extra woman's rating)
A per-team model (2 v 1 = c2 - c1/2) was tried first and failed on Jesse's data: 2 v 1 needs
0.8, not 0.6. `c` is (c1, c2, c3); (c1, c2) means c3 = c1, a single number means all three.

Retirement (forfeit, "opgave"): the match is rated as if the retiring team lost every remaining
game: the set in progress goes to the winners with the fewest games (6-x, 7-5 or 7-6), further
sets 6-0. A third set may have been a super tiebreak (1-0) instead; see `completions`.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Iterable, Sequence

K = 0.9
GAMES_SCALE = 24.0
MISMATCH_TOLERANCE = 0.0002
S_CLIP = (0.02, 0.98)

SetScore = tuple[int, int]
GenderC = "float | tuple[float, ...]"
PAIRINGS = ((1, 0), (2, 0), (2, 1))      # women in the team with more v the other; c1, c2, c3


def gender_constants(c: GenderC) -> tuple[float, float, float]:
    """(c1, c2, c3) for 1 v 0, 2 v 0 and 2 v 1 women, see the module docstring."""
    if isinstance(c, (tuple, list)):
        vals = [float(x or 0.0) for x in c]
        if len(vals) == 2:
            vals.append(vals[0])
        return vals[0], vals[1], vals[2]
    return (float(c or 0.0),) * 3


def gender_bonus(counts: tuple[int, int] | None, c: GenderC) -> tuple[float, float]:
    """(bonus on team a's average, on team b's) for (women in a, women in b). The team with more
    women gets it all; unknown genders (None) or equal numbers give nothing."""
    if not counts or counts[0] == counts[1]:
        return 0.0, 0.0
    c1, c2, c3 = gender_constants(c)
    hi, lo = max(counts), min(counts)
    bonus = {(1, 0): c1 / 2, (2, 0): c2, (2, 1): c3 / 2}[(hi, lo)]
    return (bonus, 0.0) if counts[0] > counts[1] else (0.0, bonus)


def women_counts(genders) -> tuple[int, int] | None:
    """(women in team a, women in team b), or None when a gender is unknown."""
    if not genders:
        return None
    ga, gb = genders
    if any(g not in ("M", "F") for g in list(ga) + list(gb)):
        return None
    return sum(g == "F" for g in ga), sum(g == "F" for g in gb)


def f(d: float) -> float:
    """Expected score for a team whose opponents are rated `d` higher (weaker) on average."""
    return 1.0 / (1.0 + math.exp(-K * d))


# ---------------------------------------------------------------- win chance (not part of the KNLTB formula)
#
# f(D) above is the expected SCORE: it is calibrated against S = 0.5 + margin / 24, so a team "expected
# 58%" is expected to win by about two games. It is not the chance to win the match: on Jesse's data
# (889 rated matches, November 2026) favourites expected 55-60% won 68% of the time. The chance to win
# follows the same logistic shape with a steeper slope, fitted on the results in the database
# (`fit_win_chance_k`); 1.65 is that fit and the default until the user refits it (Data checks).
WIN_CHANCE_K = 1.65


def win_chance(d: float, k: float = WIN_CHANCE_K) -> float:
    """Chance that a team wins the match when its opponents are rated `d` higher (weaker) on average:
    a logistic curve like `f`, with its own slope `k`. Used for 'wins above expected' and shown next
    to the expected score; the rating change itself never uses it."""
    return 1.0 / (1.0 + math.exp(-k * d))


def fit_win_chance_k(ds: Sequence[float], won: Sequence[bool], lo: float = 0.3, hi: float = 5.0) -> float | None:
    """The slope k that makes `win_chance(d, k)` fit the results best (maximum likelihood, one
    parameter, found by golden-section search). `ds` is each match's rating gap D from one team's
    side, `won` whether that team won. None with fewer than 30 matches or when one side always won."""
    pairs = [(float(d), bool(w)) for d, w in zip(ds, won) if d is not None and d == d]
    if len(pairs) < 30 or all(w == (d > 0) for d, w in pairs if d != 0):
        return None

    def nll(k: float) -> float:
        total = 0.0
        for d, w in pairs:
            p = min(max(win_chance(d, k), 1e-12), 1 - 1e-12)
            total -= math.log(p if w else 1.0 - p)
        return total

    g = (math.sqrt(5) - 1) / 2
    a, b = lo, hi
    c1, c2 = b - g * (b - a), a + g * (b - a)
    f1, f2 = nll(c1), nll(c2)
    for _ in range(60):
        if f1 < f2:
            b, c2, f2 = c2, c1, f1
            c1 = b - g * (b - a)
            f1 = nll(c1)
        else:
            a, c1, f1 = c1, c2, f2
            c2 = a + g * (b - a)
            f2 = nll(c2)
    return (a + b) / 2


def is_super_tiebreak(a: int, b: int) -> bool:
    """A match tiebreak is played to 10 (win by 2), so one side always has >= 10."""
    return max(a, b) >= 10


def set_games(a: int, b: int) -> SetScore:
    """Games a set contributes: a super tiebreak counts as one game, 1-0."""
    if is_super_tiebreak(a, b):
        return (1, 0) if a > b else (0, 1)
    return a, b


def winner_from_sets(sets: Sequence[SetScore]) -> str | None:
    a = sum(1 for x, y in sets if x > y)
    b = sum(1 for x, y in sets if y > x)
    if a == b:
        return None
    return "a" if a > b else "b"


def team_avg(ratings: Sequence[float]) -> float:
    return sum(ratings) / len(ratings)


@dataclass(frozen=True)
class PredictedResult:
    winner: str                # 'a' or 'b'
    avg_a: float               # gender-adjusted team averages
    avg_b: float
    d: float                   # opponents avg - own avg, winners' perspective
    expected_winner: float     # f(D)
    v: int                     # clamped game margin of the winners
    v_unclamped: int
    raw: float
    change_a: float            # change of the rating NUMBER (negative = improvement)
    change_b: float
    expected_a: float          # E_T
    expected_b: float
    score_a: float             # S_T
    score_b: float
    perf_a: float              # unclamped performance, positive = overperformed
    perf_b: float
    break_even_margin: float   # V* for the winners
    sets_used: tuple = ()      # the score that was rated: the played one, or completed after a retirement
    retired: bool = False      # a team retired: tagged "Opgave", or the played score was incomplete

    @property
    def gain_a(self) -> float:
        """Official change shown as 'rating gained': positive = improvement."""
        return -self.change_a

    @property
    def gain_b(self) -> float:
        return -self.change_b

    @property
    def clamp_a(self) -> float:
        return self.perf_a - self.gain_a

    @property
    def clamp_b(self) -> float:
        return self.perf_b - self.gain_b

    def for_team(self, team: str) -> dict:
        s = team
        return {
            "expected": getattr(self, f"expected_{s}"),
            "score": getattr(self, f"score_{s}"),
            "gain": getattr(self, f"gain_{s}"),
            "performance": getattr(self, f"perf_{s}"),
            "clamp_effect": getattr(self, f"clamp_{s}"),
        }


def is_finished_set(a: int, b: int) -> bool:
    """6-x (x <= 4), 7-5, 7-6, or a super tiebreak won by two from 10."""
    hi, lo = max(a, b), min(a, b)
    if hi >= 10:
        return hi - lo >= 2
    return (hi == 6 and lo <= 4) or (hi == 7 and lo in (5, 6))


def _sets_won(sets: Sequence[SetScore], side: str) -> int:
    return sum(1 for x, y in sets if is_finished_set(x, y) and ((x > y) if side == "a" else (y > x)))


def _winners_set(own: int, opp: int, winner: str) -> SetScore:
    return (own, opp) if winner == "a" else (opp, own)


def completions(sets: Sequence[SetScore], winner: str, retired: bool | None = None) -> list[list[SetScore]]:
    """The score(s) a match is rated as. A complete match: just its own score.

    `retired` is the "Opgave" tag from the page: True = a team retired, False = it did not, None =
    not known (matches imported before the tag was read). Then the score decides: a match is
    complete when every set is finished and the winners won more sets, which includes a one-set
    match won by the winners. After a retirement the rest of the match counts as lost by the
    retiring team: the set in progress goes to the winners with the fewest extra games (6-x for
    x <= 4, 7-5, 7-6; a super tiebreak to max(10, x + 2)), further sets 6-0. A third set may have
    been a full set or a super tiebreak, so then two scores come back, the full set first.
    (Without the tag, a retirement between sets by the team that is a set behind cannot be told
    apart from a one-set match, so that one is taken as complete.)
    """
    sets = [tuple(s) for s in sets]
    loser = "b" if winner == "a" else "a"
    if retired is False or _sets_won(sets, winner) >= 2:
        return [list(sets)]
    if retired is None and all(is_finished_set(*s) for s in sets) \
            and _sets_won(sets, winner) > _sets_won(sets, loser):
        return [list(sets)]
    base = list(sets)
    starts = [base]
    if base and not is_finished_set(*base[-1]):
        last = base.pop()
        opp = last[1] if winner == "a" else last[0]
        full = _winners_set(6 if opp <= 4 else 7, opp, winner)
        stb = _winners_set(max(10, opp + 2), opp, winner)
        if len(base) < 2:
            kinds = [full]
        elif max(last) > 7:          # 8+ games: only a super tiebreak gets there
            kinds = [stb]
        else:
            kinds = [full, stb]
        starts = [base + [k] for k in kinds]
    out, todo = [], starts
    while todo:
        s = todo.pop(0)
        if _sets_won(s, winner) >= 2 or len(s) >= 3:
            out.append(s)
        elif len(s) == 2:
            todo += [s + [_winners_set(6, 0, winner)], s + [_winners_set(10, 0, winner)]]
        else:
            todo.append(s + [_winners_set(6, 0, winner)])
    return out


def predict(
    team_a: Sequence[float],
    team_b: Sequence[float],
    sets: Sequence[SetScore],
    genders: tuple[Sequence[str | None], Sequence[str | None]] | None = None,
    c: GenderC = 0.0,
    winner: str | None = None,
    reported_winner_change: float | None = None,
    retired: bool | None = None,
) -> PredictedResult:
    """Predict the rating change of a match.

    `sets` are (games team a, games team b) as played. `winner` ('a'/'b') overrides the winner
    derived from the sets, which matters for retirements: an incomplete score is completed (see
    `completions`). When that leaves two possible scores, the one closest to
    `reported_winner_change` is used, or the full third set when nothing was reported. `retired`
    is the page's "Opgave" tag when known (see `completions`).
    """
    w = winner or winner_from_sets(sets)
    if w not in ("a", "b"):
        raise ValueError("Cannot determine the winner from the sets; pass winner='a' or 'b'.")
    options = completions(sets, w, retired) if sets else [list(sets)]
    completed = options != [[tuple(s) for s in sets]]
    preds = [_predict_sets(team_a, team_b, s, genders, c, w, completed or retired is True) for s in options]
    if len(preds) > 1 and reported_winner_change is not None:
        return min(preds, key=lambda p: abs((p.change_a if w == "a" else p.change_b) - reported_winner_change))
    return preds[0]


def _predict_sets(team_a, team_b, sets, genders, c, w, retired) -> PredictedResult:
    # Only fully known genders count. (Before c3, a team's bonus came from its own genders alone, so
    # 'M?' v 'MF' still got one; now the bonus depends on both teams and needs all four.)
    bonus_a, bonus_b = gender_bonus(women_counts(genders), c)
    avg_a = team_avg(team_a) + bonus_a
    avg_b = team_avg(team_b) + bonus_b
    games = [set_games(x, y) for x, y in sets]
    games_a = sum(g[0] for g in games)
    games_b = sum(g[1] for g in games)
    v_unclamped = (games_a - games_b) if w == "a" else (games_b - games_a)
    v = max(0, v_unclamped)

    d = (avg_b - avg_a) if w == "a" else (avg_a - avg_b)
    e_w = f(d)
    raw = 0.5 * (e_w - 0.5 - v / GAMES_SCALE)
    change_w = min(0.0, raw)
    change_l = -min(0.0, raw)

    s_w = 0.5 + v / GAMES_SCALE
    s_l = 1.0 - s_w
    e_l = 1.0 - e_w
    perf_w = -0.5 * (e_w - s_w)
    perf_l = -0.5 * (e_l - s_l)

    if w == "a":
        vals = dict(change_a=change_w, change_b=change_l, expected_a=e_w, expected_b=e_l,
                    score_a=s_w, score_b=s_l, perf_a=perf_w, perf_b=perf_l)
    else:
        vals = dict(change_a=change_l, change_b=change_w, expected_a=e_l, expected_b=e_w,
                    score_a=s_l, score_b=s_w, perf_a=perf_l, perf_b=perf_w)
    return PredictedResult(
        winner=w, avg_a=avg_a, avg_b=avg_b, d=d, expected_winner=e_w, v=v, v_unclamped=v_unclamped,
        raw=raw, break_even_margin=GAMES_SCALE * (e_w - 0.5), sets_used=tuple(tuple(s) for s in sets),
        retired=retired, **vals,
    )


def is_mismatch(reported: float | None, predicted: float | None, tol: float = MISMATCH_TOLERANCE) -> bool:
    if reported is None or predicted is None:
        return False
    return abs(reported - predicted) > tol


def match_performance_offset(score: float, own_avg: float, opp_avg: float) -> float:
    """Offset x such that f(opp_avg - own_avg - x) = S (S clipped): how much higher (weaker) the team's
    average could have been for this result to be exactly as expected. Negative = the team played
    better than its rating. The one-match counterpart of `period_performance_offset`."""
    s = min(max(score, S_CLIP[0]), S_CLIP[1])
    d_star = math.log(s / (1.0 - s)) / K
    team_perf = opp_avg - d_star
    return team_perf - own_avg


def match_performance_rating(score: float, own_rating: float, own_avg: float, opp_avg: float) -> float:
    """Rating a player 'played at' in one match (lower = better)."""
    return own_rating + match_performance_offset(score, own_avg, opp_avg)


@dataclass(frozen=True)
class PerformanceRatings:
    """The ratings played at (lower = better), all from one team offset x (match or period):

    shared  own rating + x: the team's over- or underperformance shared equally by both players
            (`match_performance_rating` / `period_performance_rating`)
    player  own rating + 2x: takes the partner's rating into account by assuming the partner played
            exactly at their rating, so the whole over- or underperformance is the player's (the team
            average moves by half of a player's rating, hence 2x)
    team    team average + x: the average rating the team played at (without a gender bonus)
    """
    shared: float
    player: float
    team: float


def performance_ratings(own_rating: float, partner_rating: float, offset: float) -> PerformanceRatings:
    """For a period, pass the mean own and partner rating and the period offset."""
    return PerformanceRatings(shared=own_rating + offset, player=own_rating + 2.0 * offset,
                              team=team_avg([own_rating, partner_rating]) + offset)


def period_performance_offset(own_avgs: Sequence[float], opp_avgs: Sequence[float], scores: Sequence[float]) -> float | None:
    """Offset x such that sum f(opp_avg_i - own_avg_i - x) = sum S_i, found by bisection."""
    n = len(scores)
    if n == 0:
        return None
    target = sum(scores)

    def total(x: float) -> float:
        return sum(f(o - a - x) for a, o in zip(own_avgs, opp_avgs))

    lo, hi = -12.0, 12.0   # total() decreases in x
    if target >= total(lo):
        return lo
    if target <= total(hi):
        return hi
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if total(mid) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def period_performance_rating(own_ratings: Sequence[float], own_avgs: Sequence[float],
                              opp_avgs: Sequence[float], scores: Sequence[float]) -> float | None:
    x = period_performance_offset(own_avgs, opp_avgs, scores)
    if x is None:
        return None
    return sum(own_ratings) / len(own_ratings) + x


# ---------------------------------------------------------------- what-if grid

# Only the winners' game margin V moves the rating (games won - games lost, a super tiebreak = one game),
# so 6-4 6-4 and 7-5 7-5 give the same change. The grid has one row per possible margin, 12 down to -4,
# each with an example score from the winner's side. Straight sets give 2 (7-6 7-6) to 12 (6-0 6-0);
# 1 and below need three sets, here with a super tiebreak (the third set in about half of the sample's
# three-setters). The winners can have at most 4 games fewer: both won sets 7-6 or a super tiebreak,
# the lost set 0-6. V is clamped to >= 0, so -1 to -4 rate exactly like 0 (confirmed on Jesse's data:
# 1-6 7-6 10-4 and 6-4 1-6 7-5, both won as underdog with fewer games, were rated as margin 0).
MARGIN_SCORES: list[tuple[int, list[SetScore]]] = [
    (12, [(6, 0), (6, 0)]),
    (11, [(6, 1), (6, 0)]),
    (10, [(6, 1), (6, 1)]),
    (9, [(6, 2), (6, 1)]),
    (8, [(6, 2), (6, 2)]),
    (7, [(6, 3), (6, 2)]),
    (6, [(6, 3), (6, 3)]),
    (5, [(6, 4), (6, 3)]),
    (4, [(6, 4), (6, 4)]),
    (3, [(6, 4), (7, 6)]),
    (2, [(7, 6), (7, 6)]),
    (1, [(6, 4), (4, 6), (10, 8)]),
    (0, [(6, 4), (3, 6), (10, 8)]),
    (-1, [(6, 4), (2, 6), (10, 8)]),
    (-2, [(6, 4), (1, 6), (10, 8)]),
    (-3, [(6, 4), (0, 6), (10, 8)]),
    (-4, [(7, 6), (0, 6), (10, 8)]),
]


def whatif_grid(team_a: Sequence[float], team_b: Sequence[float], genders=None, c: GenderC = 0.0) -> list[dict]:
    """Gain for team a (positive = improvement) for every game margin 12 down to -4, as a win and as a loss.

    Each margin is rated through `predict` with its example score, so the numbers are exactly what a
    real match with that margin gives (any other score with the same margin gives the same)."""
    rows = []
    for margin, sets in MARGIN_SCORES:
        win = predict(team_a, team_b, sets, genders, c, winner="a")
        loss = predict(team_a, team_b, [(y, x) for x, y in sets], genders, c, winner="b")
        rows.append({
            "margin": margin,
            "score": " ".join(f"{x}-{y}" for x, y in sets),
            "gain_if_won": win.gain_a,
            "gain_if_lost": loss.gain_a,
        })
    return rows


# ---------------------------------------------------------------- estimating c

def estimate_c(samples: Iterable[dict], pairing: tuple[int, int] = (1, 0), lo: float = -3.0,
               hi: float = 3.0) -> tuple[float | None, int]:
    """Estimate of c1, c2 or c3: pairing (1, 0), (2, 0) or (2, 1) women.

    Each sample: {team_a, team_b, sets, genders, winner, reported_winner_change, retired?}. Uses
    only matches with that pairing (either way round), so exactly one constant is in play. A
    reported change of 0 is skipped (the change was clamped, so it barely pins c down).

    Every match is fitted on its own and the estimate is the median of those values, so a single
    odd match (a wrong gender, a special case of the rating system) does not drag it along: the
    reported changes are exact to 4 decimals, so the matches that follow the rule agree closely
    and a mean or least squares over all of them would only add the outliers' error.
    """
    usable = []
    for s in samples:
        counts = women_counts(s["genders"])
        if not counts or (max(counts), min(counts)) != tuple(pairing):
            continue
        if s.get("reported_winner_change") in (None, 0, 0.0):
            continue
        usable.append(s)
    if not usable:
        return None, 0
    return statistics.median(_fit_one(s, lo, hi) for s in usable), len(usable)


def _fit_one(s: dict, lo: float, hi: float) -> float:
    """The constant that best reproduces one match's reported change (grid, then ternary search)."""
    def sse(c: float) -> float:
        # one constant in play, so (c, c, c) sets it whichever it is
        p = predict(s["team_a"], s["team_b"], s["sets"], s["genders"], (c, c, c), winner=s["winner"],
                    reported_winner_change=s["reported_winner_change"], retired=s.get("retired"))
        pred_w = p.change_a if p.winner == "a" else p.change_b
        return (pred_w - s["reported_winner_change"]) ** 2

    steps = 600
    best = min((lo + (hi - lo) * i / steps for i in range(steps + 1)), key=sse)
    a, b = best - (hi - lo) / steps, best + (hi - lo) / steps
    for _ in range(60):   # ternary search around the best grid point
        m1, m2 = a + (b - a) / 3, b - (b - a) / 3
        if sse(m1) < sse(m2):
            b = m2
        else:
            a = m1
    return (a + b) / 2
