"""Annotations: playing side per match, player genders, notes. Stored apart from imported data."""
from __future__ import annotations

import pandas as pd
from nicegui import ui

from padel import db, metrics
from padel import ui as kit
from padel.core import theme

PER_PAGE = 20
TABS = ["Sides (L/R)", "Genders", "Notes & exclusions"]


def render() -> None:
    state = {"tab": TABS[0], "only_todo": True, "side_page": 1, "search": "", "gender_page": 1, "match": None}
    with theme.page_shell("Annotations", active="annotations",
                          subtitle="Everything here is manual and is never overwritten by a re-import."):

        @ui.refreshable
        def body() -> None:
            c = kit.ctx()     # reloaded on every refresh, so saved changes show up
            if kit.no_data(c):
                return
            with ui.tabs(value=state["tab"], on_change=lambda e: state.update(tab=e.value)).props(
                    "dense no-caps align=left").classes("w-full") as tabs:
                for name in TABS:
                    ui.tab(name)
            with ui.tab_panels(tabs, value=state["tab"]).classes("w-full"):
                with ui.tab_panel(TABS[0]):
                    _sides(c, state, body.refresh)
                with ui.tab_panel(TABS[1]):
                    _genders(c, state)
                with ui.tab_panel(TABS[2]):
                    _notes(c, state, body.refresh)

        body()


def _need_me() -> None:
    theme.note("Set who 'me' is on the Settings page first.")


def _pager(n_rows: int, state: dict, key: str, redraw) -> int:
    """Previous / next buttons when there is more than one page. Returns the current page."""
    pages = max(1, -(-n_rows // PER_PAGE))
    state[key] = min(max(1, state[key]), pages)
    if pages > 1:
        def go(step: int) -> None:
            state[key] += step
            redraw()

        with ui.row().classes("items-center gap-2"):
            ui.button(icon="chevron_left", on_click=lambda: go(-1)).props("flat round dense").set_enabled(
                state[key] > 1)
            ui.label(f"Page {state[key]} of {pages}").classes("text-sm ph-muted")
            ui.button(icon="chevron_right", on_click=lambda: go(1)).props("flat round dense").set_enabled(
                state[key] < pages)
    return state[key]


def _sides(c: kit.Ctx, state: dict, reload) -> None:
    me = c.me_id
    if me is None:
        _need_me()
        return
    t = c.table(me, drop_excluded=False).pipe(metrics.newest_first)
    todo = t[t["side"].isna()]

    def save_side(match_id: int, value) -> None:
        with db.session_scope() as s:
            db.upsert_annotation(s, match_id, int(me), side=value)
        kit.refresh()

    @ui.refreshable
    def rows() -> None:
        shown = todo if state["only_todo"] else t
        page = _pager(len(shown), state, "side_page", rows.refresh)
        if shown.empty:
            theme.note("Every match has a side.", "ok")
        for r in shown.iloc[(page - 1) * PER_PAGE: page * PER_PAGE].itertuples():
            with theme.card(pad=10, cls="w-full"):
                with ui.row().classes("items-center justify-between gap-3 w-full no-wrap"):
                    with ui.column().classes("gap-0").style("min-width:0"):
                        ui.label(f"{r.date:%d-%m-%Y} · {r.result} {r.sets} · with {r.partner}").classes("text-sm")
                        ui.label(f"vs {r.opponents} · {r.event}").classes("text-xs ph-muted")
                    ui.toggle(["L", "R"], value=r.side if r.side in ("L", "R") else None, clearable=True,
                              on_change=lambda e, mid=int(r.match_id): save_side(mid, e.value)).props(
                        "unelevated rounded")

    def set_only(e) -> None:
        state["only_todo"], state["side_page"] = e.value, 1
        rows.refresh()

    with ui.row().classes("items-center justify-between w-full"):
        ui.switch(f"Only matches without a side ({len(todo)} of {len(t)})", value=state["only_todo"],
                  on_change=set_only)
        ui.button("Reload list", icon="refresh", on_click=reload).props("flat dense no-caps")
    rows()


def _gender_list(c: kit.Ctx) -> pd.DataFrame:
    """Players sorted for the gender list: in a flagged match first, then without a gender."""
    counts = c.match_counts()
    flagged_ids: set[int] = set()
    if c.me_id is not None:
        tm = c.table(c.me_id, drop_excluded=False)
        for col in ("partner_id", "opp1_id", "opp2_id"):
            flagged_ids |= set(tm.loc[tm["mismatch"].fillna(False).astype(bool), col])
    p = c.players.copy()
    p["matches"] = p["player_id"].map(counts).fillna(0).astype(int)
    p["flagged"] = p["player_id"].isin(flagged_ids)
    p["unknown"] = ~p["gender"].isin(["M", "F"])
    return p.sort_values(["flagged", "unknown", "matches", "name"], ascending=[False, False, False, True])


def _gender_status(r) -> str:
    if r.gender_source == "manual":
        return "set by hand"
    if r.gender_source == "inferred":
        return f"inferred: {r.gender_reason}"
    return "unknown"


def _genders(c: kit.Ctx, state: dict) -> None:
    ui.label("Only needed for matches where the two teams have a different number of women. Most genders "
             "are inferred from the draws (HD / Heren = men, DD / Dames = women, a mixed partner is the "
             "opposite). Tap to override; what you set by hand always wins, and clearing it falls back "
             "to the inferred value. Players in matches flagged 'check' are listed first, then players "
             "without a gender.").classes("ph-muted text-sm")

    @ui.refreshable
    def rows() -> None:
        p = _gender_list(kit.ctx())     # fresh after every save
        shown = p[p["name"].str.contains(state["search"], case=False, regex=False)] if state["search"] else p
        page = _pager(len(shown), state, "gender_page", rows.refresh)
        for r in shown.iloc[(page - 1) * PER_PAGE: page * PER_PAGE].itertuples():
            with ui.row().classes("items-center justify-between gap-3 w-full no-wrap").style(
                    "border-bottom:1px solid var(--ph-line);padding:4px 2px"):
                with ui.column().classes("gap-0").style("min-width:0"):
                    ui.label(r.name).classes("text-sm")
                    ui.label(f"{r.matches} match{'es' if r.matches != 1 else ''}"
                             + (" · in a flagged match" if r.flagged else "")
                             + f" · {_gender_status(r)}").classes("text-xs ph-muted")
                ui.toggle(["M", "F"], value=r.gender if r.gender in ("M", "F") else None, clearable=True,
                          on_change=lambda e, i=int(r.player_id): save_gender(i, e.value)).props(
                    "unelevated rounded" + ("" if r.gender_source == "manual" else " outline")).classes("ph-tap")

    def save_gender(player_id: int, value) -> None:
        with db.session_scope() as s:
            db.set_player_gender(s, player_id, value)
        kit.refresh()
        rows.refresh()      # clearing a manual value shows the inferred one again

    def search(e) -> None:
        state["search"], state["gender_page"] = e.value or "", 1
        rows.refresh()

    ui.input("Search player", value=state["search"], on_change=search).props(
        "outlined dense clearable debounce=300").classes("w-full").style("max-width:460px")
    with theme.card(pad=12, cls="w-full"):
        rows()


def _notes(c: kit.Ctx, state: dict, reload) -> None:
    me = c.me_id
    if me is None:
        _need_me()
        return
    t = c.table(me, drop_excluded=False).pipe(metrics.newest_first)
    opts = {int(r.match_id): f"{r.date:%d-%m-%Y} · {r.result} {r.sets} · vs {r.opponents}" for r in t.itertuples()}
    if state["match"] not in opts:
        state["match"] = next(iter(opts))

    @ui.refreshable
    def form() -> None:
        mid = state["match"]
        row = t[t["match_id"] == mid].iloc[0]
        note = ui.textarea("Note", value=row["note"] if kit.is_set(row["note"]) else "").props(
            "outlined autogrow").classes("w-full")
        exclude = ui.checkbox("Exclude this match from the analysis", value=bool(row["exclude"]))

        def save() -> None:
            with db.session_scope() as s:
                db.upsert_annotation(s, mid, int(me), note=(note.value or "").strip() or None,
                                     exclude=bool(exclude.value))
            kit.refresh()
            ui.notify("Saved.", type="positive")
            reload()

        ui.button("Save", on_click=save).props("unelevated rounded")

    def pick(e) -> None:
        state["match"] = e.value
        form.refresh()

    ui.select(opts, value=state["match"], label="Match", with_input=True, on_change=pick).props(
        "outlined dense options-dense").classes("w-full")
    form()
    noted = t[t["note"].notna() | t["exclude"].astype(bool)]
    if len(noted):
        theme.heading("Matches with a note or exclusion")
        kit.table(noted, ["date", "result", "sets", "opponents", "note", "exclude"])
