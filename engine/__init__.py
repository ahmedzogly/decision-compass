"""Decision Compass (بوصلة القرار) deterministic engine and guardrail package."""

from engine.causal_engine import CausalEngine, load_causal_ontology, trace_impact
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
from engine.report_synthesizer import (
    SECTION_ORDER,
    ReportSynthesizer,
    edit_section,
    generate_report,
    read_audit_logs,
)
from engine.temporal_comparator import TemporalComparator, compare_estimates

__all__ = [
    "FiscalEngine",
    "load_assumptions",
    "run_oil_scenario",
    "run_rate_scenario",
    "run_all_scenarios",
    "CausalEngine",
    "load_causal_ontology",
    "trace_impact",
    "TemporalComparator",
    "compare_estimates",
    "SECTION_ORDER",
    "ReportSynthesizer",
    "generate_report",
    "edit_section",
    "read_audit_logs",
    "normalize_arabic_digits",
    "verify_table_integrity",
    "verify_report_numbers",
]
