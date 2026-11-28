from __future__ import annotations

import pytest

from app.ingestion import chunk_pages, ingest_bytes, parse_metadata_header
from app.text_utils import normalise_whitespace, split_sentences
from tests.conftest import ROOT

CORPUS = ROOT / "corpus"


def test_metadata_header_is_parsed_and_removed_from_body():
    meta, body = parse_metadata_header("Document-Type: Clinical note\nMRN: SYN-100234\n\nReason for visit: Review.")
    assert meta == {"Document-Type": "Clinical note", "MRN": "SYN-100234"}
    assert body.startswith("Reason for visit")


def test_txt_ingestion_keeps_metadata_out_of_chunks():
    name = "clinic_note_001_diabetes_followup.txt"
    doc_id, extracted, chunks = ingest_bytes(name, (CORPUS / name).read_bytes())
    assert extracted.metadata["MRN"] == "SYN-100234"
    assert all("MRN:" not in c.text for c in chunks)
    assert chunks and all(c.doc_id == doc_id and c.page is None for c in chunks)


def test_pdf_ingestion_keeps_page_references():
    name = "policy_001_hcc_documentation_guidelines.pdf"
    _, extracted, chunks = ingest_bytes(name, (CORPUS / name).read_bytes(), target=300, overlap=60)
    assert extracted.file_type == "pdf"
    assert {c.page for c in chunks} == {1, 2}


def test_chunk_ids_are_unique_and_sequential():
    for path in CORPUS.glob("*"):
        if path.suffix not in {".txt", ".pdf"}:
            continue
        _, _, chunks = ingest_bytes(path.name, path.read_bytes())
        ids = [c.chunk_id for c in chunks]
        assert len(ids) == len(set(ids)), path.name
        assert [c.ordinal for c in chunks] == list(range(len(chunks)))


def test_chunks_never_rewrite_source_sentences():
    """Every sentence in a chunk must appear verbatim in the source document."""
    name = "clinic_note_003_ckd_stage3_followup.txt"
    raw = (CORPUS / name).read_text(encoding="utf-8")
    _, _, chunks = ingest_bytes(name, raw.encode())
    source = normalise_whitespace(raw)
    for chunk in chunks:
        for sent in split_sentences(chunk.text):
            assert normalise_whitespace(sent) in source


def test_overlap_repeats_trailing_sentences_between_chunks():
    sentences = [f"Sentence number {i:02d} carries a fixed amount of filler text for sizing purposes." for i in range(12)]
    text = " ".join(sentences)
    chunks = chunk_pages("abc", "x.txt", [(None, text)], target=400, overlap=120)
    assert len(chunks) > 2
    for prev, nxt in zip(chunks, chunks[1:]):
        last_of_prev = split_sentences(prev.text)[-1]
        assert last_of_prev in split_sentences(nxt.text), "consecutive chunks should share a trailing sentence"


def test_chunk_size_respects_target_for_normal_sentences():
    text = " ".join(f"Clause {i} states a plain fact number {i} about the policy." for i in range(200))
    chunks = chunk_pages("abc", "x.txt", [(None, text)], target=700, overlap=120)
    assert all(len(c.text) <= 700 + 120 for c in chunks)


def test_paragraph_break_closes_chunk_when_large_enough():
    para_a = " ".join(f"Alpha sentence {i} is long enough to fill a good portion of the chunk budget here." for i in range(6))
    para_b = "Beta paragraph starts here and is short."
    chunks = chunk_pages("abc", "x.txt", [(None, f"{para_a}\n\n{para_b}")], target=500, overlap=0)
    assert any(c.text.startswith("Beta paragraph") for c in chunks)


def test_unsupported_extension_and_empty_input_are_rejected():
    with pytest.raises(ValueError, match="Unsupported"):
        ingest_bytes("notes.docx", b"hello")
    with pytest.raises(ValueError, match="No extractable text"):
        ingest_bytes("empty.txt", b"Document-Type: Memo\n\n")
