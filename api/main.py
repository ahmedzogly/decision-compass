"""FastAPI wrapper for the Decision Compass fiscal engine and guardrail."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from engine.fiscal_engine import FiscalEngine
from engine.guardrail import verify_report_numbers

app = FastAPI(
    title="Decision Compass API (بوصلة القرار)",
    version="0.1.0",
    description="Deterministic fiscal scenario engine and zero-hallucination guardrail.",
)

engine = FiscalEngine()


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


@app.get("/assumptions")
def get_assumptions() -> dict[str, Any]:
    """Return the current assumptions registry and parameter statuses."""
    return engine.get_assumptions_registry()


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
