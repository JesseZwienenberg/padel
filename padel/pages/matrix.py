"""The head-to-head view of the Leaderboard: who beat whom, or who won with whom, as a grid of players."""
from __future__ import annotations

from nicegui import ui

from padel import metrics
from padel import ui as kit
from padel.core import theme

CAPTION = ("Each row is one player's record against the players in the columns, numbered in the same order "
           "(strongest rating first). Tap a record for the matches.")
KINDS = {"against": "Against each other", "together": "As partners"}
MATCH_COLS = ["date", "result", "sets", "partner", "opponents", "gain"]


def section(c: kit.Ctx) -> None:
    kit.with_tables(c, lambda t: _matrix(c, t))


def _matrix(c: kit.Ctx, t) -> None:
    f = kit.load_prefs("matrix", {"kind": "against", "size": 12, "group": None})
    groups = c.groups or {}
    if f["group"] not in groups:
        f["group"] = None
    if f["size"] not in metrics.MATRIX_SIZES:
        f["size"] = 12
    if f["kind"] not in KINDS:
        f["kind"] = "against"

    def set_value(key: str):
        def handler(e) -> None:
            f[key] = e.value
            kit.save_prefs("matrix", f)
            grid.refresh()
        return handler

    @ui.refreshable
    def grid() -> None:
        together = f["kind"] == "together"
        if f["group"] in groups:
            who = set(groups[f["group"]]["members"])
        else:
            who = set(c.mine) if c.me_id is not None else set(int(p) for p in t["player_id"].unique())
        ids = metrics.matrix_players(t, who, f["size"], together)
        if len(ids) < 2:
            theme.note("No two of these players have met in the imported matches.")
            return
        board = c.leaderboard(1, ids).set_index("player_id")      # strongest first
        ids = [int(p) for p in board.index]
        cells = metrics.head_to_head_matrix(t, ids, together)
        ui.label(f"The {len(ids)} players "
                 + (f"of group '{groups[f['group']]['name']}'" if f["group"] in groups else
                    "among my players" if c.me_id is not None else "in the database")
                 + f" who played {'with' if together else 'against'} each other most.").classes(
            "ph-muted text-sm").mark("matrix-summary")
        _table(c, ids, dict(zip(ids, board["player"])), cells, together)

    with ui.row().classes("items-center gap-3 w-full").style("flex-wrap:wrap"):
        ui.toggle(KINDS, value=f["kind"], on_change=set_value("kind")).props("unelevated rounded no-caps dense").mark(
            "matrix-kind")
        ui.select({n: f"{n} players" for n in metrics.MATRIX_SIZES}, value=f["size"], label="Show",
                  on_change=set_value("size")).props("outlined dense options-dense").style("width:130px").mark(
            "matrix-size")
        if groups:
            ui.select({gid: g["name"] for gid, g in groups.items()}, value=f["group"], label="Group", clearable=True,
                      on_change=set_value("group")).props("outlined dense options-dense").style("width:200px").tooltip(
                "The players of a group made on the Scouting page instead of my players.")
    grid()


def _table(c: kit.Ctx, ids: list[int], names: dict[int, str], cells: dict, together: bool) -> None:
    """The grid: a table with one column per player, numbered; a row's own column is blank."""
    left = {"align": "left", "sortable": False}
    columns = [{"name": "player", "field": "player", "label": "Player", **left},
               {"name": "all", "field": "all", "label": "All", "align": "center", "sortable": False}]
    columns += [{"name": f"p{b}", "field": f"p{b}", "label": str(i), "align": "center", "sortable": False,
                 "help": names[b], "_b": b} for i, b in enumerate(ids, 1)]
    rows = []
    for i, a in enumerate(ids, 1):
        mine = [cells[(a, b)] for b in ids if (a, b) in cells]
        row = {"_i": i, "_id": a, "_who": kit.who(a), "_me": a == c.me_id, "player": names[a],
               "all": f"{sum(w for w, _ in mine)}-{sum(l for _, l in mine)}"}
        for b in ids:
            w, l = cells.get((a, b), (0, 0))
            row[f"p{b}"] = "" if a == b else f"{w}-{l}" if w + l else "·"
            row[f"_t{b}"] = "ph-self" if a == b else "ph-none" if not w + l else "ph-win" if w > l else \
                "ph-loss" if l > w else ""
        rows.append(row)
    t = ui.table(columns=columns, rows=rows, row_key="_i", pagination=0).props(
        "flat dense hide-bottom :table-row-class-fn=\"r => r._me ? 'ph-sel' : ''\"").classes(
        "ph-table ph-ranked ph-matrix").mark("matrix-table")
    t.add_slot("header-cell", '<q-th :props="props">{{ props.col.label }}'
                              '<q-tooltip v-if="props.col.help">{{ props.col.help }}</q-tooltip></q-th>')
    t.add_slot("body-cell", """
        <q-td :props="props" :class="[props.row['_t' + props.col._b], /\\d-/.test(props.value) ? 'ph-tappable' : '']"
          @click="/\\d-/.test(props.value) && $parent.$emit('meet', [props.row._id, props.col._b])">{{ props.value }}</q-td>""")
    t.add_slot("body-cell-all", '<q-td :props="props">{{ props.value }}</q-td>')
    t.add_slot("body-cell-player", """
        <q-td :props="props"><span class="ph-rank">{{ props.row._i }}</span><a :class="['ph-link', props.row._who]"
          :href="'/player?id=' + props.row._id">{{ props.value }}</a></q-td>""")
    t.on("meet", lambda e: _meetings(c, *(int(x) for x in e.args), names, together))


def _meetings(c: kit.Ctx, a: int, b: int, names: dict[int, str], together: bool) -> None:
    """The matches behind one record, from the row player's side."""
    against, partners = metrics.head_to_head(c.table(a), b)
    part = partners if together else against
    with ui.dialog() as dialog, ui.card().classes("ph-dialog items-stretch").style("width:min(900px, 94vw)").mark(
            "matrix-matches"):
        with ui.row().classes("w-full items-start justify-between no-wrap"):
            with ui.element("div"):
                ui.label(f"{names[a]} {'with' if together else 'against'} {names[b]}").classes("ph-h2").style("margin-top:0")
                ui.label(f"{metrics.wl(part)} · rating change {kit.change_text(part['gain'].sum())} for {names[a]}").classes(
                    "ph-muted text-sm")
            ui.button(icon="close", color=None, on_click=dialog.close).props('flat round dense aria-label="Close"')
        kit.match_table(metrics.newest_first(part), MATCH_COLS)
    dialog.on("hide", dialog.delete)
    dialog.open()
