from __future__ import annotations

import json

import httpx
import pytest

from app.llm import LLMError
from app.llm.faults import FaultInjectingLLM
from app.llm.mock import MockLLM
from app.llm.openai_compat import OpenAICompatibleClient
from app.models import LLMAnswer
from app.pipeline import parse_llm_answer
from app.tools import ToolRunner, lookup_icd10


# ---------------------------------------------------------------- tools
def test_icd_lookup_found_and_normalised():
    result = lookup_icd10(" e11.22 ")
    assert result["found"] and result["code"] == "E11.22"
    assert "chronic kidney" in result["description"].lower()


def test_icd_lookup_unknown_code_is_a_result_not_an_error():
    result = lookup_icd10("Z99.99")
    assert result["found"] is False and result["description"] is None


def test_tool_runner_success_and_invalid_arguments():
    runner = ToolRunner(timeout_s=2.0)
    ok = runner.execute("lookup_icd10", {"code": "I10"}, "call_1")
    assert ok.status == "success" and ok.result["found"]
    bad = runner.execute("lookup_icd10", {"code": "not a code"}, "call_2")
    assert bad.status == "error" and "Invalid arguments" in bad.error
    unknown = runner.execute("delete_everything", {}, "call_3")
    assert unknown.status == "error" and "Unknown tool" in unknown.error


def test_tool_timeout_returns_controlled_status():
    runner = ToolRunner(timeout_s=0.1)
    call = runner.execute("lookup_icd10", {"code": "I10"}, "call_t", simulated_delay_s=1.0)
    assert call.status == "timeout"
    assert call.result is None and "timeout" in call.error


# ---------------------------------------------------------------- schema
def test_llm_answer_accepts_valid_payload():
    LLMAnswer.model_validate({"status": "answered", "claims": [
        {"text": "Dose is 500 mg.", "kind": "fact", "chunk_ids": ["c1"]}], "missing_information": []})


@pytest.mark.parametrize("payload", [
    {"status": "answered", "claims": [], "missing_information": []},  # answered needs claims
    {"status": "insufficient_evidence", "claims": [
        {"text": "x y z.", "kind": "fact", "chunk_ids": ["c1"]}], "missing_information": []},
    {"status": "answered", "claims": [{"text": "Dose is 500 mg.", "kind": "opinion", "chunk_ids": ["c1"]}]},
    {"status": "answered", "claims": [{"text": "Dose is 500 mg.", "kind": "fact", "chunk_ids": []}]},
    {"status": "answered", "claims": [{"text": "Dose is 500 mg.", "kind": "fact", "chunk_ids": ["c1"]}],
     "confidence": 0.99},  # unexpected field
])
def test_llm_answer_rejects_invalid_payloads(payload):
    with pytest.raises(Exception):
        LLMAnswer.model_validate(payload)


def test_parse_handles_fences_and_reports_malformed_json():
    good = '```json\n{"status": "insufficient_evidence", "claims": [], "missing_information": ["x"]}\n```'
    assert parse_llm_answer(good).status == "insufficient_evidence"
    with pytest.raises(ValueError, match="Malformed JSON"):
        parse_llm_answer('{"status": "answered", "claims": [')
    with pytest.raises(ValueError, match="Empty"):
        parse_llm_answer("   ")


# ---------------------------------------------------------------- OpenAI-compatible adapter (no network)
def _client(handler, retries=2):
    return OpenAICompatibleClient(
        base_url="https://llm.example.test/v1", api_key="test-key", model="m", timeout_s=5,
        rate_limit_retries=retries, backoff_s=0.0, transport=httpx.MockTransport(handler),
    )


def test_adapter_parses_content_usage_and_sends_bearer_token():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "model": "m", "choices": [{"message": {"role": "assistant", "content": "{}"}}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7},
        })

    resp = _client(handler).chat([{"role": "user", "content": "hi"}], json_mode=True)
    assert resp.content == "{}" and resp.prompt_tokens == 11 and resp.completion_tokens == 7
    assert seen["auth"] == "Bearer test-key"
    assert seen["body"]["response_format"] == {"type": "json_object"}


def test_adapter_parses_tool_calls():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_9", "type": "function", "function": {"name": "lookup_icd10", "arguments": '{"code": "I10"}'}}
        ]}}]})

    resp = _client(handler).chat([{"role": "user", "content": "x"}], tools=[{"type": "function"}])
    assert resp.tool_calls[0].name == "lookup_icd10" and resp.tool_calls[0].arguments == {"code": "I10"}


def test_adapter_retries_rate_limit_then_succeeds():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, json={"error": "slow down"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    assert _client(handler).chat([{"role": "user", "content": "x"}]).content == "ok"
    assert calls["n"] == 2


def test_adapter_persistent_rate_limit_is_a_controlled_error():
    with pytest.raises(LLMError) as info:
        _client(lambda r: httpx.Response(429), retries=1).chat([{"role": "user", "content": "x"}])
    assert info.value.code == "llm_rate_limited"


def test_adapter_timeout_and_server_error_are_mapped():
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(LLMError) as info:
        _client(timeout).chat([{"role": "user", "content": "x"}])
    assert info.value.code == "llm_timeout"

    with pytest.raises(LLMError) as info:
        _client(lambda r: httpx.Response(500), retries=0).chat([{"role": "user", "content": "x"}])
    assert info.value.code == "llm_error"


# ---------------------------------------------------------------- fault injection and mock
def test_fault_injection_truncates_once():
    msgs = [{"role": "user", "content": '<question>What metformin dose was continued?</question>\n<evidence>\n<chunk id="c1" doc="d" page="">\nMetformin 500 mg was continued. Dose unchanged.\n</chunk>\n</evidence>'}]
    llm = FaultInjectingLLM(MockLLM(), {"malformed_json": 1})
    broken = llm.chat(msgs, json_mode=True).content
    with pytest.raises(ValueError):
        parse_llm_answer(broken)
    assert parse_llm_answer(llm.chat(msgs, json_mode=True).content).status == "answered"


def test_fault_injection_rate_limit_raises_once():
    llm = FaultInjectingLLM(MockLLM(), {"rate_limit": True})
    with pytest.raises(LLMError):
        llm.chat([{"role": "user", "content": "x"}])
    assert llm.chat([{"role": "user", "content": "<question>x</question>"}]).content is not None
