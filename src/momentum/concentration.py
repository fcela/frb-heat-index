"""Concentration and breadth gauges for Pulse of the Market.

Three families, all computed from free public sources already used by
this section (Yahoo Finance chart API closes) plus one primary sponsor
file (the State Street SPY holdings workbook):

1. Relative-strength ratios RSP/SPY, QQQ/SPY, SOXX/SPY, computed from
   the section's own archived closes. RSP/SPY is the equal-weight
   versus cap-weight read: the same constituent roster under two
   weighting schemes, so a falling ratio is leadership narrowing to
   the largest names. QQQ/SPY and SOXX/SPY are labelled concentration
   proxies (mega-cap growth and semiconductors against the broad
   market); neither is a measure of index concentration itself.
2. Constituent breadth: the share of current S&P 500 constituents
   outperforming SPY over trailing 252 and 756 sessions, and the
   share closing at least 20% below the highest close in their
   fetched history. The constituent list is the SPY holdings file
   published by State Street; price history is Yahoo daily unadjusted
   closes back to listing. The current list is applied to all of
   history, so the series carry survivorship bias by construction
   (removed names are absent, recent entrants contribute pre-entry
   history) and restate in full when the list changes. Both facts are
   stated wherever the numbers appear.
3. Top-10 weight share of SPY from the same holdings file: a direct
   concentration level, archived as a snapshot series from the first
   build that observes it. No history is backfilled.

Not built: an AI-basket share of earnings growth or capital spending.
The basket behind the published 42-stock figures is not disclosed, so
no basket definition exists to compute from primary filings; the gap
is labelled on the page and tracked in the repository issues rather
than estimated.

Nothing in the pure computations fetches anything; the two fetch
helpers take injectable transports so tests run on fixtures.
"""

import datetime as dt
import io
import re
from concurrent.futures import ThreadPoolExecutor

import polars as pl

from src.momentum import yahoo
from src.momentum.states import align, ret

HOLDINGS_URL = (
    "https://www.ssga.com/library-content/products/"
    "fund-data/etfs/us/holdings-daily-us-en-spy.xlsx"
)
# The /us/en/individual/ path used until Dec 2026 now 301-redirects
# to this canonical library-content path; the URL above is the
# redirect target, so the fetch does not depend on redirect handling.

PAIRS = [
    ("rsp_spy_ratio", "rsp", "Equal-weight vs cap-weight (RSP/SPY)"),
    ("qqq_spy_ratio", "qqq", "Nasdaq-100 vs S&P 500 (QQQ/SPY)"),
    ("soxx_spy_ratio", "soxx", "Semiconductors vs S&P 500 (SOXX/SPY)"),
]

# A breadth date is published only when at least this many current
# constituents are eligible on it; earlier dates are omitted (a gap),
# never interpolated.
MIN_ELIGIBLE = 400

_TICKER_RE = re.compile(r"^[A-Z]+(\.[A-Z])?$")


# ----------------------------------------------------------------------
# relative-strength ratios and return spreads (archived closes only)
# ----------------------------------------------------------------------


def ratio_series(numer, denom):
    """(dates, values) of numer/denom on common dates, rebased to 100
    at the first common archived date."""
    dates, (a, b) = align([numer, denom])
    if not dates:
        return [], []
    base = a[0] / b[0]
    return dates, [(x / y) / base * 100.0 for x, y in zip(a, b)]


def return_spread_pp(numer, denom, n):
    """Trailing n-session return spread (pp) at the last common date,
    or None when the common history is shorter than n sessions."""
    dates, (a, b) = align([numer, denom])
    if len(dates) <= n:
        return None
    i = len(dates) - 1
    return ret(a, i, n) - ret(b, i, n)


def spread_since_pp(numer, denom, base_date):
    """Return spread (pp) from the last common session on or before
    base_date to the last common session."""
    dates, (a, b) = align([numer, denom])
    idx = [i for i, d in enumerate(dates) if d <= base_date]
    if not idx or idx[-1] == len(dates) - 1:
        return None
    j, i = idx[-1], len(dates) - 1
    return ((a[i] / a[j] - 1.0) - (b[i] / b[j] - 1.0)) * 100.0


def pair_summary(closes):
    """Measured spreads behind the three ratio gauges. closes maps
    rsp/qqq/soxx/spy to (dates, values) archived series."""
    spy = closes["spy"]
    out = []
    for key, numer_key, title in PAIRS:
        numer = closes[numer_key]
        dates, values = ratio_series(numer, spy)
        out.append({
            "key": key,
            "title": title,
            "as_of": str(dates[-1]) if dates else None,
            "ratio_rebased": values[-1] if values else None,
            "ratio_base_date": str(dates[0]) if dates else None,
            "spread_21_pp": return_spread_pp(numer, spy, 21),
            "spread_63_pp": return_spread_pp(numer, spy, 63),
            "spread_252_pp": return_spread_pp(numer, spy, 252),
            "spread_756_pp": return_spread_pp(numer, spy, 756),
            "spread_since_2024_pp": spread_since_pp(
                numer, spy, dt.date(2023, 12, 31)),
        })
    return out


# ----------------------------------------------------------------------
# SPY holdings file (State Street, primary sponsor source)
# ----------------------------------------------------------------------


def parse_spy_holdings(raw: bytes):
    """Parse the State Street SPY holdings workbook.

    Returns (as_of date, polars DataFrame with ticker, yahoo_symbol,
    name, weight_pct), equity constituents only: the cash row and
    contra rows are excluded by the ticker pattern. Raises ValueError
    on an unrecognised layout rather than guessing. A download that
    is not a workbook at all (e.g. an HTML redirect or error page
    returned instead of the file) is rejected here with a plain
    message, rather than surfacing openpyxl's opaque
    "File is not a zip file"."""
    import openpyxl

    if not isinstance(raw, (bytes, bytearray)) or raw[:2] != b"PK":
        preview = ""
        if isinstance(raw, (bytes, bytearray)):
            text = bytes(raw[:120]).decode(errors="replace").strip()
            if text:
                preview = f" (starts: {text[:80]!r})"
        raise ValueError("SPY holdings download is not an xlsx workbook"
                         f"{preview}; the source URL may have moved or "
                         "returned an error page — check HOLDINGS_URL")
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True,
                                 data_only=True)
    if "holdings" not in wb.sheetnames:
        raise ValueError(f"holdings sheet missing: {wb.sheetnames}")
    rows = list(wb["holdings"].iter_rows(values_only=True))
    as_of = None
    header_at = None
    for i, row in enumerate(rows[:20]):
        cells = [str(c).strip() if c is not None else "" for c in row]
        if cells and cells[0] == "Holdings:" and len(cells) > 1:
            m = re.search(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})", cells[1])
            if m:
                as_of = dt.datetime.strptime(
                    f"{m.group(1)}-{m.group(2)}-{m.group(3)}",
                    "%d-%b-%Y").date()
        if cells[:2] == ["Name", "Ticker"] and "Weight" in cells:
            header_at = i
            break
    if as_of is None or header_at is None:
        raise ValueError("SPY holdings layout not recognised "
                         f"(as_of={as_of}, header_at={header_at})")
    records = []
    for row in rows[header_at + 1:]:
        if not row or row[1] is None or not isinstance(row[4], (int, float)):
            continue
        ticker = str(row[1]).strip()
        if not _TICKER_RE.match(ticker) or row[4] <= 0:
            continue  # cash ("-") and contra rows are not constituents
        records.append({
            "ticker": ticker,
            "yahoo_symbol": ticker.replace(".", "-"),
            "name": str(row[0]).strip() if row[0] else "",
            "weight_pct": float(row[4]),
        })
    if len(records) < 400:
        raise ValueError(f"only {len(records)} constituents parsed; "
                         "refusing to treat this as the index roster")
    df = pl.DataFrame(records).sort("weight_pct", descending=True)
    return as_of, df


def fetch_spy_holdings(transport=None):
    """(as_of, constituents DataFrame) from the State Street file.
    transport(url) -> bytes is injectable for tests."""
    raw = transport(HOLDINGS_URL) if transport is not None \
        else yahoo._curl(HOLDINGS_URL, 60)
    if isinstance(raw, str):
        raw = raw.encode()
    return parse_spy_holdings(raw)


def top10_weight_pct(holdings: pl.DataFrame) -> float:
    """Combined weight (percent of fund) of the ten largest holdings."""
    return float(holdings.head(10)["weight_pct"].sum())


# ----------------------------------------------------------------------
# constituent breadth
# ----------------------------------------------------------------------


def fetch_constituent_closes(symbols, transport=None, max_workers=8):
    """Daily unadjusted closes back to listing for each Yahoo symbol.

    Returns ({symbol: (dates, values)}, [failed symbols]). A failed
    symbol is reported, never silently dropped from the accounting:
    the caller states how many of the roster were priced."""
    def one(sym):
        df = yahoo.fetch_daily_closes_long(sym, transport=transport)
        return sym, (df["date"].to_list(), df["value"].to_list())

    closes, failures = {}, []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(one, s): s for s in symbols}
        for fut, sym in futures.items():
            try:
                _, series = fut.result()
                closes[sym] = series
            except Exception:
                failures.append(sym)
    return closes, sorted(failures)


def breadth_series(constituent_closes, spy, min_eligible=MIN_ELIGIBLE):
    """Breadth shares on SPY's archived session dates.

    constituent_closes: {symbol: (dates, values)} full daily history.
    spy: (dates, values) archived benchmark closes.

    Returns a dict with three (dates, values) series in percent —
    outperform_252, outperform_756, down20 — plus latest counts.
    Eligibility is exact-date: a constituent counts toward a window
    only when it has closes on both endpoint sessions; it counts
    toward down20 when it has a close on the session, against the
    highest close in its fetched history up to that session. Dates
    with fewer than min_eligible eligible constituents are omitted.
    """
    spy_dates, spy_values = spy
    spy_index = {d: i for i, d in enumerate(spy_dates)}
    # Per constituent: close by SPY-session index, and running maximum
    # of all fetched closes up to each SPY session it trades on.
    prepared = []
    for dates, values in constituent_closes.values():
        by_session = {}
        running_max = {}
        peak = None
        for d, v in zip(dates, values):
            if peak is None or v > peak:
                peak = v
            i = spy_index.get(d)
            if i is not None:
                by_session[i] = v
                running_max[i] = peak
        prepared.append((by_session, running_max))

    out = {"outperform_252": ([], []), "outperform_756": ([], []),
           "down20": ([], [])}
    latest = {}
    for window, name in ((252, "outperform_252"), (756, "outperform_756")):
        dates_out, values_out = out[name]
        for i in range(window, len(spy_dates)):
            bench = spy_values[i] / spy_values[i - window] - 1.0
            eligible = beating = 0
            for by_session, _ in prepared:
                now = by_session.get(i)
                then = by_session.get(i - window)
                if now is None or then is None or then == 0:
                    continue
                eligible += 1
                if now / then - 1.0 > bench:
                    beating += 1
            if eligible >= min_eligible:
                dates_out.append(spy_dates[i])
                values_out.append(beating / eligible * 100.0)
                latest[name] = {"date": str(spy_dates[i]),
                                "eligible": eligible, "count": beating,
                                "share_pct": beating / eligible * 100.0}
    dates_out, values_out = out["down20"]
    for i in range(len(spy_dates)):
        eligible = down = 0
        for by_session, running_max in prepared:
            now = by_session.get(i)
            if now is None:
                continue
            eligible += 1
            if now <= 0.8 * running_max[i]:
                down += 1
        if eligible >= min_eligible:
            dates_out.append(spy_dates[i])
            values_out.append(down / eligible * 100.0)
            latest["down20"] = {"date": str(spy_dates[i]),
                                "eligible": eligible, "count": down,
                                "share_pct": down / eligible * 100.0}
    out["latest"] = latest
    return out
