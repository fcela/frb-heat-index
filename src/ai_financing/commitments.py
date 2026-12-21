"""Curated footnote commitments: the off-balance-sheet part of the stack.

Leases not yet commenced, purchase / take-or-pay commitments, and
guarantee caps are not republished by the SEC company-facts API (firms
disclose them in footnote text and tables, partly under extension
tags). Each record below is a manual extraction from the named filing,
kept with its accession number, report date, and the filing's own
label for the number, so a reader can find the sentence or table cell
it came from. Values are undiscounted nominal amounts as disclosed;
they are maximums or fixed/minimum commitments, not present values,
and the site never adds them to debt without that caveat attached.

Categories follow the Federal Reserve's November 2026 Financial
Stability Report Box 2.2 split:

- ``leases_not_yet_commenced``: signed leases whose term has not
  started, so no lease liability is recognised yet.
- ``purchase_take_or_pay``: unconditional / non-cancelable purchase,
  supply, cloud-capacity, energy take-or-pay and similar fixed or
  minimum commitments not recognised as liabilities. Firm labels
  differ; the ``definition`` field records what each firm includes.
- ``guarantees_max``: maximum potential payments under residual-value
  guarantees, backstops and similar credit support for other parties'
  obligations. Contingent: payable only on specified defaults or
  shortfalls.

Two vintages are carried: ``latest`` (most recent periodic filing per
firm at extraction) and ``2026q2`` (the filing nearest 2026-06-30,
the vintage the Fed and ECB boxes describe, kept for cross-checking
their published aggregates). A missing category means the filing does
not disclose it in a form separable from other lines — recorded as
absent, never as zero, except where the filing's own table makes the
absence explicit.
"""

from __future__ import annotations

BN = 1_000_000_000

# firm, vintage, category, value_usd, report_date, form, filed, accn, definition
_RECORDS = [
    # ---- Alphabet ----
    ("alphabet", "latest", "leases_not_yet_commenced", 130.5 * BN,
     "2026-09-30", "10-Q", "2026-10-29", "0001652044-26-000084",
     "Future lease payments for leases not yet commenced, primarily data centers and energy infrastructure; commence 2026-2031, terms 1-26 years."),
    ("alphabet", "latest", "purchase_take_or_pay", 924.4 * BN,
     "2026-09-30", "10-Q", "2026-10-29", "0001652044-26-000084",
     "Material purchase commitments not reflected on the balance sheet; $802.1bn multi-year technical infrastructure/inventory, energy take-or-pay and content licenses, remainder primarily open purchase orders; $213.4bn due within 12 months."),
    ("alphabet", "latest", "guarantees_max", (48.012 + 16.2) * BN,
     "2026-09-30", "10-Q", "2026-10-29", "0001652044-26-000084",
     "Credit-derivative backstops to data-center VIEs at notional (maximum potential exposure) $48.012bn plus financial guarantees to energy-infrastructure counterparties, maximum potential future payments $16.2bn."),
    ("alphabet", "2026q2", "leases_not_yet_commenced", 85.2 * BN,
     "2026-06-30", "10-Q", "2026-07-23", "0001652044-26-000071",
     "Future lease payments for leases not yet commenced, primarily data centers; commence 2026-2031, terms 1-26 years. Excludes a separate $5.8bn short-term lease commitment entered June 2026."),
    ("alphabet", "2026q2", "purchase_take_or_pay", 811.0 * BN,
     "2026-06-30", "10-Q", "2026-07-23", "0001652044-26-000071",
     "Material purchase commitments and other contractual obligations; $200.7bn short-term. Expected future fixed or guaranteed commitments under the underlying agreements were $707.0bn."),
    ("alphabet", "2026q2", "guarantees_max", (43.8 + 7.6) * BN,
     "2026-06-30", "10-Q", "2026-07-23", "0001652044-26-000071",
     "Backstops as credit derivatives, maximum potential future payments $43.8bn, plus financial guarantees $7.6bn."),

    # ---- Amazon ----
    ("amazon", "latest", "leases_not_yet_commenced", 164.922 * BN,
     "2026-09-30", "10-Q", "2026-10-30", "0001018724-26-000040",
     "Leases not yet commenced, total row of the contractual-commitments table (undiscounted payments by year)."),
    ("amazon", "latest", "purchase_take_or_pay", (159.640 + 94.759) * BN,
     "2026-09-30", "10-Q", "2026-10-30", "0001018724-26-000040",
     "Unconditional purchase obligations to acquire property and equipment $159.640bn plus unconditional purchase obligations for energy, digital media content and software licenses $94.759bn; neither reflected on the balance sheet. Excludes 'other commitments' $18.994bn (asset-retirement and similar)."),
    ("amazon", "2026q2", "leases_not_yet_commenced", 137.214 * BN,
     "2026-06-30", "10-Q", "2026-07-31", "0001018724-26-000026",
     "Leases not yet commenced, total row of the contractual-commitments table."),
    ("amazon", "2026q2", "purchase_take_or_pay", 130.065 * BN,
     "2026-06-30", "10-Q", "2026-07-31", "0001018724-26-000026",
     "Unconditional purchase obligations, single total row as presented in this filing (the September filing splits property-and-equipment from other unconditional obligations). Excludes 'other commitments' $18.366bn."),

    # ---- Meta ----
    ("meta", "latest", "leases_not_yet_commenced", 355.73 * BN,
     "2026-09-30", "10-Q", "2026-10-22", "0001628280-26-066773",
     "Operating and finance leases not yet commenced: data centers, energy-related infrastructure, colocations, network infrastructure; commence remainder of 2026 through 2036, terms over 1 to 30 years."),
    ("meta", "latest", "purchase_take_or_pay", 454.52 * BN,
     "2026-09-30", "10-Q", "2026-10-22", "0001628280-26-066773",
     "Non-cancelable contractual commitments, short- and long-term; mostly third-party cloud capacity, servers/network infrastructure, energy service agreements and Reality Labs consumer hardware."),
    ("meta", "latest", "guarantees_max", 41.493 * BN,
     "2026-09-30", "10-Q", "2026-10-22", "0001628280-26-066773",
     "Maximum residual value guarantees to unconsolidated data-center ventures; payable only on termination/non-renewal shortfall conditions; no liability recorded."),
    ("meta", "2026q2", "leases_not_yet_commenced", 278.99 * BN,
     "2026-06-30", "10-Q", "2026-07-30", "0001628280-26-050705",
     "Operating and finance leases not yet commenced; commence remainder of 2026 through 2036, terms over 1 to 30 years. Excludes approximately $68bn of leases entered in July 2026, after the report date."),
    ("meta", "2026q2", "purchase_take_or_pay", 349.31 * BN,
     "2026-06-30", "10-Q", "2026-07-30", "0001628280-26-050705",
     "Non-cancelable contractual commitments, short- and long-term; mostly third-party cloud capacity and technical infrastructure."),
    ("meta", "2026q2", "guarantees_max", 28.0 * BN,
     "2026-06-30", "10-Q", "2026-07-30", "0001628280-26-050705",
     "Residual value guarantees with an aggregate threshold of approximately $28bn, decreasing over time; maximum payment is any shortfall below the threshold on termination/non-renewal."),

    # ---- Microsoft ----
    ("microsoft", "latest", "leases_not_yet_commenced", 364.6 * BN,
     "2026-09-30", "10-Q", "2026-10-28", "0001193125-26-436133",
     "Additional leases, primarily datacenters, not yet commenced; some subject to contractual conditions; commence FY2027-FY2034, terms 1-20 years."),
    ("microsoft", "latest", "purchase_take_or_pay", (194.060 + 34.566) * BN,
     "2026-06-30", "10-K", "2026-07-29", "0001193125-26-323660",
     "Purchase commitments $194.060bn (primarily datacenters; open purchase orders and take-or-pay contracts) plus construction commitments $34.566bn, from the contractual-obligations table. The September 10-Q does not update this table, so the June 10-K is the latest disclosure."),
    ("microsoft", "2026q2", "leases_not_yet_commenced", 329.1 * BN,
     "2026-06-30", "10-K", "2026-07-29", "0001193125-26-323660",
     "Additional leases, primarily datacenters, not yet commenced; commence FY2027-FY2033, terms 1-20 years."),
    ("microsoft", "2026q2", "purchase_take_or_pay", (194.060 + 34.566) * BN,
     "2026-06-30", "10-K", "2026-07-29", "0001193125-26-323660",
     "Purchase commitments $194.060bn plus construction commitments $34.566bn, contractual-obligations table."),

    # ---- Nvidia ----
    ("nvidia", "latest", "leases_not_yet_commenced", 74.0 * BN,
     "2026-10-25", "10-Q", "2026-12-09", "0001045810-26-000101",
     "Data center leases not commenced, total of the future-commitments table (Note 10). Expected to begin Q4 FY2027-FY2033, terms up to 20 years; start dates depend on facility construction completion; some leases may be assigned to third parties. The Q2 filing's separate 'data center leases not yet commenced for third party' row ($20bn) does not appear in this filing."),
    ("nvidia", "latest", "purchase_take_or_pay", (390.0 + 28.0 + 6.0) * BN,
     "2026-10-25", "10-Q", "2026-12-09", "0001045810-26-000101",
     "Supply and capacity commitments $390bn (data-center systems, memory, manufacturing; some agreements cancelable/reschedulable before firm orders) plus cloud service agreements $28bn (cloud infrastructure for R&D of open models and autonomous-vehicle software) plus capital-expenditure commitments $6bn, from the future-commitments table (Note 10). Excludes equity-investment commitments $20bn and the separate $32bn neocloud cloud service agreements in 'Additional Commitments' (carried as a separate record below)."),
    ("nvidia", "latest", "guarantees_max", (3.5 + 105.0 + 9.5) * BN,
     "2026-10-25", "10-Q", "2026-12-09", "0001045810-26-000101",
     "Maximum gross exposure under guarantees at the report date, total $118.0bn: land, power and shell guarantees for neoclouds $3.5bn; SB Energy Corp. credit support guarantees $105.0bn; power and systems credit support guarantees $9.5bn. The SB Energy guarantees were signed in Q3 FY2027, inside this reporting period, so they are now a period-end guarantee, not a subsequent event (previously carried as guarantees_subsequent); the power and systems guarantees are a new category, also signed in Q3 FY2027 with two special-purpose-entity VIEs, triggered on counterparty payment default subject to a cap. Partners for the neocloud guarantees have placed $0.712bn in escrow (not reflected in the maximum). No payments made to date."),
    ("nvidia", "latest", "additional_commitments_neocloud", 32.0 * BN,
     "2026-10-25", "10-Q", "2026-12-09", "0001045810-26-000101",
     "Neocloud cloud service agreements, 'Additional Commitments' section (formerly 'AI cloud agreements'): maximum $32bn by year (2028 $6bn, 2029 $7bn, 2030 $6bn, 2031 $5bn, 2032 and thereafter $8bn). Excluded from purchase/take-or-pay: the commitments take effect only if the neoclouds secure financing and the capacity is deployed, made operational and accepted by Nvidia, the substantial majority has not yet taken effect, and the neoclouds may unilaterally stop providing capacity and sell it to third parties; the maximum assumes the contingencies resolve, and amounts could be reduced or eliminated. Carried here so the exclusion is visible, not silent."),
    ("nvidia", "2026q2", "leases_not_yet_commenced", 25.0 * BN,
     "2026-07-26", "10-Q", "2026-08-26", "0001045810-26-000075",
     "Nearest filing to 2026-06-30 (fiscal Q2 ends late July); same record as the latest vintage."),
    ("nvidia", "2026q2", "purchase_take_or_pay", (279.0 + 29.0 + 8.0) * BN,
     "2026-07-26", "10-Q", "2026-08-26", "0001045810-26-000075",
     "Nearest filing to 2026-06-30; same record as the latest vintage."),
    ("nvidia", "2026q2", "guarantees_max", 3.5 * BN,
     "2026-07-26", "10-Q", "2026-08-26", "0001045810-26-000075",
     "Nearest filing to 2026-06-30; excludes the August 2026 SB Energy guarantees, signed after the report date."),

    # ---- Oracle ----
    ("oracle", "latest", "leases_not_yet_commenced", 263.0 * BN,
     "2026-11-30", "10-Q", "2026-12-15", "0001193125-26-497485",
     "Additional lease commitments, substantially all data-center arrangements; expected to commence Q3 FY2027-FY2029, terms 15-19 years; not reflected on the balance sheet. Down from $288bn at 2026-08-31; the filing does not split the fall between leases commencing (operating lease liabilities rose $34.621bn to $42.488bn over the quarter) and other changes."),
    ("oracle", "latest", "purchase_take_or_pay", 62.196 * BN,
     "2026-11-30", "10-Q", "2026-12-15", "0001193125-26-497485",
     "Unconditional purchase and certain other obligations with terms of one year or more; primarily long-term supply arrangements for cloud-infrastructure components and data-center power. Maturity table total $62,196m, up from $34,150m at 2026-08-31."),
    ("oracle", "2026q2", "leases_not_yet_commenced", 260.0 * BN,
     "2026-05-31", "10-K", "2026-06-22", "0001193125-26-277521",
     "Additional lease commitments, substantially all data-center arrangements; commence Q1 FY2027-FY2029, terms 15-19 years."),
    ("oracle", "2026q2", "purchase_take_or_pay", 13.309 * BN,
     "2026-05-31", "10-K", "2026-06-22", "0001193125-26-277521",
     "Unconditional purchase and certain other obligations, primarily data-center power. Excludes $19bn of unconditional purchase commitments entered after 2026-05-31."),
    ("oracle", "2026q2", "guarantees_max", 3.3 * BN,
     "2026-05-31", "10-K", "2026-06-22", "0001193125-26-277521",
     "Guarantee of up to $3.3bn of a lessor's borrowing under one of the not-yet-commenced leases; borrowing matures September 2026."),

    # ---- Broadcom ----
    ("broadcom", "latest", "leases_not_yet_commenced", 0.394 * BN,
     "2026-11-01", "10-K", "2026-12-16", "0001730168-26-000094",
     "Data center lease not yet commenced, $394m of future lease payments; commences fiscal 2029, 10-year term. First not-yet-commenced total Broadcom has disclosed in this panel."),
    ("broadcom", "latest", "purchase_take_or_pay", 130.471 * BN,
     "2026-11-01", "10-K", "2026-12-16", "0001730168-26-000094",
     "Unconditional purchase commitments (primarily inventory), enforceable and legally binding with fixed/minimum quantities; excludes cancelable agreements, commitments with remaining terms of one year or less, and fixed-quantity commitments with prices to be negotiated. Excludes other contractual commitments $3.660bn (IT/service agreements). $96.499bn of the total falls in fiscal 2028."),
    ("broadcom", "latest", "guarantees_max", (43.0 + 29.0 + 5.5) * BN,
     "2026-11-01", "10-K", "2026-12-16", "0001730168-26-000094",
     "Residual value guarantees on AI rack leases, maximum potential liability capped at $43bn (October 2026 SPE arrangement; no racks deployed at report date, so no current liability) plus $29bn (June 2026 leasing-entity arrangement; current maximum $1.5bn at report date), plus credit-default guarantees on the SPE's interest-rate swaps, maximum potential exposure $5.5bn. Caps are on full deployment, undiscounted; payable only on lessee default net of rack value. Excludes lending commitments with no guarantee category here: a $15.7bn secured delayed-draw loan commitment to a customer (undrawn) and a $1.5bn loan facility to the SPE."),
    ("broadcom", "2026q2", "purchase_take_or_pay", 128.110 * BN,
     "2026-05-03", "10-Q", "2026-06-09", "0001730168-26-000054",
     "Unconditional purchase commitments total as presented; excludes other contractual commitments $4.105bn."),
    ("broadcom", "2026q2", "guarantees_max", 29.0 * BN,
     "2026-05-03", "10-Q", "2026-06-09", "0001730168-26-000054",
     "AI XPV backstop maximum exposure $29bn as disclosed in this filing."),

    # ---- Anthropic (ecb8 only; prospectus, no XBRL history) ----
    ("anthropic", "latest", "leases_not_yet_commenced", 451.2 * BN,
     "2026-09-30", "424B4", "2026-11-19", "0001628280-26-074944",
     "Leases not yet commenced, primarily compute and infrastructure capacity; total estimated future undiscounted lease obligations approximately $451.2bn as of 2026-09-30 ($50.2bn as of 2025-12-31); some subject to exercisable termination rights or contingent conditions prior to commencement, such as the counterparty's ability to secure financing, facilities, or regulatory approvals — if those conditions are not met, the arrangement may be terminated; expected to commence 2026-2028, terms less than one year to 20 years; the company may elect to satisfy a portion of its obligations by issuing convertible promissory notes."),
    ("anthropic", "latest", "purchase_take_or_pay", 313.819 * BN,
     "2026-09-30", "424B4", "2026-11-19", "0001628280-26-074944",
     "Purchase commitments total in the contractual-obligations table as of 2026-09-30; expected future fixed or minimum guaranteed commitments under compute/infrastructure agreements approximately $313.8bn, terms 1-20 years. Commenced operating/finance lease payments in the same table ($4.224bn / $1.950bn undiscounted) are on-balance-sheet leases, not counted here."),
    ("anthropic", "latest", "aggregate_committed_spend", 900.9 * BN,
     "2026-09-30", "424B4", "2026-11-19", "0001628280-26-074944",
     "Aggregate committed spend under purchase commitments and lease agreements, including short-term commitments and leases not yet commenced, entered into as of and subsequent to 2026-09-30; approximately $451.6bn expected before 2031, substantially all of the remainder 2031-2045. This subsequent-events aggregate overlaps the purchase-commitments table and is shown separately, never added to it."),
]

COMMITMENTS = [
    {"firm": firm, "vintage": vintage, "category": category,
     "value_usd": value, "report_date": report_date, "form": form,
     "filed": filed, "accn": accn, "definition": definition}
    for (firm, vintage, category, value, report_date, form, filed,
         accn, definition) in _RECORDS
]

# Anthropic balance-sheet / cash-flow snapshot from the final
# prospectus (424B4, filed 2026-11-19; financials as of 2026-09-30).
# The firm has no us-gaap company-facts history: its S-1 was filed
# 2026-10-26 and declared effective 2026-11-18. Convertible notes are
# carried separately from debt because the prospectus presents them
# as a distinct line that converts in connection with the offering;
# they are not silently folded into the debt total.
ANTHROPIC_SNAPSHOT = {
    "report_date": "2026-09-30",
    "form": "424B4",
    "filed": "2026-11-19",
    "accn": "0001628280-26-074944",
    "operating_lease_liability_usd": (0.274 + 2.536) * BN,
    "finance_lease_liability_usd": 1.674 * BN,
    "convertible_notes_payable_usd": 130.502 * BN,
    "ocf_9m_2026_usd": 6.569 * BN,
    "ocf_fy2025_usd": -2.637 * BN,
    "capex_9m_2026_usd": 0.925 * BN,
    "prepayments_leased_assets_9m_2026_usd": 1.955 * BN,
    "definition": (
        "Operating lease liabilities current $0.274bn + noncurrent "
        "$2.536bn; total finance lease liabilities $1.674bn; "
        "convertible notes payable $130.502bn (separate line); "
        "net cash provided by operating activities $6.569bn for the "
        "nine months ended 2026-09-30 (FY2025: used $2.637bn); "
        "purchases of property and equipment $0.925bn and "
        "prepayments for leased assets/equipment $1.955bn in the "
        "same nine months."
    ),
}

# Curated debt balances where the balance-sheet lines are tagged only
# under firm extension concepts that company-facts does not republish.
# Oracle tags "notes payable and other borrowings" current/noncurrent
# under extension members; the combined us-gaap total appears only in
# its 10-K. The November 2026 10-Q balance sheet is extracted here.
CURATED_DEBT = [
    {"firm": "oracle", "value_usd": (9.924 + 124.927) * BN,
     "report_date": "2026-11-30", "form": "10-Q", "filed": "2026-12-15",
     "accn": "0001193125-26-497485",
     "definition": ("Notes payable and other borrowings, current "
                    "$9.924bn + non-current $124.927bn, condensed "
                    "consolidated balance sheet.")},
]

# Curated finance-lease components where the filing discloses the
# figure but XBRL does not tag it, so the lease-liability series
# would otherwise skip the date entirely. Each record supplies only
# the missing finance component at its report date; the operating
# component at the same date comes from the tagged facts, and the
# point is flagged as curated in the bundle. A record is added only
# when the filing's own table states the figure explicitly — a dash
# in a disclosed table is a stated zero, not an absence.
# Broadcom FY2025 10-K (filed 2025-12-18): the debt note shows
# short-term finance lease liabilities "—" ($26m a year earlier) and
# long-term finance lease liabilities "—" ($13m a year earlier), so
# finance leases are $0 at 2025-11-02 while operating leases total
# $1,325m ($144m short-term + $1,181m long-term). Without this record
# the series' latest Broadcom point stays at 2024-11-03 ($1,389m).
CURATED_LEASES = [
    {"firm": "broadcom", "component": "finance",
     "value_usd": 0.0,
     "report_date": "2025-11-02", "form": "10-K", "filed": "2025-12-18",
     "accn": "0001730168-25-000121",
     "definition": ("Finance lease liabilities $0 at 2025-11-02: the "
                    "debt note shows short-term finance lease "
                    "liabilities '—' (2024: $26m) and long-term "
                    "finance lease liabilities '—' (2024: $13m). "
                    "Operating lease liabilities at the same date are "
                    "$1,325m ($144m short-term + $1,181m long-term), "
                    "tagged in XBRL; total lease liability $1,325m.")},
]
