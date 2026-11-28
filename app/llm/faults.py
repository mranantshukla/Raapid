"""Fault injection for testing reliability paths. Enabled per request only when ALLOW_FAULT_INJECTION=true.

Supported faults (counts are the number of content-bearing responses to affect):
  malformed_json     : truncate the JSON payload (simulates a partial / broken response)
  unexpected_field   : add a field the schema does not allow (strict schema must reject it)
  rate_limit         : raise LLMError('llm_rate_limited') on the next call
Tool faults are handled by the pipeline: `tool_delay_s` makes the tool slower than its timeout.
"""

from __future__ import annotations

import json
from typing import Any

from app.llm.base import LLMError, LLMResponse


class FaultInjectingLLM:
    def __init__(self, inner, faults: dict[str, Any]):
        self._inner = inner
        self._faults = dict(faults)
        self.name = f"{inner.name}+faults"
        self.model = inner.model
        self.applied: list[str] = []

    def chat(self, messages, tools=None, json_mode: bool = False) -> LLMResponse:
        if self._faults.get("rate_limit"):
            self._faults["rate_limit"] = False
            self.applied.append("rate_limit")
            raise LLMError("llm_rate_limited", "Injected rate limit")

        response = self._inner.chat(messages, tools=tools, json_mode=json_mode)
        if response.tool_calls or response.content is None:
            return response

        if self._faults.get("malformed_json", 0) > 0:
            self._faults["malformed_json"] -= 1
            self.applied.append("malformed_json")
            response.content = response.content[: max(1, len(response.content) // 2)]
        elif self._faults.get("unexpected_field", 0) > 0:
            self._faults["unexpected_field"] -= 1
            self.applied.append("unexpected_field")
            payload = json.loads(response.content)
            payload["confidence"] = 0.99  # not part of the LLM-facing schema
            response.content = json.dumps(payload)
        return response
