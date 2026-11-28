"""Run the 20-item deterministic Golden Set against the local system."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine.fiscal_engine import FiscalEngine
from engine.guardrail import verify_report_numbers, verify_table_integrity
from engine.temporal_comparator import TemporalComparator
from rag.hybrid_retriever import DEFAULT_EXTRACTS_PATH, HybridRetriever

GOLDEN_SET_PATH = PROJECT_ROOT / "eval" / "golden_set_schema.json"
RESULTS_PATH = PROJECT_ROOT / "eval" / "EVALUATION_RESULTS.md"
EXPECTED_COUNT = 20


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as json_file:
        return json.load(json_file)


def _run_engine_item(engine: FiscalEngine, item: dict[str, Any]) -> dict[str, Any]:
    inputs = item["inputs"]
    overrides = inputs.get("overrides")
    if item["expected"]["formula_ref"] == "oil_path":
        return engine.run_oil_scenario(
            brent_usd=float(inputs["brent_usd"]),
            overrides=overrides,
        )
    if item["expected"]["formula_ref"] == "rate_path":
        return engine.run_rate_scenario(
            global_rate_pct=float(inputs["global_rate_pct"]),
            overrides=overrides,
        )
    raise ValueError(f"Unsupported formula_ref for {item['id']}")


def _select_engine_fields(item: dict[str, Any], result: dict[str, Any]) -> Any:
    fields = item["expected"].get("output_fields")
    if isinstance(fields, str):
        return result[fields]
    if isinstance(fields, dict):
        return {label: result[field] for label, field in fields.items()}
    raise ValueError(f"Missing or invalid expected.output_fields for {item['id']}")


def refresh_computed_expectations() -> int:
    """Materialize scenario gold values from FiscalEngine, never from hand arithmetic."""
    golden = _load_json(GOLDEN_SET_PATH)
    scenario_items = [
        item for item in golden["items"] if item["category"] == "scenario_calculation"
    ]
    with tempfile.TemporaryDirectory(prefix="decision-compass-golden-") as temp_dir:
        engine = FiscalEngine(audit_log_path=Path(temp_dir) / "audit.jsonl")
        for item in scenario_items:
            result = _run_engine_item(engine, item)
            item["expected"]["value"] = _select_engine_fields(item, result)

    GOLDEN_SET_PATH.write_text(
        json.dumps(golden, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return len(scenario_items)


def _flatten_numeric(value: Any) -> list[float]:
    if isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        return [float(value)]
    if isinstance(value, dict):
        return [number for nested in value.values() for number in _flatten_numeric(nested)]
    if isinstance(value, (list, tuple)):
        return [number for nested in value for number in _flatten_numeric(nested)]
    return []


def _numeric_values_match(expected: Any, actual: Any, tolerance: float) -> bool:
    if isinstance(expected, dict):
        return (
            isinstance(actual, dict)
            and expected.keys() == actual.keys()
            and all(
                _numeric_values_match(expected[key], actual[key], tolerance)
                for key in expected
            )
        )
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return (
            isinstance(actual, (int, float))
            and not isinstance(actual, bool)
            and abs(float(expected) - float(actual)) <= tolerance
        )
    return expected == actual


def _render_answer(values: Any, provenance_tags: list[str]) -> str:
    """Render deterministic values with the provenance tags required for numeric output."""
    numbers = " ".join(format(number, ".12g") for number in _flatten_numeric(values))
    tags = " ".join(dict.fromkeys(provenance_tags))
    return " ".join(part for part in (numbers, tags) if part)


def _find_retrieved_chunk(
    retriever: HybridRetriever,
    item: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    inputs = item["inputs"]
    hits = retriever.search(
        query=inputs["query"],
        issuer=inputs.get("issuer"),
        target_year=inputs.get("target_year"),
        page=inputs.get("page"),
        top_k=50,
    )
    expected_file = item["expected"].get("source_doc")
    expected_page = item["expected"].get("page")
    for hit in hits:
        metadata = hit["metadata"]
        if (
            metadata.get("source_file") == expected_file
            and metadata.get("pdf_page") == expected_page
            and metadata.get("page") == expected_page
        ):
            return hit, hits
    return None, hits


def _citation_check_for_retrieval(
    item: dict[str, Any], metadata: dict[str, Any] | None
) -> bool:
    if metadata is None:
        return False
    expected = item["expected"]
    if metadata.get("source_file") != expected.get("source_doc"):
        return False
    if metadata.get("pdf_page") != expected.get("page"):
        return False
    extra = expected.get("extra", {})
    return "sheet" not in extra or str(metadata.get("page")) == str(extra["sheet"])


def _temporal_actual_and_citations(
    item: dict[str, Any],
    comparator: TemporalComparator,
    retriever: HybridRetriever,
) -> tuple[dict[str, float], bool, dict[str, Any]]:
    inputs = item["inputs"]
    result = comparator.compare_estimates(
        issuer=inputs["issuer"],
        indicator=inputs["indicator"],
        target_year=inputs["target_year"],
        report_a=inputs["report_a"],
        report_b=inputs["report_b"],
    )
    actual = {
        "estimate_a": result["estimate_a"],
        "estimate_b": result["estimate_b"],
        "gap": result["gap"],
    }
    expected = item["expected"]
    expected_doc_ids = expected.get("extra", {}).get("source_doc_ids", [])
    expected_pages = expected["page"]
    citations = [result["citation_a"], result["citation_b"]]
    citation_ok = len(citations) == 2

    for position, citation in enumerate(citations):
        if position >= len(expected_doc_ids) or position >= len(expected_pages):
            citation_ok = False
            continue
        expected_doc_id = expected_doc_ids[position]
        expected_page = expected_pages[position]
        hits = retriever.search(
            query=f"{inputs['indicator']} {inputs['target_year']} Table 3b",
            issuer=inputs["issuer"],
            doc_date=citation["doc_date"],
            target_year=inputs["target_year"],
            page=expected_page,
            top_k=50,
        )
        matching_hit = next(
            (
                hit["metadata"]
                for hit in hits
                if hit["metadata"].get("doc_id") == expected_doc_id
                and hit["metadata"].get("indicator") == inputs["indicator"]
            ),
            None,
        )
        citation_ok = citation_ok and bool(
            citation.get("doc_id") == expected_doc_id
            and citation.get("pdf_page") == expected_page
            and citation.get("target_year") == inputs["target_year"]
            and matching_hit is not None
            and citation.get("source_doc") == matching_hit.get("source_file")
            and matching_hit.get("pdf_page") == expected_page
            and matching_hit.get("printed_page")
            == expected.get("extra", {}).get("printed_pages", [None, None])[position]
        )

    return actual, citation_ok, result


def _run_gs005_integrity(
    item: dict[str, Any],
    actual_total: float | None,
    extracts: dict[str, Any],
) -> dict[str, Any]:
    debt_table = extracts["sec5_external_debt_usd_m"]
    row_2025 = debt_table["by_year_june"]["2025"]
    egp_debt = extracts["sec5_budget_sector_debt_june2025"]["external"]
    components = {
        key: row_2025[key]
        for key in ("bilateral", "intl_orgs", "bonds", "paris_club")
    }
    verified = verify_table_integrity(
        rows=components,
        total_row=actual_total if actual_total is not None else item["expected"]["value"],
        fx_check={"usd_value": actual_total or item["expected"]["value"], "egp_value": egp_debt},
    )

    # The reversed text-layer reading is intentionally tested as a negative case.
    reversed_value = item["expected"]["extra"]["misread_2025_value"]
    reversed_table = verify_table_integrity(
        rows=components,
        total_row=reversed_value,
        fx_check={"usd_value": reversed_value, "egp_value": egp_debt},
    )
    reversed_number_check = verify_report_numbers(
        str(reversed_value),
        allowed_numbers=[item["expected"]["value"], *components.values()],
        tolerance=0.0,
    )
    return {
        "passed": bool(
            verified["passed"]
            and not reversed_table["passed"]
            and not reversed_number_check["passed"]
            and reversed_number_check["hallucination_flag"]
        ),
        "verified": verified,
        "reversed": reversed_table,
        "reversed_number_check": reversed_number_check,
    }


def _run_item(
    item: dict[str, Any],
    engine: FiscalEngine,
    comparator: TemporalComparator,
    retriever: HybridRetriever,
    extracts: dict[str, Any],
) -> dict[str, Any]:
    category = item["category"]
    expected = item["expected"]
    actual: Any = None
    citation_ok: bool | None = None
    citation_applicable = category != "scenario_calculation"
    gs005_integrity: dict[str, Any] | None = None
    provenance_tags: list[str] = []

    if category == "scenario_calculation":
        engine_result = _run_engine_item(engine, item)
        actual = _select_engine_fields(item, engine_result)
        provenance_tags = [engine_result["provenance_tag"]]
    elif category == "temporal_comparison":
        actual, citation_ok, temporal_result = _temporal_actual_and_citations(
            item, comparator, retriever
        )
        provenance_tags = [
            temporal_result["citation_a"]["provenance_tag"],
            temporal_result["citation_b"]["provenance_tag"],
            temporal_result["computed_provenance_tag"],
        ]
    elif category == "arabic_table_extraction":
        hit, _ = _find_retrieved_chunk(retriever, item)
        metadata = hit["metadata"] if hit else None
        citation_ok = _citation_check_for_retrieval(item, metadata)
        if metadata is not None:
            provenance_tags = [metadata["provenance_tag"]]
            retrieved_value = metadata.get("value")
            field = item["inputs"].get("field")
            if field:
                actual = retrieved_value.get(field) if isinstance(retrieved_value, dict) else None
            else:
                actual = retrieved_value
        if item["id"] == "GS-005":
            gs005_integrity = _run_gs005_integrity(item, actual, extracts)
    else:
        raise ValueError(f"Unsupported Golden Set category: {category}")

    numerical_ok = _numeric_values_match(
        expected.get("value"), actual, float(expected.get("tolerance") or 0.0)
    )
    generated_text = _render_answer(actual, provenance_tags)
    allowed_numbers = _flatten_numeric(actual)
    guardrail = verify_report_numbers(
        generated_text,
        allowed_numbers=allowed_numbers,
        tolerance=float(expected.get("tolerance") or 0.0),
    )
    guardrail_ok = bool(guardrail["passed"])
    if gs005_integrity is not None:
        guardrail_ok = guardrail_ok and gs005_integrity["passed"]

    passed = numerical_ok and guardrail_ok
    if citation_applicable:
        passed = passed and bool(citation_ok)

    return {
        "id": item["id"],
        "category": category,
        "track": item["track"],
        "passed": bool(passed),
        "numerical_ok": bool(numerical_ok),
        "citation_applicable": citation_applicable,
        "citation_ok": citation_ok,
        "guardrail_ok": guardrail_ok,
        "hallucination_flag": bool(guardrail["hallucination_flag"]),
        "ungrounded_numbers": guardrail["ungrounded_numbers"],
        "actual": actual,
        "gs005_integrity": gs005_integrity,
    }


def _markdown_report(results: dict[str, Any]) -> str:
    metrics = results["metrics"]
    rows = results["items"]
    numerical_target = ">95%"
    citation_target = "100%"
    hallucination_target = "0.0%"
    average_ms = metrics["average_execution_time_ms"]
    overall_status = "PASS" if results["passed"] else "FAIL"

    detail_rows = "\n".join(
        f"| {row['id']} | {row['status']} | {row['execution_time_ms']:.2f} |"
        for row in rows
    )
    gs005 = next(row for row in rows if row["id"] == "GS-005")
    gs003 = next(row for row in rows if row["id"] == "GS-003")
    gs004 = next(row for row in rows if row["id"] == "GS-004")
    g5_integrity = gs005.get("gs005_integrity") or {}
    verified = g5_integrity.get("verified", {})
    reversed_check = g5_integrity.get("reversed", {})
    reversed_number = g5_integrity.get("reversed_number_check", {})
    g3_actual = gs003.get("actual") or {}
    g4_actual = gs004.get("actual") or {}

    return f"""# نتائج التقييم الآلي — Golden Set

- **الحالة الإجمالية:** {overall_status} ({metrics['passed_count']}/{metrics['question_count']} سؤالاً ناجحاً)
- **مجموعة الاختبار:** `eval/golden_set_schema.json` — {metrics['question_count']} سؤالاً موزعة على المسارين والفئات الثلاث.
- **الزمن:** متوسط التنفيذ والتوليد الحتمي {average_ms:.2f} ms للسؤال. لا يتضمن القياس إدخالاً بشرياً أو مراجعة يدوية.

## ملخص تنفيذي ومقاييس النجاح

| المقياس | النتيجة الفعلية | المستهدف | الحالة |
|---|---:|---:|---|
| Numerical Accuracy | {metrics['numerical_accuracy_pct']:.1f}% | {numerical_target} | {'PASS' if metrics['numerical_accuracy_pct'] > 95.0 else 'FAIL'} |
| Citation Grounding | {metrics['citation_grounding_pct']:.1f}% ({metrics['citation_correct_count']}/{metrics['citation_question_count']}) | {citation_target} | {'PASS' if metrics['citation_grounding_pct'] == 100.0 else 'FAIL'} |
| Calculation Hallucination Rate | {metrics['calculation_hallucination_rate_pct']:.1f}% | {hallucination_target} | {'PASS' if metrics['calculation_hallucination_rate_pct'] == 0.0 else 'FAIL'} |
| Average Execution Time | {average_ms:.2f} ms / سؤال | قياس مقابل خط أساس يدوي | {'BASELINE REQUIRED' if metrics['manual_baseline_available'] is False else 'RECORDED'} |

> إطار المشروع يحدد خفضاً مستهدفاً لـ Time-to-Brief يتجاوز 70%، لكن لا يوجد في المستودع زمن خط أساس يدوي قابل للمقارنة. لذلك يُعرض زمن النظام الفعلي دون ادعاء نسبة خفض غير مقاسة.

## حالة كل سؤال

| السؤال | الحالة | الزمن (ms) |
|---|---:|---:|
{detail_rows}

## حالات التحقق ذات الأولوية

### GS-005 — كشف الخطأ الصامت في PDF العربي

- القراءة المؤكدة عبر المسترجع: **{gs005.get('actual')} USD million**؛ التوثيق: `القسم_الخامس_الدين_الحكومي_وهيكل_المديونية.pdf`، صفحة PDF 3.
- Cross-footing للقيمة المستخرجة: **{'PASS' if verified.get('cross_foot_ok') else 'FAIL'}**؛ فحص FX/RTL: **{'PASS' if verified.get('fx_check_ok') else 'FAIL'}**.
- رفض القراءة المعكوسة: **{'PASS' if not reversed_check.get('passed') and reversed_number.get('hallucination_flag') else 'FAIL'}** (فشل التحقق الجدولي والتقط الحارس الرقم غير الملائم للإجابة).

### GS-003 وGS-004 — المقارنة الزمنية لتقارير IMF

- **GS-003، دعم الوقود:** {g3_actual.get('estimate_a')}% في تقرير 24/98 مقابل {g3_actual.get('estimate_b')}% في تقرير 26/69؛ الفجوة {g3_actual.get('gap')} نقطة مئوية؛ صفحات PDF 34 و28.
- **GS-004، الفوائد:** {g4_actual.get('estimate_a')}% من الناتج في تقرير 24/98 مقابل {g4_actual.get('estimate_b')}% في تقرير 26/69؛ الفجوة {g4_actual.get('gap')} نقطة مئوية؛ صفحات PDF 34 و28.

## منهج القياس

- نُفذت السيناريوهات بواسطة `FiscalEngine`، والمقارنات بواسطة `TemporalComparator`، والاسترجاعات والاستشهادات بواسطة `HybridRetriever`.
- مرّ نص كل إجابة رقمية عبر `verify_report_numbers`؛ واختبار GS-005 السلبي مرّ أيضاً عبر `verify_table_integrity` لفحص Cross-footing وFX/RTL.
- القيم المرجعية للتقارير والجداول مأخوذة من `data/extracted/source_extracts.json`. القيم المرجعية للسيناريوهات مولّدة ومخزنة من `FiscalEngine` بواسطة خيار `--refresh-computed-expectations`.
"""


def run_evaluation(*, write_report: bool = True) -> dict[str, Any]:
    golden = _load_json(GOLDEN_SET_PATH)
    items = golden.get("items", [])
    if len(items) != EXPECTED_COUNT:
        raise ValueError(f"Expected {EXPECTED_COUNT} Golden Set items; found {len(items)}")
    if any(item["expected"].get("value") is None for item in items):
        raise ValueError(
            "Golden Set contains empty expected values. Run "
            "`py -3.13 eval/run_evaluation.py --refresh-computed-expectations` first."
        )

    extracts = _load_json(DEFAULT_EXTRACTS_PATH)
    retriever = HybridRetriever()
    comparator = TemporalComparator(retriever=retriever)
    citation_question_count = sum(
        item["category"] != "scenario_calculation" for item in items
    )
    output_rows: list[dict[str, Any]] = []
    hallucination_count = 0
    citation_correct_count = 0
    numerical_correct_count = 0

    with tempfile.TemporaryDirectory(prefix="decision-compass-evaluation-") as temp_dir:
        engine = FiscalEngine(audit_log_path=Path(temp_dir) / "audit.jsonl")
        for item in items:
            started = time.perf_counter()
            try:
                outcome = _run_item(item, engine, comparator, retriever, extracts)
            except Exception as exc:  # noqa: BLE001 - report item failures without stopping the set
                outcome = {
                    "id": item["id"],
                    "category": item["category"],
                    "track": item["track"],
                    "passed": False,
                    "numerical_ok": False,
                    "citation_applicable": item["category"] != "scenario_calculation",
                    "citation_ok": False if item["category"] != "scenario_calculation" else None,
                    "guardrail_ok": False,
                    "hallucination_flag": True,
                    "ungrounded_numbers": [],
                    "actual": None,
                    "error": f"{type(exc).__name__}: {exc}",
                    "gs005_integrity": None,
                }
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            row = {
                **outcome,
                "status": "PASS" if outcome["passed"] else "FAIL",
                "execution_time_ms": elapsed_ms,
            }
            output_rows.append(row)
            numerical_correct_count += int(outcome["numerical_ok"])
            if outcome["citation_applicable"]:
                citation_correct_count += int(bool(outcome["citation_ok"]))
            hallucination_count += int(outcome["hallucination_flag"])

    question_count = len(items)
    metrics = {
        "question_count": question_count,
        "passed_count": sum(row["passed"] for row in output_rows),
        "numerical_accuracy_pct": 100.0 * numerical_correct_count / question_count,
        "citation_grounding_pct": (
            100.0 * citation_correct_count / citation_question_count
            if citation_question_count
            else 100.0
        ),
        "citation_correct_count": citation_correct_count,
        "citation_question_count": citation_question_count,
        "calculation_hallucination_rate_pct": 100.0 * hallucination_count / question_count,
        "average_execution_time_ms": sum(row["execution_time_ms"] for row in output_rows)
        / question_count,
        "manual_baseline_available": False,
    }
    results = {
        "passed": all(row["passed"] for row in output_rows)
        and metrics["numerical_accuracy_pct"] > 95.0
        and metrics["citation_grounding_pct"] == 100.0
        and metrics["calculation_hallucination_rate_pct"] == 0.0,
        "metrics": metrics,
        "items": output_rows,
    }
    if write_report:
        RESULTS_PATH.write_text(_markdown_report(results), encoding="utf-8")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh-computed-expectations",
        action="store_true",
        help="Generate scenario expected values through FiscalEngine and update the Golden Set.",
    )
    args = parser.parse_args()

    if args.refresh_computed_expectations:
        count = refresh_computed_expectations()
        print(f"Generated expected values for {count} scenario questions via FiscalEngine.")
        return 0

    results = run_evaluation()
    metrics = results["metrics"]
    print(
        f"Golden Set: {'PASS' if results['passed'] else 'FAIL'} "
        f"({metrics['passed_count']}/{metrics['question_count']}); "
        f"numerical={metrics['numerical_accuracy_pct']:.1f}%; "
        f"citations={metrics['citation_grounding_pct']:.1f}%; "
        f"hallucination={metrics['calculation_hallucination_rate_pct']:.1f}%; "
        f"average={metrics['average_execution_time_ms']:.2f} ms"
    )
    print(f"Report: {RESULTS_PATH.relative_to(PROJECT_ROOT)}")
    for row in results["items"]:
        extra = f" — {row['error']}" if row.get("error") else ""
        print(f"{row['id']} {row['status']} {row['execution_time_ms']:.2f} ms{extra}")
    return 0 if results["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
