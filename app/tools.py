"""Tool (function) layer. The mock ICD-10 lookup is the external tool used by the reasoning loop.

The lookup table is a small illustrative subset for demonstration only. It is not an authoritative code set.
A tool result confirms that a code exists in this table and carries a description. It is NOT clinical evidence:
the pipeline still requires each code in an answer to appear in a cited chunk.
"""

from __future__ import annotations

import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from typing import Any, Callable

from app.models import ToolCall

ICD10_MOCK_TABLE: dict[str, dict[str, Any]] = {
    "E11.9": {"description": "Type 2 diabetes mellitus without complications", "billable": True},
    "E11.22": {"description": "Type 2 diabetes mellitus with diabetic chronic kidney disease", "billable": True},
    "N18.30": {"description": "Chronic kidney disease, stage 3 unspecified", "billable": True},
    "N18.31": {"description": "Chronic kidney disease, stage 3a", "billable": True},
    "N18.32": {"description": "Chronic kidney disease, stage 3b", "billable": True},
    "I10": {"description": "Essential (primary) hypertension", "billable": True},
}

CODE_FORMAT = re.compile(r"^[A-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?$")
MOCK_SOURCE = "mock_icd10_subset_v0"
MOCK_NOTE = (
    "Mock lookup for demonstration. Confirms the code exists in a small illustrative table. "
    "It is not clinical evidence and does not show that a patient has the condition."
)

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "lookup_icd10",
            "description": "Look up an ICD-10-CM code in the mock code table. Returns whether the code exists and its description.",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "ICD-10-CM code, e.g. E11.22"},
                },
                "required": ["code"],
                "additionalProperties": False,
            },
        },
    }
]


def lookup_icd10(code: str) -> dict[str, Any]:
    normalised = code.strip().upper()
    entry = ICD10_MOCK_TABLE.get(normalised)
    return {
        "code": normalised,
        "found": entry is not None,
        "description": entry["description"] if entry else None,
        "billable": entry["billable"] if entry else None,
        "source": MOCK_SOURCE,
        "note": MOCK_NOTE,
    }


class ToolRunner:
    """Executes tool calls with a hard timeout and returns an auditable ToolCall record."""

    def __init__(self, timeout_s: float):
        self.timeout_s = timeout_s
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tool")
        self._registry: dict[str, Callable[..., dict[str, Any]]] = {"lookup_icd10": self._icd10}

    @staticmethod
    def _icd10(arguments: dict[str, Any]) -> dict[str, Any]:
        return lookup_icd10(arguments["code"])

    def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        call_id: str | None = None,
        simulated_delay_s: float = 0.0,
    ) -> ToolCall:
        """`simulated_delay_s` is fault injection only: it makes the tool slower than its timeout, so the
        timeout path can be exercised in tests and in the evaluation suite."""
        call_id = call_id or f"call_{uuid.uuid4().hex[:8]}"
        started = time.perf_counter()

        def _elapsed() -> float:
            return round((time.perf_counter() - started) * 1000, 2)

        if name not in self._registry:
            return ToolCall(call_id=call_id, name=name, arguments=arguments, status="error",
                            error=f"Unknown tool '{name}'", latency_ms=_elapsed())

        code = arguments.get("code") if isinstance(arguments, dict) else None
        if not isinstance(code, str) or not CODE_FORMAT.match(code.strip().upper()):
            return ToolCall(call_id=call_id, name=name, arguments=arguments, status="error",
                            error="Invalid arguments: 'code' must be an ICD-10-CM code such as E11.22",
                            latency_ms=_elapsed())

        def _run() -> dict[str, Any]:
            if simulated_delay_s:
                time.sleep(simulated_delay_s)
            return self._registry[name](arguments)

        future = self._pool.submit(_run)
        try:
            result = future.result(timeout=self.timeout_s)
        except FuturesTimeout:
            future.cancel()
            return ToolCall(call_id=call_id, name=name, arguments=arguments, status="timeout",
                            error=f"Tool '{name}' exceeded {self.timeout_s}s timeout", latency_ms=_elapsed())
        except Exception as exc:  # tool bugs must not crash the pipeline
            return ToolCall(call_id=call_id, name=name, arguments=arguments, status="error",
                            error=f"{type(exc).__name__}: {exc}", latency_ms=_elapsed())
        return ToolCall(call_id=call_id, name=name, arguments=arguments, status="success",
                        result=result, latency_ms=_elapsed())
