"""Deterministic simulation snapshot construction and SQLite persistence."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from engine.approved_repository import ApprovedDataRepository
from engine.fiscal_engine import (
    DEFAULT_AUDIT_LOG_PATH,
    DEFAULT_CONFIG_PATH,
    FiscalEngine,
)
from engine.fiscal_store import DEFAULT_DB_PATH, FiscalStore
from engine.temporal_comparator import TemporalComparator
from rag.hybrid_retriever import DEFAULT_EXTRACTS_PATH

_OIL_OVERRIDE_FIELDS = {
    "budget_brent_price",
    "oil_subsidy_per_usd",
    "pass_through_ratio",
    "oil_revenue_offset_per_usd",
    "oil_pass_through_to_deficit",
    "deficit_pct_gdp_target",
    "gdp_nominal",
}
_OIL_ASSUMPTION_FIELDS = {
    "budget_brent_price",
    "oil_subsidy_per_usd",
    "pass_through_ratio",
    "oil_revenue_offset_per_usd",
    "oil_pass_through_to_deficit",
    "deficit_pct_gdp_target",
    "gdp_nominal",
}
_INTEREST_ASSUMPTION_FIELDS = {
    "budget_reference_rate",
    "debt_external",
    "variable_rate_debt_share",
    "rate_pass_through_variable",
    "debt_domestic",
    "domestic_repricing_share",
    "domestic_rate_beta_to_global",
    "interest_payments_proxy",
    "total_revenue_budget",
}
_INTEREST_OVERRIDE_FIELDS = {
    "budget_reference_rate",
    "debt_external",
    "variable_rate_debt_share",
    "rate_pass_through_variable",
    "debt_domestic",
    "domestic_repricing_share",
    "domestic_rate_beta_to_global",
    "interest_payments_proxy",
    "total_revenue_budget",
}


def _canonical_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, Path):
        return str(value)
    if hasattr(value, "model_dump"):
        return _canonical_value(value.model_dump())
    if isinstance(value, Mapping):
        return {str(key): _canonical_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical_value(item) for item in value]
    return value


def canonical_json(value: Any) -> str:
    """Serialize deterministically while retaining exact Decimal text."""
    return json.dumps(
        _canonical_value(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _timestamp() -> str:
    return datetime.now(UTC).isoformat()


def _track(value: Any) -> str:
    normalized = str(value or "both").strip().lower()
    aliases = {
        "oil": "oil_path",
        "oil_to_budget": "oil_path",
        "oil_path": "oil_path",
        "rate": "rate_path",
        "rates": "rate_path",
        "rates_to_debt_service": "rate_path",
        "rate_path": "rate_path",
        "both": "both",
    }
    try:
        return aliases[normalized]
    except KeyError as exc:
        raise ValueError("track must be oil_path, rate_path, or both.") from exc


@dataclass(frozen=True)
class SimulationSnapshot:
    run_id: str
    created_at: str
    inputs_hash: str
    oil_inputs_hash: str
    interest_inputs_hash: str
    data_inputs_hash: str
    approved_vintage_id: str | None
    inputs_json: str
    outputs_json: str
    source_versions_json: str
    actor: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "created_at": self.created_at,
            "inputs_hash": self.inputs_hash,
            "oil_inputs_hash": self.oil_inputs_hash,
            "interest_inputs_hash": self.interest_inputs_hash,
            "data_inputs_hash": self.data_inputs_hash,
            "approved_vintage_id": self.approved_vintage_id,
            "inputs_json": self.inputs_json,
            "outputs_json": self.outputs_json,
            "source_versions_json": self.source_versions_json,
            "actor": self.actor,
        }


class SnapshotManager:
    """Run Python-only simulations and store their reproducible inputs/outputs."""

    def __init__(
        self,
        db_path: Path | str = DEFAULT_DB_PATH,
        *,
        store: FiscalStore | None = None,
        fiscal_engine: FiscalEngine | None = None,
        temporal_comparator: TemporalComparator | None = None,
        approved_repository: ApprovedDataRepository | None = None,
        assumptions_path: Path | str = DEFAULT_CONFIG_PATH,
        baseline_path: Path | str = DEFAULT_EXTRACTS_PATH,
        audit_log_path: Path | str = DEFAULT_AUDIT_LOG_PATH,
    ) -> None:
        self.store = store or FiscalStore(db_path)
        self.assumptions_path = Path(assumptions_path)
        self.baseline_path = Path(baseline_path)
        self.fiscal_engine = fiscal_engine or FiscalEngine(
            config_path=self.assumptions_path,
            audit_log_path=audit_log_path,
        )
        self.temporal_comparator = temporal_comparator or TemporalComparator(
            assumptions_path=self.assumptions_path,
        )
        self.approved_repository = approved_repository or ApprovedDataRepository(
            store=self.store,
        )

    def build_snapshot(
        self,
        inputs: Mapping[str, Any],
        *,
        approved_vintage_id: str | None = None,
        accounting_basis: str | None = None,
        actor: str | None = None,
    ) -> SimulationSnapshot:
        """Calculate a snapshot from explicit inputs and the selected approved vintage."""
        requested = dict(inputs)
        requested_track = _track(requested.get("track"))
        oil_active = requested_track in {"oil_path", "both"}
        interest_active = requested_track in {"rate_path", "both"}
        config = self.fiscal_engine.config
        baseline_scenario = config.get("scenarios", {}).get("baseline", {})
        brent_usd = requested.get("brent_usd", baseline_scenario.get("brent_usd"))
        global_rate_pct = requested.get(
            "global_rate_pct", baseline_scenario.get("global_rate_pct")
        )
        if requested_track in {"oil_path", "both"} and brent_usd is None:
            raise ValueError("brent_usd is required for the active oil scenario.")
        if requested_track in {"rate_path", "both"} and global_rate_pct is None:
            raise ValueError("global_rate_pct is required for the active interest scenario.")

        if approved_vintage_id is None:
            approved_vintage_id = requested.get("approved_vintage_id")
        if accounting_basis is None:
            accounting_basis = requested.get("accounting_basis")

        approved_records: list[dict[str, Any]] = []
        if approved_vintage_id is not None:
            approved_records = self.approved_repository.list_observations(
                vintage_id=str(approved_vintage_id),
                accounting_basis=accounting_basis,
            )

        approved_metric_ids = requested.get("approved_metric_ids", ())
        approved_overrides: dict[str, str] = {}
        if approved_metric_ids:
            if approved_vintage_id is None:
                raise ValueError("approved_vintage_id is required to bind approved metrics.")
            approved_overrides = self.approved_repository.fiscal_engine_overrides(
                approved_metric_ids,
                vintage_id=str(approved_vintage_id),
                accounting_basis=accounting_basis,
            )

        user_overrides = {
            key: _canonical_value(value)
            for key, value in dict(requested.get("overrides") or {}).items()
        }
        effective_overrides = {**approved_overrides, **user_overrides}
        engine_inputs: dict[str, Any] = {
            "track": requested_track,
            "brent_usd": _canonical_value(brent_usd),
            "global_rate_pct": _canonical_value(global_rate_pct),
            "overrides": effective_overrides,
            "temporal_comparisons": _canonical_value(
                requested.get("temporal_comparisons", ())
            ),
        }
        if accounting_basis is not None:
            engine_inputs["accounting_basis"] = accounting_basis
        if approved_metric_ids:
            engine_inputs["approved_metric_ids"] = list(approved_metric_ids)
        effective_inputs = {
            **engine_inputs,
            "approved_vintage_id": approved_vintage_id,
            "approved_observations": approved_records,
        }

        assumptions_sha256 = _file_sha256(self.assumptions_path)
        baseline_sha256 = _file_sha256(self.baseline_path)
        data_inputs_hash = sha256_json(
            {
                "approved_vintage_id": approved_vintage_id,
                "accounting_basis": accounting_basis,
                "approved_observations": approved_records,
                "baseline_sha256": baseline_sha256,
            }
        )
        oil_inputs_hash = sha256_json(
            {
                "active": oil_active,
                "brent_usd": brent_usd if oil_active else None,
                "overrides": {
                    key: value for key, value in effective_overrides.items()
                    if key in _OIL_OVERRIDE_FIELDS
                },
                "assumptions": {
                    key: value
                    for section in ("base_parameters", "elasticities")
                    for key, value in config.get(section, {}).items()
                    if key in _OIL_ASSUMPTION_FIELDS
                },
            }
        )
        interest_inputs_hash = sha256_json(
            {
                "active": interest_active,
                "global_rate_pct": global_rate_pct if interest_active else None,
                "overrides": {
                    key: value for key, value in effective_overrides.items()
                    if key in _INTEREST_OVERRIDE_FIELDS
                },
                "assumptions": {
                    key: value
                    for section in ("base_parameters", "elasticities")
                    for key, value in config.get(section, {}).items()
                    if key in _INTEREST_ASSUMPTION_FIELDS
                },
            }
        )
        inputs_hash = sha256_json(
            {
                "inputs": effective_inputs,
                "approved_vintage_id": approved_vintage_id,
                "assumptions_sha256": assumptions_sha256,
                "baseline_sha256": baseline_sha256,
                "data_inputs_hash": data_inputs_hash,
            }
        )

        outputs: dict[str, Any] = {
            "track": requested_track,
            "provenance_tag": config.get("provenance_tags", {}).get(
                "computed", "[محسوب برمجياً - Python]"
            ),
        }
        if requested_track in {"oil_path", "both"}:
            outputs["oil"] = self.fiscal_engine.run_oil_scenario(
                brent_usd=brent_usd,
                overrides=effective_overrides or None,
            )
        if requested_track in {"rate_path", "both"}:
            outputs["interest"] = self.fiscal_engine.run_rate_scenario(
                global_rate_pct=global_rate_pct,
                overrides=effective_overrides or None,
            )

        temporal_requests = requested.get("temporal_comparisons", ())
        if temporal_requests:
            comparisons: list[dict[str, Any]] = []
            for comparison in temporal_requests:
                comparisons.append(
                    self.temporal_comparator.compare_estimates(
                        issuer=comparison["issuer"],
                        indicator=comparison["indicator"],
                        target_year=comparison["target_year"],
                        report_a=comparison["report_a"],
                        report_b=comparison["report_b"],
                    )
                )
            outputs["temporal_comparisons"] = comparisons

        approved_batch_ids = sorted({str(row["batch_id"]) for row in approved_records})
        source_versions = {
            "assumptions_sha256": assumptions_sha256,
            "baseline_sha256": baseline_sha256,
            "assumptions_path": str(self.assumptions_path),
            "baseline_path": str(self.baseline_path),
            "approved_vintage_id": approved_vintage_id,
            "approved_batch_ids": approved_batch_ids,
            "approved_sources": [
                {
                    "batch_id": batch_id,
                    "source_name": source_name,
                    "file_sha256": file_sha256,
                }
                for batch_id, source_name, file_sha256 in sorted(
                    {
                        (
                            str(row["batch_id"]),
                            str(row["source_name"]),
                            str(row["file_sha256"]),
                        )
                        for row in approved_records
                    }
                )
            ],
        }
        normalized_inputs_json = canonical_json(effective_inputs)
        normalized_outputs_json = canonical_json(outputs)
        normalized_sources_json = canonical_json(source_versions)
        run_id = sha256_json(
            {
                "inputs_hash": inputs_hash,
                "oil_inputs_hash": oil_inputs_hash,
                "interest_inputs_hash": interest_inputs_hash,
                "data_inputs_hash": data_inputs_hash,
                "outputs": outputs,
                "source_versions": source_versions,
                "actor": actor,
            }
        )
        snapshot = SimulationSnapshot(
            run_id=run_id,
            created_at=_timestamp(),
            inputs_hash=inputs_hash,
            oil_inputs_hash=oil_inputs_hash,
            interest_inputs_hash=interest_inputs_hash,
            data_inputs_hash=data_inputs_hash,
            approved_vintage_id=(
                str(approved_vintage_id) if approved_vintage_id is not None else None
            ),
            inputs_json=normalized_inputs_json,
            outputs_json=normalized_outputs_json,
            source_versions_json=normalized_sources_json,
            actor=actor,
        )
        with self.store.transaction() as connection:
            connection.execute(
                """INSERT INTO simulation_snapshots (
                    run_id, created_at, inputs_hash, oil_inputs_hash,
                    interest_inputs_hash, data_inputs_hash, approved_vintage_id,
                    inputs_json, outputs_json, source_versions_json, actor
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    created_at=excluded.created_at,
                    inputs_hash=excluded.inputs_hash,
                    oil_inputs_hash=excluded.oil_inputs_hash,
                    interest_inputs_hash=excluded.interest_inputs_hash,
                    data_inputs_hash=excluded.data_inputs_hash,
                    approved_vintage_id=excluded.approved_vintage_id,
                    inputs_json=excluded.inputs_json,
                    outputs_json=excluded.outputs_json,
                    source_versions_json=excluded.source_versions_json,
                    actor=excluded.actor""",
                (
                    snapshot.run_id, snapshot.created_at, snapshot.inputs_hash,
                    snapshot.oil_inputs_hash, snapshot.interest_inputs_hash,
                    snapshot.data_inputs_hash, snapshot.approved_vintage_id,
                    snapshot.inputs_json, snapshot.outputs_json,
                    snapshot.source_versions_json, snapshot.actor,
                ),
            )
        return snapshot

    def get_snapshot(self, run_id: str) -> dict[str, Any] | None:
        with self.store.read_connection() as connection:
            row = connection.execute(
                "SELECT * FROM simulation_snapshots WHERE run_id = ?", (run_id,)
            ).fetchone()
        return dict(row) if row is not None else None
