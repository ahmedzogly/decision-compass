"""OpenAI-compatible provider client for guarded policy-section rewrites."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from typing import Any

from dotenv import load_dotenv

try:
    from openai import OpenAI
except ImportError:  # Keep deterministic mode usable before optional dependencies are installed.
    OpenAI = None  # type: ignore[assignment,misc]


SYSTEM_PROMPT = """أنت محرر سياسات مالية بوزارة المالية المصرية.
مهمتك تحرير فقرة قائمة فقط وفق الإجراء المطلوب، مع الحفاظ على معناها ومعلوماتها الموثقة.
ممنوع منعاً باتاً إجراء أي عملية حسابية أو اشتقاق أو تقريب أو إعادة تنسيق للأرقام.
ممنوع اختلاق أو إضافة أي رقم غير موجود في قائمة allowed_numbers أو النص الأصلي.
استخدم الأرقام كما وردت دون تغيير، ولا تضف أرقاماً لشرح أو ترقيم إجابتك.
حافظ على وسوم المصدر كما هي حرفياً: [مستخرج من مصدر رسمي]، [محسوب برمجياً - Python]، [افتراض قابل للتعديل].
حافظ على أرقام الصفحات والاستشهادات كما هي في النص الأصلي؛ لا تحذفها ولا تغيّرها.
إذا تضمن الطلب rejected_numbers، احذف تلك الأرقام من الصياغة ولا تستبدلها بأرقام جديدة.
أعد نص الفقرة المحررة فقط دون مقدمة أو ملاحظات خارج الفقرة."""


@dataclass(frozen=True)
class ProviderSettings:
    provider: str
    base_url: str
    api_key: str
    model: str


class OpenAICompatibleLLMClient:
    """Small synchronous wrapper for SovereignEG, Ollama, and OpenRouter."""

    def __init__(self, settings: ProviderSettings) -> None:
        if OpenAI is None:
            raise RuntimeError(
                "The 'openai' package is required for LLM providers; install requirements.txt."
            )
        self.provider = settings.provider
        self.model = settings.model
        self.base_url = settings.base_url
        self._client: Any = OpenAI(
            base_url=settings.base_url,
            api_key=settings.api_key,
            timeout=25.0,
        )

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
        """Rewrite one section while applying a strict deterministic-number policy."""
        user_payload = {
            "section_title": section_title,
            "action": action,
            "current_text": current_text,
            "user_note": user_note,
            "allowed_numbers": allowed_numbers,
            "context_summary": context_summary,
            "rejected_numbers": rejected_numbers or [],
        }
        response = self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(user_payload, ensure_ascii=False),
                },
            ],
            temperature=0.2,
            timeout=25.0,
        )
        content = response.choices[0].message.content
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("The LLM returned an empty section rewrite.")
        return content.strip()


def _provider_settings(environ: dict[str, str]) -> ProviderSettings | None:
    selected = environ.get("LLM_PROVIDER", "").strip().lower()
    if not selected:
        if environ.get("OPENAI_API_KEY", "").strip():
            selected = "sovereigneg"
        elif environ.get("OPENROUTER_API_KEY", "").strip():
            selected = "openrouter"
        else:
            selected = "deterministic"

    if selected == "deterministic":
        return None
    if selected == "sovereigneg":
        api_key = environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            return None
        return ProviderSettings(
            provider=selected,
            base_url=environ.get(
                "SOVEREIGNEG_BASE_URL", "https://backend.sovereigneg.com/v1"
            ),
            api_key=api_key,
            model=environ.get("LLM_MODEL", "default"),
        )
    if selected == "ollama":
        return ProviderSettings(
            provider=selected,
            base_url=environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
            api_key="ollama",
            model=environ.get("LLM_MODEL", "qwen2.5:7b"),
        )
    if selected == "openrouter":
        api_key = environ.get("OPENROUTER_API_KEY", "").strip()
        if not api_key:
            return None
        return ProviderSettings(
            provider=selected,
            base_url="https://openrouter.ai/api/v1",
            api_key=api_key,
            model=environ.get("LLM_MODEL", "qwen/qwen-2.5-72b-instruct"),
        )
    raise ValueError(
        "Unsupported LLM_PROVIDER. Choose sovereigneg, ollama, openrouter, or deterministic."
    )


def create_llm_client(
    *, environ: dict[str, str] | None = None, allow_in_tests: bool = False
) -> OpenAICompatibleLLMClient | None:
    """Create the configured provider client, or return None for deterministic mode."""
    load_dotenv()
    env = dict(os.environ if environ is None else environ)
    if not allow_in_tests and (
        "pytest" in sys.modules
        or env.get("DECISION_COMPASS_TESTING", "").strip().lower() in {"1", "true", "yes"}
    ):
        return None

    settings = _provider_settings(env)
    if settings is None or OpenAI is None:
        return None
    return OpenAICompatibleLLMClient(settings)


def get_llm_status(client: Any | None) -> dict[str, Any]:
    """Return safe runtime status metadata without exposing credentials."""
    if client is None:
        return {
            "provider": "deterministic",
            "model": None,
            "status": "deterministic_only",
        }
    return {
        "provider": str(getattr(client, "provider", "custom")),
        "model": getattr(client, "model", None),
        "status": "active",
    }


def rewrite_section(
    section_title: str,
    current_text: str,
    action: str,
    user_note: str | None,
    allowed_numbers: list[float],
    context_summary: str,
    *,
    llm_client: OpenAICompatibleLLMClient | None = None,
    rejected_numbers: list[dict[str, Any]] | None = None,
) -> str:
    """Convenience function for a single guarded rewrite using the configured client."""
    client = llm_client or create_llm_client()
    if client is None:
        raise RuntimeError("No LLM provider is configured; deterministic mode is active.")
    return client.rewrite_section(
        section_title=section_title,
        current_text=current_text,
        action=action,
        user_note=user_note,
        allowed_numbers=allowed_numbers,
        context_summary=context_summary,
        rejected_numbers=rejected_numbers,
    )
