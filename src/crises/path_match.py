"""Each past crisis against today: daily price paths, closest first.

For fifteen bear markets since 1929 this measures how far the daily
S&P 500 path around the peak sits from the current one, and ranks them.
Peaks are the highest close in each search window and the current peak
is the highest close to date, so the ranking is recomputed from the
daily archive at every build.
"""

from __future__ import annotations

import bisect
import datetime as dt

MEAN_MONTH_DAYS = 30.4375
WINDOW_MONTHS = 36
# Calendar days after the current peak before the fall itself is
# scored. After a new record the ranking uses the run-up alone.
MIN_DAYS_SINCE_PEAK = 14

# (id, label, search window for the peak close)
PATH_CRISES = [
    ("m1929", "1929", dt.date(1928, 1, 1), dt.date(1929, 12, 31)),
    ("m1937", "1937–38 recession", dt.date(1936, 1, 1), dt.date(1937, 12, 31)),
    ("m1946", "Post-war slump", dt.date(1945, 1, 1), dt.date(1946, 12, 31)),
    ("m1956", "1957–58 recession", dt.date(1956, 1, 1), dt.date(1957, 6, 30)),
    ("m1961", "Kennedy slide", dt.date(1961, 1, 1), dt.date(1962, 6, 30)),
    ("m1966", "1966 credit crunch", dt.date(1965, 6, 1), dt.date(1966, 12, 31)),
    ("m1968", "1969–70 recession", dt.date(1968, 1, 1), dt.date(1969, 12, 31)),
    ("m1973", "1973–74", dt.date(1972, 1, 1), dt.date(1973, 12, 31)),
    ("m1980", "1981–82 recession", dt.date(1980, 1, 1), dt.date(1981, 12, 31)),
    ("m1987", "1987", dt.date(1986, 1, 1), dt.date(1987, 12, 31)),
    ("m1990", "1990–91 recession", dt.date(1990, 1, 1), dt.date(1990, 12, 31)),
    ("m2000", "Dot-com", dt.date(1999, 1, 1), dt.date(2000, 12, 31)),
    ("m2007", "Financial crisis", dt.date(2006, 1, 1), dt.date(2007, 12, 31)),
    ("m2020", "COVID", dt.date(2019, 6, 1), dt.date(2020, 3, 31)),
    ("m2022", "2022 bear market", dt.date(2021, 6, 1), dt.date(2022, 6, 30)),
]

# Paths the bundle already carries in its representative windows.
CHARTED = {"m1929": "r1929", "m1973": "r1973", "m1987": "r1987",
           "m2000": "r2000", "m2007": "r2007", "m2020": "r2020",
           "now": "r2026"}

METHOD = (
    "Each path is the percent change from its peak close, on daily "
    "closes. The gap is the root mean square difference between a past "
    "path and today's, in percentage points: the average of the gap over "
    "the 36 months before the peak and the gap over the days since it. "
    "The crisis with the smallest gap is listed first.")


def _window(dates, closes, peak):
    """Day offsets from the peak and percent change vs the peak close,
    within 36 months either side."""
    base = closes[bisect.bisect_left(dates, peak)]
    span = WINDOW_MONTHS * MEAN_MONTH_DAYS
    days, pct = [], []
    for d, v in zip(dates, closes):
        off = (d - peak).days
        if -span <= off <= span:
            days.append(off)
            pct.append((v / base - 1) * 100)
    return days, pct


def _at(days, pct, x):
    """Path value at day x, linear between closes; None outside it."""
    if x < days[0] or x > days[-1]:
        return None
    i = bisect.bisect_left(days, x)
    if days[i] == x:
        return pct[i]
    w = (x - days[i - 1]) / (days[i] - days[i - 1])
    return pct[i - 1] + w * (pct[i] - pct[i - 1])


def _gap(a, b, grid):
    """Root mean square difference over the grid days both paths cover."""
    sq = []
    for x in grid:
        u, v = _at(*a, x), _at(*b, x)
        if u is not None and v is not None:
            sq.append((u - v) ** 2)
    return (sum(sq) / len(sq)) ** 0.5 if sq else None


def path_match_block(daily, rep=None) -> dict:
    """Daily closes -> the `path_match` bundle section, crises sorted
    from the closest path to the furthest. A path that `rep` (the
    `representative` section) already holds is named by its window id
    instead of being stored twice."""
    charted = {e["id"]: e["peak_date"] for e in rep["episodes"]} if rep else {}
    dates = daily["date"].to_list()
    closes = daily["close"].to_list()
    top = max(range(len(closes)), key=closes.__getitem__)
    peak, last = dates[top], dates[-1]
    today = _window(dates, closes, peak)
    end = today[0][-1]
    scored = (last - peak).days >= MIN_DAYS_SINCE_PEAK
    before = range(-round(WINDOW_MONTHS * MEAN_MONTH_DAYS), 0, 7)
    after = [*range(0, end, 2), end]

    def points(cid, path, peak_date):
        window = CHARTED.get(cid)
        if window and charted.get(window) == str(peak_date):
            return {"window": window}
        return {"months": [round(d / MEAN_MONTH_DAYS, 2) for d in path[0]],
                "pct": [round(v, 1) for v in path[1]]}

    rows = []
    for cid, label, lo, hi in PATH_CRISES:
        i, j = bisect.bisect_left(dates, lo), bisect.bisect_right(dates, hi)
        if i == j:
            raise RuntimeError(f"{cid}: no daily closes in {lo}..{hi}")
        k = max(range(i, j), key=closes.__getitem__)
        path = _window(dates, closes, dates[k])
        run_up = _gap(path, today, before)
        since = _gap(path, today, after) if scored else None
        low = min(range(len(path[0])), key=lambda n: (
            path[1][n] if path[0][n] > 0 else float("inf")))
        rows.append({
            "id": cid, "label": label,
            "peak_date": str(dates[k]), "peak_close": round(closes[k], 2),
            "gap_pp": round(run_up if since is None else (run_up + since) / 2, 2),
            "gap_run_up_pp": round(run_up, 2),
            "gap_since_peak_pp": None if since is None else round(since, 2),
            "run_up_months": round(min(-path[0][0] / MEAN_MONTH_DAYS, WINDOW_MONTHS)),
            "low_pct": round(path[1][low], 1),
            "low_date": str(dates[k] + dt.timedelta(days=path[0][low])),
            "path": points(cid, path, dates[k]),
        })
    rows.sort(key=lambda r: (r["gap_pp"], r["peak_date"]))
    return {
        "method": METHOD,
        "window_months": WINDOW_MONTHS,
        "as_of": str(last),
        "current": {
            "peak_date": str(peak), "peak_close": round(closes[top], 2),
            "latest_date": str(last), "latest_close": round(closes[-1], 2),
            "latest_pct": round((closes[-1] / closes[top] - 1) * 100, 1),
            "days_since_peak": (last - peak).days,
            "since_peak_scored": scored,
            "path": points("now", today, peak),
        },
        "crises": rows,
    }
