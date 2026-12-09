"""Tests for the bank HTM unrealized losses pulse indicator.

Run: python3 tests/test_htm_unrealized.py (plain python3, no pytest).

The discovery and parse tests make zero live calls: discovery runs against
fixture landing-page HTML, parsing against a synthetic QBP workbook built
in memory. The committed-data test pins the Q3 2026 refresh (FDIC QBP
released 2026-11-24): last row 2026-07-01 / $295.547B, and the 72
pre-2012 history rewrites the Q3 2026 workbook carries against the Q2
2026 vintage, recorded in the metadata.
"""

import datetime as dt
import io
import json
import sys
from pathlib import Path

import polars as pl

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from src.pulse import htm_unrealized


def approx(got: float, want: float, tol: float = 1e-9) -> None:
    assert abs(got - want) < tol, (got, want)


def test_discover_report_page_prefers_latest_across_schemes():
    # FDIC moved report pages from the legacy `2q-2026` scheme to the
    # `q3-2026` scheme; the old first-match code silently pinned discovery
    # to Q2 2026 once Q3 shipped under the new scheme.
    html = """
    <a href="/quarterly-banking-profile/quarterly-banking-profile-2q-2026">Q2</a>
    <a href="/quarterly-banking-profile/quarterly-banking-profile-q3-2026">Q3</a>
    <a href="/quarterly-banking-profile/quarterly-banking-profile-q1-2026">Q1</a>
    """
    assert htm_unrealized.discover_report_page(html) == (
        "/quarterly-banking-profile/quarterly-banking-profile-q3-2026"
    )
    # Legacy-only landing still resolves to the latest legacy page.
    legacy = """
    <a href="/quarterly-banking-profile/quarterly-banking-profile-1q-2026">Q1</a>
    <a href="/quarterly-banking-profile/quarterly-banking-profile-2q-2026">Q2</a>
    """
    assert htm_unrealized.discover_report_page(legacy) == (
        "/quarterly-banking-profile/quarterly-banking-profile-2q-2026"
    )
    print("ok test_discover_report_page_prefers_latest_across_schemes")


def test_discover_report_page_rejects_no_match():
    try:
        htm_unrealized.discover_report_page("<html><body>no links</body></html>")
    except RuntimeError as e:
        assert "could not find latest QBP report page" in str(e)
    else:
        raise AssertionError("expected RuntimeError for a landing page with no report links")
    print("ok test_discover_report_page_rejects_no_match")


def _synthetic_workbook() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Balance Sheet"
    ws.cell(row=6, column=1, value="Item")
    ws.cell(row=6, column=2, value="")
    for ci, q in enumerate(["2026Q1", "2026Q2", "2026Q3", "2026Q4"]):
        ws.cell(row=6, column=3 + ci, value=q)
    ws.cell(row=40, column=2,
           value="    Available for sale on non-equity securities unrealized gain/loss")
    for ci, v in enumerate([-100000.0, -109809.231, -190483.647, -150000.0]):
        ws.cell(row=40, column=3 + ci, value=v)
    ws.cell(row=43, column=2,
           value="    Held to maturity on non-equity securities unrealized gain/loss")
    # $ millions, gain/loss (losses negative); 2026Q4 is 'N/A' and skipped.
    for ci, v in enumerate([-214498.485, -216868.084, -295546.835, "N/A "]):
        ws.cell(row=43, column=3 + ci, value=v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_parse_workbook_sign_flips_and_converts():
    df = htm_unrealized.parse_workbook(_synthetic_workbook())
    assert df.columns == ["date", "value"]
    assert df.height == 3, "the 'N/A' quarter must be skipped"
    rows = [(str(d), v) for d, v in df.iter_rows()]
    approx(rows[0][1], 214.498485)
    approx(rows[1][1], 216.868084)
    approx(rows[2][1], 295.546835)
    assert rows[0][0] == "2026-01-01"
    assert rows[2][0] == "2026-07-01"
    print("ok test_parse_workbook_sign_flips_and_converts")


def test_parse_workbook_rejects_missing_sheet():
    import openpyxl

    wb = openpyxl.Workbook()
    buf = io.BytesIO()
    wb.save(buf)
    try:
        htm_unrealized.parse_workbook(buf.getvalue())
    except RuntimeError as e:
        assert "'Balance Sheet' sheet missing" in str(e)
    else:
        raise AssertionError("expected RuntimeError for a workbook without the sheet")
    print("ok test_parse_workbook_rejects_missing_sheet")


def test_committed_csv_pins_q3_2026_refresh():
    p = REPO / "data" / "pulse" / "filings" / "htm_unrealized.csv"
    df = pl.read_csv(p).with_columns(pl.col("date").str.to_date())
    assert df.columns == ["date", "value"]
    assert df.height == 131
    last_date, last_value = df.tail(1).row(0)
    assert last_date == dt.date(2026, 7, 1), last_date
    approx(last_value, 295.547, tol=1e-3)
    # The Q3 2026 print jumps from $216.868B (Q2) — the FDIC's own headline
    # total (HTM + AFS) is $486B; this series is HTM-only, so it must not
    # equal $486B.
    assert last_value < 400, "HTM-only value must not be the $486B HTM+AFS total"
    meta = json.loads((REPO / "data/pulse/_meta.json").read_text())
    entry = meta["indicators"]["filings/htm_unrealized"]
    assert entry["last_observation"] == "2026-07-01"
    approx(entry["last_value"], 295.547, tol=1e-3)
    assert entry["n_observations"] == 131
    rewrites = entry.get("history_rewrites", [])
    assert len(rewrites) == 72, f"expected 72 pre-2012 rewrites, got {len(rewrites)}"
    assert rewrites[0]["date"] == "1994-01-01"
    assert rewrites[-1]["date"] == "2011-10-01"
    print("ok test_committed_csv_pins_q3_2026_refresh")


if __name__ == "__main__":
    test_discover_report_page_prefers_latest_across_schemes()
    test_discover_report_page_rejects_no_match()
    test_parse_workbook_sign_flips_and_converts()
    test_parse_workbook_rejects_missing_sheet()
    test_committed_csv_pins_q3_2026_refresh()
    print("all HTM unrealized tests pass")
