"""Derived match table and aggregations. Pure pandas, no Streamlit, no database.

`player_table()` builds the enriched one-row-per-match DataFrame from one player's perspective;
almost everything else is sort + filter + group-by on that table.
"""
from __future__ import annotations

import itertools
import re
from itertools import permutations

import numpy as np
import pandas as pd

from padel import rating
from padel.genders import draw_category
from padel.parser import season_start_year

DEFAULT_FORMULA_FROM = "2025 - 2026"
WINS_ABOVE_BASES = {"win_chance": "Win chance", "expected_score": "Expected score (as before)"}
WINS_ABOVE_DEFAULT = "win_chance"

FORMULA_COLS = ["predicted_gain", "mismatch", "performance", "clamp_effect", "break_even_margin",
                "match_perf_rating", "player_perf_rating", "team_perf_rating", "score_s"]

TABLE_COLUMNS = [
    "match_id", "seq", "date", "season", "event", "draw", "round", "event_type", "location",
    "partner", "partner_id", "partner_rating", "opponents", "opp1", "opp1_id", "opp1_rating",
    "opp2", "opp2_id", "opp2_rating", "own_rating", "team_avg", "opp_avg", "rating_diff",
    "partner_minus_own", "expected", "win_chance", "win_expect", "result", "won", "sets", "games_won", "games_lost",
    "game_diff", "sets_won", "sets_lost", "three_setter", "tiebreaks_won", "tiebreaks_lost",
    "super_tiebreak_won", "super_tiebreak_lost", "lost_first_set_but_won", "bagels_for",
    "bagels_against", "retired", "rated_as", "gain", "rating_after", "predicted_gain", "mismatch", "performance",
    "clamp_effect", "break_even_margin", "upset", "bad_loss", "match_perf_rating", "player_perf_rating",
    "team_perf_rating", "score_s",
    "side", "note", "exclude",
]


def change_text(gain, digits: int = 4) -> str:
    """A gain (positive = improvement) shown as the change of the rating number, the way the UI shows
    every rating delta: an improvement is negative, because a lower rating is better (-0.3186 = the
    rating dropped by 0.3186). Exactly zero (at this precision) has no sign; missing is '–'."""
    if gain is None or pd.isna(gain):
        return "–"
    change = round(-float(gain), digits) + 0.0
    return f"{0.0:.{digits}f}" if change == 0 else f"{change:+.{digits}f}"


PERF_RATING_RANGE = (1.0, 9.0)   # the rating scale; a performance rating outside it is shown as its edge
PLAYER_PERF_MIN_MATCHES = 5      # the player performance rating of a period needs this many matches


def perf_text(value, digits: int = 2) -> str:
    """A performance rating for display. One match with a 6-0 set can 'play at' -0.8 or 11.9, which
    is not a rating: outside the scale it reads '≤ 1.00' / '≥ 9.00'. Missing is '–'. The number
    itself is not changed anywhere, only how it is shown."""
    if value is None or pd.isna(value):
        return "–"
    lo, hi = PERF_RATING_RANGE
    if value < lo:
        return f"≤ {lo:.{digits}f}"
    if value > hi:
        return f"≥ {hi:.{digits}f}"
    return f"{float(value):.{digits}f}"


def change_tone(gain, digits: int = 4) -> str | None:
    """'win' for an improvement, 'loss' for a setback, None for no change (at the shown precision)."""
    if gain is None or pd.isna(gain) or round(float(gain), digits) == 0:
        return None
    return "win" if gain > 0 else "loss"


def formula_applies(season: str | None, formula_from: str | None) -> bool:
    a, b = season_start_year(season), season_start_year(formula_from)
    return a is not None and b is not None and a >= b


def _flag(x) -> bool | None:
    """True / False, or None for a missing value (None or NaN out of the loader)."""
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else bool(x)


def _num(x):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else float(x)


_TEAM_SLOTS = {1: ("t1p1", "t1p2"), 2: ("t2p1", "t2p2")}


def _team_side(r: dict, team: int, c: rating.GenderC, formula_from: str | None, win_k: float,
               wins_above: str) -> dict:
    """What a match (a record of db.load_matches_df) is for both players of one team: the columns of the
    match table that do not depend on which of the two is looking, plus `_offset`, the team's
    performance offset."""
    own_slots, opp_slots = _TEAM_SLOTS[team], _TEAM_SLOTS[3 - team]
    own = [_num(r[f"{s}_rating"]) for s in own_slots]
    opp_r = [_num(r[f"{s}_rating"]) for s in opp_slots]
    sets = [(a, b) if team == 1 else (b, a) for a, b in r["sets"]]
    won = r["winner"] == team
    games = [rating.set_games(a, b) for a, b in sets]
    regular = [(a, b) for a, b in sets if not rating.is_super_tiebreak(a, b)]
    stb = [(a, b) for a, b in sets if rating.is_super_tiebreak(a, b)]

    row = {
        "match_id": r["match_id"], "date": pd.Timestamp(r["date"]), "season": r["season"],
        "event": r["event_name"], "draw": r["draw"], "round": r["round"],
        "event_type": r["event_type"], "location": r.get("location", ""),
        "opponents": " / ".join(r[f"{s}_name"] for s in opp_slots),
        "opp1": r[f"{opp_slots[0]}_name"], "opp1_id": r[f"{opp_slots[0]}_id"], "opp1_rating": opp_r[0],
        "opp2": r[f"{opp_slots[1]}_name"], "opp2_id": r[f"{opp_slots[1]}_id"], "opp2_rating": opp_r[1],
        "result": "W" if won else "L", "won": bool(won),
        "sets": " ".join(f"{a}-{b}" for a, b in sets),
        "games_won": sum(g[0] for g in games), "games_lost": sum(g[1] for g in games),
        "sets_won": sum(1 for a, b in sets if a > b), "sets_lost": sum(1 for a, b in sets if b > a),
        "three_setter": len(sets) >= 3,
        "tiebreaks_won": sum(1 for a, b in regular if (a, b) == (7, 6)),
        "tiebreaks_lost": sum(1 for a, b in regular if (a, b) == (6, 7)),
        "super_tiebreak_won": any(a > b for a, b in stb),
        "super_tiebreak_lost": any(b > a for a, b in stb),
        "lost_first_set_but_won": bool(won and sets and sets[0][0] < sets[0][1]),
        "bagels_for": sum(1 for a, b in regular if (a, b) == (6, 0)),
        "bagels_against": sum(1 for a, b in regular if (a, b) == (0, 6)),
    }
    row["game_diff"] = row["games_won"] - row["games_lost"]

    rc = _num(r.get("reported_change"))
    row["gain"] = None if rc is None else (-rc if won else rc) + 0.0

    for k in ("team_avg", "opp_avg", "rating_diff", "expected", "win_chance", "win_expect", *FORMULA_COLS,
              "_offset"):
        row[k] = None
    row["upset"] = row["bad_loss"] = False
    row["retired"], row["rated_as"] = _flag(r.get("retired")) is True, None
    if None not in own and None not in opp_r:
        genders = ([r[f"{s}_gender"] for s in own_slots], [r[f"{s}_gender"] for s in opp_slots])
        p = rating.predict(own, opp_r, sets, genders=genders, c=c,
                           winner="a" if won else "b", reported_winner_change=rc, retired=_flag(r.get("retired")))
        if p.retired:     # a team retired: the rating counts the rest of the match as lost by it
            row["retired"] = True
            row["rated_as"] = " ".join(f"{a}-{b}" for a, b in p.sets_used)
        row["team_avg"], row["opp_avg"] = p.avg_a, p.avg_b
        row["rating_diff"] = p.avg_b - p.avg_a
        row["expected"] = p.expected_a
        row["win_chance"] = rating.win_chance(row["rating_diff"], win_k)
        row["win_expect"] = row["expected"] if wins_above == "expected_score" else row["win_chance"]
        row["upset"] = bool(won and p.expected_a < 0.5)
        row["bad_loss"] = bool((not won) and p.expected_a > 0.5)
        if formula_applies(r["season"], formula_from):
            row["predicted_gain"] = p.gain_a + 0.0
            row["mismatch"] = bool(row["gain"] is not None and rating.is_mismatch(row["gain"], p.gain_a))
            row["performance"] = p.perf_a
            # from the formula, so 4-decimal rounding of the reported change adds no noise
            row["clamp_effect"] = p.clamp_a + 0.0
            row["break_even_margin"] = p.break_even_margin
            row["score_s"] = p.score_a
            row["_offset"] = rating.match_performance_offset(p.score_a, p.avg_a, p.avg_b)
    return row


def _player_row(r: dict, slot: str, side: dict, seq, ann) -> dict:
    """One row of the match table: `side` (see `_team_side`) as the player in `slot` sees it."""
    partner_slot = next(s for s in _TEAM_SLOTS[1 if slot.startswith("t1") else 2] if s != slot)
    own_r, partner_r = _num(r[f"{slot}_rating"]), _num(r[f"{partner_slot}_rating"])
    gain, offset = side["gain"], side["_offset"]
    row = {**side, "seq": seq, "partner": r[f"{partner_slot}_name"], "partner_id": r[f"{partner_slot}_id"],
           "partner_rating": partner_r, "own_rating": own_r,
           "rating_after": None if (gain is None or own_r is None) else own_r - gain,
           "partner_minus_own": None if side["expected"] is None else partner_r - own_r}
    if offset is not None:
        pr = rating.performance_ratings(own_r, partner_r, offset)
        row["match_perf_rating"], row["player_perf_rating"], row["team_perf_rating"] = pr.shared, pr.player, pr.team
    row["side"] = ann.side if ann is not None else None
    row["note"] = ann.note if ann is not None else None
    row["exclude"] = bool(ann.exclude) if ann is not None else False
    return row


_NUMERIC_COLS = ["partner_rating", "opp1_rating", "opp2_rating", "own_rating", "team_avg", "opp_avg",
                 "rating_diff", "partner_minus_own", "expected", "win_chance", "win_expect", "gain", "rating_after",
                 "predicted_gain", "performance", "clamp_effect", "break_even_margin",
                 "match_perf_rating", "player_perf_rating", "team_perf_rating", "score_s", "seq"]


def _match_frame(rows: list[dict], columns: list[str]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=columns)
    if len(df):
        for col in _NUMERIC_COLS:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df["mismatch"] = df["mismatch"].fillna(False).astype(bool)
    return df


def player_table(raw: pd.DataFrame, player_id: int, c: rating.GenderC = 0.0,
                 formula_from: str | None = DEFAULT_FORMULA_FROM,
                 orders: dict[int, int] | None = None,
                 annotations: pd.DataFrame | None = None,
                 drop_excluded: bool = False, win_k: float = rating.WIN_CHANCE_K,
                 wins_above: str = WINS_ABOVE_DEFAULT) -> pd.DataFrame:
    """Enriched match table from `player_id`'s perspective (walkovers are left out).

    raw: db.load_matches_df() layout. orders: {match_id: order in this player's own list}.
    `expected` is the formula's expected score, `win_chance` the chance to win the match
    (`rating.win_chance` with slope `win_k`). `win_expect` is the one of the two that 'wins above
    expected' is counted against: the win chance by default, the expected score with
    wins_above='expected_score' (the behaviour before November 2026).
    """
    rows = []
    ann = {}
    if annotations is not None and len(annotations):
        a = annotations[annotations["player_id"] == player_id]
        ann = {int(r.match_id): r for r in a.itertuples()}
    orders = orders or {}
    for r in raw.to_dict("records") if len(raw) else []:
        if r.get("walkover"):
            continue
        slot = next((s for s in ("t1p1", "t1p2", "t2p1", "t2p2") if r[f"{s}_id"] == player_id), None)
        if slot is None:
            continue
        side = _team_side(r, 1 if slot.startswith("t1") else 2, c, formula_from, win_k, wins_above)
        rows.append(_player_row(r, slot, side, orders.get(r["match_id"]), ann.get(r["match_id"])))
    df = _match_frame(rows, TABLE_COLUMNS)
    if drop_excluded and len(df):
        df = df[~df["exclude"]]
    return sort_chronological(df)


def match_tables(raw: pd.DataFrame, c: rating.GenderC = 0.0, formula_from: str | None = DEFAULT_FORMULA_FROM,
                 orders: dict[int, dict[int, int]] | None = None, annotations: pd.DataFrame | None = None,
                 drop_excluded: bool = False, win_k: float = rating.WIN_CHANCE_K,
                 wins_above: str = WINS_ABOVE_DEFAULT, only: set[int] | None = None) -> pd.DataFrame:
    """The match tables of many players in one long table: column `player_id`, then the same columns (and
    the same numbers) as `player_table`, each player's matches together and in their chronological order.

    Everybody's table in one pass: a match is worked out once per team instead of once per player, which
    is what makes the leaderboard of a whole database quick. orders: {player id: {match_id: order}};
    `only`: leave everyone else out."""
    ann = {}
    if annotations is not None and len(annotations):
        ann = {(int(r.match_id), int(r.player_id)): r for r in annotations.itertuples()}
    orders = orders or {}
    rows = []
    for r in raw.to_dict("records") if len(raw) else []:
        if r.get("walkover"):
            continue
        for team, slots in _TEAM_SLOTS.items():
            who = [(s, int(r[f"{s}_id"])) for s in slots if only is None or r[f"{s}_id"] in only]
            if not who:
                continue
            side = _team_side(r, team, c, formula_from, win_k, wins_above)
            for slot, pid in who:
                row = _player_row(r, slot, side, orders.get(pid, {}).get(r["match_id"]), ann.get((r["match_id"], pid)))
                row["player_id"] = pid
                rows.append(row)
    df = _match_frame(rows, ["player_id", *TABLE_COLUMNS])
    if drop_excluded and len(df):
        df = df[~df["exclude"]]
    if df.empty:
        return df.assign(match_no=[])
    df = df.sort_values("player_id", kind="mergesort").reset_index(drop=True)
    starts = np.flatnonzero(np.r_[True, df["player_id"].values[1:] != df["player_id"].values[:-1]])
    order = _Chronology(df)
    at = np.concatenate([order.of(lo, hi) for lo, hi in zip(starts, np.r_[starts[1:], len(df)])])
    df = df.iloc[at].reset_index(drop=True)
    df["match_no"] = df.groupby("player_id").cumcount() + 1
    return df


CHAIN_TOLERANCE = 0.00015   # two ratings rounded to 4 decimals


class _Chronology:
    """The order of a player's matches in a match table (see `sort_chronological`), worked out on plain
    lists: with a frame per player and per day it was the slowest part of the leaderboard."""

    def __init__(self, df: pd.DataFrame):
        year = df["season"].map({s: season_start_year(s) or 0 for s in df["season"].unique()})
        self.year, self.seq = year.tolist(), df["seq"].tolist()
        self.date = df["date"].tolist()
        self.match_id = df["match_id"].tolist()
        self.own, self.after = df["own_rating"].tolist(), df["rating_after"].tolist()

    def of(self, lo: int, hi: int) -> list[int]:
        """The rows lo .. hi (one player's), oldest first."""
        rows = range(lo, hi)
        listed = [i for i in rows if self.seq[i] == self.seq[i]]
        listed.sort(key=lambda i: (self.year[i], self.seq[i]))
        rest = self._by_date([i for i in rows if self.seq[i] != self.seq[i]])
        if not listed or not rest:
            return listed or rest
        return self._merge_unlisted(listed, rest)

    def _by_date(self, rows: list[int]) -> list[int]:
        """By date; matches on one day in the order that fits the rating chain."""
        out = []
        for _, day in itertools.groupby(sorted(rows, key=self.date.__getitem__), key=self.date.__getitem__):
            day = list(day)
            if len(day) > 1:
                if len(day) <= 6 and all(self.after[i] == self.after[i] for i in day):
                    day = min(permutations(day), key=lambda p: sum(
                        abs(self.after[a] - self.own[b]) for a, b in zip(p, p[1:])))
                else:
                    day = sorted(day, key=self.match_id.__getitem__)
            out += day
        return out

    def _merge_unlisted(self, rows: list[int], unlisted: list[int]) -> list[int]:
        """Order when only some matches have the player's own list order.

        That happens all the time: the player's page was imported, and later a newer match of theirs
        arrived on someone else's page. The listed matches keep their list order (it is the order the
        ratings were processed in, which a date sort breaks: a league round played late is processed in
        round order). Each unlisted match is slotted in where the rating chain fits (its start rating is
        the rating after the match before it, and the next match starts where it ends), as close as
        possible to its place by date; without a fit it goes after the last listed match on or before
        its date.
        """
        own, after = self.own, self.after
        rows = list(rows)
        for m in unlisted:
            by_date = sum(1 for i in rows if self.date[i] <= self.date[m])     # after the last match up to its date
            fits = []
            if own[m] == own[m]:
                for at in range(1, len(rows) + 1):
                    before = after[rows[at - 1]]
                    if not abs(before - own[m]) <= CHAIN_TOLERANCE:            # also when it is not known (NaN)
                        continue
                    if at < len(rows) and abs(own[rows[at]] - after[m]) > CHAIN_TOLERANCE:
                        continue
                    fits.append(at)
            at = by_date if (by_date in fits or not fits) else min(fits, key=lambda i: abs(i - by_date))
            rows.insert(at, m)
        return rows


def sort_chronological(df: pd.DataFrame) -> pd.DataFrame:
    """Oldest first.

    If every match has the player's own list order (the player's page was imported), that order
    is used as is: it is the order in which the ratings were processed, which can differ from the
    calendar when a league round is played late or a tournament and a league round overlap. If
    only some have it, those keep it and the rest are slotted in (`_merge_unlisted`). If none has
    it: by date, and within a day whatever order makes the rating chain fit.
    """
    if df.empty:
        return df
    out = df.iloc[_Chronology(df).of(0, len(df))].reset_index(drop=True)
    out["match_no"] = np.arange(1, len(out) + 1)
    return out


# ------------------------------------------------------------------ one match

def match_owner(raw: pd.DataFrame, match_id: int, others) -> int | None:
    """The player a row of a match table is about: the one of the four who is not in `others` (the
    partner and the opponents in that row)."""
    m = raw[raw["match_id"] == match_id]
    left = {int(m[f"{s}_id"].iloc[0]) for s in ("t1p1", "t1p2", "t2p1", "t2p2")} - {int(o) for o in others} \
        if len(m) else set()
    return left.pop() if len(left) == 1 else None


def match_detail(raw: pd.DataFrame, match_id: int, player_id: int, c: rating.GenderC = 0.0,
                 formula_from: str | None = DEFAULT_FORMULA_FROM, win_k: float = rating.WIN_CHANCE_K) -> dict | None:
    """Everything about one played match from `player_id`'s side, or None (not found, a walkover).

    teams: ours (the player first) and theirs, each two {"player_id", "name", "before", "after", "gain"};
    expected / win_chance / performance: the player's team's, None without the four ratings;
    steps: how the rating change comes about, from the winners' side as the formula is written:
    [{"label", "how", "value", "gain"}] (`gain` set instead of `value` for a rating change);
    margins: `rating.whatif_grid` from our side, with `played` on the row of this match's margin;
    formula: False for a season before the formula applies (then no change is worked out)."""
    m = raw[raw["match_id"] == match_id]
    if m.empty or bool(m["walkover"].iloc[0]):
        return None
    r = m.iloc[0].to_dict()
    slot = next((s for t in _TEAM_SLOTS.values() for s in t if r[f"{s}_id"] == player_id), None)
    if slot is None:
        return None
    team = 1 if slot.startswith("t1") else 2
    ours = sorted(_TEAM_SLOTS[team], key=lambda s: s != slot)
    theirs = list(_TEAM_SLOTS[3 - team])
    won = r["winner"] == team
    sets = [(a, b) if team == 1 else (b, a) for a, b in r["sets"]]
    rc = _num(r.get("reported_change"))
    gain = None if rc is None else (-rc if won else rc) + 0.0

    def person(s: str, g: float | None) -> dict:
        before = _num(r[f"{s}_rating"])
        return {"player_id": int(r[f"{s}_id"]), "name": r[f"{s}_name"], "before": before, "gain": g,
                "after": None if before is None or g is None else before - g}

    out = {"match_id": int(match_id), "won": bool(won), "sets": " ".join(f"{a}-{b}" for a, b in sets),
           "date": pd.Timestamp(r["date"]), "season": r["season"], "event": r["event_name"], "draw": r["draw"],
           "round": r["round"], "location": r.get("location") or "", "duration_min": _num(r.get("duration_min")),
           "teams": [[person(s, gain) for s in ours], [person(s, None if gain is None else -gain + 0.0) for s in theirs]],
           "expected": None, "win_chance": None, "performance": None, "steps": [], "margins": [],
           "formula": formula_applies(r["season"], formula_from), "check": False}
    ratings = [[_num(r[f"{s}_rating"]) for s in side] for side in (ours, theirs)]
    if None in ratings[0] or None in ratings[1]:
        return out
    genders = tuple([r[f"{s}_gender"] for s in side] for side in (ours, theirs))
    p = rating.predict(*ratings, sets, genders=genders, c=c, winner="a" if won else "b",
                       reported_winner_change=rc, retired=_flag(r.get("retired")))
    out["expected"], out["win_chance"] = p.expected_a, rating.win_chance(p.avg_b - p.avg_a, win_k)

    w, l = (0, 1) if won else (1, 0)
    avgs = (p.avg_a, p.avg_b)
    bonus = rating.gender_bonus(rating.women_counts(genders), c)

    def average(i: int) -> str:
        return " + ".join(f"{x:.4f}" for x in ratings[i]) + ", divided by 2" + (
            f", + {bonus[i]:.4f} for more women" if bonus[i] else "")

    steps = [
        {"label": "Winners' average", "how": average(w), "value": f"{avgs[w]:.4f}"},
        {"label": "Losers' average", "how": average(l), "value": f"{avgs[l]:.4f}"},
        {"label": "Rating gap", "how": "losers' average − winners' average", "value": f"{p.d:+.4f}"},
        {"label": "Expected score of the winners", "how": f"1 / (1 + e^(−{rating.K:g} × gap))",
         "value": f"{p.expected_winner:.1%}"}]
    if out["formula"]:
        out["performance"] = p.perf_a
        rated = [(a, b) if won else (b, a) for a, b in p.sets_used]
        games = [rating.set_games(a, b) for a, b in rated]
        how = f"50% + {p.v} / {rating.GAMES_SCALE:g}: {sum(g[0] for g in games)}-{sum(g[1] for g in games)} in games"
        if any(rating.is_super_tiebreak(a, b) for a, b in rated):
            how += " (the super tiebreak is one game)"
        if p.retired:
            how += ", rated as " + " ".join(f"{a}-{b}" for a, b in rated) + " after the retirement"
        if p.v_unclamped < 0:
            how += ". Fewer games than the losers counts as 0"
        steps += [{"label": "Actual score of the winners", "how": how, "value": f"{0.5 + p.v / rating.GAMES_SCALE:.1%}"},
                  {"label": "Change for the winners", "how": "half of (expected − actual)", "gain": -p.raw + 0.0}]
        if p.raw > 0:
            steps.append({"label": "After the rule", "how": "winners never get worse, losers never better",
                          "gain": 0.0})
        out["check"] = bool(gain is not None and rating.is_mismatch(gain, p.gain_a))
        actual = max(-4, min(12, p.v_unclamped))
        out["margins"] = [{**g, "played": g["margin"] == actual} for g in rating.whatif_grid(*ratings, genders, c)]
    if rc is not None:
        steps.append({"label": "Official change", "how": "for the winners; the losers get the opposite"
                      + ("" if out["formula"] else f" (the formula applies from season {formula_from})")
                      + (". It differs from the formula" if out["check"] else ""), "gain": -rc + 0.0})
    out["steps"] = steps
    return out


# ------------------------------------------------------------------ where a match was: stage, category, club, length

STAGE_GROUP, STAGE_LEAGUE, STAGE_UNKNOWN = "Group", "League", "Round not known"
# The knock-out rounds, earliest first; the furthest one says how far a player got in a tournament.
KNOCKOUT = ["Last 64", "Last 32", "Last 16", "Quarter-final", "Semi-final", "Final"]
STAGES = [STAGE_GROUP, *KNOCKOUT, STAGE_LEAGUE, STAGE_UNKNOWN]
_STAGE_WORDS = [(re.compile(r"kwart\s*finale|quarter", re.I), "Quarter-final"),
                (re.compile(r"hal(?:ve|f)\s*finale|semi", re.I), "Semi-final"),
                (re.compile(r"^\s*finale?\s*$", re.I), "Final")]
_ROUND_OF = re.compile(r"(?:ronde van|laatste|round of|last)\s*(\d+)", re.I)
_GROUP_ROUND = re.compile(r"^\s*(?:ronde|round)\s*\d+\s*$", re.I)
_GROUP_DRAW = re.compile(r"\bgroep\b|\bpoule\b|\s-\s*[HDG]?D\d+\s+[A-Z]\s*$", re.I)


def match_stage(draw: str | None, round_name: str | None, event_type: str | None) -> str:
    """The stage of a match, one of STAGES. The knock-out rounds have names of their own ("Kwartfinale",
    "Ronde van 16"); a numbered round ("Ronde 2") is one of a group, where everyone plays everyone. The new
    match history page often gives no round at all: STAGE_UNKNOWN, never a guess."""
    if event_type == "league":
        return STAGE_LEAGUE
    text = round_name or ""
    for rx, stage in _STAGE_WORDS:
        if rx.search(text):
            return stage
    if (m := _ROUND_OF.search(text)) is not None:
        return {64: "Last 64", 32: "Last 32", 16: "Last 16", 8: "Quarter-final", 4: "Semi-final",
                2: "Final"}.get(int(m.group(1)), STAGE_UNKNOWN)
    if _GROUP_ROUND.match(text) or _GROUP_DRAW.search(draw or ""):
        return STAGE_GROUP
    return STAGE_UNKNOWN


CATEGORY_NAMES = {"M": "Men's", "F": "Women's", "X": "Mixed", None: "Open or not known"}
_CLASS = re.compile(r"(?<![A-Za-z\d])([HDG]D)\s?(\d{1,2})(?!\d)")


def match_category(draw: str | None, event: str | None) -> str:
    """Men's, women's or mixed, as the draw (else the event) says."""
    return CATEGORY_NAMES[draw_category(draw, event)]


def match_class(draw: str | None) -> str:
    """The category of a tournament the way players say it: "HD5" for "Padel HD5 - Groep E". Else the draw
    itself without "Padel" and the group; "" when there is none."""
    m = _CLASS.search(draw or "")
    if m:
        return f"{m.group(1)}{int(m.group(2))}"
    return re.sub(r"^\s*padel\s+|\s+-\s+groep\b.*$", "", draw or "", flags=re.I).strip()


_COURT = re.compile(r"\s*,\s*(?:padel\s*)?(?:baan|court|veld|center|centre)\b.*$", re.I)
_NO_CLUB = re.compile(r"^(?:padel|tennis|(?:padel\s*)?(?:baan|court|veld)\b.*)?$", re.I)


def match_club(location: str | None) -> str | None:
    """The club of a location: "Padelhal Zuid" for "Padelhal Zuid - Baan 1" (old page) and "Padelhal Zuid,
    Baan 1" (match history page). None when only a court is given, or nothing."""
    club = _COURT.sub("", (location or "").split(" - ")[0]).strip(" ,")
    return None if _NO_CLUB.match(club) else club


def club_names(locations: pd.Series) -> pd.Series:
    """`match_club` of every location, with one spelling per club: tournaments write the same club with other
    dots, commas and capitals ("A.B. van Eik", "AB van Eik"); the most used spelling wins."""
    clubs = locations.map(match_club)
    key = clubs.map(lambda c: re.sub(r"[\W_]+", "", c).casefold() if isinstance(c, str) else None)
    known = clubs.notna()
    best = clubs[known].groupby(key[known]).agg(lambda s: s.value_counts().index[0])
    return key.map(best).where(known, None)


LENGTH_RANGE = (15, 240)        # minutes; outside it the clock was started or stopped at a wrong moment
LENGTH_SPLITS = [("Under an hour", 0, 60), ("60 to 90 minutes", 60, 90), ("90 minutes or more", 90, 10_000)]


def match_minutes(raw: pd.DataFrame, df: pd.DataFrame) -> pd.Series:
    """The length in minutes of the matches of a match table, NaN when the page gave none (league matches, and
    everything from the new match history page) or gave a length nobody played."""
    known = pd.to_numeric(raw.set_index("match_id")["duration_min"], errors="coerce") if len(raw) else pd.Series(dtype=float)
    minutes = df["match_id"].map(known).astype(float)
    return minutes.where(minutes.between(*LENGTH_RANGE))


# ------------------------------------------------------------------ simple summaries

def record(df: pd.DataFrame) -> dict:
    n = len(df)
    w = int(df["won"].sum()) if n else 0
    return {
        "matches": n, "wins": w, "losses": n - w,
        "win_pct": (100.0 * w / n) if n else None,
        "net_gain": float(df["gain"].sum()) if n else 0.0,
        "performance": float(df["performance"].sum()) if n and df["performance"].notna().any() else None,
    }


DASHBOARD_MIN_SEASON_MATCHES = 5


def dashboard_period(t: pd.DataFrame) -> tuple[str, pd.DataFrame]:
    """(label, matches) of the period the Dashboard's record covers: the latest season, or the last
    12 months while that season has fewer than five matches (right after the season change '2-0,
    100% won' says nothing)."""
    seasons = sorted(t["season"].unique(), key=lambda s: season_start_year(s) or 0)
    latest = t[t["season"] == seasons[-1]]
    if len(latest) >= DASHBOARD_MIN_SEASON_MATCHES or len(latest) == len(t):
        return f"Season {seasons[-1]}", latest
    since = t["date"].max() - pd.DateOffset(months=12)
    return "Last 12 months", t[t["date"] > since]


def wl(df: pd.DataFrame) -> str:
    w = int(df["won"].sum())
    return f"{w}-{len(df) - w}"


def form(df: pd.DataFrame, n: int) -> dict:
    last = df.tail(n)
    return {"n": len(last), "record": wl(last), "net_gain": float(last["gain"].sum()),
            "sequence": "".join(last["result"])}


def _runs(df: pd.DataFrame, won: bool) -> tuple[int, object, object, int]:
    """(longest run of wins or of losses, its first date, its last date, the current run)."""
    longest = cur = 0
    start = end = cur_start = None
    for r in df.itertuples():
        if bool(r.won) == won:
            cur += 1
            if cur == 1:
                cur_start = r.date
            if cur > longest:
                longest, start, end = cur, cur_start, r.date
        else:
            cur = 0
    return longest, start, end, cur


def streaks(df: pd.DataFrame) -> dict:
    """Current and longest win and losing streak (the table must be in chronological order)."""
    w_long, w_from, w_to, w_cur = _runs(df, True)
    l_long, l_from, l_to, l_cur = _runs(df, False)
    return {"current_win": w_cur, "longest_win": w_long, "longest_from": w_from, "longest_to": w_to,
            "current_loss": l_cur, "longest_loss": l_long, "longest_loss_from": l_from,
            "longest_loss_to": l_to}


def period_performance(df: pd.DataFrame) -> float | None:
    d = df.dropna(subset=["score_s", "team_avg", "opp_avg", "own_rating"])
    if d.empty:
        return None
    return rating.period_performance_rating(list(d["own_rating"]), list(d["team_avg"]),
                                            list(d["opp_avg"]), list(d["score_s"]))


def period_performance_ratings(df: pd.DataFrame) -> rating.PerformanceRatings | None:
    """Shared, player (partner taken into account) and team performance rating over these matches: one
    period offset (as in `period_performance`) applied to the mean own and partner rating."""
    d = df.dropna(subset=["score_s", "team_avg", "opp_avg", "own_rating", "partner_rating"])
    if d.empty:
        return None
    x = rating.period_performance_offset(list(d["team_avg"]), list(d["opp_avg"]), list(d["score_s"]))
    return rating.performance_ratings(float(d["own_rating"].mean()), float(d["partner_rating"].mean()), x)


def group_stats(df: pd.DataFrame, by: str | list[str]) -> pd.DataFrame:
    """Record and averages per group; the same shape is used for partners, sides, months, ..."""
    cols = ["matches", "wins", "losses", "win_pct", "net_gain", "total_performance", "avg_performance",
            "avg_partner_rating", "avg_team_avg", "avg_opp_avg", "avg_expected", "avg_game_diff",
            "games_won_pct", "three_set", "tiebreaks", "super_tiebreaks", "player_perf_rating", "team_perf_rating"]
    by_list = [by] if isinstance(by, str) else list(by)
    if df.empty:
        return pd.DataFrame(columns=by_list + cols)
    out = []
    for key, g in df.groupby(by_list, dropna=False, sort=False):
        key = key if isinstance(key, tuple) else (key,)
        n, w = len(g), int(g["won"].sum())
        three = g[g["three_setter"]]
        games = g["games_won"].sum() + g["games_lost"].sum()
        pr = period_performance_ratings(g)
        row = dict(zip(by_list, key))
        row.update({
            "matches": n, "wins": w, "losses": n - w, "win_pct": 100.0 * w / n,
            "net_gain": g["gain"].sum(),
            "total_performance": g["performance"].sum() if g["performance"].notna().any() else np.nan,
            "avg_performance": g["performance"].mean(),
            "avg_partner_rating": g["partner_rating"].mean(),
            "avg_team_avg": g["team_avg"].mean(), "avg_opp_avg": g["opp_avg"].mean(),
            "avg_expected": g["expected"].mean(), "avg_game_diff": g["game_diff"].mean(),
            "games_won_pct": 100.0 * g["games_won"].sum() / games if games else np.nan,
            "three_set": f"{int(three['won'].sum())}-{len(three) - int(three['won'].sum())}",
            "tiebreaks": f"{int(g['tiebreaks_won'].sum())}-{int(g['tiebreaks_lost'].sum())}",
            "super_tiebreaks": f"{int(g['super_tiebreak_won'].sum())}-{int(g['super_tiebreak_lost'].sum())}",
            # the player version doubles the team's offset, so over a few matches it runs off the scale
            "player_perf_rating": pr.player if pr and n >= PLAYER_PERF_MIN_MATCHES else np.nan,
            "team_perf_rating": pr.team if pr else np.nan,
        })
        out.append(row)
    return pd.DataFrame(out, columns=by_list + cols)


def partner_stats(df: pd.DataFrame) -> pd.DataFrame:
    out = group_stats(df, ["partner_id", "partner"])
    return out.sort_values(["matches", "net_gain"], ascending=[False, False]).reset_index(drop=True)


def partner_strength_split(df: pd.DataFrame, edges: list[float]) -> pd.DataFrame:
    """Split by partner_minus_own (negative = partner is stronger) using the given bin edges."""
    d = df.dropna(subset=["partner_minus_own"]).copy()
    edges = sorted(set(edges))
    bins = [-np.inf, *edges, np.inf]
    labels = []
    for lo, hi in zip(bins[:-1], bins[1:]):
        if lo == -np.inf:
            labels.append("Partner stronger" if hi == 0 else
                          f"Partner stronger by more than {abs(hi):g}" if hi < 0 else f"Below +{hi:g}")
        elif hi == np.inf:
            labels.append("Partner weaker" if lo == 0 else
                          f"Partner weaker by more than {lo:g}" if lo > 0 else f"Above {lo:g}")
        else:
            labels.append(f"{lo:+g} to {hi:+g}")
    d["partner_bin"] = pd.cut(d["partner_minus_own"], bins=bins, labels=labels)
    out = group_stats(d, "partner_bin")
    out["partner_bin"] = pd.Categorical(out["partner_bin"], categories=labels, ordered=True)
    return out.sort_values("partner_bin").reset_index(drop=True)


# ------------------------------------------------------------------ events: tournaments and leagues

EVENT_GAP_DAYS = 60         # longer than this between two matches of one event name: another edition of it
EVENT_MIN_MATCHES = 3       # a "best tournament" needs this many matches
EVENT_COLUMNS = ["key", "event", "event_type", "first", "last", "classes", "reached", "reached_rank", "titles",
                 "matches", "wins", "losses", "win_pct", "net_gain", "avg_performance", "team_perf_rating",
                 "rating_before", "rating_after"]


def with_editions(t: pd.DataFrame) -> pd.DataFrame:
    """The match table plus `edition`: the matches of one event. A tournament with the same name every year is
    another event each time (EVENT_GAP_DAYS between two matches). The value is the id of its first match."""
    d = t.sort_values(["event", "date", "match_no"])
    new = (d["event"] != d["event"].shift()) | (d["date"].diff().dt.days > EVENT_GAP_DAYS)
    first = d["match_id"].where(new).ffill().astype(int) if len(d) else d["match_id"]
    return t.assign(edition=first)


def walkovers_of(raw: pd.DataFrame, player_id: int) -> pd.DataFrame:
    """The player's walkovers, which the match table leaves out: [date, event, draw, round, event_type, won]."""
    cols = ["date", "event", "draw", "round", "event_type", "won"]
    if raw.empty:
        return pd.DataFrame(columns=cols)
    w = raw[raw["walkover"].astype(bool)]
    one = (w["t1p1_id"] == player_id) | (w["t1p2_id"] == player_id)
    two = (w["t2p1_id"] == player_id) | (w["t2p2_id"] == player_id)
    w = w.assign(date=pd.to_datetime(w["date"]), event=w["event_name"], won=w["winner"].eq(1).where(one, w["winner"].eq(2)))
    return w.loc[(one | two) & w["winner"].notna(), cols].reset_index(drop=True)


def reached(stages: list[tuple[str, bool]]) -> tuple[str, int]:
    """How far a player got in one category of a tournament: (text, rank; higher = further) from the stage
    and the result of each match, walkovers included. Says so when the page did not give the rounds."""
    out = [(KNOCKOUT.index(s), won) for s, won in stages if s in KNOCKOUT]
    if out:
        far = max(i for i, _ in out)
        won = any(w for i, w in out if i == far)
        if KNOCKOUT[far] == "Final":
            return ("Winner", 20) if won else ("Runner-up", 19)
        if won:         # they went on, but the next match is not here
            return f"Won the {KNOCKOUT[far].lower()}", 2 * far + 3
        return KNOCKOUT[far], 2 * far + 2
    known = {s for s, _ in stages}
    if known == {STAGE_GROUP}:
        return "Group stage", 1
    if known == {STAGE_LEAGUE}:
        return "League", 0
    return STAGE_UNKNOWN, 0


def event_parts(e: pd.DataFrame, walkovers: pd.DataFrame | None = None) -> list[dict]:
    """The categories played within one event (a man can play HD5 and GD6 at one tournament), in the order they
    began: [{"class", "matches": rows of `e`, "walkovers", "reached", "rank"}]."""
    w = walkovers if walkovers is not None else pd.DataFrame(columns=["event", "draw", "round", "event_type", "date", "won"])
    near = pd.Timedelta(days=EVENT_GAP_DAYS)
    w = w[(w["event"] == e["event"].iloc[0]) & (pd.to_datetime(w["date"]) >= e["date"].min() - near)
          & (pd.to_datetime(w["date"]) <= e["date"].max() + near)] if len(w) else w
    classes, w_classes = e["draw"].map(match_class), w["draw"].map(match_class)
    parts = []
    for name in classes.loc[e.sort_values(["date", "match_no"]).index].unique():
        rows, off = e[classes == name], w[w_classes == name] if len(w) else w
        stages = [(match_stage(r.draw, r.round, r.event_type), bool(r.won))
                  for part in (rows, off) for r in part.itertuples()]
        text, rank = reached(stages)
        parts.append({"class": name, "matches": rows, "walkovers": off, "reached": text, "rank": rank})
    return parts


def events(t: pd.DataFrame, walkovers: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per event of a match table, newest first (EVENT_COLUMNS). `key`: the id of its first match;
    `reached`: how far they got, per category when they played more than one; `titles`: finals won."""
    if t.empty:
        return pd.DataFrame(columns=EVENT_COLUMNS)
    d = with_editions(t)
    numbers = group_stats(d, "edition").set_index("edition")
    out = []
    for key, e in d.groupby("edition", sort=False):
        parts, n = event_parts(e, walkovers), numbers.loc[key]
        after = e["rating_after"].dropna()
        out.append({
            "key": int(key), "event": e["event"].iloc[0], "event_type": e["event_type"].iloc[0],
            "first": e["date"].min(), "last": e["date"].max(), "classes": ", ".join(p["class"] for p in parts if p["class"]),
            "reached": parts[0]["reached"] if len({p["reached"] for p in parts}) == 1 else " · ".join(
                f"{p['class'] or '?'}: {p['reached']}" for p in parts),
            "reached_rank": max(p["rank"] for p in parts), "titles": sum(p["reached"] == "Winner" for p in parts),
            **{k: n[k] for k in ("matches", "wins", "losses", "win_pct", "net_gain", "avg_performance", "team_perf_rating")},
            "rating_before": e["own_rating"].iloc[0], "rating_after": after.iloc[-1] if len(after) else np.nan})
    return pd.DataFrame(out, columns=EVENT_COLUMNS).sort_values(["last", "key"], ascending=False).reset_index(drop=True)


def event_story(t: pd.DataFrame, match_id: int, walkovers: pd.DataFrame | None = None) -> dict | None:
    """The event that `match_id` belongs to, from the match table `t`: "row" (as in `events`), "matches" (oldest
    first, with `stage`), "parts" (`event_parts`) and "best_win" (the strongest opponents beaten there, or None).
    None when the match is not in the table."""
    if match_id not in set(t["match_id"]):
        return None
    d = with_editions(t)
    e = d[d["edition"] == d.loc[d["match_id"] == match_id, "edition"].iloc[0]].sort_values(["date", "match_no"])
    number = e["round"].astype(str).str.extract(r"(\d+)")[0]
    stage = [match_stage(*x) for x in zip(e["draw"], e["round"], e["event_type"])]
    e = e.assign(stage=[f"{s}, round {n}" if s in (STAGE_GROUP, STAGE_LEAGUE) and isinstance(n, str) else s
                        for s, n in zip(stage, number)])
    wins = e[e["won"] & e["opp_avg"].notna()]
    return {"row": events(e, walkovers).iloc[0], "matches": e, "parts": event_parts(e, walkovers),
            "best_win": wins.loc[wins["opp_avg"].idxmin()] if len(wins) else None}


# ------------------------------------------------------------------ opponents

def opponent_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Two rows per match: one for each opponent."""
    keep = ["match_id", "date", "won", "gain", "rating_diff", "games_won", "games_lost", "performance"]
    a = df[keep + ["opp1_id", "opp1", "opp1_rating"]].rename(
        columns={"opp1_id": "opp_id", "opp1": "opponent", "opp1_rating": "opp_rating"})
    b = df[keep + ["opp2_id", "opp2", "opp2_rating"]].rename(
        columns={"opp2_id": "opp_id", "opp2": "opponent", "opp2_rating": "opp_rating"})
    return pd.concat([a, b], ignore_index=True)


def _opp_agg(g: pd.DataFrame) -> dict:
    n, w = len(g), int(g["won"].sum())
    games = g["games_won"].sum() + g["games_lost"].sum()
    return {"matches": n, "wins": w, "losses": n - w, "win_pct": 100.0 * w / n,
            "net_gain": g["gain"].sum(), "avg_rating_diff": g["rating_diff"].mean(),
            "games_won_pct": 100.0 * g["games_won"].sum() / games if games else np.nan,
            "last_played": g["date"].max()}


def opponent_stats(df: pd.DataFrame, latest: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per opponent. With `latest` (`latest_ratings`): also their rating when we last met
    (`rating_last_met`), their rating now and the difference (`change_since`, negative = they got
    stronger since)."""
    cols = ["opp_id", "opponent", "matches", "wins", "losses", "win_pct", "net_gain",
            "avg_rating_diff", "games_won_pct", "avg_opp_rating", "last_played",
            "rating_last_met", "rating_now", "change_since"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    o = opponent_rows(df)
    now = latest.set_index("player_id")["rating"].to_dict() if latest is not None and len(latest) else {}
    out = []
    for (oid, name), g in o.groupby(["opp_id", "opponent"], sort=False):
        then = g.sort_values(["date", "match_id"])["opp_rating"].iloc[-1]       # our last meeting
        current = now.get(oid, np.nan)
        out.append({"opp_id": oid, "opponent": name, **_opp_agg(g), "avg_opp_rating": g["opp_rating"].mean(),
                    "rating_last_met": then, "rating_now": current,
                    "change_since": current - then if pd.notna(then) and pd.notna(current) else np.nan})
    return pd.DataFrame(out, columns=cols).sort_values(
        ["matches", "net_gain"], ascending=[False, False]).reset_index(drop=True)


NEMESIS_MIN_MATCHES = 3     # an opponent counts as nemesis / favourite only from this many matches
BEST_MONTH_MIN_MATCHES = 4  # a month counts as best / worst only from this many matches


def nemesis_and_favourite(per_player: pd.DataFrame, min_matches: int = NEMESIS_MIN_MATCHES):
    """(nemesis, favourite opponent) as rows of `opponent_stats`, each None when nobody qualifies: the
    opponent with the most rating lost / gained against, among those faced at least `min_matches`
    times (two matches say little), and only when the net change really is a loss / a gain."""
    enough = per_player[per_player["matches"] >= min_matches] if len(per_player) else per_player
    if enough.empty:
        return None, None
    nemesis = enough.sort_values("net_gain").iloc[0]
    fav = enough.sort_values("net_gain", ascending=False).iloc[0]
    return (nemesis if nemesis["net_gain"] < 0 else None), (fav if fav["net_gain"] > 0 else None)


def best_and_worst_month(months: pd.DataFrame, min_matches: int = BEST_MONTH_MIN_MATCHES):
    """(best, worst) month by average performance as rows of `monthly_stats`, or (None, None) when
    fewer than two months have at least `min_matches` matches with a performance."""
    m = months.dropna(subset=["avg_performance"])
    m = m[m["matches"] >= min_matches]
    if len(m) < 2:
        return None, None
    return m.loc[m["avg_performance"].idxmax()], m.loc[m["avg_performance"].idxmin()]


def opponent_pair_stats(df: pd.DataFrame) -> pd.DataFrame:
    cols = ["pair", "matches", "wins", "losses", "win_pct", "net_gain", "avg_rating_diff",
            "games_won_pct", "last_played"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    d = df.copy()
    d["pair_key"] = [tuple(sorted((a, b))) for a, b in zip(d["opp1_id"], d["opp2_id"])]
    out = []
    for _, g in d.groupby("pair_key", sort=False):
        names = sorted([g["opp1"].iloc[0], g["opp2"].iloc[0]])
        out.append({"pair": " / ".join(names), **_opp_agg(g)})
    return pd.DataFrame(out, columns=cols).sort_values(
        ["matches", "net_gain"], ascending=[False, False]).reset_index(drop=True)


def latest_ratings(raw: pd.DataFrame) -> pd.DataFrame:
    """Latest known rating of every player anywhere in the database (after their last match)."""
    cols = ["player_id", "name", "rating", "date", "matches"]
    if raw.empty:
        return pd.DataFrame(columns=cols)
    recs = []
    for r in raw[~raw["walkover"]].to_dict("records"):
        for s in ("t1p1", "t1p2", "t2p1", "t2p2"):
            start = _num(r[f"{s}_rating"])
            if start is None:
                continue
            team = 1 if s.startswith("t1") else 2
            rc = _num(r.get("reported_change"))
            after = start if rc is None else start + (rc if r["winner"] == team else -rc)
            recs.append({"player_id": r[f"{s}_id"], "name": r[f"{s}_name"], "date": pd.Timestamp(r["date"]),
                         "start": start, "rating": after, "match_id": r["match_id"]})
    d = pd.DataFrame(recs)
    if d.empty:
        return pd.DataFrame(columns=cols)
    counts = d.groupby("player_id").size().rename("matches")
    # on a player's last day, the last match is the one whose result is not the start of another
    last_day = d[d["date"] == d.groupby("player_id")["date"].transform("max")]
    pick = []
    for pid, g in last_day.groupby("player_id"):
        s = set(round(x, 4) for x in g["start"])
        tail = g[[round(x, 4) not in s for x in g["rating"]]]
        pick.append((tail if len(tail) else g).sort_values("match_id").iloc[-1])
    out = pd.DataFrame(pick).merge(counts, on="player_id")
    return out[cols].sort_values("name").reset_index(drop=True)


def improvers(df: pd.DataFrame, latest: pd.DataFrame, min_improvement: float = 0.3) -> pd.DataFrame:
    """Players beaten who later became much stronger (rating dropped by >= min_improvement)."""
    cols = ["opponent", "beaten_on", "rating_then", "rating_now", "improvement", "last_seen"]
    wins = df[df["won"]]
    if wins.empty or latest.empty:
        return pd.DataFrame(columns=cols)
    o = opponent_rows(wins).dropna(subset=["opp_rating"])
    o = o.merge(latest[["player_id", "rating", "date"]].rename(
        columns={"player_id": "opp_id", "rating": "rating_now", "date": "last_seen"}), on="opp_id")
    o = o[o["last_seen"] > o["date"]]
    o["improvement"] = o["opp_rating"] - o["rating_now"]
    o = o[o["improvement"] >= min_improvement].sort_values("improvement", ascending=False)
    o = o.drop_duplicates("opp_id")
    return o.rename(columns={"date": "beaten_on", "opp_rating": "rating_then"})[cols].reset_index(drop=True)


# ------------------------------------------------------------------ presets and records

def newest_first(df: pd.DataFrame) -> pd.DataFrame:
    """The matches for a list: latest date first, and within a day the last one played first.

    The table itself stays in rating-processing order (`match_no`), which every calculation needs and
    which can differ from the calendar when a tournament and a league round overlap. A list that
    jumps back and forth in dates reads as a bug, so lists sort on the date first."""
    return df.sort_values(["date", "match_no"], ascending=[False, False])


PRESETS = {
    "All matches (newest first)": lambda d: newest_first(d),
    "Strongest teams I beat": lambda d: d[d["won"]].sort_values("opp_avg"),
    "Biggest upsets": lambda d: d[d["won"]].sort_values("expected"),
    "Worst losses": lambda d: d[~d["won"]].sort_values("expected", ascending=False),
    "Biggest improvements": lambda d: d.sort_values("gain", ascending=False),
    "Biggest setbacks": lambda d: d.sort_values("gain"),
    "Best performances": lambda d: d.dropna(subset=["performance"]).sort_values("performance", ascending=False),
    "Good losses that earned nothing": lambda d: d[d["clamp_effect"] > 1e-9].sort_values("clamp_effect", ascending=False),
    "Lucky escapes": lambda d: d[d["clamp_effect"] < -1e-9].sort_values("clamp_effect"),
    "Closest matches": lambda d: d.assign(_m=d["game_diff"].abs()).sort_values(
        ["_m", "three_setter", "date"], ascending=[True, False, False]).drop(columns="_m"),
}

PRESET_COLUMNS = {
    "Strongest teams I beat": ["date", "opponents", "opp_avg", "partner", "sets", "expected", "gain"],
    "Biggest upsets": ["date", "opponents", "expected", "rating_diff", "partner", "sets", "gain"],
    "Worst losses": ["date", "opponents", "expected", "rating_diff", "partner", "sets", "gain"],
    "Biggest improvements": ["date", "gain", "result", "opponents", "partner", "sets", "expected"],
    "Biggest setbacks": ["date", "gain", "result", "opponents", "partner", "sets", "expected"],
    "Best performances": ["date", "performance", "match_perf_rating", "team_perf_rating",
                          "result", "opponents", "partner", "sets", "gain"],
    "Good losses that earned nothing": ["date", "clamp_effect", "performance", "opponents", "partner", "sets", "expected"],
    "Lucky escapes": ["date", "clamp_effect", "break_even_margin", "game_diff", "opponents", "partner", "sets"],
    "Closest matches": ["date", "result", "sets", "game_diff", "opponents", "partner", "gain"],
}
DEFAULT_COLUMNS = ["date", "result", "sets", "partner", "opponents", "expected", "gain"]


def apply_preset(df: pd.DataFrame, name: str) -> pd.DataFrame:
    return PRESETS[name](df).reset_index(drop=True)


def records(df: pd.DataFrame) -> list[dict]:
    """Personal records as [{record, value, detail, tone, good}]; tone is 'win' / 'loss' for a rating
    change; good is True for a best, False for a low point, None for neither."""
    out: list[dict] = []
    if df.empty:
        return out

    def desc(r) -> str:
        return f"{r['date']:%d-%m-%Y} · {r['result']} {r['sets']} vs {r['opponents']} (with {r['partner']})"

    def add(name, value, row=None, detail=None, tone=None, good=None, unit=None):
        """`value` is the number alone; `unit` says what it is ("opponents' average rating") and is
        shown small, so the big type never holds a phrase."""
        out.append({"record": name, "value": value, "tone": tone, "good": good, "unit": unit,
                    "match_id": int(row["match_id"]) if row is not None and "match_id" in row else None,
                    "detail": detail if detail is not None else (desc(row) if row is not None else "")})

    def after(r) -> str:
        return f"{r['date']:%d-%m-%Y} · after {r['result']} {r['sets']} vs {r['opponents']}"

    wins, losses = df[df["won"]], df[~df["won"]]
    if len(wins) and wins["opp_avg"].notna().any():
        r = wins.loc[wins["opp_avg"].idxmin()]
        add("Best win (strongest opponents beaten)", f"{r['opp_avg']:.4f}", r, good=True,
            unit="opponents' average rating")
        r = wins.loc[wins["expected"].idxmin()]
        add("Biggest upset", f"{r['expected']:.0%}", r, good=True, unit="expected score before the match")
    if len(losses) and losses["opp_avg"].notna().any():
        r = losses.loc[losses["expected"].idxmax()]
        add("Worst loss (lost as the biggest favourite)", f"{r['expected']:.0%}", r, good=False,
            unit="expected score before the match")
        r = losses.loc[losses["opp_avg"].idxmax()]
        add("Weakest team lost to", f"{r['opp_avg']:.4f}", r, good=False, unit="opponents' average rating")
    if len(losses):
        r = losses.loc[losses["game_diff"].idxmin()]
        add("Heaviest defeat", f"{int(r['games_won'])}-{int(r['games_lost'])}", r, good=False, unit="games")
    if df["gain"].notna().any():
        r = df.loc[df["gain"].idxmax()]
        add("Biggest single improvement", change_text(r["gain"]), r, tone=change_tone(r["gain"]), good=True)
        r = df.loc[df["gain"].idxmin()]
        add("Biggest single setback", change_text(r["gain"]), r, tone=change_tone(r["gain"]), good=False)
    if df["match_perf_rating"].notna().any():
        # no 'player' version here: for a single match it is the team's offset doubled, which leaves the scale
        for col, label in (("match_perf_rating", "match"), ("team_perf_rating", "team")):
            r = df.loc[df[col].idxmin()]
            add(f"Best {label} performance rating", perf_text(r[col]), r, good=True)
            r = df.loc[df[col].idxmax()]
            add(f"Worst {label} performance rating", perf_text(r[col]), r, good=False)
    s = streaks(df)
    span = f"{s['longest_from']:%d-%m-%Y} to {s['longest_to']:%d-%m-%Y}" if s["longest_win"] else ""
    add("Longest win streak", f"{s['longest_win']}", detail=span, good=True, unit="matches")
    span = (f"{s['longest_loss_from']:%d-%m-%Y} to {s['longest_loss_to']:%d-%m-%Y}" if s["longest_loss"]
            else "no losses")
    if s["current_loss"]:
        span += f" · current losing streak: {s['current_loss']}"
    add("Longest losing streak", f"{s['longest_loss']}", detail=span, good=False, unit="matches")
    ra = df.dropna(subset=["rating_after"])
    if len(ra):
        r = ra.loc[ra["rating_after"].idxmin()]
        add("Peak rating", f"{r['rating_after']:.4f}", detail=after(r), good=True)
        r = ra.loc[ra["rating_after"].idxmax()]
        add("Worst rating", f"{r['rating_after']:.4f}", detail=after(r), good=False)
    p = df.groupby("partner").size()
    add("Most matches with one partner", f"{int(p.max())}", detail=p.idxmax(), unit="matches")
    o = opponent_rows(df).groupby("opponent").size()
    add("Most-faced opponent", f"{int(o.max())}", detail=o.idxmax(), unit="matches")
    ce = df["clamp_effect"].dropna()
    if len(ce):
        saved, missed = -ce[ce < 0].sum(), ce[ce > 0].sum()
        add("Total rating saved by the clamp rule", f"{saved:.4f}",
            detail=f"{int((ce < -1e-9).sum())} narrow wins as favourite that cost nothing")
        add("Total rating missed by the clamp rule", f"{missed:.4f}",
            detail=f"{int((ce > 1e-9).sum())} good losses that earned nothing")
    return out


# ------------------------------------------------------------------ stats page

def _mean_median(values: pd.Series) -> tuple[str, str | None]:
    """('6.29', 'median 6.21') for the Stats page, or ('–', None) without values."""
    v = values.dropna()
    if v.empty:
        return "–", None
    return f"{v.mean():.2f}", f"median {v.median():.2f}"


def _pct(part, whole) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "–"


def _lost_first_set(sets: str) -> bool:
    try:
        a, b = (int(x) for x in str(sets).split()[0].split("-"))
    except (ValueError, IndexError):
        return False
    return a < b


def _held_first_set(df: pd.DataFrame) -> pd.Series:
    """Matches in which the first set was won and more was played (a one-set match has no lead to hold)."""
    def won_first(sets: str) -> bool:
        parts = str(sets).split()
        try:
            a, b = (int(x) for x in parts[0].split("-"))
        except (ValueError, IndexError):
            return False
        return a > b and len(parts) > 1
    return df["sets"].map(won_first).astype(bool)


EVEN_GAP = 0.25                 # teams this close on average count as about even (a 40-60% win chance)
UNEVEN_PAIR_GAP = 0.5           # two opponents rated this far apart (or more) are an uneven pair
SPLIT_MIN_MATCHES = 5           # a win % of a group of matches (Stats) needs this many
CONSISTENCY_MIN_MATCHES = 10    # the consistency needs this many rated matches


def later_that_day(df: pd.DataFrame) -> pd.Series:
    """True for every match that was not the first of its day (in the table's own order within the day)."""
    return df.groupby(df["date"].dt.normalize()).cumcount() > 0


def faced_before(df: pd.DataFrame, history: pd.DataFrame | None = None) -> pd.Series:
    """True for every match against at least one player who was an opponent in an earlier match.

    `history` is the player's table over all seasons, so that with one season picked an opponent from
    the season before still counts as met. "Earlier" is by calendar: the table's order is the one the
    ratings were processed in, where a league round played late comes too soon."""
    history = df if history is None else history
    seen: set = set()
    before: dict = {}
    for r in history.sort_values(["date", "match_no"])[["match_id", "opp1_id", "opp2_id"]].itertuples():
        opponents = {r.opp1_id, r.opp2_id}
        before[r.match_id] = bool(opponents & seen)
        seen |= opponents
    return df["match_id"].map(before).fillna(False).astype(bool)


def consistency(df: pd.DataFrame) -> float | None:
    """How much the level swings from match to match, in rating points (lower = steadier): the
    performance rating of a match minus the own rating at its start, and how far that typically (the
    median, so one 6-0 6-0 does not decide it) is from the player's usual. None below
    `CONSISTENCY_MIN_MATCHES` rated matches."""
    x = (df["match_perf_rating"] - df["own_rating"]).dropna()
    return float((x - x.median()).abs().median()) if len(x) >= CONSISTENCY_MIN_MATCHES else None


def club_stats(df: pd.DataFrame) -> pd.DataFrame:
    """`group_stats` per club, most matches first, without the matches whose club is not known."""
    d = df.assign(club=club_names(df["location"]))
    return group_stats(d[d["club"].notna()], "club").sort_values(
        ["matches", "net_gain"], ascending=[False, False]).reset_index(drop=True)


def stats(df: pd.DataFrame, history: pd.DataFrame | None = None, minutes: pd.Series | None = None) -> list[dict]:
    """The Stats page as [{section, stat, value, detail, help, tone, detail_tone}] from one player's
    table (any seasons). Ratings are at the start of each match and team averages are without the
    gender bonus; tone / detail_tone is 'win' / 'loss' to colour the value / the detail. `history`: the
    same player's table over all seasons, for "faced before". `minutes`: `match_minutes` of `df`."""
    out: list[dict] = []
    if df.empty:
        return out
    section = ""

    def add(stat, value, detail=None, help=None, tone=None, detail_tone=None):
        out.append({"section": section, "stat": stat, "value": value, "detail": detail, "help": help,
                    "tone": tone, "detail_tone": detail_tone})

    def match_line(r) -> str:
        return f"{r['date']:%d-%m-%Y} · {r['result']} {r['sets']} vs {r['opponents']}"

    def add_split(stat, mask, help=None):
        """Win %, record and average performance of a group of matches."""
        part = df[mask]
        if len(part) < SPLIT_MIN_MATCHES:
            add(stat, "–", f"{wl(part)} · needs {SPLIT_MIN_MATCHES} matches", help=help)
            return
        perf = part["performance"].mean()
        add(stat, _pct(int(part["won"].sum()), len(part)),
            wl(part) + (f" · perf. {change_text(perf)}" if pd.notna(perf) else ""),
            help=help, detail_tone=change_tone(perf))

    n, wins = len(df), int(df["won"].sum())
    opp_team = (df["opp1_rating"] + df["opp2_rating"]) / 2
    own_team = (df["own_rating"] + df["partner_rating"]) / 2

    section = "Opponents"
    add("Avg opponent rating", *_mean_median(pd.concat([df["opp1_rating"], df["opp2_rating"]])),
        help="Every opponent's rating at the start of the match, two per match.")
    # ("Avg opponent team" was here: the same number as the line above. Best and worst rating are on
    # Records, as peak and worst rating.)
    if opp_team.notna().any():
        add("Strongest team faced", f"{opp_team.min():.2f}", match_line(df.loc[opp_team.idxmin()]))
        add("Weakest team faced", f"{opp_team.max():.2f}", match_line(df.loc[opp_team.idxmax()]))
    pairs = {tuple(sorted(p)) for p in zip(df["opp1_id"], df["opp2_id"])}
    add("Different opponents", f"{pd.concat([df['opp1_id'], df['opp2_id']]).nunique()}",
        f"{len(pairs)} different pairs")
    rd = df["rating_diff"].dropna()
    if len(rd):
        add("Typical rating gap", f"{rd.abs().median():.2f}", "median, whoever was stronger",
            help="How far apart the two teams' averages were, no matter which team was the stronger one "
                 "(gender bonus included). Half your matches were closer than this. 'Avg rating gap (D)' "
                 "under Your team says in which direction.")

    section = "Partners"
    add("Avg partner rating", *_mean_median(df["partner_rating"]))
    if df["partner_rating"].notna().any():
        for label, idx in (("Strongest partner", df["partner_rating"].idxmin()),
                           ("Weakest partner", df["partner_rating"].idxmax())):
            r = df.loc[idx]
            add(label, f"{r['partner_rating']:.2f}", f"{r['partner']}, {r['date']:%d-%m-%Y}")
    per = df.groupby("partner_id")["partner"].agg(["first", "size"]).sort_values("size", ascending=False)
    add("Different partners", f"{len(per)}", f"most often {per['first'].iloc[0]} ({int(per['size'].iloc[0])})")
    known = df["partner_rating"].notna() & df["own_rating"].notna()
    stronger = int((df["partner_rating"] < df["own_rating"])[known].sum())
    add("Partner stronger than you", _pct(stronger, int(known.sum())), f"{stronger} of {int(known.sum())} matches")

    section = "Your team"
    add("Avg team rating", *_mean_median(own_team),
        help="Your rating and your partner's, averaged (without a gender bonus).")
    if len(rd):
        add("Avg rating gap (D)", f"{rd.mean():+.2f}", f"median {rd.median():+.2f}",
            help="Opponents' average minus your team's average, gender bonus included. "
                 "Positive = you were the favourite.")
    exp = df["expected"].dropna()
    fav = int((exp > 0.5).sum())
    add("Favourite in", _pct(fav, len(exp)), f"{fav} of {len(exp)} matches",
        help="Expected score above 50% before the match.")

    section = "Your rating"
    first = df.iloc[0]
    if _num(first["own_rating"]) is not None:
        add("Start rating", f"{first['own_rating']:.4f}", f"before the first match, {first['date']:%d-%m-%Y}")
    ra = df.dropna(subset=["rating_after"])
    if len(ra):
        last = ra.iloc[-1]
        add("Latest rating", f"{last['rating_after']:.4f}", f"after {last['date']:%d-%m-%Y}")
    add("Avg rating at match start", *_mean_median(df["own_rating"]))

    section = "Results"
    add("Win %", _pct(wins, n), f"{wins}-{n - wins}")
    for label, part in (("Win % as favourite", df[df["expected"] > 0.5]),
                        ("Win % as underdog", df[df["expected"] < 0.5])):
        w = int(part["won"].sum())
        add(label, _pct(w, len(part)), f"{w}-{len(part) - w}")
    wexp = df["win_expect"].dropna()
    if len(wexp):
        actual, expected = int(df.loc[wexp.index, "won"].sum()), float(wexp.sum())
        above = actual - expected
        add("Wins above expected", f"{above:+.1f}", f"{actual} wins, {expected:.1f} expected",
            help="Actual wins minus the wins expected before each match: the sum of the win chances "
                 "(or of the expected scores, when Settings says so).",
            tone="win" if above >= 0.05 else "loss" if above <= -0.05 else None)
    st = streaks(df)
    if st["current_win"]:
        add("Current streak", f"{st['current_win']} won", f"longest {st['longest_win']} won")
    else:
        add("Current streak", f"{st['current_loss']} lost", f"longest {st['longest_loss']} lost",
            tone="loss" if st["current_loss"] >= 3 else None)
    add("Upsets", f"{int(df['upset'].sum())}", "wins as the underdog")
    add("Bad losses", f"{int(df['bad_loss'].sum())}", "losses as the favourite")
    sw, sl = int(df["sets_won"].sum()), int(df["sets_lost"].sum())
    add("Sets", f"{sw}-{sl}", f"{_pct(sw, sw + sl)} won")
    gw, gl = int(df["games_won"].sum()), int(df["games_lost"].sum())
    add("Games", f"{gw}-{gl}", f"{_pct(gw, gw + gl)} won · {df['game_diff'].mean():+.1f} per match",
        help="A super tiebreak counts as one game.")
    three = df[df["three_setter"]]
    tw = int(three["won"].sum())
    add("Three-setters", f"{tw}-{len(three) - tw}", f"{_pct(tw, len(three))} won")
    add("Tiebreaks (7-6)", f"{int(df['tiebreaks_won'].sum())}-{int(df['tiebreaks_lost'].sum())}")
    add("Super tiebreaks", f"{int(df['super_tiebreak_won'].sum())}-{int(df['super_tiebreak_lost'].sum())}")
    lost_first = int(df["sets"].map(_lost_first_set).sum())
    comebacks = int(df["lost_first_set_but_won"].sum())
    add("Comebacks", f"{comebacks}", f"won {comebacks} of {lost_first} after losing the first set")
    held = df[_held_first_set(df)]
    kept = int(held["won"].sum())
    add("After winning the first set", _pct(kept, len(held)), f"won {kept} of {len(held)}",
        help="How often you go on to win the match. The counterpart of Comebacks.")
    add("6-0 sets", f"{int(df['bagels_for'].sum())}-{int(df['bagels_against'].sum())}", "for - against")

    section = "By rating gap"
    gap = df["rating_diff"]
    add_split("Clear favourite", gap > EVEN_GAP + 1e-9,
              help=f"Your team was more than {EVEN_GAP:g} stronger on average.")
    add_split("About even", gap.abs() <= EVEN_GAP + 1e-9, help=f"The teams were within {EVEN_GAP:g} of each other.")
    add_split("Clear underdog", gap < -EVEN_GAP - 1e-9,
              help=f"Your team was more than {EVEN_GAP:g} weaker on average.")

    section = "By situation"
    later, met = later_that_day(df), faced_before(df, history)
    add_split("First match of the day", ~later, help="Days with one match count too.")
    add_split("Later that day", later, help="Your second match of the day and every one after it.")
    add_split("New opponents", ~met, help="You had not faced either of them before, in the imported matches.")
    add_split("Familiar opponents", met, help="You had faced at least one of them before, in any season.")
    apart = (df["opp1_rating"] - df["opp2_rating"]).abs()
    add_split("Even pairs", apart < UNEVEN_PAIR_GAP - 1e-9,
              help=f"Two opponents rated less than {UNEVEN_PAIR_GAP:g} apart.")
    add_split("Uneven pairs", apart >= UNEVEN_PAIR_GAP - 1e-9,
              help=f"One strong and one weaker opponent: rated {UNEVEN_PAIR_GAP:g} or more apart. The rating "
                   "formula only looks at their average.")

    section = "By round"
    stage = pd.Series([match_stage(*x) for x in zip(df["draw"], df["round"], df["event_type"])], index=df.index)
    add_split("Group matches", stage == STAGE_GROUP, help="'Ronde 1, 2, …' on the KNLTB page: everyone plays everyone.")
    add_split("Knock-out matches", stage.isin(KNOCKOUT), help="From the last 64 to the final.")
    add_split("Semi-finals and finals", stage.isin(["Semi-final", "Final"]))
    finals = df[stage == "Final"]
    add("Finals", wl(finals) if len(finals) else "–", "won - lost" if len(finals) else "none played yet")
    add_split("League matches", stage == STAGE_LEAGUE)
    if (stage == STAGE_UNKNOWN).any():
        add_split("Round not known", stage == STAGE_UNKNOWN,
                  help="Tournament matches of which the KNLTB page gave no round, so they are in none of the others.")

    section = "By category"
    category = pd.Series([match_category(*x) for x in zip(df["draw"], df["event"])], index=df.index)
    for name in CATEGORY_NAMES.values():
        if (category == name).any():
            add_split(name, category == name, help="Open categories, and leagues whose page names no category."
                      if name == CATEGORY_NAMES[None] else None)

    if minutes is not None and minutes.notna().any():
        section = "By match length"
        known = minutes.dropna()
        for label, low, high in LENGTH_SPLITS:
            add_split(label, (minutes >= low) & (minutes < high))
        add("Typical match", f"{known.median():.0f} min", f"half of {len(known)} matches took longer")
        longest = df.loc[known.idxmax()]
        add("Longest match", f"{known.max():.0f} min", match_line(longest))

    section = "Rating changes"
    g = df["gain"].dropna()
    if len(g):
        add("Net change", change_text(g.sum()), f"over {len(g)} matches",
            tone=change_tone(g.sum()))
        add("Avg change per match", change_text(g.mean()), tone=change_tone(g.mean()))
        for label, won in (("Avg change in a win", True), ("Avg change in a loss", False)):
            part = df.loc[df["won"] == won, "gain"].dropna()
            if len(part):
                add(label, change_text(part.mean()), f"{len(part)} {'wins' if won else 'losses'}",
                    tone=change_tone(part.mean()))
    ce = df["clamp_effect"].dropna()
    if len(ce):
        add("Clamp rule, net", change_text(-ce.sum()),
            f"saved {-ce[ce < 0].sum():.4f} · missed {ce[ce > 0].sum():.4f}",
            help="What the 'winners never worse, losers never better' rule did to your rating number.", tone=change_tone(-ce.sum()))

    section = "Performance"
    ppr, prs = period_performance(df), period_performance_ratings(df)
    rated = int(df["score_s"].notna().sum())
    add("Performance rating", perf_text(ppr))
    if prs and rated >= PLAYER_PERF_MIN_MATCHES:
        add("Player performance rating", perf_text(prs.player))
    else:
        add("Player performance rating", "–", f"needs {PLAYER_PERF_MIN_MATCHES} rated matches")
    add("Team performance rating", perf_text(prs.team if prs else None))
    add("Per-match team perf. rating", *_mean_median(df["team_perf_rating"]),
        help="Mean and median of the team performance rating of single matches.")
    swing = consistency(df)
    add("Consistency", "–" if swing is None else f"±{swing:.2f}",
        f"needs {CONSISTENCY_MIN_MATCHES} rated matches" if swing is None else "around your usual level",
        help="How much your level swings from match to match, in rating points; lower is steadier. In half "
             "your matches the performance rating was closer to your usual level than this. A good or bad "
             "day of your partner counts in it too.")

    section = "Activity"
    d0, d1 = df["date"].min(), df["date"].max()
    add("Matches", f"{n}", f"{d0:%d-%m-%Y} to {d1:%d-%m-%Y}")
    by_type = df.groupby("event_type")["event"].nunique()
    add("Events", f"{df['event'].nunique()}", " · ".join(f"{k} {v}" for k, v in by_type.items()) or None)
    per_day = df.groupby(df["date"].dt.normalize()).size()
    add("Days played", f"{len(per_day)}", f"{n / len(per_day):.1f} matches per day played")
    months = (d1.year - d0.year) * 12 + d1.month - d0.month + 1
    per_month = df.groupby(df["date"].dt.strftime("%Y-%m")).size()
    add("Matches per month", f"{n / months:.1f}",
        f"busiest {month_label(per_month.idxmax())} ({int(per_month.max())})")
    add("Most matches in one day", f"{int(per_day.max())}", f"{per_day.idxmax():%d-%m-%Y}")
    return out


# ------------------------------------------------------------------ compare

def summary_stats(df: pd.DataFrame) -> dict:
    if df.empty:
        return {}
    three = df[df["three_setter"]]
    ppr = period_performance(df)
    prs = period_performance_ratings(df)
    last = df.dropna(subset=["rating_after"])
    return {
        "Matches": len(df),
        "Record (W-L)": wl(df),
        "Win %": f"{100 * df['won'].mean():.0f}%",
        "Latest rating": f"{last['rating_after'].iloc[-1]:.4f}" if len(last) else "–",
        "Net rating change": change_text(df["gain"].sum()),
        "Performance per match": change_text(df["performance"].mean()) if df["performance"].notna().any() else "–",
        "Period performance rating": perf_text(ppr),
        "Player performance rating": perf_text(prs.player if prs and df["score_s"].notna().sum()
                                               >= PLAYER_PERF_MIN_MATCHES else None),
        "Team performance rating": perf_text(prs.team if prs else None),
        "Avg opponent strength": f"{df['opp_avg'].mean():.2f}",
        "Avg partner rating": f"{df['partner_rating'].mean():.2f}",
        "Three-set record": wl(three) if len(three) else "0-0",
        "Tiebreaks (7-6)": f"{int(df['tiebreaks_won'].sum())}-{int(df['tiebreaks_lost'].sum())}",
        "Super tiebreaks": f"{int(df['super_tiebreak_won'].sum())}-{int(df['super_tiebreak_lost'].sum())}",
        "Form (last 10)": form(df, 10)["record"],
    }


def compare_rows(tables: dict[str, pd.DataFrame]) -> list[dict]:
    """The Compare page's key stats, one row per stat: {"stat", "values": [text per player],
    "tones": ['win' / 'loss' / None per player, for rating changes], "best": index of the player
    who is better on this line, or None when it is a tie or there is no better}."""
    def numbers(df: pd.DataFrame) -> list[tuple]:
        """(label, text, value to compare on, higher is better?, tone) per stat; value None = not ranked."""
        if df.empty:
            return []
        three = df[df["three_setter"]]
        ppr, prs = period_performance(df), period_performance_ratings(df)
        last = df.dropna(subset=["rating_after"])
        form10 = form(df, 10)
        offs = performance_offsets(df)
        net, perf = df["gain"].sum(), df["performance"].mean()

        def share(won, lost):
            return won / (won + lost) if won + lost else None

        tb = (int(df["tiebreaks_won"].sum()), int(df["tiebreaks_lost"].sum()))
        stb = (int(df["super_tiebreak_won"].sum()), int(df["super_tiebreak_lost"].sum()))
        w10 = int(df.tail(10)["won"].sum())
        return [
            ("Matches", f"{len(df)}", None, True, None),
            ("Record (W-L)", wl(df), None, True, None),
            ("Win %", f"{100 * df['won'].mean():.0f}%", float(df["won"].mean()), True, None),
            ("Latest rating", f"{last['rating_after'].iloc[-1]:.4f}" if len(last) else "–",
             float(last["rating_after"].iloc[-1]) if len(last) else None, False, None),
            ("Net rating change", change_text(net), float(net), True, change_tone(net)),
            ("Performance per match", change_text(perf) if pd.notna(perf) else "–",
             float(perf) if pd.notna(perf) else None, True, change_tone(perf) if pd.notna(perf) else None),
            ("Performance rating", perf_text(ppr), ppr, False, None),
            ("Form rating (last 10)", perf_text(offs["form_rating"]),
             None if pd.isna(offs["form_rating"]) else offs["form_rating"], False, None),
            ("Team performance rating", perf_text(prs.team if prs else None), prs.team if prs else None, False, None),
            ("Avg opponent strength", f"{df['opp_avg'].mean():.2f}", None, True, None),
            ("Avg partner rating", f"{df['partner_rating'].mean():.2f}", None, True, None),
            ("Three-set record", wl(three) if len(three) else "0-0",
             share(int(three["won"].sum()), len(three) - int(three["won"].sum())), True, None),
            ("Tiebreaks (7-6)", f"{tb[0]}-{tb[1]}", share(*tb), True, None),
            ("Super tiebreaks", f"{stb[0]}-{stb[1]}", share(*stb), True, None),
            ("Form (last 10)", form10["record"], w10 / max(1, form10["n"]), True, None),
        ]

    per = [numbers(t) for t in tables.values()]
    if not per or not all(per):
        return []
    rows = []
    for i, (label, *_rest) in enumerate(per[0]):
        cells = [p[i] for p in per]
        vals = [c[2] for c in cells]
        best = None
        if len(cells) > 1 and all(v is not None and not pd.isna(v) for v in vals):
            top = max(vals) if cells[0][3] else min(vals)
            winners = [k for k, v in enumerate(vals) if abs(v - top) < 1e-9]
            best = winners[0] if len(winners) == 1 else None
        rows.append({"stat": label, "values": [c[1] for c in cells], "tones": [c[4] for c in cells], "best": best})
    return rows


def common_opponents(tables: dict[str, pd.DataFrame], exclude_ids: set[int] | None = None) -> pd.DataFrame:
    """Opponents every compared player has faced, with each player's record against them."""
    per = {}
    for name, t in tables.items():
        s = opponent_stats(t)
        per[name] = s.set_index("opp_id") if len(s) else s
    ids = None
    for s in per.values():
        cur = set(s.index) if len(s) else set()
        ids = cur if ids is None else ids & cur
    ids = (ids or set()) - (exclude_ids or set())
    rows = []
    for oid in ids:
        row = {"opponent": None}
        total = 0
        for name, s in per.items():
            r = s.loc[oid]
            row["opponent"] = r["opponent"]
            row[f"{name}: W-L"] = f"{int(r['wins'])}-{int(r['losses'])}"
            row[f"{name}: games %"] = r["games_won_pct"]
            total += int(r["matches"])
        row["_n"] = total
        rows.append(row)
    if not rows:
        return pd.DataFrame(columns=["opponent"])
    return pd.DataFrame(rows).sort_values("_n", ascending=False).drop(columns="_n").reset_index(drop=True)


def head_to_head(table_a: pd.DataFrame, b_id: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(matches of A against B, matches of A with B as partner), from A's table."""
    against = table_a[(table_a["opp1_id"] == b_id) | (table_a["opp2_id"] == b_id)]
    together = table_a[table_a["partner_id"] == b_id]
    return against, together


# ------------------------------------------------------------------ time

def with_month(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["month"] = d["date"].dt.strftime("%Y-%m")
    return d


MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def month_label(month: str) -> str:
    """'2026-11' -> 'Nov 2026' (the tables and charts keep the sortable key and show this)."""
    try:
        year, m = str(month).split("-")[:2]
        return f"{MONTH_NAMES[int(m) - 1]} {year}"
    except (ValueError, IndexError):
        return str(month)


def month_range(first: str, last: str) -> list[str]:
    """Every month key from `first` to `last` ('2026-02' .. '2026-05'), months without matches included."""
    out = [str(p) for p in pd.period_range(first, last, freq="M")]
    return out or [first]


def monthly_stats(df: pd.DataFrame) -> pd.DataFrame:
    return group_stats(with_month(df), "month").sort_values("month").reset_index(drop=True)


def season_stats(df: pd.DataFrame) -> pd.DataFrame:
    out = group_stats(df, "season")
    out["_y"] = out["season"].map(season_start_year)
    return out.sort_values("_y").drop(columns="_y").reset_index(drop=True)


def daily_counts(df: pd.DataFrame) -> pd.DataFrame:
    d = df.groupby(df["date"].dt.normalize()).agg(matches=("won", "size"), wins=("won", "sum"),
                                                  net_gain=("gain", "sum")).reset_index()
    return d


# ------------------------------------------------------------------ leaderboard

LEADERBOARD_MIN_MATCHES = 10       # default: players with fewer matches in the database are hidden
LEADERBOARD_RATING_CUTOFF = 4.0    # default value of the rating cutoff, which is off until it is switched on

# Every column the leaderboard can show. "player" is always the first column; the rest is up to the user.
LEADERBOARD_COLUMNS = [
    "player", "member_no", "gender", "level", "history", "coverage",
    "rating_now", "rating_date", "rating_start", "rating_best", "rating_worst",
    "matches", "wins", "losses", "win_pct", "win_pct_favourite", "win_pct_underdog",
    "wins_above_expected", "upsets", "bad_losses", "last10_win_pct", "current_streak", "longest_win_streak",
    "net_gain", "avg_gain", "total_performance", "avg_performance",
    "perf_rating", "form_rating", "perf_offset", "form_offset", "player_perf_rating", "team_perf_rating",
    "consistency", "sets_won", "sets_lost", "games_won", "games_lost", "games_won_pct", "avg_game_diff",
    "three_set_matches", "three_set_win_pct", "tiebreaks_won", "tiebreaks_lost", "stb_won", "stb_lost",
    "comebacks", "bagels_for", "bagels_against",
    "avg_opp_avg", "avg_partner_rating", "avg_team_avg", "avg_expected", "avg_rating_diff",
    "first_played", "last_played", "days_played", "partners_n", "opponents_n",
]
# "form_rating" (the last 10 matches) took the place of "perf_rating" (all matches) in November 2026:
# over a whole season the performance rating of anyone who improved lags far behind their rating now.
DEFAULT_LEADERBOARD_COLUMNS = ["rating_now", "form_rating", "matches", "net_gain", "win_pct", "games_won_pct"]
FORM_MATCHES = 10           # the form rating covers this many latest rated matches ...
FORM_MIN_MATCHES = 5        # ... and needs at least this many
# Columns where a lower number (as shown) is better or comes first: the first tap on such a header sorts
# ascending, every other stat starts with the highest. (The rating changes are shown as the change of the
# rating number, so an improvement is negative there too.)
LEADERBOARD_LOWER_FIRST = {
    "player", "member_no", "level", "history", "rating_now", "rating_start", "rating_best", "rating_worst",
    "perf_rating", "form_rating", "perf_offset", "form_offset", "player_perf_rating", "team_perf_rating",
    "consistency", "net_gain", "avg_gain", "total_performance",
    "avg_performance", "losses", "bad_losses", "sets_lost", "games_lost", "tiebreaks_lost", "stb_lost",
    "bagels_against", "first_played",
}


def wins_above_expected(t: pd.DataFrame) -> float:
    """Wins minus the wins expected before each match (the sum of `win_expect`); NaN without ratings."""
    w = t["win_expect"].dropna()
    return (float(t.loc[w.index, "won"].sum()) - float(w.sum())) if len(w) else np.nan


def performance_offsets(t: pd.DataFrame) -> dict:
    """How the player did against their rating: `perf_offset` over all rated matches and `form_offset`
    over the last FORM_MATCHES (the shift of the team average at which the results would have been
    exactly as expected; negative = played better than the rating), and `form_rating`: the
    performance rating of those last matches, which unlike the all-time one sits next to the
    current rating. NaN where there are too few rated matches."""
    d = t.dropna(subset=["score_s", "team_avg", "opp_avg", "own_rating"])
    out = {"perf_offset": np.nan, "form_offset": np.nan, "form_rating": np.nan}
    if len(d):
        out["perf_offset"] = rating.period_performance_offset(list(d["team_avg"]), list(d["opp_avg"]), list(d["score_s"]))
    last = d.tail(FORM_MATCHES)
    if len(last) >= FORM_MIN_MATCHES:
        x = rating.period_performance_offset(list(last["team_avg"]), list(last["opp_avg"]), list(last["score_s"]))
        out["form_offset"], out["form_rating"] = x, float(last["own_rating"].mean()) + x
    return out


def _period_offsets(d: pd.DataFrame, code: np.ndarray, n: int) -> np.ndarray:
    """`rating.period_performance_offset` of `n` groups at once (`code`: each match's group, 0 .. n - 1),
    the same bisection on all of them together; NaN for a group without matches."""
    gap, score = (d["opp_avg"] - d["team_avg"]).to_numpy(float), d["score_s"].to_numpy(float)
    target = np.bincount(code, weights=score, minlength=n)

    def total(x: np.ndarray) -> np.ndarray:
        return np.bincount(code, weights=1.0 / (1.0 + np.exp(-rating.K * (gap - x[code]))), minlength=n)

    lo, hi = np.full(n, -12.0), np.full(n, 12.0)       # total() decreases in x
    at_lo, at_hi = target >= total(lo), target <= total(hi)
    for _ in range(60):                                 # 24 / 2^60: past what a float can tell apart
        mid = (lo + hi) / 2.0
        high = total(mid) > target
        lo, hi = np.where(high, mid, lo), np.where(high, hi, mid)
    out = np.where(at_lo, -12.0, np.where(at_hi, 12.0, (lo + hi) / 2.0))
    return np.where(np.bincount(code, minlength=n) > 0, out, np.nan)


def _streaks_by_group(code: np.ndarray, won: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """(current streak: + wins / - losses in a row, longest run of wins) per group. The rows of a group
    must be together and in chronological order."""
    first = np.r_[True, (code[1:] != code[:-1]) | (won[1:] != won[:-1])]
    at = np.flatnonzero(first)
    length = np.diff(np.r_[at, len(code)])
    longest = np.zeros(n, int)
    np.maximum.at(longest, code[at], np.where(won[at], length, 0))
    current = np.zeros(n, int)
    current[code[at]] = np.where(won[at], length, -length)      # the last run of a group is written last
    return current, longest


def summaries(t: pd.DataFrame, by: str = "player_id") -> pd.DataFrame:
    """The leaderboard numbers per group of matches, indexed by `by`: per player from the long table of
    `match_tables`, or of any other column (a pair). The rows of a group must be together and
    chronological. The numbers are the ones the other pages work out for one player (`group_stats`,
    `streaks`, `period_performance`, `performance_offsets`, `consistency`); a test compares them.
    Ratings that come from the page header are added by `leaderboard`."""
    code, keys = pd.factorize(t[by])                    # in order of appearance
    n = len(keys)
    d = t.assign(_g=code)
    g = d.groupby("_g", sort=True)

    def per_group(frame: pd.DataFrame, col: str, how: str) -> np.ndarray:
        return frame.groupby("_g")[col].agg(how).reindex(range(n)).to_numpy(float)

    def total(col: str) -> np.ndarray:
        return np.bincount(code, weights=t[col].astype(float).to_numpy(), minlength=n).astype(int)

    size = np.bincount(code, minlength=n)
    wins, games_won, games_lost = total("won"), total("games_won"), total("games_lost")
    current, longest = _streaks_by_group(code, t["won"].to_numpy(bool), n)
    expects = d.dropna(subset=["win_expect"])
    rated = d.dropna(subset=["score_s", "team_avg", "opp_avg", "own_rating"])
    last = rated.groupby("_g").tail(FORM_MATCHES)
    x_all = _period_offsets(rated, rated["_g"].to_numpy(), n)
    x_form = np.where(np.bincount(last["_g"], minlength=n) >= FORM_MIN_MATCHES,
                      _period_offsets(last, last["_g"].to_numpy(), n), np.nan)
    own, partner = per_group(rated, "own_rating", "mean"), per_group(rated, "partner_rating", "mean")
    # the swing around the usual level, see `consistency`
    level = d.assign(_x=d["match_perf_rating"] - d["own_rating"]).dropna(subset=["_x"])
    level["_x"] = (level["_x"] - level.groupby("_g")["_x"].transform("median")).abs()
    opponents = pd.DataFrame({"_g": np.r_[code, code], "id": np.r_[t["opp1_id"], t["opp2_id"]]})
    with np.errstate(divide="ignore", invalid="ignore"):
        out = {
            "rating_start": per_group(d, "own_rating", "first"),
            "rating_best": per_group(d, "rating_after", "min"),         # a lower rating is stronger
            "rating_worst": per_group(d, "rating_after", "max"),
            "rating_after": per_group(d, "rating_after", "last"),
            "matches": size, "wins": wins, "losses": size - wins, "win_pct": 100.0 * wins / size,
            "win_pct_favourite": 100.0 * per_group(d[d["expected"] > 0.5], "won", "mean"),
            "win_pct_underdog": 100.0 * per_group(d[d["expected"] < 0.5], "won", "mean"),
            "wins_above_expected": per_group(expects, "won", "sum") - per_group(expects, "win_expect", "sum"),
            "upsets": total("upset"), "bad_losses": total("bad_loss"),
            "last10_win_pct": 100.0 * per_group(g.tail(10), "won", "mean"),
            "current_streak": current, "longest_win_streak": longest,
            "net_gain": per_group(d.assign(gain=d["gain"].fillna(0.0)), "gain", "sum"),
            "avg_gain": per_group(d, "gain", "mean"),
            "total_performance": per_group(d.dropna(subset=["performance"]), "performance", "sum"),
            "avg_performance": per_group(d, "performance", "mean"),
            "perf_rating": own + x_all, "perf_offset": x_all, "form_offset": x_form,
            "form_rating": per_group(last, "own_rating", "mean") + x_form,
            # the player version doubles the team's offset, so over a few matches it runs off the scale
            "player_perf_rating": np.where(size >= PLAYER_PERF_MIN_MATCHES, own + 2.0 * x_all, np.nan),
            "team_perf_rating": (own + partner) / 2.0 + x_all,
            "consistency": np.where(np.bincount(level["_g"], minlength=n) >= CONSISTENCY_MIN_MATCHES,
                                    per_group(level, "_x", "median"), np.nan),
            "sets_won": total("sets_won"), "sets_lost": total("sets_lost"),
            "games_won": games_won, "games_lost": games_lost,
            "games_won_pct": 100.0 * games_won / (games_won + games_lost),
            "avg_game_diff": per_group(d, "game_diff", "mean"),
            "three_set_matches": total("three_setter"),
            "three_set_win_pct": 100.0 * per_group(d[d["three_setter"].astype(bool)], "won", "mean"),
            "tiebreaks_won": total("tiebreaks_won"), "tiebreaks_lost": total("tiebreaks_lost"),
            "stb_won": total("super_tiebreak_won"), "stb_lost": total("super_tiebreak_lost"),
            "comebacks": total("lost_first_set_but_won"),
            "bagels_for": total("bagels_for"), "bagels_against": total("bagels_against"),
            "avg_opp_avg": per_group(d, "opp_avg", "mean"), "avg_partner_rating": per_group(d, "partner_rating", "mean"),
            "avg_team_avg": per_group(d, "team_avg", "mean"), "avg_expected": per_group(d, "expected", "mean"),
            "avg_rating_diff": per_group(d, "rating_diff", "mean"),
            "first_played": g["date"].min().to_numpy(), "last_played": g["date"].max().to_numpy(),
            "days_played": g["date"].nunique().to_numpy(), "partners_n": g["partner_id"].nunique().to_numpy(),
            "opponents_n": opponents.groupby("_g")["id"].nunique().to_numpy(),
        }
    return pd.DataFrame(out, index=pd.Index(keys, name=by))


def current_rating(header, header_seen_at, last_after, last_played) -> tuple[float | None, object]:
    """(the player's current rating, the date it is from) out of what is known.

    The rating in the page header is the freshest number when the page was saved after the player's
    last match in the database. When a newer match arrived through someone else's page, the header
    is stale and the rating after that match is used. Either can be missing (None / NaN).
    """
    header, last_after = _num(header), _num(last_after)
    seen = None if header_seen_at is None or pd.isna(header_seen_at) else pd.Timestamp(header_seen_at)
    last = None if last_played is None or pd.isna(last_played) else pd.Timestamp(last_played)
    if header is not None and (last_after is None or seen is None or last is None
                               or seen.normalize() >= last.normalize()):
        return header, (seen.normalize() if seen is not None else last)
    return last_after, last


def leaderboard(raw: pd.DataFrame, players: pd.DataFrame, c: rating.GenderC = 0.0,
                formula_from: str | None = DEFAULT_FORMULA_FROM,
                orders: dict[int, dict[int, int]] | None = None,
                annotations: pd.DataFrame | None = None, min_matches: int = 1,
                seasons: pd.DataFrame | None = None, win_k: float = rating.WIN_CHANCE_K,
                wins_above: str = WINS_ABOVE_DEFAULT, only: set[int] | None = None,
                finish: bool = True) -> pd.DataFrame:
    """One row per player who played at least `min_matches` matches in `raw`, every stat in
    `LEADERBOARD_COLUMNS`. All players are worked out in one pass over one long table (`match_tables`,
    `summaries`); a caller that hides small players anyway passes the cutoff and they are left out of it.

    Each player's stats come from the same rows the other pages use (`player_table`, matches
    marked 'exclude' left out), so a number here equals that player's number on those pages.
    `rating_now` is the latest page header's rating when this player's page was imported, otherwise
    the rating after their last match, like the Dashboard. Sorted strongest (lowest) rating first;
    players without a rating come last.

    How complete a row is: `history` is 'full' when the player's own page was imported (they have a
    row in `seasons`, db.load_player_seasons_df) and 'partial' otherwise: then the row only covers
    their matches against or with imported players, a biased sample. `coverage` is the share of the
    matches the page headers count that is in the database (walkovers included on both sides); it is
    empty for a partial history, where the total is not known. `rating_date` is the day `rating_now`
    is from.

    A row depends on that player alone, so rows can be computed in parts and put together: `finish=False`
    leaves out the last step (`finish_leaderboard`: namesakes, order), to be done on the whole.
    """
    cols = ["player_id", *LEADERBOARD_COLUMNS]
    if raw.empty:
        return pd.DataFrame(columns=cols)
    slots = ("t1p1", "t1p2", "t2p1", "t2p2")
    played = raw[~raw["walkover"].astype(bool)]
    counts = pd.concat([played[f"{s}_id"] for s in slots]).value_counts()
    wanted = {int(p) for p, n in counts.items() if n >= min_matches and (only is None or p in only)}
    t = match_tables(played, c=c, formula_from=formula_from, orders=orders, annotations=annotations,
                     drop_excluded=True, win_k=win_k, wins_above=wins_above, only=wanted)
    if t.empty:
        return pd.DataFrame(columns=cols)
    info = players.set_index("player_id").to_dict("index") if len(players) else {}
    header_total = seasons.groupby("player_id")["n_matches"].sum(min_count=1).to_dict() \
        if seasons is not None and len(seasons) else {}
    stored_total = pd.concat([raw[f"{s}_id"] for s in slots]).value_counts().to_dict()    # walkovers included
    numbers = summaries(t)
    rows = []
    for pid, last_after, last_played in zip(numbers.index, numbers["rating_after"], numbers["last_played"]):
        pid = int(pid)
        p = info.get(pid, {})
        now, as_of = current_rating(p.get("current_rating"), p.get("header_seen_at"), last_after, last_played)
        total = _num(header_total.get(pid))
        rows.append({
            "player_id": pid, "player": p.get("name") or "?", "member_no": p.get("member_no"),
            "gender": p.get("gender"), "level": _num(p.get("level")),
            "history": "full" if pid in header_total else "partial",
            "coverage": min(1.0, stored_total.get(pid, 0) / total) if total else np.nan,
            "rating_now": now if now is not None else np.nan, "rating_date": as_of,
        })
    out = pd.concat([pd.DataFrame(rows), numbers.reset_index(drop=True)], axis=1)[cols]
    return finish_leaderboard(out) if finish else out


def finish_leaderboard(out: pd.DataFrame) -> pd.DataFrame:
    """Leaderboard rows (computed in one go or in parts) as the page shows them: two players with the same
    name get their member number, as the player pickers do; strongest rating first."""
    out = out.copy()
    dup = out["player"].duplicated(keep=False) & out["member_no"].notna()
    out.loc[dup, "player"] = out.loc[dup, "player"] + " (" + out.loc[dup, "member_no"].astype(str) + ")"
    return out.sort_values(["rating_now", "matches"], ascending=[True, False], na_position="last").reset_index(drop=True)


STALE_RATING_DAYS = 60      # a rating older than this is shown greyed on the leaderboard


def stale_ratings(board: pd.DataFrame, today=None, days: int = STALE_RATING_DAYS) -> pd.Series:
    """True for the rows whose `rating_date` is more than `days` before `today` (default: now)."""
    today = pd.Timestamp(today) if today is not None else pd.Timestamp.now().normalize()
    return (today - pd.to_datetime(board["rating_date"])).dt.days > days


# Stats tile -> (leaderboard column, True when a higher value is better). The values are the
# leaderboard's own (gains are positive for an improvement there, whatever sign the UI shows).
STAT_RANK_COLUMNS = {
    "Latest rating": ("rating_now", False), "Win %": ("win_pct", True),
    "Win % as favourite": ("win_pct_favourite", True), "Win % as underdog": ("win_pct_underdog", True),
    "Wins above expected": ("wins_above_expected", True), "Upsets": ("upsets", True),
    "Bad losses": ("bad_losses", False), "Games": ("games_won_pct", True), "Comebacks": ("comebacks", True),
    "Net change": ("net_gain", True), "Avg change per match": ("avg_gain", True),
    "Performance rating": ("perf_rating", False), "Consistency": ("consistency", False), "Matches": ("matches", True),
    "Days played": ("days_played", True), "Different partners": ("partners_n", True),
    "Different opponents": ("opponents_n", True),
}


def ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def stat_ranks(board: pd.DataFrame, player_id: int) -> dict[str, tuple[int, int, str]]:
    """{Stats tile: (the player's rank on it, players ranked, leaderboard column)} among the rows of
    `board` (an already filtered leaderboard); empty when the player is not in it. Equal values
    share a rank, a missing value has none."""
    if board.empty or player_id not in set(board["player_id"]):
        return {}
    out = {}
    for stat, (col, higher) in STAT_RANK_COLUMNS.items():
        values = pd.to_numeric(board[col], errors="coerce")
        mine = values[board["player_id"] == player_id].iloc[0]
        if pd.isna(mine):
            continue
        ranks = values.rank(method="min", ascending=not higher)
        out[stat] = (int(ranks[board["player_id"] == player_id].iloc[0]), int(values.notna().sum()), col)
    return out


def filter_leaderboard(board: pd.DataFrame, min_matches: int | None = LEADERBOARD_MIN_MATCHES,
                       min_rating: float | None = None, full_only: bool = False,
                       only: set[int] | None = None, gender: str | None = None,
                       played_since=None) -> pd.DataFrame:
    """The players with at least `min_matches` matches and, when `min_rating` is given, a current
    rating of at least that (a higher number is weaker, so this keeps that weak or weaker).
    Players without a known rating drop out when there is a rating cutoff. `full_only` keeps only
    the players whose own page was imported (see `leaderboard`)."""
    out = board[board["matches"] >= (min_matches or 0)]
    if full_only:
        out = out[out["history"] == "full"]
    if only is not None:        # a group of players (Scouting)
        out = out[out["player_id"].isin(only)]
    if gender in ("M", "F"):
        out = out[out["gender"] == gender]
    if played_since:            # only players with a match on or after this day
        out = out[pd.to_datetime(out["last_played"]) >= pd.Timestamp(played_since)]
    if min_rating is not None:
        out = out[out["rating_now"] >= min_rating - 1e-9]       # NaN compares False: no rating, dropped
    return out.reset_index(drop=True)


# ------------------------------------------------------------------ pairs, head-to-head and records of everybody
#
# These work on the long table of `match_tables` (kit: `Ctx.tables()`): one row per match and player.

PAIR_MIN_MATCHES = 5        # default: pairs with fewer matches together are hidden
PAIR_COLUMNS = ["pair_name", "pair_rating", "team_perf_rating", "perf_offset", "matches", "wins", "losses", "win_pct",
                "net_gain", "games_won_pct", "wins_above_expected", "last10_win_pct", "current_streak",
                "longest_win_streak", "avg_opp_avg", "last_played"]
PAIR_LOWER_FIRST = {"pair_name", "pair_rating", "team_perf_rating", "perf_offset", "losses", "net_gain", "avg_opp_avg"}


def _per_pair(t: pd.DataFrame) -> pd.DataFrame:
    """One row per match and pair (the partner with the lower id stands for the two), with `_pair` as
    (id, id). A match that either of them left out ("exclude") is not in the long table twice: left out."""
    both = set(zip(t["match_id"], t["player_id"]))
    d = t[(t["player_id"] < t["partner_id"]).to_numpy()
          & np.fromiter(((m, p) in both for m, p in zip(t["match_id"], t["partner_id"])), bool, len(t))]
    return d.assign(_pair=list(zip(d["player_id"], d["partner_id"])))


def pair_leaderboard(t: pd.DataFrame, names: dict[int, str], min_matches: int = PAIR_MIN_MATCHES,
                     only: set[int] | None = None, gender: str | None = None, genders: dict | None = None,
                     played_since=None) -> pd.DataFrame:
    """One row per pair with at least `min_matches` matches together: `p1_id` / `p2_id` / `p1` / `p2` and the
    numbers of `summaries` over the matches they played as partners (PAIR_COLUMNS; `pair_rating` is for
    the caller to fill in). `net_gain` is what each of them won, `perf_offset` how far from their ratings
    they played together. only: both have to be in it; gender: "M", "F" or "X" (one of each)."""
    cols = ["p1_id", "p2_id", "p1", "p2", *PAIR_COLUMNS]
    d = _per_pair(t) if len(t) else t
    if len(d):
        n = d.groupby(["player_id", "partner_id"])["match_id"].transform("size")
        d = d[n >= max(1, min_matches)]
    if only is not None and len(d):
        d = d[d["player_id"].isin(only) & d["partner_id"].isin(only)]
    if gender and len(d):
        sexes = [{(genders or {}).get(a), (genders or {}).get(b)} for a, b in zip(d["player_id"], d["partner_id"])]
        want = {"M": {"M"}, "F": {"F"}, "X": {"M", "F"}}[gender]
        d = d[[s == want for s in sexes]]
    if not len(d):
        return pd.DataFrame(columns=cols)
    d = d.assign(_order=np.arange(len(d))).sort_values(["player_id", "partner_id", "_order"])
    out = summaries(d, "_pair").reset_index()
    out["p1_id"], out["p2_id"] = [p[0] for p in out["_pair"]], [p[1] for p in out["_pair"]]
    # the names of a pair in alphabetical order
    flip = [names.get(a, "?").lower() > names.get(b, "?").lower() for a, b in zip(out["p1_id"], out["p2_id"])]
    out.loc[flip, ["p1_id", "p2_id"]] = out.loc[flip, ["p2_id", "p1_id"]].to_numpy()
    out["p1"], out["p2"] = out["p1_id"].map(names).fillna("?"), out["p2_id"].map(names).fillna("?")
    out["pair_name"], out["pair_rating"] = out["p1"] + " / " + out["p2"], np.nan
    if played_since:
        out = out[pd.to_datetime(out["last_played"]) >= pd.Timestamp(played_since)]
    return out[cols].sort_values(["team_perf_rating", "matches"], ascending=[True, False]).reset_index(drop=True)


MATRIX_SIZES = (8, 12, 16, 24)


def matrix_players(t: pd.DataFrame, candidates: set[int], n: int, together: bool = False) -> list[int]:
    """The `n` of `candidates` who met each other most (as opponents, or as partners), for the matrix:
    a player who met none of the others has nothing to show in it."""
    d = t[t["player_id"].isin(candidates)]
    others = ["partner_id"] if together else ["opp1_id", "opp2_id"]
    met = sum(d[col].isin(candidates).to_numpy().astype(int) for col in others) if len(d) else np.array([], int)
    count = pd.Series(met, index=d["player_id"].to_numpy()).groupby(level=0).sum()
    count = count[count > 0]
    order = sorted(count.index, key=lambda p: (-count[p], p))
    return [int(p) for p in order[:n]]


def head_to_head_matrix(t: pd.DataFrame, ids: list[int], together: bool = False) -> dict[tuple[int, int], tuple[int, int]]:
    """{(a, b): (wins, losses) of a} in the matches of a against b, or with b as partner (`together`)."""
    d, want = t[t["player_id"].isin(ids)], set(ids)
    out: dict[tuple[int, int], tuple[int, int]] = {}
    for col in (["partner_id"] if together else ["opp1_id", "opp2_id"]):
        for a, b, won in zip(d["player_id"], d[col], d["won"]):
            if b in want:
                w, l = out.get((int(a), int(b)), (0, 0))
                out[(int(a), int(b))] = (w + 1, l) if won else (w, l + 1)
    return out


RECORDS_TOP = 5
RECORD_WIN_PCT_MATCHES = 20     # the best win % of everybody needs this many matches


def everyones_records(t: pd.DataFrame, names: dict[int, str], top: int = RECORDS_TOP) -> list[dict]:
    """The records of a whole group of players: [{"section", "record", "unit", "rows"}], each with its best
    `top` rows {"players": [(id, name), ...], "value", "tone", "detail", "match_id", "player_id"} (the last
    two for a record set in one match). `t`: the long table, already cut to the players and seasons asked for."""
    out: list[dict] = []
    if t.empty:
        return out

    def add(section: str, record: str, unit: str | None, rows: list[dict]) -> None:
        if rows:
            out.append({"section": section, "record": record, "unit": unit, "rows": rows})

    def row(ids, value: str, detail: str, tone=None, match_id=None) -> dict:
        ids = [int(i) for i in ids]
        return {"players": [(i, names.get(i, "?")) for i in ids], "value": value, "tone": tone, "detail": detail,
                "match_id": None if match_id is None else int(match_id), "player_id": ids[0]}

    # ---- set in one match: each match once per team (also when only one of the two is in `t`)
    m = t.assign(_a=np.minimum(t["player_id"], t["partner_id"]), _b=np.maximum(t["player_id"], t["partner_id"]))
    m = m.drop_duplicates(["match_id", "_a", "_b"])

    def best(d: pd.DataFrame, col: str, ascending: bool, text, tone=lambda r: None) -> list[dict]:
        d = d.dropna(subset=[col]).sort_values([col, "date", "match_id"], ascending=[ascending, True, True]).head(top)
        return [row((r["player_id"], r["partner_id"]), text(r), f"{r['date']:%d-%m-%Y} · {r['sets']} vs {r['opponents']}",
                    tone(r), r["match_id"]) for r in d.to_dict("records")]

    wins = m[m["won"]]
    add("In one match", "Biggest upsets", "expected score before the match",
        best(wins, "expected", True, lambda r: f"{r['expected']:.0%}"))
    add("In one match", "Strongest teams beaten", "opponents' average rating",
        best(wins, "opp_avg", True, lambda r: f"{r['opp_avg']:.4f}"))
    add("In one match", "Biggest improvements", "rating change",
        best(m, "gain", False, lambda r: change_text(r["gain"]), lambda r: change_tone(r["gain"])))
    add("In one match", "Longest matches", "games won and lost, the winners first",
        best(wins.assign(_n=wins["games_won"] + wins["games_lost"]), "_n", False,
             lambda r: f"{r['games_won']}-{r['games_lost']}"))

    # ---- over all matches of a player
    s = summaries(t)

    def leaders(d: pd.DataFrame, col: str, text, detail, ascending=False, tone=lambda r: None) -> list[dict]:
        d = d.dropna(subset=[col]).assign(_id=lambda x: x.index)
        d = d.sort_values([col, "matches", "_id"], ascending=[ascending, False, True]).head(top)
        return [row([pid], text(r), detail(r), tone(r)) for pid, r in zip(d.index, d.to_dict("records"))]

    of = lambda r: f"{r['wins']}-{r['losses']} in {r['matches']} matches"      # noqa: E731
    at = t.dropna(subset=["rating_after"])
    peak = at.loc[at.groupby("player_id")["rating_after"].idxmin()].set_index("player_id") if len(at) else at
    add("Over all matches", "Highest peaks", "best rating after a match", leaders(
        s, "rating_best", lambda r: f"{r['rating_best']:.4f}",
        lambda r: f"{peak.at[r['_id'], 'date']:%d-%m-%Y} · {of(r)}", ascending=True))
    add("Over all matches", "Most rating won", "net change", leaders(
        s, "net_gain", lambda r: change_text(r["net_gain"]), of, tone=lambda r: change_tone(r["net_gain"])))
    streak = []
    for r in leaders(s[s["longest_win_streak"] > 1], "longest_win_streak", lambda r: str(r["longest_win_streak"]), of):
        run = streaks(t[t["player_id"] == r["player_id"]])
        streak.append({**r, "detail": f"{run['longest_from']:%d-%m-%Y} to {run['longest_to']:%d-%m-%Y}"})
    add("Over all matches", "Longest win streaks", "matches in a row", streak)
    add("Over all matches", "Best win %", f"from {RECORD_WIN_PCT_MATCHES} matches", leaders(
        s[s["matches"] >= RECORD_WIN_PCT_MATCHES], "win_pct", lambda r: f"{r['win_pct']:.0f}%", of))
    add("Over all matches", "Most wins above expected", None, leaders(
        s, "wins_above_expected", lambda r: f"{r['wins_above_expected']:+.1f}", of))
    add("Over all matches", "Most upsets", "wins as the underdog", leaders(
        s[s["upsets"] > 0], "upsets", lambda r: str(r["upsets"]), of))

    add("Activity", "Most matches", None, leaders(
        s, "matches", lambda r: str(r["matches"]), lambda r: f"{r['wins']}-{r['losses']} · {r['days_played']} days played"))
    days = t.groupby(["player_id", t["date"].dt.normalize()]).agg(n=("match_id", "size"), w=("won", "sum")).reset_index()
    days = days.sort_values(["n", "w", "date"], ascending=[False, False, True]).head(top)
    add("Activity", "Most matches in one day", None, [
        row([r.player_id], str(r.n), f"{r.date:%d-%m-%Y} · {int(r.w)}-{int(r.n - r.w)}") for r in days.itertuples()])
    add("Activity", "Most different partners", None, leaders(
        s, "partners_n", lambda r: str(r["partners_n"]), lambda r: f"in {r['matches']} matches"))
    pairs = m.groupby(["_a", "_b"]).agg(n=("match_id", "size"), w=("won", "sum")).reset_index()
    pairs = pairs.sort_values(["n", "w", "_a"], ascending=[False, False, True]).head(top)
    add("Activity", "Most matches as a pair", None, [
        row([a, b], str(n), f"{int(w)}-{int(n - w)} together")
        for a, b, n, w in pairs[["_a", "_b", "n", "w"]].itertuples(index=False, name=None)])
    rivals = pd.concat([t[["player_id", "match_id", "won", col]].set_axis(["a", "match_id", "won", "b"], axis=1)
                        for col in ("opp1_id", "opp2_id")])
    rivals = rivals.assign(_x=np.minimum(rivals["a"], rivals["b"]), _y=np.maximum(rivals["a"], rivals["b"]))
    first = rivals.assign(_w=(rivals["won"] == (rivals["a"] == rivals["_x"]))).drop_duplicates(["match_id", "_x", "_y"])
    rivals = first.groupby(["_x", "_y"]).agg(n=("match_id", "size"), w=("_w", "sum")).reset_index()
    rivals = rivals.sort_values(["n", "_x", "_y"], ascending=[False, True, True]).head(top)
    add("Activity", "Biggest rivals", "matches against each other", [
        row([x, y], str(n), f"{names.get(x, '?')} won {int(w)}, {names.get(y, '?')} won {int(n - w)}")
        for x, y, n, w in rivals[["_x", "_y", "n", "w"]].itertuples(index=False, name=None)])
    return out


# ------------------------------------------------------------------ what's new: what the last import brought

NEWS_SESSION_HOURS = 6          # imports closer together than this are one ("my page, then the others")
NEWS_RECORD_MATCHES = 10        # a record is only news on top of at least this many matches
NEWS_MOVERS = 8


def latest_news(raw: pd.DataFrame, after=None) -> dict | None:
    """The matches of the last import that brought any: {"first", "last" (its moments, UTC), "ids"}. None as
    long as nothing was imported since the app writes this down (`matches.news_at`), or nothing after the
    moment `after` (what was seen before)."""
    if raw.empty or "news_at" not in raw:
        return None
    at = pd.to_datetime(raw["news_at"])
    if after is not None:
        at = at.where(at > pd.Timestamp(after))
    moments = sorted(at.dropna().unique(), reverse=True)
    if not moments:
        return None
    first = last = pd.Timestamp(moments[0])
    for m in moments[1:]:
        if first - pd.Timestamp(m) > pd.Timedelta(hours=NEWS_SESSION_HOURS):
            break
        first = pd.Timestamp(m)
    return {"first": first, "last": last, "ids": set(raw.loc[at >= first, "match_id"].astype(int))}


def old_news(raw: pd.DataFrame, imports: pd.DataFrame, orders: dict, found: dict) -> set[int]:
    """Of the matches of `latest_news`: the ones that say nothing new about how players moved. Those are on the
    pages of players imported for the first time only, and were played before the import before this one: their
    history came in now, but it happened long ago. (A match of someone imported before is news at any age.)"""
    if imports is None or imports.empty:
        return set()
    at = pd.to_datetime(imports["imported_at"])
    if not (at < found["first"]).any():
        return set()            # the first import of all
    since = at[at < found["first"]].max().normalize()
    first = at.groupby(imports["owner_player_id"]).min()
    new = {int(p) for p in first.index[first >= found["first"]]}
    listed, elsewhere = set(), set()
    for pid, matches in (orders or {}).items():
        (listed if pid in new else elsewhere).update(matches)
    before = set(raw.loc[pd.to_datetime(raw["date"]) < since, "match_id"].astype(int))
    return (set(found["ids"]) & listed & before) - elsewhere


def _last_rating(t: pd.DataFrame) -> float | None:
    after = t["rating_after"].dropna()
    return float(after.iloc[-1]) if len(after) else None


def my_news(t: pd.DataFrame, ids: set[int]) -> dict:
    """What the matches `ids` did to the player of the match table `t`: "matches" (theirs among them),
    "before" / "after" (the rating after the last match without and with them) and "records" (`records`
    set or beaten in them, each with "was", the old value)."""
    new = t["match_id"].isin(ids)
    old = t[~new]
    out = {"matches": t[new], "before": _last_rating(old), "after": _last_rating(t), "records": []}
    if len(old) >= NEWS_RECORD_MATCHES and new.any():
        # without the new matches; the order of the others stays what it is
        was = {r["record"]: r for r in records(old)}
        for r in records(t):
            if r["good"] is not True:
                continue
            before = was.get(r["record"])
            beaten = r["match_id"] in ids if r["match_id"] is not None else before is None or before["value"] != r["value"]
            if beaten:
                out["records"].append({**r, "was": before["value"] if before else None})
    return out


def players_news(t: pd.DataFrame, ids: set[int], mine: set[int], me: int | None,
                 min_matches: int = LEADERBOARD_MIN_MATCHES) -> dict:
    """What the matches `ids` did to my players (`mine`), from everybody's long table `t` (`match_tables`), by the
    rating after each one's last match without and with them:
    movers: [player_id, before, after, change (of the rating number: negative = better), matches (new)], the
    biggest change first; place / place_before / n: my place among my players with at least `min_matches`
    matches; passed / passed_by: the ids of those I passed and who passed me."""
    d = t[t["player_id"].isin(set(mine) | ({me} if me is not None else set()))].dropna(subset=["rating_after"])
    new = d["match_id"].isin(ids)
    last = pd.DataFrame({"before": d[~new].groupby("player_id")["rating_after"].last(),
                         "after": d.groupby("player_id")["rating_after"].last(),
                         "matches": new.groupby(d["player_id"]).sum()}).dropna(subset=["before", "after"])
    last["change"] = last["after"] - last["before"]
    moved = last[(last["matches"] > 0) & (last["change"].abs() >= 0.00005) & (last.index != me)]
    movers = moved.reindex(moved["change"].abs().sort_values(ascending=False).index)
    out = {"movers": movers.reset_index()[["player_id", "before", "after", "change", "matches"]].astype(
        {"matches": int}), "place": None, "place_before": None, "n": 0, "passed": [], "passed_by": []}
    counts = t[t["player_id"].isin(last.index)].groupby("player_id").size()
    board = last[last.index.map(counts) >= min_matches]
    if me is None or me not in last.index or me not in board.index:
        return out
    mine_before, mine_after = board.at[me, "before"], board.at[me, "after"]
    others = board.drop(index=me)
    out["n"] = len(board)
    out["place_before"] = 1 + int((others["before"] < mine_before).sum())
    out["place"] = 1 + int((others["after"] < mine_after).sum())
    near = others.reindex((others["after"] - mine_after).abs().sort_values(kind="mergesort").index)
    out["passed"] = [int(p) for p in near.index[(near["before"] < mine_before) & (near["after"] > mine_after)]]
    out["passed_by"] = [int(p) for p in near.index[(near["before"] > mine_before) & (near["after"] < mine_after)]]
    return out


# ------------------------------------------------------------------ season review

SEASON_HIGHLIGHTS = ("Best win (strongest opponents beaten)", "Biggest upset", "Biggest single improvement",
                     "Longest win streak", "Peak rating")
SEASON_PARTNER_MATCHES = 3      # a "best partner" of a season needs this many matches together


def review_seasons(t: pd.DataFrame) -> tuple[list[str], str]:
    """(the seasons of a match table, newest first; the one to open with): the newest season, or the one
    before while the newest has fewer than DASHBOARD_MIN_SEASON_MATCHES matches."""
    seasons = sorted(t["season"].unique(), key=lambda s: season_start_year(s) or 0, reverse=True)
    enough = [s for s in seasons if int((t["season"] == s).sum()) >= DASHBOARD_MIN_SEASON_MATCHES]
    return seasons, (enough or seasons)[0]


def season_review(t: pd.DataFrame, season: str) -> dict:
    """One season of a player's match table `t` (all seasons), next to the one they played before it:
    matches / before (the two parts of `t`; `before` None without an earlier season) and `before_season`,
    rating_from / rating_to, tiles ([{"label", "value", "sub", "tone"}], the sub line with the earlier
    season's value), highlights (rows of `records`), best_partner / most_with / nemesis / favourite /
    most_faced (rows of `partner_stats` / `opponent_stats`, None when nobody qualifies)."""
    year = season_start_year(season) or 0
    now = t[t["season"] == season]
    earlier = [s for s in t["season"].unique() if (season_start_year(s) or 0) < year]
    before_season = max(earlier, key=lambda s: season_start_year(s) or 0) if earlier else None
    before = t[t["season"] == before_season] if before_season else None
    own, after = now["own_rating"].dropna(), now["rating_after"].dropna()
    start, end = (float(own.iloc[0]) if len(own) else None), (float(after.iloc[-1]) if len(after) else None)

    def pct(d):
        return f"{100 * d['won'].mean():.0f}%"

    def tile(label, value, of_before=None, sub=None, tone=None):
        was = f"season before: {of_before(before)}" if before is not None and of_before is not None else None
        return {"label": label, "value": value, "sub": " · ".join(x for x in (sub, was) if x) or None, "tone": tone}

    net = float(now["gain"].sum())
    tiles = [
        tile("Record", wl(now), lambda d: f"{wl(d)} ({pct(d)})", f"{pct(now)} won"),
        tile("Rating", "–" if start is None or end is None else f"{start:.2f} → {end:.2f}", None,
             f"{change_text(net)} from the matches", change_tone(net)),      # (it can also move between matches)
        tile("Best rating", f"{after.min():.4f}" if len(after) else "–",
             lambda d: f"{d['rating_after'].min():.4f}" if d["rating_after"].notna().any() else "–",
             f"after {now.loc[after.idxmin(), 'date']:%d-%m-%Y}" if len(after) else None),
        tile("Performance rating", perf_text(period_performance(now)), lambda d: perf_text(period_performance(d)))]
    above = wins_above_expected(now)
    if pd.notna(above):
        tiles.append(tile("Wins above expected", f"{above:+.1f}",
                          lambda d: "–" if pd.isna(wins_above_expected(d)) else f"{wins_above_expected(d):+.1f}"))
    tiles += [
        tile("Upsets", str(int(now["upset"].sum())), lambda d: str(int(d["upset"].sum())),
             f"and {int(now['bad_loss'].sum())} losses as the favourite"),
        tile("Days played", str(now["date"].dt.normalize().nunique()),
             lambda d: str(d["date"].dt.normalize().nunique()), f"{now['event'].nunique()} events"),
        tile("Different partners", str(now["partner_id"].nunique()), lambda d: str(d["partner_id"].nunique()),
             f"{pd.concat([now['opp1_id'], now['opp2_id']]).nunique()} different opponents")]

    recs = {r["record"]: r for r in records(now)}
    partners, opponents = partner_stats(now), opponent_stats(now)
    good = partners[(partners["matches"] >= SEASON_PARTNER_MATCHES) & (partners["avg_performance"] > 0)]
    nemesis, favourite = nemesis_and_favourite(opponents)
    return {
        "season": season, "before_season": before_season, "matches": now, "before": before,
        "rating_from": start, "rating_to": end, "tiles": tiles,
        "highlights": [recs[k] for k in SEASON_HIGHLIGHTS if k in recs],
        "most_with": partners.iloc[0] if len(partners) else None,
        "best_partner": good.sort_values("avg_performance", ascending=False).iloc[0] if len(good) else None,
        "nemesis": nemesis, "favourite": favourite,
        "most_faced": opponents.iloc[0] if len(opponents) and opponents["matches"].iloc[0] > 1 else None}


# ------------------------------------------------------------------ groups and scouting

def match_names(text: str, labels: dict[int, str]) -> tuple[list[int], list[str]]:
    """(ids of the players named in a pasted list, the names that are not in the database).

    For pasting a tournament's player list: one name per line, or names separated by ' / ', commas,
    semicolons or tabs. Text in brackets (a club, a rating) is ignored, and so are capitals. With two
    players of one name the first in `labels` wins (the one with the most matches)."""
    import re
    by_name: dict[str, int] = {}
    for pid, label in labels.items():
        by_name.setdefault(re.sub(r"\s*\(.*?\)\s*$", "", label).strip().lower(), pid)
    found, unknown = [], []
    for part in re.split(r"[\n\t;,]|\s/\s", text or ""):
        name = re.sub(r"\(.*?\)|\[.*?\]", "", part).strip(" .:-\u2013")
        name = re.sub(r"^\d+[.)]?\s+", "", name)       # "1. Jan Jansen"
        name = re.sub(r"\s+", " ", name)
        if len(name) < 3 or name.replace(" ", "").isdigit():
            continue
        pid = by_name.get(name.lower())
        if pid is None:
            if name not in unknown:
                unknown.append(name)
        elif pid not in found:
            found.append(pid)
    return found, unknown


def group_pairs(raw: pd.DataFrame, member_ids) -> pd.DataFrame:
    """The pairs among `member_ids` who have played together in the database: who to expect across
    the net. One row per pair: both ids and names, matches together and the date of the last one."""
    cols = ["p1_id", "p2_id", "p1", "p2", "matches", "last_played"]
    members = set(int(m) for m in member_ids)
    if raw.empty or len(members) < 2:
        return pd.DataFrame(columns=cols)
    seen: dict[tuple[int, int], dict] = {}
    for r in raw[~raw["walkover"].astype(bool)].to_dict("records"):
        for a, b in (("t1p1", "t1p2"), ("t2p1", "t2p2")):
            ia, ib = int(r[f"{a}_id"]), int(r[f"{b}_id"])
            if ia in members and ib in members:
                key = (min(ia, ib), max(ia, ib))
                names = (r[f"{a}_name"], r[f"{b}_name"]) if ia < ib else (r[f"{b}_name"], r[f"{a}_name"])
                row = seen.setdefault(key, {"p1_id": key[0], "p2_id": key[1], "p1": names[0], "p2": names[1],
                                            "matches": 0, "last_played": pd.Timestamp(r["date"])})
                row["matches"] += 1
                row["last_played"] = max(row["last_played"], pd.Timestamp(r["date"]))
    out = pd.DataFrame(list(seen.values()), columns=cols)
    return out.sort_values(["matches", "last_played"], ascending=[False, False]).reset_index(drop=True)


def _name_key(name) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip().lower()


_ROSTER_SLOTS = ("t1p1_id", "t1p2_id", "t2p1_id", "t2p2_id")


def _iso_day(value) -> str:
    try:
        return pd.Timestamp(value).date().isoformat()
    except (TypeError, ValueError):
        return ""


class _SharedMatches:
    """Finds a registered player in the stored matches through what they played (a roster row's `played`,
    read on MijnKNLTB): a stored match on the same day with their partner and opponents in it has them in
    the remaining place, under whatever name the database knows them by."""

    def __init__(self, players: pd.DataFrame, raw: pd.DataFrame | None):
        self.name: dict[int, str] = {}
        self.member: dict[int, str] = {}
        if players is not None and len(players):
            numbers = players["member_no"] if "member_no" in players else [None] * len(players)
            for pid, name, no in zip(players["player_id"], players["name"], numbers):
                self.name[int(pid)] = _name_key(name)
                if isinstance(no, str) and no:
                    self.member[int(pid)] = no
        self.by_day: dict[str, list[list[int | None]]] = {}
        if raw is not None and len(raw):
            for r in raw[["date", *_ROSTER_SLOTS]].itertuples(index=False):
                ids = [int(x) if pd.notna(x) else None for x in r[1:]]
                self.by_day.setdefault(_iso_day(r[0]), []).append(ids)

    def votes(self, row: dict) -> dict[int, int]:
        """{player id: weight}: 2 for every stored match where partner and both opponents fit, 1 where two
        of the three do. Member numbers count only when the player's own is known (the H2H link lists all
        four numbers, in no reliable order)."""
        own = row.get("member_no") or None
        out: dict[int, int] = {}
        for m in row.get("played") or ():
            partner = {_name_key(n) for n in m.get("p") or ()}
            opps = {_name_key(n) for n in m.get("o") or ()}
            others = set(m.get("m") or ()) - {own} if own else set()

            def fits(pid, names) -> bool:
                return pid is not None and (self.name.get(pid) in names or self.member.get(pid) in others)

            for ids in self.by_day.get(m.get("d") or "", ()):
                for team, other in ((ids[:2], ids[2:]), (ids[2:], ids[:2])):
                    for i in (0, 1):
                        cand, mate = team[i], team[1 - i]
                        if cand is None or self.name.get(cand) in partner | opps or self.member.get(cand) in others:
                            continue            # that is somebody else of this match
                        if own and self.member.get(cand) not in (None, own):
                            continue            # another member number: another person
                        hits = int(fits(mate, partner)) + sum(fits(o, opps) for o in other)
                        if hits >= 2:
                            out[cand] = out.get(cand, 0) + (2 if hits == 3 else 1)
        return out


def _clear_winner(votes: dict[int, int]) -> int | None:
    """The player with the most votes, if that is at least one full match and nobody else has as many."""
    if not votes:
        return None
    ranked = sorted(votes.items(), key=lambda kv: -kv[1])
    if ranked[0][1] < 2 or (len(ranked) > 1 and ranked[1][1] == ranked[0][1]):
        return None
    return ranked[0][0]


def match_roster(roster: list[dict], players: pd.DataFrame, counts: pd.Series | None = None,
                 ratings: pd.Series | None = None, raw: pd.DataFrame | None = None) -> list[int | None]:
    """The player id for every roster row (a registered player of a tournament category), or None when
    the database does not have them.

    A row the browser script read on MijnKNLTB (`profile_guid`, `member_no`, `played`) is found first by
    that profile or member number, then through a stored match they played (`_SharedMatches`, with `raw`):
    that also finds them under another spelling of their name and tells namesakes apart. Otherwise the
    match is on the name (capitals and spaces ignored). With several players of one name: the one whose
    rating (`ratings`: player id -> rating now) is closest to the rating on the page, else the one with
    the most matches (`counts`)."""
    by_name: dict[str, list[int]] = {}
    by_guid: dict[str, int] = {}
    by_member: dict[str, int] = {}
    if players is not None and len(players):
        for pid, name in zip(players["player_id"], players["name"]):
            by_name.setdefault(_name_key(name), []).append(int(pid))
        for col, index in (("profile_guid", by_guid), ("member_no", by_member)):
            if col in players:
                for pid, v in zip(players["player_id"], players[col]):
                    if isinstance(v, str) and v:
                        index[v.lower()] = int(pid)
    shared = _SharedMatches(players, raw) if raw is not None and len(raw) else None
    n = (lambda pid: int(counts.get(pid, 0))) if counts is not None else (lambda pid: 0)
    out = []
    for row in roster:
        pid = by_guid.get((row.get("profile_guid") or "").lower()) or by_member.get((row.get("member_no") or "").lower())
        if pid is None and shared is not None and row.get("played"):
            pid = _clear_winner(shared.votes(row))
        if pid is None:
            cands = by_name.get(_name_key(row.get("name")), [])
            if len(cands) > 1:
                listed = row.get("rating")

                def off(pid: int) -> float:
                    r = ratings.get(pid) if ratings is not None and listed is not None else None
                    return abs(r - listed) if r is not None and pd.notna(r) else float("inf")
                cands = sorted(cands, key=lambda pid: (off(pid), -n(pid), pid))
            pid = cands[0] if cands else None
        out.append(pid)
    return out


def roster_bridges(roster: list[dict], ids: list[int | None], players: pd.DataFrame) -> list[dict]:
    """For the group run on profiel.knltb.nl: the stored players with a link who played a registered
    player that has no link yet (in what the browser script read on MijnKNLTB), so that the script reads
    those first, from the newest match down to the day they met, and finds the link there.

    Each: {"id": profile id, "name", "dates": the days they met, newest first, "for": the names the script
    looks for (the database's name when the player is stored, else the one on the list)}, the ones that
    can find the most players first, then the most recent."""
    info = players.set_index("player_id").to_dict("index") if players is not None and len(players) else {}
    link = {pid: p.get("profile_id") for pid, p in info.items() if isinstance(p.get("profile_id"), str) and p.get("profile_id")}
    by_name: dict[str, list[int]] = {}
    by_member: dict[str, int] = {}
    for pid, p in info.items():
        by_name.setdefault(_name_key(p.get("name")), []).append(int(pid))
        if isinstance(p.get("member_no"), str) and p.get("member_no"):
            by_member[p["member_no"]] = int(pid)
    bridges: dict[int, dict] = {}
    for row, pid in zip(roster, ids):
        if pid is not None and pid in link:
            continue
        who = (info.get(pid, {}).get("name") if pid is not None else None) or row.get("name")
        own = row.get("member_no") or None
        for m in row.get("played") or ():
            found = {q for n in [*(m.get("p") or ()), *(m.get("o") or ())] for q in by_name.get(_name_key(n), ())}
            if own:
                found |= {by_member[no] for no in set(m.get("m") or ()) - {own} if no in by_member}
            for q in found:
                if q == pid or q not in link:
                    continue
                b = bridges.setdefault(q, {"id": link[q], "name": info[q].get("name") or "?", "dates": set(), "for": []})
                if m.get("d"):
                    b["dates"].add(m["d"])
                if who and who not in b["for"]:
                    b["for"].append(who)
    out = [{**b, "dates": sorted(b["dates"], reverse=True)} for b in bridges.values() if b["dates"]]
    return sorted(out, key=lambda b: (-len(b["for"]), [-int(x.replace("-", "")) for x in b["dates"][:1]], b["name"]))


ROSTER_STATES = ("not in database", "no own page", "out of date", "imported")


def roster_table(roster: list[dict], ids: list[int | None], roster_at, known: pd.DataFrame | None,
                 fresh: pd.DataFrame | None, counts: pd.Series | None = None,
                 profiles: dict | None = None) -> pd.DataFrame:
    """A tournament category's registered players, one row each, with what the database has on them.

    roster / ids: the roster rows and their player ids (`match_roster`); roster_at: when the category
    page was imported; known: leaderboard rows of those players (rating_now, rating_date); fresh:
    `import_freshness`; counts: matches per player id; profiles: {player id: profile id on
    profiel.knltb.nl}, known for everyone who appeared on an imported match history, own page or not.

    state:  "not in database" (import a page on which they appear), "no own page" (only known
            through other players' pages), "out of date" (their own page is imported, but newer
            matches of theirs arrived through someone else's page since) or "imported".
    rating_use: the rating to calculate with: the one on the page, unless the database has a rating
            from a match on or after the day the page was imported.
    page_url: their match history when the database knows their profile, else their page inside the
            tournament (from there their profile is one click). Links to open by hand only.
    """
    cols = ["team", "slot", "seed", "status", "player", "player_id", "club", "rating_listed", "rating_now",
            "rating_date", "rating_use", "matches", "state", "imported_at", "last_match", "newer_elsewhere",
            "page_url"]
    known_by = known.set_index("player_id").to_dict("index") if known is not None and len(known) else {}
    own: dict[int, dict] = {}
    if fresh is not None and len(fresh):
        for pid, g in fresh.groupby("player_id"):
            own[int(pid)] = {"imported_at": g["imported_at"].max(), "last_match": g["last_match"].max(),
                             "newer_elsewhere": int(g["newer_elsewhere"].sum()),
                             "page_url": next((u for u in g["page_url"] if isinstance(u, str) and u), None)}
    cut = pd.Timestamp(roster_at).normalize() if roster_at is not None and pd.notna(roster_at) else None
    rows = []
    for r, pid in zip(roster, ids):
        k, o = known_by.get(pid, {}), own.get(pid)
        now, when = k.get("rating_now"), k.get("rating_date")
        now = float(now) if now is not None and pd.notna(now) else None
        listed = r.get("rating")
        newer_in_db = now is not None and (cut is None or (when is not None and pd.notna(when)
                                                           and pd.Timestamp(when) >= cut))
        state = ("not in database" if pid is None else "no own page" if o is None
                 else "out of date" if o["newer_elsewhere"] > 0 else "imported")
        rows.append({
            "team": r.get("team"), "slot": r.get("slot"), "seed": r.get("seed"), "status": r.get("status"),
            "player": r.get("name"), "player_id": pid, "club": r.get("club"), "rating_listed": listed,
            "rating_now": now, "rating_date": when if now is not None else pd.NaT,
            "rating_use": now if newer_in_db or listed is None else listed,
            "matches": int(counts.get(pid, 0)) if counts is not None and pid is not None else 0,
            "state": state, "imported_at": o["imported_at"] if o else pd.NaT,
            "last_match": o["last_match"] if o else pd.NaT,
            "newer_elsewhere": o["newer_elsewhere"] if o else None,
            "page_url": ((o or {}).get("page_url") or rating_page_url((profiles or {}).get(pid)) or r.get("url")),
        })
    return pd.DataFrame(rows, columns=cols)


def roster_summary(table: pd.DataFrame) -> str:
    """'34 players in 17 teams · 9 pages imported (2 out of date) · 11 known through others · 14 not in
    the database'."""
    n = table["state"].value_counts()
    own = int(n.get("imported", 0) + n.get("out of date", 0))
    parts = [f"{len(table)} players in {table['team'].nunique()} teams",
             f"{own} page{'s' if own != 1 else ''} imported"
             + (f" ({int(n['out of date'])} out of date)" if n.get("out of date") else "")]
    if n.get("no own page"):
        parts.append(f"{int(n['no own page'])} known through other pages")
    if n.get("not in database"):
        parts.append(f"{int(n['not in database'])} not in the database")
    return " · ".join(parts)


def roster_teams(table: pd.DataFrame) -> list[dict]:
    """The registered pairs of `roster_table`, in the order of the page: {"team", "seed", "players":
    [{"name", "player_id", "rating"}, ...]} with `rating_use` as the rating."""
    teams = []
    for team, g in table.sort_values(["team", "slot"]).groupby("team", sort=True):
        seed = g["seed"].dropna()
        teams.append({"team": int(team), "seed": int(seed.iloc[0]) if len(seed) else None, "players": [
            {"name": r.player, "player_id": int(r.player_id) if pd.notna(r.player_id) else None,
             "rating": float(r.rating_use) if pd.notna(r.rating_use) else None} for r in g.itertuples()]})
    return teams


TYPICAL_SETS = [(6, 4), (6, 4)]     # the "normal" result used for 'what a win / a loss would do'


def pair_outlook(my_team, opponents, genders=None, c: rating.GenderC = 0.0,
                 win_k: float = rating.WIN_CHANCE_K) -> dict:
    """What a match of `my_team` (two ratings) against `opponents` looks like before it is played:
    the opponents' average, my expected score and win chance, and my rating gain (positive =
    improvement) after a normal win (6-4 6-4) and after a normal loss (4-6 4-6)."""
    counts = rating.women_counts(genders)
    use_c = c if counts else 0.0
    win = rating.predict(my_team, opponents, TYPICAL_SETS, genders, use_c, winner="a")
    loss = rating.predict(my_team, opponents, [(b, a) for a, b in TYPICAL_SETS], genders, use_c, winner="b")
    return {"opp_avg": win.avg_b, "expected": win.expected_a,
            "win_chance": rating.win_chance(win.avg_b - win.avg_a, win_k),
            "gain_if_won": win.gain_a + 0.0, "gain_if_lost": loss.gain_a + 0.0}


def form_win_chance(my_team, opponents, genders=None, c: rating.GenderC = 0.0,
                    win_k: float = rating.WIN_CHANCE_K) -> float | None:
    """The win chance with every player's form rating in place of their rating. my_team / opponents: two
    (rating, form rating or None) each. A player with too few rated matches for a form rating counts with
    their rating; None when that goes for both opponents (then it would say nothing about them)."""
    known = lambda v: v is not None and pd.notna(v)      # noqa: E731
    if not any(known(form) for _, form in opponents):
        return None
    use = [[form if known(form) else r for r, form in team] for team in (my_team, opponents)]
    return pair_outlook(use[0], use[1], genders, c, win_k)["win_chance"]


def _pool_order(teams: list[int], beat: set[tuple[int, int]]) -> list[list[int]]:
    """The standings of a group as blocks: best first, teams that cannot be told apart share a block. Most
    wins first; equal on wins: the wins in the matches between them (so for two teams, who won)."""
    wins = {t: sum((t, o) in beat for o in teams if o != t) for t in teams}
    levels = sorted(set(wins.values()), reverse=True)
    if len(levels) == 1:
        return [list(teams)]
    return [b for n in levels for b in _pool_order([t for t in teams if wins[t] == n], beat)]


POOL_MAX_OPEN = 12          # up to this many open matches every outcome is gone through, above it a sample
POOL_SAMPLES = 4000


def pool_forecast(n: int, won: dict[tuple[int, int], int], chance: dict[tuple[int, int], float]) -> list[dict] | None:
    """Each of `n` teams' chance to win its group and to end in the first two: [{"first", "top2"}, ...].

    won: {(i, j): the winner} of the matches played; chance: {(i, j): the chance that i beats j} of the others
    (i < j in both). Every way the open matches can end counts by its probability. Teams that stay equal (a
    circle of three) share their places equally: the sets and games that would decide it are not predicted.
    None when a match has neither (a team without a rating)."""
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    open_ = [p for p in pairs if p not in won]
    if any(chance.get(p) is None for p in open_):
        return None
    done = {(w, i + j - w) for (i, j), w in won.items()}
    if len(open_) <= POOL_MAX_OPEN:
        runs = itertools.product((True, False), repeat=len(open_))
    else:
        rng = np.random.default_rng(1)
        runs = rng.random((POOL_SAMPLES, len(open_))) < [chance[p] for p in open_]
    out = [{"first": 0.0, "top2": 0.0} for _ in range(n)]
    for run in runs:
        weight, beat = 1.0 if len(open_) <= POOL_MAX_OPEN else 1.0 / POOL_SAMPLES, set(done)
        for (i, j), first_wins in zip(open_, run):
            if len(open_) <= POOL_MAX_OPEN:
                weight *= chance[(i, j)] if first_wins else 1 - chance[(i, j)]
            beat.add((i, j) if first_wins else (j, i))
        place = 0
        for block in _pool_order(list(range(n)), beat):
            for t in block:
                out[t]["first"] += weight * max(0, min(1 - place, len(block))) / len(block)
                out[t]["top2"] += weight * max(0, min(2 - place, len(block))) / len(block)
            place += len(block)
    return out


def pool_view(draw: dict, players: dict[str, dict], chance) -> dict:
    """A stored group (`parser.DrawPage.to_json`) with everybody's chances.

    players: {player key: {"name", "player_id", "rating"}} of the registered players; chance(team a, team b)
    -> (win chance of a, the same on form or None), each team a list of two such players.
    Returns {"teams": [{"players", "won", "lost", "first", "top2", "first_form"}, ...] best chance first,
    "matches": [{"a", "b" (places in teams), "at", "round" (None in groups read before it was
    kept), "winner", "sets", "chance", "form"}, ...] every pair once, by time (without one: by round), "complete"}. When all matches are played the order is the one on the page (MijnKNLTB's standings,
    which also know the sets and games), with a chance of 1 or 0."""
    teams = [[players.get(p["key"]) or {"name": p["name"], "player_id": None, "rating": None} for p in t]
             for t in draw["teams"]]
    n = len(teams)
    listed = {(min(m["a"], m["b"]), max(m["a"], m["b"])): m for m in draw["matches"]}
    matches, won, on_rating, on_form = [], {}, {}, {}
    for i, j in itertools.combinations(range(n), 2):
        m = listed.get((i, j), {"a": i, "b": j, "at": None, "winner": None, "sets": []})
        sets = [tuple(s) if m["a"] == i else tuple(s)[::-1] for s in m["sets"]]
        winner = None if m["winner"] is None else (m["a"], m["b"])[m["winner"] - 1]
        p = f = None
        if winner is not None:
            won[(i, j)] = winner
        elif all(len(t) == 2 and all(x["rating"] is not None for x in t) for t in (teams[i], teams[j])):
            p, f = chance(teams[i], teams[j])
        on_rating[(i, j)], on_form[(i, j)] = p, p if f is None else f
        matches.append({"a": i, "b": j, "at": m["at"], "round": m.get("round"), "winner": winner, "sets": sets,
                        "chance": p, "form": f})
    complete = len(won) == len(matches)
    if complete:
        first = form = [{"first": float(i == 0), "top2": float(i < 2)} for i in range(n)]
    else:
        first, form = pool_forecast(n, won, on_rating), pool_forecast(n, won, on_form)
    if all(m["form"] is None for m in matches if m["winner"] is None):
        form = None
    out = [{"players": t, "won": sum(w == i for w in won.values()),
            "lost": sum(i in pair and w != i for pair, w in won.items()),
            "first": first[i]["first"] if first else None, "top2": first[i]["top2"] if first else None,
            "first_form": form[i]["first"] if form else None} for i, t in enumerate(teams)]
    order = sorted(range(n), key=lambda i: -(out[i]["top2"] + 2 * out[i]["first"])) if first and not complete else range(n)
    place = {i: k for k, i in enumerate(order)}
    for m in matches:
        m["a"], m["b"] = place[m["a"]], place[m["b"]]
        m["winner"] = None if m["winner"] is None else place[m["winner"]]
    return {"teams": [out[i] for i in order], "complete": complete,
            "matches": sorted(matches, key=lambda m: (m["at"] is None, m["at"] or "", m["round"] or 99, m["a"], m["b"]))}


def _side_matches(tables: dict[int, pd.DataFrame]) -> pd.DataFrame:
    """The matches of a pair's two players ({player id: their match table}), each match once, without the
    ones in which they faced each other. `who_ids`: which of the two played in it."""
    ids = list(tables)
    parts = []
    for pid, t in tables.items():
        rivals = [i for i in ids if i != pid]
        t = t[~(t["opp1_id"].isin(rivals) | t["opp2_id"].isin(rivals))]
        parts.append(t.assign(who_ids=[(pid, int(m)) if m in rivals else (pid,) for m in t["partner_id"]]))
    parts = [t for t in parts if len(t)]
    if not parts:
        return next(iter(tables.values())).iloc[0:0].assign(who_ids=[]) if tables else pd.DataFrame()
    return pd.concat(parts, ignore_index=True).drop_duplicates("match_id").reset_index(drop=True)


def team_report(ours: dict[int, pd.DataFrame], theirs: dict[int, pd.DataFrame]) -> dict:
    """What the database knows of a pair of opponents. ours / theirs: {player id: match table} of me and my
    partner, and of the opponents who are in the database (one or two).

    together: their matches as a pair; pair_offset: how far from their ratings they played in those (negative =
    better, None under FORM_MIN_MATCHES rated ones); meetings: the matches of me or my partner against either of
    them, from our side (`who_ids`: which of us played, `both`: against the two of them as a pair); common:
    opponents both sides have faced, with the record of each side (`us`, `them`) and the games won."""
    ids = list(theirs)
    first = theirs[ids[0]] if ids else pd.DataFrame()
    together = first[first["partner_id"] == ids[1]] if len(ids) == 2 else first.iloc[0:0]
    rated = together.dropna(subset=["score_s", "team_avg", "opp_avg"]) if len(together) else together
    offset = (rating.period_performance_offset(list(rated["team_avg"]), list(rated["opp_avg"]), list(rated["score_s"]))
              if len(rated) >= FORM_MIN_MATCHES else None)
    us, them = _side_matches(ours), _side_matches(theirs)
    meetings = us[us["opp1_id"].isin(ids) | us["opp2_id"].isin(ids)] if len(us) else us
    if len(meetings):
        meetings = meetings.assign(both=(meetings["opp1_id"].isin(ids) & meetings["opp2_id"].isin(ids)))
    rows = []
    if len(us) and len(them):
        a, b = (opponent_stats(t).set_index("opp_id") for t in (us, them))
        for oid in (set(a.index) & set(b.index)) - set(ours) - set(theirs):
            x, y = a.loc[oid], b.loc[oid]
            rows.append({"opp_id": int(oid), "opponent": x["opponent"],
                         "us": f"{int(x['wins'])}-{int(x['losses'])}", "us_games": x["games_won_pct"],
                         "them": f"{int(y['wins'])}-{int(y['losses'])}", "them_games": y["games_won_pct"],
                         "_n": min(x["matches"], y["matches"]), "_all": x["matches"] + y["matches"]})
    common = pd.DataFrame(rows, columns=["opp_id", "opponent", "us", "us_games", "them", "them_games", "_n", "_all"])
    common = common.sort_values(["_n", "_all", "opponent"], ascending=[False, False, True]).drop(
        columns=["_n", "_all"]).reset_index(drop=True)
    return {"together": together, "pair_offset": offset, "meetings": meetings, "common": common}


def head_to_head_records(my_table: pd.DataFrame, player_ids) -> pd.DataFrame:
    """Per player: my record against them ('2-1') and with them as partner, from my match table."""
    rows = []
    for pid in player_ids:
        against, together = head_to_head(my_table, pid)
        rows.append({"player_id": int(pid), "vs_me": wl(against) if len(against) else None,
                     "with_me": wl(together) if len(together) else None})
    return pd.DataFrame(rows, columns=["player_id", "vs_me", "with_me"])


# ------------------------------------------------------------------ imported pages

HISTORY_PAGE_URL = "https://profiel.knltb.nl/profiel/{id}/wedstrijdgeschiedenis?sport=Padel"
OWN_HISTORY_URL = "https://profiel.knltb.nl/wedstrijdgeschiedenis?sport=Padel"
OWN_DASHBOARD_URL = "https://profiel.knltb.nl/dashboard"


def rating_page_url(profile_id, me: bool = False) -> str | None:
    """The player's match history page on profiel.knltb.nl: by their profile id, or your own (your own
    page shows no profile id for you). None when neither: the old Rating tab on MijnKNLTB has no
    ratings any more, and without the profile id there is no address to link to."""
    if isinstance(profile_id, str) and profile_id:
        return HISTORY_PAGE_URL.format(id=profile_id)
    return OWN_HISTORY_URL if me else None


def import_freshness(seasons: pd.DataFrame, imports: pd.DataFrame, raw: pd.DataFrame, orders: dict,
                     players: pd.DataFrame, me_id=None) -> pd.DataFrame:
    """One row per imported player and season, oldest import first: when the page was imported, the
    player's last match on it, and how many newer matches of theirs arrived through other players'
    pages since (`newer_elsewhere` > 0 = the page is out of date). `page_url` is the player's match
    history on profiel.knltb.nl (`rating_page_url`; `me_id`: yours), for opening by hand; the app itself
    never contacts that site.
    """
    cols = ["player_id", "player", "season", "imported_at", "last_match", "n_matches", "end_rating",
            "level", "next_level", "newer_elsewhere", "newest_match", "page_url"]
    if seasons is None or seasons.empty:
        return pd.DataFrame(columns=cols)
    info = players.set_index("player_id").to_dict("index") if len(players) else {}
    last_import = {}
    if imports is not None and len(imports):
        last_import = imports.groupby(["owner_player_id", "season"])["imported_at"].max().to_dict()
    played = raw[~raw["walkover"].astype(bool)] if len(raw) else raw
    slots = ("t1p1", "t1p2", "t2p1", "t2p2")
    rows = []
    for r in seasons.itertuples():
        mine = played[(played[[f"{s}_id" for s in slots]] == r.player_id).any(axis=1)] if len(played) else played
        listed = set((orders or {}).get(r.player_id, {}))
        on_page = mine[(mine["season"] == r.season) & mine["match_id"].isin(listed)]
        last = pd.Timestamp(on_page["date"].max()) if len(on_page) else pd.NaT
        latest_season = _season_order_key(r.season) == max(
            (_season_order_key(s) for s in seasons.loc[seasons["player_id"] == r.player_id, "season"]), default=0)
        newer = mine[~mine["match_id"].isin(listed)]
        if pd.notna(last):
            newer = newer[pd.to_datetime(newer["date"]) > last]
        p = info.get(r.player_id, {})
        rows.append({
            "player_id": r.player_id, "player": p.get("name") or "?", "season": r.season,
            "imported_at": last_import.get((r.player_id, r.season), pd.NaT), "last_match": last,
            "n_matches": r.n_matches, "end_rating": r.end_rating, "level": r.level, "next_level": r.next_level,
            # only the newest imported season of a player can be "behind"
            "newer_elsewhere": int(len(newer)) if latest_season else 0,
            "newest_match": pd.Timestamp(newer["date"].max()) if latest_season and len(newer) else pd.NaT,
            "page_url": rating_page_url(p.get("profile_id"), me_id is not None and r.player_id == me_id),
        })
    out = pd.DataFrame(rows, columns=cols)
    return out.sort_values(["imported_at", "player"], na_position="first").reset_index(drop=True)


# ------------------------------------------------------------------ collecting many players at once

COLLECT_SEASON_SLACK = 3    # a stored season this many matches short of its header still counts as whole


def collect_entries(player_ids, seasons: pd.DataFrame, imports: pd.DataFrame, raw: pd.DataFrame, orders: dict,
                    players: pd.DataFrame, me_id=None, days: int = 0, today=None) -> list[dict]:
    """What the browser script needs to know about each of these players to read only what can be new
    (`padel/browser/save_history.js`, "More players"). Per player:

    - "id": their profile id on profiel.knltb.nl, "" for you (your own page has no id in its address),
      None when no link to their profile is known;
    - "last": the date of the newest match on their own imported pages (None: never imported);
    - "seasons": {season: "done" | "part"} of their imported seasons ("part": clearly fewer matches
      stored than the page's header counted, so it has to be read whole again), "newest": the newest
      of those. The script reads the newest one from the top down to `last`, skips older whole ones
      and reads every other season in full;
    - "imported_at": their latest import, "recent": that was less than `days` days before `today`;
    - "mine": in how many of your matches they played, with or against you.

    You first, then the players you meet most."""
    today = pd.Timestamp(today if today is not None else pd.Timestamp.now()).normalize()
    info = players.set_index("player_id").to_dict("index") if len(players) else {}
    slots = [f"{s}_id" for s in ("t1p1", "t1p2", "t2p1", "t2p2")]
    mine: dict[int, int] = {}
    if me_id is not None and len(raw):
        played = raw[~raw["walkover"].astype(bool)]
        with_me = played[(played[slots] == me_id).any(axis=1)]
        mine = pd.concat([with_me[s] for s in slots]).value_counts().to_dict()
    last_import = {}
    if imports is not None and len(imports):
        last_import = imports.dropna(subset=["owner_player_id"]).groupby("owner_player_id")["imported_at"].max().to_dict()
    by_player = {pid: g for pid, g in seasons.groupby("player_id")} if seasons is not None and len(seasons) else {}
    out = []
    for pid in dict.fromkeys(int(p) for p in player_ids):
        p = info.get(pid)
        if p is None:
            continue
        listed = set((orders or {}).get(pid, {}))
        own = raw[raw["match_id"].isin(listed)] if len(raw) and listed else raw.iloc[0:0]
        states = {}
        for r in (by_player[pid].itertuples() if pid in by_player else ()):
            have = int((own["season"] == r.season).sum())
            short = have < int(r.n_matches) - COLLECT_SEASON_SLACK if pd.notna(r.n_matches) else not have
            states[r.season] = "part" if short else "done"
        imported_at = last_import.get(pid)
        profile = p.get("profile_id")
        is_me = me_id is not None and pid == me_id
        out.append({
            "player_id": pid, "name": p.get("name") or "?",
            "id": "" if is_me else (profile if isinstance(profile, str) and profile else None),
            "last": pd.Timestamp(own["date"].max()).date().isoformat() if len(own) else None,
            "seasons": states,
            "newest": max(states, key=_season_order_key) if states else None,
            "imported_at": imported_at if pd.notna(imported_at) else None,
            "recent": bool(states) and pd.notna(imported_at)
            and (today - pd.Timestamp(imported_at).normalize()).days < int(days),
            "mine": int(mine.get(pid, 0)), "me": is_me,
        })
    return sorted(out, key=lambda e: (not e["me"], -e["mine"], e["name"].lower()))


_JOB_FIELDS = ("id", "name", "last", "seasons", "newest")


def _job_player(e: dict) -> dict:
    return {k: e[k] for k in _JOB_FIELDS}


def update_job(entries: list[dict], mine=None) -> dict:
    """The job "look for new matches of my players": the players with an own imported page and a known
    link, without the ones imported in the last days and, given `mine` (`my_players`), without the ones
    outside it. "skipped": {"recent", "no_link", "not_mine"} counts, for the page that hands the job over."""
    imported = [e for e in entries if e["seasons"]]
    own = [e for e in imported if mine is None or e["player_id"] in mine]
    todo = [e for e in own if not e["recent"] and e["id"] is not None]
    return {"mode": "update", "label": "Update my players", "players": [_job_player(e) for e in todo],
            "recent": [], "find": [], "via": [],
            "skipped": {"recent": sum(1 for e in own if e["recent"]),
                        "no_link": sum(1 for e in own if not e["recent"] and e["id"] is None),
                        "not_mine": len(imported) - len(own)}}


def group_job(name: str, entries: list[dict], unknown_names: list[str], via: list[dict] | None = None) -> dict:
    """The job "collect this group": its players with a known link (not the ones imported in the last
    days: "recent", read only when the script is stuck with players it cannot find), and "find": the
    players without a known link, by name. The script finds their link when they turn up as partner or
    opponent on a page it reads. "via" (`roster_bridges`): players who met someone in "find", read just
    far enough to find them, before the wider search."""
    linked = [e for e in entries if e["id"] is not None]
    find = [{**_job_player(e), "id": None} for e in entries if e["id"] is None]
    seen = {_name_key(e["name"]) for e in entries}
    find += [{"id": None, "name": n, "last": None, "seasons": {}, "newest": None}
             for n in dict.fromkeys(unknown_names) if _name_key(n) not in seen]
    wanted = {_name_key(f["name"]) for f in find}
    via = [{**b, "for": [n for n in b["for"] if _name_key(n) in wanted]} for b in (via or [])]
    via = [b for b in via if b["for"]]
    return {"mode": "group", "label": name, "players": [_job_player(e) for e in linked if not e["recent"]],
            "recent": [_job_player(e) for e in linked if e["recent"]], "find": find, "via": via,
            "skipped": {"recent": sum(1 for e in linked if e["recent"]), "no_link": len(find),
                        "via": len({_name_key(n) for b in via for n in b["for"]})}}


EMPTY_HISTORY_DAYS = 30     # a player whose match history was empty is offered again after this many days
STORED_BRIDGES = 3          # at most this many players are read to find the link of one other


def never_imported(seasons: pd.DataFrame, mine, me_id=None) -> set[int]:
    """My players (`mine`, without me) whose own match history was never imported."""
    have = {int(p) for p in seasons["player_id"]} if seasons is not None and len(seasons) else set()
    return {int(p) for p in mine} - have - ({int(me_id)} if me_id is not None else set())


def stored_bridges(wanted: list[int], raw: pd.DataFrame, players: pd.DataFrame, me_id=None) -> tuple[list[dict], set[int]]:
    """(bridges, found): who to read to find the profile link of the players `wanted`, from the stored matches.
    The bridges have the shape of `roster_bridges`: for each wanted player the (at most STORED_BRIDGES) players
    with a link who played with or against them last, with the day they last met. Never you: your own page has no
    profile id. "found": the wanted players this can bring, also the ones who only played someone who is found
    this way (that player is then read in full, and their pages show the link)."""
    info = players.set_index("player_id").to_dict("index") if len(players) else {}
    link = {int(pid): p["profile_id"] for pid, p in info.items()
            if isinstance(p.get("profile_id"), str) and p["profile_id"] and pid != me_id}
    want = {int(p) for p in wanted}
    met: dict[int, dict[int, str]] = {p: {} for p in want}     # wanted player -> {who they played: the last day}
    if want and len(raw):
        played = raw[~raw["walkover"].astype(bool)]
        slots = [f"{s}_id" for s in ("t1p1", "t1p2", "t2p1", "t2p2")]
        for day, *four in played.loc[played[slots].isin(want).any(axis=1), ["date", *slots]].itertuples(index=False, name=None):
            day = pd.Timestamp(day).date().isoformat()
            for p in want.intersection(four):
                for q in four:
                    if q != p and q != me_id:
                        met[p][q] = max(met[p].get(q, ""), day)
    bridges: dict[int, dict] = {}
    found = set()
    for p in wanted:
        direct = sorted((q for q in met[p] if q in link), key=lambda q: (met[p][q], -q), reverse=True)
        for q in direct[:STORED_BRIDGES]:
            b = bridges.setdefault(q, {"id": link[q], "name": info[q].get("name") or "?", "dates": set(), "for": []})
            b["dates"].add(met[p][q])
            b["for"].append(info[p].get("name") or "?")
            found.add(p)
    while more := {p for p in want - found if found.intersection(met[p])}:
        found |= more
    out = [{**b, "dates": sorted(b["dates"], reverse=True)} for b in bridges.values()]
    return sorted(out, key=lambda b: -len(b["for"])), found


def new_players_job(entries: list[dict], starred, raw: pd.DataFrame, players: pd.DataFrame, me_id=None,
                    only_starred: bool = False, min_met: int = 1, empty: dict | None = None, today=None) -> dict:
    """The job "read my players who were never imported" (`never_imported`), every season in full: the starred ones
    first, then the ones you met most, so that a run stopped halfway brought the most useful part.
    `only_starred`: the starred ones alone; `min_met`: the others only when you met them this often; `empty`:
    {player id: day} of the players read before who had no matches (`db.get_empty_histories`), left out for
    EMPTY_HISTORY_DAYS. Players without a known link are in "find" when the stored matches say on whose page
    to look ("via"); the others cannot be read: in "find" they would start the script's long wider search.
    "skipped": {"no_link" (all without a link), "via" (of them, looked for), "empty", "few"} counts, and "starred":
    how many of the players to read are starred."""
    today = pd.Timestamp(today if today is not None else pd.Timestamp.now()).date()
    starred = {int(p) for p in starred}
    blank = {p for p, day in (empty or {}).items() if (today - day).days < EMPTY_HISTORY_DAYS}
    never = [e for e in entries if not e["seasons"] and (e["player_id"] in starred or not only_starred)]
    never.sort(key=lambda e: (e["player_id"] not in starred, -e["mine"], e["name"].lower()))
    often = [e for e in never if e["player_id"] in starred or e["mine"] >= min_met]
    todo = [e for e in often if e["player_id"] not in blank]
    linked = [e for e in todo if e["id"] is not None]
    unlinked = [e for e in todo if e["id"] is None]
    via, found = stored_bridges([e["player_id"] for e in unlinked], raw, players, me_id)
    find = [e for e in unlinked if e["player_id"] in found]
    return {"mode": "new", "label": "Starred players" if only_starred else "Never imported",
            "players": [_job_player(e) for e in linked], "recent": [], "find": [_job_player(e) for e in find], "via": via,
            "starred": sum(1 for e in linked + find if e["player_id"] in starred),
            "skipped": {"no_link": len(unlinked), "via": len(find), "empty": len(often) - len(todo),
                        "few": len(never) - len(often)}}


def my_players(raw: pd.DataFrame, me_id, extra=()) -> set[int]:
    """The players you care about: everyone who played a match with you (partner or opponent), you, and
    the ones you added yourself (`extra`)."""
    out = {int(p) for p in extra}
    if me_id is None:
        return out
    out.add(int(me_id))
    if len(raw):
        slots = [f"{s}_id" for s in ("t1p1", "t1p2", "t2p1", "t2p2")]
        played = raw[~raw["walkover"].astype(bool)]
        with_me = played[(played[slots] == me_id).any(axis=1)]
        out |= {int(p) for p in pd.unique(with_me[slots].values.ravel()) if pd.notna(p)}
    return out


def stale_pages(fresh: pd.DataFrame) -> pd.DataFrame:
    """The rows of `import_freshness` whose page is out of date, the one that is furthest behind first."""
    stale = fresh[fresh["newer_elsewhere"] > 0]
    return stale.sort_values(["newer_elsewhere", "player"], ascending=[False, True]).reset_index(drop=True)


def _season_order_key(season) -> int:
    return season_start_year(season) or 0


# ------------------------------------------------------------------ win chance

def match_gaps(raw: pd.DataFrame, c: rating.GenderC = 0.0, formula_from: str | None = DEFAULT_FORMULA_FROM
               ) -> pd.DataFrame:
    """One row per rated match from the formula seasons, from the favourite's side: `d` (rating gap,
    gender bonus included, >= 0), `expected` (expected score), `score` (actual score S) and `won`."""
    rows = []
    for r in raw[~raw["walkover"].astype(bool)].to_dict("records") if len(raw) else []:
        ratings = [_num(r[f"{s}_rating"]) for s in ("t1p1", "t1p2", "t2p1", "t2p2")]
        if None in ratings or r["winner"] not in (1, 2) or not formula_applies(r["season"], formula_from):
            continue
        genders = ([r["t1p1_gender"], r["t1p2_gender"]], [r["t2p1_gender"], r["t2p2_gender"]])
        p = rating.predict(ratings[:2], ratings[2:], r["sets"], genders=genders, c=c,
                           winner="a" if r["winner"] == 1 else "b", reported_winner_change=_num(r.get("reported_change")),
                           retired=_flag(r.get("retired")))
        d, e, s, won = p.avg_b - p.avg_a, p.expected_a, p.score_a, r["winner"] == 1
        if d < 0:
            d, e, s, won = -d, 1 - e, 1 - s, not won
        rows.append({"d": d, "expected": e, "score": s, "won": won})
    return pd.DataFrame(rows, columns=["d", "expected", "score", "won"])


CALIBRATION_BINS = [0.5, 0.55, 0.6, 0.65, 0.7, 0.8, 1.0]


def win_chance_calibration(gaps: pd.DataFrame, win_k: float = rating.WIN_CHANCE_K) -> pd.DataFrame:
    """How the favourites did, per band of expected score: matches, the average expected score, the
    average actual score, the win chance the curve gives and the share actually won. The expected
    score should match the actual score (that is the rating formula); the win chance should match
    the share won."""
    cols = ["expected_band", "matches", "avg_expected", "avg_score", "avg_win_chance", "won_share"]
    if gaps.empty:
        return pd.DataFrame(columns=cols)
    g = gaps.copy()
    labels = [f"{int(a * 100)}–{int(b * 100)}%" for a, b in zip(CALIBRATION_BINS[:-1], CALIBRATION_BINS[1:])]
    g["expected_band"] = pd.cut(g["expected"], CALIBRATION_BINS, labels=labels, include_lowest=True)
    g["wc"] = [rating.win_chance(d, win_k) for d in g["d"]]
    out = g.groupby("expected_band", observed=True).agg(
        matches=("won", "size"), avg_expected=("expected", "mean"), avg_score=("score", "mean"),
        avg_win_chance=("wc", "mean"), won_share=("won", "mean")).reset_index()
    out["expected_band"] = out["expected_band"].astype(str)
    return out[cols]


# ------------------------------------------------------------------ levels

def estimate_level_boundaries(players: pd.DataFrame) -> pd.DataFrame:
    """Where the level boundaries probably lie, from the imported page headers.

    KNLTB publishes no thresholds, but every imported header says which level a player gets next
    year, next to their rating. Between two neighbouring levels the boundary lies between the
    weakest rating that still got the better level (`low`) and the strongest that got the worse one
    (`high`). One row per boundary: `level` (the better one), `low`, `high`, `estimate` (the middle)
    and how many players are on each side. The brackets narrow with every imported page. Caveat:
    the level was set on a reference date and these are ratings of today, so players who moved a
    lot since can make a bracket overlap (`low` > `high`); then only the middle is meaningful.
    """
    cols = ["level", "low", "high", "estimate", "n_better", "n_worse"]
    if players is None or players.empty:
        return pd.DataFrame(columns=cols)
    p = players.dropna(subset=["next_level", "current_rating"])
    rows = []
    for level in sorted(p["next_level"].unique()):
        better, worse = p[p["next_level"] == level], p[p["next_level"] == level + 1]
        if better.empty or worse.empty:
            continue
        low, high = float(better["current_rating"].max()), float(worse["current_rating"].min())
        rows.append({"level": int(level), "low": low, "high": high, "estimate": (low + high) / 2,
                     "n_better": len(better), "n_worse": len(worse)})
    return pd.DataFrame(rows, columns=cols)


def level_bounds(estimates: pd.DataFrame | None, entered: pd.DataFrame | None) -> pd.DataFrame:
    """The level boundaries to use: one row per boundary between `level` and `level + 1`.

    An entered boundary (Settings: year, level, max_rating = the weakest rating that still gets that
    level) replaces the estimate for that level; when a level is entered for several years the
    newest year counts. Columns: level, value, low, high, entered. For an estimate `value` is the
    middle of the bracket `low` .. `high`; for an entered boundary all three are the entered value.
    """
    rows = {}
    if estimates is not None:
        for e in estimates.itertuples():
            lo, hi = sorted((float(e.low), float(e.high)))
            rows[int(e.level)] = {"level": int(e.level), "value": float(e.estimate), "low": lo, "high": hi,
                                  "entered": False}
    if entered is not None and len(entered):
        b = entered.dropna(subset=["year", "level", "max_rating"]).sort_values("year")
        for r in b.itertuples():        # ascending year: the newest one wins
            v = float(r.max_rating)
            rows[int(r.level)] = {"level": int(r.level), "value": v, "low": v, "high": v, "entered": True}
    return pd.DataFrame([rows[k] for k in sorted(rows)], columns=["level", "value", "low", "high", "entered"])


def level_position(rating_now, level, bounds: pd.DataFrame) -> dict:
    """Where `rating_now` stands in `level` (see `level_bounds`): {"up": ..., "down": ...}.

    up:   towards the better level: {"level", "nearest", "farthest", "entered"}: rating points still to
          improve (equal for an entered boundary; negative = already past it)
    down: towards the worse level: the same keys, the rating points of margin left (negative = past it)
    Either is None when that boundary is not known.
    """
    out = {"up": None, "down": None}
    if rating_now is None or level is None or pd.isna(rating_now) or pd.isna(level) or bounds is None:
        return out
    level = int(level)
    by_level = {int(r.level): r for r in bounds.itertuples()}
    if level - 1 in by_level:
        r = by_level[level - 1]
        out["up"] = {"level": level - 1, "nearest": rating_now - r.high, "farthest": rating_now - r.low,
                     "entered": bool(r.entered)}
    if level in by_level:
        r = by_level[level]
        out["down"] = {"level": level + 1, "nearest": r.low - rating_now, "farthest": r.high - rating_now,
                       "entered": bool(r.entered)}
    return out


def level_position_text(pos: dict) -> str | None:
    """`level_position` in a few words: "0.1200 short of level 4 · 0.5876 clear of level 6"."""
    parts = []
    for side, ahead in (("up", "short of"), ("down", "clear of")):
        p = pos.get(side)
        if not p:
            continue
        if p["entered"]:
            d = p["nearest"]
            parts.append(f"{abs(d):.4f} {ahead if d > 0 else 'into'} level {p['level']}")
        elif p["farthest"] <= 0:
            parts.append(f"about {-p['farthest']:.2f} to {-p['nearest']:.2f} into level {p['level']}")
        elif p["nearest"] <= 0:
            parts.append(f"at the level {p['level']} boundary")
        else:
            parts.append(f"about {p['nearest']:.2f} to {p['farthest']:.2f} {ahead} level {p['level']}")
    return " · ".join(parts) or None
