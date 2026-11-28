"""Decision Compass (بوصلة القرار) deterministic engine and guardrail package."""

from engine.fiscal_engine import (
    FiscalEngine,
    load_assumptions,
    run_all_scenarios,
    run_oil_scenario,
    run_rate_scenario,
)
from engine.guardrail import (
    normalize_arabic_digits,
    verify_report_numbers,
    verify_table_integrity,
)

__all__ = [
    "FiscalEngine",
    "load_assumptions",
    "run_oil_scenario",
    "run_rate_scenario",
    "run_all_scenarios",
    "normalize_arabic_digits",
    "verify_table_integrity",
    "verify_report_numbers",
]
