"""Build the AI financing stack dataset and site bundle.

Inputs: SEC EDGAR company-facts (XBRL) for the seven firms with a
filing history, plus the curated footnote commitments in
``commitments.py`` (which is also where Anthropic, with no XBRL
history, enters). Outputs:

  data/ai_financing/panel.csv        firm-quarter panel (USD)
  data/ai_financing/commitments.csv  curated footnote records
  data/ai_financing/_meta.json       per-series provenance
  docs/data/ai_financing.json        site bundle

Run: python3 -m src.ai_financing.build_ai_financing [--facts-dir DIR]
With --facts-dir, company-facts JSON documents are read from
DIR/facts_<cik>.json instead of fetched (offline replay / tests).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.ai_financing.commitments import (
    ANTHROPIC_SNAPSHOT, COMMITMENTS, CURATED_DEBT, CURATED_LEASES)
from src.ai_financing.firms import ECB8, FED7, FIRMS, FIRM_BY_KEY
from src.ai_financing.sec_facts import (
    OCF_TAG,
    commenced_lease_payments_series,
    debt_series,
    fetch_company_facts,
    filing_url,
    lease_liability_series,
    load_company_facts,
    quarterly_flows,
    ttm_series,
)

REPO = Path(__file__).resolve().parents[2]
DATA_DIR = REPO / "data" / "ai_financing"
SITE_JSON = REPO / "docs" / "data" / "ai_financing.json"
SITE_META = REPO / "docs" / "data" / "ai_financing" / "_meta.json"
PANEL_START = "2019-01-01"
BN = 1_000_000_000

ECB_URL = ("https://www.ecb.europa.eu/press/financial-stability-publications/"
           "fsr/focus/2026/html/ecb.fsrbox202611_03~4fd1449eaa.en.html")
FED_URL = "https://www.federalreserve.gov/publications/files/financial-stability-report-20261113.pdf"


def firm_panel(firm: dict, facts: dict, curated_leases: list[dict] | None = None) -> list[dict]:
    """Quarterly rows for one firm: TTM flows + balance-sheet stocks."""
    ocf_ttm = ttm_series(quarterly_flows(facts, OCF_TAG))
    capex_ttm = ttm_series(quarterly_flows(facts, firm["capex_tag"]))
    debt = debt_series(facts)
    leases = lease_liability_series(facts, curated_leases)
    commenced = commenced_lease_payments_series(facts)
    dates = sorted(set(ocf_ttm) | set(capex_ttm) | set(debt) | set(leases))
    rows = []
    for date in dates:
        if date < PANEL_START:
            continue
        ocf = ocf_ttm.get(date, {}).get("value")
        capex = capex_ttm.get(date, {}).get("value")
        rows.append({
            "firm": firm["key"],
            "date": date,
            "ocf_ttm_usd": ocf,
            "capex_ttm_usd": capex,
            "fcf_ttm_usd": (ocf - capex) if ocf is not None and capex is not None else None,
            "capex_ocf": (capex / ocf) if ocf and capex is not None and ocf > 0 else None,
            "debt_usd": debt.get(date, {}).get("value"),
            "lease_liability_usd": leases.get(date, {}).get("value"),
            "commenced_lease_payments_undisc_usd": commenced.get(date, {}).get("value"),
        })
    return rows


def latest_value(series: dict[str, dict]) -> tuple[str, dict] | tuple[None, None]:
    if not series:
        return None, None
    date = max(series)
    return date, series[date]


def commitment_totals(vintage: str, firms: list[str]) -> dict:
    """Sum curated categories over a universe for one vintage.

    Only the three headline categories are summed. Subsequent-event
    and aggregate-spend records are carried in the bundle separately
    and never enter these totals (they would double-count).
    """
    cats = ["leases_not_yet_commenced", "purchase_take_or_pay", "guarantees_max"]
    totals = {c: 0.0 for c in cats}
    covered = {c: [] for c in cats}
    for rec in COMMITMENTS:
        if rec["vintage"] == vintage and rec["firm"] in firms \
                and rec["category"] in cats:
            totals[rec["category"]] += rec["value_usd"]
            covered[rec["category"]].append(rec["firm"])
    totals["off_balance_sheet_total_usd"] = sum(totals[c] for c in cats)
    totals["firms_covered"] = covered
    totals["firms_in_universe"] = firms
    return totals


def build(facts_by_firm: dict[str, dict], generated_at: str) -> dict:
    panel: list[dict] = []
    latest_stack: list[dict] = []
    for firm in FIRMS:
        key = firm["key"]
        if key == "anthropic":
            snap = ANTHROPIC_SNAPSHOT
            lease = snap["operating_lease_liability_usd"] \
                + snap["finance_lease_liability_usd"]
            latest_stack.append({
                "firm": key, "as_of": snap["report_date"],
                "debt_usd": None,
                "convertible_notes_usd": snap["convertible_notes_payable_usd"],
                "lease_liability_usd": lease,
                "lease_liability_as_of": snap["report_date"],
                "lease_liability_curated": False,
                "commenced_lease_payments_undisc_usd": None,
                "ocf_ttm_usd": None, "capex_ttm_usd": None,
                "fcf_ttm_usd": None, "capex_ocf": None,
                "ocf_note": ("Nine months ended 2026-09-30: operating "
                             "cash flow $6.569bn; purchases of property "
                             "and equipment $0.925bn. No TTM figure is "
                             "constructed from a partial year."),
                "accn": snap["accn"], "form": snap["form"],
                "filed": snap["filed"],
                "filing_url": filing_url(firm["cik"], snap["accn"]),
            })
            continue
        facts = facts_by_firm[key]
        curated = [r for r in CURATED_LEASES if r["firm"] == key]
        rows = firm_panel(firm, facts, curated)
        panel.extend(rows)
        ocf_ttm = ttm_series(quarterly_flows(facts, OCF_TAG))
        capex_ttm = ttm_series(quarterly_flows(facts, firm["capex_tag"]))
        debt = debt_series(facts)
        leases = lease_liability_series(facts, curated)
        commenced = commenced_lease_payments_series(facts)
        # Stack as-of: latest date with a debt observation; flows are
        # the latest TTM at or before that date (fiscal calendars
        # differ, so each firm's as-of is its own).
        as_of, debt_rec = latest_value(debt)
        for cur in CURATED_DEBT:
            if cur["firm"] == key and (as_of is None or cur["report_date"] > as_of):
                as_of = cur["report_date"]
                debt_rec = {"value": cur["value_usd"], "accn": cur["accn"],
                            "definition": "curated: " + cur["definition"]}
        flow_dates = [d for d in ocf_ttm if as_of and d <= as_of]
        flow_date = max(flow_dates) if flow_dates else None
        ocf = ocf_ttm.get(flow_date, {}).get("value") if flow_date else None
        capex = capex_ttm.get(flow_date, {}).get("value") if flow_date else None
        lease_dates = [d for d in leases if as_of and d <= as_of]
        lease_date = max(lease_dates) if lease_dates else None
        comm_dates = [d for d in commenced if as_of and d <= as_of]
        comm_date = max(comm_dates) if comm_dates else None
        latest_stack.append({
            "firm": key, "as_of": as_of,
            "debt_usd": debt_rec["value"] if debt_rec else None,
            "debt_definition": debt_rec.get("definition") if debt_rec else None,
            "convertible_notes_usd": None,
            "lease_liability_usd": leases[lease_date]["value"] if lease_date else None,
            "lease_liability_as_of": lease_date,
            "lease_liability_curated": bool(
                lease_date and leases[lease_date].get("curated_finance")),
            "commenced_lease_payments_undisc_usd":
                commenced[comm_date]["value"] if comm_date else None,
            "ocf_ttm_usd": ocf, "capex_ttm_usd": capex,
            "fcf_ttm_usd": (ocf - capex) if ocf is not None and capex is not None else None,
            "capex_ocf": (capex / ocf) if ocf and capex is not None and ocf > 0 else None,
            "flow_as_of": flow_date,
            "accn": debt_rec["accn"] if debt_rec else None,
            "filing_url": filing_url(firm["cik"], debt_rec["accn"]) if debt_rec else None,
        })

    # Attach curated commitments + ratios to the stack rows.
    for row in latest_stack:
        recs = [r for r in COMMITMENTS
                if r["firm"] == row["firm"] and r["vintage"] == "latest"]
        by_cat = {r["category"]: r for r in recs}
        off_bs = sum(by_cat[c]["value_usd"] for c in
                     ("leases_not_yet_commenced", "purchase_take_or_pay",
                      "guarantees_max") if c in by_cat)
        row["commitments"] = [
            {**r, "filing_url": filing_url(FIRM_BY_KEY[r["firm"]]["cik"], r["accn"])}
            for r in recs]
        row["off_balance_sheet_usd"] = off_bs
        on_bs = (row["debt_usd"] or 0) + (row["lease_liability_usd"] or 0)
        row["on_balance_sheet_debt_lease_usd"] = on_bs if on_bs else None
        row["on_bs_share"] = (on_bs / (on_bs + off_bs)
                              if row["debt_usd"] is not None and on_bs and off_bs
                              else None)
        row["off_bs_ocf"] = (off_bs / row["ocf_ttm_usd"]
                             if row["ocf_ttm_usd"] and row["ocf_ttm_usd"] > 0 else None)

    aggregates = {
        "latest_fed7": commitment_totals("latest", FED7),
        "latest_ecb8": commitment_totals("latest", ECB8),
        "vintage_2026q2_fed7": commitment_totals("2026q2", FED7),
    }
    # On-balance-sheet aggregates over the same universes (latest stack).
    for name, firms in (("latest_fed7", FED7), ("latest_ecb8", ECB8)):
        rows = [r for r in latest_stack if r["firm"] in firms]
        aggregates[name]["debt_usd"] = sum(r["debt_usd"] or 0 for r in rows)
        aggregates[name]["lease_liability_usd"] = sum(
            r["lease_liability_usd"] or 0 for r in rows)
        aggregates[name]["ocf_ttm_usd"] = sum(r["ocf_ttm_usd"] or 0 for r in rows)
        aggregates[name]["capex_ttm_usd"] = sum(
            r["capex_ttm_usd"] or 0 for r in rows)

    q2 = aggregates["vintage_2026q2_fed7"]
    cross_checks = [
        {
            "source": "Federal Reserve, Financial Stability Report, November 2026, Box 2.2",
            "url": FED_URL,
            "claim": ("Seven firms: leases not yet commenced more than "
                      "$1 trillion; take-or-pay contracts and residual "
                      "value guarantees more than $2 trillion, "
                      "undiscounted and not directly comparable with "
                      "on-balance-sheet debt (through 2026Q2)."),
            "rebuild_leases_not_yet_commenced_usd": q2["leases_not_yet_commenced"],
            "rebuild_purchase_plus_guarantees_usd":
                q2["purchase_take_or_pay"] + q2["guarantees_max"],
            "verdict": ("Rebuild from the filing nearest 2026-06-30 per "
                        "firm clears both published thresholds; exact "
                        "equality is not expected because the Fed does "
                        "not publish its firm-level split or precise "
                        "inclusion rules."),
        },
        {
            "source": "ECB, Financial Stability Review, November 2026, box on AI debt financing",
            "url": ECB_URL,
            "claim": ("Eight firms (fed7 plus Anthropic): total "
                      "off-balance-sheet commitments more than $4 "
                      "trillion as of 2026Q2, well in excess of "
                      "on-balance-sheet liabilities."),
            "rebuild_fed7_off_balance_sheet_usd": q2["off_balance_sheet_total_usd"],
            "anthropic_note": ("Anthropic had no public filing at "
                               "2026Q2; its S-1 (filed 2026-10-26) and "
                               "final prospectus disclose purchase "
                               "commitments of $313.8bn and leases not "
                               "yet commenced of approximately $451.2bn, "
                               "both as of 2026-09-30, and aggregate "
                               "committed spend of approximately $900.9bn "
                               "including subsequent agreements. "
                               "Adding the subsequent-events aggregate "
                               "to the fed7 rebuild exceeds $4 "
                               "trillion; adding only the as-of "
                               "purchase commitments and leases not yet "
                               "commenced ($3,972.1bn in total) does not. "
                               "The ECB's extraction rules are not "
                               "published at firm level, so this is a "
                               "consistency check, not a replication."),
        },
    ]

    bundle = {
        "generated_at": generated_at,
        "title": "AI financing stack",
        "universes": {"fed7": FED7, "ecb8": ECB8},
        "firms": FIRMS,
        "panel": panel,
        "latest_stack": latest_stack,
        "commitments": [
            {**r, "filing_url": filing_url(FIRM_BY_KEY[r["firm"]]["cik"], r["accn"])}
            for r in COMMITMENTS],
        "aggregates": aggregates,
        "cross_checks": cross_checks,
        "anthropic_snapshot": ANTHROPIC_SNAPSHOT,
        "provenance": provenance(),
    }
    return bundle


def provenance() -> list[dict]:
    """Per-series provenance: source, series ID, definition, frequency."""
    rows = [
        {"series": "ocf_ttm_usd", "source": "SEC EDGAR company-facts (XBRL)",
         "source_url": "https://data.sec.gov/api/xbrl/companyfacts/",
         "series_id": "us-gaap:NetCashProvidedByUsedInOperatingActivities",
         "definition": "Net cash provided by operating activities, trailing twelve months (sum of four observed quarters recovered from cumulative reports).",
         "frequency": "Quarterly (fiscal calendars differ by firm)"},
        {"series": "capex_ttm_usd", "source": "SEC EDGAR company-facts (XBRL)",
         "source_url": "https://data.sec.gov/api/xbrl/companyfacts/",
         "series_id": "us-gaap:PaymentsToAcquirePropertyPlantAndEquipment (Alphabet, Meta, Microsoft, Oracle, Broadcom); us-gaap:PaymentsToAcquireProductiveAssets (Amazon, Nvidia)",
         "definition": "Cash capital expenditure, trailing twelve months. Productive-asset purchases include capitalised software and other productive assets and are labelled as such.",
         "frequency": "Quarterly (fiscal calendars differ by firm)"},
        {"series": "debt_usd", "source": "SEC EDGAR company-facts (XBRL)",
         "source_url": "https://data.sec.gov/api/xbrl/companyfacts/",
         "series_id": "us-gaap:LongTermDebtNoncurrent + LongTermDebtCurrent; Oracle: DebtLongtermAndShorttermCombinedAmount",
         "definition": "Debt balance at period end. Commercial paper / short-term borrowings excluded (inconsistent tagging); Anthropic convertible notes shown separately, not in debt.",
         "frequency": "Quarterly where tagged"},
        {"series": "lease_liability_usd", "source": "SEC EDGAR company-facts (XBRL)",
         "source_url": "https://data.sec.gov/api/xbrl/companyfacts/",
         "series_id": "us-gaap:OperatingLeaseLiability + FinanceLeaseLiability (or current+noncurrent splits)",
         "definition": "Discounted operating + finance lease liabilities recognised on the balance sheet (commenced leases only). One finance component is curated from filing text because XBRL does not tag it: Broadcom finance leases $0 at 2025-11-02 (FY2025 10-K debt note, accession 0001730168-25-000121); that point is flagged lease_liability_curated in the bundle.",
         "frequency": "Quarterly where tagged; annual for firms tagging finance leases annually"},
        {"series": "commenced_lease_payments_undisc_usd",
         "source": "SEC EDGAR company-facts (XBRL)",
         "source_url": "https://data.sec.gov/api/xbrl/companyfacts/",
         "series_id": "us-gaap:LesseeOperatingLeaseLiabilityPaymentsDue + FinanceLeaseLiabilityPaymentsDue",
         "definition": "Undiscounted future payments on commenced leases. Undiscounted: not comparable with debt or with the discounted lease liability without the caveat.",
         "frequency": "Quarterly where tagged"},
        {"series": "leases_not_yet_commenced / purchase_take_or_pay / guarantees_max",
         "source": "SEC filing footnotes (10-K / 10-Q / 424B4), curated extraction",
         "source_url": "https://www.sec.gov/edgar/search/",
         "series_id": "Filing accession number per record (see commitments table)",
         "definition": "Undiscounted nominal commitments as disclosed: signed leases not yet commenced; unconditional/non-cancelable purchase and take-or-pay commitments; maximum guarantee/backstop exposure. Firm labels differ; each record carries its definition.",
         "frequency": "Per filing; latest and 2026Q2 vintages carried"},
    ]
    return rows


def sanitize(obj):
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        return None
    if isinstance(obj, dict):
        return {k: sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize(v) for v in obj]
    return obj


def write_outputs(bundle: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SITE_JSON.parent.mkdir(parents=True, exist_ok=True)
    panel = pl.DataFrame(bundle["panel"]).sort(["firm", "date"])
    panel.write_csv(DATA_DIR / "panel.csv")
    commitments = pl.DataFrame([
        {k: r[k] for k in ("firm", "vintage", "category", "value_usd",
                           "report_date", "form", "filed", "accn",
                           "definition", "filing_url")}
        for r in bundle["commitments"]])
    commitments.write_csv(DATA_DIR / "commitments.csv")
    meta = {
        "generated_at": bundle["generated_at"],
        "universes": bundle["universes"],
        "provenance": bundle["provenance"],
        "aggregates": bundle["aggregates"],
        "cross_checks": bundle["cross_checks"],
        "latest_stack_as_of": {r["firm"]: r["as_of"]
                               for r in bundle["latest_stack"]},
    }
    (DATA_DIR / "_meta.json").write_text(
        json.dumps(sanitize(meta), indent=1, allow_nan=False) + "\n")
    # Publish the same file under the site tree, so the methodology's
    # provenance reference resolves on the live site.
    SITE_META.parent.mkdir(parents=True, exist_ok=True)
    SITE_META.write_text(
        json.dumps(sanitize(meta), indent=1, allow_nan=False) + "\n")
    SITE_JSON.write_text(
        json.dumps(sanitize(bundle), allow_nan=False) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--facts-dir", type=Path, default=None,
                    help="read facts_<cik>.json from this directory "
                         "instead of fetching from EDGAR")
    args = ap.parse_args()
    facts_by_firm = {}
    for firm in FIRMS:
        if firm["key"] == "anthropic":
            continue
        if args.facts_dir:
            facts_by_firm[firm["key"]] = load_company_facts(
                args.facts_dir / f"facts_{firm['cik']}.json")
        else:
            facts_by_firm[firm["key"]] = fetch_company_facts(firm["cik"])
    generated_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    bundle = build(facts_by_firm, generated_at)
    write_outputs(bundle)
    agg = bundle["aggregates"]
    for name in ("latest_fed7", "latest_ecb8", "vintage_2026q2_fed7"):
        a = agg[name]
        print(f"{name}: not-yet-commenced ${a['leases_not_yet_commenced']/BN:,.1f}bn, "
              f"purchase/take-or-pay ${a['purchase_take_or_pay']/BN:,.1f}bn, "
              f"guarantees ${a['guarantees_max']/BN:,.1f}bn, "
              f"off-BS total ${a['off_balance_sheet_total_usd']/BN:,.1f}bn")
    print(f"panel rows: {len(bundle['panel'])}; wrote {SITE_JSON}")


if __name__ == "__main__":
    main()
