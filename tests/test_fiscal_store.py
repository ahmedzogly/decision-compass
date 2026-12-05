from __future__ import annotations

import sqlite3
from pathlib import Path

from engine.approved_repository import ApprovedDataRepository
from engine.fiscal_store import FiscalStore


def test_store_creates_required_tables_and_configures_each_connection(tmp_path: Path) -> None:
    store = FiscalStore(tmp_path / "fiscal_store.db")
    with store.connect() as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {
            "ingestion_batches",
            "ingestion_rows",
            "approved_observations",
            "simulation_snapshots",
        } <= tables

        for table, columns in {
            "ingestion_rows": ("value_decimal", "domestic_value_decimal", "external_value_decimal"),
            "approved_observations": ("value_decimal", "domestic_value_decimal", "external_value_decimal"),
        }.items():
            table_columns = {
                row["name"]: row["type"].upper()
                for row in connection.execute(f"PRAGMA table_info({table})")
            }
            for column in columns:
                if column in table_columns:
                    assert table_columns[column] == "TEXT"


def test_repository_constructor_does_not_create_a_database(tmp_path: Path) -> None:
    db_path = tmp_path / "missing.db"
    ApprovedDataRepository(db_path)
    assert not db_path.exists()


def test_read_connection_is_query_only(tmp_path: Path) -> None:
    store = FiscalStore(tmp_path / "fiscal_store.db")
    with store.read_connection() as connection:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        try:
            connection.execute(
                "INSERT INTO simulation_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("r", "now", "h", "o", "i", "d", None, "{}", "{}", "{}", None),
            )
        except sqlite3.OperationalError as exc:
            assert "readonly" in str(exc).lower()
        else:
            raise AssertionError("Repository connections must not permit writes.")
