"""Mock-based tests for guarded LLM section edits and safe fallback behavior."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api import main as api_main
from engine import llm_client as llm_client_module
from engine.guardrail import verify_report_numbers
from engine.report_synthesizer import ReportSynthesizer


class MockLLMClient:
    provider = "sovereigneg"
    model = "mock-policy-model"

    def __init__(self, responses: list[str | BaseException]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def rewrite_section(
        self,
        section_title: str,
        current_text: str,
        action: str,
        user_note: str | None,
        allowed_numbers: list[float],
        context_summary: str,
        rejected_numbers: list[dict[str, Any]] | None = None,
    ) -> str:
        self.calls.append(
            {
                "section_title": section_title,
                "current_text": current_text,
                "action": action,
                "user_note": user_note,
                "allowed_numbers": allowed_numbers,
                "context_summary": context_summary,
                "rejected_numbers": rejected_numbers,
            }
        )
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


@pytest.mark.parametrize(
    ("provider", "environment", "expected_base_url", "expected_key", "expected_model"),
    [
        (
            "sovereigneg",
            {"OPENAI_API_KEY": "mock-key"},
            "https://backend.sovereigneg.com/v1",
            "mock-key",
            "default",
        ),
        (
            "ollama",
            {},
            "http://localhost:11434/v1",
            "ollama",
            "qwen2.5:7b",
        ),
        (
            "openrouter",
            {"OPENROUTER_API_KEY": "mock-router-key"},
            "https://openrouter.ai/api/v1",
            "mock-router-key",
            "qwen/qwen-2.5-72b-instruct",
        ),
    ],
)
def test_provider_defaults_and_openai_client_configuration(
    provider: str,
    environment: dict[str, str],
    expected_base_url: str,
    expected_key: str,
    expected_model: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    constructor_args: dict[str, Any] = {}

    class FakeOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            constructor_args.update(kwargs)

    monkeypatch.setattr(llm_client_module, "OpenAI", FakeOpenAI)
    client = llm_client_module.create_llm_client(
        environ={"LLM_PROVIDER": provider, **environment},
        allow_in_tests=True,
    )

    assert client is not None
    assert client.provider == provider
    assert client.model == expected_model
    assert constructor_args == {
        "base_url": expected_base_url,
        "api_key": expected_key,
        "timeout": 25.0,
    }


def test_provider_defaults_to_deterministic_without_api_keys() -> None:
    client = llm_client_module.create_llm_client(
        environ={},
        allow_in_tests=True,
    )
    assert client is None
    assert llm_client_module.get_llm_status(client)["status"] == "deterministic_only"


def _report(synthesizer: ReportSynthesizer) -> dict[str, Any]:
    return synthesizer.generate_report(track="oil_to_budget")


def test_llm_edit_passes_guardrail_and_records_llm_mode(tmp_path: Path) -> None:
    client = MockLLMClient([])
    synthesizer = ReportSynthesizer(
        audit_log_path=tmp_path / "llm-success.jsonl",
        llm_client=client,
    )
    report = _report(synthesizer)
    current = report["sections"]["executive_summary"]["content"]
    client.responses.append(current + "\nصياغة تحريرية محسنة.")

    result = synthesizer.edit_section(
        report_state=report,
        section_id="executive_summary",
        action="shorten",
    )

    assert result["generation_mode"] == "llm"
    assert result["llm_provider"] == "sovereigneg"
    assert result["llm_model"] == "mock-policy-model"
    assert result["guardrail_retries"] == 0
    assert result["updated_section"]["guardrail"]["passed"] is True
    assert result["updated_section"]["generation_mode"] == "llm"
    assert len(client.calls) == 1
    assert verify_report_numbers(
        result["updated_section"]["content"],
        allowed_numbers=report["allowed_numbers"],
    )["passed"] is True


def test_hallucinated_edit_retries_once_and_audits_rejected_numbers(tmp_path: Path) -> None:
    client = MockLLMClient([])
    synthesizer = ReportSynthesizer(
        audit_log_path=tmp_path / "llm-retry.jsonl",
        llm_client=client,
    )
    report = _report(synthesizer)
    current = report["sections"]["fiscal_implications"]["content"]
    client.responses.extend(
        [
            current + "\nرقم غير موثق 999.9.",
            current + "\nأُعيدت الصياغة بعد حذف الرقم المرفوض.",
        ]
    )

    result = synthesizer.edit_section(
        report_state=report,
        section_id="fiscal_implications",
        action="deepen",
    )

    assert result["generation_mode"] == "llm"
    assert result["guardrail_retries"] == 1
    assert result["updated_section"]["guardrail"]["passed"] is True
    assert len(client.calls) == 2
    assert any(
        entry["value"] == 999.9
        for entry in client.calls[1]["rejected_numbers"] or []
    )

    audit_rows = [
        json.loads(line)
        for line in synthesizer.audit_log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    retry_event = next(row for row in audit_rows if row["action"] == "llm_guardrail_retry")
    edit_event = next(row for row in audit_rows if row["action"] == "edit_section")
    assert retry_event["guardrail_retries"] == 1
    assert retry_event["rejected_numbers"][0]["value"] == 999.9
    assert edit_event["generation_mode"] == "llm"
    assert edit_event["guardrail_retries"] == 1


def test_connection_error_falls_back_through_fastapi_without_crashing(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    client = MockLLMClient([ConnectionError("simulated provider outage")])
    synthesizer = ReportSynthesizer(
        audit_log_path=tmp_path / "llm-offline.jsonl",
        llm_client=client,
    )
    report = _report(synthesizer)
    monkeypatch.setattr(api_main, "report_synthesizer", synthesizer)

    test_client = TestClient(api_main.app)
    status_response = test_client.get("/llm/status")
    assert status_response.status_code == 200
    assert status_response.json() == {
        "provider": "sovereigneg",
        "model": "mock-policy-model",
        "status": "active",
    }

    response = test_client.post(
        "/reports/edit-section",
        json={
            "report_state": report,
            "section_id": "executive_summary",
            "action": "shorten",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["generation_mode"] == "deterministic_fallback"
    assert body["llm_provider"] == "sovereigneg"
    assert body["llm_model"] == "mock-policy-model"
    assert body["guardrail_retries"] == 0
    assert body["fallback_reason"] == "ConnectionError"
    assert body["updated_section"]["guardrail"]["passed"] is True
    assert body["audit_entry"]["generation_mode"] == "deterministic_fallback"
    assert body["audit_entry"]["fallback_reason"] == "ConnectionError"
