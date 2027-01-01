"""The players as the game Glass & Glory wants them, and what Jesse wrote about some of them. No UI.

The game (a public page, so nothing of this may ever be in it) opens /game here, which is behind the same
Google sign-in as the rest of the app, and that page sends the game a parcel: {"padelApp": "people",
"people": [...]}. What is in it is described in docs/REAL_PLAYERS.md of the Glass-Glory repository: change
it on both sides. A player goes along by name, rating, gender and who they play with; never with a member
number, a profile or a match. Their id is a keyed hash of ours, which stays the same from one time to the next.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import secrets
from collections import defaultdict
from zipfile import BadZipFile

import pandas as pd
from sqlalchemy.orm import Session

from padel import db, metrics

SAID_KEY = "game_said"      # settings row: {player id: {"looks", "traits", "side", "other"}}
SECRET_KEY = "game_secret"  # settings row: what the ids for the game are made with
MATES = 12                  # of each player at most so many partners go along, the most frequent first
LONGEST = 200               # of what is written in one cell
MOST_ROWS = 5000

# The columns of the list, and what they are called in the game.
COLUMNS = {"description": "looks", "looks": "looks", "traits": "traits", "side": "side", "other": "other"}


class ListError(Exception):
    """The file is not a list of players that can be read; the message says why."""


def _cell(value) -> str:
    return " ".join(str(value).split())[:LONGEST] if value is not None else ""


def _player_id(value) -> int | None:
    """12, 12.0 (a spreadsheet makes that of it) and "12" are all player 12."""
    try:
        number = float(str(value).strip())
    except ValueError:
        return None
    return int(number) if number.is_integer() and number > 0 else None


def read_list(data: bytes) -> tuple[dict[int, dict[str, str]], list[str]]:
    """({player id: what is said}, [what could not be read]) from a spreadsheet (.xlsx, its first sheet) with the
    columns Player (the number in /player?id=), Description, Traits, Side and Other."""
    from openpyxl import load_workbook          # only needed here, and a cold start is slow enough
    from openpyxl.utils.exceptions import InvalidFileException
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows = list(book.worksheets[0].iter_rows(values_only=True, max_row=MOST_ROWS + 1))
    except (BadZipFile, InvalidFileException, KeyError, ValueError, OSError, IndexError) as err:
        raise ListError("This is not an Excel file (.xlsx) that can be read.") from err
    head = [_cell(x).lower() for x in rows[0]] if rows else []
    if "player" not in head or not any(name in COLUMNS for name in head):
        raise ListError("The first row needs the columns Player, Description, Traits, Side and Other.")
    at = head.index("player")
    said, problems = {}, []
    for n, row in enumerate(rows[1:], start=2):
        words = {COLUMNS[name]: _cell(x) for name, x in zip(head, row) if name in COLUMNS and _cell(x)}
        if row[at] is None:
            if words:
                problems.append(f"Row {n} has no player number.")
            continue
        pid = _player_id(row[at])
        if pid is None:
            problems.append(f"Row {n}: \"{_cell(row[at])}\" is not a player number.")
        elif pid in said:
            problems.append(f"Row {n}: player {pid} is in the list twice. The first one counts.")
        elif words:
            said[pid] = words
    return said, problems


# ------------------------------------------------------------------ what is kept

def get_said(session: Session) -> dict[int, dict[str, str]]:
    value = db.get_json_setting(session, SAID_KEY, {})
    return {int(pid): words for pid, words in value.items() if isinstance(words, dict)} if isinstance(value, dict) else {}


def set_said(session: Session, said: dict[int, dict[str, str]]) -> None:
    db.set_json_setting(session, SAID_KEY, {str(pid): words for pid, words in said.items()})


def move_said(session: Session, keep_id: int, drop_id: int) -> None:
    """After a merge: what was said about the copy is about the kept player, unless that one has its own."""
    said = get_said(session)
    if drop_id in said:
        words = said.pop(drop_id)
        said.setdefault(keep_id, words)
        set_said(session, said)


def get_secret(session: Session) -> str:
    """Made once, and kept: with another one every player would be somebody new in the game."""
    secret = db.get_setting(session, SECRET_KEY)
    if not secret:
        secret = secrets.token_hex(32)
        db.set_setting(session, SECRET_KEY, secret)
    return secret


# ------------------------------------------------------------------ the parcel

def game_id(player_id: int, secret: str) -> str:
    return "own-" + hmac.new(secret.encode(), str(int(player_id)).encode(), hashlib.sha256).hexdigest()[:20]


def mates(raw: pd.DataFrame) -> dict[int, list[tuple[int, int]]]:
    """{player id: [(partner id, matches together), ...]}, the most frequent first. Walkovers don't count."""
    out: dict[int, list[tuple[int, int]]] = defaultdict(list)
    if raw.empty:
        return out
    played = raw[~raw["walkover"].astype(bool)]
    sides = [played[[f"{a}_id", f"{b}_id"]].set_axis(["player", "mate"], axis=1)
             for a, b in (("t1p1", "t1p2"), ("t1p2", "t1p1"), ("t2p1", "t2p2"), ("t2p2", "t2p1"))]
    together = pd.concat(sides).dropna().astype(int).value_counts(["player", "mate"])
    # as often as another: the lower id first, so that the same data gives the same parcel
    for (player, mate), times in sorted(together.items(), key=lambda x: (-x[1], x[0])):
        out[player].append((mate, int(times)))
    return out


def ratings(players: pd.DataFrame, tables: pd.DataFrame) -> dict[int, float]:
    """{player id: the rating they have now}, by the same rule as the Leaderboard. Without one they are left out."""
    last = tables.groupby("player_id").agg(after=("rating_after", "last"), own=("own_rating", "last"),
                                           day=("date", "max")) if len(tables) else pd.DataFrame()
    known = last.to_dict("index")
    out = {}
    for p in players.itertuples():
        k = known.get(p.player_id, {})
        after = k.get("after")
        now, _ = metrics.current_rating(p.current_rating, p.header_seen_at,
                                        k.get("own") if after is None or pd.isna(after) else after, k.get("day"))
        if now is not None and not pd.isna(now):
            out[int(p.player_id)] = float(now)
    return out


def guesses(raw: pd.DataFrame, known: dict[int, float]) -> dict[int, float]:
    """{player id: a rating} for the players without one: the average of the players they were on court with (or would
    have been: a walkover counts here). Somebody who only met others without a rating is left out."""
    met: dict[int, list[float]] = defaultdict(list)
    if not raw.empty:
        for four in raw[["t1p1_id", "t1p2_id", "t2p1_id", "t2p2_id"]].itertuples(index=False):
            ids = [int(p) for p in four if pd.notna(p)]
            for pid in ids:
                if pid not in known:
                    met[pid] += [known[p] for p in ids if p in known]
    return {pid: sum(near) / len(near) for pid, near in met.items() if near}


def people(raw: pd.DataFrame, players: pd.DataFrame, tables: pd.DataFrame, said: dict[int, dict[str, str]],
           secret: str, only=None) -> list[dict]:
    """Everybody (of `only`, when given) as the game reads them. tables: `Ctx.tables()`. Who has no rating goes along
    with a guess (`guesses`), because the game has to know how good somebody is."""
    now = ratings(players, tables)
    now |= guesses(raw, now)
    names = {int(p.player_id): " ".join(str(p.name).split()) for p in players.itertuples() if p.name}
    going = {pid for pid in now if names.get(pid) and (only is None or pid in only)}
    partners = mates(raw)
    genders = dict(zip(players["player_id"], players["gender"]))
    out = []
    for pid in sorted(going):
        first, _, last = names[pid].partition(" ")
        person = {"id": game_id(pid, secret), "first": first, "last": last, "rating": round(now[pid], 2)}
        if genders.get(pid) in ("M", "F"):
            person["woman"] = genders[pid] == "F"
        together = [(mate, times) for mate, times in partners.get(pid, []) if mate in going][:MATES]
        if together:
            person["partner"] = game_id(together[0][0], secret)
            person["mates"] = [{"id": game_id(mate, secret), "times": times} for mate, times in together]
        if pid in said:
            person["said"] = said[pid]
        out.append(person)
    return out


def parcel(who: list[dict]) -> dict:
    return {"padelApp": "people", "people": who}
