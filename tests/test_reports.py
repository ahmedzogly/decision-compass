"""Automated tests for Phase 3A: 7-block Report Synthesizer, Partial Editor, and Guardrail."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.main import app
from engine.report_synthesizer import SECTION_ORDER, ReportSynthesizer, read_audit_logs


@pytest.fixture
def isolated_synthesizer(tmp_path: Path) -> ReportSynthesizer:
    audit_file = tmp_path / "audit_log.jsonl"
    return ReportSynthesizer(audit_log_path=audit_file)


@pytest.mark.parametrize("track", ["oil_to_budget", "rates_to_debt_service", "both"])
def test_generate_full_7_block_report_passes_guardrail(
    isolated_synthesizer: ReportSynthesizer,
    track: str,
) -> None:
    """Generates all 7 official blocks with provenance tags and zero hallucinations."""
    report = isolated_synthesizer.generate_report(track=track)

    assert report["section_order"] == SECTION_ORDER
    assert len(report["sections"]) == 7
    assert report["overall_guardrail_passed"] is True

    all_text = []
    for sec_id in SECTION_ORDER:
        blk = report["sections"][sec_id]
        assert blk["section_id"] == sec_id
        assert blk["hallucination_flag"] is False
        assert blk["blocked"] is False
        assert blk["guardrail"]["passed"] is True
        assert blk["guardrail"]["ungrounded_numbers"] == []
        assert len(blk["content"]) > 40
        all_text.append(blk["content"])

    joined = "\n".join(all_text)
    assert "[مستخرج من مصدر رسمي]" in joined
    assert "[محسوب برمجياً - Python]" in joined
    assert "[افتراض قابل للتعديل]" in joined


def test_edit_section_modifies_only_target_and_logs_audit(
    isolated_synthesizer: ReportSynthesizer,
) -> None:
    """edit_section updates only the requested block, leaves the other 6 intact, and logs hashes."""
    original = isolated_synthesizer.generate_report(track="both")
    before_snapshots = {
        sec_id: original["sections"][sec_id]["content"] for sec_id in SECTION_ORDER
    }

    res = isolated_synthesizer.edit_section(
        report_state=original,
        section_id="recommendations",
        action="custom_note",
        user_note="إعطاء أولوية للتنسيق الشهري مع لجنة تسعير المواد البترولية.",
    )

    updated_block = res["updated_section"]
    assert updated_block["section_id"] == "recommendations"
    assert updated_block["hallucination_flag"] is False
    assert updated_block["blocked"] is False
    assert "لجنة تسعير المواد البترولية" in updated_block["content"]
    assert updated_block["content"] != before_snapshots["recommendations"]

    new_state = res["report_state"]
    for sec_id in SECTION_ORDER:
        if sec_id == "recommendations":
            continue
        assert new_state["sections"][sec_id]["content"] == before_snapshots[sec_id]

    audit_entry = res["audit_entry"]
    assert audit_entry["action"] == "edit_section"
    assert audit_entry["section_id"] == "recommendations"
    assert audit_entry["edit_action"] == "custom_note"
    assert audit_entry["before_hash"] != audit_entry["after_hash"]
    assert "timestamp" in audit_entry

    logs = read_audit_logs(isolated_synthesizer.audit_log_path, limit=20)
    assert any(
        entry.get("action") == "edit_section" and entry.get("section_id") == "recommendations"
        for entry in logs
    )


def test_edit_section_shorten_and_deepen(isolated_synthesizer: ReportSynthesizer) -> None:
    """Both 'shorten' and 'deepen' actions pass Guardrail and preserve other sections."""
    report = isolated_synthesizer.generate_report(track="oil_to_budget")

    short_res = isolated_synthesizer.edit_section(
        report_state=report,
        section_id="executive_summary",
        action="shorten",
    )
    assert short_res["updated_section"]["hallucination_flag"] is False
    assert len(short_res["updated_section"]["content"]) < len(
        report["sections"]["executive_summary"]["content"]
    )

    deep_res = isolated_synthesizer.edit_section(
        report_state=report,
        section_id="recent_developments",
        action="deepen",
    )
    assert deep_res["updated_section"]["hallucination_flag"] is False
    assert len(deep_res["updated_section"]["content"]) > len(
        report["sections"]["recent_developments"]["content"]
    )


def test_hallucinated_number_in_edited_section_triggers_flag_and_blocks(
    isolated_synthesizer: ReportSynthesizer,
) -> None:
    """Injecting an ungrounded number triggers hallucination_flag=True, blocks block, and logs alert."""
    report = isolated_synthesizer.generate_report(track="oil_to_budget")

    bad_edit = isolated_synthesizer.edit_section(
        report_state=report,
        section_id="fiscal_implications",
        action="custom_note",
        user_note="سيقفز العجز الإضافي إلى 987.6 مليار جنيه وفق تقدير غير موثق.",
    )

    blk = bad_edit["updated_section"]
    assert blk["hallucination_flag"] is True
    assert blk["blocked"] is True
    assert bad_edit["guardrail"]["passed"] is False
    assert any(
        abs(item["value"] - 987.6) < 1e-4 for item in bad_edit["guardrail"]["ungrounded_numbers"]
    )
    assert "تم حجب القسم" in blk["content"]
    assert bad_edit["report_state"]["overall_guardrail_passed"] is False

    raw_lines = isolated_synthesizer.audit_log_path.read_text(encoding="utf-8").splitlines()
    parsed = [json.loads(ln) for ln in raw_lines if ln.strip()]
    assert any(e.get("action") == "guardrail_block_alert" for e in parsed)


def test_llm_client_hook_guarded_against_hallucinations(tmp_path: Path) -> None:
    """Custom llm_client interface works and is strictly checked by verify_report_numbers."""

    def fake_hallucinating_llm(section_id: str, payload: dict[str, Any]) -> str:
        if section_id == "executive_summary":
            return "ملخص تجريبي يدّعي أن العجز يبلغ 654.3 مليار جنيه."
        return "فقرة خالية من الأرقام."

    synth = ReportSynthesizer(
        audit_log_path=tmp_path / "llm_audit.jsonl",
        llm_client=fake_hallucinating_llm,
    )
    rep = synth.generate_report(track="oil_to_budget")
    assert rep["mode"] == "llm_assisted"
    assert rep["sections"]["executive_summary"]["hallucination_flag"] is True
    assert rep["sections"]["executive_summary"]["blocked"] is True
    assert rep["sections"]["recommendations"]["hallucination_flag"] is False
    assert rep["overall_guardrail_passed"] is False


def test_phase3a_fastapi_endpoints() -> None:
    """POST /reports/generate, POST /reports/edit-section, and GET /audit/logs work end-to-end."""
    client = TestClient(app)

    gen_resp = client.post("/reports/generate", json={"track": "both"})
    assert gen_resp.status_code == 200
    report_data = gen_resp.json()
    assert len(report_data["sections"]) == 7
    assert report_data["overall_guardrail_passed"] is True

    edit_resp = client.post(
        "/reports/edit-section",
        json={
            "report_state": report_data,
            "section_id": "executive_summary",
            "action": "shorten",
        },
    )
    assert edit_resp.status_code == 200
    edit_body = edit_resp.json()
    assert edit_body["section_id"] == "executive_summary"
    assert edit_body["updated_section"]["hallucination_flag"] is False
    assert "الفائدة العالمية" in edit_body["updated_section"]["content"]
    assert len(edit_body["updated_section"]["content"]) < len(
        report_data["sections"]["executive_summary"]["content"]
    )
    assert "before_hash" in edit_body["audit_entry"]

    audit_resp = client.get("/audit/logs", params={"limit": 20})
    assert audit_resp.status_code == 200
    audit_body = audit_resp.json()
    assert audit_body["count"] >= 1
    assert len(audit_body["logs"]) <= 20
    assert audit_body["chain_valid"] is True
    assert len(audit_body["head_hash"]) == 64
    assert audit_body["chained_entries"] >= 1
