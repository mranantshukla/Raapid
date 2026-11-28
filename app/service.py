"""Application service: the single object the API and the evaluation runner use.

It owns the store, the vector index, the tool runner and the query pipeline, and it writes every query to history.
"""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import Settings, get_settings
from app.guardrails import redact_phi
from app.llm import LLMError, build_llm
from app.observability import log_event
from app.ingestion import doc_id_for, ingest_bytes
from app.models import DocumentRecord, QueryResponse
from app.pipeline import QueryPipeline
from app.retrieval import VectorIndex, build_embedder
from app.store import Store
from app.tools import ToolRunner


class RaapidService:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.store = Store(self.settings.db_path)
        self.index = VectorIndex(build_embedder(self.settings.embedding_provider, self.settings.embedding_model))
        self.tools = ToolRunner(timeout_s=self.settings.tool_timeout_s)
        self.pipeline = QueryPipeline(self.settings, self.index, self.tools, self._corpus_texts)
        self._write_lock = threading.Lock()
        # Runtime LLM override set from the UI/API. Held in memory only; the API key is never written to disk or returned.
        self._llm_override: dict[str, Any] | None = None
        self._reload_index()

    # ------------------------------------------------------------------ corpus
    def _reload_index(self) -> None:
        self.index.rebuild(self.store.all_chunks())

    def _corpus_texts(self) -> list[str]:
        texts = [c.text for c in self.store.all_chunks()]
        for record in self.store.list_documents():
            if record.status == "ingested":
                texts.extend(record.metadata.values())
        return texts

    def ingest(self, name: str, content: bytes) -> DocumentRecord:
        if len(content) > self.settings.max_upload_bytes:
            raise ValueError(f"File exceeds the {self.settings.max_upload_bytes // (1024 * 1024)} MB upload limit.")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        lower = name.lower()
        if not (lower.endswith(".pdf") or lower.endswith(".txt")):
            raise ValueError("Unsupported file type. Upload a .pdf or .txt file.")
        file_type = "pdf" if lower.endswith(".pdf") else "txt"
        doc_id = doc_id_for(name, content)
        try:
            doc_id, extracted, chunks = ingest_bytes(name, content, self.settings.chunk_target_chars,
                                                     self.settings.chunk_overlap_chars)
        except Exception as exc:  # record the failure so the library shows it
            record = DocumentRecord(doc_id=doc_id, name=name, file_type=file_type, status="failed",
                                    error=str(exc), ingested_at=now)
            with self._write_lock:
                self.store.save_document(record, [])
            raise ValueError(str(exc)) from exc

        record = DocumentRecord(
            doc_id=doc_id,
            name=name,
            file_type=file_type,
            pages=len([p for p in extracted.pages if p[1]]),
            chunk_count=len(chunks),
            char_count=extracted.body_char_count,
            status="ingested",
            metadata=extracted.metadata,
            ingested_at=now,
        )
        with self._write_lock:
            self.store.save_document(record, chunks)
            self._reload_index()
        return record

    def load_sample_corpus(self) -> list[DocumentRecord]:
        records = []
        for path in sorted(self.settings.corpus_dir.glob("*")):
            if path.suffix.lower() in {".pdf", ".txt"}:
                try:
                    records.append(self.ingest(path.name, path.read_bytes()))
                except ValueError:
                    continue
        return records

    def ensure_sample_corpus(self) -> None:
        if not self.store.list_documents() and self.settings.corpus_dir.exists():
            self.load_sample_corpus()

    def list_documents(self) -> list[DocumentRecord]:
        return self.store.list_documents()

    def get_document(self, doc_id: str):
        return self.store.get_document(doc_id)

    def delete_document(self, doc_id: str) -> bool:
        with self._write_lock:
            deleted = self.store.delete_document(doc_id)
            if deleted:
                self._reload_index()
        return deleted

    # ------------------------------------------------------------------ queries
    # ------------------------------------------------------------------ LLM configuration
    def llm_settings(self) -> dict[str, Any]:
        base = self.settings
        o = self._llm_override or {}
        return {
            "provider": o.get("provider", base.llm_provider),
            "base_url": o.get("base_url", base.llm_base_url),
            "model": o.get("model", base.llm_model),
            "api_key": o.get("api_key", base.llm_api_key),
            "source": "runtime" if self._llm_override else "environment",
        }

    def set_llm_config(self, provider: str, base_url: str | None = None, model: str | None = None,
                       api_key: str | None = None) -> dict[str, Any]:
        if provider not in {"mock", "openai_compatible"}:
            raise ValueError("provider must be 'mock' or 'openai_compatible'")
        if provider == "openai_compatible" and not base_url:
            raise ValueError("base_url is required for an OpenAI-compatible provider")
        current_key = (self._llm_override or {}).get("api_key")
        override = {
            "provider": provider,
            "base_url": (base_url or "").rstrip("/") or None,
            "model": model or self.settings.llm_model,
            # None keeps the previous key; "" clears it (needed for local models that take no key).
            "api_key": current_key if api_key is None else (api_key.strip() or None),
        }
        with self._write_lock:
            self._llm_override = override
        return self.public_llm_config()

    def clear_llm_config(self) -> dict[str, Any]:
        with self._write_lock:
            self._llm_override = None
        return self.public_llm_config()

    def public_llm_config(self) -> dict[str, Any]:
        cfg = self.llm_settings()
        key = cfg["api_key"]
        return {
            "provider": cfg["provider"],
            "base_url": cfg["base_url"] if cfg["provider"] == "openai_compatible" else None,
            "model": cfg["model"],
            "api_key_set": bool(key),
            "api_key_hint": f"...{key[-4:]}" if key else None,  # last four characters only
            "source": cfg["source"],
            "is_mock": cfg["provider"] == "mock",
        }

    def test_llm_connection(self) -> dict[str, Any]:
        cfg = self._effective_settings()
        started = datetime.now(timezone.utc)
        try:
            llm = build_llm(cfg)
            resp = llm.chat([{"role": "user", "content": "Reply with the single word OK."}], tools=None)
        except LLMError as exc:
            return {"ok": False, "error_code": exc.code, "error": str(exc)}
        except Exception as exc:  # network or configuration problem; report the type only, never the key
            return {"ok": False, "error_code": "llm_error", "error": type(exc).__name__}
        return {"ok": True, "model": resp.model, "latency_ms": round((datetime.now(timezone.utc) - started).total_seconds() * 1000, 1),
                "reply_chars": len(resp.content or "")}

    def _effective_settings(self) -> Settings:
        cfg = self.llm_settings()
        return replace(self.settings, llm_provider=cfg["provider"], llm_base_url=cfg["base_url"],
                       llm_model=cfg["model"], llm_api_key=cfg["api_key"])

    def _pipeline(self, options: dict[str, Any] | None = None) -> QueryPipeline:
        if self._llm_override is None and not options:
            return self.pipeline
        settings = self._effective_settings()
        if options:
            settings = replace(settings, **options)  # per-query options apply to this call only
        return QueryPipeline(settings, self.index, self.tools, self._corpus_texts)

    def estimate_cost(self, tokens: dict[str, int]) -> dict[str, Any]:
        """Cost from token counts and the configured price table. Never guesses a price."""
        cfg = self._effective_settings()
        if cfg.llm_provider == "mock":
            return {"total_usd": 0.0, "input_usd": 0.0, "output_usd": 0.0,
                    "basis": "mock provider: no tokens consumed, so no cost"}
        if cfg.price_input_per_mtok is None or cfg.price_output_per_mtok is None:
            return {"total_usd": None, "input_usd": None, "output_usd": None,
                    "basis": "unpriced: set LLM_PRICE_INPUT_PER_MTOK and LLM_PRICE_OUTPUT_PER_MTOK to estimate cost"}
        cost_in = tokens.get("prompt", 0) * cfg.price_input_per_mtok / 1_000_000
        cost_out = tokens.get("completion", 0) * cfg.price_output_per_mtok / 1_000_000
        return {"total_usd": round(cost_in + cost_out, 8), "input_usd": round(cost_in, 8),
                "output_usd": round(cost_out, 8),
                "basis": "estimate from reported token counts and the configured price table"}

    def query(self, query: str, faults: dict[str, Any] | None = None, source: str = "api",
              allow_faults: bool | None = None, options: dict[str, Any] | None = None) -> QueryResponse:
        response = self._pipeline(options).run(query, faults=faults, allow_faults=allow_faults)
        response = response.model_copy(update={"run_options": dict(options or {}),
                                               "cost_estimate": self.estimate_cost(response.tokens)})
        self._record(response, source)
        log_event("query_completed", query_id=response.query_id, source=source, status=response.status,
                  error_code=response.error_code, validation_status=response.validation_status,
                  provider=response.provider, is_mock=response.is_mock, prompt_version=response.prompt_version,
                  retrieved=len(response.retrieval), citations=len(response.citations),
                  tool_calls=len(response.tool_calls), repair_attempts=(response.validation.repair_attempts
                                                                       if response.validation else 0),
                  review_reasons=response.review_reasons, latency_ms=response.total_latency_ms,
                  tokens=response.tokens)
        return response

    def save_evaluation(self, report: dict[str, Any]) -> str:
        evaluation_id = uuid.uuid4().hex[:12]
        report["evaluation_id"] = evaluation_id
        self.store.save_evaluation(evaluation_id, report)
        log_event("evaluation_completed", evaluation_id=evaluation_id,
                  passed=report["deterministic"]["passed_cases"], total=report["deterministic"]["total_cases"])
        return evaluation_id

    def list_evaluations(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.store.list_evaluations(limit)

    def get_evaluation(self, evaluation_id: str) -> dict[str, Any] | None:
        return self.store.get_evaluation(evaluation_id)

    def inspect(self, query: str) -> dict[str, Any]:
        return self._pipeline().inspect(query)

    REVIEW_DECISIONS = ("approved", "rejected", "needs_correction", "insufficient_evidence")

    def add_review(self, run_id: str, decision: str, notes: str = "") -> dict[str, Any] | None:
        """Append a reviewer decision. The AI answer, citations and validation are never modified."""
        if decision not in self.REVIEW_DECISIONS:
            raise ValueError(f"decision must be one of {', '.join(self.REVIEW_DECISIONS)}")
        run = self.store.get_run(run_id)
        if run is None:
            return None
        note_text = redact_phi(notes.strip())[0] if self.settings.redact_logs else notes.strip()
        entry = {"decision": decision, "notes": note_text,
                 "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "reviewer": "local reviewer (no authentication in this demo)"}
        run["reviews"] = list(run.get("reviews") or []) + [entry]
        run["review_status"] = decision
        self.store.update_run_payload(run_id, run)
        return run

    def _record(self, response: QueryResponse, source: str) -> None:
        payload = response.model_dump(mode="json")
        text = json.dumps(payload, default=str)
        if self.settings.redact_logs:
            text, _ = redact_phi(text)
            payload = json.loads(text)
        query_log = redact_phi(response.query)[0] if self.settings.redact_logs else response.query
        self.store.save_run(response.query_id, source, query_log, payload)

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.store.list_runs(limit)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        return self.store.get_run(run_id)

    def new_id(self) -> str:
        return uuid.uuid4().hex

    def config_summary(self) -> dict[str, Any]:
        s = self.settings
        return {
            "provider": s.llm_provider,
            "model": s.llm_model if not s.is_mock else "mock-extractive-v1",
            "is_mock": s.is_mock,
            "prompt_version": s.prompt_version,
            "embedding": self.index.embedder.name,
            "chunk_target_chars": s.chunk_target_chars,
            "chunk_overlap_chars": s.chunk_overlap_chars,
            "top_k": s.top_k,
            "retrieval_threshold": s.retrieval_threshold,
            "ambiguity_margin": s.ambiguity_margin,
            "claim_overlap_threshold": s.claim_overlap_threshold,
            "tool_timeout_s": s.tool_timeout_s,
            "max_repair_attempts": s.max_repair_attempts,
            "redact_logs": s.redact_logs,
            "allow_fault_injection": s.allow_fault_injection,
            "indexed_chunks": len(self.index),
        }

