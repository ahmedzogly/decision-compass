from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from engine.fiscal_engine import DEFAULT_CONFIG_PATH, FiscalEngine
from engine.fiscal_store import FiscalStore
from engine.ingestion import IngestionService
from engine.snapshot_manager import SnapshotManager
from rag.hybrid_retriever import DEFAULT_EXTRACTS_PATH


def _manager(tmp_path: Path, store: FiscalStore | None = None) -> SnapshotManager:
    audit_path = tmp_path / "audit" / "audit.jsonl"
    return SnapshotManager(
        db_path=tmp_path / "fiscal_store.db",
        store=store,
        fiscal_engine=FiscalEngine(
            config_path=DEFAULT_CONFIG_PATH,
            audit_log_path=audit_path,
        ),
        assumptions_path=DEFAULT_CONFIG_PATH,
        baseline_path=DEFAULT_EXTRACTS_PATH,
        audit_log_path=audit_path,
    )


def test_snapshot_hashes_are_deterministic_and_sectional(tmp_path: Path) -> None:
    manager = _manager(tmp_path)
    first = manager.build_snapshot(
        {
            "track": "both",
            "brent_usd": 85,
            "global_rate_pct": 4.0,
            "overrides": {"pass_through_ratio": Decimal("0.00")},
        },
        actor="analyst",
    )
    reordered = manager.build_snapshot(
        {
            "overrides": {"pass_through_ratio": Decimal("0.00")},
            "global_rate_pct": 4.0,
            "brent_usd": 85,
            "track": "both",
        },
        actor="analyst",
    )
    assert first.run_id == reordered.run_id
    assert first.inputs_hash == reordered.inputs_hash
    assert first.oil_inputs_hash == reordered.oil_inputs_hash
    assert first.interest_inputs_hash == reordered.interest_inputs_hash
    assert first.outputs_json == reordered.outputs_json
    assert len(first.run_id) == 64

    changed_oil = manager.build_snapshot(
        {
            "track": "both",
            "brent_usd": 110,
            "global_rate_pct": 4.0,
            "overrides": {"pass_through_ratio": Decimal("0.00")},
        },
        actor="analyst",
    )
    assert changed_oil.oil_inputs_hash != first.oil_inputs_hash
    assert changed_oil.interest_inputs_hash == first.interest_inputs_hash
    assert json.loads(first.outputs_json)["oil"]["track"] == "oil_path"
    assert json.loads(first.outputs_json)["interest"]["track"] == "rate_path"

    with manager.store.read_connection() as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM simulation_snapshots"
        ).fetchone()[0]
    assert count == 2
    stored = manager.get_snapshot(first.run_id)
    assert stored is not None
    assert stored["inputs_json"] == first.inputs_json


def test_snapshot_records_approved_source_versions_and_batch_ids(tmp_path: Path) -> None:
    db_path = tmp_path / "fiscal_store.db"
    store = FiscalStore(db_path)
    ingestion = IngestionService(
        tmp_path / "staging" / "queue.json",
        tmp_path / "ingested" / "approved.json",
        tmp_path / "audit" / "ingestion.jsonl",
        db_path=db_path,
    )
    content = (
        "row_id,metric_id,label_ar,ref_period,row_type,group_id,value,unit\n"
        "debt,debt_external,الدين الخارجي,2025-06,standalone,,3892,EGP_bn\n"
    ).encode()
    batch = ingestion.upload(
        "debt.csv",
        content,
        vintage_id="v1",
        accounting_basis="cash",
        source_name="وزارة المالية",
        actor="uploader",
    )
    ingestion.resolve(str(batch["batch_id"]), action="approve", actor="approver")

    manager = _manager(tmp_path, store=store)
    snapshot = manager.build_snapshot(
        {
            "track": "rate_path",
            "global_rate_pct": 5.25,
            "approved_metric_ids": ["debt_external"],
        },
        approved_vintage_id="v1",
        accounting_basis="cash",
        actor="analyst",
    )
    sources = json.loads(snapshot.source_versions_json)
    assert sources["approved_vintage_id"] == "v1"
    assert sources["approved_batch_ids"] == [batch["batch_id"]]
    assert sources["assumptions_sha256"]
    assert sources["baseline_sha256"]
    assert snapshot.approved_vintage_id == "v1"
    assert json.loads(snapshot.inputs_json)["overrides"]["debt_external"] == "3892"
