"""One match in a dialog, opened by a tap on it in any match list (`kit.match_table`): the four ratings before
and after, how the rating change comes about, what another score would have done, and my side and note."""
from __future__ import annotations

from typing import Callable

from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme


def show(match_id: int, player_id: int, on_annotate: Callable[[int, dict], None] | None = None) -> None:
    """Open the match from `player_id`'s side. `on_annotate(match_id, {field: value})` is called after a side
    or note was saved, so the list it came from can show it."""
    c = kit.ctx()
    d = metrics.match_detail(c.raw, match_id, player_id, c=c.c, formula_from=c.formula_from, win_k=c.win_k)
    if d is None:
        return
    with ui.dialog() as dialog, ui.card().classes("ph-dialog items-stretch").mark("match-detail"):
        with ui.row().classes("w-full items-start justify-between no-wrap"):
            with ui.element("div"):
                with ui.row().classes("items-baseline gap-2"):
                    ui.label("Won" if d["won"] else "Lost").classes(
                        "ph-display text-2xl " + ("ph-win" if d["won"] else "ph-loss"))
                    ui.label(d["sets"]).classes("ph-num text-xl")
                minutes = f"{d['duration_min']:.0f} min" if d["duration_min"] else ""
                ui.link(d["event"], kit.event_url(match_id, player_id)).classes("ph-link text-sm").mark("event-link")
                ui.label(" · ".join(x for x in (f"{d['date']:%d-%m-%Y}", d["draw"], d["round"], d["location"], minutes)
                                    if x)).classes("ph-muted text-sm")
            ui.button(icon="close", color=None, on_click=dialog.close).props(
                'flat round dense aria-label="Close"').mark("match-detail-close")
        _ratings(d)
        if d["expected"] is not None:
            _chances(None if player_id == c.me_id else c.name(player_id), d)
        if d["steps"]:
            _steps(d)
        if d["margins"]:
            _margins(d)
        if c.me_id is not None and any(p["player_id"] == c.me_id for team in d["teams"] for p in team):
            _mine(c, match_id, on_annotate)
    dialog.on("hide", dialog.delete)
    dialog.open()


def _change(gain) -> ui.label:
    tone = kit.change_tone(gain)
    return ui.label(kit.change_text(gain)).classes("ph-num" + (f" ph-{tone}" if tone else ""))


def _ratings(d: dict) -> None:
    with ui.element("div").classes("ph-ratings"):
        for text in ("", "Before", "After", "Change"):
            ui.label(text).classes("ph-head")
        for i, team in enumerate(d["teams"]):
            if i:
                ui.element("div").classes("ph-rule")
            for p in team:
                with ui.element("div").style("overflow-wrap:anywhere"):
                    ui.link(p["name"], kit.profile_url(p["player_id"])).classes("ph-link " + kit.who(p["player_id"]))
                ui.label(kit.format_value(p["before"], "f4")).classes("ph-num")
                ui.label(kit.format_value(p["after"], "f4")).classes("ph-num")
                _change(p["gain"])


def _chances(name: str | None, d: dict) -> None:
    """name: whose side this is, None for me."""
    text = (f"Before the match {'your team' if name is None else 'the team of ' + name} had an expected score of {d['expected']:.0%} and a win chance of "
            f"{d['win_chance']:.0%}.")
    if d["performance"] is not None:
        perf, gain = d["performance"], d["teams"][0][0]["gain"]
        text += f" {'You' if name is None else 'They'} did {'better' if perf >= 0 else 'worse'} than expected."
        if gain is not None and abs(perf - gain) > 0.0002:       # the rule made a difference
            text += (" Without the rule 'winners never get worse, losers never better' the change would have "
                     f"been {kit.change_text(perf)}.")
    ui.label(text).classes("text-sm ph-muted")


def _steps(d: dict) -> None:
    theme.heading("How the change comes about")
    with ui.element("div").classes("ph-steps"):
        for s in d["steps"]:
            with ui.element("div").classes("ph-step"):
                with ui.element("div"):
                    ui.label(s["label"])
                    ui.label(s["how"]).classes("ph-step-how")
                if "gain" in s:
                    _change(s["gain"])
                else:
                    ui.label(s["value"]).classes("ph-num")


def _margins(d: dict) -> None:
    """The change for every other margin, this match's own one marked."""
    with ui.expansion("With another score", icon="calculate").classes("w-full ph-card").mark("match-margins"):
        with ui.element("table").classes("ph-compare ph-margins"):
            with ui.element("tr"):
                for text in ("Margin", "For example", "If won", "If lost"):
                    with ui.element("th"):
                        ui.label(text)
            for m in d["margins"]:
                with ui.element("tr").classes("ph-played" if m["played"] else ""):
                    for text in (str(m["margin"]), m["score"]):
                        with ui.element("td"):
                            ui.label(text)
                    for gain in (m["gain_if_won"], m["gain_if_lost"]):
                        with ui.element("td"):
                            _change(gain)
        ui.label("The margin is the winner's games minus the loser's; the marked line is the margin of this "
                 "match. Every score with the same margin gives the same change.").classes(
            "ph-muted text-sm").style("padding:10px 2px 4px")


def _mine(c: kit.Ctx, match_id: int, on_annotate) -> None:
    a = c.annotations[(c.annotations["match_id"] == match_id) & (c.annotations["player_id"] == c.me_id)]
    side, note = (a["side"].iloc[0], a["note"].iloc[0]) if len(a) else (None, None)
    saved = {"note": note if kit.is_set(note) else None}

    def save(**fields) -> None:
        kit.set_annotation(match_id, c.me_id, **fields)
        if on_annotate is not None:
            on_annotate(match_id, fields)

    def save_note() -> None:            # when the field is left, not on every letter
        text = (field.value or "").strip() or None
        if text != saved["note"]:
            saved["note"] = text
            save(note=text)

    theme.heading("My side and note")
    with ui.row().classes("items-center gap-3"):
        ui.toggle({"L": "Left", "R": "Right"}, value=side if side in ("L", "R") else None, clearable=True,
                  on_change=lambda e: save(side=e.value)).props("unelevated rounded no-caps").mark("match-side")
    field = ui.textarea("Note", value=saved["note"] or "").props("outlined autogrow dense").classes(
        "w-full").on("blur", save_note).mark("match-note")
