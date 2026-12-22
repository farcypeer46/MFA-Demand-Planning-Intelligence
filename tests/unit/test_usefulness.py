"""Usefulness sheets: drawn by code, rated by people, never overwritten once rated."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from mfa.model_validation.usefulness import _write, has_ratings, summarize


def test_rated_sheet_is_never_overwritten(tmp_path: Path) -> None:
    p = tmp_path / "u.csv"
    df = pd.DataFrame({"x": range(30)})
    assert _write(p, df, 20, 0).startswith("written")
    assert not has_ratings(p)
    sheet = pd.read_csv(p)
    sheet.loc[0, "rating_1_to_5"] = 4
    sheet.to_csv(p, index=False)
    assert _write(p, pd.DataFrame({"x": range(5)}), 20, 0) == "kept (ratings present)"
    assert len(pd.read_csv(p)) == 20


def test_summary_counts_only_entered_ratings(tmp_path: Path) -> None:
    p = tmp_path / "u.csv"
    pd.DataFrame({"rating_1_to_5": [5, 4, None, 4]}).to_csv(p, index=False)
    s = summarize(p)
    assert s["rated"] == 3 and s["distribution"] == {4: 2, 5: 1}
    assert abs(s["mean"] - 13 / 3) < 1e-9
