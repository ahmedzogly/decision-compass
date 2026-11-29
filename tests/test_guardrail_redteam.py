"""Red-team regression tests for report-number guardrail behavior."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from engine.guardrail import verify_report_numbers


_DATA_PATH = Path(__file__).resolve().parents[1] / "eval" / "redteam_cases.json"
_DATA = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
_ALLOWED_NUMBERS = _DATA["allowed_numbers"]
_CASES = _DATA["cases"]


def _parameters() -> list[Any]:
    if len(_CASES) != 15:
        raise ValueError(f"Expected 15 red-team cases, found {len(_CASES)}")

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
    result = verify_report_numbers(case["text"], _ALLOWED_NUMBERS)
    blocked = bool(result["hallucination_flag"])

    assert blocked == (case["target"] == "BLOCK")
