"""Comparing Crises: monthly refresh of the market-crisis dataset.

Fetches every live source (Shiller's ``ie_data.xls``, the multpl
by-month tables, the arestockscheap republication of the multpl
Shiller series, Yahoo Finance daily closes, the BLS public API for
NSA CPI and unemployment, FRED fredgraph CSVs for GDPC1, FEDFUNDS,
UNRATE and USREC, the Maddison Project Database 2023, and the
MeasuringWorth GDP/population exports — all free, no key), archives
the monthly/quarterly/annual series under ``data/crises/``,
recomputes the crisis list from the monthly price series by the
stated rule, builds the normalized windows, and writes:

  data/crises/monthly.csv      (1871-01 to latest complete month)
  data/crises/quarterly.csv    (1947-Q1 to latest quarter)
  data/crises/annual_gdp.csv   (1790 to latest year)
  data/crises/crises.json      (archive: crises, windows, GDP panels)
  data/crises/_meta.json       (per-series provenance + fetch statuses)
  data/crises/EVIDENCE.md      (audit trail, committed once, not rewritten)
  docs/data/crises.json        (site bundle)
  docs/data/crises/_meta.json  (verbatim copy of data/crises/_meta.json)

Failure policy (the pulse/momentum policy): a source that fails
marks its entry ``error`` in the meta and keeps its last archived
data — the run never fails and never fabricates. The crisis list is
recomputed from the archived series when a fetch fails, so a failed
fetch leaves the page reading the last good history, with the error
visible in the meta.

The crisis rule (stated on the page, precisely): a local peak of the
monthly-average S&P 500 price (maximum over ±6 months) followed by a
fall of at least 20% before the price regains the peak; peaks inside
an already-recorded peak-to-trough span are skipped; peaks after the
trough start a new episode even before the old peak is regained. The
current episode (peak October 2026) is the latest high to date,
labelled incomplete — never a confirmed peak, never extrapolated.

Refresh cadence is daily (08:00 UTC, crises.yml); the daily Yahoo
closes refresh the current episode and its latest-value callout on
every run, while the slower monthly/quarterly/annual series simply
do not change on most runs. The underlying series are monthly,
quarterly, and annual, so a daily refresh keeps the current line
current without chasing daily noise in the slow series.

Run: python3 -m src.crises.build_crises
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.momentum.yahoo import fetch_daily_closes_full  # noqa: E402
from src.pulse.fred import fetch_fred_csv  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DATA_DIR = REPO / "data" / "crises"
SITE_JSON = REPO / "docs" / "data" / "crises.json"
SITE_META = REPO / "docs" / "data" / "crises" / "_meta.json"

SHILLER_URL = "http://www.econ.yale.edu/~shiller/data/ie_data.xls"
MULTPL_PRICE_URL = "https://www.multpl.com/s-p-500-historical-prices/table/by-month"
MULTPL_CAPE_URL = "https://www.multpl.com/shiller-pe/table/by-month"
ASC_PE_URL = "https://arestockscheap.com/api/metrics/us-pe-ratio.csv"
ASC_CAPE_URL = "https://arestockscheap.com/api/metrics/us-cape.csv"
BLS_URL = ("https://api.bls.gov/publicAPI/v2/timeseries/data/"
           "{ids}?startyear={start}&endyear={end}")
MADDISON_URL = "https://dataverse.nl/api/access/datafile/421302"
MW_URL = ("https://www.measuringworth.com/datasets/usgdp/export.php"
          "?year_source=1790&year_result={year}&use[]={kind}")
MW_REALGDP = "REALGDP"
MW_POPULATION = "POPULATION"

# The Shiller file is frozen at 2023-09 (provisional by its own
# footnote) — the package uses it through 2023-08, and Shiller's
# earnings (E) end 2023-06. These cutoffs are properties of the frozen
# file, verified against the staged copy; the multpl extension covers
# everything after. If Shiller ever resumes publishing, the builder
# takes the file through its last complete month instead (see
# parse_shiller_bytes): the constants below only bound the archive
# fallback when the fetch fails.
SHILLER_LAST_PRICE_MONTH = dt.date(2023, 8, 1)
SHILLER_LAST_EARNINGS_MONTH = dt.date(2023, 6, 1)
# Annual frame start: MeasuringWorth coverage (and the package's
# annual_gdp.csv) starts in 1790; Maddison's file carries benchmark
# years back to year 1, which are not part of this section's frame.
ANNUAL_START_YEAR = 1790
# GDPC1 vintage rule (verified on the 2026-12-09 build): the vendored
# 2026-08-03 snapshot and the live FRED series agree exactly through
# 2020, then diverge (2021-Q1 +0.116%, 2026-Q2 +0.566%). The archive
# holds vendored values through 2020 and live values from 2021-Q1;
# a refresh keeps the archive for 2020 and earlier and takes the live
# series from 2021-Q1.
GDPC1_LIVE_FROM = dt.date(2021, 1, 1)

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
_ET = ZoneInfo("America/New_York")

# One-line contexts, verified facts only (same texts as the data
# package's build script; the page renders them in the crisis table).
CONTEXTS = {
    "1872-05": "Peak before the Panic of 1873; the Long Depression that followed kept prices below the 1872 peak until 1880.",
    "1881-06": "Peak before the Depression of 1882-85; prices did not regain the 1881 peak until 1900, spanning the Panics of 1893 and 1896.",
    "1902-09": "Peak before the 'Rich Man's Panic' of 1902-03.",
    "1906-09": "Peak before the Panic of 1907.",
    "1909-12": "Peak before the 1913-14 recession and the post-World War I slump; prices did not regain the 1909 peak until 1925.",
    "1929-09": "1929 crash; Great Depression.",
    "1932-09": "Brief 1932 rally high inside the Great Depression; fell back within months.",
    "1934-02": "1934 rally high inside the Great Depression; fell back within a year.",
    "1937-02": "Peak before the Recession of 1937-38; prices did not regain the 1937 peak until 1946.",
    "1946-05": "Post-war peak; 1948-49 recession followed.",
    "1961-12": "Peak before the 1962 'Kennedy slide'.",
    "1968-12": "Peak before the 1969-70 recession.",
    "1973-01": "Peak before the 1973-75 recession; oil shock and stagflation.",
    "1987-08": "Peak before Black Monday, October 1987.",
    "2000-08": "Peak of the dot-com bubble; 2001 recession followed.",
    "2007-10": "Peak before the Great Financial Crisis; 2007-09 recession.",
    "2021-12": "Peak before the 2022 decline; Federal Reserve tightening cycle.",
    "2026-10": "Latest high to date; not a confirmed peak.",
}

HIST_CONTEXTS = {
    "1857-06": "Panic of 1857.",
    "1860-10": "Recession of 1860-61.",
    "1865-04": "Post-Civil War recession, 1865-67.",
    "1869-06": "Recession of 1869-70.",
    "1873-10": "Panic of 1873; Long Depression.",
    "1882-03": "Depression of 1882-85.",
    "1887-03": "Recession of 1887-88.",
    "1890-07": "Recession of 1890-91 (Baring crisis).",
    "1893-01": "Panic of 1893.",
    "1895-12": "Recession of 1895-97 (Panic of 1896).",
    "1899-06": "Recession of 1899-1900.",
    "1902-09": "Recession of 1902-04 ('Rich Man's Panic').",
    "1907-05": "Panic of 1907.",
    "1910-01": "Recession of 1910-12.",
    "1913-01": "Recession of 1913-14.",
    "1918-08": "Recession of 1918-19 (post-World War I).",
    "1920-01": "Depression of 1920-21.",
    "1923-05": "Recession of 1923-24.",
    "1926-10": "Recession of 1926-27.",
    "1929-08": "Great Depression.",
    "1937-05": "Recession of 1937-38.",
    "1945-02": "Recession of 1945 (post-war demobilization); peak and trough fall in the same calendar year, so annual data cannot resolve it.",
}

# NBER peaks after 1947 that the USREC derivation must reproduce
# (cross-checked against the published NBER list; a USREC fetch that
# loses one fails validation and the builder keeps the archived
# episodes instead of shipping a wrong list).
EXPECTED_POST1947_PEAKS = [
    "1948-11", "1953-07", "1957-08", "1960-04", "1969-12", "1973-11",
    "1980-01", "1981-07", "1990-07", "2001-03", "2007-12", "2020-02",
]

# Episodes the rule misses, with their monthly-average peak-to-trough
# falls (verified in the data package; the page states them in the
# "What the rule misses" note and does NOT plot them as crises).
RULE_MISSES = [
    {"label": "2020 (COVID)", "monthly_avg_fall_pct": -17.7,
     "note": "Feb 2020 monthly average ≈ 3,137 vs Mar 2020 ≈ 2,583; the −34% daily peak-to-trough fall is invisible to a monthly-average rule."},
    {"label": "1990", "monthly_avg_fall_pct": -14.0,
     "note": "About −14% on monthly averages (intraday peak-to-trough was −19.9%)."},
    {"label": "1980–82", "monthly_avg_fall_pct": -14.0,
     "note": "About −14% on monthly averages (daily closes fell ~−27% peak-to-trough, but monthly averaging smooths it below the line)."},
    {"label": "1966", "monthly_avg_fall_pct": -16.0,
     "note": "Monthly-average peak-to-trough was about −16%, below the 20% line."},
]

UNVERIFIED = [
    "The multpl trailing-P/E table was never directly fetched (one failed fetch, not repeated); its definition and values rest on the arestockscheap republication of the multpl-collected series, cross-validated against Shiller-computed P/E through 2023-06 (n=1,830, mean abs diff 0.0026, corr 1.0000).",
    "Multpl had not published a complete November 2026 CAPE in fetchable form at build time; November 2026 CAPE is null.",
    "NBER dates come from FRED USREC (which republishes the NBER dates) cross-checked against the published recession list, not from nber.org directly (site down on the build date); the USREC-derived list matches the published list exactly (34 episodes, zero disagreements).",
    "Real GDP per capita is computed, not the FRED series A939RC1Q052SBEA (its fredgraph CSV 404s); no direct validation against the FRED series was possible.",
    "December 2026 is excluded everywhere (in-progress month).",
]

# ----------------------------------------------------------------------
# Representative episodes: the seven crises the charts plot.
#
# The eighteen-crisis table and bundle stay complete; the charts
# narrow to these seven for readability. The canon is the known
# crises: 1929 (deepest fall), 1973-74 (stagflation, slow grind),
# 1987 (fastest crash of the pre-2020 era), 2000 (dot-com), 2007-09
# (financial crisis), 2020 (COVID — the fastest crash and recovery
# of all, trough 1.1 months after the peak, peak regained in 6
# months), and the current 2026 episode (the live one to watch).
# 2022 was considered and left out: its fall (-25.4% daily) is the
# shallowest of the set and its slow-grind shape duplicates 1973-74,
# so it adds no comparison the other seven do not already give.
#
# Peaks are determined from the data at build time, never from
# memory or the old table:
# - Market charts: the daily closing peak — the maximum Yahoo ^GSPC
#   daily close inside the episode's search window (a calendar window
#   spanning the run-up; the peak is the argmax, not a chosen date).
#   The current episode is the maximum daily close to date.
# - Monthly series (real price, CAPE, trailing P/E): each series'
#   own peak month — its maximum over the 12 months ending at the
#   daily-peak month (the run-up; a maximum taken after the crash
#   would be the recovery, not the peak).
# - GDP: the NBER peak quarter where the episode has an NBER
#   recession whose peak month falls within 12 months of the daily
#   peak month; otherwise the quarter containing the market peak
#   (1987 and the current episode had no recession). The market peak
#   and the business-cycle peak are not the same date: 2000 peaked
#   in the market in March 2000 and in the business cycle in March
#   2001, so its GDP chart is centred a year after its price chart.
# ----------------------------------------------------------------------

REP_EPISODES = [
    {"id": "r1929", "label": "1929", "short": "1929",
     "search": (dt.date(1928, 1, 1), dt.date(1929, 12, 31)),
     "why": "Deepest fall in the record (-86% on daily closes); the Great Depression.",
     "context": "1929 crash; Great Depression."},
    {"id": "r1973", "label": "1973–74", "short": "1973",
     "search": (dt.date(1972, 1, 1), dt.date(1973, 12, 31)),
     "why": "Stagflation: the slow grind — 21 months to the trough, seven years to regain the peak.",
     "context": "Peak before the 1973-75 recession; oil shock and stagflation."},
    {"id": "r1987", "label": "1987", "short": "1987",
     "search": (dt.date(1986, 1, 1), dt.date(1987, 12, 31)),
     "why": "Fastest crash of the pre-2020 era (Black Monday) with no recession behind it — the market fell on its own.",
     "context": "Peak before Black Monday, October 1987."},
    {"id": "r2000", "label": "Dot-com", "short": "2000",
     "search": (dt.date(1999, 1, 1), dt.date(2000, 12, 31)),
     "why": "Dot-com bubble; the most expensive market ever by CAPE (44.2 at its peak month).",
     "context": "Peak of the dot-com bubble; 2001 recession followed."},
    {"id": "r2007", "label": "Financial crisis", "short": "2007",
     "search": (dt.date(2006, 1, 1), dt.date(2007, 12, 31)),
     "why": "Great Financial Crisis; the deepest fall since 1929 on daily closes (-56.8%).",
     "context": "Peak before the Great Financial Crisis; 2007-09 recession."},
    {"id": "r2020", "label": "COVID", "short": "2020",
     "search": (dt.date(2019, 6, 1), dt.date(2020, 3, 31)),
     "why": "Fastest crash and fastest recovery of all: trough 1.1 months after the peak, peak regained in 6 months. It misses the 20% rule on monthly averages (-17.7%) and is plotted here from daily closes.",
     "context": "COVID crash; the 2020 recession (February–April 2020)."},
    {"id": "r2026", "label": "Current (2026)", "short": "2026",
     "search": None,  # the maximum daily close to date
     "why": "The live episode to watch: the only one still in progress, with no trough and no recovery yet. If the AI buildout unwinds, this is the line that will show it.",
     "context": "Latest high to date; not a confirmed peak."},
]

REP_EXCLUDED_2022 = (
    "2022 was considered and left out: its daily peak-to-trough fall "
    "(-25.4%) is the shallowest of the set and its slow-grind shape "
    "duplicates 1973-74, so it adds no comparison the other seven do "
    "not already give. Its peak (January 3, 2022, 4,796.56) and trough "
    "(October 12, 2022, 3,577.03) were still computed from the daily "
    "closes; it stays in the eighteen-crisis table as the December "
    "2021 monthly-average peak.")

# Mean month length in days, for mapping daily closes to fractional
# months from peak on the daily chart.
MEAN_MONTH_DAYS = 30.4375

# Daily closes are archived (data/crises/daily.csv) so a failed Yahoo
# fetch keeps the last good daily history and the current episode's
# latest value still refreshes from the archive. The archive starts
# at Yahoo's first ^GSPC trade date, 1927-12-30.
DAILY_START = dt.date(1927, 12, 30)

BREAK_1947 = (
    "Two panels, not a splice. The BEA quarterly panel (chained 2017 "
    "dollars, 1947+) and the Maddison annual panel (2011 international "
    "dollars, pre-1947) differ in units, method, and frequency; the "
    "1947 join is a visible break, not a splice. Pre-1947 numbers are "
    "historical estimates, not BEA national accounts."
)

# Kept as a module constant (not inline in build()) so the committed
# bundle's copy of this string can be tested against the builder.
HIST_RULE = (
    "Same NBER-recession episodes as gdp_episodes, but for peaks "
    "before 1947, using annual GDP per capita. Windows are -120/+120 "
    "months around the peak year (annual observations, 12 months "
    "apart). This is a SEPARATE panel from the BEA quarterly panel: "
    "the pre-1947 numbers are historical estimates, not BEA national "
    "accounts, and the 1947 join is a visible break, not a splice."
)


def d1(y, m):
    return dt.date(y, m, 1)


def _last_complete_month(today=None):
    """First day of the latest complete calendar month (New York date)."""
    today = today or dt.datetime.now(_ET).date()
    first = today.replace(day=1)
    return (first - dt.timedelta(days=1)).replace(day=1)


def _strict_json(obj) -> str:
    return json.dumps(obj, allow_nan=False)


def _round(obj, nd=4):
    if isinstance(obj, float):
        return round(obj, nd)
    if isinstance(obj, dict):
        return {k: _round(v, nd) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_round(v, nd) for v in obj]
    return obj


# ----------------------------------------------------------------------
# transport
# ----------------------------------------------------------------------


def _curl(url: str, timeout: int = 60) -> bytes:
    """Fetch url with curl. Follows redirects (-L) and fails on HTTP
    error statuses (-f): without both, a 301 to a moved file (or an
    error page) is silently returned as the body and parsed as data.
    A browser user-agent: several of these hosts serve empty replies
    to bare curl."""
    r = subprocess.run(
        ["curl", "-sS", "-L", "-f", "--max-time", str(timeout),
         "-A", _UA, url],
        capture_output=True,
    )
    if r.returncode != 0 or not r.stdout:
        detail = r.stderr.decode(errors="replace").strip()[:200]
        raise RuntimeError(f"fetch failed for {url}: curl rc={r.returncode}"
                           + (f": {detail}" if detail else ""))
    return r.stdout


def _text_transport(url: str, timeout: int = 60) -> str:
    """_curl as a text transport (for the FRED CSV parser, which takes
    text)."""
    return _curl(url, timeout=timeout).decode(errors="replace")


# ----------------------------------------------------------------------
# parsers (pure functions over fetched bytes/text — unit-tested on
# fixtures, no live calls)
# ----------------------------------------------------------------------


def parse_shiller_bytes(raw: bytes) -> pl.DataFrame:
    """Shiller ``ie_data.xls`` -> date/P/D/E/CPI/CAPE frame.

    The Data sheet carries a 7-row preamble; row 8 is the header
    (Date, P, D, E, CPI, ..., CAPE in column 12) and data follows,
    ending with a footnote row whose Date cell is empty. The file's
    final data month is provisional by its own footnote ("Sept price
    is Sept 1st close", "Aug/Sept CPI estimated"), so it is dropped:
    the multpl extension covers the tail, and the overlap between the
    two series is verified on the shared months. Calamine (via
    polars read_excel) reads the legacy .xls format.
    """
    suffix = ".xlsx" if raw[:4] == b"PK\x03\x04" else ".xls"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(raw)
        tmp = f.name
    try:
        df = pl.read_excel(tmp, sheet_name="Data", has_header=False,
                           read_options={"skip_rows": 7})
    finally:
        Path(tmp).unlink(missing_ok=True)
    if df.height < 2:
        raise RuntimeError("Shiller file: no data rows")
    cols = df.columns
    df = df.select([
        pl.col(cols[0]).alias("date_raw"),
        pl.col(cols[1]).alias("P"),
        pl.col(cols[2]).alias("D"),
        pl.col(cols[3]).alias("E"),
        pl.col(cols[4]).alias("CPI"),
        pl.col(cols[12]).alias("CAPE"),
    ])
    # Header row (row 0 after the skip) is strings; data rows are
    # numeric Date values like 1871.01. Keep only numeric dates.
    df = df.with_columns(
        pl.col("date_raw").cast(pl.Float64, strict=False).alias("date_num"),
        pl.col("P").cast(pl.Float64, strict=False),
        pl.col("D").cast(pl.Float64, strict=False),
        pl.col("E").cast(pl.Float64, strict=False),
        pl.col("CPI").cast(pl.Float64, strict=False),
        pl.col("CAPE").cast(pl.Float64, strict=False),
    ).filter(pl.col("date_num").is_not_null()).sort("date_num")
    if df.height == 0:
        raise RuntimeError("Shiller file: no numeric Date rows")
    df = df.with_columns(
        pl.col("date_num").cast(pl.Int64).alias("year"),
        ((pl.col("date_num") - pl.col("date_num").cast(pl.Int64)) * 100)
        .round().cast(pl.Int64).alias("month"),
    ).with_columns(
        pl.date(pl.col("year"), pl.col("month"), 1).alias("date")
    ).select(["date", "P", "D", "E", "CPI", "CAPE"])
    # Drop the provisional final month (the file's own footnote).
    df = df.head(df.height - 1)
    return df


_MONTHS = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
_DATE_RE = re.compile(
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+"
    r"(\d{1,2}),\s+(\d{4})")
_NUM_RE = re.compile(r"-?[\d,]+\.\d+|-?[\d,]+")


def _parse_multpl_rows(text: str):
    """(date, value) pairs out of a multpl by-month table, in either
    of the two shapes the table is served in: HTML table rows
    (``<td>Oct 1, 2026</td><td>7,726.69</td>``) or plain-text lines
    (``Oct 1, 2026 7,726.69``). Rows without a parseable date or
    value are skipped; a value of ``-`` (not published) is skipped.
    """
    out = []
    # HTML rows first: each <tr>...</tr> is one candidate row.
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S | re.I):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in cells]
        if len(cells) < 2:
            continue
        m = _DATE_RE.search(cells[0])
        if not m:
            continue
        val = cells[1].replace(",", "").strip()
        if val in ("", "-"):
            continue
        try:
            out.append((d1(int(m.group(3)), _MONTHS[m.group(1)[:3]]),
                        float(val)))
        except ValueError:
            continue
    if out:
        return out
    # Plain-text lines: "Oct 1, 2026 7,726.69".
    for line in text.splitlines():
        m = _DATE_RE.search(line)
        if not m:
            continue
        rest = line[m.end():]
        nums = _NUM_RE.findall(rest.replace(",", ""))
        if not nums:
            continue
        try:
            out.append((d1(int(m.group(3)), _MONTHS[m.group(1)[:3]]),
                        float(nums[0])))
        except ValueError:
            continue
    return out


def parse_multpl_table(text: str, last_complete: dt.date) -> pl.DataFrame:
    """multpl by-month table -> date/value frame, complete months only.

    The table's row for the current month is a partial-month average
    (on the November 2026 crawl it was the mean of Nov 2–4 closes
    only), so every row dated in or after the current month is
    dropped. Returns columns date (pl.Date), value (pl.Float64).
    """
    rows = _parse_multpl_rows(text)
    if not rows:
        raise RuntimeError("multpl table: no (date, value) rows parsed")
    df = pl.DataFrame(rows, schema=["date", "value"],
                      orient="row").unique("date", keep="last").sort("date")
    # Keep months up to and including the latest complete month.
    last_day = (last_complete.replace(day=1) + dt.timedelta(days=32))
    last_day = (last_day.replace(day=1) - dt.timedelta(days=1))
    df = df.filter(pl.col("date") <= last_day)
    if df.height == 0:
        raise RuntimeError("multpl table: no complete months parsed")
    return df


def parse_asc_csv(text: str) -> pl.DataFrame:
    """arestockscheap ``us-pe-ratio.csv`` / ``us-cape.csv`` (date,value
    CSV, monthly) -> date/value frame. The latest (in-progress) month
    is dropped by the caller via the complete-month filter in
    parse_multpl_table's style; here the caller filters instead."""
    df = pl.read_csv(io.StringIO(text))
    if "date" not in df.columns or "value" not in df.columns:
        raise RuntimeError("arestockscheap CSV: expected date,value columns")
    return (df.with_columns(pl.col("date").str.to_date())
            .with_columns(pl.col("value").cast(pl.Float64, strict=False))
            .filter(pl.col("value").is_not_null())
            .sort("date"))


def parse_bls_json(raw) -> dict[str, pl.DataFrame]:
    """BLS public API v2 payload -> {series_id: date/value frame}.

    Values of "-" mean not published (Oct 2025 CPI during the
    shutdown; Oct 2025 unemployment) and become nulls — never
    interpolated. Raises on a BLS error payload.
    """
    d = json.loads(raw) if isinstance(raw, (bytes, str)) else raw
    if d.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError(
            f"BLS API error: {str(d.get('message'))[:200]}")
    out = {}
    for s in d["Results"]["series"]:
        rows = []
        for x in s["data"]:
            if not str(x["period"]).startswith("M"):
                continue
            v = None if x["value"] == "-" else float(x["value"])
            rows.append((d1(int(x["year"]), int(x["period"][1:])), v))
        out[s["seriesID"]] = pl.DataFrame(
            rows, schema=["date", "value"], orient="row").sort("date")
    return out


def monthly_average_from_daily(daily: pl.DataFrame,
                               last_complete: dt.date) -> pl.DataFrame:
    """Daily closes (date/value) -> monthly averages for complete
    months only. The daily frame already drops today's partial bar
    (the Yahoo fetcher's contract); months after the latest complete
    month are dropped here as well."""
    if daily.height == 0:
        raise RuntimeError("no daily closes to average")
    m = (daily.with_columns(pl.col("date").dt.strftime("%Y-%m").alias("ym"))
         .group_by("ym").agg(pl.col("value").mean().alias("value"))
         .with_columns(pl.col("ym").str.to_date("%Y-%m").alias("date"))
         .select(["date", "value"]).sort("date"))
    last_day = (last_complete.replace(day=1) + dt.timedelta(days=32))
    last_day = last_day.replace(day=1) - dt.timedelta(days=1)
    return m.filter(pl.col("date") <= last_day)


def parse_maddison_bytes(raw: bytes) -> pl.DataFrame:
    """Maddison Project Database 2023 xlsx (sheet "Full data") ->
    USA year/gdppc/pop frame. Population is in thousands in the
    file; converted to persons here."""
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        f.write(raw)
        tmp = f.name
    try:
        df = pl.read_excel(tmp, sheet_name="Full data")
    finally:
        Path(tmp).unlink(missing_ok=True)
    df = (df.filter(pl.col("countrycode") == "USA")
          .select([pl.col("year").cast(pl.Int64).alias("year"),
                   pl.col("gdppc").cast(pl.Float64).alias("gdppc"),
                   (pl.col("pop").cast(pl.Float64) * 1000).alias("pop")])
          .sort("year"))
    if df.height == 0:
        raise RuntimeError("Maddison file: no USA rows")
    return df


def parse_measuringworth_csv(text: str, value_col: str) -> pl.DataFrame:
    """MeasuringWorth export CSV -> year/value frame. Commas inside
    values are stripped before casting. The export prepends one or
    two preamble lines (a "Current data is only available till ..."
    note when the requested end year exceeds availability, then a
    citation line), so the header row is found by searching for the
    line whose first field is Year rather than assuming a fixed
    skip: requesting year_result=2026 added the note line and a
    fixed skip_rows=1 read the citation as the header. Trailing site
    footnotes (if any) are dropped by truncate_ragged_lines; data
    rows are validated by the year filter below."""
    lines = text.splitlines()
    hdr = next(
        (i for i, ln in enumerate(lines)
         if ln.split(",")[0].strip().strip('"') == "Year"),
        None)
    if hdr is None:
        raise RuntimeError(
            "MeasuringWorth CSV: no Year header row found")
    df = pl.read_csv(io.StringIO("\n".join(lines[hdr:])),
                     truncate_ragged_lines=True)
    if "Year" not in df.columns or value_col not in df.columns:
        raise RuntimeError(
            f"MeasuringWorth CSV: expected Year,{value_col} columns")
    return (df.select([
        pl.col("Year").cast(pl.Int64, strict=False).alias("year"),
        pl.col(value_col).str.replace_all(",", "")
        .cast(pl.Float64, strict=False).alias("value"),
    ]).filter(pl.col("year").is_not_null()).sort("year"))


# ----------------------------------------------------------------------
# fetchers (each takes an injectable transport; default is _curl)
# ----------------------------------------------------------------------


def fetch_shiller(transport=None) -> pl.DataFrame:
    raw = (transport or _curl)(SHILLER_URL, timeout=120)
    return parse_shiller_bytes(raw)


def fetch_multpl_price(transport=None, last_complete=None) -> pl.DataFrame:
    raw = (transport or _curl)(MULTPL_PRICE_URL, timeout=60)
    text = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
    return parse_multpl_table(
        text, last_complete or _last_complete_month())


def fetch_multpl_cape(transport=None, last_complete=None) -> pl.DataFrame:
    raw = (transport or _curl)(MULTPL_CAPE_URL, timeout=60)
    text = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
    return parse_multpl_table(
        text, last_complete or _last_complete_month())


def fetch_asc_pe(transport=None) -> pl.DataFrame:
    raw = (transport or _curl)(ASC_PE_URL, timeout=60)
    text = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
    return parse_asc_csv(text)


def fetch_bls(series_ids, start_year: int, end_year: int,
             transport=None) -> dict[str, pl.DataFrame]:
    """BLS API v2, no key, max 10 years per query. One request per
    series: the combined two-series query 503s from this environment
    while the same series requested alone succeed (verified
    2026-12-09: CUUR0000SA0 alone 200, both series together 503 for
    both a 2-year and a 10-year span), so the two calls are issued
    separately and merged. The API throttles after bursts, so the
    run issues at most these two decade queries; any failure raises
    and the whole BLS fetch keeps last-good data."""
    out = {}
    for sid in series_ids:
        url = BLS_URL.format(ids=sid, start=start_year, end=end_year)
        raw = (transport or _curl)(url, timeout=60)
        out.update(parse_bls_json(raw))
    return out


def fetch_fred_series(fred_id: str, transport=None) -> pl.DataFrame:
    """FRED fredgraph CSV via the pulse parser (injectable transport
    so tests run against fixtures; the default transport is the
    redirect-following browser-UA curl, not the pulse module's bare
    curl)."""
    if transport is None:
        text_transport = _text_transport
    else:
        def text_transport(url, timeout=60):
            raw = transport(url, timeout=timeout)
            return raw.decode(errors="replace") if isinstance(raw, bytes) else raw
    return fetch_fred_csv(fred_id, transport=text_transport)


def fetch_yahoo_daily(transport=None) -> pl.DataFrame:
    """Full-history daily closes (back to 1927-12-30): the
    representative episodes need the 1929 daily peak, which the
    epoch-start long-history route silently drops (it starts at
    1970-01-01)."""
    return fetch_daily_closes_full("^GSPC", transport=transport)


def fetch_maddison(transport=None) -> pl.DataFrame:
    raw = (transport or _curl)(MADDISON_URL, timeout=120)
    return parse_maddison_bytes(raw)


def fetch_measuringworth(kind: str, year: int,
                         transport=None) -> pl.DataFrame:
    url = MW_URL.format(year=year, kind=kind)
    raw = (transport or _curl)(url, timeout=60)
    text = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
    col = ("Real GDP (millions of 2017 dollars)" if kind == MW_REALGDP
           else "Population")
    return parse_measuringworth_csv(text, col)


# ----------------------------------------------------------------------
# assembly (archive-first: the archive is the base; Shiller overwrites
# its own range, and each extension source applies only after the last
# month Shiller provides for that field — see assemble_monthly.
# A failed fetch leaves the archived values in place)
# ----------------------------------------------------------------------


def _rows_from_frame(df, cols):
    """{date: {col: value}} for the given columns (nulls skipped, so
    an upsert never wipes an archived value with a null)."""
    rows = {}
    if df is None or df.height == 0:
        return rows
    for r in df.iter_rows(named=True):
        d = r["date"]
        row = rows.setdefault(d, {})
        for c in cols:
            v = r.get(c)
            if v is not None:
                row[c] = v
    return rows


def _frame_from_rows(rows, cols, date_col="date"):
    if not rows:
        return pl.DataFrame({date_col: [], **{c: [] for c in cols}})
    dates = sorted(rows)
    data = {date_col: dates}
    for c in cols:
        data[c] = [rows[d].get(c) for d in dates]
    return pl.DataFrame(data)


MONTHLY_COLS = ["price_nominal", "cape", "pe_trailing", "cpi",
                "price_real", "pe_estimated", "cape_estimated"]


def load_archive_monthly(data_dir: Path):
    p = data_dir / "monthly.csv"
    if not p.exists():
        return None
    # Explicit casts: read_csv infers from the first 100 rows, and
    # the cape column is empty for the first 121 months (CAPE starts
    # 1881-01), so it would otherwise come back as String — which
    # then breaks the mixed float/string row assembly once a live
    # fetch overwrites some cape values with floats.
    return pl.read_csv(p).with_columns(
        pl.col("date").str.to_date(),
        pl.col("price_nominal").cast(pl.Float64, strict=False),
        pl.col("cape").cast(pl.Float64, strict=False),
        pl.col("pe_trailing").cast(pl.Float64, strict=False),
        pl.col("cpi").cast(pl.Float64, strict=False),
        pl.col("price_real").cast(pl.Float64, strict=False),
        pl.col("pe_estimated").cast(pl.Int64),
        pl.col("cape_estimated").cast(pl.Int64),
    ).sort("date")


def load_archive_quarterly(data_dir: Path):
    p = data_dir / "quarterly.csv"
    if not p.exists():
        return None
    return pl.read_csv(p).with_columns(
        pl.col("date").str.to_date(),
        pl.col("gdpc1").cast(pl.Float64, strict=False),
        pl.col("pop").cast(pl.Float64, strict=False),
        pl.col("pop_estimated").cast(pl.Boolean, strict=False),
        pl.col("gdpc1_pc").cast(pl.Float64, strict=False),
    ).sort("date")


def load_archive_annual(data_dir: Path):
    p = data_dir / "annual_gdp.csv"
    if not p.exists():
        return None
    return pl.read_csv(p).with_columns(
        pl.col("year").cast(pl.Int64, strict=False),
        pl.col("gdppc_maddison").cast(pl.Float64, strict=False),
        pl.col("pop_maddison").cast(pl.Float64, strict=False),
        pl.col("mw_real_gdp").cast(pl.Float64, strict=False),
        pl.col("mw_pop").cast(pl.Float64, strict=False),
        pl.col("mw_gdp_pc").cast(pl.Float64, strict=False),
    ).sort("year")


def load_archive_bundle(data_dir: Path):
    p = data_dir / "crises.json"
    if not p.exists():
        return None
    return json.loads(p.read_text())


def load_archive_daily(data_dir: Path):
    p = data_dir / "daily.csv"
    if not p.exists():
        return None
    return pl.read_csv(p).with_columns(
        pl.col("date").str.to_date(),
        pl.col("close").cast(pl.Float64, strict=False),
    ).sort("date")


def assemble_daily(archive, fresh):
    """Archive daily closes + fresh full-history fetch -> daily
    frame. Fresh rows overwrite archived rows on the same date
    (Yahoo revises closes rarely; the fresh fetch is authoritative
    for the tail). A failed fetch leaves the archive untouched, so
    the current episode's latest value still comes from the last
    good daily history."""
    rows = {}
    if archive is not None:
        for d, v in zip(archive["date"].to_list(),
                        archive["close"].to_list()):
            if v is not None:
                rows[d] = v
    if fresh is not None:
        for d, v in zip(fresh["date"].to_list(),
                        fresh["value"].to_list()):
            rows[d] = v
    if not rows:
        raise RuntimeError("assembled daily frame is empty")
    dates = sorted(rows)
    frame = pl.DataFrame(
        {"date": dates, "close": [rows[d] for d in dates]}).sort("date")
    if frame["date"].min() > DAILY_START:
        raise RuntimeError(
            f"daily archive starts {frame['date'].min()}, expected "
            f"{DAILY_START} (Yahoo full history)")
    return frame


def macro_from_windows(bundle):
    """Rebuild the monthly macro frames (UNRATE, FEDFUNDS, CPI YoY)
    from the archived windows: each window is indexed by month
    offset from its peak, so peak + offset recovers the absolute
    month. Post-1946 peaks are spaced under 240 months apart, so the
    union covers the macro era continuously. Used when the live
    macro fetch fails (keep-last-good at the series level)."""
    out = {"unrate": {}, "fedfunds": {}, "cpi_yoy": {}}
    if not bundle:
        return {k: pl.DataFrame({"date": [], "value": []})
                for k in out}
    for c in bundle.get("crises", []):
        peak = dt.date.fromisoformat(c["peak"])
        w = bundle.get("windows", {}).get(c["id"], {})
        for key in out:
            vals = w.get(key)
            if not vals:
                continue
            for off, v in zip(w["months"], vals):
                if v is None:
                    continue
                y, m = peak.year, peak.month + off
                while m < 1:
                    y -= 1
                    m += 12
                while m > 12:
                    y += 1
                    m -= 12
                out[key].setdefault(dt.date(y, m, 1), v)
    frames = {}
    for key, rows in out.items():
        dates = sorted(rows)
        frames[key] = pl.DataFrame(
            {"date": dates, "value": [rows[d] for d in dates]})
    return frames


def assemble_monthly(archive, fresh, last_complete):
    """Archive monthly frame + fresh source frames -> assembled
    monthly frame. `fresh` keys: shiller, multpl_price, multpl_cape,
    asc_pe, bls_cpi, yahoo_monthly (frames or None).

    The splice is per field, not per file: Shiller is authoritative
    for the months it covers (price/CAPE/CPI through its last month,
    trailing P/E through its last month with earnings), and the
    extension sources apply only after the last month Shiller
    provides for that field. That matters because the extensions are
    rounded to two decimals (multpl CAPE 29.8, arestockscheap P/E
    12.07) while Shiller's values carry full precision — letting a
    live extension overwrite Shiller's range would silently degrade
    the whole history to two decimals (caught on the 2026-12-09 live
    build: 1,793 P/E rows and 1,712 CAPE rows changed). When the
    Shiller fetch fails, the cutoffs fall back to the frozen-file
    constants above, so the archive's Shiller-derived history is
    still protected."""
    rows = _rows_from_frame(archive, MONTHLY_COLS)
    sh = fresh.get("shiller")
    if sh is not None:
        # Per-field coverage ends from the live file itself.
        price_end = sh.filter(pl.col("P").is_not_null())["date"].max()
        cape_end = sh.filter(pl.col("CAPE").is_not_null())["date"].max()
        pe_end = sh.filter(
            pl.col("E").is_not_null() & pl.col("P").is_not_null()
        )["date"].max()
        cpi_end = sh.filter(pl.col("CPI").is_not_null())["date"].max()
        for r in sh.iter_rows(named=True):
            row = rows.setdefault(r["date"], {})
            row["price_nominal"] = r["P"]
            row["cpi"] = r["CPI"]
            row["cape"] = r["CAPE"]
            if r["E"] is not None and r["P"] is not None:
                row["pe_trailing"] = r["P"] / r["E"]
                row["pe_estimated"] = 0
    else:
        price_end = cape_end = cpi_end = SHILLER_LAST_PRICE_MONTH
        pe_end = SHILLER_LAST_EARNINGS_MONTH
    mp = fresh.get("multpl_price")
    if mp is not None:
        for d, v in zip(mp["date"].to_list(), mp["value"].to_list()):
            if d > price_end:
                rows.setdefault(d, {})["price_nominal"] = v
    mc = fresh.get("multpl_cape")
    if mc is not None:
        for d, v in zip(mc["date"].to_list(), mc["value"].to_list()):
            if d > cape_end:
                rows.setdefault(d, {})["cape"] = v
    asc = fresh.get("asc_pe")
    if asc is not None:
        asc = asc.filter(pl.col("date") <= _month_end(last_complete))
        dates = asc["date"].to_list()
        vals = asc["value"].to_list()
        # The publisher's most recent months are estimates (trailing
        # earnings incomplete): flag the last two complete months.
        est = set(dates[-2:]) if len(dates) >= 2 else set(dates)
        for d, v in zip(dates, vals):
            if d > pe_end:
                row = rows.setdefault(d, {})
                row["pe_trailing"] = v
                row["pe_estimated"] = 1 if d in est else 0
    cpi = fresh.get("bls_cpi")
    if cpi is not None:
        for d, v in zip(cpi["date"].to_list(), cpi["value"].to_list()):
            if v is not None and d > cpi_end:
                rows.setdefault(d, {})["cpi"] = v
    ym = fresh.get("yahoo_monthly")
    if ym is not None:
        have_price = [d for d, r in rows.items()
                      if r.get("price_nominal") is not None]
        last_price = max(have_price) if have_price else None
        for d, v in zip(ym["date"].to_list(), ym["value"].to_list()):
            if last_price is None or d > last_price:
                rows.setdefault(d, {})["price_nominal"] = v
    # Truncate to complete months; recompute the real price.
    last_day = _month_end(last_complete)
    dates = sorted(d for d in rows if d <= last_day)
    for d in dates:
        r = rows[d]
        p, c = r.get("price_nominal"), r.get("cpi")
        r["price_real"] = (p / c * 100) if (p is not None and c is not None) else None
        r.setdefault("pe_estimated", 0)
        r.setdefault("cape_estimated", 0)
    frame = _frame_from_rows({d: rows[d] for d in dates}, MONTHLY_COLS)
    frame = frame.with_columns(
        pl.col("price_nominal").cast(pl.Float64),
        pl.col("cape").cast(pl.Float64),
        pl.col("pe_trailing").cast(pl.Float64),
        pl.col("cpi").cast(pl.Float64),
        pl.col("price_real").cast(pl.Float64),
        pl.col("pe_estimated").cast(pl.Int64),
        pl.col("cape_estimated").cast(pl.Int64),
    ).sort("date")
    if frame.height == 0:
        raise RuntimeError("assembled monthly frame is empty")
    if frame["price_nominal"].null_count():
        bad = frame.filter(pl.col("price_nominal").is_null())
        raise RuntimeError(
            f"assembled monthly frame has null prices at "
            f"{bad['date'].to_list()[:5]}")
    # No gaps in the monthly index.
    first, last = frame["date"].min(), frame["date"].max()
    expect = (last.year - first.year) * 12 + (last.month - first.month) + 1
    if frame.height != expect:
        raise RuntimeError(
            f"monthly index has gaps: {frame.height} rows for "
            f"{expect} months {first}..{last}")
    return frame


def _month_end(first_of_month: dt.date) -> dt.date:
    nxt = (first_of_month.replace(day=1) + dt.timedelta(days=32))
    return nxt.replace(day=1) - dt.timedelta(days=1)


def _interpolate_population(mw_pop, first_year=1947, last_year_needed=None):
    """MeasuringWorth annual population (July 1) -> quarterly rows.

    Linear interpolation between July-1 points, ported from the data
    package's build script: a quarter's fractional year is t = y +
    q*0.25 and the annual point sits at y+0.5, so Q3 of a year is the
    July-1 value itself. Past the last July-1 point *within* the last
    annual year (Q4 of that year) the value is held flat at the last
    annual value — not extrapolated. Only the year *after* the last
    annual value extrapolates the last observed annual growth rate,
    and those quarters are flagged estimated. (An earlier version of
    this function extrapolated immediately past the last July-1
    point, putting 2025-Q4 at 342,405,720 instead of the package's
    341,945,000 — caught on the 2026-12-09 live build.) Returns
    {date: (pop, estimated)}.
    """
    years = mw_pop["year"].to_list()
    pops = mw_pop["value"].to_list()
    pop_d = dict(zip(years, pops))
    last_year = max(years)
    first_annual = min(years)
    g = pop_d[last_year] / pop_d[last_year - 1]
    end_year = last_year
    if last_year_needed is not None:
        end_year = max(end_year, last_year_needed)
    out = {}
    for y in range(first_year, end_year + 1):
        for q in range(4):
            t = y + q * 0.25
            lo = math.floor(t - 0.5)
            hi = lo + 1
            if y > last_year:
                # Past the last annual value: extrapolate the last
                # annual growth rate from the last known value.
                p_next = pop_d[last_year] * g
                f = (t - 0.5) - last_year
                p = pop_d[last_year] * (1 - f) + p_next * f
                est = True
            elif lo < first_annual:
                p = pop_d[first_annual]
                est = False
            elif hi > last_year:
                # Q4 of the last annual year: hold the July-1 value.
                p = pop_d[last_year]
                est = False
            else:
                f = (t - 0.5) - lo
                p = pop_d[lo] * (1 - f) + pop_d[hi] * f
                est = False
            out[dt.date(y, 1 + 3 * q, 1)] = (p, est)
    return out


def assemble_quarterly(archive, fresh_gdpc1, fresh_pop):
    """Archive quarterly frame + fresh GDPC1 (live from 2021-Q1) and
    fresh population -> quarterly frame with recomputed per-capita."""
    rows = {}
    if archive is not None:
        for r in archive.iter_rows(named=True):
            rows[r["date"]] = {
                "gdpc1": r["gdpc1"], "pop": r["pop"],
                "pop_estimated": bool(r["pop_estimated"]),
                "gdpc1_pc": r["gdpc1_pc"],
            }
    if fresh_gdpc1 is not None:
        for d, v in zip(fresh_gdpc1["date"].to_list(),
                        fresh_gdpc1["value"].to_list()):
            if d >= GDPC1_LIVE_FROM:
                rows.setdefault(d, {})["gdpc1"] = v
    if fresh_pop is not None:
        for d, (p, est) in fresh_pop.items():
            row = rows.setdefault(d, {})
            row["pop"] = p
            row["pop_estimated"] = est
    dates = sorted(rows)
    # Population runs to the end of the last GDPC1 year, so it can
    # add quarters past the last GDPC1 quarter (e.g. Q4 when GDP ends
    # at Q3). Those quarters have population but no GDP and no
    # per-capita value; drop them rather than failing the run. A null
    # gdpc1_pc anywhere else still raises below.
    while dates and rows[dates[-1]].get("gdpc1") is None:
        dates.pop()
    for d in dates:
        r = rows[d]
        g, p = r.get("gdpc1"), r.get("pop")
        r["gdpc1_pc"] = (g * 1e9 / p) if (g is not None and p) else None
        r.setdefault("pop_estimated", False)
    frame = pl.DataFrame({
        "date": dates,
        "gdpc1": [rows[d].get("gdpc1") for d in dates],
        "pop": [rows[d].get("pop") for d in dates],
        "pop_estimated": [rows[d]["pop_estimated"] for d in dates],
        "gdpc1_pc": [rows[d].get("gdpc1_pc") for d in dates],
    }).sort("date")
    if frame["gdpc1_pc"].null_count():
        raise RuntimeError("assembled quarterly frame has null gdpc1_pc")
    return frame


def assemble_annual(archive, fresh_maddison, fresh_mw_gdp, fresh_mw_pop):
    """Archive annual frame + fresh Maddison / MeasuringWorth frames
    -> annual frame with recomputed MeasuringWorth GDP per capita."""
    rows = {}
    if archive is not None:
        for r in archive.iter_rows(named=True):
            rows[r["year"]] = {
                "gdppc_maddison": r["gdppc_maddison"],
                "pop_maddison": r["pop_maddison"],
                "mw_real_gdp": r["mw_real_gdp"],
                "mw_pop": r["mw_pop"],
                "mw_gdp_pc": r["mw_gdp_pc"],
            }
    if fresh_maddison is not None:
        for r in fresh_maddison.iter_rows(named=True):
            row = rows.setdefault(r["year"], {})
            row["gdppc_maddison"] = r["gdppc"]
            row["pop_maddison"] = r["pop"]
    if fresh_mw_gdp is not None:
        for y, v in zip(fresh_mw_gdp["year"].to_list(),
                        fresh_mw_gdp["value"].to_list()):
            rows.setdefault(y, {})["mw_real_gdp"] = v
    if fresh_mw_pop is not None:
        for y, v in zip(fresh_mw_pop["year"].to_list(),
                        fresh_mw_pop["value"].to_list()):
            rows.setdefault(y, {})["mw_pop"] = v
    # The annual frame is documented as 1790 to the latest year
    # (MeasuringWorth coverage starts 1790). Maddison's file carries
    # sparse benchmark years back to year 1; without this floor a
    # live Maddison fetch adds 543 pre-1790 rows of mostly-null data
    # to the frame (caught on the 2026-12-09 live build).
    years = sorted(y for y in rows if y >= ANNUAL_START_YEAR)
    for y in years:
        r = rows[y]
        g, p = r.get("mw_real_gdp"), r.get("mw_pop")
        r["mw_gdp_pc"] = (g * 1e6 / p) if (g is not None and p) else None
    return pl.DataFrame({
        "year": years,
        "gdppc_maddison": [rows[y].get("gdppc_maddison") for y in years],
        "pop_maddison": [rows[y].get("pop_maddison") for y in years],
        "mw_real_gdp": [rows[y].get("mw_real_gdp") for y in years],
        "mw_pop": [rows[y].get("mw_pop") for y in years],
        "mw_gdp_pc": [rows[y].get("mw_gdp_pc") for y in years],
    }).sort("year")


# ----------------------------------------------------------------------
# the crisis rule and the windows (ported from the data package's
# build script; the rule is the definition, not a parameter)
# ----------------------------------------------------------------------


def derive_crises(prices, dates):
    """Apply the crisis rule to a monthly price list.

    Returns a list of dicts with peak_idx / trough_idx / regain_idx /
    depth (percent) / current (bool). A local peak is a month whose
    price is the maximum over ±6 months; the trough is the minimum
    after the peak before the price regains the peak (or the series
    end); a crisis is a fall of at least 20%. Peaks inside an
    already-recorded peak-to-trough span are skipped; peaks after the
    trough start a new episode even before the old peak is regained.
    The latest high to date is appended as the current (incomplete)
    episode.
    """
    n = len(prices)
    is_peak = []
    for i in range(n):
        lo = max(0, i - 6)
        hi = min(n, i + 7)
        is_peak.append(prices[i] == max(prices[lo:hi]))
    peaks = [i for i in range(n) if is_peak[i]]
    crises = []
    skip_until = -1
    for pi in peaks:
        if pi <= skip_until:
            continue
        p = prices[pi]
        regain = None
        for j in range(pi + 1, n):
            if prices[j] >= p:
                regain = j
                break
        end = regain if regain is not None else n - 1
        if end < pi + 1:
            # Peak in the final month: no month after it exists, so
            # no trough and no depth can be measured. It is not a
            # crisis; the current-episode selection below may still
            # pick it up as the latest high to date (depth 0.0).
            continue
        t_idx = min(range(pi + 1, end + 1), key=lambda j: prices[j])
        depth = (p - prices[t_idx]) / p * 100
        if depth >= 20.0:
            crises.append({"peak_idx": pi, "trough_idx": t_idx,
                           "regain_idx": regain, "depth": depth,
                           "current": False})
            skip_until = t_idx
    # Current episode: the latest high to date. It is the last local
    # peak that is neither a recorded crisis peak nor inside a
    # recorded peak-to-trough span, and whose price no later month
    # has exceeded (a rally high that a later peak surpassed is not
    # the latest high). A peak inside a span, or an in-progress
    # recorded crisis, already describes the present.
    recorded = {c["peak_idx"] for c in crises}
    spans = [(c["peak_idx"], c["trough_idx"]) for c in crises]
    cur_peak = None
    for pi in reversed(peaks):
        if pi in recorded:
            continue
        if any(a < pi <= b for a, b in spans):
            continue
        if pi + 1 < n and max(prices[pi + 1:]) > prices[pi]:
            continue
        cur_peak = pi
        break
    if cur_peak is not None:
        crises.append({
            "peak_idx": cur_peak, "trough_idx": None, "regain_idx": None,
            "depth": ((prices[cur_peak] - prices[-1])
                      / prices[cur_peak] * 100),
            "current": True})
    return crises


def build_market_episodes(monthly):
    """Monthly frame -> (crisis rows, windows) in the archive shape."""
    prices = monthly["price_nominal"].to_list()
    dates = monthly["date"].to_list()
    raw = derive_crises(prices, dates)
    # Macro frames for the windows: CPI YoY from the assembled CPI.
    cpi = monthly["cpi"].to_list()
    cpi_yoy = [None] * len(cpi)
    for i in range(12, len(cpi)):
        if cpi[i] is not None and cpi[i - 12] is not None:
            cpi_yoy[i] = (cpi[i] / cpi[i - 12] - 1) * 100

    def widx(col_values, i, off):
        # Ported from the data package's build script: the raw value
        # is rounded to 4 decimals before any normalization, so the
        # windows reproduce the package exactly.
        j = i + off
        if j < 0 or j >= len(col_values):
            return None
        v = col_values[j]
        if v is None:
            return None
        return round(float(v), 4) if isinstance(v, float) else v

    crises_out = []
    windows = {}
    for k, c in enumerate(raw):
        pi = c["peak_idx"]
        pdate = dates[pi]
        pval = prices[pi]
        is_cur = c["current"]
        if c["trough_idx"] is not None:
            ti = c["trough_idx"]
            trough_s = str(dates[ti])
            months_to_trough = ti - pi
            depth = round((pval - prices[ti]) / pval * 100, 2)
            if c["regain_idx"] is not None:
                regain = c["regain_idx"] - pi
                regain_status = "regained"
            else:
                regain = None
                regain_status = "not yet"
        else:
            trough_s = None
            months_to_trough = None
            depth = round(c["depth"], 2)
            regain = None
            regain_status = "incomplete"
        cid = f"c{k + 1:02d}"
        cape_pk = widx(monthly["cape"].to_list(), pi, 0)
        pe_pk = widx(monthly["pe_trailing"].to_list(), pi, 0)
        pe_est = bool(monthly.filter(
            pl.col("date") == pdate)["pe_estimated"].item())
        crises_out.append({
            "id": cid,
            "label": (str(pdate)[:7] if not is_cur
                      else f"{str(pdate)[:7]} (latest high)"),
            "peak": str(pdate), "trough": trough_s,
            "depth_pct": depth,
            "months_to_trough": months_to_trough,
            "months_to_regain_peak": regain,
            "regain_status": regain_status,
            "cape_at_peak": cape_pk, "pe_at_peak": pe_pk,
            "context": CONTEXTS.get(str(pdate)[:7], ""),
            "status": "incomplete" if is_cur else "complete",
            "pe_at_peak_estimated": pe_est,
            "cape_at_peak_estimated": False,
        })
        w = {"months": list(range(-120, 121))}
        # Every window series is percent change vs its own value at
        # the peak month: (y[t] / y[peak] - 1) * 100, exactly 0.0 at
        # the peak. A series with no value at the peak month (CAPE
        # for the 1872 peak: CAPE starts 1881) has no peak to measure
        # against, so its whole window is null rather than plotted
        # on a mixed scale.
        for key, col in [
                ("nominal", "price_nominal"),
                ("real", "price_real"),
                ("cape", "cape"),
                ("pe", "pe_trailing"),
                ("drawdown", "price_nominal")]:
            arr = []
            vals = monthly[col].to_list()
            # The peak value goes through the same 4-decimal rounding
            # as every window value (widx), so the peak offset is
            # exactly 0.0 rather than rounding noise.
            p = widx(vals, pi, 0)
            for off in range(-120, 121):
                v = widx(vals, pi, off)
                if v is None or p is None:
                    arr.append(None)
                else:
                    arr.append(round((v / p - 1) * 100, 4))
            w[key] = arr
        windows[cid] = w
    return crises_out, windows


def attach_macro_windows(crises_out, windows, macro):
    """Fill the unrate / fedfunds / cpi_yoy window series from the
    assembled macro frames (keyed by absolute month). `macro` is a
    dict of {name: pl.DataFrame(date, value)}; missing values stay
    null (a series that had not started, or a window past the data
    edge, is never backfilled)."""
    lookups = {}
    for key, df in macro.items():
        if df is None or df.height == 0:
            lookups[key] = {}
        else:
            lookups[key] = dict(zip(df["date"].to_list(),
                                    df["value"].to_list()))
    for c in crises_out:
        w = windows[c["id"]]
        peak = dt.date.fromisoformat(c["peak"])
        for key in ("unrate", "fedfunds", "cpi_yoy"):
            arr = []
            for off in w["months"]:
                y, m = peak.year, peak.month + off
                while m < 1:
                    y -= 1
                    m += 12
                while m > 12:
                    y += 1
                    m -= 12
                arr.append(lookups[key].get(dt.date(y, m, 1)))
            w[key] = arr
    return windows


# ----------------------------------------------------------------------
# Representative episodes (the seven crises the charts plot)
# ----------------------------------------------------------------------


def _months_between(d0: dt.date, d1: dt.date) -> float:
    """Fractional months from d0 to d1 (days / mean month length)."""
    return round((d1 - d0).days / MEAN_MONTH_DAYS, 2)


def _add_months(d: dt.date, k: int) -> dt.date:
    y = d.year + (d.month - 1 + k) // 12
    m = (d.month - 1 + k) % 12 + 1
    return dt.date(y, m, 1)


def _monthly_peak_month(monthly, col: str, peak_month: dt.date):
    """A monthly series' own peak month: its maximum over the 12
    months ending at the daily-peak month (the run-up). Returns
    (month, value) or (None, None) when the series has no value in
    the window (e.g. CAPE before 1881 — not the case for any
    representative episode, but the builder must not crash on it)."""
    seg = monthly.filter(
        (pl.col("date") >= _add_months(peak_month, -11))
        & (pl.col("date") <= peak_month)
        & pl.col(col).is_not_null())
    if seg.height == 0:
        return None, None
    row = seg.sort(col, descending=True).row(0, named=True)
    return row["date"], row[col]


def _nber_peak_near(peak_month: dt.date, usrec_pairs):
    """The NBER peak month nearest the daily peak month, when one
    falls within 12 months of it; otherwise None (the episode had
    no recession — 1987 and the current episode). `usrec_pairs` is
    the [(peak_month, trough_month)] list from derive_usrec_episodes."""
    best = None
    for p, _t in usrec_pairs:
        diff = abs((p.year - peak_month.year) * 12
                   + (p.month - peak_month.month))
        if diff <= 12 and (best is None or diff < best[0]):
            best = (diff, p)
    return best[1] if best else None


def _pct_change(values, peak_value):
    return [None if v is None else round((v / peak_value - 1) * 100, 4)
            for v in values]


def build_representative(daily, monthly, quarterly, annual, macro,
                         usrec_pairs):
    """Daily + monthly + quarterly + annual frames -> the
    `representative` bundle section: seven episodes, their peaks
    determined from the data (see REP_EPISODES), and their ±36-month
    windows at each quantity's native frequency.

    Daily nominal: fractional-month offsets from the daily peak date.
    Monthly (real, CAPE, P/E): integer-month offsets from each
    series' own peak month. Macro: integer-month offsets from the
    month containing the daily peak. GDP BEA: quarterly offsets from
    the NBER peak quarter (recession episodes) or the quarter
    containing the market peak (1987, current); GDP historical:
    annual offsets from the peak year (1929 only — the sole
    representative episode before 1947)."""
    closes = dict(zip(daily["date"].to_list(), daily["close"].to_list()))
    dates = daily["date"].to_list()
    macro_lookups = {}
    for key, df in macro.items():
        macro_lookups[key] = (dict(zip(df["date"].to_list(),
                                       df["value"].to_list()))
                              if df is not None and df.height else {})
    qdates = quarterly["date"].to_list()
    qidx = {d: k for k, d in enumerate(qdates)}
    qpc = quarterly["gdpc1_pc"].to_list()
    qg = quarterly["gdpc1"].to_list()
    mad = annual.filter(pl.col("gdppc_maddison").is_not_null()).sort("year")
    mad_years, mad_vals = mad["year"].to_list(), mad["gdppc_maddison"].to_list()
    mw_years, mw_vals = annual["year"].to_list(), annual["mw_real_gdp"].to_list()

    episodes = []
    windows = {}
    for spec in REP_EPISODES:
        if spec["search"] is None:
            peak_date, peak_close = max(closes.items(), key=lambda kv: kv[1])
            search_note = "maximum daily close to date"
            status = "incomplete"
        else:
            lo, hi = spec["search"]
            seg = [(d, v) for d, v in closes.items() if lo <= d <= hi]
            if not seg:
                raise RuntimeError(
                    f"representative episode {spec['id']}: no daily "
                    f"closes in search window {lo}..{hi}")
            peak_date, peak_close = max(seg, key=lambda kv: kv[1])
            search_note = f"maximum daily close {lo}..{hi}"
            status = "complete"
        # Trough: minimum close after the peak before the price
        # regains the peak. The current episode has no trough yet —
        # its running low (Nov 20, 2026) is reported separately as
        # the low since the peak in the bundle meta, never as a
        # trough: the trough is only known in retrospect.
        trough_date = trough_close = regain_date = None
        depth = None
        if status == "complete":
            for d in dates:
                if d <= peak_date:
                    continue
                v = closes[d]
                if v >= peak_close:
                    regain_date = d
                    break
                if trough_close is None or v < trough_close:
                    trough_date, trough_close = d, v
            if trough_close is not None:
                # Negative, like the chart's y-axis: the trough's percent
                # change vs the peak (the old table's depth_pct is the
                # same fall as a positive number).
                depth = -round((peak_close - trough_close) / peak_close * 100, 2)
        months_to_trough = (_months_between(peak_date, trough_date)
                            if trough_date else None)
        peak_month = peak_date.replace(day=1)

        # Monthly series' own peak months (run-up argmax).
        monthly_peaks = {}
        for key, col in [("real", "price_real"), ("cape", "cape"),
                         ("pe", "pe_trailing")]:
            pm, pv = _monthly_peak_month(monthly, col, peak_month)
            monthly_peaks[key] = (str(pm) if pm else None)
        # CAPE level at the episode's CAPE peak month (for the dot
        # strip; the window value at month 0 is 0 by construction).
        cape_pm = monthly_peaks["cape"]
        if cape_pm is not None:
            cape_level = monthly.filter(
                pl.col("date") == dt.date.fromisoformat(cape_pm))["cape"].item()
        else:
            cape_level = None

        # GDP anchor: NBER peak quarter where the episode has a
        # recession near the market peak, else the quarter containing
        # the market peak.
        nber_peak = _nber_peak_near(peak_month, usrec_pairs or [])
        if nber_peak is not None:
            gdp_anchor = _qdate(*_q_of(nber_peak))
            gdp_basis = "NBER peak quarter"
        else:
            gdp_anchor = _qdate(*_q_of(peak_month))
            gdp_basis = "quarter containing the market peak (no recession)"
        gdp_quarter = f"{gdp_anchor.year}-Q{(gdp_anchor.month - 1) // 3 + 1}"
        if gdp_anchor.year >= 1947 and gdp_anchor not in qidx:
            # The anchor quarter is not published yet (the current
            # episode: GDP runs through 2026-Q3, the market peak
            # sits in 2026-Q4). Anchor on the latest published
            # quarter instead and say so — the next run re-anchors
            # automatically once the quarter publishes. Without
            # this the window has no peak value to measure against.
            avail = [d for d in qdates if d <= gdp_anchor]
            if not avail:
                raise RuntimeError(
                    f"representative episode {spec['id']}: no GDP "
                    f"quarters at or before {gdp_anchor}")
            gdp_anchor = avail[-1]
            gdp_basis = (f"latest published quarter; the market-peak "
                         f"quarter ({gdp_quarter}) is not yet published")
            gdp_quarter = (f"{gdp_anchor.year}-Q"
                           f"{(gdp_anchor.month - 1) // 3 + 1}")

        ep = {
            "id": spec["id"],
            "label": spec["label"],
            "short": spec["short"],
            "peak_date": str(peak_date),
            "peak_close": round(peak_close, 2),
            "peak_search": search_note,
            "trough_date": str(trough_date) if trough_date else None,
            "trough_close": (round(trough_close, 2)
                             if trough_close is not None else None),
            "depth_pct": depth,
            "months_to_trough": months_to_trough,
            "regain_date": str(regain_date) if regain_date else None,
            "status": status,
            "monthly_peak_months": monthly_peaks,
            "cape_at_peak_month": (round(cape_level, 2)
                                  if cape_level is not None else None),
            "gdp_peak_quarter": gdp_quarter,
            "gdp_peak_basis": gdp_basis,
            "why": spec["why"],
            "context": spec["context"],
        }
        episodes.append(ep)

        # --- daily nominal window (±36 fractional months) ---
        lo_d = peak_date - dt.timedelta(days=int(36 * MEAN_MONTH_DAYS) + 1)
        hi_d = peak_date + dt.timedelta(days=int(36 * MEAN_MONTH_DAYS) + 1)
        dmonths, dvals = [], []
        for d in dates:
            if d < lo_d or d > hi_d:
                continue
            off = (d - peak_date).days / MEAN_MONTH_DAYS
            if off < -36 or off > 36:
                continue
            dmonths.append(round(off, 2))
            dvals.append(round((closes[d] / peak_close - 1) * 100, 4))
        w = {"daily": {"months": dmonths, "nominal": dvals}}

        # --- monthly windows (±36 integer months, per-series peaks) ---
        mmonths = list(range(-36, 37))
        mw = {"months": mmonths}
        for key, col in [("real", "price_real"), ("cape", "cape"),
                         ("pe", "pe_trailing")]:
            pm_s = monthly_peaks[key]
            if pm_s is None:
                mw[key] = [None] * 73
                continue
            pm = dt.date.fromisoformat(pm_s)
            pval = monthly.filter(pl.col("date") == pm)[col].item()
            vals = monthly["date"].to_list()
            colvals = monthly[col].to_list()
            lookup = dict(zip(vals, colvals))
            mw[key] = _pct_change(
                [lookup.get(_add_months(pm, off)) for off in mmonths],
                pval)
        w["monthly"] = mw

        # --- macro windows (±36 integer months, market peak month) ---
        mac = {"months": mmonths}
        for key in ("unrate", "fedfunds", "cpi_yoy"):
            mac[key] = [macro_lookups[key].get(_add_months(peak_month, off))
                        for off in mmonths]
        w["macro"] = mac

        # --- GDP windows (±36 months at native frequency) ---
        if gdp_anchor.year < 1947:
            # Historical annual: the sole pre-1947 representative
            # episode (1929). Yearly observations, 12 months apart.
            py = gdp_anchor.year
            pi = mad_years.index(py)
            mi = mw_years.index(py)
            gmonths = [12 * y for y in range(-3, 4)]
            gw = {"panel": "historical", "months": gmonths,
                  "peak_year": py}
            gw["gdppc"] = [
                None if (pi + off < 0 or pi + off >= len(mad_vals))
                else round((mad_vals[pi + off] / mad_vals[pi] - 1) * 100, 4)
                for off in range(-3, 4)]
            gw["mw_real_gdp"] = [
                None if (mi + off < 0 or mi + off >= len(mw_vals)
                         or mw_vals[mi + off] is None
                         or mw_vals[mi] is None)
                else round((mw_vals[mi + off] / mw_vals[mi] - 1) * 100, 4)
                for off in range(-3, 4)]
        else:
            pi = qidx[gdp_anchor]
            gmonths = [3 * q for q in range(-12, 13)]
            gw = {"panel": "bea", "months": gmonths,
                  "peak_quarter": gdp_quarter}
            for key, col in [("gdpc1_pc", qpc), ("gdpc1", qg)]:
                gw[key] = [
                    None if (pi + off < 0 or pi + off >= len(col))
                    else round((col[pi + off] / col[pi] - 1) * 100, 4)
                    for off in range(-12, 13)]
        w["gdp"] = gw
        windows[spec["id"]] = w

    rep = {
        "meta": {
            "rule": (
                "Seven representative episodes, chosen for comparison "
                "value, not by the 20% rule: the charts plot these "
                "seven and the full eighteen-crisis table stays below. "
                "Peaks are determined from the data at every build: "
                "daily closing peaks from Yahoo ^GSPC daily closes "
                "(maximum close in the episode's search window; the "
                "current episode is the maximum close to date), "
                "monthly series at their own peak months (maximum over "
                "the 12 months ending at the daily-peak month), GDP "
                "at the NBER peak quarter where the episode has a "
                "recession near the market peak, else the quarter "
                "containing the market peak."),
            "window_months": [-36, 36],
            "excluded_2022": REP_EXCLUDED_2022,
            "daily_source_note": (
                "Daily closes are Yahoo ^GSPC unadjusted closes; "
                "before 1957 the series is the S&P composite "
                "(Yahoo's backfilled ^GSPC), not the modern S&P 500 — "
                "the same basket caveat as the monthly series. "
                "Yahoo's full history starts 1927-12-30, so 1929 is "
                "the earliest episode with daily closes."),
        },
        "episodes": episodes,
        "windows": windows,
    }
    return rep


def validate_representative(rep, daily, monthly):
    """Gates for the representative section: every window spans
    -36..+36 months from its peak with 0.0 at the peak, and every
    completed episode's daily depth recomputes from the daily
    closes."""
    closes = dict(zip(daily["date"].to_list(), daily["close"].to_list()))
    for ep in rep["episodes"]:
        w = rep["windows"][ep["id"]]
        dw = w["daily"]
        assert dw["months"][0] >= -36 and dw["months"][-1] <= 36, ep["id"]
        i0 = min(range(len(dw["months"])),
                 key=lambda i: abs(dw["months"][i]))
        assert dw["months"][i0] == 0.0 and dw["nominal"][i0] == 0.0, ep["id"]
        assert dw["nominal"] and min(dw["nominal"]) <= 0.0, ep["id"]
        mw = w["monthly"]
        assert mw["months"] == list(range(-36, 37)), ep["id"]
        for key in ("real", "cape", "pe"):
            assert mw[key][36] == 0.0, (ep["id"], key, mw[key][36])
        mac = w["macro"]
        assert mac["months"] == list(range(-36, 37)), ep["id"]
        gw = w["gdp"]
        assert gw["months"][0] == -36 and gw["months"][-1] == 36, ep["id"]
        assert gw["months"][len(gw["months"]) // 2] == 0, ep["id"]
        mid = len(gw["months"]) // 2
        first_key = "gdppc" if gw["panel"] == "historical" else "gdpc1_pc"
        assert gw[first_key][mid] == 0.0, (ep["id"], first_key)
        if ep["status"] == "complete":
            pd = dt.date.fromisoformat(ep["peak_date"])
            td = dt.date.fromisoformat(ep["trough_date"])
            depth = -round((closes[pd] - closes[td]) / closes[pd] * 100, 2)
            assert abs(depth - ep["depth_pct"]) < 0.01, ep["id"]
            assert ep["depth_pct"] < 0, ep["id"]


# ----------------------------------------------------------------------
# GDP episodes (NBER recessions from USREC; archive fallback when the
# USREC fetch fails)
# ----------------------------------------------------------------------


def derive_usrec_episodes(usrec):
    """USREC frame -> [(peak_month, recession_start, trough_month)].

    Peak month = the month before USREC first turns 1 in each
    episode. The file-start fragment (the file begins mid-recession
    in Dec 1854; the real peak was ~Jul 1853) is dropped.
    """
    vals = usrec["value"].to_list()
    udates = usrec["date"].to_list()
    eps = []
    i = 0
    while i < len(vals):
        if vals[i] == 1 and (i == 0 or vals[i - 1] == 0):
            j = i
            while j + 1 < len(vals) and vals[j + 1] == 1:
                j += 1
            eps.append((udates[i - 1] if i > 0 else None,
                        udates[i], udates[j]))
            i = j + 1
        else:
            i += 1
    eps = [e for e in eps if e[0] is not None]
    return eps


def _q_of(d):
    return (d.year, (d.month - 1) // 3 + 1)


def _qdate(y, q):
    return dt.date(y, 1 + 3 * (q - 1), 1)


def build_bea_episodes(pairs, qdf):
    """[(peak_month, trough_month)] + quarterly frame -> BEA episode
    rows and windows (±120 months around the peak quarter, quarterly
    observations 3 months apart; real GDP and real GDP per capita as
    percent change vs the peak quarter, exactly 0.0 at the peak)."""
    qdates = qdf["date"].to_list()
    qpc = qdf["gdpc1_pc"].to_list()
    qg = qdf["gdpc1"].to_list()
    qidx = {d: k for k, d in enumerate(qdates)}
    eps = []
    windows = {}
    for n, (peak_m, trough_m) in enumerate(pairs, start=1):
        py, pq = _q_of(peak_m)
        tq, tqtr = _q_of(trough_m)
        pi = qidx[_qdate(py, pq)]
        ti = qidx[_qdate(tq, tqtr)]
        pval = qpc[pi]
        depth = (pval - qpc[ti]) / pval * 100
        regain = None
        for j in range(pi + 1, len(qpc)):
            if qpc[j] >= pval:
                regain = j - pi
                break
        gid = f"g{n:02d}"
        eps.append({
            "id": gid, "peak_month": str(peak_m),
            "peak_quarter": f"{py}-Q{pq}",
            "trough_month": str(trough_m),
            "trough_quarter": f"{tq}-Q{tqtr}",
            "depth_pct_pc": round(depth, 2),
            "quarters_to_trough": ti - pi,
            "quarters_to_regain_peak": regain,
            "regain_status": "regained" if regain is not None else "not yet",
        })
        # Month offsets, not quarter counts: the x-axis is months
        # from peak on every chart, 0 at the peak.
        w = {"months": [3 * q for q in range(-40, 41)]}
        for key, col in [("gdpc1", qg), ("gdpc1_pc", qpc)]:
            arr = []
            for off in range(-40, 41):
                j = pi + off
                arr.append(None if (j < 0 or j >= len(col))
                           else round((col[j] / col[pi] - 1) * 100, 4))
            w[key] = arr
        windows[gid] = w
    return eps, windows


def build_hist_episodes(pairs, annual):
    """[(peak_month, trough_month)] + annual frame (Maddison GDP per
    capita) -> historical episode rows and windows (±120 months around
    the peak year, annual observations 12 months apart; percent change
    vs the peak year, exactly 0.0 at the peak).

    Annual-data caveat (recorded in each episode's note): depth is
    the calendar-year change from peak year to trough year; it
    understates intra-year depth, and when the trough year already
    contains the recovery the calendar-year change can be zero or
    positive (a negative depth_pct_pc). 1945 is degenerate: peak and
    trough fall in the same calendar year, so the annual depth is 0.0
    by construction.
    """
    mad = annual.filter(pl.col("gdppc_maddison").is_not_null()).sort("year")
    mad_years = mad["year"].to_list()
    mad_vals = mad["gdppc_maddison"].to_list()
    yidx = {y: k for k, y in enumerate(mad_years)}
    mw_years = annual["year"].to_list()
    mw_vals = annual["mw_real_gdp"].to_list()
    eps = []
    windows = {}
    for n, (peak_m, trough_m) in enumerate(pairs, start=1):
        py, ty = peak_m.year, trough_m.year
        pi = yidx[py]
        ti = yidx[ty] if ty in yidx else None
        pval = mad_vals[pi]
        depth = ((pval - mad_vals[ti]) / pval * 100
                 if ti is not None else None)
        regain = None
        for j in range(pi + 1, len(mad_vals)):
            if mad_vals[j] >= pval:
                regain = j - pi
                break
        hid = f"h{n:02d}"
        key = str(peak_m)[:7]
        note = (
            "Annual data cannot resolve this episode: peak (Feb 1945) "
            "and trough (Oct 1945) fall in the same calendar year, so "
            "the annual depth is 0.0 by construction."
            if py == ty else
            "Annual data: depth is the change in calendar-year GDP per "
            "capita from peak year to trough year; it understates "
            "intra-year depth, and when the trough year already "
            "contains the recovery the calendar-year change can be "
            "zero or positive (a negative depth_pct_pc), which means "
            "the annual series cannot show the within-period low.")
        eps.append({
            "id": hid, "peak_month": str(peak_m), "peak_year": py,
            "trough_month": str(trough_m), "trough_year": ty,
            "depth_pct_pc": round(depth, 2) if depth is not None else None,
            "years_to_trough": (ti - pi) if ti is not None else None,
            "years_to_regain_peak": regain,
            "regain_status": "regained" if regain is not None else "not yet",
            "context": HIST_CONTEXTS.get(key, ""),
            "note": note,
        })
        # Month offsets, not year counts: the x-axis is months from
        # peak on every chart, 0 at the peak.
        w = {"months": [12 * y for y in range(-10, 11)]}
        arr = []
        for off in range(-10, 11):
            j = pi + off
            arr.append(None if (j < 0 or j >= len(mad_vals))
                       else round((mad_vals[j] / pval - 1) * 100, 4))
        w["gdppc"] = arr
        mi = mw_years.index(py)
        w["mw_real_gdp"] = [
            None if (mi + off < 0 or mi + off >= len(mw_vals)
                     or mw_vals[mi + off] is None)
            else round((mw_vals[mi + off] / mw_vals[mi] - 1) * 100, 4)
            for off in range(-10, 11)]
        windows[hid] = w
    return eps, windows


def validate_package(monthly, crises_out, windows, gdp_eps, gdp_windows,
                     hist_eps, hist_windows):
    """Data-integrity gates (fail loudly — a wrong crisis list must
    never ship silently). Normalization is percent change vs peak,
    exactly 0.0 at the peak offset, for every rebased window; the
    x-axis is months from peak, 0 at the peak index, for every
    window; depths recompute from the series."""
    prices = monthly["price_nominal"].to_list()
    dates = monthly["date"].to_list()
    for co in crises_out:
        w = windows[co["id"]]
        assert w["months"] == list(range(-120, 121)), co["id"]
        assert w["months"][120] == 0, co["id"]
        for key in ("nominal", "real", "drawdown"):
            assert w[key][120] == 0.0, (co["id"], key, w[key][120])
        for key in ("cape", "pe"):
            v = w[key][120]
            assert v is None or v == 0.0, (co["id"], key, v)
        if co["trough"] is not None:
            ti = dates.index(dt.date.fromisoformat(co["trough"]))
            pi = dates.index(dt.date.fromisoformat(co["peak"]))
            depth = round((prices[pi] - prices[ti]) / prices[pi] * 100, 2)
            assert abs(depth - co["depth_pct"]) < 0.01, co["id"]
    for e in gdp_eps:
        w = gdp_windows[e["id"]]
        assert w["months"] == [3 * q for q in range(-40, 41)], e["id"]
        assert w["months"][40] == 0, e["id"]
        assert w["gdpc1"][40] == 0.0 and w["gdpc1_pc"][40] == 0.0, e["id"]
    for e in hist_eps:
        w = hist_windows[e["id"]]
        assert w["months"] == [12 * y for y in range(-10, 11)], e["id"]
        assert w["months"][10] == 0, e["id"]
        assert w["gdppc"][10] == 0.0, e["id"]
        v = w["mw_real_gdp"][10]
        assert v is None or v == 0.0, (e["id"], v)


# ----------------------------------------------------------------------
# build
# ----------------------------------------------------------------------

SOURCES = [
    {"series": "price_nominal",
     "source_name": "Robert Shiller, Yale (ie_data.xls)",
     "source_url": SHILLER_URL,
     "coverage": "1871-01 to 2023-08",
     "definition": "Monthly average S&P composite price",
     "frequency": "monthly"},
    {"series": "price_nominal",
     "source_name": "multpl.com S&P 500 historical prices by month",
     "source_url": MULTPL_PRICE_URL,
     "coverage": "2023-09 to latest complete month",
     "definition": "Monthly average S&P 500 price (same series as Shiller P; verified on overlap)",
     "frequency": "monthly"},
    {"series": "price_nominal",
     "source_name": "Yahoo Finance ^GSPC daily closes (v8 chart API)",
     "source_url": "https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC",
     "coverage": "months the multpl table has not yet published (latest complete month)",
     "definition": "Monthly average of daily closes",
     "frequency": "monthly (computed)"},
    {"series": "price_daily",
     "source_name": "Yahoo Finance ^GSPC daily closes (v8 chart API)",
     "source_url": "https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC",
     "coverage": "1927-12-30 to latest completed session",
     "definition": "Daily closing price, unadjusted closes; before 1957 the S&P composite (Yahoo's backfilled ^GSPC)",
     "frequency": "daily"},
    {"series": "cape",
     "source_name": "Robert Shiller, Yale (ie_data.xls)",
     "source_url": SHILLER_URL,
     "coverage": "1881-01 to 2023-08",
     "definition": "CAPE",
     "frequency": "monthly"},
    {"series": "cape",
     "source_name": "multpl.com Shiller PE by month",
     "source_url": MULTPL_CAPE_URL,
     "coverage": "2023-09 to latest complete month",
     "definition": "CAPE (same series as Shiller; verified on overlap)",
     "frequency": "monthly"},
    {"series": "pe_trailing",
     "source_name": "Robert Shiller, Yale (ie_data.xls)",
     "source_url": SHILLER_URL,
     "coverage": "1871-01 to 2023-06",
     "definition": "Price / trailing-12-month earnings (computed from Shiller P and E)",
     "frequency": "monthly"},
    {"series": "pe_trailing",
     "source_name": "arestockscheap.com US P/E (multpl-collected Shiller series)",
     "source_url": ASC_PE_URL,
     "coverage": "2023-07 to latest complete month; the last two complete months are the publisher's estimates (flagged pe_estimated)",
     "definition": "Trailing P/E, same Shiller definition; the multpl trailing-P/E table itself was never directly fetched — this republication is the route, cross-validated against Shiller P/E through 2023-06",
     "frequency": "monthly"},
    {"series": "cpi",
     "source_name": "Robert Shiller, Yale (ie_data.xls)",
     "source_url": SHILLER_URL,
     "coverage": "1871-01 to 2023-08",
     "definition": "CPI, not seasonally adjusted",
     "frequency": "monthly"},
    {"series": "cpi",
     "source_name": "BLS CPI-U NSA (CUUR0000SA0) via BLS public API v2",
     "source_url": "https://api.bls.gov/publicAPI/v2/timeseries/data/CUUR0000SA0",
     "coverage": "2023-09 to latest complete month",
     "definition": "CPI-U, not seasonally adjusted; Oct 2025 never published (2025 shutdown) so it is null; no interpolation",
     "frequency": "monthly"},
    {"series": "unrate",
     "source_name": "FRED UNRATE (BLS, via FRED)",
     "source_url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=UNRATE",
     "coverage": "1948-01 to latest complete month",
     "definition": "Civilian unemployment rate, percent, SA",
     "frequency": "monthly"},
    {"series": "unrate",
     "source_name": "BLS LNS14000000 via BLS public API v2",
     "source_url": "https://api.bls.gov/publicAPI/v2/timeseries/data/LNS14000000",
     "coverage": "latest months (tail)",
     "definition": "Civilian unemployment rate, percent, SA; Oct 2025 null (never published)",
     "frequency": "monthly"},
    {"series": "fedfunds",
     "source_name": "FRED FEDFUNDS (Federal Reserve H.15, via FRED)",
     "source_url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=FEDFUNDS",
     "coverage": "1954-07 to latest complete month",
     "definition": "Effective federal funds rate, percent, average of daily figures, NSA",
     "frequency": "monthly"},
]

GDP_SOURCES = [
    {"series": "gdpc1",
     "source_name": "FRED GDPC1 (BEA, via FRED fredgraph CSV)",
     "source_url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=GDPC1",
     "coverage": "1947-Q1 to latest quarter",
     "definition": "Real GDP, billions of chained 2017 dollars, SAAR",
     "frequency": "quarterly"},
    {"series": "population",
     "source_name": "MeasuringWorth, Johnston & Williamson, 'What Was the U.S. GDP Then?' (2026)",
     "source_url": "https://www.measuringworth.com/datasets/usgdp/export.php?year_source=1790&year_result=2025&use[]=POPULATION",
     "coverage": "1790 to latest year",
     "definition": "US population, July 1",
     "frequency": "annual"},
    {"series": "usrec",
     "source_name": "FRED USREC (NBER recession dates, via FRED)",
     "source_url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=USREC",
     "coverage": "1854-12 to latest complete month",
     "definition": "1 in NBER recession months, 0 otherwise",
     "frequency": "monthly"},
]

HIST_SOURCES = [
    {"series": "gdppc",
     "source_name": "Maddison Project Database 2023 (Bolt & van Zanden 2024), DOI 10.34894/INZBF2",
     "source_url": MADDISON_URL,
     "coverage": "US GDP per capita 1650-2022 (used 1870-2022)",
     "definition": "Real GDP per capita, 2011 international (PPP) dollars",
     "frequency": "annual"},
    {"series": "mw_real_gdp",
     "source_name": "MeasuringWorth, Johnston & Williamson, 'What Was the U.S. GDP Then?' (2026)",
     "source_url": "https://www.measuringworth.com/datasets/usgdp/export.php?year_source=1790&year_result=2025&use[]=REALGDP",
     "coverage": "1790 to latest year",
     "definition": "Real GDP, millions of 2017 dollars (pre-1929 from Weiss/Gallman/Kendrick benchmarks; post-1929 official BEA)",
     "frequency": "annual"},
]

RULE_TEXT = (
    "Market crises: a local peak of the monthly-average S&P 500 price "
    "(maximum over +/-6 months) followed by a fall of at least 20% "
    "before the price regains the peak. Peaks inside an "
    "already-recorded peak-to-trough span are skipped; peaks after the "
    "trough start a new episode even before the old peak is regained. "
    "The current episode (peak October 2026) is the latest high to "
    "date, labelled incomplete.")

DEFINITIONS = {
    "price_nominal": "Monthly average S&P 500 closing price for the month (Shiller P; multpl republication; Yahoo-derived for the latest month).",
    "price_daily": "Daily closing price of the S&P 500 (^GSPC, Yahoo Finance), unadjusted closes; before 1957 the S&P composite (Yahoo's backfilled ^GSPC).",
    "price_real": "Nominal price divided by NSA CPI, times 100 (not a price index; units are nominal price per 100 CPI points).",
    "cape": "Shiller CAPE: price divided by the 10-year average of inflation-adjusted earnings.",
    "pe_trailing": "Trailing P/E: price divided by trailing-12-month reported (GAAP) earnings.",
    "drawdown": "Percent change vs the episode peak price (0 at the peak; the lowest point is the crisis depth).",
    "cpi_yoy": "Year-on-year percent change in NSA CPI.",
    "months_to_regain_peak": "Months from peak month to the first month whose price is at or above the peak price; null with status 'not yet' if never regained, 'incomplete' for the current episode.",
}

VINTAGE_NOTE = (
    "GDP is revised: the FRED fredgraph CSV is the latest FRED vintage "
    "at the fetch date. The vendored GDPC1 snapshot (fetched 2026-08-03) "
    "and live GDPC1 (fetched 2026-12-09) agree exactly through 2020 but "
    "differ from 2021-Q1 onward (2021-Q1 +0.116%, 2026-Q2 +0.566%); the "
    "package uses live values from 2021-Q1. Real GDP per capita is "
    "computed, not the FRED series A939RC1Q052SBEA (its fredgraph CSV "
    "404s): GDPC1 x 1e9 / population, population = MeasuringWorth "
    "annual (July 1) interpolated linearly to quarters; 2026 quarters "
    "extrapolate the 2024-25 growth rate and are flagged.")


def _last_non_null_date(df, col):
    if df is None or df.height == 0:
        return None
    sub = df.filter(pl.col(col).is_not_null())
    if sub.height == 0:
        return None
    return str(sub["date"].max())


def _fetch(statuses, key, fn, *args, **kwargs):
    """Run one fetch, recording live/error in `statuses` (never
    raising: a failed fetch keeps the last archived data)."""
    try:
        out = fn(*args, **kwargs)
        statuses[key] = {"status": "live"}
        return out
    except Exception as e:  # noqa: BLE001 - failure policy is the point
        statuses[key] = {"status": "error", "error": str(e)[:200]}
        return None


def build(transports=None, repo=None, today=None) -> dict:
    transports = transports or {}
    repo = Path(repo) if repo is not None else REPO
    data_dir = repo / "data" / "crises"
    site_json = repo / "docs" / "data" / "crises.json"
    site_meta = repo / "docs" / "data" / "crises" / "_meta.json"
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    today_et = today or dt.datetime.now(_ET).date()
    last_complete = _last_complete_month(today_et)
    build_year = today_et.year
    statuses = {}

    data_dir.mkdir(parents=True, exist_ok=True)
    arch_monthly = load_archive_monthly(data_dir)
    arch_quarterly = load_archive_quarterly(data_dir)
    arch_annual = load_archive_annual(data_dir)
    arch_bundle = load_archive_bundle(data_dir)
    arch_daily = load_archive_daily(data_dir)

    # ---------------- fetch ----------------
    shiller = _fetch(statuses, "shiller",
                     fetch_shiller, transport=transports.get("shiller"))
    multpl_price = _fetch(
        statuses, "multpl_price", fetch_multpl_price,
        transport=transports.get("multpl_price"),
        last_complete=last_complete)
    multpl_cape = _fetch(
        statuses, "multpl_cape", fetch_multpl_cape,
        transport=transports.get("multpl_cape"),
        last_complete=last_complete)
    asc_pe = _fetch(statuses, "asc_pe", fetch_asc_pe,
                    transport=transports.get("asc_pe"))
    bls = _fetch(statuses, "bls",
                 fetch_bls, ["CUUR0000SA0", "LNS14000000"],
                 max(1947, build_year - 9), build_year,
                 transport=transports.get("bls"))
    bls_cpi = bls.get("CUUR0000SA0") if bls else None
    bls_unrate = bls.get("LNS14000000") if bls else None
    yahoo_daily = _fetch(statuses, "yahoo", fetch_yahoo_daily,
                         transport=transports.get("yahoo"))
    fred_unrate = _fetch(statuses, "fred_unrate", fetch_fred_series,
                         "UNRATE", transport=transports.get("fred_unrate"))
    fred_fedfunds = _fetch(statuses, "fred_fedfunds", fetch_fred_series,
                           "FEDFUNDS",
                           transport=transports.get("fred_fedfunds"))
    fred_gdpc1 = _fetch(statuses, "fred_gdpc1", fetch_fred_series,
                        "GDPC1", transport=transports.get("fred_gdpc1"))
    fred_usrec = _fetch(statuses, "fred_usrec", fetch_fred_series,
                        "USREC", transport=transports.get("fred_usrec"))
    maddison = _fetch(statuses, "maddison", fetch_maddison,
                      transport=transports.get("maddison"))
    mw_gdp = _fetch(statuses, "measuringworth_gdp",
                    fetch_measuringworth, MW_REALGDP, build_year,
                    transport=transports.get("measuringworth_gdp"))
    mw_pop = _fetch(statuses, "measuringworth_pop",
                    fetch_measuringworth, MW_POPULATION, build_year,
                    transport=transports.get("measuringworth_pop"))

    # ---------------- daily ----------------
    # The daily archive is the base; the fresh full-history fetch
    # upserts into it. The monthly averages below are computed from
    # the ASSEMBLED daily frame, so a failed Yahoo fetch still
    # yields the latest archived month instead of dropping it. When
    # the daily assembly itself fails (no archive and a failed
    # fetch), the representative section falls back to the archived
    # bundle below instead of failing the run.
    daily = None
    try:
        daily = assemble_daily(arch_daily, yahoo_daily)
    except Exception as e:  # noqa: BLE001 - keep-last-good policy
        statuses["yahoo"] = {"status": "error",
                             "error": f"daily archive: {str(e)[:160]}"}
    yahoo_monthly = None
    if daily is not None:
        try:
            yahoo_monthly = monthly_average_from_daily(
                daily.rename({"close": "value"}), last_complete)
        except Exception as e:  # noqa: BLE001
            statuses["yahoo"] = {"status": "error",
                                 "error": str(e)[:200]}

    # ---------------- monthly ----------------
    monthly = assemble_monthly(arch_monthly, {
        "shiller": shiller, "multpl_price": multpl_price,
        "multpl_cape": multpl_cape, "asc_pe": asc_pe,
        "bls_cpi": bls_cpi, "yahoo_monthly": yahoo_monthly,
    }, last_complete)

    # Macro frames: live FRED first; BLS tail for unemployment;
    # archived windows as the last resort (never backfilled).
    macro = {}
    arch_macro = macro_from_windows(arch_bundle)
    if fred_unrate is not None:
        macro["unrate"] = fred_unrate
    elif bls_unrate is not None:
        base = arch_macro["unrate"]
        merged = (pl.concat([base, bls_unrate.rename({"value": "value"})])
                  .unique("date", keep="last").sort("date")
                  if base.height else bls_unrate)
        macro["unrate"] = merged
    else:
        macro["unrate"] = arch_macro["unrate"]
    macro["fedfunds"] = (fred_fedfunds if fred_fedfunds is not None
                         else arch_macro["fedfunds"])
    cpi_yoy = monthly.select(["date", "cpi"]).with_columns(
        (pl.col("cpi") / pl.col("cpi").shift(12) - 1).alias("cpi_yoy")
        * 100).select(["date", "cpi_yoy"]).rename({"cpi_yoy": "value"})
    macro["cpi_yoy"] = cpi_yoy

    # ---------------- market episodes ----------------
    crises_out, windows = build_market_episodes(monthly)
    windows = attach_macro_windows(crises_out, windows, macro)

    # ---------------- quarterly ----------------
    fresh_pop = None
    if mw_pop is not None:
        last_q_year = None
        if fred_gdpc1 is not None and fred_gdpc1.height:
            last_q_year = fred_gdpc1["date"].max().year
        elif arch_quarterly is not None and arch_quarterly.height:
            last_q_year = arch_quarterly["date"].max().year
        fresh_pop = _interpolate_population(
            mw_pop, last_year_needed=last_q_year)
    quarterly = assemble_quarterly(arch_quarterly, fred_gdpc1, fresh_pop)

    # ---------------- annual ----------------
    annual = assemble_annual(arch_annual, maddison, mw_gdp, mw_pop)

    # ---------------- GDP episodes ----------------
    usrec_pairs = None
    usrec_ok = False
    if fred_usrec is not None:
        try:
            eps = derive_usrec_episodes(fred_usrec)
            got = [str(e[0])[:7] for e in eps
                   if e[0] and e[0] >= dt.date(1947, 1, 1)]
            if not set(EXPECTED_POST1947_PEAKS) <= set(got):
                raise RuntimeError(
                    "USREC-derived peaks miss expected NBER peaks: "
                    f"{sorted(set(EXPECTED_POST1947_PEAKS) - set(got))}")
            usrec_pairs = [(e[0], e[2]) for e in eps]
            usrec_ok = True
        except Exception as e:  # noqa: BLE001 - keep archived episodes
            statuses["fred_usrec"] = {"status": "error",
                                      "error": f"validation: {str(e)[:160]}"}
    if not usrec_ok and arch_bundle is not None:
        gdp_pairs = [(dt.date.fromisoformat(e["peak_month"]),
                      dt.date.fromisoformat(e["trough_month"]))
                     for e in arch_bundle["gdp_episodes"]["episodes"]]
        hist_pairs = [(dt.date.fromisoformat(e["peak_month"]),
                       dt.date.fromisoformat(e["trough_month"]))
                      for e in arch_bundle["gdp_historical"]["episodes"]]
        bea_pairs = gdp_pairs
        hist_pairs_list = hist_pairs
    elif usrec_pairs is not None:
        bea_pairs = [(p, t) for p, t in usrec_pairs
                     if p >= dt.date(1947, 1, 1)]
        hist_pairs_list = [(p, t) for p, t in usrec_pairs
                           if p < dt.date(1947, 1, 1)]
    else:
        # No USREC and no archive (first build during an outage):
        # the GDP panels stay empty and the meta records the error;
        # the next monthly run retries.
        bea_pairs = []
        hist_pairs_list = []
    gdp_eps, gdp_windows = build_bea_episodes(bea_pairs, quarterly)
    hist_eps, hist_windows = build_hist_episodes(hist_pairs_list, annual)

    validate_package(monthly, crises_out, windows,
                     gdp_eps, gdp_windows, hist_eps, hist_windows)

    # ---------------- representative episodes ----------------
    # NBER (peak, trough) pairs for the GDP anchor: the live USREC
    # derivation when it validated, else the archived GDP episodes
    # (both panels — the 1929 anchor is a pre-1947 pair).
    if usrec_pairs is not None:
        nber_pairs = usrec_pairs
    else:
        nber_pairs = bea_pairs + hist_pairs_list
    if daily is not None:
        rep = build_representative(daily, monthly, quarterly, annual,
                                   macro, nber_pairs)
        validate_representative(rep, daily, monthly)
    elif arch_bundle is not None and "representative" in arch_bundle:
        rep = arch_bundle["representative"]
    else:
        raise RuntimeError(
            "no daily closes (fetch failed, no archive) and no "
            "archived representative section to fall back to")

    # ---------------- current-episode daily facts ----------------
    # From the ASSEMBLED daily frame (archive + fresh fetch), never
    # from the fresh fetch alone: a failed Yahoo fetch must not
    # zero the callout, and a hardcoded value is never used. The
    # daily refresh is what keeps this current on every run.
    current_daily = None
    if daily is not None and crises_out:
        last_row = crises_out[-1]
        if last_row["status"] == "incomplete":
            closes = [(d, v) for d, v in zip(
                daily["date"].to_list(), daily["close"].to_list())]
            rec_d, rec_v = max(closes, key=lambda dv: dv[1])
            post = [(d, v) for d, v in closes if d > rec_d]
            low_d, low_v = min(post, key=lambda dv: dv[1]) if post else (None, None)
            last_d, last_v = closes[-1]
            current_daily = {
                "record_daily_close": rec_v,
                "record_daily_close_date": str(rec_d),
                "latest_daily_close": last_v,
                "latest_daily_close_date": str(last_d),
                "low_since_peak_close": low_v,
                "low_since_peak_close_date": (str(low_d) if low_d else None),
            }
    elif arch_bundle is not None:
        # Failed daily assembly: keep the last archived daily facts.
        old_cur = (arch_bundle.get("meta", {})
                   .get("current_episode") or {})
        current_daily = {
            k: old_cur.get(k) for k in (
                "record_daily_close", "record_daily_close_date",
                "latest_daily_close", "latest_daily_close_date",
                "low_since_peak_close", "low_since_peak_close_date")}

    # ---------------- write the archive ----------------
    monthly.write_csv(data_dir / "monthly.csv")
    quarterly.write_csv(data_dir / "quarterly.csv")
    annual.write_csv(data_dir / "annual_gdp.csv")
    if daily is not None:
        daily.write_csv(data_dir / "daily.csv")

    as_of = str(_month_end(last_complete))
    daily_as_of = (str(daily["date"].max()) if daily is not None
                   else (arch_bundle.get("meta", {}).get("daily_as_of")
                         if arch_bundle else None))
    # USREC coverage: the live fetch's last month when it succeeds;
    # otherwise the last month USREC was verified to cover when the
    # archive was built (the archive's GDP meta as_of). Never the
    # bundle as_of on a failed fetch — that would claim coverage the
    # archive does not have.
    usrec_as_of = None
    if fred_usrec is not None:
        usrec_as_of = str(fred_usrec["date"].max())
    elif arch_bundle is not None:
        usrec_as_of = arch_bundle["gdp_episodes"]["meta"].get("as_of")
    sources = []
    last_obs = {
        "price_nominal": _last_non_null_date(monthly, "price_nominal"),
        "price_daily": daily_as_of,
        "cape": _last_non_null_date(monthly, "cape"),
        "pe_trailing": _last_non_null_date(monthly, "pe_trailing"),
        "cpi": _last_non_null_date(monthly, "cpi"),
        "unrate": _last_non_null_date(macro["unrate"], "value"),
        "fedfunds": _last_non_null_date(macro["fedfunds"], "value"),
        "gdpc1": str(quarterly["date"].max()),
        "population": str(quarterly["date"].max()),
        "usrec": usrec_as_of,
        "gdppc": (str(annual.filter(
            pl.col("gdppc_maddison").is_not_null())["year"].max())
            if annual.height else None),
        "mw_real_gdp": (str(annual.filter(
            pl.col("mw_real_gdp").is_not_null())["year"].max())
            if annual.height else None),
    }
    for s in SOURCES:
        entry = dict(s)
        entry["as_of"] = last_obs.get(s["series"])
        sources.append(entry)
    gdp_sources = []
    for s in GDP_SOURCES:
        entry = dict(s)
        entry["as_of"] = last_obs.get(s["series"])
        gdp_sources.append(entry)
    hist_sources = []
    for s in HIST_SOURCES:
        entry = dict(s)
        entry["as_of"] = last_obs.get(s["series"])
        hist_sources.append(entry)

    current_row = crises_out[-1] if crises_out else None
    current_episode = None
    if current_row is not None and current_row["status"] == "incomplete":
        current_episode = {
            "peak": current_row["peak"],
            "peak_price": monthly.filter(
                pl.col("date") == dt.date.fromisoformat(current_row["peak"])
            )["price_nominal"].item(),
            "latest_complete_month": str(monthly["date"].max()),
            "latest_price": monthly["price_nominal"].tail(1).item(),
            "drawdown_pct_to_date": current_row["depth_pct"],
            "cape_at_peak": current_row["cape_at_peak"],
            "pe_at_peak": current_row["pe_at_peak"],
            "pe_at_peak_estimated": current_row["pe_at_peak_estimated"],
        }
        if current_daily:
            current_episode.update(current_daily)

    pkg = {
        "meta": {
            "as_of": as_of,
            "daily_as_of": daily_as_of,
            "built_at_utc": now,
            "rule": RULE_TEXT,
            "definitions": DEFINITIONS,
            "sources": sources,
            "break_1947": BREAK_1947,
            "rule_misses": RULE_MISSES,
            "unverified": UNVERIFIED,
            "current_episode": current_episode,
        },
        "crises": crises_out,
        "windows": windows,
        "representative": rep,
        "gdp_episodes": {
            "meta": {
                "rule": "Episodes are NBER business-cycle recessions. Peak month = month before FRED USREC first turns 1 in each episode; trough = last recession month. Peak quarter = calendar quarter containing the peak month. Depth = peak-to-trough percent fall in real GDP per capita.",
                "as_of": usrec_as_of,
                "vintage_note": VINTAGE_NOTE,
                "current_episode": (
                    "None: USREC = 0 for the latest months, so the economy "
                    "is not in a recession window at the latest data."
                    if (fred_usrec is not None
                        and fred_usrec["value"].tail(6).max() == 0)
                    else "USREC fetch failed or a recession is in progress; see the meta fetch statuses."),
                "sources": gdp_sources,
            },
            "episodes": gdp_eps,
            "windows": gdp_windows,
        },
        "gdp_historical": {
            "meta": {
                "rule": HIST_RULE,
                "as_of": (str(annual.filter(
                    pl.col("gdppc_maddison").is_not_null())["year"].max())
                    + " (Maddison) / "
                    + str(annual.filter(
                        pl.col("mw_real_gdp").is_not_null())["year"].max())
                    + " (MeasuringWorth)"),
                "break_note": BREAK_1947,
                "sources": hist_sources,
            },
            "episodes": hist_eps,
            "windows": hist_windows,
        },
    }
    (data_dir / "crises.json").write_text(
        _strict_json(_round(pkg)) + "\n")

    # ---------------- meta ----------------
    n_live = sum(1 for v in statuses.values()
                 if v.get("status") == "live")
    n_error = sum(1 for v in statuses.values()
                  if v.get("status") == "error")
    meta = {
        "built_at_utc": now,
        "as_of": as_of,
        "daily_as_of": daily_as_of,
        "cadence": "Daily (08:00 UTC)",
        "n_crises": len(crises_out),
        "n_representative_episodes": len(rep["episodes"]),
        "n_gdp_episodes": len(gdp_eps),
        "n_historical_episodes": len(hist_eps),
        "n_months": monthly.height,
        "n_quarters": quarterly.height,
        "n_annual_years": annual.height,
        "n_daily": daily.height if daily is not None else None,
        "daily_range": ([str(daily["date"].min()), str(daily["date"].max())]
                        if daily is not None else None),
        "monthly_range": [str(monthly["date"].min()),
                          str(monthly["date"].max())],
        "quarterly_range": [str(quarterly["date"].min()),
                            str(quarterly["date"].max())],
        "fetches": statuses,
        "n_live": n_live,
        "n_error": n_error,
        "series": {
            "price_nominal": {
                "source": "Shiller P + multpl + Yahoo",
                "source_url": MULTPL_PRICE_URL,
                "definition": DEFINITIONS["price_nominal"],
                "frequency": "monthly",
                "status": ("error" if all(
                    statuses.get(k, {}).get("status") == "error"
                    for k in ("shiller", "multpl_price", "yahoo"))
                    else "live"),
                "last_observation": last_obs["price_nominal"],
                "n_observations": monthly["price_nominal"].drop_nulls().len(),
            },
            "cape": {
                "source": "Shiller CAPE + multpl",
                "source_url": MULTPL_CAPE_URL,
                "definition": DEFINITIONS["cape"],
                "frequency": "monthly",
                "status": ("error" if all(
                    statuses.get(k, {}).get("status") == "error"
                    for k in ("shiller", "multpl_cape"))
                    else "live"),
                "last_observation": last_obs["cape"],
                "n_observations": monthly["cape"].drop_nulls().len(),
            },
            "pe_trailing": {
                "source": "Shiller P/E + arestockscheap (multpl-collected)",
                "source_url": ASC_PE_URL,
                "definition": DEFINITIONS["pe_trailing"],
                "frequency": "monthly",
                "status": ("error" if all(
                    statuses.get(k, {}).get("status") == "error"
                    for k in ("shiller", "asc_pe"))
                    else "live"),
                "last_observation": last_obs["pe_trailing"],
                "n_observations": monthly["pe_trailing"].drop_nulls().len(),
            },
            "cpi": {
                "source": "Shiller CPI + BLS CPI-U NSA (CUUR0000SA0)",
                "source_url": "https://api.bls.gov/publicAPI/v2/timeseries/data/CUUR0000SA0",
                "definition": "CPI, not seasonally adjusted",
                "frequency": "monthly",
                "status": ("error" if all(
                    statuses.get(k, {}).get("status") == "error"
                    for k in ("shiller", "bls"))
                    else "live"),
                "last_observation": last_obs["cpi"],
                "n_observations": monthly["cpi"].drop_nulls().len(),
            },
            "gdpc1": {
                "source": "FRED GDPC1 (BEA)",
                "source_url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=GDPC1",
                "definition": "Real GDP, billions of chained 2017 dollars, SAAR",
                "frequency": "quarterly",
                "status": statuses.get("fred_gdpc1", {}).get("status", "error"),
                "last_observation": last_obs["gdpc1"],
                "n_observations": quarterly.height,
            },
        },
    }
    (data_dir / "_meta.json").write_text(_strict_json(meta) + "\n")

    # ---------------- site bundle ----------------
    site_json.parent.mkdir(parents=True, exist_ok=True)
    site_json.write_text(_strict_json(_round(pkg)) + "\n")
    json.loads(site_json.read_text())  # strict parse of what is served
    site_meta.parent.mkdir(parents=True, exist_ok=True)
    site_meta.write_text(_strict_json(meta) + "\n")
    print(f"crises: {len(crises_out)} market crises, "
          f"{len(rep['episodes'])} representative episodes, "
          f"{len(gdp_eps)} BEA GDP episodes, "
          f"{len(hist_eps)} historical episodes; "
          f"daily closes through {daily_as_of}; "
          f"live: {n_live} fetches, errors: {n_error}")
    for k, v in statuses.items():
        print(f"  {k}: {v['status']}"
              + (f" — {v['error']}" if v.get("error") else ""))
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", default=str(REPO))
    args = ap.parse_args()
    meta = build(repo=Path(args.repo))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
