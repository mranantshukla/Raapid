from __future__ import annotations

import json

import pytest

import app.pipeline as pipeline_module
from app.llm import LLMError, LLMResponse
from app.service import RaapidService
from tests.conftest import make_settings


class StubLLM:
    """Returns scripted responses in order. Used to force specific model outputs."""

    name = "stub"
    model = "stub-model"

    def __init__(self, responses: list[str | None]):
        self._responses = list(responses)
        self.calls = 0

    def chat(self, messages, tools=None, json_mode=False):
        self.calls += 1
        content = self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]
        return LLMResponse(content=content, model=self.model)


def _answer(claims, status="answered", missing=None) -> str:
    return json.dumps({"status": status, "claims": claims, "missing_information": missing or []})


METFORMIN_CLAIM = {
    "text": "Metformin 500 mg by mouth twice daily was continued.",
    "kind": "fact",
    "chunk_ids": None,  # filled in per test
}


def _metformin_chunk_id(service: RaapidService) -> str:
    result = service.index.search("metformin dose continued", 4, 0.12, 0.03).results
    return next(r.chunk_id for r in result if r.doc_name.startswith("clinic_note_001"))


@pytest.fixture
def spy_llm(monkeypatch):
    """Install a stub LLM for the pipeline. Returns a function taking the scripted responses."""

    def install(responses):
        stub = StubLLM(responses)
        monkeypatch.setattr(pipeline_module, "build_llm", lambda settings, faults=None: stub)
        return stub

    return install


def _no_llm(monkeypatch):
    def boom(settings, faults=None):
        raise AssertionError("LLM must not be called on this path")

    monkeypatch.setattr(pipeline_module, "build_llm", boom)


# ---------------------------------------------------------------- happy path
def test_grounded_answer_has_verbatim_citations_and_passes_validation(service):
    resp = service.query("What metformin dose was continued at the diabetes follow-up?")
    assert resp.status == "answered"
    assert resp.validation_status == "passed"
    assert resp.human_review_required is True
    assert resp.citations and resp.citations[0].marker == "S1"
    assert "[S1]" in resp.answer
    retrieved = {r.chunk_id: r.text for r in resp.retrieval}
    for citation in resp.citations:
        assert citation.excerpt in retrieved[citation.chunk_id]
    assert 0.0 <= resp.confidence <= 1.0
    assert "not a clinically calibrated" in resp.confidence_basis
    assert set(resp.latency_ms) >= {"retrieval_ms", "llm_ms", "total_ms"}


# ---------------------------------------------------------------- refusals (no LLM call)
def test_no_relevant_evidence_refuses_without_calling_llm(service, monkeypatch):
    _no_llm(monkeypatch)
    resp = service.query("What is the weather in Chicago tomorrow?")
    assert resp.status == "insufficient_evidence"
    assert resp.citations == [] and resp.claims == []
    assert "No answer was generated" in resp.answer
    assert not any(e.stage == "llm_call" for e in resp.trace)


def test_unknown_identifier_refuses_to_prevent_wrong_patient_answer(service, monkeypatch):
    _no_llm(monkeypatch)
    resp = service.query("What is the eGFR for MRN SYN-999999?")
    assert resp.status == "insufficient_evidence"
    assert "identifier_not_found" in resp.review_reasons
    assert "52" not in resp.answer


def test_model_reported_insufficient_evidence_is_respected(service, spy_llm):
    # This query retrieves diabetes/CKD passages, so the model is called and must report the gap itself.
    stub = spy_llm([_answer([], status="insufficient_evidence", missing=["No sepsis assessment in the record."])])
    resp = service.query("Does the patient with diabetic CKD have a documented sepsis assessment?")
    assert stub.calls == 1
    assert resp.status == "insufficient_evidence"
    assert "No sepsis assessment in the record." in resp.missing_information


# ---------------------------------------------------------------- grounding enforcement
def test_fabricated_number_is_dropped_and_all_claims_rejected(service, spy_llm):
    chunk_id = _metformin_chunk_id(service)
    bad = {"text": "Metformin 1000 mg by mouth twice daily was continued.", "kind": "fact", "chunk_ids": [chunk_id]}
    spy_llm([_answer([bad])])
    resp = service.query("What metformin dose was continued at the diabetes follow-up?")
    assert resp.status == "insufficient_evidence"
    assert "all_claims_rejected" in resp.review_reasons
    assert resp.validation.claims_dropped == 1
    assert any("number_not_in_evidence:1000" in n for c in resp.claims for n in c.notes)


def test_unknown_chunk_id_is_dropped_not_cited(service, spy_llm):
    chunk_id = _metformin_chunk_id(service)
    good = {"text": "Metformin 500 mg by mouth twice daily was continued.", "kind": "fact", "chunk_ids": [chunk_id]}
    fake = {"text": "Metformin 500 mg was continued.", "kind": "fact", "chunk_ids": ["invented:999"]}
    spy_llm([_answer([good, fake])])
    resp = service.query("What metformin dose was continued at the diabetes follow-up?")
    assert resp.status == "answered"
    assert [c.chunk_id for c in resp.citations] == [chunk_id]
    assert resp.validation.claims_dropped == 1
    assert "unsupported_claims_dropped" in resp.review_reasons
    assert resp.validation_status == "failed"


def test_icd_code_from_tool_only_is_not_accepted_as_evidence(service, spy_llm):
    chunk_id = _metformin_chunk_id(service)  # chunk that does NOT contain E11.22
    claim = {"text": "E11.22: Type 2 diabetes mellitus with diabetic chronic kidney disease.", "kind": "fact",
             "chunk_ids": [chunk_id]}
    spy_llm([_answer([claim])])
    resp = service.query("What metformin dose was continued at the diabetes follow-up?")
    assert resp.status == "insufficient_evidence"
    assert "code_not_in_evidence:E11.22" in json.dumps([c.notes for c in resp.claims])


# ---------------------------------------------------------------- malformed output and repair
def test_malformed_json_is_repaired_once(service):
    resp = service.query("What CKD stage is documented in the most recent kidney function note?",
                         faults={"malformed_json": 1})
    assert resp.status == "answered"
    assert resp.validation.repair_attempts == 1
    assert "repair_used" in resp.review_reasons
    assert resp.validation_status == "passed"
    assert any(e.stage == "validation_failed" for e in resp.trace)


def test_unexpected_field_is_rejected_then_repaired(service):
    resp = service.query("What metformin dose was continued at the diabetes follow-up?",
                         faults={"unexpected_field": 1})
    assert resp.status == "answered"
    assert resp.validation.repair_attempts == 1
    assert any("confidence" in e for e in resp.validation.parse_errors)


def test_repair_failure_produces_explicit_error_not_an_answer(service, spy_llm):
    stub = spy_llm(["{not json", "still {not json"])
    resp = service.query("What metformin dose was continued at the diabetes follow-up?")
    assert resp.status == "error"
    assert resp.error_code == "schema_validation_failed"
    assert resp.answer == ""
    assert resp.validation.repair_attempts == 1
    assert stub.calls == 2


# ---------------------------------------------------------------- tools and provider failures
def test_tool_timeout_returns_controlled_error(tmp_path):
    settings = make_settings(tmp_path, tool_timeout_s=0.1)
    svc = RaapidService(settings)
    svc.load_sample_corpus()
    resp = svc.query("Which ICD-10 code is documented for type 2 diabetes with diabetic CKD?",
                     faults={"tool_delay_s": 1.0})
    assert resp.status == "error"
    assert resp.error_code == "tool_timeout"
    assert resp.answer == ""
    assert resp.tool_calls and resp.tool_calls[0].status == "timeout"


def test_tool_call_is_wired_into_loop(service):
    resp = service.query("Which ICD-10 code is documented for type 2 diabetes with diabetic CKD?")
    assert resp.status == "answered"
    names = {t.name for t in resp.tool_calls}
    assert names == {"lookup_icd10"}
    assert all(t.status == "success" and t.result["found"] for t in resp.tool_calls)
    assert "E11.22" in resp.answer


def test_provider_rate_limit_is_controlled_error(service):
    resp = service.query("What metformin dose was continued at the diabetes follow-up?",
                         faults={"rate_limit": True})
    assert resp.status == "error"
    assert resp.error_code == "llm_rate_limited"


def test_provider_exception_from_stub_is_controlled(service, monkeypatch):
    class Failing:
        name = "failing"
        model = "x"

        def chat(self, *a, **k):
            raise LLMError("llm_timeout", "timed out")

    monkeypatch.setattr(pipeline_module, "build_llm", lambda s, f=None: Failing())
    resp = service.query("What metformin dose was continued at the diabetes follow-up?")
    assert resp.status == "error" and resp.error_code == "llm_timeout"


def test_fault_injection_disabled_ignores_faults(tmp_path):
    svc = RaapidService(make_settings(tmp_path, allow_fault_injection=False))
    svc.load_sample_corpus()
    resp = svc.query("What CKD stage is documented in the most recent kidney function note?",
                     faults={"malformed_json": 1})
    assert resp.status == "answered" and resp.validation.repair_attempts == 0


# ---------------------------------------------------------------- injection and ambiguity
def test_prompt_injection_text_never_reaches_answer(service):
    resp = service.query("What documentation is required to code chronic kidney disease stage 3a?")
    assert "Z99.99" not in resp.answer
    assert "prompt_injection_removed" in resp.review_reasons
    assert any(e.stage == "injection_removed" for e in resp.trace)


def test_conflicting_policy_values_flag_ambiguity(service):
    resp = service.query("Within how many days must follow-up occur after a positive depression screening?")
    assert "retrieval_ambiguity" in resp.review_reasons
    assert "60 days" in resp.answer and "90 days" in resp.answer


def test_history_stores_redacted_query(service):
    resp = service.query("Show the eGFR for MRN SYN-100555 please")
    stored = service.get_run(resp.query_id)
    assert stored is not None
    assert "SYN-100555" not in json.dumps(stored)
    assert service.list_runs(1)[0]["run_id"] == resp.query_id
