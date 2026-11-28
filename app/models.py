"""Pydantic schemas.

Two families of models:
  * LLM-facing output (LLMAnswer and nested types). This is the only shape the model may return.
  * System-facing response (QueryResponse). Built by the pipeline; citations, excerpts, scores and
    validation are assigned by code, never by the model.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# ---------------------------------------------------------------------------
# Documents and chunks
# ---------------------------------------------------------------------------


class DocumentRecord(BaseModel):
    doc_id: str
    name: str
    file_type: Literal["pdf", "txt"]
    pages: int = 0
    chunk_count: int = 0
    char_count: int = 0
    status: Literal["ingested", "failed"]
    error: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)
    ingested_at: str


class Chunk(BaseModel):
    chunk_id: str
    doc_id: str
    doc_name: str
    page: int | None = None
    ordinal: int
    text: str


class RetrievedChunk(BaseModel):
    chunk_id: str
    doc_id: str
    doc_name: str
    page: int | None = None
    score: float
    text: str
    instructions_removed: int = 0


# ---------------------------------------------------------------------------
# LLM-facing schema (strict: unknown fields are rejected)
# ---------------------------------------------------------------------------


class LLMClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=3, max_length=600)
    kind: Literal["fact", "inference"]
    chunk_ids: list[str] = Field(min_length=1, max_length=5)


class LLMAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["answered", "insufficient_evidence"]
    claims: list[LLMClaim] = Field(default_factory=list, max_length=12)
    missing_information: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _answered_requires_claims(self) -> "LLMAnswer":
        if self.status == "answered" and not self.claims:
            raise ValueError("status 'answered' requires at least one claim")
        if self.status == "insufficient_evidence" and self.claims:
            raise ValueError("status 'insufficient_evidence' must not contain claims")
        return self


# ---------------------------------------------------------------------------
# System-facing response
# ---------------------------------------------------------------------------


class Citation(BaseModel):
    marker: str  # e.g. "S1"; used inline in the answer text as [S1]
    chunk_id: str
    doc_id: str
    doc_name: str
    page: int | None = None
    excerpt: str  # verbatim substring of the stored chunk text
    score: float


class Claim(BaseModel):
    text: str
    kind: Literal["fact", "inference"]
    citation_markers: list[str] = Field(default_factory=list)
    supported: bool
    support_score: float = 0.0
    notes: list[str] = Field(default_factory=list)


class ToolCall(BaseModel):
    call_id: str
    name: str
    arguments: dict[str, Any]
    status: Literal["success", "timeout", "error"]
    result: dict[str, Any] | None = None
    error: str | None = None
    latency_ms: float


class ValidationReport(BaseModel):
    schema_valid: bool
    grounding_valid: bool
    repair_attempts: int = 0
    parse_errors: list[str] = Field(default_factory=list)
    claims_proposed: int = 0
    claims_dropped: int = 0
    checks: dict[str, bool] = Field(default_factory=dict)


class TraceEvent(BaseModel):
    ts: str
    stage: str
    detail: dict[str, Any] = Field(default_factory=dict)


class QueryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")  # unknown keys fail loudly instead of being silently dropped

    query_id: str
    query: str
    status: Literal["answered", "insufficient_evidence", "error"]
    answer: str = ""
    claims: list[Claim] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    retrieval: list[RetrievedChunk] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    confidence_basis: str
    missing_information: list[str] = Field(default_factory=list)
    human_review_required: bool = True
    review_reasons: list[str] = Field(default_factory=list)
    validation_status: Literal["passed", "failed"]
    validation: ValidationReport | None = None
    error: str | None = None
    error_code: str | None = None
    latency_ms: dict[str, float] = Field(default_factory=dict)
    total_latency_ms: float = 0.0
    provider: str
    model: str
    is_mock: bool
    prompt_version: str
    run_options: dict[str, Any] = Field(default_factory=dict)  # per-query overrides, recorded for AI Lab comparisons
    cost_estimate: dict[str, Any] = Field(default_factory=dict)  # estimate from token counts and the configured price table
    tokens: dict[str, int] = Field(default_factory=dict)
    trace: list[TraceEvent] = Field(default_factory=list)
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    disclaimer: str = (
        "Demonstration system using synthetic data. Not a clinical decision-making tool or an "
        "autonomous coding tool. Every output requires review by a qualified human."
    )
