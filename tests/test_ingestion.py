from __future__ import annotations

import copy
import json
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

import api.main as api_main
from engine.audit_trail import AuditTrail, ChainedAuditLogPath
from engine.ingestion import (
    IngestionConfig,
    IngestionError,
    IngestionService,
    parse_decimal,
    parse_tabular_file,
    run_cross_footing_checks,
)

ROOT = Path(__file__).resolve().parents[1]
VALID_SAMPLE = ROOT / "data" / "samples" / "valid_fiscal_nov2026.csv"
BROKEN_SAMPLE = ROOT / "data" / "samples" / "broken_gs005_exception_demo.csv"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    service = IngestionService(
        tmp_path / "staging" / "ingestion_queue.json",
        tmp_path / "ingested" / "approved_records.json",
        tmp_path / "audit" / "audit_log.jsonl",
        db_path=tmp_path / "fiscal_store.db",
    )
    monkeypatch.setattr(api_main, "ingestion_service", service)
    with TestClient(api_main.app) as test_client:
        yield test_client, service


def upload(client: TestClient, source: Path, filename: str | None = None) -> dict[str, Any]:
    response = client.post(
        "/ingest/upload",
        files={"file": (filename or source.name, source.read_bytes(), "text/csv")},
        data={
            "vintage_id": "NOV-2026-v1",
            "accounting_basis": "cash",
            "source_name": "Demo source",
            "actor": "reviewer@example.test",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def xlsx_bytes(rows: list[list[Any]], *, sheets: int = 1) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Data"
    for row in rows:
        sheet.append(row)
    for index in range(1, sheets):
        workbook.create_sheet(f"Sheet{index + 1}")
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


XLSX_HEADERS = ["row_id", "metric_id", "label_ar", "ref_period", "row_type", "group_id", "value", "unit"]
XLSX_ROW = ["one", "M1", "قيمة", "2026-11", "standalone", "", 1.25, "EGP million"]


def test_valid_sample_is_verified_and_decimal_is_serialized_as_text(client: Any) -> None:
    test_client, _ = client
    batch = upload(test_client, VALID_SAMPLE)
    assert batch["status"] == "VERIFIED"
    assert batch["exceptions"] == []
    assert all(isinstance(row["value"], str) for row in batch["rows"])
    assert batch["rows"][0]["value"] == "60"
    assert any(check["delta"] == "0.00" for check in batch["cross_footing"])


def test_broken_gs005_sample_is_pending_with_exact_delta(client: Any) -> None:
    test_client, _ = client
    batch = upload(test_client, BROKEN_SAMPLE)
    mismatch = next(item for item in batch["exceptions"] if item["code"] == "VERTICAL_SUM_MISMATCH")
    assert batch["status"] == "EXCEPTION_PENDING"
    assert {item["code"] for item in batch["exceptions"]} == {"VERTICAL_SUM_MISMATCH"}
    assert mismatch["delta"] == "9857"
    assert any(check["check_type"] == "vertical" and check["delta"] == "9857" for check in batch["cross_footing"])


def test_approval_of_blocking_numeric_exception_is_rejected_and_writes_no_records(client: Any) -> None:
    test_client, service = client
    batch = upload(test_client, BROKEN_SAMPLE)
    response = test_client.post(
        f"/ingest/batches/{batch['batch_id']}/resolve",
        json={"action": "approve", "actor": "reviewer"},
    )
    assert response.status_code == 400
    assert service.list_approved() == []
    assert not service.approved_path.exists()


def test_edit_reverify_then_approval_writes_only_approved_records(client: Any) -> None:
    test_client, service = client
    batch = upload(test_client, BROKEN_SAMPLE)
    edited_rows = copy.deepcopy(batch["rows"])
    next(row for row in edited_rows if row["row_type"] == "total")["value"] = "78579"
    verified = test_client.post(
        f"/ingest/batches/{batch['batch_id']}/resolve",
        json={"action": "edit_and_reverify", "actor": "reviewer", "updated_rows": edited_rows},
    ).json()
    assert verified["status"] == "VERIFIED"
    assert verified["exceptions"] == []
    approved = test_client.post(
        f"/ingest/batches/{batch['batch_id']}/resolve",
        json={"action": "approve", "actor": "approver"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"
    records = test_client.get("/ingest/approved?vintage_id=NOV-2026-v1&ref_period=2025-06").json()["records"]
    assert len(records) == 5
    record = records[0]
    assert all(key in record for key in ("metric_id", "ref_period", "vintage_id", "status", "accounting_basis", "unit", "batch_id", "approved_by", "approved_at"))
    assert isinstance(record["value"], str)
    assert len(service.list_approved()) == 5
    chain = AuditTrail(service.audit_path).verify_chain()
    assert chain["valid"] is True
    audit_actions = [json.loads(line)["action"] for line in service.audit_path.read_text(encoding="utf-8").splitlines()]
    assert "INGEST_RESOLVE_EDIT" in audit_actions


def test_horizontal_mismatch_is_blocking() -> None:
    rows = [{"row_id": "r1", "metric_id": "M1", "ref_period": "2026", "unit": "EGP", "row_type": "standalone", "group_id": "", "value": "10", "domestic_value": "4", "external_value": "5"}]
    exceptions = run_cross_footing_checks(rows)
    mismatch = next(item for item in exceptions if item["code"] == "HORIZONTAL_SUM_MISMATCH")
    assert mismatch["delta"] == "1"


def test_arabic_digits_accounting_parentheses_and_minus_normalize_to_decimal() -> None:
    assert parse_decimal("٧٨٬٥٧٩٫٥") == Decimal("78579.5")
    assert parse_decimal("(4.9)") == Decimal("-4.9")
    assert parse_decimal("−4.9") == Decimal("-4.9")


def test_ambiguous_number_format_is_reported_as_exception(client: Any) -> None:
    test_client, _ = client
    body = 'row_id,metric_id,label_ar,ref_period,row_type,group_id,value,unit\nr1,M1,قيمة,2026,standalone,,"78.579,5",EGP\n'.encode("utf-8")
    response = test_client.post(
        "/ingest/upload",
        files={"file": ("ambiguous.csv", body, "text/csv")},
        data={"vintage_id": "v1", "accounting_basis": "cash", "source_name": "test", "actor": "reviewer"},
    )
    assert response.status_code == 200
    batch = response.json()
    assert batch["status"] == "EXCEPTION_PENDING"
    assert "AMBIGUOUS_NUMBER_FORMAT" in {item["code"] for item in batch["exceptions"]}


def test_duplicate_ids_inconsistent_group_and_multiple_totals_are_rejected() -> None:
    rows = [
        {"row_id": "dup", "metric_id": "M1", "ref_period": "2026", "unit": "EGP", "row_type": "component", "group_id": "g", "value": "1"},
        {"row_id": "dup", "metric_id": "M2", "ref_period": "2026", "unit": "USD", "row_type": "total", "group_id": "g", "value": "1"},
        {"row_id": "t2", "metric_id": "M3", "ref_period": "2026", "unit": "EGP", "row_type": "total", "group_id": "g", "value": "1"},
        {"row_id": "t3", "metric_id": "M4", "ref_period": "2026", "unit": "EGP", "row_type": "total", "group_id": "g", "value": "1"},
    ]
    codes = {item["code"] for item in run_cross_footing_checks(rows)}
    assert {"DUPLICATE_ROW_ID", "INCONSISTENT_GROUP_UNIT", "MULTIPLE_TOTAL_ROWS"} <= codes


def test_xlsx_valid_formula_multiple_sheets_and_zip_uncompressed_limit(client: Any) -> None:
    test_client, service = client
    valid = xlsx_bytes([XLSX_HEADERS, XLSX_ROW])
    response = test_client.post(
        "/ingest/upload",
        files={"file": ("valid.xlsx", valid, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"vintage_id": "v1", "accounting_basis": "cash", "source_name": "test", "actor": "reviewer"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "VERIFIED"

    formula = xlsx_bytes([XLSX_HEADERS, ["one", "M1", "قيمة", "2026-11", "standalone", "", "=SUM(A1:A2)", "EGP million"]])
    formula_response = test_client.post(
        "/ingest/upload",
        files={"file": ("formula.xlsx", formula, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"vintage_id": "v1", "accounting_basis": "cash", "source_name": "test", "actor": "reviewer"},
    )
    assert "FORMULA_CELL_UNSUPPORTED" in {item["code"] for item in formula_response.json()["exceptions"]}

    multi = xlsx_bytes([XLSX_HEADERS, XLSX_ROW], sheets=2)
    multiple_response = test_client.post(
        "/ingest/upload",
        files={"file": ("multiple.xlsx", multi, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"vintage_id": "v1", "accounting_basis": "cash", "source_name": "test", "actor": "reviewer"},
    )
    assert multiple_response.status_code == 400
    assert multiple_response.json()["detail"]["code"] == "MULTIPLE_WORKSHEETS_UNSUPPORTED"

    service.config = IngestionConfig(max_uncompressed_bytes=100)
    zipped_response = test_client.post(
        "/ingest/upload",
        files={"file": ("oversized.xlsx", valid, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"vintage_id": "v1", "accounting_basis": "cash", "source_name": "test", "actor": "reviewer"},
    )
    assert zipped_response.status_code == 413
    assert zipped_response.json()["detail"]["code"] == "ZIP_UNCOMPRESSED_SIZE_LIMIT"


def test_corrupt_unsupported_path_traversal_size_and_row_limits(client: Any) -> None:
    test_client, service = client
    fields = {"vintage_id": "v1", "accounting_basis": "cash", "source_name": "test", "actor": "reviewer"}
    for filename, content, expected in (
        ("broken.csv", b"\xff\xfe\xfa", "MISSING_REQUIRED_COLUMNS"),
        ("wrong.xls", b"data", "UNSUPPORTED_FILE_TYPE"),
        ("../escape.csv", VALID_SAMPLE.read_bytes(), "INVALID_FILENAME"),
    ):
        response = test_client.post("/ingest/upload", files={"file": (filename, content)}, data=fields)
        assert response.status_code == 400
        assert response.json()["detail"]["code"] == expected
    service.config = IngestionConfig(max_file_bytes=20, max_rows=1)
    size_response = test_client.post("/ingest/upload", files={"file": ("large.csv", VALID_SAMPLE.read_bytes())}, data=fields)
    assert size_response.status_code == 413
    assert size_response.json()["detail"]["code"] == "FILE_SIZE_LIMIT"

    service.config = IngestionConfig(max_file_bytes=10000, max_rows=1)
    row_response = test_client.post("/ingest/upload", files={"file": ("rows.csv", VALID_SAMPLE.read_bytes())}, data=fields)
    assert row_response.status_code == 413
    assert row_response.json()["detail"]["code"] == "ROW_LIMIT"


def test_footnote_override_requires_reason_and_is_audited(client: Any) -> None:
    test_client, service = client
    content = "row_id,metric_id,label_ar,ref_period,row_type,group_id,value,unit,footnote\nr1,M1,قيمة,2026-11,standalone,,1,EGP,باستثناء بند محلي\n".encode("utf-8")
    response = test_client.post(
        "/ingest/upload",
        files={"file": ("footnote.csv", content, "text/csv")},
        data={"vintage_id": "v1", "accounting_basis": "cash", "source_name": "test", "actor": "reviewer"},
    )
    batch = response.json()
    assert batch["status"] == "EXCEPTION_PENDING"
    assert {item["code"] for item in batch["exceptions"]} == {"FOOTNOTE_REVIEW"}
    url = f"/ingest/batches/{batch['batch_id']}/resolve"
    assert test_client.post(url, json={"action": "approve", "actor": "approver"}).status_code == 400
    approved = test_client.post(url, json={"action": "approve", "actor": "approver", "reason": "Reviewed with source owner"})
    assert approved.status_code == 200
    entries = [json.loads(line) for line in service.audit_path.read_text(encoding="utf-8").splitlines()]
    assert "INGEST_FOOTNOTE_OVERRIDE" in [entry["action"] for entry in entries]
    assert all("rows" not in entry and "value" not in entry for entry in entries)


def test_approved_and_rejected_batches_are_final(client: Any) -> None:
    test_client, _ = client
    approved = upload(test_client, VALID_SAMPLE)
    approve_url = f"/ingest/batches/{approved['batch_id']}/resolve"
    assert test_client.post(approve_url, json={"action": "approve", "actor": "approver"}).status_code == 200
    assert test_client.post(approve_url, json={"action": "edit_and_reverify", "actor": "reviewer", "updated_rows": approved["rows"]}).status_code == 409
    rejected = upload(test_client, VALID_SAMPLE)
    reject_url = f"/ingest/batches/{rejected['batch_id']}/resolve"
    assert test_client.post(reject_url, json={"action": "reject", "actor": "reviewer"}).status_code == 200
    assert test_client.post(reject_url, json={"action": "approve", "actor": "approver"}).status_code == 409


def test_nonapproved_batches_do_not_enter_official_data_paths(client: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    test_client, service = client
    temp_audit = tmp_path / "official-path-test" / "audit_log.jsonl"
    monkeypatch.setattr(api_main.engine, "audit_log_path", ChainedAuditLogPath(temp_audit))
    monkeypatch.setattr(api_main.report_synthesizer, "audit_log_path", temp_audit)
    monkeypatch.setattr(api_main.report_synthesizer, "audit_trail", AuditTrail(temp_audit))
    monkeypatch.setattr(api_main.report_synthesizer.fiscal_engine, "audit_log_path", ChainedAuditLogPath(temp_audit))
    source_before = (ROOT / "data" / "extracted" / "source_extracts.json").read_bytes()
    compare_payload = {"issuer": "IMF", "indicator": "interest_pct_gdp", "target_year": "2026/27", "report_a": "IMF Country Report 24/98", "report_b": "IMF Country Report 26/69"}
    comparison_before = test_client.post("/compare/temporal", json=compare_payload).json()
    rag_payload = {"query": "external debt", "issuer": "IMF", "target_year": "2026/27", "top_k": 3}
    rag_before = test_client.post("/rag/search", json=rag_payload).json()
    report_before = test_client.post("/reports/generate", json={"track": "both"}).json()
    fiscal_before = api_main.engine.run_oil_scenario(brent_usd=85)

    upload(test_client, VALID_SAMPLE)
    upload(test_client, BROKEN_SAMPLE)
    assert service.list_approved() == []
    assert (ROOT / "data" / "extracted" / "source_extracts.json").read_bytes() == source_before
    assert test_client.post("/compare/temporal", json=compare_payload).json() == comparison_before
    assert test_client.post("/rag/search", json=rag_payload).json() == rag_before
    report_after = test_client.post("/reports/generate", json={"track": "both"}).json()
    assert report_after["sections"] == report_before["sections"]
    assert api_main.engine.run_oil_scenario(brent_usd=85) == fiscal_before


def test_audit_chain_stays_valid_and_contains_no_raw_rows(client: Any) -> None:
    test_client, service = client
    batch = upload(test_client, VALID_SAMPLE)
    test_client.post(f"/ingest/batches/{batch['batch_id']}/resolve", json={"action": "approve", "actor": "approver"})
    chain = AuditTrail(service.audit_path).verify_chain()
    assert chain["valid"] is True
    entries = [json.loads(line) for line in service.audit_path.read_text(encoding="utf-8").splitlines()]
    assert {"INGEST_UPLOAD", "INGEST_APPROVE"} <= {entry["action"] for entry in entries}
    assert all("rows" not in entry and "value" not in entry and "exceptions" not in entry for entry in entries)


def test_parser_rejects_invalid_decimal_and_ambiguous_separator() -> None:
    with pytest.raises(Exception):
        parse_decimal("not-a-number")
    with pytest.raises(Exception) as error:
        parse_decimal("78.579,5")
    assert getattr(error.value, "code", None) == "AMBIGUOUS_NUMBER_FORMAT"


def test_invalid_financial_number_becomes_a_blocking_exception(client: Any) -> None:
    test_client, _ = client
    content = b"row_id,metric_id,label_ar,ref_period,row_type,group_id,value,unit\nr1,M1,Invalid,2026,standalone,,not-a-number,EGP\n"
    response = test_client.post(
        "/ingest/upload",
        files={"file": ("invalid.csv", content, "text/csv")},
        data={"vintage_id": "v1", "accounting_basis": "cash", "source_name": "test", "actor": "reviewer"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "EXCEPTION_PENDING"
    assert "INVALID_NUMBER" in {item["code"] for item in response.json()["exceptions"]}


def test_parse_tabular_file_uses_csv_decimal_normalization() -> None:
    content = "row_id,metric_id,label_ar,ref_period,row_type,group_id,value,unit\nr1,M1,قيمة,2026,standalone,,٧٨٬٥٧٩٫٥,EGP\nr2,M2,قيمة سالبة,2026,standalone,,(4.9),EGP\n".encode("utf-8")
    parsed = parse_tabular_file("arabic.csv", content)
    assert [row["value"] for row in parsed["rows"]] == ["78579.5", "-4.9"]


def test_xlsx_formula_is_detected_without_reading_cached_value() -> None:
    formula = xlsx_bytes([XLSX_HEADERS, ["one", "M1", "قيمة", "2026-11", "standalone", "", "=SUM(A1:A2)", "EGP million"]])
    parsed = parse_tabular_file("formula.xlsx", formula)
    assert parsed["rows"][0]["value"] == ""
    assert "FORMULA_CELL_UNSUPPORTED" in {issue["code"] for issue in parsed["issues"]}


def test_one_csv_encoding_fallback_is_accepted() -> None:
    content = "row_id,metric_id,label_ar,ref_period,row_type,group_id,value,unit\nr1,M1,قيمة,2026,standalone,,1,EGP\n".encode("cp1256")
    parsed = parse_tabular_file("legacy.csv", content)
    assert parsed["rows"][0]["value"] == "1"


def test_batch_lookup_unknown_id_is_404(client: Any) -> None:
    test_client, _ = client
    assert test_client.get("/ingest/batches/missing").status_code == 404


def test_updated_at_tracks_resolution_separately_from_verification(client: Any) -> None:
    test_client, service = client
    batch = upload(test_client, VALID_SAMPLE)
    with service.store.read_connection() as connection:
        original = connection.execute(
            "SELECT last_verified_at FROM ingestion_batches WHERE batch_id = ?",
            (batch["batch_id"],),
        ).fetchone()
    with service.store.transaction() as connection:
        connection.execute(
            "UPDATE ingestion_batches SET updated_at = 'before-resolution' WHERE batch_id = ?",
            (batch["batch_id"],),
        )

    response = test_client.post(
        f"/ingest/batches/{batch['batch_id']}/resolve",
        json={"action": "approve", "actor": "approver"},
    )
    assert response.status_code == 200
    with service.store.read_connection() as connection:
        resolved = connection.execute(
            "SELECT updated_at, last_verified_at FROM ingestion_batches WHERE batch_id = ?",
            (batch["batch_id"],),
        ).fetchone()
    assert resolved["updated_at"] != "before-resolution"
    assert resolved["last_verified_at"] == original["last_verified_at"]
