"""Temporal comparison and knowledge-gap detection engine for Decision Compass.

Strictly enforces Zero-Hallucination rules:
- Retrieves verified point estimates for the exact same `target_year` (no column/year mix-ups).
- Computes `gap = estimate_b - estimate_a` in Python with `[محسوب برمجياً - Python]`.
- Attaches exact citations (`source_doc`, `pdf_page`, `printed_page`) with `[مستخرج من مصدر رسمي]`.
- Automatically detects institutional Knowledge Gaps (e.g. IMF -7.0% vs MoF -4.9% budget deficit).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from engine.fiscal_engine import DEFAULT_CONFIG_PATH, load_assumptions
from rag.hybrid_retriever import (
    DEFAULT_EXTRACTS_PATH,
    DocumentChunk,
    HybridRetriever,
    get_default_retriever,
    normalize_year_label,
)

_INDICATOR_ALIASES: dict[str, str] = {
    "fuel_subsidy_pct_gdp": "fuel_subsidy_pct_gdp",
    "fuel_subsidy": "fuel_subsidy_pct_gdp",
    "دعم الوقود": "fuel_subsidy_pct_gdp",
    "دعم المواد البترولية": "fuel_subsidy_pct_gdp",
    "interest_pct_gdp": "interest_pct_gdp",
    "interest": "interest_pct_gdp",
    "الفوائد": "interest_pct_gdp",
    "مدفوعات الفوائد": "interest_pct_gdp",
    "overall_balance_pct_gdp": "overall_balance_pct_gdp",
    "overall_balance": "overall_balance_pct_gdp",
    "deficit_pct_gdp": "overall_balance_pct_gdp",
    "العجز الكلي": "overall_balance_pct_gdp",
    "الرصيد الكلي": "overall_balance_pct_gdp",
}


def _canonicalize_indicator(indicator: str) -> str:
    cleaned = indicator.strip()
    lower = cleaned.lower()
    if lower in _INDICATOR_ALIASES:
        return _INDICATOR_ALIASES[lower]
    if cleaned in _INDICATOR_ALIASES:
        return _INDICATOR_ALIASES[cleaned]
    raise ValueError(
        f"Unsupported temporal indicator '{indicator}'. Supported indicators: "
        "fuel_subsidy_pct_gdp, interest_pct_gdp, overall_balance_pct_gdp."
    )


def _matches_report_label(chunk: DocumentChunk, report_query: str) -> bool:
    q = report_query.strip().lower().replace("_", "/")
    doc_id = chunk.doc_id.lower()
    if q in doc_id or doc_id in q:
        return True
    for code in ("24/98", "26/69"):
        if code in q and code in doc_id:
            return True
    if chunk.doc_date.lower() in q:
        return True
    return False


class CitedEstimate(BaseModel):
    report_label: str
    doc_id: str
    source_doc: str
    doc_date: str
    target_year: str
    value: float
    unit: str
    pdf_page: int
    printed_page: int | None = None
    provenance_tag: str


class KnowledgeGapAlert(BaseModel):
    gap_type: str
    indicator: str
    target_year: str
    external_issuer: str
    external_estimate: float
    domestic_benchmark_param: str
    domestic_benchmark_value: float
    discrepancy_pp: float
    unit: str = "percent_of_GDP"
    provenance_tag: str
    explanation_ar: str


class TemporalComparisonResult(BaseModel):
    issuer: str
    indicator: str
    target_year: str
    estimate_a: float
    estimate_b: float
    gap: float
    unit: str
    computed_provenance_tag: str
    citation_a: CitedEstimate
    citation_b: CitedEstimate
    knowledge_gaps: list[KnowledgeGapAlert] = Field(default_factory=list)


class TemporalComparator:
    """Compares two temporal estimates for a fixed target year and flags knowledge gaps."""

    def __init__(
        self,
        retriever: HybridRetriever | None = None,
        assumptions_path: Path | str = DEFAULT_CONFIG_PATH,
    ) -> None:
        self._retriever = retriever
        self.assumptions_path = Path(assumptions_path)
        self._assumptions = load_assumptions(self.assumptions_path)

    @property
    def retriever(self) -> HybridRetriever:
        if self._retriever is None:
            self._retriever = get_default_retriever()
        return self._retriever

    def _find_estimate_chunk(
        self,
        issuer: str,
        canonical_indicator: str,
        norm_target_year: str,
        report_label: str,
    ) -> DocumentChunk:
        norm_issuer = issuer.strip().lower()
        matches = [
            c
            for c in self.retriever.chunks
            if c.issuer.lower() == norm_issuer
            and c.indicator == canonical_indicator
            and normalize_year_label(c.target_year) == norm_target_year
            and isinstance(c.value, (int, float))
            and _matches_report_label(c, report_label)
        ]
        if not matches:
            raise ValueError(
                f"No verified estimate found for issuer='{issuer}', indicator='{canonical_indicator}', "
                f"target_year='{norm_target_year}', report='{report_label}'."
            )
        return matches[0]

    def _detect_knowledge_gaps(
        self,
        issuer: str,
        canonical_indicator: str,
        norm_target_year: str,
        latest_chunk: DocumentChunk,
    ) -> list[KnowledgeGapAlert]:
        """Compare external projection against MoF budget targets/assumptions for FY2026/27."""
        alerts: list[KnowledgeGapAlert] = []
        if norm_target_year != "2026/27" or issuer.strip().upper() != "IMF":
            return alerts

        base = self._assumptions.get("base_parameters", {})
        tags = self._assumptions.get("provenance_tags", {})
        computed_tag = tags.get("computed", "[محسوب برمجياً - Python]")
        ext_val = float(latest_chunk.value)  # type: ignore[arg-type]

        if canonical_indicator == "overall_balance_pct_gdp":
            # MoF deficit_pct_gdp_target is stored as +4.9 (% deficit), equivalent to -4.9% overall balance
            mof_deficit_pos = float(base["deficit_pct_gdp_target"]["value"])
            mof_balance = -abs(mof_deficit_pos)
            discrepancy = round(ext_val - mof_balance, 4)
            alerts.append(
                KnowledgeGapAlert(
                    gap_type="institutional_definition_gap",
                    indicator=canonical_indicator,
                    target_year=norm_target_year,
                    external_issuer="IMF",
                    external_estimate=ext_val,
                    domestic_benchmark_param="deficit_pct_gdp_target",
                    domestic_benchmark_value=mof_balance,
                    discrepancy_pp=discrepancy,
                    provenance_tag=computed_tag,
                    explanation_ar=(
                        f"تنبيه فجوة معرفية: يقدّر تقرير {latest_chunk.doc_id} الرصيد الكلي لقطاع الموازنة "
                        f"لعام {norm_target_year} عند {ext_val}% من الناتج، بينما يستهدف البيان المالي "
                        f"المعلن عجزاً قدره {mof_balance}% من الناتج (فارق {discrepancy} نقطة مئوية) "
                        "بسبب اختلاف نطاق تغطية قطاع الموازنة وافتراضات الفوائد وسعر الصرف."
                    ),
                )
            )
        elif canonical_indicator == "fuel_subsidy_pct_gdp":
            fuel_egp = float(base["fuel_subsidy_budget"]["value"])
            gdp_egp = float(base["gdp_nominal"]["value"])
            mof_fuel_pct = round((fuel_egp / gdp_egp) * 100.0, 4)
            discrepancy = round(ext_val - mof_fuel_pct, 4)
            alerts.append(
                KnowledgeGapAlert(
                    gap_type="budget_allocation_vs_imf_projection",
                    indicator=canonical_indicator,
                    target_year=norm_target_year,
                    external_issuer="IMF",
                    external_estimate=ext_val,
                    domestic_benchmark_param="fuel_subsidy_budget / gdp_nominal",
                    domestic_benchmark_value=mof_fuel_pct,
                    discrepancy_pp=discrepancy,
                    provenance_tag=computed_tag,
                    explanation_ar=(
                        f"فجوة تقديرية: يقدّر {latest_chunk.doc_id} دعم الوقود لعام {norm_target_year} بنحو "
                        f"{ext_val}% من الناتج، مقابل مخصص موازنة أولي يعادل {mof_fuel_pct}% من الناتج الاسمي المقدر."
                    ),
                )
            )
        elif canonical_indicator == "interest_pct_gdp":
            int_proxy = float(base["interest_payments_proxy"]["value"])
            gdp_egp = float(base["gdp_nominal"]["value"])
            mof_int_pct = round((int_proxy / gdp_egp) * 100.0, 4)
            discrepancy = round(ext_val - mof_int_pct, 4)
            alerts.append(
                KnowledgeGapAlert(
                    gap_type="proxy_vs_imf_projection",
                    indicator=canonical_indicator,
                    target_year=norm_target_year,
                    external_issuer="IMF",
                    external_estimate=ext_val,
                    domestic_benchmark_param="interest_payments_proxy / gdp_nominal",
                    domestic_benchmark_value=mof_int_pct,
                    discrepancy_pp=discrepancy,
                    provenance_tag=computed_tag,
                    explanation_ar=(
                        f"فجوة بيانات مرجعية: يقدّر {latest_chunk.doc_id} فاتورة الفوائد لعام {norm_target_year} "
                        f"بنحو {ext_val}% من الناتج، بينما مدفوعات فوائد موازنة 26/27 ما زالت NEEDS_INPUT "
                        f"(البديل المؤقت من موازنة 25/26 يعادل {mof_int_pct}% من الناتج المقدر)."
                    ),
                )
            )

        return alerts

    def compare_estimates(
        self,
        issuer: str,
        indicator: str,
        target_year: str,
        report_a: str,
        report_b: str,
    ) -> dict[str, Any]:
        """Compare `report_a` vs `report_b` for the exact same `target_year` in Python."""
        canon_ind = _canonicalize_indicator(indicator)
        norm_year = normalize_year_label(target_year)
        if not norm_year:
            raise ValueError("target_year cannot be empty.")

        chunk_a = self._find_estimate_chunk(issuer, canon_ind, norm_year, report_a)
        chunk_b = self._find_estimate_chunk(issuer, canon_ind, norm_year, report_b)

        # Deterministic year-alignment assertion (prevents column-offset / year mix-ups)
        if normalize_year_label(chunk_a.target_year) != normalize_year_label(chunk_b.target_year):
            raise ValueError(
                f"Temporal alignment violation: {chunk_a.target_year} != {chunk_b.target_year}"
            )

        est_a = float(chunk_a.value)  # type: ignore[arg-type]
        est_b = float(chunk_b.value)  # type: ignore[arg-type]
        gap = round(est_b - est_a, 4)

        tags = self._assumptions.get("provenance_tags", {})
        official_tag = tags.get("official", "[مستخرج من مصدر رسمي]")
        computed_tag = tags.get("computed", "[محسوب برمجياً - Python]")

        citation_a = CitedEstimate(
            report_label=report_a,
            doc_id=chunk_a.doc_id,
            source_doc=chunk_a.source_file,
            doc_date=chunk_a.doc_date,
            target_year=chunk_a.target_year,
            value=est_a,
            unit=chunk_a.unit or "percent_of_GDP",
            pdf_page=chunk_a.pdf_page,
            printed_page=chunk_a.printed_page,
            provenance_tag=official_tag,
        )
        citation_b = CitedEstimate(
            report_label=report_b,
            doc_id=chunk_b.doc_id,
            source_doc=chunk_b.source_file,
            doc_date=chunk_b.doc_date,
            target_year=chunk_b.target_year,
            value=est_b,
            unit=chunk_b.unit or "percent_of_GDP",
            pdf_page=chunk_b.pdf_page,
            printed_page=chunk_b.printed_page,
            provenance_tag=official_tag,
        )

        # Evaluate knowledge gaps against the newer report
        newer_chunk = chunk_b if chunk_b.doc_date >= chunk_a.doc_date else chunk_a
        knowledge_gaps = self._detect_knowledge_gaps(issuer, canon_ind, norm_year, newer_chunk)

        return TemporalComparisonResult(
            issuer=issuer,
            indicator=canon_ind,
            target_year=norm_year,
            estimate_a=est_a,
            estimate_b=est_b,
            gap=gap,
            unit=chunk_b.unit or "percent_of_GDP",
            computed_provenance_tag=computed_tag,
            citation_a=citation_a,
            citation_b=citation_b,
            knowledge_gaps=knowledge_gaps,
        ).model_dump()


_default_comparator = TemporalComparator()


def compare_estimates(
    issuer: str,
    indicator: str,
    target_year: str,
    report_a: str,
    report_b: str,
) -> dict[str, Any]:
    """Compare two temporal estimates for `target_year` and detect knowledge gaps."""
    return _default_comparator.compare_estimates(
        issuer=issuer,
        indicator=indicator,
        target_year=target_year,
        report_a=report_a,
        report_b=report_b,
    )
