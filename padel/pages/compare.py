"""Compare: rating over time and key stats side by side, common opponents, head-to-head."""
from __future__ import annotations

import pandas as pd
from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme

H2H_COLS = ["date", "result", "sets", "partner", "opponents", "gain", "team_perf_rating"]
MAX_PLAYERS = 5


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Compare", active="compare"):
        if kit.no_data(c):
            return

        @ui.refreshable
        def body() -> None:
            pid, t = kit.perspective(c)
            if t.empty:
                kit.empty_selection()
                return
            _body(c, pid, t)

        kit.perspective_bar(c, body.refresh)
        body()


def _key_stats(tables: dict) -> None:
    """Key stats side by side: numbers right-aligned in the number font, rating changes coloured like
    everywhere else, and a dot on the better value of each line."""
    rows = metrics.compare_rows(tables)
    with theme.card(pad=6, cls="w-full"):
        with ui.element("div").classes("ph-compare-wrap"):
            with ui.element("table").classes("ph-compare"):
                with ui.element("tr"):
                    ui.element("th")
                    for name in tables:
                        with ui.element("th"):
                            ui.label(name)
                for r in rows:
                    with ui.element("tr"):
                        with ui.element("td"):
                            ui.label(r["stat"])
                        for i, (value, tone) in enumerate(zip(r["values"], r["tones"])):
                            cls = ("ph-best " if r["best"] == i else "") + (f"ph-{tone}" if tone else "")
                            with ui.element("td").classes(cls):
                                ui.label(value)


def _body(c: kit.Ctx, pid: int, t) -> None:
    labels = c.player_labels()
    others = {i: label for i, label in labels.items() if i != pid}
    # /compare?with=12 (or 12,31) opens with those players; otherwise the most frequent partner
    # ... then the players compared with last time, then the most frequent partner
    last = [d for d in kit.load_prefs("compare", {"with": []})["with"] if d in others]
    default = kit.query_ids("with") or last or ([int(t["partner_id"].mode().iloc[0])] if len(t) else [])
    state = {"chosen": [d for d in default if d in others][:MAX_PLAYERS]}

    def choose(e) -> None:
        state["chosen"] = list(e.value or [])[:MAX_PLAYERS]
        kit.save_prefs("compare", {"with": state["chosen"]})
        comparison.refresh()

    kit.grey_others(ui.select(others, value=state["chosen"], label=f"Compare {labels[pid]} with", multiple=True,
                              with_input=True, on_change=choose).props(
        f"outlined dense use-chips options-dense max-values={MAX_PLAYERS}").classes("w-full").style(
        "max-width:720px"))

    @ui.refreshable
    def comparison() -> None:
        chosen = state["chosen"]
        if not chosen:
            theme.note("Pick one or more players to compare with.")
            return
        tables = {labels[pid]: t}
        for o in chosen:
            tables[labels[o]] = c.table(o)
        imported = set(c.seasons["player_id"]) if len(c.seasons) else set()
        partial = [labels[o] for o in chosen if o not in imported]
        if partial:
            ui.label("Only matches that are in the database are counted. For a full picture of "
                     f"{', '.join(partial)}, import their own rating page(s).").classes("ph-muted text-sm")

        # the compared players as opponents in the What-if calculator (my side: me; pick the partner there)
        ui.button("What if I play against them?" if len(chosen) > 1 else f"What if I play against {labels[chosen[0]]}?",
                  icon="calculate",
                  on_click=lambda: ui.navigate.to(f"/whatif?a={pid}&b={','.join(str(o) for o in chosen[:2])}")).props(
            "outline rounded dense no-caps").mark("to-whatif")

        theme.heading("Rating over time")
        kit.plot(kit.compare_chart(tables))

        theme.heading("Key stats")
        _key_stats(tables)

        theme.heading("Common opponents")
        common = metrics.common_opponents(tables, exclude_ids={pid, *chosen})
        if len(common) == 0:
            ui.label("No opponent has been faced by everyone selected.").classes("ph-muted text-sm")
        else:
            kit.table(common, height=420, labels={col: col for col in common.columns} | {"opponent": "Opponent"},
                      formats={col: "pct0" for col in common.columns if col.endswith("games %")})

        theme.heading("Head-to-head")
        for o in chosen:
            against, together = metrics.head_to_head(t, o)
            with ui.expansion(f"{labels[pid]} and {labels[o]}: {len(against)} against, {len(together)} together",
                              value=len(chosen) == 1).classes("w-full ph-card"):
                if len(against):
                    verb = "leads" if against["won"].mean() >= 0.5 else "trails"
                    ui.markdown(f"**Against each other** · {labels[pid]} {verb} {metrics.wl(against)}")
                    kit.match_table(metrics.newest_first(against), H2H_COLS)
                if len(together):
                    r = metrics.record(together)
                    ui.markdown(f"**As partners** · {r['wins']}-{r['losses']}, "
                                f"rating change {kit.change_text(r['net_gain'])}")
                    kit.match_table(metrics.newest_first(together), H2H_COLS)
                if not len(against) and not len(together):
                    ui.label("No matches against or with each other in the database.").classes(
                        "ph-muted text-sm")

    comparison()
