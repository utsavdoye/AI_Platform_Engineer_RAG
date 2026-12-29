"""FR-06: the sync pipeline, with a fake Drive, the in-memory store and the offline embedder."""

import asyncio

import httpx
import pytest

from app import config as C
from app.connectors.gdrive import DriveClient
from app.embedding import embedder
from app.filetypes import DOCX, GOOGLE_DOC, PDF, TEXT
from app.pipeline import sync
from app.pipeline.sync import SyncJob, run_sync
from app.search.store import StoreError
from tests.fakes import FakeDrive, FakeStore, make_docx, make_pdf

REFUNDS = b"Refunds are paid within 14 days of a return. Send the receipt to billing."


@pytest.fixture(autouse=True)
def data_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "DATA_DIR", str(tmp_path))
    return tmp_path


def run(drive, store) -> SyncJob:
    client = drive.client() if isinstance(drive, FakeDrive) else drive
    return asyncio.run(run_sync(SyncJob(), client, store))


def test_every_supported_file_type_is_indexed():
    drive, store = FakeDrive(), FakeStore()
    drive.add("t1", "refunds.txt", TEXT, REFUNDS)
    drive.add("g1", "Leave policy", GOOGLE_DOC, b"# Leave\n\nEveryone gets 20 days of paid leave.")
    drive.add("p1", "travel.pdf", PDF, make_pdf(["Flights are booked by the office manager."]))
    drive.add("d1", "security.docx", DOCX, make_docx([("Heading1", "Laptops"), (None, "Lock your laptop.")]))

    job = run(drive, store)

    assert (job.status, job.found, job.indexed, job.failed, job.errors) == ("completed", 4, 4, 0, [])
    assert job.finished_at is not None
    assert sorted(store.docs) == ["d1", "g1", "p1", "t1"]


def test_a_chunk_carries_the_metadata_the_brief_asks_for():
    drive, store = FakeDrive(), FakeStore()
    drive.add("g1", "Leave policy", GOOGLE_DOC, b"# Leave\n\nEveryone gets 20 days of paid leave.")

    run(drive, store)

    [chunk] = store.chunks["g1"]
    vector = chunk.pop("embedding")
    assert len(vector) == store.dim
    assert chunk == {
        "chunk_text": "Leave\nEveryone gets 20 days of paid leave.",
        "doc_id": "g1",
        "file_name": "Leave policy",
        "source": "gdrive",
        "mime_type": GOOGLE_DOC,
        "section": "Leave",
        "page": None,
        "chunk_index": 0,
        "modified_time": "2026-01-01T00:00:00.000Z",
        "web_link": "",
    }
    assert store.docs["g1"]["chunk_count"] == 1


def test_a_long_document_becomes_several_numbered_chunks():
    drive, store = FakeDrive(), FakeStore()
    drive.add("t1", "handbook.txt", TEXT, b"The office opens at nine and closes at six. " * 120)

    run(drive, store)

    chunks = store.chunks["t1"]
    assert len(chunks) > 3
    assert [c["chunk_index"] for c in chunks] == list(range(len(chunks)))
    assert store.docs["t1"]["chunk_count"] == len(chunks)


def test_each_downloaded_file_is_kept_under_the_data_folder(data_dir):
    drive = FakeDrive()
    drive.add("t1", "refunds.txt", TEXT, REFUNDS)
    drive.add("g1", "Leave policy", GOOGLE_DOC, b"# Leave\n\nTwenty days.")

    run(drive, FakeStore())

    assert (data_dir / "documents" / "t1.txt").read_bytes() == REFUNDS
    assert (data_dir / "documents" / "g1.md").read_bytes() == b"# Leave\n\nTwenty days."


def test_a_file_that_fails_is_reported_and_the_others_still_go_in():
    drive, store = FakeDrive(), FakeStore()
    drive.add("p1", "broken.pdf", PDF, b"this is not a pdf")
    drive.add("t0", "blank.txt", TEXT, b"   \n\n  ")
    drive.add("t1", "refunds.txt", TEXT, REFUNDS)

    job = run(drive, store)

    assert (job.status, job.found, job.indexed, job.failed) == ("completed", 3, 1, 2)
    assert [e["file_name"] for e in job.errors] == ["broken.pdf", "blank.txt"]
    assert job.errors[0]["reason"].startswith("not a readable PDF")
    assert job.errors[1]["reason"] == "the file has no text"
    assert list(store.docs) == ["t1"]


def test_an_unexpected_error_in_one_file_does_not_stop_the_run(monkeypatch):
    drive, store = FakeDrive(), FakeStore()
    drive.add("t1", "refunds.txt", TEXT, REFUNDS)
    drive.add("t2", "leave.txt", TEXT, b"Everyone gets 20 days of paid leave.")
    real = sync.build_chunks

    def build(f, data):
        if f.id == "t1":
            raise RuntimeError("a bug nobody planned for")
        return real(f, data)

    monkeypatch.setattr(sync, "build_chunks", build)

    job = run(drive, store)

    assert job.errors == [{"file_name": "refunds.txt", "reason": "unexpected error, see the server log"}]
    assert list(store.docs) == ["t2"]


def test_an_empty_folder_completes_with_nothing_found():
    job = run(FakeDrive(), FakeStore())

    assert (job.status, job.found, job.indexed, job.failed) == ("completed", 0, 0, 0)


def test_when_drive_refuses_the_run_fails_and_says_why():
    def no_access(request):
        return httpx.Response(404, json={"error": {"message": "File not found: abc"}})

    job = run(DriveClient(transport=httpx.MockTransport(no_access)), FakeStore())

    assert job.status == "failed"
    assert "that the folder is shared with the service account" in job.error
    assert job.finished_at is not None


def test_when_the_index_is_down_the_run_fails_and_says_why():
    class DownStore(FakeStore):
        def ensure_indices(self, dim):
            raise StoreError("OpenSearch is not reachable. Is it running?")

    drive = FakeDrive()
    drive.add("t1", "refunds.txt", TEXT, REFUNDS)

    job = run(drive, DownStore())

    assert (job.status, job.error) == ("failed", "OpenSearch is not reachable. Is it running?")
    assert drive.downloads == []


def test_the_pipeline_writes_into_a_real_opensearch(opensearch_store):
    drive = FakeDrive()
    drive.add("t1", "refunds.txt", TEXT, REFUNDS)
    drive.add("g1", "Leave policy", GOOGLE_DOC, b"# Leave\n\nEveryone gets 20 days of paid leave.")
    drive.add("p1", "travel.pdf", PDF, make_pdf(["Flights are booked by the office manager."]))

    job = run(drive, opensearch_store)

    assert (job.status, job.indexed, job.errors) == ("completed", 3, [])
    [best] = opensearch_store.search(embedder.embed_query("How many days of paid leave?"), k=1)
    assert best.chunk["file_name"] == "Leave policy"
    assert [d["file_name"] for d in opensearch_store.list_documents()] == [
        "Leave policy",
        "refunds.txt",
        "travel.pdf",
    ]
