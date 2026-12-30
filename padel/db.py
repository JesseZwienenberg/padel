"""Database models and access helpers (SQLAlchemy 2.x). No UI imports.

SQLite in ``data/`` locally, Postgres (Neon) in production: set DATABASE_URL.
The schema is created and changed by Alembic only (``padel/migrations``); it
runs the first time an engine is made. After changing a model, add a migration
(see CLAUDE.md).
"""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Iterator

import pandas as pd
from sqlalchemy import (JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text,
                        UniqueConstraint, create_engine, select)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from padel import genders
from padel.core import config
from padel.core import db as core_db

DEFAULT_FORMULA_FROM_SEASON = "2025 - 2026"


class Base(DeclarativeBase):
    pass


class Player(Base):
    __tablename__ = "players"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_guid: Mapped[str | None] = mapped_column(String(36), unique=True)   # old Rating tab (player-profile/<guid>)
    member_no: Mapped[str | None] = mapped_column(String(20), unique=True)
    # KNLTB profile id from the match history page (profiel.knltb.nl/profiel/<id>); the page shows no
    # member numbers, so this is how its players are recognised on the next import
    profile_id: Mapped[str | None] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    gender: Mapped[str | None] = mapped_column(String(1))          # manual: 'M' / 'F' (see effective_genders)
    notes: Mapped[str | None] = mapped_column(Text)
    # latest page header seen for this player
    level: Mapped[int | None] = mapped_column(Integer)
    next_level: Mapped[int | None] = mapped_column(Integer)
    next_level_from: Mapped[str | None] = mapped_column(String(20))
    current_rating: Mapped[float | None] = mapped_column(Float)
    header_seen_at: Mapped[datetime | None] = mapped_column(DateTime)


class Match(Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_match_id: Mapped[str | None] = mapped_column(String(64), unique=True)  # the site exposes none (yet)
    dedupe_key: Mapped[str] = mapped_column(String(200), unique=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    season: Mapped[str] = mapped_column(String(40), index=True)
    event_name: Mapped[str] = mapped_column(String(300))
    draw: Mapped[str | None] = mapped_column(String(300))
    round: Mapped[str | None] = mapped_column(String(100))
    match_code: Mapped[str | None] = mapped_column(String(40))
    event_type: Mapped[str | None] = mapped_column(String(20))
    location: Mapped[str | None] = mapped_column(String(300))
    duration_min: Mapped[int | None] = mapped_column(Integer)
    score_text: Mapped[str] = mapped_column(String(60), default="")
    sets: Mapped[list] = mapped_column(JSON, default=list)        # [[team1 games, team2 games], ...]
    team1_p1: Mapped[int] = mapped_column(ForeignKey("players.id"))
    team1_p2: Mapped[int] = mapped_column(ForeignKey("players.id"))
    team2_p1: Mapped[int] = mapped_column(ForeignKey("players.id"))
    team2_p2: Mapped[int] = mapped_column(ForeignKey("players.id"))
    team1_p1_rating: Mapped[float | None] = mapped_column(Float)
    team1_p2_rating: Mapped[float | None] = mapped_column(Float)
    team2_p1_rating: Mapped[float | None] = mapped_column(Float)
    team2_p2_rating: Mapped[float | None] = mapped_column(Float)
    team1_name: Mapped[str | None] = mapped_column(String(200))
    team2_name: Mapped[str | None] = mapped_column(String(200))
    winner: Mapped[int | None] = mapped_column(Integer)           # 1 / 2
    # change of the WINNERS' rating number as reported (<= 0); the losers get the opposite
    reported_change: Mapped[float | None] = mapped_column(Float)
    walkover: Mapped[bool] = mapped_column(Boolean, default=False)
    # a team retired ("Opgave"); None = not known (imported before this was parsed)
    retired: Mapped[bool | None] = mapped_column(Boolean)
    source_order: Mapped[int | None] = mapped_column(Integer)     # order on the first page it came from
    # the page showed no date for this match; `date` is that of another match of the same event
    date_inferred: Mapped[bool | None] = mapped_column(Boolean)
    # when the match came in, or got its result or rating later (UTC); empty for matches from before 25-12-2026
    news_at: Mapped[datetime | None] = mapped_column(DateTime)


class PlayerMatchOrder(Base):
    """Order of a match in one player's own rating list (0 = first of the season)."""
    __tablename__ = "player_match_order"
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), primary_key=True)
    source_order: Mapped[int] = mapped_column(Integer)


class PlayerSeason(Base):
    __tablename__ = "player_seasons"
    __table_args__ = (UniqueConstraint("player_id", "season"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"))
    season: Mapped[str] = mapped_column(String(40))
    snapshot_guid: Mapped[str | None] = mapped_column(String(36))
    start_rating: Mapped[float | None] = mapped_column(Float)
    end_rating: Mapped[float | None] = mapped_column(Float)
    n_matches: Mapped[int | None] = mapped_column(Integer)
    level: Mapped[int | None] = mapped_column(Integer)
    next_level: Mapped[int | None] = mapped_column(Integer)


class Import(Base):
    __tablename__ = "imports"
    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(300))
    imported_at: Mapped[datetime] = mapped_column(DateTime)
    owner_player_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"))
    season: Mapped[str | None] = mapped_column(String(40))
    n_matches: Mapped[int] = mapped_column(Integer, default=0)
    n_new: Mapped[int] = mapped_column(Integer, default=0)
    validation_report: Mapped[dict | None] = mapped_column(JSON)


class MatchAnnotation(Base):
    """Manual data. Kept in its own table so re-imports never touch it."""
    __tablename__ = "match_annotations"
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), primary_key=True)
    side: Mapped[str | None] = mapped_column(String(1))            # 'L' / 'R'
    note: Mapped[str | None] = mapped_column(Text)
    exclude: Mapped[bool] = mapped_column(Boolean, default=False)


class Group(Base):
    """A named list of players: a tournament category, a club, 'people I know'. Made by hand, or
    from a saved tournament category page (then it also has a roster, see GroupRoster)."""
    __tablename__ = "groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime)
    roster_at: Mapped[datetime | None] = mapped_column(DateTime)       # when the category page was imported
    starts_on: Mapped[date | None] = mapped_column(Date)               # first day of the tournament
    # its groups (Groep A, B, ...) as JSON: a list of parser.DrawPage.to_json() plus "read_at"
    draws: Mapped[str | None] = mapped_column(Text)


class GroupMember(Base):
    __tablename__ = "group_members"
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), primary_key=True)


class GroupRoster(Base):
    """One registered player of a tournament category, as on the saved category page. Kept by name:
    most of them are not in `players` until a page with their matches is imported, so the link to a
    player is made on load (metrics.roster_table), never stored."""
    __tablename__ = "group_roster"
    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), index=True)
    team: Mapped[int] = mapped_column(Integer)                          # 1, 2, ... in the order of the page
    slot: Mapped[int] = mapped_column(Integer)                          # 1 or 2 within the team
    name: Mapped[str] = mapped_column(String(120))
    club: Mapped[str | None] = mapped_column(String(120))
    rating: Mapped[float | None] = mapped_column(Float)                 # as listed on the page
    seed: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str | None] = mapped_column(String(60))              # "Hoofdschema", "Reservelijst"
    url: Mapped[str | None] = mapped_column(Text)                       # the player's page in the tournament
    # From the browser script run on the category page (none from a page saved by hand): their MijnKNLTB
    # profile, the member number in their matches, and those matches as JSON (parser.PlayedMatch.to_json),
    # to find them in the database or on profiel.knltb.nl through the people they played (metrics.match_roster)
    profile_guid: Mapped[str | None] = mapped_column(String(36))
    member_no: Mapped[str | None] = mapped_column(String(20))
    played: Mapped[str | None] = mapped_column(Text)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text)


class LevelBoundary(Base):
    """Weakest (highest) rating that still belongs to `level` in `year`. User-configured."""
    __tablename__ = "level_boundaries"
    __table_args__ = (UniqueConstraint("year", "level"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    year: Mapped[int] = mapped_column(Integer)
    level: Mapped[int] = mapped_column(Integer)
    max_rating: Mapped[float] = mapped_column(Float)


# ------------------------------------------------------------------ engine / session

def database_url() -> str:
    return core_db.normalize_url(os.environ.get("DATABASE_URL") or config.default_database_url())


_engines: dict[str, object] = {}


def get_engine(url: str | None = None):
    url = url or database_url()
    if url not in _engines:
        kwargs = {"pool_pre_ping": True}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
        engine = create_engine(url, **kwargs)
        core_db.upgrade(engine)
        _engines[url] = engine
    return _engines[url]


@contextmanager
def session_scope(url: str | None = None) -> Iterator[Session]:
    session = sessionmaker(bind=get_engine(url), expire_on_commit=False)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ------------------------------------------------------------------ settings

def get_setting(session: Session, key: str, default: str | None = None) -> str | None:
    row = session.get(Setting, key)
    return row.value if row and row.value is not None else default


def set_setting(session: Session, key: str, value) -> None:
    row = session.get(Setting, key)
    value = None if value is None else str(value)
    if row:
        row.value = value
    else:
        session.add(Setting(key=key, value=value))


def get_json_setting(session: Session, key: str, default=None):
    """A setting stored as JSON (the remembered state of a page, a list, ...); `default` when it is
    missing or unreadable."""
    raw = get_setting(session, key)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def set_json_setting(session: Session, key: str, value) -> None:
    set_setting(session, key, json.dumps(value))


ADDED_PLAYERS_KEY = "my_players_added"


def get_added_players(session: Session) -> set[int]:
    """The players added to "my players" by hand (the star on their Dashboard); the ones you played with
    are in it anyway (`metrics.my_players`)."""
    value = get_json_setting(session, ADDED_PLAYERS_KEY, [])
    return {int(x) for x in value if isinstance(x, int) or str(x).isdigit()} if isinstance(value, list) else set()


def set_player_added(session: Session, player_id: int, added: bool) -> None:
    ids = get_added_players(session)
    ids = ids | {int(player_id)} if added else ids - {int(player_id)}
    set_json_setting(session, ADDED_PLAYERS_KEY, sorted(ids))


EMPTY_HISTORY_KEY = "collect_empty"


def get_empty_histories(session: Session) -> dict[int, date]:
    """{player id: the day}: players whose match history was read and had no matches. Nothing is stored of such a
    player, so without this "More players" would offer them again every time."""
    value = get_json_setting(session, EMPTY_HISTORY_KEY, {})
    out = {}
    for pid, day in (value.items() if isinstance(value, dict) else ()):
        try:
            out[int(pid)] = date.fromisoformat(day)
        except (TypeError, ValueError):
            continue
    return out


def add_empty_histories(session: Session, found: list[tuple[str | None, str]], today: date) -> None:
    """Remember the players (profile id, name) of `parser.players_without_matches`: by profile id, else the one
    stored player of that name without a link. Someone who is not stored is left alone."""
    kept = get_empty_histories(session)
    for profile_id, name in found:
        rows = session.execute(select(Player.id).where(Player.profile_id == profile_id)).scalars().all() if profile_id else []
        rows = rows or session.execute(select(Player.id).where(
            Player.name == name, Player.profile_id.is_(None))).scalars().all()
        if len(rows) == 1:
            kept[rows[0]] = today
    set_json_setting(session, EMPTY_HISTORY_KEY, {str(pid): day.isoformat() for pid, day in kept.items()})


_GENDER_KEYS = {"c1": "gender_constant", "c2": "gender_constant_2", "c3": "gender_constant_3"}


def get_gender_constants(session: Session) -> tuple[float, float, float]:
    """(c1, c2, c3) for 1 v 0, 2 v 0 and 2 v 1 women, see `rating.gender_bonus`. c2 and c3 fall
    back to c1 when they were never set (the single constant of older versions)."""
    c1 = float(get_setting(session, _GENDER_KEYS["c1"], "0") or 0)
    return (c1, float(get_setting(session, _GENDER_KEYS["c2"], str(c1)) or 0),
            float(get_setting(session, _GENDER_KEYS["c3"], str(c1)) or 0))


def gender_constants_set(session: Session) -> tuple[bool, bool, bool]:
    """Whether c1, c2 and c3 were ever saved; one that was not falls back (see `get_gender_constants`)."""
    return tuple(get_setting(session, _GENDER_KEYS[k]) is not None for k in ("c1", "c2", "c3"))


def set_gender_constants(session: Session, c1: float | None = None, c2: float | None = None,
                         c3: float | None = None) -> None:
    """Set any of the constants; one that is not passed keeps its value."""
    for name, value in (("c1", c1), ("c2", c2), ("c3", c3)):
        if value is not None:
            set_setting(session, _GENDER_KEYS[name], value)


def get_win_chance_k(session: Session) -> float:
    """Slope of the win-chance curve (`rating.win_chance`); the default until it is refitted on Data checks."""
    from padel import rating
    try:
        k = float(get_setting(session, "win_chance_k", "") or rating.WIN_CHANCE_K)
    except ValueError:
        k = rating.WIN_CHANCE_K
    return k if k > 0 else rating.WIN_CHANCE_K


def get_wins_above_basis(session: Session) -> str:
    """What 'wins above expected' is counted against: 'win_chance' (default) or 'expected_score'."""
    v = get_setting(session, "wins_above_basis", "win_chance")
    return v if v in ("win_chance", "expected_score") else "win_chance"


def get_me_id(session: Session) -> int | None:
    v = get_setting(session, "me_player_id")
    return int(v) if v else None


def get_formula_from_season(session: Session) -> str:
    return get_setting(session, "formula_from_season", DEFAULT_FORMULA_FROM_SEASON)


# ------------------------------------------------------------------ loading for analysis

SLOTS = ["t1p1", "t1p2", "t2p1", "t2p2"]
_SLOT_COLS = {"t1p1": "team1_p1", "t1p2": "team1_p2", "t2p1": "team2_p1", "t2p2": "team2_p2"}


def effective_genders(session: Session) -> dict[int, tuple[str | None, str | None, str | None]]:
    """{player_id: (gender, source, reason)}: the manual gender if set, else the one inferred from
    the draws (see `genders.infer`). source is 'manual', 'inferred' or None. Inferred values are
    never stored, so they can never overwrite a manual one."""
    players = session.execute(select(Player)).scalars().all()
    manual = {p.id: p.gender for p in players if p.gender in ("M", "F")}
    rows = session.execute(select(Match.draw, Match.event_name, Match.team1_p1, Match.team1_p2,
                                  Match.team2_p1, Match.team2_p2)).all()
    inferred = genders.infer((genders.MatchTeams(r[0], r[1], (r[2], r[3]), (r[4], r[5])) for r in rows),
                             manual=manual, names={p.id: p.name for p in players})
    out = {}
    for p in players:
        if p.id in manual:
            out[p.id] = (manual[p.id], "manual", None)
        elif p.id in inferred:
            out[p.id] = (inferred[p.id].gender, "inferred", inferred[p.id].reason)
        else:
            out[p.id] = (None, None, None)
    return out


def load_players_df(session: Session) -> pd.DataFrame:
    """One row per player. `gender` is the effective one (manual, else inferred); `gender_manual`
    is what was entered by hand."""
    rows = session.execute(select(Player)).scalars().all()
    eff = effective_genders(session)
    return pd.DataFrame([{
        "player_id": p.id, "name": p.name, "member_no": p.member_no, "profile_guid": p.profile_guid,
        "profile_id": p.profile_id,
        "gender": eff[p.id][0], "gender_manual": p.gender, "gender_source": eff[p.id][1],
        "gender_reason": eff[p.id][2], "notes": p.notes, "level": p.level, "next_level": p.next_level,
        "next_level_from": p.next_level_from, "current_rating": p.current_rating,
        "header_seen_at": p.header_seen_at,
    } for p in rows], columns=["player_id", "name", "member_no", "profile_guid", "profile_id", "gender", "gender_manual",
                               "gender_source", "gender_reason", "notes",
                               "level", "next_level", "next_level_from", "current_rating", "header_seen_at"])


def load_matches_df(session: Session) -> pd.DataFrame:
    """One row per stored match with the four players' ids, names, genders and ratings.
    Genders are the effective ones: manual, else inferred from the draws."""
    players = {p.id: p for p in session.execute(select(Player)).scalars()}
    eff = effective_genders(session)
    out = []
    for m in session.execute(select(Match)).scalars():
        row = {
            "match_id": m.id, "date": m.date, "season": m.season, "event_name": m.event_name,
            "draw": m.draw or "", "round": m.round or "", "match_code": m.match_code or "",
            "event_type": m.event_type, "location": m.location or "", "duration_min": m.duration_min,
            "sets": [tuple(s) for s in (m.sets or [])], "winner": m.winner,
            "reported_change": m.reported_change, "walkover": bool(m.walkover), "retired": m.retired,
            "source_order": m.source_order, "date_inferred": bool(m.date_inferred), "news_at": m.news_at,
        }
        for slot, col in _SLOT_COLS.items():
            pid = getattr(m, col)
            p = players.get(pid)
            row[f"{slot}_id"] = pid
            row[f"{slot}_name"] = p.name if p else "?"
            row[f"{slot}_gender"] = eff[pid][0] if pid in eff else None
            row[f"{slot}_rating"] = getattr(m, f"{col}_rating")
        out.append(row)
    return pd.DataFrame(out)


def load_orders(session: Session) -> dict[int, dict[int, int]]:
    """{player_id: {match_id: source_order}}"""
    out: dict[int, dict[int, int]] = {}
    for o in session.execute(select(PlayerMatchOrder)).scalars():
        out.setdefault(o.player_id, {})[o.match_id] = o.source_order
    return out


def load_annotations_df(session: Session) -> pd.DataFrame:
    rows = session.execute(select(MatchAnnotation)).scalars().all()
    return pd.DataFrame([{"match_id": a.match_id, "player_id": a.player_id, "side": a.side,
                          "note": a.note, "exclude": bool(a.exclude)} for a in rows],
                        columns=["match_id", "player_id", "side", "note", "exclude"])


def load_player_seasons_df(session: Session) -> pd.DataFrame:
    rows = session.execute(select(PlayerSeason)).scalars().all()
    return pd.DataFrame([{"player_id": r.player_id, "season": r.season, "start_rating": r.start_rating,
                          "end_rating": r.end_rating, "n_matches": r.n_matches, "level": r.level,
                          "next_level": r.next_level} for r in rows],
                        columns=["player_id", "season", "start_rating", "end_rating", "n_matches",
                                 "level", "next_level"])


def load_imports_df(session: Session) -> pd.DataFrame:
    rows = session.execute(select(Import).order_by(Import.imported_at.desc())).scalars().all()
    return pd.DataFrame([{"id": r.id, "filename": r.filename, "imported_at": r.imported_at,
                          "owner_player_id": r.owner_player_id, "season": r.season,
                          "n_matches": r.n_matches, "n_new": r.n_new,
                          "validation_report": r.validation_report} for r in rows],
                        columns=["id", "filename", "imported_at", "owner_player_id", "season",
                                 "n_matches", "n_new", "validation_report"])


def load_level_boundaries_df(session: Session) -> pd.DataFrame:
    rows = session.execute(select(LevelBoundary).order_by(LevelBoundary.year, LevelBoundary.level)).scalars().all()
    return pd.DataFrame([{"year": r.year, "level": r.level, "max_rating": r.max_rating} for r in rows],
                        columns=["year", "level", "max_rating"])


def save_level_boundaries(session: Session, df: pd.DataFrame) -> None:
    for r in session.execute(select(LevelBoundary)).scalars().all():
        session.delete(r)
    session.flush()
    seen = set()
    for _, r in df.dropna(subset=["year", "level", "max_rating"]).iterrows():
        key = (int(r["year"]), int(r["level"]))
        if key in seen:
            continue
        seen.add(key)
        session.add(LevelBoundary(year=key[0], level=key[1], max_rating=float(r["max_rating"])))


# ------------------------------------------------------------------ groups

ROSTER_FIELDS = ("team", "slot", "name", "club", "rating", "seed", "status", "url", "profile_guid", "member_no", "played")


def load_groups(session: Session) -> dict[int, dict]:
    """{group id: {"name", "members": [player ids], "roster": [dicts of ROSTER_FIELDS], "roster_at",
    "starts_on", "draws": [the groups of the category]}}, by name. The roster is empty for a group made by hand."""
    members: dict[int, list[int]] = {}
    for m in session.execute(select(GroupMember)).scalars():
        members.setdefault(m.group_id, []).append(m.player_id)
    roster: dict[int, list[dict]] = {}
    for r in session.execute(select(GroupRoster).order_by(GroupRoster.team, GroupRoster.slot)).scalars():
        row = {f: getattr(r, f) for f in ROSTER_FIELDS}
        row["played"] = _json_list(r.played)
        roster.setdefault(r.group_id, []).append(row)
    return {g.id: {"name": g.name, "members": sorted(members.get(g.id, [])), "roster": roster.get(g.id, []),
                   "roster_at": g.roster_at, "starts_on": g.starts_on, "draws": _json_list(g.draws) or []}
            for g in session.execute(select(Group).order_by(Group.name)).scalars()}


def _json_list(text: str | None) -> list[dict] | None:
    """A JSON column (a roster row's `played`, a group's `draws`) as a list, None when there is none or it
    cannot be read."""
    if not text:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, list) else None


def set_group_roster(session: Session, group_id: int, rows: list[dict], starts_on: date | None = None) -> None:
    """Replace the group's roster by `rows` (dicts of ROSTER_FIELDS; `played` a list) and note when that
    happened."""
    for r in session.execute(select(GroupRoster).where(GroupRoster.group_id == group_id)).scalars():
        session.delete(r)
    session.flush()
    for row in rows:
        values = {f: row.get(f) for f in ROSTER_FIELDS}
        if values["played"] is not None and not isinstance(values["played"], str):
            values["played"] = json.dumps(values["played"], separators=(",", ":"))
        session.add(GroupRoster(group_id=group_id, **values))
    group = session.get(Group, group_id)
    group.roster_at, group.starts_on = utcnow(), starts_on


def create_group(session: Session, name: str) -> int:
    """A new group, or the existing one with that name. Returns its id."""
    name = (name or "").strip()[:120]
    if not name:
        raise ValueError("A group needs a name.")
    row = session.execute(select(Group).where(Group.name == name)).scalar_one_or_none()
    if row is None:
        row = Group(name=name, created_at=utcnow())
        session.add(row)
        session.flush()
    return row.id


def set_group_members(session: Session, group_id: int, player_ids) -> None:
    """Make the group's members exactly `player_ids` (unknown player ids are ignored)."""
    known = set(session.execute(select(Player.id)).scalars())
    want = {int(p) for p in player_ids if int(p) in known}
    have = {m.player_id: m for m in session.execute(
        select(GroupMember).where(GroupMember.group_id == group_id)).scalars()}
    for pid in want - set(have):
        session.add(GroupMember(group_id=group_id, player_id=pid))
    for pid in set(have) - want:
        session.delete(have[pid])


def delete_group(session: Session, group_id: int) -> None:
    """Remove a group and its member list (the players and their matches are not touched)."""
    for model in (GroupMember, GroupRoster):
        for m in session.execute(select(model).where(model.group_id == group_id)).scalars():
            session.delete(m)
    session.flush()
    row = session.get(Group, group_id)
    if row:
        session.delete(row)


# ------------------------------------------------------------------ annotations

def upsert_annotation(session: Session, match_id: int, player_id: int, **fields) -> None:
    """Set any of side / note / exclude; fields that are not passed keep their value."""
    row = session.get(MatchAnnotation, (match_id, player_id))
    if row is None:
        row = MatchAnnotation(match_id=match_id, player_id=player_id, exclude=False)
        session.add(row)
    for k, v in fields.items():
        if k not in ("side", "note", "exclude"):
            raise KeyError(k)
        setattr(row, k, v)


def set_player_gender(session: Session, player_id: int, gender: str | None) -> None:
    p = session.get(Player, player_id)
    if p:
        p.gender = gender if gender in ("M", "F") else None
