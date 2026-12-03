"""Tamper-evident JSONL audit trail with legacy-record support."""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from types import TracebackType
from typing import Any, Self

ZERO_HASH = "0" * 64
_PATH_LOCKS: dict[str, threading.Lock] = {}
_PATH_LOCKS_GUARD = threading.Lock()


class _ChainedAuditWriter:
    """Adapt legacy JSONL append calls to the chained audit trail."""

    def __init__(self, trail: AuditTrail) -> None:
        self.trail = trail
        self.buffer = ""

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if exc_type is None and self.buffer.strip():
            self._append_line(self.buffer)
        self.buffer = ""

    def write(self, text: str) -> int:
        self.buffer += text
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            if line.strip():
                self._append_line(line)
        return len(text)

    def _append_line(self, line: str) -> None:
        entry = json.loads(line)
        if not isinstance(entry, dict):
            raise TypeError("Audit records must be JSON objects")
        self.trail.append(entry)


class ChainedAuditLogPath:
    """Bridge legacy path-based JSONL appends into ``AuditTrail.append``.

    This adapter supports the existing FiscalEngine write contract without
    changing its calculation module. Appends are parsed and serialized by the
    tamper-evident chain; reads and filesystem setup still use the real path.
    """

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.trail = AuditTrail(self.path)

    @property
    def parent(self) -> Path:
        return self.path.parent

    def open(self, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if mode == "a":
            return _ChainedAuditWriter(self.trail)
        return self.path.open(mode, *args, **kwargs)


def _lock_for(path: Path) -> threading.Lock:
    key = str(path.resolve())
    with _PATH_LOCKS_GUARD:
        return _PATH_LOCKS.setdefault(key, threading.Lock())


def _canonical_entry_hash(entry: dict[str, Any]) -> str:
    """Hash all entry fields except ``entry_hash`` using canonical JSON.

    The serialization contract is JSON with ``sort_keys=True``,
    ``ensure_ascii=False``, ``separators=(",", ":")``, encoded as UTF-8.
    Changing any of these options changes every digest and breaks verification.
    """
    payload = {key: value for key, value in entry.items() if key != "entry_hash"}
    canonical_json = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


class AuditTrail:
    """Append and verify a thread-safe tamper-evident JSONL audit chain.

    Entries predating ``prev_hash`` and ``entry_hash`` are accepted as legacy
    and remain untouched; they form an unverified prefix before the first new
    chained entry. The chain detects edits, middle deletions, and reordered
    chained entries. It cannot detect removal of the last entries or replacement
    of the whole file with a recomputed chain, so callers should record the head
    hash out of band when a presentation begins.
    """

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._lock = _lock_for(self.path)

    def append(self, record: dict[str, Any]) -> dict[str, Any]:
        """Append one record with a previous hash and its canonical SHA-256 hash."""
        if "prev_hash" in record or "entry_hash" in record:
            raise ValueError("Audit chain fields are managed by AuditTrail")

        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            chain = self._verify_chain_unlocked()
            if not chain["valid"]:
                raise ValueError(
                    "Cannot append to an invalid audit chain: "
                    f"{chain['reason']} (index {chain['first_broken_index']})"
                )

            entry = dict(record)
            previous_hash = chain["head_hash"] if chain["chained_entries"] else ZERO_HASH
            entry["prev_hash"] = previous_hash
            entry["entry_hash"] = _canonical_entry_hash(entry)
            serialized = json.dumps(
                entry,
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            with self.path.open("a", encoding="utf-8", newline="\n") as audit_file:
                audit_file.write(serialized + "\n")
            return entry

    def verify_chain(self) -> dict[str, Any]:
        """Verify the legacy prefix and every chained JSONL record.

        ``first_broken_index`` is a zero-based index among non-empty records.
        An all-legacy or empty log is valid and has the all-zero head hash.
        """
        with self._lock:
            return self._verify_chain_unlocked()

    def _verify_chain_unlocked(self) -> dict[str, Any]:
        if not self.path.exists():
            lines: list[str] = []
        else:
            try:
                lines = [
                    line
                    for line in self.path.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
            except (OSError, UnicodeError) as exc:
                return self._result(
                    valid=False,
                    entries_total=0,
                    legacy_entries=0,
                    chained_entries=0,
                    head_hash=ZERO_HASH,
                    first_broken_index=0,
                    reason=f"Unable to read audit log: {exc}",
                )

        legacy_entries = 0
        chained_entries = 0
        head_hash = ZERO_HASH
        chain_started = False

        for index, line in enumerate(lines):
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as exc:
                return self._result(
                    valid=False,
                    entries_total=len(lines),
                    legacy_entries=legacy_entries,
                    chained_entries=chained_entries,
                    head_hash=head_hash,
                    first_broken_index=index,
                    reason=f"Invalid JSON record: {exc.msg}",
                )

            if not isinstance(entry, dict):
                return self._result(
                    valid=False,
                    entries_total=len(lines),
                    legacy_entries=legacy_entries,
                    chained_entries=chained_entries,
                    head_hash=head_hash,
                    first_broken_index=index,
                    reason="Audit record must be a JSON object",
                )

            has_prev_hash = "prev_hash" in entry
            has_entry_hash = "entry_hash" in entry
            if not has_prev_hash and not has_entry_hash:
                legacy_entries += 1
                if chain_started:
                    return self._result(
                        valid=False,
                        entries_total=len(lines),
                        legacy_entries=legacy_entries,
                        chained_entries=chained_entries,
                        head_hash=head_hash,
                        first_broken_index=index,
                        reason="Legacy record found after the chained section began",
                    )
                continue

            chained_entries += 1
            if not has_prev_hash or not has_entry_hash:
                return self._result(
                    valid=False,
                    entries_total=len(lines),
                    legacy_entries=legacy_entries,
                    chained_entries=chained_entries,
                    head_hash=head_hash,
                    first_broken_index=index,
                    reason="Chained record is missing a chain hash field",
                )

            expected_previous = head_hash if chain_started else ZERO_HASH
            if entry["prev_hash"] != expected_previous:
                return self._result(
                    valid=False,
                    entries_total=len(lines),
                    legacy_entries=legacy_entries,
                    chained_entries=chained_entries,
                    head_hash=head_hash,
                    first_broken_index=index,
                    reason="Previous hash does not match the preceding chained record",
                )

            computed_hash = _canonical_entry_hash(entry)
            if entry["entry_hash"] != computed_hash:
                return self._result(
                    valid=False,
                    entries_total=len(lines),
                    legacy_entries=legacy_entries,
                    chained_entries=chained_entries,
                    head_hash=head_hash,
                    first_broken_index=index,
                    reason="Entry hash does not match the record contents",
                )

            head_hash = entry["entry_hash"]
            chain_started = True

        return self._result(
            valid=True,
            entries_total=len(lines),
            legacy_entries=legacy_entries,
            chained_entries=chained_entries,
            head_hash=head_hash,
            first_broken_index=None,
            reason=None,
        )

    @staticmethod
    def _result(
        *,
        valid: bool,
        entries_total: int,
        legacy_entries: int,
        chained_entries: int,
        head_hash: str,
        first_broken_index: int | None,
        reason: str | None,
    ) -> dict[str, Any]:
        return {
            "valid": valid,
            "entries_total": entries_total,
            "legacy_entries": legacy_entries,
            "chained_entries": chained_entries,
            "head_hash": head_hash,
            "first_broken_index": first_broken_index,
            "reason": reason,
        }
