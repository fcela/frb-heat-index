"""Build the market-pulse dataset.

Fetches every live indicator (status live / live-proxy / live-experimental),
validates, and writes:
  data/pulse/<segment>/<indicator>.csv   (date,value[,contract|bank])
  data/pulse/_meta.json                  (per-indicator sourcing metadata)
  docs/data/pulse/_meta.json             (verbatim copy of the above, for
                                          the live site — data/ at the repo
                                          root is not published)
  docs/data/pulse.json                   (site bundle)

Indicators with multiple sub-series (cftc_cot, etf_dislocation,
earnings_calls) are stored in long format with a group column.

JSON outputs are sanitized: NaN/Inf -> null, strict parse check (the NaN
outage lesson). Run: python3 -m src.pulse.build_pulse [--incremental]
"""

import argparse
import datetime as dt
import json
import math
import sys
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.pulse import finra, fred
from src.pulse import (
    sofr_iorb,
    on_rrp,
    dealer_fails,
    cftc_cot,
    treasury_basis,
    etf_dislocation,
    wti_calendar_spread,
    insider_selling,
    htm_unrealized,
    n_mfp,
    fhlb,
    earnings_calls,  # noqa: F401  (scoring framework; see _earnings_calls_seed)
    cds_bond_basis,
    xccy_basis,
    ipo_pipeline,
    hy_issuance,
    move_index,
    put_call,
    equity_issuance,
    fund_flows,
    cp_ois,
    fra_ois,
    dealer_cds,
    ma_announced,
    sf_news_sentiment,
    gpr_threats,
    manual_feeds,
    cpi_yoy,
    sovereign,
    bdc_stress,
    ofr_fsi,
    srf,
)
from src.pulse.segments import SEGMENTS, FETCHABLE_STATUSES, all_indicators

REPO = Path(__file__).resolve().parents[2]
PULSE_DIR = REPO / "data" / "pulse"
SITE_JSON = REPO / "docs" / "data" / "pulse.json"
SITE_META = REPO / "docs" / "data" / "pulse" / "_meta.json"


def sanitize_records(records: list[dict]) -> list[dict]:
    """Map NaN/Inf floats to None so JSON stays strictly valid."""
    out = []
    for r in records:
        v = r.get("value")
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            r = dict(r, value=None)
        out.append(r)
    return out


def strict_json(obj) -> str:
    """Serialize with NaN rejected loudly (fail-closed)."""
    return json.dumps(obj, allow_nan=False)


def write_indicator_csv(seg: str, key: str, df: pl.DataFrame) -> Path:
    d = PULSE_DIR / seg
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{key}.csv"
    cols = ["date", "value"] + [c for c in df.columns if c not in ("date", "value")]
    df.select(cols).write_csv(p)
    return p


def load_existing(seg: str, key: str) -> pl.DataFrame | None:
    p = PULSE_DIR / seg / f"{key}.csv"
    if not p.exists():
        return None
    df = pl.read_csv(p)
    df = df.with_columns(pl.col("date").str.to_date())
    return df


def merge_incremental(old: pl.DataFrame | None, new: pl.DataFrame) -> pl.DataFrame:
    if old is None or old.height == 0:
        return new
    # Long-format frames (date,value + group column) must share column order.
    if set(old.columns) == set(new.columns):
        new = new.select(old.columns)
    group_cols = [c for c in new.columns if c not in ("date", "value")]
    combined = pl.concat([old, new]).unique(
        ["date"] + group_cols, keep="last"
    ).sort(["date"] + group_cols)
    return combined


def detect_history_rewrites(old: pl.DataFrame | None, new: pl.DataFrame,
                            tol_rel: float = 0.02, tol_abs: float = 0.05) -> list[dict]:
    """Compare a fresh fetch against stored history on overlapping dates.

    Returns one entry per date whose stored value the fresh fetch would
    change by more than max(tol_rel * |old|, tol_abs). Small routine
    revisions (e.g. NFCI's weekly restatement, ~0.01 on a ~1.0 index) pass;
    WTI-scale corruption (Oct 2026: stored 98.73 vs source 94.99) flags.

    This catches rewrites of already-stored dates only. Wrong values on
    genuinely new dates cannot be caught from one source alone — that case
    needs a second source, not a bigger tolerance.
    """
    if old is None or old.height == 0 or new.height == 0:
        return []
    group_cols = [c for c in new.columns if c not in ("date", "value")]
    j = old.join(new, on=["date"] + group_cols, suffix="_new")
    out = []
    for r in j.iter_rows(named=True):
        o, n = r["value"], r["value_new"]
        if o is None or n is None:
            continue
        if abs(n - o) > max(tol_rel * abs(o), tol_abs):
            rec = {"date": str(r["date"]), "old": o, "new": n}
            for g in group_cols:
                rec[g] = r[g]
            out.append(rec)
    return out


def _earnings_calls_seed() -> pl.DataFrame:
    """v1 seed for the earnings-call credit-language indicator.

    The fetcher module ships the scoring framework (score_transcript) and a
    verified Q3-2026 calibration point in its docstring: JPM 7.6 / BAC 11.6 /
    WFC 8.9 per 10k words. No transcript harvester ships with v1, so the
    indicator builds with the verified seed until the harvester exists.
    """
    return pl.DataFrame({
        "date": ["2026-09-30", "2026-09-30", "2026-09-30"],
        "bank": ["JPM", "BAC", "WFC"],
        "value": [7.6, 11.6, 8.9],
    }).with_columns(pl.col("date").str.to_date())


def fetch_indicator(ind_key: str, ind: dict) -> pl.DataFrame:
    if "fred_id" in ind:
        return fred.fetch_fred_csv(ind["fred_id"])
    if ind_key == "cpi_yoy":
        return cpi_yoy.fetch_cpi_yoy("CPIAUCSL")
    if ind_key == "cpi_core_yoy":
        return cpi_yoy.fetch_cpi_yoy("CPILFESL")
    if ind_key == "mbs_spread":
        a = fred.fetch_fred_csv("OBMMIC30YF").rename({"value": "mort"})
        b = fred.fetch_fred_csv("DGS30").rename({"value": "tsy"})
        return a.join(b, on="date", how="inner").with_columns(
            (pl.col("mort") - pl.col("tsy")).alias("value")
        ).select("date", "value")
    if ind_key == "margin_debt":
        return finra.fetch_margin_debt()
    if ind_key == "sofr_iorb":
        return sofr_iorb.fetch_sofr_iorb_spread()
    if ind_key == "on_rrp":
        return on_rrp.fetch_on_rrp()
    if ind_key == "srf_usage":
        return srf.fetch_srf_usage()
    if ind_key == "dealer_fails":
        return dealer_fails.fetch_fails_to_deliver()
    if ind_key == "fhlb":
        # quarters_back=5: the CFR URL pattern reaches back to 2025Q2;
        # older reports live under different paths the fetcher does not chase.
        return fhlb.fetch_advances(quarters_back=5)
    if ind_key == "treasury_basis":
        return treasury_basis.fetch_treasury_cash_futures_basis()
    if ind_key == "xccy_basis":
        return xccy_basis.fetch_xccy_basis()
    if ind_key == "cftc_cot":
        return cftc_cot.fetch_spec_net_zscores()
    if ind_key == "etf_dislocation":
        lqd = etf_dislocation.fetch_lqd_dislocation().with_columns(
            pl.lit("LQD").alias("contract")
        )
        hyg = etf_dislocation.fetch_hyg_dislocation().with_columns(
            pl.lit("HYG").alias("contract")
        )
        return pl.concat([lqd, hyg]).sort(["contract", "date"])
    if ind_key == "cds_bond_basis":
        return cds_bond_basis.fetch_ebp()
    if ind_key == "insider_selling":
        return insider_selling.fetch_bank_insider_selling()
    if ind_key == "htm_unrealized":
        return htm_unrealized.fetch_htm_unrealized()
    if ind_key == "n_mfp":
        return n_mfp.fetch_concentration()
    if ind_key == "earnings_calls":
        return _earnings_calls_seed()
    if ind_key == "wti_calendar_spread":
        return wti_calendar_spread.fetch_wti_calendar_spread()
    if ind_key == "ipo_pipeline":
        # Full backfill on first run (quarters_back=None); cheap 4-quarter
        # refresh once a CSV exists. Default quarters_back=4 would truncate
        # history on a fresh build.
        old = load_existing("ib", "ipo_pipeline")
        if old is None or old.height == 0:
            return ipo_pipeline.fetch_ipo_pipeline(quarters_back=None)
        return ipo_pipeline.fetch_ipo_pipeline()
    if ind_key == "hy_issuance":
        # Same pattern: full PDF history on first run, 8-quarter walk-back
        # on refresh.
        old = load_existing("ib", "hy_issuance")
        if old is None or old.height == 0:
            return hy_issuance.fetch_hy_issuance_history()
        return hy_issuance.fetch_hy_issuance()
    if ind_key == "move_index":
        return move_index.fetch_move_index_proxy()
    if ind_key == "put_call":
        # Incremental scrape: the frozen CSV covers 2006->2019, so only
        # scrape daily pages after the last committed date (~17 min for a
        # full backfill; seconds for a refresh).
        old = load_existing("equities", "put_call")
        since = old["date"].max() if old is not None and old.height else None
        return put_call.fetch_put_call(scrape_since=since)
    if ind_key == "equity_issuance":
        return equity_issuance.fetch_equity_issuance()
    if ind_key == "fund_flows":
        return fund_flows.fetch_fund_flows()
    if ind_key == "cp_ois":
        return cp_ois.fetch_cp_ois()
    if ind_key == "fra_ois":
        return fra_ois.fetch_fra_ois()
    if ind_key == "ofr_fsi":
        return ofr_fsi.fetch_ofr_fsi()
    if ind_key == "dealer_cds":
        return dealer_cds.fetch_dealer_cds()
    if ind_key == "ma_announced":
        return ma_announced.fetch_ma_announced()
    if ind_key == "news_sentiment":
        return sf_news_sentiment.fetch_news_sentiment()
    if ind_key == "gpr_threats":
        return gpr_threats.fetch_gpr_threats()
    if ind_key == "fiscal_crossover_actual":
        return sovereign.fetch_cbo_crossover("actual")
    if ind_key == "fiscal_crossover_projection":
        return sovereign.fetch_cbo_crossover("projection")
    if ind_key == "bill_share_marketable":
        return sovereign.fetch_bill_share()
    if ind_key == "marketable_wam":
        return sovereign.fetch_marketable_wam()
    if ind_key == "auction_indirect_share":
        return sovereign.fetch_auction_monthly()["indirect_share"]
    if ind_key == "auction_dispersion":
        return sovereign.fetch_auction_monthly()["dispersion_bp"]
    if ind_key == "foreign_holder_share":
        foreign = fred.fetch_fred_csv("FDHBFIN").rename({"value": "foreign_bil"})
        public = fred.fetch_fred_csv("FYGFDPUN").rename({"value": "public_mil"})
        return foreign.join(public, on="date", how="inner").with_columns(
            (pl.col("foreign_bil") * 1000.0 / pl.col("public_mil") * 100.0)
            .alias("value")
        ).select("date", "value").sort("date")
    if ind_key == "bdc_private_credit_stress":
        # Latest common quarter only; the committed CSV carries the
        # seeded history and the incremental build merges into it. A
        # fresh build with no CSV backfills from 2023Q4 (each quarter
        # also reads the filing four quarters earlier for PIK seasoning,
        # so this is the slowest fetcher on the page by design).
        old = load_existing("firmwide", "bdc_private_credit_stress")
        if old is None or old.height == 0:
            latest = bdc_stress.latest_common_quarter()
            return bdc_stress.fetch_bdc_stress_history("2023-12-31", latest)
        return bdc_stress.fetch_bdc_stress()
    if ind_key in ("cmi", "cfo_optimism"):
        # Manual feeds: hand-maintained CSVs in data/pulse/manual/ with a
        # documented update procedure (see README there). Validation is
        # fail-closed on provenance.
        return manual_feeds.fetch_manual_series(ind_key)
    raise RuntimeError(f"no fetcher for {ind_key}")


def validate_frame(df: pl.DataFrame, ind_key: str) -> None:
    if "date" not in df.columns or "value" not in df.columns:
        raise RuntimeError(f"{ind_key}: fetcher must return date/value columns")
    if df.height == 0:
        raise RuntimeError(f"{ind_key}: fetcher returned no rows")
    bad = df.filter(~pl.col("value").is_finite())
    if bad.height:
        raise RuntimeError(f"{ind_key}: {bad.height} non-finite values")


def _load_prev_meta() -> dict:
    """Per-indicator entries of the previous build's _meta.json, or {}.

    Used only to carry the honest fetched_at_utc of last good data when
    a fetch fails; a missing or unreadable previous meta means the
    carried-forward entry simply omits fetched_at_utc.
    """
    try:
        prev = json.loads((PULSE_DIR / "_meta.json").read_text())
        return prev.get("indicators", {})
    except Exception:
        return {}


def frame_entry(df: pl.DataFrame, fetched_at: str | None) -> tuple[dict, list]:
    """Meta fields + site records for a frame (fresh or carried-forward).

    ``fetched_at`` is when the frame's data was fetched: the build time
    for a fresh fetch, the previous build's fetched_at_utc for
    carried-forward data, None when unknown (the key is then omitted
    rather than fabricated).
    """
    group_cols = [c for c in df.columns if c not in ("date", "value")]
    last_date = str(df["date"].max())
    first_date = str(df["date"].min())
    updates: dict = {}
    if group_cols:
        gcol = group_cols[0]
        labels = sorted(df[gcol].unique().to_list())
        last_rows = df.filter(pl.col("date") == df["date"].max())
        updates.update({
            "group_by": gcol,
            "subseries": labels,
            "last_observation": last_date,
            "last_value": {
                r[gcol]: r["value"] for r in
                last_rows.select(gcol, "value").iter_rows(named=True)
            },
            "n_observations": df.height,
            "first_observation": first_date,
        })
        records = sanitize_records([
            {"date": str(r["date"]), gcol: r[gcol], "value": r["value"]}
            for r in df.iter_rows(named=True)
        ])
    else:
        last = df.tail(1).row(0)
        updates.update({
            "last_observation": str(last[0]),
            "last_value": last[1],
            "n_observations": df.height,
            "first_observation": str(df.head(1).row(0)[0]),
        })
        records = sanitize_records(
            [{"date": str(d), "value": v} for d, v in df.iter_rows()]
        )
    if fetched_at is not None:
        updates["fetched_at_utc"] = fetched_at
    return updates, records


def _quarter_start(d: dt.date) -> dt.date:
    return dt.date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)


def _add_months(d: dt.date, months: int) -> dt.date:
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    return dt.date(y, m, 1)


def quarterly_carry_is_current(frequency: str, last_observation,
                               today: dt.date) -> bool:
    """True when carried quarterly data is the latest published quarter.

    Quarterly sources publish roughly two months after quarter-end, so
    the latest observation expected by ``today`` is the newest quarter
    whose start is at least five months back (three months of quarter
    plus the publication lag). Observations may be dated at quarter
    start (2026-07-01) or quarter end (2026-09-30); both normalize to
    their quarter. Non-quarterly frequencies never qualify: a failed
    daily/weekly/monthly fetch means the data really is behind.
    """
    if not frequency.lower().startswith("quarterly"):
        return False
    if isinstance(last_observation, str):
        last_observation = dt.date.fromisoformat(last_observation)
    if not isinstance(last_observation, dt.date):
        return False
    expected = _quarter_start(today)
    while _add_months(expected, 5) > today:
        expected = _add_months(expected, -3)
    return _quarter_start(last_observation) >= expected


def build(incremental: bool = False) -> dict:
    meta_indicators = {}
    site_segments = []
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    prev_meta = _load_prev_meta()

    for seg_key, seg in SEGMENTS.items():
        site_inds = []
        for ind_key, ind in seg["indicators"].items():
            entry = {
                "key": ind_key,
                "title": ind["title"],
                "why": ind["why"],
                "source": ind["source"],
                # Provenance block (PR #36 standard): canonical link,
                # series identifier, one-line definition. Emitted for
                # every indicator; empty string where not applicable
                # (never fabricated — see segments.py).
                "source_url": ind.get("source_url", ""),
                "series_id": ind.get("series_id", ""),
                "definition": ind.get("definition", ""),
                "frequency": ind["frequency"],
                "status": ind["status"],
                "note": ind.get("note", ""),
                "unit": ind.get("unit", ""),
            }
            if ind["status"] not in FETCHABLE_STATUSES:
                entry.update({"last_observation": None, "n_observations": 0})
                meta_indicators[f"{seg_key}/{ind_key}"] = entry
                site_inds.append({**entry, "series": []})
                continue
            try:
                df = fetch_indicator(ind_key, ind)
                validate_frame(df, ind_key)
                if incremental:
                    old = load_existing(seg_key, ind_key)
                    rewrites = detect_history_rewrites(old, df)
                    if rewrites:
                        entry["history_rewrites"] = rewrites
                    df = merge_incremental(old, df)
                    validate_frame(df, ind_key)
                write_indicator_csv(seg_key, ind_key, df)
                updates, records = frame_entry(df, fetched_at=now)
                entry.update(updates)
                # Strict check on the actual payload.
                strict_json(records)
                site_inds.append({**entry, "series": records})
            except Exception as e:
                entry.update({
                    "status": "error",
                    "error": str(e)[:200],
                })
                # Methodology: a failed fetch marks the indicator error
                # and keeps the last good data — never silently dropped.
                # The stored CSV is untouched by a failed fetch, so serve
                # it with its honest fetched_at_utc from the previous
                # meta; only an indicator with no stored history at all
                # ships empty. (Dec 7, 2026: the MSPD fetch failed and
                # both sovereign indicators shipped nulls although their
                # CSVs still held verified-correct values.)
                try:
                    old = load_existing(seg_key, ind_key)
                except Exception:
                    old = None
                carried = False
                if old is not None and old.height > 0:
                    try:
                        validate_frame(old, ind_key)
                        prev = prev_meta.get(f"{seg_key}/{ind_key}", {})
                        updates, records = frame_entry(
                            old, fetched_at=prev.get("fetched_at_utc"))
                        entry.update(updates)
                        # Recorded history rewrites are provenance of
                        # the carried data; a failed fetch must not
                        # erase them (2026-12-14: the HTM entry lost
                        # its 72 recorded pre-2012 rewrites).
                        if prev.get("history_rewrites"):
                            entry["history_rewrites"] = (
                                prev["history_rewrites"])
                        # A quarterly series whose carried observation
                        # is still the latest published quarter is not
                        # in error — no new print exists to miss. Keep
                        # it live and record the fetch failure
                        # separately, instead of dropping the live
                        # count over a blocked fetch of data that is
                        # already current (2026-12-14: FDIC Akamai
                        # denial flipped HTM unrealized losses to
                        # error although Q3 2026 was the latest QBP).
                        if quarterly_carry_is_current(
                                ind["frequency"],
                                entry.get("last_observation"),
                                dt.date.today()):
                            entry["status"] = ind["status"]
                            entry["fetch_error"] = entry.pop("error")
                            entry["fetch_failed_at_utc"] = now
                        strict_json(records)
                        site_inds.append({**entry, "series": records})
                        carried = True
                    except Exception:
                        pass
                if not carried:
                    entry.update({
                        "last_observation": None,
                        "n_observations": 0,
                    })
                    site_inds.append({**entry, "series": []})
            meta_indicators[f"{seg_key}/{ind_key}"] = entry

        site_segments.append({
            "key": seg_key,
            "title": seg["title"],
            "subtitle": seg["subtitle"],
            "indicators": site_inds,
        })

    meta = {
        "built_at_utc": now,
        "incremental": incremental,
        "n_indicators": len(meta_indicators),
        "n_live": sum(1 for v in meta_indicators.values()
                      if v["status"] in FETCHABLE_STATUSES),
        "n_pending": sum(1 for v in meta_indicators.values()
                         if v["status"] == "pending-sourcing"),
        "n_error": sum(1 for v in meta_indicators.values()
                       if v["status"] == "error"),
        "indicators": meta_indicators,
    }
    (PULSE_DIR / "_meta.json").write_text(strict_json(meta) + "\n")
    # Publish the same file under the site tree, so the methodology's
    # failure-policy reference resolves on the live site.
    SITE_META.parent.mkdir(parents=True, exist_ok=True)
    SITE_META.write_text(strict_json(meta) + "\n")

    site = {"meta": {"built_at_utc": now}, "segments": site_segments}
    SITE_JSON.write_text(strict_json(site) + "\n")
    # Final strict parse of exactly what the site will serve.
    json.loads(SITE_JSON.read_text())
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--incremental", action="store_true")
    args = ap.parse_args()
    meta = build(incremental=args.incremental)
    print(f"live: {meta['n_live']}/{meta['n_indicators']}  "
          f"pending: {meta['n_pending']}  errors: {meta['n_error']}")
    for k, v in meta["indicators"].items():
        if v["status"] in FETCHABLE_STATUSES:
            print(f"  {k}: {v['n_observations']} obs, last {v['last_observation']}")
        else:
            print(f"  {k}: {v['status']}")
