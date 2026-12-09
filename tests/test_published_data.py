"""Published site data: the files the methodology pages cite must be
published under docs/data/.

Regression test for the December 2026 publishing defect: `data/_meta.json`,
`data/pulse/_meta.json` and `data/hf_nowcast_vintages.csv` existed in the
repo but returned 404 on the live site. Two causes, both fixed here:

- the files were never copied under docs/data/ (Pages serves docs/;
  data/ at the repo root is not published), and
- the legacy Jekyll Pages build drops underscore-prefixed files, so
  even a copy of the _meta files would not have been served without
  docs/.nojekyll.

The producers now own their published copies (src/make_site.py for
the heat _meta files, src/pulse/build_pulse.py for the pulse _meta,
src/hf_nowcast.py for the vintage log), and the weekly workflows
commit them. These tests assert the invariant on the tree, so a
workflow that regenerates one side without the other fails here.

Follow-up: the same invariant extends to the two further _meta files
the methodology pages cite — `data/momentum/_meta.json` (Pulse of the
Market methodology) and `data/ai_financing/_meta.json` (AI financing
methodology) — published by their own producers
(src/momentum/build_momentum.py, src/ai_financing/build_ai_financing.py).
The remaining _meta files are deliberately NOT published: predmarkets
and revenue are build inputs no live page cites, and Spain's pages
cite `docs/data/spain_meta.json` instead of `data/spain/_meta.json`,
which is an internal build snapshot.
"""

import csv
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# (repo-root source, published copy under the site tree)
PUBLISHED_COPIES = [
    ("data/_meta.json", "docs/data/_meta.json"),
    ("data/pulse/_meta.json", "docs/data/pulse/_meta.json"),
    ("data/hf_nowcast_vintages.csv", "docs/data/hf_nowcast_vintages.csv"),
    ("data/momentum/_meta.json", "docs/data/momentum/_meta.json"),
    ("data/ai_financing/_meta.json", "docs/data/ai_financing/_meta.json"),
    ("data/crises/_meta.json", "docs/data/crises/_meta.json"),
]

KNOWN_PULSE_STATUSES = {
    "live",
    "live-proxy",
    "live-experimental",
    "live-manual",
    "pending-sourcing",
    "error",
}

# Pulse of the Market shares the pulse status vocabulary
# (src/momentum/series.py FETCHABLE_STATUSES plus pending-sourcing/error).
KNOWN_MOMENTUM_STATUSES = KNOWN_PULSE_STATUSES


def test_nojekyll_present():
    nojekyll = REPO / "docs" / ".nojekyll"
    assert nojekyll.exists(), (
        "docs/.nojekyll missing: without it the Jekyll Pages build "
        "drops underscore-prefixed files such as docs/data/_meta.json"
    )


def test_published_copies_match_sources():
    for src_rel, pub_rel in PUBLISHED_COPIES:
        src = REPO / src_rel
        pub = REPO / pub_rel
        assert src.exists(), f"source missing: {src_rel}"
        assert pub.exists(), (
            f"published copy missing: {pub_rel} — the live site serves "
            f"docs/, so {src_rel} alone is not reachable"
        )
        assert pub.read_bytes() == src.read_bytes(), (
            f"{pub_rel} is stale: it differs from {src_rel}; "
            "regenerate it from its producer "
            "(src/make_site.py, src/pulse/build_pulse.py, "
            "src/hf_nowcast.py, src/momentum/build_momentum.py, "
            "src/ai_financing/build_ai_financing.py)"
        )


def test_published_pulse_meta_carries_error_statuses():
    # The methodology's failure policy ("failures mark the indicator
    # `error` in `data/pulse/_meta.json` and keep the last good data")
    # is only checkable on the live site if the published _meta
    # records the statuses. The `error` status must be a known value
    # and the n_error count must match the indicators carrying it.
    meta = json.loads((REPO / "docs" / "data" / "pulse" / "_meta.json").read_text())
    assert "indicators" in meta
    for key, ind in meta["indicators"].items():
        assert ind["status"] in KNOWN_PULSE_STATUSES, (
            f"pulse indicator {key} has unknown status {ind['status']!r}"
        )
    n_error = sum(
        1 for ind in meta["indicators"].values() if ind["status"] == "error"
    )
    assert meta["n_error"] == n_error, (
        f"n_error={meta['n_error']} but {n_error} indicators carry "
        "status 'error'"
    )


def test_published_momentum_meta_carries_error_statuses():
    # Same invariant as the pulse _meta: the methodology's failure
    # policy ("a failed source marks the series `error` in
    # `data/momentum/_meta.json` and keeps its last archived data")
    # is only checkable on the live site if the published _meta
    # records the statuses.
    meta = json.loads(
        (REPO / "docs" / "data" / "momentum" / "_meta.json").read_text()
    )
    assert "indicators" in meta
    for key, ind in meta["indicators"].items():
        assert ind["status"] in KNOWN_MOMENTUM_STATUSES, (
            f"momentum indicator {key} has unknown status {ind['status']!r}"
        )
    n_error = sum(
        1 for ind in meta["indicators"].values() if ind["status"] == "error"
    )
    assert meta["n_error"] == n_error, (
        f"n_error={meta['n_error']} but {n_error} indicators carry "
        "status 'error'"
    )


def test_hf_bundle_matches_published_vintages():
    # The live bundle (docs/data/hf_nowcast.json) must agree with the
    # published vintage log: every nowcast in the bundle is a row of
    # the log for the bundle's vintage Friday.
    bundle = json.loads((REPO / "docs" / "data" / "hf_nowcast.json").read_text())
    with (REPO / "docs" / "data" / "hf_nowcast_vintages.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert rows, "published vintage log is empty"
    by_key = {
        (r["vintage"], r["target_quarter"]): float(r["nowcast_value"])
        for r in rows
    }
    for nc in bundle["nowcasts"]:
        key = (bundle["vintage_friday"], nc["target_quarter"])
        assert key in by_key, (
            f"bundle nowcast {key} has no row in the published vintage log"
        )
        assert abs(by_key[key] - nc["value"]) < 1e-4, (
            f"bundle nowcast {key} = {nc['value']} but vintage log "
            f"says {by_key[key]}"
        )


def test_methodology_citations_resolve_to_published_files():
    # The paths the methodology pages cite must exist under docs/data/.
    methodology = (REPO / "docs" / "pulse" / "methodology.md").read_text()
    assert "data/pulse/_meta.json" in methodology
    assert (REPO / "docs" / "data" / "pulse" / "_meta.json").exists()
    hf_page = (REPO / "docs" / "hf" / "index.html").read_text()
    assert "data/hf_nowcast_vintages.csv" in hf_page
    assert (REPO / "docs" / "data" / "hf_nowcast_vintages.csv").exists()
    momentum_methodology = (
        REPO / "docs" / "momentum" / "methodology.md"
    ).read_text()
    assert "data/momentum/_meta.json" in momentum_methodology
    assert (REPO / "docs" / "data" / "momentum" / "_meta.json").exists()
    ai_methodology = (
        REPO / "docs" / "ai-financing" / "methodology.md"
    ).read_text()
    assert "data/ai_financing/_meta.json" in ai_methodology
    assert (REPO / "docs" / "data" / "ai_financing" / "_meta.json").exists()
    crises_methodology = (
        REPO / "docs" / "crises" / "methodology.md"
    ).read_text()
    assert "data/crises/_meta.json" in crises_methodology
    assert (REPO / "docs" / "data" / "crises" / "_meta.json").exists()
