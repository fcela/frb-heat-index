# Comparing Crises — methodology & sources

What this section computes, from what data, under which definitions.
The section exists because the heat map, Early Warning, and Pulse of the
Market all look at the present: this layer looks backwards. The crisis
rule finds every 20%+ fall in the monthly-average S&P 500 since 1871
(eighteen episodes); the charts plot seven representative episodes on
the same scale — every series as percent change vs its peak value,
every line's peak at month 0, months −36 to +36 — plus what GDP per
capita did around those episodes — in two panels that are deliberately
not joined.

Series are fetched by `src/crises/build_crises.py` (daily, 07:23 UTC;
a failed source marks its entry `error` in `data/crises/_meta.json` and
keeps its last archived data — never fabricated, never silently spliced).
All sources are free: Shiller's Yale file, the multpl by-month tables,
the arestockscheap republication, Yahoo Finance's chart API, the BLS
public API, FRED fredgraph CSVs, the Maddison Project Database, and
MeasuringWorth. No paid feed is used anywhere in the build.

The crisis list is recomputed from the archived monthly series at every
build. The page states the build date, the monthly-series as-of date
(the latest complete month; an in-progress month is dropped at fetch
time), and the daily-closes as-of date (the latest completed session).

## The rule

A local peak is a month whose monthly-average price is the maximum over
±6 months. For each peak, the trough is the minimum price after the peak
before the price regains the peak (or the series end). A crisis is a
peak-to-trough fall of at least 20%. Peaks inside an already-recorded
peak-to-trough span are skipped; peaks after the trough start a new
episode even before the old peak is regained.

Result: 17 crises + the current episode (18 rows). The current episode
(peak October 2026) is the latest high to date, labelled incomplete —
not a confirmed peak, and never extrapolated: its window contains only
the data that exists.

The crisis table can also show each episode with dividends reinvested.
The total-return index starts at the first month with a Shiller dividend
and grows each month by (P + D/12) / P of the previous month, where D is
Shiller's annual dividend rate. Each episode keeps its price peak month;
the table then shows the deepest fall of the total-return index below
its peak-month level and the months until it is back there. Shiller's
dividends end before his prices do, so later months hold the last
published dividend rate, and rows that rely on those months are marked †.

## How often a 10% fall becomes a crash

On daily closes, every all-time record starts a fall that ends at the
next record. Falls that reach 10% below the record are counted, and one
"became a crash" if it reached 20% before a new record. The page gives
the share overall, among falls at least as deep as today's, and since
1950, each with a Wilson 95% interval, plus the median days from
today's depth to −20% among the falls that got there. A long bear market
is one fall: 1929 runs to the 1954 record. This is a base rate, not a
forecast.

Consequences of the definition, stated rather than smoothed over:

- Where the market never regained a prior peak, the rule folds later
  declines into one long episode: 1872–77 (Panic of 1873 and the Long
  Depression), 1881–96 (spans the Depression of 1882–85 and the Panics
  of 1893 and 1896), 1909–21 (spans 1913–14 and the post-World War I
  slump), 1937–42 (spans the 1937–38 recession and the 1939–42 decline).
- The rule finds small intra-Depression episodes the expected list did
  not include: 1932-09 (24.58%) and 1934-02 (25.71%), brief rally highs
  inside the Great Depression that fell back within months. It also finds
  1902-09 → 1903-10, 29.27% ("Rich Man's Panic").
- The 2000 monthly-average peak is 2000-08 (monthly average 1,485.46),
  not 2000-03: the March 2000 daily peak was higher, but the August 2000
  monthly average was higher. The rule uses the monthly peak; the charts
  use the daily peak (March 24, 2000) — see "Representative episodes".
- 1987 **is** captured (26.84%) — monthly averaging did not push it
  below 20%.


## Recession or not

Each fall of 10% or more is marked as coming with a recession when any
NBER recession month (FRED USREC) falls between its record and the next
record. The page gives the share that became crashes with and without a
recession, among falls as deep as today's and among all of them. NBER
dates are set long after the fact, so this split explains past crashes;
it is not a signal an investor had at the time.

The live measures are ones published in real time: the 10-year minus
3-month Treasury spread, with a logistic fit since 1959 of "in recession
12 months later" on that spread; the Sahm rule (3-month average
unemployment against its lowest 3-month average of the prior 12 months);
initial jobless claims against their lowest month of the past year; and
the Chauvet and Piger smoothed recession probability. The page weights
the two crash shares by the curve model's recession odds. Each share
rests on about ten cases.


## Closest past falls

Each fall of 10% or more, and today's, is described in the month it
first closed 10% below its record, using the latest published value of
eight measures: CAPE; Moody's Baa minus Aaa yield; the 10-year minus
3-month Treasury spread; industrial production growth; CPI inflation;
the 3-month bill minus inflation; trailing earnings growth; and the
trading days from the record to the 10% mark. Each measure is scaled by
its spread across the falls, and the distance is the root mean square
difference over the measures both falls have, with at least four (the
1928 and 1929 falls predate the 3-month bill). The page lists the five
nearest and what became of them. Five neighbours are too few to set
odds; the list says which episodes are worth reading closely.


## Each crisis against today

This compares the daily price path of each of fifteen bear markets since
1929 with the current one and lists them from the closest to the
furthest. They are the falls of about 20% or more on daily closes from
a major peak, including five the monthly rule misses (1956, 1966, 1980,
1990 and 2020); the peaks are 1929, 1937, 1946, 1956, 1961, 1966, 1968, 1973,
1980, 1987, 1990, 2000, 2007, 2020 and 2022.

Each past peak is the highest close in a search window, and the current
peak is the highest close to date. Both paths are the percent change
from the peak close. The gap is the root mean square difference between
them in percentage points, measured twice: every seven days over the 36
months before the peak, and every two days from the peak to today. The
ranking uses the average of the two, so the 36-month run-up and the
shorter period since the peak carry equal weight. The fall counts only
once the peak is 14 days old; after a new record the run-up alone sets
the order. A tie goes to the earlier peak.

`src/crises/path_match.py` recomputes the peaks, gaps and order from the
daily archive at every build. "Later low" is the worst close within 36
months after the peak, so the 1946 figure is the 1947 low, not the
slightly lower one of June 1949. Daily closes start on December 30,
1927, so the 1929 run-up covers about 21 months instead of 36.

The three closest crises open on load and the others open on click.
Each has the 36-month window and the first year after the peak. The
episode legend does not hide lines on these charts, which always show
one past crisis and today.

The measure looks at the shape of prices only, with no valuations,
rates or earnings; "Closest past falls" compares those. A close path is
not a forecast.


## Warning signs

Nine signs are read at each fall's 10% mark (the month it first closed
10% below its record; the day itself for volatility) and today:
widening Baa minus Aaa spread, a yield curve inverted in the last 18
months, falling trailing earnings, a Sahm gap of 0.3 or more, shrinking
industrial production, a 1-point rise in the 3-month bill over a year,
1-month realized volatility at least 1.2 times the 3-month, CAPE of 30
or more, and margin debt up 25% over a year (FINRA, so only falls from
1998). For each sign the page gives the crash share among falls where
it was on and where it was off, and how many crashes it caught.
Trailing earnings stand in for analyst revisions and realized
volatility for the VIX futures curve, neither of which has a free long
history. On this test no sign sorts crashes from corrections well; the
page says so.


## The policy backdrop

For each of the seven charted crises and today, read at the market-peak
month: the policy rate (federal funds from 1954, the 3-month Treasury
bill from 1934 to 1953, none for 1929) and whether it rose or fell by
half a point or more over the year before and the year after; consumer
inflation over the past year and the real rate (policy rate less that
inflation); unemployment and its change over the next year; and the
federal deficit as a share of GDP in the last fiscal year finished by
the peak (fiscal years end in September, June before 1977), with its change the following year. For today the "year
after" runs to the latest published month and the deficit is the
latest fiscal year published. Sources: FRED FEDFUNDS, TB3MS, UNRATE,
FYFSGDA188S; inflation from the Shiller CPI.

## Representative episodes

The charts plot seven episodes, chosen for comparison value, not by the
20% rule. The eighteen-crisis table and bundle stay complete; only the
charts narrow, for readability. The seven are the known crises:

- **1929** — deepest fall in the record; the Great Depression.
- **1973–74** — stagflation: the slow grind, 21 months to the trough,
  seven years to regain the peak.
- **1987** — fastest crash of the pre-2020 era (Black Monday) with no
  recession behind it.
- **2000 (dot-com)** — the most expensive market ever by CAPE.
- **2007–09 (financial crisis)** — deepest fall since 1929.
- **2020 (COVID)** — fastest crash and fastest recovery of all. It
  misses the 20% rule on monthly averages (−17.7%) and is plotted here
  from daily closes.
- **Current (2026)** — the live episode to watch: the only one still in
  progress, with no trough and no recovery yet.

**2022 was considered and left out:** its daily peak-to-trough fall
(−25.4%) is the shallowest of the set and its slow-grind shape
duplicates 1973–74, so it adds no comparison the other seven do not
already give. Its peak (January 3, 2022, 4,796.56) and trough
(October 12, 2022, 3,577.03) were still computed from the daily closes,
and it gets its own comparison section below ("The 2022 false
alarm") — a table next to the current episode and 2000/2007, not
an eighth charted line.

### How each peak was determined (all from the data, at build time)

- **Market peak (daily chart):** the maximum Yahoo ^GSPC daily close
  inside a calendar search window spanning the run-up. The peak is the
  argmax, not a chosen date. The current episode is the maximum daily
  close to date.
- **Monthly series (real price, CAPE, trailing P/E):** each series' own
  peak month — its maximum over the 12 months ending at the daily-peak
  month (the run-up; a maximum taken after the crash would be the
  recovery, not the peak). That is why CAPE's 2000 peak month is
  December 1999 while the price peak is March 2000, and why the real
  price's 2026 peak month is August 2026 while the nominal peak is
  October 2026 (inflation ate the last two months of nominal gains).
- **GDP:** the NBER peak quarter where the episode has an NBER recession
  whose peak month falls within 12 months of the daily peak month;
  otherwise the quarter containing the market peak (1987 and the current
  episode had no recession). The market peak and the business-cycle peak
  are not the same date — 2000 peaked in the market in March 2000 and in
  the business cycle in March 2001, so its GDP chart is centred a year
  after its price chart. Where the anchor quarter is not yet published
  (the current episode: GDP runs through 2026-Q3, the market peak sits
  in 2026-Q4), the chart anchors on the latest published quarter and
  says so; the next run re-anchors once the quarter publishes.

Daily peaks, troughs, and depths below were computed from the Yahoo
daily closes on the December 10, 2026 build (daily closes through
December 9, 2026); the builder recomputes them at every build and the
bundle carries the search windows, so a later build can be checked
against this table. Depths are percent change vs the peak (negative,
as on the charts' y-axis). Trough is the minimum close after the peak
before the price regains the peak.

| episode | daily peak | peak close | trough | trough close | depth | months to trough | regained |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1929 | 1929-09-16 | 31.86 | 1932-06-01 | 4.40 | −86.19% | 32.5 | 1954-09-22 |
| 1973–74 | 1973-01-11 | 120.24 | 1974-10-03 | 62.28 | −48.20% | 20.7 | 1980-07-17 |
| 1987 | 1987-08-25 | 336.77 | 1987-12-04 | 223.92 | −33.51% | 3.3 | 1989-07-26 |
| Dot-com | 2000-03-24 | 1,527.46 | 2002-10-09 | 776.76 | −49.15% | 30.5 | 2007-05-30 |
| Financial crisis | 2007-10-09 | 1,565.15 | 2009-03-09 | 676.53 | −56.78% | 17.0 | 2013-03-28 |
| COVID | 2020-02-19 | 3,386.15 | 2020-03-23 | 2,237.40 | −33.92% | 1.1 | 2020-08-18 |
| Current (2026) | 2026-10-06 | 7,818.93 | — (in progress) | — | — | — | — |

Search windows for the daily peaks: 1929: 1928-01-01–1929-12-31;
1973: 1972-01-01–1973-12-31; 1987: 1986-01-01–1987-12-31; 2000:
1999-01-01–2000-12-31; 2007: 2006-01-01–2007-12-31; 2020:
2019-06-01–2020-03-31; current: maximum close to date.

Monthly peak months (each series' own argmax over the 12 months
ending at the daily-peak month):

| episode | nominal (monthly avg) | real | CAPE | trailing P/E |
| --- | --- | --- | --- | --- |
| 1929 | 1929-09 | 1929-09 | 1929-09 | 1929-09 |
| 1973–74 | 1973-01 | 1973-01 | 1973-01 | 1972-04 |
| 1987 | 1987-08 | 1987-08 | 1987-08 | 1987-08 |
| Dot-com | 2000-03 | 1999-12 | 1999-12 | 1999-04 |
| Financial crisis | 2007-10 | 2007-10 | 2007-05 | 2007-10 |
| COVID | 2020-01 | 2020-01 | 2020-01 | 2020-02 |
| Current (2026) | 2026-10 | 2026-08 | 2026-08 | 2025-12 |

CAPE levels at each episode's CAPE peak month: 1929: 32.56; 1973:
18.71; 1987: 18.33; 2000: 44.20; 2007: 27.55; 2020: 30.99; current:
41.00. GDP peak quarters: 1929: 1929-Q3 (NBER, annual panel); 1973:
1973-Q4 (NBER); 1987: 1987-Q3 (market peak, no recession); 2000:
2001-Q1 (NBER); 2007: 2007-Q4 (NBER); 2020: 2020-Q1 (NBER);
current: 2026-Q3 (latest published; the market-peak quarter 2026-Q4
is not yet published).

## Is this time different? (context section)

The charts show the shape of each fall. The context section answers
the question the current episode raises — is this the start of
something like 2000 or 2007, or nothing like them — by comparing the
current episode against the six completed ones on eight dimensions,
one row per dimension: the current number, the closest historical
analogue, and a verdict (similar / different / mixed / unknown).
Every number is computed by the builder (`src/crises/build_crises.py`,
`build_context`) from the assembled frames and the site's own AI
financing, pulse and momentum bundles, at every daily build — the "where are
we" numbers stay current, and the verdicts follow the rules below,
not anyone's judgement. The section does not forecast a trough or a
date; the recovery row states the range of what followed a fall of
this size, and that is the honest statement.

- **Valuation at the peak.** CAPE and trailing P/E at each episode's
  market-peak month, from the monthly series (the current episode's
  P/E is a publisher's estimate, flagged in the data). Verdict from
  the current CAPE against the highest completed episode's CAPE
  (dot-com, 43.22 at its market peak): 90% or more of it — similar;
  75–90% — mixed; below 75% — different. On the December 10, 2026
  build: current CAPE 40.60 (94% of dot-com), P/E 25.4 — similar,
  the second-most expensive ever by CAPE and third-highest by P/E
  (dot-com 28.31, COVID 26.42).
- **Depth and speed so far.** Daily close at month +2 and the low in
  months 0–2, per episode, from the daily windows. The nearest
  analogue is the episode whose low in months 0–2 is closest to the
  current episode's. The verdict is always mixed: a fall of this size
  two months in is consistent with both the worst slow grinds and a
  routine correction, and the section says so. On this build: current
  −7.2% on December 9 (low −11.6% on November 20); nearest analogue
  dot-com, −8.4% at month +2 (low −11.2%).
- **Earnings: prices or earnings?** Trailing P/E at the peak month,
  one and two months on, and a year on, from the monthly series; the
  current episode's latest P/E. Verdict: the current P/E has fallen
  since the peak month (multiple compression — prices falling faster
  than trailing earnings) — different from 2007, where the P/E rose
  from the peak because earnings collapsed faster than prices; risen
  — similar to 2007. On this build: current P/E 25.4 → 23.7 in
  November 2026 (−6.8%) — different; 2007 rose 20.68 → 22.35 by
  month +2 and 27.22 by month +12.
- **What is being financed.** The AI buildout from the site's AI
  financing bundle (`docs/data/ai_financing.json`), re-derived in the
  builder from the per-firm stack and checked against the bundle's
  own aggregates (a mismatch fails the build of the section and the
  last archived context is kept): Fed-seven capital expenditure and
  operating cash flow over the last twelve months, free cash flow,
  debt, and the ECB-eight off-balance-sheet commitments, against the
  2000 telecom boom. Verdict: aggregate capex below annual operating
  cash flow with positive free cash flow — mixed (cash-flow funded in
  aggregate, but commitments are several times annual cash flow and
  some firms are already FCF-negative); capex at or above cash flow
  — similar to 2000's debt-funded boom. On this build: Fed-seven
  capex $702bn against $923bn of operating cash flow (76%), free cash
  flow +$221bn, debt $642bn; ECB-eight commitments $4,842bn, 5.2
  times annual operating cash flow; Oracle (capex 1.61× cash flow)
  and Amazon (1.28×) are free-cash-flow negative — mixed. The 2000
  comparison is Doms (2004), FRBSF Economic Review: capital spending
  by publicly traded US telecom service companies, $47bn (1995) to
  $121bn (2000) to $49bn (2002); vendor financing at least $25.6bn
  outstanding at end-1999. The bundle's Nvidia guarantees ($118bn)
  and neocloud agreements ($32bn, excluded from the commitment
  totals) are the supplier-standing-behind-customers figure.
- **How big is the buildout?** Directly after the financing
  paragraph, inside this section, the buildout's dollar figures are
  put on denominators a reader can judge, because "$4.8 trillion of
  commitments" alone does not say whether the claim on the economy
  is bubble-sized or manageable, and raw dollars do not compare
  across the 26 years since 2000. The denominator is nominal GDP:
  FRED series GDP (BEA, billions of dollars, seasonally adjusted
  annual rate, via the FRED fredgraph CSV), archived in
  `data/crises/nominal_gdp.csv` (1947-Q1 to the latest quarter) and
  re-fetched at every daily build; a failed fetch keeps the archive.
  Today's shares use the latest published quarter's SAAR level — one
  year's GDP at that quarter's pace: Fed-seven trailing-twelve-month
  capex over that GDP, and ECB-eight off-balance-sheet commitments
  over the same GDP. Capex is a flow, so its share is flow over
  flow; commitments are a stock of multi-year obligations, so their
  share measures the stock against one year's GDP, not one year of
  spending, and the block says so. The 2000 comparison is on the
  same scale, computed the same way: Doms (2004) telecom capex at
  its 2000 peak ($121bn, as above) over 2000 annual nominal GDP,
  where annual GDP is the mean of the four 2000 quarters of the same
  FRED series (each quarter is already an annual rate). The
  interpretation sentence follows a stated rule, recomputed at
  every build: the AI capex share of GDP against the telecom share
  — larger, smaller, or about the same (within 0.05 percentage
  points counts as the same) — with the ratio of the two shares. No
  share of market value is shown: the AI financing bundle carries
  no firm market capitalisations and the pulse bundle's S&P 500
  series is an index level, not a market cap, so the site has no
  honest market-value denominator and does not import an aggregator
  number. The commitments share of the firms' own operating cash
  flow (5.2 times) is stated in the financing paragraph above and
  is not repeated as if new. On this build: nominal GDP $33,056bn
  at an annual rate in 2026-Q3; AI capex $702bn is 2.12% of GDP;
  ECB-eight commitments $4,842bn are 14.65% of one year's GDP;
  telecom capex $121bn was 1.18% of 2000 GDP ($10,251bn) — so
  today's AI capex is a larger claim on the economy than telecom
  capex was at its peak, 1.8 times the share.
- **Concentration in the largest names.** The combined weight of
  the ten largest holdings in SPY, live from the momentum bundle's
  top-10 gauge (State Street holdings file, one observation per
  weekly build, snapshot series from December 2, 2026), against a
  documented 2000 anchor. No series on this site reaches 2000: the
  equal-weight fund RSP began in April 2003 and the archived
  RSP/SPY ratio starts November 25, 2011; the constituent-breadth
  gauges apply today's roster to all of history and start in
  2011–2014; the top-10 gauge has no backfilled history. The
  comparison is therefore two cited points, not a chart. Anchor:
  RBC Wealth Management, "The 'Great Narrowing': S&P 500
  concentration" (January 22, 2026, FactSet data) — the ten
  largest companies were about 27% of the index at the intra-year
  peak in 2000 and roughly 23% at the end of 2000; the year-end
  figure is 23.2% in McDermott (2017), "The Myth of Market
  Concentration", Pavilion Advisory Group, Table 1, sourced to
  Standard & Poor's. S&P Dow Jones Indices' long quarterly series
  (Edwards, "In the Shadows of Giants", 2026) puts the top 10 at
  almost 40% by mid-2025, a level not seen since the mid-1960s;
  that series is published as a chart and decade changes, not as
  a downloadable table, so no 2000 point is read off it. Basis
  differences, stated on the page: the 2000 anchor counts the ten
  largest companies on full-market-cap weights — S&P moved the
  index to float-adjusted weighting in March–September 2005,
  which reweights closely held companies down — while the live
  gauge sums SPY's ten largest holding lines, so a company with
  two listed classes counts once per class and the live figure
  understates the company-basis share. Sector reclassifications
  since 2000 do not change a top-10 weight. Verdict: live weight
  above the 2000 peak anchor — different (more concentrated than
  2000); at or below it — similar. The lines basis makes the rule
  conservative. On the December 11, 2026 momentum build: top 10 =
  35.9% of SPY, 8.9 points above the 2000 peak anchor — different.

- **Credit and funding stress.** Live values from the site's pulse
  bundle (`docs/data/pulse/_meta.json`): HY, IG and BBB option-adjusted
  spreads, the OFR Financial Stress Index, the cross-currency basis,
  bill share and marketable WAM. Verdict from the HY OAS level: below
  5% — different (no stress priced); 5–8% — mixed; above 8% —
  similar (stress priced). On this build: HY OAS 3.55% (December 4),
  IG 0.94%, BBB 1.18%, OFR FSI −2.23 (December 3), cross-currency
  basis +74.8bp (December 1) — different. The two CP spreads are
  stopped, not calm: the CP–OIS proxy last printed −0.07 on November
  24 and the FRA–OIS proxy −0.11 on November 18 — FRED halted the
  underlying CP series, so they carry no current signal, and the
  builder marks any funding spread with no print in over ten days as
  stopped. The historical HY anchors are compiled history of the ICE
  BofA US High Yield OAS (FRED BAMLH0A0HYM2): January 2000 4.78%,
  widening to 9.16% by end-2000 and 11.20% on October 10, 2002;
  all-time low 2.41% on June 1, 2007; all-time peak 21.82% on
  December 15, 2008; 10.87% on March 23, 2020. FRED now carries only
  a rolling three-year window for this series, so the history is
  carried as documented constants, not re-fetched.
- **Macro backdrop.** Unemployment, Fed funds, and CPI YoY at the
  market-peak month, per episode, from the macro windows. October
  2025 CPI was never published, so the current episode's CPI YoY at
  its peak month is null; the section uses the latest published month
  at or before the peak (September 2026, 3.74%) and says which month
  it is. Verdict against the dot-com peak: unemployment within 1pp
  and CPI within 0.5pp — similar; one of the two within — mixed;
  neither — different. On this build: current 4.1% / 3.88% / 3.7%
  against dot-com 4.0% / 5.85% / 3.8% — similar. Rates were cut into
  this peak (4.09% a year earlier) while 2000 hiked into its peak
  (4.81% to 5.85%); 2007 also cut into its peak (5.25% to 4.76%).
- **What happened next.** For each completed episode, the nominal
  price change at +12, +24 and +36 months from the daily windows,
  the trough depth, months to trough, regain date, and real GDP per
  capita at +12 and +24 months and its post-peak minimum from the GDP
  windows. The verdict is always unknown: the range of what followed
  a fall of this size is the statement, not a forecast. On this
  build: at +12 months, +15.6% (COVID) to −37.1% (financial crisis).

**The three markers.** The bad paths are set apart from the benign
ones by three things, and the section checks all three from the
numbers above: a rising trailing P/E (earnings collapsing faster than
prices, the 2007 signature), HY OAS at or above 5% (credit widening),
and unemployment more than 0.5pp above its peak-month level. On the
December 10, 2026 build none of the three has fired: the P/E is
falling, HY OAS is 3.55%, unemployment is 4.0% in November against
4.1% at the peak.

**The top-line answer and the marker dashboard.** At the top of the
page, above the charts, a short answer box and a marker dashboard
give the one-stop-shop read, both recomputed by the builder
(`build_context`) at every daily build from the numbers above —
never a hardcoded judgement. The answer is one headline and two
plain sentences: the headline and the first sentence follow from how
many of the three markers have fired plus the valuation verdict —
three fired, "Headed for trouble."; two, "Trouble is building.";
one, "One warning sign has fired."; none fired, "No crash signal
yet", qualified by how expensive the market is (valuation similar:
"Expensive, but no crash signal yet."; mixed: "No crash signal yet
— expensive, not extreme."). The first sentence carries the deciding
numbers — the depth vs the peak (and the low so far), the HY OAS
level against its 5% marker, the P/E direction since the peak, and
the unemployment level against its peak-month level — so the answer
is checkable at a glance; the second sentence is the standing
caveat that the test is what happens next, not what has happened so
far. The dashboard has one row per marker: the current value and
its date, the threshold that fires it, fired-or-not, and recent
direction. Direction comes from data already in the tree: HY OAS
is daily, so it shows the value a week ago and a month ago from the
pulse bundle's daily history (`docs/data/pulse.json`, FRED
BAMLH0A0HYM2); trailing P/E and unemployment are monthly, so they
show the value a month ago — from the monthly P/E series and from
the current episode's monthly unemployment window — and say plainly
that they have no weekly value. If a history is missing on a run,
the row shows the current value without direction and says why;
nothing is invented. On this build: "Expensive, but no crash signal
yet." — the market 7.2% below its October 2026 peak (low 11.6% on
November 20) and the second-most expensive ever by CAPE (40.6, 94%
of the dot-com peak), with the P/E compressed 6.8% since the peak
(25.4 → 23.7 in November), HY OAS 3.55% on December 4 (3.68% a week
ago, 3.32% a month ago), and unemployment 4.0% in November (4.1% a
month ago, 4.1% at the peak).

**What changed.** Directly under the answer box, a one-or-two-line
note says how the current episode itself has moved since a week
ago, recomputed by the builder (`build_context`) at every daily
build from the daily closes (`data/crises/daily.csv`, Yahoo ^GSPC)
— never hardcoded. It gives the depth vs the peak close (percent
change, 0 at the peak) now, a week ago, and a month ago, where "a
week ago" is the last close at or before seven days before the
latest close and "a month ago" the last close at or before thirty
days before it (the dashboard's month convention), with each date
stated. One word carries the motion, by a stated rule on the
week's change in depth, in percentage points: at least 0.5pp
deeper than a week ago is "deepening", at least 0.5pp shallower
is "recovering", and anything between is "stalling". Half a point
is a stated convention, not an estimated breakpoint: smaller
weekly moves are ordinary noise at this depth, larger ones change
how far into the fall the market is. The note also says whether
the low since the peak moved this week — the minimum close from
the peak date to the latest close, compared with the same low as
it stood a week ago — so a week that set a new low but closed
higher says both things instead of hiding one behind the word.
The note covers the market's own path only: the markers' motion
is in the dashboard below it, and the note does not say whether
the top-line answer itself changed over the week, because the
monthly markers (trailing P/E, unemployment) carry no publication
vintage in the archive, so last week's headline cannot be
rebuilt honestly from it. On this build: "What changed: the fall
is deepening — −7.2% vs the peak now (Dec 9), −5.3% a week ago
(Dec 2), −3.4% a month ago (Nov 9), 1.8pp deeper than a week ago.
The low since the peak has not moved this week: −11.6% on
Nov 20."

**What would change the answer.** Directly below the answer box and
the marker dashboard, a trigger table lists the conditions under
which the current episode would start to look like a real crash
path: condition, current value, trigger value, distance to the
trigger, fired-or-not, and what firing would mean. Every number is
recomputed by the builder (`build_context`) at every daily build
from the same blocks as the dashboard and the comparison table —
nothing is hardcoded — and a fired condition says so in its row.
The intro counts fired markers exactly as the top-line rule does,
so the table and the headline cannot disagree. The conditions and
the basis for each threshold:

- **HY OAS reaches 5%.** The funding verdict's own boundary (below
  5% different, 5–8% mixed, above 8% similar): 5% sits above the
  calm range the anchors show (2.41% at the June 2007 tightest,
  4.78% in January 2000 and already widening) and below the levels
  that priced real stress (10.87% in March 2020, 21.82% in
  December 2008). It is a stated convention, not an estimated
  breakpoint. Distance is in basis points, with the fastest
  widening of that size in the daily history the pulse bundle
  carries (FRED BAMLH0A0HYM2, a rolling three-year window since
  April 2026, so the speed check covers only that window — it
  cannot say how fast 2007 widened, and does not pretend to). On
  this build: 3.55% on December 4, 145bp away; the fastest
  widening of that size in the window took 13 days (3.09% on
  March 25, 2025 to 4.61% on April 7, 2025).
- **Trailing P/E rises above its peak-month level.** The earnings
  marker's definition: a P/E rising while prices fall means
  earnings are collapsing faster than prices, the 2007 signature.
  Distance is in P/E points and percent. On this build: 23.68 in
  November 2026 against 25.4 at the peak month — a rise of more
  than 1.72 points (+7.3%) fires it.
- **Unemployment rises more than 0.5pp above its peak-month
  level.** The macro marker's definition: half a point is several
  times a typical month's move (the median absolute monthly change
  in the current episode's ±36-month window is 0.1pp), so it is a
  deterioration, not noise, and it is measured from the peak month
  because unemployment never rises before the peak. On this build:
  4.0% in November 2026 against 4.1% at the peak — more than 0.6pp
  of rise fires it (above 4.6%).
- **The fall reaches 20%.** The usual bear-market definition, and
  the same 20% bar the crisis rule uses (there on monthly
  averages; here on daily closes, so the trigger is a close at or
  below 80% of the peak close). The row gives that price level,
  the further fall it is from the latest close, and when each
  completed episode first closed 20% below its peak and where it
  eventually troughed — with the caveat that the episode set is
  selected for deep falls, so crossing alone proves little; the
  timing is the information. On this build: −7.2% on December 9
  (low −11.6% on November 20), trigger a close at or below
  6,255.14 against a peak of 7,818.93 — 13.8% below the latest
  close. The crashes crossed within two months (COVID +0.7, 1929
  +1.4, 1987 +1.8); the slow grinds took nine months or more
  (financial crisis +9.0, 1973–74 +10.5, dot-com +11.6) and kept
  falling long after crossing.
- **OFR Financial Stress Index reaches 0.** Zero is the index's
  average-stress level by construction (the pulse bundle's
  definition: 0 = average stress, positive = above average), so
  the trigger is stress broadening beyond high yield into the 33
  market variables the index combines. It is not one of the three
  markers and does not change the headline by itself. Stressed
  reference values come from the pulse bundle's own daily history
  (from January 2000): the 90th percentile and the maximum. The
  two halted CP spreads (CP–OIS, FRA–OIS) are never used as live
  triggers. On this build: −2.23 on December 3, 2.23 points below
  the line; 90th percentile 4.56, maximum 29.32 on October 10,
  2008.
- **AI capex reaches operating cash flow.** The financing
  verdict's own rule (capex at or above cash flow flips it to
  "similar" to 2000), on the Fed-seven trailing-twelve-month
  aggregates re-derived from the AI financing bundle. Distance is
  stated both ways: the capex rise at unchanged cash flow, and
  the cash-flow fall at unchanged capex. The sharper crack —
  capex guidance cuts, or a commitment counterparty failing to
  pay — has no numeric trigger in any bundle this site tracks;
  the row states that condition qualitatively and says so,
  against the commitment total the bundle does track. On this
  build: $702bn capex against $923bn operating cash flow
  (0.76×); capex could rise $221bn, or cash flow fall 23.9%,
  before the two meet; commitments $4,842bn, 5.2 times annual
  operating cash flow.

The table closes with a caveat computed from the episode windows:
at month +2 in the completed episodes, the P/E marker had fired in
only the financial crisis and the unemployment marker in only
COVID (HY OAS cannot be checked that far back in the bundle's
window). Markers that have not fired two months in are weak
evidence; the distances are the thing to watch.

**The 2022 false alarm.** Directly below the trigger table, a
comparison section asks the reader's natural question — is this
2022 again? 2022 is the only recent false alarm: the market fell
about a quarter and recovered without a recession (the bundle's
NBER episode list has no peak between February 2020 and the
latest data). It is still not one of the seven charted episodes,
for the stated reason — the shallowest fall of the set, its
slow-grind shape duplicating 1973–74 — and this section does not
add it as an eighth line. It puts 2022 next to the current
episode and next to 2000/2007 in a table, on the marks that
decided the outcome, every number recomputed by the builder
(`build_context`) at every daily build from the site's own
archives and bundles.

Definitions. The 2022 peak is determined the same way as the
charted episodes' peaks: the maximum daily close (Yahoo ^GSPC,
`data/crises/daily.csv`) inside a calendar search window
spanning the run-up, 2021-01-01–2022-12-31. The trough is the
minimum close after the peak before the price regains the peak;
depth is percent change vs the peak; months are fractional
(days / 30.4375). On the December 10, 2026 build: peak
January 3, 2022 at 4,796.56; trough October 12, 2022 at
3,577.03, −25.4%, 9.3 months to the trough; peak regained
January 19, 2024. Valuation is CAPE and trailing P/E at each
episode's market-peak month from the monthly series (the
current P/E is a publisher's estimate, flagged). Depth at
month +2 is the daily close at fractional month +2 on the same
rounded grid as the representative daily windows, with the low
in months 0–2 beside it. The P/E path and unemployment compare
the peak month with month +2; for the current episode, whose
month +2 monthly prints are not yet published, they use the
latest published month and the table says which. Unemployment,
Fed funds (monthly average), and CPI YoY at the peak come from
the macro frames; where CPI YoY at the peak month is null
(October 2025 CPI was never published, so the current peak
month has none), the latest published month at or before the
peak is used and stated, as in the macro dimension above.

HY OAS is the one mark that cannot be compared level for
level. The pulse bundle's daily HY history starts
October 16, 2023, after the 2022 trough, and FRED
(BAMLH0A0HYM2) now carries only a rolling three-year window
for the series, so 2022 spreads cannot be re-fetched from the
primary source at build time. The 2022 cell therefore states
that the spread is not tracked and is left empty; no value is
filled in from an unverifiable source. The current episode's
cell is the pulse bundle's daily history (value at the peak
date and the latest value); the 2000/2007 cells are the
documented anchors above with their own dates (January 2000
4.78% → October 10, 2002 11.20%; June 1, 2007 2.41%, its
tightest → December 15, 2008 21.82%), labelled as anchors, not
as exact peak/trough prints. If the bundle's HY history ever
reaches 2022, the builder fills the cell from it automatically.

The verdict rule. Six marks, each pointing to 2022, to
2000/2007, or unknown when its inputs are missing:

- **Valuation at the peak** — nearest CAPE at the peak month:
  the current value against 2022's, and against the nearer of
  2000/2007.
- **Depth at month +2** — nearest depth at month +2, the same
  comparison.
- **Earnings (P/E path)** — trailing P/E compressing since the
  peak month points to 2022 (a valuation fall); rising points
  to 2000/2007, the 2007 signature of earnings collapsing
  faster than prices. (2000 also compressed at first; the
  table shows it.)
- **Credit (HY OAS)** — below 5% points to 2022 (no credit
  event priced, the 2022 outcome); at or above 5% points to
  2000/2007. This mark is against the stress threshold, not
  against a 2022 level, because the 2022 level is not tracked;
  the section says so.
- **Unemployment** — a rise of more than 0.5pp from the
  peak-month level points to 2000/2007; otherwise 2022. It is
  a late marker: by month +2 it had not fired in 2000 or 2007
  either, and the caveat says so.
- **Macro backdrop** — nearest CPI YoY at the peak month, the
  same comparison as valuation. This is the mark that
  separates 2022's backdrop from the others: 2022 peaked into
  high inflation with Fed funds near zero and hikes ahead of
  it, an inflation shock being fought.

The verdict is the majority of the marks that point somewhere;
a tie is mixed, with the marks on each side named in the
verdict text. It is never a hardcoded judgement. On the
December 10, 2026 build the marks split 3–3, so the verdict is
mixed: valuation (CAPE 40.6 against 36.9 in 2022, 43.2 in
2000, 27.3 in 2007), depth at month +2 (−6.7% against −9.8%
in 2022, −8.4% in 2000, −3.9% in 2007; the lows in months 0–2
are −11.9%, −11.6%, −11.2% and −10.1%, so depth barely
separates the four), and macro backdrop (CPI 3.7% and Fed
funds 3.88% now; 2022 peaked at CPI 7.5% with Fed funds
0.08%; 2000 at 3.8% / 5.85%, 2007 at 3.5% / 4.76%) point to
2000/2007, while earnings (P/E 25.4 → 23.7, −6.8%, as in
2022's 23.1 → 22.2, −4.0%; 2007 rose 20.7 → 22.4, +8.1%),
credit (HY OAS 3.55%, below the 5% marker; 3.03% at the peak
on October 6), and unemployment (4.1% at the peak → 4.0% in
November 2026; 2022 fell 4.0% → 3.7% by month +2) point to
2022. In words: the starting conditions look like 2000/2007,
the outcome marks so far look like 2022.

## What the rule misses

Four well-known falls do not meet the 20% bar on monthly-average data
(they are listed on the page, not plotted as crises):

- **2020 (COVID)** — Feb 2020 monthly average ≈ 3,137 vs Mar 2020
  ≈ 2,583, about −17.7% on monthly averages; the −34% daily
  peak-to-trough fall is invisible to a monthly-average rule.
- **1990** — about −14% on monthly averages (intraday peak-to-trough
  was −19.9%).
- **1980–82** — about −14% on monthly averages (daily closes fell ~−27%
  peak-to-trough, but the monthly averaging smooths it below the line).
- **1966** — monthly-average peak-to-trough was about −16%, below the
  20% line.

2020 is plotted in the charts above anyway, from daily closes — the rule
misses it only because monthly averaging smooths its one-month crash
below the line. The other three are not plotted anywhere.

## Conventions

- **Prices on the charts are daily closes** (Yahoo ^GSPC, archived in
  `data/crises/daily.csv` back to 1927-12-30). The crisis rule and the
  table still run on monthly averages (Shiller P; multpl republication;
  Yahoo-derived for the latest month) — a crash inside a month is
  smoothed there, and the month-end close would show deeper falls. This
  is the section's central caveat and is stated on the page.
- **Price-only.** Dividends are not reinvested. Total-return falls would
  be shallower and regain times shorter.
- **The index is not the same basket across history.** Before 1957 the
  series is the S&P composite (Cowles/Shiller), not the S&P 500. Daily
  closes before 1957 are Yahoo's backfilled ^GSPC — the same basket
  caveat.
- **Windows are ±36 months** around the peak for the representative
  episodes (daily nominal: fractional-month offsets from the daily peak
  date; monthly real/CAPE/P/E and macro: integer-month offsets from each
  series' own peak month or the market peak month; BEA GDP: quarterly
  observations, 3 months apart, around the peak quarter; historical GDP:
  annual observations, 12 months apart, around the peak year). Nulls
  where a series had not started, or a window runs past the data edge,
  are never backfilled. The x-axis on every chart is months from peak,
  0 at the peak: the run-up is to the left of 0, the fall and recovery to
  the right, on one common range, so the shapes are directly comparable.
  The eighteen-crisis windows in the bundle stay ±120 months; only the
  charts narrowed.
- **One chart per quantity.** Every quantity of interest gets its own
  visible chart — nominal price (daily), real price, CAPE, trailing P/E,
  CAPE at peak, unemployment, federal funds rate, CPI inflation, BEA
  real GDP per capita, BEA real GDP, Maddison GDP per capita,
  MeasuringWorth real GDP — each plotting the representative episodes
  overlaid. No chart plots two quantities, and no quantity is hidden
  behind a tab, toggle, or selector. The crisis table stays a table. The old
  drawdown chart is gone: it plotted the nominal series a second time
  (drawdown was numerically identical to the nominal window), so the
  nominal chart carries the trough labels instead.
- **Hiding an episode hides it on every chart.** Clicking an episode in
  the legend above the charts hides that episode's line, trough label
  and callout on all twelve charts at once; clicking again brings it
  back, and "Show all" restores everything. Hiding never hides a
  quantity — every quantity keeps its chart — and at least one episode
  always stays visible, so the guard refuses to hide the last one. A
  chart whose own episodes are all hidden (the historical GDP charts
  when 1929 is hidden) says so instead of going blank. Visibility is a
  reader-side choice in the page session: it is never written into the
  bundle, and the daily rebuild does not touch it. Trough labels are
  placed from the visible lines only, so a hidden line never crowds a
  visible label. The crisis table and the "Is this time different?"
  verdicts are not affected by hiding: the table is the full record of
  all eighteen crises, and the verdicts are computed from the bundle.
- **Every chart is zoomable, reader-side only.** Dragging a rectangle
  on a chart zooms to it; a mostly-horizontal drag zooms the months
  only and the value scale refits to the window, a tall drag zooms
  values too. Pinching with two fingers zooms around the point
  between them (moving both fingers pans); the value scale refits
  as with a flat drag. Double-click, Escape, or Reset restores the full
  −36..+36 window; +/− buttons and keys zoom around the centre and
  arrow keys pan. The CAPE-at-peak dot chart zooms on its CAPE axis.
  Zoom is per chart, survives legend toggles, and is never written
  into the bundle; the default view, the data, and every computed
  number are unchanged. Trough labels and the current-episode
  callout are placed against the zoomed scales and shown only when
  their point is inside the window, so zooming never leaves a label
  pointing at a point off screen.
- **Page order.** Charts first: the current answer, what changed,
  and the marker dashboard, then all twelve charts with one-line
  captions. Every analysis and method section — the seven episodes
  and how to read a chart, what would change the answer, the
  dimension-by-dimension verdict, supporting evidence (2022
  comparison, base rates, recession split, closest past falls,
  warning signs, Fed and budget backdrop), the crisis table, the
  rule, and the caveats — sits below the charts, collapsed, and
  opens on click. Nothing was removed to get the charts up top;
  the text is demoted, not deleted. A link to a collapsed section
  opens it.
- **Normalization is percent change vs peak, exactly 0.0 at the peak
  offset** for every rebased window (asserted at every build, along with
  depths recomputed from the series): y[t] / y[peak] − 1, in percent.
  Values below the peak are negative, above it positive. (Before the
  December 2026 revision the same windows were rebased to 100 at the
  peak; the data did not change, only the scale.) A series with no value
  at its peak month has no peak to measure against, so its window is
  null throughout — CAPE for the 1872 peak, which predates CAPE (1881).

## Price source: the splice and its proof

Shiller's `ie_data.xls` is frozen: its final month (2023-09) is
provisional by its own footnote ("Sept price is Sept 1st close",
"Aug/Sept CPI estimated"), so the package uses Shiller through 2023-08
(the builder drops the file's final data month on every fetch). The
continuation is the multpl by-month tables (2023-09 to the latest
complete month), and the latest month the multpl table has not yet
published comes from the Yahoo monthly average of daily closes.

Overlap checks (all computed on the 2026-12-09 build; the numbers are
in `data/crises/EVIDENCE.md`):

- **multpl Jan sample vs Shiller P, Jan 1994–2023 (n=30):** max abs
  diff 0.005 — the splice is proven identical to rounding.
- **multpl price extension vs Yahoo monthly average, 2023-09–2026-10
  (n=38):** mean abs diff 1.61, max abs diff 23.96, max abs pct 0.44%.
  33/38 months match to the cent; the five differing months are multpl-side
  quirks (its published monthly averages differ slightly from the
  Yahoo-derived mean in those months); ≤0.44%, immaterial for the rule,
  and the published multpl values are kept.
- **Yahoo monthly average vs Shiller P, 1970-01–2023-08 (n=644):**
  mean abs diff 0.034, max abs diff 6.53, max abs pct 4.42%, corr
  1.0000. 487/644 months match to the cent; 639/644 within 0.5. In 4
  months Shiller's P equals Yahoo's month-end close to the cent
  (1974-07, 1978-12, 1984-09, 2016-08) — Shiller's file has occasional
  months where the published value is the month-end close rather than
  the monthly average. Immaterial for the crisis rule.
- **multpl CAPE vs Shiller CAPE, Jun–Jul 2023:** 29.94 = 29.94 and
  30.89 = 30.89 exactly.
- **November 2026 multpl row is a partial-month average:** multpl's Nov 1
  row (7,599.65) equals the Yahoo mean of Nov 2–4 closes exactly, while
  the Yahoo mean through Nov 18 is 7,496.51. The row was a month-to-date
  average through Nov 4 only, so it is provisional and dropped; Nov 2026
  price = Yahoo full-month average 7,390.20 (20 trading days).
- **August 2023:** Shiller 4,457.36 vs multpl 4,426.24 (+0.7%). Yahoo's
  monthly average adjudicates for Shiller (4,457.36); the kept value is
  Shiller's. The 0.7% difference does not move any crisis.

## CAPE and trailing P/E

- **CAPE: Shiller through 2023-08 + multpl 2023-09–2026-10; Nov 2026
  null.** multpl had not published a complete Nov 2026 CAPE in
  fetchable form. The arestockscheap Nov 2026 CAPE estimate (38.37) is
  recorded in EVIDENCE.md only, not used. arestockscheap CAPE is a
  cross-check only (its Oct 2026 value 40.27 differs from multpl's 40.60
  by 0.33 — it computes its own CAPE). Cross-check: arestockscheap CAPE
  vs Shiller CAPE (n=1,712): mean abs diff 0.0026, max abs diff 0.17,
  corr 1.0000.
- **Trailing P/E: Shiller-computed (P/E) through 2023-06 + arestockscheap
  (multpl-collected) 2023-07–2026-09; Oct/Nov 2026 are the publisher's
  estimates, flagged `pe_estimated=1`** in `monthly.csv` and
  `pe_at_peak_estimated` in `crises.json`. Dec 2026 dropped
  (in-progress). The builder flags the last two complete months of the
  arestockscheap extension as estimates, following the publisher's
  convention that the most recent months are estimates while trailing
  earnings are incomplete. Cross-check: arestockscheap PE vs Shiller P/E,
  through 2023-06 (n=1,830): mean abs diff 0.0026, max abs diff 0.065,
  corr 1.0000. The chart's y-axis is capped at +100%: the 2007 line
  rises to +498% after its peak (earnings collapsed faster than prices,
  so P/E went up while the market fell) and leaves the top of the scale;
  its true peak is labelled on the chart instead of being clipped
  silently. Without the cap the +498% spike would compress every other
  line into a narrow band.
- **The multpl trailing-P/E table itself was never directly fetched**
  (one failed fetch, network error, not repeated). Its definition and
  values rest on the arestockscheap republication and its page text,
  cross-validated as above and against an independent figure (implied TTM
  earnings Sep 2026 $295.55 vs $295.52 from Shiller data).

## Real price and CPI

Real price = nominal / NSA CPI × 100. CPI is NSA throughout, to match
Shiller: Shiller CPI through 2023-08, then BLS CPI-U NSA (CUUR0000SA0)
via the BLS public API v2. FRED CPIAUCSL is seasonally adjusted, **not**
NSA — the build does not use it as NSA. Proof: BLS SA Jun 2026 = 332.568
exactly equals vendored CPIAUCSL Jun 2026 (and May 2026 SA 333.979
matches too). Shiller CPI vs FRED CPIAUCSL-SA differs by a
seasonal-scale 0.249 mean abs (n=920, 1947–2023), consistent with a
seasonal-adjustment gap, confirming Shiller's CPI is NSA.

**Oct 2025 CPI is null — never published** (2025 government shutdown;
BLS returns "-", and the vendored FRED series is also null for Oct 2025).
Real price therefore has a 1-month gap in Oct 2025, and CPI YoY is null
for Oct 2025 and Oct 2026 (each needs the Oct 2025 value). No
interpolation. UNRATE Oct 2025 is likewise null. **Nov 2026 CPI is not
yet available** (released Dec 10, 2026), so Nov 2026 has no CPI, no real
price, and no CAPE. Price and P/E are the only Nov 2026 values.

## Current episode

Latest high to date: October 2026, monthly-average price 7,726.69; CAPE
40.60 at the October peak month; trailing P/E 25.4 at the peak (estimated
— see above). Daily record close: Oct 6, 2026 = 7,818.93. Nov 20, 2026
low = 6,910.39 (−11.62% from the record close). Latest complete close
Dec 9, 2026 = 7,258.07 (−7.17% vs the record close). Nov 2026 monthly
average 7,390.20, a 4.35% drawdown from the October monthly average.
Labelled "latest high to date", not a confirmed peak; the window contains
only the data that exists. The daily facts are computed from the
assembled daily closes (archive + fresh Yahoo fetch) at each build and
stored in the bundle meta — never hardcoded — so the daily 07:23 UTC run
keeps the callout current: a failed Yahoo fetch keeps the last archived
daily close rather than zeroing the series, and a new high moves the
peak. CAPE's own peak month for this episode is August 2026 (41.00),
not October — see "Representative episodes".

## GDP panels

The tables below list every NBER recession; the charts show the
representative episodes only — the six post-1947 episodes on the BEA
charts (1973, 1987, 2000, 2007, 2020, current) and 1929 alone on the
historical charts.

### BEA quarterly (12 episodes)

NBER peaks derived from FRED USREC (peak = month before USREC first
turns 1). 35 episodes found in USREC 1854-12–2026-06 plus the live tail;
the first is a file-start fragment (the file begins mid-recession in Dec
1854; the derived "peak 1854-11" is spurious — the real peak was ~Jul
1853) and is dropped, leaving 34. **Cross-check against NBER's published
dates (via the published recession list, since nber.org was down):
zero disagreements**, including all 12 expected post-1947 peaks.

| peak qtr | trough qtr | depth % (real GDP pc) |
| --- | --- | --- |
| 1948-Q4 | 1949-Q4 | 3.20 |
| 1953-Q3 | 1954-Q2 | 3.16 |
| 1957-Q3 | 1958-Q2 | 4.17 |
| 1960-Q2 | 1961-Q1 | 1.44 |
| 1969-Q4 | 1970-Q4 | 1.34 |
| 1973-Q4 | 1975-Q1 | 4.27 |
| 1980-Q1 | 1980-Q3 | 2.74 |
| 1981-Q3 | 1982-Q4 | 3.66 |
| 1990-Q3 | 1991-Q1 | 2.03 |
| 2001-Q1 | 2001-Q4 | 0.24 |
| 2007-Q4 | 2009-Q2 | 5.12 |
| 2020-Q1 | 2020-Q2 | 7.97 |

2001 per-capita depth is only 0.24% — the 2001 recession barely dented
real GDP per capita. 2020 depth 7.97% is the COVID quarter. All 12
episodes regained their peak. **No current GDP episode:** USREC = 0 for
Jul–Nov 2026.

**Real GDP per capita is computed, not the FRED series:** GDPC1 × 1e9 /
population, population = MeasuringWorth annual (July 1) linearly
interpolated to quarters; 2026 quarters extrapolate the 2024→2025 growth
rate (+0.539%/yr) and are flagged `pop_estimated=1` in `quarterly.csv`
(2026-Q3 population 343,787,879; gdpc1_pc 2026-Q3 = 71,745.41 in 2017
dollars). Validation against FRED A939RC1Q052SBEA was not possible (its
fredgraph CSV 404s). Per capita leads on the page because it is the
better welfare read: a growing population can lift aggregate GDP while
the average person's output falls.

**GDPC1 vintage:** vendored (2026-08-03) vs live (2026-12-09) agree
exactly at all grid points 1950–2020 (diff 0.0%), but differ from 2021-Q1
onward: 2021-Q1 +0.116%, 2025-Q2 +0.48%, 2026-Q2 +0.566% (vendored
24,270.599 vs live 24,408.011); max abs pct diff 0.566% over the 22
overlapping quarters. The package uses vendored ≤2020 and live ≥2021-Q1.
GDP is revised and vintages move.

### Historical annual (22 episodes)

Separate panel using Maddison GDP per capita (2011 international dollars),
annual, 1870–2022 (Maddison US gdppc is non-null from 1650, but the panel
starts with the 1857 recession). It covers all 22 pre-1947 NBER recessions
— the episodes BEA data alone would miss, including 1929 (depth 32.67%
per capita, 1929→1933, 11 years to regain), 1937 (6.81%), and the
19th-century episodes back to the Panic of 1857. Windows: −120/+120 months
around the peak year in the bundle, Maddison gdppc plus the MeasuringWorth
aggregate real-GDP series as a cross-check on its own chart (both 0.0 at
the peak year, as percent change vs peak). The charts show 1929 only, at
±36 months.

**Annual-data limitations, recorded in each episode's `note`:**

- Depth is the calendar-year change from peak year to trough year; it
  understates intra-year depth. In eight episodes the trough-year value
  is *above* the peak-year value (negative `depth_pct_pc`): seven small
  ones — 1857 −0.49%, 1865 −2.47%, 1890 −2.20%, 1895 −3.45%, 1899 −0.99%,
  1910 −3.53%, 1923 −0.50% — plus 1873 at −11.71% despite a 65-month
  recession — because calendar-year averaging includes the recovery and,
  for the 1870s, underlying growth. The annual series cannot show the
  within-period low.
- **1945 is degenerate:** peak Feb 1945, trough Oct 1945 fall in the same
  calendar year, so the annual depth is 0.0 by construction and
  years-to-trough is 0. Kept with this note rather than dropped.
- Maddison's pre-1929 US estimates rest on benchmark-year estimates with
  interpolation between benchmarks; MeasuringWorth warns its pre-1909
  values "should not be used for sophisticated time-series analysis".
  These are historical estimates, not BEA accounts.

Cross-check: Maddison vs MeasuringWorth per-capita annual growth, overlap
n=222: mean abs diff 1.44 pp, corr 0.8437. Level ratio Maddison/MW: 1.349
in 1870, 0.886 in 2022 — the two series are in different units (2011
international dollars vs 2017 dollars) and rest on different historical
reconstructions, so levels are not comparable; growth rates agree
moderately. Maddison is the panel series; MW is the cross-check column in
`annual_gdp.csv`.

### The 1947 join

Two panels, not a splice. The BEA quarterly panel (chained 2017 dollars,
1947+) and the Maddison annual panel (2011 international dollars,
pre-1947) differ in units, method, and frequency; the package keeps them
separate and the page marks the 1947 break clearly. `annual_gdp.csv`
carries both series side by side for audit.

## Macro windows

UNRATE (1948+, BLS tail Jul–Nov 2026, verified identical to FRED on the
18-month overlap — max abs diff 0.0), FEDFUNDS (1954-07+, live tail
Jul–Nov 2026: 3.63, 3.63, 3.75, 3.88, 3.88), CPI YoY (computed from NSA
CPI). Nulls where a series had not started or the window runs past the
data edge; never backfilled. When a live macro fetch fails, the builder
rebuilds the macro frames from the archived windows (each window is
indexed by month offset from its peak, so peak + offset recovers the
absolute month; post-1946 peaks are spaced under 240 months apart, so the
union covers the macro era continuously).

## Sources and known gaps

- **Price (Shiller)** — Robert Shiller, Yale, `ie_data.xls`,
  http://www.econ.yale.edu/~shiller/data/ie_data.xls — monthly average
  S&P composite price, 1871-01 to 2023-08 (file frozen; final month
  provisional, dropped). D and E end 2023-06. CAPE first non-null 1881-01.
- **Price / CAPE (multpl)** — https://www.multpl.com/s-p-500-historical-prices/table/by-month
  and https://www.multpl.com/shiller-pe/table/by-month — 2023-09 to the
  latest complete month. Rows are monthly averages dated the 1st; the
  current month's row is a partial-month average and is dropped.
- **Trailing P/E (arestockscheap)** — https://arestockscheap.com/api/metrics/us-pe-ratio.csv
  (and `us-cape.csv` as a cross-check) — the multpl-collected Shiller
  series, 2023-07 to the latest complete month; the last two complete
  months are the publisher's estimates.
- **Price (Yahoo)** — Yahoo Finance ^GSPC v8 chart API,
  https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC — daily
  closes, averaged to complete months; the latest month the multpl table
  has not yet published. The full-history fetch (period1 at the first
  trade date, 1927-12-30) also feeds the representative-episode daily
  windows and is archived in `data/crises/daily.csv`. Note: the
  epoch-start form of the same URL starts at 1970-01-01 and silently
  drops the 1927–1969 closes, including the 1929 peak — the builder
  uses the first-trade-date form for that reason.
- **CPI / unemployment (BLS)** — BLS public API v2,
  https://api.bls.gov/publicAPI/v2/timeseries/data/CUUR0000SA0 and
  .../LNS14000000 — NSA CPI and unemployment, no key, one decade query
  per run (the API throttles after bursts).
- **GDPC1 / FEDFUNDS / UNRATE / USREC (FRED)** — fredgraph CSVs,
  https://fred.stlouisfed.org/graph/fredgraph.csv?id=GDPC1 (etc.) —
  live full series; GDPC1 live from 2021-Q1, vendored snapshot through
  2020 (see the vintage note above).
- **Population / real GDP (MeasuringWorth)** — Johnston & Williamson,
  "What Was the U.S. GDP Then?" (2026),
  https://www.measuringworth.com/datasets/usgdp/export.php — annual,
  July-1 population and real GDP in millions of 2017 dollars, 1790 to
  the latest year.
- **GDP per capita, historical (Maddison)** — Maddison Project Database
  2023 (Bolt & van Zanden 2024), DOI 10.34894/INZBF2,
  https://dataverse.nl/api/access/datafile/421302 — sheet "Full data",
  USA GDP per capita in 2011 international dollars, 1650–2022.
- **NBER dates** — FRED USREC (which republishes the NBER dates),
  cross-checked against the published recession list (nber.org was down
  on the build date): zero disagreements.

Not sourced, deliberately:

- **Balke & Gordon (1989) quarterly real GNP 1869–1938** — checked,
  unavailable on the build date (NBER site down; the URL returned the
  maintenance page, not data). No third (GNP) panel.
- **Historical Statistics of the United States** — checked, rejected:
  paywalled (subscription). It carries a real per-capita gross product
  series 1790–2000 and the Balke–Gordon "Standard Series" 1869–1909, but
  no data tables are freely downloadable.
- **FRED A939RC1Q052SBEA (real GDP per capita)** — not used: its
  fredgraph CSV 404s. Per-capita is computed instead (see above).
- **December 2026** — excluded everywhere (in-progress month).

## Fetch routes untestable from the build VM

The build VM's egress blocks multpl.com (empty replies) and
fred.stlouisfed.org (TLS handshake completes, then 0 bytes) — both
verified on the 2026-12-09 build. Those two routes are implemented the
same way as the repo's existing fetchers (curl `-f -L`, browser
user-agent, injectable transports, fixture-tested parsers) and are
retried on every daily run from CI's network; the archive-first design
(committed data + keep-last-good) is what makes that safe. The parsers
for both routes are tested on fixtures in `tests/test_crises.py`; the
live multpl and FRED routes themselves could not be exercised from this
environment.

## Cadence

Daily, 07:23 UTC (`crises.yml`). The daily run refreshes the Yahoo
closes and the current episode's latest-value callout; the
monthly/quarterly/annual series change only when their publishers
release new data, so most daily runs change only the daily line. The
workflow runs the builder, the crises tests, the landing refresh,
commits data + bundle + landing changes, and logs the run as an issue.
The monthly-series as-of date stays the latest complete month; the
daily-closes as-of date is the latest completed session, and both are
shown on the page.
