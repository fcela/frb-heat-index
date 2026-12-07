"""OFR Financial Stress Index (FSI) fetcher for the market-pulse dataset.

The OFR FSI is a daily market-based snapshot of stress in global financial
markets, built from 33 financial market variables (OFR working paper "The
OFR Financial Stress Index"). The headline index is positive when stress is
above average and negative when below. It decomposes into five categories
(credit, equity valuation, funding, safe assets, volatility) and three
regions (United States, other advanced economies, emerging markets); the
three regional contributions sum to the headline.

Source: https://www.financialresearch.gov/financial-stress-index/data/fsi.csv
No API exists for the FSI (OFR's own API documentation lists it as NO API);
the CSV download is the route. The FSI publishes with data current from two
business days prior. US government work, free to reuse with credit.

Published here as two lines of one indicator (long format, component
column): the headline and the United States contribution — the daily
counterpart to the weekly Chicago Fed NFCI beside it. The remaining
categories and regions are OFR-published decompositions of the same file,
not proxies; the fetcher downloads the complete CSV each run and the series
note points at it.
"""

import io

import polars as pl

from src.pulse import fred

OFR_FSI_URL = "https://www.financialresearch.gov/financial-stress-index/data/fsi.csv"
OFR_FSI_PAGE = "https://www.financialresearch.gov/financial-stress-index/"

EXPECTED_COLUMNS = [
    "Date",
    "OFR FSI",
    "Credit",
    "Equity valuation",
    "Safe assets",
    "Funding",
    "Volatility",
    "United States",
    "Other advanced economies",
    "Emerging markets",
]


def parse_ofr_fsi(text: str) -> pl.DataFrame:
    """Parse the OFR FSI CSV into a long date/value/component frame.

    Returns one row per (date, component) for components "OFR FSI" (the
    headline) and "United States" (the US regional contribution), sorted
    by component then date. Raises RuntimeError on a changed schema, null
    values in the published columns, or duplicate dates.
    """
    if not text.strip():
        raise RuntimeError("OFR FSI CSV is empty")
    df = pl.read_csv(io.StringIO(text))
    if df.columns != EXPECTED_COLUMNS:
        raise RuntimeError(
            f"OFR FSI schema changed: got {df.columns}, want {EXPECTED_COLUMNS}"
        )
    if df.height == 0:
        raise RuntimeError("OFR FSI CSV returned no rows")
    df = df.with_columns(pl.col("Date").str.to_date().alias("date"))
    if df["date"].is_duplicated().any():
        raise RuntimeError("OFR FSI CSV has duplicate dates")
    for col in ("OFR FSI", "United States"):
        if df[col].is_null().any():
            raise RuntimeError(f"OFR FSI CSV has nulls in {col}")
        if not df[col].is_finite().all():
            raise RuntimeError(f"OFR FSI CSV has non-finite values in {col}")
    out = (
        df.select(
            pl.col("date"),
            pl.col("OFR FSI").alias("value"),
            pl.lit("OFR FSI").alias("component"),
        )
        .vstack(
            df.select(
                pl.col("date"),
                pl.col("United States").alias("value"),
                pl.lit("United States").alias("component"),
            )
        )
        .sort(["component", "date"])
    )
    return out


def fetch_ofr_fsi(transport=None) -> pl.DataFrame:
    """Fetch the OFR FSI CSV and return the headline + US contribution.

    `transport(url, timeout=...) -> CSV text` is injectable so tests run
    against fixtures with zero live calls.
    """
    text = (transport or fred.curl_transport)(OFR_FSI_URL, timeout=60)
    if not text.strip():
        raise RuntimeError(f"OFR FSI fetch returned empty body for {OFR_FSI_URL}")
    return parse_ofr_fsi(text)


if __name__ == "__main__":
    df = fetch_ofr_fsi()
    for comp in ("OFR FSI", "United States"):
        sub = df.filter(pl.col("component") == comp)
        print(comp, sub.height, sub["date"].min(), sub["date"].max(),
              round(sub["value"].last(), 3))
