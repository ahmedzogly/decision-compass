"""Local SQLite persistence for ingestion, approved data, and snapshots."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "fiscal_store.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ingestion_batches (
    batch_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    vintage_id TEXT NOT NULL,
    accounting_basis TEXT NOT NULL,
    source_name TEXT NOT NULL,
    filename TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    exceptions_json TEXT NOT NULL DEFAULT '[]',
    data_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_verified_at TEXT,
    approved_by TEXT,
    approved_at TEXT,
    last_verified_by TEXT,
    last_reason TEXT,
    resolved_by TEXT,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS ingestion_rows (
    id INTEGER PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES ingestion_batches(batch_id) ON DELETE CASCADE,
    row_id TEXT NOT NULL,
    metric_id TEXT NOT NULL,
    label_ar TEXT NOT NULL,
    ref_period TEXT NOT NULL,
    row_type TEXT NOT NULL,
    group_id TEXT NOT NULL,
    value_decimal TEXT NOT NULL,
    domestic_value_decimal TEXT,
    external_value_decimal TEXT,
    unit TEXT NOT NULL,
    footnote TEXT NOT NULL DEFAULT '',
    UNIQUE (batch_id, row_id)
);

CREATE TABLE IF NOT EXISTS approved_observations (
    id INTEGER PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES ingestion_batches(batch_id),
    row_id TEXT NOT NULL,
    metric_id TEXT NOT NULL,
    label_ar TEXT NOT NULL,
    ref_period TEXT NOT NULL,
    vintage_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status = 'APPROVED'),
    accounting_basis TEXT NOT NULL,
    unit TEXT NOT NULL,
    row_type TEXT NOT NULL,
    group_id TEXT NOT NULL,
    value_decimal TEXT NOT NULL,
    source_name TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    approved_by TEXT NOT NULL,
    approved_at TEXT NOT NULL,
    domestic_value_decimal TEXT,
    external_value_decimal TEXT,
    footnote TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS simulation_snapshots (
    run_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    inputs_hash TEXT NOT NULL,
    oil_inputs_hash TEXT NOT NULL,
    interest_inputs_hash TEXT NOT NULL,
    data_inputs_hash TEXT NOT NULL,
    approved_vintage_id TEXT,
    inputs_json TEXT NOT NULL,
    outputs_json TEXT NOT NULL,
    source_versions_json TEXT NOT NULL,
    actor TEXT
);

CREATE INDEX IF NOT EXISTS idx_ingestion_rows_batch
    ON ingestion_rows(batch_id, id);
CREATE INDEX IF NOT EXISTS idx_approved_identity
    ON approved_observations(
        metric_id, ref_period, vintage_id, accounting_basis, unit, approved_at, id
    );
CREATE INDEX IF NOT EXISTS idx_snapshots_inputs_hash
    ON simulation_snapshots(inputs_hash);
"""


class FiscalStore:
    """Own the one local SQLite database and configure every connection."""

    def __init__(
        self,
        db_path: Path | str = DEFAULT_DB_PATH,
        *,
        initialize: bool = True,
    ) -> None:
        self.db_path = Path(db_path)
        if initialize:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self.initialize()

    def connect(self, *, read_only: bool = False) -> sqlite3.Connection:
        """Open a connection with the required SQLite settings enabled."""
        if read_only:
            connection = sqlite3.connect(
                self.db_path.as_uri() + "?mode=ro",
                uri=True,
                timeout=5.0,
            )
        else:
            connection = sqlite3.connect(self.db_path, timeout=5.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL;")
        connection.execute("PRAGMA foreign_keys=ON;")
        connection.execute("PRAGMA busy_timeout=5000;")
        if read_only:
            connection.execute("PRAGMA query_only=ON;")
        return connection

    @contextmanager
    def transaction(self, *, immediate: bool = True) -> Iterator[sqlite3.Connection]:
        """Yield a configured connection and commit or roll back atomically."""
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE;" if immediate else "BEGIN;")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @contextmanager
    def read_connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a query-only connection for repository reads."""
        connection = self.connect(read_only=True)
        try:
            yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        """Create the four application tables without altering fiscal inputs."""
        connection = self.connect()
        try:
            connection.executescript(_SCHEMA)
            batch_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(ingestion_batches)")
            }
            if "last_verified_at" not in batch_columns:
                connection.execute(
                    "ALTER TABLE ingestion_batches ADD COLUMN last_verified_at TEXT"
                )
                connection.execute(
                    "UPDATE ingestion_batches SET last_verified_at = updated_at "
                    "WHERE last_verified_at IS NULL"
                )
            connection.commit()
        finally:
            connection.close()
