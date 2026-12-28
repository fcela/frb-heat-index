"""Tests for the discount window primary credit pulse indicator.

Run: python3 tests/test_pulse_discount_window.py (plain python3, no pytest).

The indicator is a plain FRED registration (WLCFLPCL, H.4.1 Wednesday
levels), so the tests pin the registration/provenance contract and the
committed CSV structure. No live calls; no date bound on the committed
data, so a late weekly run cannot fail it.
"""

import sys
from pathlib import Path

import polars as pl

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from src.pulse.segments import SEGMENTS


def test_discount_window_registration():
    plumbing = SEGMENTS["plumbing"]["indicators"]
    assert "discount_window" in plumbing
    ind = plumbing["discount_window"]
    assert ind["fred_id"] == "WLCFLPCL"
    assert ind["series_id"] == "WLCFLPCL"
    assert ind["status"] == "live"
    assert ind["unit"] == "USD millions"
    assert "Wednesday" in ind["frequency"]
    assert ind["source_url"].endswith("/WLCFLPCL")
    # Primary credit only: the no-splice caveats are part of the contract.
    assert "Bank Term Funding" in ind["note"]
    assert "not spliced" in ind["note"]
    # Adjacency: wholesale funding sequence FHLB -> discount window.
    keys = list(plumbing)
    assert keys.index("discount_window") == keys.index("fhlb") + 1


def test_discount_window_committed_data():
    path = REPO / "data" / "pulse" / "plumbing" / "discount_window.csv"
    df = pl.read_csv(path, try_parse_dates=True)
    assert df.columns == ["date", "value"]
    assert df.height > 1000  # weekly from 2002-12-18
    assert df["date"].is_sorted()
    assert df["date"].n_unique() == df.height
    assert df["value"].min() >= 0
    # The SVB-week spike is in the committed history.
    assert df["value"].max() > 100_000


if __name__ == "__main__":
    test_discount_window_registration()
    test_discount_window_committed_data()
    print("ALL PASS")
