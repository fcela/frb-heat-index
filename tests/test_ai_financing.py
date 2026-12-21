"""Tests for the AI financing stack (SEC XBRL panel + footnote commitments).

Offline: XBRL parsing runs on a trimmed Alphabet company-facts
fixture; commitment aggregates run on the curated records; the
committed site bundle is checked for provenance and internal
consistency. No network.
"""

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from src.ai_financing.build_ai_financing import commitment_totals
from src.ai_financing.commitments import COMMITMENTS, CURATED_LEASES
from src.ai_financing.firms import ECB8, FED7
from src.ai_financing.sec_facts import (
    OCF_TAG,
    USER_AGENT,
    debt_series,
    fetch_company_facts,
    instant_series,
    lease_liability_series,
    load_company_facts,
    quarterly_flows,
    ttm_series,
)

FIXTURE = REPO / "tests" / "fixtures" / "ai_financing" / "facts_alphabet_trimmed.json"
BN = 1_000_000_000


def _facts():
    return load_company_facts(FIXTURE)


def test_instant_series_latest_filing_wins():
    debt = debt_series(_facts())
    assert debt["2026-09-30"]["value"] == (125.10 + 1.02) * BN or \
        abs(debt["2026-09-30"]["value"] / BN - 126.12) < 0.05
    assert debt["2026-09-30"]["definition"].startswith("LongTermDebtNoncurrent")


def test_quarterly_flows_recovered_from_cumulative():
    quarters = quarterly_flows(_facts(), OCF_TAG)
    # Four observed quarters ending 2026-09-30, each a single quarter.
    for end in ("2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"):
        assert end in quarters, end
        assert quarters[end]["value"] > 0


def test_ttm_requires_four_consecutive_quarters():
    quarters = quarterly_flows(_facts(), OCF_TAG)
    ttm = ttm_series(quarters)
    assert "2026-09-30" in ttm
    assert len(ttm["2026-09-30"]["quarters"]) == 4
    # Removing one quarter must remove the TTM point, not bridge it.
    broken = {k: v for k, v in quarters.items() if k != "2026-06-30"}
    assert "2026-09-30" not in ttm_series(broken)


def test_lease_liability_sums_operating_and_finance():
    leases = lease_liability_series(_facts())
    rec = leases["2026-09-30"]
    assert abs(rec["value"] / BN - (20.508 + 3.705)) < 0.05


def _synthetic_facts(rows_by_tag):
    """Minimal company-facts document from {tag: [(end, val), ...]}."""
    usd = {}
    for tag, rows in rows_by_tag.items():
        usd[tag] = {"units": {"USD": [
            {"end": end, "val": val, "form": "10-K",
             "filed": "2025-12-18", "accn": "0000000000-25-000001"}
            for (end, val) in rows]}}
    return {"facts": {"us-gaap": usd}}


def test_curated_finance_zero_adds_broadcom_annual_point():
    # Broadcom's shape: operating tagged annually, finance tagged
    # only through the prior year-end. Without the curated record the
    # FY2025 point is missing entirely; with it, the total is the
    # tagged operating $1,325m plus the filing-disclosed finance $0.
    facts = _synthetic_facts({
        "OperatingLeaseLiability": [("2024-11-03", 1_350_000_000),
                                    ("2025-11-02", 1_325_000_000)],
        "FinanceLeaseLiability": [("2024-11-03", 39_000_000)],
    })
    assert "2025-11-02" not in lease_liability_series(facts)
    assert lease_liability_series(facts)["2024-11-03"]["value"] == 1_389_000_000
    leases = lease_liability_series(facts, CURATED_LEASES)
    rec = leases["2025-11-02"]
    assert rec["value"] == 1_325_000_000
    assert rec["operating"] == 1_325_000_000
    assert rec["finance"] == 0.0
    assert rec["curated_finance"] is True
    assert rec["curated_finance_accn"] == "0001730168-25-000121"
    # The tagged prior-year point is untouched by the curated record.
    assert leases["2024-11-03"]["value"] == 1_389_000_000
    assert "curated_finance" not in leases["2024-11-03"]
    # A curated record at a date with no operating observation adds
    # nothing — it fills a missing leg, never invents a point.
    assert "2026-11-01" not in lease_liability_series(
        facts, [{"report_date": "2026-11-01", "value_usd": 0.0,
                 "accn": "0001730168-25-000121"}])


def test_curated_lease_records_carry_provenance():
    for rec in CURATED_LEASES:
        assert rec["firm"] in ECB8
        assert rec["component"] == "finance"
        assert rec["accn"] and rec["report_date"] and rec["filed"]
        assert rec["definition"]
        assert rec["value_usd"] >= 0


def test_commitment_records_carry_provenance():
    for rec in COMMITMENTS:
        assert rec["accn"] and rec["report_date"] and rec["filed"]
        assert rec["definition"]
        assert rec["value_usd"] > 0
        assert rec["firm"] in ECB8


def test_2026q2_rebuild_clears_fed_thresholds():
    """Cross-check vs Fed FSR Nov 2026 Box 2.2 published thresholds."""
    q2 = commitment_totals("2026q2", FED7)
    assert q2["leases_not_yet_commenced"] > 1_000 * BN
    assert q2["purchase_take_or_pay"] + q2["guarantees_max"] > 2_000 * BN


def test_subsequent_events_never_enter_totals():
    # Anthropic's $900.9bn aggregate committed spend is a
    # subsequent-event record; the headline totals must exclude it
    # (double-counting guard). Nvidia's $105bn SB Energy guarantees
    # were the same kind of record in the July 2026 vintage and moved
    # into the period-end guarantee total with the October 2026 10-Q
    # (issue #184), so no guarantees_subsequent record remains.
    # The bound allows the $4,842.4bn total after the Anthropic
    # leases record (issue #185) and the Nvidia refresh (issue #184)
    # while still catching an accidental $900.9bn aggregate slipping in.
    latest = commitment_totals("latest", ECB8)
    manual = sum(r["value_usd"] for r in COMMITMENTS
                 if r["vintage"] == "latest" and r["firm"] in ECB8
                 and r["category"] in ("leases_not_yet_commenced",
                                       "purchase_take_or_pay",
                                       "guarantees_max"))
    assert latest["off_balance_sheet_total_usd"] == manual
    assert latest["off_balance_sheet_total_usd"] < 5_000 * BN
    excluded = {r["category"] for r in COMMITMENTS
                if r["vintage"] == "latest"
                and r["category"] not in ("leases_not_yet_commenced",
                                          "purchase_take_or_pay",
                                          "guarantees_max")}
    assert "aggregate_committed_spend" in excluded
    assert "additional_commitments_neocloud" in excluded


def test_anthropic_leases_not_yet_commenced_record():
    """Issue #185: Anthropic's final prospectus (424B4, filed
    2026-11-19) discloses leases not yet commenced of approximately
    $451.2bn as of 2026-09-30; the stack must carry it in the latest
    vintage. No 2026Q2 record: Anthropic had no public filing then."""
    recs = [r for r in COMMITMENTS
            if r["firm"] == "anthropic"
            and r["category"] == "leases_not_yet_commenced"]
    assert len(recs) == 1
    rec = recs[0]
    assert rec["vintage"] == "latest"
    assert abs(rec["value_usd"] / BN - 451.2) < 0.01
    assert rec["report_date"] == "2026-09-30"
    assert rec["form"] == "424B4"
    assert rec["filed"] == "2026-11-19"
    assert rec["accn"] == "0001628280-26-074944"
    # Conditionality is in the definition, not silently dropped.
    assert "termination rights" in rec["definition"]
    assert "financing, facilities, or regulatory approvals" in rec["definition"]
    assert "2026-2028" in rec["definition"]


def test_latest_ecb8_totals_include_anthropic_leases():
    """Issue #185: adding the $451.2bn Anthropic leases record moves
    the ECB-eight leases total $1,328.8bn -> $1,780.0bn and the
    off-balance-sheet total $4,119.7bn -> $4,570.9bn; the Nvidia
    refresh (issue #184) then moves them to $1,829.0bn and $4,842.4bn
    (Fed-seven leases $1,377.8bn). The Oracle 2026-11-30 10-Q and
    Broadcom FY2026 10-K refresh then moves them to $1,804.3bn and
    $4,898.0bn (Fed-seven leases $1,353.1bn): Oracle leases
    $288bn -> $263bn outweigh Broadcom's first disclosed
    not-yet-commenced lease ($0.394bn)."""
    latest = commitment_totals("latest", ECB8)
    assert "anthropic" in latest["firms_covered"]["leases_not_yet_commenced"]
    assert abs(latest["leases_not_yet_commenced"] / BN - 1804.346) < 0.05
    assert abs(latest["off_balance_sheet_total_usd"] / BN - 4897.982) < 0.05
    # The Fed-seven total is untouched by Anthropic: Anthropic is
    # ECB-eight only. Its $1,353.1bn here is the Oracle/Broadcom
    # December refresh, not the Anthropic record.
    fed7 = commitment_totals("latest", FED7)
    assert abs(fed7["leases_not_yet_commenced"] / BN - 1353.146) < 0.05
    # The 2026Q2 vintage is unaffected (no Anthropic filing then).
    assert not [r for r in COMMITMENTS if r["firm"] == "anthropic"
                and r["vintage"] == "2026q2"
                and r["category"] == "leases_not_yet_commenced"]


def test_site_bundle_carries_anthropic_leases_record():
    """The committed bundle must reflect the curated records: the
    Anthropic stack row carries the leases record and the ECB-eight
    aggregates match a recomputation from commitments.py."""
    bundle = json.loads((REPO / "docs" / "data" / "ai_financing.json").read_text())
    latest = commitment_totals("latest", ECB8)
    agg = bundle["aggregates"]["latest_ecb8"]
    assert agg["leases_not_yet_commenced"] == latest["leases_not_yet_commenced"]
    assert agg["off_balance_sheet_total_usd"] == latest["off_balance_sheet_total_usd"]
    anth = [r for r in bundle["latest_stack"] if r["firm"] == "anthropic"][0]
    assert abs(anth["off_balance_sheet_usd"] / BN - 765.019) < 0.05
    cats = {r["category"] for r in anth["commitments"]}
    assert "leases_not_yet_commenced" in cats
    assert "aggregate_committed_spend" in cats  # shown, excluded from totals


def test_site_bundle_provenance_and_no_nan():
    bundle = json.loads((REPO / "docs" / "data" / "ai_financing.json").read_text())
    assert bundle["universes"]["fed7"] == FED7
    assert bundle["universes"]["ecb8"] == ECB8
    for row in bundle["provenance"]:
        assert row["source"] and row["source_url"] and row["series_id"]
        assert row["definition"] and row["frequency"]
    for row in bundle["latest_stack"]:
        assert row["as_of"]
        for rec in row["commitments"]:
            assert rec["filing_url"].startswith("https://www.sec.gov/")
    text = (REPO / "docs" / "data" / "ai_financing.json").read_text()
    assert "NaN" not in text and "Infinity" not in text


def test_panel_has_no_interpolated_lease_points_for_meta():
    # Meta tags finance leases annually; its lease-liability panel
    # points must be annual, never quarterly fills.
    bundle = json.loads((REPO / "docs" / "data" / "ai_financing.json").read_text())
    meta = [r for r in bundle["panel"] if r["firm"] == "meta"
            and r["lease_liability_usd"] is not None and r["date"] >= "2024-01-01"]
    assert meta, "expected some Meta lease points"
    assert all(r["date"].endswith("-12-31") for r in meta)


def test_sec_user_agent_passes_edgar_waf_rules():
    # Regression: the Dec 2026 weekly refresh failed on its first fetch
    # because the agent named a GitHub URL as its contact and carried no
    # "@" token; EDGAR's WAF rejects both shapes with 403 (see
    # src/revenue/download.py, verified 2026-10-16). The agent must
    # carry an "@" contact token and contain no URL.
    assert "@" in USER_AGENT, USER_AGENT
    for fragment in ("http://", "https://", "www.", "github.com"):
        assert fragment not in USER_AGENT, USER_AGENT


def test_fetch_company_facts_403_names_the_user_agent_cause():
    # A 403 from EDGAR must name the User-Agent filtering as the likely
    # cause instead of surfacing a bare status line, so the next failed
    # weekly refresh is diagnosable from its log alone. Offline: the
    # fetcher takes an injectable session.
    class _Resp:
        status_code = 403

        def raise_for_status(self):
            import requests
            raise requests.HTTPError(
                "403 Client Error: Forbidden for url: "
                "https://data.sec.gov/api/xbrl/companyfacts/CIK0001652044.json")

        def json(self):
            raise AssertionError("must not parse a 403 body")

    class _Session:
        def get(self, url, headers, timeout):
            assert headers["User-Agent"] == USER_AGENT
            return _Resp()

    try:
        fetch_company_facts("0001652044", session=_Session())
    except RuntimeError as e:
        assert "User-Agent" in str(e) and "@" in str(e)
    else:
        raise AssertionError("expected RuntimeError on HTTP 403")


def test_nvidia_q3_fy2027_refresh():
    """Regression: Nvidia row refreshed to the 10-Q for the quarter
    ended 2026-10-25 (filed 2026-12-09, accession
    0001045810-26-000101). Panel values recomputed from EDGAR
    company-facts; footnote records re-extracted from the filing's
    Note 10 future-commitments table and guarantees table."""
    accn = "0001045810-26-000101"
    nv_latest = [r for r in COMMITMENTS
                 if r["firm"] == "nvidia" and r["vintage"] == "latest"]
    by_cat = {r["category"]: r for r in nv_latest}
    for cat in ("leases_not_yet_commenced", "purchase_take_or_pay",
                "guarantees_max", "additional_commitments_neocloud"):
        assert cat in by_cat, f"missing Nvidia latest {cat}"
        assert by_cat[cat]["accn"] == accn, cat
        assert by_cat[cat]["report_date"] == "2026-10-25", cat
        assert by_cat[cat]["filed"] == "2026-12-09", cat
    assert by_cat["leases_not_yet_commenced"]["value_usd"] == 74.0 * BN
    assert by_cat["purchase_take_or_pay"]["value_usd"] == 424.0 * BN
    assert by_cat["guarantees_max"]["value_usd"] == 118.0 * BN
    assert by_cat["additional_commitments_neocloud"]["value_usd"] == 32.0 * BN
    # SB Energy reclassification: the $105bn guarantees were signed in
    # Q3 FY2027, inside this reporting period, so they are a period-end
    # guarantee now — no subsequent-event record remains for Nvidia.
    assert not [r for r in nv_latest
                if r["category"] == "guarantees_subsequent"], \
        "SB Energy guarantees must not still be carried as a subsequent event"
    # The $32bn neocloud agreements are excluded from the headline
    # purchase total (conditional, substantial majority not yet in
    # effect) and carried only as a visible record.
    # Totals include the later Oracle 2026-11-30 10-Q (leases
    # $288bn -> $263bn, purchase $34.150bn -> $62.196bn) and
    # Broadcom FY2026 10-K (purchase $126.821bn -> $130.471bn,
    # guarantees $29bn -> $77.5bn incl. the October SPE caps)
    # refresh; the Nvidia records above are unchanged by it.
    fed7 = commitment_totals("latest", FED7)
    assert abs(fed7["leases_not_yet_commenced"] / BN - 1353.146) < 0.001
    assert abs(fed7["purchase_take_or_pay"] / BN - 2478.612) < 0.001
    assert abs(fed7["guarantees_max"] / BN - 301.205) < 0.001
    assert abs(fed7["off_balance_sheet_total_usd"] / BN - 4132.963) < 0.001
    ecb8 = commitment_totals("latest", ECB8)
    assert abs(ecb8["off_balance_sheet_total_usd"] / BN - 4897.982) < 0.001
    # The 2026Q2 vintage is a frozen cross-check snapshot and must not
    # move with this refresh.
    q2 = commitment_totals("2026q2", FED7)
    assert abs(q2["off_balance_sheet_total_usd"] / BN - 3207.1) < 0.05


def test_nvidia_q3_fy2027_stack_row_and_panel():
    """The built bundle carries the new Nvidia quarter end to end:
    stack row, panel point, and no other firm's as-of date moves."""
    bundle = json.loads((REPO / "docs" / "data" / "ai_financing.json").read_text())
    nv = next(r for r in bundle["latest_stack"] if r["firm"] == "nvidia")
    assert nv["as_of"] == "2026-10-25"
    assert nv["accn"] == "0001045810-26-000101"
    assert abs(nv["ocf_ttm_usd"] / BN - 158.863) < 0.001
    assert abs(nv["capex_ttm_usd"] / BN - 10.140) < 0.001
    assert abs(nv["fcf_ttm_usd"] / BN - 148.723) < 0.001
    assert abs(nv["debt_usd"] / BN - 32.371) < 0.001
    assert abs(nv["lease_liability_usd"] / BN - 6.342) < 0.001
    assert abs(nv["off_balance_sheet_usd"] / BN - 616.0) < 0.001
    assert sorted(c["category"] for c in nv["commitments"]) == [
        "additional_commitments_neocloud", "guarantees_max",
        "leases_not_yet_commenced", "purchase_take_or_pay"]
    panel_nv = [r for r in bundle["panel"]
                if r["firm"] == "nvidia" and r["date"] == "2026-10-25"]
    assert len(panel_nv) == 1
    assert abs(panel_nv[0]["ocf_ttm_usd"] / BN - 158.863) < 0.001
    assert panel_nv[0]["debt_usd"] == nv["debt_usd"]
    assert panel_nv[0]["lease_liability_usd"] == nv["lease_liability_usd"]
    as_of = {r["firm"]: r["as_of"] for r in bundle["latest_stack"]}
    assert as_of == {"alphabet": "2026-09-30", "amazon": "2026-09-30",
                     "meta": "2026-09-30", "microsoft": "2026-09-30",
                     "nvidia": "2026-10-25", "oracle": "2026-11-30",
                     "broadcom": "2026-11-01", "anthropic": "2026-09-30"}


def test_broadcom_latest_lease_is_fy2025_point():
    # Regression for the missed annual point: the FY2025 10-K
    # discloses operating $1,325m and finance $0 at 2025-11-02, so
    # the stack must show $1.325bn as of 2025-11-02 — not the
    # 2024-11-03 $1.389bn the XBRL-only series produced.
    bundle = json.loads((REPO / "docs" / "data" / "ai_financing.json").read_text())
    row = next(r for r in bundle["latest_stack"] if r["firm"] == "broadcom")
    assert row["lease_liability_usd"] == 1_325_000_000
    assert row["lease_liability_as_of"] == "2025-11-02"
    assert row["lease_liability_curated"] is True
    panel = [r for r in bundle["panel"] if r["firm"] == "broadcom"
             and r["lease_liability_usd"] is not None]
    assert max(r["date"] for r in panel) == "2025-11-02"
    assert next(r for r in panel if r["date"] == "2025-11-02")["lease_liability_usd"] == 1_325_000_000


def test_stack_lease_vintage_is_labelled_on_the_page():
    # Every stack row must carry the lease liability's own vintage in
    # the bundle, and the page script must render it on the cell
    # wherever it differs from the row date — otherwise a stale lease
    # total is read as current. Meta is the live case: $26.337bn as
    # of 2025-12-31 in a row dated 2026-09-30.
    bundle = json.loads((REPO / "docs" / "data" / "ai_financing.json").read_text())
    for row in bundle["latest_stack"]:
        if row["lease_liability_usd"] is None:
            continue
        assert row.get("lease_liability_as_of"), row["firm"]
        assert "lease_liability_curated" in row, row["firm"]
    meta = next(r for r in bundle["latest_stack"] if r["firm"] == "meta")
    assert meta["lease_liability_usd"] == 26_337_000_000
    assert meta["lease_liability_as_of"] == "2025-12-31"
    assert meta["as_of"] == "2026-09-30"
    assert meta["lease_liability_curated"] is False
    app_js = (REPO / "docs" / "ai-financing" / "app.js").read_text()
    assert "lease_liability_as_of" in app_js
    assert "as of ${esc(row.lease_liability_as_of)}" in app_js
    # The balance chart must plot only dates with both components
    # observed: Meta's 2026-09-30 panel row carries debt but no
    # lease, and plotting it would silently drop the lease leg.
    assert "r.debt_usd != null && r.lease_liability_usd != null" in app_js
    assert any(r["firm"] == "meta" and r["date"] == "2026-09-30"
               and r["debt_usd"] is not None
               and r["lease_liability_usd"] is None
               for r in bundle["panel"])


def test_latest_stack_ratios_match_latest_panel_points():
    # The stack table is the page headline: each firm's capex/OCF must
    # be the ratio at its latest panel point, never an older vintage.
    # (Oracle's superseded FY2026 10-K ratio 1.74x is a panel-history
    # point at 2026-05-31; the headline must read the 2026-08-31
    # Q1 FY2027 value, 1.61x.)
    bundle = json.loads((REPO / "docs" / "data" / "ai_financing.json").read_text())
    panel = {}
    for r in bundle["panel"]:
        if r["capex_ocf"] is not None:
            panel.setdefault(r["firm"], []).append(r)
    for row in bundle["latest_stack"]:
        if row["capex_ocf"] is None:
            continue
        pts = sorted(panel[row["firm"]], key=lambda r: r["date"])
        latest = pts[-1]
        assert row["flow_as_of"] == latest["date"], row["firm"]
        assert row["capex_ocf"] == latest["capex_ocf"], row["firm"]
        assert row["ocf_ttm_usd"] == latest["ocf_ttm_usd"], row["firm"]
        assert row["capex_ttm_usd"] == latest["capex_ttm_usd"], row["firm"]
