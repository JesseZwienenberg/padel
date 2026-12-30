"""What's new, on top of my Dashboard: what the last import brought. My new matches, what they did to my rating,
records, my place among my players and who moved most. It stays until "Got it", and comes back with the next
import that brings matches (or with /?news=1)."""
from __future__ import annotations

from datetime import timezone

from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme
from padel.pages import match_detail

MATCH_COLS = ["date", "result", "sets", "partner", "opponents", "expected", "gain", "rating_after"]
NAMES = 6           # this many names in "You passed", then "and 4 more"


def card(c: kit.Ctx) -> None:
    seen = kit.load_prefs("news", {"seen": ""})["seen"]
    found = metrics.latest_news(c.raw, None if kit.query("news") else seen or None)
    if found is None:
        return
    mine = metrics.my_news(c.table(c.me_id), found["ids"])
    n, own = len(found["ids"]), mine["matches"]
    day = found["last"].to_pydatetime().replace(tzinfo=timezone.utc).astimezone()      # stored in UTC

    with ui.column().classes("w-full gap-4").mark("news") as box:
        with ui.row().classes("items-center justify-between w-full no-wrap"):
            with ui.element("div"):
                ui.label("What's new").classes("ph-h2").style("margin-top:0")
                ui.label(f"Import of {day:%d-%m-%Y}: {n} match{'' if n == 1 else 'es'}, "
                         + (f"{len(own)} of them yours." if len(own) else "none of them yours.")).classes(
                    "ph-muted text-sm").mark("news-summary")

            def got_it() -> None:
                kit.save_prefs("news", {"seen": found["last"].isoformat()})
                box.delete()
            ui.button("Got it", icon="check", on_click=got_it).props("outline rounded no-caps no-wrap dense").style(
                "padding:4px 14px;white-space:nowrap;flex:none").mark("news-seen")
        if len(own):
            _mine(c, mine)
        old = metrics.old_news(c.raw, c.imports, c.orders, found)
        if old:
            ui.label(f"{len(old)} are older matches of players you imported for the first time. They do not count "
                     "below for who moved or passed whom.").classes("ph-muted text-sm").mark("news-old")
        kit.with_tables(c, lambda t: _others(c, metrics.players_news(t, found["ids"] - old, set(c.mine), c.me_id),
                                             bool(len(own))))
        ui.separator().style("opacity:.15")


def _mine(c: kit.Ctx, mine: dict) -> None:
    own, before, after = mine["matches"], mine["before"], mine["after"]
    net = float(own["gain"].sum())
    with theme.grid():
        theme.metric("Your new matches", metrics.wl(own), f"rating {kit.change_text(net)}", tone=kit.change_tone(net))
        if after is not None and before is not None:
            moved = before - after
            theme.metric("Your rating", f"{after:.2f}" if abs(moved) < 0.00005 else f"{before:.2f} → {after:.2f}",
                         "the same as before" if abs(moved) < 0.00005 else kit.change_text(moved), tone=kit.change_tone(moved),
                         help="After your last match without these matches, and with them.")
    if mine["records"]:
        with theme.grid(260):
            for r in mine["records"]:
                with ui.element("div").classes("ph-card").style("padding:14px 16px") as tile:
                    with ui.row().classes("items-center gap-1 no-wrap"):
                        ui.icon("emoji_events").classes("text-sm").style(f"color:{theme.ACCENT}")
                        ui.label(f"New record: {r['record']}").classes("ph-metric-label")
                    ui.label(str(r["value"])).classes("ph-metric-value ph-num")
                    ui.label((f"was {r['was']} · " if r["was"] else "") + str(r["detail"])).classes("ph-metric-sub")
                if r["match_id"] is not None:
                    tile.classes("ph-tappable").on(
                        "click", lambda _, m=r["match_id"]: match_detail.show(m, c.me_id))
    with ui.expansion(f"Your {len(own)} new matches" if len(own) > 1 else "Your new match", icon="table_rows",
                      value=len(own) <= 5).classes("w-full ph-card"):
        kit.match_table(metrics.newest_first(own), MATCH_COLS, height=420)


def _others(c: kit.Ctx, d: dict, mine: bool) -> None:
    movers = d["movers"]
    if d["place"] is not None and (mine or d["passed"] or d["passed_by"]):
        up = d["place_before"] - d["place"]
        with ui.element("div").classes("ph-card").style("padding:14px 16px").mark("news-place"):
            with ui.row().classes("items-center gap-1 no-wrap"):
                ui.label("Your place among your players").classes("ph-metric-label")
                ui.icon("help_outline").classes("text-sm ph-muted").tooltip(
                    f"Of my players with {metrics.LEADERBOARD_MIN_MATCHES} or more matches, on the rating after everyone's "
                    "last match.")
            ui.label(f"{metrics.ordinal(d['place'])} of {d['n']}").classes("ph-metric-value ph-num")
            text = "the same as before" if not up else f"{'up' if up > 0 else 'down'} from {metrics.ordinal(d['place_before'])}"
            ui.label(text).classes("ph-metric-sub" + (" ph-win" if up > 0 else " ph-loss" if up < 0 else ""))
            _names(c, "You passed", d["passed"])
            _names(c, "Passed you", d["passed_by"])
    if len(movers):
        with ui.expansion("Your players who moved most", icon="swap_vert").classes("w-full ph-card").mark("news-movers"):
            top = movers.head(metrics.NEWS_MOVERS)
            kit.stat_table(top.assign(player=[c.name(p) for p in top["player_id"]]).rename(
                columns={"before": "rating_before", "after": "rating_now", "matches": "new_matches"}),
                ["player", "rating_before", "rating_now", "change", "new_matches"], lead="change")
            some = f"The {len(top)} biggest changes of the {len(movers)} players who moved" if len(movers) > len(top) else \
                "Everyone who moved"
            ui.label(f"{some}, against the last rating known before this import.").classes(
                "ph-muted text-sm").style("padding:8px 2px 0")


def _names(c: kit.Ctx, label: str, ids: list[int]) -> None:
    if not ids:
        return
    with ui.row().classes("items-baseline gap-1 text-sm").style("margin-top:6px;flex-wrap:wrap"):
        ui.label(f"{label}:").classes("ph-muted")
        for i, pid in enumerate(ids[:NAMES]):
            ui.link(c.name(pid), kit.profile_url(pid)).classes("ph-link " + kit.who(pid))
            if i < min(len(ids), NAMES) - 1:
                ui.label("·").classes("ph-muted")
        if len(ids) > NAMES:
            ui.label(f"and {len(ids) - NAMES} more").classes("ph-muted")
