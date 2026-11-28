"""Automated tests for Phase 2: Causal Ontology, Hybrid RAG, and Temporal Comparator."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.main import app
from engine.causal_engine import load_causal_ontology, trace_impact
from engine.temporal_comparator import compare_estimates
from rag.hybrid_retriever import HybridRetriever


@pytest.fixture(scope="module")
def retriever() -> HybridRetriever:
    return HybridRetriever()


def test_causal_ontology_schema_and_bounds() -> None:
    """Ontology contains 15..20 documented relations with all required ADR-001 fields."""
    ontology = load_causal_ontology()
    relations = ontology["relations"]
    assert 15 <= len(relations) <= 20

    required_keys = {
        "id",
        "source_node",
        "relation",
        "target_node",
        "track",
        "direction",
        "config_param_ref",
    }
    tracks_seen = set()
    for rel in relations:
        assert required_keys.issubset(rel.keys())
        assert rel["direction"] in ("positive", "negative")
        tracks_seen.add(rel["track"])

    assert tracks_seen == {"oil_to_budget", "rates_to_debt_service"}


def test_trace_impact_oil_and_rates() -> None:
    """trace_impact traverses both oil and interest rate pathways and links config params."""
    oil_trace = trace_impact("سعر برنت", max_depth=4)
    assert oil_trace["resolved_start_node"] == "سعر برنت العالمي"
    assert "oil_to_budget" in oil_trace["tracks_involved"]
    oil_targets = {item["node"] for item in oil_trace["affected_nodes"]}
    assert "فاتورة دعم المواد البترولية" in oil_targets
    assert "العجز الكلي للموازنة" in oil_targets
    assert "نسبة العجز الكلي إلى الناتج المحلي" in oil_targets
    assert "oil_subsidy_per_usd" in oil_trace["linked_config_parameters"]
    assert "deficit_pct_gdp_target" in oil_trace["linked_config_parameters"]

    rate_trace = trace_impact("الفائدة العالمية", max_depth=4)
    assert rate_trace["resolved_start_node"] == "الفائدة العالمية (SOFR/Fed)"
    assert "rates_to_debt_service" in rate_trace["tracks_involved"]
    rate_targets = {item["node"] for item in rate_trace["affected_nodes"]}
    assert "عوائد أذون وسندات الخزانة المحلية" in rate_targets
    assert "مدفوعات الفوائد" in rate_targets
    assert "نسبة الفوائد إلى الإيرادات" in rate_targets
    assert "domestic_rate_beta_to_global" in rate_trace["linked_config_parameters"]
    assert "domestic_repricing_share" in rate_trace["linked_config_parameters"]
    assert "interest_payments_proxy" in rate_trace["linked_config_parameters"]


def test_gs003_imf_fuel_subsidy_temporal_comparison() -> None:
    """GS-003: IMF 24/98 (1.0%, p.34) vs IMF 26/69 (0.3%, p.28) for 2026/27 -> gap = -0.7%."""
    res = compare_estimates(
        issuer="IMF",
        indicator="fuel_subsidy_pct_gdp",
        target_year="2026/27",
        report_a="IMF Country Report 24/98 (2024-04)",
        report_b="IMF Country Report 26/69 (2026-02)",
    )

    assert res["estimate_a"] == pytest.approx(1.0, abs=1e-4)
    assert res["estimate_b"] == pytest.approx(0.3, abs=1e-4)
    assert res["gap"] == pytest.approx(-0.7, abs=1e-4)
    assert res["unit"] == "percent_of_GDP"
    assert res["computed_provenance_tag"] == "[محسوب برمجياً - Python]"

    assert res["citation_a"]["pdf_page"] == 34
    assert res["citation_a"]["printed_page"] == 30
    assert res["citation_a"]["doc_date"] == "2024-04"
    assert res["citation_a"]["provenance_tag"] == "[مستخرج من مصدر رسمي]"

    assert res["citation_b"]["pdf_page"] == 28
    assert res["citation_b"]["printed_page"] == 33
    assert res["citation_b"]["doc_date"] == "2026-02"
    assert res["citation_b"]["provenance_tag"] == "[مستخرج من مصدر رسمي]"


def test_gs004_imf_interest_temporal_comparison() -> None:
    """GS-004: IMF 24/98 (9.7%, p.34) vs IMF 26/69 (11.8%, p.28) for 2026/27 -> gap = +2.1%."""
    res = compare_estimates(
        issuer="IMF",
        indicator="interest_pct_gdp",
        target_year="2026/27",
        report_a="IMF Country Report 24/98 (2024-04)",
        report_b="IMF Country Report 26/69 (2026-02)",
    )

    assert res["estimate_a"] == pytest.approx(9.7, abs=1e-4)
    assert res["estimate_b"] == pytest.approx(11.8, abs=1e-4)
    assert res["gap"] == pytest.approx(2.1, abs=1e-4)
    assert res["citation_a"]["pdf_page"] == 34
    assert res["citation_b"]["pdf_page"] == 28
    assert res["computed_provenance_tag"] == "[محسوب برمجياً - Python]"


def test_knowledge_gap_imf_deficit_vs_mof_target() -> None:
    """Detects institutional definition gap: IMF -7.0% vs MoF target -4.9% (-2.1 pp)."""
    res = compare_estimates(
        issuer="IMF",
        indicator="overall_balance_pct_gdp",
        target_year="2026/27",
        report_a="IMF Country Report 24/98 (2024-04)",
        report_b="IMF Country Report 26/69 (2026-02)",
    )

    assert res["estimate_a"] == pytest.approx(-4.1, abs=1e-4)
    assert res["estimate_b"] == pytest.approx(-7.0, abs=1e-4)
    assert res["gap"] == pytest.approx(-2.9, abs=1e-4)

    gaps = res["knowledge_gaps"]
    assert len(gaps) == 1
    gap_alert = gaps[0]
    assert gap_alert["gap_type"] == "institutional_definition_gap"
    assert gap_alert["external_estimate"] == pytest.approx(-7.0, abs=1e-4)
    assert gap_alert["domestic_benchmark_value"] == pytest.approx(-4.9, abs=1e-4)
    assert gap_alert["discrepancy_pp"] == pytest.approx(-2.1, abs=1e-4)
    assert gap_alert["provenance_tag"] == "[محسوب برمجياً - Python]"
    assert "قطاع الموازنة" in gap_alert["explanation_ar"]


def test_hybrid_retriever_metadata_filters_and_pages(retriever: HybridRetriever) -> None:
    """Hybrid search enforces issuer, target_year, doc_date, and page filters accurately."""
    imf_hits = retriever.search(
        query="fuel subsidy دعم الوقود Table 3b",
        issuer="IMF",
        target_year="2026/27",
        doc_date="2024-04",
        page=34,
        top_k=5,
    )
    assert len(imf_hits) >= 1
    for hit in imf_hits:
        meta = hit["metadata"]
        assert meta["issuer"] == "IMF"
        assert meta["target_year"] == "2026/27"
        assert meta["doc_date"] == "2024-04"
        assert meta["pdf_page"] == 34
        assert meta["printed_page"] == 30

    mof_hits = retriever.search(
        query="الدين الخارجي مليون دولار 78579",
        issuer="MoF",
        target_year="2024/25",
        page=3,
        top_k=3,
    )
    assert len(mof_hits) >= 1
    assert mof_hits[0]["metadata"]["issuer"] == "MoF"
    assert mof_hits[0]["metadata"]["pdf_page"] == 3
    assert mof_hits[0]["metadata"]["printed_page"] == 35
    assert mof_hits[0]["metadata"]["value"] == 78579


def test_raw_imf_pdf_excerpts_indexed(retriever: HybridRetriever) -> None:
    """Raw PDF excerpts from IMF 24/98 (p.34) and IMF 26/69 (p.28) are indexed with dual pages."""
    raw_chunks = [c for c in retriever.chunks if c.indicator == "raw_pdf_excerpt"]
    assert len(raw_chunks) >= 2
    pages_pairs = {(c.doc_id, c.pdf_page, c.printed_page) for c in raw_chunks}
    assert ("IMF Country Report 24/98", 34, 30) in pages_pairs
    assert ("IMF Country Report 26/69", 28, 33) in pages_pairs


def test_temporal_invalid_year_raises() -> None:
    """Requesting an unindexed target year raises ValueError rather than guessing."""
    with pytest.raises(ValueError, match="No verified estimate found"):
        compare_estimates(
            issuer="IMF",
            indicator="fuel_subsidy_pct_gdp",
            target_year="2035/36",
            report_a="IMF 24/98",
            report_b="IMF 26/69",
        )


def test_phase2_fastapi_endpoints() -> None:
    """New FastAPI endpoints (/causal/trace, /rag/search, /compare/temporal) work end-to-end."""
    client = TestClient(app)

    resp_causal = client.get("/causal/trace", params={"node": "سعر برنت", "max_depth": 4})
    assert resp_causal.status_code == 200
    assert resp_causal.json()["resolved_start_node"] == "سعر برنت العالمي"

    resp_causal_bad = client.get("/causal/trace", params={"node": "متغير_غير_موجود"})
    assert resp_causal_bad.status_code == 400

    resp_rag = client.post(
        "/rag/search",
        json={"query": "مدفوعات الفوائد interest", "issuer": "IMF", "target_year": "2026/27"},
    )
    assert resp_rag.status_code == 200
    assert resp_rag.json()["count"] >= 1

    resp_cmp = client.post(
        "/compare/temporal",
        json={
            "issuer": "IMF",
            "indicator": "overall_balance_pct_gdp",
            "target_year": "2026/27",
            "report_a": "IMF Country Report 24/98 (2024-04)",
            "report_b": "IMF Country Report 26/69 (2026-02)",
        },
    )
    assert resp_cmp.status_code == 200
    body = resp_cmp.json()
    assert body["gap"] == pytest.approx(-2.9, abs=1e-4)
    assert len(body["knowledge_gaps"]) == 1
