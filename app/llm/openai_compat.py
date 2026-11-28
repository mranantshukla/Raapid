"""Adapter for any OpenAI-compatible /chat/completions endpoint (OpenAI, Azure OpenAI proxies, vLLM, LiteLLM, etc.).

Configuration is by environment variable (LLM_BASE_URL, LLM_API_KEY, LLM_MODEL). No key is stored in code.
Retries apply only to rate limits (429) and server errors (5xx), with exponential backoff.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from app.llm.base import LLMError, LLMResponse, ToolCallRequest


class OpenAICompatibleClient:
    name = "openai_compatible"

    def __init__(
        self,
        base_url: str,
        api_key: str | None,
        model: str,
        timeout_s: float = 30.0,
        rate_limit_retries: int = 2,
        backoff_s: float = 1.0,
        transport: httpx.BaseTransport | None = None,
    ):
        self.model = model
        self._api_key = api_key
        self._retries = rate_limit_retries
        self._backoff_s = backoff_s
        self._client = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout_s, transport=transport)

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        body: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        elif json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

        started = time.perf_counter()
        response = self._post_with_retries(body, headers)
        try:
            payload = response.json()
            message = payload["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError("llm_error", f"Unexpected provider response shape: {exc}") from exc

        requests: list[ToolCallRequest] = []
        for tc in message.get("tool_calls") or []:
            fn = tc.get("function", {})
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args)
            except json.JSONDecodeError:
                args = {"_raw": raw_args}  # surfaced as an invalid-argument error by ToolRunner
            requests.append(ToolCallRequest(call_id=tc.get("id", ""), name=fn.get("name", ""), arguments=args))

        usage = payload.get("usage", {}) or {}
        return LLMResponse(
            content=message.get("content"),
            tool_calls=requests,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            prompt_tokens=int(usage.get("prompt_tokens", 0) or 0),
            completion_tokens=int(usage.get("completion_tokens", 0) or 0),
            model=payload.get("model", self.model),
        )

    def _post_with_retries(self, body: dict[str, Any], headers: dict[str, str]) -> httpx.Response:
        attempt = 0
        while True:
            try:
                response = self._client.post("/chat/completions", json=body, headers=headers)
            except httpx.TimeoutException as exc:
                raise LLMError("llm_timeout", f"Provider timed out: {exc}") from exc
            except httpx.HTTPError as exc:
                raise LLMError("llm_error", f"Transport error: {type(exc).__name__}") from exc

            if response.status_code == 429 or response.status_code >= 500:
                if attempt < self._retries:
                    time.sleep(self._backoff_s * (2**attempt))
                    attempt += 1
                    continue
                if response.status_code == 429:
                    raise LLMError("llm_rate_limited", "Provider rate limit persisted after retries")
                raise LLMError("llm_error", f"Provider server error HTTP {response.status_code}")
            if response.status_code >= 400:
                raise LLMError("llm_error", f"Provider rejected request with HTTP {response.status_code}")
            return response
