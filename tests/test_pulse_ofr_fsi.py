"""Tests for the OFR Financial Stress Index pulse indicator.

Run: python3 tests/test_pulse_ofr_fsi.py (plain python3, no pytest).

The fixture under tests/fixtures/pulse/ofr_fsi.csv is a trimmed real OFR
payload (first three rows, the 2026-05-15 CEMBI-correction row, and the
2026-11-30–12-02 tail as published), so the parse tests make zero live
calls. The committed-data test reads data/pulse/firmwide/ofr_fsi.csv for
structure only — no date bound, so a late weekly run cannot fail it.
"""

import datetime as dt
import sys
from pathlib import Path

import polars as pl

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from src.pulse import ofr_fsi
from src.pulse.build_pulse import fetch_indicator
from src.pulse.segments import SEGMENTS

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "pulse"


def load(name: str) -> str:
    return (FIXTURES / name).read_text()


def file_transport(text: str):
    def transport(url, timeout=60):
        return text
    return transport


def approx(got: float, want: float, tol: float = 1e-9) -> None:
    assert abs(got - want) < tol, (got, want)


def test_ofr_fsi_fixture_parses():
    df = ofr_fsi.parse_ofr_fsi(load("ofr_fsi.csv"))
    assert df.columns == ["date", "value", "component"]
    assert df.height == 14  # 7 dates x 2 components
    assert sorted(df["component"].unique().to_list()) == ["OFR FSI", "United States"]
    head = df.filter(pl.col("component") == "OFR FSI")
    us = df.filter(pl.col("component") == "United States")
    assert head["date"].to_list() == sorted(head["date"].to_list())
    approx(head["value"][0], 2.14)  # 2000-01-03 headline
    approx(head["value"].last(), -1.783)  # 2026-12-02 headline
    approx(us["value"].last(), -0.892)  # 2026-12-02 US contribution
    # The three regional contributions sum to the headline on every
    # fixture row (checked against the raw CSV, which carries all three).
    raw = pl.read_csv(FIXTURES / "ofr_fsi.csv")
    for r in raw.iter_rows(named=True):
        total = r["United States"] + r["Other advanced economies"] + r["Emerging markets"]
        approx(total, r["OFR FSI"], tol=1e-6)
    print("ok test_ofr_fsi_fixture_parses")


def test_ofr_fsi_cembi_correction_row_present():
    # The OFR banner names 2026-05-15, 18, 21, 22 as corrected; the
    # fixture carries the first of those rows with its corrected values.
    df = ofr_fsi.parse_ofr_fsi(load("ofr_fsi.csv"))
    row = df.filter(
        (pl.col("date") == dt.date(2026, 5, 15))
        & (pl.col("component") == "OFR FSI")
    )
    assert row.height == 1
    approx(row["value"][0], -2.27)
    print("ok test_ofr_fsi_cembi_correction_row_present")


def test_ofr_fsi_rejects_bad_payloads():
    expect = load("ofr_fsi.csv")
    renamed = expect.replace("OFR FSI", "FSI", 1)
    for bad, what in (
        (renamed, "renamed headline column must raise"),
        (expect.replace("2026-12-02,-1.783", "2026-12-02,"), "null headline must raise"),
        (expect + "2026-12-02,-1.783,-0.829,-0.402,-0.292,-0.062,-0.198,-0.892,-0.433,-0.458\n",
         "duplicate date must raise"),
        ("", "empty body must raise"),
    ):
        try:
            ofr_fsi.parse_ofr_fsi(bad)
        except RuntimeError:
            continue
        raise AssertionError(what)
    print("ok test_ofr_fsi_rejects_bad_payloads")


def test_ofr_fsi_wired_in_firmwide():
    ind = SEGMENTS["firmwide"]["indicators"]["ofr_fsi"]
    assert ind["status"] == "live"
    assert ind["source_url"] == "https://www.financialresearch.gov/financial-stress-index/"
    assert "two-business-day" in ind["frequency"]
    assert "financialresearch.gov" in ind["source"]
    print("ok test_ofr_fsi_wired_in_firmwide")


def test_ofr_fsi_fetch_indicator_dispatch():
    # fetch_indicator must route ofr_fsi to the OFR fetcher (transport
    # injected through the module so no live call happens here).
    orig = ofr_fsi.fetch_ofr_fsi
    try:
        ofr_fsi.fetch_ofr_fsi = lambda transport=None: ofr_fsi.parse_ofr_fsi(
            load("ofr_fsi.csv")
        )
        df = fetch_indicator("ofr_fsi", SEGMENTS["firmwide"]["indicators"]["ofr_fsi"])
        assert df.height == 14
        assert set(df["component"].unique().to_list()) == {"OFR FSI", "United States"}
    finally:
        ofr_fsi.fetch_ofr_fsi = orig
    print("ok test_ofr_fsi_fetch_indicator_dispatch")


def test_ofr_fsi_committed_csv_structure():
    p = REPO / "data" / "pulse" / "firmwide" / "ofr_fsi.csv"
    assert p.exists(), "committed OFR FSI CSV missing — run the build first"
    df = pl.read_csv(p)
    assert df.columns == ["date", "value", "component"]
    assert sorted(df["component"].unique().to_list()) == ["OFR FSI", "United States"]
    dates = df.with_columns(pl.col("date").str.to_date())["date"]
    assert dates.min() == dt.date(2000, 1, 3)
    assert df["value"].is_finite().all()
    print(f"ok test_ofr_fsi_committed_csv_structure "
          f"({df.height} rows, last {dates.max()})")


if __name__ == "__main__":
    test_ofr_fsi_fixture_parses()
    test_ofr_fsi_cembi_correction_row_present()
    test_ofr_fsi_rejects_bad_payloads()
    test_ofr_fsi_wired_in_firmwide()
    test_ofr_fsi_fetch_indicator_dispatch()
    test_ofr_fsi_committed_csv_structure()
    print("all OFR FSI tests pass")
