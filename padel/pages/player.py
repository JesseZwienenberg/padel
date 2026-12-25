"""A player's profile (/player?id=12): where they stand, their record with and against me, their partners and
latest matches. Every player's name links here. It has no place in the menu, and it does not change whose
matches the other pages show."""
from __future__ import annotations

import pandas as pd
from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme
from padel.pages import dashboard

PARTNER_COLS = ["partner", "matches", "wins", "losses", "win_pct", "net_gain", "avg_performance", "team_perf_rating"]
H2H_COLS = ["date", "result", "sets", "partner", "opponents", "expected", "gain"]


def render() -> None:
    c = kit.ctx()
    if c.raw.empty:
        with theme.page_shell("Player"):
            kit.no_data(c)
        return
    ids = kit.query_ids("id")
    pid = ids[0] if ids else c.me_id if c.me_id is not None else kit.perspective(c)[0]
    t = c.table(pid)
    if t.empty:
        with theme.page_shell("Player"):
            theme.note("This player has no matches in the database.")
        return
    name = c.name(pid)
    ui.page_title(f"Padel · {name}")
    with theme.page_shell(name):
        _profile(c, pid, name, t)


def _profile(c: kit.Ctx, pid: int, name: str, t) -> None:
    player = c.players[c.players["player_id"] == pid].iloc[0]
    me = c.me_id is not None and pid == c.me_id
    with ui.row().classes("items-center gap-3 w-full").style("flex-wrap:wrap"):
        if c.me_id is not None and not me:
            dashboard.star(c, pid)
        url = metrics.rating_page_url(player.get("profile_id"), me)
        if url:
            ui.link("All matches on profiel.knltb.nl ↗", url, new_tab=True).classes("ph-link text-sm").props(
                'rel="noopener noreferrer"').mark("knltb-link")
        if c.me_id is not None and not me:
            ui.button("Compare with me", icon="compare_arrows",
                      on_click=lambda: ui.navigate.to(f"/compare?player={c.me_id}&with={pid}")).props(
                "outline rounded dense no-caps").mark("compare-with-me")
        ui.button("Open my Dashboard" if me else "See every page for this player", icon="show_chart",
                  on_click=lambda: ui.navigate.to(kit.player_url(pid))).props(
            "outline rounded dense no-caps").mark("as-perspective").tooltip(
            "The Dashboard and every other page then show this player's matches, until you pick another player.")
    imported = set(c.seasons["player_id"]) if len(c.seasons) else set()
    if pid not in imported:
        ui.label("Their own page is not imported, so only their matches with or against imported players are "
                 "known.").classes("ph-muted text-sm")

    dashboard.standing(c, player, t)
    if c.me_id is not None and not me:
        _with_me(c, pid)
    dashboard.rating_over_time(c, t)

    theme.heading("Partners")
    kit.stat_table(metrics.partner_stats(t), PARTNER_COLS, height=420)

    dashboard.latest_matches(t, kit.player_url(pid, "/matches"))


def _with_me(c: kit.Ctx, pid: int) -> None:
    """My record against and with them, and those matches, from my side."""
    theme.heading("With and against me")
    against, together = metrics.head_to_head(c.table(c.me_id), pid)
    if against.empty and together.empty:
        ui.label("You have not played with or against each other in the imported matches.").classes(
            "ph-muted text-sm").mark("no-head-to-head")
        return

    def tile(label: str, part, none: str) -> None:
        if part.empty:
            theme.metric(label, "–", none)
            return
        rec = metrics.record(part)
        theme.metric(label, metrics.wl(part),
                     f"your rating {kit.change_text(rec['net_gain'])} · last on {part['date'].max():%d-%m-%Y}",
                     tone=kit.change_tone(rec["net_gain"]))

    with theme.grid(260):
        tile("You against them", against, "never played against each other")
        tile("You as partners", together, "never played together")
    both = metrics.newest_first(pd.concat([p for p in (against, together) if len(p)]))
    with ui.expansion(f"These {len(both)} matches" if len(both) > 1 else "This match", icon="table_rows",
                      value=len(both) <= 5).classes("w-full ph-card"):
        kit.match_table(both, H2H_COLS, height=420)
