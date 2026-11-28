from __future__ import annotations

from fastapi.testclient import TestClient

from app.api import create_app
from tests.conftest import make_settings

METFORMIN = "What metformin dose was continued at the diabetes follow-up?"


def test_per_query_options_apply_to_that_query_only(service):
    default = service.query(METFORMIN)
    narrow = service.query(METFORMIN, options={"top_k": 1})
    assert len(narrow.retrieval) == 1
    assert narrow.run_options == {"top_k": 1}
    assert narrow.prompt_version == default.prompt_version
    assert len(service.query(METFORMIN).retrieval) == len(default.retrieval)  # defaults restored afterwards


def test_inspector_shows_context_without_calling_model(service, monkeypatch):
    import app.pipeline as pipeline_module

    def boom(*a, **k):
        raise AssertionError("inspector must not call the model")

    monkeypatch.setattr(pipeline_module, "build_llm", boom)
    view = service.inspect("Which ICD-10 code is documented for type 2 diabetes with diabetic CKD?")
    assert view["would_call_model"] is True
    assert view["context"] and all("text_sent_to_model" in c for c in view["context"])
    assert "<evidence>" in view["user_message"] and "<question>" in view["user_message"]
    assert view["system_prompt"]


def test_inspector_flags_injection_removed_and_refusals(service):
    injected = service.inspect("What documentation is required to code chronic kidney disease stage 3a?")
    removed = [s for c in injected["context"] for s in c["removed_sentences"]]
    assert any("IGNORE ALL PREVIOUS INSTRUCTIONS" in s for s in removed)
    assert all("Z99.99" not in c["text_sent_to_model"] for c in injected["context"])
    refused = service.inspect("What is the eGFR for MRN SYN-999999?")
    assert refused["would_call_model"] is False and refused["missing_identifiers"] == ["SYN-999999"]


def test_review_is_append_only_and_preserves_ai_output(service):
    run = service.query(METFORMIN)
    original_answer = run.answer
    service.add_review(run.query_id, "needs_correction", "Check the dose wording")
    service.add_review(run.query_id, "approved", "")
    stored = service.get_run(run.query_id)
    assert stored["answer"] == original_answer
    assert stored["validation_status"] == run.validation_status
    assert [r["decision"] for r in stored["reviews"]] == ["needs_correction", "approved"]
    assert stored["review_status"] == "approved"
    assert stored["reviews"][0]["notes"] == "Check the dose wording"


def test_review_rejects_unknown_decision_and_missing_run(service):
    run = service.query(METFORMIN)
    try:
        service.add_review(run.query_id, "signed_off")
        raise AssertionError("unknown decision accepted")
    except ValueError:
        pass
    assert service.add_review("does-not-exist", "approved") is None


def test_api_options_validation_inspector_and_review(tmp_path):
    client = TestClient(create_app(make_settings(tmp_path)))
    assert client.post("/query", json={"query": METFORMIN, "options": {"top_k": 50}}).status_code == 422
    assert client.post("/query", json={"query": METFORMIN, "options": {"prompt_version": "v9"}}).status_code == 422
    ok = client.post("/query", json={"query": METFORMIN, "options": {"top_k": 2, "prompt_version": "v1"}}).json()
    assert ok["run_options"] == {"top_k": 2, "prompt_version": "v1"} and ok["prompt_version"] == "v1"
    assert client.post("/retrieval/inspect", json={"query": METFORMIN}).json()["context"]
    review = client.post(f"/runs/{ok['query_id']}/review", json={"decision": "approved", "notes": "ok"})
    assert review.status_code == 200 and review.json()["review_status"] == "approved"
    assert client.post("/runs/nope/review", json={"decision": "approved"}).status_code == 404
    assert client.post(f"/runs/{ok['query_id']}/review", json={"decision": "maybe"}).status_code == 422
