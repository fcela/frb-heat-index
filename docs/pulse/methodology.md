# Early Warning — methodology & sources

Per-indicator sourcing, construction details, and the full citations behind
each card's commentary. Early Warning is a *raw-series* dashboard: every
indicator is charted in its own units at native frequency — never as heat
quantiles — and proxies are labeled as proxies. Series are fetched by
`src/pulse/build_pulse.py` (weekly, incremental; failures mark the
indicator `error` in `data/pulse/_meta.json` and keep the last good data —
never silently dropped or spliced).

Statuses: `live` (verified public feed), `live-proxy` (public stand-in for
an unlicensed/unavailable ideal measure), `live-experimental` (framework
shipped, series still a proof), `live-manual` (no machine feed —
hand-maintained CSV in `data/pulse/manual/`, see its README),
`pending-sourcing` (no confirmed public series yet).

## Specialization

This section was renamed from Market Pulse to Early Warning in November
2026, when the Pulse of the Market section took over the tape. The split:
Early Warning answers "is the system straining?" — quantities and
plumbing: funding, liquidity, leverage, deal flow, and flows, between the
quarterly heat readings. Pulse of the Market answers "is the tape
turning?" — prices, momentum, rotation, and the volatility complex. Three
price-derived gauges that used to sit in the Equities segment were
removed as duplication: the Shiller CAPE z-score (valuation), the
SPHB−SPLV factor-rotation spread (price relative strength), and CBOE
VVIX (volatility of volatility, implied from option prices). Their
subjects are covered by Pulse of the Market
(`docs/momentum/methodology.md`); the SPHB−SPLV spread is computed there
from its own archived closes.

## Segment: Inflation

- **CPI / core CPI, 12-month change** — FRED `CPIAUCSL` / `CPILFESL`
  (BLS CPI-U levels, seasonally adjusted), converted to 12-month percent
  changes by `src/pulse/cpi_yoy.py`. The join is by calendar month, never
  by row position: October 2025 was never collected (the 2025 federal
  shutdown interrupted BLS collection), so no 12-month change exists for
  October 2026 and the point is absent — BLS published no 12-month rate
  for October 2026 either (release USDL-26-1685). Before this segment the
  dashboard held inflation only as Kalshi market prices.
- **10-year breakeven** — FRED `T10YIE`; **5y5y forward** — FRED
  `T5YIFR`. Both are market prices derived from the H.15 nominal and
  TIPS curves, so both embed inflation-risk and TIPS-liquidity premia;
  the 5y5y is the anchoring gauge because it strips the near-term path.

## Segment: Investment Banking

- **Announced M&A deal value** — PitchBook Global M&A Report PDFs
  (annual chart data labels); `pitchbook.com/news/reports`. Announcements
  precede closes and lock in advisory/financing fees (the fee-pipeline
  argument standard in the deal-flow literature). Drawback: annual
  granularity only; includes PitchBook estimates for nondisclosed deals.
- **IPO pipeline (S-1 counts)** — SEC EDGAR quarterly master indexes;
  `sec.gov/edgar`. Registration precedes pricing by ~1-3 months.
- **High-yield issuance** — SIFMA Research quarterly Fixed Income reports
  (`sifma.org/research`): quarterly corporate issuance × HY share by type;
  monthly workbook is form-gated, so no monthly series is possible.
- **IB fee wallet** — LSEG Deals Intelligence quarterly IB Review; no
  stable archive (UUID-addressed) — pending-sourcing, honestly.

## Segment: FICC

- **MOVE proxy** — 21-day realized vol of FRED DGS10
  (`fred.stlouisfed.org/series/DGS10`), annualized; stands in for the
  licensed ICE BofA MOVE index (no free series).
- **HY / IG OAS** — FRED `BAMLH0A0HYM2`, `BAMLC0A0CM` (ICE BofA indices
  via St. Louis Fed). Spread-lead evidence: wide HY into 2007-08 and 2020
  months before realized defaults.
- **BBB OAS** — FRED `BAMLC0A4CBBB` (ICE BofA BBB index); the lowest IG
  rung, read against the IG index as the BBB-minus-IG gap. Same rolling
  ~3-year FRED window as the other ICE BofA cuts (from 2023-11).
- **Agency MBS spread** — FRED `OBMMIC30YF` minus `DGS30` (weekly
  Wednesdays).
- **30-year mortgage rate** — FRED `MORTGAGE30US` (Freddie Mac PMMS
  survey average); the level, complementing the spread above.
- **Brent spot / retail gasoline** — FRED `DCOILBRENTEU` (EIA) and
  `GASREGW` (EIA weekly survey). Brent is the seaborne war benchmark;
  gasoline is the household transmission price.
- **10-year term premium** — FRED `THREEFYTP10`, the Federal Reserve
  Board's Kim–Wright three-factor estimate; model-based, revised on
  re-estimation, and not level-comparable to the Adrian–Crump–Moench
  estimates.
- **SLOOS net % tightening** — FRED `DRTSCILM`
  (`fred.stlouisfed.org/series/DRTSCILM`), C&I standards for large/mid
  firms, quarterly since 1990Q2. Credit-supply anchor: Lown & Morgan,
  "The Credit Channel and the Transmission of Monetary Policy" (NY Fed
  Economic Policy Review, 2000,
  `newyorkfed.org/medialibrary/media/research/epr/00v06n2/0006lown.pdf`) —
  loan growth slows substantially following reports of tighter standards.
  Fed release & charts: `federalreserve.gov/data/sloos.htm`.
- **NACM CMI** — NACM monthly Credit Managers' Index report PDFs
  (`nacm.org`); live-manual, see `data/pulse/manual/README.md`. The
  credit function is forward-looking (payment stress visible before
  delinquencies print); unfavorable factors <50 is the early flag.

## Segment: Equities

- **Put/call ratio** — CBOE daily market statistics
  (`cboe.com/us/options/market_statistics`); historical CSV stitched to
  the daily page, definitions matched exactly.
- **Equity issuance** — SIFMA quarterly reports (parsed PDF tables).

## Segment: Asset & Wealth Management

- **Fund flows** — ICI statistical release workbooks via public web
  archive (`ici.org`); monthly actuals (weekly release has no continuous
  public archive).
- **MMF assets** — FRED `MMMFFAQ027S` (ICI weekly data, quarterly public
  cut on FRED).
- **S&P 500** — FRED `SP500` (rolling 10-year window; incremental merge
  accumulates local history).

## Segment: Firm-wide

- **CP–OIS / FRA–OIS proxies** — FRED `DCPN3M`/`DGS3MO` and forward
  constructions; CP spreads as funding-stress leads: the commercial-paper
  literature (e.g. Covitz, Downing & Luckett, "A Floating-Rate Index and
  the CP Panic of 2008", Fed FEDS 2013). Both underlying CP legs stopped
  publishing in November 2026 — DCPF1M last printed Nov 18, DCPN3M last
  printed Nov 24 — so both proxies are frozen at those prints; while
  frozen, each card carries an explicit halt label stating the last
  print, and both series resume automatically if prints return. No leg
  has been substituted.
- **Margin debt** — FINRA Margin Statistics (Rule 4521)
  (`finra.org/rules-guidance/key-topics/margin-accounts`), monthly.
- **Dealer CDS proxy** — FRED `BAMLC0A3CA` (ICE BofA single-A); no free
  dealer-CDS feed exists.
- **NFCI credit subindex** — FRED `NFCICREDIT`
  (`fred.stlouisfed.org/series/NFCICREDIT`), Chicago Fed National
  Financial Conditions Index (Brave & Butters, "Monitoring Financial
  Stability," Chicago Fed Letter 305, Dec 2012,
  `chicagofed.org/publications/chicago-fed-letter/2012/december-305`;
  NFCI-vs-FCI-G lead: Chicago Fed Insights 2024,
  `chicagofed.org/publications/chicago-fed-insights/2024/nfci-future-economic-growth`).
  Revision caveat: principal-components construction means the entire
  history is recomputed weekly.
- **NFCI headline / risk / leverage / ANFCI** — FRED `NFCI`, `NFCIRISK`,
  `NFCILEVERAGE`, `ANFCI` (Chicago Fed), completing the family next to
  the credit subindex above; same weekly full-history revision caveat.
  The leverage subindex is the family's vulnerability gauge (positive in
  late 2026 while risk and credit sit below average).
- **OFR Financial Stress Index** — Office of Financial Research
  (`financialresearch.gov/financial-stress-index/`), daily, two-business-day
  publication lag. A weighted average of 33 financial market variables
  relative to history (0 = average stress, positive = above average), the
  daily counterpart to the weekly NFCI; the pulse carries the headline and
  the United States regional contribution (the three regional contributions
  sum to the headline). OFR working paper "The OFR Financial Stress
  Index"; the five category contributions and the other two regional
  contributions are published decompositions of the same CSV. OFR
  corrected a CEMBI Strip Spread feed error affecting 2026-05-15, 18, 21
  and 22; the published CSV carries the corrected values, and OFR's FSI
  Revision History page is the source for restatements.
- **Bank loans to nondepository financial institutions** — FRED
  `LNFACBW027NBOG` (H.8, weekly, from 2015); the bank-to-nonbank channel
  the Fed FSR and IMF GFSR flag first. ~$2.13T in November 2026, +19% y/y.
- **Private-credit stress (BDC loan books, broader measure)** — SEC
  EDGAR Form 10-Q/10-K schedules of investments for the eight largest
  listed BDCs by investments at fair value (ARCC, OBDC, BXSL, FSK,
  GBDC, PSEC, MAIN, HTGC; about 72% of the investments at fair value of
  27 listed BDCs at 2026-09-30). Holdings are read loan by loan from
  the inline-XBRL facts on the `us-gaap:InvestmentIdentifierAxis`
  dimension (principal, fair value, PIK interest rate); non-accrual
  status comes from the schedule footnote linked to holding facts.
  Stress is principal-weighted over total loan principal in the covered
  universe, in precedence order so no loan counts twice: (1)
  non-accrual; (2) distressed PIK — PIK rate above zero, fair value
  below 90% of principal, and the same holding present four quarters
  earlier (at least one year of seasoning); (3) other loans below 80%
  of principal. The definition follows the five-category framework in
  J.P. Morgan Asset Management's *Eye on the Market* (October 2026),
  which estimated stress near 15% of a PitchBook BDC universe
  (excluding syndicated and non-senior loans) against 1-2% realized
  write-offs. Two of its five categories are not measured here because
  the filings do not support them: maturity extensions over two years
  marked below 95% (maturity dates are untagged schedule text in
  filer-specific layouts) and debt-to-equity conversions after
  foreclosure (not systematically disclosed as tagged facts or
  footnotes). The series is therefore a lower bound relative to the
  five-category definition; no proxy is substituted for either
  category. All tranches are included, so levels are not directly
  comparable with the J.P. Morgan estimate. Non-traded BDCs and private
  debt funds are outside the covered universe. Each filer-quarter is
  validated: summed parsed holdings fair value must lie within
  [0.90, 1.15] of the filer's tagged total investments at fair value,
  or the build refuses that filer-quarter rather than publishing a
  silently wrong parse. Quarterly, schedules as of quarter-end, dated
  quarter-start per page convention; history from 2023Q4.
- **Card delinquency / charge-off rates** — FRED `DRCCLACBS` /
  `CORCCACBS` (Federal Reserve charge-off and delinquency release,
  quarterly, call-report basis). Bank-reported realized consumer
  distress; can diverge from credit-file measures (NY Fed household
  panel) on coverage and definitions — the divergence is informative.

## Segment: Funding Plumbing

- **SOFR–IORB** — FRED `SOFR` minus `IORB` (IORB starts 2021-07-29).
- **ON RRP** — FRED `RRPONTTLD`.
- **Standing Repo Facility take-up** — NY Fed Markets Data API repo
  operation results (`markets.newyorkfed.org/api/rp/results/search.json`),
  summed over each day's overnight Repo operations from the facility's
  first operation (2021-07-29), in USD billions. The backstop mirror of
  ON RRP: material take-up means private repo funding was unavailable or
  dearer than the administered rate ($41.7B on 2026-11-30, $1M by
  2026-12-11). One afternoon operation daily until June 2025, morning
  plus afternoon from July 2025; the daily total sums both. Small-value
  test exercises are included in the published accepted amounts. The
  2019–2020 temporary repo operations in the same API are a different
  facility and are not spliced in.
- **Reserve balances / Treasury General Account** — FRED `WRESBAL` /
  `WTREGEN` (H.4.1, Wednesday levels). The quantity side of the funding
  picture the price gauges above cannot show: the October 2026 squeeze
  was a quantities event (SOFR above IORB while reserves rebuilt; TGA
  falling from above $1T).
- **Dealer fails** — NY Fed primary-dealer statistics (11 Treasury
  fails-to-deliver series, summed; "*" suppressed → 0).
- **FHLB advances** — FHLB Office of Finance Combined Financial Reports
  (`fhlb-of.com`), MD&A advances figure.
- **Discount window primary credit** — FRED `WLCFLPCL` (H.4.1,
  Wednesday levels, USD millions, from 2002-12-18). Primary credit
  only; secondary/seasonal credit and the 2023–2024 Bank Term Funding
  Program are separate H.4.1 lines and are not spliced in, so total
  Fed facility use in the 2023 episode exceeds this series. Routine
  use is small (about $9B in December 2026) because of stigma; the
  signal is in jumps ($152.9B on 2023-03-15).
- **Treasury basis proxy** — FRED DGS10 vs Yahoo ZN=F implied yield.
- **EUR/USD xccy basis** — Du, Tepper & Verdelhan covered-interest-parity
  construction ("Deviations from Covered Interest Rate Parity", J. Finance
  2018) from CME Euro FX futures + FRED inputs. Roll rule: the front
  contract rolls to the next contract when its remaining tenor falls
  below 0.15 years (about 54 days), instead of dropping those days; a
  month is no-data only when no later contract is available or the spot
  guard leaves fewer than three qualifying days. (December 2026: the
  roll rule replaced the drop rule, which had left 2025-08, 2025-11 and
  2026-02 blank and skipped November 2026. The historical series was
  recomputed under the new rule: 2025-08, 2025-11, 2026-02, 2026-11 and
  2026-12 gain prints; six earlier months move by 1.7–7.9 bp as dropped
  days join the median; no daily print changes value.)

## Segment: Sovereign & Fiscal

- **Fiscal crossover, actual** — CBO Historical Budget Data (latest
  vintage, via the CBO Open Data Repository CSVs at
  `cbo.gov/data/budget-economic-data`): (Social Security + major health
  care programs net of Medicare offsetting receipts + net interest) /
  total revenues, by fiscal year. 83.4% in fiscal 2025. The block
  excludes other mandatory programs; total mandatory spending plus
  interest already exceeds revenue.
- **Fiscal crossover, projection** — CBO 10-Year Budget Projections
  (February 2026 vintage at first build), same formula, charted as a
  separate card and never spliced into the actuals. In the projection
  file major health care is gross, so Medicare offsetting receipts are
  added back; omitting that adjustment double-counts premiums and
  overstates the ratio by roughly 4-5 percentage points. On this
  vintage the ratio is 87.5% in fiscal 2030, 88.9% in 2031, and 96.5%
  in 2036: it does not reach 100% by 2030-2031, or inside the 10-year
  window. Each new CBO baseline replaces the whole projected path.
- **Debt held by the public / GDP** — FRED `FYGFGDQ188S`, quarterly.
  CBO's fiscal-year figure (101% of GDP in fiscal 2026, 120% in 2036)
  differs slightly from the quarterly ratio.
- **Bill share of marketable debt** — Treasury Fiscal Data, Monthly
  Statement of the Public Debt (MSPD) Table 1: bills held by the public
  / total marketable held by the public, monthly. 23.0% in October
  2026.
- **Weighted-average maturity of marketable debt** — constructed from
  MSPD Table 3 security-level rows (quarter-end months from 2010):
  amount-weighted years to maturity across bills, notes, bonds, TIPS,
  and floating-rate notes, deduplicated by CUSIP because Table 3
  repeats a CUSIP's total outstanding on each reopening row. The
  deduplicated sum reconciles to the Table 1 total-marketable figure
  within about 1%. Labelled a proxy construction; it is maturity of
  the stock, not duration of new issuance. 5.81 years at September
  2026.
- **Indirect-bidder share / auction dispersion** — TreasuryDirect
  auction results (TA_WS), nominal notes and bonds, amount-weighted by
  auction month from August 2021 (the first full month the capped
  per-type feed covers both notes and bonds; earlier bond-only months
  are excluded). Indirect share is indirect competitive par awarded /
  competitive par awarded inside the offering amount. Dispersion is
  high yield minus median yield in basis points, labelled a proxy: the
  official auction record publishes no when-issued yield, so a true
  auction tail cannot be built from primary public data and is carried
  as a pending-sourcing card instead of being approximated silently.
- **Foreign-held share of debt held by the public** — FRED `FDHBFIN`
  (foreign and international investors) over `FYGFDPUN` (debt held by
  the public), quarterly; about 29.7% in early 2026. Labelled a proxy
  for foreign official demand: the numerator covers all foreign
  holders, official and private, attributed by residence.

## Segment: Positioning & Microstructure

- **Rate-futures z-scores** — CFTC Traders in Financial Futures
  (`cftc.gov/MarketReports`), leveraged-fund nets, 104-week z.
- **ETF dislocation proxy** — Yahoo LQD/HYG vs 20d mean; the March 2020
  discount/NAV episode is the calibration case.
- **Excess Bond Premium** — Gilchrist & Zakrajšek methodology (FEDS
  Notes; original: "Credit Spreads and Business Cycle Fluctuations", AER
  2012); CDS-bond basis interpretation: Bai & Collin-Dufresne, "The
  CDS-bond basis" (2019).
- **Bank insider net selling** — SEC Form 4 via OpenInsider
  (`openinsider.com`), 8 US GSIBs.

## Segment: Filings & Behavior

- **HTM unrealized losses** — FDIC Quarterly Banking Profile aggregate
  workbook (`fdic.gov/quarterly-banking-profile`).
- **MMF repo concentration** — SEC DERA Form N-MFP monthly data sets;
  top-3 dealer share ≈ 27.13% under the verified attribution.
- **Earnings-call credit language** — Motley Fool transcripts (JPM, BAC,
  WFC); v1 scoring framework, verified Q3-2026 calibration.

## Segment: Cross-Market

- **WTI calendar spread** — Yahoo CL=F prompt minus ~12M contract.

## Segment: Sentiment & Uncertainty

- **EPU daily** — FRED `USEPUINDXD`
  (`fred.stlouisfed.org/series/USEPUINDXD`); Baker, Bloom & Davis,
  "Measuring Economic Policy Uncertainty" (QJE 2016); downloads and
  categorical variants at `policyuncertainty.com`. EPU innovations lead
  investment/employment declines; smooth 7-30 days for daily use.
- **SF Fed Daily News Sentiment** — FRBSF download page
  (`frbsf.org/research-and-insights/data-and-indicators/daily-news-sentiment-index/`);
  Shapiro, Sudhof & Wilson, "Measuring News Sentiment" (J. Econometrics
  2022); lead evidence: FRBSF Economic Letter 2020-08 (the index moved ~2
  months ahead of survey sentiment into COVID). Weekly publication of a
  daily series.
- **GPR threats (GPT)** — Caldara & Iacoviello, "Measuring Geopolitical
  Risk" (AER 2022), export at `matteoiacoviello.com/gpr.htm`. Threats
  subindex leads acts; divergence caveat: Bondarenko et al. (2024) on
  local-language indices.
- **CFO Survey optimism** — The CFO Survey (Duke Fuqua / Richmond Fed /
  Atlanta Fed), quarterly press releases at
  `fuqua.duke.edu/duke-fuqua-insights/`; live-manual, see
  `data/pulse/manual/README.md`. Long-run CFO-expectations literature
  lineage: Graham & Harvey's survey work (1990s onward); the 2025Q1 tariff
  episode (66.0→62.1) and 2026Q3 reading (60.3) are the seeded episodes.

## Standing rules honored throughout

Polars only (no pandas); public data only (no proprietary feeds — BofA's
Fund Manager Survey was evaluated and excluded on exactly this ground);
raw data preserved under `data/pulse/` per-indicator CSVs; failed, missing,
or stale inputs mark their indicator honestly (`error`/absence) rather
than being averaged over; manual values exist only with row-level
provenance; straight chart lines (no smoothing fiction) — card text and
citations cite papers and institutions neutrally.
