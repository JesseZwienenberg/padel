"""Tournaments: every event side by side, and one of them as a story (/events?match=<a match of it>)."""
from __future__ import annotations

import pandas as pd
from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme

KINDS = {"all": "Everything", "tournament": "Tournaments", "league": "Leagues"}
LIST_COLS = ["event", "last", "classes", "reached", "matches", "wins", "losses", "win_pct", "net_gain", "avg_performance"]
MATCH_COLS = ["date", "stage", "result", "sets", "partner", "opponents", "expected", "gain", "rating_after"]


def render() -> None:
    c = kit.ctx()
    wanted = kit.query_ids("match")
    if wanted and not c.raw.empty:
        _story(c, wanted[0], (kit.query_ids("id") or [None])[0])
        return
    with theme.page_shell("Tournaments", active="events"):
        if kit.no_data(c):
            return
        state = kit.load_prefs("events", {"kind": "tournament"})
        if state["kind"] not in KINDS:
            state["kind"] = "tournament"

        @ui.refreshable
        def body() -> None:
            pid, t = kit.perspective(c)
            if t.empty:
                kit.empty_selection()
                return
            _overview(c, pid, metrics.events(t, metrics.walkovers_of(c.raw, pid)), state["kind"])

        def choose(e) -> None:
            state["kind"] = e.value
            kit.save_prefs("events", state)
            body.refresh()

        kit.perspective_bar(c, body.refresh)
        ui.toggle(KINDS, value=state["kind"], on_change=choose).props("unelevated rounded no-caps").mark("events-kind")
        body()


def _overview(c: kit.Ctx, pid: int, ev: pd.DataFrame, kind: str) -> None:
    tournaments = ev[ev["event_type"] == "tournament"]
    show = ev if kind == "all" else ev[ev["event_type"] == kind]
    if show.empty:
        theme.note(f"No {KINDS[kind].lower()} in this selection.")
        return
    if kind != "league" and len(tournaments):
        known = tournaments[tournaments["reached"].map(lambda x: metrics.STAGE_UNKNOWN not in x)]
        far = int((known["reached_rank"] > 1).sum())
        enough = tournaments[tournaments["matches"] >= metrics.EVENT_MIN_MATCHES].dropna(subset=["avg_performance"])
        with theme.grid():
            theme.metric("Tournaments", f"{len(tournaments)}",
                         f"{int(tournaments['wins'].sum())}-{int(tournaments['losses'].sum())} in matches")
            theme.metric("Titles", f"{int(tournaments['titles'].sum())}", "finals won")
            theme.metric("Reached the knock-out", f"{far}", f"of the {len(known)} with known rounds",
                         help="The new match history page of KNLTB often gives no round, so of those tournaments it "
                              "is not known how far you got.")
            net = float(tournaments["net_gain"].sum())
            theme.metric("Rating change", kit.change_text(net), "in all tournaments together", value_tone=kit.change_tone(net))
            if len(enough):
                best = enough.loc[enough["avg_performance"].idxmax()]
                theme.metric("Best played", kit.change_text(best["avg_performance"]),
                             f"per match at {best['event']}, {best['last']:%d-%m-%Y}",
                             value_tone=kit.change_tone(best["avg_performance"]),
                             help=f"The tournament with the best performance per match, of those with at least "
                                  f"{metrics.EVENT_MIN_MATCHES} matches.")
    ui.label(f"{len(show)} event{'' if len(show) == 1 else 's'}, newest first. Tap one for its story.").classes(
        "ph-muted text-sm")
    me = pid == c.me_id
    kit.stat_table(show.assign(_far=-show["reached_rank"]), LIST_COLS, height=620, sort_keys={"reached": "_far"},
                   on_open=lambda key: ui.navigate.to(kit.event_url(key, None if me else pid))).mark("events-table")


def _story(c: kit.Ctx, match_id: int, player_id: int | None) -> None:
    pid = player_id
    if pid is None:
        pid, t = kit.perspective(c)
        if match_id not in set(t["match_id"]) and c.me_id is not None:      # a link from elsewhere: my own side first
            pid = c.me_id
    t = c.table(pid)                    # every season: an event is never cut in half
    story = metrics.event_story(t, match_id, metrics.walkovers_of(c.raw, pid)) if len(t) else None
    if story is None:
        with theme.page_shell("Tournaments", active="events"):
            theme.note("This match is not in this player's matches.")
            ui.link("All tournaments", "/events").classes("ph-link text-sm")
        return
    row, matches = story["row"], story["matches"]
    ui.page_title(f"Padel · {row['event']}")
    days = f"{row['first']:%d-%m-%Y}" + (f" to {row['last']:%d-%m-%Y}" if row["last"] != row["first"] else "")
    clubs = [x for x in metrics.club_names(matches["location"]).dropna().unique()]
    where = clubs[0] if len(clubs) == 1 else f"{len(clubs)} clubs" if clubs else ""
    with theme.page_shell(row["event"], active="events", subtitle=" · ".join(x for x in (days, row["classes"], where) if x)):
        with ui.row().classes("items-center gap-3"):
            ui.button("All tournaments", icon="arrow_back", on_click=lambda: ui.navigate.to("/events")).props(
                "outline rounded dense no-caps")
            if pid != c.me_id:
                with ui.row().classes("items-center gap-1"):
                    ui.label("From the side of").classes("ph-muted text-sm")
                    ui.link(c.name(pid), kit.profile_url(pid)).classes("ph-link text-sm " + kit.who(pid))
        _tiles(c, story)
        parts = story["parts"]
        for part in parts:
            rows = matches[matches["match_id"].isin(part["matches"]["match_id"])]
            theme.heading(part["class"] if len(parts) > 1 else "The matches", _caption(part, len(parts) > 1))
            kit.match_table(rows, MATCH_COLS)


def _caption(part: dict, several: bool) -> str:
    """Who with, how far (when the tiles could not say it) and the walkovers, which have no row."""
    m = part["matches"]
    mates = m["partner"].value_counts()
    text = "With " + (mates.index[0] if len(mates) == 1 else ", ".join(f"{n} ({k})" for n, k in mates.items()))
    if several:
        text = f"{part['reached']} · {metrics.wl(m)} · {text}"
    for w in part["walkovers"].itertuples():
        stage = metrics.match_stage(w.draw, w.round, w.event_type)
        text += f" · walkover {'won' if w.won else 'lost'} on {pd.Timestamp(w.date):%d-%m-%Y}" + (
            f" ({stage.lower()})" if stage != metrics.STAGE_UNKNOWN else "")
    return text + ". Tap a match for the details."


def _tiles(c: kit.Ctx, story: dict) -> None:
    row, matches, best = story["row"], story["matches"], story["best_win"]
    net = float(row["net_gain"])
    minutes = metrics.match_minutes(c.raw, matches).dropna()
    with theme.grid():
        if row["event_type"] != "league":
            parts = story["parts"]
            best_part = max(parts, key=lambda p: p["rank"])
            theme.metric("Reached", best_part["reached"],
                         ", ".join(f"{p['class']} {p['reached'].lower()}" for p in parts) if len(parts) > 1 else
                         "KNLTB's page gives no rounds" if best_part["reached"] == metrics.STAGE_UNKNOWN else None)
        theme.metric("Record", metrics.wl(matches), f"games {int(matches['games_won'].sum())}-{int(matches['games_lost'].sum())}")
        both = pd.notna(row["rating_before"]) and pd.notna(row["rating_after"])
        theme.metric("Rating", f"{row['rating_before']:.2f} → {row['rating_after']:.2f}" if both else "–",
                     f"{kit.change_text(net)} from these matches", tone=kit.change_tone(net))
        above = metrics.wins_above_expected(matches)
        theme.metric("Performance rating", metrics.perf_text(metrics.period_performance(matches)),
                     f"{above:+.1f} wins against expected" if pd.notna(above) else None, help=kit.PERF_HELP)
        if best is not None:
            theme.metric("Best win", f"{best['opp_avg']:.4f}", f"average of {best['opponents']}")
        if len(minutes):
            hours, rest = divmod(int(minutes.sum()), 60)
            theme.metric("Time on court", f"{hours}h {rest:02d}m",
                         f"in {len(minutes)} of {len(matches)} matches" if len(minutes) < len(matches) else None)
