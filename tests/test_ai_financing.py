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
from src.ai_financing.commitments import COMMITMENTS
from src.ai_financing.firms import ECB8, FED7
from src.ai_financing.sec_facts import (
    OCF_TAG,
    debt_series,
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
    # Nvidia's $105bn SB Energy guarantees and Anthropic's $900.9bn
    # aggregate committed spend are subsequent-event records; the
    # headline totals must exclude them (double-counting guard).
    latest = commitment_totals("latest", ECB8)
    manual = sum(r["value_usd"] for r in COMMITMENTS
                 if r["vintage"] == "latest" and r["firm"] in ECB8
                 and r["category"] in ("leases_not_yet_commenced",
                                       "purchase_take_or_pay",
                                       "guarantees_max"))
    assert latest["off_balance_sheet_total_usd"] == manual
    assert latest["off_balance_sheet_total_usd"] < 4_500 * BN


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
