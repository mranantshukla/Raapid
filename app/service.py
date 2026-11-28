"""Application service: the single object the API and the evaluation runner use.

It owns the store, the vector index, the tool runner and the query pipeline, and it writes every query to history.
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import Settings, get_settings
from app.guardrails import redact_phi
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
    def query(self, query: str, faults: dict[str, Any] | None = None, source: str = "api",
              allow_faults: bool | None = None) -> QueryResponse:
        response = self.pipeline.run(query, faults=faults, allow_faults=allow_faults)
        self._record(response, source)
        return response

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

