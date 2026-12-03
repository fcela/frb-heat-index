"""Broader private-credit stress from BDC schedules of investments (EDGAR).

Source: SEC EDGAR Form 10-Q / 10-K filings of the eight largest listed
business development companies (BDCs) by investments at fair value —
ARCC, OBDC, BXSL, FSK, GBDC, PSEC, MAIN, HTGC. At 2026-09-30 these eight
held about 72% of the investments at fair value of the 27 listed BDCs
tracked for coverage (see docs/pulse/methodology.md). Non-traded BDCs and
private debt funds are outside the covered universe; the series is a
covered-universe measure, never a market total.

Construction (per BDC, per quarter-end schedule of investments): holdings
are read from the inline-XBRL facts tagged on the
us-gaap:InvestmentIdentifierAxis dimension — principal
(InvestmentOwnedBalancePrincipalAmount), fair value
(InvestmentOwnedAtFairValue), cost, cash interest rate and PIK interest
rate (InvestmentInterestRatePaidInKind). Non-accrual status comes from
the schedule footnote ("loan/investment/debt ... on non-accrual status")
linked to holding facts through ix:relationship elements. A holding's
mark is fair value / principal.

Stress categories, applied in this precedence order so no loan is counted
twice (principal-weighted; denominator = total principal of
principal-bearing holdings, i.e. total loan balances in the covered
universe):

  1. non-accrual — footnote-flagged holdings;
  2. distressed PIK — PIK interest rate above zero, mark below 0.90, and
     seasoned at least one year (the same holding identifier present in
     the filing four quarters earlier);
  3. other deeply discounted — mark below 0.80, not already counted.

Two further categories in the broader definition this measure follows —
maturity extensions of more than two years marked below 0.95, and loans
foreclosed upon and converted from debt into equity — are NOT measured:
maturity dates are not XBRL-tagged in these schedules (they appear only
as untagged schedule text, in filer-specific layouts), and
debt-to-equity conversions are not systematically disclosed as tagged
facts or footnotes. The published series is therefore a lower bound
relative to the five-category definition, and says so wherever it is
described. No proxy is substituted for either category.

Validation: for each filer-quarter, the summed fair value of parsed
holdings must lie within [0.90, 1.15] of the filer's tagged total
investments at fair value; a filer-quarter outside that band raises
rather than publishing a silently wrong parse (schedule subtotal rows
are tagged on the same axis and are filtered by the rules in
_is_holding). The weekly pulse build fetches only the latest common
quarter (plus the filing four quarters earlier, for PIK seasoning) and
merges incrementally; the committed history was seeded by
fetch_bdc_stress_history().

Frequency: quarterly (dated quarter-start, per page convention; schedules
are as of quarter-end). Unit: percent of covered loan principal.
SEC fair access: identifying User-Agent, requests paced.
"""

import datetime as dt
import json
import re
import subprocess
import time

import polars as pl

UA = "frb-heat-index research bot (financial-vulnerability-monitor; contact: research@example.com)"

# (ticker, CIK, name) — eight largest listed BDCs by investments at fair
# value at 2026-09-30 (SEC EDGAR company-concept data).
UNIVERSE = [
    ("ARCC", 1287750, "Ares Capital Corp"),
    ("OBDC", 1655888, "Blue Owl Capital Corp"),
    ("BXSL", 1736035, "Blackstone Secured Lending Fund"),
    ("FSK", 1422183, "FS KKR Capital Corp"),
    ("GBDC", 1476765, "Golub Capital BDC, Inc."),
    ("PSEC", 1287032, "Prospect Capital Corp"),
    ("MAIN", 1396440, "Main Street Capital Corp"),
    ("HTGC", 1280784, "Hercules Capital, Inc."),
]

_FACTS = {
    "InvestmentOwnedBalancePrincipalAmount": "principal",
    "InvestmentOwnedAtFairValue": "fair_value",
    "InvestmentOwnedAtCost": "cost",
    "InvestmentInterestRate": "cash_rate",
    "InvestmentInterestRatePaidInKind": "pik_rate",
}

_AFFILIATION = {
    "affiliated issuer", "non-affiliated issuer", "nonaffiliated issuer",
    "control issuer", "unaffiliated issuer", "affiliated", "non-affiliated",
    "non-control/affiliate issuer",
}


def _get(url: str, timeout: int = 180) -> bytes:
    r = subprocess.run(
        ["curl", "-s", "-m", str(timeout), "-A", UA, url], capture_output=True
    )
    if r.returncode != 0 or len(r.stdout) < 100:
        raise RuntimeError(f"EDGAR fetch failed for {url}: curl rc={r.returncode}")
    return r.stdout


def _is_holding(identifier: str, affiliation_grammar: bool) -> bool:
    """Filter schedule subtotal rows tagged on the identifier axis.

    Grammars observed across the covered filers: "Issuer | Instrument",
    "Issuer | Instrument | Affiliation", "Issuer | Industry | Instrument",
    and (BXSL) "Issuer | Affiliation" for every holding. Subtotals appear
    as bare issuer names, "Issuer | Affiliation" (where that is not the
    holding grammar), "Issuer | Issuer", ", Total Issuer" rows (HTGC
    comma grammar), and decimal-suffix duplicates of a base holding
    (MAIN "Secured Debt 1.1" restating "Secured Debt 1").
    """
    parts = [p.strip() for p in identifier.split("|")]
    if identifier.startswith("Total ") or re.search(r"\(\d+\.\d+%\)$", identifier):
        return False  # grand-total / category-total rows (MAIN, HTGC)
    if len(parts) == 1:
        # Comma grammars (pre-2026 filings) and bare issuer names.
        # Issuer subtotals in this grammar are removed by the prefix
        # filter in parse_schedule; ", Total " rows (HTGC) go here.
        if ", Total " in identifier or " and Total " in identifier:
            return False
        return True
    if parts[0] == parts[1]:
        return False
    # Duplicated-issuer rows ("X, X" in comma grammar) are joint-venture
    # interests presented alongside their look-through loan schedules
    # (FSK); the underlying loans are tagged separately.
    comma_parts = identifier.split(", ")
    half = len(comma_parts) // 2
    if half and len(comma_parts) % 2 == 0 and comma_parts[:half] == comma_parts[half:]:
        return False
    if re.search(r"\s\d+\.\d+$", parts[1]):
        return False
    if len(parts) == 2 and parts[1].lower() in _AFFILIATION:
        return affiliation_grammar
    return True


def _match_key(identifier: str) -> str:
    """Identifier normalized across the comma/pipe grammar change.

    Filings before 2026 separate identifier fields with commas, later
    filings with pipes; the PIK-seasoning test matches a holding to
    itself four quarters earlier on this normalized form.
    """
    key = re.sub(
        r"\s+", " ", identifier.replace(" | ", ", ").replace("|", ", ")
    ).strip()
    if key.startswith("Debt Investments,"):
        # HTGC identifiers embed maturity and rate, which change as
        # loans are amended; match on category, industry, issuer.
        key = ", ".join(key.split(", ")[:3])
    key = re.sub(
        r", (Non-?Affiliated|Affiliated|Control|Unaffiliated)( Issuer)?$",
        "", key, flags=re.I,
    )
    return re.sub(r" \d+$", "", key)


def parse_schedule(html: str, instant: str) -> tuple[list[dict], float]:
    """Parse one filing's schedule at `instant` (YYYY-MM-DD quarter-end).

    Returns (holdings, tagged_total_fair_value). Each holding is a dict
    with identifier, principal, fair_value, cost, cash_rate, pik_rate
    (missing facts absent) and nonaccrual (bool).
    """
    ctx = {}
    for m in re.finditer(r'<xbrli:context id="([^"]+)">(.*?)</xbrli:context>', html, re.S):
        body = m.group(2)
        inst = re.search(r"<xbrli:instant>([^<]+)</xbrli:instant>", body)
        ident = re.search(r'InvestmentIdentifierAxis"><[^>]+>([^<]+)</', body)
        ctx[m.group(1)] = (
            inst.group(1) if inst else None,
            ident.group(1).replace("&amp;", "&") if ident else None,
        )

    facts = []
    for m in re.finditer(
        r"<ix:non(?:Fraction|Numeric)\b([^>]*)>(.*?)</ix:non(?:Fraction|Numeric)>",
        html, re.S,
    ):
        attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(1)))
        text = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        facts.append((attrs, text))

    def value(attrs, text):
        try:
            v = float(text.replace(",", "").replace("(", "-").replace(")", ""))
        except ValueError:
            return None
        v *= 10 ** int(attrs.get("scale", 0))
        return -v if attrs.get("sign") == "-" else v

    footnotes = {
        m.group(1): re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(2))).strip()
        for m in re.finditer(r'<ix:footnote id="([^"]+)"[^>]*>(.*?)</ix:footnote>', html, re.S)
    }
    fact_by_id = {a["id"]: a for a, _ in facts if "id" in a}
    nonaccrual_ctx = set()
    for from_refs, to_refs in re.findall(
        r'<ix:relationship[^>]*fromRefs="([^"]*)"[^>]*toRefs="([^"]*)"', html
    ):
        note = footnotes.get(to_refs, "").lower()
        # Schedule marker footnotes read "... on non-accrual status ...".
        # Passing mentions (e.g. a PIK-list footnote that "excludes those
        # on non-accrual") are linked to hundreds of facts and must not
        # flag them.
        if not re.search(r"on non-?accrual status", note):
            continue
        if "excludes those on non-accrual" in note or "excluding" in note:
            continue
        for fid in from_refs.split():
            a = fact_by_id.get(fid)
            if a is not None and ctx.get(a.get("contextRef"), (None,))[0] == instant:
                nonaccrual_ctx.add(a["contextRef"])

    # BXSL grammar: every holding identifier is "Issuer | Affiliation".
    identifiers = {
        ident for inst, ident in ctx.values() if inst == instant and ident
    }
    two_part_affiliation = sum(
        1 for i in identifiers
        if len(i.split("|")) == 2
        and i.split("|")[1].strip().lower() in _AFFILIATION
    )
    affiliation_grammar = (
        len(identifiers) > 0 and two_part_affiliation > 0.5 * len(identifiers)
    )

    holdings: dict[str, dict] = {}
    tagged_total_fv = 0.0
    for attrs, text in facts:
        inst, ident = ctx.get(attrs.get("contextRef"), (None, None))
        if inst != instant:
            continue
        concept = attrs.get("name", "").split(":")[-1]
        if ident is None:
            if concept == "InvestmentOwnedAtFairValue":
                v = value(attrs, text)
                if v is not None:
                    tagged_total_fv = max(tagged_total_fv, v)
            continue
        if concept not in _FACTS or not _is_holding(ident, affiliation_grammar):
            continue
        h = holdings.setdefault(
            ident,
            {"identifier": ident, "match_key": _match_key(ident),
             "nonaccrual": False},
        )
        v = value(attrs, text)
        if v is not None:
            h[_FACTS[concept]] = v
        if attrs.get("contextRef") in nonaccrual_ctx:
            h["nonaccrual"] = True
    # Issuer subtotal rows: an identifier that is a strict prefix of
    # another holding's identifier (followed by a field separator) is
    # the subtotal of that issuer's holdings, in both grammars.
    # Fair-value-only rows (no principal, no cost) are duplicate
    # presentations of holdings tagged elsewhere with full facts (FSK
    # tags each holding under two identifier forms, one FV-only).
    holdings = {
        k: h for k, h in holdings.items()
        if "principal" in h or "cost" in h
    }
    identifiers = sorted(holdings)
    kept = []
    for ident in identifiers:
        if any(
            other != ident
            and (other.startswith(ident + ", ") or other.startswith(ident + " | "))
            for other in identifiers
        ):
            continue
        kept.append(holdings[ident])
    return kept, tagged_total_fv


def classify(holdings: list[dict], seasoned: set[str]) -> dict:
    """Principal-weighted stress categories for one filer-quarter.

    Precedence: non-accrual, then distressed PIK, then other below-0.80.
    Denominator: total principal of principal-bearing holdings.
    """
    loans = [h for h in holdings if h.get("principal", 0) > 0 and "fair_value" in h]
    out = {
        "loan_principal": sum(h["principal"] for h in loans),
        "nonaccrual": 0.0,
        "distressed_pik": 0.0,
        "below80_other": 0.0,
        "n_loans": len(loans),
    }
    for h in loans:
        mark = h["fair_value"] / h["principal"]
        if h.get("nonaccrual"):
            out["nonaccrual"] += h["principal"]
        elif h.get("pik_rate", 0) > 0 and mark < 0.90 and h["match_key"] in seasoned:
            out["distressed_pik"] += h["principal"]
        elif mark < 0.80:
            out["below80_other"] += h["principal"]
    out["stress_principal"] = (
        out["nonaccrual"] + out["distressed_pik"] + out["below80_other"]
    )
    return out


def _filings(cik: int) -> list[tuple[str, str, str]]:
    """(report_date, accession_nodash, primary_document) for 10-Q/10-K."""
    sub = json.loads(_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json"))
    recent = sub["filings"]["recent"]
    out = []
    for i, form in enumerate(recent["form"]):
        # Amendments included: at least one covered filing (OBDC
        # 2023Q3) carries inline XBRL only in its 10-Q/A. Recent-first
        # order means the amendment wins the quarter match below.
        if form in ("10-Q", "10-K", "10-Q/A", "10-K/A"):
            out.append((
                recent["reportDate"][i],
                recent["accessionNumber"][i].replace("-", ""),
                recent["primaryDocument"][i],
            ))
    return out


def _quarter_end(report_date: str) -> str:
    """Normalize a report date to its calendar quarter-end."""
    d = dt.date.fromisoformat(report_date)
    q = (d.month - 1) // 3
    month = 3 * q + 3
    day = [31, 30, 30, 31][q] if month != 2 else 28
    return dt.date(d.year, month, day).isoformat()


def _shift_quarters(quarter_end: str, quarters: int) -> str:
    d = dt.date.fromisoformat(quarter_end)
    total = d.year * 4 + (d.month - 1) // 3 + quarters
    year, q = divmod(total, 4)
    month = 3 * q + 3
    day = [31, 30, 30, 31][q]
    return dt.date(year, month, day).isoformat()


def _fetch_schedule(cik: int, quarter_end: str, filings: list) -> tuple[list[dict], float]:
    for report_date, accession, doc in filings:
        if _quarter_end(report_date) == quarter_end:
            url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{doc}"
            html = _get(url).decode("utf-8", errors="ignore")
            time.sleep(0.3)  # SEC fair-access pacing
            return parse_schedule(html, quarter_end)
    raise RuntimeError(f"CIK {cik}: no 10-Q/10-K for quarter ending {quarter_end}")


def stress_for_quarter(quarter_end: str, filings_by_cik: dict | None = None) -> dict:
    """Covered-universe stress for one quarter-end, with per-BDC detail."""
    if filings_by_cik is None:
        filings_by_cik = {cik: _filings(cik) for _, cik, _ in UNIVERSE}
    seasoned_end = _shift_quarters(quarter_end, -4)
    per_bdc = {}
    for ticker, cik, _name in UNIVERSE:
        holdings, tagged_total_fv = _fetch_schedule(cik, quarter_end, filings_by_cik[cik])
        parsed_fv = sum(h.get("fair_value", 0) for h in holdings)
        ratio = parsed_fv / tagged_total_fv if tagged_total_fv else 0.0
        if not (0.90 <= ratio <= 1.15):
            raise RuntimeError(
                f"{ticker} {quarter_end}: parsed holdings fair value "
                f"{parsed_fv:,.0f} is {ratio:.3f} of tagged total "
                f"{tagged_total_fv:,.0f} — outside [0.90, 1.15], refusing "
                f"to publish this filer-quarter"
            )
        prior, _ = _fetch_schedule(cik, seasoned_end, filings_by_cik[cik])
        seasoned = {h["match_key"] for h in prior}
        result = classify(holdings, seasoned)
        result["fv_coverage_ratio"] = ratio
        per_bdc[ticker] = result
    loan_principal = sum(r["loan_principal"] for r in per_bdc.values())
    stress = sum(r["stress_principal"] for r in per_bdc.values())
    return {
        "quarter_end": quarter_end,
        "stress_pct": 100.0 * stress / loan_principal,
        "loan_principal": loan_principal,
        "categories_pct": {
            k: 100.0 * sum(r[k] for r in per_bdc.values()) / loan_principal
            for k in ("nonaccrual", "distressed_pik", "below80_other")
        },
        "per_bdc": per_bdc,
    }


def _frame(rows: list[dict]) -> pl.DataFrame:
    df = pl.DataFrame({
        "date": [r["date"] for r in rows],
        "value": [r["value"] for r in rows],
    })
    return df.with_columns(pl.col("date").str.to_date()).sort("date")


def _quarter_start(quarter_end: str) -> str:
    d = dt.date.fromisoformat(quarter_end)
    return dt.date(d.year, 3 * ((d.month - 1) // 3) + 1, 1).isoformat()


def latest_common_quarter(filings_by_cik: dict | None = None) -> str:
    """Latest quarter-end for which every covered BDC has filed."""
    if filings_by_cik is None:
        filings_by_cik = {cik: _filings(cik) for _, cik, _ in UNIVERSE}
    return min(
        max(_quarter_end(rd) for rd, _, _ in filings)
        for filings in filings_by_cik.values()
    )


def fetch_bdc_stress() -> pl.DataFrame:
    """Latest common quarter across the covered universe (one row).

    The pulse build merges incrementally, so the weekly run only needs
    the newest quarter; history is seeded once by
    fetch_bdc_stress_history() and committed as CSV.
    """
    filings_by_cik = {cik: _filings(cik) for _, cik, _ in UNIVERSE}
    latest = latest_common_quarter(filings_by_cik)
    result = stress_for_quarter(latest, filings_by_cik)
    return _frame([{"date": _quarter_start(latest), "value": result["stress_pct"]}])


def fetch_bdc_stress_history(start_quarter_end: str, end_quarter_end: str) -> pl.DataFrame:
    """Quarterly history from start to end quarter-end, inclusive."""
    filings_by_cik = {cik: _filings(cik) for _, cik, _ in UNIVERSE}
    rows = []
    q = start_quarter_end
    while q <= end_quarter_end:
        result = stress_for_quarter(q, filings_by_cik)
        rows.append({"date": _quarter_start(q), "value": result["stress_pct"]})
        q = _shift_quarters(q, 1)
    return _frame(rows)
