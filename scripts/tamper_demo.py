"""Demonstrate audit-chain tamper detection using a temporary copy only."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from engine.audit_trail import AuditTrail
from engine.fiscal_engine import DEFAULT_AUDIT_LOG_PATH


def _read_entries(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _write_entries(path: Path, entries: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(
            json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
            for entry in entries
        ),
        encoding="utf-8",
    )


def main() -> None:
    source_path = DEFAULT_AUDIT_LOG_PATH
    if not source_path.exists():
        raise FileNotFoundError(f"Audit log does not exist: {source_path}")
    original_digest = hashlib.sha256(source_path.read_bytes()).hexdigest()

    with tempfile.TemporaryDirectory(prefix="decision-compass-tamper-demo-") as temp_dir:
        copied_path = Path(temp_dir) / "audit_log.jsonl"
        shutil.copy2(source_path, copied_path)
        trail = AuditTrail(copied_path)
        baseline = trail.verify_chain()
        if not baseline["valid"]:
            raise RuntimeError(f"Copied audit chain is already invalid: {baseline}")

        if baseline["chained_entries"] == 0:
            raise RuntimeError("The source log has no chained entry to tamper with")

        entries = _read_entries(copied_path)
        target_index = baseline["entries_total"] - 1
        entries[target_index]["action"] = "tampered audit action"
        _write_entries(copied_path, entries)
        after_tampering = trail.verify_chain()

        if after_tampering["valid"] or after_tampering["first_broken_index"] != target_index:
            raise AssertionError(f"Tampering was not detected as expected: {after_tampering}")

    original_unchanged = hashlib.sha256(source_path.read_bytes()).hexdigest() == original_digest
    if not original_unchanged:
        raise AssertionError("The original audit log changed during the demo")

    print(
        json.dumps(
            {
                "baseline": baseline,
                "after_tampering": after_tampering,
                "original_unchanged": original_unchanged,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
