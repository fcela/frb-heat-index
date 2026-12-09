"""SEC EDGAR company-facts extraction for the AI financing stack.

Primary source: the SEC's company-facts API
(https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json), which
republishes the XBRL facts firms tag in their 10-K/10-Q filings. Every
value kept here carries the accession number of the filing it came
from, so any point on any chart can be traced to a filing.

Two shapes of fact are handled:

- Instant (balance-sheet) facts: one value at a period-end date. When
  several filings report the same date (comparatives, amendments), the
  most recently filed value wins; that is the firm's own latest
  statement of that date.
- Duration (cash-flow) facts: firms report year-to-date cumulative
  flows. Quarterly flows are recovered by differencing cumulative
  values inside each fiscal year, and the panel carries trailing
  twelve-month (TTM) sums of four consecutive quarters. A TTM value
  exists only when all four quarters are observed — no interpolation,
  no annualising of a partial year.

What XBRL does not carry: leases not yet commenced, take-or-pay /
purchase commitments, and guarantee caps are disclosed in filing
footnotes as text and tables, with firm-specific extension tags that
the company-facts API does not republish. Those live in
``commitments.py`` as curated extractions, each tied to an accession
number. Nothing in this module estimates them.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import requests

FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
# SEC fair-access policy asks for a declared user agent with contact.
# Notes on EDGAR's request filtering (verified 2026-10-16, see
# src/revenue/download.py; re-verified against the Dec 2026 failure):
# - www.sec.gov's WAF rejects User-Agents without an "@" contact token.
# - data.sec.gov's WAF rejects User-Agents containing URLs.
# The previous agent named a GitHub URL as its contact and carried no
# "@" token, so data.sec.gov answered every company-facts request with
# 403 ("Your Request Originates from an Undeclared Automated Tool") and
# the weekly refresh failed on its first fetch. example.com is a
# reserved documentation domain (RFC 2606): the address is a
# placeholder, not a real contact.
USER_AGENT = ("frb-heat-index/1.0 (ai financing stack research; "
              "contact frb-heat-index@example.com)")
PERIODIC_FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A"}

OCF_TAG = "NetCashProvidedByUsedInOperatingActivities"
DEBT_NONCURRENT = "LongTermDebtNoncurrent"
DEBT_CURRENT = "LongTermDebtCurrent"
DEBT_TOTAL_TAGS = ["LongTermDebt", "DebtLongtermAndShorttermCombinedAmount"]
OP_LEASE_TOTAL = "OperatingLeaseLiability"
OP_LEASE_CURRENT = "OperatingLeaseLiabilityCurrent"
OP_LEASE_NONCURRENT = "OperatingLeaseLiabilityNoncurrent"
FIN_LEASE_TOTAL = "FinanceLeaseLiability"
FIN_LEASE_CURRENT = "FinanceLeaseLiabilityCurrent"
FIN_LEASE_NONCURRENT = "FinanceLeaseLiabilityNoncurrent"
OP_LEASE_PAYMENTS_DUE = "LesseeOperatingLeaseLiabilityPaymentsDue"
FIN_LEASE_PAYMENTS_DUE = "FinanceLeaseLiabilityPaymentsDue"


def fetch_company_facts(cik: str, session: requests.Session | None = None) -> dict:
    """Fetch one firm's company-facts document from EDGAR."""
    s = session or requests.Session()
    r = s.get(FACTS_URL.format(cik=cik),
              headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"},
              timeout=60)
    try:
        r.raise_for_status()
    except requests.HTTPError as e:
        # EDGAR answers 403 both for throttling and for a User-Agent its
        # WAF rejects (no "@" contact token, or a URL in the agent). Say
        # so, so a failed weekly refresh names its cause instead of
        # surfacing a bare status line.
        raise RuntimeError(
            f"GET {FACTS_URL.format(cik=cik)} -> HTTP {r.status_code}: "
            "EDGAR rejects User-Agents without an '@' contact token or "
            "containing a URL; see USER_AGENT in sec_facts.py"
        ) from e
    return r.json()


def load_company_facts(path: Path) -> dict:
    return json.loads(Path(path).read_text())


def _usd_rows(facts: dict, tag: str) -> list[dict]:
    gaap = facts.get("facts", {}).get("us-gaap", {})
    if tag not in gaap:
        return []
    return [r for r in gaap[tag].get("units", {}).get("USD", [])
            if r.get("form") in PERIODIC_FORMS]


def instant_series(facts: dict, tag: str) -> dict[str, dict]:
    """{period_end: {value, accn, form, filed}} for a balance-sheet tag.

    Duplicate period ends resolve to the most recently filed report.
    """
    out: dict[str, dict] = {}
    for r in _usd_rows(facts, tag):
        if "start" in r:  # duration fact, not an instant
            continue
        cur = out.get(r["end"])
        if cur is None or r["filed"] >= cur["filed"]:
            out[r["end"]] = {"value": float(r["val"]), "accn": r["accn"],
                             "form": r["form"], "filed": r["filed"]}
    return out


def _sum_at(series_list: list[dict[str, dict]], date: str) -> dict | None:
    """Sum component series at one date; None unless every part exists."""
    total, accns = 0.0, []
    for s in series_list:
        if date not in s:
            return None
        total += s[date]["value"]
        accns.append(s[date]["accn"])
    return {"value": total, "accn": accns[-1], "accns": accns}


def debt_series(facts: dict) -> dict[str, dict]:
    """Total debt balance: current + noncurrent long-term debt.

    Falls back to a tagged combined total where a firm does not split
    current/noncurrent in XBRL (Oracle tags the combined amount).
    Commercial paper and other short-term borrowings are not added:
    tagging is inconsistent across the universe, and the methodology
    page states the exclusion rather than splicing definitions.
    """
    noncur = instant_series(facts, DEBT_NONCURRENT)
    cur = instant_series(facts, DEBT_CURRENT)
    out: dict[str, dict] = {}
    for date in sorted(set(noncur) & set(cur)):
        summed = _sum_at([noncur, cur], date)
        if summed:
            summed["definition"] = "LongTermDebtNoncurrent+LongTermDebtCurrent"
            out[date] = summed
    for tag in DEBT_TOTAL_TAGS:
        for date, rec in instant_series(facts, tag).items():
            if date not in out:
                rec = dict(rec)
                rec["definition"] = tag
                out[date] = rec
    return out


def _lease_total(facts: dict, total_tag: str, cur_tag: str,
                 noncur_tag: str) -> dict[str, dict]:
    total = instant_series(facts, total_tag)
    cur = instant_series(facts, cur_tag)
    noncur = instant_series(facts, noncur_tag)
    out = dict(total)
    for date in sorted(set(cur) & set(noncur)):
        if date not in out:
            summed = _sum_at([cur, noncur], date)
            if summed:
                out[date] = summed
    return out


def lease_liability_series(facts: dict, curated_finance: list[dict] | None = None) -> dict[str, dict]:
    """Operating + finance lease liabilities (discounted, on balance sheet).

    A date is included only when the operating total is observed and
    either the finance total is observed at the same date or the firm
    has never tagged a finance-lease liability (Nvidia). Firms that
    tag finance leases only annually (Meta) therefore contribute
    annual points, not interpolated quarters.

    ``curated_finance`` supplies the finance component at dates where
    the filing discloses it but XBRL does not tag it (see
    ``CURATED_LEASES`` in commitments.py): each record is
    ``{"report_date", "value_usd", "accn", ...}`` and the resulting
    point is flagged ``"curated_finance": True`` so the bundle and
    the page can say the finance leg came from the filing text, not
    from a tagged fact. A curated record never invents a component:
    it is used only where the filing's own table states the figure.
    """
    op = _lease_total(facts, OP_LEASE_TOTAL, OP_LEASE_CURRENT, OP_LEASE_NONCURRENT)
    fin = _lease_total(facts, FIN_LEASE_TOTAL, FIN_LEASE_CURRENT, FIN_LEASE_NONCURRENT)
    curated = {r["report_date"]: r for r in (curated_finance or [])}
    out: dict[str, dict] = {}
    for date, rec in op.items():
        if date in fin:
            out[date] = {"value": rec["value"] + fin[date]["value"],
                         "accn": rec["accn"],
                         "operating": rec["value"], "finance": fin[date]["value"]}
        elif date in curated:
            cur = curated[date]
            out[date] = {"value": rec["value"] + cur["value_usd"],
                         "accn": rec["accn"],
                         "operating": rec["value"], "finance": cur["value_usd"],
                         "curated_finance": True,
                         "curated_finance_accn": cur["accn"]}
        elif not fin:
            out[date] = {"value": rec["value"], "accn": rec["accn"],
                         "operating": rec["value"], "finance": 0.0}
    return out


def commenced_lease_payments_series(facts: dict) -> dict[str, dict]:
    """Undiscounted future payments on commenced leases (op + finance).

    This is the undiscounted counterpart of the lease liability: the
    same commenced leases before discounting. It is labelled
    undiscounted wherever shown and never added to debt.
    """
    op = instant_series(facts, OP_LEASE_PAYMENTS_DUE)
    fin = instant_series(facts, FIN_LEASE_PAYMENTS_DUE)
    out: dict[str, dict] = {}
    for date, rec in op.items():
        if date in fin:
            out[date] = {"value": rec["value"] + fin[date]["value"],
                         "accn": rec["accn"]}
        elif not fin:
            out[date] = {"value": rec["value"], "accn": rec["accn"]}
    return out


def quarterly_flows(facts: dict, tag: str) -> dict[str, dict]:
    """{quarter_end: {value, accn}} recovered from cumulative reports.

    Firms report 3-, 6-, 9- and 12-month cumulative flows from the
    fiscal-year start. Grouping by start date and differencing
    successive ends inside the group yields each quarter, including
    Q4 as full-year minus nine months. Directly reported single
    quarters (start three months before end) fall out of the same
    differencing when they share a start with a longer cumulative, and
    are taken as-is when they stand alone.
    """
    rows = [r for r in _usd_rows(facts, tag) if "start" in r]
    # Latest filing wins for an identical (start, end) span.
    spans: dict[tuple[str, str], dict] = {}
    for r in rows:
        key = (r["start"], r["end"])
        if key not in spans or r["filed"] >= spans[key]["filed"]:
            spans[key] = r
    by_start: dict[str, list[dict]] = {}
    for (start, _end), r in spans.items():
        by_start.setdefault(start, []).append(r)
    out: dict[str, dict] = {}
    for start, group in by_start.items():
        group.sort(key=lambda r: r["end"])
        prev_end, prev_val = None, 0.0
        for r in group:
            span_days = (dt.date.fromisoformat(r["end"])
                         - dt.date.fromisoformat(start)).days
            if prev_end is None and span_days > 120:
                # First observed cumulative already covers >1 quarter
                # (e.g. a 10-K with no earlier 10-Q in the record):
                # the quarter cannot be isolated; skip it.
                prev_end, prev_val = r["end"], float(r["val"])
                continue
            q_days = (dt.date.fromisoformat(r["end"])
                      - dt.date.fromisoformat(prev_end or start)).days
            if 60 <= q_days <= 120:
                out[r["end"]] = {"value": float(r["val"]) - prev_val,
                                 "accn": r["accn"]}
            prev_end, prev_val = r["end"], float(r["val"])
    return out


def ttm_series(quarters: dict[str, dict]) -> dict[str, dict]:
    """Trailing-twelve-month sums; only where 4 consecutive quarters exist.

    Consecutive means each quarter end is 60-120 days after the
    previous one, which accommodates 52/53-week fiscal calendars
    without bridging a missing quarter.
    """
    dates = sorted(quarters)
    out: dict[str, dict] = {}
    for i in range(3, len(dates)):
        window = dates[i - 3:i + 1]
        gaps = [(dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days
                for a, b in zip(window, window[1:])]
        if all(60 <= g <= 120 for g in gaps):
            out[window[-1]] = {
                "value": sum(quarters[d]["value"] for d in window),
                "accn": quarters[window[-1]]["accn"],
                "quarters": window,
            }
    return out


def filing_url(cik: str, accn: str) -> str:
    """EDGAR filing-index URL for an accession number."""
    return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{accn.replace('-', '')}/{accn}-index.htm")
