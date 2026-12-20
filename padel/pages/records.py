"""Records: personal bests and low points."""
from __future__ import annotations

from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme


def render() -> None:
    c = kit.ctx()
    with theme.page_shell("Records", active="records"):
        if kit.no_data(c):
            return

        @ui.refreshable
        def body() -> None:
            pid, t = kit.perspective(c)
            if t.empty:
                kit.empty_selection()
                return
            recs = metrics.records(t)
            for title, good in (("Bests", True), ("Low points", False), ("Other", None)):
                group = [r for r in recs if r.get("good") is good]
                if not group:
                    continue
                theme.heading(title)
                with theme.grid(320):
                    for r in group:
                        with theme.card(pad=16):
                            ui.label(r["record"]).classes("ph-metric-label")
                            with ui.row().classes("items-baseline gap-2").style("flex-wrap:wrap"):
                                ui.label(str(r["value"])).classes(
                                    "ph-metric-value ph-num" + (f" ph-{r['tone']}" if r.get("tone") else ""))
                                if r.get("unit"):
                                    ui.label(r["unit"]).classes("ph-metric-sub")
                            ui.label(str(r["detail"])).classes("text-sm ph-muted").style("margin-top:4px")
            ui.label("Rating saved: narrow wins as favourite that cost nothing. Rating missed: good losses "
                     "that earned nothing. Both come from the 'winners never worse, losers never better' "
                     "rule.").classes("ph-muted text-sm")

        kit.perspective_bar(c, body.refresh)
        body()
