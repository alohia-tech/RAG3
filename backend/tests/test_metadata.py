"""Module 4 unit tests: metadata validation, vocabulary and text rebuild (no DB calls)."""
from datetime import date

from app.routers.documents import build_vocabulary, join_chunks_for_metadata
from app.services.metadata_schema import DocumentMetadata


def test_unknown_type_falls_back_to_other():
    assert DocumentMetadata(document_type="Novel").document_type == "other"
    assert DocumentMetadata(document_type=" Resume ").document_type == "resume"


def test_topics_normalised_deduped_and_capped():
    m = DocumentMetadata(topics=["Python", "python ", "Machine  Learning"] + [f"t{i}" for i in range(10)])
    assert m.topics[:2] == ["python", "machine learning"]
    assert len(m.topics) == 8


def test_partial_dates_and_garbage():
    assert DocumentMetadata(doc_date="2024").doc_date == date(2024, 1, 1)
    assert DocumentMetadata(doc_date="2024-05").doc_date == date(2024, 5, 1)
    assert DocumentMetadata(doc_date="2024-05-17").doc_date == date(2024, 5, 17)
    assert DocumentMetadata(doc_date="sometime last year").doc_date is None


def test_language_and_db_fields():
    fields = DocumentMetadata(language="EN-us", summary="  A story. ", doc_date="1865").to_db_fields()
    assert fields["language"] == "en"
    assert fields["doc_date"] == "1865-01-01"
    assert fields["metadata"]["summary"] == "A story."
    assert fields["metadata_status"] == "extracted"


def test_build_vocabulary_types_and_top_topics():
    rows = [
        {"document_type": "resume", "topics": ["python", "sql"]},
        {"document_type": "article", "topics": ["python", "fantasy"]},
        {"document_type": None, "topics": None},
        {"document_type": "resume", "topics": ["python"]},
    ]
    vocab = build_vocabulary(rows, top_n=2)
    assert vocab["document_types"] == ["article", "resume"]
    assert vocab["topics"][0] == "python"
    assert len(vocab["topics"]) == 2


def test_build_vocabulary_empty():
    assert build_vocabulary([]) == {"document_types": [], "topics": []}


def test_join_chunks_orders_and_stops_at_budget():
    chunks = [
        {"chunk_index": 2, "content": "C" * 10},
        {"chunk_index": 0, "content": "A" * 10},
        {"chunk_index": 1, "content": "B" * 10},
    ]
    assert join_chunks_for_metadata(chunks, 15) == "A" * 10 + "\n\n" + "B" * 10
    assert join_chunks_for_metadata(chunks, 1000).startswith("A")
    assert join_chunks_for_metadata([], 100) == ""
