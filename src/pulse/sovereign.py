"""U.S. fiscal / sovereign-demand fetchers for the Early Warning pulse.

Primary sources only:

- Congressional Budget Office (CBO) Open Data Repository CSVs
  (US-CBO/cbo-data), the machine-readable form of CBO's Historical Budget
  Data and 10-Year Budget Projections. The fiscal-crossover ratio is
  (Social Security + major health care programs, net of Medicare
  offsetting receipts + net interest) / total revenues. Actuals and the
  projection vintage are separate indicators and are never spliced into
  one series.
- U.S. Treasury Fiscal Data, Monthly Statement of the Public Debt
  (MSPD): Table 1 for the bill share of marketable debt held by the
  public; Table 3 (security level) for the amount-weighted average
  maturity of marketable securities outstanding.
- TreasuryDirect auction results (TA_WS) for note/bond indirect-bidder
  share and high-minus-median yield dispersion. The official auction
  record carries no when-issued yield, so no true auction "tail" is
  constructed here; the dispersion measure is labelled a proxy and is
  not a tail.

All transports are injectable (`transport(url, timeout=...) -> text`) so
tests run against fixtures with zero live calls.
"""

import datetime as dt
import io
import json
import subprocess
import time
import urllib.parse

import polars as pl

CBO_CATALOG_URL = (
    "https://raw.githubusercontent.com/US-CBO/cbo-data/main/catalog.json"
)
CBO_RAW_BASE = "https://raw.githubusercontent.com/US-CBO/cbo-data/main/"
FISCAL_DATA_BASE = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/"
TREASURYDIRECT_AUCTIONED = (
    "https://www.treasurydirect.gov/TA_WS/securities/auctioned"
)


def curl_transport(url: str, timeout: int = 90) -> str:
    # -f: an HTTP error status (429/5xx, or an error page served with one)
    # must fail here with a clear message, never reach a JSON/CSV parser
    # as if it were data. Without it curl exits 0 on HTTP errors and a
    # transient error page surfaces downstream as a misleading parse
    # error (Dec 7, 2026: MSPD fetch failed with "Expecting value:
    # line 1 column 1 (char 0)" because the API returned a non-JSON
    # error payload).
    r = subprocess.run(
        ["curl", "-sL", "-f", "--max-time", str(timeout), "-A", "curl", url],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(f"curl fetch failed for {url}: rc={r.returncode}")
    return r.stdout


def _frame(rows: list[tuple[dt.date, float]]) -> pl.DataFrame:
    if not rows:
        raise RuntimeError("sovereign fetcher returned no rows")
    df = pl.DataFrame(
        {"date": [r[0] for r in rows], "value": [r[1] for r in rows]}
    ).sort("date")
    if df["date"].n_unique() != df.height:
        raise RuntimeError("sovereign fetcher returned duplicate dates")
    return df


# ---------------------------------------------------------------- CBO


def cbo_latest_annual_fy_url(catalog_text: str, identifier: str) -> str:
    """Latest-vintage annual_fy CSV URL for a CBO dataset identifier."""
    catalog = json.loads(catalog_text)
    for dataset in catalog.get("datasets", []):
        if dataset.get("identifier") != identifier:
            continue
        candidates = [
            d
            for d in dataset.get("distribution", [])
            if d.get("file_type") == "annual_fy"
        ]
        if not candidates:
            raise RuntimeError(f"CBO catalog: no annual_fy file for {identifier}")
        latest = max(candidates, key=lambda d: d.get("vintage", ""))
        return CBO_RAW_BASE + latest["downloadURL"]
    raise RuntimeError(f"CBO catalog: dataset {identifier} not found")


def _cbo_long_values(text: str) -> dict[tuple[int, str], float]:
    df = pl.read_csv(io.StringIO(text))
    for col in ("date", "variable", "value"):
        if col not in df.columns:
            raise RuntimeError(f"CBO CSV missing column {col}")
    out: dict[tuple[int, str], float] = {}
    for date_s, variable, value in df.iter_rows():
        if value is None or not str(date_s).startswith("FY"):
            continue
        out[(int(str(date_s)[2:]), variable)] = float(value)
    if not out:
        raise RuntimeError("CBO CSV contained no fiscal-year values")
    return out


def parse_cbo_crossover_actual(text: str) -> pl.DataFrame:
    """(Social Security + major health care, net + net interest) / revenues.

    Historical Budget Data: `mand_major_health_care` is already net of
    Medicare offsetting receipts. Fiscal years with any missing leg are
    absent, never estimated.
    """
    v = _cbo_long_values(text)
    rows = []
    for fy in sorted({y for y, _ in v}):
        rev = v.get((fy, "revenues"))
        legs = [
            v.get((fy, "mand_social_security")),
            v.get((fy, "mand_major_health_care")),
            v.get((fy, "outlays_net_interest")),
        ]
        if rev is None or rev == 0 or any(x is None for x in legs):
            continue
        rows.append((dt.date(fy, 9, 30), sum(legs) / rev * 100.0))
    return _frame(rows)


def parse_cbo_crossover_projection(text: str) -> pl.DataFrame:
    """Same ratio on the 10-Year Budget Projections vintage.

    In the projection file `proj_mand_health_care` is gross of Medicare
    offsetting receipts, so the (negative) `proj_offset_medicare` leg is
    added back to put major health care on the net basis the historical
    file uses. Without that adjustment the ratio double-counts Medicare
    premiums.
    """
    v = _cbo_long_values(text)
    years = sorted({y for y, _ in v})
    # The first year of each vintage file is the actual (realized) year;
    # it belongs to the actuals card, not this projection series.
    rows = []
    for fy in years[1:]:
        rev = v.get((fy, "proj_rev_total"))
        legs = [
            v.get((fy, "proj_mand_social_security")),
            v.get((fy, "proj_mand_health_care")),
            v.get((fy, "proj_offset_medicare")),
            v.get((fy, "proj_outlays_net_interest")),
        ]
        if rev is None or rev == 0 or any(x is None for x in legs):
            continue
        rows.append((dt.date(fy, 9, 30), sum(legs) / rev * 100.0))
    return _frame(rows)


def fetch_cbo_crossover(kind: str, transport=None) -> pl.DataFrame:
    """kind: 'actual' (historical_budget) or 'projection' (ten_year_budget)."""
    transport = transport or curl_transport
    identifier = {
        "actual": "historical_budget",
        "projection": "ten_year_budget",
    }.get(kind)
    if identifier is None:
        raise RuntimeError(f"unknown CBO crossover kind {kind!r}")
    url = cbo_latest_annual_fy_url(transport(CBO_CATALOG_URL), identifier)
    text = transport(url)
    if kind == "actual":
        return parse_cbo_crossover_actual(text)
    return parse_cbo_crossover_projection(text)


# ------------------------------------------------------- Treasury Fiscal Data


def fiscal_data_rows(endpoint: str, params: dict, transport=None,
                     _sleep=time.sleep) -> list[dict]:
    """All rows of a Fiscal Data API endpoint, following pagination.

    Each page fetch is retried up to 3 times on transient failures
    (transport errors, or a non-JSON error payload from the API) with
    exponential backoff. A single bad response must not fail an
    indicator that has years of good history behind it. A payload that
    parses but carries no ``data`` field is a schema error, not a
    transient one, and still fails fast.
    """
    transport = transport or curl_transport
    rows: list[dict] = []
    page = 1
    while True:
        q = dict(params)
        q["page[size]"] = "10000"
        q["page[number]"] = str(page)
        url = FISCAL_DATA_BASE + endpoint + "?" + urllib.parse.urlencode(q)
        payload = None
        for attempt in range(3):
            try:
                payload = json.loads(transport(url))
                break
            except (RuntimeError, json.JSONDecodeError) as e:
                if attempt == 2:
                    raise RuntimeError(
                        f"Fiscal Data {endpoint} page {page}: fetch failed "
                        f"after 3 attempts: {e}"
                    ) from e
                _sleep(2 ** attempt)
        batch = payload.get("data")
        if batch is None:
            raise RuntimeError(f"Fiscal Data {endpoint}: no data field")
        rows.extend(batch)
        total_pages = int(payload.get("meta", {}).get("total-pages", 1))
        if page >= total_pages:
            return rows
        page += 1


def _num(x) -> float | None:
    if x is None or x in ("", "null", "*"):
        return None
    return float(x)


def parse_mspd_bill_share(rows: list[dict]) -> pl.DataFrame:
    """Bills / total marketable, debt held by the public (MSPD Table 1)."""
    bills: dict[dt.date, float] = {}
    total: dict[dt.date, float] = {}
    for r in rows:
        amount = _num(r.get("debt_held_public_mil_amt"))
        if amount is None:
            continue
        date = dt.date.fromisoformat(r["record_date"])
        if (
            r.get("security_type_desc") == "Marketable"
            and r.get("security_class_desc") == "Bills"
        ):
            bills[date] = amount
        elif r.get("security_type_desc") == "Total Marketable":
            total[date] = amount
    out = [
        (d, bills[d] / total[d] * 100.0)
        for d in sorted(bills)
        if d in total and total[d] != 0
    ]
    return _frame(out)


def fetch_bill_share(transport=None) -> pl.DataFrame:
    rows = fiscal_data_rows(
        "v1/debt/mspd/mspd_table_1",
        {
            "fields": (
                "record_date,security_type_desc,security_class_desc,"
                "debt_held_public_mil_amt"
            ),
            "sort": "record_date",
        },
        transport=transport,
    )
    return parse_mspd_bill_share(rows)


_MARKETABLE_CLASSES = {
    "Bills Maturity Value",
    "Notes",
    "Bonds",
    "Inflation-Protected Securities",
    "Floating Rate Notes",
}


def parse_mspd_wam(rows: list[dict]) -> pl.DataFrame:
    """Amount-weighted average maturity (years) of marketable debt.

    MSPD Table 3 repeats a CUSIP's total outstanding on every reopening
    row, so rows are deduplicated by (record_date, class, CUSIP) keeping
    the largest outstanding amount; subtotal rows (no maturity date) are
    excluded. Bills carry no outstanding amount and use issued amount
    (maturity value). The deduplicated sum reconciles to the Table 1
    total-marketable figure within about 1% (the residual is subtotal
    components with no security-level maturity).
    """
    best: dict[tuple, tuple[float, dt.date, dt.date]] = {}
    for r in rows:
        if r.get("security_class1_desc") not in _MARKETABLE_CLASSES:
            continue
        maturity = r.get("maturity_date")
        if maturity in (None, "", "null"):
            continue
        amount = _num(r.get("outstanding_amt"))
        if amount is None:
            issued = _num(r.get("issued_amt")) or 0.0
            inflation = _num(r.get("inflation_adj_amt")) or 0.0
            redeemed = _num(r.get("redeemed_amt")) or 0.0
            amount = issued + inflation - redeemed
        if amount <= 0:
            continue
        record = dt.date.fromisoformat(r["record_date"])
        key = (record, r["security_class1_desc"], r.get("security_class2_desc"))
        if key not in best or amount > best[key][0]:
            best[key] = (amount, record, dt.date.fromisoformat(maturity))
    by_date: dict[dt.date, list[float]] = {}
    for amount, record, maturity in best.values():
        years = (maturity - record).days / 365.25
        if years < 0:
            continue
        acc = by_date.setdefault(record, [0.0, 0.0])
        acc[0] += amount
        acc[1] += amount * years
    return _frame(
        [(d, w / total) for d, (total, w) in sorted(by_date.items()) if total > 0]
    )


def fetch_marketable_wam(transport=None) -> pl.DataFrame:
    """Quarterly (Mar/Jun/Sep/Dec month-ends) from 2010, MSPD Table 3."""
    rows = fiscal_data_rows(
        "v1/debt/mspd/mspd_table_3",
        {
            "fields": (
                "record_date,security_type_desc,security_class1_desc,"
                "security_class2_desc,maturity_date,outstanding_amt,"
                "issued_amt,inflation_adj_amt,redeemed_amt"
            ),
            "filter": (
                "security_type_desc:eq:Marketable,"
                "record_calendar_month:in:(03,06,09,12),"
                "record_date:gte:2010-01-01"
            ),
            "sort": "record_date",
        },
        transport=transport,
    )
    return parse_mspd_wam(rows)


# ------------------------------------------------------------ TreasuryDirect


def parse_auction_monthly(records: list[dict]) -> dict[str, pl.DataFrame]:
    """Monthly note/bond auction aggregates from TreasuryDirect records.

    indirect_share: amount-weighted indirect competitive par awarded as a
    percent of competitive par awarded inside the offering amount.
    dispersion_bp: amount-weighted (high yield - median yield) in basis
    points — a dispersion proxy, explicitly not a when-issued tail.
    Months are dated to their first day; an auction belongs to the month
    of its competitive close date.
    """
    agg: dict[dt.date, dict[str, float]] = {}
    for r in records:
        if r.get("securityType") not in ("Note", "Bond"):
            continue
        close = r.get("competitiveAuctionCloseDate") or ""
        if len(close) < 10:
            continue
        month = dt.date(int(close[:4]), int(close[5:7]), 1)
        # The TreasuryDirect feed caps each security type's window; note
        # coverage starts 2021-07, so earlier months would be bond-only.
        # Start at the first full month both types cover.
        if month < dt.date(2021, 8, 1):
            continue
        indirect = _num(r.get("indirectBiddersCompetitiveParAwarded"))
        competitive = _num(
            r.get("subtotalCompetitiveParAwardedInsideOfOfferingAmount")
        )
        high = _num(r.get("highYield"))
        median = _num(r.get("medianYield"))
        offering = _num(r.get("offeringAmount"))
        acc = agg.setdefault(
            month,
            {"indirect": 0.0, "competitive": 0.0, "disp_w": 0.0, "disp_amt": 0.0},
        )
        if indirect is not None and competitive:
            acc["indirect"] += indirect
            acc["competitive"] += competitive
        if high is not None and median is not None and offering:
            acc["disp_w"] += offering * (high - median) * 100.0
            acc["disp_amt"] += offering
    indirect_rows = [
        (m, a["indirect"] / a["competitive"] * 100.0)
        for m, a in sorted(agg.items())
        if a["competitive"] > 0
    ]
    dispersion_rows = [
        (m, a["disp_w"] / a["disp_amt"])
        for m, a in sorted(agg.items())
        if a["disp_amt"] > 0
    ]
    return {
        "indirect_share": _frame(indirect_rows),
        "dispersion_bp": _frame(dispersion_rows),
    }


def fetch_auction_monthly(transport=None) -> dict[str, pl.DataFrame]:
    transport = transport or curl_transport
    records: list[dict] = []
    for sec_type in ("Note", "Bond"):
        url = (
            TREASURYDIRECT_AUCTIONED
            + "?"
            + urllib.parse.urlencode(
                {"format": "json", "type": sec_type, "days": "3650"}
            )
        )
        batch = json.loads(transport(url))
        if not isinstance(batch, list):
            raise RuntimeError(f"TreasuryDirect {sec_type}: unexpected payload")
        records.extend(batch)
    return parse_auction_monthly(records)
