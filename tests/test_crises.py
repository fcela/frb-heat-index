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
schedule.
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

ARCH = REPO / "data" / "crises"


def _boom(url, timeout=60):
    raise RuntimeError("fixture: no network")


FAILING_TRANSPORTS = {k: _boom for k in (
    "shiller", "multpl_price", "multpl_cape", "asc_pe", "bls", "yahoo",
    "fred_unrate", "fred_fedfunds", "fred_gdpc1", "fred_usrec",
    "maddison", "measuringworth_gdp", "measuringworth_pop")}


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
    p = REPO / "docs" / "data" / "crises.json"
    assert p.exists(), "site bundle missing — run the build"
    return json.loads(p.read_text())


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
    assert meta["cadence"] == "Daily (08:00 UTC)"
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
    assert 'cron: "0 8 * * *"' in wf, "workflow must run daily at 08:00 UTC"
    assert "0 8 5 * *" not in wf, "monthly 5th-of-month schedule must be gone"
    assert "Daily comparing-crises update" in wf
    assert "daily ~08:00 UTC" in wf
    assert "workflow_dispatch" in wf
    print("ok workflow: daily 08:00 UTC with manual dispatch")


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
    pub = json.loads((REPO / "docs" / "data" / "crises" / "_meta.json")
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
                     "daily.csv", "crises.json"):
            shutil.copy(ARCH / name, root / "data" / "crises" / name)
        want = json.loads((ARCH / "crises.json").read_text())
        bc.build(transports=FAILING_TRANSPORTS, repo=root,
                 today=dt.date(2026, 12, 9))
        got = json.loads(
            (root / "data" / "crises" / "crises.json").read_text())
        assert got["crises"] == want["crises"], "crisis list drifted"
        assert got["windows"] == want["windows"], "windows drifted"
        assert got["representative"] == want["representative"], \
            "representative section drifted"
        assert got["gdp_episodes"]["episodes"] == \
            want["gdp_episodes"]["episodes"]
        assert got["gdp_episodes"]["windows"] == \
            want["gdp_episodes"]["windows"]
        assert got["gdp_historical"]["episodes"] == \
            want["gdp_historical"]["episodes"]
        assert got["gdp_historical"]["windows"] == \
            want["gdp_historical"]["windows"]
        for name in ("monthly.csv", "quarterly.csv", "annual_gdp.csv",
                     "daily.csv"):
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
        assert got["crises"] == want["crises"], "crisis list drifted"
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
                   "refreshed daily (08:00 UTC)",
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
    assert "ticks: MONTH_TICKS" in app, \
        "x ticks must be the stated -36..+36 months"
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
        (REPO / "docs" / "data" / "crises.json").read_text())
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
    test_page_one_chart_per_quantity()
    test_page_static_rules()
    test_page_label_placement_rules()
    test_page_label_placement_mirror()
    print("all crises tests passed")
