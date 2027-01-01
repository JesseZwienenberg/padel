"""Validation and idempotent import of parsed pages. No Streamlit imports."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from itertools import permutations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from padel import db, game, parser
from padel import rating
from padel.parser import CategoryPage, ParsedMatch, ParsedPage, ParsedPlayer, owner_view, season_start_year

CHAIN_TOLERANCE = 0.00015   # two numbers rounded to 4 decimals


def formula_applies(season: str | None, formula_from: str | None) -> bool:
    a, b = season_start_year(season), season_start_year(formula_from)
    if a is None or b is None:
        return False
    return a >= b


# ------------------------------------------------------------------ de-duplication

def match_key(date, team1: list[str], team2: list[str], sets) -> str:
    """(date, sorted player keys per team, score), independent of whose page it came from."""
    t1, t2 = tuple(sorted(team1)), tuple(sorted(team2))
    sets = [tuple(x) for x in sets or []]
    if t2 < t1:
        t1, t2 = t2, t1
        sets = [(b, a) for a, b in sets]
    score = " ".join(f"{a}-{b}" for a, b in sets) or "wo"
    return f"{date.isoformat()}|{'+'.join(t1)}|{'+'.join(t2)}|{score}"


def dedupe_key(m: ParsedMatch) -> str:
    return match_key(m.date, [p.key for p in m.team1], [p.key for p in m.team2], m.sets)


def stored_key(p: db.Player) -> str:
    """A stored player in a match's de-duplication key, by the same rule as `ParsedPlayer.key`."""
    if p.member_no:
        return p.member_no
    return f"pid:{p.profile_id}" if p.profile_id else "name:" + p.name.lower()


def winner_change(m: ParsedMatch) -> float | None:
    """The reported change, converted to the winners' perspective (<= 0)."""
    if m.reported_change is None or m.owner_team is None or m.winner is None:
        return None
    return m.reported_change if m.owner_team == m.winner else -m.reported_change


def predicted_owner_change(m: ParsedMatch, c: rating.GenderC = 0.0, genders=None) -> float | None:
    if m.walkover or m.winner is None or m.owner_team is None:
        return None
    if any(p.rating is None for p in m.players):
        return None
    p = rating.predict([x.rating for x in m.team1], [x.rating for x in m.team2], m.sets,
                       genders=genders, c=c, winner="a" if m.winner == 1 else "b",
                       reported_winner_change=winner_change(m), retired=m.retired)
    return p.change_a if m.owner_team == 1 else p.change_b


# ------------------------------------------------------------------ chronological order

def chronological(page: ParsedPage) -> tuple[list[ParsedMatch], list[dict], bool]:
    """Oldest-first order of the page's matches, the remaining chain breaks, and whether
    same-date matches had to be reordered to make the rating chain fit.

    The page lists matches newest first, in the order the ratings were processed. That order is
    kept; only when the chain breaks inside a run of same-date matches is that run re-ordered.
    """
    ordered = list(reversed(page.matches))
    reordered = False

    def view(m):
        return owner_view(page, m)

    def breaks(seq: list[ParsedMatch]) -> list[dict]:
        out, prev, prev_m = [], None, None
        for m in seq:
            v = view(m)
            if v is None:
                continue
            if prev is not None and abs(prev - v["start"]) > CHAIN_TOLERANCE:
                out.append({"date": m.date.isoformat(), "event": m.event_name, "round": m.round,
                            "expected_start": round(prev, 4), "actual_start": v["start"],
                            "after": f"{prev_m.date.isoformat()} {prev_m.event_name} {prev_m.round}".strip()})
            prev, prev_m = v["start"] + v["change"], m
        return out

    found = breaks(ordered)
    if found:
        i = 0
        while i < len(ordered):
            j = i
            while j + 1 < len(ordered) and ordered[j + 1].date == ordered[i].date:
                j += 1
            if 1 < j - i + 1 <= 6:
                best, best_n = None, len(breaks(ordered))
                for perm in permutations(ordered[i:j + 1]):
                    cand = ordered[:i] + list(perm) + ordered[j + 1:]
                    n = len(breaks(cand))
                    if n < best_n:
                        best, best_n = cand, n
                if best is not None:
                    ordered, reordered = best, True
            i = j + 1
        found = breaks(ordered)
    return ordered, found, reordered


# ------------------------------------------------------------------ validation

def validate(page: ParsedPage, season: str | None = None, formula_from: str | None = None,
             c: rating.GenderC = 0.0) -> dict:
    """Validation report: {'checks': [{name, status, detail, items}], 'ok': bool}.

    status is 'ok', 'info', 'warning' or 'error'. Only parse errors block an import.
    """
    checks: list[dict] = []

    def add(name, status, detail, items=None):
        checks.append({"name": name, "status": status, "detail": detail, "items": items or []})

    for e in page.errors:
        add("Parse", "error", e)
    if page.errors:
        return {"checks": checks, "ok": False}

    season = season or (page.season.label if page.season else None)
    formula_from = formula_from or db.DEFAULT_FORMULA_FROM_SEASON
    played = [m for m in page.matches if not m.walkover]
    walkovers = len(page.matches) - len(played)

    if page.skipped:
        add("Skipped entries", "warning", f"{len(page.skipped)} entries were skipped.", page.skipped)
    if page.pending:
        k = len(page.pending)
        add("No result yet", "info",
            f"{k} match{'es' if k != 1 else ''} without a score or result yet: KNLTB has not processed "
            f"{'them' if k != 1 else 'it'}. Left out; import this page again later to add "
            f"{'them' if k != 1 else 'it'} with the score.", page.pending)

    # 1. match count vs header (which counts the matches without a result yet too)
    hdr = page.season
    if hdr and hdr.n_matches is not None:
        n = len(page.matches) + len(page.pending)
        detail = (f"{n} matches parsed ({walkovers} walkovers"
                  + (f", {len(page.pending)} without a result yet" if page.pending else "")
                  + f"), header says {hdr.n_matches}.")
        if page.partial and n < hdr.n_matches:
            add("Match count", "info", f"The newest {n} of the season's {hdr.n_matches} matches: the update only "
                "read the pages that can hold new matches, the older ones were imported before.")
        else:
            add("Match count", "ok" if n == hdr.n_matches else "warning", detail)
    else:
        add("Match count", "info", f"{len(page.matches)} matches parsed; no header count to compare with.")

    # 2. rating chain
    ordered, breaks, reordered = chronological(page)
    views = [v for v in (owner_view(page, m) for m in ordered) if v]
    if not views:
        add("Rating chain", "warning", "No owner ratings found, so the chain could not be checked.")
    elif breaks:
        add("Rating chain", "warning", f"{len(breaks)} break(s) in the owner's rating chain.", breaks)
    else:
        note = " Same-date matches were re-ordered to fit the chain." if reordered else ""
        add("Rating chain", "ok", f"All {len(views)} rated matches chain together to 4 decimals.{note}")

    # 3. start / end rating vs header
    if views and hdr:
        final = views[-1]["start"] + views[-1]["change"]
        if hdr.end_rating is not None:
            ok = abs(final - hdr.end_rating) <= CHAIN_TOLERANCE
            if page.layout == "history":    # seen to lag behind the matches on that page
                add("End rating", "ok" if ok else "info",
                    f"Rating after the last match {final:.4f}, current rating on the page {hdr.end_rating:.4f}."
                    + ("" if ok else " The page's current rating does not always include its newest matches."))
            else:
                add("End rating", "ok" if ok else "warning",
                    f"Rating after the last match {final:.4f}, header end rating {hdr.end_rating:.4f}.")
        if hdr.start_rating is not None:
            first = views[0]["start"]
            ok = abs(first - hdr.start_rating) <= CHAIN_TOLERANCE
            pages_missing = page.layout == "history" and (page.page_count > len(page.page_numbers) or page.partial)
            add("Start rating", "ok" if ok else "info",
                f"Rating at the first match {first:.4f}, header start rating {hdr.start_rating:.4f}."
                + ("" if ok else " The earlier matches are on a page that is not here." if pages_missing
                   else " The rating was reset between the season start and the first match."))

    # 3b. match history page: most changes are worked out, not shown
    if page.layout == "history":
        shown = sum(1 for m in played if m.reported_change is not None and not m.change_derived)
        derived = sum(1 for m in played if m.change_derived)
        unknown = [m for m in played if m.reported_change is None]
        who = page.owner_name or "the owner"
        detail = (f"The page shows rating changes only for the logged-in player ({shown} here); {derived} "
                  f"were worked out from {who}'s rating before the next match.")
        if unknown:
            detail += (f" {len(unknown)} without a known change (not rated yet, the newest rated match"
                       + (", or a league match, which shows the league's own rating on this page"
                          if page.league_own_rating else "") + "): a later page fills it in.")
        add("Rating changes", "info", detail,
            [{"date": m.date.isoformat(), "event": m.event_name, "round": m.round, "score": m.score_text,
              "why": "not rated yet" if all(p.rating is None for p in m.players)
              else "league match" if m.event_type == "league" and page.league_own_rating
              else "newest rated match"}
             for m in unknown])
        if page.page_count > len(page.page_numbers):
            missing = sorted(set(range(1, page.page_count + 1)) - set(page.page_numbers))
            add("Pages", "warning",
                f"The match history has {page.page_count} pages and only page "
                f"{', '.join(map(str, page.page_numbers))} is here. Missing: page {', '.join(map(str, missing))}. "
                "Click the page number at the bottom of the list, save that page too and upload all pages "
                "together: they are put together into one season.")

    # 4. formula
    if formula_applies(season, formula_from):
        items, n = [], 0
        for m in played:
            pred = predicted_owner_change(m, c)
            if pred is None or m.reported_change is None:
                continue
            n += 1
            if rating.is_mismatch(m.reported_change, pred):
                items.append({"date": m.date.isoformat(), "event": m.event_name, "round": m.round,
                              "score": m.score_text, "reported": m.reported_change,
                              "predicted": round(pred, 4)})
        add("Formula", "ok" if not items else "warning",
            f"{n - len(items)} of {n} reported changes match the formula"
            + (f"; {len(items)} flagged 'check' (gender-asymmetric match or data issue)." if items else "."),
            items)
    else:
        add("Formula", "info", f"Season {season} is before {formula_from}: no predictions are made.")

    # 4b. dates taken from another match of the same event
    inferred = [m for m in page.matches if m.date_inferred]
    if inferred:
        add("Dates", "info",
            f"{len(inferred)} match(es) had no date on the page; the date of another match of the same "
            "event was used.",
            [{"date": m.date.isoformat(), "event": m.event_name, "round": m.round, "score": m.score_text}
             for m in inferred])

    # 5. identities
    if page.layout == "history":
        # the page shows no member numbers: players are told apart by their KNLTB profile (the link on
        # their name); only a player without one is known by name only. Not counted: the owner of your
        # own page and you on someone else's (your name links to your Dashboard), who are you.
        owner = (page.owner_name or "").lower()
        missing = sorted({p.name for m in page.matches for p in m.players
                          if not p.member_no and not p.profile_id and p.name.lower() != owner
                          and not (p.href or "").rstrip("/").endswith("/dashboard")})
        if missing:
            add("Player ids", "info", f"{len(missing)} player(s) have no KNLTB profile link here; they are "
                "recognised by name.", missing)
        missing = []
    else:
        missing = sorted({p.name for m in page.matches for p in m.players if not p.member_no})
    if missing:
        add("Player ids", "warning",
            f"{len(missing)} player(s) without a member number; they are matched by name.", missing)
    if not page.member_no and not (page.layout == "history" and page.owner_name):
        add("Owner", "warning", "The page owner could not be identified; pick the owner before importing.")
    return {"checks": checks, "ok": True}


# ------------------------------------------------------------------ import

def count_new(session: Session, page: ParsedPage) -> tuple[int, int]:
    """(matches of the page that are not in the database yet, matches that are), for the preview:
    what an import would add, before anything is written."""
    resolve_players(session, page)
    stored = set(session.execute(select(db.Match.dedupe_key)).scalars())
    tails = {k.split("|", 1)[1] for k in stored}
    waiting = _keys_without_result(session)
    new = 0
    for m in page.matches:
        key = dedupe_key(m)
        # a match whose date was inferred may be stored under the real date (see _same_match_other_date)
        if key not in stored and not (m.date_inferred and key.split("|", 1)[1] in tails) \
                and not (m.sets and _no_result_key(key) in waiting):
            new += 1
    return new, len(page.matches) - new


def score_conflicts(session: Session, page: ParsedPage) -> list[dict]:
    """Matches of the page that look like a stored match with a corrected score: the same date and
    the same four players, another score, while the stored score is not on this page at all (two
    matches between the same pairs on one day are both on the page, and are left alone).

    Each: {"match": the parsed match, "stored": the stored db.Match, "key": the page match's key}.
    The page owner must be one of the players of every match on a page, so a score that is no longer
    on it was changed on the site."""
    resolve_players(session, page)
    keys = {dedupe_key(m): m for m in page.matches}
    stored_keys = set(session.execute(select(db.Match.dedupe_key)).scalars())
    waiting = _keys_without_result(session)
    out = []
    for key, m in keys.items():
        if key in stored_keys or (m.sets and _no_result_key(key) in waiting):
            continue        # stored, or stored without a result yet: the import fills that one in
        prefix = key.rsplit("|", 1)[0] + "|"
        for other in session.execute(select(db.Match).where(
                db.Match.dedupe_key.startswith(prefix, autoescape=True))).scalars():
            if other.dedupe_key not in keys:
                out.append({"match": m, "stored": other, "key": key})
                break
    return out


def _no_result_key(key: str) -> str:
    """The key the same match had when it was stored without a score (`match_key` writes 'wo')."""
    return key.rsplit("|", 1)[0] + "|wo"


def _keys_without_result(session: Session) -> set[str]:
    """Keys of stored matches without a score and without a winner: imported while KNLTB had not
    processed them yet (before `parser.no_result_yet` left such matches out)."""
    return set(session.execute(select(db.Match.dedupe_key).where(
        db.Match.walkover.is_(True), db.Match.winner.is_(None))).scalars())


def _stored_without_result(session: Session, key: str, used: set[int]) -> db.Match | None:
    match = session.execute(select(db.Match).where(
        db.Match.dedupe_key == _no_result_key(key), db.Match.walkover.is_(True),
        db.Match.winner.is_(None))).scalar_one_or_none()
    return None if match is None or match.id in used else match


def _order_shift(session: Session, owner_id: int, season: str, placed: list[tuple[int, db.Match]]) -> int:
    """A page with only the newest matches of a season (`ParsedPage.partial`) counts its matches from 0,
    while the stored list order of the season (`PlayerMatchOrder`) counts from the season's first match.
    The number to add to the page's places so they continue the stored order: taken from the oldest
    match of the page that is already in the stored list, else the page goes after everything stored."""
    stored = dict(session.execute(
        select(db.PlayerMatchOrder.match_id, db.PlayerMatchOrder.source_order)
        .join(db.Match, db.Match.id == db.PlayerMatchOrder.match_id)
        .where(db.PlayerMatchOrder.player_id == owner_id, db.Match.season == season)).all())
    for order, match in placed:
        if match.id in stored:
            return stored[match.id] - order
    return max(stored.values()) + 1 if stored else 0


def _update_score(match: db.Match, m: ParsedMatch, key: str, rows: list) -> None:
    """Give a stored match the corrected score of the page. The row keeps its id, so its annotations
    stay; the teams are stored the way this page lists them, with everything that depends on that
    orientation (sets, winner, ratings) written together."""
    match.dedupe_key, match.score_text, match.sets = key, m.score_text, [list(s) for s in m.sets]
    match.team1_p1, match.team1_p2, match.team2_p1, match.team2_p2 = (r.id for r in rows)
    match.team1_p1_rating, match.team1_p2_rating = m.team1[0].rating, m.team1[1].rating
    match.team2_p1_rating, match.team2_p2_rating = m.team2[0].rating, m.team2[1].rating
    match.team1_name, match.team2_name = m.team1_name, m.team2_name
    match.winner, match.reported_change = m.winner, winner_change(m)
    match.walkover, match.retired = m.walkover, m.retired


def report_status(report: dict) -> str:
    """The worst status of a validation report: 'error', 'warning' or 'ok' ('info' counts as ok)."""
    statuses = {c["status"] for c in report.get("checks", [])}
    return "error" if "error" in statuses else "warning" if "warning" in statuses else "ok"

INFERRED_DATE_WINDOW = 10   # days: an inferred date and the real one are the same tournament


def _same_match_other_date(session: Session, m: ParsedMatch, key: str, used: set[int]) -> db.Match | None:
    """The stored match with the same players and score when a date was inferred on either side.

    The dedupe key holds the date. A match without a date on the page gets the date of another match
    of the event (`parser._infer_missing_dates`), which could differ from what another player's page
    gives. So: a match with an inferred date reuses a stored match with the same players and score
    within a few days; and a dated match takes over a stored one whose date was inferred, which then
    gets the real date.
    """
    tail = "|" + key.split("|", 1)[1]
    for other in session.execute(select(db.Match).where(
            db.Match.dedupe_key.endswith(tail, autoescape=True))).scalars():
        if other.id in used or abs((other.date - m.date).days) > INFERRED_DATE_WINDOW:
            continue        # `used`: already matched to another match of this page, so a different match
        if m.date_inferred:
            return other
        if other.date_inferred:
            other.date, other.dedupe_key, other.date_inferred = m.date, key, False
            return other
    return None

@dataclass
class ImportResult:
    owner_player_id: int | None
    season: str
    n_matches: int
    n_new: int
    n_existing: int
    n_players_new: int
    report: dict = field(default_factory=dict)
    n_updated: int = 0          # stored matches whose corrected score was taken over
    n_filled: int = 0           # stored matches without a result yet that got their score


# ------------------------------------------------------------------ players of a match history page

def _norm_name(name: str | None) -> str:
    return " ".join((name or "").split()).lower()


def _last_seen(session: Session, player_id: int) -> tuple[float | None, object]:
    """(rating in the player's most recent stored match, its date): to tell two players of one name apart."""
    slots = [(db.Match.team1_p1, "team1_p1_rating"), (db.Match.team1_p2, "team1_p2_rating"),
             (db.Match.team2_p1, "team2_p1_rating"), (db.Match.team2_p2, "team2_p2_rating")]
    match = session.execute(select(db.Match).where(or_(*(col == player_id for col, _ in slots)))
                            .order_by(db.Match.date.desc(), db.Match.id.desc()).limit(1)).scalar_one_or_none()
    if match is None:
        return None, None
    attr = next(r for col, r in slots if getattr(match, col.key) == player_id)
    return getattr(match, attr), match.date


def _closeness(session: Session, player_id: int, rating: float | None) -> tuple[float, int]:
    """Sort key among stored players of one name: the closest last rating first, then the most recent."""
    last, day = _last_seen(session, player_id)
    gap = abs(last - rating) if last is not None and rating is not None else float("inf")
    return gap, -(day.toordinal() if day else 0)


def resolve_players(session: Session, page: ParsedPage, extra: list[ParsedPlayer] = ()) -> dict[int, db.Player]:
    """Match the players of a match history page to the stored players. Reads only.

    That page shows no member numbers (only the owner's, in the header), so each player is found by
    their KNLTB profile id (stored after the first import of such a page), else by name: one stored
    player of that name, else the one whose last stored rating is closest. A stored player with another
    profile id, or with another member number than the page gives, is someone else. Every player found
    gets the stored member number, so the de-duplication key of a match is the same as when it came from
    an old Rating page; a player without one is in that key by profile id (migration 0007). A stored
    player with neither (known by name only) keeps the name key their stored matches have
    (`ParsedPlayer.stored_key`), so the preview counts right; `import_page` then gives them the page's
    profile id and moves their stored matches to it (`_adopt_profile_ids`).

    Returns {id(parsed player): stored player}. Old Rating pages are left alone (they have member numbers).
    """
    if page.layout != "history":
        return {}
    entries = [p for m in page.matches for p in m.players] + [p for p in extra if p is not None]
    rows = session.execute(select(db.Player)).scalars().all()
    by_pid = {r.profile_id: r for r in rows if r.profile_id}
    by_no = {r.member_no: r for r in rows if r.member_no}
    by_name: dict[str, list[db.Player]] = {}
    for r in rows:
        by_name.setdefault(_norm_name(r.name), []).append(r)

    # one person can appear in several matches: resolve each person once, with any rating they have. The
    # page's owner is one person in every match (and in `extra`), also where only some of those carry a
    # member number (count_new resolves the page first) or a profile id: your own page links you nowhere.
    owner = _norm_name(page.owner_name) if page.owner_name else None
    people: dict[str, list[ParsedPlayer]] = {}
    for p in entries:
        who = "owner" if owner and _norm_name(p.name) == owner else (
            p.profile_id or p.member_no or "name:" + _norm_name(p.name))
        people.setdefault(who, []).append(p)
    claimed: dict[int, str] = {}        # stored player -> the person on this page matched to them
    found: dict[int, db.Player] = {}
    for who, ps in people.items():
        p = ps[0]
        member_no = next((x.member_no for x in ps if x.member_no), None)
        profile_id = next((x.profile_id for x in ps if x.profile_id), None)
        rating = next((x.rating for x in ps if x.rating is not None), None)
        row = by_no.get(member_no) if member_no else None
        if row is None and profile_id in by_pid:
            row = by_pid[profile_id]
            if member_no and row.member_no and row.member_no != member_no:
                row = None
        if row is None:
            cands = [r for r in by_name.get(_norm_name(p.name), [])
                     if (r.profile_id is None or profile_id is None or r.profile_id == profile_id)
                     and not (member_no and r.member_no and r.member_no != member_no)
                     and claimed.get(r.id, who) == who]
            if len(cands) > 1:
                cands.sort(key=lambda r: _closeness(session, r.id, rating))
            row = cands[0] if cands else None
        if row is None:
            continue
        claimed[row.id] = who
        by_name_only = row.member_no is None and row.profile_id is None
        for x in ps:
            found[id(x)] = row
            x.member_no = row.member_no
            x.stored_key = stored_key(row) if by_name_only else None
    return found


def _adopt_profile_ids(session: Session, entries: list[ParsedPlayer], known: dict[int, db.Player]) -> None:
    """A stored player known by name only who has a profile id on this page gets it, and every stored
    match of theirs moves from the name to the profile id in its key (one that then is the same as another
    stored match becomes one). The page's players then use the profile id too. Import only: the preview
    leaves the database alone."""
    found: dict[int, tuple[db.Player, str, list[ParsedPlayer]]] = {}
    for p in entries:
        row = known.get(id(p))
        if row is not None and p.stored_key and p.profile_id:
            found.setdefault(row.id, (row, p.profile_id, []))[2].append(p)
    for row, profile_id, ps in found.values():
        if row.member_no or row.profile_id or session.execute(
                select(db.Player.id).where(db.Player.profile_id == profile_id)).first() is not None:
            continue
        row.profile_id = profile_id
        session.flush()
        _rekey_matches(session, session.execute(select(db.Match).where(
            or_(*(getattr(db.Match, slot) == row.id for slot in SLOTS)))).scalars().all())
        for p in entries:
            if known.get(id(p)) is row:
                p.stored_key = None


def _get_or_create_player(session: Session, p: ParsedPlayer, cache: dict, counter: list,
                          known: dict[int, db.Player] | None = None) -> db.Player:
    if p.key in cache:
        return cache[p.key]
    if known is not None:
        # match history page: `resolve_players` found the stored player, or there is none (a player of
        # the same name it turned down is someone else); a profile id can only be from earlier in this import
        row = known.get(id(p))
        if row is None and p.profile_id:
            row = session.execute(select(db.Player).where(db.Player.profile_id == p.profile_id)).scalar_one_or_none()
    elif p.member_no:
        row = session.execute(select(db.Player).where(db.Player.member_no == p.member_no)).scalar_one_or_none()
    else:
        row = session.execute(select(db.Player).where(
            db.Player.member_no.is_(None), db.Player.name == p.name)).scalars().first()
    if row is None:
        row = db.Player(name=p.name, member_no=p.member_no, profile_id=p.profile_id)
        session.add(row)
        session.flush()
        counter[0] += 1
    elif p.name and row.name != p.name:
        row.name = p.name   # names can change; gender and notes are manual and never touched
    if p.profile_id and not p.stored_key and row.profile_id is None and session.execute(
            select(db.Player.id).where(db.Player.profile_id == p.profile_id)).first() is None:
        row.profile_id = p.profile_id
    cache[p.key] = row
    return row


def _fill_ratings(match: db.Match, rows: list[db.Player], m: ParsedMatch) -> None:
    """A stored match without ratings (saved before the site had rated it) gets the ratings on this page."""
    on_page = {r.id: p.rating for r, p in zip(rows, m.players) if p.rating is not None}
    for slot in ("team1_p1", "team1_p2", "team2_p1", "team2_p2"):
        if getattr(match, f"{slot}_rating") is None and getattr(match, slot) in on_page:
            setattr(match, f"{slot}_rating", on_page[getattr(match, slot)])


RATED_LATER_DAYS = 60       # a match this recent that gets its rating change in a later import counts as news


def import_page(session: Session, page: ParsedPage, filename: str = "", season: str | None = None,
                owner_member_no: str | None = None, owner_name: str | None = None,
                update_scores: bool = False, now=None) -> ImportResult:
    """Import a parsed page. Idempotent; never touches match_annotations or manual player fields.

    `now`: the moment (UTC) the new matches get as `news_at`; pages imported with one tap share it.

    `update_scores`: a match that looks like a stored one with a corrected score (`score_conflicts`)
    updates that stored match instead of being added next to it. Off by default: nothing stored is
    rewritten unless the user asked for it."""
    if page.errors:
        raise ValueError("; ".join(page.errors))
    now = now or db.utcnow()
    season = season or (page.season.label if page.season else None)
    if not season:
        raise ValueError("No season: a bare match-list fragment needs the season to be given.")
    if owner_member_no:
        page.member_no = owner_member_no
    if owner_name and not page.owner_name:
        page.owner_name = owner_name

    history = page.layout == "history"
    owner_p = None
    if page.member_no or (history and page.owner_name):     # a match history page names its owner
        name = page.owner_name
        if not name:
            name = next((p.name for m in page.matches for p in m.players if p.member_no == page.member_no),
                        f"Member {page.member_no}")
        owner_p = ParsedPlayer(name=name, member_no=page.member_no, profile_id=page.profile_id)
    known = resolve_players(session, page, [owner_p]) if history else None
    if known is not None:
        _adopt_profile_ids(session, [p for m in page.matches for p in m.players] + ([owner_p] if owner_p else []), known)
    report = validate(page, season, db.get_formula_from_season(session), db.get_gender_constants(session))
    cache: dict[str, db.Player] = {}
    new_players = [0]

    owner = None
    if owner_p is not None:
        owner = _get_or_create_player(session, owner_p, cache, new_players, known)
        if page.kind == "page":
            if page.profile_guid:
                owner.profile_guid = page.profile_guid
            if not history:
                owner.level, owner.next_level = page.level, page.next_level
                owner.next_level_from, owner.current_rating = page.next_level_from, page.current_rating
            elif page.season is not None and page.season.is_current:
                # the match history page shows the level of the chosen season and no next year's level
                owner.level, owner.current_rating = page.level, page.current_rating
            owner.header_seen_at = db.utcnow()

    ordered, _, _ = chronological(page)
    n_new = n_existing = n_updated = n_filled = 0
    used: set[int] = set()      # stored matches already matched to a match of this page
    placed: list[tuple[int, db.Match]] = []     # (place in this page's order, stored match)
    corrected = {x["key"]: x["stored"] for x in score_conflicts(session, page)} if update_scores else {}
    for order, m in enumerate(ordered):
        rows = [_get_or_create_player(session, p, cache, new_players, known) for p in m.players]
        key = dedupe_key(m)
        match = session.execute(select(db.Match).where(db.Match.dedupe_key == key)).scalar_one_or_none()
        if match is None:
            match = _same_match_other_date(session, m, key, used)
        if match is None and m.sets and (match := _stored_without_result(session, key, used)) is not None:
            _update_score(match, m, key, rows)      # nothing was corrected: the result simply came in
            match.news_at = now
            n_filled += 1
        if match is None and key in corrected and corrected[key].id not in used:
            match = corrected[key]
            _update_score(match, m, key, rows)
            match.news_at = now
            n_updated += 1
        if match is None:
            match = db.Match(
                dedupe_key=key, date=m.date, season=season, event_name=m.event_name, draw=m.draw,
                round=m.round, match_code=m.match_code, event_type=m.event_type, location=m.location,
                duration_min=m.duration_min, score_text=m.score_text, sets=[list(s) for s in m.sets],
                team1_p1=rows[0].id, team1_p2=rows[1].id, team2_p1=rows[2].id, team2_p2=rows[3].id,
                team1_p1_rating=m.team1[0].rating, team1_p2_rating=m.team1[1].rating,
                team2_p1_rating=m.team2[0].rating, team2_p2_rating=m.team2[1].rating,
                team1_name=m.team1_name, team2_name=m.team2_name, winner=m.winner,
                reported_change=winner_change(m), walkover=m.walkover, retired=m.retired, source_order=order,
                date_inferred=m.date_inferred, news_at=now,
            )
            session.add(match)
            session.flush()
            n_new += 1
        else:
            n_existing += 1
            if match.reported_change is None and winner_change(m) is not None:
                match.reported_change = winner_change(m)
                # KNLTB rated it after it was imported. (A gap filled in an old season is no news.)
                if (now.date() - match.date).days <= RATED_LATER_DAYS:
                    match.news_at = now
            if match.retired is None or m.retired:      # fills matches imported before it was parsed
                match.retired = m.retired
            _fill_ratings(match, rows, m)
        used.add(match.id)
        placed.append((order, match))
    if owner is not None:
        shift = _order_shift(session, owner.id, season, placed) if page.partial else 0
        for order, match in placed:
            po = session.get(db.PlayerMatchOrder, (owner.id, match.id))
            if po is None:
                session.add(db.PlayerMatchOrder(player_id=owner.id, match_id=match.id, source_order=order + shift))
            else:
                po.source_order = order + shift

    if owner is not None and page.season is not None:
        ps = session.execute(select(db.PlayerSeason).where(
            db.PlayerSeason.player_id == owner.id, db.PlayerSeason.season == season)).scalar_one_or_none()
        if ps is None:
            ps = db.PlayerSeason(player_id=owner.id, season=season)
            session.add(ps)
        ps.snapshot_guid = page.season.snapshot_guid
        ps.start_rating, ps.end_rating = page.season.start_rating, page.season.end_rating
        ps.n_matches = page.season.n_matches
        ps.level, ps.next_level = page.level, page.next_level

    if owner is not None and db.get_me_id(session) is None:
        db.set_setting(session, "me_player_id", owner.id)

    session.add(db.Import(filename=filename, imported_at=db.utcnow(),
                          owner_player_id=owner.id if owner else None, season=season,
                          n_matches=len(page.matches), n_new=n_new, validation_report=report))
    session.flush()
    return ImportResult(owner.id if owner else None, season, len(page.matches), n_new, n_existing,
                        new_players[0], report, n_updated, n_filled)


# ------------------------------------------------------------------ tournament category page

def category_group_name(page: CategoryPage) -> str:
    return " · ".join(x for x in (page.tournament, page.category) if x)[:120] or "Tournament"


def import_draws(session: Session, pages: list[parser.DrawPage], group_id: int | None = None) -> int | None:
    """Store the groups (Groep A, B, ...) with the tournament category they belong to: `group_id`, else the
    category whose registered players they are. A group read again replaces the one stored; one that shares a
    player with a new one goes too (the draw was made again). Returns the category's group id, None when that
    category is not in the app yet."""
    if not pages:
        return None
    keys = {k for p in pages for t in p.teams for k, _ in t}
    if group_id is None:
        hits: dict[int, int] = {}
        for gid, url in session.execute(select(db.GroupRoster.group_id, db.GroupRoster.url)):
            if parser.player_key(url) in keys:
                hits[gid] = hits.get(gid, 0) + 1
        group_id = max(hits, key=lambda g: (hits[g], g), default=None)
        # a few of them only: the group of another category, where some of these players are registered too
        if group_id is None or hits[group_id] <= len(keys) / 2:
            return None
    group = session.get(db.Group, group_id)
    new = {p.key for p in pages}
    kept = [d for d in db._json_list(group.draws) or [] if d["key"] not in new
            and not keys & {p["key"] for t in d["teams"] for p in t}]
    read_at = datetime.now().isoformat(timespec="minutes")
    kept += [{**p.to_json(), "read_at": read_at} for p in pages]
    group.draws = json.dumps(sorted(kept, key=lambda d: d["name"]), separators=(",", ":"))
    return group_id


def import_category(session: Session, page: CategoryPage) -> int:
    """Make (or update) the group of a tournament category from its saved page: the registered teams
    become the group's roster. Importing the same category again replaces the roster, so a list that
    grew is simply saved and uploaded again. Returns the group id.

    A file from the browser script also brings what each player played (`page.played`). A player without
    that in this file (a page saved by hand, or the script stopped early) keeps what an earlier file
    brought, found by their link in the tournament."""
    if not page.ok:
        raise ValueError("; ".join(page.errors) or "No registered players on this page.")
    gid = db.create_group(session, category_group_name(page))
    before = {parser.player_key(r.url): r for r in session.execute(
        select(db.GroupRoster).where(db.GroupRoster.group_id == gid)).scalars() if parser.player_key(r.url)}
    rows = []
    for t, e in enumerate(page.entries, start=1):
        for i, p in enumerate(e.players, start=1):
            row = {"team": t, "slot": i, "name": p.name[:120], "club": (p.club or None) and p.club[:120],
                   "rating": p.rating, "seed": e.seed, "status": (e.status or None) and e.status[:60], "url": p.url}
            key = parser.player_key(p.url)
            h = page.played.get(key) if key else None
            if h is not None:
                row.update(profile_guid=h.profile_guid, member_no=h.member_no,
                           played=[m.to_json() for m in h.matches])
            elif key in before:
                old = before[key]
                row.update(profile_guid=old.profile_guid, member_no=old.member_no, played=old.played)
            rows.append(row)
    db.set_group_roster(session, gid, rows, page.starts_on)
    return gid


# ------------------------------------------------------------------ players stored twice

SLOTS = ("team1_p1", "team1_p2", "team2_p1", "team2_p2")


def _slots_of(session: Session) -> dict[int, set[int]]:
    out: dict[int, set[int]] = {}
    for m in session.execute(select(db.Match)).scalars():
        for slot in SLOTS:
            out.setdefault(getattr(m, slot), set()).add(m.id)
    return out


def find_doubles(session: Session) -> list[dict]:
    """Players stored twice: a player known by name only (no member number, no profile id) next to
    exactly one player of the same name who has one of those, and the two never in one match. Imports
    before December 2026 made such copies (a bookmark file's players came without their profile id, and
    your own page's owner was split from you). Two players with an id, or two by name only, are left
    alone: that may be two people.

    Each: {"keep", "drop" (player ids), "name", "kept_by" ('member number' / 'KNLTB profile'),
    "keep_matches", "drop_matches", "copies": of the copy's matches, how many are also stored under the
    kept player (they become one), "pages": imports filed under the copy}.
    """
    rows = session.execute(select(db.Player)).scalars().all()
    by_name: dict[str, list[db.Player]] = {}
    for r in rows:
        by_name.setdefault(_norm_name(r.name), []).append(r)
    slots = _slots_of(session)
    matches = session.execute(select(db.Match)).scalars().all()
    by_id, keys = {m.id: m for m in matches}, {m.dedupe_key: m for m in matches}
    people = {r.id: r for r in rows}
    out = []
    for group in by_name.values():
        known = [r for r in group if r.member_no or r.profile_id]
        bare = [r for r in group if not r.member_no and not r.profile_id]
        if len(known) != 1 or not bare:
            continue
        keep = known[0]
        for drop in bare:
            if slots.get(drop.id, set()) & slots.get(keep.id, set()):
                continue                                    # both in one match: two people
            copies = 0
            for m in (by_id[i] for i in slots.get(drop.id, ())):
                ids = [keep.id if getattr(m, slot) == drop.id else getattr(m, slot) for slot in SLOTS]
                k = match_key(m.date, [stored_key(people[i]) for i in ids[:2]],
                              [stored_key(people[i]) for i in ids[2:]], m.sets)
                copies += k in keys and keys[k].id != m.id
            out.append({"keep": keep.id, "drop": drop.id, "name": keep.name,
                        "kept_by": "member number" if keep.member_no else "KNLTB profile",
                        "keep_matches": len(slots.get(keep.id, ())), "drop_matches": len(slots.get(drop.id, ())),
                        "copies": copies,
                        "pages": session.query(db.Import).filter_by(owner_player_id=drop.id).count()})
    return sorted(out, key=lambda d: _norm_name(d["name"]))


def _move_order(session: Session, po: db.PlayerMatchOrder, player_id: int, match_id: int) -> None:
    """A player's page order of a match, onto another player or match (the one moved wins)."""
    there = session.get(db.PlayerMatchOrder, (player_id, match_id))
    if there is None:
        session.add(db.PlayerMatchOrder(player_id=player_id, match_id=match_id, source_order=po.source_order))
    elif (there.player_id, there.match_id) != (po.player_id, po.match_id):
        there.source_order = po.source_order
    if (po.player_id, po.match_id) != (player_id, match_id):
        session.delete(po)


def _move_note(session: Session, a: db.MatchAnnotation, player_id: int, match_id: int) -> None:
    """A note (side, note, exclusion) onto another player or match, unless one is there already."""
    if (a.player_id, a.match_id) == (player_id, match_id):
        return
    if session.get(db.MatchAnnotation, (match_id, player_id)) is None:
        session.add(db.MatchAnnotation(match_id=match_id, player_id=player_id, side=a.side, note=a.note,
                                       exclude=a.exclude))
    session.delete(a)


def _fold_match(session: Session, copy: db.Match, original: db.Match) -> None:
    """`copy` is `original` stored a second time: its page orders and notes go to the original, which
    also gets the ratings, change and retirement it lacks. Then the copy goes."""
    for po in session.execute(select(db.PlayerMatchOrder).where(db.PlayerMatchOrder.match_id == copy.id)).scalars().all():
        _move_order(session, po, po.player_id, original.id)
    for a in session.execute(select(db.MatchAnnotation).where(db.MatchAnnotation.match_id == copy.id)).scalars().all():
        _move_note(session, a, a.player_id, original.id)
    ratings = {getattr(copy, slot): getattr(copy, f"{slot}_rating") for slot in SLOTS}
    for slot in SLOTS:
        if getattr(original, f"{slot}_rating") is None and ratings.get(getattr(original, slot)) is not None:
            setattr(original, f"{slot}_rating", ratings[getattr(original, slot)])
    if original.reported_change is None:
        original.reported_change = copy.reported_change
    if original.retired is None:
        original.retired = copy.retired
    session.flush()
    session.delete(copy)
    session.flush()


def _rekey_matches(session: Session, matches: list[db.Match]) -> tuple[int, int]:
    """Give these stored matches the key the current rule gives their stored players; a match that then
    has the key of another stored match is a copy of it and is folded into it. Returns (rekeyed, folded)."""
    moved = folded = 0
    for m in matches:
        rows = [session.get(db.Player, getattr(m, slot)) for slot in SLOTS]
        key = match_key(m.date, [stored_key(r) for r in rows[:2]], [stored_key(r) for r in rows[2:]], m.sets)
        if key == m.dedupe_key:
            continue
        original = session.execute(select(db.Match).where(db.Match.dedupe_key == key, db.Match.id != m.id)
                                   ).scalar_one_or_none()
        if original is None:
            m.dedupe_key = key
            moved += 1
        else:
            _fold_match(session, m, original)
            folded += 1
    session.flush()
    return moved, folded


def merge_players(session: Session, keep_id: int, drop_id: int) -> dict:
    """Merge the copy `drop_id` into `keep_id` (a pair from `find_doubles`): the copy's matches, page
    orders, seasons, imports, notes and group places go to the kept player; a match that is then the same
    as a stored one (same date, players and score) becomes one. Returns {"matches", "folded"}."""
    keep, drop = session.get(db.Player, keep_id), session.get(db.Player, drop_id)
    if keep is None or drop is None or keep.id == drop.id:
        raise ValueError("Pick two different stored players.")
    session.flush()
    theirs = session.execute(select(db.Match).where(or_(*(getattr(db.Match, slot) == drop.id for slot in SLOTS)))
                             ).scalars().all()
    if any(keep.id in [getattr(m, slot) for slot in SLOTS] for m in theirs):
        raise ValueError(f"{keep.name} and the copy play in one match: they are two people.")
    for m in theirs:
        for slot in SLOTS:
            if getattr(m, slot) == drop.id:
                setattr(m, slot, keep.id)
    session.flush()
    moved, folded = _rekey_matches(session, theirs)
    for po in session.execute(select(db.PlayerMatchOrder).where(db.PlayerMatchOrder.player_id == drop.id)).scalars().all():
        _move_order(session, po, keep.id, po.match_id)
    for a in session.execute(select(db.MatchAnnotation).where(db.MatchAnnotation.player_id == drop.id)).scalars().all():
        _move_note(session, a, keep.id, a.match_id)
    for ps in session.execute(select(db.PlayerSeason).where(db.PlayerSeason.player_id == drop.id)).scalars().all():
        there = session.execute(select(db.PlayerSeason).where(db.PlayerSeason.player_id == keep.id,
                                                              db.PlayerSeason.season == ps.season)).scalar_one_or_none()
        if there is None:
            ps.player_id = keep.id
        else:           # the copy's season came from the later import
            for col in ("snapshot_guid", "start_rating", "end_rating", "n_matches", "level", "next_level"):
                setattr(there, col, getattr(ps, col))
            session.delete(ps)
    for imp in session.execute(select(db.Import).where(db.Import.owner_player_id == drop.id)).scalars():
        imp.owner_player_id = keep.id
    for gm in session.execute(select(db.GroupMember).where(db.GroupMember.player_id == drop.id)).scalars().all():
        if session.get(db.GroupMember, (gm.group_id, keep.id)) is None:
            session.add(db.GroupMember(group_id=gm.group_id, player_id=keep.id))
        session.delete(gm)
    if db.get_me_id(session) == drop.id:
        db.set_setting(session, "me_player_id", keep.id)
    if drop.id in db.get_added_players(session):        # added to "my players": the kept one is now
        db.set_player_added(session, drop.id, False)
        db.set_player_added(session, keep.id, True)
    game.move_said(session, keep.id, drop.id)
    session.flush()
    session.delete(drop)
    session.flush()
    return {"matches": moved, "folded": folded}
