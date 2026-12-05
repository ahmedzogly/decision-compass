"""FastAPI wrapper for Decision Compass engine, RAG, report synthesizer, and guardrail."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from engine.audit_trail import AuditTrail, ChainedAuditLogPath
from engine.causal_engine import CausalEngine
from engine.fiscal_engine import FiscalEngine
from engine.guardrail import verify_report_numbers, verify_table_integrity
from engine.ingestion import IngestionConfig, IngestionError, IngestionService
from engine.llm_client import create_llm_client, get_llm_status
from engine.report_synthesizer import ReportSynthesizer, read_audit_logs
from engine.temporal_comparator import TemporalComparator
from rag.hybrid_retriever import DEFAULT_EXTRACTS_PATH, get_default_retriever

app = FastAPI(
    title="Decision Compass API (بوصلة القرار)",
    version="0.3.0",
    description=(
        "Deterministic fiscal scenario engine, causal ontology tracer, "
        "local Hybrid RAG, temporal comparator, 7-block policy report synthesizer, "
        "and zero-hallucination guardrail."
    ),
)

engine = FiscalEngine()
engine.audit_log_path = ChainedAuditLogPath(engine.audit_log_path)
causal_engine = CausalEngine()
temporal_comparator = TemporalComparator()
llm_client = create_llm_client()
report_synthesizer = ReportSynthesizer(llm_client=llm_client)
_project_root = Path(__file__).resolve().parents[1]
ingestion_service = IngestionService(
    queue_path=_project_root / "data" / "staging" / "ingestion_queue.json",
    approved_path=_project_root / "data" / "ingested" / "approved_records.json",
    audit_path=report_synthesizer.audit_log_path,
    db_path=_project_root / "data" / "fiscal_store.db",
    config=IngestionConfig(
        max_file_bytes=int(os.getenv("INGEST_MAX_FILE_BYTES", str(5 * 1024 * 1024))),
        max_rows=int(os.getenv("INGEST_MAX_ROWS", "2000")),
        max_uncompressed_bytes=int(os.getenv("INGEST_MAX_UNCOMPRESSED_BYTES", str(20 * 1024 * 1024))),
    ),
)


class OilScenarioRequest(BaseModel):
    brent_usd: float = Field(..., description="Simulated Brent crude price in USD/bbl")
    overrides: dict[str, Any] | None = Field(
        default=None, description="Optional overrides for editable assumptions"
    )


class RateScenarioRequest(BaseModel):
    global_rate_pct: float = Field(..., description="Simulated global interest rate (%)")
    overrides: dict[str, Any] | None = Field(
        default=None, description="Optional overrides for editable assumptions"
    )


class VerifyTextRequest(BaseModel):
    generated_text: str = Field(..., description="Report text to verify")
    allowed_numbers: list[float] = Field(
        ..., description="Grounded numbers from Python engine, source extracts, or assumptions"
    )
    tolerance: float = Field(default=0.05, ge=0.0)


class RagSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, description="Bilingual search query")
    issuer: str | None = Field(default=None, description="Optional issuer filter (e.g. IMF, MoF)")
    target_year: str | None = Field(
        default=None, description="Optional fiscal target year filter (e.g. 2026/27)"
    )
    doc_date: str | None = Field(
        default=None, description="Optional document publication date prefix (e.g. 2024-04)"
    )
    page: int | None = Field(default=None, ge=1, description="Optional PDF or printed page filter")
    top_k: int = Field(default=5, ge=1, le=50)


class TemporalCompareRequest(BaseModel):
    issuer: str = Field(default="IMF", description="Issuing institution (e.g. IMF)")
    indicator: str = Field(
        ...,
        description="Indicator key (e.g. fuel_subsidy_pct_gdp, interest_pct_gdp, overall_balance_pct_gdp)",
    )
    target_year: str = Field(default="2026/27", description="Target fiscal year (e.g. 2026/27)")
    report_a: str = Field(..., description="Earlier report label (e.g. IMF Country Report 24/98)")
    report_b: str = Field(..., description="Later report label (e.g. IMF Country Report 26/69)")


class ReportGenerateRequest(BaseModel):
    track: str = Field(
        default="both",
        description="Report track: 'oil_to_budget', 'rates_to_debt_service', or 'both'",
    )
    overrides: dict[str, Any] | None = Field(
        default=None, description="Optional overrides for editable assumptions"
    )


class IngestResolveRequest(BaseModel):
    action: str = Field(..., description="approve, reject, or edit_and_reverify")
    actor: str = Field(..., min_length=1)
    reason: str | None = None
    updated_rows: list[dict[str, Any]] | None = None


class ReportEditSectionRequest(BaseModel):
    report_state: dict[str, Any] = Field(..., description="Current full report state object")
    section_id: str = Field(..., description="Target section ID (one of the 7 official blocks)")
    action: str = Field(..., description="Edit action: 'shorten', 'deepen', or 'custom_note'")
    user_note: str | None = Field(
        default=None, description="Optional human guidance note (required for 'custom_note')"
    )


@app.get("/assumptions")
def get_assumptions() -> dict[str, Any]:
    """Return the current assumptions registry and parameter statuses."""
    return engine.get_assumptions_registry()


@app.get("/llm/status")
def llm_status() -> dict[str, Any]:
    """Expose provider/model status without returning credentials or secrets."""
    return get_llm_status(report_synthesizer.llm_client)


@app.post("/scenarios/oil")
def simulate_oil(request: OilScenarioRequest) -> dict[str, Any]:
    """Run the oil-to-budget simulation with optional assumption overrides."""
    try:
        return engine.run_oil_scenario(
            brent_usd=request.brent_usd,
            overrides=request.overrides,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/scenarios/rates")
def simulate_rates(request: RateScenarioRequest) -> dict[str, Any]:
    """Run the global-rates-to-debt-service simulation with optional overrides."""
    try:
        return engine.run_rate_scenario(
            global_rate_pct=request.global_rate_pct,
            overrides=request.overrides,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/guardrail/verify-text")
def guardrail_verify_text(request: VerifyTextRequest) -> dict[str, Any]:
    """Verify that all numbers in generated_text match allowed_numbers."""
    return verify_report_numbers(
        generated_text=request.generated_text,
        allowed_numbers=request.allowed_numbers,
        tolerance=request.tolerance,
    )


@app.get("/causal/trace")
def causal_trace(
    node: str = Query(..., min_length=1, description="Starting causal node (Arabic or English)"),
    max_depth: int = Query(default=4, ge=1, le=10, description="Maximum traversal depth"),
) -> dict[str, Any]:
    """Trace causal pathways from a macroeconomic variable to Egyptian budget items."""
    try:
        return causal_engine.trace_impact(start_node=node, max_depth=max_depth)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/rag/search")
def rag_search(request: RagSearchRequest) -> dict[str, Any]:
    """Run local hybrid BM25 + semantic search with mandatory metadata filters."""
    retriever = get_default_retriever()
    hits = retriever.search(
        query=request.query,
        issuer=request.issuer,
        doc_date=request.doc_date,
        target_year=request.target_year,
        page=request.page,
        top_k=request.top_k,
    )
    return {
        "query": request.query,
        "filters": {
            "issuer": request.issuer,
            "target_year": request.target_year,
            "doc_date": request.doc_date,
            "page": request.page,
        },
        "count": len(hits),
        "results": hits,
    }


@app.post("/compare/temporal")
def compare_temporal(request: TemporalCompareRequest) -> dict[str, Any]:
    """Compare two temporal estimates for the same target year and detect knowledge gaps."""
    try:
        return temporal_comparator.compare_estimates(
            issuer=request.issuer,
            indicator=request.indicator,
            target_year=request.target_year,
            report_a=request.report_a,
            report_b=request.report_b,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/reports/generate")
def reports_generate(request: ReportGenerateRequest) -> dict[str, Any]:
    """Generate the 7-block official policy report with per-block Guardrail checks."""
    try:
        return report_synthesizer.generate_report(
            track=request.track,
            overrides=request.overrides,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/reports/edit-section")
def reports_edit_section(request: ReportEditSectionRequest) -> dict[str, Any]:
    """Partially edit one section of a report and return the modified block + audit entry."""
    try:
        res = report_synthesizer.edit_section(
            report_state=request.report_state,
            section_id=request.section_id,
            action=request.action,
            user_note=request.user_note,
        )
        return {
            "section_id": res["section_id"],
            "updated_section": res["updated_section"],
            "guardrail": res["guardrail"],
            "audit_entry": res["audit_entry"],
            "generation_mode": res["generation_mode"],
            "llm_provider": res["llm_provider"],
            "llm_model": res["llm_model"],
            "guardrail_retries": res["guardrail_retries"],
            "fallback_reason": res["fallback_reason"],
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/guardrail/gs-005")
def guardrail_gs005() -> dict[str, Any]:
    """Run the GS-005 reversed-RTL debt reading against source-extract data."""
    with DEFAULT_EXTRACTS_PATH.open("r", encoding="utf-8") as extracts_file:
        extracts = json.load(extracts_file)

    debt_source = extracts["sec5_external_debt_usd_m"]
    valid_row = debt_source["by_year_june"]["2025"]
    reversed_total = debt_source["by_year_june"]["2020"]["total"]
    egp_external_debt = extracts["sec5_budget_sector_debt_june2025"]["external"]
    components = {
        "bilateral": valid_row["bilateral"],
        "intl_orgs": valid_row["intl_orgs"],
        "bonds": valid_row["bonds"],
        "paris_club": valid_row["paris_club"],
    }

    verified = verify_table_integrity(
        rows=components,
        total_row=valid_row["total"],
        fx_check={"usd_value": valid_row["total"], "egp_value": egp_external_debt},
    )
    rtl_reversed = verify_table_integrity(
        rows=components,
        total_row=reversed_total,
        fx_check={"usd_value": reversed_total, "egp_value": egp_external_debt},
    )
    return {
        "case_id": "GS-005",
        "source": {
            "document": debt_source["file"],
            "pdf_page": debt_source["pdf_page"],
            "printed_page": debt_source["printed_page"],
            "provenance_tag": "[مستخرج من مصدر رسمي]",
        },
        "readings": {
            "rtl_reversed": {
                "total_usd_m": reversed_total,
                "growth_pct": 21.0,
                "guardrail": rtl_reversed,
            },
            "verified": {
                "total_usd_m": valid_row["total"],
                "growth_pct": -0.6,
                "guardrail": verified,
            },
        },
    }


@app.post("/ingest/upload")
async def ingest_upload(
    file: UploadFile,
    vintage_id: str = Form(...),
    accounting_basis: str = Form(...),
    source_name: str = Form(...),
    actor: str = Form(...),
) -> dict[str, Any]:
    """Parse and validate a tabular upload into the isolated review queue."""
    try:
        content = await file.read(ingestion_service.config.max_file_bytes + 1)
        return ingestion_service.upload(
            filename=file.filename or "",
            content=content,
            vintage_id=vintage_id,
            accounting_basis=accounting_basis,
            source_name=source_name,
            actor=actor,
        )
    except IngestionError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc
    finally:
        await file.close()


@app.get("/ingest/batches")
def ingest_batches() -> dict[str, Any]:
    return {"batches": ingestion_service.list_batches()}


@app.get("/ingest/batches/{batch_id}")
def ingest_batch(batch_id: str) -> dict[str, Any]:
    try:
        return ingestion_service.get_batch(batch_id)
    except IngestionError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc


@app.post("/ingest/batches/{batch_id}/resolve")
def ingest_resolve(batch_id: str, request: IngestResolveRequest) -> dict[str, Any]:
    try:
        return ingestion_service.resolve(
            batch_id,
            action=request.action,
            actor=request.actor,
            reason=request.reason,
            updated_rows=request.updated_rows,
        )
    except IngestionError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc


@app.get("/ingest/approved")
def ingest_approved(
    vintage_id: str | None = Query(default=None),
    ref_period: str | None = Query(default=None),
) -> dict[str, Any]:
    return {"records": ingestion_service.list_approved(vintage_id=vintage_id, ref_period=ref_period)}


@app.get("/audit/logs")
def audit_logs(
    limit: int = Query(default=20, ge=1, le=200, description="Max recent audit log entries"),
) -> dict[str, Any]:
    """Return the latest audit log operations (default 20) for governance inspection."""
    logs = read_audit_logs(audit_log_path=report_synthesizer.audit_log_path, limit=limit)
    chain = AuditTrail(report_synthesizer.audit_log_path).verify_chain()
    return {
        "count": len(logs),
        "logs": logs,
        "chain_valid": chain["valid"],
        "head_hash": chain["head_hash"],
        "chained_entries": chain["chained_entries"],
    }
