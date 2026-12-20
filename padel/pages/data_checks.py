"""Data checks: formula mismatches, rating-chain breaks and the estimates of the gender constants."""
from __future__ import annotations

import pandas as pd
from nicegui import ui

from padel import db, metrics, rating
from padel import ui as kit
from padel.core import theme

# reported / predicted are the winners' gain, shown like every rating delta: as the change of the rating
# number (the number on the KNLTB page). The difference is an error, so it is signed but not coloured.
F4 = {"reported": "gain4", "predicted": "gain4", "difference": "+f4", "date": "date"}
CONSTANT_NAMES = {(1, 0): "c₁", (2, 0): "c₂", (2, 1): "c₃"}
FIT_MIN_MATCHES = 300       # the fitted win-chance slope is only offered from this many rated matches


def _women(counts: tuple[int, int] | None) -> str | None:
    return f"{counts[0]} v {counts[1]}" if counts else None


def formula_check(c: kit.Ctx) -> tuple[int, list[dict], list[dict]]:
    """Every rated match from the winners' side: (number checked, flagged rows, samples for estimating c).

    The samples are ALL checked matches, not only the flagged ones: which matches are flagged
    depends on the current constants, so an estimate from the flagged ones would change with them.
    `rating.estimate_c` picks the ones it needs (all four genders known, one pairing of women).
    """
    rows, samples, n_checked = [], [], 0
    for r in c.raw[~c.raw["walkover"]].to_dict("records"):
        if not metrics.formula_applies(r["season"], c.formula_from) or r["reported_change"] is None                 or pd.isna(r["reported_change"]):
            continue
        t1 = [r["t1p1_rating"], r["t1p2_rating"]]
        t2 = [r["t2p1_rating"], r["t2p2_rating"]]
        if any(x is None or pd.isna(x) for x in t1 + t2):
            continue
        # Unmarked genders come out of the loader as NaN; turn them into None.
        g = tuple([r[f"{s}_gender"] if kit.is_set(r[f"{s}_gender"]) else None for s in team]
                  for team in (("t1p1", "t1p2"), ("t2p1", "t2p2")))
        w = "a" if r["winner"] == 1 else "b"
        retired = metrics._flag(r.get("retired"))
        p = rating.predict(t1, t2, r["sets"], g, c.c, winner=w, reported_winner_change=r["reported_change"],
                           retired=retired)
        pred = p.change_a if w == "a" else p.change_b
        n_checked += 1
        row = {
            "date": r["date"], "team 1": f"{r['t1p1_name']} / {r['t1p2_name']}",
            "team 2": f"{r['t2p1_name']} / {r['t2p2_name']}",
            "score": " ".join(f"{a}-{b}" for a, b in r["sets"]), "winner": f"team {r['winner']}",
            "reported": -r["reported_change"], "predicted": -pred, "difference": pred - r["reported_change"],
            "genders": "".join(x or "?" for x in g[0]) + " v " + "".join(x or "?" for x in g[1]),
            "women": _women(rating.women_counts(g)),
            "rated as": " ".join(f"{a}-{b}" for a, b in p.sets_used) if p.retired else None,
        }
        samples.append({"team_a": t1, "team_b": t2, "sets": r["sets"], "genders": g, "winner": w,
                        "reported_winner_change": r["reported_change"], "retired": retired, "row": row})
        if rating.is_mismatch(r["reported_change"], pred):
            rows.append(row)
    return n_checked, rows, samples


def asymmetric_matches(samples: list[dict]) -> pd.DataFrame:
    """Matches with all four genders known and a different number of women per team, with the
    constant in play (1 v 0: c1, 2 v 0: c2, 2 v 1: c3) and the value that reproduces the match on
    its own (none when the reported change is 0: clamped, so it only bounds c)."""
    out = []
    for s in samples:
        counts = rating.women_counts(s["genders"])
        if not counts or counts[0] == counts[1]:
            continue
        pairing = (max(counts), min(counts))
        out.append(s["row"] | {"fits": not rating.is_mismatch(-s["row"]["reported"], -s["row"]["predicted"]),
                               "constant": CONSTANT_NAMES[pairing],
                               "fitting value": rating.estimate_c([s], pairing)[0]})
    cols = ["date", "women", "team 1", "team 2", "score", "rated as", "reported", "predicted", "fits", "constant",
            "fitting value"]
    return pd.DataFrame(out, columns=cols).sort_values("date", ascending=False) if out else pd.DataFrame(columns=cols)


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Data checks", active="checks"):
        if kit.no_data(c):
            return

        # ---- formula
        n_checked, rows, samples = formula_check(c)
        theme.heading("Predicted vs reported change")
        with theme.grid():
            theme.metric("Matches checked", n_checked, help=f"Rated matches from season {c.formula_from} onward.")
            theme.metric("Flagged 'check'", len(rows), help="|reported − predicted| > 0.0002")
        if rows:
            ui.label("Reported and predicted are the change of the winners' rating number, as on the KNLTB "
                     "page. A flagged match is usually one "
                     "where the teams have different numbers of women, or a data issue. Mark genders on the "
                     "Annotations page.").classes("ph-muted text-sm")
            kit.table(pd.DataFrame(rows), height=420, formats=F4)
        else:
            theme.note(f"The formula reproduces the reported change of all {n_checked} checked matches.", "ok")

        # ---- gender constants
        theme.heading("Gender constants",
                      "The team with more women gets a bonus on its average: c₁ / 2 for 1 v 0 women, c₂ for "
                      "2 v 0 and c₃ / 2 for 2 v 1. Each is estimated from its own matches: every rated match "
                      "with four known genders (flagged or not, so the estimate does not depend on the "
                      "current setting) is fitted on its own, and the estimate is the median of those "
                      "'Fits at' values, so one odd match does not move it.")
        estimates = {pairing: rating.estimate_c(samples, pairing) for pairing in rating.PAIRINGS}

        def use(i: int, value: float) -> None:
            with db.session_scope() as s:
                db.set_gender_constants(s, **{f"c{i + 1}": round(value, 3)})
            kit.refresh()
            ui.navigate.reload()

        with db.session_scope() as s:
            saved = db.gender_constants_set(s)
        with theme.grid():
            for i, pairing in enumerate(rating.PAIRINGS):
                est, k = estimates[pairing]
                sub = (f"estimate {est:.3f} from {k} match{'es' if k != 1 else ''}" if est is not None
                       else f"no {pairing[0]} v {pairing[1]} matches yet")
                if i and not saved[i]:
                    sub += " · not set, using c₁"
                theme.metric(f"{CONSTANT_NAMES[pairing]} · {pairing[0]} v {pairing[1]} women", f"{c.c[i]:g}", sub)
        with ui.row().classes("gap-2"):
            for i, pairing in enumerate(rating.PAIRINGS):
                est, _ = estimates[pairing]
                # offered only when it differs at the precision shown (3 decimals), which is also what is saved
                if est is not None and round(est, 3) != round(c.c[i], 3):
                    ui.button(f"Use {est:.3f} as {CONSTANT_NAMES[pairing]}",
                              on_click=lambda i=i, est=est: use(i, est)).props("unelevated rounded")
        asym = asymmetric_matches(samples)
        if asym.empty:
            ui.label("No rated matches yet where all four genders are known and the teams have a different "
                     "number of women.").classes("ph-muted text-sm")
        else:
            kit.table(asym, formats=F4 | {"fits": "bool", "fitting value": "f3"},
                      labels={"fitting value": "Fits at"})
            ok = int(asym["fits"].sum())
            theme.note(f"{ok} of {len(asym)} fit the current constants.", "ok" if ok == len(asym) else "warning")

        # ---- win chance
        theme.heading("Win chance",
                      "The formula's expected score is not the chance to win: it predicts the game margin. "
                      "The win chance uses the same curve with a steeper slope k, fitted on the results "
                      "below. Each row is a band of expected score, from the favourite's side: the expected "
                      "score should match the actual score, the win chance the share won.")
        gaps = metrics.match_gaps(c.raw, c.c, c.formula_from)
        fitted = rating.fit_win_chance_k(list(gaps["d"]), list(gaps["won"]))

        def use_k(value: float) -> None:
            with db.session_scope() as s:
                db.set_setting(s, "win_chance_k", round(value, 2))
            kit.refresh()
            ui.navigate.reload()

        with theme.grid():
            theme.metric("Slope k in use", f"{c.win_k:.2f}", "the formula's own slope is 0.9")
            theme.metric("Fitted on the data", f"{fitted:.2f}" if fitted is not None else "–",
                         f"{len(gaps)} rated matches" if fitted is not None else "needs 30 rated matches")
        if fitted is not None and len(gaps) < FIT_MIN_MATCHES:
            ui.label(f"A fit on fewer than {FIT_MIN_MATCHES} matches is rough, so it is shown but not "
                     "offered.").classes("ph-muted text-sm")
        elif fitted is not None and round(fitted, 2) != round(c.win_k, 2):
            ui.button(f"Use {fitted:.2f} as k", on_click=lambda: use_k(fitted)).props("unelevated rounded")
        if len(gaps):
            kit.table(metrics.win_chance_calibration(gaps, c.win_k),
                      labels={"expected_band": "Expected score", "matches": "Matches",
                              "avg_expected": "Avg expected score", "avg_score": "Avg actual score",
                              "avg_win_chance": "Win chance (curve)", "won_share": "Won"},
                      formats={"matches": "int", "avg_expected": "pct", "avg_score": "pct",
                               "avg_win_chance": "pct", "won_share": "pct"})

        # ---- rating chains
        theme.heading("Rating chains",
                      "For each player whose own page was imported: the start rating of every match must "
                      "equal the rating after the previous one (to 4 decimals).")
        owners = sorted(c.orders)
        breaks = []
        for pid in owners:
            t = c.table(pid, drop_excluded=False).dropna(subset=["rating_after", "own_rating"])
            for season, g in t.groupby("season", sort=False):
                prev = g.shift(1)
                bad = g[(g["own_rating"] - prev["rating_after"]).abs() > 0.00015]
                # is the page complete? then nothing is missing and the rating moved without a match
                hdr = c.seasons[(c.seasons["player_id"] == pid) & (c.seasons["season"] == season)]
                stored = int(((c.raw["season"] == season) & c.raw[[f"{s}_id" for s in db.SLOTS]].eq(pid).any(axis=1)).sum())
                complete = len(hdr) and kit.is_set(hdr["n_matches"].iloc[0]) and stored >= int(hdr["n_matches"].iloc[0])
                for r in bad.itertuples():
                    breaks.append({"player": c.name(pid), "season": season, "date": r.date,
                                   "match": f"{r.result} {r.sets} vs {r.opponents}", "start": r.own_rating,
                                   "expected start": prev.loc[r.Index, "rating_after"],
                                   "jump": r.own_rating - prev.loc[r.Index, "rating_after"],
                                   "kind": "rating changed without a match" if complete else "matches missing"})
        if not owners:
            ui.label("No player pages imported yet.").classes("ph-muted text-sm")
        elif breaks:
            df = pd.DataFrame(breaks)
            missing, moved = df[df["kind"] == "matches missing"], df[df["kind"] != "matches missing"]
            fmt = {"date": "date", "start": "f4", "expected start": "f4", "jump": "+f4"}
            show = ["player", "season", "date", "match", "expected start", "start", "jump"]
            if len(missing):
                theme.note(f"{len(missing)} break(s) on pages with fewer stored matches than the header counts: "
                           "matches are missing. Import the page again (a match without a date used to be "
                           "skipped).", "warning")
                kit.table(missing, show, height=420, formats=fmt)
            if len(moved):
                theme.note(f"{len(moved)} time(s) a rating changed without a match, on pages that are complete "
                           "(as many matches as the header counts). The site moved the rating between two "
                           "matches: a correction, or a match it does not list. Nothing to fix here.", "info")
                kit.table(moved, show, height=420, formats=fmt)
        else:
            theme.note(f"No breaks in the rating chain of {', '.join(c.name(p) for p in owners)}.", "ok")

        # ---- season headers
        if len(c.seasons):
            theme.heading("Season headers")
            out = []
            slot_ids = c.raw[[f"{s}_id" for s in db.SLOTS]]
            for r in c.seasons.itertuples():
                t = c.table(r.player_id, drop_excluded=False)
                t = t[t["season"] == r.season].dropna(subset=["rating_after"])
                n_all = int(((c.raw["season"] == r.season) & slot_ids.eq(r.player_id).any(axis=1)).sum())
                out.append({"player": c.name(r.player_id), "season": r.season, "header matches": r.n_matches,
                            "stored matches": n_all, "header start": r.start_rating,
                            "first match start": t["own_rating"].iloc[0] if len(t) else None,
                            "header end": r.end_rating,
                            "after last match": t["rating_after"].iloc[-1] if len(t) else None})
            kit.table(pd.DataFrame(out), formats={k: "f4" for k in ("header start", "first match start",
                                                                    "header end", "after last match")}
                      | {"header matches": "int", "stored matches": "int"})
            ui.label("Stored matches include walkovers. A header start that differs from the first match "
                     "means the rating was reset before the first match of the season.").classes(
                "ph-muted text-sm")
