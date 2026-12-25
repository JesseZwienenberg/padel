"""Dashboard: where the rating stands and how recent matches went."""
from __future__ import annotations

from nicegui import ui

from padel import db, metrics
from padel import ui as kit
from padel.core import theme
from padel.pages import news


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Dashboard", active="dashboard"):
        if kit.no_data(c):
            return

        @ui.refreshable
        def body() -> None:
            pid, t = kit.perspective(c)
            if t.empty:
                kit.empty_selection()
                return
            if pid == c.me_id:
                news.card(c)
            _body(c, pid, t)

        kit.perspective_bar(c, body.refresh)
        body()


def _body(c: kit.Ctx, pid: int, t) -> None:
    player = c.players[c.players["player_id"] == pid].iloc[0]
    with ui.row().classes("items-center gap-3 w-full").style("flex-wrap:wrap"):
        with ui.row().classes("items-center gap-2 no-wrap"):
            ui.label(player["name"]).classes("ph-display text-2xl " + kit.who(pid)).mark("player-name")
            if c.me_id is not None and pid != c.me_id:
                star(c, pid)
        # all their matches on the KNLTB site (you open it; the app never contacts it). Unknown profile: no link
        url = metrics.rating_page_url(player.get("profile_id"), c.me_id is not None and pid == c.me_id)
        if url:
            ui.link("All matches on profiel.knltb.nl ↗", url, new_tab=True).classes("ph-link text-sm").props(
                'rel="noopener noreferrer"').mark("knltb-link")
        if c.me_id is not None and pid != c.me_id:
            # someone else's page: one tap to line them up against me, one to go back
            ui.button("Compare with me", icon="compare_arrows",
                      on_click=lambda: ui.navigate.to(f"/compare?player={c.me_id}&with={pid}")).props(
                "outline rounded dense no-caps").mark("compare-with-me")
            ui.button("Back to me", icon="person",
                      on_click=lambda: ui.navigate.to(kit.player_url(c.me_id))).props(
                "flat rounded dense no-caps").mark("back-to-me")

    standing(c, player, t)
    rating_over_time(c, t)
    latest_matches(t)


def standing(c: kit.Ctx, player, t) -> None:
    """The row of tiles: the rating, the level, the record and the form of `player` (a row of c.players)."""
    last_after = t["rating_after"].dropna().iloc[-1] if t["rating_after"].notna().any() else None
    header = player["current_rating"] if kit.is_set(player["current_rating"]) else None
    # the header's rating, unless a newer match arrived through someone else's page
    current, _ = metrics.current_rating(header, player["header_seen_at"], last_after, t["date"].max())
    level = int(player["level"]) if kit.is_set(player["level"]) else None
    nxt = int(player["next_level"]) if kit.is_set(player["next_level"]) else None

    # one row: where the rating stands, the level, the record and the form. Streaks, performance
    # ratings and the extremes live on Stats and Records.
    label, period = metrics.dashboard_period(t)
    rec = metrics.record(period)
    f5, f10 = metrics.form(t, 5), metrics.form(t, 10)
    bounds = metrics.level_bounds(metrics.estimate_level_boundaries(c.players), c.boundaries)
    with theme.grid():
        theme.metric("Current rating", f"{current:.4f}" if current is not None else "–",
                     f"{kit.change_text(rec['net_gain'])} {label.lower()}", tone=kit.change_tone(rec["net_gain"]),
                     help="From the page header if this player's page was imported after their last match, "
                          "otherwise after the last match in the database. Below it: the sum of the official "
                          "rating changes in the period.")
        if level is not None:
            changes = nxt is not None and nxt != level
            sub = f"level {nxt} from {player['next_level_from']}" if changes else None
            pos = metrics.level_position(current, nxt if nxt is not None else level, bounds)
            where = metrics.level_position_text(pos)
            sub = " · ".join(x for x in (sub, where) if x) or None
            tip = None
            if any(p and not p["entered"] for p in pos.values()):
                tip = ("'About' is an estimate from the imported page headers: the boundary lies between the "
                       "weakest rating that got the better level and the strongest that got the worse one. "
                       "A boundary entered in Settings replaces it.")
            theme.metric("Level", f"{level} → {nxt}" if changes else f"{level}", sub, help=tip)
        else:
            theme.metric("Level", "–", help="Known once this player's own rating page is imported.")
        theme.metric(label, f"{rec['wins']}-{rec['losses']}", f"{rec['win_pct']:.0f}% won of {rec['matches']} matches")
        theme.metric("Last 10", f10["record"],
                     f"{kit.change_text(f10['net_gain'])} · last 5: {f5['record']}", tone=kit.change_tone(f10["net_gain"]))

    if header is not None and current == header and last_after is not None and abs(header - last_after) > 0.0002:
        ui.label(f"The page header says {header:.4f}, the last imported match ends at {last_after:.4f}. "
                 "There are probably newer matches in a season that is not imported yet.").classes(
            "ph-muted text-sm")


def rating_over_time(c: kit.Ctx, t) -> None:
    bounds = metrics.level_bounds(metrics.estimate_level_boundaries(c.players), c.boundaries)
    theme.heading("Rating after each match")
    axis = kit.load_prefs("dashboard", {"by_match": False})

    @ui.refreshable
    def chart() -> None:
        kit.plot(kit.rating_chart(t, bounds, by_match=axis["by_match"]))

    def set_axis(e) -> None:
        axis["by_match"] = e.value == "By match"
        kit.save_prefs("dashboard", axis)
        chart.refresh()

    ui.toggle(["By date", "By match"], value="By match" if axis["by_match"] else "By date",
              on_change=set_axis).props("unelevated rounded no-caps dense").mark("chart-axis")
    chart()


def latest_matches(t, url: str = "/matches") -> None:
    theme.heading("Latest matches")
    kit.match_table(t.pipe(metrics.newest_first).head(10),
              ["date", "result", "sets", "partner", "opponents", "expected", "gain", "rating_after",
               "team_perf_rating"])
    ui.link("All matches in the explorer", url).classes("ph-link text-sm")


def star(c, pid: int) -> None:
    """In my players or not (`Ctx.mine`). Someone I played with is in it anyway: a filled star. Anyone else
    gets an outline star to add them, filled once added (tap again to remove)."""
    if pid in c.mine and pid not in c.added:
        ui.icon("star", size="22px").style(f"color:{theme.ACCENT}").tooltip(
            "One of your players: you played together").mark("my-player-star")
        return
    added = pid in c.added

    def toggle() -> None:
        kit.set_my_player(pid, not added)       # keeps the rest of the data (and the leaderboard) as it is
        ui.navigate.reload()
    ui.button(icon="star" if added else "star_outline", color=None, on_click=toggle).props(
        "flat round dense").style(f"color:{theme.ACCENT if added else theme.MUTED}").tooltip(
        "One of your players (added by you): tap to remove" if added else "Add to your players").mark("my-player-star")
