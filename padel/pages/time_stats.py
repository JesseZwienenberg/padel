"""Time: stats by month and season, a calendar of match days, best and worst months."""
from __future__ import annotations

from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme

COLS = ["matches", "wins", "losses", "win_pct", "net_gain", "avg_performance", "player_perf_rating",
        "team_perf_rating", "avg_opp_avg", "avg_game_diff"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Time", active="time"):
        if kit.no_data(c):
            return

        @ui.refreshable
        def body() -> None:
            pid, t = kit.perspective(c)
            if t.empty:
                kit.empty_selection()
                return
            _body(t)

        kit.perspective_bar(c, body.refresh)
        body()


def _body(t) -> None:
    months = metrics.monthly_stats(t)
    best, worst = metrics.best_and_worst_month(months)
    if best is not None:
        with theme.grid(260):
            theme.metric("Best month by performance", metrics.month_label(best["month"]),
                         f"{kit.change_text(best['avg_performance'])} per match · "
                         f"{int(best['wins'])}-{int(best['losses'])}", tone=kit.change_tone(best["avg_performance"]))
            theme.metric("Worst month by performance", metrics.month_label(worst["month"]),
                         f"{kit.change_text(worst['avg_performance'])} per match · "
                         f"{int(worst['wins'])}-{int(worst['losses'])}", tone=kit.change_tone(worst["avg_performance"]))

    theme.heading("Net rating change per month")
    # every month from the first to the last match, so a month without matches shows as a gap
    span = metrics.month_range(months["month"].min(), months["month"].max())
    per_month = months.set_index("month")["net_gain"].reindex(span).fillna(0.0)
    kit.plot(kit.change_bar_chart([metrics.month_label(m) for m in span], per_month))
    kit.stat_table(months, ["month"] + COLS, height=420)

    theme.heading("When matches were played")
    kit.plot(kit.calendar_heatmap(metrics.daily_counts(t)))
    wd = metrics.group_stats(t.assign(weekday=t["date"].dt.day_name()), "weekday")
    wd["_o"] = wd["weekday"].map(WEEKDAYS.index)
    with ui.expansion("By weekday").classes("w-full ph-card"):
        kit.stat_table(wd.sort_values("_o"), ["weekday", "matches", "wins", "losses", "win_pct", "net_gain"])

    theme.heading("By season")
    kit.stat_table(metrics.season_stats(t), ["season"] + COLS)

    theme.heading("By event")
    ev = metrics.group_stats(t, "event").sort_values("net_gain", ascending=False)
    kit.stat_table(ev, ["event", "matches", "wins", "losses", "net_gain", "avg_performance"], height=420)
    ui.link("How far you got, per tournament", "/events").classes("ph-link text-sm")
