"""Automated tests for Decision Compass fiscal engine, guardrail, and API."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import app
from engine.fiscal_engine import FiscalEngine, load_assumptions
from engine.guardrail import verify_report_numbers, verify_table_integrity


@pytest.fixture
def isolated_engine(tmp_path: Path) -> FiscalEngine:
    audit_file = tmp_path / "audit_log.jsonl"
    return FiscalEngine(audit_log_path=audit_file)


def test_gs001_oil_downside_brent_110(isolated_engine: FiscalEngine) -> None:
    """GS-001: Brent=110 produces delta_deficit=129.5 EGP bn with provenance tag."""
    result = isolated_engine.run_oil_scenario(brent_usd=110)

    assert result["delta_subsidy"] == pytest.approx(140.0, abs=1e-4)
    assert result["delta_revenue"] == pytest.approx(10.5, abs=1e-4)
    assert result["delta_deficit"] == pytest.approx(129.5, abs=1e-4)
    assert result["deficit_pct_gdp"] == pytest.approx(5.5066, abs=1e-3)
    assert result["provenance_tag"] == "[محسوب برمجياً - Python]"
    assert "budget_brent_price" in result["assumptions_used"]


def test_gs002_rate_downside_5_25(isolated_engine: FiscalEngine) -> None:
    """GS-002: Global rate=5.25% runs cleanly and matches the two-channel rate_path formula."""
    result = isolated_engine.run_rate_scenario(global_rate_pct=5.25)

    # Expected from config/fiscal_assumptions.json:
    # delta_rate_pp = 5.25 - 4.0 = 1.25
    # delta_external = 3892.0 * 0.5 * (1.25/100) * 0.6 = 14.595
    # delta_domestic = 11072.3 * 0.342 * (1.25 * 0.5 / 100) = 23.66704125
    # delta_interest = 38.26204125
    # interest_to_revenue = (2298.0 + 38.26204125) / 4054 = 0.576285654
    assert result["delta_rate_pp"] == pytest.approx(1.25, abs=1e-4)
    assert result["delta_external"] == pytest.approx(14.595, abs=1e-4)
    assert result["delta_domestic"] == pytest.approx(23.6670, abs=1e-4)
    assert result["delta_interest"] == pytest.approx(38.2620, abs=1e-4)
    assert result["interest_to_revenue"] == pytest.approx(0.576286, abs=1e-5)
    assert result["provenance_tag"] == "[محسوب برمجياً - Python]"


def test_overrides_and_audit_log(isolated_engine: FiscalEngine) -> None:
    """Overrides apply in memory without mutating config and write to audit_log.jsonl."""
    before = load_assumptions()
    result = isolated_engine.run_oil_scenario(
        brent_usd=110,
        overrides={"pass_through_ratio": 0.5},
    )
    after = load_assumptions()

    # (110 - 75) * 4.0 * (1 - 0.5) = 70.0; 70.0 - 10.5 = 59.5
    assert result["delta_subsidy"] == pytest.approx(70.0, abs=1e-4)
    assert result["delta_deficit"] == pytest.approx(59.5, abs=1e-4)
    assert result["overrides_applied"] == {"pass_through_ratio": 0.5}
    assert before == after

    lines = isolated_engine.audit_log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["action"] == "run_oil_scenario"
    assert entry["overrides_applied"] == {"pass_through_ratio": 0.5}


def test_run_all_scenarios(isolated_engine: FiscalEngine) -> None:
    """run_all_scenarios executes upside, baseline, and downside for a track."""
    oil_all = isolated_engine.run_all_scenarios("oil_path")
    assert set(oil_all["scenarios"].keys()) == {"upside", "baseline", "downside"}
    assert oil_all["scenarios"]["downside"]["delta_deficit"] == pytest.approx(129.5, abs=1e-4)

    rate_all = isolated_engine.run_all_scenarios("rate_path")
    assert set(rate_all["scenarios"].keys()) == {"upside", "baseline", "downside"}
    assert rate_all["scenarios"]["baseline"]["delta_interest"] == pytest.approx(0.0, abs=1e-4)


def test_needs_input_null_halts_track(isolated_engine: FiscalEngine) -> None:
    """Setting a required parameter to None raises a clear error."""
    with pytest.raises(ValueError, match="budget_reference_rate"):
        isolated_engine.run_rate_scenario(
            global_rate_pct=5.25,
            overrides={"budget_reference_rate": None},
        )


def test_gs005_table_integrity_valid_and_rtl_reversed() -> None:
    """GS-005: Passes on 78,579 and flags silent RTL reversal 68,722."""
    components_2025 = {
        "bilateral": 9839,
        "intl_orgs": 39544,
        "bonds": 28740,
        "paris_club": 456,
    }

    valid = verify_table_integrity(
        rows=components_2025,
        total_row=78579,
        fx_check={"usd_value": 78579, "egp_value": 3892047},
    )
    assert valid["passed"] is True
    assert valid["cross_foot_ok"] is True
    assert valid["fx_check_ok"] is True
    assert valid["implied_fx"] == pytest.approx(49.5304, abs=1e-3)

    reversed_rtl = verify_table_integrity(
        rows=components_2025,
        total_row=68722,
        fx_check={"usd_value": 68722, "egp_value": 3892047},
    )
    assert reversed_rtl["passed"] is False
    assert reversed_rtl["cross_foot_ok"] is False
    assert reversed_rtl["fx_check_ok"] is False
    assert len(reversed_rtl["errors"]) == 2


def test_gs005_fastapi_endpoint_uses_source_extracts() -> None:
    """The governance endpoint rejects the reversed reading and accepts the verified one."""
    client = TestClient(app)

    response = client.get("/guardrail/gs-005")

    assert response.status_code == 200
    readings = response.json()["readings"]
    assert readings["rtl_reversed"]["total_usd_m"] == 68722
    assert readings["rtl_reversed"]["guardrail"]["passed"] is False
    assert readings["verified"]["total_usd_m"] == 78579
    assert readings["verified"]["guardrail"]["passed"] is True
    assert response.json()["source"]["pdf_page"] == 3


def test_verify_report_numbers_grounded_and_hallucinated() -> None:
    """verify_report_numbers accepts grounded Arabic/English numbers and flags hallucinations."""
    allowed = [110, 129.5, 5.51]

    good_text = "عند سعر برنت ١١٠ دولار، يرتفع العجز بمقدار ١٢٩٫٥ مليار جنيه ليصل إلى 5.51% من الناتج."
    ok = verify_report_numbers(good_text, allowed_numbers=allowed, tolerance=0.05)
    assert ok["passed"] is True
    assert ok["hallucination_flag"] is False
    assert ok["ungrounded_numbers"] == []

    bad_text = "عند سعر برنت 110 دولار، يرتفع العجز بمقدار 250.0 مليار جنيه."
    fail = verify_report_numbers(bad_text, allowed_numbers=allowed, tolerance=0.05)
    assert fail["passed"] is False
    assert fail["hallucination_flag"] is True
    assert len(fail["ungrounded_numbers"]) == 1
    assert fail["ungrounded_numbers"][0]["value"] == pytest.approx(250.0)


def test_fastapi_endpoints() -> None:
    """FastAPI endpoints respond with expected status codes and payloads."""
    client = TestClient(app)

    resp_assumptions = client.get("/assumptions")
    assert resp_assumptions.status_code == 200
    assert "base_parameters" in resp_assumptions.json()

    resp_oil = client.post("/scenarios/oil", json={"brent_usd": 110})
    assert resp_oil.status_code == 200
    assert resp_oil.json()["delta_deficit"] == pytest.approx(129.5, abs=1e-4)

    resp_rates = client.post("/scenarios/rates", json={"global_rate_pct": 5.25})
    assert resp_rates.status_code == 200
    assert resp_rates.json()["delta_interest"] == pytest.approx(38.2620, abs=1e-4)

    resp_guardrail = client.post(
        "/guardrail/verify-text",
        json={"generated_text": "الأثر هو 129.5 مليار جنيه", "allowed_numbers": [129.5]},
    )
    assert resp_guardrail.status_code == 200
    assert resp_guardrail.json()["passed"] is True
