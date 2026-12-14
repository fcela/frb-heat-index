"""Standing Repo Facility (SRF) take-up fetcher for the pulse dataset.

The SRF is the Federal Reserve's standing overnight repo backstop,
established 2021-07-29: eligible counterparties can borrow cash overnight
against Treasury, agency, and agency MBS collateral at an administered
rate. Take-up is normally zero or a few million dollars of test trades;
material usage means private repo funding was unavailable or more
expensive than the backstop — the quantity-side counterpart to the
SOFR-IORB spread and the mirror image of ON RRP take-up beside it.

Source: Federal Reserve Bank of New York Markets Data API,
https://markets.newyorkfed.org/api/rp/results/search.json
(startDate/endDate query parameters, no key). The endpoint returns every
repo and reverse-repo operation in the window; SRF usage on a day is the
sum of totalAmtAccepted over that day's overnight Repo operations.
Reverse-repo operations (the ON RRP) and term repo operations are
excluded. History starts at the facility's first operation date,
2021-07-29 — earlier overnight repo operations in the same endpoint are
the temporary open-market operations of 2019-2020, a different facility,
and are not spliced in.

Regime note, stated rather than smoothed: one afternoon operation per
business day until June 2025; a morning operation was added from July
2025, so the daily total sums two operations from then on. Small-value
test exercises (typically $1 million) are included in the published
accepted amounts and are not removed.
"""

import datetime as dt
import json

import polars as pl

from src.pulse import fred

SRF_API = "https://markets.newyorkfed.org/api/rp/results/search.json"
SRF_PAGE = "https://www.newyorkfed.org/markets/repo-agreement-ops-faq-250528"
SRF_START = dt.date(2021, 7, 29)


def parse_srf_operations(payloads: list[dict]) -> pl.DataFrame:
    """Sum overnight Repo accepted amounts by operation date.

    `payloads` are decoded API responses. Returns date/value with value
    in USD billions, one row per operation date on or after SRF_START,
    sorted by date. Raises RuntimeError on a changed schema, missing
    fields, or negative/non-finite amounts.
    """
    daily: dict[dt.date, float] = {}
    for payload in payloads:
        try:
            operations = payload["repo"]["operations"]
        except (KeyError, TypeError) as e:
            raise RuntimeError(f"SRF API schema changed: {e}") from e
        if not isinstance(operations, list):
            raise RuntimeError("SRF API schema changed: operations not a list")
        for op in operations:
            try:
                op_type = op["operationType"]
                term = op["term"]
                op_date = dt.date.fromisoformat(op["operationDate"])
                accepted = float(op["totalAmtAccepted"])
            except (KeyError, TypeError, ValueError) as e:
                raise RuntimeError(f"SRF API schema changed: {e}") from e
            if op_type != "Repo" or term != "Overnight":
                continue
            if op_date < SRF_START:
                continue
            if accepted < 0 or accepted != accepted or accepted == float("inf"):
                raise RuntimeError(
                    f"SRF accepted amount invalid on {op_date}: {accepted}")
            daily[op_date] = daily.get(op_date, 0.0) + accepted / 1e9
    if not daily:
        raise RuntimeError("SRF API returned no overnight repo operations")
    dates = sorted(daily)
    return pl.DataFrame({
        "date": dates,
        "value": [daily[d] for d in dates],
    }).with_columns(pl.col("date").cast(pl.Date))


def fetch_srf_usage(transport=None, today: dt.date | None = None) -> pl.DataFrame:
    """Fetch SRF daily take-up from 2021-07-29 to today, in USD billions.

    Queries the API in calendar-year chunks. `transport(url, timeout=...)
    -> JSON text` is injectable so tests run against fixtures with zero
    live calls.
    """
    today = today or dt.date.today()
    payloads = []
    year = SRF_START.year
    while year <= today.year:
        start = max(SRF_START, dt.date(year, 1, 1))
        end = min(today, dt.date(year, 12, 31))
        url = f"{SRF_API}?startDate={start.isoformat()}&endDate={end.isoformat()}"
        text = (transport or fred.curl_transport)(url, timeout=60)
        if not text.strip():
            raise RuntimeError(f"SRF fetch returned empty body for {url}")
        try:
            payloads.append(json.loads(text))
        except json.JSONDecodeError as e:
            raise RuntimeError(f"SRF fetch returned non-JSON for {url}: {e}") from e
        year += 1
    return parse_srf_operations(payloads)


if __name__ == "__main__":
    df = fetch_srf_usage()
    print(df.height, df["date"].min(), df["date"].max(), df["value"].last(),
          "max", df["value"].max())
