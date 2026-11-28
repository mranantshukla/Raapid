from __future__ import annotations

from typing import Any

from app.config import Settings
from app.llm.base import LLMClient, LLMError, LLMResponse, ToolCallRequest
from app.llm.faults import FaultInjectingLLM
from app.llm.mock import MockLLM
from app.llm.openai_compat import OpenAICompatibleClient

__all__ = [
    "LLMClient",
    "LLMError",
    "LLMResponse",
    "ToolCallRequest",
    "build_llm",
]


def build_llm(settings: Settings, faults: dict[str, Any] | None = None) -> LLMClient:
    if settings.llm_provider == "mock":
        client: LLMClient = MockLLM()
    elif settings.llm_provider == "openai_compatible":
        if not settings.llm_api_key:
            raise LLMError("llm_error", "LLM_PROVIDER=openai_compatible requires LLM_API_KEY to be set")
        client = OpenAICompatibleClient(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            timeout_s=settings.llm_timeout_s,
            rate_limit_retries=settings.llm_rate_limit_retries,
        )
    else:
        raise ValueError(f"Unknown LLM_PROVIDER: {settings.llm_provider}")

    if faults and settings.allow_fault_injection:
        return FaultInjectingLLM(client, faults)  # type: ignore[return-value]
    return client
