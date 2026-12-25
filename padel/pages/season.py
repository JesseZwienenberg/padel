"""Season review: one season of a player on a page, next to the season before."""
from __future__ import annotations

from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme
from padel.pages import compare
from padel.pages.records import record_card


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Season review", active="season"):
        if kit.no_data(c):
            return
        state = {"season": kit.query("season")}

        @ui.refreshable
        def body() -> None:
            pid, _ = kit.perspective(c)
            t = c.table(pid)            # every season, also when the other pages show a selection
            if t.empty:
                kit.empty_selection()
                return
            seasons, first = metrics.review_seasons(t)
            if state["season"] not in seasons:
                state["season"] = first
            if len(seasons) > 1:
                def choose(e) -> None:
                    state["season"] = e.value
                    body.refresh()
                ui.toggle(seasons, value=state["season"], on_change=choose).props(
                    "unelevated rounded no-caps").style("flex-wrap:wrap").mark("review-season")
            _review(c, pid, metrics.season_review(t, state["season"]))

        kit.perspective_bar(c, body.refresh, seasons=False)
        body()


def _review(c: kit.Ctx, pid: int, r: dict) -> None:
    now = r["matches"]
    with theme.grid():
        for tile in r["tiles"]:
            theme.metric(tile["label"], tile["value"], tile["sub"], tone=tile["tone"])

    theme.heading("Rating over the season")
    kit.plot(kit.rating_chart(now, metrics.level_bounds(metrics.estimate_level_boundaries(c.players), c.boundaries)))

    if r["highlights"]:
        theme.heading("Highlights", "Tap a match to open it.")
        with theme.grid(320):
            for rec in r["highlights"]:
                record_card(rec, pid)

    theme.heading("People")
    with theme.grid(260):
        def person(label: str, row, name: str, none: str, tone_on: str | None = None) -> None:
            if row is None:
                theme.metric(label, "–", none)
                return
            line = f"{int(row['wins'])}-{int(row['losses'])} in {int(row['matches'])} matches"
            if tone_on == "avg_performance":
                line += f" · {kit.change_text(row[tone_on])} per match"
            elif tone_on:
                line += f" · rating {kit.change_text(row[tone_on])}"
            theme.metric(label, row[name], line, tone=kit.change_tone(row[tone_on]) if tone_on else None)

        person("Most played with", r["most_with"], "partner", "nobody yet")
        person("Best partner", r["best_partner"], "partner",
               f"needs {metrics.SEASON_PARTNER_MATCHES} matches together, better than expected", "avg_performance")
        person("Most faced", r["most_faced"], "opponent", "nobody more than once")
        person("Favourite opponent", r["favourite"], "opponent",
               f"needs {metrics.NEMESIS_MIN_MATCHES} matches and a net gain", "net_gain")
        person("Nemesis", r["nemesis"], "opponent",
               f"needs {metrics.NEMESIS_MIN_MATCHES} matches and a net loss", "net_gain")

    theme.heading("Net rating change per month")
    months = metrics.monthly_stats(now)
    span = metrics.month_range(months["month"].min(), months["month"].max())
    per_month = months.set_index("month")["net_gain"].reindex(span).fillna(0.0)
    kit.plot(kit.change_bar_chart([metrics.month_label(m) for m in span], per_month))

    if r["before"] is not None:
        theme.heading("Next to the season before")
        compare.key_stats({r["before_season"]: r["before"], r["season"]: now})
