"""Dealer-financing units regression (issue #203).

b_z1 computed dealer financing as 100 * (repo assets + repo
liabilities) / GDP with the repo legs in $M and GDP in $B, which is
1000x the true-percent scale the shipped panel stores. The formula
could not reproduce data/panel_quarterly.csv, so a fresh full rebuild
would have published broker-dealer financing 1000x too large.

The fixture raw inputs below are the real Z.1 repo legs ($M) and GDP
($B SAAR) for 2025Q3/Q4; the pinned outputs are the shipped panel's
values for those quarters. The remaining b_z1 inputs only need to
exist, so they carry round placeholder values.
"""
from pathlib import Path

import pytest

from src import build_panel

# Real inputs: Z.1 FL662051003 / FL662151003 ($M), FRED GDP ($B SAAR).
REAL = {
    "GDP": [("2025-07-01", 31180.493), ("2025-10-01", 31462.523)],
    "BOGZ1FL662051003Q": [("2025-09-30", 1856761.0), ("2025-12-31", 1989615.0)],
    "BOGZ1FL662151003Q": [("2025-09-30", 2700786.0), ("2025-12-31", 2827811.0)],
}

PLACEHOLDER_IDS = [
    "BOGZ1FL664090005Q", "BOGZ1FL664190005Q", "BOGZ1FL794141005Q",
    "BOGZ1FL793169175Q", "BOGZ1FL792050005Q", "BOGZ1FL793069175Q",
    "BOGZ1FL792150005Q", "BOGZ1FL634090005Q", "BOGZ1FL793063005Q",
    "BOGZ1FL794035005Q", "BOGZ1FL794090005Q", "BOGZ1FL794190005Q",
    "BOGZ1FA674190005Q",
]


def write_raw(raw: Path) -> None:
    for sid, rows in REAL.items():
        lines = [f"observation_date,{sid}"] + [f"{d},{v}" for d, v in rows]
        (raw / f"fred_{sid}.csv").write_text("\n".join(lines) + "\n")
    for sid in PLACEHOLDER_IDS:
        (raw / f"fred_{sid}.csv").write_text(
            f"observation_date,{sid}\n2025-09-30,1000000.0\n2025-12-31,1000000.0\n")


def test_dealer_financing_true_percent_scale(tmp_path):
    write_raw(tmp_path)
    dealer = build_panel.b_z1(tmp_path)[
        "Broker Dealer Leverage (Dealer financing)"]
    got = {r["quarter"]: r["value"] for r in dealer.iter_rows(named=True)}
    # Shipped panel values (data/panel_quarterly.csv). The buggy
    # formula produced exactly 1000x these.
    assert got["2025Q3"] == pytest.approx(14.616661128481836, rel=1e-12)
    assert got["2025Q4"] == pytest.approx(15.31163282741184, rel=1e-12)
