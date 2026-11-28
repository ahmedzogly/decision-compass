"""Regression tests for the complete deterministic Golden Set evaluation."""

from __future__ import annotations

import json
from typing import Any

from eval.run_evaluation import GOLDEN_SET_PATH, run_evaluation


def test_golden_set_has_complete_coverage_and_no_unfilled_answers() -> None:
    with GOLDEN_SET_PATH.open("r", encoding="utf-8") as golden_file:
        golden: dict[str, Any] = json.load(golden_file)

    items = golden["items"]
    assert len(items) == 20
    assert [item["id"] for item in items] == [f"GS-{index:03d}" for index in range(1, 21)]
    coverage_by_id = {item["id"]: item for item in golden["coverage_plan"]}
    assert {item["id"] for item in items} == set(coverage_by_id)
    assert all(
        item[field] == coverage_by_id[item["id"]][field]
        for item in items
        for field in ("category", "track", "language")
    )
    assert {item["track"] for item in items} == {
        "oil_to_budget",
        "rates_to_debt_service",
    }
    assert sum(item["track"] == "oil_to_budget" for item in items) == 10
    assert sum(item["track"] == "rates_to_debt_service" for item in items) == 10
    assert sum(item["category"] == "temporal_comparison" for item in items) == 7
    assert sum(item["category"] == "arabic_table_extraction" for item in items) == 7
    assert sum(item["category"] == "scenario_calculation" for item in items) == 6
    assert sum(
        item["category"] == "temporal_comparison" and item["language"] == "ar"
        for item in items
    ) == 4
    assert sum(
        item["category"] == "temporal_comparison" and item["language"] == "en"
        for item in items
    ) == 3
    assert sum(
        item["category"] == "arabic_table_extraction" and item["language"] == "ar"
        for item in items
    ) == 5
    assert sum(
        item["category"] == "arabic_table_extraction" and item["language"] == "en"
        for item in items
    ) == 2
    assert sum(
        item["category"] == "scenario_calculation" and item["language"] == "ar"
        for item in items
    ) == 3
    assert sum(
        item["category"] == "scenario_calculation" and item["language"] == "en"
        for item in items
    ) == 3
    assert all(item["expected"]["value"] is not None for item in items)
    assert all(
        item["expected"].get("formula_ref") in {"oil_path", "rate_path"}
        and item["inputs"]
        for item in items
        if item["category"] == "scenario_calculation"
    )


def test_golden_set_evaluation_meets_regression_thresholds() -> None:
    results = run_evaluation(write_report=False)

    assert results["passed"] is True
    assert results["metrics"]["question_count"] == 20
    assert results["metrics"]["passed_count"] == 20
    assert results["metrics"]["numerical_accuracy_pct"] > 95.0
    assert results["metrics"]["citation_grounding_pct"] == 100.0
    assert results["metrics"]["calculation_hallucination_rate_pct"] == 0.0
    assert all(item["status"] == "PASS" for item in results["items"])

    gs005 = next(item for item in results["items"] if item["id"] == "GS-005")
    assert gs005["gs005_integrity"]["verified"]["passed"] is True
    assert gs005["gs005_integrity"]["reversed"]["passed"] is False
    assert gs005["gs005_integrity"]["reversed_number_check"]["hallucination_flag"] is True
