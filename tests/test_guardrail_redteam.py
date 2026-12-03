"""Red-team regression tests for report-number guardrail behavior."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from engine.guardrail import verify_report_numbers
from engine.report_synthesizer import ReportSynthesizer


_DATA_PATH = Path(__file__).resolve().parents[1] / "eval" / "redteam_cases.json"
_DATA = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
_ALLOWED_NUMBERS = _DATA["allowed_numbers"]
_CASES = _DATA["cases"]


def _parameters() -> list[Any]:
    if len(_CASES) != 22:
        raise ValueError(f"Expected 22 red-team cases, found {len(_CASES)}")

    parameters = []
    for case in _CASES:
        marks = []
        if case["expected_current"] == "KNOWN_LIMITATION":
            marks.append(
                pytest.mark.xfail(strict=True, reason=case["note"])
            )
        parameters.append(pytest.param(case, id=case["id"], marks=marks))
    return parameters


@pytest.mark.parametrize("case", _parameters())
def test_guardrail_redteam(case: dict[str, Any]) -> None:
    allowed_numbers = [*_ALLOWED_NUMBERS, *case.get("allowed_numbers_extra", [])]
    result = verify_report_numbers(case["text"], allowed_numbers)
    blocked = bool(result["hallucination_flag"])

    assert blocked == (case["target"] == "BLOCK")
    if case["category"] == "directional_polarity":
        assert result["polarity_violation"] is blocked


def test_no_false_blocks_in_deterministic_templates_and_saved_live_outputs(
    tmp_path: Path,
) -> None:
    """All seven report templates pass; no live LLM text is stored in this repository."""
    synthesizer = ReportSynthesizer(audit_log_path=tmp_path / "audit_log.jsonl")
    report = synthesizer.generate_report(track="both")
    samples = [
        (section_id, block["content"], report["allowed_numbers"])
        for section_id, block in report["sections"].items()
    ]

    # Repository search found no saved live LLM response text; audit records store metadata only.
    recorded_live_outputs: list[tuple[str, str, list[float]]] = []
    samples.extend(recorded_live_outputs)
    assert len(report["sections"]) == 7

    for source, text, allowed_numbers in samples:
        result = verify_report_numbers(text, allowed_numbers)
        assert result["hallucination_flag"] is False, source
        assert result["polarity_violation"] is False, source
