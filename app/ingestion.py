"""Document ingestion: text extraction (PDF via PyMuPDF, TXT), metadata header parsing, and chunking.

Chunking strategy (see docs/ARCHITECTURE.md for the rationale):
  * Split by page first (PDF) so every chunk keeps a page reference.
  * Split each page into paragraphs, then pack paragraphs into chunks of about `target` characters.
  * A paragraph longer than the target is split on sentence boundaries. Sentences are never cut.
  * Consecutive chunks overlap by whole trailing sentences, up to `overlap` characters, so a fact that
    straddles a boundary is still retrievable from one chunk.
  * Chunk IDs are deterministic: "<doc_id>:<ordinal>".
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from app.models import Chunk
from app.text_utils import split_sentences

_META_LINE = re.compile(r"^([A-Za-z][A-Za-z -]{1,30}):\s*(.+)$")
PARAGRAPH_BREAK = "\x00"


@dataclass
class ExtractedDocument:
    name: str
    file_type: str
    pages: list[tuple[int | None, str]]  # (page_number or None for TXT, text)
    metadata: dict[str, str]
    body_char_count: int


def doc_id_for(name: str, content: bytes) -> str:
    digest = hashlib.sha256(name.encode("utf-8") + b"\x00" + content).hexdigest()
    return digest[:12]


def parse_metadata_header(text: str) -> tuple[dict[str, str], str]:
    """Consume leading 'Key: value' lines (up to the first blank line) as metadata."""
    lines = text.splitlines()
    meta: dict[str, str] = {}
    idx = 0
    while idx < len(lines):
        line = lines[idx].strip()
        if not line:
            break
        match = _META_LINE.match(line)
        if not match:
            break
        meta[match.group(1).strip()] = match.group(2).strip()
        idx += 1
    body = "\n".join(lines[idx:]).strip()
    return meta, body


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract(name: str, content: bytes) -> ExtractedDocument:
    lower = name.lower()
    if lower.endswith(".pdf"):
        import pymupdf  # imported lazily so TXT-only usage does not need it

        with pymupdf.open(stream=content, filetype="pdf") as pdf:
            pages = [(i + 1, _clean(page.get_text("text"))) for i, page in enumerate(pdf)]
        file_type = "pdf"
    elif lower.endswith(".txt"):
        pages = [(None, _clean(content.decode("utf-8", errors="replace")))]
        file_type = "txt"
    else:
        raise ValueError("Unsupported file type. Upload a .pdf or .txt file.")

    # Metadata is read from the first page only; it is removed from the body so it is not chunked as evidence.
    first_page_no, first_text = pages[0]
    metadata, body = parse_metadata_header(first_text)
    pages[0] = (first_page_no, body)
    pages = [(no, txt) for no, txt in pages if txt]
    body_chars = sum(len(t) for _, t in pages)
    return ExtractedDocument(name=name, file_type=file_type, pages=pages, metadata=metadata, body_char_count=body_chars)


def chunk_pages(
    doc_id: str,
    doc_name: str,
    pages: list[tuple[int | None, str]],
    target: int = 700,
    overlap: int = 120,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    ordinal = 0
    for page_no, text in pages:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        items: list[str] = []
        for para in paragraphs:
            items.extend(split_sentences(para.replace("\n", " ")) or [para])
            items.append(PARAGRAPH_BREAK)
        packed = _pack_items(items, target, overlap)
        for piece in packed:
            if not piece.strip():
                continue
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_id}:{ordinal:03d}",
                    doc_id=doc_id,
                    doc_name=doc_name,
                    page=page_no,
                    ordinal=ordinal,
                    text=piece,
                )
            )
            ordinal += 1
    return chunks


def _pack_items(items: list[str], target: int, overlap: int) -> list[str]:
    """Pack sentences into chunks. A paragraph-break sentinel closes the chunk once it holds at least 60% of
    the target size, so unrelated paragraphs tend not to share a chunk. Sentences are never split."""
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for item in items:
        if item == PARAGRAPH_BREAK:
            if current and size >= int(target * 0.6):
                chunks.append(" ".join(current))
                current, size = [], 0
            continue
        if current and size + 1 + len(item) > target:
            chunks.append(" ".join(current))
            carried: list[str] = []
            carried_size = 0
            for prev in reversed(current):
                if carried_size + len(prev) > overlap:
                    break
                carried.insert(0, prev)
                carried_size += len(prev) + 1
            current = carried
            size = sum(len(s) + 1 for s in current)
        current.append(item)
        size += len(item) + 1
    if current:
        chunks.append(" ".join(current))
    return chunks


def ingest_bytes(name: str, content: bytes, target: int = 700, overlap: int = 120):
    """Return (doc_id, ExtractedDocument, chunks). Raises ValueError for unsupported or empty input."""
    doc_id = doc_id_for(name, content)
    extracted = extract(name, content)
    if not extracted.pages or extracted.body_char_count == 0:
        raise ValueError("No extractable text found. Scanned PDFs need OCR, which this MVP does not perform.")
    chunks = chunk_pages(doc_id, name, extracted.pages, target=target, overlap=overlap)
    return doc_id, extracted, chunks
