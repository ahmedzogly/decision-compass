"""Deterministic fiscal simulation engine for Decision Compass (بوصلة القرار).

All arithmetic is executed in Python using parameters from
`config/fiscal_assumptions.json`. No calculations are ever delegated to an LLM.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "fiscal_assumptions.json"
DEFAULT_AUDIT_LOG_PATH = PROJECT_ROOT / "audit_log.jsonl"


class OilScenarioResult(BaseModel):
    """Structured output for the oil-to-budget simulation track."""

    track: str = "oil_path"
    brent_usd: float
    delta_subsidy: float
    delta_revenue: float
    delta_deficit: float
    deficit_pct_gdp: float
    unit: str = "EGP_bn"
    provenance_tag: str
    assumptions_used: dict[str, Any] = Field(default_factory=dict)
    overrides_applied: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class RateScenarioResult(BaseModel):
    """Structured output for the global-rates-to-debt-service track."""

    track: str = "rate_path"
    global_rate_pct: float
    delta_rate_pp: float
    delta_external: float
    delta_domestic: float
    delta_interest: float
    interest_to_revenue: float
    unit: str = "EGP_bn"
    provenance_tag: str
    assumptions_used: dict[str, Any] = Field(default_factory=dict)
    overrides_applied: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


def load_assumptions(config_path: Path | str = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Load the fiscal assumptions JSON configuration without mutating it."""
    path = Path(config_path)
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


class FiscalEngine:
    """Stateful wrapper around fiscal_assumptions.json with override and audit support."""

    def __init__(
        self,
        config_path: Path | str = DEFAULT_CONFIG_PATH,
        audit_log_path: Path | str = DEFAULT_AUDIT_LOG_PATH,
    ) -> None:
        self.config_path = Path(config_path)
        self.audit_log_path = Path(audit_log_path)
        self._config = load_assumptions(self.config_path)

    @property
    def config(self) -> dict[str, Any]:
        return copy.deepcopy(self._config)

    def get_assumptions_registry(self) -> dict[str, Any]:
        """Return base parameters, elasticities, scenarios, and provenance tags."""
        return {
            "meta": copy.deepcopy(self._config.get("meta", {})),
            "base_parameters": copy.deepcopy(self._config.get("base_parameters", {})),
            "elasticities": copy.deepcopy(self._config.get("elasticities", {})),
            "scenarios": copy.deepcopy(self._config.get("scenarios", {})),
            "provenance_tags": copy.deepcopy(self._config.get("provenance_tags", {})),
            "engine_rules": copy.deepcopy(self._config.get("engine_rules", [])),
        }

    def _apply_overrides(
        self, overrides: dict[str, Any] | None
    ) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
        """Return a merged copy of parameters with validated overrides applied."""
        merged: dict[str, dict[str, Any]] = {}
        for section in ("base_parameters", "elasticities"):
            for key, entry in self._config.get(section, {}).items():
                merged[key] = copy.deepcopy(entry)

        applied: dict[str, Any] = {}
        if not overrides:
            return merged, applied

        for key, new_val in overrides.items():
            if key not in merged:
                raise ValueError(f"Unknown assumption parameter: '{key}'")
            if not merged[key].get("editable_assumption", False):
                raise ValueError(f"Parameter '{key}' is not editable (editable_assumption=false)")
            merged[key]["value"] = new_val
            merged[key]["status"] = "USER_OVERRIDE"
            applied[key] = new_val

        return merged, applied

    def _resolve_param(
        self,
        params: dict[str, dict[str, Any]],
        name: str,
        warnings: list[str],
    ) -> float:
        """Resolve a numeric parameter, enforcing NEEDS_INPUT and fallback rules."""
        entry = params.get(name)
        if entry is None:
            raise ValueError(f"Missing required parameter '{name}' in configuration.")

        val = entry.get("value")
        status = entry.get("status", "UNKNOWN")

        if val is None:
            if status == "FALLBACK_ASSUMPTION" and entry.get("fallback_value") is not None:
                fallback = float(entry["fallback_value"])
                warnings.append(
                    f"Parameter '{name}' is null (FALLBACK_ASSUMPTION); using fallback {fallback}."
                )
                return fallback
            raise ValueError(
                f"Track halted: parameter '{name}' has status={status} and no value."
            )

        if status == "NEEDS_INPUT":
            warnings.append(
                f"Parameter '{name}' has status=NEEDS_INPUT; using provisional value {val}."
            )

        return float(val)

    def _collect_assumptions(
        self, params: dict[str, dict[str, Any]], names: list[str]
    ) -> dict[str, Any]:
        """Build provenance-tagged metadata for parameters used in a calculation."""
        tags = self._config.get("provenance_tags", {})
        assumption_tag = tags.get("assumption", "[افتراض قابل للتعديل]")
        official_tag = tags.get("official", "[مستخرج من مصدر رسمي]")

        used: dict[str, Any] = {}
        for name in names:
            entry = params[name]
            status = entry.get("status", "")
            tag = (
                official_tag
                if status in ("VERIFIED_FROM_UPLOADED_FILE", "VERIFIED_PUBLIC_REPORTS")
                else assumption_tag
            )
            used[name] = {
                "value": entry.get("value")
                if entry.get("value") is not None
                else entry.get("fallback_value"),
                "unit": entry.get("unit"),
                "status": status,
                "provenance_tag": tag,
            }
        return used

    def _log_audit(
        self,
        action: str,
        inputs: dict[str, Any],
        overrides_applied: dict[str, Any],
        outputs: dict[str, Any],
    ) -> None:
        """Append a single JSONL audit record."""
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "action": action,
            "inputs": inputs,
            "overrides_applied": overrides_applied,
            "outputs": outputs,
        }
        self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def run_oil_scenario(
        self,
        brent_usd: float,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run the oil_path formulas for a given Brent crude price (USD/bbl)."""
        params, applied = self._apply_overrides(overrides)
        warnings: list[str] = []

        required = [
            "budget_brent_price",
            "oil_subsidy_per_usd",
            "pass_through_ratio",
            "oil_revenue_offset_per_usd",
            "oil_pass_through_to_deficit",
            "deficit_pct_gdp_target",
            "gdp_nominal",
        ]
        vals = {name: self._resolve_param(params, name, warnings) for name in required}

        delta_brent = float(brent_usd) - vals["budget_brent_price"]
        delta_subsidy = delta_brent * vals["oil_subsidy_per_usd"] * (1.0 - vals["pass_through_ratio"])
        delta_revenue = delta_brent * vals["oil_revenue_offset_per_usd"]
        delta_deficit = delta_subsidy * vals["oil_pass_through_to_deficit"] - delta_revenue
        deficit_pct_gdp = (
            (vals["deficit_pct_gdp_target"] / 100.0 * vals["gdp_nominal"] + delta_deficit)
            / vals["gdp_nominal"]
            * 100.0
        )

        computed_tag = self._config.get("provenance_tags", {}).get(
            "computed", "[محسوب برمجياً - Python]"
        )

        result = OilScenarioResult(
            brent_usd=float(brent_usd),
            delta_subsidy=round(delta_subsidy, 4),
            delta_revenue=round(delta_revenue, 4),
            delta_deficit=round(delta_deficit, 4),
            deficit_pct_gdp=round(deficit_pct_gdp, 4),
            provenance_tag=computed_tag,
            assumptions_used=self._collect_assumptions(params, required),
            overrides_applied=applied,
            warnings=warnings,
        ).model_dump()

        self._log_audit(
            action="run_oil_scenario",
            inputs={"brent_usd": brent_usd},
            overrides_applied=applied,
            outputs={
                "delta_subsidy": result["delta_subsidy"],
                "delta_revenue": result["delta_revenue"],
                "delta_deficit": result["delta_deficit"],
                "deficit_pct_gdp": result["deficit_pct_gdp"],
            },
        )
        return result

    def run_rate_scenario(
        self,
        global_rate_pct: float,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run the rate_path formulas (external + domestic channels) for a global rate."""
        params, applied = self._apply_overrides(overrides)
        warnings: list[str] = []

        required = [
            "budget_reference_rate",
            "debt_external",
            "variable_rate_debt_share",
            "rate_pass_through_variable",
            "debt_domestic",
            "domestic_repricing_share",
            "domestic_rate_beta_to_global",
            "interest_payments_proxy",
            "total_revenue_budget",
        ]
        vals = {name: self._resolve_param(params, name, warnings) for name in required}

        delta_rate_pp = float(global_rate_pct) - vals["budget_reference_rate"]
        delta_external = (
            vals["debt_external"]
            * vals["variable_rate_debt_share"]
            * (delta_rate_pp / 100.0)
            * vals["rate_pass_through_variable"]
        )
        delta_domestic = (
            vals["debt_domestic"]
            * vals["domestic_repricing_share"]
            * (delta_rate_pp * vals["domestic_rate_beta_to_global"] / 100.0)
        )
        delta_interest = delta_external + delta_domestic
        interest_to_revenue = (
            vals["interest_payments_proxy"] + delta_interest
        ) / vals["total_revenue_budget"]

        computed_tag = self._config.get("provenance_tags", {}).get(
            "computed", "[محسوب برمجياً - Python]"
        )

        result = RateScenarioResult(
            global_rate_pct=float(global_rate_pct),
            delta_rate_pp=round(delta_rate_pp, 4),
            delta_external=round(delta_external, 4),
            delta_domestic=round(delta_domestic, 4),
            delta_interest=round(delta_interest, 4),
            interest_to_revenue=round(interest_to_revenue, 6),
            provenance_tag=computed_tag,
            assumptions_used=self._collect_assumptions(params, required),
            overrides_applied=applied,
            warnings=warnings,
        ).model_dump()

        self._log_audit(
            action="run_rate_scenario",
            inputs={"global_rate_pct": global_rate_pct},
            overrides_applied=applied,
            outputs={
                "delta_external": result["delta_external"],
                "delta_domestic": result["delta_domestic"],
                "delta_interest": result["delta_interest"],
                "interest_to_revenue": result["interest_to_revenue"],
            },
        )
        return result

    def run_all_scenarios(
        self,
        track: str,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run upside, baseline, and downside scenarios for the specified track."""
        normalized = track.strip().lower()
        scenarios = self._config.get("scenarios", {})
        results: dict[str, Any] = {}

        if normalized in ("oil", "oil_path", "oil_to_budget"):
            for name in ("upside", "baseline", "downside"):
                brent = scenarios[name]["brent_usd"]
                results[name] = self.run_oil_scenario(brent_usd=brent, overrides=overrides)
        elif normalized in ("rate", "rates", "rate_path", "rates_to_debt_service"):
            for name in ("upside", "baseline", "downside"):
                rate = scenarios[name]["global_rate_pct"]
                results[name] = self.run_rate_scenario(global_rate_pct=rate, overrides=overrides)
        else:
            raise ValueError(
                f"Unknown track '{track}'. Expected 'oil_path' or 'rate_path'."
            )

        return {
            "track": normalized,
            "provenance_tag": self._config.get("provenance_tags", {}).get(
                "computed", "[محسوب برمجياً - Python]"
            ),
            "scenarios": results,
        }


_default_engine = FiscalEngine()


def run_oil_scenario(
    brent_usd: float,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convenience function using the default FiscalEngine instance."""
    return _default_engine.run_oil_scenario(brent_usd=brent_usd, overrides=overrides)


def run_rate_scenario(
    global_rate_pct: float,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convenience function using the default FiscalEngine instance."""
    return _default_engine.run_rate_scenario(global_rate_pct=global_rate_pct, overrides=overrides)


def run_all_scenarios(
    track: str,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convenience function using the default FiscalEngine instance."""
    return _default_engine.run_all_scenarios(track=track, overrides=overrides)
