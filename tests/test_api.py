"""The HTTP endpoints, with Drive and OpenSearch swapped for stand-ins."""

import asyncio
import threading
import time

import httpx
import pytest

from app import config as C
from app.api.main import app, get_drive, get_store
from app.connectors.gdrive import DriveClient
from app.filetypes import TEXT
from app.rag import llm
from app.rag.llm import LLMError
from app.search.store import StoreError
from tests.fakes import FakeDrive, FakeStore


@pytest.fixture
def drive():
    return FakeDrive()


@pytest.fixture
def store():
    return FakeStore()


@pytest.fixture
def api(client, drive, store, monkeypatch, tmp_path):
    monkeypatch.setattr(C, "DATA_DIR", str(tmp_path))
    app.dependency_overrides[get_drive] = drive.client
    app.dependency_overrides[get_store] = lambda: store
    yield client
    app.dependency_overrides.clear()


def test_sync_drive_indexes_the_folder_and_reports_the_counts(api, drive):
    drive.add("t1", "refunds.txt", TEXT, b"Refunds are paid within 14 days.")
    drive.add("t0", "blank.txt", TEXT, b"")

    response = api.post("/sync-drive?wait=true")

    assert response.status_code == 200
    report = response.json()
    assert report["status"] == "completed"
    assert {k: report[k] for k in ("found", "indexed", "skipped", "deleted", "failed")} == {
        "found": 2,
        "indexed": 1,
        "skipped": 0,
        "deleted": 0,
        "failed": 1,
    }
    assert report["errors"] == [{"file_name": "blank.txt", "reason": "the file has no text"}]


def test_documents_lists_what_is_indexed(api, drive):
    drive.add("t1", "refunds.txt", TEXT, b"Refunds are paid within 14 days.")
    api.post("/sync-drive?wait=true")

    [doc] = api.get("/documents").json()

    assert doc["synced_at"]
    del doc["synced_at"]
    assert doc == {
        "doc_id": "t1",
        "file_name": "refunds.txt",
        "mime_type": "text/plain",
        "modified_time": "2026-01-01T00:00:00.000Z",
        "chunk_count": 1,
        "web_link": "",
    }


def test_without_a_service_account_key_sync_answers_503_with_what_to_do(client, monkeypatch):
    monkeypatch.setattr(C, "GOOGLE_SERVICE_ACCOUNT_FILE", "/nowhere/secret-place/key.json")

    response = client.post("/sync-drive")

    assert response.status_code == 503
    assert "service-account key file is missing" in response.json()["detail"]
    assert "secret-place" not in response.text  # paths on the server stay in the log


def test_when_opensearch_is_down_the_api_answers_503(api, store, monkeypatch):
    def down():
        raise StoreError("OpenSearch is not reachable. Is it running?")

    monkeypatch.setattr(store, "list_documents", down)

    response = api.get("/documents")

    assert response.status_code == 503
    assert response.json() == {"detail": "OpenSearch is not reachable. Is it running?"}


@pytest.fixture
def indexed(api, drive, monkeypatch):
    """The API with one small document already synced."""
    monkeypatch.setattr(C, "MIN_SCORE", 0.0)  # the offline embedder's scores mean nothing
    drive.add("t1", "refunds.txt", TEXT, b"Refunds are paid within 14 days.")
    api.post("/sync-drive?wait=true")
    return api


def test_ask_answers_with_sources_and_the_excerpts_it_read(indexed):
    response = indexed.post("/ask", json={"query": "  When are refunds paid?  "})

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "This is a stand-in reply that cites the first excerpt [1]."
    assert body["sources"] == ["refunds.txt"]
    [excerpt] = body["excerpts"]
    assert (excerpt["number"], excerpt["doc_id"], excerpt["file_name"], excerpt["text"]) == (
        1,
        "t1",
        "refunds.txt",
        "Refunds are paid within 14 days.",
    )


@pytest.mark.parametrize(
    "body",
    [{}, {"query": ""}, {"query": "   "}, {"query": "x" * 1001}, {"query": 7}, {"query": "hi", "extra": 1}],
)
def test_ask_refuses_a_bad_question_with_422(indexed, body):
    assert indexed.post("/ask", json=body).status_code == 422


def test_ask_answers_502_when_the_llm_fails(indexed, monkeypatch):
    async def broken(system, user):
        raise LLMError("The LLM answered 401: check LLM_API_KEY")

    monkeypatch.setattr(llm, "chat", broken)

    response = indexed.post("/ask", json={"query": "When are refunds paid?"})

    assert response.status_code == 502
    assert response.json() == {"detail": "The LLM answered 401: check LLM_API_KEY"}


def test_sync_drive_skips_unchanged_files_unless_a_full_sync_is_asked_for(api, drive):
    drive.add("t1", "refunds.txt", TEXT, b"Refunds are paid within 14 days.")
    api.post("/sync-drive?wait=true")

    again = api.post("/sync-drive?wait=true").json()
    full = api.post("/sync-drive?wait=true", json={"full": True}).json()

    assert (again["skipped"], again["indexed"]) == (1, 0)
    assert (full["skipped"], full["indexed"]) == (0, 1)
    assert api.post("/sync-drive?wait=true", json={"fulll": True}).status_code == 422


# --- FR-09: the sync runs in the background ---


@pytest.fixture
def held(api, drive):
    """Downloads wait until `held.set()` is called, so a sync can be caught while it is running."""
    release = threading.Event()

    async def handler(request):
        if request.url.params.get("alt") == "media":
            while not release.is_set():
                await asyncio.sleep(0.01)
        return drive.handler(request)

    app.dependency_overrides[get_drive] = lambda: DriveClient(transport=httpx.MockTransport(handler))
    drive.add("t1", "refunds.txt", TEXT, b"Refunds are paid within 14 days.")
    yield release
    release.set()  # never leave a job hanging if a test fails half way


def wait_until_finished(api, job_id) -> dict:
    for _ in range(200):
        job = api.get(f"/sync-drive/{job_id}").json()
        if job["status"] != "running":
            return job
        time.sleep(0.01)
    raise AssertionError("the sync never finished")


def test_sync_drive_answers_202_at_once_and_the_job_can_be_followed(api, held):
    response = api.post("/sync-drive")

    assert response.status_code == 202
    job = response.json()
    assert job["status"] == "running" and job["finished_at"] is None
    assert api.get(f"/sync-drive/{job['id']}").json()["status"] == "running"
    assert api.get("/health").status_code == 200  # the API keeps answering during a sync

    held.set()
    report = wait_until_finished(api, job["id"])
    assert (report["status"], report["found"], report["indexed"]) == ("completed", 1, 1)


def test_a_second_sync_while_one_is_running_gets_409(api, held):
    first = api.post("/sync-drive").json()

    second = api.post("/sync-drive")

    assert second.status_code == 409
    assert first["id"] in second.json()["detail"]
    held.set()
    wait_until_finished(api, first["id"])
    assert api.post("/sync-drive?wait=true").status_code == 200  # and afterwards a new one may start


def test_an_unknown_job_id_is_404(api):
    assert api.get("/sync-drive/nope").status_code == 404


# --- FR-10: filters ---


@pytest.fixture
def two_files(api, drive, monkeypatch):
    monkeypatch.setattr(C, "MIN_SCORE", 0.0)
    drive.add(
        "t1", "refunds.txt", TEXT, b"Refunds are paid within 14 days.", modified="2026-03-01T00:00:00.000Z"
    )
    drive.add(
        "m1", "leave.md", "text/markdown", b"Paid leave is 24 days.", modified="2026-09-01T00:00:00.000Z"
    )
    api.post("/sync-drive?wait=true")
    return api


@pytest.mark.parametrize(
    ("filters", "files"),
    [
        ({"file_name": "LEAVE.md"}, {"leave.md"}),
        ({"doc_id": "t1"}, {"refunds.txt"}),
        ({"file_type": "md"}, {"leave.md"}),
        ({"modified_after": "2026-06-01"}, {"leave.md"}),
        ({}, {"leave.md", "refunds.txt"}),
    ],
)
def test_ask_reads_only_the_documents_that_match_the_filters(two_files, filters, files):
    body = two_files.post("/ask", json={"query": "How many days?", "filters": filters}).json()

    assert {e["file_name"] for e in body["excerpts"]} == files


def test_ask_with_filters_that_match_nothing_says_not_found(two_files):
    body = two_files.post("/ask", json={"query": "How many days?", "filters": {"file_type": "pdf"}}).json()

    assert (body["answer"], body["sources"]) == ("I could not find this in the documents.", [])


@pytest.mark.parametrize(
    "filters",
    [{"author": "me"}, {"file_type": "exe"}, {"modified_after": "last week"}, {"file_name": ""}, "pdf"],
)
def test_ask_refuses_unknown_or_malformed_filters_with_422(two_files, filters):
    assert two_files.post("/ask", json={"query": "How many days?", "filters": filters}).status_code == 422


# --- FR-11: caching ---


def test_ask_says_when_an_answer_came_from_the_cache_and_a_sync_that_changes_the_index_empties_it(
    indexed, drive
):
    question = {"query": "When are refunds paid?"}
    assert indexed.post("/ask", json=question).json()["cached"] is False
    assert indexed.post("/ask", json=question).json()["cached"] is True

    indexed.post("/sync-drive?wait=true")  # nothing changed in Drive, so the cache stays
    assert indexed.post("/ask", json=question).json()["cached"] is True

    drive.add("t2", "leave.txt", TEXT, b"Paid leave is 24 days.")
    indexed.post("/sync-drive?wait=true")
    assert indexed.post("/ask", json=question).json()["cached"] is False


def test_a_sync_in_which_a_file_failed_empties_the_cache_too(indexed, drive):
    # a file that fails half-way may already have changed the index without being counted
    question = {"query": "When are refunds paid?"}
    indexed.post("/ask", json=question)
    assert indexed.post("/ask", json=question).json()["cached"] is True

    drive.add("t0", "blank.txt", TEXT, b"")
    assert indexed.post("/sync-drive?wait=true").json()["failed"] == 1
    assert indexed.post("/ask", json=question).json()["cached"] is False


# --- FR-12: API key ---

PROTECTED = [
    ("post", "/sync-drive?wait=true"),
    ("get", "/sync-drive/some-job"),
    ("get", "/documents"),
    ("post", "/ask"),
]


@pytest.mark.parametrize(("method", "path"), PROTECTED)
@pytest.mark.parametrize(
    "headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": ""}, {"X-API-Key": "s3cret-key "}]
)
def test_with_a_key_set_every_endpoint_but_health_needs_it(api, monkeypatch, method, path, headers):
    monkeypatch.setattr(C, "API_KEY", "s3cret-key")

    response = api.request(method, path, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"detail": "Missing or wrong API key. Send it in the X-API-Key header."}


def test_the_right_key_is_let_in_and_health_needs_none(api, monkeypatch):
    monkeypatch.setattr(C, "API_KEY", "s3cret-key")

    assert api.get("/documents", headers={"X-API-Key": "s3cret-key"}).status_code == 200
    assert api.get("/health").status_code == 200


def test_keys_are_compared_in_constant_time(api, monkeypatch):
    from app.api import security

    seen = []
    monkeypatch.setattr(C, "API_KEY", "s3cret-key")
    monkeypatch.setattr(security.hmac, "compare_digest", lambda a, b: seen.append((a, b)) or True)

    api.get("/documents", headers={"X-API-Key": "a-guess"})

    assert seen == [(b"a-guess", b"s3cret-key")]


def test_with_no_key_set_the_api_is_open(api):
    assert api.get("/documents").status_code == 200


def test_the_base_address_opens_the_docs_page(api):
    # someone who types only the address, with no path, would otherwise get {"detail": "Not Found"}
    response = api.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/docs"


def test_a_request_addressed_to_another_host_name_is_refused(api):
    # a web page that points its own domain at 127.0.0.1 arrives with that domain in the Host header
    assert api.get("/documents", headers={"host": "evil.example"}).status_code == 400
    assert api.get("/documents", headers={"host": "localhost:8000"}).status_code == 200
    assert api.get("/documents", headers={"host": "127.0.0.1:8000"}).status_code == 200


def test_a_body_over_the_size_limit_is_refused_before_it_is_read(api, monkeypatch):
    monkeypatch.setattr(C, "API_KEY", "s3cret-key")  # no key is sent: the size is checked first
    huge = b'{"query": "' + b"a" * 70_000 + b'"}'
    json_type = {"content-type": "application/json"}

    assert api.post("/ask", content=huge, headers=json_type).status_code == 413
    # sent in chunks, a body does not say how long it is
    assert api.post("/ask", content=iter([b'{"query": "hi"}']), headers=json_type).status_code == 413
    assert api.post("/ask", content=b'{"query": "hi"}', headers=json_type).status_code == 401
