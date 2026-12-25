"""Match explorer: presets, filters and a column picker on the derived match table."""
from __future__ import annotations

from datetime import date

import pandas as pd
from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Match explorer", active="matches"):
        if kit.no_data(c):
            return

        @ui.refreshable
        def body() -> None:
            pid, t = kit.perspective(c)
            if t.empty:
                kit.empty_selection()
                return
            _explorer(t)

        kit.perspective_bar(c, body.refresh)
        body()


def _explorer(t: pd.DataFrame) -> None:
    presets = list(metrics.PRESETS)
    dmin, dmax = t["date"].min().date(), t["date"].max().date()
    available = [col for col in metrics.TABLE_COLUMNS if col not in kit.HIDDEN]
    numeric = [col for col in t.columns if pd.api.types.is_numeric_dtype(t[col])
               and not pd.api.types.is_bool_dtype(t[col]) and col not in kit.HIDDEN and t[col].notna().any()]
    # the filter values; every control writes here and redraws the result
    f = {"preset": presets[0], "result": "All", "from": dmin.isoformat(), "to": dmax.isoformat(),
         "partners": [], "opponents": [], "events": [], "sides": [], "check": False,
         "num_col": None, "lo": None, "hi": None, "cols": {}}
    # the view and the columns chosen per view are remembered; the filters start empty every time
    saved = kit.load_prefs("explorer", {"preset": presets[0], "cols": {}})
    if saved["preset"] in presets:
        f["preset"] = saved["preset"]
    f["cols"] = {p: [col for col in cols if col in available] for p, cols in saved["cols"].items()
                 if p in presets and isinstance(cols, list)}

    def remember() -> None:
        kit.save_prefs("explorer", {"preset": f["preset"], "cols": f["cols"]})

    def default_cols() -> list[str]:
        return metrics.PRESET_COLUMNS.get(f["preset"], metrics.DEFAULT_COLUMNS)

    def filtered() -> pd.DataFrame:
        df = metrics.apply_preset(t, f["preset"])
        if f["result"] == "Won":
            df = df[df["won"]]
        elif f["result"] == "Lost":
            df = df[~df["won"]]
        try:
            lo, hi = date.fromisoformat(f["from"] or dmin.isoformat()), date.fromisoformat(f["to"] or dmax.isoformat())
            df = df[(df["date"].dt.date >= lo) & (df["date"].dt.date <= hi)]
        except ValueError:
            pass
        if f["partners"]:
            df = df[df["partner"].isin(f["partners"])]
        if f["opponents"]:
            df = df[df["opp1"].isin(f["opponents"]) | df["opp2"].isin(f["opponents"])]
        if f["events"]:
            df = df[df["event"].isin(f["events"])]
        if f["sides"]:
            df = df[df["side"].fillna("not set").isin(f["sides"])]
        if f["check"]:
            df = df[df["mismatch"].fillna(False).astype(bool)]
        if f["num_col"]:
            values = kit.shown_values(df, f["num_col"])    # as the table shows it (a change, not a gain)
            if f["lo"] is not None:
                df, values = df[values >= f["lo"]], values[values >= f["lo"]]
            if f["hi"] is not None:
                df = df[values <= f["hi"]]
        return df

    def annotated(match_id: int, fields: dict) -> None:
        """A side or note saved in the match detail: the filters look at this frame."""
        for col, value in fields.items():
            t[col] = t[col].astype(object).where(t["match_id"] != match_id, value)

    @ui.refreshable
    def result() -> None:
        df = filtered()
        if not len(df):
            theme.note("No matches for these filters.")
            return
        rec = metrics.record(df)
        ui.label(f"{rec['matches']} matches · {rec['wins']}-{rec['losses']} · "
                 f"rating change {kit.change_text(rec['net_gain'])}. "
                 "Pick a view to order them, or sort on any column. Tap a match for the details.").classes("ph-muted text-sm").mark(
            "explorer-summary")
        kit.match_table(df, f["cols"].get(f["preset"]) or default_cols(), height=560, on_annotate=annotated)

    @ui.refreshable
    def column_picker() -> None:
        # each preset remembers its own column choice, starting from a short set that fits a phone
        chosen = f["cols"].get(f["preset"]) or default_cols()

        def set_cols(e) -> None:
            f["cols"][f["preset"]] = list(e.value or [])
            remember()
            result.refresh()

        ui.select({col: kit.col_label(col) for col in available}, value=chosen, label="Columns",
                  multiple=True, on_change=set_cols).props("outlined dense use-chips options-dense").classes(
            "w-full")     # no tooltip: on a phone it would cover the first options of the open list

    def bind(key: str, also=None):
        def handler(e) -> None:
            f[key] = e.value
            if key == "preset":
                remember()
            if also:
                also()
            result.refresh()
        return handler

    multi = "outlined dense use-chips options-dense"
    ui.select(presets, value=f["preset"], label="View", on_change=bind("preset", column_picker.refresh)).props(
        "outlined dense options-dense").classes("w-full").style("max-width:460px")

    with ui.expansion("Filters", icon="filter_list").classes("w-full ph-card"):
        with ui.element("div").classes("ph-grid").style("padding:4px 4px 12px;--ph-min-phone:260px"):
            ui.toggle(["All", "Won", "Lost"], value="All", on_change=bind("result")).props(
                "unelevated rounded no-caps")
            with ui.row().classes("items-center gap-2 no-wrap"):
                ui.input("From", value=f["from"], on_change=bind("from")).props(
                    f"outlined dense type=date min={dmin} max={dmax}").classes("grow")
                ui.input("To", value=f["to"], on_change=bind("to")).props(
                    f"outlined dense type=date min={dmin} max={dmax}").classes("grow")
            ui.select(sorted(t["partner"].unique()), label="Partner", multiple=True, with_input=True,
                      on_change=bind("partners")).props(multi)
            ui.select(sorted(set(t["opp1"]) | set(t["opp2"])), label="Opponent", multiple=True, with_input=True,
                      on_change=bind("opponents")).props(multi)
            ui.select(sorted(t["event"].unique()), label="Event", multiple=True, with_input=True,
                      on_change=bind("events")).props(multi)
            ui.select(["L", "R", "not set"], label="Side", multiple=True, on_change=bind("sides")).props(multi)
            ui.select({col: kit.col_label(col) for col in numeric}, label="Numeric column", clearable=True,
                      on_change=bind("num_col")).props("outlined dense options-dense")
            with ui.row().classes("items-center gap-2 no-wrap"):
                ui.number("Minimum", format="%.4f", on_change=bind("lo")).props("outlined dense clearable").classes("grow")
                ui.number("Maximum", format="%.4f", on_change=bind("hi")).props("outlined dense clearable").classes("grow")
            ui.checkbox("Only matches flagged 'check' (reported ≠ predicted)", on_change=bind("check"))

    column_picker()
    result()
