"""Gender inferred from the draws a player played in. Pure functions: no DB, no UI.

KNLTB draw names give the category away: ``Padel HD5 - Groep E`` and ``Padel Heren Zaterdag
(4HD)`` are men's doubles, ``DD6`` / ``Dames`` women's doubles, ``GD7`` / ``Gemengd`` mixed (one
man and one woman per team). Open categories such as ``Padel Zondag (4D)`` or ``Padel D5`` say
nothing.

Nothing inferred is stored. The loaders in ``db.py`` combine it with the manual
``players.gender`` every time, and a manual value always wins, so an inference can never
overwrite a manual choice.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Iterable, NamedTuple

def _abbr(code: str) -> re.Pattern:
    """HD / DD / GD as a token of its own, in capitals, optionally with a number: HD, HD5, 4HD."""
    return re.compile(rf"(?<![A-Za-z])\d*{code}\d*(?![A-Za-z])")


def _words(*words: str) -> re.Pattern:
    return re.compile(rf"\b(?:{'|'.join(words)})\b", re.IGNORECASE)


_HINTS = [
    ("M", _abbr("HD")), ("M", _words("heren", "mannen")),
    ("F", _abbr("DD")), ("F", _words("dames", "vrouwen")),
    ("X", _abbr("GD")), ("X", _words("gemengd", "mixed")),
]

OPPOSITE = {"M": "F", "F": "M"}


def _category(text: str | None) -> str | None:
    """'M', 'F', 'X' (mixed) or None for one piece of text. Contradicting hints give None."""
    if not text:
        return None
    found = {cat for cat, rx in _HINTS if rx.search(text)}
    return found.pop() if len(found) == 1 else None


def draw_category(draw: str | None, event_name: str | None = None) -> str | None:
    """Category of a match: from the draw, or from the event name when the draw says nothing."""
    return _category(draw) or _category(event_name)


class MatchTeams(NamedTuple):
    draw: str | None
    event_name: str | None
    team1: tuple[int, int]
    team2: tuple[int, int]


class Inferred(NamedTuple):
    gender: str
    reason: str          # e.g. "HD5 - Groep E" or "mixed draw with Anna (F)"


def infer(matches: Iterable[MatchTeams], manual: dict[int, str | None] | None = None,
          names: dict[int, str] | None = None) -> dict[int, Inferred]:
    """{player_id: Inferred} for every player whose gender follows from the draws.

    1. Men's and women's draws: every player in them. A player seen in both gets nothing.
    2. Mixed draws: the partner of a player whose gender is known (manually or from step 1) is
       the opposite. Repeated until nothing changes; contradicting hints give nothing.

    `manual` is only used as evidence for step 2; the caller lets it win over the result.
    """
    manual = {k: v for k, v in (manual or {}).items() if v in ("M", "F")}
    names = names or {}
    direct: dict[int, dict[str, str]] = defaultdict(dict)      # pid -> {gender: first draw seen}
    mixed: list[tuple[int, int, str]] = []
    for m in matches:
        cat = draw_category(m.draw, m.event_name)
        label = m.draw or m.event_name or ""
        for a, b in (m.team1, m.team2):
            if cat in ("M", "F"):
                direct[a].setdefault(cat, label)
                direct[b].setdefault(cat, label)
            elif cat == "X":
                mixed.append((a, b, label))

    out = {pid: Inferred(g, next(iter(seen.values()))) for pid, seen in direct.items()
           if len(seen) == 1 for g in seen}
    conflicted = {pid for pid, seen in direct.items() if len(seen) > 1}

    def known(pid: int) -> str | None:
        return manual.get(pid) or (out[pid].gender if pid in out else None)

    changed = True
    while changed:
        changed = False
        votes: dict[int, dict[str, str]] = defaultdict(dict)
        for a, b, label in mixed:
            for me, partner in ((a, b), (b, a)):
                if me in out or me in manual or me in conflicted:
                    continue
                g = known(partner)
                if g:
                    who = names.get(partner, "partner")
                    votes[me].setdefault(OPPOSITE[g], f"mixed draw {label} with {who} ({g})")
        for pid, seen in votes.items():
            if len(seen) == 1:
                out[pid] = Inferred(*next(iter(seen.items())))
                changed = True
            else:
                conflicted.add(pid)
    return out
