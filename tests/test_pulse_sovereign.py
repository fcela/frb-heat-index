"""Tests for the Sovereign & Fiscal pulse segment.

Run: python3 tests/test_pulse_sovereign.py (plain python3, no pytest).

Fixtures under tests/fixtures/pulse/ are trimmed real source payloads
(CBO Open Data CSVs, Treasury Fiscal Data MSPD JSON, TreasuryDirect
auction JSON), so the tests make zero live calls.
"""

import datetime as dt
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from src.pulse import sovereign
from src.pulse.segments import SEGMENTS

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "pulse"


def load(name: str) -> str:
    return (FIXTURES / name).read_text()


def approx(got: float, want: float, tol: float = 1e-4) -> None:
    assert abs(got - want) < tol, (got, want)


def test_cbo_crossover_actual_fixture():
    df = sovereign.parse_cbo_crossover_actual(load("cbo_historical_budget.csv"))
    assert df["date"].to_list() == [dt.date(2024, 9, 30), dt.date(2025, 9, 30)]
    approx(df["value"][0], 80.451649)
    approx(df["value"][1], 83.379335)
    print("ok test_cbo_crossover_actual_fixture")


def test_cbo_crossover_projection_fixture():
    # First vintage year (FY2025, actual) is excluded; major health care
    # is put on a net basis via the Medicare offsetting-receipts leg.
    df = sovereign.parse_cbo_crossover_projection(load("cbo_ten_year_budget.csv"))
    assert df["date"].to_list() == [
        dt.date(2026, 9, 30),
        dt.date(2030, 9, 30),
        dt.date(2031, 9, 30),
        dt.date(2036, 9, 30),
    ]
    approx(df["value"][1], 87.525275)
    approx(df["value"][2], 88.877418)
    approx(df["value"][3], 96.448022)
    # The 100%-by-2030/31 claim fails on this vintage.
    assert df["value"][1] < 100.0 and df["value"][2] < 100.0
    print("ok test_cbo_crossover_projection_fixture")


def test_cbo_catalog_latest_vintage():
    url = sovereign.cbo_latest_annual_fy_url(
        load("cbo_catalog.json"), "ten_year_budget"
    )
    assert url.endswith(
        "data/budget/ten_year_budget/annual_fy_2026-02.csv"
    ), url
    try:
        sovereign.cbo_latest_annual_fy_url(load("cbo_catalog.json"), "nope")
    except RuntimeError:
        pass
    else:
        raise AssertionError("unknown CBO identifier must raise")
    print("ok test_cbo_catalog_latest_vintage")


def test_fiscal_data_rows_retries_transient_failures():
    # Dec 7, 2026: the MSPD fetch failed on a single non-JSON error
    # payload ("Expecting value: line 1 column 1 (char 0)"). A transient
    # bad response must be retried, not fatal.
    calls = {"n": 0}
    good = {
        "data": [
            {
                "record_date": "2026-10-31",
                "security_type_desc": "Total Marketable",
                "security_class_desc": "",
                "debt_held_public_mil_amt": "1000",
            }
        ],
        "meta": {"total-pages": 1},
    }

    def flaky(url, timeout=90):
        calls["n"] += 1
        if calls["n"] == 1:
            return "<!doctype html><html>503 Service Unavailable</html>"
        if calls["n"] == 2:
            raise RuntimeError("curl fetch failed: rc=28")
        return json.dumps(good)

    rows = sovereign.fiscal_data_rows(
        "v1/debt/mspd/mspd_table_1", {"fields": "record_date"},
        transport=flaky, _sleep=lambda s: None,
    )
    assert len(rows) == 1 and calls["n"] == 3, (rows, calls)
    print("ok test_fiscal_data_rows_retries_transient_failures")


def test_fiscal_data_rows_gives_up_after_retries():
    # A persistently bad payload still fails — but loudly, naming the
    # endpoint and page, after exactly 3 attempts.
    calls = {"n": 0}

    def always_html(url, timeout=90):
        calls["n"] += 1
        return "<!doctype html><html>503 Service Unavailable</html>"

    try:
        sovereign.fiscal_data_rows(
            "v1/debt/mspd/mspd_table_1", {"fields": "record_date"},
            transport=always_html, _sleep=lambda s: None,
        )
    except RuntimeError as e:
        assert "mspd_table_1" in str(e) and "3 attempts" in str(e), e
        assert calls["n"] == 3, calls
    else:
        raise AssertionError("persistent non-JSON payload must raise")
    print("ok test_fiscal_data_rows_gives_up_after_retries")


def test_curl_transport_rejects_http_error():
    # curl -sL exits 0 on HTTP errors; without -f an error page would
    # reach the JSON parser as if it were data. Serve a 503 locally
    # and require a clear transport failure instead.
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(503)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html>503 Service Unavailable</html>")

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    try:
        sovereign.curl_transport(
            f"http://127.0.0.1:{server.server_address[1]}/x", timeout=30
        )
    except RuntimeError as e:
        assert "rc=" in str(e), e
    else:
        raise AssertionError("HTTP 503 must fail the transport")
    finally:
        server.server_close()
    print("ok test_curl_transport_rejects_http_error")


def test_mspd_bill_share_fixture():
    rows = json.loads(load("mspd_table_1.json"))["data"]
    df = sovereign.parse_mspd_bill_share(rows)
    assert df["date"].to_list() == [dt.date(2026, 9, 30), dt.date(2026, 10, 31)]
    approx(df["value"][0], 22.373321)
    approx(df["value"][1], 22.973630)
    print("ok test_mspd_bill_share_fixture")


def test_mspd_wam_fixture_dedupes_reopenings():
    rows = json.loads(load("mspd_table_3.json"))["data"]
    df = sovereign.parse_mspd_wam(rows)
    assert df["date"].to_list() == [dt.date(2026, 9, 30)]
    approx(df["value"][0], 2.252759)
    # Removing the duplicate reopening row must not change the result:
    # the CUSIP is counted once, at its largest outstanding amount.
    df2 = sovereign.parse_mspd_wam(rows[:-1])
    approx(df2["value"][0], df["value"][0], tol=1e-9)
    print("ok test_mspd_wam_fixture_dedupes_reopenings")


def test_auction_monthly_fixture():
    records = json.loads(load("treasurydirect_auctions.json"))
    out = sovereign.parse_auction_monthly(records)
    assert out["indirect_share"]["date"].to_list() == [dt.date(2026, 11, 1)]
    approx(out["indirect_share"]["value"][0], 56.328839)
    approx(out["dispersion_bp"]["value"][0], 6.570769)
    # Pre-August-2021 months (bond-only coverage) are excluded.
    old = [dict(r, competitiveAuctionCloseDate="2020-05-15T00:00:00")
           for r in records]
    try:
        sovereign.parse_auction_monthly(old)
    except RuntimeError:
        pass
    else:
        raise AssertionError("bond-only early months must not produce a series")
    print("ok test_auction_monthly_fixture")


def test_sovereign_segment_wiring():
    seg = SEGMENTS["sovereign"]
    assert seg["title"] == "Sovereign & Fiscal"
    keys = list(seg["indicators"])
    assert keys == [
        "fiscal_crossover_actual",
        "fiscal_crossover_projection",
        "debt_held_public_gdp",
        "bill_share_marketable",
        "marketable_wam",
        "auction_indirect_share",
        "auction_dispersion",
        "auction_tail_wi",
        "foreign_holder_share",
    ], keys
    # Proxies are labelled; the true when-issued tail stays pending.
    assert seg["indicators"]["marketable_wam"]["status"] == "live-proxy"
    assert seg["indicators"]["auction_dispersion"]["status"] == "live-proxy"
    assert seg["indicators"]["foreign_holder_share"]["status"] == "live-proxy"
    assert seg["indicators"]["auction_tail_wi"]["status"] == "pending-sourcing"
    assert seg["indicators"]["debt_held_public_gdp"]["fred_id"] == "FYGFGDQ188S"
    # Committed CSVs exist for every fetchable sovereign indicator.
    for k, ind in seg["indicators"].items():
        if ind["status"] == "pending-sourcing":
            continue
        p = REPO / "data" / "pulse" / "sovereign" / f"{k}.csv"
        assert p.exists() and p.stat().st_size > 0, p
    print("ok test_sovereign_segment_wiring")


if __name__ == "__main__":
    test_cbo_crossover_actual_fixture()
    test_cbo_crossover_projection_fixture()
    test_cbo_catalog_latest_vintage()
    test_fiscal_data_rows_retries_transient_failures()
    test_fiscal_data_rows_gives_up_after_retries()
    test_curl_transport_rejects_http_error()
    test_mspd_bill_share_fixture()
    test_mspd_wam_fixture_dedupes_reopenings()
    test_auction_monthly_fixture()
    test_sovereign_segment_wiring()
    print("all pulse-sovereign tests pass")
