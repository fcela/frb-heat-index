"""Regression tests for the market-pulse build.

Run: python3 tests/test_pulse.py (no pytest needed).
"""

import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import src.pulse.build_pulse as build_pulse
from src.pulse.build_pulse import (
    detect_history_rewrites,
    merge_incremental,
    sanitize_records,
    strict_json,
)
import polars as pl
from src.pulse.segments import SEGMENTS, FETCHABLE_STATUSES, all_indicators

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures" / "pulse"


def test_sanitize_nan_inf():
    recs = [
        {"date": "2026-01-01", "value": 1.5},
        {"date": "2026-01-02", "value": float("nan")},
        {"date": "2026-01-03", "value": float("inf")},
        {"date": "2026-01-04", "value": float("-inf")},
        {"date": "2026-01-05", "value": None},
    ]
    out = sanitize_records(recs)
    assert out[0]["value"] == 1.5
    for r in out[1:]:
        assert r["value"] is None, r
    # Strict serialization must not raise and must not contain NaN literals.
    s = strict_json(out)
    assert "NaN" not in s and "Infinity" not in s
    parsed = json.loads(s)
    assert parsed[1]["value"] is None
    print("ok test_sanitize_nan_inf")


def test_strict_json_rejects_nan():
    try:
        strict_json([{"v": float("nan")}])
    except ValueError:
        print("ok test_strict_json_rejects_nan")
        return
    raise AssertionError("strict_json did not reject NaN")


def test_segments_complete():
    # Every indicator has the fields the site needs; none silently dropped.
    n = 0
    for seg_key, ind_key, ind in all_indicators():
        for f in ("title", "why", "source", "frequency", "status"):
            assert f in ind, f"{seg_key}/{ind_key} missing {f}"
        assert ind["status"] in FETCHABLE_STATUSES + ("pending-sourcing",), ind_key
        n += 1
    assert n == 69, f"expected 69 indicators, got {n}"
    assert len(SEGMENTS) == 12
    fetchable = sum(1 for _, _, i in all_indicators() if i["status"] in FETCHABLE_STATUSES)
    assert fetchable == 67, f"expected 67 fetchable, got {fetchable}"
    print(f"ok test_segments_complete ({n} indicators, {fetchable} fetchable)")


def test_site_json_parses_strictly():
    p = Path(__file__).resolve().parents[1] / "docs" / "data" / "pulse.json"
    assert p.exists(), "docs/data/pulse.json missing — run build_pulse first"
    raw = p.read_text()
    assert "NaN" not in raw, "bare NaN literal in site JSON"
    d = json.loads(raw)
    assert "segments" in d and len(d["segments"]) == 12
    total = sum(len(s["indicators"]) for s in d["segments"])
    assert total == 69, total
    # Multi-series indicators carry their group column and subseries labels.
    for s in d["segments"]:
        for ind in s["indicators"]:
            if ind.get("subseries"):
                gcol = ind["group_by"]
                assert ind["series"], f"{ind['key']} has subseries but no data"
                assert all(gcol in r for r in ind["series"]), ind["key"]
    print("ok test_site_json_parses_strictly")


def test_provenance_standard():
    # PR #36 standard on every card: canonical source_url (working link),
    # series identifier where one exists, one-line definition. Empty only
    # where honestly none exists — never fabricated.
    n = 0
    for seg_key, ind_key, ind in all_indicators():
        for f in ("source_url", "series_id", "definition"):
            assert f in ind, f"{seg_key}/{ind_key} missing {f}"
        assert ind["definition"], f"{seg_key}/{ind_key}: no definition"
        url = ind["source_url"]
        if url:
            assert url.startswith(("http://", "https://")), \
                f"{seg_key}/{ind_key}: malformed source_url: {url}"
        # Every fetchable card links somewhere; only pending-sourcing may
        # stay URL-less (and is flagged in its note + PR).
        if ind["status"] in FETCHABLE_STATUSES:
            assert url, f"{seg_key}/{ind_key}: fetchable but no source_url"
        else:
            assert ind["status"] == "pending-sourcing"
        # FRED-backed series: canonical landing page + the ID itself.
        if "fred_id" in ind:
            fid = ind["fred_id"]
            assert ind["source_url"] == f"https://fred.stlouisfed.org/series/{fid}", \
                f"{seg_key}/{ind_key}: source_url not the canonical FRED page"
            assert fid in ind["series_id"], \
                f"{seg_key}/{ind_key}: series_id must carry the FRED ID"
        elif "fred.stlouisfed.org" in ind["source"]:
            assert ind["source_url"].startswith("https://fred.stlouisfed.org/series/"), \
                f"{seg_key}/{ind_key}: FRED-derived series should link its FRED leg"
        n += 1
    assert n == 69, n

    # Feed contract: the site bundle carries the same provenance fields.
    site = json.loads((REPO / "docs" / "data" / "pulse.json").read_text())
    served = {i["key"]: i for s in site["segments"] for i in s["indicators"]}
    assert len(served) == 69
    for seg_key, ind_key, ind in all_indicators():
        got = served[ind_key]
        assert got["source_url"] == ind["source_url"], ind_key
        assert got["series_id"] == ind["series_id"], ind_key
        assert got["definition"] == ind["definition"], ind_key
    print(f"ok test_provenance_standard ({n} cards)")


def test_removed_price_based_indicators_absent():
    # The November 2026 specialization removed the price-derived gauges
    # that duplicated Pulse of the Market (valuation, factor rotation,
    # vol-of-vol). They must stay out of the registry, the shipped site
    # bundle, and the build meta — and the three must agree exactly.
    removed = {"cape_zscore", "factor_rotation", "vvix"}
    registry = {ind_key for _, ind_key, _ in all_indicators()}
    assert not (removed & registry), removed & registry

    site = json.loads((REPO / "docs" / "data" / "pulse.json").read_text())
    served = {i["key"] for s in site["segments"] for i in s["indicators"]}
    assert not (removed & served), removed & served
    assert served == registry, (registry ^ served)

    meta = json.loads((REPO / "data" / "pulse" / "_meta.json").read_text())
    meta_keys = {k.split("/", 1)[1] for k in meta["indicators"]}
    assert not (removed & meta_keys), removed & meta_keys
    assert meta_keys == registry, (registry ^ meta_keys)
    assert meta["n_indicators"] == len(registry)
    print("ok test_removed_price_based_indicators_absent")


def test_app_renders_provenance(tmp_path=None):
    """Render smoke test: docs/pulse/app.js boots against the committed
    bundle under stubbed DOM + Plot (node harness, zero network) and every
    card renders the provenance block — source link, series identifier,
    definition, frequency, last observation; URL-less cards fall back to
    plain text. Skips when node is unavailable."""
    node = shutil.which("node")
    if node is None:
        print("skip test_app_renders_provenance: node not installed")
        return
    tmp = Path(tmp_path) if tmp_path is not None else Path(tempfile.mkdtemp())
    r = subprocess.run(
        [node, str(FIXTURES / "render-harness.mjs"), str(REPO), str(tmp)],
        capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0, f"render harness failed:\n{r.stdout}\n{r.stderr}"
    res = json.loads(r.stdout)
    assert res["errors"] == [], res["errors"]
    assert res["cards"] == 69, res
    assert res["sections"] == 12, res
    assert res["provenanceCards"] == 69, res  # every card, incl. pending-sourcing
    # One chart and one tape item per indicator that carries data. An
    # indicator whose source failed keeps its card with an empty series
    # and renders neither; the workflow failure policy (pulse.yml) is
    # that a failed source marks its indicator "error" but does not
    # fail the run, so the expected count is read from the bundle
    # itself, not hard-coded to the fetchable count. (2026-11-02: one
    # errored indicator tripped a hard-coded 41 and blocked the run's
    # commit despite the policy.)
    site = json.loads((REPO / "docs" / "data" / "pulse.json").read_text())
    with_data = sum(
        1
        for s in site["segments"]
        for i in s["indicators"]
        if i.get("series")
    )
    assert res["figures"] == with_data, res
    assert res["tapeItems"] == with_data, res
    assert res["tocAnchors"] == 12, res
    # Freshness banner (#132): the displayed data-through must be the
    # freshest observation across the shipped indicators. The previous
    # derivation took the oldest, so the annual M&A series' 2025-12-31
    # period-end rendered as the page's data-through while the section's
    # series ran through 2026-11-25.
    # Projection series carry future-dated points (CBO fiscal crossover
    # to 2036); data-through counts only observations that exist as of
    # the bundle build date.
    built_d = site["meta"]["built_at_utc"][:10]
    freshest = max(
        i["last_observation"]
        for s in site["segments"]
        for i in s["indicators"]
        if i.get("last_observation") and i["last_observation"] <= built_d
    )
    assert res.get("dataThrough") == freshest, res
    print("ok test_app_renders_provenance")


def test_halted_cp_series_labelled():
    """Issues #170/#177: the two halted CP legs carry an explicit halt
    label on their Early Warning cards while stale — the source stopped
    publishing, the last print date, and the last value — and no other
    card carries one.

    The expectation is computed from the committed bundle with the same
    staleness rule app.js applies (daily cadence: stale past 1.5 periods
    + 10 days), so the test stays green if prints resume: a resumed
    series is no longer stale and its note clears automatically.
    """
    node = shutil.which("node")
    if node is None:
        print("skip test_halted_cp_series_labelled: node not installed")
        return
    app_js = (REPO / "docs" / "pulse" / "app.js").read_text()
    m = re.search(r"const KNOWN_HALTS = \{(.*?)\};", app_js, re.S)
    assert m, "KNOWN_HALTS map missing from docs/pulse/app.js"
    halted = set(re.findall(r"^\s*(\w+):", m.group(1), re.M))
    assert halted == {"fra_ois", "cp_ois"}, halted
    assert m.group(1).count("stopped publishing") == 2, m.group(1)
    tmp = Path(tempfile.mkdtemp())
    r = subprocess.run(
        [node, str(FIXTURES / "render-harness.mjs"), str(REPO), str(tmp)],
        capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0, f"render harness failed:\n{r.stdout}\n{r.stderr}"
    res = json.loads(r.stdout)
    assert res["errors"] == [], res["errors"]
    site = json.loads((REPO / "docs" / "data" / "pulse.json").read_text())
    built_d = date.fromisoformat(site["meta"]["built_at_utc"][:10])
    expected = {}
    for s in site["segments"]:
        for ind in s["indicators"]:
            if ind["key"] in halted:
                last = ind.get("last_observation")
                assert last, f"{ind['key']}: halted series with no last observation"
                age = (built_d - date.fromisoformat(last[:10])).days
                if age > 1.5 * 1 + 10:  # daily cadence, app.js staleness rule
                    expected[ind["key"]] = (last[:10], ind["last_value"])
    notes = res.get("haltNotes", {})
    assert set(notes) == set(expected), (notes, expected)
    for key, (last, value) in expected.items():
        note = notes[key]
        assert "stopped publishing" in note, note
        assert last in note, note
        assert f"{value:.2f}" in note, note
    print(f"ok test_halted_cp_series_labelled ({len(expected)} halt notes)")


def _frame(rows):
    return pl.DataFrame(
        {"date": [r[0] for r in rows], "value": [r[1] for r in rows]}
    ).with_columns(pl.col("date").str.to_date())


def test_detect_rewrites_flags_large_move():
    # Oct 2026 WTI shape: stored history vs a fresh fetch that corrects it.
    old = _frame([("2026-10-09", 98.73), ("2026-10-12", 98.73)])
    new = _frame([("2026-10-12", 94.99), ("2026-10-13", 95.39)])
    out = detect_history_rewrites(old, new)
    assert len(out) == 1, out
    assert out[0]["date"] == "2026-10-12" and out[0]["old"] == 98.73 and out[0]["new"] == 94.99
    print("ok test_detect_rewrites_flags_large_move")


def test_detect_rewrites_ignores_routine_revisions():
    # NFCI shape: weekly restatement moves old values by ~0.01, incl. near zero.
    old = _frame([("1971-01-08", -1.093), ("2026-10-09", -0.036)])
    new = _frame([("1971-01-08", -1.081), ("2026-10-09", -0.032)])
    assert detect_history_rewrites(old, new) == []
    # Identical frames and disjoint dates are also clean.
    assert detect_history_rewrites(old, old) == []
    assert detect_history_rewrites(old, _frame([("2027-01-01", 1.0)])) == []
    assert detect_history_rewrites(None, new) == []
    print("ok test_detect_rewrites_ignores_routine_revisions")


def _stub_build_env(tmp, seed_csv=True, seed_meta=True):
    """Point build_pulse at a scratch tree with a one-indicator registry.

    Returns (restore, pulse_dir, site_path). The stub fetcher always
    raises, so the build exercises the error path only.
    """
    pulse_dir = tmp / "pulse"
    (pulse_dir / "sovereign").mkdir(parents=True)
    site_path = tmp / "site" / "pulse.json"
    site_path.parent.mkdir(parents=True)
    if seed_csv:
        (pulse_dir / "sovereign" / "bill_share_marketable.csv").write_text(
            "date,value\n2026-09-30,22.37332086308832\n"
            "2026-10-31,22.973629968747737\n"
        )
    if seed_meta:
        (pulse_dir / "_meta.json").write_text(json.dumps({
            "built_at_utc": "2026-12-03T14:15:19+00:00",
            "indicators": {
                "sovereign/bill_share_marketable": {
                    "key": "bill_share_marketable",
                    "status": "live",
                    "last_observation": "2026-10-31",
                    "last_value": 22.973629968747737,
                    "n_observations": 2,
                    "first_observation": "2026-09-30",
                    "fetched_at_utc": "2026-12-03T14:15:19+00:00",
                }
            },
        }))
    ind = {
        "title": "Bill share of marketable debt held by the public",
        "why": "test",
        "source": "Treasury Fiscal Data, MSPD Table 1",
        "source_url": "https://fiscaldata.treasury.gov/datasets/monthly-statement-public-debt/",
        "series_id": "MSPD Table 1",
        "definition": "Bills / total marketable, held by the public.",
        "frequency": "Monthly",
        "status": "live",
        "note": "",
        "unit": "percent",
    }
    saved = (
        build_pulse.SEGMENTS, build_pulse.fetch_indicator,
        build_pulse.PULSE_DIR, build_pulse.SITE_JSON,
        build_pulse.SITE_META,
    )
    build_pulse.SEGMENTS = {
        "sovereign": {
            "title": "Sovereign & Fiscal",
            "subtitle": "test",
            "indicators": {"bill_share_marketable": ind},
        }
    }

    def _boom(ind_key, ind):
        raise RuntimeError("simulated MSPD fetch failure")

    build_pulse.fetch_indicator = _boom
    build_pulse.PULSE_DIR = pulse_dir
    build_pulse.SITE_JSON = site_path
    # build() also writes the published copy of _meta.json (SITE_META);
    # point it at the scratch tree too, or the test overwrites the
    # repo's real docs/data/pulse/_meta.json with a one-indicator stub.
    build_pulse.SITE_META = tmp / "site" / "pulse" / "_meta.json"

    def restore():
        (build_pulse.SEGMENTS, build_pulse.fetch_indicator,
         build_pulse.PULSE_DIR, build_pulse.SITE_JSON,
         build_pulse.SITE_META) = saved

    return restore, pulse_dir, site_path


def test_build_error_keeps_last_good_data():
    # Dec 7, 2026 defect: the MSPD fetch failed and the build shipped
    # nulls + an empty series although the stored CSV still held
    # verified-correct values. Methodology promises failures "keep the
    # last good data — never silently dropped or spliced".
    tmp = Path(tempfile.mkdtemp())
    restore, pulse_dir, site_path = _stub_build_env(tmp)
    try:
        meta = build_pulse.build(incremental=False)
    finally:
        restore()
    entry = meta["indicators"]["sovereign/bill_share_marketable"]
    assert entry["status"] == "error", entry
    assert "simulated MSPD fetch failure" in entry["error"], entry
    assert entry["last_observation"] == "2026-10-31", entry
    assert entry["last_value"] == 22.973629968747737, entry
    assert entry["n_observations"] == 2, entry
    assert entry["first_observation"] == "2026-09-30", entry
    # fetched_at_utc stays the honest time the carried data was fetched.
    assert entry["fetched_at_utc"] == "2026-12-03T14:15:19+00:00", entry
    assert meta["n_error"] == 1 and meta["n_live"] == 0, meta
    site = json.loads(site_path.read_text())
    served = site["segments"][0]["indicators"][0]
    assert served["status"] == "error", served
    assert served["series"] == [
        {"date": "2026-09-30", "value": 22.37332086308832},
        {"date": "2026-10-31", "value": 22.973629968747737},
    ], served
    # The stored CSV is untouched by the failed fetch.
    assert (pulse_dir / "sovereign" / "bill_share_marketable.csv").read_text() == (
        "date,value\n2026-09-30,22.37332086308832\n"
        "2026-10-31,22.973629968747737\n"
    )
    print("ok test_build_error_keeps_last_good_data")


def test_quarterly_carry_is_current():
    f = build_pulse.quarterly_carry_is_current
    # 2026-12-14 HTM case: Q3 2026 (obs 2026-07-01) is the latest
    # published QBP; Q4 is not due until late February 2027.
    assert f("Quarterly (~2-month lag)", "2026-07-01", date(2026, 12, 14))
    # Quarter-end dating of the same quarter also counts.
    assert f("Quarterly", "2026-09-30", date(2026, 12, 14))
    # One quarter behind the latest published quarter is stale.
    assert not f("Quarterly", "2026-04-01", date(2026, 12, 14))
    # By March 2027 the Q4 print is due, so Q3 is no longer current.
    assert not f("Quarterly", "2026-07-01", date(2027, 3, 15))
    assert f("Quarterly", "2026-10-01", date(2027, 3, 15))
    # Non-quarterly frequencies never get the carry-current pass.
    assert not f("Monthly", "2026-10-31", date(2026, 12, 14))
    assert not f("Daily", "2026-12-11", date(2026, 12, 14))
    assert not f("Quarterly", None, date(2026, 12, 14))
    print("ok test_quarterly_carry_is_current")


def test_build_quarterly_fetch_failure_stays_live_when_current():
    # 2026-12-14: the FDIC fetch was blocked by Akamai and HTM
    # unrealized losses flipped live -> error although the carried
    # Q3 2026 observation was the latest published quarter, dropping
    # the landing count 67 -> 66. A quarterly series carrying the
    # latest published quarter stays live; the fetch failure is
    # recorded separately.
    tmp = Path(tempfile.mkdtemp())
    restore, pulse_dir, site_path = _stub_build_env(tmp)
    try:
        # Rewrite the stub as a quarterly indicator whose stored CSV
        # holds the latest published quarter for today.
        today = date.today()
        expected = build_pulse._quarter_start(today)
        while build_pulse._add_months(expected, 5) > today:
            expected = build_pulse._add_months(expected, -3)
        ind = build_pulse.SEGMENTS["sovereign"]["indicators"][
            "bill_share_marketable"]
        ind["frequency"] = "Quarterly (~2-month lag)"
        (pulse_dir / "sovereign" / "bill_share_marketable.csv").write_text(
            f"date,value\n{expected},295.547\n")
        meta = build_pulse.build(incremental=False)
    finally:
        restore()
    entry = meta["indicators"]["sovereign/bill_share_marketable"]
    assert entry["status"] == "live", entry
    assert "error" not in entry, entry
    assert "simulated MSPD fetch failure" in entry["fetch_error"], entry
    assert entry["fetch_failed_at_utc"], entry
    assert entry["last_observation"] == str(expected), entry
    assert meta["n_live"] == 1 and meta["n_error"] == 0, meta
    site = json.loads(site_path.read_text())
    assert site["segments"][0]["indicators"][0]["status"] == "live"
    print("ok test_build_quarterly_fetch_failure_stays_live_when_current")


def test_build_error_without_stored_data_yields_nulls():
    # No stored history: there is nothing to carry forward, so the
    # indicator still ships empty — the pre-existing behaviour.
    tmp = Path(tempfile.mkdtemp())
    restore, pulse_dir, site_path = _stub_build_env(
        tmp, seed_csv=False, seed_meta=False)
    try:
        meta = build_pulse.build(incremental=False)
    finally:
        restore()
    entry = meta["indicators"]["sovereign/bill_share_marketable"]
    assert entry["status"] == "error", entry
    assert entry["last_observation"] is None, entry
    assert entry["n_observations"] == 0, entry
    assert "last_value" not in entry, entry
    site = json.loads(site_path.read_text())
    assert site["segments"][0]["indicators"][0]["series"] == [], site
    print("ok test_build_error_without_stored_data_yields_nulls")


def test_stub_build_does_not_touch_published_meta():
    # The stub redirects PULSE_DIR and SITE_JSON at a scratch tree; the
    # build also writes the published copy of _meta.json (SITE_META),
    # which must be redirected too. Before this was stubbed, running
    # the suite overwrote the repo's real docs/data/pulse/_meta.json
    # with the one-indicator stub meta.
    published = (
        Path(__file__).resolve().parents[1]
        / "docs" / "data" / "pulse" / "_meta.json"
    )
    before = published.read_bytes()
    tmp = Path(tempfile.mkdtemp())
    restore, pulse_dir, site_path = _stub_build_env(tmp)
    try:
        build_pulse.build(incremental=False)
    finally:
        restore()
    assert published.read_bytes() == before, (
        "stubbed build overwrote the real docs/data/pulse/_meta.json"
    )
    print("ok test_stub_build_does_not_touch_published_meta")


def test_merge_incremental_new_wins():
    # The backfill mechanism: a fresh fetch overwrites stored values on
    # collision and appends genuinely new dates.
    old = _frame([("2026-10-09", 98.73), ("2026-10-12", 98.73)])
    new = _frame([("2026-10-12", 94.99), ("2026-10-14", 96.34)])
    merged = merge_incremental(old, new)
    by_date = {str(d): v for d, v in merged.select("date", "value").iter_rows()}
    assert by_date["2026-10-12"] == 94.99, by_date
    assert by_date["2026-10-14"] == 96.34 and by_date["2026-10-09"] == 98.73
    print("ok test_merge_incremental_new_wins")



def test_fred_transport_rejects_http_error():
    # curl without -f exits 0 on HTTP errors; the error page would
    # reach the CSV parser as if it were data. FRED began returning
    # 403 to datacenter clients on 2026-12-19. Serve a 403 locally
    # and require a clear transport failure instead.
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from src.pulse import fred

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(403)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html>403 Forbidden</html>")

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    try:
        fred.curl_transport(
            f"http://127.0.0.1:{server.server_address[1]}/x", timeout=30)
    except RuntimeError as e:
        assert "rc=" in str(e), e
    else:
        raise AssertionError("HTTP 403 must fail the transport")
    finally:
        server.server_close()
    print("ok test_fred_transport_rejects_http_error")


if __name__ == "__main__":
    test_sanitize_nan_inf()
    test_strict_json_rejects_nan()
    test_segments_complete()
    test_removed_price_based_indicators_absent()
    test_site_json_parses_strictly()
    test_provenance_standard()
    test_app_renders_provenance()
    test_halted_cp_series_labelled()
    test_detect_rewrites_flags_large_move()
    test_detect_rewrites_ignores_routine_revisions()
    test_build_error_keeps_last_good_data()
    test_quarterly_carry_is_current()
    test_build_quarterly_fetch_failure_stays_live_when_current()
    test_build_error_without_stored_data_yields_nulls()
    test_stub_build_does_not_touch_published_meta()
    test_merge_incremental_new_wins()
    test_fred_transport_rejects_http_error()
    print("all pulse tests pass")
