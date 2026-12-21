"""My players: everyone who played with or against me, and the ones I added; the rest is greyed and left
out of the update run and (by default) of the Leaderboard."""
import copy

import pandas as pd
from sqlalchemy import select

from padel import db, importer, metrics
from padel import ui as kit


def mixed(db_url, page, history_page):
    """My own page (Daan) and Olaf's page: Olaf's opponents never played me."""
    with db.session_scope(db_url) as s:
        me = importer.import_page(s, copy.deepcopy(page), "daan.html").owner_player_id
        db.set_setting(s, "me_player_id", me)
        importer.import_page(s, copy.deepcopy(history_page), "olaf.html")
    return me


def test_my_players_are_who_played_with_or_against_me(page, history_page, db_url):
    me = mixed(db_url, page, history_page)
    with db.session_scope(db_url) as s:
        raw = db.load_matches_df(s)
        everyone = set(pd.unique(raw[[f"{x}_id" for x in ("t1p1", "t1p2", "t2p1", "t2p2")]].values.ravel()))
        mine = metrics.my_players(raw, me)
        assert me in mine and mine < everyone
        played = raw[~raw["walkover"]]
        with_me = [{r.t1p1_id, r.t1p2_id, r.t2p1_id, r.t2p2_id} for r in played.itertuples()
                   if me in {r.t1p1_id, r.t1p2_id, r.t2p1_id, r.t2p2_id}]
        assert mine == set().union(*with_me)        # partners and opponents in my played matches, and me
        stranger = min(everyone - mine)
        assert stranger in metrics.my_players(raw, me, {stranger})
        assert metrics.my_players(raw, None) == set()


def test_added_players_are_kept_and_follow_a_merge(db_url):
    with db.session_scope(db_url) as s:
        a, b = db.Player(name="Kees Kwartel"), db.Player(name="Kees Kwartel", member_no="99000999")
        s.add_all([a, b]); s.flush()
        db.set_player_added(s, a.id, True)
        db.set_player_added(s, a.id, True)
        assert db.get_added_players(s) == {a.id}
        importer.merge_players(s, b.id, a.id)
        assert db.get_added_players(s) == {b.id}
        db.set_player_added(s, b.id, False)
        assert db.get_added_players(s) == set()
        db.set_json_setting(s, db.ADDED_PLAYERS_KEY, "garbage")
        assert db.get_added_players(s) == set()


def test_context_orders_my_players_first_and_greys_the_others(page, history_page, db_url, monkeypatch):
    me = mixed(db_url, page, history_page)
    monkeypatch.setattr(db, "database_url", lambda: db_url)
    kit.refresh()
    c = kit.ctx()
    labels = list(c.player_labels())
    flags = [pid in c.mine for pid in labels]
    assert flags == sorted(flags, reverse=True) and not all(flags)      # mine first, then the others
    stranger = labels[-1]
    assert kit.who(stranger) == "ph-other" and kit.who(me) == "" and kit.who(None) == ""
    with db.session_scope(db_url) as s:
        db.set_player_added(s, stranger, True)
    kit.refresh()
    assert stranger in kit.ctx().mine and kit.who(stranger) == ""
    kit.refresh()


def test_update_job_leaves_out_players_who_are_not_mine(page, history_page, db_url):
    me = mixed(db_url, page, history_page)
    with db.session_scope(db_url) as s:
        f = dict(seasons=db.load_player_seasons_df(s), imports=db.load_imports_df(s), raw=db.load_matches_df(s),
                 orders=db.load_orders(s), players=db.load_players_df(s), me_id=me)
        olaf = s.execute(select(db.Player.id).where(db.Player.name == "Olaf Goudvink")).scalar_one()
    ids = list(dict.fromkeys(f["seasons"]["player_id"]))
    entries = metrics.collect_entries(ids, **f, days=0)
    mine = metrics.my_players(f["raw"], me)
    everyone = metrics.update_job(entries)
    only_mine = metrics.update_job(entries, mine if olaf not in mine else mine - {olaf})
    assert only_mine["skipped"]["not_mine"] == 1
    assert "Olaf Goudvink" in [p["name"] for p in everyone["players"]]
    assert "Olaf Goudvink" not in [p["name"] for p in only_mine["players"]]
