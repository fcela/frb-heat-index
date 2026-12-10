# Evidence — "Comparing crises" data package

Built 2026-12-09 (all fetches this date unless noted). Builder: `scratch/build_package.py`
(Polars; rerun it to reproduce every number in this package from the staged source files in
`scratch/`). As-of: market series through November 2026; GDP (BEA) through 2026-Q3;
Maddison through 2022; MeasuringWorth through 2025.

Revision 2026-12-10: the window normalization changed from "rebased to 100 at the peak" to
percent change vs peak — (y[t] / y[peak] − 1) × 100, exactly 0.0 at the peak — and the GDP
windows' x-axes changed from quarter/year counts to months from peak (BEA: 3-month steps;
historical: 12-month steps). The underlying data did not change; only the window values and
the GDP window x-axis keys changed. The normalization statements below are updated to the
new form; the fetch and overlap evidence is unchanged.

Revision 2026-12-10 (second): the charts were rebuilt to the reference form — seven
representative episodes (1929, 1973–74, 1987, dot-com, financial crisis, COVID, current
2026) on months −36 to +36, daily closing prices on the nominal chart, each monthly series
measured from its own peak month, GDP at the NBER peak quarter (or the quarter containing
the market peak where there is no recession). Peaks were determined from the data at build
time: daily peaks are the maximum Yahoo ^GSPC daily close in the search windows recorded
in the bundle (`representative.episodes[].peak_search`); the full daily history is archived
in `daily.csv` (24,853 closes, 1927-12-30 to 2026-12-09). 2022 was considered and left out
(shallowest fall, −25.4% daily, slow-grind shape duplicating 1973–74). The eighteen-crisis
table and bundle stay complete; only the charts narrowed. The old drawdown chart is gone —
it duplicated the nominal series exactly. The workflow moved from monthly (5th) to daily
(08:00 UTC); the daily run refreshes the current episode's latest-value callout from the
latest Yahoo close. Daily peaks/troughs/depths: 1929 Sep 16 1929 31.86 / Jun 1 1932 4.40
−86.19%; 1973 Jan 11 1973 120.24 / Oct 3 1974 62.28 −48.20%; 1987 Aug 25 1987 336.77 /
Dec 4 1987 223.92 −33.51%; dot-com Mar 24 2000 1,527.46 / Oct 9 2002 776.76 −49.15%;
financial crisis Oct 9 2007 1,565.15 / Mar 9 2009 676.53 −56.78%; COVID Feb 19 2020
3,386.15 / Mar 23 2020 2,237.40 −33.92%; current Oct 6 2026 7,818.93, latest close
Dec 9 2026 7,258.07 (−7.17% vs peak), low since peak Nov 20 2026 6,910.39 (−11.62%).
Note: the epoch-start Yahoo long-history URL (period1=0) starts at 1970-01-01 and silently
drops the 1927–1969 closes; the builder uses the first-trade-date form (period1=
−1325583000). Fetches on this build: live — Shiller, arestockscheap, BLS, Yahoo, Maddison,
MeasuringWorth; failed (known egress blocks from this VM, archive kept) — multpl ×2
(empty replies), FRED ×4 (60 s timeouts).

## Files delivered

| file | contents |
| --- | --- |
| `crises.json` | Market crises (18), ±120-month windows, `representative` (7 episodes, ±36-month windows), `gdp_episodes` (BEA quarterly, 12), `gdp_historical` (Maddison annual, 22) |
| `monthly.csv` | 1,871 months, 1871-01 to 2026-11: `date, price_nominal, cape, pe_trailing, cpi, price_real, pe_estimated, cape_estimated` |
| `daily.csv` | 24,853 daily closes, 1927-12-30 to 2026-12-09: `date, close` (Yahoo ^GSPC, full history from the first trade date) |
| `quarterly.csv` | 319 quarters, 1947-Q1 to 2026-Q3: `date, gdpc1, pop, pop_estimated, gdpc1_pc` |
| `annual_gdp.csv` | 1790–2025: `year, gdppc_maddison, pop_maddison, mw_real_gdp, mw_pop, mw_gdp_pc` |

## Sources (every URL, fetch date, coverage)

### Market series

- Robert Shiller, Yale, `ie_data.xls` — http://www.econ.yale.edu/~shiller/data/ie_data.xls
  (local copy `/tmp/ie_data.xls`, downloaded before this session; read 2026-12-09).
  Coverage in file: 1871-01 to **2023-09, but 2023-09 is provisional** (file footnote:
  "Sept price is Sept 1st close, Aug/Sept CPI estimated, Sept GS10 is Sept 1st value").
  Sept 1, 2023 close was indeed 4515.77, confirming the footnote. **Used only through 2023-08.**
  D and E end 2023-06 (last: D 68.71, E 181.17). CAPE first non-null 1881-01.
- multpl.com Shiller PE by month — https://www.multpl.com/shiller-pe/table/by-month
  (page text fetched via browser, crawled 2026-11-17 20:30 UTC). Latest complete month Oct 2026
  = 40.60; Nov 1, 2026 = 39.82 (in-progress month, provisional — dropped); mid-month snapshot
  Nov 16, 2026 = 39.16. Table runs back to 1871.
- multpl.com S&P 500 historical prices by month —
  https://www.multpl.com/s-p-500-historical-prices/table/by-month
  (page text fetched via browser, crawled 2026-11-19 13:00 UTC). Latest complete month Oct 2026
  = 7,726.69; Nov 1, 2026 row = 7,599.65 — see the Nov-2026 note below; in-progress month dropped.
  Rows are monthly averages dated the 1st.
- multpl.com trailing P/E by month — https://www.multpl.com/pe-ratio/table/by-month
  **Never directly fetched**: a `browser.open` on this URL failed once with a network error and was
  not repeated. Its definition and values come from the arestockscheap republication (next line),
  which states the series is "Shiller monthly S&P 500 price divided by his trailing-12-month
  (as-reported/GAAP) earnings, back to 1871", and from its own page text: monthly values
  Sep 2026 26.0, Oct 2026 est 25.4, Nov 2026 est 23.7, Dec 2026 est 23.1; historical average 16.2,
  median 15.1, range 5.3–123.7 (highest May 2009). See "Unverified items".
- arestockscheap.com (third-party republication of the multpl-collected Shiller series) —
  https://arestockscheap.com/api/metrics/us-pe-ratio.csv and
  https://arestockscheap.com/api/metrics/us-cape.csv (fetched by curl 2026-12-09).
  PE 1871-01 (11.1) to 2026-12 (23.08); CAPE 1871-02 (10.92) to 2026-12 (38.33).
  **Use: PE extension only** (see decisions). CAPE used only as a cross-check.
- Yahoo Finance ^GSPC v8 chart API —
  https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?period1=0&period2=1799999999&interval=1d
  (fetched by curl 2026-12-09). 14,357 daily bars, 1970-01-02 to 2026-12-09. Dec 9, 2026 bar
  dropped (today's partial bar). Latest complete close Dec 8, 2026 = 7,257.08.
- BLS CPI-U NSA (CUUR0000SA0) and unemployment (LNS14000000) via BLS public API v2 —
  https://api.bls.gov/publicAPI/v2/timeseries/data/CUUR0000SA0 (fetched by curl 2026-12-09,
  no key; the API throttles after bursts — single queries with delays succeed).
  NSA CPI 2023-09 to 2026-10; latest Oct 2026 = 337.511. UNRATE 2025-01 to 2026-11.
- FRED series via a vendored public snapshot + live tails (see "Egress blocks" below):
  FRED CPIAUCSL, FEDFUNDS, GDPC1, UNRATE, USREC, GS10 from the GitHub repo `shergin/malevich`,
  `demos/fred/data/` (snapshot fetched 2026-08-03 per its README; US federal data, public domain),
  downloaded via raw.githubusercontent.com 2026-12-09. FEDFUNDS live tail Jul–Nov 2026,
  USREC live tail Jul–Nov 2026, and GDPC1 live full series from FRED fredgraph CSVs via
  browser text fetch (crawled 2026-12-09 22:42–22:44 UTC).

### GDP / historical

- FRED GDPC1 — https://fred.stlouisfed.org/graph/fredgraph.csv?id=GDPC1 (live, crawled 2026-12-09
  22:43 UTC; ends 2026-Q3 = 24,665.201). Real GDP, billions of chained 2017 dollars, SAAR.
- FRED A939RC1Q052SBEA (real GDP per capita) — **not used**: its fredgraph CSV 404s
  (see "Unverified items"). Per-capita is computed instead (see decisions).
- FRED USREC — https://fred.stlouisfed.org/graph/fredgraph.csv?id=USREC (live tail crawled
  2026-12-09 22:44 UTC; 0 for Jul–Nov 2026).
- MeasuringWorth, Johnston & Williamson, "What Was the U.S. GDP Then?" (2026) —
  https://www.measuringworth.com/datasets/usgdp/export.php?year_source=1790&year_result=2025&use[]=REALGDP
  and `...&use[]=POPULATION` (fetched by curl 2026-12-09). Real GDP, millions of 2017 dollars,
  1790 (4,975) to 2025 (23,850,400); population 1790–2025 (2025: 341,945,000).
- Angus Maddison Project Database 2023 (Bolt & van Zanden 2024), DOI 10.34894/INZBF2 —
  https://dataverse.nl/api/access/datafile/421302 (file `mpd2023_web.xlsx`, 4,903,804 bytes,
  downloaded by curl 2026-12-09). Sheet "Full data": USA GDP per capita non-null 1650–2022
  (226 years), 2011 international dollars; population in thousands. Samples: 1870: 4,803.00;
  1929: 11,954.24; 1933: 8,048.22; 1937: 11,295.10; 1946: 14,822.47; 2022: 58,487.47.
- NBER business-cycle dates — **nber.org was down (maintenance page) on all URLs 2026-12-09**,
  crawled 22:36–22:37 UTC. NBER dates therefore come from FRED USREC (which republishes the NBER
  dates) cross-checked against Wikipedia's "List of recessions in the United States"
  (crawled 2026-11-28). Result: **zero disagreements** (see below).
- Balke & Gordon (1989) quarterly real GNP 1869–1938, NBER "American Business Cycle" tables —
  https://www.nber.org/data/abc/abcq.csv — **checked, unavailable 2026-12-09**: NBER site down;
  curl returned the 7,155-byte maintenance HTML, not data. No third (GNP) panel.
- Historical Statistics of the United States (Carter et al., Millennial Edition, Cambridge) —
  **checked, rejected**: paywalled (hsus.cambridge.org subscription). Its essay notes BEA estimates
  begin 1929 and it carries a real per-capita gross product series 1790–2000 (Table Ca9–19) and the
  Balke–Gordon "Standard Series" 1869–1909 (Table Ca208–212), but no data tables are freely downloadable.

## Overlap checks (all computed in this session, `scratch/checks.json`)

- **Yahoo monthly average vs Shiller P, 1970-01–2023-08 (n=644):** mean abs diff 0.034,
  max abs diff 6.53, max abs pct 4.42%, corr 1.0000. 487/644 months match to the cent;
  639/644 within 0.5. Worst months: Aug 2016 (Yahoo 2,177.48 vs Shiller 2,170.95),
  Jul 1974 (82.82 vs 79.31), Nov 2000 (1,375.04 vs 1,378.04). In 4 months Shiller's P equals
  Yahoo's month-end close to the cent (1974-07, 1978-12, 1984-09, 2016-08) — Shiller's file has
  occasional months where the published value is the month-end close rather than the monthly
  average. Immaterial for the crisis rule (max effect 4.4% in one low-price month, Jul 1974,
  inside the 1973–74 decline whose trough is Dec 1974).
- **multpl Jan sample vs Shiller P, Jan 1994–2023 (n=30):** max abs diff 0.005 — the splice is
  proven identical to rounding.
- **multpl price extension vs Yahoo monthly average, 2023-09–2026-10 (n=38):** mean abs diff 1.61,
  max abs diff 23.96, max abs pct 0.44%. 33/38 months match to the cent; the five differing months
  are Oct 2023 (4,258.98 vs 4,269.40), Apr 2024 (5,095.46 vs 5,112.49), Jul 2024 (5,542.89 vs
  5,538.00), Aug 2024 (5,502.17 vs 5,478.21), Sep 2024 (5,626.12 vs 5,621.26). These are
  multpl-side quirks (its published monthly averages differ slightly from the Yahoo-derived mean
  in those months); ≤0.44%, immaterial for the rule, and the published multpl values are kept.
- **multpl CAPE vs Shiller CAPE, Jun–Jul 2023:** 29.94 = 29.94 and 30.89 = 30.89 exactly.
- **arestockscheap CAPE vs Shiller CAPE (n=1,712):** mean abs diff 0.0026, max abs diff 0.17
  (Aug 2023: asc 30.30 vs Shiller 30.47 — the Aug 2023 price quirk propagating), corr 1.0000.
- **arestockscheap PE vs Shiller P/E, through 2023-06 (n=1,830):** mean abs diff 0.0026,
  max abs diff 0.065 (worst Apr–Jul 1991), corr 1.0000.
- **Shiller CPI (NSA) vs FRED CPIAUCSL (SA), 1947–2023 (n=920):** mean abs diff 0.249,
  max abs diff 2.043 — consistent with a seasonal-adjustment gap, and it confirms Shiller's CPI
  is NSA. BLS SA Jun 2026 = 332.568 exactly equals vendored CPIAUCSL Jun 2026; May 2026 SA
  333.979 also exact; Oct 2026 SA 337.476 vs NSA 337.511.
- **BLS UNRATE vs vendored FRED UNRATE, 2025-01–2026-06 (n=18):** max abs diff 0.0 — identical.
- **Yahoo vs multpl, Oct 2026:** monthly average 7,726.69 = multpl Oct 1 row 7,726.69 exactly.
- **Nov 2026 multpl row is a partial-month average:** multpl's Nov 1 row (7,599.65) equals the
  Yahoo mean of Nov 2–4 closes exactly (7,541.40 + 7,568.92 + 7,688.62)/3 = 7,599.65, while the
  Yahoo mean through Nov 18 is 7,496.51. The row was a month-to-date average through Nov 4 only,
  so it is provisional and dropped; Nov 2026 price = Yahoo full-month average 7,390.20
  (20 trading days).
- **GDPC1 vintage:** vendored (2026-08-03) vs live (2026-12-09) agree exactly at all grid points
  1950–2020 (diff 0.0%), but differ from 2021-Q1 onward: 2021-Q1 +0.116%, 2025-Q2 +0.48%,
  2026-Q2 +0.566% (vendored 24,270.599 vs live 24,408.011); max abs pct diff 0.566% over the
  22 overlapping quarters. Package uses vendored ≤2020 and live ≥2021-Q1.
- **Maddison vs MeasuringWorth per-capita annual growth, overlap n=222:** mean abs diff 1.44 pp,
  corr 0.8437. Level ratio Maddison/MW: 1.349 in 1870, 0.886 in 2022 — the two series are in
  different units (2011 international dollars vs 2017 dollars) and rest on different historical
  reconstructions, so levels are not comparable; growth rates agree moderately. Maddison is the
  panel series; MW is the cross-check column in `annual_gdp.csv`.

## The crisis rule and what it gives

Rule (applied to the monthly-average nominal price): a local peak is a month whose price is the
maximum over ±6 months. For each peak, the trough is the minimum price after the peak before the
price regains the peak (or the series end). A crisis is a peak-to-trough fall ≥20%. Peaks inside
an already-recorded peak→trough span are skipped; peaks after the trough start a new episode even
before the old peak is regained.

Result: 17 crises + the current episode (18 rows in `crises.json`).

| id | peak | trough | depth % | months to regain |
| --- | --- | --- | --- | --- |
| c01 | 1872-05 | 1877-06 | 47.30 | 93 |
| c02 | 1881-06 | 1896-08 | 42.10 | 234 |
| c03 | 1902-09 | 1903-10 | 29.27 | 30 |
| c04 | 1906-09 | 1907-11 | 37.69 | 35 |
| c05 | 1909-12 | 1921-08 | 37.38 | 181 |
| c06 | 1929-09 | 1932-06 | 84.76 | 300 |
| c07 | 1932-09 | 1933-03 | 24.58 | 8 |
| c08 | 1934-02 | 1935-03 | 25.71 | 18 |
| c09 | 1937-02 | 1942-04 | 56.71 | 110 |
| c10 | 1946-05 | 1949-06 | 25.29 | 49 |
| c11 | 1961-12 | 1962-06 | 22.46 | 21 |
| c12 | 1968-12 | 1970-06 | 29.02 | 39 |
| c13 | 1973-01 | 1974-12 | 43.35 | 90 |
| c14 | 1987-08 | 1987-12 | 26.84 | 23 |
| c15 | 2000-08 | 2003-02 | 43.65 | 81 |
| c16 | 2007-10 | 2009-03 | 50.82 | 65 |
| c17 | 2021-12 | 2022-10 | 20.29 | 24 |
| c18 | 2026-10 | — (incomplete) | 4.35 to date | incomplete |

Expected episodes vs the rule:

- **Found:** 1929, 1937, 1946, 1962, 1968–70, 1973–74, 1987, 2000–02, 2007–09, 2022, current.
  1987 **is** captured (26.84%) — monthly averaging did not push it below 20%.
  The 2000 peak is 2000-08 (monthly average 1,485.46), not 2000-03: the March 2000 daily peak was
  higher, but the August 2000 monthly average was higher.
- **Missed, and why (not forced):**
  - **1966** — monthly-average peak-to-trough was about −16%, below the 20% line.
  - **1980–82** — about −14% on monthly averages (daily closes fell ~−27% peak-to-trough, but
    the monthly averaging smooths it below the line).
  - **1990** — about −14% on monthly averages (intraday peak-to-trough was −19.9%).
  - **2020 (COVID)** — Feb 2020 monthly average ≈ 3,137 vs Mar 2020 ≈ 2,583, about −17.7% on
    monthly averages; the −34% daily peak-to-trough fall is invisible to a monthly-average rule.
- **Merged episodes (a property of the regain definition, not a bug):** where the market never
  regained a prior peak, the rule folds later declines into one long episode: 1872–77 (Panic of
  1873 and the Long Depression), 1881–96 (spans the Depression of 1882–85 and the Panics of 1893
  and 1896), 1909–21 (spans 1913–14 and the post-WWI slump), 1937–42 (spans the 1937–38 recession
  and the 1939–42 decline). Contexts in `crises.json` say this plainly.
- **Small intra-Depression episodes the rule finds:** 1932-09 (24.58%) and 1934-02 (25.71%) —
  brief rally highs inside the Great Depression that fell back within months.
- **Rule-found episode not on the expected list:** 1902-09 → 1903-10, 29.27% ("Rich Man's Panic").

## Current episode

- **Latest high to date: October 2026, monthly-average price 7,726.69; CAPE 40.60 at the peak;
  trailing P/E 25.4 at the peak (estimated — see below).**
- Daily record close: **Oct 6, 2026 = 7,818.93** (all-time max close in the Yahoo file; matches the
  exent.ai report of an Oct 6 record of 7,818.93). Nov 20, 2026 low = 6,910.39 (−11.62% from the
  record close). Latest complete close Dec 8, 2026 = 7,257.08. Nov 2026 monthly average 7,390.20,
  a 4.35% drawdown from the October monthly average.
- Recent closes verified against the site's own data: pre-drop ≈ 7,406 (Dec 3 close 7,405.98),
  Dec 4, 2026 = 7,297.07, Dec 7, 2026 = 7,222.54 — all match.
- Labelled "latest high to date", not a confirmed peak; window contains only the data that exists.

## GDP panels

### BEA quarterly (`gdp_episodes`, 12 episodes)

NBER peaks derived from FRED USREC (peak = month before USREC first turns 1). 35 episodes found in
USREC 1854-12–2026-06 plus the live tail; the first is a file-start fragment (the file begins
mid-recession in Dec 1854; the derived "peak 1854-11" is spurious — the real peak was ~Jul 1853)
and is dropped, leaving 34. **Cross-check against NBER's published dates (via Wikipedia's
recession list, since nber.org was down): zero disagreements**, including all 12 expected
post-1947 peaks exactly as listed in the task (Nov 1948, Jul 1953, Aug 1957, Apr 1960, Dec 1969,
Nov 1973, Jan 1980, Jul 1981, Jul 1990, Mar 2001, Dec 2007, Feb 2020).

| id | peak qtr | trough qtr | depth % (real GDP pc) | qtrs to trough | qtrs to regain |
| --- | --- | --- | --- | --- | --- |
| g01 | 1948-Q4 | 1949-Q4 | 3.20 | 4 | 5 |
| g02 | 1953-Q3 | 1954-Q2 | 3.16 | 3 | 6 |
| g03 | 1957-Q3 | 1958-Q2 | 4.17 | 3 | 6 |
| g04 | 1960-Q2 | 1961-Q1 | 1.44 | 3 | 5 |
| g05 | 1969-Q4 | 1970-Q4 | 1.34 | 4 | 3 |
| g06 | 1973-Q4 | 1975-Q1 | 4.27 | 5 | 9 |
| g07 | 1980-Q1 | 1980-Q3 | 2.74 | 2 | 4 |
| g08 | 1981-Q3 | 1982-Q4 | 3.66 | 5 | 8 |
| g09 | 1990-Q3 | 1991-Q1 | 2.03 | 2 | 7 |
| g10 | 2001-Q1 | 2001-Q4 | 0.24 | 3 | 1 |
| g11 | 2007-Q4 | 2009-Q2 | 5.12 | 6 | 22 |
| g12 | 2020-Q1 | 2020-Q2 | 7.97 | 1 | 3 |

Notes: 2001 per-capita depth is only 0.24% — the 2001 recession barely dented real GDP per capita.
2020 depth 7.97% is the COVID quarter. All 12 episodes regained their peak.
**No current GDP episode:** USREC = 0 for Jul–Nov 2026.
Windows: months −120 to +120 around the peak quarter (quarterly observations, 3 months
apart), real GDP and real GDP per capita (0.0 at the peak quarter, as percent change vs
peak), on separate charts. Nulls only past the data edge.

### Historical annual (`gdp_historical`, 22 episodes)

Separate panel using Maddison GDP per capita (2011 international dollars), annual, 1870–2022
(Maddison US gdppc is non-null from 1650, but the panel starts with the 1857 recession).
It covers all 22 pre-1947 NBER recessions — the episodes BEA data alone would miss, including
1929 (depth 32.67% per capita, 1929→1933, 11 years to regain), 1937 (6.81%), and the
19th-century episodes back to the Panic of 1857. Windows: −120/+120 months around the peak year
(annual observations, 12 months apart), Maddison gdppc plus the MeasuringWorth aggregate
real-GDP series as a cross-check on its own chart (both 0.0 at the peak year, as percent
change vs peak).

**Annual-data limitations, recorded in each episode's `note`:**

- Depth is the calendar-year change from peak year to trough year; it understates intra-year
  depth. In seven episodes the trough-year value is *above* the peak-year value (negative
  `depth_pct_pc`: 1857 −0.49%, 1865 −2.47%, 1890 −2.20%, 1895 −3.45%, 1899 −0.99%, 1910 −3.53%,
  1923 −0.50%) and in 1873 it is −11.71% despite a 65-month recession — because calendar-year
  averaging includes the recovery and, for the 1870s, underlying growth. The annual series cannot
  show the within-period low.
- **1945 is degenerate:** peak Feb 1945, trough Oct 1945 fall in the same calendar year, so the
  annual depth is 0.0 by construction and years-to-trough is 0. Kept with this note rather than
  dropped.
- Maddison's pre-1929 US estimates rest on benchmark-year estimates with interpolation between
  benchmarks; MeasuringWorth warns its pre-1909 values "should not be used for sophisticated
  time-series analysis". These are historical estimates, not BEA accounts.

### The 1947 join

Two panels, not a splice. The BEA quarterly panel (chained 2017 dollars, 1947+) and the Maddison
annual panel (2011 international dollars, pre-1947) differ in units, method, and frequency; the
package keeps them separate and the page must mark the 1947 break clearly. `annual_gdp.csv`
carries both series side by side for audit.

## Decisions and their reasons

1. **Price source: Shiller P through 2023-08 + multpl extension 2023-09–2026-10 + Yahoo-derived
   Nov 2026 average.** The multpl price table is the same underlying series as Shiller P:
   the 30-January sample matches Shiller to 0.005 max, and the extension matches Yahoo monthly
   averages to the cent in 33/38 months. Shiller's 2023-09 row is dropped as provisional (see
   above) and replaced by multpl's 2023-09 (4,409.10, matching Yahoo's 4,409.09).
2. **Aug 2023 price:** Shiller 4,457.36 vs multpl 4,426.24 (+0.7%). Yahoo's monthly average
   adjudicates: the multpl value is kept (it is the published continuation); the Shiller Aug 2023
   value is an outlier in his frozen file. Recorded here; the 0.7% difference does not move any
   crisis.
3. **CAPE: Shiller through 2023-08 + multpl 2023-09–2026-10; Nov 2026 null.** multpl had not
   published a complete Nov 2026 CAPE in fetchable form. arestockscheap's Nov 2026 CAPE estimate
   (38.37) is recorded here only, not used. asc CAPE is a cross-check only (its Oct 2026 value
   40.27 differs from multpl's 40.60 by 0.33 — it computes its own CAPE).
4. **Trailing P/E: Shiller-computed (P/E) through 2023-06 + arestockscheap (multpl-collected)
   2023-07–2026-09; Oct/Nov 2026 are the publisher's estimates, flagged `pe_estimated=1`**
   in `monthly.csv` and `pe_at_peak_estimated` in `crises.json`. Dec 2026 dropped (in-progress).
   The multpl PE table itself was never directly fetched (see "Unverified items").
5. **CPI: NSA throughout, to match Shiller.** The task's parenthetical "CPI-U NSA" for FRED
   CPIAUCSL is wrong: **CPIAUCSL is seasonally adjusted.** Proof: BLS SA Jun 2026 = 332.568
   exactly equals vendored CPIAUCSL Jun 2026 (and May 2026 SA 333.979 matches too). So the
   extension uses BLS NSA (CUUR0000SA0) directly, not FRED CPIAUCSL. Shiller CPI vs FRED
   CPIAUCSL-SA differs by a seasonal-scale 0.249 mean abs (see checks). Real price =
   nominal / NSA CPI × 100.
6. **Oct 2025 CPI is null — never published** (2025 government shutdown; BLS returns "-",
   and the vendored FRED series is also null for Oct 2025). Real price therefore has a 1-month
   gap in Oct 2025, and CPI YoY is null for Oct 2025 and Oct 2026 (each needs the Oct 2025
   value). No interpolation. UNRATE Oct 2025 is likewise null.
7. **Nov 2026 CPI is not yet available** (released Dec 10, 2026), so Nov 2026 has no CPI, no
   real price, and no CAPE. Price and P/E are the only Nov 2026 values.
8. **Real GDP per capita is computed, not the FRED series:** GDPC1 × 1e9 / population, population
   = MeasuringWorth annual (July 1) linearly interpolated to quarters; 2026 quarters extrapolate
   the 2024→2025 growth rate (+0.539%/yr) and are flagged `pop_estimated=1` in `quarterly.csv`
   (2026-Q3 population 343,787,879; gdpc1_pc 2026-Q3 = 71,745.41 in 2017 dollars).
   Validation against FRED A939RC1Q052SBEA was not possible (its fredgraph CSV 404s).
9. **GDPC1 vintage:** vendored ≤2020 + live ≥2021-Q1 (see the vintage check above). The page must
   state plainly that GDP is revised and vintages move.
10. **Macro windows:** UNRATE (1948+, BLS tail Jul–Nov 2026, verified identical to FRED on the
    18-month overlap), FEDFUNDS (1954-07+, live tail Jul–Nov 2026: 3.63, 3.63, 3.75, 3.88, 3.88),
    CPI YoY (computed from NSA CPI). Nulls where a series had not started or the window runs past
    the data edge; never backfilled.

## Egress blocks and fallbacks used

- **multpl.com: blocked from this VM** — all three tables exit 52 (empty reply) via curl and
  python requests. Worked around with `browser.open` text fetches of the tables (fresh crawls
  2026-11-17 and 2026-11-19) and the arestockscheap CSV republication.
- **fred.stlouisfed.org: blocked/hung from this VM** — fredgraph CSV TLS handshake completes
  then 0 bytes; timeouts at 25s/30s/90s; also fails with `-4` and via the `/data/` variant.
  Worked around with `browser.open` text fetches of the fredgraph CSVs (fresh crawls
  2026-12-09 22:42–22:44 UTC) and the vendored 2026-08-03 FRED snapshot (shergin/malevich).
- **Wayback Machine:** 429 bot-block via curl; the availability API works (no multpl PE snapshot
  near Dec 2026; an NBER cycles snapshot exists 2026-12-02 00:02:09 but its playback 403s via
  browser — not retried).
- **BLS API** works (api.bls.gov) but throttles after bursts; single queries with delays succeed.
  download.bls.gov returns "Access Denied" HTML.
- **Yahoo v8 chart API, dataverse.nl, measuringworth.com, raw.githubusercontent.com, api.github.com,
  arestockscheap.com** all work via curl.

## Sanity checks (asserted in `build_package.py`, all pass)

- Normalization exactly 0.0 at month 0 for all 18 market crises, all 12 BEA GDP
  episodes, and all 22 historical GDP episodes (percent change vs peak; the x-axis is
  months from peak on every window).
- Depths recompute from the monthly/quarterly/annual series.
- `monthly.csv`: 1,871 rows, unique dates, no gaps in the 1871-01–2026-11 index.
  Null counts: CAPE 121 (120 months 1871–1880 before CAPE starts + Nov 2026); CPI 2 and
  real price 2 (Oct 2025 never published + Nov 2026 not yet released); price and P/E 0 nulls.
- `quarterly.csv`: 319 rows, zero nulls. `annual_gdp.csv`: 1790–2025 (236 rows);
  Maddison gdppc has 13 null years and Maddison population 33 null years inside 1790–2025
  (early gaps in the Maddison series); MW columns are complete.
- Current episode window ends at the latest complete month (Nov 2026); no extrapolation.

## Unverified items

- **multpl trailing-P/E table never directly fetched** (one failed `browser.open`, network error,
  not repeated). Its definition and values rest on the arestockscheap republication and its page
  text, cross-validated against Shiller-computed P/E through 2023-06 (n=1,830, mean abs diff
  0.0026, corr 1.0000) and against exent.ai's independent figure (implied TTM earnings Sep 2026
  $295.55 vs exent's $295.52 from Shiller data).
- **multpl Nov 2026 CAPE not published in fetchable form**; arestockscheap's Nov 2026 estimate
  (38.37) is not used.
- **NBER dates come from USREC + Wikipedia, not nber.org directly** (site down 2026-12-09).
  The USREC-derived list matches Wikipedia's recession list exactly (34 episodes, zero
  disagreements), so this is low-risk.
- **Real GDP per capita is computed, not FRED A939RC1Q052SBEA** (its fredgraph CSV 404s); no
  direct validation against the FRED series was possible.
- **Dec 2026 is excluded everywhere** (in-progress month; Yahoo Dec 1–8 bars exist but the month
  is incomplete).
- **Nov 2026 CPI** (released Dec 10, 2026) was not available at build time.
