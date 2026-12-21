"""Settings: who 'me' is, the gender constants, the formula cut-off season and level boundaries."""
from __future__ import annotations

from datetime import date

import pandas as pd
from nicegui import ui

from padel import db, metrics, parser
from padel import ui as kit
from padel.core import theme


def render() -> None:
    c = kit.ctx()
    labels = c.player_labels()
    with theme.page_shell("Settings", active="settings"):
        # ---- general
        theme.heading("General")
        with theme.card(cls="w-full"):
            with ui.column().classes("w-full gap-3").style("max-width:520px"):
                me = kit.grey_others(ui.select(labels, value=c.me_id if c.me_id in labels else None, with_input=True,
                                               label="Me" if labels else "Me (import a page first)").props(
                    "outlined dense options-dense").classes("w-full"))
                gender_inputs = []
                with ui.row().classes("w-full gap-2").style("flex-wrap:wrap"):
                    for i, (label, tip) in enumerate([
                        ("c₁ · 1 v 0 women", "One woman against none: added to her rating, so her team's "
                                             "average goes up by c₁ / 2."),
                        ("c₂ · 2 v 0 women", "Two women against none: added to both women's ratings, so "
                                             "their team's average goes up by c₂."),
                        ("c₃ · 2 v 1 women", "Two women against one: added to the extra woman's rating, so "
                                             "the two-women team's average goes up by c₃ / 2."),
                    ]):
                        gender_inputs.append(ui.number(label, value=float(c.c[i]), min=-3.0, max=3.0, step=0.05,
                                                       format="%.4f").props("outlined dense").style(
                            "flex:1 1 140px").tooltip(tip + " Estimated on the Data checks page."))
                ff = ui.input("Formula applies from season", value=c.formula_from).props(
                    "outlined dense").classes("w-full").tooltip(
                    "Older seasons are imported and charted, but get no predictions, mismatch flags or "
                    "performance metrics.")

                with ui.row().classes("w-full gap-2").style("flex-wrap:wrap"):
                    win_k = ui.number("Win chance slope k", value=float(c.win_k), min=0.3, max=5.0, step=0.05,
                                      format="%.2f").props("outlined dense").style("flex:1 1 140px").tooltip(
                        "Slope of the win-chance curve. Refit it on the Data checks page.")
                    basis = ui.select(metrics.WINS_ABOVE_BASES, value=c.wins_above,
                                      label="'Wins above expected' counts against").props(
                        "outlined dense options-dense").style("flex:2 1 220px").tooltip(
                        "The win chance is the chance to win the match. The expected score is the formula's "
                        "E, which predicts the game margin and was used here before November 2026.")

                def save_general() -> None:
                    with db.session_scope() as s:
                        if me.value is not None:
                            db.set_setting(s, "me_player_id", me.value)
                        db.set_gender_constants(s, *(x.value if x.value is not None else 0
                                                     for x in gender_inputs))
                        db.set_setting(s, "formula_from_season", parser.normalize_season(ff.value or ""))
                        if win_k.value:
                            db.set_setting(s, "win_chance_k", round(float(win_k.value), 2))
                        db.set_setting(s, "wins_above_basis", basis.value or "win_chance")
                    kit.refresh()
                    ui.notify("Settings saved.", type="positive")

                ui.button("Save", on_click=save_general).props("unelevated rounded").mark("save-general")

        # ---- level boundaries
        theme.heading("Level boundaries",
                      "Per level: the weakest (highest) rating that still gets that level, so level 5 at "
                      "5.7000 puts the level 5 / 6 boundary at 5.7. An entered boundary replaces the estimate "
                      "on the Dashboard (the Level tile and the lines in the chart); the newest year counts.")
        rows: list[dict] = c.boundaries.to_dict("records") if len(c.boundaries) else []

        @ui.refreshable
        def editor() -> None:
            if not rows:
                ui.label("No boundaries yet.").classes("ph-muted text-sm")
            for row in rows:
                with ui.row().classes("items-center gap-2 w-full no-wrap"):
                    ui.number("Year", min=2018, max=2100, step=1, format="%d").props(
                        "outlined dense").style("flex:1 1 0;min-width:0").bind_value(row, "year")
                    ui.number("Level", min=1, max=9, step=1, format="%d").props(
                        "outlined dense").style("flex:1 1 0;min-width:0").bind_value(row, "level")
                    ui.number("Weakest rating", min=1.0, max=9.9999, format="%.4f").props(
                        "outlined dense").style("flex:1.4 1 0;min-width:0").bind_value(row, "max_rating")
                    ui.button(icon="close", on_click=lambda r=row: (rows.remove(r), editor.refresh())).props(
                        "flat round dense").tooltip("Remove this row")

        def add_row() -> None:
            rows.append({"year": rows[-1]["year"] if rows else date.today().year, "level": None,
                         "max_rating": None})
            editor.refresh()

        def save_boundaries() -> None:
            df = pd.DataFrame(rows, columns=["year", "level", "max_rating"])
            with db.session_scope() as s:
                db.save_level_boundaries(s, df)
            kit.refresh()
            ui.notify("Level boundaries saved.", type="positive")

        est = metrics.estimate_level_boundaries(c.players)
        if len(est):
            ui.label("Estimated from the imported page headers (used for every boundary that is not entered "
                     "below): each boundary lies between 'Weakest that got it' and 'Strongest that did not'. "
                     "These are today's ratings, the levels were set on a reference date.").classes(
                "ph-muted text-sm")
            used = metrics.level_bounds(est, c.boundaries).set_index("level")
            est = est.assign(boundary=[f"level {x} / {x + 1}" for x in est["level"]],
                             entered=[used.loc[x, "value"] if used.loc[x, "entered"] else None for x in est["level"]])
            kit.table(est, ["boundary", "low", "high", "estimate", "entered", "n_better", "n_worse"],
                      labels={"boundary": "Boundary", "low": "Weakest that got it", "high": "Strongest that did not",
                              "estimate": "Middle", "entered": "Entered", "n_better": "Players above",
                              "n_worse": "Players below"},
                      formats={"low": "f4", "high": "f4", "estimate": "f2", "entered": "f4", "n_better": "int",
                               "n_worse": "int"})
        with theme.card(cls="w-full"):
            with ui.column().classes("w-full gap-2").style("max-width:520px"):
                editor()
                with ui.row().classes("gap-2"):
                    ui.button("Add row", icon="add", on_click=add_row).props("flat no-caps")
                    ui.button("Save boundaries", on_click=save_boundaries).props("unelevated rounded")

        # ---- database
        theme.heading("Database")
        url = db.database_url()
        ui.label(url.split("@")[-1] if "@" in url else url).classes("ph-num text-sm").style(
            "overflow-wrap:anywhere")
        ui.label(f"{len(c.raw)} matches · {len(c.players)} players · {len(c.annotations)} annotations. "
                 "Set the DATABASE_URL environment variable to use Postgres (Neon).").classes("ph-muted text-sm")
