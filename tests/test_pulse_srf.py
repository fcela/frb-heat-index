"""Tests for the Standing Repo Facility take-up pulse indicator.

Run: python3 tests/test_pulse_srf.py (plain python3, no pytest).

Fixture payloads are trimmed real NY Fed API operations (2026-11-30
morning and afternoon Repo operations plus the same day's Reverse Repo,
and a pre-facility 2020 overnight Repo operation), so the parse tests
make zero live calls. The committed-data test reads
data/pulse/plumbing/srf_usage.csv for structure only — no date bound,
so a late weekly run cannot fail it.
"""

import datetime as dt
import json
import sys
from pathlib import Path

import polars as pl

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from src.pulse import srf
from src.pulse.segments import SEGMENTS


def op(date, op_type, term, accepted):
    return {"operationDate": date, "operationType": op_type,
            "term": term, "totalAmtAccepted": accepted}


# 2026-11-30 as published: morning Repo $24.750B, afternoon Repo
# $16.918B; the day's Reverse Repo (ON RRP) must not count. The 2020
# overnight Repo operation predates the facility and must not count.
PAYLOAD = {"repo": {"operations": [
    op("2026-11-30", "Repo", "Overnight", 24_750_000_000),
    op("2026-11-30", "Repo", "Overnight", 16_918_000_000),
    op("2026-11-30", "Reverse Repo", "Overnight", 500_000_000),
    op("2026-12-01", "Repo", "Overnight", 34_009_000_000),
    op("2026-12-01", "Repo", "Term", 5_000_000_000),
    op("2020-03-12", "Repo", "Overnight", 100_000_000_000),
]}}


def test_srf_parse_sums_overnight_repo_only():
    df = srf.parse_srf_operations([PAYLOAD])
    assert df.columns == ["date", "value"]
    assert df["date"].to_list() == [dt.date(2026, 11, 30),
                                     dt.date(2026, 12, 1)]
    assert abs(df["value"][0] - 41.668) < 1e-9
    assert abs(df["value"][1] - 34.009) < 1e-9


def test_srf_parse_fails_closed():
    for bad in [{}, {"repo": {}}, {"repo": {"operations": "nope"}},
                {"repo": {"operations": [op("2026-12-01", "Repo",
                                             "Overnight", -1)]}},
                {"repo": {"operations": [{"operationType": "Repo"}]}}]:
        try:
            srf.parse_srf_operations([bad])
        except RuntimeError:
            continue
        raise AssertionError(f"accepted bad payload: {bad}")


def test_srf_fetch_chunks_by_year():
    urls = []

    def transport(url, timeout=60):
        urls.append(url)
        return json.dumps(PAYLOAD)

    df = srf.fetch_srf_usage(transport=transport,
                             today=dt.date(2026, 12, 14))
    assert len(urls) == 6  # 2021..2026
    assert "startDate=2021-07-29" in urls[0]
    assert "endDate=2026-12-14" in urls[-1]
    # The same fixture returned per chunk sums across chunks; only the
    # shape is asserted here, values are pinned by the parse test.
    assert df.height == 2


def test_srf_registered_in_plumbing():
    ind = SEGMENTS["plumbing"]["indicators"]["srf_usage"]
    assert ind["status"] == "live"
    assert ind["unit"] == "USD billions"
    assert "markets.newyorkfed.org" in ind["source"]


def test_srf_committed_data_structure():
    path = REPO / "data" / "pulse" / "plumbing" / "srf_usage.csv"
    df = pl.read_csv(path, try_parse_dates=True)
    assert df.columns == ["date", "value"]
    assert df.height > 1000
    assert df["date"].min() == dt.date(2021, 7, 29)
    assert df["date"].to_list() == sorted(df["date"].to_list())
    assert df["value"].min() >= 0
    assert df["value"].max() > 40  # the 2025-12-31 / 2026-11-30 spikes


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok {name}")
    print("test_pulse_srf: ALL PASS")
