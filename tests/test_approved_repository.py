from __future__ import annotations

from pathlib import Path

import pytest

from engine.approved_repository import ApprovedDataError, ApprovedDataRepository
from engine.ingestion import IngestionService


def _service(tmp_path: Path) -> IngestionService:
    return IngestionService(
        tmp_path / "staging" / "queue.json",
        tmp_path / "ingested" / "approved.json",
        tmp_path / "audit" / "audit.jsonl",
        db_path=tmp_path / "fiscal_store.db",
    )


def _upload(
    service: IngestionService,
    *,
    value: str = "9.7",
    basis: str = "cash",
    metric_id: str = "interest_pct_gdp",
    unit: str = "percent_of_GDP",
) -> dict[str, object]:
    content = (
        "row_id,metric_id,label_ar,ref_period,row_type,group_id,value,unit\n"
        f"r1,{metric_id},الفوائد,2026/27,standalone,,{value},{unit}\n"
    ).encode()
    return service.upload(
        "observation.csv",
        content,
        vintage_id="v1",
        accounting_basis=basis,
        source_name="مصدر رسمي",
        actor="uploader",
    )


def _approve(service: IngestionService, batch: dict[str, object], actor: str = "reviewer") -> None:
    service.resolve(str(batch["batch_id"]), action="approve", actor=actor)


def test_repository_exposes_only_approved_observations(tmp_path: Path) -> None:
    service = _service(tmp_path)
    repository = ApprovedDataRepository(store=service.store)
    batch = _upload(service)

    assert repository.list_observations(vintage_id="v1") == []
    _approve(service, batch)
    records = repository.list_observations(
        metric_ids=["interest_pct_gdp"],
        vintage_id="v1",
        consumer="temporal_comparator",
    )
    assert len(records) == 1
    assert records[0]["status"] == "APPROVED"
    assert records[0]["value"] == "9.7"


def test_duplicate_approved_versions_select_latest_timestamp_then_id(tmp_path: Path) -> None:
    service = _service(tmp_path)
    repository = ApprovedDataRepository(store=service.store)
    first = _upload(service, value="9.7")
    _approve(service, first)
    second = _upload(service, value="11.8")
    _approve(service, second)

    with service.store.transaction() as connection:
        connection.execute(
            "UPDATE approved_observations SET approved_at = '2026-01-01T00:00:00+00:00'"
        )
    record = repository.list_observations(
        metric_ids=["interest_pct_gdp"], vintage_id="v1"
    )[0]
    assert record["value"] == "11.8"


def test_repository_refuses_cross_basis_merge(tmp_path: Path) -> None:
    service = _service(tmp_path)
    repository = ApprovedDataRepository(store=service.store)
    for basis in ("cash", "accrual"):
        batch = _upload(service, value="9.7", basis=basis)
        _approve(service, batch)

    with pytest.raises(ApprovedDataError) as error:
        repository.list_observations(metric_ids=["interest_pct_gdp"], vintage_id="v1")
    assert error.value.code == "ACCOUNTING_BASIS_MISMATCH"
    assert len(
        repository.list_observations(
            metric_ids=["interest_pct_gdp"], vintage_id="v1", accounting_basis="cash"
        )
    ) == 1


def test_registry_rejects_unknown_metrics_and_unit_conversions(tmp_path: Path) -> None:
    service = _service(tmp_path)
    repository = ApprovedDataRepository(store=service.store)
    with pytest.raises(ApprovedDataError) as unsupported:
        repository.bind_for_consumer(["NOT-REGISTERED"], consumer="fiscal_engine")
    assert unsupported.value.code == "UNSUPPORTED_METRIC_ID"

    batch = _upload(
        service,
        value="3892",
        metric_id="debt_external",
        unit="EGP million",
    )
    _approve(service, batch)
    with pytest.raises(ApprovedDataError) as mismatch:
        repository.fiscal_engine_overrides(["debt_external"], vintage_id="v1")
    assert mismatch.value.code == "UNIT_MISMATCH"
