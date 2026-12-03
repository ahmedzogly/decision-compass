"""Tamper-evident audit-chain tests, including documented limitations."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from engine.audit_trail import AuditTrail, ZERO_HASH


def _append_entries(trail: AuditTrail, count: int) -> list[dict[str, Any]]:
    return [
        trail.append(
            {
                "timestamp": f"2026-12-03T00:00:{index:02d}+00:00",
                "action": "test_action",
                "before_hash": f"before-{index}",
                "user_note": f"note-{index}",
            }
        )
        for index in range(count)
    ]


def _read_entries(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _write_entries(path: Path, entries: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in entries),
        encoding="utf-8",
    )


def test_five_entries_form_a_valid_hash_chain(tmp_path: Path) -> None:
    trail = AuditTrail(tmp_path / "audit_log.jsonl")
    entries = _append_entries(trail, 5)

    result = trail.verify_chain()

    assert result["valid"] is True
    assert result["entries_total"] == 5
    assert result["legacy_entries"] == 0
    assert result["chained_entries"] == 5
    assert entries[0]["prev_hash"] == ZERO_HASH
    for previous, current in zip(entries, entries[1:]):
        assert current["prev_hash"] == previous["entry_hash"]


def test_tampering_with_before_hash_is_detected(tmp_path: Path) -> None:
    path = tmp_path / "audit_log.jsonl"
    trail = AuditTrail(path)
    _append_entries(trail, 5)
    entries = _read_entries(path)
    entries[2]["before_hash"] = "tampered-before-hash"
    _write_entries(path, entries)

    result = trail.verify_chain()

    assert result["valid"] is False
    assert result["first_broken_index"] == 2


def test_tampering_with_nonessential_prompt_field_is_detected(tmp_path: Path) -> None:
    path = tmp_path / "audit_log.jsonl"
    trail = AuditTrail(path)
    _append_entries(trail, 3)
    entries = _read_entries(path)
    entries[1]["user_note"] = "tampered prompt"
    _write_entries(path, entries)

    result = trail.verify_chain()

    assert result["valid"] is False
    assert result["first_broken_index"] == 1


def test_deleting_a_middle_entry_is_detected(tmp_path: Path) -> None:
    path = tmp_path / "audit_log.jsonl"
    trail = AuditTrail(path)
    _append_entries(trail, 5)
    entries = _read_entries(path)
    del entries[2]
    _write_entries(path, entries)

    result = trail.verify_chain()

    assert result["valid"] is False
    assert result["first_broken_index"] == 2


def test_reordering_entries_is_detected(tmp_path: Path) -> None:
    path = tmp_path / "audit_log.jsonl"
    trail = AuditTrail(path)
    _append_entries(trail, 5)
    entries = _read_entries(path)
    entries[1], entries[2] = entries[2], entries[1]
    _write_entries(path, entries)

    result = trail.verify_chain()

    assert result["valid"] is False
    assert result["first_broken_index"] == 1


def test_legacy_prefix_is_accepted_before_new_chained_entries(tmp_path: Path) -> None:
    path = tmp_path / "audit_log.jsonl"
    path.write_text(
        '{"timestamp":"legacy-1","action":"old"}\n'
        '{"timestamp":"legacy-2","action":"old"}\n',
        encoding="utf-8",
    )
    trail = AuditTrail(path)
    trail.append({"action": "new", "user_note": "chained"})

    result = trail.verify_chain()

    assert result["valid"] is True
    assert result["entries_total"] == 3
    assert result["legacy_entries"] == 2
    assert result["chained_entries"] == 1


def test_twenty_concurrent_writes_remain_a_valid_chain(tmp_path: Path) -> None:
    trail = AuditTrail(tmp_path / "audit_log.jsonl")
    with ThreadPoolExecutor(max_workers=20) as executor:
        list(
            executor.map(
                lambda index: trail.append(
                    {"action": "concurrent", "thread_id": index}
                ),
                range(20),
            )
        )

    result = trail.verify_chain()

    assert result["valid"] is True
    assert result["entries_total"] == 20
    assert result["chained_entries"] == 20


def test_removing_the_tail_is_valid_but_changes_the_head(tmp_path: Path) -> None:
    path = tmp_path / "audit_log.jsonl"
    trail = AuditTrail(path)
    _append_entries(trail, 5)
    original_head = trail.verify_chain()["head_hash"]
    entries = _read_entries(path)
    entries.pop()
    _write_entries(path, entries)

    result = trail.verify_chain()

    assert result["valid"] is True
    assert result["chained_entries"] == 4
    assert result["head_hash"] != original_head
