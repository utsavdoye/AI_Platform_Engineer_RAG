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


def run(drive, store, full=False) -> SyncJob:
    client = drive.client() if isinstance(drive, FakeDrive) else drive
    return asyncio.run(run_sync(SyncJob(), client, store, full=full))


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
    reasons = {e["file_name"]: e["reason"] for e in job.errors}  # files finish in any order
    assert reasons["blank.txt"] == "the file has no text"
    assert reasons["broken.pdf"].startswith("not a readable PDF")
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


def test_a_sync_without_a_folder_id_fails_and_says_what_to_set(monkeypatch):
    monkeypatch.setattr(C, "GDRIVE_FOLDER_ID", "")
    drive, store = FakeDrive(), FakeStore()
    drive.add("t1", "refunds.txt", TEXT, REFUNDS)

    job = run(drive, store)

    assert job.status == "failed" and "GDRIVE_FOLDER_ID is not set" in job.error
    assert store.docs == {} and drive.downloads == []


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


# --- FR-08: incremental sync ---


@pytest.fixture
def synced():
    """A fake Drive with two files and a store that has already synced them once."""
    drive, store = FakeDrive(), FakeStore()
    drive.add("t1", "refunds.txt", TEXT, REFUNDS)
    drive.add("t2", "leave.txt", TEXT, b"Everyone gets 20 days of paid leave.")
    run(drive, store)
    drive.downloads.clear()
    return drive, store


def test_a_second_sync_with_no_changes_downloads_nothing(synced):
    drive, store = synced

    job = run(drive, store)

    assert drive.downloads == []
    assert (job.found, job.skipped, job.indexed, job.deleted) == (2, 2, 0, 0)


def test_a_file_with_a_new_modified_time_is_indexed_again_and_replaces_the_old_text(synced):
    drive, store = synced
    drive.add("t1", "refunds.txt", TEXT, b"Refunds now take 5 days.", modified="2026-02-02T00:00:00.000Z")

    job = run(drive, store)

    assert drive.downloads == ["t1"]
    assert (job.indexed, job.skipped) == (1, 1)
    assert [c["chunk_text"] for c in store.chunks["t1"]] == ["Refunds now take 5 days."]


def test_a_changed_checksum_alone_triggers_a_new_index(synced):
    drive, store = synced
    drive.meta["t1"]["md5Checksum"] = "0123abcd"

    assert run(drive, store).indexed == 1


def test_a_renamed_file_is_indexed_again_and_the_old_name_is_gone(synced):
    drive, store = synced
    drive.meta["t1"]["name"] = "refund-policy-2027.txt"

    job = run(drive, store)

    assert job.indexed == 1
    assert {c["file_name"] for c in store.chunks["t1"]} == {"refund-policy-2027.txt"}
    assert [d["file_name"] for d in store.list_documents()] == ["leave.txt", "refund-policy-2027.txt"]


def test_a_file_removed_from_drive_is_removed_from_the_index_and_the_data_folder(synced, data_dir):
    drive, store = synced
    drive.remove("t1")

    job = run(drive, store)

    assert (job.found, job.deleted, job.skipped) == (1, 1, 1)
    assert list(store.docs) == ["t2"] and list(store.chunks) == ["t2"]
    assert [p.name for p in (data_dir / "documents").iterdir()] == ["t2.txt"]


def test_a_planted_document_id_cannot_delete_files_outside_the_data_folder(synced, data_dir):
    drive, store = synced
    outside = data_dir / "keep.txt"
    outside.write_text("not a Drive file")
    # ids come back from the index, which another program could have written to
    store.docs["../keep"] = {"doc_id": "../keep", "file_name": "x", "fingerprint": "x"}
    store.docs["../*"] = {"doc_id": "../*", "file_name": "y", "fingerprint": "y"}

    job = run(drive, store)

    assert job.status == "completed" and job.deleted == 2
    assert outside.exists()
    assert sorted(p.name for p in (data_dir / "documents").iterdir()) == ["t1.txt", "t2.txt"]


def test_a_file_name_with_a_line_break_stays_on_one_log_line(monkeypatch, caplog):
    def explode(f, data):
        raise RuntimeError("boom")

    monkeypatch.setattr(sync, "build_chunks", explode)
    drive = FakeDrive()
    drive.add("t1", "a.txt\nERROR forged line", TEXT, REFUNDS)

    run(drive, FakeStore())

    (record,) = [r for r in caplog.records if r.name == "app.pipeline.sync"]
    assert "\n" not in record.getMessage()


def test_a_full_sync_rebuilds_everything(synced):
    drive, store = synced

    job = run(drive, store, full=True)

    assert sorted(drive.downloads) == ["t1", "t2"]
    assert (job.indexed, job.skipped) == (2, 0)


def test_a_full_sync_keeps_the_index_when_drive_cannot_be_read(synced):
    _, store = synced

    def no_access(request):
        return httpx.Response(404, json={"error": {"message": "File not found: abc"}})

    job = run(DriveClient(transport=httpx.MockTransport(no_access)), store, full=True)

    assert job.status == "failed"
    assert sorted(store.docs) == ["t1", "t2"]


def test_a_full_sync_also_drops_the_saved_copies_of_files_gone_from_drive(synced, data_dir):
    drive, store = synced
    drive.remove("t1")

    run(drive, store, full=True)

    assert [p.name for p in (data_dir / "documents").iterdir()] == ["t2.txt"]


def test_a_file_that_failed_is_tried_again_on_the_next_sync():
    drive, store = FakeDrive(), FakeStore()
    drive.add("p1", "broken.pdf", PDF, b"this is not a pdf")
    assert run(drive, store).failed == 1

    job = run(drive, store)

    assert (job.failed, job.skipped) == (1, 0)


def test_a_file_that_starts_failing_keeps_its_last_good_version(synced):
    drive, store = synced
    drive.add("t1", "refunds.txt", TEXT, b"   ", modified="2026-02-02T00:00:00.000Z")

    job = run(drive, store)

    assert job.errors == [{"file_name": "refunds.txt", "reason": "the file has no text"}]
    assert [c["chunk_text"] for c in store.chunks["t1"]] == [REFUNDS.decode()]


# --- FR-09: several files at a time ---


@pytest.mark.parametrize("limit", [1, 3])
def test_no_more_than_sync_concurrency_files_are_downloaded_at_once(monkeypatch, limit):
    monkeypatch.setattr(C, "SYNC_CONCURRENCY", limit)
    drive, state = FakeDrive(), {"now": 0, "peak": 0}
    for n in range(6):
        drive.add(f"t{n}", f"file{n}.txt", TEXT, REFUNDS)

    async def handler(request):
        if request.url.params.get("alt") != "media":
            return drive.handler(request)
        state["now"] += 1
        state["peak"] = max(state["peak"], state["now"])
        await asyncio.sleep(0.02)
        state["now"] -= 1
        return drive.handler(request)

    job = run(DriveClient(transport=httpx.MockTransport(handler)), FakeStore())

    assert job.indexed == 6
    assert state["peak"] == limit


def test_a_bug_in_the_pipeline_ends_the_job_instead_of_leaving_it_running(monkeypatch):
    class BrokenStore(FakeStore):
        def document_states(self):
            raise RuntimeError("a bug nobody planned for")

    job = run(FakeDrive(), BrokenStore())

    assert (job.status, job.error) == ("failed", "unexpected error, see the server log")
    assert job.finished_at is not None


# --- FR-14: folders left out of the index ---


def test_an_excluded_folder_is_reported_and_what_was_indexed_from_it_is_removed(monkeypatch):
    drive, store = FakeDrive(), FakeStore()
    drive.add("t1", "refunds.txt", TEXT, REFUNDS)
    drive.add_folder("f1", "Restricted")
    drive.add("t2", "salaries.txt", TEXT, b"The chief executive is paid 100 a year.", folder="f1")

    monkeypatch.setattr(C, "GDRIVE_EXCLUDE_FOLDERS", [])
    job = run(drive, store)
    assert (job.indexed, job.skipped_folders, sorted(store.docs)) == (2, [], ["t1", "t2"])

    # the folder goes on the list after its file was indexed: the next sync takes the file out
    monkeypatch.setattr(C, "GDRIVE_EXCLUDE_FOLDERS", ["restricted"])
    job = run(drive, store)
    assert (job.found, job.deleted, job.skipped_folders) == (1, 1, ["Restricted"])
    assert sorted(store.docs) == ["t1"]
    assert drive.downloads.count("t2") == 1
