from __future__ import annotations

import dataclasses
import json
import logging

from fastapi.testclient import TestClient

from app.api import create_app
from app.ratelimit import SlidingWindowLimiter
from app.service import RaapidService
from tests.conftest import make_settings

METFORMIN = "What metformin dose was continued at the diabetes follow-up?"


def test_cost_is_unpriced_without_a_price_table(service):
    resp = service.query(METFORMIN)
    assert resp.cost_estimate["total_usd"] == 0.0  # mock provider: no tokens, so zero cost
    assert "mock" in resp.cost_estimate["basis"]


def test_cost_uses_price_table_for_live_provider(tmp_path):
    settings = dataclasses.replace(make_settings(tmp_path), llm_provider="openai_compatible",
                                   llm_api_key="unused", price_input_per_mtok=2.0, price_output_per_mtok=8.0)
    svc = RaapidService(settings)
    svc.load_sample_corpus()
    estimate = svc.estimate_cost({"prompt": 1_000_000, "completion": 500_000})
    assert estimate["input_usd"] == 2.0 and estimate["output_usd"] == 4.0 and estimate["total_usd"] == 6.0


def test_cost_without_prices_is_unpriced_not_guessed(tmp_path):
    settings = dataclasses.replace(make_settings(tmp_path), llm_provider="openai_compatible", llm_api_key="unused")
    svc = RaapidService(settings)
    estimate = svc.estimate_cost({"prompt": 100, "completion": 100})
    assert estimate["total_usd"] is None and "unpriced" in estimate["basis"]


def test_structured_log_records_metadata_but_not_query_text(service, caplog):
    caplog.set_level(logging.INFO, logger="raapid")
    resp = service.query("What is the eGFR for MRN SYN-100555?")
    events = [json.loads(r.message) for r in caplog.records if r.name == "raapid"]
    completed = [e for e in events if e["event"] == "query_completed"]
    assert completed and completed[-1]["query_id"] == resp.query_id
    assert completed[-1]["status"] == resp.status
    assert "SYN-100555" not in json.dumps(events)


def test_rate_limiter_blocks_after_limit_and_resets():
    limiter = SlidingWindowLimiter(limit_per_minute=2, window_s=60)
    assert limiter.check("ip", now=0)[0] and limiter.check("ip", now=1)[0]
    allowed, retry = limiter.check("ip", now=2)
    assert not allowed and 57 < retry <= 58
    assert limiter.check("ip", now=61)[0]
    assert SlidingWindowLimiter(0).check("ip")[0]  # 0 disables


def test_api_returns_429_with_retry_after(tmp_path):
    client = TestClient(create_app(dataclasses.replace(make_settings(tmp_path), rate_limit_per_minute=2)))
    body = {"query": METFORMIN}
    assert client.post("/query", json=body).status_code == 200
    assert client.post("/query", json=body).status_code == 200
    blocked = client.post("/query", json=body)
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1


def test_llm_timeout_is_a_controlled_error(service):
    resp = service.query(METFORMIN, faults={"llm_timeout": True})
    assert resp.status == "error" and resp.error_code == "llm_timeout" and resp.answer == ""


def test_invalid_citation_is_dropped_and_never_cited(service):
    resp = service.query(METFORMIN, faults={"invalid_citation": 1})
    assert all(c.chunk_id != "fabricated:999" for c in resp.citations)
    assert "unsupported_claims_dropped" in resp.review_reasons or resp.status == "insufficient_evidence"
    assert any(c.notes and any(n.startswith("unknown_chunk_id") for n in c.notes) for c in resp.claims)


def test_evaluation_history_is_stored_and_retrievable(tmp_path):
    client = TestClient(create_app(make_settings(tmp_path)))
    first = client.post("/evaluations").json()
    second = client.post("/evaluations").json()
    history = client.get("/evaluations/history").json()
    assert [h["evaluation_id"] for h in history][:2] == [second["evaluation_id"], first["evaluation_id"]]
    detail = client.get(f"/evaluations/history/{first['evaluation_id']}").json()
    assert detail["deterministic"]["total_cases"] == 10
    assert client.get("/evaluations/history/none").status_code == 404


def test_health_reports_database_status(tmp_path):
    body = TestClient(create_app(make_settings(tmp_path))).get("/health").json()
    assert body["database"] == "ok" and body["status"] == "ok"
    assert body["rate_limit_per_minute"] == 60
