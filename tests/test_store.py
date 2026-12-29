"""FR-05. Every test here runs twice: against the in-memory FakeStore and against a real OpenSearch.
The OpenSearch half is skipped when none is running (`docker compose up -d opensearch`)."""

import pytest

from app.search.store import ChunkStore, StoreError
from tests.fakes import FakeStore

DIM = 4
EAST, NORTH, WEST = [1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [-1.0, 0.0, 0.0, 0.0]
NORTH_EAST = [0.6, 0.8, 0.0, 0.0]  # cosine 0.6 with EAST


def real_store(prefix: str) -> ChunkStore:
    store = ChunkStore(prefix=prefix)
    if not store.ping():
        pytest.skip("OpenSearch is not running")
    return store


def drop(store: ChunkStore) -> None:
    store.client.indices.delete(index=f"{store.chunks},{store.documents}", ignore_unavailable=True)


@pytest.fixture(params=["fake", "opensearch"])
def store(request):
    if request.param == "fake":
        yield FakeStore()
        return
    real = real_store("test_gdrive")  # its own indices, so real data is never touched
    real.reset(DIM)
    yield real
    drop(real)


def chunk(doc_id, index, vector, text="Refunds are paid within 14 days.", name="Refund Policy.pdf"):
    return {
        "chunk_text": text,
        "embedding": vector,
        "doc_id": doc_id,
        "file_name": name,
        "source": "gdrive",
        "mime_type": "application/pdf",
        "section": "Refunds",
        "page": 2,
        "chunk_index": index,
        "modified_time": "2026-12-01T10:00:00.000Z",
        "web_link": "https://drive.google.com/file/d/a/view",
    }


def record(doc_id, name="Refund Policy.pdf", fingerprint="v1", chunk_count=1):
    return {
        "doc_id": doc_id,
        "file_name": name,
        "mime_type": "application/pdf",
        "modified_time": "2026-12-01T10:00:00.000Z",
        "fingerprint": fingerprint,
        "chunk_count": chunk_count,
        "synced_at": "2026-12-29T09:00:00+00:00",
        "web_link": "https://drive.google.com/file/d/a/view",
    }


def test_a_chunk_is_stored_with_its_text_and_metadata(store):
    store.ensure_indices(DIM)
    store.replace_document(record("a"), [chunk("a", 0, EAST)])

    [hit] = store.search(EAST, k=5)

    expected = chunk("a", 0, EAST)
    del expected["embedding"]  # the vector is stored but not sent back with every answer
    assert hit.chunk == expected


def test_search_returns_the_k_closest_chunks_best_first_with_cosine_scores(store):
    store.ensure_indices(DIM)
    store.replace_document(record("a"), [chunk("a", 0, EAST), chunk("a", 1, WEST)])
    store.replace_document(record("b"), [chunk("b", 0, NORTH), chunk("b", 1, NORTH_EAST)])

    hits = store.search(EAST, k=3)

    assert [(h.chunk["doc_id"], h.chunk["chunk_index"]) for h in hits] == [("a", 0), ("b", 1), ("b", 0)]
    assert [h.score for h in hits] == pytest.approx([1.0, 0.6, 0.0], abs=1e-3)


def test_indexing_a_document_again_replaces_its_old_chunks(store):
    store.ensure_indices(DIM)
    store.replace_document(record("a"), [chunk("a", i, EAST, text="old") for i in range(3)])
    store.replace_document(record("b"), [chunk("b", 0, NORTH, text="other file")])

    store.replace_document(record("a", fingerprint="v2"), [chunk("a", 0, EAST, text="new")])

    texts = sorted(h.chunk["chunk_text"] for h in store.search(EAST, k=10))
    assert texts == ["new", "other file"]
    assert store.document_states() == {"a": "v2", "b": "v1"}


def test_deleting_a_document_removes_its_chunks_and_its_record(store):
    store.ensure_indices(DIM)
    store.replace_document(record("a"), [chunk("a", 0, EAST), chunk("a", 1, EAST)])
    store.replace_document(record("b"), [chunk("b", 0, NORTH)])

    store.delete_document("a")
    store.delete_document("never-existed")  # nothing to delete is not an error

    assert [h.chunk["doc_id"] for h in store.search(EAST, k=10)] == ["b"]
    assert store.document_states() == {"b": "v1"}


def test_documents_are_listed_sorted_by_name(store):
    store.ensure_indices(DIM)
    store.replace_document(record("1", name="travel.md"), [chunk("1", 0, EAST)])
    store.replace_document(record("2", name="Leave Policy.docx"), [chunk("2", 0, EAST)])

    assert store.list_documents() == [record("2", name="Leave Policy.docx"), record("1", name="travel.md")]


def test_reset_empties_the_store(store):
    store.ensure_indices(DIM)
    store.replace_document(record("a"), [chunk("a", 0, EAST)])

    store.reset(DIM)

    assert store.search(EAST, k=5) == []
    assert store.list_documents() == []


def test_vectors_of_another_length_are_refused_with_a_clear_message(store):
    store.ensure_indices(DIM)

    with pytest.raises(StoreError, match="vectors of 4 numbers"):
        store.ensure_indices(DIM + 1)


def test_before_the_first_sync_a_search_finds_nothing_instead_of_failing():
    store = real_store("test_never_created")
    drop(store)

    assert store.search(EAST, k=5) == []
    assert store.list_documents() == []
