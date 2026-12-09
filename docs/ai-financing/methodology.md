# AI financing stack — methodology and sources

## What this section is

A filings-based account of how the large AI-buildout firms finance
capital expenditure: operating cash flow, capital expenditure and
free cash flow after capex; debt and lease liabilities recognised on
balance sheets; and the commitments that sit off balance sheets —
signed leases not yet commenced, purchase and take-or-pay
commitments, and guarantee caps.

Two universes are carried and never mixed silently:

- **Fed seven** — Alphabet, Amazon, Broadcom, Meta, Microsoft,
  Nvidia, Oracle: the firms in Box 2.2 of the Federal Reserve's
  November 2026 *Financial Stability Report*. These have long XBRL
  histories, so the time-series panel uses this universe.
- **ECB eight** — the seven plus Anthropic: the firms in the ECB's
  November 2026 *Financial Stability Review* box, "The debt
  financing of AI and its implications for financial stability."
  Anthropic's public filing history starts with its S-1 (filed
  2026-10-26, declared effective 2026-11-18); it enters the headline
  stack only where its prospectus discloses a number.

## Sources

Primary sources only: SEC filings.

- **Panel (XBRL):** the SEC company-facts API
  (`data.sec.gov/api/xbrl/companyfacts/`), which republishes facts
  firms tag in 10-K/10-Q filings. Series identifiers and definitions
  are in the provenance table on the section page and in
  `data/ai_financing/_meta.json`.
- **Commitments (footnotes):** leases not yet commenced, purchase /
  take-or-pay commitments and guarantee caps are disclosed in filing
  footnote text and tables, partly under firm extension tags that
  company-facts does not republish. Each record in
  `data/ai_financing/commitments.csv` is a manual extraction carrying
  the accession number, report date, filing date and the filing's own
  definition of the number.
- The ECB and Federal Reserve boxes are **cross-checks, not inputs**.
  Their published aggregates are compared with a rebuild from the
  filing nearest 2026-06-30 per firm (the "2026Q2 vintage").

## Construction rules

- **Flows are trailing twelve months.** Firms report cumulative
  year-to-date cash flows; quarterly flows are recovered by
  differencing inside each fiscal year (Q4 is full-year minus nine
  months), and a TTM value exists only when four consecutive quarters
  are observed. No interpolation, no annualising partial years.
- **Capex definition differs by firm and is labelled.** Alphabet,
  Meta, Microsoft, Oracle and Broadcom tag
  `PaymentsToAcquirePropertyPlantAndEquipment`; Amazon and Nvidia tag
  `PaymentsToAcquireProductiveAssets`, which includes capitalised
  software and other productive assets.
- **Debt** is current plus noncurrent long-term debt
  (`LongTermDebtCurrent + LongTermDebtNoncurrent`); Oracle tags a
  combined total in its 10-K and extension-tagged balance-sheet lines
  in its 10-Q, the latter extracted as a curated record. Commercial
  paper and other short-term borrowings are excluded because tagging
  is inconsistent across the universe; the exclusion is stated rather
  than spliced over. Anthropic's convertible notes payable are shown
  separately from debt.
- **Lease liabilities** are discounted operating plus finance lease
  liabilities for commenced leases. A panel point exists only when
  both components are observed at that date (or the firm never tags
  finance leases); firms tagging finance leases annually contribute
  annual points. One finance component is curated from filing text
  because XBRL does not tag it: Broadcom's FY2025 10-K discloses
  finance lease liabilities of $0 at 2025-11-02 (debt note: short-
  and long-term finance lease liabilities "—", against $26m / $13m
  a year earlier), so its lease total at that date is the tagged
  operating $1,325m; the point is flagged as curated in the bundle.
  The stack table shows the lease liability's own as-of date on the
  cell wherever it differs from the row date (the row date is the
  debt / cash-flow date). Meta's lease total is $26.337bn as of
  2025-12-31: its Q3 2026 10-Q tags operating lease liabilities of
  $31.173bn at 2026-09-30 but discloses no finance-lease total (the
  finance liability sits inside "Other liabilities"), so no
  2026-09-30 total is constructed and the annual point is shown with
  its own vintage rather than under the row date. The balance chart
  likewise plots a point only where both debt and lease liabilities
  are observed, so its last point per firm is the latest date with
  both, not a debt-only row.
- **Off-balance-sheet amounts are undiscounted nominal commitments**
  as disclosed: maximums or fixed/minimum amounts. They are not
  present values, not expected payments, and not debt equivalents.
  Following the Federal Reserve's wording, they are "not directly
  comparable with on-balance-sheet debt." Ratios that place them
  beside operating cash flow or on-balance-sheet totals are scale
  comparisons and are labelled as such.
- **Subsequent events are shown and excluded from totals.** Anthropic's
  aggregate committed spend including post-September agreements
  ($900.9bn) would mix vintages if added to period-end categories.
  Nvidia's SB Energy guarantees (cap $105bn) were carried as a
  subsequent event in the July 2026 vintage and moved into the
  period-end guarantee total when the October 2026 10-Q disclosed
  them as signed in the quarter.
- **Nvidia's neocloud cloud service agreements ($32bn) are excluded
  from purchase / take-or-pay.** They sit in the filing's separate
  "Additional Commitments" section, not its future-commitments
  table, and take effect only if the neoclouds secure financing and
  the capacity is deployed, made operational and accepted — the
  substantial majority has not yet taken effect, and the neoclouds
  may unilaterally stop providing the capacity and sell it to third
  parties. The amount is carried as a separate record so the
  exclusion is visible rather than silent.
- **Missing means not disclosed separably, not zero.** Broadcom
  discloses no not-yet-commenced lease total; several firms disclose
  no guarantee cap. Aggregates state which firms are covered per
  category in `_meta.json`.

## Cross-checks against the published boxes

At the 2026Q2 vintage, the rebuild gives leases not yet commenced
above $1 trillion and purchase/take-or-pay plus guarantee caps above
$2 trillion for the Fed seven, clearing both thresholds in Federal
Reserve Box 2.2. Exact equality is not expected: the Fed does not
publish its firm-level split or precise inclusion rules, and fiscal
calendars put Nvidia's and Broadcom's nearest filings weeks from
2026-06-30.

For the ECB eight, Anthropic had no public filing at 2026Q2. Adding
its prospectus aggregate committed spend (including subsequent
agreements) to the Fed-seven rebuild exceeds the ECB's "more than
$4 trillion"; adding only its as-of-September purchase-commitments
table does not. The ECB's firm-level extraction rules are not
published, so this is a consistency check, not a replication.

## Limits

- Commitment definitions are firm-specific. Alphabet's material
  purchase commitments include open purchase orders; Nvidia's supply
  commitments include agreements that may be cancelable or
  reschedulable before firm orders; Meta's non-cancelable contractual
  commitments include Reality Labs hardware. Each record's definition
  states what is included; category sums inherit that heterogeneity.
- Guarantee caps are maximums under specified default or shortfall
  conditions. Expected payments are not disclosed and are not
  estimated here.
- Anthropic's leases-not-yet-commenced figure ($451.2bn as of
  2026-09-30) is carried with its conditionality in its definition:
  some leases are subject to exercisable termination rights or to
  conditions before commencement, such as the counterparty securing
  financing, facilities, or regulatory approvals. The prospectus
  does not split the total into unconditional vs conditional, so the
  figure is carried as disclosed, as with the other firms'
  conditional leases figures (Microsoft: some subject to contractual
  conditions; Nvidia: start dates subject to construction
  completion).
- The latest stack mixes report dates (fiscal calendars differ;
  Microsoft's purchase-commitment table is updated only in its 10-K).
  Every row carries its own as-of date, and the lease-liability cell
  carries its own vintage wherever it differs from the row date, so
  no cell is read as of a date it is not.
- Debt issuance flows are not charted: proceeds tags differ by firm
  (`ProceedsFromIssuanceOfLongTermDebt`,
  `ProceedsFromDebtNetOfIssuanceCosts`, senior-notes variants) and
  at least one firm's tag goes stale while its balance moves. Debt
  balances are shown instead.
- Anthropic has no TTM cash-flow figure and no panel history; its
  nine-month figures are stated in the stack notes, not annualised.

## Refresh

`python3 -m src.ai_financing.build_ai_financing` refetches
company-facts and rebuilds the panel, bundle and metadata. Curated
commitment records change only when a new filing is extracted by
hand into `src/ai_financing/commitments.py`; the weekly workflow
refreshes the XBRL panel and leaves commitment as-of dates visible
rather than presenting them as fresh.
