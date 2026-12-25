"""Comparing Crises: monthly refresh of the market-crisis dataset.

Fetches every live source (Shiller's ``ie_data.xls``, the multpl
by-month tables, the arestockscheap republication of the multpl
Shiller series, Yahoo Finance daily closes, the BLS public API for
NSA CPI and unemployment, FRED fredgraph CSVs for GDPC1, GDP
(nominal, for the buildout scale block), FEDFUNDS,
UNRATE and USREC, the Maddison Project Database 2023, and the
MeasuringWorth GDP/population exports — all free, no key), archives
the monthly/quarterly/annual series under ``data/crises/``,
recomputes the crisis list from the monthly price series by the
stated rule, builds the normalized windows, and writes:

  data/crises/monthly.csv      (1871-01 to latest complete month)
  data/crises/quarterly.csv    (1947-Q1 to latest quarter)
  data/crises/annual_gdp.csv   (1790 to latest year)
  data/crises/nominal_gdp.csv  (1947-Q1 to latest quarter)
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

Refresh cadence is daily (07:23 UTC, crises.yml); the daily Yahoo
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
from src.crises import path_match, regime  # noqa: E402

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
    "NBER dates come from FRED USREC (which republishes the NBER dates) cross-checked against the published recession list, not from nber.org directly (site down on the build date); the USREC-derived list matches the published list exactly (34 episodes, zero disagreements).",
    "Real GDP per capita is computed, not the FRED series A939RC1Q052SBEA (its fredgraph CSV 404s); no direct validation against the FRED series was possible.",
]


def _month_label(d) -> str:
    return d.strftime("%B %Y")


def data_edges(monthly, today_et) -> dict:
    """Where each monthly series ends at this build, computed rather
    than written into the page: the page's caveats read these, so they
    stay true as the daily runs move the data."""
    def last(col):
        f = monthly.filter(pl.col(col).is_not_null())
        return f["date"].max() if f.height else None
    in_progress = today_et.replace(day=1)
    est = monthly.filter(pl.col("pe_estimated").cast(pl.Int64, strict=False) == 1)
    est_months = sorted(str(d) for d in est["date"].to_list()
                        if d >= dt.date(2023, 7, 1))
    edges = {
        "price_last": str(last("price_nominal")),
        "price_last_value": round(float(monthly.filter(
            pl.col("date") == last("price_nominal"))["price_nominal"].item()), 2),
        "cape_last": str(last("cape")),
        "pe_last": str(last("pe_trailing")),
        "cpi_last": str(last("cpi")),
        "pe_estimated_months": est_months,
        "in_progress_month": str(in_progress),
        "dividend_last": (str(last("dividend"))
                          if "dividend" in monthly.columns
                          and last("dividend") is not None else None),
    }
    return edges


def unverified_items(edges) -> list:
    """UNVERIFIED plus the dated items that move with the data."""
    cape_last = dt.date.fromisoformat(edges["cape_last"])
    nxt = (cape_last.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    inprog = dt.date.fromisoformat(edges["in_progress_month"])
    items = list(UNVERIFIED)
    if nxt < inprog:
        items.insert(1, f"CAPE ends {_month_label(cape_last)}: "
                        f"{_month_label(nxt)} onward had not been "
                        "published in fetchable form at build time, so "
                        "it is null.")
    items.append(f"{_month_label(inprog)} is excluded everywhere "
                 "(in-progress month).")
    return items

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

# Static historical anchors for the "Is this time different?"
# context section. These are history that does not change, so they
# are carried as documented constants, not fetched at every build;
# the live levels they are compared against come from the site's own
# bundles on every run.
#
# High-yield spread anchors: ICE BofA US High Yield Index
# Option-Adjusted Spread (FRED BAMLH0A0HYM2), compiled history.
# FRED now carries only a rolling three-year window for this series
# (since April 2026), so the pre-2023 history cannot be re-fetched
# from FRED at build time; these four anchor points are the
# comparison and the live level comes from the pulse bundle.
CONTEXT_HY_ANCHORS = {
    "jan_2000_pct": 4.78,       # HY OAS, January 2000 (dot-com peak)
    "peak_2000_2002_pct": 11.20,  # HY OAS peak, October 10, 2002
    "jun_2007_low_pct": 2.41,   # HY OAS all-time low, June 1, 2007
    "dec_2008_peak_pct": 21.82,  # HY OAS all-time peak, December 15, 2008
    "mar_2020_pct": 10.87,      # HY OAS, March 23, 2020 (COVID trough)
    "source": ("ICE BofA US High Yield OAS (FRED BAMLH0A0HYM2), "
               "compiled history: January 2000 4.78%; widening to "
               "9.16% by end-2000 and 11.20% on October 10, 2002; "
               "all-time low 2.41% on June 1, 2007; all-time peak "
               "21.82% on December 15, 2008; 10.87% on March 23, 2020."),
}
# Telecom capital spending at the 2000 peak, the comparison for the
# AI buildout's financing shape: Doms (2004), "The Boom and Bust in
# Information Technology Investment", FRBSF Economic Review —
# capital spending by publicly traded US telecom service companies
# rose from $47bn in 1995 to a peak of $121bn in 2000, then fell by
# more than half to $49bn in 2002. Telecom was debt-financed
# (vendor financing alone was at least $25.6bn outstanding at
# end-1999 across nine major vendors).
CONTEXT_TELECOM_2000 = {
    "capex_1995_usd": 47_000_000_000,
    "capex_2000_usd": 121_000_000_000,
    "capex_2002_usd": 49_000_000_000,
    "vendor_financing_1999_usd": 25_600_000_000,
    "source": ("Doms (2004), 'The Boom and Bust in Information "
               "Technology Investment', FRBSF Economic Review: "
               "capital spending by publicly traded US telecom "
               "service companies, $47bn (1995) to $121bn (2000) "
               "to $49bn (2002); vendor financing at least $25.6bn "
               "outstanding at end-1999."),
}
# Top-10 concentration at the 2000 peak, the comparison for how
# much of the index the largest names carry now. No series on this
# site reaches 2000: the equal-weight fund (RSP) began in April
# 2003, the archived RSP/SPY ratio starts in November 2011, the
# constituent-breadth gauges apply today's roster to history, and
# the SPY top-10 gauge is a snapshot series from December 2026.
# The 2000 figures are therefore documented anchors, like the
# telecom figures above, and the live level comes from the site's
# momentum bundle. Two bases differ and the page says so: the 2000
# anchor counts the ten largest companies; the live SPY gauge sums
# the ten largest holding lines, so a company with two listed
# classes (Alphabet) counts once per class and the live figure
# understates the company-basis share. The 2000 weights are also
# full-market-cap weights: S&P moved the index to float-adjusted
# weighting in March-September 2005, which reweights closely held
# companies down. Neither difference is close to the gap between
# the two levels, and the verdict rule (live above the 2000 peak)
# is conservative under the lines basis.
CONTEXT_CONCENTRATION_2000 = {
    "peak_2000_pct": 27.0,   # intra-year peak, about
    "ye_2000_pct": 23.2,     # December 31, 2000
    "source": ("RBC Wealth Management, 'The Great Narrowing: "
               "S&P 500 concentration' (January 22, 2026, FactSet "
               "data): the ten largest companies were about 27% "
               "of the index at the intra-year peak in 2000 and "
               "roughly 23% at the end of 2000; the year-end "
               "figure is 23.2% in McDermott (2017), 'The Myth "
               "of Market Concentration', Pavilion Advisory "
               "Group, Table 1, sourced to Standard & Poor's. "
               "S&P Dow Jones Indices' long quarterly series "
               "(Edwards, 'In the Shadows of Giants', 2026) puts "
               "the top 10 at almost 40% by mid-2025, a level "
               "not seen since the mid-1960s."),
    "caveat": ("The 2000 anchor counts the ten largest companies "
               "on full-market-cap weights (float adjustment "
               "began in 2005); the live figure sums SPY's ten "
               "largest holding lines, which understates the "
               "company-basis share when a company has two "
               "listed classes. Read the gap, not the second "
               "decimal."),
}

# Verdict words the context section may use, in display order.
CONTEXT_VERDICTS = ("similar", "different", "mixed", "unknown")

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


def _curl(url: str, timeout: int = 60, ua: str = None) -> bytes:
    """Fetch url with curl. Follows redirects (-L) and fails on HTTP
    error statuses (-f): without both, a 301 to a moved file (or an
    error page) is silently returned as the body and parsed as data.
    A browser user-agent: several of these hosts serve empty replies
    to bare curl."""
    r = subprocess.run(
        ["curl", "-sS", "-L", "-f", "--max-time", str(timeout),
         "-A", ua or _UA, url],
        capture_output=True,
    )
    if r.returncode != 0 or not r.stdout:
        detail = r.stderr.decode(errors="replace").strip()[:200]
        raise RuntimeError(f"fetch failed for {url}: curl rc={r.returncode}"
                           + (f": {detail}" if detail else ""))
    return r.stdout


def _text_transport(url: str, timeout: int = 60) -> str:
    """_curl as a text transport (for the FRED CSV parser, which takes
    text). FRED's edge resets the HTTP/2 stream for a browser
    user-agent sent without browser headers (curl rc=92 from GitHub's
    runners, 2026-12-11), while the plain curl user-agent the pulse
    fetchers use is served; so FRED gets that one."""
    return _curl(url, timeout=timeout, ua="curl").decode(errors="replace")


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
                "price_real", "pe_estimated", "cape_estimated",
                "dividend"]


def load_archive_monthly(data_dir: Path):
    p = data_dir / "monthly.csv"
    if not p.exists():
        return None
    # Explicit casts: read_csv infers from the first 100 rows, and
    # the cape column is empty for the first 121 months (CAPE starts
    # 1881-01), so it would otherwise come back as String — which
    # then breaks the mixed float/string row assembly once a live
    # fetch overwrites some cape values with floats.
    df = pl.read_csv(p)
    if "dividend" not in df.columns:
        # Archives written before the dividend column existed.
        df = df.with_columns(pl.lit(None).alias("dividend"))
    return df.with_columns(
        pl.col("dividend").cast(pl.Float64, strict=False),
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


def load_archive_nominal_gdp(data_dir: Path):
    p = data_dir / "nominal_gdp.csv"
    if not p.exists():
        return None
    return pl.read_csv(p).with_columns(
        pl.col("date").str.to_date(),
        pl.col("gdp_bn").cast(pl.Float64, strict=False),
    ).drop_nulls("gdp_bn").sort("date")


def assemble_nominal_gdp(archive, fresh):
    """Archive nominal GDP + fresh FRED GDP fetch -> quarterly frame
    (billions of dollars, SAAR). Fresh rows overwrite archived rows
    on the same date (GDP is revised; the fresh vintage wins). A
    failed fetch leaves the archive untouched."""
    rows = {}
    if archive is not None:
        for d, v in zip(archive["date"].to_list(),
                        archive["gdp_bn"].to_list()):
            if v is not None:
                rows[d] = float(v)
    if fresh is not None:
        for d, v in zip(fresh["date"].to_list(),
                        fresh["value"].to_list()):
            if v is not None:
                rows[d] = float(v)
    dates = sorted(rows)
    return pl.DataFrame({"date": dates,
                         "gdp_bn": [rows[d] for d in dates]})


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
            if r["D"] is not None:
                row["dividend"] = r["D"]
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
        pl.col("dividend").cast(pl.Float64),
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


def total_return_index(prices, dividends):
    """Monthly total-return index with dividends reinvested.

    Shiller's D is the annual dividend rate, so a month pays D/12:
    tr[t] = tr[t-1] * (P[t] + D[t]/12) / P[t-1], tr[0] = P[0]. After
    the last published dividend, D is held at its last value and those
    months are flagged as estimated. Returns (tr, estimated, last_idx)
    or None when no dividend is known at all."""
    known = [i for i, d in enumerate(dividends) if d is not None]
    if not known:
        return None
    first, last = known[0], known[-1]
    tr = [None] * len(prices)
    est = [False] * len(prices)
    tr[first] = prices[first]
    d_last = dividends[last]
    for t in range(first + 1, len(prices)):
        d = dividends[t]
        if d is None:
            if t > last:
                d, est[t] = d_last, True
            else:
                d = 0.0
        tr[t] = tr[t - 1] * (prices[t] + d / 12) / prices[t - 1]
    return tr, est, last


def tr_episode(tr, est, pi, ti, is_cur):
    """Depth and months to regain on the total-return index, measured
    from the price peak month `pi`. The low is the lowest total-return
    month from the peak to the price trough `ti` (to the data end for
    the open episode); months to regain count to the first month after
    that low with the index back at its peak-month level. Searching
    from the low, not the peak, matters when dividends lift the index
    just after the peak before the fall (1937)."""
    if tr is None or pi >= len(tr) or tr[pi] is None:
        return None
    base = tr[pi]
    stop = ti if ti is not None else len(tr) - 1
    lo_i = min(range(pi, stop + 1), key=lambda j: tr[j])
    regain = next((j for j in range(lo_i + 1, len(tr)) if tr[j] >= base), None)
    end = regain if regain is not None else len(tr) - 1
    return {
        "depth_pct_tr": round((base - tr[lo_i]) / base * 100, 2),
        "months_to_regain_peak_tr": (regain - pi) if regain is not None else None,
        "regain_status_tr": ("regained" if regain is not None
                             else "incomplete" if is_cur else "not yet"),
        "dividends_estimated": any(est[pi:end + 1]),
    }


def build_market_episodes(monthly):
    """Monthly frame -> (crisis rows, windows) in the archive shape."""
    prices = monthly["price_nominal"].to_list()
    dates = monthly["date"].to_list()
    raw = derive_crises(prices, dates)
    divs = (monthly["dividend"].to_list() if "dividend" in monthly.columns
            else [None] * len(prices))
    tri = total_return_index(prices, divs)
    tr, tr_est = (tri[0], tri[1]) if tri else (None, None)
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
        trx = tr_episode(tr, tr_est, pi, c["trough_idx"], is_cur)
        crises_out[-1].update(trx or {
            "depth_pct_tr": None, "months_to_regain_peak_tr": None,
            "regain_status_tr": None, "dividends_estimated": None})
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
# "Is this time different?" — the context section
# ----------------------------------------------------------------------


def _ctx_monthly(monthly, month, col):
    """Level of `col` at the first of `month` (a dt.date), or None."""
    row = monthly.filter(pl.col("date") == month)
    if row.height == 0:
        return None
    v = row[col].item()
    return None if v is None else round(float(v), 2)


def _ctx_monthly_flag(monthly, month, col):
    row = monthly.filter(pl.col("date") == month)
    if row.height == 0:
        return False
    v = row[col].item()
    return bool(v)


def _ctx_last_at_or_before(months, vals, target):
    """Last value at or before fractional month `target`, or None.

    None when the window does not reach `target` at all: for the
    current episode, whose window ends at month +2.1, a +12-month
    lookup must not return the latest value as if it were the
    +12-month value."""
    if not months or max(months) < target:
        return None
    best = None
    for m, v in zip(months, vals):
        if m <= target and v is not None:
            best = v
    return best


def _ctx_min_in(months, vals, lo, hi):
    """Minimum value in fractional months [lo, hi], or None."""
    seen = [v for m, v in zip(months, vals)
            if lo <= m <= hi and v is not None]
    return min(seen) if seen else None


def _ctx_gdp_at(months, vals, target):
    """Value at the exact month offset `target`, or None."""
    for m, v in zip(months, vals):
        if m == target:
            return v
    return None


def _ctx_pct1(v):
    return None if v is None else round(float(v), 1)


def _ctx_bn(usd):
    """Dollars -> $bn, one decimal."""
    return None if usd is None else round(usd / 1e9, 1)


_MONTHS_SHORT = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul",
                 "Aug", "Sep", "Oct", "Nov", "Dec")


def _ctx_short_date(iso):
    """'2026-12-09' -> 'Dec 9'."""
    d = dt.date.fromisoformat(iso)
    return f"{_MONTHS_SHORT[d.month - 1]} {d.day}"


def _ctx_month_label(d):
    """A first-of-month date -> 'Nov 2026'."""
    return f"{_MONTHS_SHORT[d.month - 1]} {d.year}"


def _ctx_direction(new, old):
    """'rising' / 'falling' / 'unchanged' for new vs old, or None."""
    if new is None or old is None:
        return None
    if new > old:
        return "rising"
    if new < old:
        return "falling"
    return "unchanged"


def _pulse_series(repo, key, component=None):
    """Daily history of one pulse-bundle indicator, or None.

    The pulse _meta.json carries only the latest value; the full
    daily series lives in docs/data/pulse.json. None when the file
    is missing or has no such series — callers then show the
    current value without history rather than inventing one."""
    try:
        full = json.loads((repo / "docs" / "data" / "pulse.json").read_text())
    except Exception:  # noqa: BLE001 - missing bundle, no history
        return None
    for seg in full.get("segments", []):
        for ind in seg.get("indicators", []):
            if ind.get("key") == key:
                return [(pt["date"], round(float(pt["value"]), 3))
                        for pt in (ind.get("series") or [])
                        if pt.get("value") is not None
                        and (component is None
                             or pt.get("component") == component)]
    return None


def _pulse_hy_series(repo):
    series = _pulse_series(repo, "hy_oas")
    if series is None:
        return None
    return [(d, round(v, 2)) for d, v in series]


def _fastest_rise(series, need):
    """Fastest rise of at least `need` in a [(date, value)] series.

    Returns {days, from_date, from_value, to_date, to_value} for
    the shortest calendar span over which the series rose by at
    least `need`, or None when it never has in the window the
    bundle carries. The scan is O(n^2) on a three-year daily
    series, which is small; the inner loop breaks at the first
    print that clears the bar, so each start costs only its own
    span."""
    if not series or need is None or need <= 0:
        return None
    best = None
    for i, (d0, v0) in enumerate(series):
        start = dt.date.fromisoformat(d0)
        for d1, v1 in series[i + 1:]:
            if v1 - v0 >= need:
                days = (dt.date.fromisoformat(d1) - start).days
                if best is None or days < best["days"]:
                    best = {"days": days, "from_date": d0,
                            "from_value": v0, "to_date": d1,
                            "to_value": v1}
                break
    return best


def _percentile(values, q):
    """The q-th percentile (0..1) of a non-empty list, nearest
    rank on the sorted values — stated plainly so the number on
    the page can be re-derived by hand from the bundle."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[int(q * (len(ordered) - 1))]


def _series_at_or_before(series, target_iso):
    """Last (date, value) in a [(date, value)] series at or before
    target_iso, or None."""
    best = None
    for d, v in series:
        if d <= target_iso:
            best = (d, v)
    return best


def _top_line_headline(n_fired, val_verdict):
    """The top-line headline from the marker count and the valuation
    verdict — the whole answer rule in one place, so the builder
    and the validator cannot drift apart."""
    if n_fired == 3:
        return "Headed for trouble."
    if n_fired == 2:
        return "Trouble is building."
    if n_fired == 1:
        return "One warning sign has fired."
    if val_verdict == "similar":
        return "Expensive, but no crash signal yet."
    if val_verdict == "mixed":
        return "No crash signal yet — expensive, not extreme."
    return "No crash signal yet."


# The "what changed" motion note under the top-line answer: how the
# current episode itself has moved since a week ago. The word follows
# the week's change in depth vs the peak (percentage points): at
# least half a point deeper is deepening, at least half a point
# shallower is recovering, anything between is stalling. Half a
# point is a stated convention: smaller weekly moves are ordinary
# noise at this depth, larger ones change how far into the fall the
# market is. The low since the peak is reported beside the word, so
# a week that set a new low but closed higher says both things.
MOTION_THRESHOLD_PP = 0.5
MOTION_WORDS = ("deepening", "stalling", "recovering")


def _motion_word(week_change_pp):
    """'deepening' / 'stalling' / 'recovering' from the week's
    change in depth vs the peak, in percentage points (negative =
    deeper). One place for the rule, so the builder and the
    validator cannot drift apart."""
    if week_change_pp <= -MOTION_THRESHOLD_PP:
        return "deepening"
    if week_change_pp >= MOTION_THRESHOLD_PP:
        return "recovering"
    return "stalling"


def _what_changed_note(series, peak_date, peak_close, latest_date):
    """The motion note from the daily closes.

    `series` is [(date, close)] sorted by date (the daily archive /
    assembled daily frame). Depth is percent change vs the peak
    close (0 at the peak), now, a week ago (last close at or before
    seven days before the latest), and a month ago (thirty days,
    the dashboard's month convention). The low is the minimum close
    from the peak date to the latest close, with the same low as it
    stood a week ago, so "the low moved this week" is a comparison,
    not an impression. No answer history is reconstructed: the
    monthly markers carry no publication vintage in the archive, so
    last week's headline cannot be rebuilt honestly from it."""
    def at_or_before(target):
        best = None
        for d, v in series:
            if d <= target:
                best = (d, v)
        return best

    def entry(pair):
        d, v = pair
        return {"date": str(d), "close": round(float(v), 2),
                "depth_pct": round((v / peak_close - 1) * 100, 2)}

    def signed(v):
        return f"{v:+.1f}%".replace("-", "\u2212").replace("+", "")

    now_pair = at_or_before(latest_date)
    week_pair = at_or_before(latest_date - dt.timedelta(days=7))
    month_pair = at_or_before(latest_date - dt.timedelta(days=30))
    if now_pair is None or week_pair is None or month_pair is None:
        raise RuntimeError(
            "what changed: daily closes do not reach a week and a "
            "month before the latest close")
    now, week, month = entry(now_pair), entry(week_pair), entry(month_pair)
    week_change = round(now["depth_pct"] - week["depth_pct"], 2)
    month_change = round(now["depth_pct"] - month["depth_pct"], 2)
    word = _motion_word(week_change)
    since_peak = [(d, v) for d, v in series
                  if peak_date <= d <= now_pair[0]]
    if not since_peak:
        raise RuntimeError(
            "what changed: no daily closes from the peak date to "
            "the latest close")
    low = entry(min(since_peak, key=lambda kv: kv[1]))
    week_cutoff = latest_date - dt.timedelta(days=7)
    low_week_seg = [(d, v) for d, v in since_peak if d <= week_cutoff]
    low_week = (entry(min(low_week_seg, key=lambda kv: kv[1]))
                if low_week_seg else None)
    low_moved = (low_week is not None
                 and low["close"] < low_week["close"])
    if word == "deepening":
        change_frag = f"{abs(week_change):.1f}pp deeper than a week ago"
    elif word == "recovering":
        change_frag = f"{abs(week_change):.1f}pp shallower than a week ago"
    else:
        change_frag = (f"within {MOTION_THRESHOLD_PP:.1f}pp of a week "
                       f"ago ({abs(week_change):.1f}pp)")
    if low_moved:
        low_frag = (f"The low since the peak moved this week, to "
                    f"{signed(low['depth_pct'])} on "
                    f"{_ctx_short_date(low['date'])} (from "
                    f"{signed(low_week['depth_pct'])} on "
                    f"{_ctx_short_date(low_week['date'])}).")
    elif low_week is not None:
        low_frag = (f"The low since the peak has not moved this "
                    f"week: {signed(low['depth_pct'])} on "
                    f"{_ctx_short_date(low['date'])}.")
    else:
        low_frag = (f"The low since the peak is "
                    f"{signed(low['depth_pct'])} on "
                    f"{_ctx_short_date(low['date'])}.")
    if now["depth_pct"] == 0.0:
        # The latest close is itself a new record: the peak moved.
        text = (f"What changed: the market closed at a new record on "
                f"{_ctx_short_date(now['date'])}, so the peak moved "
                f"there; the old fall is over.")
    else:
        text = None
    text = text or (f"What changed: the fall is {word} \u2014 "
            f"{signed(now['depth_pct'])} vs the peak now "
            f"({_ctx_short_date(now['date'])}), "
            f"{signed(week['depth_pct'])} a week ago "
            f"({_ctx_short_date(week['date'])}), "
            f"{signed(month['depth_pct'])} a month ago "
            f"({_ctx_short_date(month['date'])}), {change_frag}. "
            f"{low_frag}")
    return {
        "text": text,
        "word": word,
        "threshold_pp": MOTION_THRESHOLD_PP,
        "as_of": now["date"],
        "peak_date": str(peak_date),
        "peak_close": round(float(peak_close), 2),
        "now": now,
        "week_ago": week,
        "month_ago": month,
        "week_change_pp": week_change,
        "month_change_pp": month_change,
        "low": low,
        "low_week_ago": low_week,
        "low_moved_week": low_moved,
    }


# The 2022 false alarm: the comparison episode that is deliberately
# NOT one of the seven charted episodes (see REP_EXCLUDED_2022). Its
# peak is determined the same way as the charted episodes' peaks —
# the maximum daily close inside a calendar search window spanning
# the run-up — and its trough is the minimum close after the peak
# before the price regains the peak.
FALSE_ALARM_2022_SEARCH = (dt.date(2021, 1, 1), dt.date(2022, 12, 31))
FALSE_ALARM_VERDICTS = ("like_2022", "like_2000_2007", "mixed")


def _ctx_long_date(iso):
    """'2022-01-03' -> 'Jan 3, 2022'."""
    d = dt.date.fromisoformat(iso)
    return f"{_MONTHS_SHORT[d.month - 1]} {d.day}, {d.year}"


def _false_alarm_nearest(current, v2022, v2000, v2007):
    """Which side a nearest-distance mark points to: the current
    value against 2022's, and against the nearer of 2000/2007.
    'unknown' when any input is missing."""
    if None in (current, v2022, v2000, v2007):
        return "unknown"
    if abs(current - v2022) <= min(abs(current - v2000),
                                   abs(current - v2007)):
        return "like_2022"
    return "like_2000_2007"


def _false_alarm_verdict(marks):
    """The 2022 verdict from its six marks: majority of the marks
    that point somewhere; a tie (or no mark pointing anywhere) is
    mixed. One place for the rule, so the builder and the
    validator cannot drift apart."""
    n22 = sum(1 for m in marks if m["points_to"] == "like_2022")
    ncrash = sum(1 for m in marks
                 if m["points_to"] == "like_2000_2007")
    if n22 > ncrash:
        verdict = "like_2022"
    elif ncrash > n22:
        verdict = "like_2000_2007"
    else:
        verdict = "mixed"
    return verdict, n22, ncrash


def _scale_interpretation(capex_pct, telecom_pct):
    """The one-sentence scale reading, by a stated rule: compare the
    AI capex share of GDP with the 2000 telecom capex share of GDP,
    both computed the same way. Larger, smaller, or the same (within
    0.05pp) — never a hardcoded judgement."""
    ratio = capex_pct / telecom_pct
    if capex_pct > telecom_pct + 0.05:
        word = "a larger"
    elif capex_pct < telecom_pct - 0.05:
        word = "a smaller"
    else:
        word = "about the same"
    return (f"On the same scale, today's AI capex is {word} claim on "
            f"the economy than telecom capex was at its 2000 peak — "
            f"{capex_pct:.2f}% of GDP against {telecom_pct:.2f}% "
            f"({ratio:.1f} times the share) — so in GDP terms the "
            f"buildout is "
            f"{'already bigger than' if word == 'a larger' else 'not yet bigger than' if word == 'a smaller' else 'about the size of'} "
            f"the telecom boom, whatever the funding difference.")


def _buildout_scale(financing, nominal_gdp):
    """The AI buildout on denominators a reader can judge: capex and
    commitments as shares of nominal GDP, and the 2000 telecom
    buildout on the same scale.

    Denominators: nominal GDP is FRED series GDP (BEA, billions of
    dollars, SAAR), archived in data/crises/nominal_gdp.csv and
    re-fetched at every build. Today's shares use the latest
    published quarter's SAAR level — one year's GDP at that
    quarter's pace. The 2000 share uses the mean of the four 2000
    quarters (each SAAR), which is 2000 annual GDP, against the
    Doms (2004) telecom capex figure already carried in
    CONTEXT_TELECOM_2000. Capex is a trailing-twelve-month flow, so
    its share is flow over flow; commitments are a multi-year stock
    of obligations, so their share is a stock measured against one
    year's GDP, not annual spending — the block says so.

    No share of market value is computed: the AI financing bundle
    carries no firm market capitalisations and the pulse bundle's
    S&P 500 series is an index level, not a market cap, so there is
    no honest market-value denominator in the repo. The block states
    that plainly instead of importing an aggregator number."""
    if nominal_gdp is None or nominal_gdp.height == 0:
        raise RuntimeError(
            "nominal GDP archive missing: cannot build the scale "
            "block (data/crises/nominal_gdp.csv)")
    dates = nominal_gdp["date"].to_list()
    vals = nominal_gdp["gdp_bn"].to_list()
    gdp_date, gdp_bn = dates[-1], float(vals[-1])
    q2000 = [float(v) for d, v in zip(dates, vals) if d.year == 2000]
    if len(q2000) != 4:
        raise RuntimeError(
            f"nominal GDP archive has {len(q2000)} quarters for "
            "2000, expected 4")
    gdp_2000_bn = sum(q2000) / 4
    capex_bn = financing["fed7_capex_ttm_bn"]
    commitments_bn = financing["ecb8_off_balance_sheet_bn"]
    telecom_bn = financing["telecom_2000"]["capex_2000_bn"]
    capex_pct = capex_bn / gdp_bn * 100
    commitments_pct = commitments_bn / gdp_bn * 100
    telecom_pct = telecom_bn / gdp_2000_bn * 100
    return {
        "gdp_bn": round(gdp_bn, 1),
        "gdp_date": str(gdp_date),
        "gdp_quarter": (f"{gdp_date.year}-Q"
                        f"{(gdp_date.month - 1) // 3 + 1}"),
        "gdp_source": ("FRED GDP (BEA nominal GDP, billions of "
                       "dollars, SAAR, via FRED fredgraph CSV)"),
        "gdp_source_url": ("https://fred.stlouisfed.org/graph/"
                           "fredgraph.csv?id=GDP"),
        "capex_bn": capex_bn,
        "capex_pct_gdp": round(capex_pct, 2),
        "commitments_bn": commitments_bn,
        "commitments_pct_gdp": round(commitments_pct, 2),
        "telecom_capex_bn": telecom_bn,
        "telecom_gdp_bn": round(gdp_2000_bn, 1),
        "telecom_gdp_year": 2000,
        "telecom_pct_gdp": round(telecom_pct, 2),
        "telecom_source": financing["telecom_2000"]["source"],
        "capex_share_vs_telecom": round(capex_pct / telecom_pct, 2),
        "interpretation": _scale_interpretation(capex_pct,
                                                telecom_pct),
        "caveat": ("Capex is a trailing-twelve-month flow; "
                   "commitments are a stock of multi-year "
                   "obligations, so their share measures the stock "
                   "against one year's GDP, not one year of "
                   "spending."),
        "market_cap_note": ("No share of market value is shown: "
                            "the AI financing bundle carries no "
                            "firm market capitalisations and the "
                            "pulse bundle's S&P 500 series is an "
                            "index level, not a market cap, so the "
                            "site has no honest market-value "
                            "denominator."),
    }


def build_context(rep, monthly, repo, current_episode, as_of, daily_as_of,
                  daily=None, macro_frames=None, nominal_gdp=None):
    """Representative episodes + monthly frame + the site's AI
    financing and pulse bundles -> the `context` bundle section for
    the "Is this time different?" part of the page.

    Every number is computed here from the assembled frames and the
    bundles in the tree (docs/data/ai_financing.json,
    docs/data/pulse/_meta.json, docs/data/momentum.json); the AI
    aggregates are re-derived from the per-firm stack and checked
    against the bundle's own aggregates, and a mismatch raises
    (the caller falls back to the archived context). Nothing is
    hardcoded except the documented historical anchors in
    CONTEXT_HY_ANCHORS, CONTEXT_TELECOM_2000 and
    CONTEXT_CONCENTRATION_2000, which are history that does not
    change.

    Verdict rules, stated so the page can be checked against them:
    - valuation: current CAPE at the market-peak month vs the
      highest completed episode's: >= 90% -> similar; 75-90% ->
      mixed; below 75% -> different.
    - depth: the nearest analogue is the episode whose low in months
      0..2 is closest to the current episode's; the verdict is
      always mixed — a fall of this size two months in is consistent
      with both the worst slow grinds and a routine correction.
    - earnings: the current trailing P/E has fallen since the peak
      month (multiple compression) -> different from 2007, where the
      P/E rose from the peak because earnings collapsed faster than
      prices; risen -> similar to 2007.
    - financing: aggregate capex below annual operating cash flow
      with positive free cash flow -> mixed (cash-flow funded in
      aggregate, but commitments are several times annual cash flow
      and some firms are already FCF-negative); capex at or above
      cash flow -> similar to 2000's debt-funded boom.
    - concentration: live SPY top-10 weight above the 2000
      intra-year peak anchor (about 27%) -> different (more
      concentrated than 2000); at or below it -> similar. The
      live gauge sums holding lines, not companies, so it
      understates the company-basis share; the rule is
      conservative under that basis.
    - funding: HY OAS below 5% -> different (no stress priced);
      5-8% -> mixed; above 8% -> similar (stress priced).
    - macro: unemployment and CPI YoY at the peak within 1pp and
      0.5pp of the dot-com peak's -> similar; one of the two within
      -> mixed; neither -> different.
    - recovery: always unknown — the range of what followed a fall
      of this size is the honest statement, not a forecast.
    The "three markers" are computed, not asserted: a rising P/E
    (latest P/E above the peak month's), HY OAS above 5%, and
    unemployment more than 0.5pp above its peak-month level.

    The top-line answer follows from the markers and the valuation
    verdict only: three markers fired -> "Headed for trouble.";
    two -> "Trouble is building."; one -> "One warning sign has
    fired."; none fired -> "No crash signal yet", qualified by how
    expensive the market is (valuation similar: "Expensive, but no
    crash signal yet."; mixed: "No crash signal yet — expensive,
    not extreme."). The deciding numbers (depth vs peak, HY OAS,
    P/E direction) ride in the answer sentence, so the answer is
    checkable at a glance. The marker dashboard shows, per marker,
    the current value, its threshold, fired-or-not, and recent
    direction — a week and a month ago for HY OAS (daily series in
    the pulse bundle), a month ago for P/E and unemployment (monthly
    series, so no weekly value).

    Directly under the answer box, the "what changed" note says how
    the current episode itself has moved: depth vs the peak now, a
    week ago, and a month ago from the daily closes, whether the low
    since the peak moved this week, and one word for the motion —
    deepening, stalling, or recovering — from the week's depth
    change against a stated half-point threshold (see
    _motion_word). It covers the market's own path only; the
    markers' motion is the dashboard's, and no answer history is
    reconstructed, because the monthly markers carry no publication
    vintage in the archive.

    The "what would change the answer" block lists the conditions
    under which the current episode would start to look like a
    real crash path, each with its current value, trigger value,
    distance to the trigger, and what firing would mean: the three
    markers (with their distances — HY OAS in basis points plus
    the fastest widening of that size in the pulse bundle's daily
    history, P/E in points and percent, unemployment in
    percentage points), depth itself (the 20% bear-market line,
    the price level it is, and when the completed episodes
    crossed it and what followed), the OFR Financial Stress Index
    (trigger 0, its average-stress level, with stressed values
    from the pulse bundle's own history back to 2000), and the AI
    financing trigger (aggregate capex reaching operating cash
    flow — the financing verdict's own rule; guidance cuts and
    commitment defaults are not in any bundle the site tracks, so
    that condition is stated qualitatively and said to be so).
    The two halted CP spreads are never used as live triggers.
    A fired condition says so in its row, and the block's intro
    counts fired markers exactly as the top-line rule does.

    The buildout scale block (inside the financing dimension)
    puts the dollar figures on denominators: Fed-seven capex and
    ECB-eight commitments as shares of the latest quarter's nominal
    GDP (FRED GDP, SAAR), and 2000 telecom capex as a share of 2000
    annual GDP (mean of the four SAAR quarters), both shares
    computed the same way. The interpretation sentence follows a
    stated rule — larger, smaller, or about the same claim on GDP
    than telecom's, within 0.05pp counting as the same. No market-
    value share is computed, because no bundle carries a market
    capitalisation; the block says so.

    The "2022 false alarm" block puts 2022 — the recent fall that
    recovered without a recession, deliberately not one of the
    seven charted episodes — next to the current episode and next
    to 2000/2007 on the marks that decided the outcome. Its peak
    is the maximum daily close in 2021-01-01..2022-12-31 from the
    daily archive; trough, depth, and regain follow the charted
    episodes' definitions. Six marks, each pointing to 2022, to
    2000/2007, or unknown: valuation (nearest CAPE at the peak
    month), depth at month +2 (nearest), earnings (trailing P/E
    compressing since the peak month -> 2022, rising -> 2007's
    signature), credit (HY OAS below 5% -> no stress priced, the
    2022 outcome; at or above 5% -> the crash path; 2022's own
    spread is not in the bundle, whose HY history starts in 2023,
    so this mark is against the stress threshold, not against a
    2022 level, and the table says so), unemployment (rise of
    more than 0.5pp from the peak month -> the crash path,
    otherwise 2022), and macro backdrop (nearest CPI YoY at the
    peak month). The verdict is the majority of the marks that
    point somewhere; a tie is mixed, with the marks on each side
    named. It recomputes at every build; nothing is hardcoded."""
    episodes = rep["episodes"]
    windows = rep["windows"]
    current = next(e for e in episodes if e["status"] == "incomplete")
    completed = [e for e in episodes if e["status"] == "complete"]
    cur_w = windows[current["id"]]
    cur_daily = cur_w["daily"]
    peak_month = dt.date.fromisoformat(
        current["peak_date"]).replace(day=1)

    # --- the current episode's daily facts (from the meta block,
    # computed in build() from the assembled daily frame) ---
    latest_close = current_episode["latest_daily_close"]
    latest_date = current_episode["latest_daily_close_date"]
    low_close = current_episode["low_since_peak_close"]
    low_date = current_episode["low_since_peak_close_date"]
    peak_close = current_episode["record_daily_close"]
    if low_close is None:
        # The latest close is a new record: there is no close after
        # the peak yet, so the low since the peak is the peak itself.
        low_close, low_date = peak_close, current["peak_date"]
    months_in = round(
        (dt.date.fromisoformat(latest_date)
         - dt.date.fromisoformat(current["peak_date"])).days
        / MEAN_MONTH_DAYS, 1)
    cur_block = {
        "label": current["label"],
        "peak_date": current["peak_date"],
        "peak_close": peak_close,
        "latest_date": latest_date,
        "latest_close": latest_close,
        "drawdown_pct": _ctx_pct1(
            (latest_close / peak_close - 1) * 100),
        "low_date": low_date,
        "low_close": low_close,
        "low_pct": _ctx_pct1((low_close / peak_close - 1) * 100),
        "months_since_peak": months_in,
    }

    # --- valuation: CAPE and trailing P/E at the market-peak month,
    # and at each series' own peak month ---
    val_eps = []
    for ep in episodes:
        pm = dt.date.fromisoformat(ep["peak_date"]).replace(day=1)
        own = ep["monthly_peak_months"]
        cape_own = None
        pe_own = None
        if own.get("cape"):
            cape_own = _ctx_monthly(
                monthly, dt.date.fromisoformat(own["cape"]), "cape")
        if own.get("pe"):
            pe_own = _ctx_monthly(
                monthly, dt.date.fromisoformat(own["pe"]),
                "pe_trailing")
        val_eps.append({
            "id": ep["id"],
            "label": ep["label"],
            "cape_at_market_peak": _ctx_monthly(monthly, pm, "cape"),
            "pe_at_market_peak": _ctx_monthly(
                monthly, pm, "pe_trailing"),
            "pe_at_market_peak_estimated": _ctx_monthly_flag(
                monthly, pm, "pe_estimated"),
            "cape_at_own_peak": cape_own,
            "pe_at_own_peak": pe_own,
        })
    cur_val = val_eps[-1]
    # A new record in a month whose CAPE / P/E is not published yet
    # leaves the peak-month level null. Use the latest published level
    # before it, and say which month it is.
    for col, key in (("cape", "cape_at_market_peak"),
                     ("pe_trailing", "pe_at_market_peak")):
        cur_val[key.replace("at_market_peak", "month")] = None
        if cur_val[key] is None:
            pm = dt.date.fromisoformat(
                current["peak_date"]).replace(day=1)
            prior = monthly.filter((pl.col("date") <= pm)
                                   & pl.col(col).is_not_null())
            if prior.height:
                last = prior.sort("date").tail(1)
                cur_val[key] = round(float(last[col].item()), 2)
                cur_val[key.replace("at_market_peak", "month")] = str(
                    last["date"].item())
    top_cape = max((e for e in val_eps[:-1]),
                   key=lambda e: e["cape_at_market_peak"] or -1)
    ratio = (cur_val["cape_at_market_peak"]
             / top_cape["cape_at_market_peak"])
    if ratio >= 0.90:
        val_verdict = "similar"
    elif ratio >= 0.75:
        val_verdict = "mixed"
    else:
        val_verdict = "different"
    capes = sorted((e["cape_at_market_peak"] for e in val_eps
                    if e["cape_at_market_peak"] is not None),
                   reverse=True)
    pes = sorted((e["pe_at_market_peak"] for e in val_eps
                  if e["pe_at_market_peak"] is not None),
                 reverse=True)
    valuation = {
        "episodes": val_eps,
        "current_cape_rank": capes.index(
            cur_val["cape_at_market_peak"]) + 1,
        "current_pe_rank": pes.index(
            cur_val["pe_at_market_peak"]) + 1,
        "highest_cape": {"label": top_cape["label"],
                         "value": top_cape["cape_at_market_peak"]},
        "cape_ratio_to_highest": round(ratio, 2),
        "verdict": val_verdict,
    }

    # --- depth and speed so far: daily value at month +2 and the low
    # in months 0..2, per episode ---
    depth_eps = []
    for ep in episodes:
        w = windows[ep["id"]]["daily"]
        depth_eps.append({
            "id": ep["id"],
            "label": ep["label"],
            "at_month_2": _ctx_pct1(_ctx_last_at_or_before(
                w["months"], w["nominal"], 2.0)),
            "low_0_to_2": _ctx_pct1(_ctx_min_in(
                w["months"], w["nominal"], 0.0, 2.0)),
        })
    cur_depth = depth_eps[-1]
    nearest = min(
        (e for e in depth_eps[:-1] if e["low_0_to_2"] is not None),
        key=lambda e: abs(e["low_0_to_2"] - cur_depth["low_0_to_2"]))
    depth = {
        "episodes": depth_eps,
        "nearest_analogue": nearest["id"],
        "nearest_analogue_label": nearest["label"],
        "verdict": "mixed",
    }

    # --- earnings: trailing P/E at the peak month, one and two months
    # on, and a year on; the current episode's latest P/E ---
    earn_eps = []
    for ep in episodes:
        pm = dt.date.fromisoformat(ep["peak_date"]).replace(day=1)
        earn_eps.append({
            "id": ep["id"],
            "label": ep["label"],
            "pe_at_peak": _ctx_monthly(monthly, pm, "pe_trailing"),
            "pe_at_month_1": _ctx_monthly(
                monthly, _add_months(pm, 1), "pe_trailing"),
            "pe_at_month_2": _ctx_monthly(
                monthly, _add_months(pm, 2), "pe_trailing"),
            "pe_at_month_12": _ctx_monthly(
                monthly, _add_months(pm, 12), "pe_trailing"),
        })
    cur_earn = earn_eps[-1]
    if cur_earn["pe_at_peak"] is None and cur_val["pe_at_market_peak"] is not None:
        # Peak month's P/E not published yet: the valuation block's
        # latest published level (see pe_month there).
        cur_earn["pe_at_peak"] = cur_val["pe_at_market_peak"]
    pe_latest = None
    pe_latest_date = None
    pe_latest_est = False
    dates = monthly["date"].to_list()
    pes_list = monthly["pe_trailing"].to_list()
    est_list = monthly["pe_estimated"].to_list()
    for d, v, f in zip(dates, pes_list, est_list):
        if v is not None:
            pe_latest = round(float(v), 2)
            pe_latest_date = str(d)
            pe_latest_est = bool(f)
    pe_change = ((pe_latest - cur_earn["pe_at_peak"])
                 / cur_earn["pe_at_peak"] * 100
                 if pe_latest is not None
                 and cur_earn["pe_at_peak"] is not None else None)
    earnings = {
        "episodes": earn_eps,
        "current": {
            "pe_at_peak": cur_earn["pe_at_peak"],
            "pe_latest": pe_latest,
            "pe_latest_date": pe_latest_date,
            "pe_latest_estimated": pe_latest_est,
            "change_pct": _ctx_pct1(pe_change),
        },
        # 2007 is the reference for the earnings-collapse case: its
        # P/E rose from the peak because earnings fell faster than
        # prices.
        "reference_2007": next(e for e in earn_eps
                               if e["id"] == "r2007"),
        "verdict": "different" if (pe_change is not None
                                   and pe_change < 0) else "similar",
    }

    # --- what is being financed: the AI buildout, re-derived from
    # the site's AI financing bundle ---
    ai_path = repo / "docs" / "data" / "ai_financing.json"
    ai = json.loads(ai_path.read_text())
    stack = {row["firm"]: row for row in ai["latest_stack"]}
    fed7 = ai["aggregates"]["latest_fed7"]["firms_in_universe"]
    ecb8 = ai["aggregates"]["latest_ecb8"]["firms_in_universe"]

    def _rederive(firms):
        tot = {"leases_not_yet_commenced": 0.0,
               "purchase_take_or_pay": 0.0,
               "guarantees_max": 0.0,
               "ocf_ttm_usd": 0.0,
               "capex_ttm_usd": 0.0,
               "fcf_ttm_usd": 0.0,
               "debt_usd": 0.0}
        for firm in firms:
            row = stack[firm]
            for c in row.get("commitments") or []:
                if c["category"] in tot and c.get("value_usd"):
                    tot[c["category"]] += c["value_usd"]
            for key in ("ocf_ttm_usd", "capex_ttm_usd", "fcf_ttm_usd",
                        "debt_usd"):
                if row.get(key) is not None:
                    tot[key] += row[key]
        return tot

    def _check(derived, published, label):
        for key, pub in published.items():
            if key not in derived or pub is None:
                continue
            got = derived[key]
            if pub == 0:
                ok = got == 0
            else:
                ok = abs(got - pub) / abs(pub) < 0.005
            if not ok:
                raise RuntimeError(
                    f"AI financing re-derivation mismatch ({label} "
                    f"{key}): derived {got:.0f} vs bundle {pub:.0f}")

    fed7_pub = ai["aggregates"]["latest_fed7"]
    ecb8_pub = ai["aggregates"]["latest_ecb8"]
    fed7_der = _rederive(fed7)
    ecb8_der = _rederive(ecb8)
    _check(fed7_der, {k: fed7_pub[k] for k in
                      ("leases_not_yet_commenced",
                       "purchase_take_or_pay", "guarantees_max",
                       "ocf_ttm_usd", "capex_ttm_usd", "debt_usd")},
           "fed7")
    _check(ecb8_der, {k: ecb8_pub[k] for k in
                      ("leases_not_yet_commenced",
                       "purchase_take_or_pay", "guarantees_max")},
           "ecb8")
    obs_fed7 = (fed7_der["leases_not_yet_commenced"]
                + fed7_der["purchase_take_or_pay"]
                + fed7_der["guarantees_max"])
    obs_ecb8 = (ecb8_der["leases_not_yet_commenced"]
                + ecb8_der["purchase_take_or_pay"]
                + ecb8_der["guarantees_max"])
    if (abs(obs_fed7 - fed7_pub["off_balance_sheet_total_usd"])
            / fed7_pub["off_balance_sheet_total_usd"] >= 0.005
            or abs(obs_ecb8 - ecb8_pub["off_balance_sheet_total_usd"])
            / ecb8_pub["off_balance_sheet_total_usd"] >= 0.005):
        raise RuntimeError(
            "AI financing re-derivation mismatch: off-balance-sheet "
            f"totals derived {obs_fed7:.0f}/{obs_ecb8:.0f} vs bundle "
            f"{fed7_pub['off_balance_sheet_total_usd']:.0f}/"
            f"{ecb8_pub['off_balance_sheet_total_usd']:.0f}")
    fcf_negative = sorted(
        [{"firm": firm,
          "capex_ocf": round(stack[firm]["capex_ocf"], 2),
          "fcf_ttm_bn": _ctx_bn(stack[firm]["fcf_ttm_usd"])}
         for firm in fed7
         if stack[firm].get("fcf_ttm_usd") is not None
         and stack[firm]["fcf_ttm_usd"] < 0],
        key=lambda r: r["fcf_ttm_bn"])
    capex_ocf = fed7_der["capex_ttm_usd"] / fed7_der["ocf_ttm_usd"]
    nv_row = stack["nvidia"]
    nv_commitments = {c["category"]: c["value_usd"]
                      for c in nv_row.get("commitments") or []}
    financing = {
        "as_of": ai["generated_at"],
        "nvidia_guarantees_bn": _ctx_bn(
            nv_commitments.get("guarantees_max")),
        # Neocloud cloud-service agreements: carried as a visible
        # record in the AI bundle, excluded from the off-balance-sheet
        # totals above.
        "nvidia_neocloud_bn": _ctx_bn(
            nv_commitments.get("additional_commitments_neocloud")),
        "fed7_capex_ttm_bn": _ctx_bn(fed7_der["capex_ttm_usd"]),
        "fed7_ocf_ttm_bn": _ctx_bn(fed7_der["ocf_ttm_usd"]),
        "fed7_fcf_ttm_bn": _ctx_bn(fed7_der["fcf_ttm_usd"]),
        "fed7_debt_bn": _ctx_bn(fed7_der["debt_usd"]),
        "capex_ocf": round(capex_ocf, 2),
        "ecb8_off_balance_sheet_bn": _ctx_bn(obs_ecb8),
        "fed7_off_balance_sheet_bn": _ctx_bn(obs_fed7),
        "commitments_ocf": round(
            obs_ecb8 / fed7_der["ocf_ttm_usd"], 1),
        "firms_fcf_negative": fcf_negative,
        "per_firm_capex_ocf": sorted(
            [{"firm": firm,
              "capex_ocf": (round(stack[firm]["capex_ocf"], 2)
                            if stack[firm].get("capex_ocf") is not None
                            else None)}
             for firm in fed7],
            key=lambda r: (r["capex_ocf"] is None, r["capex_ocf"])),
        "telecom_2000": {
            "capex_1995_bn": _ctx_bn(
                CONTEXT_TELECOM_2000["capex_1995_usd"]),
            "capex_2000_bn": _ctx_bn(
                CONTEXT_TELECOM_2000["capex_2000_usd"]),
            "capex_2002_bn": _ctx_bn(
                CONTEXT_TELECOM_2000["capex_2002_usd"]),
            "vendor_financing_1999_bn": _ctx_bn(
                CONTEXT_TELECOM_2000["vendor_financing_1999_usd"]),
            "source": CONTEXT_TELECOM_2000["source"],
        },
        "verdict": ("mixed" if capex_ocf < 1.0
                    and fed7_der["fcf_ttm_usd"] > 0 else "similar"),
    }

    if nominal_gdp is None:
        nominal_gdp = load_archive_nominal_gdp(
            repo / "data" / "crises")
    financing["scale"] = _buildout_scale(financing, nominal_gdp)

    # --- concentration: how much of the index the ten largest
    # names carry, live from the momentum bundle's SPY top-10
    # gauge, against the documented 2000 anchor. No series on
    # this site reaches 2000 (see CONTEXT_CONCENTRATION_2000), so
    # this is a cited two-point comparison, not a chart. ---
    # A missing or malformed momentum bundle must not take the
    # whole context section down with it: the dimension reports
    # unknown and says why, rather than carrying a stale level.
    try:
        momentum = json.loads(
            (repo / "docs" / "data" / "momentum.json").read_text())
        top10 = momentum["concentration"]["top10"]
        conc_current = round(float(top10["value"]), 1)
        conc_date = top10["date"]
    except Exception:  # noqa: BLE001 - stated as unknown below
        conc_current = None
        conc_date = None
    concentration = {
        "current_pct": conc_current,
        "current_date": conc_date,
        "peak_2000_pct": CONTEXT_CONCENTRATION_2000["peak_2000_pct"],
        "ye_2000_pct": CONTEXT_CONCENTRATION_2000["ye_2000_pct"],
        "gap_vs_peak_pp": (
            None if conc_current is None else round(
                conc_current
                - CONTEXT_CONCENTRATION_2000["peak_2000_pct"], 1)),
        "source": CONTEXT_CONCENTRATION_2000["source"],
        "caveat": CONTEXT_CONCENTRATION_2000["caveat"],
        "verdict": (
            "unknown" if conc_current is None else
            "different" if conc_current
            > CONTEXT_CONCENTRATION_2000["peak_2000_pct"]
            else "similar"),
    }

    # --- credit and funding stress: the site's Early Warning
    # indicators, live values from the pulse bundle ---
    pulse = json.loads(
        (repo / "docs" / "data" / "pulse" / "_meta.json").read_text())
    pind = pulse["indicators"]

    def _pind(key):
        e = pind[key]
        return {"value": e["last_value"],
                "date": e["last_observation"],
                "status": e["status"],
                "series_id": e["series_id"],
                "source_url": e["source_url"]}

    hy = _pind("ficc/hy_oas")
    ig = _pind("ficc/ig_oas")
    bbb = _pind("ficc/bbb_oas")
    ofr = _pind("firmwide/ofr_fsi")
    xccy = _pind("plumbing/xccy_basis")
    bill = _pind("sovereign/bill_share_marketable")
    wam = _pind("sovereign/marketable_wam")
    cp = _pind("firmwide/cp_ois")
    fra = _pind("firmwide/fra_ois")

    def _stale(entry):
        # A funding spread that has not printed in over ten days is
        # not live — it is stopped, and the page says so rather than
        # carrying the last print as current.
        d = dt.date.fromisoformat(entry["date"])
        ref = dt.date.fromisoformat(daily_as_of)
        return (ref - d).days > 10

    for entry, label in ((cp, "CP-OIS"), (fra, "FRA-OIS")):
        entry["stale"] = _stale(entry)
        entry["status_label"] = (
            "stopped — underlying FRED series halted; last print "
            f"{entry['date']}" if entry["stale"] else entry["status"])
    hy_val = hy["value"]
    if hy_val < 5.0:
        fund_verdict = "different"
    elif hy_val <= 8.0:
        fund_verdict = "mixed"
    else:
        fund_verdict = "similar"
    funding = {
        "as_of": pulse["built_at_utc"][:10],
        "hy_oas": hy, "ig_oas": ig, "bbb_oas": bbb,
        "ofr_fsi": {"value": ofr["value"]["OFR FSI"],
                    "us_value": ofr["value"]["United States"],
                    "date": ofr["date"], "status": ofr["status"],
                    "series_id": ofr["series_id"],
                    "source_url": ofr["source_url"]},
        "xccy_basis": xccy, "bill_share": bill, "marketable_wam": wam,
        "cp_ois": cp, "fra_ois": fra,
        "anchors": CONTEXT_HY_ANCHORS,
        "verdict": fund_verdict,
    }

    # --- macro backdrop: unemployment, Fed funds, CPI YoY at the
    # market-peak month, per episode ---
    macro_eps = []
    for ep in episodes:
        w = windows[ep["id"]]["macro"]
        months = w["months"]
        i0 = months.index(0)
        cpi = w["cpi_yoy"][i0]
        cpi_month = dt.date.fromisoformat(
            ep["peak_date"]).replace(day=1)
        if cpi is None:
            # October 2025 CPI was never published, so the current
            # episode has no CPI YoY at its peak month; take the
            # latest published month at or before the peak instead
            # and say which month it is.
            for j in range(i0, -1, -1):
                if w["cpi_yoy"][j] is not None:
                    cpi = w["cpi_yoy"][j]
                    cpi_month = _add_months(cpi_month, months[j])
                    break
        def _at_or_before(key):
            # Latest published month at or before the peak: a new
            # record in a month whose macro print is not out yet
            # leaves the peak-month cell null.
            for j in range(i0, -1, -1):
                if w[key][j] is not None:
                    return w[key][j]
            return None

        macro_eps.append({
            "id": ep["id"],
            "label": ep["label"],
            "unrate_at_peak": _ctx_pct1(_at_or_before("unrate")),
            "fedfunds_at_peak": _ctx_pct1(_at_or_before("fedfunds")),
            "fedfunds_12m_before": _ctx_pct1(w["fedfunds"][i0 - 12]),
            "cpi_at_peak": _ctx_pct1(cpi),
            "cpi_month": str(cpi_month),
        })
    cur_macro = macro_eps[-1]
    dotcom_macro = next(e for e in macro_eps if e["id"] == "r2000")
    within = []
    if (cur_macro["unrate_at_peak"] is not None
            and dotcom_macro["unrate_at_peak"] is not None):
        within.append(abs(cur_macro["unrate_at_peak"]
                          - dotcom_macro["unrate_at_peak"]) <= 1.0)
    if (cur_macro["cpi_at_peak"] is not None
            and dotcom_macro["cpi_at_peak"] is not None):
        within.append(abs(cur_macro["cpi_at_peak"]
                          - dotcom_macro["cpi_at_peak"]) <= 0.5)
    if all(within) and within:
        macro_verdict = "similar"
    elif any(within):
        macro_verdict = "mixed"
    else:
        macro_verdict = "different"
    # Unemployment since the peak: the latest non-null value at or
    # after month 0 in the current episode's macro window.
    unrate_latest = None
    unrate_latest_month = None
    cur_mac_w = cur_w["macro"]
    for j in range(len(cur_mac_w["months"]) - 1, -1, -1):
        if cur_mac_w["months"][j] >= 0 \
                and cur_mac_w["unrate"][j] is not None:
            unrate_latest = cur_mac_w["unrate"][j]
            unrate_latest_month = cur_mac_w["months"][j]
            break
    if unrate_latest is None:
        # A record this month: no print since the peak yet, so the
        # latest is the last one before it.
        for j in range(len(cur_mac_w["months"]) - 1, -1, -1):
            if cur_mac_w["unrate"][j] is not None:
                unrate_latest = cur_mac_w["unrate"][j]
                unrate_latest_month = cur_mac_w["months"][j]
                break
    unrate_rising = (unrate_latest is not None
                     and cur_macro["unrate_at_peak"] is not None
                     and unrate_latest
                     > cur_macro["unrate_at_peak"] + 0.5)
    macro = {
        "episodes": macro_eps,
        "current_unrate_latest": _ctx_pct1(unrate_latest),
        "current_unrate_latest_month": unrate_latest_month,
        "unrate_rising": unrate_rising,
        "verdict": macro_verdict,
    }

    # --- recovery: what the next 12-36 months actually held, per
    # episode, in nominal price and in real GDP per capita ---
    rec_eps = []
    for ep in episodes:
        w = windows[ep["id"]]
        dw = w["daily"]
        gw = w["gdp"]
        gdp_key = "gdppc" if gw["panel"] == "historical" else "gdpc1_pc"
        rec_eps.append({
            "id": ep["id"],
            "label": ep["label"],
            "at_month_12": _ctx_pct1(_ctx_last_at_or_before(
                dw["months"], dw["nominal"], 12.0)),
            "at_month_24": _ctx_pct1(_ctx_last_at_or_before(
                dw["months"], dw["nominal"], 24.0)),
            "at_month_36": _ctx_pct1(_ctx_last_at_or_before(
                dw["months"], dw["nominal"], 36.0)),
            "trough_pct": ep["depth_pct"],
            "months_to_trough": ep["months_to_trough"],
            "regain_date": ep["regain_date"],
            "gdp_pc_at_month_12": _ctx_pct1(_ctx_gdp_at(
                gw["months"], gw[gdp_key], 12)),
            "gdp_pc_at_month_24": _ctx_pct1(_ctx_gdp_at(
                gw["months"], gw[gdp_key], 24)),
            # Post-peak minimum only: the full-window minimum is
            # dominated by pre-peak growth (GDP was lower three
            # years before every peak), which is not a fall.
            "gdp_pc_min": _ctx_pct1(min(
                (v for m, v in zip(gw["months"], gw[gdp_key])
                 if m >= 0 and v is not None),
                default=None)),
        })
    at12 = [e for e in rec_eps[:-1] if e["at_month_12"] is not None]
    lo12 = min(at12, key=lambda e: e["at_month_12"])
    hi12 = max(at12, key=lambda e: e["at_month_12"])
    recovery = {
        "episodes": rec_eps,
        "range_at_month_12": {
            "min": lo12["at_month_12"], "min_label": lo12["label"],
            "max": hi12["at_month_12"], "max_label": hi12["label"]},
        "verdict": "unknown",
    }

    # --- the three markers that set the bad paths apart ---
    markers = {
        "pe_rising": pe_change is not None and pe_change > 0,
        "hy_above_5": hy_val >= 5.0,
        "unemployment_rising": unrate_rising,
    }

    # --- marker dashboard: current value, threshold, fired-or-not,
    # and recent direction, per marker. Direction comes from data
    # already in the tree: the pulse bundle's daily HY OAS history
    # (a week and a month ago), the monthly P/E series (a month
    # ago), and the current episode's monthly unemployment window
    # (a month ago). P/E and unemployment are monthly, so they have
    # no weekly value — the dashboard says so instead of inventing
    # one. A missing history (no pulse.json on the run) leaves the
    # direction blank with a note, never a made-up number. ---
    pe_latest_month = dt.date.fromisoformat(pe_latest_date)
    pe_month_ago_date = _add_months(pe_latest_month, -1)
    pe_month_ago = _ctx_monthly(monthly, pe_month_ago_date, "pe_trailing")
    hy_series = _pulse_hy_series(repo)
    hy_date = dt.date.fromisoformat(hy["date"])
    hy_week = (_series_at_or_before(
        hy_series, str(hy_date - dt.timedelta(days=7)))
        if hy_series else None)
    hy_month = (_series_at_or_before(
        hy_series, str(hy_date - dt.timedelta(days=30)))
        if hy_series else None)
    unrate_month_ago = None
    unrate_month_ago_offset = None
    if unrate_latest_month is not None:
        mac_months = cur_mac_w["months"]
        mac_unrate = cur_mac_w["unrate"]
        if unrate_latest_month in mac_months:
            j = mac_months.index(unrate_latest_month)
            if j > 0 and mac_unrate[j - 1] is not None:
                unrate_month_ago = _ctx_pct1(mac_unrate[j - 1])
                unrate_month_ago_offset = mac_months[j - 1]
    unrate_latest_1 = _ctx_pct1(unrate_latest)
    unrate_month_label = (
        _ctx_month_label(_add_months(peak_month, unrate_latest_month))
        if unrate_latest_month is not None else None)
    marker_dashboard = [
        {
            "id": "pe",
            "label": "Trailing P/E",
            "current": pe_latest,
            "current_date": pe_latest_date,
            "current_date_label": _ctx_month_label(pe_latest_month),
            "digits": 2,
            "unit": "",
            "threshold_label": (
                "Rising vs the peak month "
                f"({cur_earn['pe_at_peak']:.1f})"
                if cur_earn["pe_at_peak"] is not None else
                "Rising vs the peak month"),
            "threshold_value": cur_earn["pe_at_peak"],
            "fired": markers["pe_rising"],
            "week_ago": None,
            "week_ago_date": None,
            "week_ago_label": None,
            "week_ago_note": "Monthly series — no weekly value.",
            "month_ago": pe_month_ago,
            "month_ago_date": str(pe_month_ago_date),
            "month_ago_label": _ctx_month_label(pe_month_ago_date),
            "direction": _ctx_direction(pe_latest, pe_month_ago),
            "direction_basis": "month ago",
        },
        {
            "id": "hy_oas",
            "label": "HY OAS",
            "current": hy_val,
            "current_date": hy["date"],
            "current_date_label": _ctx_short_date(hy["date"]),
            "digits": 2,
            "unit": "%",
            "threshold_label": "At or above 5%",
            "threshold_value": 5.0,
            "fired": markers["hy_above_5"],
            "week_ago": hy_week[1] if hy_week else None,
            "week_ago_date": hy_week[0] if hy_week else None,
            "week_ago_label": (_ctx_short_date(hy_week[0])
                               if hy_week else None),
            "week_ago_note": (None if hy_week else
                              "No HY history in the pulse bundle "
                              "on this run."),
            "month_ago": hy_month[1] if hy_month else None,
            "month_ago_date": hy_month[0] if hy_month else None,
            "month_ago_label": (_ctx_short_date(hy_month[0])
                                if hy_month else None),
            "direction": _ctx_direction(
                hy_val, hy_week[1] if hy_week else None),
            "direction_basis": "week ago" if hy_week else None,
        },
        {
            "id": "unemployment",
            "label": "Unemployment",
            "current": unrate_latest_1,
            "current_date": (
                str(_add_months(peak_month, unrate_latest_month))
                if unrate_latest_month is not None else None),
            "current_date_label": unrate_month_label,
            "digits": 1,
            "unit": "%",
            "threshold_label": (
                "More than 0.5pp above the peak-month level "
                f"({cur_macro['unrate_at_peak']:.1f}%)"
                if cur_macro["unrate_at_peak"] is not None else
                "More than 0.5pp above the peak-month level"),
            "threshold_value": (
                round(cur_macro["unrate_at_peak"] + 0.5, 1)
                if cur_macro["unrate_at_peak"] is not None else None),
            "fired": markers["unemployment_rising"],
            "week_ago": None,
            "week_ago_date": None,
            "week_ago_label": None,
            "week_ago_note": "Monthly series — no weekly value.",
            "month_ago": unrate_month_ago,
            "month_ago_date": (
                str(_add_months(peak_month, unrate_month_ago_offset))
                if unrate_month_ago_offset is not None else None),
            "month_ago_label": (
                _ctx_month_label(_add_months(
                    peak_month, unrate_month_ago_offset))
                if unrate_month_ago_offset is not None else None),
            "direction": _ctx_direction(
                unrate_latest_1, unrate_month_ago),
            "direction_basis": "month ago",
        },
    ]

    # --- top-line answer: one headline and two plain sentences
    # answering "are we headed for trouble?", from the markers and
    # the valuation verdict only (see _top_line_headline). The
    # deciding numbers ride in the first sentence, so the answer is
    # checkable at a glance. ---
    fired_ids = [mid for mid, flag in (
        ("pe", markers["pe_rising"]),
        ("hy_oas", markers["hy_above_5"]),
        ("unemployment", markers["unemployment_rising"])) if flag]
    n_fired = len(fired_ids)
    headline = _top_line_headline(n_fired, val_verdict)
    peak_label = _ctx_month_label(peak_month)
    drop_frag = (
        f"at a record high ({_ctx_short_date(cur_block['latest_date'])})"
        if cur_block["drawdown_pct"] == 0.0 else
        f"{abs(cur_block['drawdown_pct']):.1f}% below its {peak_label} "
        f"peak (low {abs(cur_block['low_pct']):.1f}% on "
        f"{_ctx_short_date(low_date)})"
        if cur_block["drawdown_pct"] is not None
        and cur_block["low_pct"] is not None else
        "below its peak")
    ratio_pct = round(ratio * 100) if ratio is not None else None
    if val_verdict == "similar":
        val_frag = (
            "the second-most expensive ever by CAPE "
            f"({cur_val['cape_at_market_peak']:.1f}, {ratio_pct}% of "
            "the dot-com peak)")
    elif val_verdict == "mixed":
        val_frag = (
            "expensive but below the most expensive peak (CAPE "
            f"{cur_val['cape_at_market_peak']:.1f}, {ratio_pct}% of "
            "dot-com)")
    else:
        val_frag = (
            "nowhere near the most expensive peaks (CAPE "
            f"{cur_val['cape_at_market_peak']:.1f}, {ratio_pct}% of "
            "dot-com)")
    if pe_latest is not None and pe_change is not None:
        pe_frag = (
            f"trailing P/E has {'risen' if pe_change > 0 else 'compressed'} "
            f"{abs(pe_change):.1f}% since the peak "
            f"({cur_earn['pe_at_peak']:.1f} → {pe_latest:.1f} in "
            f"{_ctx_month_label(pe_latest_month)})")
        pe_short = (
            f"trailing P/E has {'risen' if pe_change > 0 else 'compressed'} "
            f"{abs(pe_change):.1f}% since the peak")
    else:
        pe_frag = "trailing P/E is not available this month"
        pe_short = pe_frag
    if hy_val is not None:
        hy_frag = (f"HY OAS is {hy_val:.2f}% "
                   f"({_ctx_short_date(hy['date'])}), "
                   f"{'above' if markers['hy_above_5'] else 'below'} "
                   "the 5% marker")
        hy_short = (f"HY OAS is {hy_val:.2f}%, "
                    f"{'above' if markers['hy_above_5'] else 'below'} "
                    "the 5% marker")
    else:
        hy_frag = "HY OAS is not available"
        hy_short = hy_frag
    if unrate_latest_1 is not None:
        un_frag = (
            f"unemployment is {unrate_latest_1:.1f}% "
            f"({unrate_month_label}), "
            f"{'above' if markers['unemployment_rising'] else 'below'} "
            f"its {cur_macro['unrate_at_peak']:.1f}% peak-month level")
        un_short = (
            f"unemployment is {unrate_latest_1:.1f}%, "
            f"{'above' if markers['unemployment_rising'] else 'below'} "
            "its peak-month level")
    else:
        un_frag = "unemployment is not available"
        un_short = un_frag
    fired_frags = {"pe": pe_short, "hy_oas": hy_short,
                   "unemployment": un_short}
    all_frags = {"pe": pe_frag, "hy_oas": hy_frag,
                 "unemployment": un_frag}
    closing = ("The test is what happens next, not what has happened "
               "so far.")
    if n_fired == 0:
        answer = (
            f"The market is {drop_frag} and {val_frag} — but none of "
            "the three markers that set the bad paths apart has "
            f"fired: {pe_frag}, {hy_frag}, and {un_frag}. {closing}")
    elif n_fired == 1:
        others = [m for m in ("pe", "hy_oas", "unemployment")
                  if m != fired_ids[0]]
        answer = (
            "One of the three markers that set the bad paths apart "
            f"has fired — {fired_frags[fired_ids[0]]} — while "
            f"{all_frags[others[0]]} and {all_frags[others[1]]}; "
            f"the market is {drop_frag} and {val_frag}. {closing}")
    elif n_fired == 2:
        missing = [m for m in ("pe", "hy_oas", "unemployment")
                   if m not in fired_ids][0]
        answer = (
            "Two of the three markers that set the bad paths apart "
            f"have fired — {fired_frags[fired_ids[0]]} and "
            f"{fired_frags[fired_ids[1]]} — while "
            f"{all_frags[missing]}; the market is {drop_frag} and "
            f"{val_frag}. {closing}")
    else:
        answer = (
            "All three markers that set the bad paths apart have "
            f"fired — {fired_frags['pe']}, {fired_frags['hy_oas']}, "
            f"and {fired_frags['unemployment']}; the market is "
            f"{drop_frag} and {val_frag}. {closing}")
    top_line = {
        "headline": headline,
        "answer": answer,
        "fired_count": n_fired,
        "fired": fired_ids,
        "valuation_verdict": val_verdict,
        "as_of": daily_as_of,
        "deciding": {
            "drawdown_pct": cur_block["drawdown_pct"],
            "low_pct": cur_block["low_pct"],
            "peak_date": current["peak_date"],
            "latest_date": latest_date,
            "low_date": low_date,
            "hy_oas": hy_val,
            "hy_oas_date": hy["date"],
            "pe_latest": pe_latest,
            "pe_latest_date": pe_latest_date,
            "pe_change_pct": _ctx_pct1(pe_change),
            "cape_at_peak": cur_val["cape_at_market_peak"],
            "cape_ratio_to_highest_pct": ratio_pct,
            "unrate_latest": unrate_latest_1,
            "unrate_at_peak": cur_macro["unrate_at_peak"],
        },
    }

    # --- what changed: the current episode's own motion since a
    # week ago, from the daily closes (the assembled frame on the
    # live build, else the archive — the same fallback the 2022
    # block uses). ---
    wc_daily = daily
    if wc_daily is None:
        wc_daily = load_archive_daily(repo / "data" / "crises")
    if wc_daily is None:
        raise RuntimeError(
            "what changed: no daily closes (none passed and no "
            "archive in the tree)")
    what_changed = _what_changed_note(
        list(zip(wc_daily["date"].to_list(),
                 wc_daily["close"].to_list())),
        dt.date.fromisoformat(current["peak_date"]), peak_close,
        dt.date.fromisoformat(latest_date))

    # --- what would change the answer: the conditions under which
    # this episode would start to look like a real crash path,
    # each with current value, trigger, distance, and meaning.
    # Every number is computed here from the blocks above and the
    # pulse bundle's daily histories; a condition that has fired
    # says so, and the intro counts fired markers exactly as the
    # top-line rule does. ---
    hy_need_bp = round((5.0 - hy_val) * 100) if hy_val is not None else None
    hy_fastest = (_fastest_rise(hy_series, 5.0 - hy_val)
                  if hy_series and hy_val is not None
                  and hy_val < 5.0 else None)
    if markers["hy_above_5"]:
        hy_distance = (
            f"Fired — {round((hy_val - 5.0) * 100)}bp past the "
            "trigger.")
        hy_meaning = (
            "Credit is pricing stress: the funding verdict is no "
            "longer \"different\", and one of the three markers "
            "behind the top-line answer has fired. Above 8% would "
            "mean stress is fully priced in.")
    else:
        hy_distance = f"{hy_need_bp}bp of widening."
        if hy_fastest is not None:
            hy_distance += (
                " The fastest widening of that size in the daily "
                "history the pulse bundle carries "
                f"({hy_series[0][0]} to {hy_series[-1][0]}) took "
                f"{hy_fastest['days']} days: "
                f"{hy_fastest['from_value']:.2f}% on "
                f"{hy_fastest['from_date']} to "
                f"{hy_fastest['to_value']:.2f}% on "
                f"{hy_fastest['to_date']}.")
        else:
            hy_distance += (
                " No widening of that size appears in the daily "
                "history the pulse bundle carries.")
        hy_meaning = (
            "Credit starts pricing stress: the funding verdict "
            "flips from \"different\" to \"mixed\", and one of the "
            "three markers behind the top-line answer fires. "
            "Above 8% would mean stress is fully priced in.")
    pe_need = (round(cur_earn["pe_at_peak"] - pe_latest, 2)
               if pe_latest is not None
               and cur_earn["pe_at_peak"] is not None else None)
    pe_need_pct = (round(pe_need / pe_latest * 100, 1)
                   if pe_need is not None and pe_latest else None)
    if markers["pe_rising"]:
        pe_distance = (
            f"Fired — {abs(pe_need):.2f} points above the "
            "peak-month level.")
        pe_meaning = (
            "Earnings are collapsing faster than prices — the "
            "2007 signature, and one of the three markers behind "
            "the top-line answer has fired.")
    else:
        pe_distance = (
            f"A rise of more than {pe_need:.2f} points "
            f"(+{pe_need_pct:.1f}%) in the trailing P/E."
            if pe_need is not None else "Not available this month.")
        pe_meaning = (
            "The fall stops being about prices and becomes an "
            "earnings collapse — the 2007 signature (its P/E rose "
            f"{earnings['reference_2007']['pe_at_peak']:.1f} to "
            f"{earnings['reference_2007']['pe_at_month_2']:.1f} by "
            "month +2) — and one of the three markers behind the "
            "top-line answer fires.")
    un_trigger = (round(cur_macro["unrate_at_peak"] + 0.5, 1)
                  if cur_macro["unrate_at_peak"] is not None else None)
    un_need = (round(un_trigger - unrate_latest_1, 1)
               if un_trigger is not None
               and unrate_latest_1 is not None else None)
    if markers["unemployment_rising"]:
        un_distance = (
            f"Fired — {abs(un_need):.1f}pp past the trigger."
            if un_need is not None else "Fired.")
        un_meaning = (
            "The labour market is deteriorating, not just the "
            "market — one of the three markers behind the "
            "top-line answer has fired.")
    else:
        un_distance = (
            f"More than {un_need:.1f}pp of rise from here."
            if un_need is not None else "Not available this month.")
        un_meaning = (
            "The labour market starts deteriorating, not just "
            "the market — one of the three markers behind the "
            "top-line answer fires. Unemployment never rises "
            "before the peak; this is the marker that confirms a "
            "recession path rather than predicting one.")
    bear_level = round(peak_close * 0.8, 2)
    bear_further_pct = _ctx_pct1((bear_level / latest_close - 1) * 100)
    bear_fired = (cur_block["low_pct"] is not None
                  and cur_block["low_pct"] <= -20.0)
    crossings = []
    for ep in completed:
        dw = windows[ep["id"]]["daily"]
        cross = next((m for m, v in zip(dw["months"], dw["nominal"])
                      if m >= 0 and v is not None and v <= -20.0),
                     None)
        crossings.append({
            "id": ep["id"], "label": ep["label"],
            "crossed_month": (round(cross, 1)
                              if cross is not None else None),
            "trough_pct": ep["depth_pct"],
            "months_to_trough": ep["months_to_trough"],
        })
    crossed = [c for c in crossings if c["crossed_month"] is not None]
    slow = [c for c in crossed if c["crossed_month"] >= 6]
    fast = [c for c in crossed if c["crossed_month"] < 6]
    if bear_fired:
        bear_distance = (
            f"Fired — the low so far is "
            f"{cur_block['low_pct']:.1f}%, past the −20% line.")
    else:
        bear_distance = (
            f"{abs(bear_further_pct):.1f}% below the latest close "
            f"({latest_close:,.2f}); "
            f"{round(20.0 + cur_block['low_pct'], 1):.1f}pp deeper "
            f"than the low so far ({cur_block['low_pct']:.1f}%).")
    bear_meaning = (
        "By the usual definition this is a bear market, not a "
        "correction. All six completed episodes here crossed "
        "−20% — the set is selected for deep falls, so crossing "
        "alone proves little — but the timing split them: "
        + ", ".join(f"{c['label']} at month "
                    f"+{c['crossed_month']:.1f} (trough "
                    f"{c['trough_pct']:.1f}%)" for c in fast)
        + " were crashes already; "
        + ", ".join(f"{c['label']} not until month "
                    f"+{c['crossed_month']:.1f} (trough "
                    f"{c['trough_pct']:.1f}%)" for c in slow)
        + " were slow grinds that kept falling long after "
        "crossing. At "
        "month +2 the current low "
        f"({cur_depth['low_0_to_2']:.1f}%) sits with the slow "
        "grinds, and depth at this point does not separate a "
        "grind from a routine correction.")
    ofr_val = funding["ofr_fsi"]["value"]
    ofr_series = _pulse_series(repo, "ofr_fsi", component="OFR FSI")
    ofr_values = [v for _, v in ofr_series] if ofr_series else []
    ofr_p90 = _percentile(ofr_values, 0.90)
    ofr_max = (max(ofr_series, key=lambda dv: dv[1])
               if ofr_series else None)
    ofr_fired = ofr_val is not None and ofr_val >= 0
    if ofr_fired:
        ofr_distance = (
            f"Fired — {ofr_val:.2f} is at or above the "
            "average-stress line.")
    else:
        ofr_distance = (
            f"{abs(ofr_val):.2f} index points below the "
            "average-stress line.")
    ofr_meaning = (
        "Funding and market stress corroborate the spreads: the "
        "index is built from 33 market variables, so a move "
        "through zero is stress broadening beyond high yield. "
        "It is not one of the three markers, so it does not "
        "change the headline by itself."
        + (f" For scale, the 90th percentile of its history in "
           f"the pulse bundle ({ofr_series[0][0]} to "
           f"{ofr_series[-1][0]}) is {ofr_p90:.2f}, and its "
           f"maximum is {ofr_max[1]:.2f} on {ofr_max[0]}."
           if ofr_series and ofr_p90 is not None else
           " No OFR history in the pulse bundle on this run, so "
           "no stressed reference value is shown."))
    ai_fired = capex_ocf >= 1.0
    ai_headroom_bn = financing["fed7_fcf_ttm_bn"]
    ai_ocf_fall_pct = _ctx_pct1((1 - capex_ocf) * 100)
    if ai_fired:
        ai_distance = (
            f"Fired — capex is {capex_ocf:.2f}× operating cash "
            "flow.")
        ai_meaning = (
            "The buildout is being funded beyond cash flow — the "
            "financing verdict flips to \"similar\" to 2000's "
            "debt-funded boom, and the commitments behind the "
            f"spending (${financing['ecb8_off_balance_sheet_bn']:,.0f}bn, "
            f"{financing['commitments_ocf']:.1f}× annual operating "
            "cash flow) have to be serviced from borrowing or "
            "cuts.")
    else:
        ai_distance = (
            f"Capex could rise ${ai_headroom_bn:,.0f}bn at "
            "unchanged cash flow — or operating cash flow fall "
            f"{ai_ocf_fall_pct:.1f}% at unchanged capex — before "
            "the two meet.")
        ai_meaning = (
            "The buildout stops being cash-flow funded in "
            "aggregate and the financing verdict flips to "
            "\"similar\" to 2000's debt-funded boom. The sharper "
            "crack — capex guidance cuts, or a commitment "
            "counterparty failing to pay — has no numeric trigger "
            "in any bundle this site tracks; it would show up "
            "first in the quarterly filings behind the AI "
            "financing bundle, against commitments of "
            f"${financing['ecb8_off_balance_sheet_bn']:,.0f}bn "
            f"({financing['commitments_ocf']:.1f}× annual "
            "operating cash flow). That condition is qualitative, "
            "and this row says so rather than inventing a number.")
    # What had (not) fired by month +2 in the completed episodes:
    # the honest caveat on reading the current silence.
    pe_fired_by_2 = [e["label"] for e in earn_eps[:-1]
                     if e["pe_at_month_2"] is not None
                     and e["pe_at_peak"] is not None
                     and e["pe_at_month_2"] > e["pe_at_peak"]]
    un_fired_by_2 = []
    for ep in completed:
        mw = windows[ep["id"]]["macro"]
        if 0 in mw["months"] and 2 in mw["months"]:
            u0 = mw["unrate"][mw["months"].index(0)]
            u2 = mw["unrate"][mw["months"].index(2)]
            if u0 is not None and u2 is not None and u2 > u0 + 0.5:
                un_fired_by_2.append(ep["label"])
    if n_fired == 0:
        wwc_intro = (
            "None of the three markers has fired, so the answer "
            "above stands. It changes if any of these conditions "
            "is met — each row gives the current value, the "
            "trigger, and the distance between them, recomputed "
            "at every daily build.")
    elif n_fired == 1:
        wwc_intro = (
            "One of the three markers has fired, and the answer "
            "above has already changed with it. The remaining "
            "conditions below are what would make it worse — "
            "each row gives the current value, the trigger, and "
            "the distance between them, recomputed at every "
            "daily build.")
    else:
        wwc_intro = (
            f"{n_fired} of the three markers have fired, and the "
            "answer above reflects that. The conditions below "
            "are the full set, fired and not — each row gives "
            "the current value, the trigger, and the distance "
            "between them, recomputed at every daily build.")
    wwc_caveat = (
        "Read the silence with care: at month +2 in the "
        "completed episodes, the P/E marker had fired in only "
        + (", ".join(pe_fired_by_2) if pe_fired_by_2 else "none")
        + ", and the unemployment marker in only "
        + (", ".join(un_fired_by_2) if un_fired_by_2 else "none")
        + " (HY OAS history in the bundle starts in 2023, so it "
        "cannot be checked at month +2 for the older episodes). "
        "Markers that have not fired two months in are weak "
        "evidence; the distances above are the thing to watch.")
    what_would_change = {
        "intro": wwc_intro,
        "caveat": wwc_caveat,
        "fired_count": n_fired,
        "rows": [
            {
                "id": "hy_oas", "marker": True,
                "condition": "HY OAS reaches 5%",
                "current": (f"{hy_val:.2f}% "
                            f"({_ctx_short_date(hy['date'])})"),
                "trigger": "5.00%",
                "distance": hy_distance,
                "meaning": hy_meaning,
                "fired": markers["hy_above_5"],
                "current_value": hy_val, "trigger_value": 5.0,
                "distance_bp": hy_need_bp,
                "fastest_widening": hy_fastest,
            },
            {
                "id": "pe", "marker": True,
                "condition": ("Trailing P/E rises above its "
                              "peak-month level"),
                "current": (f"{pe_latest:.2f} "
                            f"({_ctx_month_label(pe_latest_month)})"
                            if pe_latest is not None
                            else "Not available"),
                "trigger": (f"Above {cur_earn['pe_at_peak']:.1f} "
                            "(peak month)"),
                "distance": pe_distance,
                "meaning": pe_meaning,
                "fired": markers["pe_rising"],
                "current_value": pe_latest,
                "trigger_value": cur_earn["pe_at_peak"],
                "distance_points": pe_need,
                "distance_pct": pe_need_pct,
            },
            {
                "id": "unemployment", "marker": True,
                "condition": ("Unemployment rises more than "
                              "0.5pp above its peak-month level"),
                "current": (f"{unrate_latest_1:.1f}% "
                            f"({unrate_month_label})"
                            if unrate_latest_1 is not None
                            else "Not available"),
                "trigger": (f"Above {un_trigger:.1f}% "
                            f"(peak month "
                            f"{cur_macro['unrate_at_peak']:.1f}% "
                            "+ 0.5pp)"),
                "distance": un_distance,
                "meaning": un_meaning,
                "fired": markers["unemployment_rising"],
                "current_value": unrate_latest_1,
                "trigger_value": un_trigger,
                "distance_pp": un_need,
            },
            {
                "id": "depth", "marker": False,
                "condition": ("The fall reaches 20% — a bear "
                              "market"),
                "current": (f"{cur_block['drawdown_pct']:.1f}% "
                            f"({_ctx_short_date(latest_date)}; "
                            f"low {cur_block['low_pct']:.1f}% on "
                            f"{_ctx_short_date(low_date)})"),
                "trigger": (f"−20.0% from the peak — a close at "
                            f"or below {bear_level:,.2f} "
                            f"(peak {peak_close:,.2f})"),
                "distance": bear_distance,
                "meaning": bear_meaning,
                "fired": bear_fired,
                "current_value": cur_block["drawdown_pct"],
                "low_value": cur_block["low_pct"],
                "trigger_value": -20.0,
                "trigger_level": bear_level,
                "further_fall_pct": bear_further_pct,
                "crossings": crossings,
            },
            {
                "id": "ofr_fsi", "marker": False,
                "condition": ("OFR Financial Stress Index "
                              "reaches 0 (average stress)"),
                "current": (f"{ofr_val:.2f} "
                            f"({_ctx_short_date(funding['ofr_fsi']['date'])})"),
                "trigger": "0.00",
                "distance": ofr_distance,
                "meaning": ofr_meaning,
                "fired": ofr_fired,
                "current_value": ofr_val, "trigger_value": 0.0,
                "distance_points": round(0.0 - ofr_val, 3),
                "history_p90": (round(ofr_p90, 2)
                                if ofr_p90 is not None else None),
                "history_max": ({"date": ofr_max[0],
                                 "value": ofr_max[1]}
                                if ofr_max else None),
                "history_from": (ofr_series[0][0]
                                 if ofr_series else None),
            },
            {
                "id": "ai_capex", "marker": False,
                "condition": ("AI capex reaches operating cash "
                              "flow (Fed-seven aggregate)"),
                "current": (
                    f"${financing['fed7_capex_ttm_bn']:,.0f}bn "
                    "capex vs "
                    f"${financing['fed7_ocf_ttm_bn']:,.0f}bn "
                    f"operating cash flow ({capex_ocf:.2f}×, "
                    "trailing twelve months)"),
                "trigger": "Capex = operating cash flow (1.00×)",
                "distance": ai_distance,
                "meaning": ai_meaning,
                "fired": ai_fired,
                "current_value": round(capex_ocf, 2),
                "trigger_value": 1.0,
                "headroom_bn": ai_headroom_bn,
                "ocf_fall_pct": ai_ocf_fall_pct,
                "commitments_bn":
                    financing["ecb8_off_balance_sheet_bn"],
                "commitments_ocf": financing["commitments_ocf"],
            },
        ],
    }

    # --- the 2022 false alarm: 2022 next to the current episode
    # and next to 2000/2007, on the marks that decided the
    # outcome. 2022 stays out of the seven charted episodes; this
    # is a comparison table, not an eighth line. Every number is
    # computed here from the daily archive, the monthly frame, the
    # macro frames, and the pulse bundle's HY history. ---
    fa_daily = daily
    if fa_daily is None:
        fa_daily = load_archive_daily(repo / "data" / "crises")
    if fa_daily is None:
        raise RuntimeError(
            "2022 false alarm: no daily closes (none passed and "
            "no archive in the tree)")
    fa_closes = dict(zip(fa_daily["date"].to_list(),
                         fa_daily["close"].to_list()))
    fa_dates = fa_daily["date"].to_list()
    fa_lo, fa_hi = FALSE_ALARM_2022_SEARCH
    fa_seg = [(d, v) for d, v in fa_closes.items()
              if fa_lo <= d <= fa_hi]
    if not fa_seg:
        raise RuntimeError(
            f"2022 false alarm: no daily closes in {fa_lo}..{fa_hi}")
    fa_peak_date, fa_peak_close = max(fa_seg, key=lambda kv: kv[1])
    fa_trough_date = fa_trough_close = fa_regain_date = None
    for d in fa_dates:
        if d <= fa_peak_date:
            continue
        v = fa_closes[d]
        if v >= fa_peak_close:
            fa_regain_date = d
            break
        if fa_trough_close is None or v < fa_trough_close:
            fa_trough_date, fa_trough_close = d, v
    fa_depth = (-round((fa_peak_close - fa_trough_close)
                       / fa_peak_close * 100, 2)
                if fa_trough_close is not None else None)
    # Depth at month +2 and the low in months 0..2, on the same
    # rounded fractional-month grid as the representative daily
    # windows, so the four episodes are measured identically.
    fa_months, fa_nominal = [], []
    for d in fa_dates:
        off = round((d - fa_peak_date).days / MEAN_MONTH_DAYS, 2)
        if 0.0 <= off <= 2.0:
            fa_months.append(off)
            fa_nominal.append(
                round((fa_closes[d] / fa_peak_close - 1) * 100, 4))
    # The last close at or before month +2 on that grid (the
    # grid's last point is month +1.97, so the window helper's
    # reach check does not apply to a completed episode).
    fa_at_2 = _ctx_pct1(fa_nominal[-1] if fa_nominal else None)
    fa_low_0_2 = _ctx_pct1(_ctx_min_in(
        fa_months, fa_nominal, 0.0, 2.0))
    # Macro lookups: the assembled frames when the caller passes
    # them (the live build), else rebuilt from the archived
    # windows (keep-last-good; the same fallback the macro
    # windows themselves use).
    fa_macro = macro_frames
    if fa_macro is None:
        fa_macro = macro_from_windows(
            load_archive_bundle(repo / "data" / "crises"))
    fa_lookups = {}
    for key in ("unrate", "fedfunds", "cpi_yoy"):
        df = fa_macro.get(key) if fa_macro else None
        fa_lookups[key] = (dict(zip(df["date"].to_list(),
                                    df["value"].to_list()))
                           if df is not None and df.height else {})

    def _fa_macro_at(key, month):
        v = fa_lookups[key].get(month)
        return None if v is None else float(v)

    def _fa_cpi_at(peak_m):
        # CPI YoY at the peak month, or the latest published month
        # at or before it (October 2025 CPI was never published,
        # so the current episode's peak month has none) — the
        # macro block's own convention, with the month stated.
        cand = [(d, v) for d, v in fa_lookups["cpi_yoy"].items()
                if d <= peak_m and v is not None]
        if not cand:
            return None, None
        d, v = max(cand, key=lambda kv: kv[0])
        return _ctx_pct1(v), d

    ep_by_id = {e["id"]: e for e in episodes}
    val_by_id = {e["id"]: e for e in val_eps}
    depth_by_id = {e["id"]: e for e in depth_eps}
    earn_by_id = {e["id"]: e for e in earn_eps}
    # (column id, label, representative id or None for 2022)
    fa_specs = [
        ("2022", "2022 false alarm", None),
        ("current", current["label"], current["id"]),
        ("2000", "Dot-com (2000)", "r2000"),
        ("2007", "Financial crisis (2007)", "r2007"),
    ]
    fa_eps = []
    for col_id, label, rep_id in fa_specs:
        if rep_id is None:
            pk_date, pk_close = fa_peak_date, fa_peak_close
            tr_date, tr_close = fa_trough_date, fa_trough_close
            tr_depth, regain = fa_depth, fa_regain_date
            cape_pk = _ctx_monthly(
                monthly, pk_date.replace(day=1), "cape")
            pe_pk = _ctx_monthly(
                monthly, pk_date.replace(day=1), "pe_trailing")
            pe_pk_est = _ctx_monthly_flag(
                monthly, pk_date.replace(day=1), "pe_estimated")
            at_2, low_0_2 = fa_at_2, fa_low_0_2
        else:
            ep = ep_by_id[rep_id]
            pk_date = dt.date.fromisoformat(ep["peak_date"])
            pk_close = ep["peak_close"]
            tr_date = (dt.date.fromisoformat(ep["trough_date"])
                       if ep["trough_date"] else None)
            tr_close = ep["trough_close"]
            tr_depth = ep["depth_pct"]
            regain = (dt.date.fromisoformat(ep["regain_date"])
                      if ep["regain_date"] else None)
            cape_pk = val_by_id[rep_id]["cape_at_market_peak"]
            pe_pk = val_by_id[rep_id]["pe_at_market_peak"]
            pe_pk_est = val_by_id[rep_id][
                "pe_at_market_peak_estimated"]
            at_2 = depth_by_id[rep_id]["at_month_2"]
            low_0_2 = depth_by_id[rep_id]["low_0_to_2"]
        pk_month = pk_date.replace(day=1)
        if col_id == "current":
            pe_later = pe_latest
            pe_later_label = (
                f"{_ctx_month_label(pe_latest_month)}, latest"
                if pe_latest is not None else "latest")
            un_later = unrate_latest_1
            un_later_label = (
                f"{unrate_month_label}, latest"
                if unrate_latest_1 is not None else "latest")
        else:
            pe_later = _ctx_monthly(
                monthly, _add_months(pk_month, 2), "pe_trailing")
            pe_later_label = "month +2"
            un_later = _ctx_pct1(_fa_macro_at(
                "unrate", _add_months(pk_month, 2)))
            un_later_label = "month +2"
        pe_change_fa = (_ctx_pct1((pe_later - pe_pk) / pe_pk * 100)
                        if pe_later is not None and pe_pk
                        else None)
        un_pk = _ctx_pct1(_fa_macro_at("unrate", pk_month))
        if un_pk is None and col_id == "current":
            # Peak-month print not out yet: the macro block's latest
            # published level at or before the peak.
            un_pk = cur_macro["unrate_at_peak"]
        un_change = (round(un_later - un_pk, 1)
                     if un_later is not None and un_pk is not None
                     else None)
        ff_pk = _fa_macro_at("fedfunds", pk_month)
        if ff_pk is None and col_id == "current":
            ff_pk = cur_macro["fedfunds_at_peak"]
        cpi_pk, cpi_m = _fa_cpi_at(pk_month)
        fa_eps.append({
            "id": col_id,
            "label": label,
            "peak_date": str(pk_date),
            "peak_close": round(pk_close, 2),
            "peak_month": str(pk_month),
            "trough_date": str(tr_date) if tr_date else None,
            "trough_close": tr_close,
            "depth_pct": tr_depth,
            "months_to_trough": (
                _months_between(pk_date, tr_date)
                if tr_date else None),
            "regain_date": str(regain) if regain else None,
            "months_to_regain": (
                _months_between(pk_date, regain)
                if regain else None),
            "cape_at_peak": cape_pk,
            "pe_at_peak": pe_pk,
            "pe_at_peak_estimated": pe_pk_est,
            "depth_at_month_2": at_2,
            "low_0_to_2": low_0_2,
            "pe_later": pe_later,
            "pe_later_label": pe_later_label,
            "pe_change_pct": pe_change_fa,
            "unrate_at_peak": un_pk,
            "unrate_later": un_later,
            "unrate_later_label": un_later_label,
            "unrate_change_pp": un_change,
            "fedfunds_at_peak": (round(ff_pk, 2)
                                 if ff_pk is not None else None),
            "cpi_at_peak": cpi_pk,
            "cpi_month": str(cpi_m) if cpi_m else None,
        })
    fa22, fa_cur, fa_2000, fa_2007 = fa_eps
    # HY OAS: the current episode from the pulse bundle's daily
    # history; 2022 only if that history ever reaches it (it
    # starts in 2023, so the cell states that instead of a
    # number); 2000/2007 from the documented anchors, labelled
    # with their own dates, never as exact peak/trough prints.
    hy_start = hy_series[0][0] if hy_series else None
    hy_at_cur_peak = (_series_at_or_before(
        hy_series, current["peak_date"]) if hy_series else None)
    fa_cur["hy_at_peak"] = (hy_at_cur_peak[1]
                            if hy_at_cur_peak else None)
    fa_cur["hy_at_peak_date"] = (hy_at_cur_peak[0]
                                 if hy_at_cur_peak else None)
    fa_cur["hy_latest"] = hy_val
    fa_cur["hy_latest_date"] = hy["date"]
    fa22_hy_peak = (_series_at_or_before(
        hy_series, fa22["peak_date"])
        if hy_series and hy_start <= fa22["peak_date"] else None)
    fa22_hy_trough = (_series_at_or_before(
        hy_series, fa22["trough_date"])
        if hy_series and fa22["trough_date"]
        and hy_start <= fa22["trough_date"] else None)
    fa22["hy_at_peak"] = (fa22_hy_peak[1] if fa22_hy_peak
                          else None)
    fa22["hy_at_trough"] = (fa22_hy_trough[1] if fa22_hy_trough
                            else None)
    fa22["hy_history_from"] = hy_start
    for e in (fa_2000, fa_2007):
        e["hy_at_peak"] = None
        e["hy_at_trough"] = None

    def _fa_signed(v):
        return "—" if v is None else f"{v:+.1f}%".replace("-", "−")

    def _fa_num(v, digits=1):
        return "—" if v is None else f"{v:.{digits}f}"

    def _fa_peak_cell(e):
        return (f"{_ctx_long_date(e['peak_date'])} — "
                f"{e['peak_close']:,.2f}")

    def _fa_trough_cell(e):
        if e["id"] == "current":
            return (f"No trough yet — low "
                    f"{_fa_signed(cur_block['low_pct'])} on "
                    f"{_ctx_long_date(low_date)}")
        cell = (f"{_ctx_long_date(e['trough_date'])} — "
                f"{e['trough_close']:,.2f} "
                f"({_fa_signed(e['depth_pct'])}, "
                f"{e['months_to_trough']:.1f} months to trough")
        if e["regain_date"]:
            cell += (f"; peak regained "
                     f"{_ctx_long_date(e['regain_date'])})")
        else:
            cell += "; peak not yet regained)"
        return cell

    def _fa_hy_cell(e):
        if e["id"] == "2022":
            if e["hy_at_peak"] is not None:
                return (f"{e['hy_at_peak']:.2f}% at the peak → "
                        f"{e['hy_at_trough']:.2f}% at the trough")
            return ("Not tracked — the bundle's HY history "
                    f"starts {e['hy_history_from']}, after the "
                    "2022 trough")
        if e["id"] == "current":
            return (f"{e['hy_at_peak']:.2f}% at the peak "
                    f"({_ctx_short_date(e['hy_at_peak_date'])}) → "
                    f"{e['hy_latest']:.2f}% latest "
                    f"({_ctx_short_date(e['hy_latest_date'])})"
                    if e["hy_at_peak"] is not None else
                    f"{e['hy_latest']:.2f}% latest")
        if e["id"] == "2000":
            return (f"{CONTEXT_HY_ANCHORS['jan_2000_pct']:.2f}% "
                    "in Jan 2000 → "
                    f"{CONTEXT_HY_ANCHORS['peak_2000_2002_pct']:.2f}% "
                    "on Oct 10, 2002 (anchors)")
        return (f"{CONTEXT_HY_ANCHORS['jun_2007_low_pct']:.2f}% "
                "on Jun 1, 2007, its tightest → "
                f"{CONTEXT_HY_ANCHORS['dec_2008_peak_pct']:.2f}% "
                "on Dec 15, 2008 (anchors)")

    fa_rows = [
        {"mark": "Peak (daily close)",
         "values": [_fa_peak_cell(e) for e in fa_eps]},
        {"mark": "Trough, depth, and regain",
         "values": [_fa_trough_cell(e) for e in fa_eps]},
        {"mark": "CAPE at the peak month",
         "values": [f"{_fa_num(e['cape_at_peak'])} "
                    f"({_ctx_month_label(dt.date.fromisoformat(e['peak_month']))})"
                    for e in fa_eps]},
        {"mark": "Trailing P/E at the peak month",
         "values": [f"{_fa_num(e['pe_at_peak'])}"
                    f"{'*' if e['pe_at_peak_estimated'] else ''}"
                    for e in fa_eps]},
        {"mark": "Depth at month +2 (low in months 0–2)",
         "values": [f"{_fa_signed(e['depth_at_month_2'])} "
                    f"(low {_fa_signed(e['low_0_to_2'])})"
                    for e in fa_eps]},
        {"mark": "P/E path since the peak (the earnings marker)",
         "values": [
             f"{_fa_num(e['pe_at_peak'])} → "
             f"{_fa_num(e['pe_later'])} by {e['pe_later_label']} "
             f"({_fa_signed(e['pe_change_pct'])}, "
             f"{'compressing' if (e['pe_change_pct'] or 0) <= 0 else 'rising'})"
             for e in fa_eps]},
        {"mark": "Unemployment, peak month → month +2",
         "values": [
             f"{_fa_num(e['unrate_at_peak'])}% → "
             f"{_fa_num(e['unrate_later'])}% "
             f"({e['unrate_later_label']})"
             for e in fa_eps]},
        {"mark": "Fed funds / CPI inflation at the peak",
         "values": [
             f"{_fa_num(e['fedfunds_at_peak'], 2)}% / "
             f"CPI {_fa_num(e['cpi_at_peak'])}% "
             f"({_ctx_month_label(dt.date.fromisoformat(e['cpi_month']))}"
             f"{'' if e['cpi_month'] == e['peak_month'] else ', latest published at the peak'})"
             if e["cpi_month"] else
             f"{_fa_num(e['fedfunds_at_peak'], 2)}% / CPI —"
             for e in fa_eps]},
        {"mark": "HY OAS, peak → trough (anchors where the "
                 "bundle has no daily history)",
         "values": [_fa_hy_cell(e) for e in fa_eps]},
    ]

    # The six marks and the verdict (rule in the docstring and
    # the methodology; _false_alarm_verdict is the whole rule).
    fa_marks = [
        {"id": "valuation", "label": "valuation at the peak",
         "points_to": _false_alarm_nearest(
             fa_cur["cape_at_peak"], fa22["cape_at_peak"],
             fa_2000["cape_at_peak"], fa_2007["cape_at_peak"]),
         "detail": (
             f"CAPE {fa_cur['cape_at_peak']:.1f} now against "
             f"{fa22['cape_at_peak']:.1f} in 2022, "
             f"{fa_2000['cape_at_peak']:.1f} in 2000 and "
             f"{fa_2007['cape_at_peak']:.1f} in 2007")},
        {"id": "depth", "label": "depth at month +2",
         "points_to": _false_alarm_nearest(
             fa_cur["depth_at_month_2"],
             fa22["depth_at_month_2"],
             fa_2000["depth_at_month_2"],
             fa_2007["depth_at_month_2"]),
         "detail": (
             f"{_fa_signed(fa_cur['depth_at_month_2'])} at "
             f"month +2 against "
             f"{_fa_signed(fa22['depth_at_month_2'])} in 2022, "
             f"{_fa_signed(fa_2000['depth_at_month_2'])} in 2000 "
             f"and {_fa_signed(fa_2007['depth_at_month_2'])} in "
             "2007 — and the lows in months 0–2 are within a "
             "couple of points of each other in all four, so "
             "depth barely separates them")},
        {"id": "earnings", "label": "earnings (P/E path)",
         "points_to": (
             "unknown" if fa_cur["pe_change_pct"] is None else
             "like_2022" if fa_cur["pe_change_pct"] <= 0
             else "like_2000_2007"),
         "detail": (
             f"the P/E has moved "
             f"{_fa_signed(fa_cur['pe_change_pct'])} since the "
             f"peak month; in 2022 it moved "
             f"({_fa_signed(fa22['pe_change_pct'])} by month "
             f"+2); in 2007 it rose "
             f"({_fa_signed(fa_2007['pe_change_pct'])} by month "
             "+2) because earnings collapsed faster than prices "
             f"(2000 also compressed at first, "
             f"{_fa_signed(fa_2000['pe_change_pct'])})")},
        {"id": "credit", "label": "credit (HY OAS)",
         "points_to": (
             "unknown" if hy_val is None else
             "like_2022" if hy_val < 5.0 else "like_2000_2007"),
         "detail": (
             f"HY OAS is {hy_val:.2f}%, "
             f"{'below' if hy_val < 5.0 else 'at or above'} the "
             "5% stress marker"
             + (" — no credit event priced, the 2022 outcome"
                if hy_val < 5.0 else
                " — credit is pricing stress")
             + "; 2022's own spread is not in the "
             "bundle, so this mark is against the threshold, "
             "not against a 2022 level")},
        {"id": "unemployment", "label": "unemployment",
         "points_to": (
             "unknown" if fa_cur["unrate_change_pp"] is None else
             "like_2000_2007"
             if fa_cur["unrate_change_pp"] > 0.5
             else "like_2022"),
         "detail": (
             f"unemployment is {fa_cur['unrate_later']:.1f}% "
             f"({fa_cur['unrate_later_label']}) against "
             f"{fa_cur['unrate_at_peak']:.1f}% at the peak "
             f"month; in 2022 it fell "
             f"({fa22['unrate_at_peak']:.1f}% → "
             f"{fa22['unrate_later']:.1f}% by month +2) and "
             "never fired the marker — but it is a late marker: "
             "by month +2 it had not fired in 2000 or 2007 "
             "either")},
        {"id": "macro_backdrop", "label": "macro backdrop",
         "points_to": _false_alarm_nearest(
             fa_cur["cpi_at_peak"], fa22["cpi_at_peak"],
             fa_2000["cpi_at_peak"], fa_2007["cpi_at_peak"]),
         "detail": (
             f"CPI inflation at the peak is "
             f"{fa_cur['cpi_at_peak']:.1f}% with Fed funds at "
             f"{fa_cur['fedfunds_at_peak']:.2f}%; 2022 peaked "
             f"into {fa22['cpi_at_peak']:.1f}% inflation with "
             f"Fed funds at {fa22['fedfunds_at_peak']:.2f}% and "
             "hikes ahead of it — an inflation shock being "
             "fought — while 2000 and 2007 peaked at "
             f"{fa_2000['cpi_at_peak']:.1f}% and "
             f"{fa_2007['cpi_at_peak']:.1f}% inflation")},
    ]
    fa_verdict, fa_n22, fa_ncrash = _false_alarm_verdict(fa_marks)
    fa_like22 = [m["label"] for m in fa_marks
                 if m["points_to"] == "like_2022"]
    fa_like_crash = [m["label"] for m in fa_marks
                     if m["points_to"] == "like_2000_2007"]
    if fa_verdict == "like_2022":
        fa_headline = ("More like 2022 so far — a valuation fall "
                       "with no earnings or credit event yet.")
    elif fa_verdict == "like_2000_2007":
        fa_headline = ("More like 2000/2007 so far than like "
                       "the 2022 false alarm.")
    elif ({"valuation", "macro_backdrop"}
          <= {m["id"] for m in fa_marks
              if m["points_to"] == "like_2000_2007"}
          and {"earnings", "credit"}
          <= {m["id"] for m in fa_marks
              if m["points_to"] == "like_2022"}):
        fa_headline = ("Mixed — the starting conditions look "
                       "like 2000/2007, the outcome marks so "
                       "far look like 2022.")
    else:
        fa_headline = ("Mixed — some marks point to 2022, "
                       "others to 2000/2007.")
    fa_verdict_text = (
        f"On the six marks, {fa_n22} point to 2022 "
        f"({', '.join(fa_like22) if fa_like22 else 'none'}) and "
        f"{fa_ncrash} point to 2000/2007 "
        f"({', '.join(fa_like_crash) if fa_like_crash else 'none'}). "
        + "; ".join(
            f"{m['label']}: {m['detail']}" for m in fa_marks)
        + ". The verdict follows the stated rule — majority of "
        "the marks, a tie is mixed — and recomputes at every "
        "daily build.")
    fa_intro = (
        f"2022 is the only recent false alarm: the market peaked "
        f"on {_ctx_long_date(fa22['peak_date'])} at "
        f"{fa22['peak_close']:,.2f}, fell "
        f"{abs(fa22['depth_pct']):.1f}% to "
        f"{fa22['trough_close']:,.2f} on "
        f"{_ctx_long_date(fa22['trough_date'])} "
        f"({fa22['months_to_trough']:.1f} months to the trough), "
        f"and regained the peak on "
        f"{_ctx_long_date(fa22['regain_date'])}. It stays out of "
        "the seven charted episodes — the shallowest fall of the "
        "set, its slow-grind shape duplicating 1973–74 — but it "
        "is the comparison the current episode invites: is this "
        "2022 again, a valuation fall that recovers, or the "
        "start of 2000/2007? The table puts the four episodes "
        "side by side on the marks that decided the outcome, at "
        "the same point in each fall (month +2, where the "
        "current episode is now; the current P/E and "
        "unemployment rows use the latest published month and "
        "say so).")
    fa_caveat = (
        "Read it with care. Two of the outcome marks are late: "
        "unemployment had not fired by month +2 in 2000 or 2007 "
        "either, and the P/E compressed at first in 2000 before "
        "earnings stagnated. Credit cannot be compared level "
        "for level: the bundle's HY history starts "
        f"{hy_start}, after the 2022 trough, and FRED carries "
        "only a rolling three-year window for the series, so "
        "the 2022 cell is left empty rather than filled from an "
        "unverifiable source; the 2000/2007 cells are the "
        "documented anchors with their own dates. The current "
        "peak is the latest high to date, not a confirmed peak, "
        "and month +2 is where the current episode is now — "
        "2022 at month +2 had most of its fall still ahead of "
        "it. Verdict rule and definitions are in the "
        "methodology.")
    false_alarm_2022 = {
        "intro": fa_intro,
        "columns": [{"id": e["id"], "label": e["label"]}
                    for e in fa_eps],
        "episodes": fa_eps,
        "rows": fa_rows,
        "marks": fa_marks,
        "counts": {"like_2022": fa_n22,
                   "like_2000_2007": fa_ncrash},
        "verdict": fa_verdict,
        "headline": fa_headline,
        "verdict_text": fa_verdict_text,
        "caveat": fa_caveat,
        "search_window": [str(fa_lo), str(fa_hi)],
    }

    # --- the comparison table, in display order ---
    def _fmt_pct(v, digits=1):
        return "—" if v is None else f"{v:+.{digits}f}%"

    verdicts = [
        {
            "dimension": "valuation",
            "short": "valuation",
            "title": "Valuation at the peak",
            "current": (
                f"CAPE {cur_val['cape_at_market_peak']:.1f}, "
                f"trailing P/E {cur_val['pe_at_market_peak']:.1f}"
                f"{'*' if cur_val['pe_at_market_peak_estimated'] else ''}"),
            "analogue": (
                f"{top_cape['label']} — CAPE "
                f"{top_cape['cape_at_market_peak']:.1f}, P/E "
                f"{next(e['pe_at_market_peak'] for e in val_eps if e['id'] == top_cape['id']):.1f}"),
            "verdict": val_verdict,
            "verdict_label": {
                "similar": "Similar — second-most expensive ever",
                "mixed": "Mixed — expensive, not the most expensive",
                "different": "Different — nowhere near the famous peaks",
            }[val_verdict],
        },
        {
            "dimension": "depth",
            "short": "depth and speed",
            "title": "Depth and speed so far",
            "current": (
                f"{_fmt_pct(cur_block['drawdown_pct'])} on "
                f"{_ctx_short_date(latest_date)} "
                f"(low {_fmt_pct(cur_block['low_pct'])} on "
                f"{_ctx_short_date(low_date)})"),
            "analogue": (
                f"{nearest['label']} — "
                f"{_fmt_pct(next(e['at_month_2'] for e in depth_eps if e['id'] == nearest['id']))} "
                f"at month +2 (low "
                f"{_fmt_pct(nearest['low_0_to_2'])})"),
            "verdict": "mixed",
            "verdict_label": "Mixed — matches the slow grinds, not a crash",
        },
        {
            "dimension": "earnings",
            "short": "earnings",
            "title": "Earnings: prices or earnings?",
            "current": (
                f"P/E {cur_earn['pe_at_peak']:.1f} → "
                f"{pe_latest:.1f}, compressing "
                f"({_fmt_pct(pe_change)})"),
            "analogue": (
                "Financial crisis — P/E rose "
                f"{earnings['reference_2007']['pe_at_peak']:.1f} → "
                f"{earnings['reference_2007']['pe_at_month_2']:.1f} "
                "by month +2"),
            "verdict": earnings["verdict"],
            "verdict_label": {
                "different": "Different — prices, not earnings, so far",
                "similar": "Similar to 2007 — earnings are collapsing",
            }[earnings["verdict"]],
        },
        {
            "dimension": "financing",
            "short": "financing",
            "title": "What is being financed",
            "current": (
                f"${financing['fed7_capex_ttm_bn']:,.0f}bn capex, "
                f"{financing['capex_ocf'] * 100:.0f}% of cash flow; "
                f"${financing['ecb8_off_balance_sheet_bn']:,.0f}bn commitments"),
            "analogue": (
                "2000 telecom — "
                f"${financing['telecom_2000']['capex_2000_bn']:,.0f}bn, debt-funded"),
            "verdict": financing["verdict"],
            "verdict_label": {
                "mixed": "Mixed — bigger than 2000, funded differently",
                "similar": "Similar to 2000 — spending beyond cash flow",
            }[financing["verdict"]],
        },
        {
            "dimension": "concentration",
            "short": "concentration",
            "title": "Concentration in the largest names",
            "current": (
                "Top-10 gauge unavailable in this build"
                if concentration["current_pct"] is None else
                f"Top 10 = {concentration['current_pct']:.1f}% of "
                f"SPY ({_ctx_short_date(concentration['current_date'])})"),
            "analogue": (
                f"2000 — top 10 about "
                f"{concentration['peak_2000_pct']:.0f}% at the "
                f"intra-year peak, "
                f"{concentration['ye_2000_pct']:.1f}% at year-end"),
            "verdict": concentration["verdict"],
            "verdict_label": {
                "different": "Different — more concentrated than 2000",
                "similar": "Similar — no more concentrated than 2000",
                "unknown": "Unknown — top-10 gauge unavailable",
            }[concentration["verdict"]],
        },
        {
            "dimension": "funding",
            "short": "funding",
            "title": "Credit and funding stress",
            "current": (
                f"HY OAS {hy_val:.2f}%, OFR FSI "
                f"{ofr['value']['OFR FSI']:.2f}"),
            "analogue": (
                "2007 — HY OAS "
                f"{CONTEXT_HY_ANCHORS['jun_2007_low_pct']:.2f}% at its "
                "tightest, then "
                f"{CONTEXT_HY_ANCHORS['dec_2008_peak_pct']:.2f}%"),
            "verdict": fund_verdict,
            "verdict_label": {
                "different": "Different — no stress priced",
                "mixed": "Mixed — spreads widening",
                "similar": "Similar — stress is priced in",
            }[fund_verdict],
        },
        {
            "dimension": "macro",
            "short": "macro",
            "title": "Macro backdrop",
            "current": (
                f"Unemployment {cur_macro['unrate_at_peak']:.1f}%, "
                f"Fed funds {cur_macro['fedfunds_at_peak']:.1f}%, "
                f"CPI {cur_macro['cpi_at_peak']:.1f}%"),
            "analogue": (
                f"{dotcom_macro['label']} — "
                f"{dotcom_macro['unrate_at_peak']:.1f}%, "
                f"{dotcom_macro['fedfunds_at_peak']:.1f}%, "
                f"{dotcom_macro['cpi_at_peak']:.1f}%"),
            "verdict": macro_verdict,
            "verdict_label": {
                "similar": "Similar — the same backdrop as 2000 and 2007",
                "mixed": "Mixed — part of the backdrop matches",
                "different": "Different — a different backdrop",
            }[macro_verdict],
        },
        {
            "dimension": "recovery",
            "short": "recovery",
            "title": "What happened next",
            "current": "In progress — no trough yet",
            "analogue": (
                f"Range at +12 months: "
                f"{_fmt_pct(hi12['at_month_12'])} ({hi12['label']}) to "
                f"{_fmt_pct(lo12['at_month_12'])} ({lo12['label']})"),
            "verdict": "unknown",
            "verdict_label": "Unknown — the path alone cannot tell",
        },
    ]

    similar = [v["short"] for v in verdicts if v["verdict"] == "similar"]
    different = [v["short"] for v in verdicts
                 if v["verdict"] == "different"]
    mixed = [v["short"] for v in verdicts if v["verdict"] == "mixed"]
    overall_parts = []
    if similar:
        overall_parts.append("Similar on " + ", ".join(similar) + ".")
    if different:
        overall_parts.append("Different on " + ", ".join(different)
                             + " so far.")
    if mixed:
        overall_parts.append("Mixed on " + ", ".join(mixed) + ".")
    overall_parts.append(
        "The fall so far matches the early months of the two slow "
        "grinds, and none of the three markers that set the bad "
        "paths apart — a rising P/E, widening credit, rising "
        "unemployment — has fired. The test is what happens next, "
        "not what has happened so far.")
    context = {
        "as_of": as_of,
        "daily_as_of": daily_as_of,
        "ai_as_of": ai["generated_at"],
        "funding_as_of": pulse["built_at_utc"][:10],
        "current": cur_block,
        "valuation": valuation,
        "depth": depth,
        "earnings": earnings,
        "financing": financing,
        "concentration": concentration,
        "funding": funding,
        "macro": macro,
        "recovery": recovery,
        "markers": markers,
        "top_line": top_line,
        "what_changed": what_changed,
        "marker_dashboard": marker_dashboard,
        "what_would_change": what_would_change,
        "false_alarm_2022": false_alarm_2022,
        "verdicts": verdicts,
        "overall": " ".join(overall_parts),
    }
    return context


def validate_context(context, rep):
    """Gates for the context section: every verdict is one of the
    allowed words, the table has one row per dimension, and the
    numbers behind the verdicts recompute from the representative
    windows."""
    assert context["current"]["label"] == "Current (2026)"
    dims = [v["dimension"] for v in context["verdicts"]]
    assert dims == ["valuation", "depth", "earnings", "financing",
                    "concentration", "funding", "macro",
                    "recovery"], dims
    for v in context["verdicts"]:
        assert v["verdict"] in CONTEXT_VERDICTS, v
        assert v["current"] and v["analogue"] and v["verdict_label"], v
    for block in ("valuation", "depth", "earnings", "financing",
                  "concentration", "funding", "macro", "recovery"):
        assert context[block]["verdict"] in CONTEXT_VERDICTS, block
    # The depth analogue must be the episode whose low in months
    # 0..2 is closest to the current episode's.
    cur_low = context["depth"]["episodes"][-1]["low_0_to_2"]
    nearest = min(
        (e for e in context["depth"]["episodes"][:-1]
         if e["low_0_to_2"] is not None),
        key=lambda e: abs(e["low_0_to_2"] - cur_low))
    assert context["depth"]["nearest_analogue"] == nearest["id"]
    # The valuation verdict must follow the CAPE ratio rule.
    val = context["valuation"]
    ratio = val["cape_ratio_to_highest"]
    want = ("similar" if ratio >= 0.90 else
            "mixed" if ratio >= 0.75 else "different")
    assert val["verdict"] == want, (val["verdict"], ratio)
    # The concentration verdict must follow the 2000-peak rule,
    # and the gap must recompute from the two levels.
    conc = context["concentration"]
    if conc["current_pct"] is None:
        assert conc["verdict"] == "unknown", conc
        assert conc["gap_vs_peak_pp"] is None, conc
    else:
        want = ("different" if conc["current_pct"]
                > conc["peak_2000_pct"] else "similar")
        assert conc["verdict"] == want, conc
        assert conc["gap_vs_peak_pp"] == round(
            conc["current_pct"] - conc["peak_2000_pct"], 1), conc
    assert conc["source"] and conc["caveat"], conc
    # The funding verdict must follow the HY OAS rule.
    hy = context["funding"]["hy_oas"]["value"]
    want = ("different" if hy < 5.0 else
            "mixed" if hy <= 8.0 else "similar")
    assert context["funding"]["verdict"] == want, hy
    # The earnings verdict must follow the P/E direction.
    chg = context["earnings"]["current"]["change_pct"]
    want = "different" if (chg is not None and chg < 0) else "similar"
    assert context["earnings"]["verdict"] == want, chg
    # The top-line answer must follow the marker/valuation rule,
    # and its deciding numbers must match the sibling blocks.
    tl = context["top_line"]
    fired = [mid for mid, flag in (
        ("pe", context["markers"]["pe_rising"]),
        ("hy_oas", context["markers"]["hy_above_5"]),
        ("unemployment", context["markers"]["unemployment_rising"]))
        if flag]
    assert tl["fired_count"] == len(fired), tl
    assert tl["fired"] == fired, tl
    assert tl["headline"] == _top_line_headline(
        len(fired), context["valuation"]["verdict"]), tl
    assert tl["valuation_verdict"] == context["valuation"]["verdict"]
    assert tl["as_of"] == context["daily_as_of"], tl
    assert tl["answer"] and tl["headline"], tl
    dec = tl["deciding"]
    assert dec["drawdown_pct"] == context["current"]["drawdown_pct"]
    assert dec["low_pct"] == context["current"]["low_pct"]
    assert dec["hy_oas"] == context["funding"]["hy_oas"]["value"]
    assert dec["pe_latest"] == context["earnings"]["current"]["pe_latest"]
    assert dec["pe_change_pct"] == context["earnings"]["current"]["change_pct"]
    assert dec["unrate_latest"] == context["macro"]["current_unrate_latest"]
    assert dec["cape_at_peak"] == \
        context["valuation"]["episodes"][-1]["cape_at_market_peak"]
    # The dashboard: one row per marker, in order, fired flags and
    # current values matching the markers and the sibling blocks;
    # monthly markers have no weekly value, and the direction word
    # follows the stated basis.
    dash = {r["id"]: r for r in context["marker_dashboard"]}
    assert list(dash) == ["pe", "hy_oas", "unemployment"], dash
    assert dash["pe"]["fired"] == context["markers"]["pe_rising"]
    assert dash["hy_oas"]["fired"] == context["markers"]["hy_above_5"]
    assert dash["unemployment"]["fired"] == \
        context["markers"]["unemployment_rising"]
    assert dash["pe"]["current"] == context["earnings"]["current"]["pe_latest"]
    assert dash["hy_oas"]["current"] == context["funding"]["hy_oas"]["value"]
    assert dash["unemployment"]["current"] == \
        context["macro"]["current_unrate_latest"]
    assert dash["pe"]["week_ago"] is None
    assert dash["pe"]["week_ago_note"], dash["pe"]
    assert dash["unemployment"]["week_ago"] is None
    assert dash["unemployment"]["week_ago_note"], dash["unemployment"]
    assert dash["pe"]["direction"] == _ctx_direction(
        dash["pe"]["current"], dash["pe"]["month_ago"])
    assert dash["unemployment"]["direction"] == _ctx_direction(
        dash["unemployment"]["current"], dash["unemployment"]["month_ago"])
    if dash["hy_oas"]["week_ago"] is not None:
        assert dash["hy_oas"]["direction"] == _ctx_direction(
            dash["hy_oas"]["current"], dash["hy_oas"]["week_ago"])
    # What changed: the motion word follows the stated threshold
    # rule on the week's depth change, the depths recompute from
    # the closes against the peak, now and the low match the
    # current block, and the low-moved flag matches the two lows.
    wc = context["what_changed"]
    assert wc["word"] in MOTION_WORDS, wc
    assert wc["threshold_pp"] == MOTION_THRESHOLD_PP, wc
    assert wc["word"] == _motion_word(wc["week_change_pp"]), wc
    assert wc["week_change_pp"] == round(
        wc["now"]["depth_pct"] - wc["week_ago"]["depth_pct"], 2), wc
    assert wc["month_change_pp"] == round(
        wc["now"]["depth_pct"] - wc["month_ago"]["depth_pct"], 2), wc
    for e in (wc["now"], wc["week_ago"], wc["month_ago"], wc["low"]):
        assert abs(e["depth_pct"]
                   - (e["close"] / wc["peak_close"] - 1) * 100) < 0.02, e
    assert wc["as_of"] == wc["now"]["date"] == context["daily_as_of"], wc
    assert wc["week_ago"]["date"] < wc["now"]["date"], wc
    assert wc["month_ago"]["date"] < wc["week_ago"]["date"], wc
    assert abs(wc["now"]["depth_pct"]
               - context["current"]["drawdown_pct"]) < 0.06, wc
    assert abs(wc["low"]["depth_pct"]
               - context["current"]["low_pct"]) < 0.06, wc
    assert wc["low"]["date"] == context["current"]["low_date"], wc
    if wc["low_week_ago"] is not None:
        assert wc["low_moved_week"] == (
            wc["low"]["close"] < wc["low_week_ago"]["close"]), wc
    assert wc["text"].startswith(
        "What changed: the market closed at a new record"
        if wc["now"]["depth_pct"] == 0.0 else
        "What changed: the fall is " + wc["word"]), wc["text"]
    assert "None" not in wc["text"] and "nan" not in wc["text"].lower()
    # What would change the answer: one row per condition, in
    # order; the three marker rows' fired flags match the markers
    # and the top-line count; every distance recomputes from the
    # sibling blocks; no halted CP spread appears as a trigger.
    wwc = context["what_would_change"]
    rows = {r["id"]: r for r in wwc["rows"]}
    assert list(rows) == ["hy_oas", "pe", "unemployment", "depth",
                          "ofr_fsi", "ai_capex"], rows
    assert wwc["fired_count"] == tl["fired_count"], wwc
    assert rows["hy_oas"]["fired"] == context["markers"]["hy_above_5"]
    assert rows["pe"]["fired"] == context["markers"]["pe_rising"]
    assert rows["unemployment"]["fired"] == \
        context["markers"]["unemployment_rising"]
    for r in wwc["rows"]:
        assert r["condition"] and r["current"] and r["trigger"], r
        assert r["distance"] and r["meaning"], r
        assert "CP–OIS" not in r["condition"]
        assert "FRA–OIS" not in r["condition"]
        if r["fired"]:
            assert r["distance"].startswith("Fired"), r
    hy_row = rows["hy_oas"]
    assert hy_row["current_value"] == hy
    assert hy_row["trigger_value"] == 5.0
    assert hy_row["distance_bp"] == round((5.0 - hy) * 100)
    pe_row = rows["pe"]
    assert pe_row["current_value"] == \
        context["earnings"]["current"]["pe_latest"]
    assert pe_row["trigger_value"] == \
        context["earnings"]["current"]["pe_at_peak"]
    assert pe_row["distance_points"] == round(
        pe_row["trigger_value"] - pe_row["current_value"], 2)
    un_row = rows["unemployment"]
    assert un_row["current_value"] == \
        context["macro"]["current_unrate_latest"]
    assert un_row["trigger_value"] == round(
        context["macro"]["episodes"][-1]["unrate_at_peak"] + 0.5, 1)
    assert un_row["distance_pp"] == round(
        un_row["trigger_value"] - un_row["current_value"], 1)
    depth_row = rows["depth"]
    assert depth_row["current_value"] == \
        context["current"]["drawdown_pct"]
    assert depth_row["low_value"] == context["current"]["low_pct"]
    assert depth_row["trigger_value"] == -20.0
    assert depth_row["trigger_level"] == round(
        context["current"]["peak_close"] * 0.8, 2)
    assert depth_row["fired"] == (
        context["current"]["low_pct"] <= -20.0)
    assert [c["id"] for c in depth_row["crossings"]] == \
        [e["id"] for e in rep["episodes"]
         if e["status"] == "complete"]
    ofr_row = rows["ofr_fsi"]
    assert ofr_row["current_value"] == \
        context["funding"]["ofr_fsi"]["value"]
    assert ofr_row["trigger_value"] == 0.0
    assert ofr_row["distance_points"] == round(
        -ofr_row["current_value"], 3)
    assert ofr_row["fired"] == (ofr_row["current_value"] >= 0)
    ai_row = rows["ai_capex"]
    assert ai_row["current_value"] == context["financing"]["capex_ocf"]
    assert ai_row["trigger_value"] == 1.0
    assert ai_row["headroom_bn"] == \
        context["financing"]["fed7_fcf_ttm_bn"]
    assert ai_row["fired"] == (
        context["financing"]["capex_ocf"] >= 1.0)
    assert wwc["intro"] and wwc["caveat"], wwc
    if tl["fired_count"] == 0:
        assert wwc["intro"].startswith(
            "None of the three markers has fired"), wwc["intro"]
    # The buildout scale block: every share recomputes from the
    # financing block's dollar figures and the stated GDP
    # denominators, and the interpretation follows the stated rule.
    fin = context["financing"]
    scale = fin["scale"]
    assert scale["capex_bn"] == fin["fed7_capex_ttm_bn"], scale
    assert scale["commitments_bn"] == \
        fin["ecb8_off_balance_sheet_bn"], scale
    assert scale["telecom_capex_bn"] == \
        fin["telecom_2000"]["capex_2000_bn"], scale
    assert abs(scale["capex_pct_gdp"]
               - scale["capex_bn"] / scale["gdp_bn"] * 100) < 0.02, \
        scale
    assert abs(scale["commitments_pct_gdp"]
               - scale["commitments_bn"] / scale["gdp_bn"] * 100) \
        < 0.02, scale
    assert abs(scale["telecom_pct_gdp"]
               - scale["telecom_capex_bn"]
               / scale["telecom_gdp_bn"] * 100) < 0.02, scale
    assert abs(scale["capex_share_vs_telecom"]
               - scale["capex_pct_gdp"]
               / scale["telecom_pct_gdp"]) < 0.02, scale
    assert scale["interpretation"] == _scale_interpretation(
        scale["capex_pct_gdp"], scale["telecom_pct_gdp"]), scale
    assert scale["gdp_quarter"] and scale["gdp_source"], scale
    assert scale["caveat"] and scale["market_cap_note"], scale
    # The 2022 false alarm: four columns in order, six marks in
    # order, the verdict and counts following the majority rule,
    # and 2022's depth recomputing from its peak/trough closes.
    # 2022 is a comparison column, never an eighth charted
    # episode: the representative set stays at seven.
    assert len(rep["episodes"]) == 7, rep["episodes"]
    fa = context["false_alarm_2022"]
    assert [c["id"] for c in fa["columns"]] == \
        ["2022", "current", "2000", "2007"], fa["columns"]
    assert [e["id"] for e in fa["episodes"]] == \
        ["2022", "current", "2000", "2007"], fa["episodes"]
    assert [m["id"] for m in fa["marks"]] == \
        ["valuation", "depth", "earnings", "credit",
         "unemployment", "macro_backdrop"], fa["marks"]
    for m in fa["marks"]:
        assert m["points_to"] in ("like_2022", "like_2000_2007",
                                  "unknown"), m
        assert m["label"] and m["detail"], m
    verdict, n22, ncrash = _false_alarm_verdict(fa["marks"])
    assert fa["verdict"] == verdict, fa["verdict"]
    assert fa["verdict"] in FALSE_ALARM_VERDICTS, fa["verdict"]
    assert fa["counts"] == {"like_2022": n22,
                            "like_2000_2007": ncrash}, fa["counts"]
    assert fa["intro"] and fa["headline"] and fa["verdict_text"]
    assert fa["caveat"], fa
    for r in fa["rows"]:
        assert r["mark"] and len(r["values"]) == 4, r
        assert all(v and "None" not in v and "nan" not in v.lower()
                   for v in r["values"]), r
    fa22 = fa["episodes"][0]
    depth22 = -round((fa22["peak_close"] - fa22["trough_close"])
                     / fa22["peak_close"] * 100, 2)
    assert abs(depth22 - fa22["depth_pct"]) < 0.01, fa22
    assert fa22["peak_date"] < fa22["trough_date"] \
        < fa22["regain_date"], fa22
    # The earnings/credit/unemployment marks must follow their
    # stated thresholds against the sibling blocks.
    fa_cur = fa["episodes"][1]
    earn_mark = next(m for m in fa["marks"]
                     if m["id"] == "earnings")
    assert earn_mark["points_to"] == (
        "like_2022" if fa_cur["pe_change_pct"] <= 0
        else "like_2000_2007"), earn_mark
    credit_mark = next(m for m in fa["marks"]
                       if m["id"] == "credit")
    assert credit_mark["points_to"] == (
        "like_2022" if hy < 5.0 else "like_2000_2007"), credit_mark
    assert fa_cur["hy_latest"] == hy, fa_cur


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
    "depth_pct_tr": "Deepest fall of the total-return index (dividends reinvested, Shiller's annual dividend rate paid monthly) below its level at the price peak month, before that level is regained.",
    "months_to_regain_peak_tr": "Months from the price peak month to the first month the total-return index is back at its peak-month level. Dividends after the last published month are held at that month's rate (dividends_estimated).",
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


# ----------------------------------------------------------------------
# base rate: how often a 10% fall from a record became a 20% fall
# ----------------------------------------------------------------------

BASE_RATE_DEFINITION = (
    "A fall is counted from every all-time record daily close (S&P "
    "500, S&P composite before 1957) to the next record. Falls that "
    "reached at least 10% below the record are listed; a fall 'became "
    "a crash' if it reached 20% below the record before a new record. "
    "Record to record means a long bear market is one fall: 1929 runs "
    "to the 1954 record. Price-only daily closes, 1927 onward.")


def _wilson(k: int, n: int, z: float = 1.96):
    """Wilson 95% interval for k successes in n, in percent."""
    if n == 0:
        return None
    ph = k / n
    den = 1 + z * z / n
    mid = (ph + z * z / (2 * n)) / den
    half = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / den
    return [round((mid - half) * 100), round((mid + half) * 100)]


def base_rate(daily) -> dict:
    """Record-to-record falls of 10% or more on daily closes, and the
    share that reached 20%, overall and among the falls that got at
    least as deep as the current one has so far. Recomputed from the
    daily archive at every build."""
    closes = list(zip(daily["date"].to_list(), daily["close"].to_list()))
    falls = []

    def start(d, v):
        return {"peak_date": d, "peak_close": v, "low_date": d,
                "low_close": v, "cross10": None, "cross20": None,
                "path": []}

    cur = start(*closes[0])
    for d, v in closes[1:]:
        if v >= cur["peak_close"]:
            if cur["cross10"]:
                cur["regain_date"] = d
                falls.append(cur)
            cur = start(d, v)
            continue
        if v < cur["low_close"]:
            cur["low_date"], cur["low_close"] = d, v
        dd = (v / cur["peak_close"] - 1) * 100
        cur["path"].append((d, dd))
        if dd <= -10 and cur["cross10"] is None:
            cur["cross10"] = d
        if dd <= -20 and cur["cross20"] is None:
            cur["cross20"] = d

    def pct(f):
        return round((f["low_close"] / f["peak_close"] - 1) * 100, 1)

    cur_low = pct(cur)

    def crossed(f, level):
        return next((d for d, dd in f["path"] if dd <= level), None)

    rows = []
    for f in falls:
        rows.append({
            "peak_date": str(f["peak_date"]),
            "peak_close": round(f["peak_close"], 2),
            "low_date": str(f["low_date"]),
            "low_pct": pct(f),
            "cross10_date": str(f["cross10"]),
            "cross20_date": str(f["cross20"]) if f["cross20"] else None,
            "regain_date": str(f["regain_date"]),
            "became_crash": f["cross20"] is not None,
        })

    def share(fs):
        k = sum(1 for f in fs if f["cross20"] is not None)
        return {"n": len(fs), "k": k,
                "share_pct": round(100 * k / len(fs)) if fs else None,
                "wilson_95_pct": _wilson(k, len(fs))}

    as_deep = [f for f in falls if crossed(f, cur_low) is not None]
    modern = [f for f in as_deep if f["peak_date"] >= dt.date(1950, 1, 1)]
    waits = sorted((f["cross20"] - crossed(f, cur_low)).days
                   for f in as_deep if f["cross20"] is not None)
    near = [r for r in rows if not r["became_crash"] and r["low_pct"] <= -15]
    return {
        "definition": BASE_RATE_DEFINITION,
        "falls": rows,
        "current": {
            "peak_date": str(cur["peak_date"]),
            "peak_close": round(cur["peak_close"], 2),
            "low_date": str(cur["low_date"]),
            "low_pct": cur_low,
            "cross10_date": str(cur["cross10"]) if cur["cross10"] else None,
            "in_progress": cur["cross10"] is not None,
        },
        "all_10pct": share(falls),
        "as_deep_as_current": {**share(as_deep), "threshold_pct": cur_low},
        "as_deep_since_1950": {**share(modern), "threshold_pct": cur_low},
        "median_days_to_20_from_current_depth": (
            waits[len(waits) // 2] if waits else None),
        "near_misses": [{"peak_date": r["peak_date"], "low_pct": r["low_pct"]}
                        for r in near],
        "as_of": str(closes[-1][0]),
    }


# Bundle sections computed from the fetched data rather than fetched
# themselves: their statuses stay out of the sources-live count.
ANALYSIS_KEYS = ("context", "base_rate", "recession", "analogs",
                 "warnings", "backdrop", "path_match")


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
    arch_nominal_gdp = load_archive_nominal_gdp(data_dir)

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
    fred_gdp = _fetch(statuses, "fred_gdp", fetch_fred_series,
                      "GDP", transport=transports.get("fred_gdp"))
    fred_usrec = _fetch(statuses, "fred_usrec", fetch_fred_series,
                        "USREC", transport=transports.get("fred_usrec"))
    macro_frames, statuses["fred_macro"] = regime.fetch_macro(
        fetch_fred_series, transport=transports.get("fred_macro"))
    macro_hist = regime.assemble(regime.load_archive(data_dir), macro_frames)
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
    nominal_gdp = assemble_nominal_gdp(arch_nominal_gdp, fred_gdp)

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

    # ---------------- base rate ----------------
    # From the assembled daily frame; keep the last good on failure.
    base = None
    if daily is not None:
        try:
            base = base_rate(daily)
        except Exception as e:  # noqa: BLE001 - keep-last-good policy
            statuses["base_rate"] = {"status": "error",
                                     "error": str(e)[:200]}
    if base is None and arch_bundle is not None:
        base = arch_bundle.get("base_rate")
    analyses = {}
    for key, fn in (("recession", lambda: regime.recession_block(base, macro_hist)),
                    ("analogs", lambda: regime.analogs_block(base, monthly, macro_hist, daily)),
                    ("warnings", lambda: regime.warnings_block(
                        base, monthly, macro_hist, daily, regime.load_margin(repo))),
                    ("backdrop", lambda: regime.backdrop_block(rep, monthly, macro_hist)),
                    ("path_match", lambda: path_match.path_match_block(daily, rep)),):
        try:
            if base is None and key not in ("backdrop", "path_match"):
                raise RuntimeError("no base rate")
            analyses[key] = fn()
            statuses[key] = {"status": "live"}
        except Exception as e:  # noqa: BLE001 - keep-last-good policy
            statuses[key] = {"status": "error", "error": str(e)[:200]}
            analyses[key] = arch_bundle.get(key) if arch_bundle else None

    # ---------------- write the archive ----------------
    monthly.write_csv(data_dir / "monthly.csv")
    quarterly.write_csv(data_dir / "quarterly.csv")
    annual.write_csv(data_dir / "annual_gdp.csv")
    if nominal_gdp.height:
        nominal_gdp.write_csv(data_dir / "nominal_gdp.csv")
    if daily is not None:
        daily.write_csv(data_dir / "daily.csv")
    if macro_hist is not None:
        macro_hist.write_csv(data_dir / regime.ARCHIVE_NAME)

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
        "nominal_gdp": (str(nominal_gdp["date"].max())
                        if nominal_gdp.height else None),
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

    # ---------------- context section ----------------
    # Recomputed from the assembled frames and the site's AI
    # financing and pulse bundles in the tree, so the "where are we"
    # numbers stay current on every run. If the bundles are missing
    # or the AI re-derivation disagrees with them, keep the last
    # archived context and record the error — the run never fails
    # over the context section, and the page never shows a context
    # built from unchecked inputs.
    context = None
    if current_episode is not None:
        try:
            context = build_context(rep, monthly, repo, current_episode,
                                    as_of, daily_as_of,
                                    daily=daily, macro_frames=macro,
                                    nominal_gdp=nominal_gdp)
            validate_context(context, rep)
        except Exception as e:  # noqa: BLE001 - keep-last-good policy
            statuses["context"] = {"status": "error",
                                   "error": str(e)[:200]}
    if context is None and arch_bundle is not None:
        context = arch_bundle.get("context")

    edges = data_edges(monthly, today_et)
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
            "unverified": unverified_items(edges),
            "data_edges": edges,
            "fetch_summary": {
                "live": sorted(k for k, v in statuses.items()
                               if k not in ANALYSIS_KEYS and v.get("status") == "live"),
                "failed": sorted(k for k, v in statuses.items()
                                 if k not in ANALYSIS_KEYS and v.get("status") != "live"),
                "context": statuses.get("context", {}).get("status", "live"),
            },
            "current_episode": current_episode,
        },
        "crises": crises_out,
        "windows": windows,
        "representative": rep,
        "context": context,
        "base_rate": base,
        **analyses,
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
        "cadence": "Daily (07:23 UTC)",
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
            "nominal_gdp": {
                "source": "FRED GDP (BEA)",
                "source_url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=GDP",
                "definition": "Nominal GDP, billions of dollars, SAAR",
                "frequency": "quarterly",
                "status": statuses.get("fred_gdp", {}).get("status", "error"),
                "last_observation": last_obs["nominal_gdp"],
                "n_observations": nominal_gdp.height,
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
