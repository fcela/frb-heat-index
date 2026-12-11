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
