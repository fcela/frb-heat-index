"""Tests for the BDC private-credit stress extractor.

Run: python3 tests/test_bdc_stress.py (plain python3, no pytest; also
collectable by pytest). Zero live calls: parsing and classification run
against a synthetic inline-XBRL schedule fixture that reproduces the
tagging grammars observed across the covered filers (instrument
identifiers, affiliation subtotals, bare-issuer subtotals, decimal-suffix
duplicates, footnote-linked non-accrual status).
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from src.pulse import bdc_stress
from src.pulse.segments import SEGMENTS

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "pulse" / "bdc_schedule_fixture.htm"


def _holdings():
    holdings, tagged_total = bdc_stress.parse_schedule(
        FIXTURE.read_text(), "2026-09-30"
    )
    return holdings, tagged_total


def test_parse_filters_subtotals_and_reads_facts():
    holdings, tagged_total = _holdings()
    assert tagged_total == 340e6
    ids = {h["identifier"] for h in holdings}
    assert ids == {
        "Good Borrower LLC | First lien senior secured loan",
        "Stuck Borrower LLC | First lien senior secured loan",
        "PIK Borrower LLC | Senior secured loan",
        "Deep Borrower LLC | Second lien senior secured loan",
        "Equity Co LLC | Common units",
    }, ids
    by_id = {h["identifier"]: h for h in holdings}
    stuck = by_id["Stuck Borrower LLC | First lien senior secured loan"]
    assert stuck["nonaccrual"] is True
    assert stuck["principal"] == 50e6 and stuck["fair_value"] == 30e6
    pik = by_id["PIK Borrower LLC | Senior secured loan"]
    assert pik["pik_rate"] == 0.04 and pik["nonaccrual"] is False
    parsed_fv = sum(h.get("fair_value", 0) for h in holdings)
    assert 0.90 <= parsed_fv / tagged_total <= 1.05
    print("ok test_parse_filters_subtotals_and_reads_facts")


def test_classify_precedence_and_denominator():
    holdings, _ = _holdings()
    seasoned = {"PIK Borrower LLC, Senior secured loan"}  # match_key form
    r = bdc_stress.classify(holdings, seasoned)
    # Denominator: principal-bearing holdings only (equity excluded).
    assert r["loan_principal"] == 350e6
    # Non-accrual wins over distressed PIK and below-80 for the same loan
    # (Stuck Borrower has a PIK rate and a 0.60 mark; counted once).
    assert r["nonaccrual"] == 50e6
    assert r["distressed_pik"] == 100e6
    assert r["below80_other"] == 100e6
    assert r["stress_principal"] == 250e6
    print("ok test_classify_precedence_and_denominator")


def test_distressed_pik_requires_seasoning():
    holdings, _ = _holdings()
    r = bdc_stress.classify(holdings, seasoned=set())
    # Unseasoned PIK loan at a 0.85 mark is not distressed PIK and is not
    # below 0.80, so it drops out of stress entirely.
    assert r["distressed_pik"] == 0.0
    assert r["stress_principal"] == 150e6
    print("ok test_distressed_pik_requires_seasoning")


def test_quarter_arithmetic():
    assert bdc_stress._shift_quarters("2026-09-30", -4) == "2025-09-30"
    assert bdc_stress._shift_quarters("2026-12-31", 1) == "2027-03-31"
    assert bdc_stress._quarter_end("2026-09-30") == "2026-09-30"
    assert bdc_stress._quarter_start("2026-09-30") == "2026-07-01"
    print("ok test_quarter_arithmetic")


def test_universe_and_wiring():
    tickers = [t for t, _, _ in bdc_stress.UNIVERSE]
    assert tickers == ["ARCC", "OBDC", "BXSL", "FSK", "GBDC", "PSEC", "MAIN", "HTGC"]
    ind = SEGMENTS["firmwide"]["indicators"]["bdc_private_credit_stress"]
    assert ind["status"] in ("live", "live-experimental")
    assert "sec.gov" in ind["source"]
    print("ok test_universe_and_wiring")


if __name__ == "__main__":
    test_parse_filters_subtotals_and_reads_facts()
    test_classify_precedence_and_denominator()
    test_distressed_pik_requires_seasoning()
    test_quarter_arithmetic()
    test_universe_and_wiring()
    print("all bdc-stress tests pass")
