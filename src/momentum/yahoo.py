"""Yahoo Finance v8 chart API fetcher for the Pulse of the Market section.

Prices come from the Yahoo Finance v8 chart API (public, no key).
Closes are the unadjusted quote closes, the repository's standing
convention; dividends are not reinvested, and the choice is
documented on the section's methodology page.

Only completed sessions are returned: a bar dated today in
America/New_York is dropped while the session is incomplete (before
16:15 ET, allowing a small buffer after the 16:00 close for Yahoo to
finalize it), because before the close it is a partial bar. After
that cutoff today's bar is a completed session and is kept — a run
GitHub delays into the US evening must still publish that day's close
rather than lag a full session. Future-dated bars are always dropped.
"""

import datetime
import json
import subprocess
from zoneinfo import ZoneInfo

import polars as pl

YAHOO_URL = (
    "https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
    "?range=15y&interval=1d"
)
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
_ET = ZoneInfo("America/New_York")
# Today's bar counts as a completed session from this ET time on:
# the 16:00 close plus a buffer for Yahoo to finalize the print.
_SESSION_COMPLETE_ET = datetime.time(16, 15)


def _curl(url: str, timeout: int = 60) -> bytes:
    """Fetch url with curl. Follows redirects (-L) and fails on HTTP
    error statuses (-f): without both, a 301 to a moved file (or an
    error page) is silently returned as the body and parsed as data —
    the Dec 7, 2026 failure, where the State Street holdings URL had
    moved and the 301 HTML body reached the xlsx parser."""
    r = subprocess.run(
        ["curl", "-sS", "-L", "-f", "--max-time", str(timeout),
         "-A", _UA, url],
        capture_output=True,
    )
    if r.returncode != 0 or not r.stdout:
        detail = r.stderr.decode(errors="replace").strip()[:200]
        raise RuntimeError(f"fetch failed for {url}: curl rc={r.returncode}"
                           + (f": {detail}" if detail else ""))
    return r.stdout


def fetch_daily_closes(sym: str, timeout: int = 60, transport=None,
                       now=None) -> pl.DataFrame:
    """Daily unadjusted closes for one ticker, completed sessions only.

    Returns pl.DataFrame with columns date (pl.Date) and value
    (pl.Float64), sorted ascending. `transport(url, timeout=...) -> bytes`
    is injectable so tests run against fixtures with zero live calls.
    Raises RuntimeError on fetch/parse failure or empty output.
    """
    raw = (transport or _curl)(YAHOO_URL.format(sym=sym), timeout)
    return _parse_closes(raw, sym, now=now)


YAHOO_LONG_URL = (
    "https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
    "?period1=0&period2=1799999999&interval=1d"
)


def fetch_daily_closes_long(sym: str, timeout: int = 60,
                            transport=None, now=None) -> pl.DataFrame:
    """Daily unadjusted closes back to listing (completed sessions
    only, same contract as fetch_daily_closes).

    The range=max form of the chart API downsamples to quarterly bars,
    so full daily history is requested with explicit period bounds
    instead. Used for constituent breadth, where the highest close in
    a name's history is an input; the section's archived ETF series
    keep the 15-year route above."""
    raw = (transport or _curl)(YAHOO_LONG_URL.format(sym=sym), timeout)
    return _parse_closes(raw, sym, now=now)


# First trade date of ^GSPC (1927-12-30) as a Unix timestamp: the
# period1=0 form of the long-history URL starts at the Unix epoch
# (1970-01-01), so it silently drops the 1927–1969 closes. The
# Comparing Crises section needs the 1929 daily peak, so its fetch
# passes this start explicitly.
YAHOO_FIRST_TRADE = -1325583000


def fetch_daily_closes_full(sym: str, timeout: int = 60,
                            transport=None, now=None) -> pl.DataFrame:
    """Daily unadjusted closes back to first trade (completed
    sessions only, same contract as fetch_daily_closes_long, but
    with period1 at the ticker's first trade date instead of the
    Unix epoch, so pre-1970 closes are included). Used by the
    Comparing Crises builder for the representative-episode daily
    windows, whose earliest peak is 1929."""
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
           f"?period1={YAHOO_FIRST_TRADE}&period2=1799999999&interval=1d")
    raw = (transport or _curl)(url, timeout)
    return _parse_closes(raw, sym, now=now)


def _parse_closes(raw, sym: str, now=None) -> pl.DataFrame:
    """Chart-API payload to completed-session closes (shared by all
    three fetch routes). `now` is injectable for tests; it defaults
    to the current time in America/New_York. Today's bar is dropped
    only while the session is incomplete (before _SESSION_COMPLETE_ET);
    after the cutoff it is a completed close and is kept."""
    if isinstance(raw, bytes):
        raw = raw.decode()
    try:
        res = json.loads(raw)["chart"]["result"][0]
    except Exception as e:
        raise RuntimeError(f"Yahoo {sym} parse failed: {e}")
    ts = res["timestamp"]
    closes = res["indicators"]["quote"][0]["close"]
    now_et = now if now is not None else datetime.datetime.now(_ET)
    today_et = now_et.date()
    session_complete = now_et.time() >= _SESSION_COMPLETE_ET
    rows = []
    for t, c in zip(ts, closes):
        if c is None:
            continue
        d = datetime.datetime.fromtimestamp(t, datetime.timezone.utc).date()
        if d > today_et:
            continue  # future-dated bar
        if d == today_et and not session_complete:
            continue  # today's bar is incomplete before the close
        rows.append((d, float(c)))
    if not rows:
        raise RuntimeError(f"Yahoo {sym}: no completed sessions returned")
    df = pl.DataFrame(
        {"date": [r[0] for r in rows], "value": [r[1] for r in rows]},
        schema={"date": pl.Date, "value": pl.Float64},
    ).unique("date", keep="last").sort("date")
    df = df.filter(pl.col("value").is_finite() & (pl.col("value") > 0))
    if df.height == 0:
        raise RuntimeError(f"Yahoo {sym}: no finite positive closes")
    return df
