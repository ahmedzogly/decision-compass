"""Isolated tabular ingestion, decimal cross-footing, and human approval workflow."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import threading
import unicodedata
import uuid
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from engine.audit_trail import AuditTrail
from engine.fiscal_store import DEFAULT_DB_PATH, FiscalStore

TOLERANCE = Decimal("0.01")
REQUIRED_COLUMNS = {"metric_id", "label_ar", "ref_period", "row_type", "group_id", "value", "unit"}
OPTIONAL_COLUMNS = {"row_id", "footnote", "domestic_value", "external_value"}
ALLOWED_ROW_TYPES = {"component", "total", "standalone"}
RESERVED_FOOTNOTE_TERMS = ("باستثناء", "يشمل", "معدّل", "معدل", "مؤقت")
_DIGIT_TRANSLATION = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬−", "01234567890123456789.,-")


@dataclass(frozen=True)
class IngestionConfig:
    max_file_bytes: int = 5 * 1024 * 1024
    max_rows: int = 2000
    max_uncompressed_bytes: int = 20 * 1024 * 1024


class IngestionError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class NumberFormatError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


_FILE_LOCK_GUARD = threading.Lock()
_FILE_LOCKS: dict[str, threading.Lock] = {}


def _file_lock(path: Path) -> threading.Lock:
    key = str(path.resolve())
    with _FILE_LOCK_GUARD:
        return _FILE_LOCKS.setdefault(key, threading.Lock())


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _decimal_text(value: Decimal) -> str:
    if value == 0:
        return "0.00"
    return format(value.normalize(), "f")


def parse_decimal(value: Any) -> Decimal:
    """Parse a financial value without passing through binary floating point."""
    if isinstance(value, bool) or value is None:
        raise NumberFormatError("INVALID_NUMBER", "Expected a decimal amount.")
    raw = str(value).strip()
    if not raw:
        raise NumberFormatError("INVALID_NUMBER", "Amount is empty.")
    raw = "".join(ch for ch in raw if ch not in "\u200e\u200f\u061c")
    raw = unicodedata.normalize("NFKC", raw).translate(_DIGIT_TRANSLATION).replace(" ", "")
    negative = raw.startswith("(") and raw.endswith(")")
    if raw.startswith("(") != raw.endswith(")"):
        raise NumberFormatError("AMBIGUOUS_NUMBER_FORMAT", "Unbalanced accounting parentheses.")
    if negative:
        raw = raw[1:-1]
    if raw.startswith("−"):
        raw = "-" + raw[1:]
    if re.search(r"[^0-9.,+-]", raw):
        raise NumberFormatError("INVALID_NUMBER", "Amount contains non-numeric characters.")
    if raw.count(".") > 1 or raw.count("-") > 1 or ("-" in raw[1:]):
        raise NumberFormatError("AMBIGUOUS_NUMBER_FORMAT", "Ambiguous decimal separators or sign.")
    if "," in raw:
        if not re.fullmatch(r"-?(?:\d{1,3}(?:,\d{3})+)(?:\.\d+)?", raw):
            raise NumberFormatError("AMBIGUOUS_NUMBER_FORMAT", "Ambiguous thousands/decimal separators.")
        raw = raw.replace(",", "")
    elif not re.fullmatch(r"-?\d+(?:\.\d+)?", raw):
        raise NumberFormatError("AMBIGUOUS_NUMBER_FORMAT", "Unsupported or ambiguous number format.")
    try:
        parsed = Decimal(raw)
    except InvalidOperation as exc:
        raise NumberFormatError("INVALID_NUMBER", "Amount is not a valid decimal.") from exc
    if not parsed.is_finite():
        raise NumberFormatError("INVALID_NUMBER", "Amount must be finite.")
    return -abs(parsed) if negative else parsed


def _safe_filename(filename: str | None) -> str:
    if not filename:
        raise IngestionError("INVALID_FILENAME", "A filename is required.")
    normalized = filename.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized) or ".." in normalized.split("/"):
        raise IngestionError("INVALID_FILENAME", "Path traversal and absolute paths are not allowed.")
    cleaned = Path(normalized).name.strip()
    if not cleaned or cleaned in {".", ".."}:
        raise IngestionError("INVALID_FILENAME", "Filename is invalid.")
    return cleaned


def _read_csv(content: bytes) -> list[dict[str, Any]]:
    text: str | None = None
    for encoding in ("utf-8-sig", "utf-8", "cp1256"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise IngestionError("INVALID_FILE", "CSV encoding is not supported or file is damaged.")
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if not reader.fieldnames:
            raise IngestionError("INVALID_FILE", "CSV header row is missing.")
        headers = [str(name).strip() if name is not None else "" for name in reader.fieldnames]
        reader.fieldnames = headers
        return [dict(row) for row in reader]
    except csv.Error as exc:
        raise IngestionError("INVALID_FILE", f"CSV is damaged: {exc}") from exc


def _read_xlsx(content: bytes, config: IngestionConfig) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(info.file_size for info in archive.infolist()) > config.max_uncompressed_bytes:
                raise IngestionError("ZIP_UNCOMPRESSED_SIZE_LIMIT", "Uncompressed XLSX contents exceed the configured limit.", 413)
            bad_member = archive.testzip()
            if bad_member:
                raise IngestionError("INVALID_FILE", f"XLSX archive is damaged at {bad_member}.")
    except zipfile.BadZipFile as exc:
        raise IngestionError("INVALID_FILE", "XLSX archive is damaged.") from exc
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise IngestionError("XLSX_READER_UNAVAILABLE", "Install openpyxl to read XLSX files.", 500) from exc
    try:
        workbook = load_workbook(io.BytesIO(content), data_only=False, read_only=True)
    except Exception as exc:
        raise IngestionError("INVALID_FILE", "XLSX workbook is damaged or unreadable.") from exc
    try:
        if len(workbook.worksheets) != 1:
            raise IngestionError("MULTIPLE_WORKSHEETS_UNSUPPORTED", "XLSX files must contain exactly one worksheet.")
        worksheet = workbook.worksheets[0]
        values = worksheet.iter_rows(values_only=False)
        try:
            header_cells = next(values)
        except StopIteration:
            raise IngestionError("INVALID_FILE", "XLSX header row is missing.")
        if any(isinstance(cell.value, str) and cell.value.startswith("=") for cell in header_cells):
            raise IngestionError("FORMULA_CELL_UNSUPPORTED", "Formula cells are not accepted, including in the header row.")
        headers = [str(cell.value).strip() if cell.value is not None else "" for cell in header_cells]
        rows: list[dict[str, Any]] = []
        issues: list[dict[str, Any]] = []
        for line, cells in enumerate(values, start=2):
            record: dict[str, Any] = {}
            formula_columns: list[str] = []
            for index, header in enumerate(headers):
                cell_value = cells[index].value if index < len(cells) else None
                if isinstance(cell_value, str) and cell_value.startswith("="):
                    formula_columns.append(header or f"column_{index + 1}")
                    cell_value = None
                record[header] = cell_value
            rows.append(record)
            if formula_columns:
                issues.append({
                    "code": "FORMULA_CELL_UNSUPPORTED",
                    "message": "Formula cells are not accepted; replace the formula with a reviewed value.",
                    "row_number": line,
                    "columns": formula_columns,
                    "blocking": True,
                })
        return rows, issues
    finally:
        workbook.close()


def _normalize_row(raw: dict[str, Any], index: int, issues: list[dict[str, Any]]) -> dict[str, Any]:
    row = {str(key).strip(): value for key, value in raw.items() if key is not None}
    row_id = str(row.get("row_id") or f"row-{index:04d}").strip()
    normalized: dict[str, Any] = {
        "row_id": row_id,
        "metric_id": str(row.get("metric_id") or "").strip(),
        "label_ar": str(row.get("label_ar") or "").strip(),
        "ref_period": str(row.get("ref_period") or "").strip(),
        "row_type": str(row.get("row_type") or "").strip().lower(),
        "group_id": str(row.get("group_id") or "").strip(),
        "unit": str(row.get("unit") or "").strip(),
        "footnote": str(row.get("footnote") or "").strip(),
    }
    for field in ("value", "domestic_value", "external_value"):
        value = row.get(field)
        if value is None or str(value).strip() == "":
            normalized[field] = None if field != "value" else ""
            continue
        try:
            normalized[field] = _decimal_text(parse_decimal(value))
        except NumberFormatError as exc:
            normalized[field] = None
            issues.append({
                "code": exc.code,
                "message": str(exc),
                "row_id": row_id,
                "field": field,
                "blocking": True,
            })
    return normalized


def parse_tabular_file(
    filename: str,
    content: bytes,
    config: IngestionConfig | None = None,
) -> dict[str, Any]:
    """Validate and parse one CSV/XLSX into normalized rows and parser issues."""
    config = config or IngestionConfig()
    safe_name = _safe_filename(filename)
    if len(content) > config.max_file_bytes:
        raise IngestionError("FILE_SIZE_LIMIT", "Uploaded file exceeds the configured size limit.", 413)
    suffix = Path(safe_name).suffix.lower()
    if suffix == ".csv":
        raw_rows = _read_csv(content)
        parser_issues: list[dict[str, Any]] = []
    elif suffix == ".xlsx":
        raw_rows, parser_issues = _read_xlsx(content, config)
    else:
        raise IngestionError("UNSUPPORTED_FILE_TYPE", "Only .csv and .xlsx files are supported.")
    if len(raw_rows) > config.max_rows:
        raise IngestionError("ROW_LIMIT", "Uploaded file exceeds the configured row limit.", 413)
    headers = set(raw_rows[0].keys()) if raw_rows else set()
    missing = REQUIRED_COLUMNS - headers
    if missing:
        raise IngestionError("MISSING_REQUIRED_COLUMNS", f"Missing required columns: {', '.join(sorted(missing))}.")
    issues = list(parser_issues)
    rows = [_normalize_row(raw, index, issues) for index, raw in enumerate(raw_rows, start=1)]
    if not rows:
        raise IngestionError("INVALID_FILE", "The uploaded table contains no data rows.")
    return {
        "filename": safe_name,
        "rows": rows,
        "issues": issues,
        "file_sha256": hashlib.sha256(content).hexdigest(),
    }


def run_cross_footing_checks(
    rows: Iterable[dict[str, Any]],
    initial_issues: Iterable[dict[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Validate row metadata and perform exact vertical and horizontal checks."""
    rows = list(rows)
    exceptions = [dict(issue) for issue in initial_issues]
    row_ids: set[str] = set()
    group_metadata: dict[str, tuple[str, str]] = {}
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}

    def add(code: str, message: str, *, row_id: str | None = None, details: dict[str, Any] | None = None, blocking: bool = True) -> None:
        item: dict[str, Any] = {"code": code, "message": message, "blocking": blocking}
        if row_id is not None:
            item["row_id"] = row_id
        if details:
            item.update(details)
        exceptions.append(item)

    for row in rows:
        row_id = str(row.get("row_id") or "")
        for required in ("metric_id", "ref_period", "unit"):
            if not str(row.get(required) or "").strip():
                add("MISSING_REQUIRED_METADATA", f"Required field {required} is missing.", row_id=row_id)
        row_type = row.get("row_type")
        if row_type not in ALLOWED_ROW_TYPES:
            add("INVALID_ROW_TYPE", "row_type must be component, total, or standalone.", row_id=row_id)
        if not row_id:
            add("MISSING_ROW_ID", "row_id could not be generated.")
        elif row_id in row_ids:
            add("DUPLICATE_ROW_ID", "row_id must be unique within a batch.", row_id=row_id)
        row_ids.add(row_id)
        if row_type in {"component", "total"} and not str(row.get("group_id") or "").strip():
            add("MISSING_GROUP_ID", "Component and total rows require group_id.", row_id=row_id)
        group_id = str(row.get("group_id") or "").strip()
        period = str(row.get("ref_period") or "").strip()
        unit = str(row.get("unit") or "").strip()
        if group_id:
            prior = group_metadata.setdefault(group_id, (period, unit))
            if prior != (period, unit):
                add("INCONSISTENT_GROUP_UNIT", "Rows in a group must use one ref_period and unit.", row_id=row_id)
            groups.setdefault((group_id, period, unit), []).append(row)
        if row.get("value") in (None, ""):
            add("INVALID_NUMBER", "value is required and must be a decimal.", row_id=row_id, details={"field": "value"})
        for field in ("domestic_value", "external_value"):
            if row.get(field) not in (None, ""):
                try:
                    parse_decimal(row[field])
                except NumberFormatError as exc:
                    add(exc.code, str(exc), row_id=row_id, details={"field": field})
        if all(row.get(field) not in (None, "") for field in ("domestic_value", "external_value", "value")):
            try:
                domestic = parse_decimal(row["domestic_value"])
                external = parse_decimal(row["external_value"])
                reported = parse_decimal(row["value"])
                delta = reported - domestic - external
                if abs(delta) > TOLERANCE:
                    add("HORIZONTAL_SUM_MISMATCH", "Horizontal components do not match the reported value.", row_id=row_id, details={
                        "computed_sum": _decimal_text(domestic + external),
                        "reported_total": _decimal_text(reported),
                        "delta": _decimal_text(delta),
                    })
            except NumberFormatError:
                pass

    for (group_id, period, unit), group_rows in groups.items():
        totals = [row for row in group_rows if row.get("row_type") == "total"]
        if len(totals) > 1:
            add("MULTIPLE_TOTAL_ROWS", "A group can contain at most one total row.", details={"group_id": group_id, "ref_period": period, "unit": unit})
            continue
        if len(totals) == 1:
            components = [row for row in group_rows if row.get("row_type") == "component"]
            try:
                computed = sum((parse_decimal(row["value"]) for row in components), Decimal(0))
                reported = parse_decimal(totals[0]["value"])
            except (NumberFormatError, KeyError, TypeError):
                continue
            delta = computed - reported
            if abs(delta) > TOLERANCE:
                add("VERTICAL_SUM_MISMATCH", "Component sum does not match the declared total.", row_id=totals[0].get("row_id"), details={
                    "group_id": group_id,
                    "ref_period": period,
                    "unit": unit,
                    "computed_sum": _decimal_text(computed),
                    "reported_total": _decimal_text(reported),
                    "delta": _decimal_text(delta),
                })

    for row in rows:
        footnote = str(row.get("footnote") or "")
        if any(term in footnote for term in RESERVED_FOOTNOTE_TERMS):
            add("FOOTNOTE_REVIEW", "Footnote contains a reserved review term and requires a reason for approval.", row_id=row.get("row_id"), blocking=False)
    return exceptions


def _cross_footing_results(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return exact Decimal cross-footing details, including successful deltas."""
    rows = list(rows)
    results: list[dict[str, Any]] = []
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        group_id = str(row.get("group_id") or "").strip()
        if group_id:
            groups.setdefault(
                (group_id, str(row.get("ref_period") or "").strip(), str(row.get("unit") or "").strip()),
                [],
            ).append(row)
        if all(row.get(field) not in (None, "") for field in ("domestic_value", "external_value", "value")):
            try:
                domestic = parse_decimal(row["domestic_value"])
                external = parse_decimal(row["external_value"])
                reported = parse_decimal(row["value"])
            except NumberFormatError:
                continue
            computed = domestic + external
            delta = reported - computed
            results.append({
                "check_type": "horizontal",
                "row_id": row.get("row_id"),
                "computed_sum": _decimal_text(computed),
                "reported_total": _decimal_text(reported),
                "delta": _decimal_text(delta),
                "passed": abs(delta) <= TOLERANCE,
            })
    for (group_id, period, unit), group_rows in groups.items():
        totals = [row for row in group_rows if row.get("row_type") == "total"]
        if len(totals) != 1:
            continue
        components = [row for row in group_rows if row.get("row_type") == "component"]
        try:
            computed = sum((parse_decimal(row["value"]) for row in components), Decimal(0))
            reported = parse_decimal(totals[0]["value"])
        except (NumberFormatError, KeyError, TypeError):
            continue
        delta = computed - reported
        results.append({
            "check_type": "vertical",
            "group_id": group_id,
            "ref_period": period,
            "unit": unit,
            "computed_sum": _decimal_text(computed),
            "reported_total": _decimal_text(reported),
            "delta": _decimal_text(delta),
            "passed": abs(delta) <= TOLERANCE,
        })
    return results


def _hash_payload(payload: Any) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class IngestionService:
    """SQLite-backed ingestion review and approval workflow."""

    def __init__(
        self,
        queue_path: Path | str | None = None,
        approved_path: Path | str | None = None,
        audit_path: Path | str | None = None,
        config: IngestionConfig | None = None,
        *,
        db_path: Path | str | None = None,
    ) -> None:
        legacy_root = Path(queue_path).parent.parent if queue_path is not None else DEFAULT_DB_PATH.parent
        self.queue_path = Path(queue_path) if queue_path is not None else legacy_root / "staging" / "ingestion_queue.json"
        self.approved_path = Path(approved_path) if approved_path is not None else legacy_root / "ingested" / "approved_records.json"
        self.audit_path = Path(audit_path) if audit_path is not None else legacy_root.parent / "audit_log.jsonl"
        resolved_db_path = Path(db_path) if db_path is not None else (
            legacy_root / "fiscal_store.db" if queue_path is not None else DEFAULT_DB_PATH
        )
        self.db_path = resolved_db_path
        self.store = FiscalStore(self.db_path)
        self.config = config or IngestionConfig()
        self.audit = AuditTrail(self.audit_path)
        self._db_lock = _file_lock(self.db_path)
        self._queue_lock = _file_lock(self.db_path)
        self._approved_lock = _file_lock(self.db_path)

    @staticmethod
    def _json_text(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)

    @staticmethod
    def _read_rows(connection: Any, batch_id: str) -> list[dict[str, Any]]:
        stored_rows = connection.execute(
            "SELECT row_id, metric_id, label_ar, ref_period, row_type, group_id, "
            "value_decimal, domestic_value_decimal, external_value_decimal, unit, footnote "
            "FROM ingestion_rows WHERE batch_id = ? ORDER BY id",
            (batch_id,),
        ).fetchall()
        rows: list[dict[str, Any]] = []
        for stored in stored_rows:
            row = dict(stored)
            row["value"] = row.pop("value_decimal")
            row["domestic_value"] = row.pop("domestic_value_decimal")
            row["external_value"] = row.pop("external_value_decimal")
            rows.append(row)
        return rows

    @classmethod
    def _read_batch(cls, connection: Any, batch_id: str) -> dict[str, Any] | None:
        stored = connection.execute(
            "SELECT * FROM ingestion_batches WHERE batch_id = ?", (batch_id,)
        ).fetchone()
        if stored is None:
            return None
        record = dict(stored)
        rows = cls._read_rows(connection, batch_id)
        return {
            "batch_id": record["batch_id"],
            "filename": record["filename"],
            "file_sha256": record["file_sha256"],
            "vintage_id": record["vintage_id"],
            "accounting_basis": record["accounting_basis"],
            "source_name": record["source_name"],
            "actor": record["actor"],
            "uploaded_at": record["created_at"],
            "status": record["status"],
            "rows": rows,
            "exceptions": json.loads(record["exceptions_json"]),
            "cross_footing": _cross_footing_results(rows),
            "last_verified_at": record["last_verified_at"] or record["created_at"],
            "verification_passed": True,
            "last_verified_by": record["last_verified_by"],
            "last_reason": record["last_reason"],
            "resolved_at": record["resolved_at"],
            "resolved_by": record["resolved_by"],
            "approved_by": record["approved_by"],
            "approved_at": record["approved_at"],
            "reason": record["reason"],
        }

    @classmethod
    def _write_batch(cls, connection: Any, batch: dict[str, Any]) -> None:
        data_hash = _hash_payload(batch["rows"])
        connection.execute(
            """INSERT INTO ingestion_batches (
                batch_id, status, vintage_id, accounting_basis, source_name, filename,
                file_sha256, actor, reason, exceptions_json, data_hash, created_at,
                updated_at, last_verified_at, approved_by, approved_at, last_verified_by,
                last_reason, resolved_by, resolved_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(batch_id) DO UPDATE SET
                status=excluded.status, vintage_id=excluded.vintage_id,
                accounting_basis=excluded.accounting_basis, source_name=excluded.source_name,
                filename=excluded.filename, file_sha256=excluded.file_sha256,
                actor=excluded.actor, reason=excluded.reason,
                exceptions_json=excluded.exceptions_json, data_hash=excluded.data_hash,
                updated_at=excluded.updated_at, last_verified_at=excluded.last_verified_at,
                approved_by=excluded.approved_by, approved_at=excluded.approved_at,
                last_verified_by=excluded.last_verified_by,
                last_reason=excluded.last_reason, resolved_by=excluded.resolved_by,
                resolved_at=excluded.resolved_at""",
            (
                batch["batch_id"], batch["status"], batch["vintage_id"],
                batch["accounting_basis"], batch["source_name"], batch["filename"],
                batch["file_sha256"], batch["actor"], batch.get("reason", ""),
                cls._json_text(batch.get("exceptions", [])), data_hash,
                batch["uploaded_at"], _utc_now(),
                batch.get("last_verified_at", batch["uploaded_at"]),
                batch.get("approved_by"), batch.get("approved_at"),
                batch.get("last_verified_by"), batch.get("last_reason"),
                batch.get("resolved_by"), batch.get("resolved_at"),
            ),
        )
        connection.execute("DELETE FROM ingestion_rows WHERE batch_id = ?", (batch["batch_id"],))
        connection.executemany(
            """INSERT INTO ingestion_rows (
                batch_id, row_id, metric_id, label_ar, ref_period, row_type, group_id,
                value_decimal, domestic_value_decimal, external_value_decimal, unit, footnote
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    batch["batch_id"], row["row_id"], row["metric_id"], row["label_ar"],
                    row["ref_period"], row["row_type"], row["group_id"],
                    str(row.get("value", "")), row.get("domestic_value"),
                    row.get("external_value"), row["unit"], row.get("footnote", ""),
                )
                for row in batch["rows"]
            ],
        )

    def _append_audit(self, batch: dict[str, Any], action: str, actor: str, reason: str | None, before_hash: str, after_hash: str) -> None:
        self.audit.append({
            "batch_id": batch["batch_id"],
            "file_sha256": batch["file_sha256"],
            "actor": actor,
            "action": action,
            "timestamp": _utc_now(),
            "reason": reason or "",
            "before_hash": before_hash,
            "after_hash": after_hash,
        })

    def upload(
        self,
        filename: str,
        content: bytes,
        *,
        vintage_id: str,
        accounting_basis: str,
        source_name: str,
        actor: str,
    ) -> dict[str, Any]:
        parsed = parse_tabular_file(filename, content, self.config)
        exceptions = run_cross_footing_checks(parsed["rows"], parsed["issues"])
        now = _utc_now()
        batch = {
            "batch_id": uuid.uuid4().hex,
            "filename": parsed["filename"],
            "file_sha256": parsed["file_sha256"],
            "vintage_id": vintage_id,
            "accounting_basis": accounting_basis,
            "source_name": source_name,
            "actor": actor,
            "uploaded_at": now,
            "status": "EXCEPTION_PENDING" if exceptions else "VERIFIED",
            "rows": parsed["rows"],
            "exceptions": exceptions,
            "cross_footing": _cross_footing_results(parsed["rows"]),
            "last_verified_at": now,
            "verification_passed": True,
        }
        with self._db_lock, self.store.transaction() as connection:
            self._write_batch(connection, batch)
        digest = _hash_payload(batch)
        self._append_audit(batch, "INGEST_UPLOAD", actor, None, _hash_payload({}), digest)
        return batch

    def list_batches(self) -> list[dict[str, Any]]:
        with self._db_lock, self.store.read_connection() as connection:
            batch_ids = [
                row["batch_id"]
                for row in connection.execute(
                    "SELECT batch_id FROM ingestion_batches ORDER BY created_at, batch_id"
                ).fetchall()
            ]
            return [
                batch
                for batch_id in batch_ids
                if (batch := self._read_batch(connection, batch_id)) is not None
            ]

    def get_batch(self, batch_id: str) -> dict[str, Any]:
        with self._db_lock, self.store.read_connection() as connection:
            batch = self._read_batch(connection, batch_id)
        if batch is None:
            raise IngestionError("BATCH_NOT_FOUND", "Ingestion batch was not found.", 404)
        return batch

    def resolve(
        self,
        batch_id: str,
        *,
        action: str,
        actor: str,
        reason: str | None = None,
        updated_rows: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if action not in {"approve", "reject", "edit_and_reverify"}:
            raise IngestionError("INVALID_ACTION", "action must be approve, reject, or edit_and_reverify.")

        audit_action: str
        with self._db_lock, self.store.transaction() as connection:
            batch = self._read_batch(connection, batch_id)
            if batch is None:
                raise IngestionError("BATCH_NOT_FOUND", "Ingestion batch was not found.", 404)
            if batch.get("status") in {"APPROVED", "REJECTED"}:
                raise IngestionError("FINAL_STATE", "APPROVED and REJECTED batches cannot be changed.", 409)
            before_hash = _hash_payload(batch)

            if action == "edit_and_reverify":
                if updated_rows is None:
                    raise IngestionError("UPDATED_ROWS_REQUIRED", "updated_rows is required for re-verification.")
                if len(updated_rows) > self.config.max_rows:
                    raise IngestionError("ROW_LIMIT", "Updated rows exceed the configured row limit.", 413)
                issues: list[dict[str, Any]] = []
                batch["rows"] = [
                    _normalize_row(row, index, issues)
                    for index, row in enumerate(updated_rows, start=1)
                ]
                batch["exceptions"] = run_cross_footing_checks(batch["rows"], issues)
                batch["cross_footing"] = _cross_footing_results(batch["rows"])
                batch["status"] = "EXCEPTION_PENDING" if batch["exceptions"] else "VERIFIED"
                batch["last_verified_at"] = _utc_now()
                batch["verification_passed"] = True
                batch["last_verified_by"] = actor
                batch["last_reason"] = reason or ""
                self._write_batch(connection, batch)
                audit_action = "INGEST_RESOLVE_EDIT"

            elif action == "reject":
                batch["status"] = "REJECTED"
                batch["resolved_at"] = _utc_now()
                batch["resolved_by"] = actor
                batch["reason"] = reason or ""
                self._write_batch(connection, batch)
                audit_action = "INGEST_REJECT"

            else:
                blocking = [
                    exception
                    for exception in batch.get("exceptions", [])
                    if exception.get("blocking", True)
                ]
                if (
                    not batch.get("verification_passed")
                    or blocking
                    or batch.get("status") not in {"VERIFIED", "EXCEPTION_PENDING"}
                ):
                    raise IngestionError(
                        "APPROVAL_BLOCKED",
                        "Approval requires a successful server validation with no blocking exceptions.",
                        400,
                    )
                footnote_review = any(
                    exception.get("code") == "FOOTNOTE_REVIEW"
                    for exception in batch.get("exceptions", [])
                )
                if footnote_review and not (reason and reason.strip()):
                    raise IngestionError(
                        "REASON_REQUIRED",
                        "A non-empty reason is required to override FOOTNOTE_REVIEW.",
                        400,
                    )
                if footnote_review:
                    self._append_audit(
                        batch, "INGEST_FOOTNOTE_OVERRIDE", actor, reason,
                        before_hash, before_hash,
                    )
                approved_at = _utc_now()
                batch["status"] = "APPROVED"
                batch["approved_by"] = actor
                batch["approved_at"] = approved_at
                batch["resolved_by"] = actor
                batch["resolved_at"] = approved_at
                batch["reason"] = reason or ""
                self._write_batch(connection, batch)
                connection.executemany(
                    """INSERT INTO approved_observations (
                        batch_id, row_id, metric_id, label_ar, ref_period, vintage_id,
                        status, accounting_basis, unit, row_type, group_id, value_decimal,
                        source_name, file_sha256, approved_by, approved_at,
                        domestic_value_decimal, external_value_decimal, footnote
                    ) VALUES (?, ?, ?, ?, ?, ?, 'APPROVED', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    [
                        (
                            batch["batch_id"], row["row_id"], row["metric_id"],
                            row["label_ar"], row["ref_period"], batch["vintage_id"],
                            batch["accounting_basis"], row["unit"], row["row_type"],
                            row["group_id"], str(row.get("value", "")),
                            batch["source_name"], batch["file_sha256"], actor,
                            approved_at, row.get("domestic_value"),
                            row.get("external_value"), row.get("footnote", ""),
                        )
                        for row in batch["rows"]
                    ],
                )
                audit_action = "INGEST_APPROVE"

        after_hash = _hash_payload(batch)
        self._append_audit(batch, audit_action, actor, reason, before_hash, after_hash)
        return batch

    def list_approved(self, vintage_id: str | None = None, ref_period: str | None = None) -> list[dict[str, Any]]:
        clauses = ["status = 'APPROVED'"]
        parameters: list[str] = []
        if vintage_id:
            clauses.append("vintage_id = ?")
            parameters.append(vintage_id)
        if ref_period:
            clauses.append("ref_period = ?")
            parameters.append(ref_period)
        with self._db_lock, self.store.read_connection() as connection:
            records = connection.execute(
                "SELECT * FROM approved_observations WHERE " + " AND ".join(clauses)
                + " ORDER BY approved_at, id",
                parameters,
            ).fetchall()
        result: list[dict[str, Any]] = []
        public_fields = (
            "row_id", "metric_id", "label_ar", "ref_period", "vintage_id", "status",
            "accounting_basis", "unit", "row_type", "group_id", "value",
            "domestic_value", "external_value", "footnote", "batch_id",
            "approved_by", "approved_at",
        )
        for stored in records:
            record = dict(stored)
            record["value"] = record.pop("value_decimal")
            record["domestic_value"] = record.pop("domestic_value_decimal")
            record["external_value"] = record.pop("external_value_decimal")
            result.append({field: record.get(field) for field in public_fields})
        return result
