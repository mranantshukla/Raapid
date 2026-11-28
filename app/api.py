"""FastAPI backend. Run with:  uvicorn app.api:create_app --factory --port 8000

All endpoints return JSON. The disclaimer is included in every query response.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

from app.config import Settings, get_settings
from app.evaluation import CASES_PATH, RESULTS_DIR, REPORT_PATH, run_evaluation, save_report
from app.service import RaapidService

ALLOWED_FAULTS = {"malformed_json", "unexpected_field", "rate_limit", "tool_delay_s"}


class LLMConfigBody(BaseModel):
    provider: Literal["mock", "openai_compatible"]
    base_url: str | None = Field(default=None, max_length=300, pattern=r"^https?://\S+$")
    model: str | None = Field(default=None, max_length=120)
    # Write-only: accepted here, never returned. Omit to keep the current key; send "" to clear it.
    api_key: str | None = Field(default=None, max_length=300)


class RunOptions(BaseModel):
    """Per-query overrides, applied to that query only. Used by AI Lab to compare configurations."""
    top_k: int | None = Field(default=None, ge=1, le=10)
    retrieval_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    claim_overlap_threshold: float | None = Field(default=None, ge=0.2, le=0.9)
    prompt_version: Literal["v1", "v2"] | None = None
    max_repair_attempts: int | None = Field(default=None, ge=0, le=2)


class ReviewBody(BaseModel):
    decision: Literal["approved", "rejected", "needs_correction", "insufficient_evidence"]
    notes: str = Field(default="", max_length=1000)


class InspectBody(BaseModel):
    query: str = Field(min_length=3, max_length=1000)


class QueryRequest(BaseModel):
    query: str = Field(min_length=3, max_length=1000)
    faults: dict[str, Any] | None = None
    options: RunOptions | None = None

    @field_validator("faults")
    @classmethod
    def _known_faults(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        unknown = set(value) - ALLOWED_FAULTS
        if unknown:
            raise ValueError(f"Unknown fault(s): {sorted(unknown)}. Allowed: {sorted(ALLOWED_FAULTS)}")
        return value


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    service = RaapidService(settings)
    service.ensure_sample_corpus()

    app = FastAPI(
        title="RAAPID grounded document intelligence (demonstration)",
        version="0.1.0",
        description="Synthetic data only. Not a clinical decision-making or autonomous coding tool.",
    )
    app.state.service = service
    app.add_middleware(
        CORSMiddleware, allow_origins=["http://localhost:8501", "http://127.0.0.1:8501"],
        allow_methods=["*"], allow_headers=["*"],
    )

    @app.get("/")
    def root() -> dict[str, Any]:
        return {
            "service": "RAAPID grounded document intelligence (demonstration)",
            "disclaimer": "Synthetic data only. Not a clinical decision-making or autonomous coding tool.",
            "app": "/app",
            "docs": "/docs",
            "health": "/health",
            "endpoints": ["/documents", "/query", "/runs", "/evaluations", "/examples", "/config"],
        }

    @app.get("/app", include_in_schema=False)
    def web_app() -> FileResponse:
        return FileResponse(Path(__file__).parent / "web" / "index.html", media_type="text/html")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "mode": "mock" if settings.is_mock else "live",
                "indexed_chunks": len(service.index), "documents": len(service.list_documents())}

    @app.get("/config")
    def config() -> dict[str, Any]:
        return service.config_summary()

    @app.get("/examples")
    def examples() -> list[dict[str, Any]]:
        spec = json.loads(CASES_PATH.read_text(encoding="utf-8"))
        return [{"id": c["id"], "category": c["category"], "query": c["query"], "faults": c.get("faults", {})}
                for c in spec["cases"]]

    # ------------------------------------------------------------------ LLM configuration
    def _require_llm_config_updates() -> None:
        if not settings.allow_llm_config_updates:
            raise HTTPException(status_code=403, detail="LLM configuration changes are disabled on this deployment")

    @app.get("/llm/config")
    def get_llm_config() -> dict[str, Any]:
        return service.public_llm_config()

    @app.put("/llm/config")
    def put_llm_config(body: LLMConfigBody) -> dict[str, Any]:
        _require_llm_config_updates()
        try:
            return service.set_llm_config(body.provider, body.base_url, body.model, body.api_key)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.delete("/llm/config")
    def delete_llm_config() -> dict[str, Any]:
        _require_llm_config_updates()
        return service.clear_llm_config()

    @app.post("/llm/test")
    def test_llm() -> dict[str, Any]:
        return service.test_llm_connection()

    # ------------------------------------------------------------------ documents
    @app.get("/documents")
    def list_documents() -> list[dict[str, Any]]:
        return [d.model_dump() for d in service.list_documents()]

    @app.post("/documents", status_code=201)
    async def upload_document(file: UploadFile = File(...)) -> dict[str, Any]:
        content = await file.read()
        try:
            record = service.ingest(file.filename or "upload.txt", content)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return record.model_dump()

    @app.post("/corpus/sample")
    def load_sample() -> dict[str, Any]:
        records = service.load_sample_corpus()
        return {"loaded": [r.name for r in records], "count": len(records)}

    @app.get("/documents/{doc_id}")
    def get_document(doc_id: str) -> dict[str, Any]:
        found = service.get_document(doc_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Document not found")
        record, chunks = found
        return {"document": record.model_dump(), "chunks": [c.model_dump() for c in chunks]}

    @app.delete("/documents/{doc_id}")
    def delete_document(doc_id: str) -> dict[str, Any]:
        if not service.delete_document(doc_id):
            raise HTTPException(status_code=404, detail="Document not found")
        return {"deleted": doc_id}

    # ------------------------------------------------------------------ queries and history
    @app.post("/query")
    def query(body: QueryRequest) -> dict[str, Any]:
        if body.faults and not settings.allow_fault_injection:
            raise HTTPException(status_code=403, detail="Fault injection is disabled (ALLOW_FAULT_INJECTION=false)")
        options = body.options.model_dump(exclude_none=True) if body.options else None
        response = service.query(body.query, faults=body.faults, source="api", options=options)
        return response.model_dump(mode="json")

    @app.post("/retrieval/inspect")
    def inspect_retrieval(body: InspectBody) -> dict[str, Any]:
        return service.inspect(body.query)

    @app.post("/runs/{run_id}/review")
    def review_run(run_id: str, body: ReviewBody) -> dict[str, Any]:
        run = service.add_review(run_id, body.decision, body.notes)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return run

    @app.get("/runs")
    def list_runs(limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
        return service.list_runs(limit)

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        run = service.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return run

    # ------------------------------------------------------------------ evaluation
    @app.post("/evaluations")
    def evaluate(judge: bool = False) -> dict[str, Any]:
        report = run_evaluation(service, judge=judge)
        try:
            save_report(report)
        except OSError:
            pass  # read-only filesystem (e.g. serverless); the report is still returned to the caller
        return report

    @app.get("/evaluations/latest")
    def latest_evaluation() -> dict[str, Any]:
        path = RESULTS_DIR / "latest.json"
        if not path.exists():
            raise HTTPException(status_code=404, detail="No evaluation has been run yet. POST /evaluations first.")
        return json.loads(path.read_text(encoding="utf-8"))

    @app.get("/evaluations/report")
    def evaluation_report_path() -> dict[str, str]:
        return {"markdown_path": str(REPORT_PATH)}

    return app
