from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.evaluation import aggregate, run_evaluation, render_markdown
from app.service import RaapidService
from tests.conftest import make_settings


@pytest.fixture
def client(tmp_path):
    app = create_app(make_settings(tmp_path))
    with TestClient(app) as c:
        yield c


def test_health_and_documents_loaded_from_sample_corpus(client):
    health = client.get("/health").json()
    assert health["status"] == "ok" and health["mode"] == "mock"
    assert health["documents"] == 8
    docs = client.get("/documents").json()
    assert {d["file_type"] for d in docs} == {"txt", "pdf"}


def test_upload_txt_and_inspect_chunks(client):
    body = b"Document-Type: Memo\nSynthetic-Data: yes\n\nThe screening window is 45 days after a positive result."
    resp = client.post("/documents", files={"file": ("memo_test.txt", body, "text/plain")})
    assert resp.status_code == 201
    doc_id = resp.json()["doc_id"]
    detail = client.get(f"/documents/{doc_id}").json()
    assert detail["document"]["metadata"]["Document-Type"] == "Memo"
    assert detail["chunks"] and detail["chunks"][0]["chunk_id"].startswith(doc_id)


def test_upload_rejects_bad_type_and_empty_pdf_text(client):
    assert client.post("/documents", files={"file": ("x.docx", b"hi", "application/octet-stream")}).status_code == 422
    assert client.post("/documents", files={"file": ("empty.txt", b"Document-Type: X\n\n", "text/plain")}).status_code == 422


def test_query_returns_schema_valid_response(client):
    resp = client.post("/query", json={"query": "What metformin dose was continued at the diabetes follow-up?"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "answered" and body["validation_status"] == "passed"
    assert body["human_review_required"] is True
    assert "Not a clinical decision-making" in body["disclaimer"]


def test_query_rejects_unknown_fault_and_short_query(client):
    assert client.post("/query", json={"query": "Metformin dose?", "faults": {"nuke": 1}}).status_code == 422
    assert client.post("/query", json={"query": "hi"}).status_code == 422


def test_fault_injection_can_be_disabled(tmp_path):
    app = create_app(make_settings(tmp_path, allow_fault_injection=False))
    with TestClient(app) as c:
        resp = c.post("/query", json={"query": "Metformin dose?", "faults": {"malformed_json": 1}})
        assert resp.status_code == 403


def test_runs_are_recorded_and_retrievable(client):
    run = client.post("/query", json={"query": "What is the annual wellness visit eligibility rule?"}).json()
    listed = client.get("/runs").json()
    assert any(r["run_id"] == run["query_id"] for r in listed)
    fetched = client.get(f"/runs/{run['query_id']}").json()
    assert fetched["query_id"] == run["query_id"]
    assert client.get("/runs/does-not-exist").status_code == 404


def test_delete_document_removes_it_from_index(client):
    docs = client.get("/documents").json()
    target = next(d for d in docs if d["name"].startswith("policy_004"))
    assert client.delete(f"/documents/{target['doc_id']}").status_code == 200
    resp = client.post("/query", json={"query": "What is the annual wellness visit eligibility rule?"}).json()
    assert resp["status"] == "insufficient_evidence"


def test_evaluation_endpoint_runs_suite(client):
    report = client.post("/evaluations").json()
    assert report["deterministic"]["total_cases"] == 10
    assert report["qualitative_llm_judge"]["status"] == "NOT REQUESTED"


# ---------------------------------------------------------------- evaluation regression gate
def test_evaluation_suite_regression_gate_in_mock_mode(tmp_path):
    """Regression gate: every case in eval/cases.json must pass in mock mode.

    This is NOT evidence of live LLM quality. The mock is a deterministic stand-in. The gate guards the pipeline
    logic (retrieval, guardrails, validation, tool wiring) against regressions."""
    svc = RaapidService(make_settings(tmp_path))
    report = run_evaluation(svc, judge=False)
    agg = report["deterministic"]
    failures = [c["id"] + ":" + ",".join(c["failed_checks"]) for c in report["cases"] if not c["passed"]]
    assert agg["total_cases"] == 10
    assert failures == [], f"Evaluation regressions: {failures}"
    assert agg["citation_verbatim_rate"] == 1.0
    assert agg["correct_refusal_rate"] == 1.0
    md = render_markdown(report)
    assert "Evaluation Report" in md and "MOCK" in md


def test_aggregate_handles_empty_inputs():
    agg = aggregate([], is_mock=True)
    assert agg["total_cases"] == 0 and agg["pass_rate"] is None
