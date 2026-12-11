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
