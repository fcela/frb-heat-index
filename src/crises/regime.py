"""Macro history for the crash-or-correction analyses on the
Comparing Crises page.

Long monthly FRED series are fetched each run and kept in
``data/crises/macro_monthly.csv`` (keep-last-good: a failed fetch
keeps the archived values, and a fetched series replaces its own
column). The analyses that read this archive live further down.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import polars as pl

# FRED id -> (archive column, how to make it monthly, note)
MACRO_SERIES = {
    "USREC": ("usrec", "first", "NBER recession months (1 = recession)"),
    "UNRATE": ("unrate", "first", "Unemployment rate, %, from 1948"),
    "FEDFUNDS": ("fedfunds", "first", "Effective fed funds rate, %, from 1954"),
    "TB3MS": ("tb3ms", "first", "3-month Treasury bill, %, from 1934"),
    "GS10": ("gs10", "first", "10-year Treasury yield, %, from 1953"),
    "BAA": ("baa", "first", "Moody's Baa corporate yield, %, from 1919"),
    "AAA": ("aaa", "first", "Moody's Aaa corporate yield, %, from 1919"),
    "INDPRO": ("indpro", "first", "Industrial production index, from 1919"),
    "PAYEMS": ("payems", "first", "Nonfarm payrolls, thousands, from 1939"),
    "ICSA": ("claims", "mean", "Initial jobless claims, weekly averaged to months, from 1967"),
    "RECPROUSM156N": ("recprob", "first",
                      "Chauvet-Piger smoothed recession probability, %, from 1967"),
    "FYFSGDA188S": ("deficit_gdp", "first",
                    "Federal surplus or deficit, % of GDP, fiscal years, from 1929"),
}
MACRO_COLS = [v[0] for v in MACRO_SERIES.values()]
ARCHIVE_NAME = "macro_monthly.csv"


def _to_monthly(df: pl.DataFrame, how: str) -> pl.DataFrame:
    df = df.with_columns(pl.col("date").dt.truncate("1mo").alias("date"))
    agg = pl.col("value").mean() if how == "mean" else pl.col("value").first()
    return df.group_by("date").agg(agg).sort("date")


def fetch_macro(fetch_one, transport=None):
    """Fetch every series in MACRO_SERIES with ``fetch_one(fred_id,
    transport=...)``. Returns ({column: monthly frame}, status), where
    the status is live when at least one series came back, with the
    failed ids listed."""
    frames, failed = {}, []
    for fid, (col, how, _note) in MACRO_SERIES.items():
        try:
            frames[col] = _to_monthly(fetch_one(fid, transport=transport), how)
        except Exception as e:  # noqa: BLE001 - keep-last-good per series
            failed.append(f"{fid}: {str(e)[:80]}")
    if not frames:
        return frames, {"status": "error", "error": "; ".join(failed)[:200]}
    st = {"status": "live"}
    if failed:
        st["partial"] = failed
    return frames, st


def load_archive(data_dir: Path):
    p = Path(data_dir) / ARCHIVE_NAME
    if not p.exists():
        return None
    df = pl.read_csv(p, infer_schema_length=0)
    out = df.with_columns(pl.col("date").str.to_date())
    for c in MACRO_COLS:
        if c not in out.columns:
            out = out.with_columns(pl.lit(None).alias(c))
        out = out.with_columns(pl.col(c).cast(pl.Float64, strict=False))
    return out.select(["date", *MACRO_COLS]).sort("date")


def assemble(archive, frames) -> pl.DataFrame | None:
    """Archive + fresh frames. A fetched series replaces its whole
    column (FRED revises history); the others keep archived values."""
    cols = {}
    if archive is not None:
        for c in MACRO_COLS:
            s = archive.select(["date", c]).drop_nulls(c)
            cols[c] = dict(zip(s["date"].to_list(), s[c].to_list()))
    for c, f in frames.items():
        cols[c] = dict(zip(f["date"].to_list(), f["value"].to_list()))
    dates = sorted({d for m in cols.values() for d in m})
    if not dates:
        return None
    return pl.DataFrame({
        "date": dates,
        **{c: [cols.get(c, {}).get(d) for d in dates] for c in MACRO_COLS},
    }, schema={"date": pl.Date, **{c: pl.Float64 for c in MACRO_COLS}})


def column(macro: pl.DataFrame | None, name: str) -> dict:
    """{month: value} for one archive column (empty when absent)."""
    if macro is None or name not in macro.columns:
        return {}
    s = macro.select(["date", name]).drop_nulls(name)
    return dict(zip(s["date"].to_list(), s[name].to_list()))


# ----------------------------------------------------------------------
# shared helpers
# ----------------------------------------------------------------------

def month_of(s) -> dt.date:
    d = s if isinstance(s, dt.date) else dt.date.fromisoformat(str(s)[:10])
    return d.replace(day=1)


def add_months(d: dt.date, k: int) -> dt.date:
    y, m = divmod(d.month - 1 + k, 12)
    return dt.date(d.year + y, m + 1, 1)


def wilson(k: int, n: int, z: float = 1.96):
    if n == 0:
        return None
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / den
    return [round(max(0.0, c - h) * 100), round(min(1.0, c + h) * 100)]


def share(k: int, n: int) -> dict:
    return {"n": n, "k": k,
            "share_pct": round(100 * k / n) if n else None,
            "wilson_95_pct": wilson(k, n)}


def latest(series: dict, at_or_before: dt.date | None = None):
    keys = [d for d in series if at_or_before is None or d <= at_or_before]
    if not keys:
        return None, None
    d = max(keys)
    return d, series[d]


def fit_logit(x, y, iters: int = 50):
    """Logistic regression by Newton steps (numpy only). x is a list of
    feature rows; an intercept is added. Returns the coefficients."""
    import numpy as np
    X = np.c_[np.ones(len(x)), np.asarray(x, dtype=float)]
    Y = np.asarray(y, dtype=float)
    w = np.zeros(X.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-X @ w))
        W = p * (1 - p)
        H = X.T @ (X * W[:, None]) + 1e-9 * np.eye(X.shape[1])
        step = np.linalg.solve(H, X.T @ (Y - p))
        w = w + step
        if np.max(np.abs(step)) < 1e-10:
            break
    return [float(v) for v in w]


def logistic(w, xs) -> float:
    import math
    z = w[0] + sum(a * b for a, b in zip(w[1:], xs))
    return 1 / (1 + math.exp(-z))


def sahm_gaps(unrate: dict) -> dict:
    """Sahm rule gap: 3-month average unemployment minus its lowest
    3-month average over the prior 12 months (0.5 or more = triggered).
    A missing month (October 2025 was never published) is skipped:
    an average needs 2 of its 3 months and the prior low 9 of 12."""
    avg = {}
    if not unrate:
        return {}
    d, end = min(unrate), max(unrate)
    while d <= end:
        vals = [unrate[m] for m in (add_months(d, -k) for k in range(3)) if m in unrate]
        if len(vals) >= 2 and d in unrate:
            avg[d] = sum(vals) / len(vals)
        d = add_months(d, 1)
    out = {}
    for d, v in avg.items():
        prior = [avg[m] for m in (add_months(d, -k) for k in range(1, 13)) if m in avg]
        if len(prior) >= 9:
            out[d] = v - min(prior)
    return out


def term_spread(macro) -> dict:
    g, t = column(macro, "gs10"), column(macro, "tb3ms")
    return {d: g[d] - t[d] for d in g if d in t}


# ----------------------------------------------------------------------
# 1. recession split and live recession odds
# ----------------------------------------------------------------------

RECESSION_CAVEAT = (
    "The split uses NBER recession dates, which are set long after the "
    "fact: in 2007 the recession was dated a year after it began. It "
    "shows what separated crashes from corrections, not something an "
    "investor could see at the time. The live measures below are the "
    "ones available in real time.")


def recession_block(base: dict, macro) -> dict:
    """Falls of 10% or more split by whether an NBER recession overlapped
    them (peak to new record), the shares that became crashes, and the
    real-time recession signals today with what they imply."""
    usrec = column(macro, "usrec")
    if not usrec:
        raise RuntimeError("no USREC history")
    usrec_last = max(usrec)
    thr = base["as_deep_as_current"]["threshold_pct"]
    rows = []
    for f in base["falls"]:
        a, z = month_of(f["peak_date"]), month_of(f["regain_date"])
        rec = [d for d, v in usrec.items() if a <= d <= z and v == 1]
        rows.append({"peak_date": f["peak_date"], "low_pct": f["low_pct"],
                     "became_crash": f["became_crash"],
                     "recession": bool(rec),
                     "recession_start": str(min(rec)) if rec else None})

    def split(rs):
        r = [x for x in rs if x["recession"]]
        n = [x for x in rs if not x["recession"]]
        return {"with_recession": share(sum(x["became_crash"] for x in r), len(r)),
                "without_recession": share(sum(x["became_crash"] for x in n), len(n))}
    deep = [x for x in rows if x["low_pct"] <= thr]
    out = {"caveat": RECESSION_CAVEAT, "falls": rows,
           "all": split(rows), "as_deep_as_current": split(deep),
           "threshold_pct": thr, "usrec_last": str(usrec_last)}

    # ---- live signals ----
    sig = {}
    gaps = sahm_gaps(column(macro, "unrate"))
    d, v = latest(gaps)
    if d is not None:
        sig["sahm"] = {"month": str(d), "gap": round(v, 2), "triggered": v >= 0.5}
    spread = term_spread(macro)
    d, v = latest(spread)
    if d is not None:
        last24 = [add_months(d, -k) for k in range(0, 24)]
        inv = sorted(m for m in last24 if spread.get(m, 0) < 0)
        x, y = [], []
        for m in sorted(spread):
            t = add_months(m, 12)
            if m >= dt.date(1959, 1, 1) and t in usrec:
                x.append([spread[m]])
                y.append(usrec[t])
        w = fit_logit(x, y)
        sig["curve"] = {"month": str(d), "spread_pp": round(v, 2),
                        "inverted_months_last_24": len(inv),
                        "last_inverted_month": str(inv[-1]) if inv else None,
                        "model_prob_pct": round(100 * logistic(w, [v])),
                        "model": ("Logistic fit of 'in recession 12 months "
                                  "later' on the 10-year minus 3-month "
                                  "Treasury spread, 1959 onward"),
                        "coef": [round(c, 4) for c in w],
                        "fit_months": len(y)}
    d, v = latest(column(macro, "recprob"))
    if d is not None:
        sig["chauvet_piger"] = {"month": str(d), "prob_pct": round(v, 1)}
    claims = column(macro, "claims")
    d, v = latest(claims)
    if d is not None:
        prior = [claims[m] for m in (add_months(d, -k) for k in range(1, 13)) if m in claims]
        if prior:
            lo = min(prior)
            sig["claims"] = {"month": str(d), "level": round(v),
                             "low_12m": round(lo),
                             "above_low_pct": round((v / lo - 1) * 100, 1)}
    out["signals"] = sig

    # ---- what the signals imply for this fall ----
    sd = out["as_deep_as_current"]
    pr = sig.get("curve", {}).get("model_prob_pct")
    if pr is not None and sd["with_recession"]["n"] and sd["without_recession"]["n"]:
        p = pr / 100
        a = sd["with_recession"]["k"] / sd["with_recession"]["n"]
        b = sd["without_recession"]["k"] / sd["without_recession"]["n"]
        out["implied"] = {
            "recession_prob_pct": pr,
            "crash_pct": round(100 * (p * a + (1 - p) * b)),
            "if_recession_pct": round(100 * a),
            "if_no_recession_pct": round(100 * b),
            "note": ("Weights the crash shares for falls as deep as today's "
                     "with and without a recession by the yield-curve "
                     "model's recession odds. Each share rests on about ten "
                     "cases, so read it as a rough guide."),
        }
    return out


# ----------------------------------------------------------------------
# 2. closest past falls
# ----------------------------------------------------------------------

ANALOG_FEATURES = [
    ("cape", "CAPE", "valuation"),
    ("credit_pp", "Baa minus Aaa corporate yield, points", "credit stress"),
    ("curve_pp", "10-year minus 3-month Treasury, points", "yield curve"),
    ("ip_yoy", "Industrial production, % change over 12 months", "economy"),
    ("cpi_yoy", "CPI inflation, % over 12 months", "inflation"),
    ("real_bill", "3-month bill minus CPI inflation, points", "policy"),
    ("eps_yoy", "Trailing earnings, % change over 12 months", "earnings"),
    ("days_to_10", "Trading days from the record to a 10% fall", "speed of the fall"),
]


def _monthly_cols(monthly):
    cols = {}
    for c in ("price_nominal", "cape", "pe_trailing", "cpi"):
        s = monthly.select(["date", c]).drop_nulls(c)
        cols[c] = dict(zip(s["date"].to_list(), s[c].to_list()))
    return cols


def state_at(month: dt.date, mcols: dict, macro) -> dict:
    """The analog features at `month`, each from the latest value at or
    before it (published series lag), None when the series had not
    started or is more than 3 months stale."""
    def at(series, m=month, lag=3):
        d, v = latest(series, m)
        if d is None or d < add_months(m, -lag):
            return None
        return v

    def yoy(series, m=month):
        # latest month with a value a year earlier too (October 2025
        # CPI was never published, so October 2026 has no partner)
        for k in range(0, 4):
            d = add_months(m, -k)
            v, p = series.get(d), series.get(add_months(d, -12))
            if v is not None and p:
                return (v / p - 1) * 100
        return None

    baa, aaa = column(macro, "baa"), column(macro, "aaa")
    gs10, tb = column(macro, "gs10"), column(macro, "tb3ms")
    b, a = at(baa), at(aaa)
    g, t = at(gs10), at(tb)
    cpi_y = yoy(mcols["cpi"])
    eps = {d: mcols["price_nominal"][d] / v for d, v in mcols["pe_trailing"].items()
           if v and d in mcols["price_nominal"]}
    return {
        "cape": at(mcols["cape"]),
        "credit_pp": None if b is None or a is None else b - a,
        "curve_pp": None if g is None or t is None else g - t,
        "ip_yoy": yoy(column(macro, "indpro")),
        "cpi_yoy": cpi_y,
        "real_bill": None if t is None or cpi_y is None else t - cpi_y,
        "eps_yoy": yoy(eps),
    }


def _days_to_10(daily_dates, peak, cross10):
    import bisect
    i = bisect.bisect_left(daily_dates, dt.date.fromisoformat(peak))
    j = bisect.bisect_left(daily_dates, dt.date.fromisoformat(cross10))
    return j - i


def analogs_block(base: dict, monthly, macro, daily, k: int = 5) -> dict:
    """Each past fall's state in the month it first reached 10% below
    its record, today's state at its own 10% month, and the past falls
    closest to today (Euclidean distance on standardized features,
    averaged over the features both have)."""
    import math
    mcols = _monthly_cols(monthly)
    dd = daily["date"].to_list()
    cur = base["current"]
    if not cur.get("in_progress") or not cur.get("cross10_date"):
        raise RuntimeError("no fall of 10% in progress")
    states = []
    for f in base["falls"] + [dict(cur, current=True)]:
        m = month_of(f["cross10_date"])
        st = state_at(m, mcols, macro)
        st["days_to_10"] = _days_to_10(dd, f["peak_date"], f["cross10_date"])
        states.append({"peak_date": f["peak_date"], "cross10_date": f["cross10_date"],
                       "month": str(m), "low_pct": f["low_pct"],
                       "became_crash": f.get("became_crash"),
                       "current": bool(f.get("current")), "state": st})
    keys = [k_ for k_, _l, _g in ANALOG_FEATURES]
    scale = {}
    for key in keys:
        vals = [s["state"][key] for s in states if s["state"][key] is not None]
        mu = sum(vals) / len(vals)
        sd = (sum((v - mu) ** 2 for v in vals) / (len(vals) - 1)) ** 0.5
        scale[key] = (mu, sd or 1.0)
    today = states[-1]
    out_rows = []
    for s in states[:-1]:
        diffs, used = [], []
        for key in keys:
            a, b = s["state"][key], today["state"][key]
            if a is None or b is None:
                continue
            diffs.append(((a - b) / scale[key][1]) ** 2)
            used.append(key)
        dist = math.sqrt(sum(diffs) / len(diffs)) if len(diffs) >= 4 else None
        # which features differ most, for the page's "closest on" line
        out_rows.append(dict(s, distance=None if dist is None else round(dist, 3),
                             features_used=used))
    ranked = sorted((r for r in out_rows if r["distance"] is not None),
                    key=lambda r: r["distance"])
    top = ranked[:k]
    for r in top:
        z = {key: abs(r["state"][key] - today["state"][key]) / scale[key][1]
             for key in r["features_used"]}
        r["closest_on"] = sorted(z, key=z.get)[:3]
        r["furthest_on"] = sorted(z, key=z.get, reverse=True)[:2]
    def rnd(st):
        return {k_: (None if v is None else round(v, 2)) for k_, v in st.items()}
    for r in out_rows:
        r["state"] = rnd(r["state"])
    return {
        "features": [{"key": k_, "label": l, "group": g} for k_, l, g in ANALOG_FEATURES],
        "today": {"month": today["month"], "cross10_date": today["cross10_date"],
                  "state": rnd(today["state"])},
        "closest": [r["peak_date"] for r in top],
        "closest_crashes": sum(bool(r["became_crash"]) for r in top),
        "falls": out_rows,
        "method": ("Each fall is described in the month it first closed 10% "
                   "below its record, using the latest published value of "
                   "each measure. Every measure is scaled by its spread "
                   "across the 27 falls, and the distance is the root mean "
                   "square difference over the measures both falls have "
                   "(at least four)."),
    }


# ----------------------------------------------------------------------
# 3. warning signs, each tested on the past falls
# ----------------------------------------------------------------------

def _realized_vol(closes, i, n):
    """Annualized standard deviation of the n daily log returns ending
    at index i (None without enough history)."""
    import math
    if i - n < 0:
        return None
    r = [math.log(closes[j] / closes[j - 1]) for j in range(i - n + 1, i + 1)]
    mu = sum(r) / n
    return (sum((x - mu) ** 2 for x in r) / (n - 1)) ** 0.5 * math.sqrt(252) * 100


def warning_values(month: dt.date, day: dt.date, mcols, macro, daily_dates,
                   daily_closes, margin) -> dict:
    """Raw values behind each warning sign at a fall's 10% mark."""
    import bisect

    def at(series, m=month, lag=3):
        d, v = latest(series, m)
        return None if d is None or d < add_months(m, -lag) else v

    def change(series, months_back, m=month):
        d, v = latest(series, m)
        if d is None or d < add_months(m, -3):
            return None
        p = series.get(add_months(d, -months_back))
        return None if p is None else v - p

    baa, aaa = column(macro, "baa"), column(macro, "aaa")
    credit = {d: baa[d] - aaa[d] for d in baa if d in aaa}
    spread = term_spread(macro)
    tb = column(macro, "tb3ms")
    eps = {d: mcols["price_nominal"][d] / v for d, v in mcols["pe_trailing"].items()
           if v and d in mcols["price_nominal"]}
    eps_d, eps_v = latest(eps, month)
    eps_prev = eps.get(add_months(eps_d, -12)) if eps_d else None
    gaps = sahm_gaps(column(macro, "unrate"))
    ip = column(macro, "indpro")
    ip_d, ip_v = latest(ip, month)
    ip_prev = ip.get(add_months(ip_d, -12)) if ip_d else None
    i = bisect.bisect_right(daily_dates, day) - 1
    v21, v63 = _realized_vol(daily_closes, i, 21), _realized_vol(daily_closes, i, 63)
    window = [add_months(month, -k) for k in range(0, 18)]
    inv_known = any(m in spread for m in window)
    md, mv = latest(margin, month) if margin else (None, None)
    mprev = margin.get(add_months(md, -12)) if md else None
    return {
        "credit_widening": change(credit, 6),
        "curve_inverted_18m": (any(spread.get(m, 1) < 0 for m in window)
                               if inv_known else None),
        "eps_yoy": None if not eps_prev else (eps_v / eps_prev - 1) * 100,
        "sahm": at(gaps),
        "ip_yoy": None if not ip_prev else (ip_v / ip_prev - 1) * 100,
        "bill_change_12m": change(tb, 12),
        "vol_ratio": None if not v21 or not v63 else v21 / v63,
        "cape": at(mcols["cape"]),
        "margin_yoy": (None if not mprev or md < add_months(month, -3)
                       else (mv / mprev - 1) * 100),
    }


# key, label, rule text, test on the value (None = not available)
WARNING_SIGNS = [
    ("credit_widening", "Credit spreads widening",
     "Baa minus Aaa corporate yield up 0.2 points or more over 6 months",
     lambda v: v >= 0.2),
    ("curve_inverted_18m", "Yield curve inverted recently",
     "10-year Treasury below the 3-month bill in any of the last 18 months",
     lambda v: bool(v)),
    ("eps_yoy", "Earnings falling",
     "Trailing 12-month earnings below a year earlier",
     lambda v: v < 0),
    ("sahm", "Unemployment rising",
     "Sahm rule gap of 0.3 points or more",
     lambda v: v >= 0.3),
    ("ip_yoy", "Industry shrinking",
     "Industrial production below a year earlier",
     lambda v: v < 0),
    ("bill_change_12m", "Rates up sharply",
     "3-month bill rate up 1 point or more over 12 months",
     lambda v: v >= 1.0),
    ("vol_ratio", "Short-term volatility above longer-term",
     "1-month realized volatility at least 1.2 times the 3-month",
     lambda v: v >= 1.2),
    ("cape", "Very high valuation",
     "CAPE of 30 or more",
     lambda v: v >= 30),
    ("margin_yoy", "Margin debt surging",
     "Margin debt up 25% or more over 12 months (FINRA, from 1998)",
     lambda v: v >= 25),
]


def load_margin(repo: Path) -> dict:
    p = Path(repo) / "data" / "pulse" / "firmwide" / "margin_debt.csv"
    if not p.exists():
        return {}
    df = pl.read_csv(p, try_parse_dates=True)
    return {month_of(d): float(v) for d, v in zip(df["date"].to_list(), df["value"].to_list())
            if v is not None}


def warnings_block(base: dict, monthly, macro, daily, margin: dict) -> dict:
    """Each warning sign: on or off at every past fall's 10% mark, the
    share of falls that became crashes when it was on and when it was
    off, how many crashes it caught, and whether it is on today."""
    mcols = _monthly_cols(monthly)
    dd = daily["date"].to_list()
    dc = daily["close"].to_list()
    cur = base["current"]
    if not cur.get("in_progress") or not cur.get("cross10_date"):
        raise RuntimeError("no fall of 10% in progress")
    falls = base["falls"]
    vals = []
    for f in falls + [cur]:
        day = dt.date.fromisoformat(f["cross10_date"])
        vals.append(warning_values(month_of(day), day, mcols, macro, dd, dc, margin))
    today = vals[-1]
    signs = []
    for key, label, rule, test in WARNING_SIGNS:
        on, off = [], []
        for f, v in zip(falls, vals[:-1]):
            if v[key] is None:
                continue
            (on if test(v[key]) else off).append(f)
        crashes = [f for f in on + off if f["became_crash"]]
        tv = today[key]
        signs.append({
            "key": key, "label": label, "rule": rule,
            "today_value": (None if tv is None else
                            tv if isinstance(tv, bool) else round(tv, 2)),
            "today_on": None if tv is None else bool(test(tv)),
            "when_on": share(sum(f["became_crash"] for f in on), len(on)),
            "when_off": share(sum(f["became_crash"] for f in off), len(off)),
            "caught": {"k": sum(f["became_crash"] for f in on), "n": len(crashes)},
            "tested_falls": len(on) + len(off),
            "on_at": [f["peak_date"] for f in on],
        })
    signs.sort(key=lambda s: (-(s["when_on"]["share_pct"] or 0)
                              if s["when_on"]["n"] >= 3 else 1, s["key"]))
    return {
        "signs": signs,
        "today": {"cross10_date": cur["cross10_date"],
                  "on": [s["key"] for s in signs if s["today_on"]],
                  "off": [s["key"] for s in signs if s["today_on"] is False]},
        "method": ("Each sign is read in the month a fall first closed 10% "
                   "below its record (the day itself for volatility), from "
                   "the latest published value. 'Crashes when on' counts the "
                   "falls that went on to a 20% crash among those where "
                   "the sign was on; 'crashes it caught' counts the "
                   "crashes where it was on. Trailing earnings stand in for analyst earnings "
                   "revisions, which have no free long history, and 1-month "
                   "against 3-month realized volatility stands in for the "
                   "VIX futures curve, which starts in 2004."),
    }


# ---------------------------------------------------------------------
# Policy backdrop at each charted crisis's peak

def _yoy(series: dict, m: dt.date):
    for k in range(0, 4):
        d = add_months(m, -k)
        v, p = series.get(d), series.get(add_months(d, -12))
        if v is not None and p:
            return (v / p - 1) * 100
    return None


def _stance(change):
    if change is None:
        return None
    return "raising" if change >= 0.5 else "cutting" if change <= -0.5 else "steady"


def _r(v, n=2):
    return None if v is None else round(v, n)


def backdrop_block(rep: dict, monthly, macro) -> dict:
    """The policy backdrop at each charted crisis's market peak: where
    the policy rate was and which way it had moved over the year
    before, inflation and the real rate, unemployment, the federal
    deficit, and what the Fed and the budget did in the year after."""
    mcols = _monthly_cols(monthly)
    ff, tb = column(macro, "fedfunds"), column(macro, "tb3ms")
    un, deficit = column(macro, "unrate"), column(macro, "deficit_gdp")
    rec = column(macro, "usrec")
    last_macro = max((latest(ff)[0] or dt.date.min), (latest(tb)[0] or dt.date.min))

    def at(series, m, lag=3):
        d, v = latest(series, m)
        return None if d is None or d < add_months(m, -lag) else v

    rows = []
    for ep in rep["episodes"]:
        m = month_of(ep["peak_date"])
        cur = ep.get("status") == "incomplete"
        name, rate = ("fed_funds", ff) if at(ff, m) is not None else (
            ("bill_3m", tb) if at(tb, m) is not None else (None, {}))
        r0 = at(rate, m) if name else None
        before = at(rate, add_months(m, -12)) if name else None
        after_m = add_months(m, 12)
        after_end = min(after_m, last_macro) if cur else after_m
        after = at(rate, after_end, lag=1) if name else None
        cpi = _yoy(mcols["cpi"], m)
        u0 = at(un, m)
        u1 = at(un, after_end, lag=1)
        # the last fiscal year finished by the peak (US fiscal years
        # end in September, June before 1977), so a crisis's own
        # response is not in it
        fy = m.year if m.month >= (6 if m.year < 1977 else 9) else m.year - 1
        d_year, d0 = latest(deficit, dt.date(fy, 1, 1))
        d_next = deficit.get(dt.date(d_year.year + 1, 1, 1)) if d_year else None
        rec_months = [d for d, v in rec.items()
                      if v and m <= d <= add_months(m, 12)]
        rows.append({
            "id": ep["id"], "label": ep["label"], "short": ep["short"],
            "peak_date": ep["peak_date"], "current": cur,
            "rate_series": name,
            "rate_at_peak": _r(r0),
            "rate_change_year_before": _r(None if r0 is None or before is None else r0 - before),
            "fed_before": _stance(None if r0 is None or before is None else r0 - before),
            "rate_change_after": _r(None if r0 is None or after is None else after - r0),
            "fed_after": _stance(None if r0 is None or after is None else after - r0),
            "after_through": str(after_end) if name else None,
            "cpi_yoy": _r(cpi, 1),
            "real_rate": _r(None if r0 is None or cpi is None else r0 - cpi, 1),
            "unrate": _r(u0, 1),
            "unrate_change_after": _r(None if u0 is None or u1 is None else u1 - u0, 1),
            # FRED's surplus share; a deficit is negative there
            "deficit_pct_gdp": _r(None if d0 is None else -d0, 1),
            "deficit_year": d_year.year if d_year else None,
            "deficit_change_next_year": _r(None if d0 is None or d_next is None or cur
                                           else -(d_next - d0), 1),
            "recession_within_12m": bool(rec_months) if not cur else None,
        })
    now = next(r for r in rows if r["current"])
    past = [r for r in rows if not r["current"]]

    def count(key, cmp):
        vals = [r for r in past if r[key] is not None]
        return {"k": sum(cmp(r[key], now[key]) for r in vals), "n": len(vals)} \
            if now[key] is not None else None

    return {
        "rows": rows,
        "today": {
            "deficit_larger_before": count("deficit_pct_gdp", lambda a, b: a >= b),
            "real_rate_higher_before": count("real_rate", lambda a, b: a >= b),
            "inflation_higher_before": count("cpi_yoy", lambda a, b: a >= b),
        },
        "method": ("Read at each crisis's market-peak month from the latest "
                   "published value. The policy rate is the federal funds rate "
                   "from 1954 and the 3-month Treasury bill before that (1934 "
                   "on); 1929 has neither. The Fed raising or cutting means "
                   "the rate moved half a point or more over the year; the "
                   "real rate is that rate less consumer-price inflation over "
                   "the past year. The deficit is the federal deficit as a "
                   "share of GDP in the last fiscal year finished by the peak "
                   "(FRED FYFSGDA188S; fiscal years end in September, June before 1977), and the "
                   "change is to the fiscal year after it. For today it is the "
                   "latest fiscal year published."),
    }
