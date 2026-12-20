"""The estimates of the gender constants must not depend on their current setting."""
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from padel import rating
from padel.pages import data_checks

C_TRUE = (1.6, 1.4, 1.0)      # c3 deliberately unlike c1 and c2 - c1/2
MATCHES = [   # (team 1 ratings, team 2 ratings, genders, sets)
    ([6.0, 6.5], [5.8, 6.2], (["M", "F"], ["M", "M"]), [(6, 3), (6, 4)]),           # 1 v 0
    ([6.2, 6.6], [5.6, 5.9], (["M", "M"], ["F", "M"]), [(6, 4), (4, 6), (10, 7)]),  # 0 v 1
    ([7.0, 7.2], [5.9, 6.1], (["F", "F"], ["M", "M"]), [(6, 2), (6, 4)]),           # 2 v 0
    ([6.4, 6.6], [6.0, 6.1], (["F", "F"], ["M", "F"]), [(6, 3), (6, 3)]),           # 2 v 1
    ([6.1, 6.3], [6.7, 6.6], (["M", "F"], ["F", "F"]), [(6, 2), (6, 4)]),           # 1 v 2
    ([6.0, 6.0], [6.1, 6.0], (["M", "F"], ["M", "F"]), [(6, 4), (6, 4)]),           # 1 v 1: no information
    ([6.0, 6.4], [6.2, 6.1], (["M", "?"], ["M", "M"]), [(6, 1), (6, 1)]),           # a gender unknown
]


def raw_frame() -> pd.DataFrame:
    rows = []
    for i, (t1, t2, g, sets) in enumerate(MATCHES):
        known = tuple([x if x in ("M", "F") else None for x in team] for team in g)
        p = rating.predict(t1, t2, sets, known, C_TRUE, winner="a")
        assert p.change_a < 0          # every sample must carry information
        row = {"match_id": i, "date": date(2026, 1, i + 1), "season": "2025 - 2026", "walkover": False,
               "sets": sets, "winner": 1, "reported_change": round(p.change_a, 4)}
        for slot, r, gender in zip(("t1p1", "t1p2", "t2p1", "t2p2"), t1 + t2, known[0] + known[1]):
            row[f"{slot}_rating"], row[f"{slot}_gender"], row[f"{slot}_name"] = r, gender, slot
        rows.append(row)
    return pd.DataFrame(rows)


@pytest.mark.parametrize("current", [(0.0, 0.0, 0.0), (1.4, 1.6, 0.6), C_TRUE, (2.5, 0.3, 2.0)])
def test_estimates_do_not_depend_on_the_current_constants(current):
    ctx = SimpleNamespace(raw=raw_frame(), formula_from="2025 - 2026", c=current)
    n_checked, _, samples = data_checks.formula_check(ctx)
    assert n_checked == len(MATCHES)
    found = [rating.estimate_c(samples, pairing) for pairing in rating.PAIRINGS]
    assert [n for _, n in found] == [2, 1, 2]
    assert [est for est, _ in found] == pytest.approx(list(C_TRUE), abs=0.01)


def test_asymmetric_table():
    ctx = SimpleNamespace(raw=raw_frame(), formula_from="2025 - 2026", c=C_TRUE)
    asym = data_checks.asymmetric_matches(data_checks.formula_check(ctx)[2]).set_index("women")
    assert sorted(asym.index) == ["0 v 1", "1 v 0", "1 v 2", "2 v 0", "2 v 1"]
    assert asym["fits"].all()                                   # the true constants fit every match
    assert asym.loc["2 v 0", "fitting value"] == pytest.approx(1.4, abs=0.01)
    assert asym.loc["2 v 1", "constant"] == "c₃"
    assert asym.loc["2 v 1", "fitting value"] == pytest.approx(1.0, abs=0.01)
    ctx.c = (1.6, 1.4, 2 * 1.4 - 1.6)                           # the per-team model: c3 = 2 c2 - c1
    asym = data_checks.asymmetric_matches(data_checks.formula_check(ctx)[2]).set_index("women")
    assert not asym.loc["2 v 1", "fits"] and not asym.loc["1 v 2", "fits"]
    assert asym.loc[["1 v 0", "0 v 1", "2 v 0"], "fits"].all()
