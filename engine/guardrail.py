"""Deterministic verification and silent-error guardrail for Decision Compass.

Implements:
1. `verify_table_integrity`: Cross-footing + FX/RTL sanity checks (e.g. GS-005).
2. `verify_report_numbers`: Arabic/English digit normalization and hallucination check.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

_ARABIC_TO_ASCII_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬−", "01234567890123456789.,-")
_NUMBER_PATTERN = re.compile(r"(?<![A-Za-z0-9_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?")
_STRUCTURAL_REFERENCE_PATTERN = re.compile(
    r"""
    (?<!\d)\d{2,4}\s*/\s*\d{2,4}(?!\d)
    |(?<![\d.,])(?:199\d|20\d{2})(?![\d.,])
    |(?<![A-Za-z])(?:صفحة|ص|page|p)\s*\.?\s*\d+(?:,\d{3})*
    |(?:جدول|table)\s*\.?\s*\d+[a-z]?
    |(?:القسم|قسم)\s+(?:ال)?(?:أول|أولى|ثاني|ثانية|ثالث|ثالثة|رابع|رابعة|خامس|خامسة|سادس|سادسة|سابع|سابعة|ثامن|ثامنة|تاسع|تاسعة|عاشر|عاشرة)
    |(?:section|تقرير|report)\s*\.?\s*\d+[a-z]?
    """,
    re.IGNORECASE | re.VERBOSE,
)


def normalize_arabic_digits(text: str) -> str:
    """Convert Arabic-Indic / Eastern Arabic digits and separators to ASCII."""
    return text.translate(_ARABIC_TO_ASCII_DIGITS)


def _extract_numeric_values(
    rows: list[float | int] | dict[str, float | int] | list[dict[str, Any]],
) -> list[float]:
    if isinstance(rows, dict):
        return [float(v) for v in rows.values()]
    values: list[float] = []
    for item in rows:
        if isinstance(item, (int, float)):
            values.append(float(item))
        elif isinstance(item, dict):
            if "value" in item:
                values.append(float(item["value"]))
            else:
                values.extend(float(v) for v in item.values() if isinstance(v, (int, float)))
        else:
            raise TypeError(f"Unsupported row item type: {type(item).__name__}")
    return values


def verify_table_integrity(
    rows: list[float | int] | dict[str, float | int] | list[dict[str, Any]],
    total_row: float | int,
    fx_check: dict[str, float] | None = None,
    tolerance: float = 0.5,
) -> dict[str, Any]:
    """Verify table cross-footing and optional FX/RTL sanity check.

    Args:
        rows: Component values (list of numbers, dict of {name: value}, or list of dicts).
        total_row: Reported total value to validate against the sum of components.
        fx_check: Optional dict for FX/RTL sanity check, e.g.:
            {
                "usd_value": 78579,
                "egp_value": 3892047,
                "min_fx": 40.0,   # optional (default 30.0)
                "max_fx": 55.0,   # optional (default 55.0)
                "expected_fx": 49.5,      # optional
                "fx_tolerance": 2.0       # optional
            }
        tolerance: Allowed absolute difference for cross-footing.
    """
    component_values = _extract_numeric_values(rows)
    computed_sum = sum(component_values)
    reported_total = float(total_row)
    diff = abs(computed_sum - reported_total)
    cross_foot_ok = diff <= tolerance

    errors: list[str] = []
    if not cross_foot_ok:
        errors.append(
            f"Cross-footing mismatch: sum(rows)={computed_sum} != total_row={reported_total} (diff={diff})"
        )

    fx_check_ok: bool | None = None
    implied_fx: float | None = None
    if fx_check is not None:
        usd_val = float(fx_check["usd_value"])
        egp_val = float(fx_check["egp_value"])
        if usd_val == 0:
            fx_check_ok = False
            errors.append("FX sanity check failed: usd_value cannot be zero.")
        else:
            implied_fx = egp_val / usd_val
            min_fx = float(fx_check.get("min_fx", 30.0))
            max_fx = float(fx_check.get("max_fx", 55.0))
            fx_check_ok = min_fx <= implied_fx <= max_fx

            if "expected_fx" in fx_check:
                fx_tol = float(fx_check.get("fx_tolerance", 2.0))
                if abs(implied_fx - float(fx_check["expected_fx"])) > fx_tol:
                    fx_check_ok = False

            if not fx_check_ok:
                errors.append(
                    f"FX/RTL sanity check failed: implied FX={implied_fx:.2f} EGP/USD "
                    f"outside expected range [{min_fx}, {max_fx}] (possible RTL reversal)."
                )

    passed = cross_foot_ok and (fx_check_ok is not False)
    return {
        "passed": passed,
        "cross_foot_ok": cross_foot_ok,
        "computed_sum": round(computed_sum, 4),
        "total_row": reported_total,
        "diff": round(diff, 4),
        "fx_check_ok": fx_check_ok,
        "implied_fx": round(implied_fx, 4) if implied_fx is not None else None,
        "errors": errors,
    }


def _extract_numbers_from_text(text: str) -> list[tuple[str, float, bool]]:
    """Extract numeric claims after normalizing digits and masking references."""
    normalized = normalize_arabic_digits(text)
    filtered = _STRUCTURAL_REFERENCE_PATTERN.sub(" ", normalized)
    extracted: list[tuple[str, float, bool]] = []
    for match in _NUMBER_PATTERN.finditer(filtered):
        token = match.group(0)
        is_pct = token.endswith("%")
        clean = token.rstrip("%").replace(",", "")
        try:
            val = float(clean)
        except ValueError:
            continue
        extracted.append((token, val, is_pct))
    return extracted


def verify_report_numbers(
    generated_text: str,
    allowed_numbers: Iterable[float | int],
    tolerance: float = 0.05,
) -> dict[str, Any]:
    """Verify every number in generated_text against allowed_numbers within tolerance.

    Supports Arabic-Indic digits (٠–٩) and percentage representations of ratios.
    """
    allowed = [float(x) for x in allowed_numbers]
    extracted = _extract_numbers_from_text(generated_text)

    ungrounded: list[dict[str, Any]] = []
    for token, val, is_pct in extracted:
        if is_pct:
            percent_tolerance = min(tolerance, 0.01)
            matched = any(abs(val - ref) <= percent_tolerance for ref in allowed)
            if not matched:
                fraction = val / 100.0
                for ref in allowed:
                    fraction_tolerance = min(tolerance / 100.0, 0.01)
                    if ref != 0:
                        fraction_tolerance = min(fraction_tolerance, abs(ref) * 0.005)
                    if abs(fraction - ref) <= fraction_tolerance:
                        matched = True
                        break
        else:
            matched = any(abs(val - ref) <= tolerance for ref in allowed)
        if not matched:
            ungrounded.append({"token": token, "value": val})

    hallucination_flag = len(ungrounded) > 0
    return {
        "passed": not hallucination_flag,
        "hallucination_flag": hallucination_flag,
        "extracted_count": len(extracted),
        "extracted_numbers": [val for _, val, _ in extracted],
        "ungrounded_numbers": ungrounded,
    }
