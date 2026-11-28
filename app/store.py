"""SQLite persistence: document library, chunks, and execution history."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.models import Chunk, DocumentRecord


class Store:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                file_type TEXT NOT NULL,
                pages INTEGER NOT NULL DEFAULT 0,
                chunk_count INTEGER NOT NULL DEFAULT 0,
                char_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                error TEXT,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                ingested_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chunks (
                chunk_id TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
                doc_name TEXT NOT NULL,
                page INTEGER,
                ordinal INTEGER NOT NULL,
                text TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                source TEXT NOT NULL,
                query TEXT NOT NULL,
                status TEXT NOT NULL,
                validation_status TEXT NOT NULL,
                total_latency_ms REAL NOT NULL,
                payload_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_runs_created ON runs(created_at DESC);
            CREATE TABLE IF NOT EXISTS evaluations (
                evaluation_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                mode TEXT NOT NULL,
                dataset_version TEXT,
                total_cases INTEGER NOT NULL,
                passed_cases INTEGER NOT NULL,
                payload_json TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    # ------------------------------------------------------------------ documents
    def save_document(self, record: DocumentRecord, chunks: list[Chunk]) -> None:
        with self._lock, self._conn:
            # Re-ingesting the same document replaces its chunks. SQLite does not cascade without a PRAGMA,
            # so the old chunks are removed explicitly before the new ones are inserted.
            self._conn.execute("DELETE FROM chunks WHERE doc_id = ?", (record.doc_id,))
            self._conn.execute("DELETE FROM documents WHERE doc_id = ?", (record.doc_id,))
            self._conn.execute(
                """INSERT INTO documents (doc_id, name, file_type, pages, chunk_count, char_count, status, error,
                   metadata_json, ingested_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    record.doc_id, record.name, record.file_type, record.pages, len(chunks), record.char_count,
                    record.status, record.error, json.dumps(record.metadata), record.ingested_at,
                ),
            )
            self._conn.executemany(
                "INSERT INTO chunks (chunk_id, doc_id, doc_name, page, ordinal, text) VALUES (?,?,?,?,?,?)",
                [(c.chunk_id, c.doc_id, c.doc_name, c.page, c.ordinal, c.text) for c in chunks],
            )

    def list_documents(self) -> list[DocumentRecord]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM documents ORDER BY ingested_at, name").fetchall()
        return [_row_to_document(r) for r in rows]

    def get_document(self, doc_id: str) -> tuple[DocumentRecord, list[Chunk]] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
            if row is None:
                return None
            chunk_rows = self._conn.execute(
                "SELECT * FROM chunks WHERE doc_id = ? ORDER BY ordinal", (doc_id,)
            ).fetchall()
        chunks = [
            Chunk(chunk_id=c["chunk_id"], doc_id=c["doc_id"], doc_name=c["doc_name"], page=c["page"],
                  ordinal=c["ordinal"], text=c["text"])
            for c in chunk_rows
        ]
        return _row_to_document(row), chunks

    def all_chunks(self) -> list[Chunk]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT c.* FROM chunks c JOIN documents d ON d.doc_id = c.doc_id "
                "WHERE d.status = 'ingested' ORDER BY d.ingested_at, d.name, c.ordinal"
            ).fetchall()
        return [
            Chunk(chunk_id=c["chunk_id"], doc_id=c["doc_id"], doc_name=c["doc_name"], page=c["page"],
                  ordinal=c["ordinal"], text=c["text"])
            for c in rows
        ]

    def delete_document(self, doc_id: str) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))
            self._conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
        return cur.rowcount > 0

    # ------------------------------------------------------------------ runs
    def save_run(self, run_id: str, source: str, query: str, payload: dict[str, Any]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO runs (run_id, created_at, source, query, status, validation_status, "
                "total_latency_ms, payload_json) VALUES (?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    source,
                    query,
                    payload["status"],
                    payload["validation_status"],
                    float(payload.get("total_latency_ms", 0.0)),
                    json.dumps(payload, default=str),
                ),
            )

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT run_id, created_at, source, query, status, validation_status, total_latency_ms "
                "FROM runs ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def update_run_payload(self, run_id: str, payload: dict[str, Any]) -> bool:
        """Replace the stored payload only for review metadata; callers must not change AI output fields."""
        with self._lock, self._conn:
            cur = self._conn.execute("UPDATE runs SET payload_json = ? WHERE run_id = ?",
                                     (json.dumps(payload, default=str), run_id))
        return cur.rowcount > 0

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT payload_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        return json.loads(row["payload_json"]) if row else None

    def save_evaluation(self, evaluation_id: str, report: dict[str, Any]) -> None:
        agg = report["deterministic"]
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO evaluations (evaluation_id, created_at, mode, dataset_version, total_cases, passed_cases, "
                "payload_json) VALUES (?,?,?,?,?,?,?)",
                (evaluation_id, report["generated_at"], agg["mode"], report.get("dataset_version"),
                 agg["total_cases"], agg["passed_cases"], json.dumps(report, default=str)),
            )

    def list_evaluations(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT evaluation_id, created_at, mode, dataset_version, total_cases, passed_cases FROM evaluations "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def get_evaluation(self, evaluation_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT payload_json FROM evaluations WHERE evaluation_id = ?",
                                     (evaluation_id,)).fetchone()
        return json.loads(row["payload_json"]) if row else None

    def ping(self) -> bool:
        """Health probe: confirms the database accepts a read."""
        try:
            with self._lock:
                self._conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    def close(self) -> None:
        self._conn.close()


def _row_to_document(row: sqlite3.Row) -> DocumentRecord:
    return DocumentRecord(
        doc_id=row["doc_id"],
        name=row["name"],
        file_type=row["file_type"],
        pages=row["pages"],
        chunk_count=row["chunk_count"],
        char_count=row["char_count"],
        status=row["status"],
        error=row["error"],
        metadata=json.loads(row["metadata_json"] or "{}"),
        ingested_at=row["ingested_at"],
    )
