"""What-if calculator: expected score, break-even margin and the rating change per game margin."""
from __future__ import annotations

import pandas as pd
from nicegui import ui

from padel import metrics, rating
from padel import ui as kit
from padel.core import theme

SLOTS = [("a1", "Player 1"), ("a2", "Player 2"), ("b1", "Player 3"), ("b2", "Player 4")]


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("What-if calculator", active="whatif"):
        latest = metrics.latest_ratings(c.raw).set_index("player_id") if len(c.raw) else pd.DataFrame()
        labels = c.player_labels() if len(c.raw) else {}
        genders = c.players.set_index("player_id")["gender"].to_dict() if len(c.players) else {}

        def known(pid) -> tuple[float, str | None]:
            r = float(latest.loc[pid, "rating"]) if pid is not None and pid in latest.index else 6.0
            g = genders.get(pid)
            return round(r, 4), g if g in ("M", "F") else None

        # "chosen": a player was picked or a rating typed; the result only shows for four chosen slots,
        # so the 6.0000 placeholders never pass for a real matchup
        slots = {key: {"pid": None, "rating": 6.0, "gender": None, "chosen": False} for key, _ in SLOTS}
        if c.me_id in labels:
            r, g = known(c.me_id)
            slots["a1"] = {"pid": c.me_id, "rating": r, "gender": g, "chosen": True}
        # /whatif?a=12,31&b=7,9 opens with those players (links from Compare and Scouting)
        for keys, ids in ((("a1", "a2"), kit.query_ids("a")), (("b1", "b2"), kit.query_ids("b"))):
            for key, pid in zip(keys, ids):
                if pid in labels:
                    r, g = known(pid)
                    slots[key] = {"pid": pid, "rating": r, "gender": g, "chosen": True}

        def picker(key: str, title: str) -> None:
            s = slots[key]

            def set_player(e) -> None:
                s["pid"] = e.value
                s["rating"], s["gender"] = known(e.value)
                s["chosen"] = e.value is not None
                inputs.refresh()
                result.refresh()

            def set_value(field):
                def handler(e) -> None:
                    s[field] = e.value
                    if field == "rating":
                        s["chosen"] = e.value is not None
                    result.refresh()
                return handler

            with theme.card(pad=12):
                with ui.column().classes("w-full gap-2"):
                    kit.grey_others(ui.select(labels, value=s["pid"], label=title, with_input=True, clearable=True,
                                              on_change=set_player).props("outlined dense options-dense").classes(
                        "w-full"))
                    with ui.row().classes("items-center gap-2 w-full no-wrap"):
                        ui.number("Rating", value=s["rating"], min=1.0, max=9.5, step=0.05, format="%.4f",
                                  on_change=set_value("rating")).props("outlined dense").classes("grow").tooltip(
                            "Latest known rating; change it to try another value.")
                        ui.toggle(["M", "F"], value=s["gender"], clearable=True,
                                  on_change=set_value("gender")).props("unelevated rounded dense")

        @ui.refreshable
        def inputs() -> None:
            for team, keys in (("Team A", SLOTS[:2]), ("Team B", SLOTS[2:])):
                theme.heading(team)
                with theme.grid(260):
                    for key, title in keys:
                        picker(key, title)

        @ui.refreshable
        def result() -> None:
            ra = [slots["a1"]["rating"], slots["a2"]["rating"]]
            rb = [slots["b1"]["rating"], slots["b2"]["rating"]]
            if any(x is None for x in ra + rb) or not all(s["chosen"] for s in slots.values()):
                todo = sum(1 for s in slots.values() if not s["chosen"] or s["rating"] is None)
                theme.note(f"Pick {todo} more player{'' if todo == 1 else 's'} (or type a rating) to see the "
                           "expected score and the rating change per score.")
                return
            g = ([slots["a1"]["gender"], slots["a2"]["gender"]], [slots["b1"]["gender"], slots["b2"]["gender"]])
            counts = rating.women_counts(g)          # None unless all four genders are set
            use_c = c.c if counts else 0.0
            ref = rating.predict(ra, rb, [(6, 4), (6, 4)], g, use_c, winner="a")
            fav = "A" if ref.expected_a >= 0.5 else "B"
            with theme.grid():
                theme.metric("Team A expected score", f"{ref.expected_a:.1%}",
                             f"avg {ref.avg_a:.4f} vs {ref.avg_b:.4f}",
                             help="From the rating formula: 50% + the expected game margin / 24.")
                theme.metric("Team A win chance", f"{rating.win_chance(ref.avg_b - ref.avg_a, c.win_k):.0%}",
                             help="Chance to win the match: the same curve with a steeper slope, fitted on "
                                  "the results in the database (Data checks).")
                theme.metric(f"Break-even margin (team {fav})", f"{abs(ref.break_even_margin):.1f} games",
                             help="The favourite gains nothing unless it wins by more games than this. "
                                  "A super tiebreak counts as one game.")
                if counts:
                    ba, bb = rating.gender_bonus(counts, use_c)
                    theme.metric("Gender bonus", f"{ba - bb:+.3f}",
                                 f"{counts[0]} v {counts[1]} women · A +{ba:.3f}, B +{bb:.3f}",
                                 help="Added to the average of the team with more women: c₁ / 2 for 1 v 0, "
                                      "c₂ for 2 v 0, c₃ / 2 for 2 v 1 (Settings).")
                else:
                    theme.metric("Gender bonus", "–", "not applied",
                                 help="Only used when all four genders are set. It only matters when the "
                                      "teams have different numbers of women.")
            grid = pd.DataFrame(rating.whatif_grid(ra, rb, g, use_c))
            theme.heading("Team A's rating change per game margin",
                          "Only the winners' game margin counts (a super tiebreak is one game), so every score "
                          "with the same margin gives the same change. The winners can have up to 4 games fewer "
                          "(7-6 0-6 10-8); the rating counts any margin below 0 as 0, so those rows equal "
                          "margin 0. Example scores are from the winner's side; team B gets the opposite.")
            kit.table(grid, ["margin", "score", "gain_if_won", "gain_if_lost"],
                      labels={"margin": "Game margin", "score": "Example score", "gain_if_won": "If team A wins",
                              "gain_if_lost": "If team A loses"},
                      formats={"margin": "int", "gain_if_won": "gain4", "gain_if_lost": "gain4"})

        inputs()
        result()
