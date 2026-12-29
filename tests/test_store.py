"""FR-05. Every test here runs twice: against the in-memory FakeStore and against a real OpenSearch.
The OpenSearch half is skipped when none is running (`docker compose up -d opensearch`)."""

import pytest
from opensearchpy import OpenSearch

from app.filetypes import DOCX
from app.search.store import ChunkStore, StoreError
from tests.fakes import FakeStore

DIM = 4
EAST, NORTH, WEST = [1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [-1.0, 0.0, 0.0, 0.0]
NORTH_EAST = [0.6, 0.8, 0.0, 0.0]  # cosine 0.6 with EAST


@pytest.fixture(params=["fake", "opensearch"])
def store(request):
    if request.param == "fake":
        return FakeStore()
    return request.getfixturevalue("opensearch_store")


def chunk(doc_id, index, vector, text="Refunds are paid within 14 days.", name="Refund Policy.pdf", **more):
    return {
        **_chunk(doc_id, index, vector, text, name),
        **more,
    }


def _chunk(doc_id, index, vector, text, name):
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


@pytest.fixture
def three_files(store):
    """A PDF from December, a Word file from June and a Markdown file from January, all near EAST."""
    store.ensure_indices(DIM)
    files = [
        ("a", "Refund Policy.pdf", "application/pdf", "2026-12-01T10:00:00.000Z", EAST),
        ("b", "leave.docx", DOCX, "2026-06-15T08:30:00.000Z", NORTH_EAST),
        ("c", "travel.md", "text/x-markdown", "2026-01-05T00:00:00.000Z", NORTH_EAST),
    ]
    for doc_id, name, mime, modified, vector in files:
        store.replace_document(
            record(doc_id, name=name),
            [chunk(doc_id, 0, vector, name=name, mime_type=mime, modified_time=modified)],
        )
    return store


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        (None, ["a", "b", "c"]),
        ({"file_name": "refund policy.PDF"}, ["a"]),  # any letter case
        ({"doc_id": "b"}, ["b"]),
        ({"file_type": "pdf"}, ["a"]),
        ({"file_type": "md"}, ["c"]),  # both Markdown labels count as "md"
        ({"modified_after": "2026-06-01"}, ["a", "b"]),
        ({"modified_after": "2026-06-15T08:30:00Z"}, ["a"]),  # "after" leaves out the same instant
        ({"file_type": "docx", "modified_after": "2026-01-01"}, ["b"]),
        ({"file_type": "pdf", "doc_id": "b"}, []),  # every filter has to match
        ({"file_name": "nothing.txt"}, []),
    ],
)
def test_filters_narrow_the_search_to_matching_documents(three_files, filters, expected):
    hits = three_files.search(EAST, k=10, filters=filters)

    assert sorted(h.chunk["doc_id"] for h in hits) == expected


def test_k_is_filled_from_the_matching_chunks_only(three_files):
    # the nearest chunk overall is the PDF; with a filter the single slot must go to a Word chunk
    [hit] = three_files.search(EAST, k=1, filters={"file_type": "docx"})

    assert hit.chunk["doc_id"] == "b"


def test_before_the_first_sync_a_search_finds_nothing_instead_of_failing(opensearch_store):
    assert opensearch_store.search(EAST, k=5) == []
    assert opensearch_store.list_documents() == []


def test_an_unreachable_opensearch_is_reported_in_plain_words():
    nothing_listens_here = OpenSearch(hosts=["http://127.0.0.1:9"], max_retries=0, timeout=2)
    store = ChunkStore(client=nothing_listens_here)

    assert store.ping() is False
    with pytest.raises(StoreError, match="not reachable"):
        store.search(EAST, k=5)
