from __future__ import annotations

from tests.conftest import ROOT

CORPUS = ROOT / "corpus"


def test_reingesting_same_document_replaces_chunks(service):
    name = "clinic_note_002_hypertension_visit.txt"
    content = (CORPUS / name).read_bytes()
    first = service.ingest(name, content)
    second = service.ingest(name, content)  # previously failed with a UNIQUE constraint error
    assert first.doc_id == second.doc_id
    record, chunks = service.get_document(second.doc_id)
    assert len(chunks) == second.chunk_count
    assert len({c.chunk_id for c in chunks}) == len(chunks)


def test_loading_sample_corpus_twice_is_safe(service):
    service.load_sample_corpus()
    count_after_second_load = len(service.list_documents())
    assert count_after_second_load == 8
    assert len(service.index) == len(service.store.all_chunks())
