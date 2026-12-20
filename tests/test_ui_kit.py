"""The table helpers in padel.ui that need no browser: what a cell holds for each format."""
import pandas as pd

from padel import ui as kit


def test_gain_columns_hold_the_change_of_the_rating_number():
    df = pd.DataFrame({"gain": [0.3186, -0.0736, 0.0, None], "clamp_effect": [-0.01, 0.02, 0.0, None],
                       "own_rating": [5.0, 5.1, 5.2, 5.3]})
    fmts = {c: kit.COLUMNS[c][1] for c in df.columns}
    rows = kit._rows(df, list(df.columns), fmts)
    assert [r["gain"] for r in rows] == [-0.3186, 0.0736, 0.0, None]     # flipped, -0.0 normalised
    assert str(rows[2]["gain"]) == "0.0"
    assert [r["clamp_effect"] for r in rows] == [-0.01, 0.02, 0.0, None]  # already a change: as is
    assert [r["own_rating"] for r in rows] == [5.0, 5.1, 5.2, 5.3]


def test_every_rating_delta_column_uses_a_delta_format():
    deltas = ["gain", "predicted_gain", "performance", "clamp_effect", "net_gain", "total_performance",
              "avg_performance"]
    assert all(kit._is_delta(kit.COLUMNS[c][1]) for c in deltas)
    assert kit.COLUMNS["clamp_effect"][1].startswith("chg")       # sign unchanged: negative = saved
    tone = kit._js_tone("gain", "gain4")
    assert "r < 0 ? 'ph-win'" in tone and "r > 0 ? 'ph-loss'" in tone


def test_shown_values_match_the_table():
    df = pd.DataFrame({"gain": [0.1, -0.2], "expected": [0.6, 0.4]})
    assert list(kit.shown_values(df, "gain")) == [-0.1, 0.2]
    assert list(kit.shown_values(df, "expected")) == [0.6, 0.4]


def test_every_leaderboard_column_has_a_label_and_format():
    from padel import metrics
    assert [c for c in metrics.LEADERBOARD_COLUMNS if c not in kit.COLUMNS] == []
    assert kit._is_delta(kit.COLUMNS["avg_gain"][1])          # a rating change: shown as the change of the number
