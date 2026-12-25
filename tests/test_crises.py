"""Tests for the Comparing Crises layer (src/crises).

Run: python3 tests/test_crises.py

Covers: the crisis rule on synthetic fixture series (a decline
under 20% is not a crisis; a peak that is never regained stays
"not yet"; the latest high to date is the incomplete current
episode); normalization (percent change vs peak, exactly 0.0 at the
peak offset) and depths in the committed bundle; the peak alignment
(months from peak, 0 at the peak index, on every window) and one
chart per quantity (every bundle quantity has exactly one chart
definition, no chart mixes quantities); provenance on every charted series
(source, source_url, definition, frequency, as-of); the current
episode is labelled incomplete with no extrapolated points; the two
GDP panels are separate with the 1947 break labelled; the parsers
(Shiller xls, multpl tables, BLS API, arestockscheap CSV, Yahoo
monthly averages) on fixtures with zero live calls; and the
archive-only rebuild — with every fetch failing, the builder
reproduces the committed package's crisis list, windows, GDP
episodes, and representative section exactly; the representative
episodes (seven known crises, peaks determined from the data:
daily closing peaks from the full Yahoo history, monthly series at
their own peak months, GDP at the NBER peak quarter), the daily
archive (1927-12-30 to the latest session), and the daily workflow
schedule; and the "Is this time different?" context section — the
eight-dimension comparison of the current episode against the six
completed ones, with verdicts that follow stated rules — whose
numbers re-derive from the bundle, the monthly and daily archives,
and the site's AI financing and pulse bundles.
"""

import datetime as dt
import io
import json
import math
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import polars as pl

from src.crises import build_crises as bc

# The live archive and bundle (data/crises, docs/data/crises.json)
# move with every daily run, so exact values cannot be pinned against
# them. Value-level tests run against a frozen vintage instead: the
# archive and the pulse / AI financing inputs exactly as they stood
# on the 2026-12-09 build (tests/fixtures/crises_vintage, gzipped),
# rebuilt offline at import into a temporary tree. The rebuild is
# deterministic and reproduces the committed 2026-12-09 bundle
# exactly. Tests of the live archive and bundle (test_live_*) check
# only invariants that hold on any day.
LIVE_ARCH = REPO / "data" / "crises"
LIVE_BUNDLE = REPO / "docs" / "data" / "crises.json"
VINTAGE_DATE = dt.date(2026, 12, 9)
VINTAGE_SRC = REPO / "tests" / "fixtures" / "crises_vintage"


def _boom(url, timeout=60):
    raise RuntimeError("fixture: no network")


FAILING_TRANSPORTS = {k: _boom for k in (
    "shiller", "multpl_price", "multpl_cape", "asc_pe", "bls", "yahoo",
    "fred_unrate", "fred_fedfunds", "fred_gdpc1", "fred_gdp",
    "fred_usrec", "fred_macro",
    "maddison", "measuringworth_gdp", "measuringworth_pop")}


def _build_vintage() -> Path:
    import atexit
    import contextlib
    import gzip
    root = Path(tempfile.mkdtemp(prefix="crises_vintage_"))
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    for src in VINTAGE_SRC.rglob("*.gz"):
        dst = root / src.relative_to(VINTAGE_SRC).with_suffix("")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(gzip.decompress(src.read_bytes()))
    with contextlib.redirect_stdout(io.StringIO()):
        bc.build(transports=FAILING_TRANSPORTS, repo=root,
                 today=VINTAGE_DATE)
    return root


VINTAGE = _build_vintage()
ARCH = VINTAGE / "data" / "crises"


def _monthly_frame(prices, start=dt.date(2000, 1, 1)):
    dates = []
    y, m = start.year, start.month
    for _ in prices:
        dates.append(dt.date(y, m, 1))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return pl.DataFrame({
        "date": dates,
        "price_nominal": [float(p) for p in prices],
        "cape": [None] * len(prices),
        "pe_trailing": [None] * len(prices),
        "cpi": [100.0] * len(prices),
        "price_real": [float(p) for p in prices],
        "pe_estimated": [0] * len(prices),
        "cape_estimated": [0] * len(prices),
    })


# ----------------------------------------------------------------------
# the crisis rule on fixtures
# ----------------------------------------------------------------------


TR_KEYS = {"depth_pct_tr", "months_to_regain_peak_tr",
           "regain_status_tr", "dividends_estimated"}


def _strip_tr(crises):
    """Crisis rows without the total-return fields, which depend on
    whether the run saw Shiller's dividends."""
    return [{k: v for k, v in c.items() if k not in TR_KEYS} for c in crises]


def test_rule_finds_regained_and_unregained_and_misses_small():
    # Peak 150 at m10, trough 100 at m20 (-33.3%, regained at m30);
    # a -13.9% dip off a 180 peak at m45 (not a crisis); a 185 peak
    # at m60 falling to 120 by the series end (-35.1%, never regained).
    prices = []
    prices += [100 + 5 * i for i in range(11)]          # m0..m10 -> 150
    prices += [145 - 5 * i for i in range(10)]          # m11..m20 -> 100
    prices += [105 + 5 * i for i in range(10)]          # m21..m30 -> 150
    prices += [150 + 2 * i for i in range(1, 16)]       # m31..m45 -> 180
    prices += [180 - 5 * i for i in range(1, 6)]        # m46..m50 -> 155
    prices += [155 + 3 * i for i in range(1, 11)]       # m51..m60 -> 185
    prices += [185 - 13 * i for i in range(1, 6)]       # m61..m65 -> 120
    assert len(prices) == 66, len(prices)
    dates = _monthly_frame(prices)["date"].to_list()
    raw = bc.derive_crises(prices, dates)
    recorded = [c for c in raw if not c["current"]]
    assert [dates[c["peak_idx"]] for c in recorded] == [
        dt.date(2000, 11, 1), dt.date(2005, 1, 1)], recorded
    first, second = recorded
    assert abs(first["depth"] - 100 * (150 - 100) / 150) < 1e-9
    assert first["regain_idx"] is not None, "first crisis is regained"
    assert second["regain_idx"] is None, "second crisis never regained"
    assert abs(second["depth"] - 100 * (185 - 120) / 185) < 1e-9
    # The -13.9% dip (180 -> 155) produced no crisis.
    assert len(recorded) == 2
    # The last local peak is the second crisis's own peak, so no
    # separate current episode is appended on top of it.
    assert not any(c["current"] for c in raw)
    print("ok rule: regained + unregained crises, sub-20% dip missed")


def test_rule_current_episode_is_incomplete():
    # A steady rise to a high at m20, then a -5% drift to the end:
    # no 20% crisis, but the latest high is the current episode.
    prices = [100 + 2 * i for i in range(21)]       # m0..m20 -> 140
    prices += [140 - i for i in range(1, 6)]        # m21..m25 -> 135
    dates = _monthly_frame(prices)["date"].to_list()
    raw = bc.derive_crises(prices, dates)
    assert [c for c in raw if not c["current"]] == []
    cur = [c for c in raw if c["current"]]
    assert len(cur) == 1
    assert dates[cur[0]["peak_idx"]] == dt.date(2001, 9, 1)
    assert abs(cur[0]["depth"] - 100 * (140 - 135) / 140) < 1e-9
    print("ok rule: latest high to date is the incomplete current episode")


def test_rule_skips_peaks_inside_a_span():
    # A long decline with a lower rally high inside it: the rally
    # high is skipped, the episode stays one crisis.
    prices = [100 + 5 * i for i in range(11)]       # m0..m10 -> 150
    prices += [150 - 4 * i for i in range(1, 11)]   # m11..m20 -> 110
    prices += [110 + 2 * i for i in range(1, 6)]    # m21..m25 -> 120
    prices += [120 - 4 * i for i in range(1, 11)]   # m26..m35 -> 80
    prices += [80 + 5 * i for i in range(1, 11)]    # m36..m45 -> 130
    prices += [130 + 2 * i for i in range(1, 11)]   # m46..m55 -> 150
    dates = _monthly_frame(prices)["date"].to_list()
    raw = bc.derive_crises(prices, dates)
    recorded = [c for c in raw if not c["current"]]
    assert len(recorded) == 1, recorded
    assert dates[recorded[0]["peak_idx"]] == dt.date(2000, 11, 1)
    assert dates[recorded[0]["trough_idx"]] == dt.date(2002, 12, 1)
    assert abs(recorded[0]["depth"] - 100 * (150 - 80) / 150) < 1e-9
    # The series ends on a new local peak (150 at m55, regaining the
    # 2000 peak in the final month): it is the current episode with
    # no decline measured yet, not a second crisis.
    cur = [c for c in raw if c["current"]]
    assert len(cur) == 1
    assert dates[cur[0]["peak_idx"]] == dt.date(2004, 8, 1)
    assert abs(cur[0]["depth"]) < 1e-9
    print("ok rule: rally high inside a peak-to-trough span is skipped")


# ----------------------------------------------------------------------
# parsers on fixtures (zero live calls)
# ----------------------------------------------------------------------


def test_shiller_parser_drops_provisional_final_month():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    for _ in range(7):
        ws.append([None] * 13)
    ws.append(["Date", "P", "D", "E", "CPI", "Fraction", "Rate GS10",
               "Price", "Dividend", "Price", "Earnings", "Earnings",
               "CAPE"])
    ws.append([2023.06, 4345.37, 68.71, 181.17, 305.109, None, None,
               None, None, None, None, None, 29.94])
    ws.append([2023.07, 4508.08, None, None, 305.691, None, None,
               None, None, None, None, None, 30.89])
    ws.append([2023.08, 4457.36, None, None, 305.982, None, None,
               None, None, None, None, None, 30.47])
    ws.append([None, "Sept price is Sept 1st close", None, None,
               "Aug/Sept CPI estimated", None, None, None, None,
               None, None, None, None])
    buf = io.BytesIO()
    wb.save(buf)
    df = bc.parse_shiller_bytes(buf.getvalue())
    # The final data month (2023-08) is provisional by the file's own
    # footnote and is dropped; the footnote row is dropped too.
    assert df["date"].to_list() == [dt.date(2023, 6, 1),
                                    dt.date(2023, 7, 1)], df
    assert df["P"].to_list() == [4345.37, 4508.08]
    assert df["CAPE"].to_list() == [29.94, 30.89]
    print("ok shiller parser: header layout, provisional month dropped")


def _multpl_fixture_html():
    rows = [("Sep 1, 2023", "4,409.10"), ("Oct 1, 2023", "4,258.98"),
            ("Nov 1, 2023", "4,460.06"), ("Oct 1, 2026", "7,726.69"),
            ("Nov 1, 2026", "7,599.65"), ("Dec 1, 2026", "7,400.00")]
    body = "".join(
        f"<tr><td>{d}</td><td>{v}</td></tr>" for d, v in rows)
    return f"<html><body><table>{body}</table></body></html>"


def test_multpl_parser_drops_in_progress_month():
    # Complete months run through Nov 2026; the Dec 2026 row is the
    # in-progress month and must be dropped. The Nov 1, 2026 row is
    # a partial-month average in the live table, but the parser's
    # contract is complete-month rows only — the fixture's Nov row is
    # dated in the latest complete month, so it is kept; the live
    # builder drops a partial latest month by taking the Yahoo
    # average instead when multpl lags (see test_assemble_monthly).
    df = bc.parse_multpl_table(_multpl_fixture_html(),
                               dt.date(2026, 11, 1))
    assert df["date"].to_list() == [
        dt.date(2023, 9, 1), dt.date(2023, 10, 1),
        dt.date(2023, 11, 1), dt.date(2026, 10, 1),
        dt.date(2026, 11, 1)], df
    assert df.filter(pl.col("date") == dt.date(2026, 10, 1))[
        "value"].item() == 7726.69
    text = "\n".join(
        ["Sep 1, 2023 4,409.10", "Oct 1, 2023 4,258.98",
         "Oct 1, 2026 7,726.69", "Dec 1, 2026 7,400.00"])
    df2 = bc.parse_multpl_table(text, dt.date(2026, 11, 1))
    assert df2["date"].to_list() == [
        dt.date(2023, 9, 1), dt.date(2023, 10, 1),
        dt.date(2026, 10, 1)]
    print("ok multpl parser: HTML and plain-text rows, in-progress dropped")


def test_bls_parser_keeps_never_published_null():
    payload = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [
        {"seriesID": "CUUR0000SA0", "data": [
            {"year": "2025", "period": "M09", "periodName": "September",
             "value": "336.909"},
            {"year": "2025", "period": "M10", "periodName": "October",
             "value": "-"},
            {"year": "2025", "period": "M11", "periodName": "November",
             "value": "337.0"},
        ]},
    ]}}
    out = bc.parse_bls_json(json.dumps(payload))
    df = out["CUUR0000SA0"]
    assert df["value"].to_list() == [336.909, None, 337.0], df
    bad = {"status": "REQUEST_FAILED", "message": "bad key"}
    try:
        bc.parse_bls_json(json.dumps(bad))
    except RuntimeError as e:
        assert "BLS API error" in str(e)
    else:
        raise AssertionError("BLS error payload must raise")
    print("ok BLS parser: '-' stays null, error payload raises")


def test_asc_csv_and_yahoo_monthly_average():
    text = "date,value\n2026-09-01,25.95\n2026-10-01,25.4\n2026-11-01,23.68\n"
    df = bc.parse_asc_csv(text)
    assert df["value"].to_list() == [25.95, 25.4, 23.68]
    daily = pl.DataFrame({
        "date": [dt.date(2026, 11, d) for d in range(2, 6)],
        "value": [7541.40, 7568.92, 7688.62, 7400.0],
    })
    m = bc.monthly_average_from_daily(daily, dt.date(2026, 11, 1))
    assert m["date"].to_list() == [dt.date(2026, 11, 1)]
    assert abs(m["value"].item()
               - (7541.40 + 7568.92 + 7688.62 + 7400.0) / 4) < 1e-9
    # A December daily bar is not a complete month yet.
    daily2 = pl.DataFrame({
        "date": [dt.date(2026, 11, 3), dt.date(2026, 12, 2)],
        "value": [7500.0, 7300.0],
    })
    m2 = bc.monthly_average_from_daily(daily2, dt.date(2026, 11, 1))
    assert m2["date"].to_list() == [dt.date(2026, 11, 1)]
    print("ok arestockscheap CSV and Yahoo monthly averaging")


def test_assemble_monthly_yahoo_fills_past_multpl():
    arch = _monthly_frame([100.0, 110.0, 121.0],
                          start=dt.date(2023, 7, 1))
    arch = arch.with_columns(
        pl.col("price_nominal").alias("price_nominal"))
    fresh = {
        "shiller": None, "multpl_price": None, "multpl_cape": None,
        "asc_pe": None, "bls_cpi": None,
        "yahoo_monthly": pl.DataFrame({
            "date": [dt.date(2023, 10, 1)],
            "value": [130.0]}),
    }
    out = bc.assemble_monthly(arch, fresh, dt.date(2023, 10, 1))
    assert out["date"].to_list()[-1] == dt.date(2023, 10, 1)
    assert out.filter(pl.col("date") == dt.date(2023, 10, 1))[
        "price_nominal"].item() == 130.0
    print("ok assembly: Yahoo average fills months past multpl")


def test_assemble_monthly_extensions_do_not_overwrite_shiller():
    """Regression (live build 2026-12-09): the extension sources are
    rounded to two decimals, so letting them overwrite Shiller's
    range degraded 1,793 P/E rows and 1,712 CAPE rows. Shiller is
    authoritative through its last month per field (P/E through its
    last month with earnings); extensions apply only after that."""
    dates = [dt.date(2023, m, 1) for m in (5, 6, 7, 8, 9)]
    # The archive lacks the extension months' values (None), so the
    # test proves the extensions actually fill them — not that the
    # archive already had them.
    arch = pl.DataFrame({
        "date": dates,
        "price_nominal": [4300.0, 4345.37285714286, 4508.0755, None, None],
        "cape": [29.5, 29.9395930272315, 30.8909260883331, None, None],
        "pe_trailing": [24.0, 23.985057444073856, None, None, None],
        "cpi": [304.0, 305.109, 305.691, None, None],
        "price_real": [1400.0] * 5,
        "pe_estimated": [0] * 5,
        "cape_estimated": [0] * 5,
    })
    shiller = pl.DataFrame({
        "date": dates[:3],
        "P": [4300.0, 4345.37285714286, 4508.0755],
        "D": [None, 68.71, None],
        "E": [180.0, 181.17, None],
        "CPI": [304.0, 305.109, 305.691],
        "CAPE": [29.5, 29.9395930272315, 30.8909260883331],
    })
    two_dp = lambda v: [round(x, 2) for x in v]
    fresh = {
        "shiller": shiller,
        "multpl_price": pl.DataFrame({
            "date": dates, "value": two_dp([4300.0, 4345.37, 4508.08, 4457.36, 4409.1])}),
        "multpl_cape": pl.DataFrame({
            "date": dates, "value": two_dp([29.5, 29.94, 30.89, 30.47, 29.8])}),
        "asc_pe": pl.DataFrame({
            "date": dates, "value": two_dp([24.0, 23.99, 24.76, 24.16, 23.93])}),
        "bls_cpi": pl.DataFrame({
            "date": dates, "value": [304.0, 305.11, 305.69, 305.98, 307.79]}),
        "yahoo_monthly": None,
    }
    out = bc.assemble_monthly(arch, fresh, dt.date(2023, 9, 1))
    by_date = {r["date"]: r for r in out.iter_rows(named=True)}
    # Shiller range keeps full precision: P/E is P/E, not asc's 2-dp.
    assert by_date[dt.date(2023, 6, 1)]["pe_trailing"] == \
        4345.37285714286 / 181.17
    assert by_date[dt.date(2023, 6, 1)]["cape"] == 29.9395930272315
    assert by_date[dt.date(2023, 7, 1)]["cape"] == 30.8909260883331
    assert by_date[dt.date(2023, 7, 1)]["price_nominal"] == 4508.0755
    # Past Shiller's earnings the asc extension fills (Jul/Aug had no E).
    assert by_date[dt.date(2023, 7, 1)]["pe_trailing"] == 24.76
    assert by_date[dt.date(2023, 8, 1)]["pe_trailing"] == 24.16
    # Past Shiller's last month the multpl extension fills.
    assert by_date[dt.date(2023, 8, 1)]["price_nominal"] == 4457.36
    assert by_date[dt.date(2023, 8, 1)]["cape"] == 30.47
    assert by_date[dt.date(2023, 9, 1)]["pe_trailing"] == 23.93
    assert by_date[dt.date(2023, 9, 1)]["price_nominal"] == 4409.1
    assert by_date[dt.date(2023, 9, 1)]["cape"] == 29.8
    # Past Shiller's last CPI month the BLS extension fills.
    assert by_date[dt.date(2023, 8, 1)]["cpi"] == 305.98
    assert by_date[dt.date(2023, 9, 1)]["cpi"] == 307.79
    print("ok assembly: extensions apply only past Shiller's per-field range")


def test_measuringworth_parser_tolerates_preamble_lines():
    """Regression (live build 2026-12-09): requesting year_result=2026
    made the export prepend a 'Current data is only available till
    2025' note above the citation line, and the fixed skip_rows=1
    read the citation as the header ('found more fields than defined
    in Schema'). The parser must find the Year header row wherever
    it is, with one or two preamble lines, and ignore trailing
    footnote lines."""
    col = "Real GDP (millions of 2017 dollars)"
    two = ('"Note: <i>Current data is only available till 2025.</i>"\n'
           '"Samuel H. Williamson, \'What Was the U.S. GDP Then?\' '
           'MeasuringWorth, 2026."\n'
           '"Year","Real GDP (millions of 2017 dollars)"\n'
           '"1790","4,975"\n"1791","5,274"\n'
           '"Notes:",extra,fields,here\n')
    one = ('"Samuel H. Williamson, \'What Was the U.S. GDP Then?\' '
           'MeasuringWorth, 2026."\n'
           '"Year","Real GDP (millions of 2017 dollars)"\n'
           '"1790","4,975"\n"1791","5,274"\n')
    for text in (two, one):
        df = bc.parse_measuringworth_csv(text, col)
        assert df["year"].to_list() == [1790, 1791], df
        assert df["value"].to_list() == [4975.0, 5274.0], df
    print("ok MeasuringWorth parser: preamble lines and trailing footnotes")


def test_population_interpolation_holds_last_july_value_flat():
    """Regression (live build 2026-12-09): the package holds Q4 of
    the last annual year flat at the July-1 value and extrapolates
    only the following year. An earlier version extrapolated
    immediately past the last July-1 point, putting 2025-Q4 at
    342,405,720 instead of 341,945,000."""
    mw = pl.DataFrame({
        "year": [2023, 2024, 2025],
        "value": [337141000.0, 340112000.0, 341945000.0],
    })
    out = bc._interpolate_population(mw, last_year_needed=2026)
    assert out[dt.date(2025, 7, 1)] == (341945000.0, False)
    assert out[dt.date(2025, 10, 1)] == (341945000.0, False)
    g = 341945000.0 / 340112000.0
    q1 = 341945000.0 * (1 - 0.5) + 341945000.0 * g * 0.5
    assert abs(out[dt.date(2026, 1, 1)][0] - q1) < 1.0
    assert out[dt.date(2026, 1, 1)][1] is True
    assert abs(out[dt.date(2026, 7, 1)][0] - 341945000.0 * g) < 1.0
    assert out[dt.date(2026, 7, 1)][1] is True
    assert max(out) == dt.date(2026, 10, 1), "no quarters past 2026"
    print("ok population interpolation: Q4 of last year held flat, "
          "next year extrapolated and flagged")


def test_annual_frame_starts_1790_despite_maddison_benchmarks():
    """Regression (live build 2026-12-09): Maddison's file carries
    benchmark years back to year 1; a live fetch added 543 pre-1790
    rows to the annual frame. The frame starts at 1790."""
    maddison = pl.DataFrame({
        "year": [1, 730, 1000, 1790, 1857],
        "gdppc": [None, None, None, None, 2500.0],
        "pop": [680000.0, None, 1300000.0, None, 30000000.0],
    })
    arch = bc.load_archive_annual(ARCH)
    out = bc.assemble_annual(arch, maddison, None, None)
    assert out["year"].min() == 1790, out["year"].min()
    assert out.height == arch.height
    print("ok annual frame: Maddison benchmark years before 1790 dropped")


def test_assemble_quarterly_drops_pop_only_trailing_quarters():
    """Regression (live build 2026-12-09): once the MeasuringWorth
    fetch succeeded, population interpolation ran past the last GDPC1
    quarter (Q4 when GDP ends at Q3) and the assembly crashed on null
    per-capita values. Trailing population-only quarters are dropped;
    a null per-capita anywhere else must still fail loudly."""
    arch = bc.load_archive_quarterly(ARCH)
    last = arch["date"].max()
    # Population through the end of the last GDPC1 year + one quarter
    # past it, as _interpolate_population produces.
    fresh_pop = {}
    y, m = last.year, 1
    for q in range(6):
        d = dt.date(y, m, 1)
        fresh_pop[d] = (340_000_000.0 + q, q >= 4)
        m += 3
        if m > 12:
            y, m = y + 1, 1
    out = bc.assemble_quarterly(arch, None, fresh_pop)
    assert out["date"].max() == last, (out["date"].max(), last)
    assert out["gdpc1_pc"].null_count() == 0
    assert out.height == arch.height
    print("ok quarterly assembly: trailing population-only quarters dropped")


def test_bls_fetch_splits_one_call_per_series():
    """Regression (live build 2026-12-09): the combined two-series
    BLS query 503s while each series alone succeeds, so fetch_bls
    issues one request per series and merges the results."""
    calls = []

    def fake(url, timeout=60):
        calls.append(url)
        sid = "CUUR0000SA0" if "CUUR0000SA0" in url else "LNS14000000"
        payload = {
            "status": "REQUEST_SUCCEEDED",
            "Results": {"series": [{"seriesID": sid, "data": [
                {"year": "2026", "period": "M10", "value": "337.511"},
                {"year": "2026", "period": "M09", "value": "336.940"},
            ]}]},
        }
        return json.dumps(payload).encode()

    out = bc.fetch_bls(["CUUR0000SA0", "LNS14000000"], 2017, 2026,
                       transport=fake)
    assert len(calls) == 2, calls
    assert "CUUR0000SA0" in calls[0] and "LNS14000000" not in calls[0]
    assert "LNS14000000" in calls[1] and "CUUR0000SA0" not in calls[1]
    assert set(out) == {"CUUR0000SA0", "LNS14000000"}
    assert out["CUUR0000SA0"]["value"].to_list() == [336.94, 337.511]
    print("ok BLS fetch: one call per series, merged")


def test_macro_from_windows_round_trips():
    bundle = json.loads((ARCH / "crises.json").read_text())
    frames = bc.macro_from_windows(bundle)
    assert frames["unrate"].height > 500
    assert frames["fedfunds"].height > 500
    # Rebuilding the windows from the reconstructed macro frames
    # must reproduce the archived macro windows exactly.
    crises_out = bundle["crises"]
    windows = {c["id"]: {"months": bundle["windows"][c["id"]]["months"]}
               for c in crises_out}
    bc.attach_macro_windows(crises_out, windows, frames)
    for c in crises_out:
        for key in ("unrate", "fedfunds", "cpi_yoy"):
            assert windows[c["id"]][key] == \
                bundle["windows"][c["id"]][key], (c["id"], key)
    print("ok macro windows: archive -> frames -> windows round-trips")


# ----------------------------------------------------------------------
# committed bundle / meta shape
# ----------------------------------------------------------------------


def _bundle():
    """The frozen 2026-12-09 vintage bundle (see VINTAGE above)."""
    return json.loads((VINTAGE / "docs" / "data" / "crises.json").read_text())


def test_bundle_crisis_list():
    data = _bundle()
    got = [(c["peak"][:7], c["depth_pct"]) for c in data["crises"]]
    assert got == [
        ("1872-05", 47.3), ("1881-06", 42.1), ("1902-09", 29.27),
        ("1906-09", 37.69), ("1909-12", 37.38), ("1929-09", 84.76),
        ("1932-09", 24.58), ("1934-02", 25.71), ("1937-02", 56.71),
        ("1946-05", 25.29), ("1961-12", 22.46), ("1968-12", 29.02),
        ("1973-01", 43.35), ("1987-08", 26.84), ("2000-08", 43.65),
        ("2007-10", 50.82), ("2021-12", 20.29), ("2026-10", 4.35)], got
    assert len(data["crises"]) == 18
    print("ok bundle: 18 crises with the verified peaks and depths")


def test_bundle_normalization_and_depths():
    data = _bundle()
    monthly = pl.read_csv(ARCH / "monthly.csv").with_columns(
        pl.col("date").str.to_date())
    prices = monthly["price_nominal"].to_list()
    dates = monthly["date"].to_list()
    for c in data["crises"]:
        w = data["windows"][c["id"]]
        assert w["months"] == list(range(-120, 121)), c["id"]
        assert w["months"][120] == 0, c["id"]
        # Percent change vs peak: exactly 0.0 at month 0.
        for key in ("nominal", "real", "drawdown"):
            assert w[key][120] == 0.0, (c["id"], key, w[key][120])
        for key in ("cape", "pe"):
            v = w[key][120]
            assert v is None or v == 0.0, (c["id"], key, v)
        assert len(w["nominal"]) == 241
        # Drawdown is the nominal series read as fall from peak.
        assert w["drawdown"] == w["nominal"], c["id"]
        if c["trough"] is not None:
            ti = dates.index(dt.date.fromisoformat(c["trough"]))
            pi = dates.index(dt.date.fromisoformat(c["peak"]))
            depth = round((prices[pi] - prices[ti]) / prices[pi] * 100, 2)
            assert abs(depth - c["depth_pct"]) < 0.01, c["id"]
    print("ok bundle: normalization exactly 0.0 at month 0; depths recompute")


def test_bundle_peak_alignment_months_from_peak():
    """Every plotted window, in every panel, is in event time: the
    x-axis is months from peak, 0 at the peak index, negative before
    it, positive after — so every line's peak sits at the same point
    and the shapes are directly comparable."""
    data = _bundle()
    for c in data["crises"]:
        w = data["windows"][c["id"]]
        assert list(w.keys()) and "months" in w, c["id"]
        assert w["months"][120] == 0, c["id"]
        assert w["months"][0] == -120 and w["months"][-1] == 120, c["id"]
        assert all(b - a == 1 for a, b in
                   zip(w["months"], w["months"][1:])), c["id"]
    for e in data["gdp_episodes"]["episodes"]:
        w = data["gdp_episodes"]["windows"][e["id"]]
        assert "quarters" not in w and "years" not in w, e["id"]
        assert w["months"][40] == 0, e["id"]
        assert w["months"][0] == -120 and w["months"][-1] == 120, e["id"]
        assert all(b - a == 3 for a, b in
                   zip(w["months"], w["months"][1:])), e["id"]
        for key in ("gdpc1", "gdpc1_pc"):
            assert w[key][40] == 0.0, (e["id"], key)
    for e in data["gdp_historical"]["episodes"]:
        w = data["gdp_historical"]["windows"][e["id"]]
        assert "quarters" not in w and "years" not in w, e["id"]
        assert w["months"][10] == 0, e["id"]
        assert w["months"][0] == -120 and w["months"][-1] == 120, e["id"]
        assert all(b - a == 12 for a, b in
                   zip(w["months"], w["months"][1:])), e["id"]
        assert w["gdppc"][10] == 0.0, e["id"]
        v = w["mw_real_gdp"][10]
        assert v is None or v == 0.0, e["id"]
    print("ok bundle: every window peaks at month 0 on a months-from-peak axis")


def test_bundle_meta_strings_match_builder():
    """Regression: the committed bundle's prose strings are builder
    outputs, not hand-edited copies. A builder change to DEFINITIONS
    or the historical-panel rule that is not carried into the bundle
    (e.g. by a windows-only migration) must fail here, not ship as a
    stale definition on the live page."""
    data = _bundle()
    assert data["meta"]["definitions"] == bc.DEFINITIONS, \
        "bundle definitions drifted from the builder's DEFINITIONS"
    assert data["gdp_historical"]["meta"]["rule"] == bc.HIST_RULE
    assert data["gdp_episodes"]["meta"]["vintage_note"] == bc.VINTAGE_NOTE
    assert data["meta"]["break_1947"] == bc.BREAK_1947
    assert data["gdp_historical"]["meta"]["break_note"] == bc.BREAK_1947
    print("ok bundle: meta strings match the builder")


def test_bundle_provenance_on_every_series():
    data = _bundle()
    for s in data["meta"]["sources"]:
        for f in ("series", "source_name", "source_url", "definition",
                  "frequency", "coverage", "as_of"):
            assert s.get(f), f"meta source {s}: missing {f}"
        assert s["as_of"] is not None
    for sec in ("gdp_episodes", "gdp_historical"):
        for s in data[sec]["meta"]["sources"]:
            for f in ("series", "source_name", "source_url", "definition",
                      "frequency", "coverage", "as_of"):
                assert s.get(f), f"{sec} source {s}: missing {f}"
    print("ok bundle: every charted series carries provenance + as-of")


def test_bundle_current_episode_incomplete_no_extrapolation():
    data = _bundle()
    cur = [c for c in data["crises"] if c["status"] == "incomplete"]
    assert len(cur) == 1, "exactly one incomplete (current) episode"
    c = cur[0]
    assert c["peak"] == "2026-10-01"
    assert c["trough"] is None and c["months_to_regain_peak"] is None
    assert c["regain_status"] == "incomplete"
    assert c["pe_at_peak_estimated"] is True, \
        "Oct 2026 P/E is the publisher's estimate and must be flagged"
    monthly = pl.read_csv(ARCH / "monthly.csv").with_columns(
        pl.col("date").str.to_date())
    last_month = monthly["date"].max()
    w = data["windows"][c["id"]]
    # The window's last non-null nominal value sits at the latest
    # complete month; nothing is plotted past the data edge.
    vals = [(i, v) for i, v in enumerate(w["nominal"]) if v is not None]
    last_i = max(i for i, _ in vals)
    assert last_i == 120 + 1, (last_i, last_month)
    assert data["meta"]["as_of"] == "2026-11-30"
    # Daily facts come from the assembled daily frame at build time,
    # never hardcoded: record close, latest close, and the percent vs
    # peak recompute from the daily archive.
    assert data["meta"]["daily_as_of"] == "2026-12-09"
    cur_meta = data["meta"]["current_episode"]
    assert cur_meta["record_daily_close_date"] == "2026-10-06"
    assert abs(cur_meta["record_daily_close"] - 7818.93) < 0.01
    assert cur_meta["latest_daily_close_date"] == "2026-12-09"
    assert abs(cur_meta["latest_daily_close"] - 7258.07) < 0.01
    assert abs((cur_meta["latest_daily_close"]
                / cur_meta["record_daily_close"] - 1) * 100
               - (-7.17)) < 0.01
    print("ok bundle: current episode incomplete, nothing extrapolated")


def test_yahoo_full_history_starts_1927():
    """Regression: the epoch-start long-history URL (period1=0)
    starts at 1970-01-01 and silently drops the 1927–1969 closes,
    including the 1929 daily peak. The crises fetcher must request
    from the first trade date, and the parser must keep pre-1970
    (negative-timestamp) closes."""
    from src.momentum import yahoo as yh
    seen = {}
    payload = json.dumps({"chart": {"result": [{
        "timestamp": [-1325583000, -1325496600, 1796784000],
        "indicators": {"quote": [{"close": [17.0, 17.5, 7258.07]}]},
    }]}}).encode()
    def fake_transport(url, timeout=60):
        seen["url"] = url
        return payload
    df = yh.fetch_daily_closes_full("^GSPC", transport=fake_transport)
    assert "period1=-1325583000" in seen["url"], seen["url"]
    assert df["date"].min() == dt.date(1927, 12, 30), df.head(2)
    assert df["date"].max() == dt.date(2026, 12, 9), df.tail(2)
    assert df.height == 3
    print("ok yahoo: full-history fetch starts 1927-12-30")


def test_bundle_daily_archive():
    daily = pl.read_csv(ARCH / "daily.csv").with_columns(
        pl.col("date").str.to_date(),
        pl.col("close").cast(pl.Float64, strict=False))
    assert daily["date"].min() == dt.date(1927, 12, 30)
    assert daily["date"].max() == dt.date(2026, 12, 9)
    assert daily["date"].is_unique().all()
    assert daily["close"].min() > 0
    meta = json.loads((ARCH / "_meta.json").read_text())
    assert meta["n_daily"] == daily.height
    assert meta["daily_range"] == ["1927-12-30", "2026-12-09"]
    assert meta["cadence"] == "Daily (07:23 UTC)"
    print(f"ok bundle: daily archive {daily.height} closes, "
          f"1927-12-30..2026-12-09")


def test_bundle_representative_episodes():
    """The seven charted episodes: peaks determined from the data
    (daily closing peaks from the Yahoo daily closes, verified
    in-session against the full history), troughs and depths
    recomputed from the daily archive."""
    data = _bundle()
    rep = data["representative"]
    assert len(rep["episodes"]) == 7
    got = [(e["label"], e["peak_date"], e["peak_close"],
            e["trough_date"], e["depth_pct"])
           for e in rep["episodes"]]
    assert got == [
        ("1929", "1929-09-16", 31.86, "1932-06-01", -86.19),
        ("1973–74", "1973-01-11", 120.24, "1974-10-03", -48.2),
        ("1987", "1987-08-25", 336.77, "1987-12-04", -33.51),
        ("Dot-com", "2000-03-24", 1527.46, "2002-10-09", -49.15),
        ("Financial crisis", "2007-10-09", 1565.15, "2009-03-09", -56.78),
        ("COVID", "2020-02-19", 3386.15, "2020-03-23", -33.92),
        ("Current (2026)", "2026-10-06", 7818.93, None, None)], got
    # The current episode is the only incomplete one, with no trough.
    cur = [e for e in rep["episodes"] if e["status"] == "incomplete"]
    assert len(cur) == 1 and cur[0]["id"] == "r2026"
    assert cur[0]["peak_date"] == "2026-10-06"
    # Monthly series' own peak months (run-up argmax).
    assert [e["monthly_peak_months"] for e in rep["episodes"]] == [
        {"real": "1929-09-01", "cape": "1929-09-01", "pe": "1929-09-01"},
        {"real": "1973-01-01", "cape": "1973-01-01", "pe": "1972-04-01"},
        {"real": "1987-08-01", "cape": "1987-08-01", "pe": "1987-08-01"},
        {"real": "1999-12-01", "cape": "1999-12-01", "pe": "1999-04-01"},
        {"real": "2007-10-01", "cape": "2007-05-01", "pe": "2007-10-01"},
        {"real": "2020-01-01", "cape": "2020-01-01", "pe": "2020-02-01"},
        {"real": "2026-08-01", "cape": "2026-08-01", "pe": "2025-12-01"},
    ]
    assert [e["cape_at_peak_month"] for e in rep["episodes"]] == [
        32.56, 18.71, 18.33, 44.2, 27.55, 30.99, 41.0]
    assert [e["gdp_peak_quarter"] for e in rep["episodes"]] == [
        "1929-Q3", "1973-Q4", "1987-Q3", "2001-Q1", "2007-Q4",
        "2020-Q1", "2026-Q3"]
    assert [e["gdp_peak_basis"] for e in rep["episodes"]] == [
        "NBER peak quarter", "NBER peak quarter",
        "quarter containing the market peak (no recession)",
        "NBER peak quarter", "NBER peak quarter", "NBER peak quarter",
        "latest published quarter; the market-peak quarter (2026-Q4) "
        "is not yet published"]
    for e in rep["episodes"]:
        assert e["why"], f"{e['id']} needs a why"
        assert e["peak_search"], f"{e['id']} needs a peak search note"
    assert "2022" in rep["meta"]["excluded_2022"]
    print("ok bundle: seven representative episodes, peaks from the data")


def test_bundle_representative_windows():
    """Every representative window spans -36..+36 months from its
    peak with 0.0 at the peak, at its native frequency; trough depths
    recompute from the daily archive."""
    data = _bundle()
    rep = data["representative"]
    daily = pl.read_csv(ARCH / "daily.csv").with_columns(
        pl.col("date").str.to_date(),
        pl.col("close").cast(pl.Float64, strict=False))
    closes = dict(zip(daily["date"].to_list(), daily["close"].to_list()))
    for ep in rep["episodes"]:
        w = rep["windows"][ep["id"]]
        dw = w["daily"]
        assert dw["months"][0] >= -36 and dw["months"][-1] <= 36, ep["id"]
        i0 = dw["months"].index(0.0)
        assert dw["nominal"][i0] == 0.0, ep["id"]
        assert all(dw["months"][i] < dw["months"][i + 1]
                   for i in range(len(dw["months"]) - 1)), ep["id"]
        mw = w["monthly"]
        assert mw["months"] == list(range(-36, 37)), ep["id"]
        for key in ("real", "cape", "pe"):
            assert mw[key][36] == 0.0, (ep["id"], key)
            assert len(mw[key]) == 73
        mac = w["macro"]
        assert mac["months"] == list(range(-36, 37)), ep["id"]
        gw = w["gdp"]
        assert gw["months"][0] == -36 and gw["months"][-1] == 36, ep["id"]
        mid = len(gw["months"]) // 2
        assert gw["months"][mid] == 0, ep["id"]
        if gw["panel"] == "bea":
            assert gw["months"] == [3 * q for q in range(-12, 13)], ep["id"]
            assert gw["gdpc1_pc"][mid] == 0.0 and gw["gdpc1"][mid] == 0.0
        else:
            assert gw["panel"] == "historical" and ep["id"] == "r1929"
            assert gw["months"] == [12 * y for y in range(-3, 4)], ep["id"]
            assert gw["gdppc"][mid] == 0.0
        if ep["status"] == "complete":
            pd = dt.date.fromisoformat(ep["peak_date"])
            td = dt.date.fromisoformat(ep["trough_date"])
            depth = -round((closes[pd] - closes[td]) / closes[pd] * 100, 2)
            assert abs(depth - ep["depth_pct"]) < 0.01, ep["id"]
            # The trough lies inside the ±36-month window.
            assert 0 < (td - pd).days / 30.4375 <= 36, ep["id"]
    # The current episode's latest daily value: Dec 9, 2026, -7.17%.
    cur = [e for e in rep["episodes"] if e["id"] == "r2026"][0]
    w = rep["windows"]["r2026"]["daily"]
    last_i = max(i for i, v in enumerate(w["nominal"]) if v is not None)
    assert abs(w["nominal"][last_i] - (-7.17)) < 0.01, w["nominal"][last_i]
    print("ok bundle: representative windows ±36 months, 0.0 at peak")


def test_workflow_is_daily():
    wf = (REPO / ".github" / "workflows" / "crises.yml").read_text()
    assert 'cron: "23 7 * * *"' in wf, "workflow must run daily at 07:23 UTC"
    assert "0 8 5 * *" not in wf, "monthly 5th-of-month schedule must be gone"
    assert "Daily comparing-crises update" in wf
    assert "daily 07:23 UTC" in wf
    # Other steps leave files this job does not commit; a plain
    # rebase refuses to run over them (first manual run, 2026-12-11).
    assert "git pull --rebase --autostash" in wf
    assert "workflow_dispatch" in wf
    print("ok workflow: daily 07:23 UTC with manual dispatch")


def test_bundle_gdp_panels_separate_with_1947_break():
    data = _bundle()
    assert "1947" in data["meta"]["break_1947"]
    assert "not a splice" in data["meta"]["break_1947"]
    assert "1947" in data["gdp_historical"]["meta"]["break_note"]
    assert len(data["gdp_episodes"]["episodes"]) == 12
    assert len(data["gdp_historical"]["episodes"]) == 22
    bea = [(e["peak_quarter"], e["depth_pct_pc"])
           for e in data["gdp_episodes"]["episodes"]]
    assert bea == [
        ("1948-Q4", 3.2), ("1953-Q3", 3.16), ("1957-Q3", 4.17),
        ("1960-Q2", 1.44), ("1969-Q4", 1.34), ("1973-Q4", 4.27),
        ("1980-Q1", 2.74), ("1981-Q3", 3.66), ("1990-Q3", 2.03),
        ("2001-Q1", 0.24), ("2007-Q4", 5.12), ("2020-Q1", 7.97)], bea
    hist = data["gdp_historical"]["episodes"]
    assert hist[0]["peak_year"] == 1857 and hist[-1]["peak_year"] == 1945
    g29 = [e for e in hist if e["peak_year"] == 1929][0]
    assert g29["depth_pct_pc"] == 32.67
    assert g29["years_to_regain_peak"] == 11
    h45 = [e for e in hist if e["peak_year"] == 1945][0]
    assert h45["depth_pct_pc"] == 0.0 and h45["years_to_trough"] == 0
    neg = [e for e in hist if e["depth_pct_pc"] < 0]
    assert len(neg) == 8, [e["id"] for e in neg]
    assert [e["peak_year"] for e in neg] == [
        1857, 1865, 1873, 1890, 1895, 1899, 1910, 1923], neg
    for e in data["gdp_episodes"]["episodes"]:
        w = data["gdp_episodes"]["windows"][e["id"]]
        assert w["months"][40] == 0, e["id"]
        assert w["gdpc1"][40] == 0.0 and w["gdpc1_pc"][40] == 0.0
    for e in hist:
        w = data["gdp_historical"]["windows"][e["id"]]
        assert w["months"][10] == 0, e["id"]
        assert w["gdppc"][10] == 0.0
    print("ok bundle: BEA (12) and Maddison (22) panels separate, 1947 break labelled")


def test_bundle_rule_misses_and_meta():
    data = _bundle()
    misses = {m["label"] for m in data["meta"]["rule_misses"]}
    assert misses == {"2020 (COVID)", "1990", "1980–82", "1966"}, misses
    assert data["meta"]["unverified"], "unverified items must be listed"
    meta = json.loads((ARCH / "_meta.json").read_text())
    assert meta["n_crises"] == 18
    assert meta["n_representative_episodes"] == 7
    assert meta["n_gdp_episodes"] == 12
    assert meta["n_historical_episodes"] == 22
    assert meta["n_months"] == 1871
    assert meta["n_quarters"] == 319
    assert meta["daily_as_of"] == "2026-12-09"
    assert meta["n_error"] == sum(
        1 for v in meta["fetches"].values()
        if v.get("status") == "error"), "n_error must count error fetches"
    assert all(v.get("status") in ("live", "error")
               for v in meta["fetches"].values()), "unknown fetch status"
    pub = json.loads((VINTAGE / "docs" / "data" / "crises" / "_meta.json")
                     .read_text())
    assert pub == meta, "published _meta must match data/crises/_meta.json"
    print("ok bundle: rule misses listed, meta counts, published _meta matches")


def test_archive_only_rebuild_reproduces_package():
    """With every fetch failing, the builder rebuilds the package
    from the committed archive and must reproduce the committed
    crisis list, windows, GDP episodes, and representative section
    exactly (the daily closes come from the archived daily.csv)."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "data" / "crises").mkdir(parents=True)
        for name in ("monthly.csv", "quarterly.csv", "annual_gdp.csv",
                     "nominal_gdp.csv", "daily.csv", "crises.json"):
            shutil.copy(ARCH / name, root / "data" / "crises" / name)
        want = json.loads((ARCH / "crises.json").read_text())
        bc.build(transports=FAILING_TRANSPORTS, repo=root,
                 today=dt.date(2026, 12, 9))
        got = json.loads(
            (root / "data" / "crises" / "crises.json").read_text())
        assert _strip_tr(got["crises"]) == _strip_tr(want["crises"]), \
            "crisis list drifted"
        assert got["windows"] == want["windows"], "windows drifted"
        assert got["representative"] == want["representative"], \
            "representative section drifted"
        # The AI financing and pulse bundles are not copied into the
        # temp repo, so the context section must fall back to the
        # archived context exactly (keep-last-good, not a rebuild
        # from missing inputs).
        assert got["context"] == want["context"], \
            "context section drifted"
        assert got["gdp_episodes"]["episodes"] == \
            want["gdp_episodes"]["episodes"]
        assert got["gdp_episodes"]["windows"] == \
            want["gdp_episodes"]["windows"]
        assert got["gdp_historical"]["episodes"] == \
            want["gdp_historical"]["episodes"]
        assert got["gdp_historical"]["windows"] == \
            want["gdp_historical"]["windows"]
        for name in ("monthly.csv", "quarterly.csv", "annual_gdp.csv",
                     "nominal_gdp.csv", "daily.csv"):
            assert (root / "data" / "crises" / name).read_bytes() == \
                (ARCH / name).read_bytes(), f"{name} drifted"
    print("ok rebuild: archive-only run reproduces the package exactly")


def test_archive_loader_casts_leading_empty_cape():
    """Regression: the committed monthly.csv has empty cape cells
    for its first 121 months (CAPE starts 1881-01), so polars'
    read_csv infers the column as String from the first 100 rows.
    A live Shiller fetch then overwrites some cape values with
    floats, and the mixed float/string row assembly crashed the
    build with 'building Series of type Float64; found value of
    type String: 29.8'. The loader must cast cape (and every other
    numeric column) explicitly, and a build with a live Shiller
    fixture must complete with float cape throughout."""
    frame = bc.load_archive_monthly(ARCH)
    assert frame.schema["cape"] == pl.Float64, frame.schema
    assert frame.schema["price_nominal"] == pl.Float64
    assert frame.schema["pe_trailing"] == pl.Float64
    # A Shiller fixture covering 2023-06/07 (values taken from the
    # archive itself, so the assembled frame must not drift).
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    for _ in range(7):
        ws.append([None] * 13)
    ws.append(["Date", "P", "D", "E", "CPI", "Fraction", "Rate GS10",
               "Price", "Dividend", "Price", "Earnings", "Earnings",
               "CAPE"])
    ws.append([2023.06, 4345.37285714286, 68.71, 181.17, 305.109,
               None, None, None, None, None, None, None,
               29.9395930272315])
    ws.append([2023.07, 4508.0755, None, None, 305.691,
               None, None, None, None, None, None, None,
               30.8909260883331])
    ws.append([2023.08, 4457.35869565217, None, None, 305.982,
               None, None, None, None, None, None, None,
               30.4697425071386])
    buf = io.BytesIO()
    wb.save(buf)
    shiller_bytes = buf.getvalue()
    transports = dict(FAILING_TRANSPORTS)
    transports["shiller"] = lambda url, timeout=60: shiller_bytes
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "data" / "crises").mkdir(parents=True)
        for name in ("monthly.csv", "quarterly.csv", "annual_gdp.csv",
                     "crises.json"):
            shutil.copy(ARCH / name, root / "data" / "crises" / name)
        want = json.loads((ARCH / "crises.json").read_text())
        bc.build(transports=transports, repo=root,
                 today=dt.date(2026, 12, 9))
        got = json.loads(
            (root / "data" / "crises" / "crises.json").read_text())
        assert _strip_tr(got["crises"]) == _strip_tr(want["crises"]), \
            "crisis list drifted"
        # The written CSV still has empty leading cape cells, so a
        # plain read_csv infers String again — that is a property of
        # the file format, not the build. What matters is that every
        # non-empty cape cell is a float (the build's assembled frame
        # was Float64 throughout), including the Shiller-overwritten
        # 2023-06 value at full precision.
        raw = (root / "data" / "crises" / "monthly.csv").read_text()
        lines = raw.splitlines()
        assert lines[0].split(",")[2] == "cape"
        for line in lines[1:]:
            cell = line.split(",")[2]
            if cell != "":
                float(cell)
        row = [ln for ln in lines if ln.startswith("2023-06-01,")][0]
        assert abs(float(row.split(",")[2]) - 29.9395930272315) < 1e-9, row
    print("ok archive loader: leading-empty cape cast to Float64; "
          "live-Shiller build completes without drift")


def _context():
    data = _bundle()
    assert "context" in data, "bundle has no context section — run the build"
    return data["context"]


def test_context_valuation_levels():
    """CAPE and trailing P/E at each episode's market-peak month
    recompute from the monthly archive; the current episode is the
    second-most expensive by CAPE and third by P/E, and the verdict
    follows the 90% rule against the dot-com peak."""
    ctx = _context()
    # The committed monthly.csv has empty cape cells for its first
    # 121 months, so a plain read_csv infers cape as String; the
    # builder's archive loader casts the numeric columns explicitly.
    monthly = bc.load_archive_monthly(ARCH)
    lookup = {d: (c, p) for d, c, p in zip(
        monthly["date"].to_list(), monthly["cape"].to_list(),
        monthly["pe_trailing"].to_list())}
    data = _bundle()
    eps = {e["id"]: e for e in data["representative"]["episodes"]}
    for row in ctx["valuation"]["episodes"]:
        pm = dt.date.fromisoformat(eps[row["id"]]["peak_date"]).replace(day=1)
        cape, pe = lookup[pm]
        assert abs(row["cape_at_market_peak"] - cape) < 0.011, row
        assert abs(row["pe_at_market_peak"] - pe) < 0.011, row
    assert ctx["valuation"]["current_cape_rank"] == 2
    assert ctx["valuation"]["current_pe_rank"] == 3
    assert ctx["valuation"]["highest_cape"]["label"] == "Dot-com"
    assert abs(ctx["valuation"]["cape_ratio_to_highest"] - 40.60 / 43.22) < 0.01
    assert ctx["valuation"]["verdict"] == "similar"
    print("ok context: valuation levels recompute; current CAPE 2nd, P/E 3rd")


def test_context_depth_at_month_2():
    """Daily value at month +2 and the low in months 0..2 recompute
    from the archived daily closes; the nearest analogue is the
    episode whose low is closest to the current episode's."""
    ctx = _context()
    daily = pl.read_csv(ARCH / "daily.csv").with_columns(
        pl.col("date").str.to_date())
    closes = dict(zip(daily["date"].to_list(), daily["close"].to_list()))
    dates = daily["date"].to_list()
    data = _bundle()
    for row in ctx["depth"]["episodes"]:
        ep = next(e for e in data["representative"]["episodes"]
                  if e["id"] == row["id"])
        pd = dt.date.fromisoformat(ep["peak_date"])
        pc = ep["peak_close"]
        # Same fractional-month rule as the builder: days from the
        # peak over the mean month length, rounded to 2 decimals —
        # a close 61 days after the peak is month 2.00, not 2.01.
        upto = [d for d in dates
                if pd <= d and round((d - pd).days / 30.4375, 2) <= 2.0]
        at2 = round((closes[upto[-1]] / pc - 1) * 100, 1)
        low = round((min(closes[d] for d in upto) / pc - 1) * 100, 1)
        assert abs(row["at_month_2"] - at2) < 0.05, (row, at2)
        assert abs(row["low_0_to_2"] - low) < 0.05, (row, low)
    assert ctx["depth"]["nearest_analogue_label"] == "Dot-com"
    assert ctx["depth"]["verdict"] == "mixed"
    cur = ctx["depth"]["episodes"][-1]
    assert cur["at_month_2"] == -6.7 and cur["low_0_to_2"] == -11.6
    print("ok context: depth at month +2 recomputes; nearest analogue dot-com")


def test_context_earnings():
    """The current trailing P/E has compressed since the peak month
    (multiple compression); in 2007 it rose from the peak — the
    earnings-collapse pattern the verdict rule is built on."""
    ctx = _context()
    monthly = bc.load_archive_monthly(ARCH)
    lookup = dict(zip(monthly["date"].to_list(),
                      monthly["pe_trailing"].to_list()))
    cur = ctx["earnings"]["current"]
    assert cur["pe_at_peak"] == 25.4
    assert cur["pe_latest"] == 23.68
    assert cur["pe_latest_date"] == "2026-11-01"
    assert cur["pe_latest_estimated"] is True
    assert abs(cur["change_pct"] - (23.68 - 25.4) / 25.4 * 100) < 0.05
    assert cur["change_pct"] < 0
    ref = ctx["earnings"]["reference_2007"]
    assert ref["pe_at_peak"] == 20.68
    assert ref["pe_at_month_2"] == 22.35
    assert ref["pe_at_month_12"] == 27.22
    assert ref["pe_at_month_2"] > ref["pe_at_peak"]
    assert ctx["earnings"]["verdict"] == "different"
    # The latest P/E in the archive is the bundle's latest.
    latest = [(d, v) for d, v in lookup.items() if v is not None][-1]
    assert str(latest[0]) == cur["pe_latest_date"]
    assert latest[1] == cur["pe_latest"]
    print("ok context: earnings compressing now, rose in 2007")


def test_context_ai_aggregates():
    """The AI financing aggregates re-derive from the per-firm stack
    in the site's AI bundle — the same check the builder runs — and
    the capex/cash-flow ratio and the two FCF-negative firms match."""
    ctx = _context()
    ai = json.loads(
        (VINTAGE / "docs" / "data" / "ai_financing.json").read_text())
    stack = {r["firm"]: r for r in ai["latest_stack"]}
    fed7 = ai["aggregates"]["latest_fed7"]["firms_in_universe"]
    ecb8 = ai["aggregates"]["latest_ecb8"]["firms_in_universe"]

    def _tot(firms):
        t = {"leases": 0.0, "purchase": 0.0, "guar": 0.0,
             "ocf": 0.0, "capex": 0.0, "fcf": 0.0, "debt": 0.0}
        for f in firms:
            for c in stack[f].get("commitments") or []:
                key = {"leases_not_yet_commenced": "leases",
                       "purchase_take_or_pay": "purchase",
                       "guarantees_max": "guar"}.get(c["category"])
                if key and c.get("value_usd"):
                    t[key] += c["value_usd"]
            for k, col in (("ocf_ttm_usd", "ocf"),
                           ("capex_ttm_usd", "capex"),
                           ("fcf_ttm_usd", "fcf"),
                           ("debt_usd", "debt")):
                if stack[f].get(k) is not None:
                    t[col] += stack[f][k]
        return t

    f7, e8 = _tot(fed7), _tot(ecb8)
    fin = ctx["financing"]
    assert abs(fin["fed7_capex_ttm_bn"] - f7["capex"] / 1e9) < 0.05
    assert abs(fin["fed7_ocf_ttm_bn"] - f7["ocf"] / 1e9) < 0.05
    assert abs(fin["fed7_fcf_ttm_bn"] - f7["fcf"] / 1e9) < 0.05
    assert abs(fin["fed7_debt_bn"] - f7["debt"] / 1e9) < 0.05
    assert abs(fin["fed7_off_balance_sheet_bn"]
               - (f7["leases"] + f7["purchase"] + f7["guar"]) / 1e9) < 0.05
    assert abs(fin["ecb8_off_balance_sheet_bn"]
               - (e8["leases"] + e8["purchase"] + e8["guar"]) / 1e9) < 0.05
    assert abs(fin["capex_ocf"] - f7["capex"] / f7["ocf"]) < 0.01
    assert fin["as_of"] == ai["generated_at"]
    neg = sorted(r["firm"] for r in fin["firms_fcf_negative"])
    assert neg == ["amazon", "oracle"], neg
    assert fin["verdict"] == "mixed"
    assert fin["telecom_2000"]["capex_2000_bn"] == 121.0
    print("ok context: AI aggregates re-derive; capex 76% of cash flow")


def test_buildout_scale_values():
    """The scale block's shares re-derive from the AI bundle's
    aggregates and the nominal GDP archive: capex and commitments
    over the latest quarter's GDP (SAAR), telecom capex over 2000
    annual GDP (mean of the four SAAR quarters), same computation
    both times; the interpretation follows the stated rule."""
    ctx = _context()
    fin = ctx["financing"]
    scale = fin["scale"]
    ai = json.loads(
        (VINTAGE / "docs" / "data" / "ai_financing.json").read_text())
    capex_bn = ai["aggregates"]["latest_fed7"]["capex_ttm_usd"] / 1e9
    commit_bn = (ai["aggregates"]["latest_ecb8"]
                 ["off_balance_sheet_total_usd"] / 1e9)
    ng = bc.load_archive_nominal_gdp(ARCH)
    dates, vals = ng["date"].to_list(), ng["gdp_bn"].to_list()
    assert scale["gdp_date"] == str(dates[-1]) == "2026-07-01"
    assert scale["gdp_quarter"] == "2026-Q3"
    assert abs(scale["gdp_bn"] - vals[-1]) < 0.05
    assert abs(scale["capex_bn"] - capex_bn) < 0.05
    assert abs(scale["commitments_bn"] - commit_bn) < 0.05
    assert abs(scale["capex_pct_gdp"]
               - capex_bn / vals[-1] * 100) < 0.02
    assert abs(scale["commitments_pct_gdp"]
               - commit_bn / vals[-1] * 100) < 0.02
    q2000 = [v for d, v in zip(dates, vals) if d.year == 2000]
    assert len(q2000) == 4
    gdp2000 = sum(q2000) / 4
    assert abs(scale["telecom_gdp_bn"] - gdp2000) < 0.05
    assert scale["telecom_capex_bn"] == 121.0
    assert abs(scale["telecom_pct_gdp"]
               - 121.0 / gdp2000 * 100) < 0.02
    # Pinned levels on this build.
    assert scale["gdp_bn"] == 33056.2
    assert scale["capex_pct_gdp"] == 2.12
    assert scale["commitments_pct_gdp"] == 14.65
    assert scale["telecom_pct_gdp"] == 1.18
    assert scale["capex_share_vs_telecom"] == 1.8
    assert "larger claim" in scale["interpretation"]
    assert "2.12% of GDP against 1.18%" in scale["interpretation"]
    # The rule's other branches, on synthetic shares.
    assert "smaller claim" in bc._scale_interpretation(0.5, 1.18)
    assert "about the same" in bc._scale_interpretation(1.20, 1.18)
    # Stock-vs-flow caveat and the missing market-cap denominator
    # are stated, not silently skipped.
    assert "stock" in scale["caveat"]
    assert "No share of market value" in scale["market_cap_note"]
    assert "fredgraph.csv?id=GDP" in scale["gdp_source_url"]
    print("ok buildout scale: capex 2.12% of GDP, commitments "
          "14.65%, telecom 1.18% of 2000 GDP")


def test_buildout_scale_page():
    """The renderer reads the scale block from the bundle (nothing
    hardcoded) inside the context section, and the methodology
    states the denominators, quarters, and sources."""
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    assert "fin.scale" in app
    assert "How big is the buildout?" in app
    assert "scale.capex_pct_gdp" in app
    assert "scale.commitments_pct_gdp" in app
    assert "scale.telecom_pct_gdp" in app
    assert "scale.interpretation" in app
    meth = (REPO / "docs" / "crises" / "methodology.md").read_text()
    for needle in ("How big is the buildout?", "nominal GDP",
                   "FRED series GDP", "nominal_gdp.csv", "2026-Q3",
                   "mean of the four 2000 quarters", "2.12%",
                   "14.65%", "1.18%",
                   "honest market-value denominator"):
        assert needle in meth, f"methodology lacks {needle!r}"
    print("ok buildout scale page: renderer + methodology")


def test_context_funding():
    """The funding levels re-derive from the pulse bundle; the two CP
    spreads are stopped (no print in over ten days), not live."""
    ctx = _context()
    pulse = json.loads(
        (VINTAGE / "docs" / "data" / "pulse" / "_meta.json").read_text())
    ind = pulse["indicators"]
    fund = ctx["funding"]
    # The bundle rounds values to 4 decimals; compare within that.
    for key, ctx_key in (("ficc/hy_oas", "hy_oas"),
                         ("ficc/ig_oas", "ig_oas"),
                         ("ficc/bbb_oas", "bbb_oas")):
        assert abs(fund[ctx_key]["value"] - ind[key]["last_value"]) < 1e-4, key
        assert fund[ctx_key]["date"] == ind[key]["last_observation"], key
    assert abs(fund["ofr_fsi"]["value"]
               - ind["firmwide/ofr_fsi"]["last_value"]["OFR FSI"]) < 1e-4
    assert fund["ofr_fsi"]["date"] == ind["firmwide/ofr_fsi"]["last_observation"]
    assert abs(fund["xccy_basis"]["value"]
               - ind["plumbing/xccy_basis"]["last_value"]) < 1e-4
    assert fund["hy_oas"]["value"] == 3.55
    assert fund["verdict"] == "different"
    for key in ("cp_ois", "fra_ois"):
        assert fund[key]["stale"] is True, key
        assert fund[key]["status_label"].startswith("stopped"), key
    assert fund["cp_ois"]["date"] == "2026-11-24"
    assert fund["fra_ois"]["date"] == "2026-11-18"
    print("ok context: funding levels re-derive; CP spreads stopped")


def test_context_macro():
    """Unemployment, Fed funds and CPI YoY at each peak month
    recompute from the representative macro windows; the current
    episode's CPI is September 2026, the latest published month."""
    ctx = _context()
    data = _bundle()
    for row in ctx["macro"]["episodes"]:
        w = data["representative"]["windows"][row["id"]]["macro"]
        i0 = w["months"].index(0)
        for key, col in (("unrate_at_peak", "unrate"),
                         ("fedfunds_at_peak", "fedfunds")):
            got, want = row[key], w[col][i0]
            assert (got is None and want is None) or (
                got is not None and want is not None
                and abs(got - want) < 0.05), (row, key, got, want)
    cur = ctx["macro"]["episodes"][-1]
    assert cur["unrate_at_peak"] == 4.1
    assert cur["cpi_at_peak"] == 3.7
    assert cur["cpi_month"] == "2026-09-01"
    assert ctx["macro"]["unrate_rising"] is False
    assert ctx["macro"]["verdict"] == "similar"
    print("ok context: macro at peak recomputes; current CPI is Sep 2026")


def test_context_recovery_range():
    """The +12-month range runs from COVID (+15.6%) to the financial
    crisis (−37.1%); the current episode has no +12/+24/+36 values —
    a window that ends at month +2.1 must not return its latest value
    as the +12-month value."""
    ctx = _context()
    data = _bundle()
    for row in ctx["recovery"]["episodes"][:-1]:
        w = data["representative"]["windows"][row["id"]]["daily"]
        upto12 = [v for m, v in zip(w["months"], w["nominal"])
                  if m <= 12.0 and v is not None]
        assert abs(row["at_month_12"] - round(upto12[-1], 1)) < 0.05, row
    cur = ctx["recovery"]["episodes"][-1]
    assert cur["at_month_12"] is None
    assert cur["at_month_24"] is None
    assert cur["at_month_36"] is None
    r12 = ctx["recovery"]["range_at_month_12"]
    assert r12["max"] == 15.6 and r12["max_label"] == "COVID"
    assert r12["min"] == -37.1 and r12["min_label"] == "Financial crisis"
    assert ctx["recovery"]["verdict"] == "unknown"
    print("ok context: recovery range +15.6% to −37.1%; current has no +12")


def test_context_verdicts_and_markers():
    """The table has one row per dimension in order, every verdict is
    an allowed word, the overall sentence names the similar/different/
    mixed groups, and none of the three markers has fired."""
    ctx = _context()
    dims = [v["dimension"] for v in ctx["verdicts"]]
    assert dims == ["valuation", "depth", "earnings", "financing",
                    "concentration", "funding", "macro",
                    "recovery"], dims
    assert [(v["dimension"], v["verdict"]) for v in ctx["verdicts"]] == [
        ("valuation", "similar"), ("depth", "mixed"),
        ("earnings", "different"), ("financing", "mixed"),
        ("concentration", "unknown"), ("funding", "different"),
        ("macro", "similar"), ("recovery", "unknown")]
    for v in ctx["verdicts"]:
        assert v["verdict"] in bc.CONTEXT_VERDICTS, v
        assert v["current"] and v["analogue"] and v["verdict_label"], v
    assert ctx["markers"] == {"pe_rising": False, "hy_above_5": False,
                              "unemployment_rising": False}
    assert ctx["overall"].startswith(
        "Similar on valuation, macro. Different on earnings, funding "
        "so far. Mixed on depth and speed, financing.")
    print("ok context: verdict table, markers, overall sentence")


def test_context_concentration():
    """The concentration dimension: live SPY top-10 weight from
    the momentum bundle against the documented 2000 anchor; the
    verdict follows the above-the-2000-peak rule, the gap
    recomputes, and the basis caveat and sources ride in the
    bundle. No site series reaches 2000, so nothing here is a
    backfilled history."""
    # The frozen vintage carries no momentum bundle, so the
    # dimension reports unknown there rather than a stale level.
    vconc = _context()["concentration"]
    assert vconc["current_pct"] is None, vconc
    assert vconc["verdict"] == "unknown", vconc
    assert vconc["gap_vs_peak_pp"] is None, vconc
    # The live bundle carries the measured level.
    live = json.loads(LIVE_BUNDLE.read_text())
    conc = live["context"]["concentration"]
    mom = json.loads(
        (REPO / "docs" / "data" / "momentum.json").read_text())
    top10 = mom["concentration"]["top10"]
    assert conc["current_date"] == top10["date"], conc
    assert conc["current_pct"] == round(float(top10["value"]), 1), conc
    assert conc["peak_2000_pct"] == \
        bc.CONTEXT_CONCENTRATION_2000["peak_2000_pct"]
    assert conc["ye_2000_pct"] == \
        bc.CONTEXT_CONCENTRATION_2000["ye_2000_pct"]
    assert conc["gap_vs_peak_pp"] == round(
        conc["current_pct"] - conc["peak_2000_pct"], 1), conc
    want = ("different" if conc["current_pct"]
            > conc["peak_2000_pct"] else "similar")
    assert conc["verdict"] == want, conc
    assert "RBC Wealth Management" in conc["source"]
    assert "float" in conc["caveat"]
    row = next(v for v in live["context"]["verdicts"]
               if v["dimension"] == "concentration")
    assert row["verdict"] == conc["verdict"]
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    assert "ctx.concentration" in app
    meth = (REPO / "docs" / "crises" / "methodology.md").read_text()
    assert "Concentration in the largest names" in meth
    assert "23.2%" in meth
    print("ok context concentration: live top-10 vs 2000 anchor")


def test_context_page():
    """The page carries the section, the renderer reads the bundle's
    context block (nothing hardcoded), and the methodology states the
    verdict rules and the three markers."""
    page = (REPO / "docs" / "crises" / "index.html").read_text()
    assert "Is this time different?" in page
    assert 'id="context-sec"' in page
    assert 'id="context"' in page
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    assert "renderContext" in app
    assert "data.context" in app
    assert "ctx.verdicts" in app, "the table must read the bundle's verdicts"
    assert "renderContext(data)" in app, "boot must call renderContext"
    meth = (REPO / "docs" / "crises" / "methodology.md").read_text()
    assert "Is this time different? (context section)" in meth
    assert "90% or more" in meth
    assert "three markers" in meth
    print("ok context page: section, renderer, methodology")


def test_top_line_answer_rule():
    """The top-line answer follows the marker/valuation rule: no
    markers fired and a similar valuation gives "Expensive, but no
    crash signal yet.", and the deciding numbers in the answer match
    the sibling blocks of the context section."""
    ctx = _context()
    tl = ctx["top_line"]
    fired = sum(1 for f in ctx["markers"].values() if f)
    assert fired == 0, ctx["markers"]
    assert ctx["valuation"]["verdict"] == "similar"
    assert tl["fired_count"] == 0
    assert tl["fired"] == []
    assert tl["headline"] == "Expensive, but no crash signal yet."
    assert tl["valuation_verdict"] == "similar"
    assert tl["as_of"] == ctx["daily_as_of"] == "2026-12-09"
    dec = tl["deciding"]
    assert dec["drawdown_pct"] == ctx["current"]["drawdown_pct"] == -7.2
    assert dec["low_pct"] == ctx["current"]["low_pct"] == -11.6
    assert dec["hy_oas"] == ctx["funding"]["hy_oas"]["value"] == 3.55
    assert dec["pe_latest"] == ctx["earnings"]["current"]["pe_latest"] == 23.68
    assert dec["pe_change_pct"] == ctx["earnings"]["current"]["change_pct"]
    assert dec["pe_change_pct"] < 0
    assert dec["unrate_latest"] == ctx["macro"]["current_unrate_latest"] == 4.0
    assert dec["cape_at_peak"] == 40.6
    assert dec["cape_ratio_to_highest_pct"] == 94
    # The answer carries the deciding numbers, in two sentences.
    assert "7.2% below" in tl["answer"]
    assert "3.55%" in tl["answer"]
    assert "23.7" in tl["answer"]
    assert "4.0%" in tl["answer"]
    assert tl["answer"].count(". ") == 1, tl["answer"]
    assert "Headed for trouble" not in tl["answer"]
    print("ok top line: no markers fired + similar valuation -> "
          "expensive, but no crash signal yet")


def test_top_line_headline_rule_branches():
    """The headline rule itself, all six branches, from the builder
    helper — so a future verdict flip lands on the stated headline
    instead of a stale one."""
    h = bc._top_line_headline
    assert h(3, "similar") == "Headed for trouble."
    assert h(2, "different") == "Trouble is building."
    assert h(1, "mixed") == "One warning sign has fired."
    assert h(0, "similar") == "Expensive, but no crash signal yet."
    assert h(0, "mixed") == "No crash signal yet — expensive, not extreme."
    assert h(0, "different") == "No crash signal yet."
    print("ok top line: headline rule, all six branches")


def test_marker_dashboard_values():
    """Each dashboard row re-derives from the data already in the
    tree: P/E a month ago from the monthly archive, HY OAS a week
    and a month ago from the pulse bundle's daily history,
    unemployment a month ago from the current episode's macro
    window. Monthly markers have no weekly value and say so."""
    ctx = _context()
    dash = {r["id"]: r for r in ctx["marker_dashboard"]}
    assert list(dash) == ["pe", "hy_oas", "unemployment"], dash
    monthly = bc.load_archive_monthly(ARCH)
    lookup = dict(zip(monthly["date"].to_list(),
                      monthly["pe_trailing"].to_list()))
    pe = dash["pe"]
    assert pe["current"] == 23.68 and pe["current_date"] == "2026-11-01"
    assert pe["threshold_value"] == 25.4
    assert pe["fired"] is False
    assert pe["month_ago"] == lookup[dt.date(2026, 10, 1)] == 25.4
    assert pe["month_ago_date"] == "2026-10-01"
    assert pe["direction"] == "falling"
    assert pe["week_ago"] is None and pe["week_ago_note"], pe
    pulse = json.loads(
        (VINTAGE / "docs" / "data" / "pulse.json").read_text())
    hy_series = None
    for seg in pulse["segments"]:
        for ind in seg["indicators"]:
            if ind["key"] == "hy_oas":
                hy_series = [(p["date"], round(p["value"], 2))
                             for p in ind["series"]]
    assert hy_series, "pulse bundle has no HY OAS history"
    hy = dash["hy_oas"]
    assert hy["current"] == 3.55 and hy["current_date"] == "2026-12-04"
    assert hy["threshold_value"] == 5.0
    assert hy["fired"] is False
    assert hy["week_ago"] == 3.68 and hy["week_ago_date"] == "2026-11-27"
    assert hy["month_ago"] == 3.32 and hy["month_ago_date"] == "2026-11-04"
    assert hy["direction"] == "falling"
    assert hy["direction_basis"] == "week ago"
    data = _bundle()
    w = data["representative"]["windows"]["r2026"]["macro"]
    un = dash["unemployment"]
    assert un["current"] == 4.0 and un["current_date"] == "2026-11-01"
    assert un["threshold_value"] == 4.6
    assert un["fired"] is False
    assert un["month_ago"] == w["unrate"][w["months"].index(0)] == 4.1
    assert un["month_ago_date"] == "2026-10-01"
    assert un["direction"] == "falling"
    assert un["week_ago"] is None and un["week_ago_note"], un
    print("ok marker dashboard: values re-derive; monthly markers "
          "have no weekly value")


def test_top_line_page():
    """The answer box and dashboard sit at the top of the page,
    above the charts; the renderer reads them from the bundle's
    context block (nothing hardcoded), and the methodology states
    the answer rule and the direction sources."""
    page = (REPO / "docs" / "crises" / "index.html").read_text()
    assert 'id="top-line-sec"' in page
    assert 'id="top-line"' in page
    assert 'id="marker-dashboard"' in page
    assert page.index('id="top-line-sec"') < page.index('id="market-sec"'), \
        "the answer box must sit above the charts"
    assert ".answer-box" in page and ".answer-headline" in page
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    assert "renderTopLine" in app
    assert "data.context.top_line" in app
    assert "data.context.marker_dashboard" in app
    assert "renderTopLine(data)" in app, "boot must call renderTopLine"
    meth = (REPO / "docs" / "crises" / "methodology.md").read_text()
    assert "The top-line answer and the marker dashboard" in meth
    assert "Headed for trouble." in meth
    assert "Expensive, but no crash signal yet." in meth
    assert "Monthly series — no weekly value" in meth or \
        "no weekly value" in meth
    print("ok top line page: answer box above the charts, renderer, "
          "methodology")


def test_what_changed_values():
    """The motion note re-derives from the daily archive: depth vs
    the peak now, a week ago, and a month ago (last close at or
    before seven / thirty days before the latest), the week's
    change, and the low since the peak against the same low a week
    ago. The word follows the stated half-point rule."""
    ctx = _context()
    wc = ctx["what_changed"]
    daily = bc.load_archive_daily(ARCH)
    closes = dict(zip(daily["date"].to_list(),
                      daily["close"].to_list()))
    peak_close = ctx["current"]["peak_close"]
    peak_date = dt.date.fromisoformat(ctx["current"]["peak_date"])
    latest = dt.date.fromisoformat(ctx["daily_as_of"])

    def at_or_before(target):
        d = max(d for d in closes if d <= target)
        return d, closes[d]

    for key, target in (("now", latest),
                        ("week_ago", latest - dt.timedelta(days=7)),
                        ("month_ago", latest - dt.timedelta(days=30))):
        d, v = at_or_before(target)
        assert wc[key]["date"] == str(d), (key, wc[key])
        assert wc[key]["close"] == round(v, 2), (key, wc[key])
        assert wc[key]["depth_pct"] == round(
            (v / peak_close - 1) * 100, 2), (key, wc[key])
    assert wc["now"] == {"date": "2026-12-09", "close": 7258.07,
                         "depth_pct": -7.17}
    assert wc["week_ago"] == {"date": "2026-12-02", "close": 7401.26,
                              "depth_pct": -5.34}
    assert wc["month_ago"] == {"date": "2026-11-09", "close": 7549.94,
                               "depth_pct": -3.44}
    assert wc["week_change_pp"] == round(-7.17 - -5.34, 2) == -1.83
    assert wc["month_change_pp"] == round(-7.17 - -3.44, 2) == -3.73
    assert wc["threshold_pp"] == 0.5
    assert wc["word"] == "deepening"
    low_d, low_v = min(((d, v) for d, v in closes.items()
                        if peak_date <= d <= latest),
                       key=lambda kv: kv[1])
    assert wc["low"]["date"] == str(low_d) == "2026-11-20"
    assert wc["low"]["close"] == round(low_v, 2) == 6910.39
    assert wc["low"]["depth_pct"] == -11.62
    assert wc["low_week_ago"] == wc["low"]
    assert wc["low_moved_week"] is False
    assert wc["text"] == (
        "What changed: the fall is deepening \u2014 \u22127.2% vs the "
        "peak now (Dec 9), \u22125.3% a week ago (Dec 2), \u22123.4% a "
        "month ago (Nov 9), 1.8pp deeper than a week ago. The low "
        "since the peak has not moved this week: \u221211.6% on "
        "Nov 20.")
    print("ok what changed: motion values re-derive from the daily "
          "archive")


def test_what_changed_rule_branches():
    """The motion rule itself, all three branches plus the
    threshold edges, and the note builder on synthetic closes: a
    new low this week is reported as moved, a flat week stalls, a
    shallower close recovers."""
    w = bc._motion_word
    assert w(-1.83) == "deepening"
    assert w(-0.5) == "deepening"
    assert w(-0.49) == "stalling"
    assert w(0.0) == "stalling"
    assert w(0.49) == "stalling"
    assert w(0.5) == "recovering"
    assert w(1.83) == "recovering"
    base = dt.date(2026, 1, 5)

    def series(closes):
        return [(base + dt.timedelta(days=i), float(v))
                for i, v in enumerate(closes)]

    # Peak 100 on day 0; a week before the latest close (day 30)
    # the close is 95, the low so far 95; the latest close sets a
    # new low at 90: deepening, low moved.
    closes = [100.0] + [96.0] * 22 + [95.0, 94.0, 94.5, 94.5,
                                       93.0, 92.0, 91.0, 90.0]
    note = bc._what_changed_note(series(closes), base, 100.0,
                                 base + dt.timedelta(days=30))
    assert note["word"] == "deepening", note
    assert note["low_moved_week"] is True, note
    assert note["low"]["close"] == 90.0
    assert note["low_week_ago"]["close"] == 95.0
    assert "moved this week" in note["text"], note["text"]
    # Flat week: same close a week ago and now, low unmoved.
    closes = [100.0] + [95.0] * 30
    note = bc._what_changed_note(series(closes), base, 100.0,
                                 base + dt.timedelta(days=30))
    assert note["word"] == "stalling", note
    assert note["week_change_pp"] == 0.0
    assert note["low_moved_week"] is False
    assert "has not moved this week" in note["text"], note["text"]
    # Recovering week: 90 a week ago, 95 now.
    closes = [100.0] + [92.0] * 22 + [90.0, 91.0, 92.0, 93.0,
                                       94.0, 94.5, 94.8, 95.0]
    note = bc._what_changed_note(series(closes), base, 100.0,
                                 base + dt.timedelta(days=30))
    assert note["word"] == "recovering", note
    assert note["week_change_pp"] == 5.0
    assert "shallower than a week ago" in note["text"], note["text"]
    print("ok what changed: rule branches and low-moved reporting")


def test_what_changed_page():
    """The note sits directly under the answer box, above the
    marker dashboard and the charts; the renderer reads it from
    the bundle (nothing hardcoded), and the methodology states
    the rule, its threshold, and why no answer history is shown."""
    page = (REPO / "docs" / "crises" / "index.html").read_text()
    assert 'id="what-changed"' in page
    assert page.index('id="top-line"') < \
        page.index('id="what-changed"') < \
        page.index('id="marker-dashboard"') < \
        page.index('id="market-sec"'), \
        "the motion note must sit under the answer box, above " \
        "the dashboard and the charts"
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    assert "renderWhatChanged" in app
    assert "data.context.what_changed" in app
    assert "renderWhatChanged(data)" in app, \
        "boot must call renderWhatChanged"
    meth = (REPO / "docs" / "crises" / "methodology.md").read_text()
    assert "**What changed.**" in meth
    for needle in ("deepening", "stalling", "recovering", "0.5pp",
                   "seven days", "thirty", "moved this week",
                   "no publication", "1.8pp deeper"):
        assert needle in meth, f"methodology lacks {needle!r}"
    print("ok what changed page: placement, renderer, methodology")


def test_what_would_change_values():
    """The trigger table re-derives from the bundle: distances
    from the sibling context blocks, the fastest HY widening and
    the OFR stressed references from the pulse bundle's daily
    histories, the bear-market crossings from the representative
    daily windows, and the AI headroom from the financing block.
    Fired flags match the markers and the top-line count, and no
    halted CP spread is a live trigger."""
    ctx = _context()
    wwc = ctx["what_would_change"]
    rows = {r["id"]: r for r in wwc["rows"]}
    assert list(rows) == ["hy_oas", "pe", "unemployment", "depth",
                          "ofr_fsi", "ai_capex"], rows
    assert wwc["fired_count"] == ctx["top_line"]["fired_count"] == 0
    assert wwc["intro"].startswith(
        "None of the three markers has fired")
    assert "weak evidence" in wwc["caveat"]
    for r in wwc["rows"]:
        assert r["fired"] is False, r
        assert "CP–OIS" not in r["condition"]
        assert "FRA–OIS" not in r["condition"]
    # HY OAS: 145bp to 5%; fastest widening of that size in the
    # pulse bundle's daily history, re-derived here.
    hy = rows["hy_oas"]
    assert hy["current_value"] == ctx["funding"]["hy_oas"]["value"]
    assert hy["current_value"] == 3.55 and hy["trigger_value"] == 5.0
    assert hy["distance_bp"] == round((5.0 - 3.55) * 100) == 145
    pulse = json.loads(
        (VINTAGE / "docs" / "data" / "pulse.json").read_text())
    series = {}
    for seg in pulse["segments"]:
        for ind in seg["indicators"]:
            if ind["key"] == "hy_oas":
                series["hy"] = [(p["date"], round(p["value"], 2))
                                for p in ind["series"]]
            if ind["key"] == "ofr_fsi":
                series["ofr"] = [(p["date"], round(p["value"], 3))
                                 for p in ind["series"]
                                 if p.get("component") == "OFR FSI"]
    best = None
    for i, (d0, v0) in enumerate(series["hy"]):
        for d1, v1 in series["hy"][i + 1:]:
            if v1 - v0 >= 5.0 - 3.55:
                days = (dt.date.fromisoformat(d1)
                        - dt.date.fromisoformat(d0)).days
                if best is None or days < best[0]:
                    best = (days, d0, v0, d1, v1)
                break
    fw = hy["fastest_widening"]
    assert (fw["days"], fw["from_date"], fw["from_value"],
            fw["to_date"], fw["to_value"]) == best
    assert fw["days"] == 13
    assert fw["from_date"] == "2025-03-25"
    assert fw["to_date"] == "2025-04-07"
    # P/E and unemployment distances from the sibling blocks.
    pe = rows["pe"]
    assert pe["current_value"] == 23.68
    assert pe["trigger_value"] == 25.4
    assert pe["distance_points"] == round(25.4 - 23.68, 2) == 1.72
    assert pe["distance_pct"] == round(1.72 / 23.68 * 100, 1) == 7.3
    un = rows["unemployment"]
    assert un["current_value"] == 4.0 and un["trigger_value"] == 4.6
    assert un["distance_pp"] == 0.6
    # Depth: bear level is 80% of the peak close; crossings
    # re-derive from the representative daily windows.
    depth = rows["depth"]
    assert depth["current_value"] == ctx["current"]["drawdown_pct"]
    assert depth["low_value"] == ctx["current"]["low_pct"] == -11.6
    assert depth["trigger_value"] == -20.0
    assert depth["trigger_level"] == round(
        ctx["current"]["peak_close"] * 0.8, 2) == 6255.14
    assert depth["further_fall_pct"] == round(
        (depth["trigger_level"] / ctx["current"]["latest_close"]
         - 1) * 100, 1) == -13.8
    data = _bundle()
    windows = data["representative"]["windows"]
    for c in depth["crossings"]:
        dw = windows[c["id"]]["daily"]
        cross = next(m for m, v in zip(dw["months"], dw["nominal"])
                     if m >= 0 and v is not None and v <= -20.0)
        assert c["crossed_month"] == round(cross, 1), c
    crossed = {c["id"]: c["crossed_month"]
               for c in depth["crossings"]}
    assert crossed == {"r1929": 1.4, "r1973": 10.5, "r1987": 1.8,
                       "r2000": 11.6, "r2007": 9.0, "r2020": 0.7}
    # OFR FSI: trigger 0 (average stress); stressed references
    # from the pulse bundle's own history.
    ofr = rows["ofr_fsi"]
    assert ofr["current_value"] == ctx["funding"]["ofr_fsi"]["value"]
    assert ofr["trigger_value"] == 0.0
    assert ofr["distance_points"] == round(-ofr["current_value"], 3)
    vals = sorted(v for _, v in series["ofr"])
    assert ofr["history_p90"] == round(
        vals[int(0.90 * (len(vals) - 1))], 2) == 4.56
    assert ofr["history_max"] == {"date": "2008-10-10",
                                  "value": 29.32}
    assert ofr["history_from"] == series["ofr"][0][0] == "2000-01-03"
    # AI capex: headroom is the financing block's free cash flow;
    # commitments match the financing block.
    ai = rows["ai_capex"]
    fin = ctx["financing"]
    assert ai["current_value"] == fin["capex_ocf"] == 0.76
    assert ai["trigger_value"] == 1.0
    assert ai["headroom_bn"] == fin["fed7_fcf_ttm_bn"] == 220.9
    assert ai["commitments_bn"] == fin["ecb8_off_balance_sheet_bn"]
    assert ai["commitments_ocf"] == fin["commitments_ocf"] == 5.2
    assert "qualitative" in ai["meaning"]
    print("ok what would change: trigger values and distances "
          "re-derive from the bundles")


def test_what_would_change_page():
    """The section sits below the charts, collapsed with the rest
    of the analysis; the renderer reads it from the bundle
    (nothing hardcoded), and the methodology states each
    threshold and its basis."""
    page = (REPO / "docs" / "crises" / "index.html").read_text()
    assert 'id="what-would-change-sec"' in page
    assert 'id="what-would-change"' in page
    assert "What would change the answer" in page
    assert page.index('id="marker-dashboard"') < \
        page.index('id="market-sec"') < \
        page.index('id="what-would-change-sec"'), \
        "charts first: the trigger table sits below the charts, " \
        "collapsed with the analysis"
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    assert "renderWhatWouldChange" in app
    assert "data.context.what_would_change" in app
    assert "renderWhatWouldChange(data)" in app, \
        "boot must call renderWhatWouldChange"
    meth = (REPO / "docs" / "crises" / "methodology.md").read_text()
    assert "What would change the answer" in meth
    for needle in ("HY OAS reaches 5%", "145bp", "0.5pp",
                   "bear-market definition", "average-stress",
                   "never used as live", "qualitative",
                   "weak"):
        assert needle in meth, f"methodology lacks {needle!r}"
    print("ok what would change page: placement, renderer, "
          "methodology")


def test_false_alarm_2022_values():
    """The 2022 false alarm re-derives from the archives: peak,
    trough, depth, and regain from the daily closes; valuation
    and the P/E path from the monthly archive; unemployment,
    Fed funds, and CPI from the macro windows; the current
    HY OAS at the peak from the pulse bundle. The 2022 HY cell
    is empty with the reason stated — the bundle's history
    starts after the trough — and 2022 is not an eighth
    charted episode."""
    ctx = _context()
    fa = ctx["false_alarm_2022"]
    assert [c["id"] for c in fa["columns"]] == \
        ["2022", "current", "2000", "2007"]
    eps = {e["id"]: e for e in fa["episodes"]}
    data = _bundle()
    assert len(data["representative"]["episodes"]) == 7
    assert "r2022" not in data["representative"]["windows"]
    # Daily archive: argmax in the search window, then the
    # minimum before the peak is regained.
    daily = bc.load_archive_daily(ARCH)
    closes = dict(zip(daily["date"].to_list(),
                      daily["close"].to_list()))
    seg = [(d, v) for d, v in closes.items()
           if dt.date(2021, 1, 1) <= d <= dt.date(2022, 12, 31)]
    peak_d, peak_v = max(seg, key=lambda kv: kv[1])
    trough_d = trough_v = regain_d = None
    for d in sorted(closes):
        if d <= peak_d:
            continue
        if closes[d] >= peak_v:
            regain_d = d
            break
        if trough_v is None or closes[d] < trough_v:
            trough_d, trough_v = d, closes[d]
    e22 = eps["2022"]
    assert e22["peak_date"] == str(peak_d) == "2022-01-03"
    assert e22["peak_close"] == round(peak_v, 2) == 4796.56
    assert e22["trough_date"] == str(trough_d) == "2022-10-12"
    assert e22["trough_close"] == round(trough_v, 2) == 3577.03
    assert e22["depth_pct"] == \
        -round((peak_v - trough_v) / peak_v * 100, 2) == -25.43
    assert e22["regain_date"] == str(regain_d) == "2024-01-19"
    assert e22["months_to_trough"] == \
        round((trough_d - peak_d).days / 30.4375, 2) == 9.26
    # Depth at month +2 on the rounded fractional-month grid.
    grid = [(round((d - peak_d).days / 30.4375, 2),
             round((closes[d] / peak_v - 1) * 100, 4))
            for d in sorted(closes)
            if 0.0 <= round((d - peak_d).days / 30.4375, 2) <= 2.0]
    assert e22["depth_at_month_2"] == round(grid[-1][1], 1) == -9.8
    assert e22["low_0_to_2"] == \
        round(min(v for _, v in grid), 1) == -11.9
    # Monthly archive: CAPE/P/E at the peak month and month +2.
    monthly = bc.load_archive_monthly(ARCH)
    mlook = {d: (c, p) for d, c, p in zip(
        monthly["date"].to_list(), monthly["cape"].to_list(),
        monthly["pe_trailing"].to_list())}
    assert e22["cape_at_peak"] == \
        round(mlook[dt.date(2022, 1, 1)][0], 2) == 36.94
    assert e22["pe_at_peak"] == \
        round(mlook[dt.date(2022, 1, 1)][1], 2) == 23.11
    assert e22["pe_later"] == \
        round(mlook[dt.date(2022, 3, 1)][1], 2) == 22.19
    assert e22["pe_change_pct"] == -4.0
    # Macro windows: the December 2021 crisis window carries
    # January 2022 at offset +1 and March 2022 at offset +3.
    w = data["windows"]["c17"]
    i = w["months"].index(1)
    assert e22["unrate_at_peak"] == w["unrate"][i] == 4.0
    assert e22["unrate_later"] == w["unrate"][i + 2] == 3.7
    assert e22["fedfunds_at_peak"] == \
        round(w["fedfunds"][i], 2) == 0.08
    assert e22["cpi_at_peak"] == round(w["cpi_yoy"][i], 1) == 7.5
    # The other columns match the sibling context blocks.
    val = {e["id"]: e for e in ctx["valuation"]["episodes"]}
    dep = {e["id"]: e for e in ctx["depth"]["episodes"]}
    earn = {e["id"]: e for e in ctx["earnings"]["episodes"]}
    for col, rep_id in (("current", "r2026"), ("2000", "r2000"),
                        ("2007", "r2007")):
        e = eps[col]
        assert e["cape_at_peak"] == \
            val[rep_id]["cape_at_market_peak"], col
        assert e["pe_at_peak"] == \
            val[rep_id]["pe_at_market_peak"], col
        assert e["depth_at_month_2"] == \
            dep[rep_id]["at_month_2"], col
        assert e["low_0_to_2"] == dep[rep_id]["low_0_to_2"], col
    assert eps["2000"]["pe_later"] == earn["r2000"]["pe_at_month_2"]
    assert eps["2007"]["pe_change_pct"] == 8.1
    assert eps["current"]["pe_later"] == \
        ctx["earnings"]["current"]["pe_latest"] == 23.68
    assert eps["current"]["unrate_later"] == \
        ctx["macro"]["current_unrate_latest"] == 4.0
    # HY OAS: current at the peak from the pulse history; 2022
    # not tracked, with the history start stated in the cell.
    pulse = json.loads(
        (VINTAGE / "docs" / "data" / "pulse.json").read_text())
    hy_series = None
    for seg_ in pulse["segments"]:
        for ind in seg_["indicators"]:
            if ind["key"] == "hy_oas":
                hy_series = [(p["date"], round(p["value"], 2))
                             for p in ind["series"]
                             if p.get("value") is not None]
    assert hy_series[0][0] == "2023-10-16"
    assert e22["hy_at_peak"] is None
    assert e22["hy_at_trough"] is None
    assert e22["hy_history_from"] == hy_series[0][0]
    at_peak = [v for d, v in hy_series if d <= "2026-10-06"][-1]
    assert eps["current"]["hy_at_peak"] == at_peak == 3.03
    assert eps["current"]["hy_latest"] == \
        ctx["funding"]["hy_oas"]["value"] == 3.55
    hy_row = next(r for r in fa["rows"]
                  if r["mark"].startswith("HY OAS"))
    assert hy_row["values"][0].startswith("Not tracked")
    assert "2023-10-16" in hy_row["values"][0]
    assert "anchors" in hy_row["values"][2]
    assert "anchors" in hy_row["values"][3]
    for r in fa["rows"]:
        assert len(r["values"]) == 4, r
        assert all(v and "None" not in v
                   and "nan" not in v.lower()
                   for v in r["values"]), r
    print("ok 2022 false alarm: peak/trough/marks re-derive; "
          "HY cell empty with reason; not charted")


def test_false_alarm_2022_verdict_rule():
    """The verdict follows the six-mark majority rule: on this
    build the marks split 3-3 (valuation, depth, and macro
    backdrop to 2000/2007; earnings, credit, and unemployment
    to 2022), so the verdict is mixed and the headline says
    which side is which. The rule helper's branches are pinned
    so a future flip lands on the stated verdict."""
    ctx = _context()
    fa = ctx["false_alarm_2022"]
    marks = {m["id"]: m for m in fa["marks"]}
    assert list(marks) == ["valuation", "depth", "earnings",
                           "credit", "unemployment",
                           "macro_backdrop"]
    assert marks["valuation"]["points_to"] == "like_2000_2007"
    assert marks["depth"]["points_to"] == "like_2000_2007"
    assert marks["macro_backdrop"]["points_to"] == "like_2000_2007"
    assert marks["earnings"]["points_to"] == "like_2022"
    assert marks["credit"]["points_to"] == "like_2022"
    assert marks["unemployment"]["points_to"] == "like_2022"
    assert fa["counts"] == {"like_2022": 3, "like_2000_2007": 3}
    assert fa["verdict"] == "mixed"
    assert fa["headline"].startswith("Mixed")
    assert "3 point to 2022" in fa["verdict_text"]
    assert "3 point to 2000/2007" in fa["verdict_text"]
    # Nearest-distance and majority helpers, all branches.
    near = bc._false_alarm_nearest
    assert near(40.6, 36.94, 43.22, 27.32) == "like_2000_2007"
    assert near(37.0, 36.94, 43.22, 27.32) == "like_2022"
    assert near(None, 36.94, 43.22, 27.32) == "unknown"
    verdict = bc._false_alarm_verdict
    mk = lambda side: {"points_to": side}  # noqa: E731
    assert verdict([mk("like_2022")] * 4
                   + [mk("like_2000_2007")] * 2)[0] == "like_2022"
    assert verdict([mk("like_2022")] * 2
                   + [mk("like_2000_2007")] * 4)[0] == \
        "like_2000_2007"
    assert verdict([mk("like_2022")] * 3
                   + [mk("like_2000_2007")] * 3)[0] == "mixed"
    assert verdict([mk("unknown")] * 6)[0] == "mixed"
    print("ok 2022 false alarm: 3-3 split -> mixed; rule pinned")


def test_false_alarm_2022_page():
    """The section sits below the charts, collapsed with the
    rest of the analysis; the renderer reads it from the
    bundle (nothing hardcoded); the methodology states the
    definitions, the HY gap, and the verdict rule; the
    seven-episode chart set and its 2022 exclusion reason
    stay on the page."""
    page = (REPO / "docs" / "crises" / "index.html").read_text()
    assert 'id="false-alarm-2022-sec"' in page
    assert 'id="false-alarm-2022"' in page
    assert "The 2022 false alarm" in page
    assert page.index('id="market-sec"') < \
        page.index('id="what-would-change-sec"') < \
        page.index('id="false-alarm-2022-sec"'), \
        "the 2022 section is supporting evidence: below the " \
        "charts, collapsed, not before them"
    assert "2022 was considered and left out" in page
    assert "Seven representative episodes" in page
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    assert "renderFalseAlarm2022" in app
    assert "data.context.false_alarm_2022" in app
    assert "renderFalseAlarm2022(data)" in app, \
        "boot must call renderFalseAlarm2022"
    meth = (REPO / "docs" / "crises" / "methodology.md").read_text()
    assert "The 2022 false alarm" in meth
    for needle in ("2021-01-01", "January 3, 2022",
                   "October 12, 2022", "January 19, 2024",
                   "not tracked", "rolling three-year",
                   "majority of the marks", "a tie is mixed",
                   "eighth charted line"):
        assert needle in meth, f"methodology lacks {needle!r}"
    print("ok 2022 false alarm page: placement, renderer, "
          "methodology")


def test_page_episode_toggle():
    """Regression: the legend is a set of toggle buttons — one click
    hides the episode on every chart, Show all restores everything,
    and the last visible episode cannot be hidden."""
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    # legend chips are real buttons with pressed state, not spans
    assert "data-toggle-ep" in app
    assert 'class="legend-chip' in app
    assert "aria-pressed" in app
    assert "data-show-all" in app
    # visibility is a reader-side set, all visible on load
    assert "const hiddenEpisodes = new Set()" in app
    assert "visibleEpisodes" in app
    assert "canHide" in app
    # the toggle is global: repChart draws only the visible episodes
    assert "visibleEpisodes(data.representative.episodes)" in app
    # guard: hiding refused when one visible episode remains
    assert "visibleEpisodes(episodes).length > 1" in app
    # reset clears the set
    assert "hiddenEpisodes.clear()" in app
    # hidden episodes lose their trough labels and callouts too:
    # annotations and the callout are computed from the filtered points
    assert "placeAnnotations(pts, eps, ctx)" in app
    # the dot chart filters its dots the same way
    assert ".filter(ep => !hiddenEpisodes.has(ep.id))" in app
    # empty charts say so instead of going blank
    assert "All episodes on this chart are hidden" in app
    # re-render after a toggle does not refetch the bundle
    assert "rerenderCharts" in app
    assert "cachedData" in app
    page = (REPO / "docs" / "crises" / "index.html").read_text()
    assert "Click an episode in the legend" in page
    assert ".legend-chip" in page
    assert ".legend-reset" in page
    meth = (REPO / "docs" / "crises" / "methodology.md").read_text()
    assert "Hiding an episode hides it on every chart" in meth
    print("ok page: episode hide/unhide toggles")


def test_page_chart_zoom_and_order():
    """Regression: every chart is zoomable (drag rectangle, buttons,
    keyboard, reset), zoom is reader-side state that survives legend
    toggles, labels are placed against the zoomed scales and only
    for points inside the window, and the page reads answer ->
    markers -> charts -> collapsed analysis."""
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    # one zoom wrapper, used by every chart definition
    assert "function zoomableCard" in app
    assert app.count("zoomableCard(") == 15, \
        "14 chart call sites plus the definition"
    assert "chartViews" in app, "zoom state keyed by chart title"
    # drag, buttons, keyboard, reset
    for needle in ("pointerdown", "pointermove", "pointerup",
                   'data-zoom="in"', 'data-zoom="out"',
                   'data-zoom="reset"', "dblclick",
                   '"Escape"', '"ArrowLeft"', '"ArrowRight"'):
        assert needle in app, f"zoom interaction lacks {needle}"
    # capture phase: Plot's tooltip stops pointer events bubbling
    assert app.count(", true);") >= 4, \
        "drag handlers must listen in the capture phase"
    # repChart takes a view; default window unchanged
    assert "view = null" in app
    assert "const X_DOMAIN = [-36, 36]" in app
    assert "monthTicks" in app, "zoomed windows need their own ticks"
    # labels only inside the window, placed on zoomed scales
    assert "dotInView" in app
    assert "ctx.frameLeft" in app
    # the Peak label is in data coords, not frame-anchored: frame
    # centre is month 0 only while the domain is symmetric
    assert 'frameAnchor: "top"' not in app
    page = (REPO / "docs" / "crises" / "index.html").read_text()
    assert "Drag or pinch on any chart to zoom in" in page
    assert ".zoom-controls" in page and ".zoom-box" in page
    order = [page.index(f'id="{i}"') for i in (
        "top-line-sec", "market-sec", "path-match-sec", "macro-sec", "gdp-bea-sec",
        "gdp-hist-sec", "episodes-sec", "what-would-change-sec",
        "context-sec", "evidence-sec", "false-alarm-2022-sec",
        "table-sec", "rule-sec", "honesty-sec")]
    assert order == sorted(order), "page sections out of story order"
    # charts first: every analysis section below the charts is
    # collapsed, and a link into one opens it
    assert page.count('<details class="analysis-details">') == 15
    assert "Analysis and method" in page
    assert page.index("Analysis and method") > \
        page.index('id="gdp-hist-sec"')
    assert "openDetailsForHash" in app
    meth = (REPO / "docs" / "crises" / "methodology.md").read_text()
    assert "Every chart is zoomable" in meth
    print("ok page: chart zoom and story order")


def test_page_pinch_zoom_and_phone_tables():
    """Regression: two-finger pinch zooms every chart through the
    same per-chart view state as drag/buttons (a second finger
    cancels the drag, the leftover finger does not become one),
    and wide tables scroll in their own region instead of
    widening the page at phone width. The full x domain is
    remembered per chart title: a card recreated by a legend
    toggle while zoomed must not take the zoomed window as the
    full domain and clamp later zoom-outs to it."""
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    for needle in ("startPinch", "movePinch", "suppressDrag",
                   "chartFullX", "wrapTables", "table-scroll"):
        assert needle in app, f"pinch/phone fix lacks {needle}"
    # pinch shares the drag handlers' capture phase (Plot tooltip)
    assert app.count(", true);") >= 4
    page = (REPO / "docs" / "crises" / "index.html").read_text()
    assert ".table-scroll { overflow-x: auto" in page
    # main is a flex column; auto margins made .mom-wrap
    # fit-content sized (770px at a 390px viewport)
    assert "width: 100%; min-width: 0" in page
    # touch keeps vertical page scroll; pinch is not a browser
    # gesture under pan-y, so both fingers reach the handlers
    assert "touch-action: pan-y" in page
    meth = (REPO / "docs" / "crises" / "methodology.md").read_text()
    assert "Pinching with two fingers" in meth
    print("ok page: pinch zoom and phone-width tables")


def test_page_one_chart_per_quantity():
    """Regression: every quantity in the bundle has exactly one chart
    definition in app.js, and no chart plots two quantities. The
    market/macro quantities are each read once by repChart from the
    representative windows; each GDP series is passed once; the
    drawdown chart is gone (it duplicated the nominal series)."""
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    assert "yKeys" not in app, "gdpChart must take one series, not yKeys"
    assert "xKey" not in app, "GDP x-axis is months, not quarters/years"
    assert "w.drawdown" not in app, \
        "the drawdown chart duplicated nominal and must be gone"
    assert "w.daily.nominal[i]" in app
    assert app.count("w.daily.nominal[i]") == 1, \
        "nominal daily must be charted exactly once"
    for key in ("real", "cape", "pe"):
        assert app.count(f"w.monthly.{key}[i]") == 1, \
            f"monthly quantity {key} must be charted exactly once"
    for key in ("unrate", "fedfunds", "cpi_yoy"):
        assert app.count(f"w.macro.{key}[i]") == 1, \
            f"macro quantity {key} must be charted exactly once"
    for key in ("gdpc1_pc", "gdppc", "mw_real_gdp"):
        assert app.count(f"w.gdp.{key}") == 1, \
            f"GDP quantity {key} must be charted exactly once"
    import re as _re
    assert len(_re.findall(r"w\.gdp\.gdpc1(?![_a-z])", app)) == 1, \
        "GDP quantity gdpc1 must be charted exactly once"
    assert "quarters from peak" not in app
    assert "years from peak" not in app
    assert app.count('"Months from peak"') >= 1, \
        "every chart's x-axis must be labelled Months from peak"
    assert "change vs peak (%)" in app
    assert "data.representative" in app, \
        "charts must read the representative episodes"
    assert "placeAnnotations" in app, "trough annotations must exist"
    print("ok page: one chart per quantity, months-from-peak axes")


def test_page_static_rules():
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    assert "crises.json" in app
    assert "monotone" not in app, \
        "chart rules: straight lines only, no monotone/spline curves"
    page = (REPO / "docs" / "crises" / "index.html").read_text()
    for needle in ("methodology.md", "monthly-average", "price-only",
                   "1947", "What the rule misses", "change vs peak",
                   "month 0", "Seven representative episodes",
                   "refreshed daily (07:23 UTC)",
                   "the line to watch if the AI buildout unwinds"):
        assert needle in page, f"page lacks {needle!r}"
    assert "refreshed monthly (5th)" not in page
    assert 'id="gdp-bea-sec"' in page
    assert 'id="gdp-hist-sec"' in page
    print("ok page: straight-line charts, honesty block, both GDP panels")


def test_page_label_placement_rules():
    """Static rules from the rendering-defect fix: Plot takes dy/dx
    as constants (a per-datum function is coerced to NaN and the
    offsets are lost); its tick option is `ticks`, not `tickValues`;
    the y label is centred on the axis, not across the top; the
    trailing-P/E axis is capped with the spike labelled, not clipped
    silently; the dot chart's y scale is a point scale so Plot does
    not warn about episode names that look like numbers; lines are
    clipped to the frame so a capped line cannot draw across the
    page; the table states the daily-close fall on the latest-high
    row so the monthly-average depth does not confuse."""
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    assert "valueAnnotations" not in app, \
        "the old annotation helper is gone; placeAnnotations replaces it"
    assert "placeAnnotations" in app, "trough annotations must exist"
    assert "dy: d =>" not in app, \
        "Plot takes dy as a constant; a per-datum function becomes NaN"
    assert "dx: d =>" not in app, \
        "Plot takes dx as a constant; a per-datum function becomes NaN"
    assert "tickValues: MONTH_TICKS" not in app, \
        "tickValues is a d3-axis name; Plot silently ignores it"
    assert "ticks: monthTicks(xDomain, geom.width < 600)" in app, \
        "x ticks come from monthTicks, not the d3-axis name"
    assert "if (span >= 71) return MONTH_TICKS" in app, \
        "the full window keeps the stated -36..+36 month ticks"
    assert 'labelAnchor: "center"' in app, \
        "the y label must run along the axis, clear of the top tick"
    assert "yDomain: [-100, 100]" in app, \
        "the trailing-P/E axis is capped at +100%"
    assert "off scale" in app, \
        "the out-of-scale P/E peak must be labelled, never clipped silently"
    assert 'type: "point"' in app, \
        "the dot chart's y scale is ordinal episode names"
    assert "withLevels.filter(d =>!d.current)" not in app, \
        "one dot mark for all episodes; two marks dropped the current dot"
    assert "clip: true" in app, \
        "lines must be clipped to the frame on a capped scale"
    assert "monthly averages" in app, \
        "the table must state the basis of the latest-high row's depth"
    print("ok page: label-placement rules pinned")


# ----------------------------------------------------------------------
# label-placement mirror: a Python reimplementation of the placement
# search in docs/crises/app.js (placeLabel / placeAnnotations /
# placeCapLabel / repChart), run over the shipped bundle. It verifies
# what a rendered browser showed on 2026-12-10: every trough label,
# cap label and callout lands inside the frame, clear of the other
# labels, with no label dropped. The width estimate is deliberately
# conservative (7.5px per character, as in app.js), so a label the
# mirror clears is clear at its real width too.
#
# A few labels need the search's least-bad fallback: under the
# conservative estimate a line grazes their box, though the rendered
# text is clear of it. Those are pinned by episode below — a new
# fallback on a refresh fails the test instead of degrading silently.
# Callouts are not pinned: the current episode moves every day.
# ----------------------------------------------------------------------

_CR_LABEL_H = 15
_CR_GEOM = {"width": 1020, "height": 300, "ml": 64, "mr": 20, "mt": 14, "mb": 40}
_CR_X_DOMAIN = (-36, 36)
_CR_TRIES = [(18, 0), (-18, 0), (18, -34), (18, 34), (-18, -34), (-18, 34),
             (36, 0), (-36, 0), (36, -34), (36, 34), (-36, -34), (-36, 34),
             (54, 0), (-54, 0), (54, -34), (54, 34), (-54, -34), (-54, 34)]
_CR_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _cr_tick_step(start, stop, count):
    step0 = abs(stop - start) / max(0, count)
    step1 = 10 ** math.floor(math.log(step0) / math.log(10))
    error = step0 / step1
    if error >= math.sqrt(50):
        return step1 * 10
    if error >= math.sqrt(10):
        return step1 * 5
    if error >= math.sqrt(2):
        return step1 * 2
    return step1


def _cr_nice_domain(lo, hi):
    if not (hi > lo):
        return (lo - 1, hi + 1)
    step = _cr_tick_step(lo, hi, 10)
    return (math.floor(lo / step) * step, math.ceil(hi / step) * step)


def _cr_boxes_overlap(a, b, pad):
    return (a[0] - pad < b[2] and a[2] + pad > b[0]
            and a[1] - pad < b[3] and a[3] + pad > b[1])


def _cr_seg_hits_box(s, box, pad):
    x0, y0, x1, y1 = box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad
    t0, t1 = 0.0, 1.0
    dx, dy = s[2] - s[0], s[3] - s[1]
    p = (-dx, dx, -dy, dy)
    q = (s[0] - x0, x1 - s[0], s[1] - y0, y1 - s[1])
    for i in range(4):
        if p[i] == 0:
            if q[i] < 0:
                return False
        else:
            t = q[i] / p[i]
            if p[i] < 0:
                if t > t1:
                    return False
                if t > t0:
                    t0 = t
            else:
                if t < t0:
                    return False
                if t < t1:
                    t1 = t
    return True


def _cr_fmt(v, digits=2):
    s = f"{v:.{digits}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def _cr_fmt_signed(v, digits=1):
    return ("+" if v > 0 else "") + _cr_fmt(v, digits)


def _cr_add_months(datestr, k):
    y, m = (int(t) for t in datestr.split("-")[:2])
    total = (y * 12 + (m - 1)) + k
    return f"{total // 12}-{total % 12 + 1:02d}-01"


def _cr_month_label(datestr):
    y, m = (int(t) for t in datestr.split("-")[:2])
    return f"{_CR_MONTHS[m - 1]} {y}"


def _cr_short_date(datestr):
    y, m, d = (int(t) for t in datestr.split("-"))
    return f"{_CR_MONTHS[m - 1]} {d}"


class _CrCtx:
    def __init__(self, y_lo, y_hi):
        plot_w = _CR_GEOM["width"] - _CR_GEOM["ml"] - _CR_GEOM["mr"]
        plot_h = _CR_GEOM["height"] - _CR_GEOM["mt"] - _CR_GEOM["mb"]
        self.px_per_month = plot_w / (_CR_X_DOMAIN[1] - _CR_X_DOMAIN[0])
        self.plot_h = plot_h
        self.y_span = y_hi - y_lo
        self.y_lo, self.y_hi = y_lo, y_hi
        self.segs = []
        self.placed = []
        self.frame_left = _CR_GEOM["ml"]
        self.frame_right = _CR_GEOM["ml"] + plot_w
        self.frame_top = _CR_GEOM["mt"]
        self.frame_bottom = _CR_GEOM["mt"] + plot_h

    def px(self, x):
        return _CR_GEOM["ml"] + (x - _CR_X_DOMAIN[0]) * self.px_per_month

    def py(self, v):
        return _CR_GEOM["mt"] + (1 - (v - self.y_lo) / (self.y_hi - self.y_lo)) * self.plot_h


def _cr_place_label(dot, text, ctx, offsets=None):
    w = len(text) * 7.5 + 6
    cx, cy = ctx.px(dot[0]), ctx.py(dot[1])
    tries = [(dy, 0) for dy in offsets] if offsets is not None else _CR_TRIES
    best, best_score = None, math.inf
    for dy, dx_shift in tries:
        anchor, dx = "middle", dx_shift
        x0, x1 = cx + dx_shift - w / 2, cx + dx_shift + w / 2
        if x1 > ctx.frame_right - 2:
            anchor, dx = "end", -6
            x1, x0 = cx - 6, cx - 6 - w
        elif x0 < ctx.frame_left + 2:
            anchor, dx = "start", 6
            x0, x1 = cx + 6, cx + 6 + w
        y0, y1 = cy + dy - _CR_LABEL_H / 2, cy + dy + _CR_LABEL_H / 2
        box = (x0, y0, x1, y1)
        if box[1] < ctx.frame_top + 1 or box[3] > ctx.frame_bottom - 1:
            continue
        if box[0] < ctx.frame_left or box[2] > ctx.frame_right:
            continue
        score = 0
        for p in ctx.placed:
            if _cr_boxes_overlap(p, box, 2):
                score += 100
        for s in ctx.segs:
            if _cr_seg_hits_box(s, box, 3):
                score += 1
        if score == 0:
            ctx.placed.append(box)
            return {"x": dot[0], "v": dot[1], "label": text, "dy": dy,
                    "dx": dx, "anchor": anchor, "box": box, "fallback": False}
        if score < best_score:
            best_score, best = score, (dy, dx, anchor, box)
    if best is not None:
        dy, dx, anchor, box = best
        ctx.placed.append(box)
        return {"x": dot[0], "v": dot[1], "label": text, "dy": dy,
                "dx": dx, "anchor": anchor, "box": box, "fallback": True}
    return None


def _cr_place_annotations(pts, episodes, ctx):
    dots = []
    for ep in episodes:
        if ep["status"] != "complete":
            continue
        own = [d for d in pts if d["ep"] == ep["id"]]
        if not own:
            continue
        after = [d for d in own if d["x"] > 0]
        if not after:
            continue
        m = min(after, key=lambda d: d["v"])
        dots.append((m if m["v"] < 0 else own[-1], ep["id"]))
    dots.sort(key=lambda t: t[0]["x"])
    out = []
    for dot, eid in dots:
        p = _cr_place_label((dot["x"], dot["v"]),
                            f"{_cr_fmt_signed(dot['v'], 1)}%", ctx)
        if p:
            p["ep"] = eid
            out.append(p)
    return out


def _cr_place_cap_label(pts, y_hi, ctx):
    over = [d for d in pts if d["v"] > y_hi]
    if not over:
        return None
    m = max(over, key=lambda d: d["v"])
    p = _cr_place_label((m["x"], y_hi - 12),
                        f"{m['label']} +{_cr_fmt(m['v'], 0)}% \u2014 off scale",
                        ctx, offsets=[0])
    if p:
        p["ep"] = m["ep"]
        p["cap"] = True
    return p


def _cr_run_chart(bundle, name, series, y_domain=None, cap=False,
                  callout=None, annotate=True):
    eps = bundle["representative"]["episodes"]
    pts = []
    for ep in eps:
        w = bundle["representative"]["windows"][ep["id"]]
        for x, v in series(w, ep):
            if v is None or not math.isfinite(v):
                continue
            pts.append({"x": x, "v": v, "ep": ep["id"], "label": ep["label"]})
    assert pts, f"{name}: no points"
    vs = [d["v"] for d in pts]
    raw_lo, raw_hi = min(vs), max(vs)
    y_lo, y_hi = y_domain or _cr_nice_domain(
        0 if raw_lo > 0 else raw_lo, 0 if raw_hi < 0 else raw_hi)
    ctx = _CrCtx(y_lo, y_hi)
    for ep in eps:
        own = sorted([d for d in pts if d["ep"] == ep["id"]],
                     key=lambda d: d["x"])
        for a, b in zip(own, own[1:]):
            ctx.segs.append((ctx.px(a["x"]), ctx.py(a["v"]),
                             ctx.px(b["x"]), ctx.py(b["v"])))
    anns = _cr_place_annotations(pts, eps, ctx) if annotate else []
    if cap:
        spike = _cr_place_cap_label(pts, y_hi, ctx)
        if spike:
            anns.append(spike)
    call = None
    if callout:
        cur = next(e for e in eps if e["status"] == "incomplete")
        own = [d for d in pts if d["ep"] == cur["id"]]
        if own:
            last = own[-1]
            call = _cr_place_label((last["x"], last["v"]),
                                   callout(bundle, last, cur), ctx)
            if call:
                call["callout"] = True
    placed = anns + ([call] if call else [])
    for p in placed:
        assert p is not None, f"{name}: a label could not be placed"
        box = p["box"]
        assert box[0] >= ctx.frame_left and box[2] <= ctx.frame_right \
            and box[1] >= ctx.frame_top and box[3] <= ctx.frame_bottom, \
            f"{name}: label {p['label']!r} is clipped by the frame"
    for i, a in enumerate(placed):
        for b in placed[i + 1:]:
            assert not _cr_boxes_overlap(a["box"], b["box"], 2), \
                f"{name}: labels {a['label']!r} and {b['label']!r} overlap"
    return anns, call


def _cr_daily_callout(bundle, last, ep):
    cur = bundle["meta"]["current_episode"]
    pct = (cur["latest_daily_close"] / cur["record_daily_close"] - 1) * 100
    return (f"{_cr_short_date(cur['latest_daily_close_date'])} \u00b7 "
            f"{_cr_fmt_signed(pct, 1)}%")


def _cr_monthly_callout(key):
    def f(bundle, last, ep):
        pm = ep["monthly_peak_months"][key]
        when = _cr_month_label(_cr_add_months(pm, round(last["x"])))
        return f"{when} \u00b7 {_cr_fmt_signed(last['v'], 1)}%"
    return f


def _cr_macro_callout(digits):
    def f(bundle, last, ep):
        when = _cr_month_label(
            _cr_add_months(ep["peak_date"][:7] + "-01", round(last["x"])))
        return f"{when} \u00b7 {_cr_fmt(last['v'], digits)}%"
    return f


def _cr_qtr_callout(bundle, last, ep):
    y, q = (int(t) for t in ep["gdp_peak_quarter"].split("-Q"))
    total = (y * 4 + (q - 1)) + round(last["x"] / 3)
    when = f"{total // 4}-Q{total % 4 + 1}"
    what = "at peak" if last["v"] == 0 else f"{_cr_fmt_signed(last['v'], 1)}%"
    return f"{when} \u00b7 {what}"


def test_page_label_placement_mirror():
    """Geometric mirror: every trough label, cap label and callout on
    every repChart places inside the frame and clear of the other
    labels on the shipped bundle. The least-bad fallbacks are pinned
    by episode — all are line grazes under the conservative width
    estimate, none is a label overlap, and each was checked clean in
    a rendered browser. The dot chart must show all seven episodes,
    including the current one."""
    bundle = json.loads(
        (VINTAGE / "docs" / "data" / "crises.json").read_text())
    expected_fallbacks = {
        "nominal": {"r1929"},
        "cape": {"r2000"},
        "pe": {"r1929", "r2007"},
        "gdpc1_pc": {"r1987"},
        "gdpc1": {"r1987"},
    }
    charts = [
        ("nominal",
         lambda w, ep: zip(w["daily"]["months"], w["daily"]["nominal"]),
         {"callout": _cr_daily_callout}),
        ("real",
         lambda w, ep: zip(w["monthly"]["months"], w["monthly"]["real"]),
         {"callout": _cr_monthly_callout("real")}),
        ("cape",
         lambda w, ep: zip(w["monthly"]["months"], w["monthly"]["cape"]),
         {"callout": _cr_monthly_callout("cape")}),
        ("pe",
         lambda w, ep: zip(w["monthly"]["months"], w["monthly"]["pe"]),
         {"y_domain": (-100, 100), "cap": True,
          "callout": _cr_monthly_callout("pe")}),
        ("unrate",
         lambda w, ep: zip(w["macro"]["months"], w["macro"]["unrate"]),
         {"callout": _cr_macro_callout(1), "annotate": False}),
        ("fedfunds",
         lambda w, ep: zip(w["macro"]["months"], w["macro"]["fedfunds"]),
         {"callout": _cr_macro_callout(2), "annotate": False}),
        ("cpi_yoy",
         lambda w, ep: zip(w["macro"]["months"], w["macro"]["cpi_yoy"]),
         {"callout": _cr_macro_callout(1), "annotate": False}),
        ("gdpc1_pc",
         lambda w, ep: zip(w["gdp"]["months"], w["gdp"].get("gdpc1_pc") or []),
         {"callout": _cr_qtr_callout}),
        ("gdpc1",
         lambda w, ep: zip(w["gdp"]["months"], w["gdp"].get("gdpc1") or []),
         {"callout": _cr_qtr_callout}),
        ("gdppc",
         lambda w, ep: zip(w["gdp"]["months"], w["gdp"].get("gdppc") or []),
         {}),
        ("mw_real_gdp",
         lambda w, ep: zip(w["gdp"]["months"], w["gdp"].get("mw_real_gdp") or []),
         {}),
    ]
    for name, series, kw in charts:
        anns, call = _cr_run_chart(bundle, name, series, **kw)
        got = {p["ep"] for p in anns
               if p["fallback"] and not p.get("cap")}
        assert got == expected_fallbacks.get(name, set()), \
            f"{name}: fallback annotations changed: {sorted(got)}"
        if name == "pe":
            caps = [p for p in anns if p.get("cap")]
            assert len(caps) == 1 and caps[0]["fallback"], \
                "the P/E cap label must exist and stay put"
            assert "off scale" in caps[0]["label"]
        assert call is not None or "callout" not in kw, \
            f"{name}: the current-episode callout is missing"
    with_levels = [ep for ep in bundle["representative"]["episodes"]
                   if ep.get("cape_at_peak_month") is not None]
    assert len(with_levels) == 7, \
        "the dot chart must show all seven episodes"
    assert any(ep["status"] == "incomplete" for ep in with_levels), \
        "the dot chart must include the current episode"
    print("ok page: label placement mirror clean on the shipped bundle")


def test_base_rate_synthetic():
    """A crash, a near miss and a shallow dip on a made-up series."""
    import polars as pl
    closes = [100, 85, 79, 101, 92, 83, 102, 95, 103, 88]
    d0 = dt.date(2000, 1, 3)
    daily = pl.DataFrame({
        "date": [d0 + dt.timedelta(days=i) for i in range(len(closes))],
        "close": [float(c) for c in closes],
    })
    b = bc.base_rate(daily)
    assert [f["became_crash"] for f in b["falls"]] == [True, False], b["falls"]
    assert b["falls"][0]["low_pct"] == -21.0
    assert b["falls"][1]["low_pct"] == -17.8
    assert b["all_10pct"]["n"] == 2 and b["all_10pct"]["k"] == 1
    # the fall still open at the end is current, not counted
    assert b["current"]["peak_date"] == "2000-01-11"
    assert b["current"]["in_progress"] is True
    assert b["current"]["low_pct"] == -14.6
    assert b["as_deep_as_current"]["n"] == 2
    assert [n["peak_date"] for n in b["near_misses"]] == ["2000-01-06"]
    lo, hi = bc._wilson(1, 2)
    assert 0 < lo < 50 < hi < 100


def test_bundle_base_rate():
    """Pins the base rate on the December 9, 2026 vintage."""
    b = _bundle()["base_rate"]
    assert b["as_of"] == "2026-12-09"
    assert b["current"]["peak_date"] == "2026-10-06"
    assert b["current"]["low_pct"] == -11.6
    assert (b["all_10pct"]["n"], b["all_10pct"]["k"]) == (26, 12)
    a = b["as_deep_as_current"]
    assert (a["n"], a["k"], a["share_pct"], a["wilson_95_pct"]) == (20, 12, 60, [39, 78])
    m = b["as_deep_since_1950"]
    assert (m["n"], m["k"]) == (19, 11)
    assert b["median_days_to_20_from_current_depth"] == 151
    assert sorted(n["peak_date"][:4] for n in b["near_misses"]) == ["1990", "1998", "2018", "2025"]
    assert len(b["falls"]) == 26
    assert sum(f["became_crash"] for f in b["falls"]) == 12
    for f in b["falls"]:
        assert f["low_pct"] <= -10
        assert (f["cross20_date"] is not None) == f["became_crash"]
        assert f["regain_date"] > f["low_date"] >= f["peak_date"]
    html = (REPO / "docs" / "crises" / "index.html").read_text()
    assert 'id="base-rate"' in html
    assert "renderBaseRate(data)" in (REPO / "docs" / "crises" / "app.js").read_text()


def test_total_return_index_and_episode():
    """Dividends shorten the climb back: price regains in month 4,
    total return in month 3. Missing dividends after the last
    published month are held flat and flagged."""
    prices = [100.0, 80.0, 95.0, 99.0, 101.0]
    tr, est, last = bc.total_return_index(prices, [24.0] * 5)
    assert last == 4 and not any(est)
    assert abs(tr[1] - 82.0) < 1e-9
    assert abs(tr[2] - 82.0 * 97 / 80) < 1e-9
    e = bc.tr_episode(tr, est, 0, 1, False)
    assert e["depth_pct_tr"] == 18.0
    assert e["months_to_regain_peak_tr"] == 3
    assert e["regain_status_tr"] == "regained"
    assert e["dividends_estimated"] is False
    tr2, est2, last2 = bc.total_return_index(prices, [24.0, 24.0, None, None, None])
    assert last2 == 1 and est2 == [False, False, True, True, True]
    assert tr2 == tr
    e2 = bc.tr_episode(tr2, est2, 0, 1, False)
    assert e2["dividends_estimated"] is True
    # never regained: open episode vs a closed one
    tr3, est3, _ = bc.total_return_index([100.0, 70.0, 75.0], [0.0] * 3)
    assert bc.tr_episode(tr3, est3, 0, None, True)["regain_status_tr"] == "incomplete"
    assert bc.tr_episode(tr3, est3, 0, 1, False)["regain_status_tr"] == "not yet"
    assert bc.total_return_index(prices, [None] * 5) is None
    # 1937: a dividend lifts the index just above the peak before the
    # fall; that is not a recovery.
    tr4, est4, _ = bc.total_return_index([100.0, 99.9, 80.0, 90.0, 104.0], [12.0] * 5)
    assert tr4[1] > tr4[0]
    e4 = bc.tr_episode(tr4, est4, 0, 2, False)
    assert e4["depth_pct_tr"] > 15 and e4["months_to_regain_peak_tr"] == 4, e4
    assert bc.tr_episode(None, None, 0, None, False) is None


def test_vintage_without_dividends_has_null_total_return():
    """The vintage archive predates the dividend column: the build
    still runs, every total-return field is null and the page hides
    the switch."""
    b = _bundle()
    assert b["meta"]["data_edges"]["dividend_last"] is None
    for c in b["crises"]:
        for k in TR_KEYS:
            assert c[k] is None, (c["id"], k)
    js = (REPO / "docs" / "crises" / "app.js").read_text()
    assert "data-crisis-tr" in js and "hasTr" in js


def test_macro_archive_fetch_and_keep_last_good():
    """Each FRED series becomes a monthly column; weekly claims are
    averaged; a series that fails keeps its archived column."""
    from src.crises import regime
    import polars as pl

    def fake(fid, transport=None):
        if fid == "GS10":
            raise RuntimeError("down")
        if fid == "ICSA":
            return pl.DataFrame({"date": [dt.date(2020, 3, 7), dt.date(2020, 3, 14), dt.date(2020, 4, 4)],
                                 "value": [200.0, 300.0, 6000.0]})
        return pl.DataFrame({"date": [dt.date(2020, 3, 1), dt.date(2020, 4, 1)], "value": [1.0, 2.0]})
    frames, st = regime.fetch_macro(fake)
    assert st["status"] == "live" and st["partial"][0].startswith("GS10")
    assert "gs10" not in frames
    assert frames["claims"]["value"].to_list() == [250.0, 6000.0]
    archive = pl.DataFrame({"date": [dt.date(2019, 1, 1)], **{c: [9.0] for c in regime.MACRO_COLS}},
                           schema={"date": pl.Date, **{c: pl.Float64 for c in regime.MACRO_COLS}})
    out = regime.assemble(archive, frames)
    # fetched columns replace history; the failed one keeps the archive
    assert regime.column(out, "gs10") == {dt.date(2019, 1, 1): 9.0}
    assert regime.column(out, "unrate") == {dt.date(2020, 3, 1): 1.0, dt.date(2020, 4, 1): 2.0}
    with tempfile.TemporaryDirectory() as td:
        out.write_csv(Path(td) / regime.ARCHIVE_NAME)
        back = regime.load_archive(Path(td))
        assert back.equals(out)
    _, st2 = regime.fetch_macro(lambda fid, transport=None: (_ for _ in ()).throw(RuntimeError("x")))
    assert st2["status"] == "error"


def test_sahm_gaps_and_logit():
    """Sahm gap on a made-up series, skipping a missing month, and the
    logistic fit recovering a clear split."""
    from src.crises import regime
    u = {regime.add_months(dt.date(2000, 1, 1), k): 4.0 for k in range(15)}
    u[dt.date(2001, 1, 1)] = 5.0
    u[dt.date(2001, 2, 1)] = 5.0
    u[dt.date(2001, 3, 1)] = 5.0
    del u[dt.date(2000, 6, 1)]
    g = regime.sahm_gaps(u)
    assert abs(g[dt.date(2001, 3, 1)] - 1.0) < 1e-9
    assert abs(g[dt.date(2001, 1, 1)] - 1 / 3) < 1e-9
    x = [[v] for v in (-2, -1.5, -1, -0.5, 0, 0.5, 1, 1.5, 2, 2.5)]
    y = [1, 1, 1, 0, 1, 0, 0, 0, 0, 0]
    w = regime.fit_logit(x, y)
    assert w[1] < 0 and regime.logistic(w, [-2]) > 0.8 > 0.2 > regime.logistic(w, [2.5])


def test_bundle_recession_split():
    """Pins the recession split and today's signals on the vintage
    (macro history captured on the December 11, 2026 run)."""
    r = _bundle()["recession"]
    d, a = r["as_deep_as_current"], r["all"]
    assert (d["with_recession"]["k"], d["with_recession"]["n"]) == (8, 10)
    assert (d["without_recession"]["k"], d["without_recession"]["n"]) == (4, 10)
    assert (a["with_recession"]["k"], a["with_recession"]["n"]) == (8, 10)
    assert (a["without_recession"]["k"], a["without_recession"]["n"]) == (4, 16)
    assert d["with_recession"]["wilson_95_pct"] == [49, 94]
    rec = {f["peak_date"][:7] for f in r["falls"] if f["recession"]}
    assert rec == {"1929-09", "1956-08", "1959-08", "1968-11", "1973-01",
                   "1980-11", "1990-07", "2000-03", "2007-10", "2020-02"}
    s = r["signals"]
    assert s["sahm"]["month"] == "2026-11-01" and not s["sahm"]["triggered"]
    assert s["curve"]["model_prob_pct"] == 12 and s["curve"]["spread_pp"] == 0.85
    assert s["chauvet_piger"]["month"] == "2026-10-01"
    im = r["implied"]
    assert (im["if_recession_pct"], im["if_no_recession_pct"], im["crash_pct"]) == (80, 40, 45)
    assert "long after the fact" in r["caveat"]
    assert "renderRecession(data)" in (REPO / "docs" / "crises" / "app.js").read_text()
    assert 'id="recession"' in (REPO / "docs" / "crises" / "index.html").read_text()


def test_analog_distance_on_synthetic_states():
    """The distance uses only measures both falls have, scaled by their
    spread, and needs at least four of them."""
    from src.crises import regime
    import polars as pl
    # a monthly frame and macro archive where everything is flat except
    # CAPE, so the nearest fall is the one with the nearest CAPE
    months = [regime.add_months(dt.date(1990, 1, 1), k) for k in range(240)]
    capes = [10 + (k // 12) for k in range(240)]
    monthly = pl.DataFrame({"date": months, "price_nominal": [100.0 + k for k in range(240)],
                            "cape": [float(c) for c in capes], "pe_trailing": [15.0] * 240,
                            "cpi": [100.0 * 1.002 ** k for k in range(240)]})
    macro = pl.DataFrame({"date": months, **{c: [1.0 + 0.001 * k for k in range(240)] for c in regime.MACRO_COLS}},
                         schema={"date": pl.Date, **{c: pl.Float64 for c in regime.MACRO_COLS}})
    days = [dt.date(1990, 1, 1) + dt.timedelta(days=i) for i in range(7300)]
    daily = pl.DataFrame({"date": days, "close": [1.0] * len(days)})
    def fall(y, crash):
        return {"peak_date": f"{y}-01-02", "cross10_date": f"{y}-02-01", "low_pct": -25.0 if crash else -12.0,
                "became_crash": crash}
    base = {"falls": [fall(1993, True), fall(1999, False), fall(2004, True)],
            "current": {"peak_date": "2008-01-02", "cross10_date": "2008-02-01", "low_pct": -11.0,
                        "in_progress": True}}
    a = regime.analogs_block(base, monthly, macro, daily, k=2)
    assert a["closest"] == ["2004-01-02", "1999-01-02"], a["closest"]
    assert a["closest_crashes"] == 1
    assert a["today"]["state"]["cape"] == 28.0


def test_bundle_analogs():
    """Pins the closest past falls on the vintage."""
    a = _bundle()["analogs"]
    assert a["today"]["cross10_date"] == "2026-11-20"
    assert a["today"]["state"]["cape"] == 40.6
    assert [p[:7] for p in a["closest"]] == ["2025-02", "2000-03", "2018-01", "1999-07", "2018-09"]
    assert a["closest_crashes"] == 1
    assert len(a["falls"]) == 26 and len(a["features"]) == 8
    f29 = next(f for f in a["falls"] if f["peak_date"].startswith("1929"))
    assert f29["state"]["curve_pp"] is None and f29["distance"] is not None
    assert "renderAnalogs(data)" in (REPO / "docs" / "crises" / "app.js").read_text()


def _path_daily(shapes, current):
    """Daily closes where each crisis in `shapes` rises to a peak on
    July 1 of its window's last year and falls at its own pace, and
    today's fall is `current` percent a day."""
    from src.crises import path_match as pm
    start, end = dt.date(1927, 12, 30), dt.date(2026, 9, 1)
    peaks = {dt.date(hi.year, 6, 15 if hi.month == 6 else 1): shapes.get(cid, 0.5)
             for cid, _l, _lo, hi in pm.PATH_CRISES}
    peaks[dt.date(2020, 2, 3)] = peaks.pop(dt.date(2020, 6, 1))
    peaks[dt.date(2026, 7, 1)] = current
    rows = {start + dt.timedelta(days=i): 50.0
            for i in range((end - start).days + 1)}
    for p, pace in peaks.items():
        for off in range(-60, 61):
            d = p + dt.timedelta(days=off)
            drop = -off * 0.1 if off < 0 else off * pace
            if d in rows:
                rows[d] = 100.0 - drop
    rows[dt.date(2026, 7, 1)] = 100.5
    return pl.DataFrame({"date": list(rows), "close": list(rows.values())})


def test_path_match_order_follows_similarity():
    """The crisis whose path is nearest today's is listed first, and a
    change in today's path changes the leader."""
    from src.crises import path_match as pm
    shapes = {"m2000": 0.20, "m1973": 0.35}
    a = pm.path_match_block(_path_daily(shapes, 0.21))
    assert a["crises"][0]["id"] == "m2000"
    b = pm.path_match_block(_path_daily(shapes, 0.34))
    assert b["crises"][0]["id"] == "m1973"
    for block in (a, b):
        gaps = [c["gap_pp"] for c in block["crises"]]
        assert gaps == sorted(gaps) and len(gaps) == 15


def test_path_match_new_record_uses_run_up_only():
    """Just after a new record there is no fall to score yet."""
    from src.crises import path_match as pm
    daily = _path_daily({}, 0.2).filter(pl.col("date") <= dt.date(2026, 7, 5))
    m = pm.path_match_block(daily)
    assert m["current"]["peak_date"] == "2026-07-01"
    assert m["current"]["since_peak_scored"] is False
    for c in m["crises"]:
        assert c["gap_since_peak_pp"] is None
        assert c["gap_pp"] == c["gap_run_up_pp"]


def test_bundle_path_match():
    """Pins the vintage ranking and checks the page reads it."""
    m = _bundle()["path_match"]
    peaks = {c["id"]: c["peak_date"] for c in m["crises"]}
    assert peaks == {
        "m1929": "1929-09-16", "m1937": "1937-03-10", "m1946": "1946-05-29",
        "m1956": "1956-08-02", "m1961": "1961-12-12", "m1966": "1966-02-09",
        "m1968": "1968-11-29", "m1973": "1973-01-11", "m1980": "1980-11-28",
        "m1987": "1987-08-25", "m1990": "1990-07-16", "m2000": "2000-03-24",
        "m2007": "2007-10-09", "m2020": "2020-02-19", "m2022": "2022-01-03"}
    assert [c["id"] for c in m["crises"][:3]] == ["m2000", "m1973", "m1946"]
    assert m["current"]["peak_date"] == "2026-10-06"
    by = {c["id"]: c for c in m["crises"]}
    assert by["m2000"]["low_pct"] == -49.1
    assert by["m2000"]["low_date"] == "2002-10-09"
    assert by["m1929"]["run_up_months"] == 21
    for c in [*m["crises"], m["current"]]:
        p = c["path"]
        if "window" in p:
            d = _bundle()["representative"]["windows"][p["window"]]["daily"]
            p = {"months": d["months"], "pct": d["nominal"]}
        assert len(p["months"]) == len(p["pct"])
        assert p["pct"][p["months"].index(0.0)] == 0.0
        assert -36.01 <= p["months"][0] and p["months"][-1] <= 36.01
    app = (REPO / "docs" / "crises" / "app.js").read_text()
    assert "renderPathMatch(data)" in app
    assert ".sort(" not in app[app.index("function renderPathMatch"):
                               app.index("function capeRankSentence")], \
        "the builder sets the order; the page must not reorder it"
    assert 'id="path-match"' in (REPO / "docs" / "crises" / "index.html").read_text()


def test_live_path_match_recomputes():
    """The live ranking recomputes from the live daily archive."""
    from src.crises import path_match as pm
    live = json.loads(LIVE_BUNDLE.read_text()).get("path_match")
    if live is None:  # bundle built before this section existed
        return
    want = pm.path_match_block(bc.load_archive_daily(LIVE_ARCH))
    assert [(c["id"], c["gap_pp"]) for c in live["crises"]] == \
        [(c["id"], c["gap_pp"]) for c in want["crises"]]


def test_realized_vol_and_warning_rules():
    """Realized volatility on a made-up series, and the sign rules."""
    from src.crises import regime
    closes = [100.0 * (1.01 if i % 2 else 0.99) ** 0 for i in range(10)]
    assert regime._realized_vol(closes, 9, 5) == 0.0
    alt = [100.0]
    for i in range(30):
        alt.append(alt[-1] * (1.02 if i % 2 else 1 / 1.02))
    v = regime._realized_vol(alt, 30, 20)
    assert 30 < v < 33, v
    rules = {k: t for k, _l, _r, t in regime.WARNING_SIGNS}
    assert rules["cape"](30) and not rules["cape"](29.9)
    assert rules["curve_inverted_18m"](True) and not rules["curve_inverted_18m"](False)
    assert rules["sahm"](0.3) and not rules["sahm"](0.29)


def test_bundle_warnings():
    """Pins today's warning signs and their record on the vintage."""
    w = _bundle()["warnings"]
    by = {s["key"]: s for s in w["signs"]}
    assert len(by) == 9
    assert sorted(w["today"]["on"]) == ["cape", "vol_ratio"]
    c = by["curve_inverted_18m"]
    assert (c["when_on"]["k"], c["when_on"]["n"]) == (4, 6)
    assert (c["when_off"]["k"], c["when_off"]["n"]) == (7, 18)
    assert by["cape"]["today_value"] == 40.6
    assert (by["cape"]["when_on"]["k"], by["cape"]["when_on"]["n"]) == (3, 9)
    # the vintage has no FINRA file: the margin sign is untested there
    assert by["margin_yoy"]["today_on"] is None and by["margin_yoy"]["tested_falls"] == 0
    for s in w["signs"]:
        assert s["when_on"]["n"] + s["when_off"]["n"] == s["tested_falls"] <= 26
    assert "renderWarnings(data)" in (REPO / "docs" / "crises" / "app.js").read_text()



def test_backdrop_on_synthetic_series():
    """Policy stance, real rate and the fiscal year used for the
    deficit, on hand-built series."""
    import datetime as dt
    import polars as pl
    from src.crises import regime

    months = [dt.date(2005 + i // 12, 1 + i % 12, 1) for i in range(72)]
    monthly = pl.DataFrame({
        "date": months,
        "price_nominal": [100.0] * 72, "cape": [20.0] * 72,
        "pe_trailing": [15.0] * 72,
        "cpi": [100 * 1.03 ** (i / 12) for i in range(72)]})
    ff = [5.0 if m < dt.date(2008, 1, 1) else 1.0 for m in months]
    ff = [4.0 if m < dt.date(2006, 10, 1) else v for m, v in zip(months, ff)]
    macro = pl.DataFrame({
        "date": months,
        "fedfunds": ff, "tb3ms": [None] * 72,
        "unrate": [5.0 if m < dt.date(2008, 3, 1) else 7.0 for m in months],
        "usrec": [1 if dt.date(2008, 1, 1) <= m <= dt.date(2009, 6, 1) else 0 for m in months],
        "deficit_gdp": [{2006: -2.0, 2007: -1.0, 2008: -3.0}.get(m.year)
                        if m.month == 1 else None for m in months],
    })
    rep = {"episodes": [
        {"id": "a", "label": "A", "short": "2007", "peak_date": "2007-08-10", "status": "complete"},
        {"id": "b", "label": "B", "short": "2010", "peak_date": "2010-06-01", "status": "incomplete"},
    ]}
    out = regime.backdrop_block(rep, monthly, macro)
    a, b = out["rows"]
    assert a["rate_series"] == "fed_funds" and a["rate_at_peak"] == 5.0
    assert a["fed_before"] == "raising" and a["rate_change_year_before"] == 1.0
    assert a["fed_after"] == "cutting" and a["rate_change_after"] == -4.0
    assert a["cpi_yoy"] == 3.0 and a["real_rate"] == 2.0
    assert a["unrate_change_after"] == 2.0 and a["recession_within_12m"] is True
    # August 2007 is before fiscal 2007 ends (September): fiscal 2006
    assert a["deficit_year"] == 2006 and a["deficit_pct_gdp"] == 2.0
    assert a["deficit_change_next_year"] == -1.0
    assert b["current"] and b["fed_after"] == "steady" and b["recession_within_12m"] is None
    assert b["deficit_year"] == 2008 and b["deficit_change_next_year"] is None
    assert out["today"]["deficit_larger_before"] == {"k": 0, "n": 1}
    print("ok backdrop: stance, real rate and fiscal year")


def test_bundle_backdrop():
    """Pins the policy backdrop of the seven charted crises on the vintage."""
    bd = _bundle()["backdrop"]
    by = {r["short"]: r for r in bd["rows"]}
    assert list(by) == ["1929", "1973", "1987", "2000", "2007", "2020", "2026"]
    assert by["1929"]["rate_series"] is None and by["1929"]["deficit_pct_gdp"] == -0.7
    assert (by["2007"]["fed_after"], by["2007"]["rate_change_after"]) == ("cutting", -3.79)
    assert (by["2020"]["deficit_year"], by["2020"]["deficit_pct_gdp"]) == (2019, 4.6)
    assert by["2020"]["deficit_change_next_year"] == 10.1
    now = by["2026"]
    assert now["current"] and now["fed_before"] == "steady" and now["rate_at_peak"] == 3.88
    assert (now["cpi_yoy"], now["real_rate"]) == (3.7, 0.1)
    assert (now["deficit_year"], now["deficit_pct_gdp"]) == (2025, 5.8)
    assert bd["today"]["deficit_larger_before"] == {"k": 0, "n": 6}
    assert bd["today"]["real_rate_higher_before"] == {"k": 4, "n": 5}
    assert "renderBackdrop(data)" in (REPO / "docs" / "crises" / "app.js").read_text()

def test_bundle_data_edges_and_fetch_summary():
    """The page's dated caveats and its source-status line read these
    meta fields, computed at every build rather than typed in."""
    meta = _bundle()["meta"]
    assert meta["data_edges"] == {
        "price_last": "2026-11-01", "price_last_value": 7390.2,
        "cape_last": "2026-10-01", "pe_last": "2026-11-01",
        "cpi_last": "2026-10-01",
        "pe_estimated_months": ["2026-10-01", "2026-11-01"],
        "in_progress_month": "2026-12-01",
        "dividend_last": None}, meta["data_edges"]
    fs = meta["fetch_summary"]
    assert fs["live"] == [] and len(fs["failed"]) == 15, fs
    assert fs["context"] == "live"
    assert any(u.startswith("CAPE ends October 2026") for u in meta["unverified"])
    assert meta["unverified"][-1].startswith("December 2026 is excluded")
    page = (REPO / "docs" / "crises" / "index.html").read_text()
    for dated in ("7,390.20", "peak is 40.60", "(December 10)",
                  "current episode, October 2026"):
        assert dated not in page, f"page types in a dated figure: {dated!r}"
    for k in ("price", "cpi", "cape", "pe-est"):
        assert f'data-edge="{k}"' in page
    print("ok bundle: data edges and fetch summary drive the dated caveats")


# ----------------------------------------------------------------------
# live archive and bundle: invariants that hold on any day
# ----------------------------------------------------------------------


def test_live_daily_archive_invariants():
    """The live daily archive only grows: dates unique and sorted,
    closes positive, history from 1927-12-30, never ending before the
    vintage, and every close up to the vintage date unchanged."""
    daily = bc.load_archive_daily(LIVE_ARCH)
    dates = daily["date"].to_list()
    assert dates == sorted(dates) and len(set(dates)) == len(dates)
    assert daily["close"].min() > 0
    assert dates[0] == dt.date(1927, 12, 30)
    assert dates[-1] >= VINTAGE_DATE, dates[-1]
    old = dict(zip(*bc.load_archive_daily(ARCH).to_dict(
        as_series=False).values()))
    live = dict(zip(dates, daily["close"].to_list()))
    changed = [d for d, v in old.items()
               if d not in live or abs(live[d] - v) > 0.01]
    assert not changed, f"history before the vintage changed: {changed[:5]}"
    meta = json.loads((LIVE_ARCH / "_meta.json").read_text())
    assert meta["daily_as_of"] == str(dates[-1])
    assert meta["n_daily"] == daily.height
    assert meta["daily_range"] == ["1927-12-30", str(dates[-1])]
    monthly = bc.load_archive_monthly(LIVE_ARCH)
    assert meta["n_months"] == monthly.height
    pub = json.loads((REPO / "docs" / "data" / "crises" / "_meta.json")
                     .read_text())
    assert pub == meta, "published _meta must match data/crises/_meta.json"
    print(f"ok live archive: {daily.height} closes through {dates[-1]}")


def test_live_bundle_current_episode_consistent():
    """The live bundle's current-episode numbers recompute from the
    live daily archive, whatever the day: the latest close is the
    archive's last close, the peak is the highest close since the
    peak date, and the drawdown is latest / peak - 1."""
    data = json.loads(LIVE_BUNDLE.read_text())
    daily = bc.load_archive_daily(LIVE_ARCH)
    closes = dict(zip(daily["date"].to_list(), daily["close"].to_list()))
    last = max(closes)
    assert data["meta"]["daily_as_of"] == str(last)
    ctx = data["context"]
    assert ctx["daily_as_of"] == str(last)
    cur = ctx["current"]
    pd = dt.date.fromisoformat(cur["peak_date"])
    assert cur["latest_date"] == str(last)
    assert abs(cur["latest_close"] - closes[last]) < 0.01
    after = [v for d, v in closes.items() if d >= pd]
    assert abs(cur["peak_close"] - max(after)) < 0.01, \
        "no close after the peak may exceed it"
    assert abs(cur["drawdown_pct"]
               - round((closes[last] / cur["peak_close"] - 1) * 100, 1)) < 0.051
    low = min(after)
    assert abs(cur["low_close"] - low) < 0.01
    print(f"ok live bundle: current episode consistent through {last}")


if __name__ == "__main__":
    test_rule_finds_regained_and_unregained_and_misses_small()
    test_rule_current_episode_is_incomplete()
    test_rule_skips_peaks_inside_a_span()
    test_shiller_parser_drops_provisional_final_month()
    test_multpl_parser_drops_in_progress_month()
    test_bls_parser_keeps_never_published_null()
    test_asc_csv_and_yahoo_monthly_average()
    test_assemble_monthly_yahoo_fills_past_multpl()
    test_assemble_monthly_extensions_do_not_overwrite_shiller()
    test_measuringworth_parser_tolerates_preamble_lines()
    test_population_interpolation_holds_last_july_value_flat()
    test_annual_frame_starts_1790_despite_maddison_benchmarks()
    test_assemble_quarterly_drops_pop_only_trailing_quarters()
    test_bls_fetch_splits_one_call_per_series()
    test_macro_from_windows_round_trips()
    test_bundle_crisis_list()
    test_bundle_normalization_and_depths()
    test_bundle_peak_alignment_months_from_peak()
    test_bundle_meta_strings_match_builder()
    test_bundle_provenance_on_every_series()
    test_bundle_current_episode_incomplete_no_extrapolation()
    test_yahoo_full_history_starts_1927()
    test_bundle_daily_archive()
    test_bundle_representative_episodes()
    test_bundle_representative_windows()
    test_workflow_is_daily()
    test_bundle_gdp_panels_separate_with_1947_break()
    test_bundle_rule_misses_and_meta()
    test_archive_loader_casts_leading_empty_cape()
    test_archive_only_rebuild_reproduces_package()
    test_context_valuation_levels()
    test_context_depth_at_month_2()
    test_context_earnings()
    test_context_ai_aggregates()
    test_buildout_scale_values()
    test_buildout_scale_page()
    test_context_funding()
    test_context_macro()
    test_context_recovery_range()
    test_context_concentration()
    test_context_verdicts_and_markers()
    test_top_line_answer_rule()
    test_top_line_headline_rule_branches()
    test_marker_dashboard_values()
    test_top_line_page()
    test_what_changed_values()
    test_what_changed_rule_branches()
    test_what_changed_page()
    test_what_would_change_values()
    test_what_would_change_page()
    test_false_alarm_2022_values()
    test_false_alarm_2022_verdict_rule()
    test_false_alarm_2022_page()
    test_context_page()
    test_page_chart_zoom_and_order()
    test_page_pinch_zoom_and_phone_tables()
    test_page_episode_toggle()
    test_page_one_chart_per_quantity()
    test_page_static_rules()
    test_page_label_placement_rules()
    test_page_label_placement_mirror()
    test_bundle_data_edges_and_fetch_summary()
    test_realized_vol_and_warning_rules()
    test_bundle_warnings()
    test_backdrop_on_synthetic_series()
    test_bundle_backdrop()
    test_analog_distance_on_synthetic_states()
    test_bundle_analogs()
    test_sahm_gaps_and_logit()
    test_bundle_recession_split()
    test_macro_archive_fetch_and_keep_last_good()
    test_total_return_index_and_episode()
    test_vintage_without_dividends_has_null_total_return()
    test_base_rate_synthetic()
    test_bundle_base_rate()
    test_path_match_order_follows_similarity()
    test_path_match_new_record_uses_run_up_only()
    test_bundle_path_match()
    test_live_path_match_recomputes()
    test_live_daily_archive_invariants()
    test_live_bundle_current_episode_consistent()
    print("all crises tests passed")
